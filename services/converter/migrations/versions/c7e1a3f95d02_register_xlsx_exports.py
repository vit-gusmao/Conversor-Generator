"""register xlsx exports

Data backfill (P6-A1/D1): every run that persisted its workbook only as an
``artifacts`` row of kind ``xlsx`` gains a matching ``export_artifacts`` row
(format ``xlsx``) pointing at the same storage key and sha256, so
``available_formats`` and ``/exports`` list it. No bytes are copied.

Revision ID: c7e1a3f95d02
Revises: d5e0a7c31b92
Create Date: 2026-11-29 18:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c7e1a3f95d02"
down_revision: Union[str, Sequence[str], None] = "d5e0a7c31b92"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _resolve_filename(conn: sa.Connection, run_id: str) -> str:
    row = conn.execute(
        sa.text(
            "SELECT d.filename FROM public_conversions c"
            " JOIN public_documents d ON d.id = c.document_id"
            " WHERE c.active_run_id = :run_id"
            " LIMIT 1"
        ),
        {"run_id": run_id},
    ).first()
    stem = ""
    if row is not None and row[0]:
        stem = str(row[0]).rsplit(".", 1)[0].strip()
    if not stem:
        stem = f"conversao-{run_id}"
    return f"{stem[:240]}.xlsx"


def upgrade() -> None:
    conn = op.get_bind()
    missing = conn.execute(
        sa.text(
            "SELECT a.run_id, a.path, a.sha256, a.size_bytes, r.created_at"
            " FROM artifacts a"
            " JOIN runs r ON r.id = a.run_id"
            " WHERE a.kind = 'xlsx'"
            " AND NOT EXISTS ("
            "   SELECT 1 FROM export_artifacts e"
            "   WHERE e.run_id = a.run_id AND e.format = 'xlsx'"
            " )"
        )
    ).mappings().all()
    for item in missing:
        created_at = item["created_at"]
        conn.execute(
            sa.text(
                "INSERT INTO export_artifacts ("
                "  run_id, export_id, format, filename, mime_type, storage_key, sha256,"
                "  size_bytes, options_json, warnings_json, manifest_json, publication_status,"
                "  created_at"
                " ) VALUES ("
                "  :run_id, :export_id, 'xlsx', :filename, :mime_type, :storage_key, :sha256,"
                "  :size_bytes, '{}', '[]', '{}', 'approved', :created_at"
                " )"
            ),
            {
                "run_id": item["run_id"],
                "export_id": f"exp_{item['run_id']}"[:64],
                "filename": _resolve_filename(conn, item["run_id"]),
                "mime_type": _XLSX_MIME,
                "storage_key": item["path"],
                "sha256": item["sha256"],
                "size_bytes": item["size_bytes"],
                "created_at": created_at,
            },
        )


def downgrade() -> None:
    # Remove only the rows this backfill created (stable id pattern).
    op.execute(
        sa.text("DELETE FROM export_artifacts WHERE export_id LIKE 'exp\\_%' ESCAPE '\\' AND format = 'xlsx'")
    )
