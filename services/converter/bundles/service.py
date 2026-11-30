"""Bundle service: create, validate, execute (plano 03/D1-D8).

Standalone execution runs inline (the engine_jobs row records the work for
durability); the gateway drives it through `/internal/v1/bundles`. Ownership
follows `public_conversions.owner_id`.
"""

from __future__ import annotations

import hmac
import json
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from config import settings
from models.db import (
    BundleExportRow,
    EngineJobRow,
    PublicBatchItemRow,
    PublicBatchRow,
    PublicConversionRow,
    PublicDocumentRow,
    Run,
    get_session_factory,
)
from repositories.conversion_repository import ConversionRepository
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from bundles.idempotency import canonical_bundle_request_hash
from bundles.models import (
    BUNDLE_MAX_BYTES,
    BUNDLE_MAX_ITEMS,
    BUNDLE_TTL_HOURS,
    BundleItem,
    BundleKind,
    BundleRequest,
    SkippedItem,
)
from bundles.zip_builder import ZipBuildError, ZipSource, build_zip

TERMINAL_OK = {"completed", "completed_with_warnings"}


def _read_chunks(storage, key: str):
    """Yield bounded chunks and always close the storage read handle."""
    with storage.open_read(key) as handle:
        while chunk := handle.read(1024 * 1024):
            yield chunk


def _delete_result_artifact(result: dict[str, Any] | None) -> None:
    key = result.get("storage_key") if result else None
    if not key:
        return
    try:
        from storage import get_storage

        get_storage().delete(str(key))
    except Exception:  # noqa: BLE001 - unpublished attempt cleanup is best-effort
        pass


class BundleError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, details: dict | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.details = details or {}


class BundleService:
    def __init__(self, repo: ConversionRepository | None = None) -> None:
        self.repo = repo or ConversionRepository()

    # ------------------------------------------------------------------ #
    # create
    # ------------------------------------------------------------------ #
    def create(self, request: BundleRequest, *, enqueue: bool = True) -> dict[str, Any]:
        kind = str(request.kind).strip().lower()
        batch_id = str(request.batch_id).strip() if request.batch_id else None
        formats = [str(value).strip().lower() for value in (request.formats or [])]
        consolidated_format = str(request.consolidated_format).strip().lower()
        options = request.options or {}
        request_fingerprint = None
        if request.idempotency_key:
            request_fingerprint = canonical_bundle_request_hash(
                owner_id=request.owner_id,
                kind=kind,
                batch_id=batch_id,
                conversion_ids=request.conversion_ids,
                formats=formats,
                consolidated_format=consolidated_format,
                options=options,
            )
            existing = self._by_idempotency(
                request.owner_id, request.idempotency_key, request_fingerprint
            )
            if existing is not None:
                return existing
        conversion_ids = self._conversion_ids(request)
        if len(conversion_ids) > BUNDLE_MAX_ITEMS:
            raise BundleError(
                "BUNDLE_TOO_LARGE",
                f"Pacote com mais de {BUNDLE_MAX_ITEMS} itens não é suportado.",
                status=413,
                details={"max_items": BUNDLE_MAX_ITEMS},
            )
        items, skipped = self._eligible(request.owner_id, conversion_ids)
        return self._create_bundle(
            owner_id=request.owner_id,
            batch_id=batch_id,
            kind=kind,
            formats=formats,
            consolidated_format=consolidated_format,
            options=options,
            idempotency_key=request.idempotency_key,
            request_fingerprint=request_fingerprint,
            items=items,
            skipped=skipped,
            enqueue=enqueue,
        )

    def create_authorized(
        self,
        *,
        owner_id: str,
        kind: BundleKind,
        items: list[dict[str, str]],
        formats: list[str],
        consolidated_format: str,
        options: dict[str, Any],
        batch_id: str | None = None,
        idempotency_key: str | None = None,
    ) -> dict[str, Any]:
        """Create from gateway-resolved conversion/run references in full mode."""
        kind = str(kind).strip().lower()
        batch_id = str(batch_id).strip() if batch_id else None
        formats = [str(value).strip().lower() for value in (formats or [])]
        consolidated_format = str(consolidated_format).strip().lower()
        options = options or {}
        normalized_items = [
            {
                "conversion_id": str(item["conversion_id"]).strip(),
                "run_id": str(item["run_id"]).strip(),
                "display_name": str(item["display_name"]).strip(),
            }
            for item in items
        ]
        request_fingerprint = None
        if idempotency_key:
            request_fingerprint = canonical_bundle_request_hash(
                owner_id=owner_id,
                kind=kind,
                batch_id=batch_id,
                conversion_ids=[],
                formats=formats,
                consolidated_format=consolidated_format,
                options=options,
                authorized_items=normalized_items,
            )
            existing = self._by_idempotency(owner_id, idempotency_key, request_fingerprint)
            if existing is not None:
                return existing
        if len(normalized_items) > BUNDLE_MAX_ITEMS:
            raise BundleError(
                "BUNDLE_TOO_LARGE",
                f"Pacote com mais de {BUNDLE_MAX_ITEMS} itens não é suportado.",
                status=413,
                details={"max_items": BUNDLE_MAX_ITEMS},
            )
        accepted: list[BundleItem] = []
        skipped: list[dict[str, Any]] = []
        session = get_session_factory()()
        try:
            for item in normalized_items:
                conversion_id = item["conversion_id"]
                run_id = item["run_id"]
                display_name = item["display_name"]
                run = session.execute(
                    select(Run).where(Run.id == run_id, Run.conversion_id == conversion_id)
                ).scalar_one_or_none()
                if run is None or run.status not in TERMINAL_OK:
                    reason = (
                        "cancelled"
                        if run is not None and run.status == "cancelled"
                        else "failed"
                        if run is not None and run.status == "failed"
                        else "not_ready"
                    )
                    skipped.append(SkippedItem(conversion_id, reason). __dict__)
                    continue
                stats = run.stats_json if isinstance(run.stats_json, dict) else {}
                if stats.get("publication_status") == "quarantined":
                    skipped.append(SkippedItem(conversion_id, "quarantined").__dict__)
                    continue
                accepted.append(
                    BundleItem(
                        conversion_id=conversion_id,
                        run_id=run_id,
                        display_name=display_name,
                        document_name=display_name,
                    )
                )
        finally:
            session.close()
        return self._create_bundle(
            owner_id=owner_id,
            batch_id=batch_id,
            kind=kind,
            formats=formats,
            consolidated_format=consolidated_format,
            options=options,
            idempotency_key=idempotency_key,
            request_fingerprint=request_fingerprint,
            items=accepted,
            skipped=skipped,
            enqueue=True,
        )

    def _create_bundle(
        self,
        *,
        owner_id: str,
        batch_id: str | None,
        kind: BundleKind,
        formats: list[str],
        consolidated_format: str,
        options: dict[str, Any],
        idempotency_key: str | None,
        request_fingerprint: str | None,
        items: list[BundleItem],
        skipped: list[dict[str, Any]],
        enqueue: bool,
    ) -> dict[str, Any]:
        estimated = self._estimate_bytes(items, formats)
        if estimated > BUNDLE_MAX_BYTES:
            raise BundleError(
                "BUNDLE_TOO_LARGE",
                "A soma dos arquivos excede o limite de 4 GiB do pacote.",
                status=413,
                details={"estimated_bytes": estimated},
            )
        active = self._active_of(owner_id)
        if active is not None:
            raise BundleError(
                "BUNDLE_BUSY",
                "Já existe um pacote em geração. Aguarde a conclusão.",
                status=409,
                details={"bundle_id": active["bundle_id"]},
            )

        bundle_id = f"bdl_{uuid.uuid4().hex}"
        session = get_session_factory()()
        try:
            row = BundleExportRow(
                bundle_id=bundle_id,
                owner_id=owner_id,
                batch_id=batch_id,
                kind=kind,
                formats_json=formats,
                consolidated_format=consolidated_format,
                options_json=options,
                items_json=[item.__dict__ for item in items],
                skipped_json=skipped,
                status="queued" if items else "failed",
                error_code=None if items else "BUNDLE_EMPTY",
                created_at=datetime.now(UTC),
                expires_at=datetime.now(UTC) + timedelta(hours=BUNDLE_TTL_HOURS),
                idempotency_key=idempotency_key,
                request_fingerprint=request_fingerprint,
                finished_at=None if items else datetime.now(UTC),
            )
            session.add(row)
            if enqueue and items:
                anchor_run_id = items[0].run_id
                if anchor_run_id:
                    session.add(
                        EngineJobRow(
                            run_id=anchor_run_id,
                            unit_key=f"b:{bundle_id}",
                            job_type="bundle",
                            state="queued",
                            available_at=datetime.now(UTC),
                            fence=0,
                            attempt=0,
                            payload_ref=json.dumps({"bundle_id": bundle_id}, ensure_ascii=False),
                        )
                    )
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                if idempotency_key:
                    existing = self._by_idempotency(
                        owner_id, idempotency_key, request_fingerprint
                    )
                    if existing is not None:
                        return existing
                active = self._active_of(owner_id)
                if active is not None:
                    raise BundleError(
                        "BUNDLE_BUSY",
                        "Já existe um pacote em geração. Aguarde a conclusão.",
                        status=409,
                        details={"bundle_id": active["bundle_id"]},
                    )
                raise
            return self._payload(row)
        finally:
            session.close()

    def enqueue(self, bundle_id: str) -> dict[str, Any]:
        """Submit a queued bundle to the durable inline scheduler."""
        from jobqueue import enqueue_bundle

        session = get_session_factory()()
        try:
            row = session.execute(
                select(BundleExportRow).where(BundleExportRow.bundle_id == bundle_id)
            ).scalar_one_or_none()
            if row is None:
                raise BundleError("NOT_FOUND", "Pacote não encontrado.", status=404)
            run_ids = [str(item.get("run_id")) for item in (row.items_json or []) if item.get("run_id")]
            if not run_ids:
                raise BundleError("BUNDLE_EMPTY", "Nenhum item elegível para o pacote.", status=400)
            owner_id = row.owner_id
        finally:
            session.close()
        try:
            enqueue_bundle(bundle_id, run_ids[0])
        except RuntimeError as exc:
            session = get_session_factory()()
            try:
                row = session.execute(
                    select(BundleExportRow).where(BundleExportRow.bundle_id == bundle_id)
                ).scalar_one_or_none()
                if row is not None and row.status == "queued":
                    row.status = "failed"
                    row.error_code = "QUEUE_UNAVAILABLE"
                    row.finished_at = datetime.now(UTC)
                    session.commit()
            finally:
                session.close()
            raise BundleError("QUEUE_UNAVAILABLE", str(exc), status=503) from exc
        return self.get(owner_id, bundle_id)

    def execute(self, bundle_id: str, *, cancel_check=None, fence_check=None, fence: int | None = None) -> dict[str, Any]:
        """Build the artifact and mark the bundle ready (P3-T3/D2)."""
        session = get_session_factory()()
        try:
            row = session.execute(
                select(BundleExportRow).where(BundleExportRow.bundle_id == bundle_id)
            ).scalar_one_or_none()
            if row is None:
                raise BundleError("NOT_FOUND", "Pacote não encontrado.", status=404)
            if row.status in {"ready", "expired"}:
                return self._payload(row)
            if fence_check is not None and not fence_check():
                raise BundleError("LEASE_LOST", "A execução perdeu o lease do pacote.", status=409)
            row.status = "running"
            row.started_at = datetime.now(UTC)
            session.commit()
            items = [BundleItem(**item) for item in (row.items_json or [])]
            try:
                if row.kind == "zip":
                    result = self._execute_zip(row, items, cancel_check=cancel_check, fence=fence)
                else:
                    result = self._execute_consolidated(
                        row, items, cancel_check=cancel_check, fence_check=fence_check, fence=fence
                    )
                if cancel_check is not None and cancel_check():
                    raise BundleError("CANCELLED", "Geração cancelada.", status=409)
                if fence_check is not None and not fence_check():
                    raise BundleError("LEASE_LOST", "A execução perdeu o lease do pacote.", status=409)
                row.status = "ready"
                row.progress = 1.0
                row.storage_key = result["storage_key"]
                row.filename = result["filename"]
                row.mime_type = result["mime_type"]
                row.sha256 = result["sha256"]
                row.size_bytes = result["size_bytes"]
                row.included_count = result.get("included_count", 0)
                row.skipped_json = result.get("skipped", [])
                row.finished_at = datetime.now(UTC)
                session.commit()
                return self._payload(row)
            except Exception as exc:  # noqa: BLE001 - recorded as failed
                if isinstance(exc, BundleError) and exc.code == "LEASE_LOST":
                    _delete_result_artifact(locals().get("result"))
                    raise
                if fence_check is not None and not fence_check():
                    _delete_result_artifact(locals().get("result"))
                    raise
                if isinstance(exc, BundleError) and exc.code == "CANCELLED":
                    _delete_result_artifact(locals().get("result"))
                    row.status = "cancelled"
                    row.error_code = "CANCELLED"
                    row.finished_at = datetime.now(UTC)
                    session.commit()
                    raise
                row.status = "failed"
                row.error_code = exc.code if isinstance(exc, BundleError) else "BUNDLE_BUILD_FAILED"
                row.finished_at = datetime.now(UTC)
                session.commit()
                raise BundleError("BUNDLE_BUILD_FAILED", f"Falha ao gerar o pacote: {exc}", status=500) from exc
        finally:
            session.close()

    # ------------------------------------------------------------------ #
    # read / delete / expiry
    # ------------------------------------------------------------------ #
    def get(self, owner_id: str, bundle_id: str) -> dict[str, Any]:
        row = self._load(owner_id, bundle_id)
        return self._payload(row)

    def list(self, owner_id: str, *, batch_id: str | None = None, limit: int = 50) -> dict[str, Any]:
        session = get_session_factory()()
        try:
            query = (
                select(BundleExportRow)
                .where(BundleExportRow.owner_id == owner_id)
                .order_by(BundleExportRow.id.desc())
            )
            if batch_id:
                query = query.where(BundleExportRow.batch_id == batch_id)
            rows = session.execute(query.limit(min(max(limit, 1), 200))).scalars().all()
            count_query = select(func.count()).select_from(BundleExportRow).where(
                BundleExportRow.owner_id == owner_id
            )
            if batch_id:
                count_query = count_query.where(BundleExportRow.batch_id == batch_id)
            total = int(session.execute(count_query).scalar_one())
            return {"items": [self._payload(row) for row in rows], "total": total}
        finally:
            session.close()

    def delete(self, owner_id: str, bundle_id: str) -> None:
        row = self._load(owner_id, bundle_id)
        if row.storage_key:
            try:
                from storage import get_storage

                get_storage().delete(row.storage_key)
            except Exception:  # noqa: BLE001 - the row is what matters
                pass
        session = get_session_factory()()
        try:
            session.execute(
                update(BundleExportRow)
                .where(
                    BundleExportRow.bundle_id == bundle_id,
                    BundleExportRow.owner_id == owner_id,
                )
                .values(status="cancelled", storage_key=None, finished_at=datetime.now(UTC))
            )
            session.commit()
        finally:
            session.close()

    def expire_old(self) -> int:
        """Marks expired bundles and drops their bytes (P3-T4/D8)."""
        session = get_session_factory()()
        try:
            rows = session.execute(
                select(BundleExportRow).where(
                    BundleExportRow.status == "ready",
                    BundleExportRow.expires_at < datetime.now(UTC),
                )
            ).scalars().all()
            count = 0
            for row in rows:
                if row.storage_key:
                    try:
                        from storage import get_storage

                        get_storage().delete(row.storage_key)
                    except Exception:  # noqa: BLE001
                        pass
                row.status = "expired"
                row.storage_key = None
                count += 1
            session.commit()
            return count
        finally:
            session.close()

    # ------------------------------------------------------------------ #
    # internals
    # ------------------------------------------------------------------ #
    def _load(self, owner_id: str, bundle_id: str) -> BundleExportRow:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(BundleExportRow).where(BundleExportRow.bundle_id == bundle_id)
            ).scalar_one_or_none()
            if row is None or row.owner_id != owner_id:
                raise BundleError("NOT_FOUND", "Pacote não encontrado.", status=404)
            session.expunge(row)
            return row
        finally:
            session.close()

    def _by_idempotency(
        self, owner_id: str, key: str, request_fingerprint: str | None
    ) -> dict[str, Any] | None:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(BundleExportRow).where(
                    BundleExportRow.owner_id == owner_id,
                    BundleExportRow.idempotency_key == key,
                )
            ).scalar_one_or_none()
            if row is None:
                return None
            stored_fingerprint = row.request_fingerprint
            if (
                stored_fingerprint is None
                or request_fingerprint is None
                or not hmac.compare_digest(stored_fingerprint, request_fingerprint)
            ):
                raise BundleError(
                    "IDEMPOTENCY_KEY_REUSED",
                    "A chave de idempotência já foi usada com outro pedido ou pertence a um pacote legado sem fingerprint.",
                    status=409,
                    details={"bundle_id": row.bundle_id},
                )
            return self._payload(row)
        finally:
            session.close()

    def _active_of(self, owner_id: str) -> dict[str, Any] | None:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(BundleExportRow).where(
                    BundleExportRow.owner_id == owner_id,
                    BundleExportRow.status.in_(["queued", "running"]),
                )
            ).scalar_one_or_none()
            return self._payload(row) if row else None
        finally:
            session.close()

    def _conversion_ids(self, request: BundleRequest) -> list[str]:
        if not request.batch_id:
            return list(
                dict.fromkeys(
                    value
                    for raw_value in request.conversion_ids
                    if (value := str(raw_value).strip())
                )
            )
        batch_id = str(request.batch_id).strip()
        session = get_session_factory()()
        try:
            batch = session.execute(
                select(PublicBatchRow.id).where(
                    PublicBatchRow.id == batch_id,
                    PublicBatchRow.owner_id == request.owner_id,
                )
            ).scalar_one_or_none()
            if batch is None:
                raise BundleError("NOT_FOUND", "Lote não encontrado.", status=404)
            ids = session.execute(
                select(PublicBatchItemRow.conversion_id)
                .where(
                    PublicBatchItemRow.batch_id == batch,
                    PublicBatchItemRow.conversion_id.is_not(None),
                )
                .order_by(PublicBatchItemRow.ordinal, PublicBatchItemRow.id)
            ).scalars().all()
            return list(dict.fromkeys(str(value) for value in ids if value))
        finally:
            session.close()

    def _eligible(self, owner_id: str, conversion_ids: list[str]) -> tuple[list[BundleItem], list[dict[str, Any]]]:
        """Return owned successful conversions and a reason for each omitted item."""
        session = get_session_factory()()
        try:
            rows = (
                session.execute(
                    select(PublicConversionRow, PublicDocumentRow)
                    .join(PublicDocumentRow, PublicDocumentRow.id == PublicConversionRow.document_id)
                    .where(
                        PublicConversionRow.owner_id == owner_id,
                        PublicConversionRow.id.in_(conversion_ids or ["-"]),
                    )
                )
                .all()
            )
            by_id = {conversion.id: (conversion, document) for conversion, document in rows}
            items: list[BundleItem] = []
            skipped: list[dict[str, Any]] = []
            for conversion_id in conversion_ids:
                record = by_id.get(conversion_id)
                if record is None:
                    skipped.append(SkippedItem(conversion_id, "not_ready").__dict__)
                    continue
                conversion, document = record
                if conversion.deleted_at is not None:
                    skipped.append(SkippedItem(conversion.id, "not_ready").__dict__)
                    continue
                if conversion.quality == "quarantined":
                    skipped.append(SkippedItem(conversion.id, "quarantined").__dict__)
                    continue
                if conversion.status == "cancelled":
                    skipped.append(SkippedItem(conversion.id, "cancelled").__dict__)
                    continue
                if conversion.status == "failed":
                    skipped.append(SkippedItem(conversion.id, "failed").__dict__)
                    continue
                if conversion.status not in TERMINAL_OK:
                    skipped.append(SkippedItem(conversion.id, "not_ready").__dict__)
                    continue
                if not conversion.active_run_id:
                    skipped.append(SkippedItem(conversion.id, "not_ready").__dict__)
                    continue
                items.append(
                    BundleItem(
                        conversion_id=conversion.id,
                        run_id=conversion.active_run_id,
                        display_name=document.filename,
                        document_name=document.filename,
                    )
                )
            return items, skipped
        finally:
            session.close()

    def _estimate_bytes(self, items: list[BundleItem], formats: list[str] | None = None) -> int:
        if not items:
            return 0
        session = get_session_factory()()
        try:
            total = 0
            for item in items:
                if item.run_id:
                    total += self.repo.run_artifact_bytes(item.run_id)
            if "original" in {str(value).lower() for value in (formats or [])}:
                conversion_ids = [item.conversion_id for item in items]
                total += int(
                    session.execute(
                        select(func.coalesce(func.sum(PublicDocumentRow.size_bytes), 0))
                        .select_from(PublicConversionRow)
                        .join(PublicDocumentRow, PublicDocumentRow.id == PublicConversionRow.document_id)
                        .where(PublicConversionRow.id.in_(conversion_ids))
                    ).scalar_one()
                    or 0
                )
            return total
        finally:
            session.close()

    def _execute_zip(self, row: BundleExportRow, items: list[BundleItem], *, cancel_check=None, fence: int | None = None) -> dict:
        from storage import get_storage

        storage = get_storage()
        sources: list[ZipSource] = []
        skipped: list[dict] = list(row.skipped_json or [])
        for item in items:
            if item.run_id is None:
                skipped.append(SkippedItem(item.conversion_id, "not_ready").__dict__)
                continue
            artifacts = self.repo.run_export_artifacts(item.run_id, formats=row.formats_json)
            if not artifacts:
                skipped.append(SkippedItem(item.conversion_id, "format_unavailable").__dict__)
                continue
            folder = (
                (item.display_name or item.conversion_id).rsplit(".", 1)[0]
                if (row.options_json or {}).get("folders_by_document", True)
                else ""
            )
            for artifact in artifacts:
                sources.append(
                    ZipSource(
                        folder=folder,
                        filename=artifact["filename"],
                        format=artifact["format"],
                        sha256=artifact.get("sha256"),
                        compression=(
                            zipfile.ZIP_DEFLATED
                            if str(artifact["format"]).lower() in {"txt", "csv", "fields_csv"}
                            else zipfile.ZIP_STORED
                        ),
                        # 1 MiB chunks: iterating the file object would yield lines.
                        open_stream=lambda key=artifact["storage_key"]: _read_chunks(storage, key),
                    )
                )
        if not sources:
            raise BundleError("BUNDLE_EMPTY", "Nenhum item elegível para o pacote.", status=400)
        attempt = str(fence or "direct")
        target = settings.data_dir / "tmp" / "bundles" / f"{row.bundle_id}.{attempt}.zip"
        key = f"bundles/{row.bundle_id}/{attempt}.zip"
        try:
            result = build_zip(sources, Path(target), cancel_check=cancel_check)
            with target.open("rb") as source:
                stored = storage.put_stream(key, source)
        except ZipBuildError as exc:
            if str(exc) == "cancelled":
                raise BundleError("CANCELLED", "Geração cancelada.", status=409) from exc
            raise
        finally:
            try:
                target.unlink(missing_ok=True)
            except OSError:
                pass
        return {
            "storage_key": key,
            "filename": f"conversoes_{datetime.now(UTC).strftime('%Y-%m-%d')}.zip",
            "mime_type": "application/zip",
            "sha256": stored.sha256,
            "size_bytes": stored.size_bytes or result["size_bytes"],
            "included_count": len(result["included"]),
            "skipped": skipped + result.get("skipped", []),
        }

    def _execute_consolidated(
        self, row: BundleExportRow, items: list[BundleItem], *, cancel_check=None,
        fence_check=None, fence: int | None = None,
    ) -> dict:
        skipped: list[dict] = list(row.skipped_json or [])
        for item in items:
            if item.run_id is None:
                skipped.append(SkippedItem(item.conversion_id, "not_ready").__dict__)
        eligible_count = sum(1 for item in items if item.run_id is not None)
        if not eligible_count:
            raise BundleError("BUNDLE_EMPTY", "Nenhum item elegível para o pacote.", status=400)
        name = (items[0].display_name if items else "lote").rsplit(".", 1)[0]
        options = row.options_json or {}
        fmt = (row.consolidated_format or "xlsx").lower()
        from bundles import consolidated_builder
        from storage import get_storage

        def document_factory():
            for item in items:
                if item.run_id is None:
                    continue
                check_worker_state()
                display_name = (item.display_name or item.conversion_id).rsplit(".", 1)[0]
                yield display_name, self.repo.iter_fields_for_run(item.run_id)

        def check_worker_state():
            if cancel_check is not None and cancel_check():
                raise BundleError("CANCELLED", "Geração cancelada.", status=409)
            if fence_check is not None and not fence_check():
                raise BundleError("LEASE_LOST", "A execução perdeu o lease do pacote.", status=409)
            return False

        tmp_root = Path(settings.data_dir) / "tmp" / "bundles"
        tmp_root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=f"{row.bundle_id}.", dir=tmp_root) as tmp_dir:
            target = Path(tmp_dir) / ("output.csv" if fmt == "csv" else "output.xlsx")
            common = {
                "filename_base": f"lote_{name}",
                "one_row_per_document": bool(options.get("one_row_per_document")),
                "include_meta_columns": bool(options.get("include_meta_columns", True)),
                "cancel_check": check_worker_state,
            }
            if fmt == "csv":
                filename, size_bytes = consolidated_builder.write_consolidated_csv_file(
                    document_factory, target, profile=str(options.get("csv_profile") or "excel_br"), **common
                )
                mime = "text/csv; charset=utf-8"
            else:
                filename, size_bytes = consolidated_builder.write_consolidated_xlsx_file(
                    document_factory, target, **common
                )
                mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            check_worker_state()
            key = f"bundles/{row.bundle_id}/{fence or 'direct'}.{filename.rsplit('.', 1)[-1]}"
            with target.open("rb") as source:
                stored = get_storage().put_stream(key, source, mime)
        return {
            "storage_key": key,
            "filename": filename,
            "mime_type": mime,
            "sha256": stored.sha256,
            "size_bytes": stored.size_bytes or size_bytes,
            "included_count": eligible_count,
            "skipped": skipped,
        }

    @staticmethod
    def _payload(row: BundleExportRow) -> dict[str, Any]:
        return {
            "bundle_id": row.bundle_id,
            "owner_id": row.owner_id,
            "batch_id": row.batch_id,
            "kind": row.kind,
            "formats": list(row.formats_json or []),
            "consolidated_format": row.consolidated_format,
            "status": row.status,
            "progress": row.progress,
            "filename": row.filename,
            "size_bytes": row.size_bytes,
            "included_count": row.included_count,
            "skipped": list(row.skipped_json or []),
            "error_code": row.error_code,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
        }
