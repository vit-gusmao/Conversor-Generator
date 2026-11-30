"""Region planner: assignment, zoom, tiling and residual coverage (plano 01/D8/D9).

Per page:
1. every native word joins the layout region containing its centre (largest
   intersection wins);
2. each region gets an adaptive zoom (`xheight_pt = median(word height)·0.55`,
   `zoom = clamp(target/xheight, min_dpi/72, max_dpi/72)`) and is split into
   tiles when the crop exceeds the pixel limits;
3. anything the layout missed becomes a `residual` region (native words or
   ink above 0.5% of the page), so the VLM still reads the whole page;
4. embedded images enter as their own `embedded_image` regions.
"""

from __future__ import annotations

import math
import statistics
import uuid
from dataclasses import dataclass

from engine.hybrid.types import EmbeddedImage, LayoutRegion, NativeWord, RegionPlan, PromptKind
from engine.hybrid.layout_labels import PROMPT_BY_CATEGORY


def _center(bbox: tuple[float, float, float, float]) -> tuple[float, float]:
    return ((bbox[0] + bbox[2]) / 2.0, (bbox[1] + bbox[3]) / 2.0)


def _intersection_area(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    x0 = max(a[0], b[0])
    y0 = max(a[1], b[1])
    x1 = min(a[2], b[2])
    y1 = min(a[3], b[3])
    return max(0.0, x1 - x0) * max(0.0, y1 - y0)


def assign_words_to_regions(
    words: list[NativeWord], regions: list[LayoutRegion]
) -> dict[str, list[NativeWord]]:
    """Every word to the region containing its centre (max overlap on ties)."""
    assigned: dict[str, list[NativeWord]] = {region.region_id: [] for region in regions}
    for word in words:
        cx, cy = _center(word.bbox_pt)
        best_id: str | None = None
        best_area = 0.0
        for region in regions:
            area = _intersection_area((cx, cy, cx, cy), region.bbox_pt)
            # A point has zero area: containment check instead.
            if region.bbox_pt[0] <= cx <= region.bbox_pt[2] and region.bbox_pt[1] <= cy <= region.bbox_pt[3]:
                area = _intersection_area(word.bbox_pt, region.bbox_pt)
                if area > best_area:
                    best_area = area
                    best_id = region.region_id
        if best_id:
            assigned.setdefault(best_id, []).append(word)
    return assigned


def estimate_xheight_pt(words: list[NativeWord], default_pt: float = 8.0) -> float:
    heights = [word.bbox_pt[3] - word.bbox_pt[1] for word in words if word.bbox_pt[3] > word.bbox_pt[1]]
    if not heights:
        return default_pt
    return max(1.0, statistics.median(heights) * 0.55)


def compute_zoom(words: list[NativeWord], settings, *, ink_xheight_pt: float | None = None) -> float:
    xheight = estimate_xheight_pt(words) if words else (ink_xheight_pt or 8.0)
    target = settings.hybrid_target_xheight_px
    minimum = settings.hybrid_min_dpi / 72.0
    maximum = settings.hybrid_max_dpi / 72.0
    if xheight <= 0:
        return maximum
    return max(minimum, min(maximum, target / xheight))


def split_into_tiles(
    bbox: tuple[float, float, float, float],
    zoom: float,
    settings,
) -> list[tuple[float, float, float, float]]:
    """Split a region into overlapping tiles within model side/pixel limits."""
    x0, y0, x1, y1 = bbox
    zoom = max(0.01, float(zoom))
    max_side_px = max(1, int(settings.hybrid_max_crop_side))
    max_pixels = max(1, int(settings.hybrid_max_crop_pixels))
    overlap = min(0.45, max(0.0, float(settings.hybrid_tile_overlap)))

    # Bound both axes so rounded dimensions cannot exceed either model input
    # limit. The old count-based splitter could leave one axis unsplit and its
    # end-point formula could emit a crop larger than the source region.
    max_tile_pixels = max(1, min(max_side_px, math.isqrt(max_pixels) - 1))
    max_tile_pt = max(1.0 / zoom, max_tile_pixels / zoom)

    def starts(start: float, end: float) -> list[float]:
        length = max(1.0, end - start)
        if length <= max_tile_pt:
            return [start]
        stride = max(1.0 / zoom, max_tile_pt * (1.0 - overlap))
        count = max(2, math.ceil((length - max_tile_pt) / stride) + 1)
        final_start = end - max_tile_pt
        return [start + min(index * stride, final_start - start) for index in range(count)]

    x_starts = starts(x0, x1)
    y_starts = starts(y0, y1)
    return [
        (
            tile_x,
            tile_y,
            min(x1, tile_x + max_tile_pt),
            min(y1, tile_y + max_tile_pt),
        )
        for tile_y in y_starts
        for tile_x in x_starts
    ]


def expand_margin(
    bbox: tuple[float, float, float, float],
    margin_pt: float,
    page_size: tuple[float, float],
) -> tuple[float, float, float, float]:
    x0 = max(0.0, bbox[0] - margin_pt)
    y0 = max(0.0, bbox[1] - margin_pt)
    x1 = min(page_size[0], bbox[2] + margin_pt)
    y1 = min(page_size[1], bbox[3] + margin_pt)
    return (x0, y0, x1, y1)


def residual_regions(
    words: list[NativeWord],
    covered: list[LayoutRegion],
    page_size: tuple[float, float],
    *,
    ink_boxes: list[tuple[float, float, float, float]] | None = None,
    settings=None,
) -> list[LayoutRegion]:
    """Uncovered components with words (or enough ink) become residuals (D9)."""
    del settings  # reserved for grid/area tuning overrides
    def uncovered(area: tuple[float, float, float, float]) -> bool:
        return all(_intersection_area(area, region.bbox_pt) == 0.0 for region in covered)

    # Match assignment semantics exactly: a word belongs to a region only
    # when its centre is inside it. A partial bbox overlap is insufficient.
    free_words = [
        word
        for word in words
        if not any(
            region.bbox_pt[0] <= _center(word.bbox_pt)[0] <= region.bbox_pt[2]
            and region.bbox_pt[1] <= _center(word.bbox_pt)[1] <= region.bbox_pt[3]
            for region in covered
        )
    ]
    page_area = max(1.0, page_size[0] * page_size[1])
    free_ink = [box for box in (ink_boxes or []) if uncovered(box)]

    components: list[list[NativeWord]] = []
    for word in sorted(free_words, key=lambda w: (w.bbox_pt[1], w.bbox_pt[0])):
        placed = False
        for component in components:
            last = component[-1]
            gap = word.bbox_pt[1] - last.bbox_pt[3]
            overlap_x = min(word.bbox_pt[2], last.bbox_pt[2]) - max(word.bbox_pt[0], last.bbox_pt[0])
            if gap <= 6.0 and overlap_x > 0:
                component.append(word)
                placed = True
                break
        if not placed:
            components.append([word])

    residuals: list[LayoutRegion] = []
    for component in components:
        x0 = min(word.bbox_pt[0] for word in component)
        y0 = min(word.bbox_pt[1] for word in component)
        x1 = max(word.bbox_pt[2] for word in component)
        y1 = max(word.bbox_pt[3] for word in component)
        residuals.append(
            LayoutRegion(
                region_id=f"res_{uuid.uuid4().hex[:10]}",
                label_raw="residual",
                category="text",
                score=1.0,
                bbox_pt=(x0, y0, x1, y1),
                reading_index=0,
                source="residual",
            )
        )

    for box in free_ink:
        if (box[2] - box[0]) * (box[3] - box[1]) / page_area >= 0.005:
            residuals.append(
                LayoutRegion(
                    region_id=f"res_{uuid.uuid4().hex[:10]}",
                    label_raw="residual",
                    category="text",
                    score=1.0,
                    bbox_pt=box,
                    reading_index=0,
                    source="residual",
                )
            )
    return residuals


def prompt_kind_for(region: LayoutRegion, *, has_ink: bool = True) -> PromptKind:
    if region.category == "table":
        return "table"
    if region.category == "formula":
        return "formula"
    if region.category == "figure" and not has_ink:
        return "skip"
    return PROMPT_BY_CATEGORY.get(region.category, "text")


@dataclass
class RegionPlanner:
    """Builds the per-page region plans (P1-T7)."""

    settings = None

    def plan_page(
        self,
        *,
        page_size_pt: tuple[float, float],
        layout_regions: list[LayoutRegion],
        words: list[NativeWord],
        images: list[EmbeddedImage],
        ink_boxes: list[tuple[float, float, float, float]] | None = None,
        settings=None,
    ) -> tuple[list[RegionPlan], float]:
        settings = settings or self.settings
        from config import settings as app_settings

        settings = settings or app_settings

        image_regions: list[LayoutRegion] = []
        has_quality_fallback = any(
            region.region_id.startswith("quality_fallback_") for region in layout_regions
        )
        for index, image in enumerate(images):
            image_area = _intersection_area(image.bbox_pt, (0.0, 0.0, page_size_pt[0], page_size_pt[1]))
            page_area = max(1.0, page_size_pt[0] * page_size_pt[1])
            if has_quality_fallback and image_area / page_area >= 0.80:
                # The full-page table prompt is the OCR lane for a weak native
                # scan; the generic figure prompt for its embedded page image
                # produced unusable one-character results.
                continue
            image_regions.append(
                LayoutRegion(
                    region_id=f"img_{image.xref}_{index}",
                    label_raw="embedded_image",
                    category="figure",
                    score=1.0,
                    bbox_pt=image.bbox_pt,
                    reading_index=len(layout_regions) + index,
                    source="embedded_image",
                )
            )

        all_regions = layout_regions + image_regions
        assignment = assign_words_to_regions(words, all_regions)
        residuals = residual_regions(words, all_regions, page_size_pt, ink_boxes=ink_boxes, settings=settings)
        # A word assigned by the fallback (closest region) belongs to exactly
        # one plan: residuals claim only the unassigned words.
        claimed_ids = {region.region_id for region in layout_regions + image_regions}
        unclaimed = {
            id(word)
            for word in words
            if not any(
                id(word) in {id(w) for w in assignment.get(rid, [])} for rid in claimed_ids
            )
        }
        for region in residuals:
            assignment[region.region_id] = [
                word
                for word in words
                if id(word) in unclaimed
                and region.bbox_pt[0] <= _center(word.bbox_pt)[0] <= region.bbox_pt[2]
                and region.bbox_pt[1] <= _center(word.bbox_pt)[1] <= region.bbox_pt[3]
            ]
            all_regions.append(region)

        plans: list[RegionPlan] = []
        page_area = max(1.0, page_size_pt[0] * page_size_pt[1])
        for region in all_regions:
            region_words = assignment.get(region.region_id, [])
            zoom = compute_zoom(region_words, settings)
            if region.source == "embedded_image":
                # The image is read at its native resolution (D5): the zoom
                # does not apply to a re-render, the extraction already has
                # the PNG. Zoom 1 keeps the mapping trivial.
                zoom = 1.0
            padded = expand_margin(region.bbox_pt, 6.0, page_size_pt)
            if region.region_id.startswith("quality_fallback_table_"):
                # A full-width fallback table must remain horizontally intact:
                # splitting it into column strips fragments every row and
                # breaks table reconstruction. Scale this bounded upper-page
                # crop to fit one model tile across the page width.
                side_cap = max(
                    1,
                    min(
                        int(settings.hybrid_max_crop_side),
                        math.isqrt(max(1, int(settings.hybrid_max_crop_pixels))) - 1,
                    ),
                )
                padded_width = max(1.0, padded[2] - padded[0])
                zoom = min(zoom, side_cap / padded_width)
            tiles = split_into_tiles(padded, zoom, settings)
            coverage = _intersection_area(region.bbox_pt, (0, 0, page_size_pt[0], page_size_pt[1])) / page_area
            kind = prompt_kind_for(region, has_ink=True)
            if kind == "figure":
                # Textual ink decision: words inside the region or measured ink.
                has_ink = bool(region_words) or any(
                    _intersection_area(box, region.bbox_pt) > 0 for box in (ink_boxes or [])
                )
                kind = prompt_kind_for(region, has_ink=has_ink)
            plans.append(
                RegionPlan(
                    region=region,
                    zoom=zoom,
                    dpi_effective=round(zoom * 72.0, 1),
                    tiles=tiles,
                    native_words=region_words,
                    prompt_kind=kind,
                )
            )

        # D9/P1-T7: coverage measures CONTENT cells — every grid cell holding
        # a word or reported ink must be inside a planned region.
        covered_ratio = _coverage_ratio(
            plans, page_size_pt, words=words, ink_boxes=ink_boxes
        )
        return plans, covered_ratio


def _coverage_ratio(
    plans: list[RegionPlan],
    page_size: tuple[float, float],
    *,
    words: list[NativeWord] | None = None,
    ink_boxes: list[tuple[float, float, float, float]] | None = None,
) -> float:
    grid = 4.0
    cols = max(1, int(page_size[0] // grid) + 1)
    rows = max(1, int(page_size[1] // grid) + 1)
    content_cells = 0
    covered_cells = 0
    for row in range(rows):
        for col in range(cols):
            cell = (col * grid, row * grid, col * grid + grid, row * grid + grid)
            has_content = any(_intersection_area(word.bbox_pt, cell) > 0 for word in (words or []))
            if not has_content:
                has_content = any(_intersection_area(box, cell) > 0 for box in (ink_boxes or []))
            if not has_content:
                continue
            content_cells += 1
            for plan in plans:
                if _intersection_area(plan.region.bbox_pt, cell) > 0:
                    covered_cells += 1
                    break
    return covered_cells / content_cells if content_cells else 1.0
