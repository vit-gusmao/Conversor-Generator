"""bundles and batch options (plano 03/P3-T2)

New `bundle_exports` table; `engine_jobs.job_type` dispatch column; batch
options for auto-sealing and the consolidated "Excel único".

Revision ID: c9b3e5f72a84
Revises: d8a2c4e61b15
Create Date: 2026-11-30 00:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c9b3e5f72a84"
down_revision: Union[str, Sequence[str], None] = "d8a2c4e61b15"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "bundle_exports",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True),
        sa.Column("bundle_id", sa.String(64), nullable=False, unique=True),
        sa.Column("owner_id", sa.String(64), nullable=False, index=True),
        sa.Column("batch_id", sa.String(64), nullable=True, index=True),
        sa.Column("kind", sa.String(16), nullable=False),  # zip | consolidated
        sa.Column("formats_json", sa.JSON(), nullable=False, default=list),
        sa.Column("consolidated_format", sa.String(16), nullable=True),
        sa.Column("options_json", sa.JSON(), nullable=False, default=dict),
        sa.Column("items_json", sa.JSON(), nullable=False, default=list),
        sa.Column("status", sa.String(16), nullable=False, default="queued", index=True),
        sa.Column("progress", sa.Float, nullable=False, default=0.0),
        sa.Column("storage_key", sa.String(512), nullable=True),
        sa.Column("filename", sa.String(255), nullable=True),
        sa.Column("mime_type", sa.String(128), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=True),
        sa.Column("size_bytes", sa.BigInteger().with_variant(sa.Integer, "sqlite"), nullable=True),
        sa.Column("included_count", sa.Integer, nullable=False, default=0),
        sa.Column("skipped_json", sa.JSON(), nullable=False, default=list),
        sa.Column("error_code", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(64), nullable=True),
        sa.UniqueConstraint("owner_id", "idempotency_key", name="uq_bundle_idempotency"),
    )
    with op.batch_alter_table("engine_jobs") as batch:
        batch.add_column(sa.Column("job_type", sa.String(24), nullable=False, server_default="conversion"))
    with op.batch_alter_table("public_batches") as batch:
        batch.add_column(sa.Column("options_json", sa.JSON(), nullable=True))
        batch.add_column(sa.Column("auto_seal", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch.add_column(sa.Column("last_item_at", sa.DateTime(timezone=True), nullable=True))
    op.create_index("ix_engine_jobs_type_state", "engine_jobs", ["job_type", "state"])
    op.create_index(
        "uq_bundle_active_per_owner",
        "bundle_exports",
        ["owner_id"],
        unique=True,
        sqlite_where=sa.text("status IN ('queued', 'running')"),
        postgresql_where=sa.text("status IN ('queued', 'running')"),
    )


def downgrade() -> None:
    op.drop_index("uq_bundle_active_per_owner", table_name="bundle_exports")
    op.drop_index("ix_engine_jobs_type_state", table_name="engine_jobs")
    with op.batch_alter_table("public_batches") as batch:
        batch.drop_column("last_item_at")
        batch.drop_column("auto_seal")
        batch.drop_column("options_json")
    with op.batch_alter_table("engine_jobs") as batch:
        batch.drop_column("job_type")
    op.drop_table("bundle_exports")
