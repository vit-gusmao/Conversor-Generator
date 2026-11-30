"""SQLAlchemy schema.

Ownership model (see docs/ARCHITECTURE.md):

* The converter service owns every table prefixed with nothing here: runs,
  page results, evidence, audit events, output cells, artifacts.
* In `standalone` mode the same database also carries the *application* tables
  (`public_*`) because a single FastAPI process serves the public API.  In
  `full` mode those tables live in the NestJS database and are unused here.

No table is ever written by two services: `full` mode keeps the two databases
separate and Node never touches converter tables.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    text,
)
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from config import settings


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


# --------------------------------------------------------------------------- #
# Runs
# --------------------------------------------------------------------------- #


class Run(Base):
    __tablename__ = "runs"

    id = Column(String(64), primary_key=True)
    conversion_id = Column(String(64), nullable=False, index=True)
    attempt = Column(Integer, nullable=False, default=1, server_default="1")
    status = Column(String(32), nullable=False, default="received", index=True)
    stage = Column(String(32), nullable=False, default="receive")
    progress = Column(Float, nullable=False, default=0.0)
    progress_indeterminate = Column(Boolean, nullable=False, default=False)
    quality = Column(String(16), nullable=False, default="pending")
    engine_version = Column(String(32), nullable=False, default="")
    config_json = Column(JSON, nullable=False, default=dict)
    stats_json = Column(JSON, nullable=True)
    validation_json = Column(JSON, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    #: Durable cancellation request. The publication transaction refuses to
    #: commit once this is set; the engine is the authority on who wins.
    cancel_requested_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# --------------------------------------------------------------------------- #
# Per page / region / element
# --------------------------------------------------------------------------- #


class PageResultRow(Base):
    __tablename__ = "page_results"
    __table_args__ = (UniqueConstraint("run_id", "page_number", name="uq_page_run"),)

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    width = Column(Float, nullable=False, default=0)
    height = Column(Float, nullable=False, default=0)
    rotation = Column(Integer, nullable=False, default=0)
    classification = Column(String(16), nullable=False, default="native")
    status = Column(String(16), nullable=False, default="ok")
    text_source = Column(String(16), nullable=False, default="native")
    native_chars = Column(Integer, nullable=False, default=0)
    ocr_chars = Column(Integer, nullable=False, default=0)
    metrics_json = Column(JSON, nullable=False, default=dict)


class RegionRow(Base):
    __tablename__ = "regions"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    region_id = Column(String(64), nullable=False)
    kind = Column(String(24), nullable=False)
    x0 = Column(Float, nullable=False)
    y0 = Column(Float, nullable=False)
    x1 = Column(Float, nullable=False)
    y1 = Column(Float, nullable=False)
    confidence = Column(Float, nullable=False, default=0)
    engine = Column(String(32), nullable=False, default="")
    resolution = Column(String(16), nullable=False, default="region")
    text_source = Column(String(16), nullable=False, default="native")

    __table_args__ = (Index("ix_regions_run_page", "run_id", "page_number"),)


class TextElementRow(Base):
    __tablename__ = "text_elements"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    element_id = Column(String(64), nullable=False)
    page_number = Column(Integer, nullable=False)
    region_id = Column(String(64), nullable=True)
    text = Column(Text, nullable=False)
    x0 = Column(Float, nullable=False, default=0)
    y0 = Column(Float, nullable=False, default=0)
    x1 = Column(Float, nullable=False, default=0)
    y1 = Column(Float, nullable=False, default=0)
    origin = Column(String(16), nullable=False, default="native")
    font = Column(String(128), nullable=True)
    size = Column(Float, nullable=True)
    direction = Column(String(16), nullable=True)
    confidence = Column(Float, nullable=True)
    engine = Column(String(32), nullable=False, default="")
    kind = Column(String(24), nullable=False, default="block")
    destination = Column(String(24), nullable=True)
    destination_sheet = Column(String(64), nullable=True)
    destination_cell = Column(String(32), nullable=True)
    tokens_count = Column(Integer, nullable=False, default=0)

    __table_args__ = (
        Index("ix_text_elements_run_page", "run_id", "page_number"),
        Index("ix_text_elements_run_element", "run_id", "element_id"),
    )


class ExtractionCandidateRow(Base):
    __tablename__ = "extraction_candidates"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_id = Column(String(64), nullable=False)
    page_number = Column(Integer, nullable=False)
    region_id = Column(String(64), nullable=True)
    engine = Column(String(48), nullable=False)
    kind = Column(String(24), nullable=False)
    payload_json = Column(JSON, nullable=False, default=dict)
    score = Column(Float, nullable=False, default=0)
    accepted = Column(Boolean, nullable=False, default=False)
    reason = Column(String(255), nullable=True)


class DecisionRow(Base):
    __tablename__ = "decisions"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    decision_id = Column(String(64), nullable=False)
    stage = Column(String(32), nullable=False)
    subject = Column(String(255), nullable=False)
    accepted = Column(Boolean, nullable=False, default=False)
    algorithm = Column(String(64), nullable=False)
    reason_codes_json = Column(JSON, nullable=False, default=list)
    alternatives = Column(Integer, nullable=False, default=0)
    page_number = Column(Integer, nullable=True)
    payload_json = Column(JSON, nullable=False, default=dict)


# --------------------------------------------------------------------------- #
# Semantic results
# --------------------------------------------------------------------------- #


class ExtractedFieldRow(Base):
    __tablename__ = "extracted_fields"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    record_id = Column(String(64), nullable=False)
    page_number = Column(Integer, nullable=False)
    label = Column(String(255), nullable=False)
    value = Column(Text, nullable=False)
    value_type = Column(String(24), nullable=False, default="text")
    confidence = Column(Float, nullable=False, default=0)
    separator = Column(String(16), nullable=False, default="colon")
    x0 = Column(Float, nullable=False, default=0)
    y0 = Column(Float, nullable=False, default=0)
    x1 = Column(Float, nullable=False, default=0)
    y1 = Column(Float, nullable=False, default=0)
    section = Column(String(255), nullable=True)
    element_ids_json = Column(JSON, nullable=False, default=list)
    # P2-T2/D5: field spreadsheet support (separate bboxes, normalization,
    # grouping). `_ensure_additive_columns` recreates these on packaged boots.
    label_bbox_json = Column(JSON, nullable=True)
    value_bbox_json = Column(JSON, nullable=True)
    normalized_key = Column(String(255), nullable=True, index=True)
    normalized_value = Column(Text, nullable=True)
    number_format = Column(String(32), nullable=True)
    reason_codes_json = Column(JSON, nullable=True)
    multiline = Column(Boolean, nullable=False, default=False)
    line_index = Column(Integer, nullable=False, default=0)
    record_order = Column(Integer, nullable=False, default=0)


class ExtractedTableRow(Base):
    __tablename__ = "extracted_tables"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    table_id = Column(String(64), nullable=False)
    page_number = Column(Integer, nullable=False)
    sheet_name = Column(String(64), nullable=True)
    strategy = Column(String(24), nullable=False)
    headers_json = Column(JSON, nullable=False, default=list)
    rows_json = Column(JSON, nullable=False, default=list)
    n_rows = Column(Integer, nullable=False, default=0)
    n_cols = Column(Integer, nullable=False, default=0)
    confidence = Column(Float, nullable=False, default=0)
    bbox_json = Column(JSON, nullable=False, default=list)
    merged_json = Column(JSON, nullable=False, default=list)
    continued_from = Column(String(64), nullable=True)
    continued_on_page = Column(Integer, nullable=True)
    alternatives_json = Column(JSON, nullable=False, default=list)
    cell_range = Column(String(32), nullable=True)


class OutputSheetRow(Base):
    __tablename__ = "output_sheets"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    sheet_id = Column(String(64), nullable=False)
    name = Column(String(64), nullable=False)
    kind = Column(String(24), nullable=False)
    order_index = Column(Integer, nullable=False, default=0)
    n_rows = Column(Integer, nullable=False, default=0)
    n_cols = Column(Integer, nullable=False, default=0)
    source_pages_json = Column(JSON, nullable=False, default=list)
    table_id = Column(String(64), nullable=True)


class OutputCellRow(Base):
    __tablename__ = "output_cells"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    sheet = Column(String(64), nullable=False)
    cell_ref = Column(String(16), nullable=False)
    row_index = Column(Integer, nullable=False)
    col_index = Column(Integer, nullable=False)
    header = Column(String(255), nullable=False, default="")
    value_text = Column(Text, nullable=True)
    original_value = Column(Text, nullable=True)
    value_type = Column(String(24), nullable=False, default="text")
    number_format = Column(String(64), nullable=True)
    record_id = Column(String(64), nullable=True)
    field_label = Column(String(255), nullable=True)
    table_id = Column(String(64), nullable=True)
    element_id = Column(String(64), nullable=True)
    page_number = Column(Integer, nullable=True)
    bbox_json = Column(JSON, nullable=True)
    origin = Column(String(16), nullable=True)
    engine = Column(String(32), nullable=True)
    confidence = Column(Float, nullable=True)

    __table_args__ = (
        Index("ix_output_cells_run_sheet", "run_id", "sheet"),
        UniqueConstraint("run_id", "sheet", "cell_ref", name="uq_cell_run_sheet_ref"),
    )


class CellEvidenceRow(Base):
    __tablename__ = "cell_evidence"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    sheet = Column(String(64), nullable=False)
    cell_ref = Column(String(16), nullable=False)
    element_id = Column(String(64), nullable=False)
    relation = Column(String(32), nullable=False, default="source")


# --------------------------------------------------------------------------- #
# Audit
# --------------------------------------------------------------------------- #


class AuditEventRow(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        UniqueConstraint("run_id", "sequence", name="uq_event_seq"),
        Index("ix_audit_events_stage", "run_id", "stage", "sequence"),
        Index("ix_audit_events_type", "run_id", "event_type"),
        Index("ix_audit_events_page", "run_id", "page_number"),
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    sequence = Column(Integer, nullable=False)
    event_id = Column(String(64), nullable=False)
    event_type = Column(String(64), nullable=False)
    stage = Column(String(32), nullable=False)
    severity = Column(String(16), nullable=False, default="info")
    page_number = Column(Integer, nullable=True)
    region_id = Column(String(64), nullable=True)
    extraction_method = Column(String(32), nullable=True)
    message = Column(Text, nullable=False, default="")
    payload_json = Column(JSON, nullable=False, default=dict)
    previous_hash = Column(String(64), nullable=True)
    event_hash = Column(String(64), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AuditIssueRow(Base):
    __tablename__ = "audit_issues"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    issue_id = Column(String(64), nullable=False)
    severity = Column(String(16), nullable=False)
    code = Column(String(64), nullable=False)
    message = Column(Text, nullable=False)
    page_number = Column(Integer, nullable=True)
    region_id = Column(String(64), nullable=True)
    context_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    __table_args__ = (Index("ix_issues_run_sev", "run_id", "severity"),)


class ValidationResultRow(Base):
    __tablename__ = "validation_results"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    check_name = Column(String(64), nullable=False)
    status = Column(String(8), nullable=False)
    details = Column(Text, nullable=False, default="")
    measured = Column(Text, nullable=True)
    expected = Column(Text, nullable=True)


class ArtifactRow(Base):
    __tablename__ = "artifacts"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    artifact_id = Column(String(64), nullable=False)
    kind = Column(String(32), nullable=False)
    path = Column(String(512), nullable=False)
    sha256 = Column(String(64), nullable=False)
    size_bytes = Column(BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0)
    version = Column(Integer, nullable=False, default=1)
    retention_days = Column(Integer, nullable=False, default=30)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ExportArtifactRow(Base):
    """A downloadable artifact produced from a run's IR.

    ``publication_status`` is checked before any download; a quarantined file
    has metadata but no public link.
    """

    __tablename__ = "export_artifacts"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    export_id = Column(String(64), nullable=False, unique=True)
    format = Column(String(16), nullable=False)
    filename = Column(String(255), nullable=False)
    mime_type = Column(String(128), nullable=False)
    storage_key = Column(String(512), nullable=False)
    sha256 = Column(String(64), nullable=False)
    size_bytes = Column(BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0)
    options_json = Column(JSON, nullable=False, default=dict)
    warnings_json = Column(JSON, nullable=False, default=list)
    manifest_json = Column(JSON, nullable=False, default=dict)
    publication_status = Column(String(16), nullable=False, default="approved", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class BundleExportRow(Base):
    """A downloadable package: multi-document ZIP or a consolidated sheet."""

    __tablename__ = "bundle_exports"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    bundle_id = Column(String(64), nullable=False, unique=True)
    owner_id = Column(String(64), nullable=False, index=True)
    batch_id = Column(String(64), nullable=True, index=True)
    kind = Column(String(16), nullable=False)
    formats_json = Column(JSON, nullable=False, default=list)
    consolidated_format = Column(String(16), nullable=True)
    options_json = Column(JSON, nullable=False, default=dict)
    items_json = Column(JSON, nullable=False, default=list)
    status = Column(String(16), nullable=False, default="queued", index=True)
    progress = Column(Float, nullable=False, default=0.0)
    storage_key = Column(String(512), nullable=True)
    filename = Column(String(255), nullable=True)
    mime_type = Column(String(128), nullable=True)
    sha256 = Column(String(64), nullable=True)
    size_bytes = Column(BigInteger().with_variant(Integer, "sqlite"), nullable=True)
    included_count = Column(Integer, nullable=False, default=0)
    skipped_json = Column(JSON, nullable=False, default=list)
    error_code = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    idempotency_key = Column(String(64), nullable=True)
    #: SHA-256 of the canonical create request; NULL means a legacy key whose
    #: original body cannot be reconstructed safely for replay comparison.
    request_fingerprint = Column(String(64), nullable=True)
    __table_args__ = (
        UniqueConstraint("owner_id", "idempotency_key", name="uq_bundle_idempotency"),
        Index(
            "uq_bundle_active_per_owner",
            "owner_id",
            unique=True,
            sqlite_where=text("status IN ('queued', 'running')"),
            postgresql_where=text("status IN ('queued', 'running')"),
        ),
    )


# --------------------------------------------------------------------------- #
# Knowledge base (RAG) and assistant
# --------------------------------------------------------------------------- #


class KnowledgeCollectionRow(Base):
    __tablename__ = "knowledge_collections"

    id = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False, index=True)
    name = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    scope = Column(String(24), nullable=False, default="documents")  # documents | studies
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class CollectionDocumentRow(Base):
    """A complete conversion stored in a named document collection."""
    __tablename__ = "collection_documents"
    __table_args__ = (
        Index("ix_collection_documents_owner_collection", "owner_id", "collection_id"),
        Index("uq_collection_documents_active_conversion", "collection_id", "conversion_id", unique=True,
              sqlite_where=text("removed_at IS NULL"), postgresql_where=text("removed_at IS NULL")),
    )
    id = Column(String(64), primary_key=True)
    collection_id = Column(String(64), ForeignKey("knowledge_collections.id", ondelete="CASCADE"), nullable=False)
    owner_id = Column(String(64), nullable=False, index=True)
    conversion_id = Column(String(64), nullable=False)
    run_id = Column(String(64), nullable=False)
    document_id = Column(String(64), nullable=False)
    source_id = Column(String(64), nullable=True)
    relative_path = Column(String(1024), nullable=True)
    generation = Column(Integer, nullable=False, default=1)
    added_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    removed_at = Column(DateTime(timezone=True), nullable=True)


class ChatAttachmentRow(Base):
    __tablename__ = "chat_attachments"
    __table_args__ = (Index("ix_chat_attachments_sha", "conversation_id", "sha256"),)
    id = Column(String(64), primary_key=True)
    conversation_id = Column(String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    owner_id = Column(String(64), nullable=False, index=True)
    message_request_id = Column(String(64), nullable=True)
    filename = Column(String(512), nullable=False)
    mime_type = Column(String(128), nullable=False)
    size_bytes = Column(BigInteger().with_variant(Integer, "sqlite"), nullable=False)
    sha256 = Column(String(64), nullable=False)
    kind = Column(String(16), nullable=False)
    storage_key = Column(String(512), nullable=False)
    conversion_id = Column(String(64), nullable=True)
    status = Column(String(16), nullable=False, default="uploading")
    error_code = Column(String(64), nullable=True)
    text_storage_key = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    removed_at = Column(DateTime(timezone=True), nullable=True)


class ConversationDocumentRow(Base):
    __tablename__ = "conversation_documents"
    __table_args__ = (
        Index("ix_conversation_documents_conversation_removed", "conversation_id", "removed_at"),
        Index("ix_conversation_documents_owner", "owner_id"),
    )
    id = Column(String(64), primary_key=True)
    conversation_id = Column(String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False)
    owner_id = Column(String(64), nullable=False)
    conversion_id = Column(String(64), nullable=True)
    run_id = Column(String(64), nullable=True)
    document_id = Column(String(64), nullable=True)
    attachment_id = Column(String(64), ForeignKey("chat_attachments.id", ondelete="CASCADE"), nullable=True)
    source = Column(String(16), nullable=False)
    collection_id = Column(String(64), nullable=True)
    label = Column(String(512), nullable=False, default="")
    added_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    removed_at = Column(DateTime(timezone=True), nullable=True)


class AssistantMapCacheRow(Base):
    __tablename__ = "assistant_map_cache"
    key = Column(String(64), primary_key=True)
    conversation_id = Column(String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True)
    payload_json = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class ConversationRow(Base):
    __tablename__ = "conversations"

    id = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False, index=True)
    title = Column(String(200), nullable=False, default="Nova conversa")
    collection_id = Column(String(64), nullable=True)
    document_id = Column(String(64), nullable=True)
    run_id = Column(String(64), nullable=True)
    model = Column(String(96), nullable=True)
    token_ratio = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class ChatMessageRow(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        Index(
            "uq_chat_messages_user_request",
            "conversation_id",
            "request_id",
            unique=True,
            sqlite_where=text("role = 'user' AND request_id IS NOT NULL"),
            postgresql_where=text("role = 'user' AND request_id IS NOT NULL"),
        ),
    )

    id = Column(String(64), primary_key=True)
    conversation_id = Column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False, index=True
    )
    request_id = Column(String(64), nullable=True, index=True)
    request_payload_hash = Column(String(64), nullable=True)
    role = Column(String(16), nullable=False)  # user | assistant | system
    content = Column(Text, nullable=False, default="")
    citations_json = Column(JSON, nullable=False, default=list)
    model = Column(String(96), nullable=True)
    status = Column(String(24), nullable=False, default="completed")
    error_code = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class AssistantRequestClaimRow(Base):
    """Database-backed serialization state for one idempotent chat request."""

    __tablename__ = "assistant_request_claims"
    __table_args__ = (
        UniqueConstraint(
            "owner_id", "conversation_id", "request_id",
            name="uq_assistant_request_claim_identity",
        ),
        Index("ix_assistant_request_claim_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False)
    conversation_id = Column(
        String(64), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    request_id = Column(String(64), nullable=False)
    request_payload_hash = Column(String(64), nullable=True)
    status = Column(String(24), nullable=False, default="processing")
    attempt = Column(Integer, nullable=False, default=1)
    lease_until = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class CoverageRowModel(Base):
    __tablename__ = "coverage_rows"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    page_number = Column(Integer, nullable=False)
    text_blocks = Column(Integer, nullable=False, default=0)
    tokens = Column(Integer, nullable=False, default=0)
    assigned = Column(Integer, nullable=False, default=0)
    preserved = Column(Integer, nullable=False, default=0)
    header_footer = Column(Integer, nullable=False, default=0)
    unclassified = Column(Integer, nullable=False, default=0)
    dropped = Column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("run_id", "page_number", name="uq_coverage_page"),)


class EngineUsageRow(Base):
    __tablename__ = "engine_usage"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    engine = Column(String(48), nullable=False)
    kind = Column(String(24), nullable=False)
    regions = Column(Integer, nullable=False, default=0)
    pages = Column(Integer, nullable=False, default=0)
    duration_ms = Column(Integer, nullable=False, default=0)
    accepted = Column(Integer, nullable=False, default=0)
    rejected = Column(Integer, nullable=False, default=0)

    __table_args__ = (UniqueConstraint("run_id", "engine", "kind", name="uq_engine_run"),)


class StageTimingRow(Base):
    __tablename__ = "stage_timings"

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False, index=True)
    stage = Column(String(32), nullable=False)
    started_at = Column(DateTime(timezone=True), nullable=False)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    duration_ms = Column(Integer, nullable=False, default=0)
    pages = Column(Integer, nullable=False, default=0)


# --------------------------------------------------------------------------- #
# Standalone-mode application tables
# --------------------------------------------------------------------------- #


class PublicUserRow(Base):
    __tablename__ = "public_users"

    id = Column(String(64), primary_key=True)
    email = Column(String(320), nullable=True, unique=True)
    password_hash = Column(String(255), nullable=True)
    name = Column(String(255), nullable=True)
    role = Column(String(16), nullable=False, default="owner")
    is_anonymous = Column(Boolean, nullable=False, default=False)
    device_id = Column(String(128), nullable=True, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class PublicDocumentRow(Base):
    __tablename__ = "public_documents"

    id = Column(String(64), primary_key=True)
    filename = Column(String(512), nullable=False)
    mime_type = Column(String(128), nullable=False, default="application/pdf")
    size_bytes = Column(BigInteger().with_variant(Integer, "sqlite"), nullable=False, default=0)
    sha256 = Column(String(64), nullable=False, index=True)
    storage_key = Column(String(512), nullable=False)
    page_count = Column(Integer, nullable=True)
    owner_id = Column(String(64), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class PublicConversionRow(Base):
    __tablename__ = "public_conversions"

    id = Column(String(64), primary_key=True)
    document_id = Column(String(64), ForeignKey("public_documents.id"), nullable=False)
    owner_id = Column(String(64), nullable=False, index=True)
    status = Column(String(32), nullable=False, default="received", index=True)
    quality = Column(String(16), nullable=False, default="pending")
    progress = Column(Float, nullable=False, default=0.0)
    stage = Column(String(32), nullable=False, default="receive")
    active_run_id = Column(String(64), nullable=True)
    origin = Column(String(32), nullable=False, default="upload", server_default="upload")
    options_json = Column(JSON, nullable=False, default=dict)
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    stats_json = Column(JSON, nullable=True)
    validation_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    deleted_at = Column(DateTime(timezone=True), nullable=True)


class PublicEventRow(Base):
    __tablename__ = "public_events"
    __table_args__ = (UniqueConstraint("conversion_id", "sequence", name="uq_pub_event"),)

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    conversion_id = Column(String(64), nullable=False, index=True)
    sequence = Column(Integer, nullable=False)
    type = Column(String(24), nullable=False)
    status = Column(String(32), nullable=False)
    stage = Column(String(32), nullable=False)
    progress = Column(Float, nullable=False, default=0)
    progress_indeterminate = Column(Boolean, nullable=False, default=False)
    message = Column(Text, nullable=False, default="")
    payload_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class IdempotencyKeyRow(Base):
    __tablename__ = "idempotency_keys"
    __table_args__ = (UniqueConstraint("owner_id", "key", name="uq_idem_owner_key"),)

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    owner_id = Column(String(64), nullable=False)
    key = Column(String(128), nullable=False)
    conversion_id = Column(String(64), nullable=False)
    request_hash = Column(String(64), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


# --------------------------------------------------------------------------- #
# Durable job backlog (engine tables, no `public_` prefix)
# --------------------------------------------------------------------------- #

class PageCheckpointRow(Base):
    """One extracted page, reproducible without re-running OCR.

    The unique key includes stage, so later phases (structure, export) can add
    their own checkpoints without colliding with extraction.
    """

    __tablename__ = "page_checkpoints"
    __table_args__ = (
        UniqueConstraint("run_id", "page_number", "stage", name="uq_page_checkpoint"),
        Index("ix_page_checkpoints_run_stage", "run_id", "stage", "page_number"),
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), nullable=False)
    page_number = Column(Integer, nullable=False)
    stage = Column(String(32), nullable=False, default="extract")
    schema_version = Column(Integer, nullable=False, default=1)
    source_sha256 = Column(String(64), nullable=False, default="")
    engine_version = Column(String(32), nullable=False, default="")
    options_hash = Column(String(64), nullable=False, default="")
    artifact_key = Column(String(512), nullable=False)
    artifact_sha256 = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="ok")
    error_json = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class RunCheckpointRow(Base):
    """Cursor for a run-wide phase so it can resume instead of restarting."""

    __tablename__ = "run_checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "phase", name="uq_run_checkpoint"),)

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(String(64), nullable=False)
    phase = Column(String(32), nullable=False)
    cursor = Column(String(64), nullable=True)
    last_event_sequence = Column(Integer, nullable=False, default=0)
    plan_version = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class EngineJobRow(Base):
    """A unit of engine work with a lease and a fencing token.

    The backlog lives in the database, not in an unbounded list of futures: a
    crashed API, a restarted worker or a second instance all converge on the
    same rows. `fence` increments on every claim, so a worker that lost its
    lease can never publish over the current owner's result.
    """

    __tablename__ = "engine_jobs"
    __table_args__ = (
        UniqueConstraint("run_id", "unit_key", name="uq_engine_job_run_unit"),
        Index("ix_engine_jobs_state_available", "state", "available_at", "lease_until"),
        Index("ix_engine_jobs_run", "run_id"),
        Index("ix_engine_jobs_type_state", "job_type", "state"),
    )

    job_type = Column(String(24), nullable=False, default="conversion", server_default="conversion")
    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    run_id = Column(
        String(64),
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    #: "document" for the whole-document unit; finer units appear with P2.
    unit_key = Column(String(64), nullable=False, default="document")
    #: queued | leased | running | done | failed | cancelled
    state = Column(String(16), nullable=False, default="queued")
    available_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    lease_owner = Column(String(128), nullable=True)
    lease_until = Column(DateTime(timezone=True), nullable=True)
    fence = Column(Integer, nullable=False, default=0)
    attempt = Column(Integer, nullable=False, default=0)
    payload_ref = Column(String(1024), nullable=True)
    cancel_requested_at = Column(DateTime(timezone=True), nullable=True)
    last_error = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


# --------------------------------------------------------------------------- #
# Batches and resumable uploads (application tables, `public_*` prefix)
# --------------------------------------------------------------------------- #

class PublicBatchRow(Base):
    """A durable container for an unbounded number of documents."""

    __tablename__ = "public_batches"
    __table_args__ = (
        UniqueConstraint("owner_id", "client_batch_key", name="uq_pub_batch_owner_key"),
        Index("ix_pub_batches_owner_created", "owner_id", "created_at", "id"),
        Index("ix_pub_batches_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False)
    client_batch_key = Column(String(128), nullable=False)
    name = Column(String(200), nullable=True)
    status = Column(String(32), nullable=False, default="accepting")
    #: Optimistic-concurrency version, bumped on every state change.
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    options_json = Column(JSON, nullable=True)
    auto_seal = Column(Boolean, nullable=False, default=False)
    last_item_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    sealed_at = Column(DateTime(timezone=True), nullable=True)
    cancel_requested_at = Column(DateTime(timezone=True), nullable=True)


class PublicBatchItemRow(Base):
    """One logical document inside a batch; becomes exactly one conversion."""

    __tablename__ = "public_batch_items"
    __table_args__ = (
        UniqueConstraint("batch_id", "client_item_id", name="uq_pub_item_batch_client"),
        Index("ix_pub_items_batch_ordinal", "batch_id", "ordinal", "id"),
        Index("ix_pub_items_conversion", "conversion_id"),
        Index("ix_pub_items_status", "status"),
    )

    id = Column(String(64), primary_key=True)
    batch_id = Column(
        String(64),
        ForeignKey("public_batches.id", ondelete="CASCADE"),
        nullable=False,
    )
    client_item_id = Column(String(128), nullable=False)
    ordinal = Column(Integer, nullable=False, default=0)
    filename = Column(String(512), nullable=False)
    size_bytes = Column(Integer, nullable=False, default=0)
    kind = Column(String(16), nullable=False, default="pdf")
    options_json = Column(JSON, nullable=False, default=dict)
    #: sha256(canonical options + filename + size); divergent replay is a 409.
    request_fingerprint = Column(String(64), nullable=False, default="")
    #: Pointer to the upload session currently being filled (no FK: circular).
    upload_id = Column(String(64), nullable=True, unique=True)
    conversion_id = Column(String(64), nullable=True, unique=True)
    status = Column(String(32), nullable=False, default="pending_upload")
    error_json = Column(JSON, nullable=True)
    pages_total = Column(Integer, nullable=True)
    pages_attempted = Column(Integer, nullable=True)
    pages_completed = Column(Integer, nullable=True)
    pages_failed = Column(Integer, nullable=True)
    phase = Column(String(32), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class PublicUploadSessionRow(Base):
    """Resumable upload of one document, transferred as independent parts."""

    __tablename__ = "public_upload_sessions"
    __table_args__ = (
        Index("ix_pub_uploads_owner_state", "owner_id", "state", "expires_at"),
        Index("ix_pub_uploads_item_state", "item_id", "state"),
        Index("ix_pub_uploads_state_expiry", "state", "expires_at"),
    )

    id = Column(String(64), primary_key=True)
    owner_id = Column(String(64), nullable=False)
    item_id = Column(
        String(64),
        ForeignKey("public_batch_items.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename = Column(String(512), nullable=False)
    expected_bytes = Column(Integer, nullable=False, default=0)
    received_bytes = Column(Integer, nullable=False, default=0)
    #: Transport parameter (8 MiB by default), never a document ceiling.
    part_size = Column(Integer, nullable=False, default=8_388_608)
    sha256 = Column(String(64), nullable=True)
    state = Column(String(16), nullable=False, default="pending")
    expires_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    storage_key = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)


class PublicUploadPartRow(Base):
    """One confirmed part. An identical retransmission is a no-op."""

    __tablename__ = "public_upload_parts"
    __table_args__ = (
        UniqueConstraint("upload_id", "part_number", name="uq_pub_part_number"),
        Index("ix_pub_parts_upload_number", "upload_id", "part_number"),
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    upload_id = Column(
        String(64),
        ForeignKey("public_upload_sessions.id", ondelete="CASCADE"),
        nullable=False,
    )
    part_number = Column(Integer, nullable=False)
    size = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    storage_key = Column(String(512), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


class PublicBatchEventRow(Base):
    """Aggregated batch SSE event, sequenced per batch."""

    __tablename__ = "public_batch_events"
    __table_args__ = (
        UniqueConstraint("batch_id", "sequence", name="uq_pub_batch_event_seq"),
        Index("ix_pub_batch_events_seq", "batch_id", "sequence"),
    )

    id = Column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    batch_id = Column(
        String(64),
        ForeignKey("public_batches.id", ondelete="CASCADE"),
        nullable=False,
    )
    sequence = Column(Integer, nullable=False)
    type = Column(String(24), nullable=False, default="batch")
    item_id = Column(String(64), nullable=True)
    status = Column(String(32), nullable=False, default="accepting")
    item_status = Column(String(32), nullable=True)
    message = Column(Text, nullable=False, default="")
    payload_json = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)


# --------------------------------------------------------------------------- #
# Upgrade domains: sources + automation (register before create_all)
# --------------------------------------------------------------------------- #

# Imported here (not at the top) so the tables join Base.metadata while keeping
# module initialization acyclic: these modules only import `Base`/`utcnow`.
from automation.models import (  # noqa: E402
    AutomationEventRow,
    AutomationRunRow,
    AutomationScheduleRow,
    AutomationSettingsRow,
)
from sources.models import (  # noqa: E402
    FileSourceRow,
    SourceFileVersionRow,
    SourceImportItemRow,
    SourceImportRow,
    SourceKnowledgeHeadRow,
    SourceRootRow,
)


# --------------------------------------------------------------------------- #
# Engine / session factory
# --------------------------------------------------------------------------- #

_engine = None
_SessionFactory = None


def _engine_kwargs() -> dict:
    if settings.converter_database_url.startswith("sqlite"):
        return {"connect_args": {"check_same_thread": False}, "pool_pre_ping": True}
    return {"pool_pre_ping": True, "pool_size": 5, "max_overflow": 10}


def get_engine():
    global _engine
    if _engine is None:
        _engine = create_engine(settings.converter_database_url, future=True, **_engine_kwargs())
    return _engine


def get_session_factory():
    global _SessionFactory
    if _SessionFactory is None:
        _SessionFactory = sessionmaker(bind=get_engine(), expire_on_commit=False, future=True)
    return _SessionFactory


def init_db(engine=None) -> None:
    """Create tables when they do not exist and apply additive upgrades.

    Alembic migrations are shipped for real deployments; this keeps the
    standalone mode zero-setup. ``create_all`` never alters an existing table,
    so missing columns and indexes are added by ``_ensure_additive_columns``.
    ``engine`` defaults to the process-wide engine; startup code passes its own.
    """
    from sqlalchemy import text

    engine = engine if engine is not None else get_engine()
    if engine.dialect.name == "sqlite":
        with engine.connect() as conn:
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA foreign_keys=ON"))
            conn.commit()
    Base.metadata.create_all(engine)
    _ensure_additive_columns(engine)


def schema_gaps(engine) -> list[str]:
    """Tables and columns the models declare but the database lacks.

    Entries are ``table`` for a missing table and ``table.column`` for a missing
    column. An empty list means the additive upgrade has nothing to do.
    """
    from sqlalchemy import inspect as sa_inspect

    inspector = sa_inspect(engine)
    existing_tables = set(inspector.get_table_names())
    gaps: list[str] = []
    for table in Base.metadata.sorted_tables:
        if table.name not in existing_tables:
            gaps.append(table.name)
            continue
        existing = {col["name"] for col in inspector.get_columns(table.name)}
        gaps.extend(f"{table.name}.{col.name}" for col in table.columns if col.name not in existing)
    return gaps


def _ensure_additive_columns(engine) -> None:
    """Adds every column and index the models declare that an existing table lacks.

    The rule is generic, so a new model column needs no hand-written DDL:

    * a nullable column is added as is;
    * a NOT NULL column with a server default, or with a scalar/constant Python
      default (``0``, ``"x"``, ``dict``), is added with that DEFAULT so existing
      rows receive a value;
    * a NOT NULL column with no backfillable default (e.g. a timestamp factory)
      is added as nullable: the database cannot invent a safe value for old rows,
      and the ORM always supplies it on insert.

    Indexes the models declare are created when missing. Destructive changes stay
    the responsibility of Alembic. Safe to run repeatedly.
    """
    from sqlalchemy import inspect as sa_inspect

    dialect = engine.dialect
    preparer = dialect.identifier_preparer
    with engine.begin() as conn:
        inspector = sa_inspect(conn)
        existing_tables = set(inspector.get_table_names())
        for table in Base.metadata.sorted_tables:
            if table.name not in existing_tables:
                continue  # create_all owns new tables
            existing_cols = {col["name"] for col in inspector.get_columns(table.name)}
            for column in table.columns:
                if column.name in existing_cols or column.primary_key:
                    continue
                conn.exec_driver_sql(_add_column_sql(dialect, preparer, table, column))
            existing_indexes = {idx["name"] for idx in inspector.get_indexes(table.name)}
            for index in table.indexes:
                if index.name and index.name not in existing_indexes:
                    index.create(bind=conn, checkfirst=False)


def _add_column_sql(dialect, preparer, table, column) -> str:
    """ALTER TABLE ... ADD COLUMN for one model column, per the rule above."""
    default_sql = _server_default_sql(dialect, column) or _backfill_default_sql(dialect, column)
    ddl = (
        f"ALTER TABLE {preparer.quote(table.name)} ADD COLUMN {preparer.quote(column.name)} "
        f"{column.type.compile(dialect=dialect)}"
    )
    if default_sql is not None:
        ddl += f" DEFAULT {default_sql}"
        if not column.nullable:
            ddl += " NOT NULL"
    return ddl


def _server_default_sql(dialect, column) -> str | None:
    server = column.server_default
    if server is None:
        return None
    arg = server.arg
    if isinstance(arg, str):
        return "'" + arg.replace("'", "''") + "'"
    return str(arg.compile(dialect=dialect, compile_kwargs={"literal_binds": True}))


def _backfill_default_sql(dialect, column) -> str | None:
    """A literal for the Python-side default, when it is a simple constant.

    Only a NOT NULL column needs one: nullable columns stay NULL for old rows.
    Timestamp factories (callables returning datetimes) return None, so the
    column is added as nullable instead.
    """
    if column.nullable or column.default is None:
        return None
    default = column.default
    if default.is_scalar:
        value = default.arg
    elif default.is_callable:
        try:
            value = default.arg(None)
        except Exception:  # noqa: BLE001 - a factory that needs the ORM context
            return None
    else:
        return None
    if isinstance(value, (dict, list)):
        return "'" + json.dumps(value).replace("'", "''") + "'"
    if isinstance(value, (bool, int, float)) or (isinstance(value, str)):
        from sqlalchemy import literal

        return str(
            literal(value).compile(dialect=dialect, compile_kwargs={"literal_binds": True})
        )
    return None


def reset_engine() -> None:
    """Test helper: drop the cached engine so a new URL is honoured."""
    global _engine, _SessionFactory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionFactory = None


__all__ = [
    "Base",
    "Run",
    "PageResultRow",
    "RegionRow",
    "TextElementRow",
    "ExtractionCandidateRow",
    "DecisionRow",
    "ExtractedFieldRow",
    "ExtractedTableRow",
    "OutputSheetRow",
    "OutputCellRow",
    "CellEvidenceRow",
    "AuditEventRow",
    "AuditIssueRow",
    "ValidationResultRow",
    "ArtifactRow",
    "CoverageRowModel",
    "EngineUsageRow",
    "StageTimingRow",
    "PublicUserRow",
    "PublicDocumentRow",
    "PublicConversionRow",
    "PublicEventRow",
    "IdempotencyKeyRow",
    "EngineJobRow",
    "PageCheckpointRow",
    "RunCheckpointRow",
    "PublicBatchRow",
    "PublicBatchItemRow",
    "PublicUploadSessionRow",
    "PublicUploadPartRow",
    "PublicBatchEventRow",
    "SourceRootRow",
    "FileSourceRow",
    "SourceImportRow",
    "SourceImportItemRow",
    "SourceFileVersionRow",
    "SourceKnowledgeHeadRow",
    "CollectionDocumentRow",
    "ConversationDocumentRow",
    "ChatAttachmentRow",
    "AssistantMapCacheRow",
    "AssistantRequestClaimRow",
    "AutomationScheduleRow",
    "AutomationRunRow",
    "AutomationEventRow",
    "get_engine",
    "get_session_factory",
    "init_db",
    "reset_engine",
]
