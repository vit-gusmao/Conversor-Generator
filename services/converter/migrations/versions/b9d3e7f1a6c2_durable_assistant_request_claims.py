"""Serialize assistant requests across workers and deduplicate legacy user rows."""
from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b9d3e7f1a6c2"
down_revision: Union[str, Sequence[str], None] = "a4b6c8d0e2f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if not {"chat_messages", "conversations"}.issubset(tables):
        return

    # Retain the oldest user row for each request identity. This repairs data
    # created by older workers before adding a partial unique index.
    op.execute(sa.text("""
        DELETE FROM chat_messages
        WHERE role = 'user' AND request_id IS NOT NULL
          AND id IN (
            SELECT duplicate.id
            FROM chat_messages AS duplicate
            WHERE duplicate.role = 'user' AND duplicate.request_id IS NOT NULL
              AND EXISTS (
                SELECT 1 FROM chat_messages AS earlier
                WHERE earlier.role = 'user'
                  AND earlier.conversation_id = duplicate.conversation_id
                  AND earlier.request_id = duplicate.request_id
                  AND (earlier.created_at < duplicate.created_at
                    OR (earlier.created_at = duplicate.created_at AND earlier.id < duplicate.id))
              )
          )
    """))

    op.create_table(
        "assistant_request_claims",
        sa.Column("id", sa.String(length=64), nullable=False),
        sa.Column("owner_id", sa.String(length=64), nullable=False),
        sa.Column("conversation_id", sa.String(length=64), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=False),
        sa.Column("request_payload_hash", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempt", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["conversation_id"], ["conversations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "owner_id", "conversation_id", "request_id",
            name="uq_assistant_request_claim_identity",
        ),
    )
    op.create_index("ix_assistant_request_claim_status", "assistant_request_claims", ["status"])

    index_predicate = sa.text("role = 'user' AND request_id IS NOT NULL")
    op.create_index(
        "uq_chat_messages_user_request",
        "chat_messages",
        ["conversation_id", "request_id"],
        unique=True,
        sqlite_where=index_predicate,
        postgresql_where=index_predicate,
    )

    # Backfill one durable claim per canonical legacy user row. A completed
    # assistant reply is terminal; all other old requests are retryable.
    metadata = sa.MetaData()
    claims = sa.Table("assistant_request_claims", metadata, autoload_with=op.get_bind())
    rows = op.get_bind().execute(sa.text("""
        SELECT cm.id, cm.conversation_id, cm.request_id, cm.request_payload_hash, c.owner_id
        FROM chat_messages AS cm
        JOIN conversations AS c ON c.id = cm.conversation_id
        WHERE cm.role = 'user' AND cm.request_id IS NOT NULL
        ORDER BY cm.created_at, cm.id
    """)).mappings()
    now = datetime.now(UTC)
    for row in rows:
        completed = op.get_bind().execute(
            sa.text("""
                SELECT 1 FROM chat_messages
                WHERE conversation_id = :conversation_id AND request_id = :request_id
                  AND role = 'assistant' AND status = 'completed'
                LIMIT 1
            """),
            {"conversation_id": row["conversation_id"], "request_id": row["request_id"]},
        ).first() is not None
        op.get_bind().execute(claims.insert().values(
            id=f"claim_{uuid.uuid4().hex}",
            owner_id=row["owner_id"],
            conversation_id=row["conversation_id"],
            request_id=row["request_id"],
            request_payload_hash=row["request_payload_hash"],
            status="completed" if completed else "failed",
            attempt=1,
            lease_until=None,
            created_at=now,
            updated_at=now,
        ))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    if "chat_messages" in tables:
        indexes = {item["name"] for item in inspector.get_indexes("chat_messages")}
        if "uq_chat_messages_user_request" in indexes:
            op.drop_index("uq_chat_messages_user_request", table_name="chat_messages")
    if "assistant_request_claims" in tables:
        indexes = {item["name"] for item in inspector.get_indexes("assistant_request_claims")}
        if "ix_assistant_request_claim_status" in indexes:
            op.drop_index("ix_assistant_request_claim_status", table_name="assistant_request_claims")
        op.drop_table("assistant_request_claims")
