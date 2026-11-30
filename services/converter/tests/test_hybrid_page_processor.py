from __future__ import annotations

from types import SimpleNamespace
from contextlib import nullcontext

import pytest

from engine.hybrid.page_processor import HybridPageProcessor, _Cancelled
from engine.hybrid.types import (
    EmbeddedImage,
    LayoutRegion,
    RegionOcrResult,
    RegionPlan,
)
from engine.pipeline import ConversionPipeline, PipelineOptions
from audit.events import AuditRecorder
from engine.validation.candidate_validator import quality_from_checks, validate_plan
from models.document import CellPlan, DocumentIR, PageResult, SheetPlan, WorkbookPlan


class _Page:
    rect = SimpleNamespace(width=100.0, height=100.0)


class _Document:
    def load_page(self, _page_no):
        return _Page()


class _Layout:
    def detect(self, _image, _size):
        return []


def _processor(monkeypatch, *, plan, ocr_result, images=None):
    import engine.hybrid.page_processor as module

    monkeypatch.setattr(module, "extract_plumber_words", lambda _page: [])
    monkeypatch.setattr(module, "extract_pymupdf_words", lambda _page: [])
    monkeypatch.setattr(module, "reconcile_words", lambda _a, _b: [])
    monkeypatch.setattr(
        module, "render_page_png", lambda *_args: SimpleNamespace(image=b"page")
    )
    monkeypatch.setattr(module, "extract_embedded_images", lambda *_args, **_kwargs: images or [])
    processor = HybridPageProcessor(
        _Layout(),
        SimpleNamespace(model="minicpm"),
        object(),
        settings=SimpleNamespace(
            layout_base_dpi=72,
            ocr_vlm_model="minicpm",
            hybrid_min_image_px=1,
            hybrid_min_image_area_ratio=0.01,
        ),
    )
    monkeypatch.setattr(
        processor._planner,
        "plan_page",
        lambda **_kwargs: ([plan], 1.0),
    )
    monkeypatch.setattr(
        processor,
        "_read_region",
        lambda *_args, **_kwargs: ocr_result,
    )
    return processor


def _plan(*, source="layout", prompt_kind="table"):
    region = LayoutRegion(
        "required_region",
        "table",
        "table",
        0.9,
        (0.0, 0.0, 100.0, 100.0),
        source=source,
    )
    return RegionPlan(region, 1.0, 72.0, [(0.0, 0.0, 100.0, 100.0)], [], prompt_kind)


def test_cancel_request_is_not_swallowed_before_ocr(monkeypatch):
    plan = _plan()
    processor = _processor(
        monkeypatch,
        plan=plan,
        ocr_result=RegionOcrResult("required_region", "data", ["data"]),
    )
    called = []
    monkeypatch.setattr(
        processor,
        "_read_region",
        lambda *_args, **_kwargs: called.append(True),
    )

    with pytest.raises(_Cancelled):
        processor.process(_Document(), SimpleNamespace(pages=[object()]), 0, cancel_check=lambda: True)

    assert called == []


def test_full_page_render_is_closed_before_ocr_regions(monkeypatch):
    import engine.hybrid.page_processor as module

    closed = []

    class _RenderedPageImage:
        def close(self):
            closed.append(True)

    processor = _processor(
        monkeypatch,
        plan=_plan(),
        ocr_result=RegionOcrResult("required_region", "cell", ["cell"]),
    )
    monkeypatch.setattr(
        module,
        "render_page_png",
        lambda *_args: SimpleNamespace(image=_RenderedPageImage(), png=b"full page"),
    )
    monkeypatch.setattr(
        processor,
        "_read_region",
        lambda *_args, **_kwargs: (
            pytest.fail("OCR started before the full-page render was released")
            if not closed
            else RegionOcrResult("required_region", "cell", ["cell"])
        ),
    )

    processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert closed == [True]


def test_corpus_resource_guard_logs_and_aborts_below_commit_floor(monkeypatch, caplog):
    import engine.hybrid.page_processor as module

    caplog.set_level("INFO")
    monkeypatch.setenv("CORPUS_ABORT_BELOW_FREE_COMMIT_GB", "1")
    monkeypatch.setattr(module, "_available_commit_bytes", lambda: int(0.75 * 1024**3))

    with pytest.raises(module.HybridResourceLimitError, match="stage=before_ollama_text"):
        module._corpus_resource_checkpoint("before_ollama_text")

    assert "CORPUS_RESOURCE stage=before_ollama_text" in caplog.text
    assert "free_commit_gb=0.75" in caplog.text


def test_corpus_layout_release_runs_after_planning_before_ocr(monkeypatch):
    import engine.hybrid.page_processor as module

    monkeypatch.setenv("CORPUS_RELEASE_LAYOUT_BEFORE_OCR", "true")
    monkeypatch.delenv("CORPUS_ABORT_BELOW_FREE_COMMIT_GB", raising=False)
    released = []

    class _ReleasingLayout(_Layout):
        def release_for_ocr(self):
            released.append(True)

    processor = _processor(
        monkeypatch,
        plan=_plan(),
        ocr_result=RegionOcrResult("required_region", "cell", ["cell"]),
    )
    processor.layout = _ReleasingLayout()
    monkeypatch.setattr(
        processor,
        "_read_region",
        lambda *_args, **_kwargs: (
            pytest.fail("OCR started before layout weights were released")
            if not released
            else RegionOcrResult("required_region", "cell", ["cell"])
        ),
    )

    processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert released == [True]


@pytest.mark.parametrize(
    "ocr_result",
    [
        RegionOcrResult("required_region", "", [], error="all OCR tiles failed"),
        RegionOcrResult("required_region", "", []),
    ],
    ids=["all-tiles-failed", "empty-response"],
)
def test_image_backed_required_ocr_failure_is_retained(monkeypatch, ocr_result):
    plan = _plan()
    image = EmbeddedImage(
        1,
        (0.0, 0.0, 100.0, 100.0),
        (100.0, 0.0, 0.0, 100.0, 0.0, 0.0),
        100,
        100,
        b"image",
    )
    processor = _processor(monkeypatch, plan=plan, ocr_result=ocr_result, images=[image])

    result = processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert len(result.ocr_failures) == 1
    if ocr_result.error:
        assert result.ocr_failures[0].startswith("required_region:OCR failed: all OCR tiles failed")
    else:
        assert result.ocr_failures == [
            "required_region:empty OCR result for image-backed region"
        ]


def test_empty_non_image_region_can_be_legitimately_blank(monkeypatch):
    processor = _processor(
        monkeypatch,
        plan=_plan(),
        ocr_result=RegionOcrResult("required_region", "", []),
    )

    result = processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert result.ocr_failures == []


def test_empty_ocr_on_visually_blank_scan_region_is_not_a_failure(monkeypatch):
    from PIL import Image
    import io

    output = io.BytesIO()
    Image.new("RGB", (100, 100), "white").save(output, format="PNG")
    image = EmbeddedImage(
        1,
        (0.0, 0.0, 100.0, 100.0),
        (100.0, 0.0, 0.0, 100.0, 0.0, 0.0),
        100,
        100,
        output.getvalue(),
    )
    processor = _processor(
        monkeypatch,
        plan=_plan(prompt_kind="text"),
        ocr_result=RegionOcrResult("required_region", "", []),
        images=[image],
    )

    result = processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert result.ocr_failures == []


def test_skip_region_is_not_an_ocr_failure(monkeypatch):
    processor = _processor(
        monkeypatch,
        plan=_plan(prompt_kind="skip"),
        ocr_result=RegionOcrResult("required_region", "", [], error="not requested"),
    )

    result = processor.process(_Document(), SimpleNamespace(pages=[object()]), 0)

    assert result.ocr_failures == []


def test_pipeline_marks_unrecovered_required_region_as_partial_quality(monkeypatch, tmp_path):
    import engine.pipeline as pipeline_module
    import llm.coordinator as coordinator_module

    source = tmp_path / "source.pdf"
    source.write_bytes(b"test source")
    recorder = SimpleNamespace(issues=[])
    recorder.issue = lambda *args, **kwargs: recorder.issues.append((args, kwargs))
    pipeline = ConversionPipeline(
        pdf_path=source,
        run_id="run_ocr_gap",
        conversion_id="conv_ocr_gap",
        recorder=recorder,
        options=PipelineOptions(ocr_enabled=True),
    )
    native = SimpleNamespace(
        width=100,
        height=100,
        rotation=0,
        char_count=0,
        tokens=[],
        rotated_tokens=[],
        quality={"score": 0.2},
        text_is_invisible=False,
        is_blank=False,
        has_text_layer=False,
        image_count=1,
        image_coverage=1.0,
        to_metrics=lambda: {"images": 1, "image_coverage": 1.0},
    )
    monkeypatch.setattr(pipeline_module, "extract_native", lambda *_args, **_kwargs: native)
    monkeypatch.setattr(pipeline_module, "classify_page", lambda _native: "scan")
    monkeypatch.setattr(coordinator_module, "get_coordinator", lambda: SimpleNamespace(use=lambda *_a, **_k: nullcontext()))

    class _Hybrid:
        _recorder = None

        def process(self, *_args, **_kwargs):
            from engine.hybrid.types import HybridPageResult

            return HybridPageResult(
                page_number=1,
                regions=[],
                coverage_ratio=1.0,
                timings={},
                warnings=[],
                ocr_failures=["table_1:OCR failed"],
            )

    captured = {}
    monkeypatch.setattr(pipeline, "_tokens_from_hybrid", lambda *_args: ([], "none", 0))
    monkeypatch.setattr(
        pipeline,
        "_finalize_page",
        lambda page_result, *_args, **_kwargs: captured.setdefault("page", page_result),
    )
    pipeline._plumber_pdf = SimpleNamespace()

    pipeline._process_page(
        0,
        1,
        object(),
        object(),
        DocumentIR("source.pdf", "a" * 64, 1),
        hybrid_doc=object(),
        hybrid=_Hybrid(),
    )

    page = captured["page"]
    checks = validate_plan(
        WorkbookPlan(
            sheets=[
                SheetPlan(
                    name="Dados",
                    kind="records",
                    headers=["valor"],
                    rows=[[CellPlan("x", "x", "text", "valor", element_id="source")]],
                )
            ]
        ),
        DocumentIR("source.pdf", "a" * 64, 1, pages=[page]),
    )

    assert page.status == "partial"
    assert any(issue[0][0] == "OCR_REQUIRED_REGION_UNRECOVERED" for issue in recorder.issues)
    assert quality_from_checks(checks, has_content=True) == "partial"
