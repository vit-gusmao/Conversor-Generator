"""P1-T8 — OCR↔native alignment and region fusion (§4 rules)."""

from __future__ import annotations

import pytest

from engine.hybrid.aligner import align_words, deduplicate_tile_lines
from engine.hybrid.fusion import fuse_region
from engine.hybrid.types import LayoutRegion, NativeWord, RegionOcrResult, TableGrid, TableCell
from engine.fields.field_extractor import extract_fields
from engine.layout.blocks import build_layout
from models.document import BBox, Token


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


def test_structured_otsl_overrides_garbled_native_and_produces_fields():
    region = _region(bbox=(0.0, 0.0, 400.0, 200.0))
    native = _words(("il,.", (10.0, 70.0, 32.0, 82.0)), (",1-,i.", (35.0, 70.0, 70.0, 82.0)))
    table = TableGrid(
        rows=[
            [TableCell(text="Data"), TableCell(text="Equipamento"), TableCell(text="Qtde"), TableCell(text="CA"), TableCell(text="Validade")],
            [TableCell(text="15/05/2023"), TableCell(text="Botina de couro"), TableCell(text="1"), TableCell(text="33519"), TableCell(text="08/08/2023")],
        ]
    )
    lines = [
        "Nome: Maria Exemplo RE: 1234",
        "Posto: Unidade Norte Data de nascimento: 11/10/1976",
        "Função: Vigilante Data de admissão: 08/01/2020",
        "Data: 15/05/2023 Equipamento: Botina de couro Qtde: 1 CA: 33519 Validade: 08/08/2023",
    ]
    ocr = RegionOcrResult(
        region_id="r1",
        raw_text="<otsl>structured</otsl>",
        lines=lines,
        table=table,
        structured_rows=True,
    )
    outcome = fuse_region(page_number=1, region=region, native_words=native, ocr=ocr)
    assert outcome.fused.decision_code == "otsl_structured"
    assert outcome.fused.text_source == "ocr"
    assert "<otsl>" not in outcome.fused.text
    assert any(token["text"] == "Nome:" for token in outcome.fused.tokens)
    assert all(token["bbox"][2] > token["bbox"][0] for token in outcome.fused.tokens)

    tokens = [
        Token(
            element_id=token["element_id"],
            text=token["text"],
            bbox=BBox(*token["bbox"]),
            page_number=1,
            origin=token["origin"],
            confidence=token["confidence"],
            index=token["index"],
            engine=token["engine"],
        )
        for token in outcome.fused.tokens
    ]
    layout = build_layout(tokens, 1, 400.0, 200.0)
    extracted = extract_fields(layout.blocks, page_number=1)
    found = {(field.label, field.value) for field in extracted.fields}
    assert ("Nome", "Maria Exemplo") in found
    assert ("RE", "1234") in found
    assert ("Data de nascimento", "11/10/1976") in found
    assert ("Equipamento", "Botina de couro") in found


def test_aligner_anchors_and_fills():
    native = _words(("Nome:", (10, 10, 50, 22)), ("José", (55, 10, 95, 22)))
    aligned = align_words(["Nome:", "José", "extra"], native, region_bbox=(0, 0, 200, 40))
    assert aligned[0].anchor and aligned[0].native.bbox_pt == (10, 10, 50, 22)
    assert aligned[1].anchor
    assert not aligned[2].anchor and aligned[2].bbox_pt is not None


def test_tile_overlap_deduplication():
    lines = ["Total do pedido", "Total do pedido", "Item 01", "Item 02"]
    assert deduplicate_tile_lines(lines) == ["Total do pedido", "Item 01", "Item 02"]


def test_poor_native_text_adds_full_page_ocr_region_for_clipped_layout():
    from engine.hybrid.page_processor import add_full_page_quality_fallback
    from engine.hybrid.types import EmbeddedImage

    cropped = _region(category="table", bbox=(50.0, 105.0, 480.0, 170.0))
    full_image = EmbeddedImage(
        xref=5,
        bbox_pt=(0.0, 0.0, 596.0, 847.0),
        transform=(596, 0, 0, 847, 0, 0),
        width_px=1656,
        height_px=2354,
        png=b"full-image",
    )
    regions = add_full_page_quality_fallback(
        [cropped], [full_image], page_size_pt=(596.0, 847.0),
        native_quality=0.5, page_number=1,
    )
    assert len(regions) == 3
    assert regions[-2].category == "table"
    assert regions[-2].bbox_pt == (0.0, 0.0, 596.0, 338.8)
    assert regions[-2].region_id == "quality_fallback_table_p001"
    # Synthetic EPI grid rows at 32–37% page height must stay inside the
    # table OCR crop; the previous 30% boundary cut through these rows.
    synthetic_late_table_rows = (20.0, 0.32 * 847.0, 570.0, 0.37 * 847.0)
    assert regions[-2].bbox_pt[1] <= synthetic_late_table_rows[1]
    assert regions[-2].bbox_pt[3] >= synthetic_late_table_rows[3]
    assert regions[-1].category == "text"
    assert regions[-1].bbox_pt == (0.0, 338.8, 596.0, 847.0)

    assert add_full_page_quality_fallback(
        [cropped], [full_image], page_size_pt=(596.0, 847.0),
        native_quality=0.7, page_number=1,
    ) == [cropped]


def test_otsl_epi_metadata_and_grid_are_stable_across_repeated_fusion():
    from engine.fields.field_extractor import extract_fields
    from engine.hybrid.types import TableCell, TableGrid
    from engine.ocr.vlm_parsers import otsl_text_lines, parse_otsl_table
    from engine.pipeline import _field_candidate_blocks

    raw = (
        "<otsl>"
        "<fcel>Nome<fcel>Otoniel Ferreira da Silva<fcel>RE<fcel>1978<lcel><lcel><nl>"
        "<fcel>Posto<fcel>Nevestones - Vigilância Armada<fcel>Data de nascimento<fcel>11/10/1976<lcel><lcel><nl>"
        "<fcel>Função<fcel>Vigilante<fcel>Data de admissão<fcel>08/01/2020<lcel><lcel><nl>"
        "<fcel>Data<fcel>Equipamento<fcel>Qtde<fcel>CA<fcel>Validade<fcel>Recebi / Assinatura<nl>"
        "<fcel>15/05/2023<fcel>Coturno Lona e Couro 44<fcel>1<fcel>33519<fcel>08/08/2023<ecel><nl>"
        "</otsl>"
    )
    rows = parse_otsl_table(raw)
    lines = otsl_text_lines(rows)
    assert len(lines) == 4
    region = _region(category="table", bbox=(40.0, 50.0, 556.0, 195.0))
    table = TableGrid(rows=[[TableCell(text=value) for value in row] for row in rows[-2:]])
    native = _words(("il,.", (45.0, 110.0, 75.0, 120.0)))

    results = []
    for _ in range(2):
        fused = fuse_region(
            page_number=1,
            region=region,
            native_words=native,
            ocr=RegionOcrResult(
                region_id="epi", raw_text=raw, lines=lines, table=table,
                structured_rows=True,
            ),
        ).fused
        tokens = [
            Token(
                element_id=item["element_id"], text=item["text"], bbox=BBox(*item["bbox"]),
                page_number=1, origin=item["origin"], confidence=item["confidence"],
                index=item["index"], engine=item["engine"],
            )
            for item in fused.tokens
        ]
        blocks = build_layout(tokens, 1, 596.0, 847.0).blocks
        blocks = _field_candidate_blocks(blocks, [BBox(*region.bbox_pt)])
        extracted = extract_fields(blocks, page_number=1)
        results.append({
            field.label.casefold(): (field.value, tuple(field.element_ids))
            for field in extracted.fields
        })

    expected = {
        "nome": "Otoniel Ferreira da Silva",
        "re": "1978",
        "posto": "Nevestones - Vigilância Armada",
        "data de nascimento": "11/10/1976",
        "função": "Vigilante",
        "data de admissão": "08/01/2020",
        "data": "15/05/2023",
        "equipamento": "Coturno Lona e Couro 44",
        "qtde": "1",
        "ca": "33519",
        "validade": "08/08/2023",
    }
    assert len(results[0]) == len(expected)
    assert {label: value for label, (value, _ids) in results[0].items()} == expected
    assert results[0] == results[1]
    assert all(ids for _value, ids in results[0].values())


def test_otsl_sparse_form_row_pairs_known_labels_after_empty_cells():
    from engine.fields.field_extractor import extract_fields
    from models.document import BBox, Line, TextBlock, Token
    from engine.ocr.vlm_parsers import otsl_text_lines, parse_otsl_table

    raw = (
        "<otsl>"
        "<fcel>Posto<fcel>Alphaville - Costa Laguna - Seguranca"
        "<lcel><lcel><ecel><fcel>Data de nascimento<fcel>24/07/1994"
        "<lcel><nl>"
        "</otsl>"
    )

    lines = otsl_text_lines(parse_otsl_table(raw))

    assert lines == [
        "Posto: Alphaville - Costa Laguna - Seguranca Data de nascimento: 24/07/1994"
    ]
    words = []
    x = 0.0
    for index, text in enumerate(lines[0].split()):
        width = max(4.0, len(text) * 4.0)
        words.append(Token(f"sparse_{index}", text, BBox(x, 0, x + width, 10), 1, origin="ocr"))
        x += width + 3.0
    block = TextBlock(
        "sparse_form", 1, BBox(0, 0, x, 10), lines[0],
        lines=[Line(words, BBox(0, 0, x, 10), 0)], origin="ocr", kind="table",
    )
    fields = extract_fields([block], page_number=1).fields
    assert {(field.label, field.value) for field in fields} == {
        ("Posto", "Alphaville - Costa Laguna - Seguranca"),
        ("Data de nascimento", "24/07/1994"),
    }
