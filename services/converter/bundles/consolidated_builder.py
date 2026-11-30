"""Consolidated sheet builder: the "Excel único" (plano 03/D4).

One row per record across documents. Columns: `Arquivo | Página | Registro`
(meta, default on) then the UNION of the fields grouped by `normalized_key`,
ordered by frequency between documents, ties by first appearance. write_only
openpyxl keeps memory constant on 1.000-document bundles.
"""

from __future__ import annotations

import csv
import io
import os
from pathlib import Path
from collections import Counter
from typing import Any, Callable, Iterable

from exports.fields_table import normalize_field_key
from exports.fields_writer import _neutralize_csv  # noqa: F401 - reused by csv path


def document_union_columns(
    documents: list[list[dict[str, Any]]],
) -> list[str]:
    """Ordered union of the field labels (frequency desc, first seen tie)."""
    freq: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    for fields in documents:
        seen_local: set[str] = set()
        for item in fields:
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key not in seen_local:
                freq[key] += 1  # once per document
                seen_local.add(key)
            if key not in first_seen:
                first_seen[key] = len(first_seen)
    ordered = sorted(freq, key=lambda key: (-freq[key], first_seen[key]))
    # Header = most frequent original spelling of the group.
    spellings: dict[str, Counter] = {key: Counter() for key in ordered}
    for fields in documents:
        for item in fields:
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key in spellings:
                spellings[key][(item.get("label") or key).strip().rstrip(":").strip()] += 1
    headers = []
    for key in ordered:
        counter = spellings[key]
        headers.append(counter.most_common(1)[0][0] if counter else key)
    return headers


def _disambiguate(headers: list[str]) -> list[str]:
    counter: Counter[str] = Counter()
    result: list[str] = []
    for header in headers:
        counter[header] += 1
        result.append(header if counter[header] == 1 else f"{header} ({counter[header]})")
    return result


def consolidate_rows(
    documents: list[tuple[str, list[dict[str, Any]]]],
    *,
    include_meta_columns: bool = True,
    one_row_per_document: bool = False,
) -> tuple[list[str], list[list[Any]], list[dict[str, Any]]]:
    """Headers + data rows + per-document notes (no-fields documents).

    Column VALUES group by `normalized_key`; the header spellings shown are
    the most frequent, disambiguated only when two DISTINCT keys share a
    spelling (e.g. "Nome" and "Nome contato" both rendered "Nome").
    """
    headers = document_union_columns([fields for _name, fields in documents])
    keys = [
        item.get("normalized_key") or normalize_field_key(item.get("label") or "")
        for item in (documents[0][1] if documents else [])
    ]
    # Rebuild key order to match the header order (union across documents).
    ordered_keys: list[str] = []
    seen: set[str] = set()
    freq: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    for fields in [fields for _name, fields in documents]:
        seen_local: set[str] = set()
        for item in fields:
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key not in seen_local:
                freq[key] += 1
                seen_local.add(key)
            if key not in first_seen:
                first_seen[key] = len(first_seen)
            if key not in seen:
                seen.add(key)
                ordered_keys.append(key)
    ordered_keys = sorted(ordered_keys, key=lambda key: (-freq[key], first_seen[key]))

    displayed = _disambiguate_headers_for_keys(ordered_keys, documents)
    meta = ["Arquivo"] + (["Página", "Registro"] if include_meta_columns else [])
    headers_out = meta + displayed

    rows: list[list[Any]] = []
    notes: list[dict[str, Any]] = []
    for name, fields in documents:
        if not fields:
            notes.append({"document": name, "reason": "NO_FIELDS_DETECTED"})
            rows.append([name] + [""] * (len(headers_out) - len(meta)) if False else [name] + [""] * len(headers_out[1:]))
            continue
        if one_row_per_document:
            grouped: dict[str, list[dict[str, Any]]] = {}
            for item in fields:
                key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
                grouped.setdefault(key, []).append(item)
            counter_index = Counter()
            values: list[Any] = [name]
            if include_meta_columns:
                values.append(fields[0].get("page_number"))
                values.append(1)
            for key in ordered_keys:
                occurrences = grouped.get(key) or []
                counter_index[key] += 1
                item = occurrences[counter_index[key] - 1] if occurrences else None
                values.append(item.get("value") if item else "")
            rows.append(values)
        else:
            records: dict[int, list[dict[str, Any]]] = {}
            for item in fields:
                records.setdefault(int(item.get("record_order") or 0), []).append(item)
            for record_order in sorted(records):
                grouped: dict[str, list[dict[str, Any]]] = {}
                for item in records[record_order]:
                    key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
                    grouped.setdefault(key, []).append(item)
                values: list[Any] = [name]
                if include_meta_columns:
                    pages = sorted({item.get("page_number") for item in records[record_order]})
                    values.append(pages[0])
                    values.append(record_order + 1)
                for key in ordered_keys:
                    occurrences = grouped.get(key) or []
                    values.append(occurrences[0].get("value") if occurrences else "")
                rows.append(values)
    return headers_out, rows, notes


def _disambiguate_headers_for_keys(
    ordered_keys: list[str], documents: list[tuple[str, list[dict[str, Any]]]]
) -> list[str]:
    spellings: dict[str, Counter] = {key: Counter() for key in ordered_keys}
    for _name, fields in documents:
        for item in fields:
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key in spellings:
                spellings[key][(item.get("label") or key).strip().rstrip(":").strip()] += 1
    counter: Counter[str] = Counter()
    headers: list[str] = []
    for key in ordered_keys:
        candidates = spellings[key]
        header = candidates.most_common(1)[0][0] if candidates else key
        counter[header] += 1
        headers.append(header if counter[header] == 1 else f"{header} ({counter[header]})")
    return headers


def build_consolidated_xlsx(
    documents: list[tuple[str, list[dict[str, Any]]]],
    *,
    filename_base: str = "consolidado",
    include_meta_columns: bool = True,
    one_row_per_document: bool = False,
) -> tuple[bytes, str]:
    """The consolidated workbook (write_only, constant memory). Returns (bytes, filename)."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    headers, rows, notes = consolidate_rows(
        documents,
        include_meta_columns=include_meta_columns,
        one_row_per_document=one_row_per_document,
    )
    workbook = Workbook(write_only=True)
    bold = Font(bold=True)

    data_sheet = workbook.create_sheet("Dados")
    data_sheet.append(headers)
    for cell in data_sheet[1]:
        cell.font = bold
    for row in rows:
        data_sheet.append(row)

    detail_sheet = workbook.create_sheet("Detalhe")
    detail_headers = ["Arquivo", "Página", "Registro", "Campo", "Valor", "Tipo", "Confiança"]
    detail_sheet.append(detail_headers)
    for cell in detail_sheet[1]:
        cell.font = bold
    for name, fields in documents:
        for item in fields:
            detail_sheet.append(
                [
                    name,
                    item.get("page_number"),
                    int(item.get("record_order") or 0) + 1,
                    item.get("label"),
                    item.get("value"),
                    item.get("value_type") or "text",
                    round(float(item.get("confidence") or 0), 3),
                ]
            )

    summary_sheet = workbook.create_sheet("Resumo")
    summary_sheet.append(["Documento", "Registros", "Campos", "Observação"])
    for cell in summary_sheet[1]:
        cell.font = bold
    for name, fields in documents:
        note = next((n for n in notes if n["document"] == name), {})
        summary_sheet.append(
            [
                name,
                len({item.get("record_order") for item in fields}) or (1 if fields else 0),
                len(fields),
                note.get("reason", ""),
            ]
        )

    buffer = io.BytesIO()
    workbook.save(buffer)
    stem = (filename_base or "consolidado").rsplit(".", 1)[0][:240] or "consolidado"
    return buffer.getvalue(), f"{stem}.xlsx"


def build_consolidated_csv(
    documents: list[tuple[str, list[dict[str, Any]]]],
    *,
    filename_base: str = "consolidado",
    include_meta_columns: bool = True,
    one_row_per_document: bool = False,
    profile: str = "excel_br",
) -> tuple[bytes, str]:
    headers, rows, _notes = consolidate_rows(
        documents,
        include_meta_columns=include_meta_columns,
        one_row_per_document=one_row_per_document,
    )
    delimiter = ";" if profile == "excel_br" else ","
    newline = "\r\n" if profile == "excel_br" else "\n"
    encoding = "utf-8-sig" if profile == "excel_br" else "utf-8"
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator=newline)
    writer.writerow(headers)
    for row in rows:
        writer.writerow([_neutralize_csv(cell) for cell in row])
    stem = (filename_base or "consolidado").rsplit(".", 1)[0][:240] or "consolidado"
    extension = "csv"
    return buffer.getvalue().encode(encoding), f"{stem}.{extension}"


def _check_cancel(cancel_check, count: int) -> None:
    if count % 256 == 0 and cancel_check is not None and cancel_check():
        raise InterruptedError("cancelled")


def _stream_headers(document_factory, cancel_check=None):
    frequency: Counter[str] = Counter()
    first_seen: dict[str, int] = {}
    spellings: dict[str, Counter[str]] = {}
    count = 0
    for _name, fields in document_factory():
        seen: set[str] = set()
        for item in fields:
            count += 1
            _check_cancel(cancel_check, count)
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key not in first_seen:
                first_seen[key] = len(first_seen)
                spellings[key] = Counter()
            if key not in seen:
                frequency[key] += 1
                seen.add(key)
            spellings[key][(item.get("label") or key).strip().rstrip(":").strip()] += 1
    keys = sorted(frequency, key=lambda key: (-frequency[key], first_seen[key]))
    headers = []
    used: Counter[str] = Counter()
    for key in keys:
        spelling = spellings[key].most_common(1)[0][0] if spellings[key] else key
        used[spelling] += 1
        headers.append(spelling if used[spelling] == 1 else f"{spelling} ({used[spelling]})")
    return keys, headers


def _data_rows(name, fields, keys, include_meta_columns, one_row_per_document, cancel_check=None):
    """Yield consolidated rows while retaining at most one record/document."""
    iterator = iter(fields)
    first = next(iterator, None)
    if first is None:
        yield [name] + [""] * (len(keys) + (2 if include_meta_columns else 0))
        return
    if one_row_per_document:
        values_by_key = {}
        page = first.get("page_number")
        for item in (first,):
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            values_by_key.setdefault(key, item.get("value"))
        count = 0
        for item in iterator:
            count += 1
            _check_cancel(cancel_check, count)
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            values_by_key.setdefault(key, item.get("value"))
        values = [name]
        if include_meta_columns:
            values.extend([page, 1])
        values.extend(values_by_key.get(key, "") for key in keys)
        yield values
        return

    current_order = int(first.get("record_order") or 0)
    record_fields = [first]
    count = 0
    for item in iterator:
        count += 1
        _check_cancel(cancel_check, count)
        order = int(item.get("record_order") or 0)
        if order != current_order:
            yield _record_row(name, record_fields, keys, include_meta_columns, current_order)
            current_order = order
            record_fields = []
        record_fields.append(item)
    yield _record_row(name, record_fields, keys, include_meta_columns, current_order)


def _record_row(name, fields, keys, include_meta_columns, record_order):
    grouped = {}
    pages = set()
    for item in fields:
        key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
        grouped.setdefault(key, item.get("value"))
        if item.get("page_number") is not None:
            pages.add(item["page_number"])
    row = [name]
    if include_meta_columns:
        row.extend([min(pages) if pages else None, record_order + 1])
    row.extend(grouped.get(key, "") for key in keys)
    return row


def write_consolidated_csv_file(
    document_factory: Callable[[], Iterable[tuple[str, Iterable[dict[str, Any]]]]],
    destination: Path,
    *,
    filename_base="consolidado",
    include_meta_columns=True,
    one_row_per_document=False,
    profile="excel_br",
    cancel_check=None,
):
    """Write CSV directly to disk; memory use is bounded by headers and one record."""
    keys, headers = _stream_headers(document_factory, cancel_check)
    output_headers = ["Arquivo"] + (["Página", "Registro"] if include_meta_columns else []) + headers
    delimiter = ";" if profile == "excel_br" else ","
    newline = "\r\n" if profile == "excel_br" else "\n"
    encoding = "utf-8-sig" if profile == "excel_br" else "utf-8"
    count = 0
    with destination.open("w", encoding=encoding, newline="") as handle:
        writer = csv.writer(handle, delimiter=delimiter, lineterminator=newline)
        writer.writerow(output_headers)
        for name, fields in document_factory():
            for row in _data_rows(name, fields, keys, include_meta_columns, one_row_per_document, cancel_check):
                count += 1
                _check_cancel(cancel_check, count)
                writer.writerow([_neutralize_csv(cell) for cell in row])
    _fsync_file(destination)
    stem = _safe_stem(filename_base)
    return f"{stem}.csv", destination.stat().st_size


def write_consolidated_xlsx_file(
    document_factory: Callable[[], Iterable[tuple[str, Iterable[dict[str, Any]]]]],
    destination: Path,
    *,
    filename_base="consolidado",
    include_meta_columns=True,
    one_row_per_document=False,
    cancel_check=None,
):
    """Write a write-only workbook to a file without retaining its row data."""
    from openpyxl import Workbook
    from openpyxl.styles import Font

    keys, headers = _stream_headers(document_factory, cancel_check)
    workbook = Workbook(write_only=True)
    bold = Font(bold=True)
    data = workbook.create_sheet("Dados")
    data_headers = ["Arquivo"] + (["Página", "Registro"] if include_meta_columns else []) + headers
    data.append([_bold_cell(data, value, bold) for value in data_headers])
    detail = workbook.create_sheet("Detalhe")
    detail_headers = ["Arquivo", "Página", "Registro", "Campo", "Valor", "Tipo", "Confiança"]
    detail.append([_bold_cell(detail, value, bold) for value in detail_headers])
    summary = workbook.create_sheet("Resumo")
    summary_headers = ["Documento", "Registros", "Campos", "Observação"]
    summary.append([_bold_cell(summary, value, bold) for value in summary_headers])
    total = 0
    for name, fields in document_factory():
        for row in _data_rows(name, fields, keys, include_meta_columns, one_row_per_document, cancel_check):
            data.append(row)
    for name, fields in document_factory():
        field_count = 0
        records = set()
        for item in fields:
            total += 1
            _check_cancel(cancel_check, total)
            field_count += 1
            records.add(int(item.get("record_order") or 0))
            detail.append([
                name, item.get("page_number"), int(item.get("record_order") or 0) + 1,
                item.get("label"), item.get("value"), item.get("value_type") or "text",
                round(float(item.get("confidence") or 0), 3),
            ])
        summary.append([name, len(records) or (1 if field_count else 0), field_count,
                        "NO_FIELDS_DETECTED" if not field_count else ""])
    workbook.save(destination)
    _fsync_file(destination)
    return f"{_safe_stem(filename_base)}.xlsx", destination.stat().st_size


def _safe_stem(filename_base):
    return (filename_base or "consolidado").rsplit(".", 1)[0][:240] or "consolidado"


def _fsync_file(path: Path):
    with path.open("rb+") as handle:
        os.fsync(handle.fileno())


def _bold_cell(worksheet, value, font):
    from openpyxl.cell import WriteOnlyCell

    cell = WriteOnlyCell(worksheet, value=value)
    cell.font = font
    return cell
