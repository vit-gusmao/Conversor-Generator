"""VLM output parsers (plano 01/P1-T5; herdados do motor de OCR anterior).

The MiniCPM-OCR answers with plain text, an HTML table, a Markdown table or
LaTeX — each task prompt gets its own parser here, shared by the hybrid
pipeline and the fake clients.
"""

from __future__ import annotations

import html as html_module
import re
import unicodedata
from difflib import SequenceMatcher
from html.parser import HTMLParser


def strip_think(text: str) -> str:
    """Remove `<think>…</think>` blocks emitted by reasoning models."""
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL | re.IGNORECASE).strip()


def strip_code_fence(text: str) -> str:
    """Remove a wrapping markdown code fence."""
    match = re.fullmatch(
        r"```[a-zA-Z]*\s*\n(.*?)\n?```\s*", (text or "").strip(), flags=re.DOTALL
    )
    if match:
        return match.group(1).strip()
    return (text or "").strip()


def strip_html(text: str) -> str:
    """Tags out, entities decoded, row/col structure flattened."""
    text = re.sub(r"</t[dh]>", "\t", text or "", flags=re.IGNORECASE)
    text = re.sub(r"</tr>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", "", text)
    text = html_module.unescape(text)
    lines = [line.rstrip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line.strip())


def looks_like_html_table(text: str) -> bool:
    return bool(re.search(r"<\s*table|<\s*t[dhr]\b", text or "", flags=re.IGNORECASE))


def looks_like_otsl_table(text: str) -> bool:
    """MiniCPM emits OTSL markers for some tables instead of HTML tags."""
    return bool(re.search(r"<\s*otsl\s*>", text or "", flags=re.IGNORECASE))


def parse_otsl_table(text: str) -> list[list[str]]:
    """Parse MiniCPM's ``<otsl>/<fcel>/<lcel>/<ecel>/<nl>`` table form.

    Each cell marker starts a cell; ``<nl>`` ends a row. Empty cells are
    preserved because the marker sequence carries the row's column count.
    """
    if not looks_like_otsl_table(text):
        return []
    body = re.sub(r"</?otsl\s*>", "", text or "", flags=re.IGNORECASE)
    rows: list[list[str]] = []
    for raw_row in re.split(r"<\s*nl\s*>", body, flags=re.IGNORECASE):
        if not raw_row.strip():
            continue
        chunks = re.split(
            r"<\s*(?:fcel|lcel|ecel)\s*>", raw_row, flags=re.IGNORECASE
        )
        if len(chunks) < 2:
            continue
        cells = [html_module.unescape(strip_html(cell)).strip() for cell in chunks[1:]]
        rows.append(cells)
    return rows


_OTSL_FORM_LABELS = {
    "nome", "nome completo", "re", "registro", "posto", "função", "funcao",
    "data de nascimento", "data de admissão", "data de admissao", "matrícula",
    "matricula", "cpf", "rg", "cargo", "empresa",
}
_OTSL_TABLE_HEADERS = {
    "item", "data", "equipamento", "qtde", "quantidade", "ca", "validade",
    "assinatura", "descrição", "descricao", "entrega", "devolução", "devolucao",
}


def _plain(value: str) -> str:
    return " ".join((value or "").split())


def _is_otsl_header(row: list[str]) -> bool:
    filled = [_plain(cell).casefold() for cell in row if _plain(cell)]
    return len(filled) >= 3 and len(set(filled) & _OTSL_TABLE_HEADERS) >= 3


def _otsl_form_label(value: str) -> str | None:
    """Return a known form label despite common OCR accent substitutions."""
    normalized = unicodedata.normalize("NFKD", _plain(value).casefold())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = re.sub(r"[^a-z0-9]+", "", normalized.replace("�", ""))
    if not normalized:
        return None
    labels = {}
    for label in _OTSL_FORM_LABELS:
        key = unicodedata.normalize("NFKD", label.casefold())
        key = "".join(char for char in key if not unicodedata.combining(char))
        labels[re.sub(r"[^a-z0-9]+", "", key)] = label
    if normalized in labels:
        return labels[normalized]
    if len(normalized) < 4:
        return None
    closest = max(
        labels,
        key=lambda candidate: SequenceMatcher(None, normalized, candidate).ratio(),
    )
    return labels[closest] if SequenceMatcher(None, normalized, closest).ratio() >= 0.78 else None


def _otsl_form_pairs(row: list[str]) -> list[tuple[str, str]]:
    """Read label/value cells at any OTSL column, skipping empty cell markers."""
    pairs: list[tuple[str, str]] = []
    for index, cell in enumerate(row):
        if _otsl_form_label(cell) is None:
            continue
        value_index = index + 1
        while value_index < len(row) and not _plain(row[value_index]):
            value_index += 1
        if value_index >= len(row) or _otsl_form_label(row[value_index]) is not None:
            continue
        value = _plain(row[value_index])
        if value:
            pairs.append((_plain(cell), value))
    return pairs


def otsl_text_lines(rows: list[list[str]]) -> list[str]:
    """Turn structured OTSL rows into readable, field-detectable lines."""
    lines: list[str] = []
    index = 0
    while index < len(rows):
        row = [_plain(cell) for cell in rows[index]]
        if _is_otsl_header(row):
            headers = row
            index += 1
            while index < len(rows):
                values = [_plain(cell) for cell in rows[index]]
                if sum(bool(value) for value in values) < 2:
                    break
                pairs = [
                    f"{label}: {value}"
                    for label, value in zip(headers, values)
                    if label and value
                ]
                if pairs:
                    lines.append(" ".join(pairs))
                    index += 1
                    continue
                break
            continue

        pairs = _otsl_form_pairs(row)
        if pairs:
            lines.append(" ".join(f"{label}: {value}" for label, value in pairs))
            index += 1
            continue
        trimmed = list(row)
        while trimmed and not trimmed[-1]:
            trimmed.pop()
        text = " ".join(value for value in trimmed if value)
        if text:
            lines.append(text)
        index += 1
    return lines


def otsl_data_table(rows: list[list[str]]) -> list[list[str]]:
    """Select the contiguous data grid after an identifiable OTSL header."""
    for index, row in enumerate(rows[:-1]):
        if not _is_otsl_header(row):
            continue
        selected = [list(row)]
        for candidate in rows[index + 1 :]:
            values = [_plain(cell) for cell in candidate]
            if sum(bool(value) for value in values) < 2:
                break
            selected.append(values)
        if len(selected) > 1:
            return selected
    return []


class _TableParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []

    def handle_starttag(self, tag, attrs):
        if tag.lower() == "tr":
            self.rows.append([])

    def handle_data(self, data):
        if self.rows and data.strip():
            self.rows[-1].append(data.strip())


def parse_html_table(html: str) -> list[list[str]]:
    """Rows of cell texts from an HTML table (spans ignored, text kept)."""
    parser = _TableParser()
    parser.feed(html or "")
    return [row for row in parser.rows if row]


# ---------------------------------------------------------------------------
# Markdown tables
# ---------------------------------------------------------------------------

_MD_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_MD_SEPARATOR = re.compile(r"^\s*\|?[\s:|-]+\|?\s*$")


def parse_markdown_table(text: str) -> list[list[str]]:
    """Rows from a GitHub-flavoured markdown table (separator row dropped)."""
    rows: list[list[str]] = []
    for line in (text or "").splitlines():
        match = _MD_ROW.match(line)
        if not match:
            continue
        if _MD_SEPARATOR.match(line):
            continue
        cells = [cell.strip() for cell in match.group(1).split("|")]
        if any(cell for cell in cells):
            rows.append(cells)
    return rows


def looks_like_markdown_table(text: str) -> bool:
    return any(_MD_ROW.match(line) for line in (text or "").splitlines())


# ---------------------------------------------------------------------------
# Normalization into a TableGrid
# ---------------------------------------------------------------------------

from engine.hybrid.types import TableGrid, TableCell  # noqa: E402


def normalize_table(rows: list[list[str]]) -> TableGrid | None:
    """Rows of strings → TableGrid (empty rows dropped)."""
    clean = [[(cell or "").strip() for cell in row] for row in rows]
    clean = [row for row in clean if any(row)]
    if not clean:
        return None
    return TableGrid(rows=[[TableCell(text=cell) for cell in row] for row in clean])


def parse_text_lines(text: str) -> list[str]:
    """Plain text → non-empty lines (repeated blanks collapsed)."""
    lines = [line.strip() for line in strip_code_fence(strip_think(text or "")).splitlines()]
    result: list[str] = []
    for line in lines:
        if line:
            result.append(line)
    return result
