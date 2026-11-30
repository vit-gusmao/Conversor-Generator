"""Persist the canonical bundle request used for idempotent replay checks.

Revision ID: c1d3e5f7a9b2
Revises: b9d3e7f1a6c2

Legacy rows intentionally remain NULL: accepted and skipped items are stored
separately, so their original interleaving and request body cannot be recovered
without guessing. Reusing a legacy key therefore returns a conflict.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c1d3e5f7a9b2"
down_revision: Union[str, Sequence[str], None] = "b9d3e7f1a6c2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "bundle_exports" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("bundle_exports")}
    if "request_fingerprint" not in columns:
        with op.batch_alter_table("bundle_exports") as batch:
            batch.add_column(sa.Column("request_fingerprint", sa.String(length=64), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if "bundle_exports" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("bundle_exports")}
    if "request_fingerprint" in columns:
        with op.batch_alter_table("bundle_exports") as batch:
            batch.drop_column("request_fingerprint")
