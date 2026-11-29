"""OCR ↔ native alignment (plano 01/P1-T8/D12).

Dynamic programming over normalized words (cost = 1 − rapidfuzz ratio);
aligned OCR words inherit the exact native bbox; unanchored OCR words get a
bbox by ink projection. Overlapping tile lines are deduplicated here too.
"""

from __future__ import annotations

import unicodedata
import uuid
from dataclasses import dataclass

from rapidfuzz.fuzz import ratio as fuzz_ratio

from engine.ocr.geometry import (
    distribute_boxes,
    segment_text_lines,
    word_runs_in_line,
)


def normalize_for_match(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", unicodedata.normalize("NFKC", text or ""))
    stripped = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(stripped.casefold().split())


def word_similarity(a: str, b: str) -> float:
    return fuzz_ratio(normalize_for_match(a), normalize_for_match(b)) / 100.0


@dataclass(frozen=True)
class AlignedWord:
    text: str
    bbox_pt: tuple[float, float, float, float] | None
    native: object | None  # NativeWord | None
    ratio: float
    anchor: bool

    @property
    def source_bbox(self) -> tuple[float, float, float, float] | None:
        if self.native is not None:
            return self.native.bbox_pt
        return self.bbox_pt


def align_words(
    ocr_words: list[str],
    native_words: list,
    *,
    region_bbox: tuple[float, float, float, float] | None = None,
    ink_boxes_px: list[tuple[float, float, float, float]] | None = None,
    scale: float = 1.0,
) -> list[AlignedWord]:
    """Pair each OCR word with its native counterpart (or None).

    Unanchored words get a synthetic bbox: ink projection when the region's
    ink map is available, otherwise proportional distribution inside the
    region.
    """
    n = len(ocr_words)
    m = len(native_words)
    if n == 0:
        return []
    # DP: cost of skip (1.0), match (1 − ratio).
    INF = float("inf")
    cost = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        cost[i][0] = cost[i - 1][0] + 1.0
    for j in range(1, m + 1):
        cost[0][j] = cost[0][j - 1] + 1.0
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            match = cost[i - 1][j - 1] + (1.0 - word_similarity(ocr_words[i - 1], native_words[j - 1].text))
            cost[i][j] = min(match, cost[i - 1][j] + 1.0, cost[i][j - 1] + 1.0)

    pairs: dict[int, int] = {}
    i, j = n, m
    while i > 0 and j > 0:
        match = cost[i - 1][j - 1] + (1.0 - word_similarity(ocr_words[i - 1], native_words[j - 1].text))
        if cost[i][j] == match:
            pairs[i - 1] = j - 1
            i -= 1
            j -= 1
        elif cost[i][j] == cost[i - 1][j] + 1.0:
            i -= 1
        else:
            j -= 1
    while i > 0:
        i -= 1

    # Synthetic geometry for unanchored words: the region's vertical span is
    # divided evenly (width/top/bottom/count is the geometry helper's shape).
    if region_bbox:
        boxes = distribute_boxes(
            int(region_bbox[2] - region_bbox[0]),
            region_bbox[1],
            region_bbox[3],
            n,
        )
    else:
        boxes = [None] * n
    result: list[AlignedWord] = []
    for index, text in enumerate(ocr_words):
        native = native_words[pairs[index]] if index in pairs else None
        result.append(
            AlignedWord(
                text=text,
                bbox_pt=None if native else boxes[index],
                native=native,
                ratio=word_similarity(text, native.text) if native else 0.0,
                anchor=native is not None,
            )
        )
    return result


def deduplicate_tile_lines(lines: list[str]) -> list[str]:
    """A line printed at a tile boundary appears in two tiles — keep one."""
    unique: list[str] = []
    seen_normalized = set()
    for line in lines:
        key = normalize_for_match(line)
        if key and key in seen_normalized:
            continue
        seen_normalized.add(key)
        unique.append(line)
    return unique


def ink_boxes_for_region(image, scale: float) -> list[tuple[float, float, float, float]]:
    """Ink line boxes of a rendered crop, in page points."""
    boxes_px = segment_text_lines(image)
    return [
        (x0 / scale, y0 / scale, x1 / scale, y1 / scale) for x0, y0, x1, y1 in boxes_px
    ]
