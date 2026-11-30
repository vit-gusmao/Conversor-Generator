"""Region fusion: native ↔ OCR reconciliation (plano 01/§4, P1-T8).

Deterministic per region:
| # | condition                                    | result            | code              |
| 1 | no visible native words                      | OCR               | ocr_only          |
| 2 | invisible layer or >20% invalid glyphs       | OCR               | native_untrusted  |
| 3 | sim ≥ agree (0.92)                           | native            | agree             |
| 4 | mixed (0.60) ≤ sim < 0.92                    | aligned mix       | mixed             |
| 5 | sim < 0.60, native quality ≥ 0.55            | native + raster   | native_plus_raster|
| 6 | sim < 0.60, quality < 0.55                   | OCR               | ocr_preferred     |
| 7 | table category                               | TableGrid cells   | table_vlm         |

The decision travels to the audit `decisions` table and every block carries
`text_source ∈ {native, ocr, mixed}`.
"""

from __future__ import annotations

import hashlib
import statistics
import uuid
from dataclasses import dataclass

from rapidfuzz.fuzz import ratio as fuzz_ratio

from engine.hybrid.aligner import align_words, normalize_for_match, word_similarity
from engine.hybrid.aligner import AlignedWord
from engine.hybrid.types import (
    FusedRegion,
    LayoutRegion,
    NativeWord,
    RegionOcrResult,
    TableGrid,
)
from models.document import ORIGIN_NATIVE, ORIGIN_OCR

_DIGIT_RE = __import__("re").compile(r"\d")


def _text_of_words(words: list[NativeWord]) -> str:
    return " ".join(word.text for word in words)


def _digits(text: str) -> str:
    return "".join(ch for ch in text if ch.isdigit())


def _has_digit_conflict(native: list[NativeWord], ocr_lines: list[str]) -> bool:
    """Same digit count, different digits → the digit rule (§4.4)."""
    native_text = _text_of_words(native)
    ocr_text = " ".join(ocr_lines)
    native_digits = _digits(normalize_for_match(native_text))
    ocr_digits = _digits(normalize_for_match(ocr_text))
    return bool(native_digits) and native_digits != ocr_digits


def _confidence_for(aligned: AlignedWord, *, native_suspicious: bool) -> float:
    if aligned.anchor and aligned.ratio >= 0.92:
        return 0.99
    if aligned.anchor:
        return 0.85 + 0.10 * aligned.ratio
    if native_suspicious:
        return 0.50
    return 0.60


def _tokens_from(
    words: list[tuple[str, tuple[float, float, float, float], float, str]],
    page_number: int,
    engine: str,
) -> list[dict]:
    tokens: list[dict] = []
    for index, (text, bbox, confidence, origin) in enumerate(words):
        tokens.append(
            {
                "element_id": f"tok_{uuid.uuid4().hex[:10]}",
                "text": text,
                "bbox": list(bbox),
                "page_number": page_number,
                "origin": origin,
                "confidence": round(confidence, 3),
                "engine": engine,
                "index": index,
            }
        )
    return tokens


def _tokens_from_lines(
    lines: list[str], region: LayoutRegion, page_number: int, engine_name: str
) -> list[dict]:
    """Approximate word boxes for structured OCR rows with explicit cell order."""
    x0, y0, x1, y1 = region.bbox_pt
    row_height = (y1 - y0) / max(1, len(lines))
    tokens: list[dict] = []
    for row_index, line in enumerate(lines):
        words = line.split()
        if not words:
            continue
        widths = [max(1, len(word)) for word in words]
        total = sum(widths)
        left = x0
        for word, weight in zip(words, widths):
            right = left + (x1 - x0) * weight / total
            tokens.append(
                {
                    "element_id": _stable_ocr_token_id(
                        region.region_id, page_number, len(tokens), word, left, right,
                        y0 + row_index * row_height, y0 + (row_index + 1) * row_height,
                    ),
                    "text": word,
                    "bbox": [left, y0 + row_index * row_height, right, y0 + (row_index + 1) * row_height],
                    "page_number": page_number,
                    "origin": ORIGIN_OCR,
                    "confidence": 0.60,
                    "engine": engine_name,
                    "index": len(tokens),
                }
            )
            left = right
    return tokens


def _stable_ocr_token_id(
    region_id: str,
    page_number: int,
    index: int,
    text: str,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
) -> str:
    material = "|".join(
        [region_id, str(page_number), str(index), text, *(f"{value:.3f}" for value in (x0, y0, x1, y1))]
    )
    return "tok_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:12]


@dataclass
class FusionOutcome:
    fused: FusedRegion
    decision: dict


def fuse_region(
    *,
    page_number: int,
    region: LayoutRegion,
    native_words: list[NativeWord],
    ocr: RegionOcrResult | None,
    native_quality: float = 1.0,
    native_invisible: bool = False,
    invalid_glyph_ratio: float = 0.0,
    engine_name: str = "hybrid:minicpm-ocr",
) -> FusionOutcome:
    """Apply the §4 rules to one region."""
    warnings: list[str] = []
    visible_native = [word for word in native_words if word.visible and not word.suspicious]

    # Rule 7: structured VLM output preserves cell/row boundaries. OTSL can be
    # emitted even for a layout region labeled text, so use its parsed rows
    # instead of discarding it as one overlapping OCR line.
    if ocr is not None and ocr.table is not None and (
        region.category == "table" or ocr.structured_rows
    ):
        table = ocr.table
        structured_otsl = ocr.structured_rows
        token_texts = (
            _tokens_from_lines(ocr.lines, region, page_number, engine_name)
            if structured_otsl
            else _tokens_from_table(table, native_words, page_number, engine_name)
        )
        fused = FusedRegion(
            region=region,
            text="\n".join(ocr.lines) if structured_otsl else ocr.raw_text,
            tokens=token_texts,
            text_source="ocr" if structured_otsl else "mixed",
            agreement=region.score,
            decision_code="otsl_structured" if structured_otsl else "table_vlm",
            table=table,
        )
        return FusionOutcome(
            fused=fused,
            decision={
                "decision_code": "otsl_structured" if structured_otsl else "table_vlm",
                "accepted": True,
                "algorithm": "hybrid_fusion_v1",
                "subject": f"region:{region.region_id}",
                "page_number": page_number,
                "payload": {
                    "rows": table.n_rows,
                    "cols": table.n_cols,
                    "structured_rows": structured_otsl,
                },
            },
        )

    if not visible_native or native_invisible or invalid_glyph_ratio > 0.20:
        code = "native_untrusted" if (native_invisible or invalid_glyph_ratio > 0.20) else "ocr_only"
        if ocr is None:
            ocr = RegionOcrResult(
                region_id=region.region_id, raw_text="", lines=[], duration_ms=0
            )
        words_out = [
            (line, bbox, confidence, ORIGIN_OCR)
            for line, bbox, confidence in _ocr_geometry(ocr, region, visible_native)
        ]
        fused = FusedRegion(
            region=region,
            text="\n".join(ocr.lines),
            tokens=_tokens_from(words_out, page_number, engine_name),
            text_source="ocr",
            agreement=0.0,
            decision_code=code,
        )
        return FusionOutcome(
            fused=fused,
            decision={
                "decision_code": code,
                "accepted": True,
                "algorithm": "hybrid_fusion_v1",
                "subject": f"region:{region.region_id}",
                "page_number": page_number,
                "payload": {"lines": len(ocr.lines)},
            },
        )

    native_text = _text_of_words(visible_native)
    ocr_text = " ".join(ocr.lines) if ocr and ocr.lines else (ocr.raw_text if ocr else "")
    sim = fuzz_ratio(normalize_for_match(native_text), normalize_for_match(ocr_text)) / 100.0

    if sim >= 0.92:  # rule 3: agree → native wins with exact geometry
        words_out = [
            (
                word.text,
                word.bbox_pt,
                0.99,
                ORIGIN_NATIVE,
            )
            for word in visible_native
        ]
        code = "agree"
        source = "native"
        tokens = _tokens_from(words_out, page_number, engine_name)
    elif sim >= 0.60:  # rule 4: mixed → word-level alignment
        ocr_word_list = _ocr_words_from_lines(ocr)
        aligned = align_words(ocr_word_list, visible_native, region_bbox=region.bbox_pt)
        digit_conflict = _has_digit_conflict(visible_native, ocr.lines or [])
        words_out = []
        for item in aligned:
            if item.anchor:
                confidence = _confidence_for(item, native_suspicious=False)
                origin = ORIGIN_NATIVE
                text = item.native.text
                # Digit conflict: native when visible with a valid font (§4.4).
                if digit_conflict and _DIGIT_RE.search(item.native.text or ""):
                    text = item.native.text
                else:
                    text = item.text
                words_out.append((text, item.native.bbox_pt, confidence, origin))
            else:
                confidence = _confidence_for(item, native_suspicious=False)
                words_out.append((item.text, item.bbox_pt or region.bbox_pt, confidence, ORIGIN_OCR))
        code = "mixed" + ("+digit_conflict" if digit_conflict else "")
        source = "mixed"
        tokens = _tokens_from(words_out, page_number, engine_name)
    elif native_quality >= 0.55:  # rule 5: native plus raster overlay
        words_out = [(word.text, word.bbox_pt, 0.99, ORIGIN_NATIVE) for word in visible_native]
        raster_words: list[tuple[str, tuple[float, float, float, float], float, str]] = []
        if ocr is not None:
            for line, bbox, confidence in _ocr_geometry(ocr, region, visible_native):
                center_x = (bbox[0] + bbox[2]) / 2
                center_y = (bbox[1] + bbox[3]) / 2
                inside_native = any(
                    word.bbox_pt[0] <= center_x <= word.bbox_pt[2]
                    and word.bbox_pt[1] <= center_y <= word.bbox_pt[3]
                    for word in visible_native
                )
                if not inside_native:
                    raster_words.append((line, bbox, confidence, ORIGIN_OCR))
        words_out.extend(raster_words)
        code = "native_plus_raster"
        source = "mixed" if raster_words else "native"
        tokens = _tokens_from(words_out, page_number, engine_name)
    else:  # rule 6: OCR preferred
        words_out = [
            (line, bbox, confidence, ORIGIN_OCR)
            for line, bbox, confidence in _ocr_geometry(
                ocr
                or RegionOcrResult(region_id=region.region_id, raw_text="", lines=[], duration_ms=0),
                region,
                visible_native,
            )
        ]
        code = "ocr_preferred"
        source = "ocr"
        tokens = _tokens_from(words_out, page_number, engine_name)

    text = (
        ocr_text
        if source == "ocr"
        else native_text if source == "native" else "\n".join([native_text, ocr_text]).strip()
    )
    fused = FusedRegion(
        region=region,
        text=text,
        tokens=tokens,
        text_source=source,
        agreement=sim,
        decision_code=code,
    )
    return FusionOutcome(
        fused=fused,
        decision={
            "decision_code": code,
            "accepted": True,
            "algorithm": "hybrid_fusion_v1",
            "subject": f"region:{region.region_id}",
            "page_number": page_number,
            "payload": {"sim": round(sim, 4), "source": source},
        },
    )


def _ocr_words_from_lines(ocr: RegionOcrResult | None) -> list[str]:
    """OCR region text split into words (tile lines already deduplicated)."""
    if ocr is None:
        return []
    lines = ocr.lines or ([ocr.raw_text.strip()] if ocr.raw_text.strip() else [])
    return " ".join(lines).split()


def _ocr_geometry(
    ocr: RegionOcrResult,
    region: LayoutRegion,
    native_words: list[NativeWord],
) -> list[tuple[str, tuple[float, float, float, float], float]]:
    """(line, bbox, confidence) for OCR lines inside a region."""
    result: list[tuple[str, tuple[float, float, float, float], float]] = []
    lines = ocr.lines or ([ocr.raw_text.strip()] if ocr.raw_text.strip() else [])
    if not lines:
        return result
    boxes = _proportional_boxes(region.bbox_pt, len(lines))
    for index, line in enumerate(lines):
        box = boxes[index] if index < len(boxes) else region.bbox_pt
        result.append((line, box, 0.60))
    return result


def _proportional_boxes(
    bbox: tuple[float, float, float, float], count: int
) -> list[tuple[float, float, float, float]]:
    if count <= 0:
        return []
    x0, y0, x1, y1 = bbox
    height = (y1 - y0) / count
    return [(x0, y0 + index * height, x1, y0 + (index + 1) * height) for index in range(count)]


def _tokens_from_table(
    table: TableGrid,
    native_words: list[NativeWord],
    page_number: int,
    engine_name: str,
) -> list[dict]:
    """Table tokens: cells with native words whose centre falls in the cell."""
    tokens: list[dict] = []
    index = 0
    for row in table.rows:
        for cell in row:
            text = cell.text
            origin = ORIGIN_OCR
            confidence = 0.60
            # The projected cell geometry is unknown here; the page processor
            # refines it with the region bbox. Cell text wins.
            tokens.append(
                {
                    "element_id": f"tok_{uuid.uuid4().hex[:10]}",
                    "text": text,
                    "bbox": [0.0, 0.0, 0.0, 0.0],
                    "page_number": page_number,
                    "origin": origin,
                    "confidence": confidence,
                    "engine": engine_name,
                    "index": index,
                    "table_cell": True,
                }
            )
            index += 1
    return tokens
