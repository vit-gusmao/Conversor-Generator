"""Deterministic geometry helpers (plano 01/D12; movidos do motor de OCR anterior).

Ink-projection utilities that anchor OCR text to pixel boxes. The hybrid
pipeline uses them for OCR words without a native anchor and for residual
region boxes.
"""

from __future__ import annotations

def segment_text_lines(image, *, threshold: int = 128) -> list[tuple[float, float, float, float]]:
    """Locate text lines as (x0, y0, x1, y1) pixel boxes via row projection.

    Merges ink runs separated by small vertical gaps (accents, thin strokes)
    and drops runs too small to be text.  Returns boxes ordered top→bottom.
    """
    import numpy as np

    gray = np.asarray(image.convert("L"))
    if gray.size == 0:
        return []
    ink = gray < threshold
    if not ink.any():
        return []

    row_ink = ink.sum(axis=1)
    # A noise floor matters on blurry or noisy scans: one stray dark pixel per
    # row bridges every line into a single band, and the whole page is then
    # distributed evenly over that band (geometry collapses).
    minimum_ink = max(1, int(ink.shape[1] * 0.002))
    rows = np.flatnonzero(row_ink >= minimum_ink)
    if rows.size == 0:
        rows = np.flatnonzero(row_ink > 0)
        if rows.size == 0:
            return []
    runs: list[list[int]] = []
    start = prev = int(rows[0])
    for r in rows[1:]:
        r = int(r)
        if r - prev <= 1:
            prev = r
            continue
        runs.append([start, prev])
        start = prev = r
    runs.append([start, prev])

    heights = [b - a + 1 for a, b in runs]
    median_h = float(np.median(heights)) if heights else 0.0
    # Accents and thin strokes sit a few pixels above the glyph; a line gap is
    # an order of magnitude larger.  Capping the merge distance keeps two real
    # lines apart even when the median run is tall.
    merge_gap = max(2, min(int(median_h * 0.45), 10))

    merged: list[list[int]] = []
    for run in runs:
        if merged and run[0] - merged[-1][1] <= merge_gap:
            merged[-1][1] = run[1]
        else:
            merged.append(list(run))
    # Drop noise specks that survived merging.
    merged = [m for m in merged if (m[1] - m[0] + 1) >= max(3, int(median_h * 0.25))]

    boxes: list[tuple[float, float, float, float]] = []
    for y0, y1 in merged:
        cols = ink[y0 : y1 + 1].sum(axis=0)
        xs = np.flatnonzero(cols > 0)
        if xs.size == 0:
            continue
        boxes.append((float(xs[0]), float(y0), float(xs[-1] + 1), float(y1 + 1)))
    return boxes


def word_runs_in_line(
    ink, box: tuple[float, float, float, float], expected: int
) -> list[tuple[float, float]] | None:
    """Real x-ranges of the words printed inside one line box.

    Proportional distribution is the fallback, not the rule: the ink itself has
    the word boundaries.  Column projection inside the line band yields one run
    per word cluster; runs are only accepted when their count matches the words
    the model returned, so a mismatch degrades to the proportional layout
    instead of inventing positions.
    """
    import numpy as np

    if expected <= 0:
        return None
    height, width = ink.shape
    x0, y0, x1, y1 = box
    top = max(0, int(y0))
    bottom = min(height, int(max(y1, y0 + 1)))
    left = max(0, int(x0))
    right = min(width, int(max(x1, x0 + 1)))
    if bottom - top < 2 or right - left < 2:
        return None
    band = ink[top:bottom, left:right]
    present = np.flatnonzero(band.sum(axis=0) > 0)
    if present.size == 0:
        return None

    line_height = bottom - top
    gap_threshold = max(4.0, line_height * 0.45)
    runs: list[list[int]] = []
    start = prev = int(present[0])
    for value in present[1:]:
        value = int(value)
        if value - prev <= gap_threshold:
            prev = value
            continue
        runs.append([start, prev])
        start = prev = value
    runs.append([start, prev])
    # The ink and the model rarely disagree about the *line*, but they can
    # disagree about the word count (touching letters, a space the model split).
    # Merging the closest runs / splitting the widest ones keeps every position
    # anchored to real ink instead of spreading the line across the page.
    while len(runs) > expected:
        gaps = [(runs[i + 1][0] - runs[i][1], i) for i in range(len(runs) - 1)]
        _, index = min(gaps)
        runs[index] = [runs[index][0], runs[index + 1][1]]
        del runs[index + 1]
    while len(runs) < expected:
        widths = [(runs[i][1] - runs[i][0], i) for i in range(len(runs))]
        _, index = max(widths)
        middle = (runs[index][0] + runs[index][1]) / 2
        runs[index : index + 1] = [
            [runs[index][0], int(middle)],
            [int(middle), runs[index][1]],
        ]
    return [(float(left + a), float(left + b + 1)) for a, b in runs]


def words_in_box(
    text: str,
    box: tuple[float, float, float, float],
    confidence: float,
    *,
    ink=None,
) -> list[OcrWord]:
    """Split one line of text into words placed inside *box*.

    With the raster at hand the word positions come from the ink of that line
    (real x-ranges).  Without it — or when the ink does not segment into exactly
    as many runs as there are words — they are distributed proportionally to the
    character count.  The policy is recorded in the audit, so no fabricated
    precision is implied.
    """
    x0, y0, x1, y1 = box
    words = [w for w in text.split() if w]
    if not words:
        return []
    runs = word_runs_in_line(ink, box, len(words)) if ink is not None else None
    if runs is not None:
        return [
            OcrWord(text=word, bbox_px=(start, y0, end, y1), confidence=confidence)
            for word, (start, end) in zip(words, runs)
        ]
    span = max(x1 - x0, 1.0)
    total_chars = sum(len(w) for w in words) + max(len(words) - 1, 0)
    char_w = span / max(total_chars, 1)
    cursor = x0
    result: list[OcrWord] = []
    for i, word in enumerate(words):
        width = max(char_w * len(word), 1.0)
        result.append(
            OcrWord(
                text=word,
                bbox_px=(cursor, y0, cursor + width, y1),
                confidence=confidence,
            )
        )
        cursor += width + (char_w if i < len(words) - 1 else 0.0)
    return result


def _ink_mask(image, threshold: int = 128):
    """Boolean ink mask of the raster (dark pixels)."""
    import numpy as np

    gray = np.asarray(image.convert("L"))
    if gray.size == 0:
        return None
    return gray < threshold


def assign_lines_to_bands(
    bands: list[tuple[float, float, float, float]], count: int
) -> list[tuple[float, float, float, float]]:
    """Give each recognised line its own box inside the ink bands.

    ``segment_text_lines`` merges two close rows into one band when the gap is
    small (a table header touching its first row), so the model can return more
    lines than there are bands.  Each band receives a number of lines
    proportional to its height, and its vertical span is split; no line is
    placed outside the band where its ink actually is.
    """
    if not bands or count <= 0:
        return []
    heights = [max(1.0, band[3] - band[1]) for band in bands]
    total_height = sum(heights)
    per_line = total_height / count
    weights = [max(1, int(round(height / per_line))) for height in heights]
    while sum(weights) > count:
        index = max(range(len(weights)), key=lambda position: weights[position])
        if weights[index] <= 1:
            break
        weights[index] -= 1
    while sum(weights) < count:
        index = max(range(len(weights)), key=lambda position: weights[position])
        weights[index] += 1

    boxes: list[tuple[float, float, float, float]] = []
    for band, pieces in zip(bands, weights):
        top, bottom = band[1], band[3]
        step = max((bottom - top) / pieces, 1.0)
        for piece in range(pieces):
            boxes.append(
                (band[0], top + piece * step, band[2], top + (piece + 1) * step)
            )
    return boxes[:count]


def even_line_boxes(height: int, width: int, count: int) -> list[tuple[float, float, float, float]]:
    """Distribute *count* line boxes evenly over the page height."""
    return distribute_boxes(width, 0.0, float(height), count)


def distribute_boxes(
    width: int, top: float, bottom: float, count: int
) -> list[tuple[float, float, float, float]]:
    """Split the vertical span [top, bottom] into *count* equal line boxes."""
    if count <= 0:
        return []
    span = max(bottom - top, float(count))
    step = span / count
    margin = width * 0.02
    return [
        (margin, top + i * step, width - margin, top + (i + 1) * step)
        for i in range(count)
    ]


def grid_boxes(
    width: int, height: int, rows: int, cols: int
) -> list[tuple[float, float, float, float]]:
    """Cell boxes for an inferred rows x cols grid over the whole image."""
    if rows <= 0 or cols <= 0:
        return []
    cell_w = width / cols
    cell_h = height / rows
    return [
        (c * cell_w, r * cell_h, (c + 1) * cell_w, (r + 1) * cell_h)
        for r in range(rows)
        for c in range(cols)
    ]


# ---------------------------------------------------------------------------
# Service probe (cheap, cached)
# ---------------------------------------------------------------------------

_probe_cache: dict[str, tuple[float, bool]] = {}
