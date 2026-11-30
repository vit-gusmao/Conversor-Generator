"""Request/response schemas for the HTTP layer."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class AnonymousRequest(BaseModel):
    name: str | None = None


class EnqueueRequest(BaseModel):
    run_id: str
    conversion_id: str
    storage_key: str
    filename: str = "documento.pdf"
    options: dict[str, Any] = Field(default_factory=dict)
    # Owner/document identity comes from the authenticated Nest outbox, not the
    # public upload request. Optional for non-Nest internal engine clients.
    owner_id: str | None = Field(default=None, min_length=1, max_length=64)
    origin: Literal["chat_attachment", "upload", "batch", "automation", "source_import"] | None = None
    document_id: str | None = Field(default=None, min_length=1, max_length=64)
    mime_type: str | None = Field(default=None, min_length=1, max_length=128)
    size_bytes: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    page_count: int | None = Field(default=None, ge=1)


class CancelRequest(BaseModel):
    reason: str | None = None


class HookPayload(BaseModel):
    run_id: str | None = None
    conversion_id: str | None = None
    status: str | None = None
    stage: str | None = None
    progress: float | None = None
    quality: str | None = None
    message: str | None = None
    stats: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None
    error: dict[str, Any] | None = None


# --------------------------------------------------------------------------- #
# Conversion options v2 / exports
# --------------------------------------------------------------------------- #


class OcrOptions(BaseModel):
    model_config = {"extra": "forbid"}

    enabled: bool = True
    languages: list[str] = Field(default_factory=lambda: ["por", "eng"])
    dpi: int | None = Field(default=None, ge=72, le=600)
    strategy: str = "auto"


class TextOptions(BaseModel):
    model_config = {"extra": "forbid"}

    newline: str = "lf"
    page_separator: str = "form_feed"
    include_table_text: bool = True


class CsvOptions(BaseModel):
    model_config = {"extra": "forbid"}

    profile: str = "interoperable"
    delimiter: str | None = None
    formula_policy: str = "safe"
    table_ids: list[str] | None = None
    value_mode: str = "original"


class ConversionOptionsV2(BaseModel):
    model_config = {"extra": "forbid"}

    schema_version: int = 2
    target_formats: list[str] = Field(
        default_factory=lambda: ["xlsx", "txt", "csv", "fields_xlsx", "fields_csv"]
    )
    ocr: OcrOptions = Field(default_factory=OcrOptions)
    text: TextOptions = Field(default_factory=TextOptions)
    csv: CsvOptions = Field(default_factory=CsvOptions)


class BundleCreateRequest(BaseModel):
    """Plano 03/D1: pedido de pacote (ZIP ou consolidado)."""

    model_config = {"extra": "forbid"}

    conversion_ids: list[str] = Field(default_factory=list, max_length=1000)
    batch_id: str | None = None
    kind: str
    formats: list[str] | None = None
    consolidated_format: str | None = None
    options: dict[str, Any] = Field(default_factory=dict)


class InternalBundleItem(BaseModel):
    model_config = {"extra": "forbid"}

    conversion_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=512)


class InternalBundleCreateRequest(BaseModel):
    model_config = {"extra": "forbid"}

    owner_id: str = Field(min_length=1, max_length=64)
    batch_id: str | None = Field(default=None, max_length=64)
    kind: Literal["zip", "consolidated"]
    formats: list[str] | None = Field(default=None, max_length=6)
    consolidated_format: Literal["xlsx", "csv"] = "xlsx"
    options: dict[str, Any] = Field(default_factory=dict)
    items: list[InternalBundleItem] = Field(min_length=1, max_length=1000)


class ExportRequest(BaseModel):
    model_config = {"extra": "forbid"}

    format: str
    options: dict[str, Any] = Field(default_factory=dict)


class CollectionCreate(BaseModel):
    model_config = {"extra": "forbid"}

    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    scope: str = "documents"


class IndexRequest(BaseModel):
    model_config = {"extra": "forbid"}

    collection_id: str | None = None
    collection_name: str | None = None
    conversion_ids: list[str] = Field(default_factory=list)
    source_paths: list[str] = Field(default_factory=list)
    scope: str = "documents"


class ConversationCreate(BaseModel):
    model_config = {"extra": "forbid"}

    title: str | None = Field(default=None, max_length=200)
    collection_id: str | None = None
    document_id: str | None = None
    run_id: str | None = None


class ChatMessageRequest(BaseModel):
    model_config = {"extra": "forbid"}

    content: str = Field(min_length=1, max_length=20_000)
    collection_id: str | None = None
    document_id: str | None = None
    run_id: str | None = None
    request_id: str | None = Field(default=None, max_length=64)
    top_k: int = Field(default=8, ge=1, le=20)
    attachment_ids: list[str] = Field(default_factory=list, max_length=10)


class ChatAttachmentRegisterRequest(BaseModel):
    model_config = {"extra": "forbid"}

    owner_id: str = Field(min_length=1, max_length=64)
    conversion_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)
    # Sent only by the authenticated Nest gateway after it verifies these
    # values against its owner-scoped Prisma conversion/document rows.
    origin: Literal["chat_attachment"] | None = None
    document_id: str | None = Field(default=None, min_length=1, max_length=64)
    filename: str | None = Field(default=None, min_length=1, max_length=512)
    mime_type: str | None = Field(default=None, min_length=1, max_length=128)
    size_bytes: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None, min_length=64, max_length=64)
    storage_key: str | None = Field(default=None, min_length=1, max_length=512)
    page_count: int | None = Field(default=None, ge=1)


class ChatAttachmentTextRegisterRequest(BaseModel):
    model_config = {"extra": "forbid"}

    owner_id: str = Field(min_length=1, max_length=64)
    filename: str = Field(min_length=1, max_length=512)
    text: str = Field(max_length=52_428_800)


class ConversationDocumentsUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    conversion_ids: list[str] = Field(default_factory=list)
    collection_ids: list[str] = Field(default_factory=list)


class CollectionDocumentRequest(BaseModel):
    model_config = {"extra": "forbid"}

    conversion_id: str = Field(min_length=1, max_length=64)


class InternalDocumentLink(BaseModel):
    model_config = {"extra": "forbid"}

    conversion_id: str = Field(min_length=1, max_length=64)
    run_id: str = Field(min_length=1, max_length=64)


class InternalConversationDocumentsUpdate(BaseModel):
    model_config = {"extra": "forbid"}

    documents: list[InternalDocumentLink] = Field(default_factory=list, max_length=500)


class InternalCollectionDocumentRequest(InternalDocumentLink):
    pass


__all__ = [
    "AnonymousRequest",
    "EnqueueRequest",
    "CancelRequest",
    "HookPayload",
    "ConversionOptionsV2",
    "OcrOptions",
    "TextOptions",
    "CsvOptions",
    "ExportRequest",
    "BundleCreateRequest",
    "CollectionCreate",
    "IndexRequest",
    "ConversationCreate",
    "ChatMessageRequest",
    "ChatAttachmentRegisterRequest",
    "ChatAttachmentTextRegisterRequest",
    "ConversationDocumentsUpdate",
    "CollectionDocumentRequest",
    "InternalDocumentLink",
    "InternalConversationDocumentsUpdate",
    "InternalCollectionDocumentRequest",
]

# --------------------------------------------------------------------------- #
# Batches and resumable uploads
# --------------------------------------------------------------------------- #


class CreateBatchRequest(BaseModel):
    model_config = {"extra": "forbid"}

    client_batch_key: str = Field(min_length=1, max_length=128)
    name: str | None = Field(default=None, max_length=200)
    #: Plano 03/D9-D10: opções do lote (consolidado + autosselamento).
    options: dict[str, Any] = Field(default_factory=dict)
    auto_seal: bool = True


class RegisterBatchItemRequest(BaseModel):
    model_config = {"extra": "forbid"}

    client_item_id: str = Field(min_length=1, max_length=128)
    filename: str = Field(min_length=1, max_length=512)
    size_bytes: int = Field(gt=0)
    options: dict[str, Any] | None = None


class CompleteUploadRequest(BaseModel):
    model_config = {"extra": "forbid"}

    sha256: str = Field(min_length=64, max_length=64)
    total_parts: int = Field(ge=0)


class BatchRetryRequest(BaseModel):
    model_config = {"extra": "forbid"}

    scope: str = "conversion"


class UpdateBatchRequest(BaseModel):
    model_config = {"extra": "forbid"}

    name: str | None = Field(default=None, max_length=200)
    options: dict[str, Any] | None = None
    auto_seal: bool | None = None

