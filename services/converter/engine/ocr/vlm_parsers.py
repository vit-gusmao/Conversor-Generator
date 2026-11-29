"""VLM output parsers (plano 01/P1-T5; herdados do motor de OCR anterior).

The MiniCPM-OCR answers with plain text, an HTML table, a Markdown table or
LaTeX — each task prompt gets its own parser here, shared by the hybrid
pipeline and the fake clients.
"""

from __future__ import annotations

import html as html_module
import re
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
