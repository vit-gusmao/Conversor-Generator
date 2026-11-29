"""P1-T8 — OCR↔native alignment and region fusion (§4 rules)."""

from __future__ import annotations

import pytest

from engine.hybrid.aligner import align_words, deduplicate_tile_lines
from engine.hybrid.fusion import fuse_region
from engine.hybrid.types import LayoutRegion, NativeWord, RegionOcrResult, TableGrid, TableCell


def _region(category="text", bbox=(0.0, 0.0, 400.0, 200.0)):
    return LayoutRegion(
        region_id="r1", label_raw=category, category=category, score=0.9, bbox_pt=bbox
    )


def _words(*pairs):
    return [NativeWord(text=text, bbox_pt=bbox, source="both") for text, bbox in pairs]


def test_agree_region_keeps_native_geometry():
    region = _region()
    native = _words(("Nome:", (10, 10, 50, 22)), ("José", (55, 10, 95, 22)))
    ocr = RegionOcrResult(region_id="r1", raw_text="Nome: José", lines=["Nome: José"], duration_ms=10)
    outcome = fuse_region(page_number=1, region=region, native_words=native, ocr=ocr)
    assert outcome.fused.decision_code == "agree"
    assert outcome.fused.text_source == "native"
    tokens = outcome.fused.tokens
    assert tokens[0]["bbox"] == [10, 10, 50, 22]
    assert tokens[0]["confidence"] == 0.99
    assert tokens[0]["engine"] == "hybrid:minicpm-ocr"


def test_ocr_only_region_produces_bbox_inside_region():
    region = _region(bbox=(100.0, 100.0, 400.0, 300.0))
    ocr = RegionOcrResult(region_id="r1", raw_text="só imagem", lines=["só imagem"], duration_ms=5)
    outcome = fuse_region(page_number=1, region=region, native_words=[], ocr=ocr)
    assert outcome.fused.decision_code == "ocr_only"
    assert outcome.fused.text_source == "ocr"
    x0, y0, x1, y1 = outcome.fused.tokens[0]["bbox"]
    assert region.bbox_pt[0] <= x0 < x1 <= region.bbox_pt[2]
    assert region.bbox_pt[1] <= y0 < y1 <= region.bbox_pt[3]


def test_cid_font_page_is_native_untrusted():
    region = _region()
    native = [NativeWord(text="\ufffd\ufffd", bbox_pt=(5, 5, 40, 18), source="both", suspicious=True)]
    ocr = RegionOcrResult(region_id="r1", raw_text="Texto legível", lines=["Texto legível"], duration_ms=5)
    outcome = fuse_region(
        page_number=1,
        region=region,
        native_words=native,
        ocr=ocr,
        invalid_glyph_ratio=0.9,
    )
    assert outcome.fused.decision_code == "native_untrusted"
    assert outcome.fused.text_source == "ocr"


def test_digit_conflict_prefers_native_when_trustworthy():
    region = _region()
    native = _words(("Total:", (10, 10, 55, 22)), ("R$", (60, 10, 85, 22)), ("123,00", (90, 10, 140, 22)))
    ocr = RegionOcrResult(
        region_id="r1",
        raw_text="Total: R$ 128,00",
        lines=["Total: R$ 128,00"],
        duration_ms=5,
    )
    # §4 rule 3 (agree band): the native digits win outright.
    outcome = fuse_region(page_number=1, region=region, native_words=native, ocr=ocr)
    assert outcome.fused.decision_code == "agree"
    assert any("123,00" in token["text"] for token in outcome.fused.tokens)

    # §4 rule 4 (mixed band): the digit rule is explicit in the decision.
    ocr_mixed = RegionOcrResult(
        region_id="r1",
        raw_text="Total: R$ 128,00 cobrado",
        lines=["Total: R$ 128,00 cobrado"],
        duration_ms=5,
    )
    outcome_mixed = fuse_region(page_number=1, region=region, native_words=native, ocr=ocr_mixed)
    assert "digit_conflict" in outcome_mixed.fused.decision_code
    assert any("123,00" in token["text"] for token in outcome_mixed.fused.tokens)


def test_table_cells_filled_with_native_words():
    region = _region(category="table")
    native = _words(("Item", (10, 10, 40, 22)), ("Qtd", (50, 10, 80, 22)))
    table = TableGrid(rows=[[TableCell(text="Item"), TableCell(text="Qtd")], [TableCell(text="01"), TableCell(text="8")]])
    ocr = RegionOcrResult(
        region_id="r1", raw_text="|Item|Qtd|", lines=[], table=table, duration_ms=10
    )
    outcome = fuse_region(page_number=1, region=region, native_words=native, ocr=ocr)
    assert outcome.fused.decision_code == "table_vlm"
    assert outcome.fused.table is not None
    assert outcome.fused.table.n_rows == 2
    assert all(token.get("table_cell") for token in outcome.fused.tokens)


def test_aligner_anchors_and_fills():
    native = _words(("Nome:", (10, 10, 50, 22)), ("José", (55, 10, 95, 22)))
    aligned = align_words(["Nome:", "José", "extra"], native, region_bbox=(0, 0, 200, 40))
    assert aligned[0].anchor and aligned[0].native.bbox_pt == (10, 10, 50, 22)
    assert aligned[1].anchor
    assert not aligned[2].anchor and aligned[2].bbox_pt is not None


def test_tile_overlap_deduplication():
    lines = ["Total do pedido", "Total do pedido", "Item 01", "Item 02"]
    assert deduplicate_tile_lines(lines) == ["Total do pedido", "Item 01", "Item 02"]
