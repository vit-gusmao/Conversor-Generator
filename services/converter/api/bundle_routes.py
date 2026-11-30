"""Bundle routes (plano 03/P3-T4): create, list, get, download, delete."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import StreamingResponse

from api.deps import ApiError, current_user
from api.serialization import content_disposition
from bundles.models import _CONSOLIDATED_FORMATS, _ZIP_FORMATS
from bundles.service import BundleError, BundleService
from storage import get_storage

from api.schemas import BundleCreateRequest


router = APIRouter(prefix="/api/v1", tags=["bundles"])


def _service() -> BundleService:
    return BundleService()


def _stream_chunks(stream):
    try:
        while chunk := stream.read(1024 * 1024):
            yield chunk
    finally:
        stream.close()


def _bundle_media_type(filename: str, fallback: str | None = None) -> str:
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if suffix == "zip":
        return "application/zip"
    if suffix == "xlsx":
        return "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if suffix == "csv":
        return "text/csv; charset=utf-8"
    return fallback or "application/octet-stream"


@router.post("/bundles", status_code=202)
def create_bundle(
    body: BundleCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict[str, Any] = Depends(current_user),
):
    if bool(body.batch_id) == bool(body.conversion_ids):
        raise ApiError(400, "INVALID_SELECTION", "Informe batch_id ou conversion_ids, mas não ambos.")
    kind = (body.kind or "zip").lower()
    if kind not in {"zip", "consolidated"}:
        raise ApiError(400, "INVALID_OPTION", "kind deve ser 'zip' ou 'consolidated'.")
    formats = [str(fmt).lower() for fmt in (body.formats or [])] if kind == "zip" else []
    if kind == "zip":
        invalid = [fmt for fmt in formats if fmt not in _ZIP_FORMATS]
        if invalid or not formats:
            raise ApiError(
                400,
                "INVALID_OPTION",
                "Formatos inválidos para o pacote ZIP.",
                details={"invalid": invalid, "allowed": sorted(_ZIP_FORMATS)},
            )
    else:
        consolidated = (body.consolidated_format or "").lower()
        if consolidated not in _CONSOLIDATED_FORMATS:
            raise ApiError(
                400,
                "INVALID_OPTION",
                "consolidated_format é obrigatório e deve ser 'xlsx' ou 'csv'.",
                details={"allowed": sorted(_CONSOLIDATED_FORMATS)},
            )
    from bundles.models import BundleRequest

    try:
        bundle = _service().create(
            BundleRequest(
                owner_id=user["id"],
                kind=kind,  # type: ignore[arg-type]
                conversion_ids=list(body.conversion_ids or []),
                batch_id=body.batch_id,
                formats=formats,
                consolidated_format=(body.consolidated_format or "xlsx").lower(),
                options=body.options,
                idempotency_key=idempotency_key,
            )
        )
    except BundleError as error:
        raise ApiError(error.status, error.code, error.message, details=error.details) from error
    try:
        if bundle["status"] == "queued":
            bundle = _service().enqueue(bundle["bundle_id"])
    except BundleError as error:
        if error.code in {"NOT_FOUND", "CANCELLED"}:
            raise ApiError(error.status, error.code, error.message) from error
        raise ApiError(error.status, error.code, error.message, details=error.details) from error
    except RuntimeError as error:
        raise ApiError(503, "QUEUE_UNAVAILABLE", str(error)) from error
    return bundle


@router.get("/bundles")
def list_bundles(
    batch_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    user: dict[str, Any] = Depends(current_user),
):
    return _service().list(user["id"], batch_id=batch_id, limit=limit)


@router.get("/bundles/{bundle_id}")
def get_bundle(bundle_id: str, user: dict[str, Any] = Depends(current_user)):
    try:
        return _service().get(user["id"], bundle_id)
    except BundleError as error:
        raise ApiError(error.status, "NOT_FOUND" if error.status == 404 else error.code, error.message) from error


@router.get("/bundles/{bundle_id}/download")
def download_bundle(bundle_id: str, user: dict[str, Any] = Depends(current_user)):
    service = _service()
    try:
        bundle = service.get(user["id"], bundle_id)
    except BundleError as error:
        raise ApiError(error.status, "NOT_FOUND", error.message) from error
    if bundle["status"] != "ready" or not bundle.get("filename"):
        raise ApiError(409, "NOT_READY", "O pacote ainda não está pronto.")
    try:
        stream = get_storage().open_read(_storage_key_of(service, user["id"], bundle_id))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(404, "NOT_FOUND", "O pacote não está mais disponível.") from exc
    filename = bundle["filename"]
    media = _bundle_media_type(filename, bundle.get("mime_type"))
    return StreamingResponse(
        _stream_chunks(stream),
        media_type=media,
        headers={
            "Content-Disposition": content_disposition(filename),
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _storage_key_of(service: BundleService, owner_id: str, bundle_id: str) -> str:
    from models.db import BundleExportRow, get_session_factory
    from sqlalchemy import select

    session = get_session_factory()()
    try:
        row = session.execute(
            select(BundleExportRow.storage_key).where(
                BundleExportRow.bundle_id == bundle_id,
                BundleExportRow.owner_id == owner_id,
            )
        ).scalar_one_or_none()
        if not row:
            raise ApiError(404, "NOT_FOUND", "Pacote não encontrado.")
        return str(row)
    finally:
        session.close()


@router.delete("/bundles/{bundle_id}", status_code=204)
def delete_bundle(bundle_id: str, user: dict[str, Any] = Depends(current_user)):
    try:
        from jobqueue import cancel_bundle

        cancel_bundle(bundle_id)
        _service().delete(user["id"], bundle_id)
    except BundleError as error:
        raise ApiError(error.status, "NOT_FOUND", error.message) from error
    return None
