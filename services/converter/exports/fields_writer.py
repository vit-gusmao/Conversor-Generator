"""Field spreadsheet writers: fields_xlsx and fields_csv (plano 02/P2-T4).

The "Nome: José da Silva" contract — wide sheet "Campos" with one row per
record, the detail sheet, the text sheet and the CSV profiles. Reuses the
workbook's formula-neutralisation and illegal-character protections
(`engine/excel/writer.py`).
"""

from __future__ import annotations

import csv
import io
from collections.abc import Callable
from datetime import date, datetime
from typing import Any

from engine.excel.writer import _force_literal_text, sanitize_text
from exports.base import ExportError, ExportOptions, ExportResult
from exports.fields_table import (
    build_field_columns,
    long_table,
    text_table,
    value_is_identity,
    wide_table,
)

MAX_CELL_CHARS = 32_767

_XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _clip(value: Any) -> tuple[Any, bool]:
    """32.767-character cell limit (aviso `FIELD_VALUE_TRUNCATED`)."""
    if isinstance(value, str) and len(value) > MAX_CELL_CHARS:
        return value[:MAX_CELL_CHARS], True
    return value, False


def _prepare_cell(value: Any, *, typed: bool) -> Any:
    """Excel value with the workbook's safety rules.

    Text starting with a formula operator is stored as literal text; identity
    values (CPF/CNPJ/CEP/telefone) stay text; XML-illegal characters become
    U+FFFD. Numbers/dates only when normalization confidence ≥ 0.9 (already
    decided at persist time by `value_type`).
    """
    if value is None:
        return None
    if typed and isinstance(value, (int, float, date, datetime)):
        return value
    text = sanitize_text(str(value))
    clipped, _truncated = _clip(text)
    if typed and isinstance(value, str) and value_type_is_numeric(value):
        return numeric_of(value)
    if value_is_identity(text) or text.startswith(("=", "+", "-", "@")):
        return text
    return clipped


def value_type_is_numeric(value: str) -> bool:
    from exports.fields_table import normalize_field_key  # noqa: F401 - typing aid

    return False


def numeric_of(value: str) -> Any:
    try:
        return float(value.replace(".", "").replace(",", "."))
    except (ValueError, AttributeError):
        return value


def export_fields_xlsx(
    fields: list[dict[str, Any]],
    text_plan_pages: list[dict[str, Any]],
    options: ExportOptions | None = None,
    *,
    filename_base: str = "documento",
) -> ExportResult:
    options = options or ExportOptions(format="fields_xlsx")
    warnings: list[dict[str, Any]] = []
    manifest: dict[str, Any] = {"sheets": ["Campos", "Campos (detalhe)", "Texto"]}

    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font
        from openpyxl.utils import get_column_letter
    except Exception as exc:  # noqa: BLE001
        raise ExportError("EXPORT_FAILED", f"openpyxl indisponível: {exc}") from exc

    include_meta = bool((options.to_dict() or {}).get("include_meta_columns", False))
    wide_headers, wide_rows = wide_table(
        fields, include_meta_columns=include_meta, typed_values=True
    )
    if not fields:
        warnings.append(
            {
                "code": "NO_FIELDS_DETECTED",
                "message": "Nenhum campo rótulo/valor foi detectado neste documento.",
            }
        )
    long_headers, long_rows = long_table(fields)
    text_headers, text_rows = text_table(text_plan_pages)

    workbook = Workbook()
    bold = Font(bold=True)

    # -- "Campos" ------------------------------------------------------- #
    sheet = workbook.active
    sheet.title = "Campos"
    if fields:
        sheet.append(wide_headers)
        for cell in sheet[1]:
            cell.font = bold
        for row in wide_rows:
            sheet.append([_prepare_cell(value, typed=True) for value in row])
        columns = build_field_columns(fields)
        column_positions = {
            (column.key, column.occurrence): index + (1 if include_meta else 0)
            for index, column in enumerate(columns)
        }
        record_order_values = sorted({int(item.get("record_order") or 0) for item in fields})
        for row_index, record_order in enumerate(record_order_values, start=2):
            seen: dict[str, int] = {}
            for item in fields:
                if int(item.get("record_order") or 0) != record_order:
                    continue
                key = item.get("normalized_key") or ""
                occurrence = seen.get(key, 0)
                seen[key] = occurrence + 1
                column = column_positions.get((key, occurrence))
                if column is not None and item.get("number_format") and item.get("value_type") not in {
                    "text", "code", "identifier", "competencia"
                }:
                    sheet.cell(row=row_index, column=column + 1).number_format = item["number_format"]
        # Formula injection guard (workbook parity): text starting with an
        # operator stays a literal string.
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith(("=", "+", "-", "@")):
                    _force_literal_text(cell, cell.value)
        sheet.freeze_panes = "A2"
        sheet.auto_filter.ref = sheet.dimensions
        for index, header in enumerate(wide_headers, start=1):
            width = max(10, min(60, len(str(header)) + 8))
            column_cells = [str(row[index - 1]) if row[index - 1] is not None else "" for row in wide_rows]
            if column_cells:
                width = max(width, min(60, max(len(v) for v in column_cells) + 2))
            sheet.column_dimensions[get_column_letter(index)].width = width
    else:
        sheet.append(["Nenhum campo rótulo/valor foi detectado neste documento."])

    # -- "Campos (detalhe)" ---------------------------------------------- #
    detail = workbook.create_sheet("Campos (detalhe)")
    detail.append(long_headers)
    for cell in detail[1]:
        cell.font = bold
    for row in long_rows:
        detail.append([_prepare_cell(value, typed=False) for value in row])
    detail.freeze_panes = "A2"

    # -- "Texto" ----------------------------------------------------------- #
    text_sheet = workbook.create_sheet("Texto")
    text_sheet.append(text_headers)
    for cell in text_sheet[1]:
        cell.font = bold
    for row in text_rows:
        appended = []
        for value in row:
            text, truncated = _clip(sanitize_text(str(value if value is not None else "")))
            if truncated:
                warnings.append(
                    {
                        "code": "FIELD_VALUE_TRUNCATED",
                        "message": "Texto da página excedeu 32.767 caracteres e foi truncado.",
                    }
                )
            appended.append(text)
        text_sheet.append(appended)
    text_sheet.column_dimensions["B"].width = 100

    buffer = io.BytesIO()
    workbook.save(buffer)
    data = buffer.getvalue()
    stem = (filename_base or "documento").rsplit(".", 1)[0][:240] or "documento"
    return ExportResult(
        format="fields_xlsx",
        filename=f"{stem}_campos.xlsx",
        data=data,
        mime_type=_XLSX_MIME,
        warnings=warnings,
        manifest=manifest,
        options=options.to_dict(),
    )


def _csv_renderer(profile: str, delimiter: str | None) -> Callable[..., str]:
    """`excel_br` (default): `;`, UTF-8 BOM, CRLF. `interoperable`: `,`, LF."""
    if profile == "excel_br":
        delimiter = delimiter or ";"
        newline = "\r\n"
        encoding = "utf-8-sig"
    else:
        delimiter = delimiter or ","
        newline = "\n"
        encoding = "utf-8"

    def render(rows: list[list[Any]], headers: list[str] | None = None) -> str:
        buffer = io.StringIO()
        writer = csv.writer(buffer, delimiter=delimiter, lineterminator=newline)
        if headers:
            writer.writerow(headers)
        for row in rows:
            writer.writerow([_neutralize_csv(cell) for cell in row])
        return buffer.getvalue()

    def encode(text: str) -> bytes:
        return text.encode(encoding)

    render.encode = encode  # type: ignore[attr-defined]
    return render


def _neutralize_csv(value: Any) -> Any:
    """Formula neutralisation ('=…' → '=… literal) + XML safety (D3)."""
    if value is None:
        return ""
    text = sanitize_text(str(value))
    if text.startswith(("=", "+", "-", "@")):
        return f"'{text}"
    clipped, _ = _clip(text)
    return clipped


def export_fields_csv(
    fields: list[dict[str, Any]],
    text_plan_pages: list[dict[str, Any]],
    options: ExportOptions | None = None,
    *,
    filename_base: str = "documento",
) -> ExportResult:
    options = options or ExportOptions(format="fields_csv", csv_profile="excel_br")
    warnings: list[dict[str, Any]] = []
    raw = options.to_dict() or {}
    profile = str(raw.get("csv_profile") or "excel_br")
    layout = str(raw.get("layout") or "wide")
    include_meta = bool(raw.get("include_meta_columns", False))

    if layout == "long":
        headers, rows = long_table(fields)
    else:
        headers, rows = wide_table(fields, include_meta_columns=include_meta)
    if not fields:
        warnings.append(
            {
                "code": "NO_FIELDS_DETECTED",
                "message": "Nenhum campo rótulo/valor foi detectado neste documento.",
            }
        )

    renderer = _csv_renderer(profile, raw.get("csv_delimiter"))
    body = renderer(rows, headers if fields else None)
    data = renderer.encode(body)  # type: ignore[attr-defined]
    stem = (filename_base or "documento").rsplit(".", 1)[0][:240] or "documento"
    return ExportResult(
        format="fields_csv",
        filename=f"{stem}_campos.csv",
        data=data,
        mime_type="text/csv; charset=utf-8",
        warnings=warnings,
        manifest={"profile": profile, "layout": layout},
        options=options.to_dict(),
    )
