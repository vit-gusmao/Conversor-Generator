"""Field-spreadsheet table builders (plano 02/D2/D3, P2-T4).

Wide layout: one row per record, columns = union of the labels (first
appearance order), duplicates disambiguated as `Nome (2)`. Long layout: one
row per field (`Registro | Página | Seção | Campo | Valor | Tipo | Confiança
| Separador`). Column grouping uses `normalized_key` so "Endereço:" and
"ENDERECO" land in the same column; the displayed header is the most frequent
original spelling.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

IDENTITY_VALUE_RE = re.compile(r"^[\d.\s,/()-]{8,}$")


@dataclass
class FieldColumn:
    """One spreadsheet column (a group of identical normalized labels)."""

    key: str
    header: str
    spellings: Counter = field(default_factory=Counter)
    first_seen: int = 0


def normalize_field_key(label: str) -> str:
    import unicodedata

    decomposed = unicodedata.normalize("NFKD", label or "")
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    key = " ".join(stripped.casefold().replace(":", " ").split())
    return key[:255]


def value_is_identity(value: str) -> bool:
    """CPF/CNPJ/CEP/telefone-like: always text, never numeric (D2)."""
    return bool(IDENTITY_VALUE_RE.match((value or "").strip()))


def build_field_columns(fields: list[dict[str, Any]]) -> list[FieldColumn]:
    """Ordered column groups (first appearance across records)."""
    columns: list[FieldColumn] = []
    by_key: dict[str, FieldColumn] = {}
    order = 0
    for item in fields:
        key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
        column = by_key.get(key)
        if column is None:
            column = FieldColumn(key=key, header=(item.get("label") or key).strip().rstrip(":").strip())
            column.first_seen = order
            by_key[key] = column
            columns.append(column)
        spelling = (item.get("label") or key).strip().rstrip(":").strip()
        column.spellings[spelling] += 1
        order += 1
    for column in columns:
        # The most frequent original spelling is the displayed header.
        column.header = column.spellings.most_common(1)[0][0] if column.spellings else column.key
    return columns


def disambiguate_headers(columns: list[FieldColumn]) -> list[str]:
    """`Nome`, `Nome (2)`, `Nome (3)`… when normalized keys repeat."""
    counter: Counter[str] = Counter()
    headers: list[str] = []
    for column in columns:
        base = column.header or column.key or "campo"
        counter[base] += 1
        headers.append(base if counter[base] == 1 else f"{base} ({counter[base]})")
    return headers


def wide_table(
    fields: list[dict[str, Any]],
    *,
    include_meta_columns: bool = False,
    record_ids: list[str] | None = None,
) -> tuple[list[str], list[list[Any]]]:
    """Headers + rows of the "Campos" sheet (D2)."""
    columns = build_field_columns(fields)
    headers = disambiguate_headers(columns)
    key_of_column = [column.key for column in columns]

    record_order_values = sorted({int(item.get("record_order") or 0) for item in fields})
    rows: list[list[Any]] = []
    for index, record_order in enumerate(record_order_values):
        row: list[Any] = []
        if include_meta_columns:
            row.insert(0, index + 1)
        record_fields = [
            item for item in fields if int(item.get("record_order") or 0) == record_order
        ]
        seen_in_record: Counter[str] = Counter()
        cell_by_column: dict[int, Any] = {}
        for item in record_fields:
            key = item.get("normalized_key") or normalize_field_key(item.get("label") or "")
            if key in key_of_column:
                seen_in_record[key] += 1
                position = key_of_column.index(key)
                # Repeated label inside the same record → keep the FIRST; the
                # disambiguation `Nome (2)` applies across records.
                if seen_in_record[key] == 1:
                    cell_by_column[position] = item.get("value")
        row.extend(cell_by_column.get(position) for position in range(len(columns)))
        rows.append(row)
    if include_meta_columns:
        headers = ["Registro"] + headers
    return headers, rows


def long_table(fields: list[dict[str, Any]]) -> tuple[list[str], list[list[Any]]]:
    """Headers + rows of the "Campos (detalhe)" sheet (D2/longa)."""
    headers = ["Registro", "Página", "Seção", "Campo", "Valor", "Tipo", "Confiança", "Separador"]
    rows: list[list[Any]] = []
    for item in fields:
        rows.append(
            [
                int(item.get("record_order") or 0) + 1,
                int(item.get("page_number") or 0),
                item.get("section") or "",
                item.get("label"),
                item.get("value"),
                item.get("value_type") or "text",
                round(float(item.get("confidence") or 0), 3),
                item.get("separator") or "colon",
            ]
        )
    return headers, rows


def text_table(text_plan_pages: list[dict[str, Any]]) -> tuple[list[str], list[list[Any]]]:
    """Headers + rows of the "Texto" sheet (`Página | Texto`)."""
    headers = ["Página", "Texto"]
    rows: list[list[Any]] = []
    for page in text_plan_pages:
        rows.append([int(page.get("page_number") or 0), (page.get("text") or "").strip()])
    return headers, rows
