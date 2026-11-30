"""P1-T4 — layout detector interface, labels, manifest and factory."""

from __future__ import annotations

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
        ("model.onnx", b"onnx weights"),
        ("config.json", b"{}"),
        ("preprocessor_config.json", b"{}"),
    ):
        (model / name).write_bytes(content)
    assert verify(model).ok is False  # installed models require a complete manifest

    import hashlib
    import json

    manifest = {"files": {"model.onnx": hashlib.sha256(b"onnx weights").hexdigest()}}
    (model / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert verify(model).ok is False  # every installed artifact must be covered
    manifest = {
        "files": {
            name: hashlib.sha256((model / name).read_bytes()).hexdigest()
            for name in ("model.onnx", "config.json", "preprocessor_config.json")
        }
    }
    (model / "MANIFEST.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert verify(model).ok is True
    (model / "model.onnx").write_bytes(b"tampered")
    broken = verify(model)
    assert broken.ok is False and "sha256" in broken.reason


def test_onnx_detector_applies_sigmoid_threshold_and_configured_normalization(tmp_path, monkeypatch):
    import json
    import sys
    from types import SimpleNamespace

    import numpy as np

    (tmp_path / "model.onnx").write_bytes(b"fake")
    (tmp_path / "config.json").write_text(
        '{"id2label":{"0":"text","1":"table"}}', encoding="utf-8"
    )
    (tmp_path / "preprocessor_config.json").write_text(
        json.dumps({
            "do_resize": True,
            "size": {"shortest_edge": 8, "max_size": 12},
            "do_rescale": True,
            "rescale_factor": 1 / 255,
            "do_normalize": True,
            "image_mean": [0.5, 0.5, 0.5],
            "image_std": [0.5, 0.5, 0.5],
        }),
        encoding="utf-8",
    )

    captured = {}

    class _Session:
        def __init__(self, *_args, **_kwargs):
            pass

        def get_inputs(self):
            return [SimpleNamespace(name="pixel_values", shape=[1, 3, None, None])]

        def run(self, _outputs, feed):
            captured["input"] = feed["pixel_values"]
            # PP-DocLayoutV3 uses sigmoid class scores, an order head, and masks.
            logits = np.asarray(
                [[[2.0, 0.0], [0.0, 3.0], [0.0, 4.0]]],
                dtype=np.float32,
            )
            boxes = np.asarray(
                [[[0.25, 0.25, 0.2, 0.2], [0.5, 0.5, 0.4, 0.4], [0.8, 0.8, 0.1, 0.1]]],
                dtype=np.float32,
            )
            order_logits = np.asarray([[
                [0.0, -8.0, -8.0],
                [8.0, 0.0, 8.0],
                [8.0, -8.0, 0.0],
            ]], dtype=np.float32)
            masks = np.zeros((1, 3, 2, 2), dtype=np.float32)
            return [logits, boxes, order_logits, masks]

    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(
        InferenceSession=_Session, SessionOptions=lambda: object()
    ))
    from engine.hybrid.layout_detector import _build_onnx_detector

    detector = _build_onnx_detector(tmp_path, score_threshold=0.96)
    regions = detector.detect(Image.new("RGB", (4, 4), (255, 255, 255)), (400.0, 400.0))

    assert len(regions) == 1
    assert regions[0].label_raw == "table"
    assert regions[0].score == pytest.approx(1 / (1 + np.exp(-4.0)))
    # (255 / 255 - .5) / .5 == 1 with the configured preprocess settings.
    assert np.allclose(captured["input"], 1.0)
    assert captured["input"].shape == (1, 3, 8, 8)


def test_factory_reports_missing_model(tmp_path, monkeypatch):
    from config import Settings

    fresh = Settings(_env_file=None)
    monkeypatch.setattr(type(fresh), "layout_model_dir_resolved", property(lambda self: tmp_path / "none"))
    factory = LayoutDetectorFactory(fresh)
    with pytest.raises(LayoutModelMissing):
        factory.build()


def test_layout_parity_iou_metric():
    from scripts.layout_parity_check import _iou

    assert _iou([0, 0, 10, 10], [0, 0, 10, 10]) == 1.0
    assert _iou([0, 0, 10, 10], [5, 5, 15, 15]) == pytest.approx(1 / 7)


def test_pp_doclayout_v3_uses_sigmoid_topk_and_model_reading_order():
    import numpy as np

    from engine.hybrid.layout_detector import _postprocess_pp_doclayoutv3

    logits = np.asarray([[[2.0, 0.0], [0.0, 3.0], [0.0, 4.0]]], dtype=np.float32)
    boxes = np.asarray([[
        [0.1, 0.1, 0.1, 0.1],
        [0.2, 0.2, 0.2, 0.2],
        [0.3, 0.3, 0.3, 0.3],
    ]], dtype=np.float32)
    # The official pairwise vote yields query order 1, 2, 0, unlike score order.
    order_logits = np.asarray([[
        [0.0, -8.0, -8.0],
        [8.0, 0.0, 8.0],
        [8.0, -8.0, 0.0],
    ]], dtype=np.float32)

    detections = _postprocess_pp_doclayoutv3(
        logits, boxes, order_logits, score_threshold=0.87
    )

    assert [item["query_index"] for item in detections] == [1, 2, 0]
    assert [item["label_id"] for item in detections] == [1, 1, 0]
    assert [item["score"] for item in detections] == pytest.approx([
        1 / (1 + np.exp(-3.0)),
        1 / (1 + np.exp(-4.0)),
        1 / (1 + np.exp(-2.0)),
    ])


def test_transformers_detector_uses_inference_mode_and_keeps_boxes(tmp_path, monkeypatch):
    import sys
    from contextlib import contextmanager
    from types import SimpleNamespace

    calls = {"inference": 0, "model_loads": 0, "processor_loads": 0}

    @contextmanager
    def inference_mode():
        calls["inference"] += 1
        yield

    class _Tensor:
        def __init__(self, value):
            self.value = value

        def detach(self):
            return self

        def cpu(self):
            return self

        def tolist(self):
            return self.value

    class _Processor:
        @classmethod
        def from_pretrained(cls, _path):
            calls["processor_loads"] += 1
            return cls()

        def __call__(self, **_kwargs):
            return {"input": "fixture"}

        def post_process_object_detection(self, _outputs, *, threshold, target_sizes):
            assert threshold == 0.4
            assert target_sizes == [(1000, 800)]
            return [{
                "boxes": _Tensor([[20.0, 30.0, 100.0, 150.0]]),
                "scores": _Tensor([0.93]),
                "labels": _Tensor([0]),
                "polygon_points": [_Tensor([[20.0, 30.0], [100.0, 30.0], [100.0, 150.0], [20.0, 150.0]])],
            }]

    class _Model:
        config = SimpleNamespace(id2label={0: "text"})

        @classmethod
        def from_pretrained(cls, _path):
            calls["model_loads"] += 1
            return cls()

        def eval(self):
            return self

        def __call__(self, **_kwargs):
            return "unchanged model outputs"

    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            AutoImageProcessor=_Processor,
            AutoModelForObjectDetection=_Model,
        ),
    )
    monkeypatch.setitem(sys.modules, "torch", SimpleNamespace(inference_mode=inference_mode))

    from engine.hybrid.layout_detector import _build_transformers_detector

    detector = _build_transformers_detector(tmp_path, score_threshold=0.4)
    regions = detector.detect(_blank(800, 1000), (400.0, 500.0))
    detector.release_for_ocr()
    regions_after_reload = detector.detect(_blank(800, 1000), (400.0, 500.0))

    assert calls["inference"] == 2
    assert calls["processor_loads"] == 2
    assert calls["model_loads"] == 2
    assert len(regions) == 1
    assert regions[0].bbox_pt == (10.0, 15.0, 50.0, 75.0)
    assert regions[0].polygon_pt == ((10.0, 15.0), (50.0, 15.0), (50.0, 75.0), (10.0, 75.0))
    assert regions[0].score == 0.93
    assert [(r.bbox_pt, r.score, r.category) for r in regions_after_reload] == [
        (r.bbox_pt, r.score, r.category) for r in regions
    ]
