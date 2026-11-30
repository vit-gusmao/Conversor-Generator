"""Pytest configuration and shared fixtures.

Environment is configured **before** importing the application so the cached
settings singleton points at an isolated database and storage root.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

_TEST_ROOT = Path(tempfile.mkdtemp(prefix="pdf2x-tests-"))
os.environ.setdefault("CONVERTER_DATABASE_URL", f"sqlite:///{_TEST_ROOT.as_posix()}/test.db")
os.environ.setdefault("STORAGE_LOCAL_ROOT", str(_TEST_ROOT / "storage"))
os.environ.setdefault("RUNTIME_MODE", "standalone")
os.environ.setdefault("CONVERTER_OCR_ENABLED", "false")
os.environ.setdefault("CONVERTER_QUEUE", "inline")
os.environ.setdefault("CONVERTER_INTERNAL_TOKEN", "test-internal-token")
os.environ.setdefault("CONVERTER_WORKERS", "2")
os.environ.setdefault("LOG_LEVEL", "WARNING")
# Small parts so a two-kilobyte fixture still exercises multi-part assembly.
os.environ.setdefault("UPLOAD_PART_BYTES", "512")

from audit.events import AuditRecorder  # noqa: E402
from engine.pipeline import ConversionPipeline, PipelineOptions, PipelineResult  # noqa: E402
from tests.fixtures.generate_pdfs import generate_all  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def _database_schema() -> None:
    """Creates the isolated test schema once.

    The FastAPI lifespan does this for HTTP tests; direct repository/queue
    tests need the tables too, so the schema is created up front (idempotent).
    """
    from models.db import init_db

    init_db()


@pytest.fixture(scope="session")
def pdf_paths() -> dict[str, Path]:
    return generate_all(_TEST_ROOT / "fixtures")


@pytest.fixture(scope="session")
def test_root() -> Path:
    return _TEST_ROOT


def run_fixture(
    path: Path,
    *,
    ocr: bool = False,
    run_id: str | None = None,
    no_engine: bool = False,
) -> tuple[PipelineResult, AuditRecorder]:
    """Run the pipeline on a fixture.

    ``no_engine`` forces the "no OCR engine installed" condition so the
    degradation path is deterministic regardless of which recognizer happens
    to be installed on the machine running the suite.
    """
    run_id = run_id or f"run_test_{path.stem}"
    recorder = AuditRecorder(run_id=run_id)
    pipeline = ConversionPipeline(
        pdf_path=path,
        run_id=run_id,
        conversion_id=f"conv_{path.stem}",
        recorder=recorder,
        options=PipelineOptions(ocr_enabled=ocr, internal_test_mode=True),
    )
    if no_engine:
        from unittest.mock import patch

        from engine.ocr.engines import NullEngine

        with patch("engine.ocr.ocr_runner.get_engine", return_value=NullEngine()):
            return pipeline.run(), recorder
    return pipeline.run(), recorder


@pytest.fixture()
def run_pdf(pdf_paths):
    def _run(
        name: str, *, ocr: bool = False, no_engine: bool = False
    ) -> tuple[PipelineResult, AuditRecorder]:
        return run_fixture(pdf_paths[name], ocr=ocr, no_engine=no_engine)

    return _run


@pytest.fixture(scope="session")
def _session_api_client():
    from fastapi.testclient import TestClient

    from api.main import app

    with TestClient(app) as client:
        yield client


@pytest.fixture()
def api_client(monkeypatch, _session_api_client):
    """Use deterministic internal OCR only for this API integration test.

    The underlying TestClient is session-scoped to avoid repeated app startup,
    while test dependency patches are function-scoped and avoid process-wide
    settings changes. Direct tests still exercise strict public preflight.
    """
    import engine.pipeline as pipeline_module
    from engine.hybrid.layout_detector import FakeLayoutDetector
    from engine.hybrid.types import LayoutRegion
    from engine.pipeline import ConversionPipeline
    from llm.fakes import FakeMiniCpmClient
    from worker import tasks

    original_options_from = tasks._options_from

    def internal_test_options(raw, probe=None):
        options = original_options_from(raw, probe)
        options.internal_test_mode = True
        ocr_options = raw.get("ocr") if isinstance(raw, dict) else None
        explicitly_disabled = (
            isinstance(ocr_options, dict) and ocr_options.get("enabled") is False
        ) or (
            isinstance(raw, dict)
            and (raw.get("ocr") is False or raw.get("ocr_enabled") is False)
        )
        if not explicitly_disabled:
            options.ocr_enabled = True
        return options

    def fake_layout(self):
        detector = FakeLayoutDetector()
        detector.register(
            "*",
            [
                LayoutRegion(
                    region_id="api_test_full_page",
                    label_raw="text",
                    category="text",
                    score=1.0,
                    bbox_pt=(0.0, 0.0, 10_000.0, 10_000.0),
                    reading_index=0,
                )
            ],
        )
        return detector

    monkeypatch.setattr(tasks, "_options_from", internal_test_options)
    monkeypatch.setattr(pipeline_module, "_hybrid_preflight", lambda: None)
    monkeypatch.setattr(ConversionPipeline, "_build_layout_detector", fake_layout)
    monkeypatch.setattr("llm.fakes.make_vlm_client", lambda **kwargs: FakeMiniCpmClient(**kwargs))
    return _session_api_client


@pytest.fixture()
def batch_fake_ocr(monkeypatch):
    """Enable the private fake OCR path only for explicitly opted-in batch tests."""
    from config import settings
    from worker import tasks

    monkeypatch.setattr(settings, "ollama_fake", True)
    original_options_from = tasks._options_from

    def internal_test_options(raw, probe=None):
        options = original_options_from(raw, probe)
        options.internal_test_mode = True
        return options

    monkeypatch.setattr(tasks, "_options_from", internal_test_options)
