"""Chat attachment admission, ownership, conversion tracking and text plans."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from api.deps import ApiError
from api.service import ConversionService
from config import settings
from models.db import (ChatAttachmentRow, ConversationDocumentRow, ConversationRow,
    EngineJobRow, PublicConversionRow, PublicDocumentRow, Run, get_session_factory)
from storage import get_storage

MAX_FILES_PER_MESSAGE = 10
MAX_FILES_PER_CONVERSATION = 30
TEXT_EXTENSIONS = {"txt", "md", "csv", "json"}
IMAGE_EXTENSIONS = {"png", "jpg", "jpeg", "webp", "tif", "tiff"}
ALLOWED_EXTENSIONS = TEXT_EXTENSIONS | IMAGE_EXTENSIONS | {"pdf", "xlsx"}


def _now(): return datetime.now(UTC)


class AssistantAttachmentService:
    def __init__(self, conversion_service: ConversionService | None = None):
        self.conversions = conversion_service or ConversionService()

    def upload(self, *, owner_id: str, conversation_id: str, files: list[tuple[str, bytes]]) -> list[dict[str, Any]]:
        if not 1 <= len(files) <= MAX_FILES_PER_MESSAGE:
            raise ApiError(400, "ATTACHMENT_COUNT", "Envie de 1 a 10 arquivos por mensagem.")
        session = get_session_factory()()
        try:
            conversation = session.get(ConversationRow, conversation_id)
            if conversation is None or conversation.owner_id != owner_id or conversation.deleted_at is not None:
                raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
            current = session.execute(select(func.count()).select_from(ChatAttachmentRow).where(
                ChatAttachmentRow.conversation_id == conversation_id, ChatAttachmentRow.owner_id == owner_id,
                ChatAttachmentRow.removed_at.is_(None))).scalar() or 0
            if current + len(files) > MAX_FILES_PER_CONVERSATION:
                raise ApiError(400, "ATTACHMENT_CONVERSATION_LIMIT", "A conversa aceita até 30 anexos.")
        finally:
            session.close()
        output = []
        for filename, data in files:
            output.append(self._upload_one(owner_id, conversation_id, filename, data))
        return output

    def register_conversion(self, *, owner_id: str, conversation_id: str,
                            conversion_id: str, run_id: str,
                            metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        """Bind a gateway-created chat conversion after verifying all ownership links."""
        if metadata is not None:
            session = get_session_factory()()
            try:
                conversation = session.get(ConversationRow, conversation_id)
                if (conversation is None or conversation.owner_id != owner_id
                        or conversation.deleted_at is not None):
                    raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
            finally:
                session.close()
            self._sync_gateway_metadata(
                owner_id=owner_id,
                conversion_id=conversion_id,
                run_id=run_id,
                metadata=metadata,
            )
        session = get_session_factory()()
        try:
            conversation = session.get(ConversationRow, conversation_id)
            if conversation is None or conversation.owner_id != owner_id or conversation.deleted_at is not None:
                raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
            conversion = session.execute(select(PublicConversionRow).where(
                PublicConversionRow.id == conversion_id,
                PublicConversionRow.owner_id == owner_id,
                PublicConversionRow.deleted_at.is_(None),
            )).scalar_one_or_none()
            run = session.get(Run, run_id)
            if (conversion is None or conversion.origin != "chat_attachment"
                    or conversion.active_run_id != run_id or run is None
                    or run.conversion_id != conversion_id):
                raise ApiError(404, "NOT_FOUND", "Conversão/anexo não encontrado.")
            document = session.execute(select(PublicDocumentRow).where(
                PublicDocumentRow.id == conversion.document_id,
                PublicDocumentRow.owner_id == owner_id,
            )).scalar_one_or_none()
            if document is None:
                raise ApiError(404, "NOT_FOUND", "Documento não encontrado.")
            existing = session.execute(select(ChatAttachmentRow).where(
                ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.owner_id == owner_id,
                ChatAttachmentRow.conversion_id == conversion_id,
                ChatAttachmentRow.removed_at.is_(None),
            )).scalar_one_or_none()
            if existing:
                desired_status = (
                    "ready" if conversion.status in {"completed", "completed_with_warnings"}
                    else "failed" if conversion.status in {"failed", "cancelled"}
                    else "converting"
                )
                existing.status = desired_status
                existing.error_code = conversion.error_code if desired_status == "failed" else None
                existing.updated_at = _now()
                active_document = session.execute(select(ConversationDocumentRow).where(
                    ConversationDocumentRow.owner_id == owner_id,
                    ConversationDocumentRow.conversation_id == conversation_id,
                    ConversationDocumentRow.attachment_id == existing.id,
                    ConversationDocumentRow.removed_at.is_(None),
                )).scalar_one_or_none()
                if desired_status == "ready":
                    if active_document is None:
                        active_document = ConversationDocumentRow(
                            id=f"cd_{uuid.uuid4().hex}", conversation_id=conversation_id,
                            owner_id=owner_id, conversion_id=conversion_id, run_id=run_id,
                            document_id=conversion.document_id, attachment_id=existing.id,
                            source="attachment", label=existing.filename,
                        )
                        session.add(active_document)
                    else:
                        active_document.conversion_id = conversion_id
                        active_document.run_id = run_id
                        active_document.document_id = conversion.document_id
                elif active_document is not None:
                    active_document.removed_at = _now()
                session.commit()
                return self._dict(existing)
            name = PurePosixPath(document.filename.replace("\\", "/")).name
            ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
            kind = "pdf" if ext == "pdf" else "image" if ext in IMAGE_EXTENSIONS else "spreadsheet" if ext == "xlsx" else None
            if kind is None:
                raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Tipo de arquivo não aceito no chat.")
            ready = conversion.status in {"completed", "completed_with_warnings"}
            failed = conversion.status in {"failed", "cancelled"}
            row = ChatAttachmentRow(
                id=f"att_{uuid.uuid4().hex}", conversation_id=conversation_id, owner_id=owner_id,
                filename=name[:512], mime_type=document.mime_type, size_bytes=document.size_bytes,
                sha256=document.sha256, kind=kind, storage_key=document.storage_key,
                conversion_id=conversion_id,
                status="ready" if ready else "failed" if failed else "converting",
                error_code=conversion.error_code if failed else None,
            )
            session.add(row)
            if ready:
                session.flush()
                session.add(ConversationDocumentRow(
                    id=f"cd_{uuid.uuid4().hex}", conversation_id=conversation_id, owner_id=owner_id,
                    conversion_id=conversion_id, run_id=run_id, document_id=document.id,
                    attachment_id=row.id, source="attachment", label=name,
                ))
            session.commit()
            return self._dict(row)
        finally:
            session.close()

    @staticmethod
    def _sync_gateway_metadata(*, owner_id: str, conversion_id: str,
                               run_id: str, metadata: dict[str, Any]) -> None:
        """Materialize Nest-verified identity after matching the engine job.

        The caller is the internal-token protected Nest gateway. We still bind
        every supplied identity field to the persisted Run and immutable engine
        job payload before creating the Python-side rows.
        """
        required = ("origin", "document_id", "filename", "mime_type", "size_bytes",
                    "sha256", "storage_key")
        if any(not metadata.get(key) for key in required) or metadata.get("origin") != "chat_attachment":
            raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Metadados do anexo incompletos.")
        filename = PurePosixPath(str(metadata["filename"]).replace("\\", "/")).name
        if filename != metadata["filename"]:
            raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Nome de arquivo inválido.")
        sha256 = str(metadata["sha256"]).lower()
        if len(sha256) != 64 or any(char not in "0123456789abcdef" for char in sha256):
            raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Hash do documento inválido.")
        try:
            size_bytes = int(metadata["size_bytes"])
        except (TypeError, ValueError) as error:
            raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Tamanho do documento inválido.") from error
        if size_bytes <= 0:
            raise ApiError(400, "INVALID_ATTACHMENT_METADATA", "Tamanho do documento inválido.")

        session = get_session_factory()()
        try:
            run = session.get(Run, run_id)
            if run is None or run.conversion_id != conversion_id:
                raise ApiError(404, "NOT_FOUND", "Execução/conversão não encontrada.")
            job = session.execute(select(EngineJobRow).where(
                EngineJobRow.run_id == run_id,
                EngineJobRow.unit_key == "document",
                EngineJobRow.job_type == "conversion",
            )).scalar_one_or_none()
            if job is None:
                raise ApiError(409, "CONVERSION_ENQUEUE_PENDING", "Aguardando a execução entrar na fila.")
            try:
                payload = json.loads(job.payload_ref or "")
            except (TypeError, ValueError) as error:
                raise ApiError(409, "CONVERSION_JOB_INVALID", "A execução não tem metadados verificáveis.") from error
            if (payload.get("conversion_id") != conversion_id
                    or payload.get("filename") != filename
                    or payload.get("storage_key") != metadata["storage_key"]
                    or payload.get("owner_id") != owner_id
                    or payload.get("origin") != "chat_attachment"
                    or payload.get("document_id") != metadata["document_id"]
                    or payload.get("mime_type") != metadata["mime_type"]
                    or payload.get("size_bytes") != size_bytes
                    or str(payload.get("sha256") or "").lower() != sha256
                    or payload.get("page_count") != metadata.get("page_count")):
                raise ApiError(409, "CONVERSION_JOB_MISMATCH", "Os metadados não correspondem à execução.")

            document = session.get(PublicDocumentRow, str(metadata["document_id"]))
            if document is not None:
                document_matches = (
                    document.owner_id == owner_id
                    and document.filename == filename
                    and document.mime_type == metadata["mime_type"]
                    and int(document.size_bytes) == size_bytes
                    and document.sha256.lower() == sha256
                    and document.storage_key == metadata["storage_key"]
                )
                if not document_matches:
                    raise ApiError(409, "DOCUMENT_METADATA_CONFLICT", "O documento já está associado a outros metadados.")
            else:
                document = PublicDocumentRow(
                    id=str(metadata["document_id"]),
                    filename=filename,
                    mime_type=str(metadata["mime_type"]),
                    size_bytes=size_bytes,
                    sha256=sha256,
                    storage_key=str(metadata["storage_key"]),
                    page_count=metadata.get("page_count"),
                    owner_id=owner_id,
                )
                session.add(document)
                session.flush()

            conversion = session.get(PublicConversionRow, conversion_id)
            run_status = run.status if run.status in {"completed", "completed_with_warnings", "failed", "cancelled"} else run.status
            if conversion is not None:
                if conversion.active_run_id != run_id:
                    previous_run = session.get(Run, conversion.active_run_id) if conversion.active_run_id else None
                    previous_created = previous_run.created_at if previous_run else None
                    current_created = run.created_at
                    if previous_created is not None and previous_created.tzinfo is None:
                        previous_created = previous_created.replace(tzinfo=UTC)
                    if current_created is not None and current_created.tzinfo is None:
                        current_created = current_created.replace(tzinfo=UTC)
                    newer_run = bool(
                        previous_run
                        and (
                            run.attempt > previous_run.attempt
                            or (
                                run.attempt == previous_run.attempt
                                and current_created is not None
                                and previous_created is not None
                                and current_created > previous_created
                            )
                        )
                    )
                    if (previous_run is None
                            or previous_run.status not in {"failed", "cancelled"}
                            or not newer_run):
                        raise ApiError(409, "CONVERSION_METADATA_CONFLICT", "A conversão já está associada a outra execução.")
                    conversion.active_run_id = run_id
                if (conversion.owner_id != owner_id
                        or conversion.document_id != document.id
                        or conversion.origin != "chat_attachment"
                        or conversion.active_run_id != run_id):
                    raise ApiError(409, "CONVERSION_METADATA_CONFLICT", "A conversão já está associada a outra execução.")
                conversion.status = run_status
                conversion.quality = run.quality
                conversion.progress = run.progress
                conversion.stage = run.stage
                conversion.error_code = run.error_code
                conversion.error_message = run.error_message
                conversion.stats_json = run.stats_json
                conversion.validation_json = run.validation_json
            else:
                session.add(PublicConversionRow(
                    id=conversion_id,
                    document_id=document.id,
                    owner_id=owner_id,
                    status=run_status,
                    quality=run.quality,
                    progress=run.progress,
                    stage=run.stage,
                    active_run_id=run_id,
                    origin="chat_attachment",
                    error_code=run.error_code,
                    error_message=run.error_message,
                    stats_json=run.stats_json,
                    validation_json=run.validation_json,
                ))
            try:
                session.commit()
            except IntegrityError as error:
                session.rollback()
                # Concurrent duplicate registration is safe only when the
                # winning transaction wrote the identical owner/document/run.
                doc = session.get(PublicDocumentRow, str(metadata["document_id"]))
                conv = session.get(PublicConversionRow, conversion_id)
                if (doc is None or conv is None or doc.owner_id != owner_id
                        or doc.storage_key != metadata["storage_key"]
                        or doc.sha256.lower() != sha256 or conv.owner_id != owner_id
                        or conv.document_id != str(metadata["document_id"])
                        or conv.active_run_id != run_id or conv.origin != "chat_attachment"):
                    raise ApiError(409, "CONVERSION_METADATA_CONFLICT", "A conversão já está associada a outros metadados.") from error
        finally:
            session.close()

    def _upload_one(self, owner_id: str, conversation_id: str, filename: str, data: bytes) -> dict[str, Any]:
        if not data:
            raise ApiError(400, "INVALID_FILE", "O arquivo enviado está vazio.")
        if len(data) > settings.upload_max_bytes:
            raise ApiError(413, "FILE_TOO_LARGE", "O anexo excede o limite de 50 MiB.")
        name = PurePosixPath(filename.replace("\\", "/")).name
        ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
        if ext not in ALLOWED_EXTENSIONS:
            raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Tipo de arquivo não aceito no chat.")
        digest = hashlib.sha256(data).hexdigest()
        session = get_session_factory()()
        try:
            duplicate = session.execute(select(ChatAttachmentRow).where(
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.sha256 == digest, ChatAttachmentRow.removed_at.is_(None))).scalar_one_or_none()
            if duplicate:
                return self._dict(duplicate)
        finally:
            session.close()

        kind, mime_type, text_payload = self._classify(name, ext, data)
        key = f"chat-attachments/{owner_id}/{conversation_id}/{digest}/{name}"
        get_storage().put_bytes(key, data, mime_type)
        attachment = ChatAttachmentRow(id=f"att_{uuid.uuid4().hex}", conversation_id=conversation_id,
            owner_id=owner_id, filename=name[:512], mime_type=mime_type, size_bytes=len(data),
            sha256=digest, kind=kind, storage_key=key, status="uploading")
        session = get_session_factory()()
        try:
            session.add(attachment); session.commit()
        finally:
            session.close()

        if text_payload is not None:
            text_key = f"chat-attachments/{owner_id}/{conversation_id}/{digest}/text-plan.json"
            get_storage().put_bytes(text_key, json.dumps(text_payload, ensure_ascii=False).encode(), "application/json")
            self._set_ready(attachment.id, text_key=text_key)
        else:
            try:
                result = self.conversions.create(data=data, filename=name, owner_id=owner_id,
                    idempotency_key=f"chat:{attachment.id}", origin="chat_attachment")
                self._set_conversion(attachment.id, result["conversion_id"])
            except ApiError as exc:
                self._set_failed(attachment.id, exc.detail.get("error", {}).get("code", "CONVERSION_FAILED"))
                raise
        return self.get(owner_id, conversation_id, attachment.id) or {"attachment_id": attachment.id, "filename": name, "status": "failed"}

    @staticmethod
    def _classify(filename: str, ext: str, data: bytes):
        if ext in TEXT_EXTENSIONS:
            if b"\x00" in data:
                raise ApiError(415, "UNSUPPORTED_MEDIA_TYPE", "Arquivo de texto inválido.")
            try: text = data.decode("utf-8-sig")
            except UnicodeDecodeError: text = data.decode("cp1252")
            pages = {n + 1: text for n, text in enumerate(text.split("\f"))}
            return "text", {"txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "json": "application/json"}[ext], {"source_name": filename, "pages": pages}
        from ingestion.registry import probe_input_bytes
        probe = probe_input_bytes(data, filename)
        expected = "pdf" if ext == "pdf" else "image" if ext in IMAGE_EXTENSIONS else "spreadsheet"
        if probe.kind != expected or not probe.supported:
            status = 415 if probe.kind == "unknown" or not probe.supported else 400
            raise ApiError(status, "UNSUPPORTED_MEDIA_TYPE", "Assinatura do arquivo não corresponde ao tipo declarado.")
        return expected, probe.mime_type or "application/octet-stream", None

    def list(self, owner_id: str, conversation_id: str) -> list[dict[str, Any]]:
        session = get_session_factory()()
        try:
            conversation = session.get(ConversationRow, conversation_id)
            if conversation is None or conversation.owner_id != owner_id or conversation.deleted_at is not None:
                raise ApiError(404, "NOT_FOUND", "Conversa não encontrada.")
            rows = session.execute(select(ChatAttachmentRow).where(
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.removed_at.is_(None)).order_by(ChatAttachmentRow.created_at)).scalars().all()
            ids = [row.id for row in rows]
        finally: session.close()
        return [self.get(owner_id, conversation_id, aid) for aid in ids]

    def get(self, owner_id: str, conversation_id: str, attachment_id: str) -> dict[str, Any] | None:
        session = get_session_factory()()
        try:
            row = session.execute(select(ChatAttachmentRow).where(ChatAttachmentRow.id == attachment_id,
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.removed_at.is_(None))).scalar_one_or_none()
            if row is None: return None
            attachment = row
            conversion_id = row.conversion_id
        finally: session.close()
        if attachment.status == "converting" and conversion_id:
            try:
                status = self.conversions.status_of(owner_id=owner_id, conversion_id=conversion_id)
                if status in {"completed", "completed_with_warnings"}:
                    self._set_ready(attachment.id)
                elif status in {"failed", "cancelled"}:
                    detail = self.conversions.get(owner_id=owner_id, conversion_id=conversion_id)
                    code = (detail.get("error") or {}).get("code") or "CONVERSION_FAILED"
                    self._set_failed(attachment.id, code)
            except ApiError:
                pass
        session = get_session_factory()()
        try:
            row = session.get(ChatAttachmentRow, attachment.id)
            return self._dict(row) if row else None
        finally: session.close()

    def remove(self, owner_id: str, conversation_id: str, attachment_id: str) -> bool:
        session = get_session_factory()()
        try:
            row = session.execute(select(ChatAttachmentRow).where(ChatAttachmentRow.id == attachment_id,
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.removed_at.is_(None))).scalar_one_or_none()
            if not row: return False
            row.removed_at = _now()
            session.execute(update(ConversationDocumentRow).where(
                ConversationDocumentRow.owner_id == owner_id, ConversationDocumentRow.conversation_id == conversation_id,
                ConversationDocumentRow.attachment_id == attachment_id, ConversationDocumentRow.removed_at.is_(None)
            ).values(removed_at=_now()))
            session.commit(); return True
        finally: session.close()

    def retry(self, owner_id: str, conversation_id: str, attachment_id: str) -> dict[str, Any]:
        session = get_session_factory()()
        try:
            row = session.execute(select(ChatAttachmentRow).where(ChatAttachmentRow.id == attachment_id,
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.removed_at.is_(None))).scalar_one_or_none()
            if row is None: raise ApiError(404, "NOT_FOUND", "Anexo não encontrado.")
            if row.status != "failed": raise ApiError(409, "ATTACHMENT_NOT_FAILED", "Somente anexos com falha podem ser repetidos.")
            key, filename = row.storage_key, row.filename
            data = get_storage().get_bytes(key)
            conversion_id = row.conversion_id
        finally: session.close()
        if conversion_id:
            result = self.conversions.retry(owner_id=owner_id, conversion_id=conversion_id)
        else:
            result = self.conversions.create(data=data, filename=filename, owner_id=owner_id,
                idempotency_key=f"chat-retry:{attachment_id}:{uuid.uuid4().hex}", origin="chat_attachment")
        self._set_conversion(attachment_id, result["conversion_id"])
        return self.get(owner_id, conversation_id, attachment_id)

    def validate_message_attachments(self, owner_id: str, conversation_id: str, ids: list[str]) -> None:
        if len(ids) > MAX_FILES_PER_MESSAGE: raise ApiError(400, "ATTACHMENT_COUNT", "Envie no máximo 10 anexos.")
        if not ids: return
        session = get_session_factory()()
        try:
            rows = session.execute(select(ChatAttachmentRow).where(ChatAttachmentRow.id.in_(ids),
                ChatAttachmentRow.owner_id == owner_id, ChatAttachmentRow.conversation_id == conversation_id,
                ChatAttachmentRow.removed_at.is_(None))).scalars().all()
            if len(rows) != len(set(ids)): raise ApiError(404, "NOT_FOUND", "Um ou mais anexos não pertencem a esta conversa.")
            if any(row.status != "ready" for row in rows): raise ApiError(409, "ATTACHMENTS_NOT_READY", "Aguarde todos os anexos ficarem prontos.")
        finally: session.close()

    def _set_conversion(self, attachment_id: str, conversion_id: str):
        session = get_session_factory()()
        try:
            row = session.get(ChatAttachmentRow, attachment_id)
            if row: row.conversion_id = conversion_id; row.status = "converting"; row.error_code = None; row.updated_at = _now(); session.commit()
        finally: session.close()

    def _set_ready(self, attachment_id: str, *, text_key: str | None = None):
        session = get_session_factory()()
        try:
            row = session.get(ChatAttachmentRow, attachment_id)
            if not row: return
            row.status = "ready"; row.error_code = None; row.updated_at = _now()
            if text_key: row.text_storage_key = text_key
            conversion = session.get(PublicConversionRow, row.conversion_id) if row.conversion_id else None
            run_id = conversion.active_run_id if conversion else None
            if text_key:
                doc = ConversationDocumentRow(id=f"cd_{uuid.uuid4().hex}", conversation_id=row.conversation_id,
                    owner_id=row.owner_id, attachment_id=row.id, source="attachment", label=row.filename)
            else:
                doc = ConversationDocumentRow(id=f"cd_{uuid.uuid4().hex}", conversation_id=row.conversation_id,
                    owner_id=row.owner_id, conversion_id=row.conversion_id, run_id=run_id,
                    document_id=conversion.document_id if conversion else None, attachment_id=row.id,
                    source="attachment", label=row.filename)
            active = session.execute(select(ConversationDocumentRow.id).where(
                ConversationDocumentRow.attachment_id == row.id,
                ConversationDocumentRow.removed_at.is_(None))).first()
            if not active: session.add(doc)
            session.commit()
        finally: session.close()

    def _set_failed(self, attachment_id: str, code: str):
        session = get_session_factory()()
        try:
            row = session.get(ChatAttachmentRow, attachment_id)
            if row: row.status = "failed"; row.error_code = code; row.updated_at = _now(); session.commit()
        finally: session.close()

    @staticmethod
    def _dict(row):
        return {"attachment_id": row.id, "filename": row.filename, "mime_type": row.mime_type,
                "size_bytes": row.size_bytes, "kind": row.kind, "status": row.status,
                "conversion_id": row.conversion_id, "error_code": row.error_code}
