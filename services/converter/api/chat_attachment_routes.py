"""Standalone upload/status routes for files attached to assistant conversations."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response

from api.deps import ApiError, current_user
from assistant.attachments import AssistantAttachmentService, MAX_FILES_PER_MESSAGE
from config import settings

router = APIRouter(prefix="/api/v1", tags=["assistant-attachments"])
attachments = AssistantAttachmentService()


@router.post("/chat/conversations/{conversation_id}/attachments", status_code=202)
async def upload_attachments(conversation_id: str, files: list[UploadFile] = File(...),
                             user: dict[str, Any] = Depends(current_user)):
    if not 1 <= len(files) <= MAX_FILES_PER_MESSAGE:
        raise ApiError(400, "ATTACHMENT_COUNT", "Envie de 1 a 10 arquivos por mensagem.")
    payload = []
    for file in files:
        data = await file.read(settings.upload_max_bytes + 1)
        if len(data) > settings.upload_max_bytes:
            raise ApiError(413, "FILE_TOO_LARGE", "O anexo excede o limite de 50 MiB.")
        payload.append((file.filename or "documento", data))
    return {"items": attachments.upload(owner_id=user["id"], conversation_id=conversation_id,
                                         files=payload)}


@router.get("/chat/conversations/{conversation_id}/attachments")
def list_attachments(conversation_id: str, user: dict[str, Any] = Depends(current_user)):
    return {"items": attachments.list(user["id"], conversation_id)}


@router.delete("/chat/conversations/{conversation_id}/attachments/{attachment_id}", status_code=204)
def remove_attachment(conversation_id: str, attachment_id: str,
                      user: dict[str, Any] = Depends(current_user)):
    if not attachments.remove(user["id"], conversation_id, attachment_id):
        raise ApiError(404, "NOT_FOUND", "Anexo não encontrado.")
    return Response(status_code=204)


@router.post("/chat/conversations/{conversation_id}/attachments/{attachment_id}/retry", status_code=202)
def retry_attachment(conversation_id: str, attachment_id: str,
                     user: dict[str, Any] = Depends(current_user)):
    return attachments.retry(user["id"], conversation_id, attachment_id)
