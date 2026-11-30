"""Persist assistant request payload fingerprints for safe retry handling."""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4b6c8d0e2f1"
down_revision: Union[str, Sequence[str], None] = "e4b7a2c9d601"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if "chat_messages" not in sa.inspect(op.get_bind()).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_messages")}
    if "request_payload_hash" not in columns:
        with op.batch_alter_table("chat_messages") as batch:
            batch.add_column(sa.Column("request_payload_hash", sa.String(length=64), nullable=True))


def downgrade() -> None:
    if "chat_messages" not in sa.inspect(op.get_bind()).get_table_names():
        return
    columns = {column["name"] for column in sa.inspect(op.get_bind()).get_columns("chat_messages")}
    if "request_payload_hash" in columns:
        with op.batch_alter_table("chat_messages") as batch:
            batch.drop_column("request_payload_hash")
