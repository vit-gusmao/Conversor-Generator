"""P1-T7 — region planner: assignment, zoom, tiles, residuals, coverage."""

from __future__ import annotations

from dataclasses import dataclass

from engine.hybrid.region_planner import (
    RegionPlanner,
    assign_words_to_regions,
    compute_zoom,
    estimate_xheight_pt,
    residual_regions,
    split_into_tiles,
)
from engine.hybrid.types import EmbeddedImage, LayoutRegion, NativeWord


@dataclass
class _Settings:
    hybrid_target_xheight_px: float = 28.0
    hybrid_min_dpi: int = 150
    hybrid_max_dpi: int = 600
    hybrid_max_crop_side: int = 1792
    hybrid_max_crop_pixels: int = 3_200_000
    hybrid_tile_overlap: float = 0.12


def _word(text, x0, y0, x1, y1, source="both"):
    return NativeWord(text=text, bbox_pt=(x0, y0, x1, y1), source=source)


def _region(region_id, bbox, category="text", source="layout", reading_index=0):
    return LayoutRegion(
        region_id=region_id,
        label_raw=category,
        category=category,
        score=0.9,
        bbox_pt=bbox,
        reading_index=reading_index,
        source=source,
    )


def test_word_joins_region_by_center():
    regions = [_region("a", (0, 0, 300, 400)), _region("b", (300, 0, 595, 400))]
    words = [_word("A", 10, 10, 50, 20), _word("B", 310, 10, 380, 20)]
    assignment = assign_words_to_regions(words, regions)
    assert [word.text for word in assignment["a"]] == ["A"]
    assert [word.text for word in assignment["b"]] == ["B"]


def test_small_font_gets_more_zoom_than_title():
    settings = _Settings()
    small = [_word("x", 0, 0, 10, 8)]  # 8pt tall → xheight 4.4pt
    big = [_word("X", 0, 0, 30, 24)]  # 24pt tall → xheight 13.2pt
    zoom_small = compute_zoom(small, settings)
    zoom_big = compute_zoom(big, settings)
    assert zoom_small > zoom_big
    assert zoom_small == settings.hybrid_target_xheight_px / estimate_xheight_pt(small)


def test_a4_region_with_body_text_is_tiled():
    settings = _Settings()
    # A4 area at body text: xheight ~5.5pt → zoom ~ 28/5.5 ≈ 5.09 (max 8.33);
    # 595pt × 5.09 ≈ 3028 px > 1792 → tiles.
    words = [_word("linha", 10, 10, 40, 10 + 10) for _ in range(10)]
    tiles = split_into_tiles((0.0, 0.0, 595.0, 842.0), compute_zoom(words, settings), settings)
    assert len(tiles) > 1
    for x0, y0, x1, y1 in tiles:
        assert x1 > x0 and y1 > y0


def test_residual_from_words_outside_layout():
    regions = [_region("a", (0, 0, 300, 400))]
    words = [_word("fora", 320, 500, 380, 520)]
    residuals = residual_regions(words, regions, (595.0, 842.0))
    assert len(residuals) == 1
    assert residuals[0].source == "residual"
    assert residuals[0].category == "text"


def test_planner_full_coverage_with_images_and_residuals():
    planner = RegionPlanner()
    layout = [_region("a", (40, 40, 300, 200), "text", reading_index=0)]
    images = [
        EmbeddedImage(
            xref=7,
            bbox_pt=(320.0, 60.0, 580.0, 240.0),
            transform=(1, 0, 0, 1, 320, 60),
            width_px=400,
            height_px=200,
            png=b"\x89PNG",
        )
    ]
    words = [_word("topo", 50, 50, 120, 70), _word("solo", 100, 700, 200, 720)]
    plans, coverage = planner.plan_page(
        page_size_pt=(595.0, 842.0),
        layout_regions=layout,
        words=words,
        images=images,
        settings=_Settings(),
    )
    assert coverage == 1.0, coverage
    kinds = {plan.region.source for plan in plans}
    assert {"layout", "embedded_image", "residual"} <= kinds
    # Every word is assigned somewhere.
    assigned = sum(len(plan.native_words) for plan in plans)
    assert assigned == len(words)


def test_figure_without_ink_is_skipped():
    planner = RegionPlanner()
    layout = [_region("fig", (350, 500, 580, 700), "figure")]
    plans, _coverage = planner.plan_page(
        page_size_pt=(595.0, 842.0),
        layout_regions=layout,
        words=[],
        images=[],
        settings=_Settings(),
    )
    assert plans[0].prompt_kind == "skip"
