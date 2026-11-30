"""Job queue abstraction.

`inline` uses a bounded thread pool inside the API process (zero setup, used in
standalone mode); `celery` uses Redis for real horizontal scaling.  Both honour
cancellation and expose a health string for /health.
"""

from __future__ import annotations

import abc


class JobQueue(abc.ABC):
    name = "abstract"

    @abc.abstractmethod
    def submit(self, run_id: str, payload: dict) -> None: ...

    def submit_bundle(self, bundle_id: str, anchor_run_id: str) -> None:
        """Queue a bundle under a persisted conversion run, when supported."""
        raise RuntimeError(f"{self.name} queue does not support durable bundle jobs")

    def cancel_bundle(self, bundle_id: str) -> bool:
        return False

    @abc.abstractmethod
    def cancel(self, run_id: str) -> bool: ...

    @abc.abstractmethod
    def is_cancelled(self, run_id: str) -> bool: ...

    def health(self) -> str:
        return "up"

    def shutdown(self) -> None:
        return None


__all__ = ["JobQueue"]
