"""Model-use coordinator: one active model at a time per converter process (plano 01/D14).

The Ollama server must be configured separately with
`OLLAMA_MAX_LOADED_MODELS=1` when a global loaded-model limit is required. This
coordinator is only process-local and does not unload models itself; the clients
request `keep_alive=0` so Ollama unloads each model after its response. Within
one process, the coordinator is a singleton shared by both consumers:

- `use(model, kind, priority, cancel_check)` is a priority queue (ocr=0,
  chat=10 — plano 05/D11): a waiting chat request takes priority at the next
  page boundary;
- the OCR acquires the model per PAGE and releases at the page end; while
  regions of the same page are pending the model does not switch;
- observable state (`active_model`, `queue`, `loading`, `last_switch_ms`)
  feeds `GET /api/v1/models/activity`.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Iterator, Literal

JobKind = Literal["ocr", "chat"]

OCR_PRIORITY = 0
CHAT_PRIORITY = 10


@dataclass
class _Waiter:
    model: str
    kind: JobKind
    priority: int
    waiting_since: float
    event: threading.Event = field(default_factory=threading.Event, compare=False)
    cancelled: bool = False

    def __lt__(self, other: "_Waiter") -> bool:
        if self.priority != other.priority:
            return self.priority < other.priority
        return self.waiting_since < other.waiting_since


class ModelCoordinator:
    """Serializes model usage with page-boundary priority."""

    def __init__(self, *, switch_grace_seconds: float = 0.0) -> None:
        self._lock = threading.RLock()  # reentrant: _grant/_wake_all nest under _acquire
        self._active_model: str | None = None
        self._active_kind: JobKind | None = None
        self._active_users: int = 0
        self._queue: list[_Waiter] = []
        self._loading = False
        self._last_switch_ms = 0
        self._switch_grace_seconds = switch_grace_seconds

    # -- public API --------------------------------------------------------
    @contextmanager
    def use(
        self,
        model: str,
        kind: JobKind = "ocr",
        priority: int | None = None,
        cancel_check: "callable | None" = None,
    ) -> Iterator[None]:
        level = OCR_PRIORITY if kind == "ocr" else CHAT_PRIORITY if priority is None else priority
        waiter = _Waiter(model=model, kind=kind, priority=level, waiting_since=time.monotonic())
        acquired = self._acquire(waiter, cancel_check)
        try:
            if not acquired:
                raise TimeoutError("coordenador de modelos: espera cancelada")
            yield
        finally:
            self._release(waiter)

    def state(self) -> dict:
        with self._lock:
            return {
                "active_model": self._active_model,
                "active_kind": self._active_kind,
                "active_users": self._active_users,
                "loading": self._loading,
                "last_switch_ms": self._last_switch_ms,
                "queue": [
                    {
                        "kind": waiter.kind,
                        "model": waiter.model,
                        "waiting_since": waiter.waiting_since,
                        "cancelled": waiter.cancelled,
                    }
                    for waiter in self._queue
                ],
            }

    def cancel_pending(self, matcher=None) -> int:
        """Cancel waiting jobs (used by run cancellation)."""
        with self._lock:
            cancelled = 0
            for waiter in self._queue:
                if matcher is None or matcher(waiter.model, waiter.kind):
                    waiter.cancelled = True
                    waiter.event.set()
                    cancelled += 1
            return cancelled

    # -- internals ---------------------------------------------------------
    def _acquire(self, waiter: _Waiter, cancel_check) -> bool:
        while True:
            with self._lock:
                if waiter.cancelled:
                    return False
                if cancel_check is not None:
                    try:
                        if cancel_check():
                            waiter.cancelled = True
                            return False
                    except Exception:  # noqa: BLE001 - a broken check must not hang the queue
                        pass
                if self._can_grant(waiter):
                    self._grant(waiter)
                    return True
                self._queue.append(waiter)

            if not waiter.event.wait(timeout=1.0):
                continue
            with self._lock:
                if waiter in self._queue:
                    self._queue.remove(waiter)

    def _can_grant(self, waiter: _Waiter) -> bool:
        if waiter.cancelled:
            return False
        if self._active_model is None:
            return True
        # Same model: multiple users are allowed (the client itself is
        # serialized by OCR_VLM_MAX_CONCURRENT at the region level).
        if self._active_model == waiter.model:
            return True
        # Another model: only when nobody holds it and the waiter is the
        # highest-priority waiter (chat jumps ahead of OCR at page bounds).
        if self._active_users > 0:
            return False
        pending = [w for w in self._queue if not w.cancelled and w is not waiter]
        if pending and min(pending) < waiter:
            return False
        return True

    def _grant(self, waiter: _Waiter) -> None:
        switched = self._active_model != waiter.model
        if switched:
            started = time.monotonic()
            self._loading = True
            self._active_model = waiter.model
            self._active_kind = waiter.kind
            self._last_switch_ms = int((time.monotonic() - started) * 1000) or 1
            self._loading = False
        else:
            self._active_kind = waiter.kind
        self._active_users += 1
        if waiter in self._queue:
            self._queue.remove(waiter)
        self._wake_all()

    def _release(self, waiter: _Waiter) -> None:
        with self._lock:
            self._active_users = max(0, self._active_users - 1)
            if self._active_users == 0 and waiter.model == self._active_model:
                # Keep the model warm for the next same-model user; a waiter of
                # a different model picks it up on its next loop iteration.
                pass
        self._wake_all()

    def _wake_all(self) -> None:
        with self._lock:
            waiters = list(self._queue)
        for waiter in waiters:
            waiter.event.set()


_COORDINATOR: ModelCoordinator | None = None
_COORDINATOR_LOCK = threading.Lock()


def get_coordinator() -> ModelCoordinator:
    global _COORDINATOR
    with _COORDINATOR_LOCK:
        if _COORDINATOR is None:
            _COORDINATOR = ModelCoordinator()
        return _COORDINATOR


def reset_coordinator() -> None:
    """Test helper: a fresh singleton."""
    global _COORDINATOR
    with _COORDINATOR_LOCK:
        _COORDINATOR = ModelCoordinator()
