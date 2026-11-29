"""P1-T4 — layout detector interface, labels, manifest and factory."""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from engine.hybrid.layout_detector import (
    FakeLayoutDetector,
    LayoutDetectorFactory,
)
from engine.hybrid.layout_labels import category_for_label, load_id2label
from engine.hybrid.types import LayoutRegion
from models.layout_manifest import LayoutModelMissing, verify


def _blank(width=800, height=1000):
    return Image.new("RGB", (width, height), "white")


def test_fake_detector_clamps_to_page():
    detector = FakeLayoutDetector()
    detector.register(
        "*",
        [
            LayoutRegion(
                region_id="r1",
                label_raw="text",
                category="text",
                score=0.9,
                bbox_pt=(-10.0, -5.0, 900.0, 1200.0),
                reading_index=0,
            )
        ],
    )
    regions = detector.detect(_blank(), (595.0, 842.0))
    assert len(regions) == 1
    x0, y0, x1, y1 = regions[0].bbox_pt
    assert (x0, y0, x1, y1) == (0.0, 0.0, 595.0, 842.0)


def test_label_mapping_table():
    assert category_for_label("doc_title")[0] == "title"
    assert category_for_label("Table")[0] == "table"
    assert category_for_label("header_image")[0] == "figure"
    assert category_for_label("aside_text")[0] == "text"
    known = category_for_label("doc_title")
    assert known[1] is True
    unknown = category_for_label("selo_magico")
    assert unknown[0] == "text" and unknown[1] is False


def test_load_id2label_from_config(tmp_path):
    config = tmp_path / "config.json"
    config.write_text('{"id2label": {"0": "text", "1": "table"}}', encoding="utf-8")
    labels = load_id2label(tmp_path)
    assert labels == {0: "text", 1: "table"}
    with pytest.raises((ValueError, FileNotFoundError)):
        load_id2label(tmp_path.parent)


def test_manifest_verification(tmp_path):
    status = verify(tmp_path)
    assert status.ok is False and "dir" in status.missing or status.missing

    model = tmp_path / "model"
    model.mkdir()
    for name, content in (
        ("model.safetensors", b"weights"),
        ("config.json", b"{}"),
        ("preprocessor_config.json", b"{}"),
    ):
        (model / name).write_bytes(content)
    status = verify(model)
    assert status.ok is True

    import hashlib, json

    manifest = {"files": {"model.safetensors": hashlib.sha256(b"weights").hexdigest()}}
    (model / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert verify(model).ok is True
    (model / "model.safetensors").write_bytes(b"tampered")
    broken = verify(model)
    assert broken.ok is False and "sha256" in broken.reason


def test_factory_reports_missing_model(tmp_path, monkeypatch):
    from config import Settings

    fresh = Settings(_env_file=None)
    monkeypatch.setattr(type(fresh), "layout_model_dir_resolved", property(lambda self: tmp_path / "none"))
    factory = LayoutDetectorFactory(fresh)
    with pytest.raises(LayoutModelMissing):
        factory.build()
