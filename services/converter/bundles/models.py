"""Bundle dataclasses shared by the builders and the service (plano 03/D1)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

BundleKind = Literal["zip", "consolidated"]
BundleStatus = Literal["queued", "running", "ready", "failed", "expired", "cancelled"]

BUNDLE_MAX_ITEMS = 1_000
BUNDLE_MAX_BYTES = 4 * 1024 * 1024 * 1024  # 4 GiB estimate
BUNDLE_TTL_HOURS = 24

_ZIP_FORMATS = {"txt", "fields_xlsx", "fields_csv", "xlsx", "csv", "original", "zip"}
_CONSOLIDATED_FORMATS = {"xlsx", "csv"}


@dataclass
class BundleItem:
    conversion_id: str
    run_id: str | None = None
    display_name: str = ""
    document_name: str = ""


@dataclass
class SkippedItem:
    conversion_id: str
    reason: str  # not_ready | failed | cancelled | quarantined | format_unavailable
    detail: str = ""


@dataclass
class BundleRequest:
    owner_id: str
    kind: BundleKind
    conversion_ids: list[str] = field(default_factory=list)
    batch_id: str | None = None
    formats: list[str] = field(default_factory=lambda: ["fields_xlsx"])
    consolidated_format: str = "xlsx"
    options: dict[str, Any] = field(default_factory=dict)
    idempotency_key: str | None = None
