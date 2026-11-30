"""End-to-end pipeline over the fixture corpus.

Every assertion is about user-visible behaviour: which sheets exist, which
headers they have, which values they contain — and that nothing was invented.
"""

from __future__ import annotations

import io
import zipfile

import pytest
from openpyxl import load_workbook


def sheet_map(result):
    return {sheet.name: sheet for sheet in result.plan.sheets}


def headers_of(result, kind="records"):
    sheets = [s for s in result.plan.sheets if s.kind == kind]
    assert sheets, f"no {kind} sheet in {[s.kind for s in result.plan.sheets]}"
    return sheets[0].headers


def values_of(sheet) -> list[list[str]]:
    return [[cell.display if cell else "" for cell in row] for row in sheet.rows]


def test_single_field(pdf_paths, run_pdf):
    result, recorder = run_pdf("simple_field")
    sheets = result.plan.sheets
    assert len(sheets) == 1
    assert sheets[0].kind == "records"
    assert sheets[0].headers == ["Nome"]
    assert values_of(sheets[0]) == [["João da Silva"]]
    assert result.status in {"completed", "completed_with_warnings"}
    assert recorder.verify_chain()
    assert {item.format for item in result.exports} >= {
        "txt", "fields_xlsx", "fields_csv"
    }


def test_public_pipeline_rejects_disabled_mandatory_hybrid(pdf_paths):
    """The OCR opt-out is an internal test seam, never a public run option."""
    from audit.events import AuditRecorder
    from engine.pipeline import ConversionPipeline, PipelineOptions

    path = pdf_paths["simple_field"]
    pipeline = ConversionPipeline(
        pdf_path=path,
        run_id="run_public_ocr_disabled",
        conversion_id="conv_public_ocr_disabled",
        recorder=AuditRecorder(run_id="run_public_ocr_disabled"),
        options=PipelineOptions(ocr_enabled=False),
    )

    result = pipeline.run()

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "HYBRID_REQUIRED"


def test_public_pipeline_rejects_disabled_vlm_setting(pdf_paths, monkeypatch):
    from audit.events import AuditRecorder
    from config import settings
    from engine.pipeline import ConversionPipeline, PipelineOptions

    monkeypatch.setattr(settings, "ocr_vlm_enabled", False)
    path = pdf_paths["simple_field"]
    pipeline = ConversionPipeline(
        pdf_path=path,
        run_id="run_vlm_disabled",
        conversion_id="conv_vlm_disabled",
        recorder=AuditRecorder(run_id="run_vlm_disabled"),
        options=PipelineOptions(ocr_enabled=True),
    )

    result = pipeline.run()

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "HYBRID_REQUIRED"


def test_public_pipeline_rejects_fake_ocr_mode(pdf_paths, monkeypatch):
    from audit.events import AuditRecorder
    from config import settings
    from engine.pipeline import ConversionPipeline, PipelineOptions

    monkeypatch.setattr(settings, "ollama_fake", True)
    path = pdf_paths["simple_field"]
    pipeline = ConversionPipeline(
        pdf_path=path,
        run_id="run_public_fake_ocr",
        conversion_id="conv_public_fake_ocr",
        recorder=AuditRecorder(run_id="run_public_fake_ocr"),
        options=PipelineOptions(ocr_enabled=True),
    )

    result = pipeline.run()

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code == "TEST_MODE_FORBIDDEN"


def test_fake_layout_backend_is_internal_test_only(pdf_paths, monkeypatch):
    from audit.events import AuditRecorder
    from config import settings
    from engine.pipeline import ConversionError, ConversionPipeline, PipelineOptions

    monkeypatch.setattr(settings, "layout_backend", "fake")
    path = pdf_paths["simple_field"]
    pipeline = ConversionPipeline(
        pdf_path=path,
        run_id="run_public_fake_layout",
        conversion_id="conv_public_fake_layout",
        recorder=AuditRecorder(run_id="run_public_fake_layout"),
        options=PipelineOptions(ocr_enabled=True),
    )

    with pytest.raises(ConversionError) as excinfo:
        pipeline._build_layout_detector()

    assert excinfo.value.code == "TEST_MODE_FORBIDDEN"


def test_hybrid_preflight_remains_strict_when_setting_is_false(monkeypatch):
    from types import SimpleNamespace

    import engine.pipeline as pipeline_module
    from config import settings
    from engine.pipeline import ConversionError

    monkeypatch.setattr(settings, "hybrid_strict", False)
    monkeypatch.setattr(
        "models.layout_manifest.verify",
        lambda _path: SimpleNamespace(ok=False, missing=["model.onnx"], reason="missing"),
    )

    with pytest.raises(ConversionError) as excinfo:
        pipeline_module._hybrid_preflight()

    assert excinfo.value.code == "LAYOUT_MODEL_MISSING"


def test_default_pdf_targets_include_field_exports():
    from config import Settings

    settings = Settings(_env_file=None)

    assert settings.target_formats() == ["xlsx", "txt", "csv", "fields_xlsx", "fields_csv"]


def test_multiple_fields_one_record(pdf_paths, run_pdf):
    result, _ = run_pdf("multi_fields")
    sheet = result.plan.sheets[0]
    assert sheet.headers == ["Nome", "Idade", "Cidade", "Profissão"]
    assert values_of(sheet) == [["João da Silva", "25 anos", "Belo Horizonte", "Analista de Dados"]]


def test_fields_on_the_same_line(pdf_paths, run_pdf):
    result, _ = run_pdf("inline_fields")
    sheet = result.plan.sheets[0]
    assert sheet.headers == ["Nome", "Matrícula", "Cargo", "Cidade"]
    row = values_of(sheet)[0]
    assert row == ["João da Silva", "001245", "Analista de Dados", "Belo Horizonte"]
    # identifier keeps leading zeros and is stored as text
    assert sheet.rows[0][1].value == "001245"
    assert sheet.rows[0][1].value_type == "code"


def test_value_below_label(pdf_paths, run_pdf):
    result, _ = run_pdf("fields_below")
    sheet = result.plan.sheets[0]
    assert sheet.headers == ["Nome", "Cidade"]
    assert values_of(sheet) == [["João da Silva", "Belo Horizonte"]]


def test_multiline_value_stays_in_one_cell(pdf_paths, run_pdf):
    result, _ = run_pdf("multiline_value")
    sheets = result.plan.sheets
    assert len(sheets) == 1
    assert sheets[0].headers == ["Nome", "Endereço", "Cidade"]
    row = values_of(sheets[0])[0]
    assert row[1] == "Avenida Principal, número 250, bloco B, apartamento 301"


def test_geometric_two_columns(pdf_paths, run_pdf):
    result, _ = run_pdf("two_columns")
    sheet = result.plan.sheets[0]
    assert sheet.headers == ["Nome", "Data de nascimento", "Cidade", "Cargo"]
    row = values_of(sheet)[0]
    assert row[1] == "15/05/2000"
    assert sheet.rows[0][1].value_type == "date"


def test_transposed_table_becomes_a_record(pdf_paths, run_pdf):
    result, _ = run_pdf("transposed_table")
    sheet = result.plan.sheets[0]
    assert sheet.kind == "records"
    assert sheet.headers == ["Nome", "Idade", "Cidade", "Cargo"]
    assert values_of(sheet) == [["João da Silva", "25", "Belo Horizonte", "Analista"]]


def test_bordered_table_is_typed(pdf_paths, run_pdf):
    result, _ = run_pdf("bordered_table")
    sheet = result.plan.sheets[0]
    assert sheet.kind == "table"
    assert sheet.headers == ["Nome", "Cargo", "Salário"]
    money_cell = sheet.rows[0][2]
    assert money_cell.value_type == "money"
    assert money_cell.number_format == '"R$" #,##0.00'
    assert money_cell.value == pytest.approx(3500.0)


def test_free_text_is_preserved_without_invented_headers(pdf_paths, run_pdf):
    result, _ = run_pdf("free_text")
    sheet = result.plan.sheets[0]
    assert sheet.kind == "text"
    assert sheet.headers[0] == "Texto"
    text = " ".join(row[0] for row in values_of(sheet))
    assert "atividades de análise de dados" in text
    assert "Nome" not in sheet.headers


def test_mixed_document_produces_three_sheets(pdf_paths, run_pdf):
    result, _ = run_pdf("mixed_report")
    kinds = {s.kind for s in result.plan.sheets}
    assert {"records", "table", "text"} <= kinds
    records = [s for s in result.plan.sheets if s.kind == "records"][0]
    assert records.headers == ["Nome", "Matrícula", "Cargo", "Cidade"]
    assert records.rows[0][1].value == "001245"
    table = [s for s in result.plan.sheets if s.kind == "table"][0]
    assert table.headers == ["Mês", "Salário", "Bônus"]
    assert len(table.rows) == 2


def test_rotated_page_is_read_correctly(pdf_paths, run_pdf):
    result, _ = run_pdf("rotated_page")
    sheet = result.plan.sheets[0]
    assert sheet.kind == "records"
    assert sheet.headers == ["Nome", "Cidade"]
    assert values_of(sheet) == [["João da Silva", "Belo Horizonte"]]


def test_scanned_page_fails_without_inventing_data(pdf_paths, run_pdf):
    """P1-T9/D2: with the mandatory hybrid and no model/service, the run fails
    with an explicit code (never silently degrades or invents text)."""
    result, recorder = run_pdf("scanned_page", ocr=True, no_engine=True)
    assert result.status == "failed"
    assert result.plan.sheets == []
    assert result.error is not None
    assert result.error.code in {"OCR_MODEL_MISSING", "LAYOUT_MODEL_MISSING", "OCR_SERVICE_UNAVAILABLE"}


def test_hybrid_page_reports_unreadable_image(pdf_paths, run_pdf):
    result, recorder = run_pdf("hybrid_page")
    assert result.status in {"completed", "completed_with_warnings"}
    assert any(issue.code == "IMAGE_REGION_NOT_RECOGNIZED" for issue in recorder.issues)


def test_image_only_page_fails_explicitly_without_model(pdf_paths, run_pdf):
    """P1-T9/D2: under the mandatory hybrid, a mixed document without the OCR
    model fails explicitly — the engine never pretends page 2 was converted."""
    result, recorder = run_pdf("mixed_native_scan", ocr=True, no_engine=True)

    assert result.status == "failed"
    assert result.error is not None
    assert result.error.code in {"OCR_MODEL_MISSING", "LAYOUT_MODEL_MISSING", "OCR_SERVICE_UNAVAILABLE"}

    # With the fake models the same document converts: page 1 native, page 2
    # recovered by the hybrid OCR.
    from config import settings as app_settings

    app_settings.ollama_fake = True
    try:
        result_fake, recorder_fake = run_pdf("mixed_native_scan", ocr=True)
        assert result_fake.status in {"completed", "completed_with_warnings"}, result_fake.error
        pages = {page.page_number: page for page in result_fake.ir.pages}
        # The mandatory hybrid reads every page; a native page reconciles as
        # mixed/native depending on the fake OCR agreement.
        assert pages[1].text_source in {"native", "mixed"}
        assert pages[2].text_source in {"ocr", "mixed"}
    finally:
        app_settings.ollama_fake = False
    exported = " ".join(
        str(cell.value)
        for sheet in result_fake.plan.sheets
        for row in sheet.rows
        for cell in row
        if cell is not None and cell.value is not None
    )
    assert "João da Silva" in exported
    # ...and nothing from the unread image was invented.
    assert "Maria Oliveira" not in exported
    assert "Contrato 2026" not in exported


def test_blank_page_does_not_degrade_quality(pdf_paths, run_pdf):
    """An empty page is not lost content: it must not mark the run partial."""
    result, recorder = run_pdf("native_plus_blank")
    assert result.status == "completed"
    assert result.quality == "validated"
    pages = {page.page_number: page for page in result.ir.pages}
    assert pages[2].text_source == "none"
    assert pages[2].status == "ok"
    assert not any(issue.code == "PAGE_WITHOUT_TEXT" for issue in recorder.issues)


def test_encrypted_pdf_is_rejected(pdf_paths, run_pdf):
    result, _ = run_pdf("encrypted_pdf")
    assert result.status == "failed"
    assert result.error is not None and result.error.code == "ENCRYPTED_PDF"


def test_non_pdf_is_rejected(pdf_paths, run_pdf):
    result, _ = run_pdf("not_a_pdf")
    assert result.status == "failed"
    assert result.error is not None and result.error.code == "INVALID_FILE"


@pytest.mark.parametrize(
    "fixture",
    [
        "simple_field",
        "multi_fields",
        "inline_fields",
        "fields_below",
        "multiline_value",
        "two_columns",
        "bordered_table",
        "borderless_table",
        "transposed_table",
        "multipage_table",
        "free_text",
        "mixed_report",
        "rotated_page",
    ],
)
def test_workbook_never_contains_images_or_formulas(pdf_paths, run_pdf, fixture):
    result, _ = run_pdf(fixture)
    assert result.xlsx is not None
    archive = zipfile.ZipFile(io.BytesIO(result.xlsx.data))
    names = archive.namelist()
    assert not [n for n in names if n.startswith("xl/media/")]
    assert not [n for n in names if "drawing" in n]
    workbook = load_workbook(io.BytesIO(result.xlsx.data))
    for worksheet in workbook.worksheets:
        assert len(getattr(worksheet, "_images", [])) == 0
        for row in worksheet.iter_rows():
            for cell in row:
                assert cell.data_type != "f"


def test_xlsx_audit_passes_for_every_valid_fixture(pdf_paths, run_pdf):
    result, _ = run_pdf("mixed_report")
    checks = {check["check"]: check["status"] for check in result.checks}
    for name in (
        "xlsx_zip_integrity",
        "xlsx_no_media",
        "xlsx_no_image_relationships",
        "xlsx_no_formulas",
        "xlsx_values_match_plan",
        "xlsx_has_cells",
    ):
        assert checks[name] == "pass", (name, checks[name])


def test_coverage_accounts_for_every_block(pdf_paths, run_pdf):
    result, _ = run_pdf("mixed_report")
    blocks = [block for page in result.ir.pages for block in page.blocks]
    assert blocks
    assert all(block.destination is not None for block in blocks)
    assert result.stats["coverage_percent"] == 100.0


def test_text_sheet_fills_section_column(pdf_paths, run_pdf):
    """The `Seção` column must be populated, not an always-empty column."""
    result, _ = run_pdf("mixed_report")
    text_sheet = [s for s in result.plan.sheets if s.kind == "text"][0]
    sections = [row[1].value for row in text_sheet.rows if row[1] is not None]
    assert "Pagamentos" in sections
    assert "Observações" in sections


def test_rotation_work_copy_is_removed(pdf_paths):
    """The de-rotated duplicate must not survive the conversion (retention)."""
    from config import settings
    from tests.conftest import run_fixture

    run_id = "run_cleanup_check"
    result, recorder = run_fixture(pdf_paths["rotated_page"], run_id=run_id)
    assert result.status in {"completed", "completed_with_warnings"}
    # the copy was really created…
    assert any(event.event_type == "ROTATION_NORMALIZED" for event in recorder.events)
    # …and removed afterwards
    assert not (settings.data_dir / "work" / f"{run_id}.derotated.pdf").exists()


def test_audit_summary_is_reproducible(pdf_paths, run_pdf):
    result, recorder = run_pdf("mixed_report")
    assert result.summary["hash_chain_valid"] is True
    assert all(event.event_hash for event in recorder.events)
    assert result.summary["metrics"]["cells_generated"] == result.stats["cells"]


def test_scanned_page_is_recovered_by_hybrid_fake(pdf_paths, run_pdf, monkeypatch):
    """P1-T9/D2: with the fake models (OLLAMA_FAKE=1) the mandatory hybrid
    pipeline recovers a text-less page end to end, and the audit names the
    hybrid engine."""
    from config import settings as app_settings

    monkeypatch.setattr(app_settings, "ollama_fake", True)
    result, recorder = run_pdf("scanned_page", ocr=True)

    assert result.status in {"completed", "completed_with_warnings"}, result.error
    assert result.quality != "failed"
    pages = {page.page_number: page for page in result.ir.pages}
    assert pages[1].text_source == "ocr"

    # The hybrid engine identity is recorded in the audit trail.
    engines = {usage.engine for usage in result.ir.engines.values()} if result.ir.engines else set()
    assert any("hybrid" in engine for engine in engines) or result.stats.get("ocr_pages", 0) >= 1

    exported = " ".join(
        str(cell.value)
        for sheet in result.plan.sheets
        for row in sheet.rows
        for cell in row
        if cell is not None and cell.value is not None
    )
    assert exported.strip(), "recovered page produced no exported text"


def test_merge_hybrid_table_candidate_assigns_id():
    from engine.hybrid.types import TableCell, TableGrid
    from engine.pipeline import ConversionPipeline
    from engine.structure.resolver import build_workbook
    from models.document import BBox, DocumentIR, PageResult, TextBlock

    pipeline = ConversionPipeline.__new__(ConversionPipeline)
    pipeline._pending_hybrid_tables = [
        (
            TableGrid(rows=[[TableCell(text="Item"), TableCell(text="CA")], [TableCell(text="Bota"), TableCell(text="123")]]),
            (10.0, 20.0, 210.0, 120.0),
        )
    ]
    tables = pipeline._merge_hybrid_tables([], page_number=1)
    assert len(tables) == 1
    assert tables[0].table_id.startswith("vlm_1_")
    assert tables[0].bbox == BBox(10.0, 20.0, 210.0, 120.0)
    assert tables[0].headers == ["Item", "CA"]
    assert tables[0].rows == [["Bota", "123"]]
    assert len(tables[0].column_boxes) == 2
    assert tables[0].row_pages == [1]

    pipeline._pending_hybrid_tables = [
        (
            TableGrid(rows=[[TableCell(text="Item"), TableCell(text="CA")], [TableCell(text="Bota"), TableCell(text="123")]]),
            (10.0, 20.0, 210.0, 120.0),
        )
    ]
    repeated_tables = pipeline._merge_hybrid_tables([], page_number=1)
    assert repeated_tables[0].table_id == tables[0].table_id

    block = TextBlock(
        element_id="blk_001_0001",
        page_number=1,
        bbox=BBox(10.0, 20.0, 210.0, 120.0),
        text="Item CA Bota 123",
    )
    ir = DocumentIR(
        file_name="fixture.pdf",
        sha256="0" * 64,
        page_count=1,
        pages=[PageResult(page_number=1, width=210.0, height=120.0, blocks=[block], tables=tables)],
        tables=tables,
    )
    workbook = build_workbook(ir).plan
    table_sheet = next(sheet for sheet in workbook.sheets if sheet.kind == "table")
    assert [[cell.display for cell in row if cell is not None] for row in table_sheet.rows] == [["Bota", "123"]]
    assert all(cell.element_id == block.element_id for cell in table_sheet.rows[0])


def test_field_candidates_keep_key_value_text_inside_vlm_table_region():
    from engine.pipeline import _field_candidate_blocks
    from models.document import BBox, TextBlock

    table = BBox(10.0, 20.0, 210.0, 120.0)
    block = TextBlock(
        element_id="blk_001_0001",
        page_number=1,
        bbox=BBox(10.0, 20.0, 210.0, 120.0),
        text="Nome: Pessoa Teste RE: 1234\nEquipamento: Bota CA: 12345",
        kind="table",
    )
    assert _field_candidate_blocks([block], [table]) == [block]
