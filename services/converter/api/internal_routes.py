"""Internal API consumed by the NestJS gateway.

Everything here is guarded by `x-internal-token`.  `/health` is open so a
readiness probe can run before the token is mounted.
"""

from __future__ import annotations

from typing import Any

from fastapi.responses import StreamingResponse
from fastapi import APIRouter, Depends, Header, Query, Response

from api.capabilities import capabilities_payload
from api.deps import ApiError, internal_guard
from api.serialization import content_disposition
from api.knowledge_routes import (
    assistant as assistant_service,
)
from api.knowledge_routes import (
    build_chat_response,
    knowledge_repo,
)
from api.schemas import (
    ChatAttachmentRegisterRequest,
    ChatAttachmentTextRegisterRequest,
    ChatMessageRequest,
    CollectionCreate,
    ConversationCreate,
    EnqueueRequest,
    ExportRequest,
    InternalBundleCreateRequest,
    InternalCollectionDocumentRequest,
    InternalConversationDocumentsUpdate,
)
from api.service import ConversionService, _split_cell_id
from config import settings
from engine.ocr.engines import ocr_capability
from jobqueue import get_queue
from repositories.conversion_repository import ConversionRepository
from storage import get_storage
from bundles.models import _CONSOLIDATED_FORMATS, _ZIP_FORMATS
from bundles.service import BundleError, BundleService
from version import ENGINE_VERSION

router = APIRouter(prefix="/internal/v1", tags=["internal"])
repo = ConversionRepository()


@router.post("/bundles", status_code=202, dependencies=[Depends(internal_guard)])
def internal_create_bundle(
    body: InternalBundleCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    formats = [value.lower() for value in (body.formats or [])] if body.kind == "zip" else []
    if body.kind == "zip":
        invalid = [value for value in formats if value not in _ZIP_FORMATS]
        if not formats or invalid:
            raise ApiError(
                400,
                "INVALID_OPTION",
                "Formatos inválidos para o pacote ZIP.",
                details={"invalid": invalid, "allowed": sorted(_ZIP_FORMATS)},
            )
    elif body.consolidated_format not in _CONSOLIDATED_FORMATS:
        raise ApiError(
            400,
            "INVALID_OPTION",
            "consolidated_format deve ser 'xlsx' ou 'csv'.",
            details={"allowed": sorted(_CONSOLIDATED_FORMATS)},
        )
    service = BundleService()
    try:
        bundle = service.create_authorized(
            owner_id=body.owner_id,
            kind=body.kind,
            items=[item.model_dump() for item in body.items],
            formats=formats,
            consolidated_format=body.consolidated_format,
            options=body.options,
            batch_id=body.batch_id,
            idempotency_key=idempotency_key,
        )
        if bundle["status"] == "queued":
            bundle = service.enqueue(bundle["bundle_id"])
        return bundle
    except BundleError as error:
        raise ApiError(error.status, error.code, error.message, details=error.details) from error
    except RuntimeError as error:
        raise ApiError(503, "QUEUE_UNAVAILABLE", str(error)) from error


@router.get("/bundles", dependencies=[Depends(internal_guard)])
def internal_list_bundles(
    owner_id: str = Header(alias="x-owner-id"),
    batch_id: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    return BundleService().list(owner_id, batch_id=batch_id, limit=limit)


@router.get("/bundles/{bundle_id}", dependencies=[Depends(internal_guard)])
def internal_get_bundle(
    bundle_id: str,
    owner_id: str = Header(alias="x-owner-id"),
) -> dict[str, Any]:
    try:
        return BundleService().get(owner_id, bundle_id)
    except BundleError as error:
        raise ApiError(error.status, error.code, error.message) from error


@router.get("/bundles/{bundle_id}/download", dependencies=[Depends(internal_guard)])
def internal_download_bundle(
    bundle_id: str,
    owner_id: str = Header(alias="x-owner-id"),
):
    service = BundleService()
    try:
        bundle = service.get(owner_id, bundle_id)
    except BundleError as error:
        raise ApiError(error.status, error.code, error.message) from error
    if bundle["status"] != "ready" or not bundle.get("filename"):
        raise ApiError(409, "NOT_READY", "O pacote ainda não está pronto.")
    from models.db import BundleExportRow, get_session_factory

    from sqlalchemy import select as _select

    session = get_session_factory()()
    try:
        key = session.execute(
            _select(BundleExportRow.storage_key).where(
                BundleExportRow.bundle_id == bundle_id,
                BundleExportRow.owner_id == owner_id,
            )
        ).scalar_one_or_none()
    finally:
        session.close()
    if not key:
        raise ApiError(404, "NOT_FOUND", "O pacote não está mais disponível.")
    try:
        stream = get_storage().open_read(str(key))
    except Exception as exc:  # noqa: BLE001
        raise ApiError(404, "NOT_FOUND", "O pacote não está mais disponível.") from exc
    filename = str(bundle["filename"])
    suffix = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    media = {
        "zip": "application/zip",
        "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "csv": "text/csv; charset=utf-8",
    }.get(suffix, "application/octet-stream")
    headers = {
        "Content-Disposition": content_disposition(filename),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
    }
    if bundle.get("size_bytes") is not None:
        headers["Content-Length"] = str(bundle["size_bytes"])
    return StreamingResponse(_stream_bundle(stream), media_type=media, headers=headers)


@router.delete("/bundles/{bundle_id}", status_code=204, dependencies=[Depends(internal_guard)])
def internal_delete_bundle(
    bundle_id: str,
    owner_id: str = Header(alias="x-owner-id"),
) -> Response:
    from jobqueue import cancel_bundle

    try:
        cancel_bundle(bundle_id)
        BundleService().delete(owner_id, bundle_id)
    except BundleError as error:
        raise ApiError(error.status, error.code, error.message) from error
    return Response(status_code=204)


def _stream_bundle(stream):
    try:
        while chunk := stream.read(1024 * 1024):
            yield chunk
    finally:
        stream.close()


@router.get("/health", include_in_schema=True)
def health() -> dict[str, Any]:
    queue = get_queue()
    capability = ocr_capability()
    return {
        "status": "ok",
        "engine_version": ENGINE_VERSION,
        "ocr_enabled": settings.converter_ocr_enabled,
        "ocr_engine": capability.get("selected"),
        "queue": queue.name,
        "queue_status": queue.health(),
        "capabilities": {
            "ocr": bool(capability.get("available")),
            "tables": True,
            "audit": True,
            "preview": True,
            "download": True,
            "forms": True,
            "docling": _has("docling"),
            "camelot": _has("camelot"),
        },
    }


def _has(module: str) -> bool:
    import importlib.util

    return importlib.util.find_spec(module) is not None


@router.post("/jobs/{run_id}/enqueue", status_code=202, dependencies=[Depends(internal_guard)])
def enqueue(run_id: str, body: EnqueueRequest) -> dict[str, Any]:
    if body.run_id != run_id:
        raise ApiError(400, "RUN_MISMATCH", "O run_id do corpo não corresponde ao da rota.")
    if body.origin == "chat_attachment" and any(value is None for value in (
        body.owner_id, body.document_id, body.mime_type, body.size_bytes, body.sha256,
    )):
        raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Metadados do anexo incompletos para a execução.")
    repo.create_run(
        run_id=run_id,
        conversion_id=body.conversion_id,
        engine_version=ENGINE_VERSION,
        config=body.options,
    )
    get_queue().submit(
        run_id,
        {
            "conversion_id": body.conversion_id,
            "storage_key": body.storage_key,
            "filename": body.filename,
            "options": body.options,
            "owner_id": body.owner_id,
            "origin": body.origin,
            "document_id": body.document_id,
            "mime_type": body.mime_type,
            "size_bytes": body.size_bytes,
            "sha256": body.sha256,
            "page_count": body.page_count,
        },
    )
    return {"run_id": run_id, "status": "queued", "queue": get_queue().name}


@router.post("/jobs/{run_id}/cancel", dependencies=[Depends(internal_guard)])
def cancel(run_id: str) -> dict[str, Any]:
    ok = get_queue().cancel(run_id) and repo.cancel_run(run_id)
    return {"run_id": run_id, "cancelled": bool(ok)}


@router.get("/jobs/{run_id}", dependencies=[Depends(internal_guard)])
def job(run_id: str) -> dict[str, Any]:
    data = repo.get_run(run_id)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Execução não encontrada.")
    events = repo.events_since(data["conversion_id"], since=0, limit=100)
    data["events"] = events[-20:]
    return data


@router.get("/jobs/{run_id}/result", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/result", dependencies=[Depends(internal_guard)])
def result(run_id: str) -> dict[str, Any]:
    _assert_run_readable(run_id)
    data = repo.result_summary(run_id)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Resultado não encontrado.")
    return data


@router.get("/jobs/{run_id}/result-summary", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/result-summary", dependencies=[Depends(internal_guard)])
def result_overview(run_id: str) -> dict[str, Any]:
    _assert_run_readable(run_id)
    data = repo.result_overview(run_id)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Resultado não encontrado.")
    return data


@router.get("/jobs/{run_id}/sheets", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/sheets", dependencies=[Depends(internal_guard)])
def sheets(
    run_id: str,
    cursor: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    q: str | None = Query(default=None, max_length=120),
) -> dict[str, Any]:
    data = repo.sheets_page(run_id, cursor=cursor, limit=limit, q=q)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Conversão sem abas geradas.")
    return data


@router.get("/jobs/{run_id}/sheets/{sheet_id}/pages", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/sheets/{sheet_id}/pages", dependencies=[Depends(internal_guard)])
def sheet_pages(
    run_id: str,
    sheet_id: str,
    cursor: int | None = Query(default=None, ge=0),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict[str, Any]:
    data = repo.sheet_source_pages(run_id, sheet_id, cursor=cursor, limit=limit)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Aba não encontrada.")
    return data


@router.get("/jobs/{run_id}/preview", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/preview", dependencies=[Depends(internal_guard)])
def preview(
    run_id: str,
    sheet: str | None = Query(default=None),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    data = repo.preview(run_id, sheet, offset, limit)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Prévia não disponível.")
    return data


@router.get("/jobs/{run_id}/download", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/download", dependencies=[Depends(internal_guard)])
def download(run_id: str):
    """Streams the workbook; the gateway forwards it without buffering."""
    _assert_run_readable(run_id)
    stream = repo.xlsx_stream(run_id)
    if stream is None:
        raise ApiError(409, "NOT_READY", "Arquivo ainda não disponível.")
    from api.serialization import content_disposition

    # BE-09: the workbook name matches the public download (document name).
    name = _document_name_of(run_id) or f"conversao-{run_id}"
    return StreamingResponse(
        iter(lambda: stream.read(1024 * 1024), b""),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={
            "Content-Disposition": content_disposition(f"{name.rsplit('.', 1)[0]}.xlsx"),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/jobs/{run_id}/audit", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit", dependencies=[Depends(internal_guard)])
def audit(run_id: str) -> dict[str, Any]:
    data = repo.audit_summary(run_id)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Auditoria não encontrada.")
    return data


@router.get("/jobs/{run_id}/audit/events", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit/events", dependencies=[Depends(internal_guard)])
def audit_events(
    run_id: str,
    stage: str | None = None,
    event_type: str | None = None,
    severity: str | None = None,
    page: int | None = None,
    since_sequence: int | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    return repo.audit_events(
        run_id,
        stage=stage,
        event_type=event_type,
        severity=severity,
        page=page,
        since_sequence=since_sequence,
        limit=limit,
    )


@router.get("/jobs/{run_id}/pages", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/pages", dependencies=[Depends(internal_guard)])
def pages(run_id: str) -> dict[str, Any]:
    return repo.pages(run_id)


@router.get("/jobs/{run_id}/tables", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/tables", dependencies=[Depends(internal_guard)])
def tables(run_id: str) -> dict[str, Any]:
    return repo.tables(run_id)


@router.get("/jobs/{run_id}/cells/{cell_id:path}", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/cells/{cell_id:path}", dependencies=[Depends(internal_guard)])
def cell_evidence(run_id: str, cell_id: str) -> dict[str, Any]:
    sheet, cell = _split_cell_id(cell_id)
    data = repo.cells(run_id, sheet=sheet, cell=cell, limit=1)
    if not data["items"]:
        raise ApiError(404, "NOT_FOUND", f"Célula {cell_id} não encontrada.")
    return data["items"][0]


@router.get("/jobs/{run_id}/audit/pages/{page}", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit/pages/{page}", dependencies=[Depends(internal_guard)])
def audit_page(run_id: str, page: int) -> dict[str, Any]:
    data = repo.page_audit(run_id, page)
    if data is None:
        raise ApiError(404, "NOT_FOUND", f"Página {page} não encontrada.")
    return data


@router.get("/jobs/{run_id}/audit/cells", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit/cells", dependencies=[Depends(internal_guard)])
def audit_cells(
    run_id: str,
    sheet: str | None = None,
    cell: str | None = None,
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    return repo.cells(run_id, sheet=sheet, cell=cell, limit=limit)


@router.get("/jobs/{run_id}/audit/issues", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit/issues", dependencies=[Depends(internal_guard)])
def audit_issues(run_id: str, severity: str | None = None) -> dict[str, Any]:
    return repo.issues(run_id, severity)


@router.get("/jobs/{run_id}/audit/export", dependencies=[Depends(internal_guard)])
@router.get("/runs/{run_id}/audit/export", dependencies=[Depends(internal_guard)])
def audit_export(run_id: str, format: str = Query(default="json", pattern="^(json|txt)$")) -> Response:
    data, media, filename = repo.export(run_id, format)
    return Response(content=data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename}"'})


@router.get("/conversions/{conversion_id}/run", dependencies=[Depends(internal_guard)])
def run_for_conversion(conversion_id: str) -> dict[str, Any]:
    data = repo.get_run_by_conversion(conversion_id)
    if data is None:
        raise ApiError(404, "NOT_FOUND", "Nenhuma execução para esta conversão.")
    return data


# --------------------------------------------------------------------------- #
# Gateway parity: capabilities, artifacts and text by run id
# --------------------------------------------------------------------------- #

_service = ConversionService()


@router.get("/capabilities", dependencies=[Depends(internal_guard)])
def internal_capabilities() -> dict[str, Any]:
    return capabilities_payload()


_RUN_TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


def _run_or_404(run_id: str) -> dict[str, Any]:
    run = repo.get_run(run_id)
    if run is None:
        raise ApiError(404, "NOT_FOUND", "Execução não encontrada.")
    return run


def _assert_run_readable(run_id: str) -> dict[str, Any]:
    """P6-D1: result-level data only leaves the engine for a terminal,
    publishable run (BE-02/BE-03 parity with the public routes)."""
    run = _run_or_404(run_id)
    if run["status"] not in _RUN_TERMINAL:
        raise ApiError(
            409,
            "NOT_READY",
            "A execução ainda não foi concluída.",
            details={"status": run["status"]},
        )
    publication = (run.get("stats") or {}).get("publication_status")
    if publication == "quarantined":
        raise ApiError(
            409,
            "ARTIFACT_QUARANTINED",
            "O artefato foi reprovado por uma falha fatal de integridade e não pode ser baixado.",
            details={"publication_status": publication},
        )
    return run


def _document_name_of(run_id: str) -> str | None:
    run = repo.get_run(run_id) or {}
    conversion_id = run.get("conversion_id")
    if not conversion_id:
        return None
    return repo.document_name_for_conversion(conversion_id)


@router.get("/runs/{run_id}/fields", dependencies=[Depends(internal_guard)])
def internal_fields_preview(
    run_id: str,
    layout: str = Query(default="wide"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    _assert_run_readable(run_id)
    return _service.fields_preview_by_run(
        run_id=run_id, layout=layout, offset=offset, limit=limit
    )


@router.get("/runs/{run_id}/exports", dependencies=[Depends(internal_guard)])
def internal_exports(run_id: str) -> dict[str, Any]:
    _assert_run_readable(run_id)
    items = repo.exports(run_id)
    run = repo.get_run(run_id) or {}
    conversion_id = run.get("conversion_id")
    for item in items:
        item["download_url"] = (
            f"/api/v1/conversions/{conversion_id}/exports/{item['export_id']}/download"
            if item.get("publication_status") == "approved" and conversion_id
            else None
        )
    return {"items": items, "total": len(items)}


@router.post("/runs/{run_id}/exports", status_code=201, dependencies=[Depends(internal_guard)])
def internal_create_export(run_id: str, body: ExportRequest) -> dict[str, Any]:
    _assert_run_readable(run_id)
    return _service.create_export_for_run(run_id, body.format, body.options)


@router.get("/runs/{run_id}/exports/{export_id}/download", dependencies=[Depends(internal_guard)])
def internal_download_export(run_id: str, export_id: str) -> Response:
    _assert_run_readable(run_id)
    meta = repo.export_by_id(run_id, export_id)
    if meta is None:
        raise ApiError(404, "NOT_FOUND", "Exportação não encontrada.")
    if meta["publication_status"] != "approved":
        raise ApiError(409, "ARTIFACT_QUARANTINED", "Artefato em quarentena.")
    data = get_storage().get_bytes(meta["storage_key"])
    if meta.get("sha256") and __import__("hashlib").sha256(data).hexdigest() != meta["sha256"]:
        raise ApiError(409, "ARTIFACT_HASH_MISMATCH", "O hash registrado não confere.")
    from api.serialization import content_disposition

    return Response(
        content=data,
        media_type=meta["mime_type"],
        headers={"Content-Disposition": content_disposition(meta["filename"])},
    )


@router.get("/runs/{run_id}/text", dependencies=[Depends(internal_guard)])
def internal_text(
    run_id: str,
    page: int | None = Query(default=None, ge=1),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50_000, ge=1, le=200_000),
) -> dict[str, Any]:
    _assert_run_readable(run_id)
    return _service.text_for_run(run_id, page=page, offset=offset, limit=limit)


# --------------------------------------------------------------------------- #
# Gateway parity: knowledge base and assistant
# --------------------------------------------------------------------------- #


@router.get("/knowledge/collections", dependencies=[Depends(internal_guard)])
def internal_collections(owner: str = Header(alias="x-owner-id")) -> dict[str, Any]:
    items = knowledge_repo.list_collections(owner)
    return {"items": items, "total": len(items)}


@router.post(
    "/knowledge/collections", status_code=201, dependencies=[Depends(internal_guard)]
)
def internal_create_collection(
    body: CollectionCreate, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    return knowledge_repo.create_collection(
        owner_id=owner, name=body.name, description=body.description, scope=body.scope
    )


@router.delete(
    "/knowledge/collections/{collection_id}",
    status_code=204,
    dependencies=[Depends(internal_guard)],
)
def internal_delete_collection(
    collection_id: str, owner: str = Header(alias="x-owner-id")
) -> Response:
    if not knowledge_repo.delete_collection(owner, collection_id):
        raise ApiError(404, "NOT_FOUND", "Coleção não encontrada.")
    return Response(status_code=204)


@router.get(
    "/knowledge/collections/{collection_id}/documents",
    dependencies=[Depends(internal_guard)],
)
def internal_list_collection_documents(
    collection_id: str, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    try:
        return {"items": knowledge_repo.list_documents(owner, collection_id)}
    except LookupError as error:
        raise ApiError(404, "NOT_FOUND", str(error)) from error


@router.post(
    "/knowledge/collections/{collection_id}/documents",
    status_code=201,
    dependencies=[Depends(internal_guard)],
)
def internal_add_collection_document(
    collection_id: str,
    body: InternalCollectionDocumentRequest,
    owner: str = Header(alias="x-owner-id"),
) -> dict[str, Any]:
    try:
        return knowledge_repo.add_member(
            owner_id=owner,
            collection_id=collection_id,
            conversion_id=body.conversion_id,
            run_id=body.run_id,
        )
    except LookupError as error:
        raise ApiError(404, "NOT_FOUND", str(error)) from error


@router.delete(
    "/knowledge/collections/{collection_id}/documents/{conversion_id}",
    status_code=204,
    dependencies=[Depends(internal_guard)],
)
def internal_remove_collection_document(
    collection_id: str,
    conversion_id: str,
    owner: str = Header(alias="x-owner-id"),
) -> Response:
    if not knowledge_repo.remove_member(owner, collection_id, conversion_id):
        raise ApiError(404, "NOT_FOUND", "Documento não encontrado na coleção.")
    return Response(status_code=204)


@router.post(
    "/automation/validate-import",
    dependencies=[Depends(internal_guard)],
)
def internal_validate_import(body: dict[str, Any]) -> dict[str, Any]:
    """Gateway-side admission check for a manual or scheduled import.

    The gateway confirms that the persisted import exists for the owner and,
    when the submission comes from an occurrence, that the linkage exists.
    """
    from models.db import AutomationRunRow, SourceImportRow, get_session_factory
    from sqlalchemy import select as _select

    owner_id = str(body.get("owner_id") or "").strip()
    import_id = str(body.get("import_id") or "").strip()
    schedule_run_id = body.get("schedule_run_id")
    if not (owner_id and import_id):
        raise ApiError(400, "INVALID_PAYLOAD", "owner_id e import_id são obrigatórios.")
    session = get_session_factory()()
    try:
        record = session.execute(
            _select(SourceImportRow).where(
                SourceImportRow.id == import_id, SourceImportRow.owner_id == owner_id
            )
        ).scalar_one_or_none()
        if record is None:
            return {"valid": False, "code": "IMPORT_NOT_FOUND"}
        if schedule_run_id:
            run = session.execute(
                _select(AutomationRunRow).where(
                    AutomationRunRow.id == str(schedule_run_id),
                    AutomationRunRow.owner_id == owner_id,
                )
            ).scalar_one_or_none()
            if run is None or run.import_id not in (None, import_id):
                return {"valid": False, "code": "RUN_LINK_INVALID"}
        return {"valid": True, "code": None, "source_id": record.source_id}
    finally:
        session.close()


@router.get("/models/status", dependencies=[Depends(internal_guard)])
def internal_model_status() -> dict[str, Any]:
    return assistant_service.status()


@router.post("/models/diagnostics", dependencies=[Depends(internal_guard)])
def internal_model_diagnostics(body: dict[str, Any]) -> dict[str, Any]:
    """Desktop configuration screen: probe OCR and LLM independently.

    Nothing is downloaded and the running profile is never switched by a
    probe — applying a profile is a separate, guarded operation.
    """
    from assistant.diagnostics import test_model_profile

    draft = body.get("draft") if isinstance(body, dict) else None
    if not isinstance(draft, dict):
        raise ApiError(400, "INVALID_PAYLOAD", "draft é obrigatório.")
    return test_model_profile(draft)


@router.get("/models/digest", dependencies=[Depends(internal_guard)])
def internal_model_digest(model: str, host: str = "127.0.0.1", port: int = 11434) -> dict[str, Any]:
    """Digest of the tag in use, for checkpoint fingerprints (T13)."""
    if host not in {"127.0.0.1", "localhost", "::1"}:
        raise ApiError(
            400,
            "ENDPOINT_NOT_LOOPBACK",
            "O diagnóstico de modelos aceita apenas endpoints de loopback.",
        )
    base = f"http://{host}:{int(port)}".rstrip("/")
    try:
        import httpx

        with httpx.Client(timeout=5.0) as client:
            response = client.get(f"{base}/api/tags")
            response.raise_for_status()
            for item in response.json().get("models") or []:
                if str(item.get("name")) == model:
                    return {
                        "model": model,
                        "digest": item.get("digest"),
                        "size": item.get("size"),
                        "modified_at": item.get("modified_at"),
                    }
    except Exception as exc:  # noqa: BLE001
        return {"model": model, "digest": None, "error": str(exc)}
    return {"model": model, "digest": None, "error": "tag não encontrada"}


@router.get("/automation/status", dependencies=[Depends(internal_guard)])
def internal_automation_status() -> dict[str, Any]:
    """Runtime flags for the desktop tray/diagnostics panel."""
    from automation.repository import AutomationRepository
    from models.db import get_session_factory
    session = get_session_factory()()
    try:
        paused = AutomationRepository().is_paused(session)
    finally:
        session.close()
    return {
        "executor_enabled": bool(getattr(settings, "automation_executor_enabled", False)),
        "runtime_mode": settings.runtime_mode,
        "source_imports": bool(getattr(settings, "source_imports_enabled", True)),
        "spreadsheet_input": bool(getattr(settings, "spreadsheet_input_enabled", True)),
        "paused": paused,
    }


@router.get("/runtime/activity", dependencies=[Depends(internal_guard)])
def runtime_activity() -> dict[str, Any]:
    """Non-terminal work counted from existing tables.

    The desktop host reads this before a profile apply restarts the backend:
    anything non-zero means the restart is deferred (or forced by the operator).
    Read-only; no state is changed.
    """
    from sqlalchemy import func, select

    from automation.models import AutomationRunRow
    from models.db import EngineJobRow, get_session_factory
    from sources.models import SourceImportRow
    from sources.types import IMPORT_TERMINAL_STATUSES

    session = get_session_factory()()
    try:

        def count(model, *conditions) -> int:
            stmt = select(func.count()).select_from(model).where(*conditions)
            return int(session.execute(stmt).scalar_one() or 0)

        queued = count(EngineJobRow, EngineJobRow.state == "queued")
        running = count(EngineJobRow, EngineJobRow.state.in_(("leased", "running")))
        waiting_children = count(AutomationRunRow, AutomationRunRow.state == "waiting_children")
        automation_running = count(
            AutomationRunRow, AutomationRunRow.state.in_(("running", "cancelling"))
        )
        active_imports = count(
            SourceImportRow, SourceImportRow.status.notin_(tuple(IMPORT_TERMINAL_STATUSES))
        )
    finally:
        session.close()

    counts = {
        "queued": queued,
        "running": running,
        "waiting_children": waiting_children,
        "automation_running": automation_running,
        "active_imports": active_imports,
    }
    return {**counts, "total": sum(counts.values())}


@router.post("/automation/pause", dependencies=[Depends(internal_guard)])
def internal_automation_pause(
) -> dict[str, Any]:
    """Pause all new calendar occurrences; active runs finish normally."""
    from automation.repository import AutomationRepository
    from models.db import get_session_factory

    session = get_session_factory()()
    try:
        AutomationRepository().set_paused(session, True)
        session.commit()
        return {"paused": True}
    finally:
        session.close()


@router.post("/automation/resume", dependencies=[Depends(internal_guard)])
def internal_automation_resume() -> dict[str, Any]:
    from automation.repository import AutomationRepository
    from models.db import get_session_factory
    session = get_session_factory()()
    try:
        AutomationRepository().set_paused(session, False)
        session.commit()
        return {"paused": False}
    finally:
        session.close()


@router.get("/chat/conversations", dependencies=[Depends(internal_guard)])
def internal_conversations(owner: str = Header(alias="x-owner-id")) -> dict[str, Any]:
    items = assistant_service.list_conversations(owner)
    return {"items": items, "total": len(items)}


@router.post(
    "/chat/conversations", status_code=201, dependencies=[Depends(internal_guard)]
)
def internal_create_conversation(
    body: ConversationCreate, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    return assistant_service.create_conversation(
        owner_id=owner,
        title=body.title,
        collection_id=body.collection_id,
        document_id=body.document_id,
        run_id=body.run_id,
    )


@router.get("/chat/conversations/{conversation_id}", dependencies=[Depends(internal_guard)])
def internal_get_conversation(
    conversation_id: str, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    conversation = assistant_service.get_conversation(owner, conversation_id)
    if conversation is None:
        raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
    return conversation


@router.delete(
    "/chat/conversations/{conversation_id}",
    status_code=204,
    dependencies=[Depends(internal_guard)],
)
def internal_delete_conversation(
    conversation_id: str, owner: str = Header(alias="x-owner-id")
) -> Response:
    if not assistant_service.delete_conversation(owner, conversation_id):
        raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
    return Response(status_code=204)


@router.get(
    "/chat/conversations/{conversation_id}/attachments",
    dependencies=[Depends(internal_guard)],
)
def internal_list_chat_attachments(
    conversation_id: str, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    from assistant.attachments import AssistantAttachmentService

    return {"items": AssistantAttachmentService().list(owner, conversation_id)}


@router.delete(
    "/chat/conversations/{conversation_id}/attachments/{attachment_id}",
    status_code=204,
    dependencies=[Depends(internal_guard)],
)
def internal_remove_chat_attachment(
    conversation_id: str,
    attachment_id: str,
    owner: str = Header(alias="x-owner-id"),
) -> Response:
    from assistant.attachments import AssistantAttachmentService

    if not AssistantAttachmentService().remove(owner, conversation_id, attachment_id):
        raise ApiError(404, "NOT_FOUND", "Anexo não encontrado.")
    return Response(status_code=204)


@router.post(
    "/chat/conversations/{conversation_id}/attachments/{attachment_id}/retry",
    dependencies=[Depends(internal_guard)],
)
def internal_retry_chat_attachment(
    conversation_id: str,
    attachment_id: str,
    owner: str = Header(alias="x-owner-id"),
) -> dict[str, Any]:
    from assistant.attachments import AssistantAttachmentService

    return AssistantAttachmentService().retry(owner, conversation_id, attachment_id)


@router.get(
    "/chat/conversations/{conversation_id}/documents",
    dependencies=[Depends(internal_guard)],
)
def internal_get_conversation_documents(
    conversation_id: str, owner: str = Header(alias="x-owner-id")
) -> dict[str, Any]:
    if assistant_service.get_conversation(owner, conversation_id) is None:
        raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
    return {"items": knowledge_repo.conversation_documents(owner, conversation_id)}


@router.put(
    "/chat/conversations/{conversation_id}/documents",
    dependencies=[Depends(internal_guard)],
)
def internal_put_conversation_documents(
    conversation_id: str,
    body: InternalConversationDocumentsUpdate,
    owner: str = Header(alias="x-owner-id"),
) -> dict[str, Any]:
    if assistant_service.get_conversation(owner, conversation_id) is None:
        raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
    expected_runs = {item.conversion_id: item.run_id for item in body.documents}
    try:
        items = knowledge_repo.set_conversation_documents(
            owner_id=owner,
            conversation_id=conversation_id,
            conversion_ids=list(expected_runs),
            collection_ids=[],
            expected_runs=expected_runs,
        )
    except LookupError as error:
        raise ApiError(404, "NOT_FOUND", str(error)) from error
    return {"items": items}


@router.post(
    "/chat/conversations/{conversation_id}/messages",
    dependencies=[Depends(internal_guard)],
)
def internal_chat(
    conversation_id: str,
    body: ChatMessageRequest,
    owner: str = Header(alias="x-owner-id"),
):
    return build_chat_response(
        owner_id=owner, conversation_id=conversation_id, body=body
    )


@router.post(
    "/chat/conversations/{conversation_id}/attachments/register",
    dependencies=[Depends(internal_guard)],
)
def internal_register_chat_attachment(
    conversation_id: str,
    body: ChatAttachmentRegisterRequest,
):
    from assistant.attachments import AssistantAttachmentService

    return AssistantAttachmentService().register_conversion(
        owner_id=body.owner_id,
        conversation_id=conversation_id,
        conversion_id=body.conversion_id,
        run_id=body.run_id,
        metadata=(
            body.model_dump(exclude={"owner_id", "conversion_id", "run_id"}, exclude_none=True)
            if body.origin is not None or body.document_id is not None
            else None
        ),
    )


@router.post(
    "/chat/conversations/{conversation_id}/attachments/text",
    dependencies=[Depends(internal_guard)],
)
def internal_register_chat_text_attachment(
    conversation_id: str,
    body: ChatAttachmentTextRegisterRequest,
):
    from assistant.attachments import AssistantAttachmentService

    items = AssistantAttachmentService().upload(
        owner_id=body.owner_id,
        conversation_id=conversation_id,
        files=[(body.filename, body.text.encode("utf-8"))],
    )
    return items[0]


__all__ = ["router"]
