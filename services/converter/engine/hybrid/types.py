"""Data structures of the mandatory hybrid pipeline (plano 01).

All geometry uses PDF points with the origin at the top-left of the page and
y growing downwards — the same space pdfplumber and PyMuPDF report after the
`_work_copy` rotation is applied.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Category = Literal[
    "text", "title", "header", "footer", "table", "formula", "figure", "caption", "seal", "list"
]
WordSource = Literal["pdfplumber", "pymupdf", "both"]
RegionSource = Literal["layout", "residual", "embedded_image"]
PromptKind = Literal["text", "table", "formula", "skip"]


@dataclass(frozen=True)
class NativeWord:
    """One word from a native text layer, reconciled across readers."""

    text: str
    bbox_pt: tuple[float, float, float, float]  # x0, y0, x1, y1
    source: WordSource
    font: str | None = None
    size: float | None = None
    block_no: int | None = None
    line_no: int | None = None
    word_no: int | None = None
    visible: bool = True
    suspicious: bool = False


@dataclass(frozen=True)
class EmbeddedImage:
    """An embedded image extracted as PNG together with its page placement."""

    xref: int
    bbox_pt: tuple[float, float, float, float]
    transform: tuple[float, float, float, float, float, float]
    width_px: int
    height_px: int
    png: bytes


@dataclass(frozen=True)
class LayoutRegion:
    """A reading region, from the layout model, a residual or an embedded image."""

    region_id: str
    label_raw: str
    category: Category
    score: float
    bbox_pt: tuple[float, float, float, float]
    polygon_pt: tuple[tuple[float, float], ...] | None = None
    reading_index: int = 0
    source: RegionSource = "layout"


@dataclass(frozen=True)
class RegionPlan:
    """How one region will be read by the VLM."""

    region: LayoutRegion
    zoom: float
    dpi_effective: float
    tiles: list[tuple[float, float, float, float]]
    native_words: list[NativeWord]
    prompt_kind: PromptKind


@dataclass(frozen=True)
class RegionOcrResult:
    """The raw VLM output for one region (after parsing)."""

    region_id: str
    raw_text: str
    lines: list[str]
    table: "TableGrid | None" = None
    structured_rows: bool = False
    latex: str | None = None
    duration_ms: int = 0
    model: str = ""
    tiles: int = 1
    error: str | None = None


@dataclass(frozen=True)
class TableGrid:
    """A parsed table: rows of cells with optional span bookkeeping."""

    rows: list[list["TableCell"]]

    @property
    def n_rows(self) -> int:
        return len(self.rows)

    @property
    def n_cols(self) -> int:
        return max((len(row) for row in self.rows), default=0)


@dataclass(frozen=True)
class TableCell:
    text: str
    rowspan: int = 1
    colspan: int = 1


@dataclass(frozen=True)
class FusedRegion:
    """The region after OCR/native reconciliation (§4 of plano 01)."""

    region: LayoutRegion
    text: str
    tokens: list[dict] = field(default_factory=list)  # Token dicts (engine contract)
    text_source: Literal["native", "ocr", "mixed"] = "native"
    agreement: float = 0.0
    decision_code: str = "agree"
    table: TableGrid | None = None


@dataclass(frozen=True)
class HybridPageResult:
    """Everything the page processor produced, consumed by `_process_page`."""

    page_number: int
    regions: list[FusedRegion]
    coverage_ratio: float
    timings: dict[str, int]
    warnings: list[str]
    ocr_failures: list[str] = field(default_factory=list)
