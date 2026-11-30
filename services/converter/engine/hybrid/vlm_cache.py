"""VLM cache: sha256(png)+model+prompt → result, LRU eviction (plano 01/P1-T9)."""

from __future__ import annotations

import hashlib
import json
import threading
import time
from collections import OrderedDict
from pathlib import Path

from engine.hybrid.types import RegionOcrResult
from engine.ocr.vlm_parsers import (
    looks_like_otsl_table,
    normalize_table,
    otsl_data_table,
    otsl_text_lines,
    parse_otsl_table,
)


class VlmCache:
    """Disk-backed LRU for region recognitions (retries and reprocesses)."""

    def __init__(self, root: Path, max_mb: int = 2048) -> None:
        self._root = Path(root)
        self._root.mkdir(parents=True, exist_ok=True)
        self._max_bytes = max(1, max_mb) * 1024 * 1024
        self._lock = threading.Lock()
        self._order: OrderedDict[str, float] = OrderedDict()
        self._mem: dict[str, RegionOcrResult] = {}
        self._loaded = False

    # ------------------------------------------------------------------ #
    def key_for(self, png: bytes, model: str, prompt_kind: str) -> str:
        digest = hashlib.sha256(png).hexdigest()
        return hashlib.sha256(f"{digest}|{model}|{prompt_kind}".encode()).hexdigest()

    def get(self, key: str) -> RegionOcrResult | None:
        with self._lock:
            if key in self._mem:
                self._order.move_to_end(key)
                return self._mem[key]
        path = self._root / f"{key}.json"
        if not path.exists():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            raw_text = payload["raw_text"]
            structured_rows = looks_like_otsl_table(raw_text)
            rows = parse_otsl_table(raw_text) if structured_rows else []
            result = RegionOcrResult(
                region_id=payload["region_id"],
                raw_text=raw_text,
                lines=otsl_text_lines(rows) if structured_rows else payload["lines"],
                table=normalize_table(otsl_data_table(rows)) if structured_rows else None,
                structured_rows=structured_rows,
                latex=payload.get("latex"),
                duration_ms=payload.get("duration_ms", 0),
                model=payload.get("model", ""),
                tiles=payload.get("tiles", 1),
                error=None,
            )
            with self._lock:
                self._mem[key] = result
                self._order[key] = time.monotonic()
                self._touch(key, path)
                self._evict()
            return result
        except Exception:  # noqa: BLE001 - corrupt entries are cold misses
            return None

    def put(self, key: str, result: RegionOcrResult) -> None:
        path = self._root / f"{key}.json"
        try:
            path.write_text(
                json.dumps(
                    {
                        "region_id": result.region_id,
                        "raw_text": result.raw_text,
                        "lines": result.lines,
                        "latex": result.latex,
                        "duration_ms": result.duration_ms,
                        "model": result.model,
                        "tiles": result.tiles,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001 - a cache failure never blocks
            return
        with self._lock:
            self._mem[key] = result
            self._order[key] = time.monotonic()
            self._evict()

    def _touch(self, key: str, path: Path) -> None:
        try:
            self._order[key] = path.stat().st_size
        except OSError:
            self._order[key] = 0

    def _evict(self) -> None:
        total = sum(size for size in self._order.values() if isinstance(size, (int, float)))
        while total > self._max_bytes and self._order:
            key, size = self._order.popitem(last=False)
            self._mem.pop(key, None)
            total -= size if isinstance(size, (int, float)) else 0
            try:
                (self._root / f"{key}.json").unlink(missing_ok=True)
            except OSError:
                pass
