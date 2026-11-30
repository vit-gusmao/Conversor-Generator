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


def test_word_outside_detected_regions_waits_for_residual_instead_of_nearest_box():
    regions = [_region("small_crop", (50, 100, 480, 170), "table")]
    words = [_word("Nome", 100, 80, 130, 90)]
    assignment = assign_words_to_regions(words, regions)
    assert assignment["small_crop"] == []
    residuals = residual_regions(words, regions, (596.0, 847.0))
    assert len(residuals) == 1
    assert residuals[0].bbox_pt == (100, 80, 130, 90)

    # A word whose box touches a detected region but whose center is outside
    # also belongs in the residual lane, matching word assignment semantics.
    partial_overlap = [_word("Nome", 35, 110, 55, 120)]
    partial_residuals = residual_regions(partial_overlap, regions, (596.0, 847.0))
    assert len(partial_residuals) == 1


def test_clipped_table_layout_gets_full_page_table_ocr_and_no_figure_prompt():
    from engine.hybrid.page_processor import add_full_page_quality_fallback

    planner = RegionPlanner()
    cropped = _region("small_table", (50, 105, 480, 170), "table")
    image = EmbeddedImage(
        xref=5,
        bbox_pt=(0.0, 0.0, 596.0, 847.0),
        transform=(596, 0, 0, 847, 0, 0),
        width_px=1656,
        height_px=2354,
        png=b"full-image",
    )
    metadata = _word("Nome", 100, 80, 130, 90)
    layout = add_full_page_quality_fallback(
        [cropped], [image], page_size_pt=(596.0, 847.0),
        native_quality=0.5, page_number=1,
    )
    plans, _coverage = planner.plan_page(
        page_size_pt=(596.0, 847.0),
        layout_regions=layout,
        words=[metadata],
        images=[image],
        settings=_Settings(),
    )
    fallback = next(plan for plan in plans if plan.region.region_id == "quality_fallback_table_p001")
    assert fallback.prompt_kind == "table"
    assert metadata in fallback.native_words
    body_text = _word("Corcordo", 100, 500, 150, 515)
    plans, _coverage = planner.plan_page(
        page_size_pt=(596.0, 847.0),
        layout_regions=layout,
        words=[metadata, body_text],
        images=[image],
        settings=_Settings(),
    )
    text_fallback = next(plan for plan in plans if plan.region.region_id == "quality_fallback_text_p001")
    assert text_fallback.prompt_kind == "text"
    assert body_text in text_fallback.native_words
    assert not any(plan.region.source == "embedded_image" for plan in plans)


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


def test_large_fallback_region_tiles_respect_side_and_pixel_limits():
    settings = _Settings()
    bbox = (0.0, 333.0, 604.8, 848.88)
    zoom = 5.36

    tiles = split_into_tiles(bbox, zoom, settings)

    assert len(tiles) >= 4
    for x0, y0, x1, y1 in tiles:
        width_px = round((x1 - x0) * zoom)
        height_px = round((y1 - y0) * zoom)
        assert width_px <= settings.hybrid_max_crop_side
        assert height_px <= settings.hybrid_max_crop_side
        assert width_px * height_px <= settings.hybrid_max_crop_pixels
    assert min(tile[0] for tile in tiles) == bbox[0]
    assert min(tile[1] for tile in tiles) == bbox[1]
    assert max(tile[2] for tile in tiles) == bbox[2]
    assert max(tile[3] for tile in tiles) == bbox[3]


def test_full_width_quality_fallback_table_keeps_columns_in_one_crop():
    settings = _Settings()
    region = _region(
        "quality_fallback_table_p001",
        (0.0, 0.0, 604.8, 339.55),
        category="table",
    )
    words = [_word("row", 20.0, 100.0, 90.0, 110.0)]

    plans, _ = RegionPlanner().plan_page(
        page_size_pt=(604.8, 848.88),
        layout_regions=[region],
        words=words,
        images=[],
        settings=settings,
    )

    table_plan = plans[0]
    assert table_plan.region.region_id == "quality_fallback_table_p001"
    assert len(table_plan.tiles) == 1
    assert round((table_plan.tiles[0][2] - table_plan.tiles[0][0]) * table_plan.zoom) <= settings.hybrid_max_crop_side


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
