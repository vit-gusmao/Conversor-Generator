"""Dual native text layer: pdfplumber + PyMuPDF reconciled (plano 01/D3).

Both readers report words in PDF points with the origin at the top-left and y
downwards on the *visual* (rotated) page, which is the space `_work_copy`
hands to the pipeline. `reconcile_words` matches the two readings so the
fusion knows which words both engines agree on, which came from one reader
only, and which are suspicious (same box, different text).
"""

from __future__ import annotations

import unicodedata

from engine.hybrid.types import NativeWord, WordSource


def _normalize(text: str) -> str:
    return " ".join((unicodedata.normalize("NFKC", text or "")).split())


def _iou(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    if x1 <= x0 or y1 <= y0:
        return 0.0
    inter = (x1 - x0) * (y1 - y0)
    area_a = max(0.0, a[2] - a[0]) * max(0.0, a[3] - a[1])
    area_b = max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


def extract_plumber_words(plumber_page) -> list[NativeWord]:
    """Words with geometry, font and visibility from the pdfplumber page.

    On a rotated page pdfplumber reports `extract_words` in the unrotated
    space; the pipeline feeds the visual copy, so rotated characters are
    regrouped by the caller (same approach as `native_text._extract_rotated_words`).
    """
    try:
        raw = plumber_page.extract_words(
            x_tolerance=3,
            y_tolerance=3,
            keep_blank_chars=False,
            use_text_flow=False,
            extra_attrs=["fontname", "size"],
        )
    except Exception:  # noqa: BLE001 - a broken layer must not abort the run
        return []
    words: list[NativeWord] = []
    for index, item in enumerate(raw):
        try:
            words.append(
                NativeWord(
                    text=str(item.get("text") or ""),
                    bbox_pt=(
                        float(item["x0"]),
                        float(item["top"]),
                        float(item["x1"]),
                        float(item["bottom"]),
                    ),
                    source="pdfplumber",
                    font=item.get("fontname"),
                    size=float(item["size"]) if item.get("size") is not None else None,
                    line_no=index,
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return words


def extract_pymupdf_words(page) -> list[NativeWord]:
    """Words + fonts + glyph health via PyMuPDF `words` and `rawdict`."""
    try:
        raw = page.get_text("words", sort=False)
    except Exception:  # noqa: BLE001
        raw = []
    suspicious_boxes: set[tuple[float, float, float, float]] = set()
    try:
        rawdict = page.get_text("rawdict")
        for block in rawdict.get("blocks") or []:
            for line in block.get("lines") or []:
                for span in line.get("spans") or []:
                    text = span.get("text") or ""
                    glyphs = span.get("chars") or span.get("glyphs") or []
                    bad = sum(
                        1
                        for glyph in glyphs
                        if glyph.get("c") in ("\ufffd",) or str(glyph.get("c", "")).startswith("(cid:")
                    )
                    if glyphs and bad / max(1, len(glyphs)) > 0.2:
                        bbox = span.get("bbox")
                        if bbox:
                            suspicious_boxes.add(tuple(round(v, 2) for v in bbox))
    except Exception:  # noqa: BLE001
        suspicious_boxes = set()

    words: list[NativeWord] = []
    for item in raw:
        try:
            x0, y0, x1, y1, text, block_no, line_no, word_no = item
            key = (round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2))
            words.append(
                NativeWord(
                    text=str(text),
                    bbox_pt=(float(x0), float(y0), float(x1), float(y1)),
                    source="pymupdf",
                    block_no=int(block_no),
                    line_no=int(line_no),
                    word_no=int(word_no),
                    suspicious=key in suspicious_boxes,
                )
            )
        except (TypeError, ValueError):
            continue
    return words


def reconcile_words(
    plumber: list[NativeWord], pymupdf: list[NativeWord]
) -> list[NativeWord]:
    """Match the two readings (plano 01/D3/P1-T2).

    IoU ≥ 0.5 with the same normalized text → `both`. Same box with different
    text → keep both, both marked `suspicious`. A word found by only one
    reader keeps its origin. Ordering follows PyMuPDF `(block, line, word)`,
    with pdfplumber-only words appended in their own order.
    """
    used_pymupdf: set[int] = set()
    both: list[NativeWord] = []
    plumber_only: list[NativeWord] = []

    for word in plumber:
        best_index: int | None = None
        best_iou = 0.0
        for index, other in enumerate(pymupdf):
            if index in used_pymupdf:
                continue
            score = _iou(word.bbox_pt, other.bbox_pt)
            if score > best_iou:
                best_iou = score
                best_index = index
        if best_index is not None and best_iou >= 0.5:
            other = pymupdf[best_index]
            used_pymupdf.add(best_index)
            if _normalize(word.text) == _normalize(other.text):
                merged_font = word.font or other.font
                merged_size = word.size if word.size is not None else other.size
                both.append(
                    NativeWord(
                        text=other.text,
                        bbox_pt=word.bbox_pt,
                        source="both",
                        font=merged_font,
                        size=merged_size,
                        block_no=other.block_no,
                        line_no=other.line_no,
                        word_no=other.word_no,
                        visible=word.visible and not other.suspicious,
                        suspicious=other.suspicious,
                    )
                )
            else:
                both.append(
                    NativeWord(
                        text=word.text,
                        bbox_pt=word.bbox_pt,
                        source="pdfplumber",
                        font=word.font,
                        size=word.size,
                        visible=word.visible,
                        suspicious=True,
                    )
                )
                both.append(
                    NativeWord(
                        text=other.text,
                        bbox_pt=other.bbox_pt,
                        source="pymupdf",
                        block_no=other.block_no,
                        line_no=other.line_no,
                        word_no=other.word_no,
                        suspicious=True,
                    )
                )
        else:
            plumber_only.append(word)

    leftover = [word for index, word in enumerate(pymupdf) if index not in used_pymupdf]

    def _order(word: NativeWord) -> tuple[int, int, int]:
        return (
            word.block_no if word.block_no is not None else 10**6,
            word.line_no if word.line_no is not None else 10**6,
            word.word_no if word.word_no is not None else 10**6,
        )

    result = both + plumber_only + leftover
    pymupdf_side = [word for word in result if word.source in {"pymupdf", "both"}]
    plumber_side = [word for word in result if word.source == "pdfplumber" and not word.suspicious]
    suspicious = [word for word in result if word.suspicious]
    pymupdf_side.sort(key=_order)
    plumber_side.sort(key=_order)
    # Stable output: PyMuPDF order first, then the plumber-only remainder, then
    # conflicts at their original position.
    final: list[NativeWord] = []
    seen: set[int] = set()
    for word in pymupdf_side + plumber_side + suspicious:
        if id(word) not in seen:
            seen.add(id(word))
            final.append(word)
    return final


def mark_suspicious(words: list[NativeWord]) -> list[NativeWord]:
    """Words with invalid glyphs keep `suspicious` (used by cid_font_page)."""
    return [
        word
        if not any(marker in word.text for marker in ("\ufffd", "(cid:"))
        else NativeWord(
            text=word.text,
            bbox_pt=word.bbox_pt,
            source=word.source,
            font=word.font,
            size=word.size,
            block_no=word.block_no,
            line_no=word.line_no,
            word_no=word.word_no,
            visible=word.visible,
            suspicious=True,
        )
        for word in words
    ]


def words_source_summary(words: list[NativeWord]) -> dict[str, int]:
    summary: dict[str, int] = {"both": 0, "pdfplumber": 0, "pymupdf": 0}
    for word in words:
        summary[word.source] = summary.get(word.source, 0) + 1
    return summary
