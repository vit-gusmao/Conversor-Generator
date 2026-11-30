from __future__ import annotations

from engine.structure.resolver import build_workbook
from models.document import BBox, DocumentIR, PageResult, TableStructure, TextBlock


def _synthetic_table_ir(blocks: list[TextBlock]) -> DocumentIR:
    table = TableStructure(
        table_id="tbl_001",
        page_number=1,
        bbox=BBox(84, 235, 477.82, 355),
        strategy="hybrid",
        headers=["Item", "Value"],
        rows=[
            ["Operating cost", "$74,000"],
            ["Net result", "$46,000"],
        ],
        column_boxes=[BBox(84, 235, 188.05, 355), BBox(420, 235, 477.82, 355)],
        row_pages=[1, 1],
    )
    return DocumentIR(
        file_name="synthetic.pdf",
        sha256="0" * 64,
        page_count=1,
        pages=[PageResult(page_number=1, width=612, height=792, blocks=blocks, tables=[table])],
        tables=[table],
    )


def _table_cells(ir: DocumentIR):
    plan = build_workbook(ir).plan
    sheet = next(sheet for sheet in plan.sheets if sheet.kind == "table")
    return [cell for row in sheet.rows for cell in row if cell is not None]


def test_cell_provenance_fallback_uses_unique_text_and_intersecting_block():
    ir = _synthetic_table_ir(
        [
            TextBlock(
                element_id="blk_001_0004",
                page_number=1,
                bbox=BBox(84, 267.312, 477.824, 283.312),
                text="Operating cost $74,000",
            ),
            TextBlock(
                element_id="blk_001_0005",
                page_number=1,
                bbox=BBox(84, 327.312, 477.824, 343.312),
                text="Net result $46,000",
            ),
        ]
    )

    cells = _table_cells(ir)

    assert [cell.element_id for cell in cells] == [
        "blk_001_0004",
        "blk_001_0004",
        "blk_001_0005",
        "blk_001_0005",
    ]


def test_cell_provenance_fallback_rejects_duplicate_text_and_nonintersecting_blocks():
    ir = _synthetic_table_ir(
        [
            TextBlock(
                element_id="blk_001_duplicate_a",
                page_number=1,
                bbox=BBox(84, 267.312, 477.824, 283.312),
                text="Operating cost $74,000 and $74,000",
            ),
            TextBlock(
                element_id="blk_001_duplicate_b",
                page_number=1,
                bbox=BBox(84, 267.312, 477.824, 283.312),
                text="Operating cost $74,000",
            ),
            TextBlock(
                element_id="blk_001_nonintersecting",
                page_number=1,
                bbox=BBox(200, 267.312, 400, 283.312),
                text="Net result $46,000",
            ),
        ]
    )

    cells = _table_cells(ir)

    assert cells[0].element_id is None
    assert cells[1].element_id is None
    assert cells[2].element_id is None
    assert cells[3].element_id is None


def test_cell_provenance_fallback_allows_repeated_value_in_one_source_block():
    table = TableStructure(
        table_id="tbl_repeated",
        page_number=1,
        bbox=BBox(84, 235, 477.82, 355),
        strategy="hybrid",
        headers=["Item", "Value"],
        rows=[["Operating cost", "$74,000"], ["Net result", "$74,000"]],
        column_boxes=[BBox(84, 235, 188.05, 355), BBox(420, 235, 477.82, 355)],
        row_pages=[1, 1],
    )
    block = TextBlock(
        element_id="blk_repeated_value",
        page_number=1,
        bbox=BBox(84, 235, 477.82, 355),
        text="Operating cost $74,000\nNet result $74,000",
    )
    ir = DocumentIR(
        file_name="synthetic.pdf",
        sha256="0" * 64,
        page_count=1,
        pages=[PageResult(page_number=1, width=612, height=792, blocks=[block], tables=[table])],
        tables=[table],
    )

    cells = _table_cells(ir)

    assert [cell.element_id for cell in cells] == [block.element_id] * 4
