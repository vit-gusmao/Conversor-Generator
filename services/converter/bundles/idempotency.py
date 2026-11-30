"""Canonical request fingerprints for bundle idempotency."""

from __future__ import annotations

import hashlib
import json
from typing import Any


def _ordered_unique(values: list[str] | None, *, lowercase: bool = False) -> list[str]:
    normalized: list[str] = []
    seen: set[str] = set()
    for value in values or []:
        item = str(value).strip()
        if lowercase:
            item = item.lower()
        if item and item not in seen:
            seen.add(item)
            normalized.append(item)
    return normalized


def _ordered_values(values: list[str] | None, *, lowercase: bool = False) -> list[str]:
    normalized = []
    for value in values or []:
        item = str(value).strip()
        if lowercase:
            item = item.lower()
        if item:
            normalized.append(item)
    return normalized


def canonical_bundle_request_hash(
    *,
    owner_id: str,
    kind: str,
    batch_id: str | None,
    conversion_ids: list[str] | None,
    formats: list[str] | None,
    consolidated_format: str | None,
    options: dict[str, Any] | None,
    authorized_items: list[dict[str, str]] | None = None,
) -> str:
    """Hash the normalized request body while preserving meaningful order.

    JSON object key order and surrounding whitespace in identifiers/formats do
    not alter the hash. Conversion/item and format order does, since it affects
    the requested bundle contents. Display names and run ids from authorized
    gateway requests are included because they affect generated artifacts.
    """
    payload: dict[str, Any] = {
        "owner_id": str(owner_id).strip(),
        "kind": str(kind).strip().lower(),
        "batch_id": str(batch_id).strip() if batch_id and str(batch_id).strip() else None,
        "conversion_ids": _ordered_unique(conversion_ids),
        "formats": _ordered_values(formats, lowercase=True),
        "consolidated_format": (
            str(consolidated_format).strip().lower()
            if consolidated_format and str(consolidated_format).strip()
            else None
        ),
        "options": options or {},
    }
    if authorized_items is not None:
        payload["authorized_items"] = [
            {
                "conversion_id": str(item.get("conversion_id", "")).strip(),
                "run_id": str(item.get("run_id", "")).strip(),
                "display_name": str(item.get("display_name", "")).strip(),
            }
            for item in authorized_items
        ]
    raw = json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()
