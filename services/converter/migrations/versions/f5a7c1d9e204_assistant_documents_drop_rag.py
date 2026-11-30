"""assistant documents and removal of the legacy RAG index (P5-T3).

Revision ID: f5a7c1d9e204
Revises: c9b3e5f72a84
"""
from __future__ import annotations

import hashlib
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f5a7c1d9e204"
down_revision: Union[str, Sequence[str], None] = "c9b3e5f72a84"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())

    # Create the destination before reading any legacy chunk rows.
    op.create_table(
        "collection_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("collection_id", sa.String(64), sa.ForeignKey("knowledge_collections.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("conversion_id", sa.String(64), nullable=False),
        sa.Column("run_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False),
        sa.Column("source_id", sa.String(64), nullable=True),
        sa.Column("relative_path", sa.String(1024), nullable=True),
        sa.Column("generation", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_collection_documents_owner_collection", "collection_documents", ["owner_id", "collection_id"])
    op.create_index("uq_collection_documents_active_conversion", "collection_documents", ["collection_id", "conversion_id"], unique=True,
                    sqlite_where=sa.text("removed_at IS NULL"), postgresql_where=sa.text("removed_at IS NULL"))

    # Backfill from the old index before dropping either legacy table.
    if {"knowledge_chunks", "public_conversions"}.issubset(tables):
        rows = bind.execute(sa.text("""
            SELECT DISTINCT k.collection_id, k.owner_id, p.id AS conversion_id,
                   k.run_id, k.document_id
            FROM knowledge_chunks k
            JOIN public_conversions p ON p.active_run_id = k.run_id AND p.owner_id = k.owner_id
            WHERE k.run_id IS NOT NULL AND p.deleted_at IS NULL
        """)).mappings()
        now = sa.func.now()
        for row in rows:
            identity = "|".join(str(row[key]) for key in ("collection_id", "conversion_id", "run_id"))
            op.get_bind().execute(sa.text("""
                INSERT INTO collection_documents
                    (id, collection_id, owner_id, conversion_id, run_id, document_id, generation, added_at)
                VALUES (:id, :collection_id, :owner_id, :conversion_id, :run_id, :document_id, 1, CURRENT_TIMESTAMP)
                ON CONFLICT DO NOTHING
            """), {**dict(row), "id": "legacy_" + hashlib.sha256(identity.encode()).hexdigest()[:56]})

    op.create_table(
        "chat_attachments",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("conversation_id", sa.String(64), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("message_request_id", sa.String(64), nullable=True),
        sa.Column("filename", sa.String(512), nullable=False),
        sa.Column("mime_type", sa.String(128), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("storage_key", sa.String(512), nullable=False),
        sa.Column("conversion_id", sa.String(64), nullable=True),
        sa.Column("status", sa.String(16), nullable=False, server_default="uploading"),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("text_storage_key", sa.String(512), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_chat_attachments_conversation", "chat_attachments", ["conversation_id", "owner_id"])
    op.create_index("ix_chat_attachments_sha", "chat_attachments", ["conversation_id", "sha256"])

    op.create_table(
        "conversation_documents",
        sa.Column("id", sa.String(64), primary_key=True),
        sa.Column("conversation_id", sa.String(64), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("conversion_id", sa.String(64), nullable=True),
        sa.Column("run_id", sa.String(64), nullable=True),
        sa.Column("document_id", sa.String(64), nullable=True),
        sa.Column("attachment_id", sa.String(64), sa.ForeignKey("chat_attachments.id", ondelete="CASCADE"), nullable=True),
        sa.Column("source", sa.String(16), nullable=False),
        sa.Column("collection_id", sa.String(64), nullable=True),
        sa.Column("label", sa.String(512), nullable=False, server_default=""),
        sa.Column("added_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_conversation_documents_conversation_removed", "conversation_documents", ["conversation_id", "removed_at"])
    op.create_index("ix_conversation_documents_owner", "conversation_documents", ["owner_id"])

    op.create_table(
        "assistant_map_cache",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("conversation_id", sa.String(64), sa.ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("payload_json", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_assistant_map_cache_conversation", "assistant_map_cache", ["conversation_id"])
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("token_ratio", sa.Float(), nullable=True))
    if "public_conversions" in tables:
        with op.batch_alter_table("public_conversions") as batch:
            batch.add_column(sa.Column("origin", sa.String(32), nullable=False, server_default="upload"))
    if "automation_runs" in tables and "index_job_id" in {c["name"] for c in sa.inspect(bind).get_columns("automation_runs")}:
        with op.batch_alter_table("automation_runs") as batch:
            batch.drop_column("index_job_id")

    if "knowledge_index_jobs" in tables:
        op.drop_table("knowledge_index_jobs")
    if "knowledge_chunks" in tables:
        op.drop_table("knowledge_chunks")


def downgrade() -> None:
    op.create_table(
        "knowledge_chunks",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("chunk_id", sa.String(96), nullable=False, unique=True),
        sa.Column("owner_id", sa.String(64), nullable=False), sa.Column("collection_id", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(64), nullable=False), sa.Column("run_id", sa.String(64)),
        sa.Column("revision_id", sa.String(64)), sa.Column("page_number", sa.Integer()), sa.Column("block_id", sa.String(96)),
        sa.Column("chunk_index", sa.Integer(), nullable=False, server_default="0"), sa.Column("text", sa.Text(), nullable=False),
        sa.Column("offset_start", sa.Integer(), nullable=False, server_default="0"), sa.Column("offset_end", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("token_count", sa.Integer(), nullable=False, server_default="0"), sa.Column("chunk_hash", sa.String(64), nullable=False),
        sa.Column("parser_version", sa.String(32), nullable=False, server_default="ir-v1"), sa.Column("chunker_version", sa.String(32), nullable=False, server_default="chunker-v1"),
        sa.Column("embedding_model", sa.String(96)), sa.Column("embedding_json", sa.JSON()), sa.Column("metadata_json", sa.JSON(), nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False), sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("owner_id", "collection_id", "chunk_id", name="uq_chunk_scope"),
    )
    op.create_index("ix_knowledge_chunks_owner_id", "knowledge_chunks", ["owner_id"])
    op.create_index("ix_knowledge_chunks_collection_id", "knowledge_chunks", ["collection_id"])
    op.create_index("ix_knowledge_chunks_chunk_id", "knowledge_chunks", ["chunk_id"], unique=True)
    op.create_table(
        "knowledge_index_jobs",
        sa.Column("id", sa.String(64), primary_key=True), sa.Column("owner_id", sa.String(64), nullable=False),
        sa.Column("collection_id", sa.String(64)), sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("source_json", sa.JSON(), nullable=False, server_default="{}"), sa.Column("stats_json", sa.JSON()),
        sa.Column("error_code", sa.String(64)), sa.Column("error_message", sa.Text()), sa.Column("attempt", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("fence", sa.Integer(), nullable=False, server_default="0"), sa.Column("lease_owner", sa.String(64)),
        sa.Column("lease_expires_at", sa.DateTime(timezone=True)), sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_knowledge_index_jobs_owner_id", "knowledge_index_jobs", ["owner_id"])
    op.create_index("ix_knowledge_index_jobs_status", "knowledge_index_jobs", ["status"])
    if "automation_runs" in set(sa.inspect(op.get_bind()).get_table_names()):
        with op.batch_alter_table("automation_runs") as batch:
            batch.add_column(sa.Column("index_job_id", sa.String(64), nullable=True))
    if "public_conversions" in set(sa.inspect(op.get_bind()).get_table_names()):
        with op.batch_alter_table("public_conversions") as batch:
            batch.drop_column("origin")
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("token_ratio")
    op.drop_index("ix_assistant_map_cache_conversation", table_name="assistant_map_cache")
    op.drop_table("assistant_map_cache")
    op.drop_index("ix_conversation_documents_owner", table_name="conversation_documents")
    op.drop_index("ix_conversation_documents_conversation_removed", table_name="conversation_documents")
    op.drop_table("conversation_documents")
    op.drop_index("ix_chat_attachments_sha", table_name="chat_attachments")
    op.drop_index("ix_chat_attachments_conversation", table_name="chat_attachments")
    op.drop_table("chat_attachments")
    op.drop_index("uq_collection_documents_active_conversion", table_name="collection_documents")
    op.drop_index("ix_collection_documents_owner_collection", table_name="collection_documents")
    op.drop_table("collection_documents")
