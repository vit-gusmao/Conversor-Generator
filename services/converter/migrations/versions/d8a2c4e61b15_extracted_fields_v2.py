"""extracted_fields v2 (P2-T2/D5)

Additive columns for the field spreadsheet exports: separate label/value
bboxes, the normalization key, value typing and grouping metadata.

Revision ID: d8a2c4e61b15
Revises: c7e1a3f95d02
Create Date: 2026-11-29 23:30:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d8a2c4e61b15"
down_revision: Union[str, Sequence[str], None] = "c7e1a3f95d02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_ADDITIVE = (
    sa.Column("label_bbox_json", sa.JSON(), nullable=True),
    sa.Column("value_bbox_json", sa.JSON(), nullable=True),
    sa.Column("normalized_key", sa.String(255), nullable=True),
    sa.Column("normalized_value", sa.Text(), nullable=True),
    sa.Column("number_format", sa.String(32), nullable=True),
    sa.Column("reason_codes_json", sa.JSON(), nullable=True),
    sa.Column("multiline", sa.Boolean(), nullable=False, server_default=sa.false()),
    sa.Column("line_index", sa.Integer(), nullable=False, server_default="0"),
    sa.Column("record_order", sa.Integer(), nullable=False, server_default="0"),
)


def upgrade() -> None:
    with op.batch_alter_table("extracted_fields") as batch:
        for column in _ADDITIVE:
            batch.add_column(column)


def downgrade() -> None:
    with op.batch_alter_table("extracted_fields") as batch:
        for column in reversed(_ADDITIVE):
            batch.drop_column(column.name)
