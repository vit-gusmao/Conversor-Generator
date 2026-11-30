"""Calendar v2, output policy, source scopes and global automation settings.

Revision ID: e4b7a2c9d601
Revises: f5a7c1d9e204
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e4b7a2c9d601"
down_revision: Union[str, Sequence[str], None] = "f5a7c1d9e204"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "source_roots" in tables:
        cols = {c["name"] for c in sa.inspect(bind).get_columns("source_roots")}
        with op.batch_alter_table("source_roots") as batch:
            if "access" not in cols:
                batch.add_column(sa.Column("access", sa.String(16), nullable=False, server_default="read"))
            if "scope" not in cols:
                batch.add_column(sa.Column("scope", sa.String(16), nullable=False, server_default="directory"))
    if "automation_schedules" in tables:
        cols = {c["name"] for c in sa.inspect(bind).get_columns("automation_schedules")}
        with op.batch_alter_table("automation_schedules") as batch:
            if "rule_version" not in cols:
                batch.add_column(sa.Column("rule_version", sa.Integer(), nullable=False, server_default="1"))
            if "outputs_json" not in cols:
                batch.add_column(sa.Column("outputs_json", sa.JSON(), nullable=False, server_default="{}"))
    if "automation_runs" in tables:
        cols = {c["name"] for c in sa.inspect(bind).get_columns("automation_runs")}
        if "output_report_json" not in cols:
            with op.batch_alter_table("automation_runs") as batch:
                batch.add_column(sa.Column("output_report_json", sa.JSON(), nullable=False, server_default="{}"))
    if "source_imports" in tables:
        cols = {c["name"] for c in sa.inspect(bind).get_columns("source_imports")}
        if "outputs_json" not in cols:
            with op.batch_alter_table("source_imports") as batch:
                batch.add_column(sa.Column("outputs_json", sa.JSON(), nullable=False, server_default="{}"))
    if "automation_settings" not in tables:
        op.create_table(
            "automation_settings",
            sa.Column("key", sa.String(64), primary_key=True),
            sa.Column("value_json", sa.JSON(), nullable=False, server_default="{}"),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        )


def downgrade() -> None:
    bind = op.get_bind()
    tables = set(sa.inspect(bind).get_table_names())
    if "automation_settings" in tables:
        op.drop_table("automation_settings")
    for table, column in (("source_roots", "scope"), ("source_roots", "access"),
                          ("automation_schedules", "outputs_json"), ("automation_schedules", "rule_version"),
                          ("automation_runs", "output_report_json"), ("source_imports", "outputs_json")):
        if table in set(sa.inspect(bind).get_table_names()):
            cols = {c["name"] for c in sa.inspect(bind).get_columns(table)}
            if column in cols:
                with op.batch_alter_table(table) as batch:
                    batch.drop_column(column)
