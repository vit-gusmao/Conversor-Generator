"""Layout detection with PP-DocLayoutV3 (plano 01/D6).

Three implementations behind one interface:
- ``OnnxLayoutDetector`` — the packaged product path (onnxruntime);
- ``TransformersLayoutDetector`` — transformers+torch (used when ORT does not
  cover the running Python, e.g. 3.15 — decision D-A1 in RELATORIO-EXECUCAO,
  provided by plano 07 §7.1);
- ``FakeLayoutDetector`` — deterministic regions for tests.

`detect` returns regions in the model's reading order, in PDF points.
"""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

from PIL import Image

from engine.hybrid.layout_labels import category_for_label, load_id2label
from engine.hybrid.types import LayoutRegion
from models.layout_manifest import LayoutModelMissing, verify

logger = logging.getLogger(__name__)

_SESSION_CACHE: dict[int, object] = {}


class LayoutDetector:
    """Interface: image (pixels) + page size (pt) → regions (pt)."""

    def detect(self, image: Image.Image, page_size_pt: tuple[float, float]) -> list[LayoutRegion]:
        raise NotImplementedError

    def close(self) -> None:  # pragma: no cover - interface
        return None


def _pixel_to_pt(bbox_px, page_w_px, page_h_pt, page_w_pt) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = bbox_px
    if page_w_px <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    factor = page_w_pt / float(page_w_px)
    return (x0 * factor, y0 * factor, x1 * factor, y1 * factor)


def _regions_from_outputs(
    boxes, scores, labels, id2label, image: Image.Image, page_size_pt: tuple[float, float]
) -> list[LayoutRegion]:
    page_w_pt, page_h_pt = page_size_pt
    regions: list[LayoutRegion] = []
    unknown: list[str] = []
    for index, (box, score, label_id) in enumerate(zip(boxes, scores, labels)):
        label = id2label.get(int(label_id), str(label_id))
        category, known = category_for_label(label)
        if not known:
            unknown.append(label)
        x0, y0, x1, y1 = _pixel_to_pt(box, image.width, page_h_pt, page_w_pt)
        regions.append(
            LayoutRegion(
                region_id=f"lr_{uuid.uuid4().hex[:10]}",
                label_raw=label,
                category=category,
                score=float(score),
                bbox_pt=(x0, y0, x1, y1),
                polygon_pt=None,
                reading_index=index,
                source="layout",
            )
        )
    if unknown:
        logger.info("LAYOUT_LABEL_UNKNOWN: %s", sorted(set(unknown)))
    return regions


def _build_transformers_detector(model_dir: Path, score_threshold: float):
    """Transformers backend (D6/D-A1): HF image processor + object detection."""
    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    processor = AutoImageProcessor.from_pretrained(str(model_dir))
    model = AutoModelForObjectDetection.from_pretrained(str(model_dir))
    model.eval()

    class _Transformers(LayoutDetector):
        def detect(self, image: Image.Image, page_size_pt: tuple[float, float]):
            import torch

            inputs = processor(images=image, return_tensors="pt")
            with __import__("contextlib").nullcontext():
                outputs = model(**inputs)
            target_sizes = [(image.height, image.width)]
            results = processor.post_process_object_detection(
                outputs, threshold=score_threshold, target_sizes=target_sizes
            )[0]
            boxes = results.get("boxes", []).detach().cpu().tolist() if results.get("boxes") is not None else []
            scores = results.get("scores", []).detach().cpu().tolist() if results.get("scores") is not None else []
            labels = results.get("labels", []).detach().cpu().tolist() if results.get("labels") is not None else []
            id2label = getattr(model.config, "id2label", {}) or {}
            id2label = {int(k): str(v) for k, v in id2label.items()}
            return _regions_from_outputs(boxes, scores, labels, id2label, image, page_size_pt)

        def close(self) -> None:
            return None

    return _Transformers()


def _build_onnx_detector(model_dir: Path, score_threshold: float):
    """ONNX Runtime backend (D6): the packaged product path."""
    import numpy as np
    import onnxruntime as ort

    session = ort.InferenceSession(
        str(model_dir / "model.onnx"), providers=["CPUExecutionProvider"]
    )
    config = json.loads((model_dir / "config.json").read_text(encoding="utf-8"))
    preprocessor = json.loads((model_dir / "preprocessor_config.json").read_text(encoding="utf-8"))
    id2label = {int(k): str(v) for k, v in (config.get("id2label") or {}).items()}

    class _Onnx(LayoutDetector):
        def detect(self, image: Image.Image, page_size_pt: tuple[float, float]):
            input_meta = session.get_inputs()[0]
            _, _, target_h, target_w = input_meta.shape
            resized = image.convert("RGB").resize((int(target_w), int(target_h)))
            arr = np.asarray(resized, dtype=np.float32) / 255.0
            rescale = preprocessor.get("rescale_factor", 1.0)
            arr = arr * rescale
            mean = preprocessor.get("image_mean", [0.485, 0.456, 0.406])
            std = preprocessor.get("image_std", [0.229, 0.224, 0.225])
            arr = (arr - np.asarray(mean, dtype=np.float32)) / np.asarray(std, dtype=np.float32)
            arr = arr.transpose(2, 0, 1)[None, ...]
            outputs = session.run(None, {input_meta.name: arr})
            logits = outputs[0]
            boxes_raw = outputs[1] if len(outputs) > 1 else None
            # RT-DETR post-processing: top-k classes above threshold, cxcywh→xyxy.
            probs = logits[0]  # (num_queries, num_classes)
            class_ids = probs.argmax(axis=1)
            confidences = probs.max(axis=1)
            keep = confidences >= score_threshold
            order = np.argsort(-confidences[keep])
            keep_idx = np.flatnonzero(keep)[order]
            boxes = boxes_raw[0][keep_idx] if boxes_raw is not None else None
            if boxes is None:
                return []
            # cxcywh → xyxy in the resized pixel space
            cx, cy, w, h = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
            x0 = cx - w / 2
            y0 = cy - h / 2
            x1 = cx + w / 2
            y1 = cy + h / 2
            scale_x = image.width / float(target_w)
            scale_y = image.height / float(target_h)
            pixel_boxes = np.stack(
                [x0 * scale_x, y0 * scale_y, x1 * scale_x, y1 * scale_y], axis=1
            ).tolist()
            return _regions_from_outputs(
                pixel_boxes,
                confidences[keep_idx].tolist(),
                class_ids[keep_idx].tolist(),
                id2label,
                image,
                page_size_pt,
            )

        def close(self) -> None:
            return None

    return _Onnx()


class FakeLayoutDetector(LayoutDetector):
    """Deterministic regions per fixture (tests and OLLAMA_FAKE mode)."""

    def __init__(self, regions_by_fixture: dict[str, list[LayoutRegion]] | None = None) -> None:
        self._regions = regions_by_fixture or {}

    def register(self, key: str, regions: list[LayoutRegion]) -> None:
        self._regions[key] = regions

    def detect(self, image: Image.Image, page_size_pt: tuple[float, float]) -> list[LayoutRegion]:
        # The processor registers regions by image size signature in tests.
        key = f"{image.width}x{image.height}"
        regions = self._regions.get(key) or self._regions.get("*") or []
        page_w_pt, page_h_pt = page_size_pt
        output: list[LayoutRegion] = []
        for region in regions:
            x0, y0, x1, y1 = region.bbox_pt
            output.append(
                LayoutRegion(
                    region_id=region.region_id,
                    label_raw=region.label_raw,
                    category=region.category,
                    score=region.score,
                    bbox_pt=(
                        max(0.0, min(x0, page_w_pt)),
                        max(0.0, min(y0, page_h_pt)),
                        max(0.0, min(x1, page_w_pt)),
                        max(0.0, min(y1, page_h_pt)),
                    ),
                    polygon_pt=region.polygon_pt,
                    reading_index=region.reading_index,
                    source=region.source,
                )
            )
        return output


class LayoutDetectorFactory:
    """Builds the detector according to `layout_backend` (auto|onnx|transformers|fake)."""

    def __init__(self, settings) -> None:
        self._settings = settings

    def build(self) -> LayoutDetector:
        backend = self._settings.layout_backend
        if backend == "fake":
            return FakeLayoutDetector()
        model_dir = self._settings.layout_model_dir_resolved
        status = verify(model_dir)
        if not status.ok:
            raise LayoutModelMissing(
                f"modelo de layout ausente em {model_dir}: {status.missing or status.reason}; "
                "execute `pdf2x models install-layout --from-dir PASTA`"
            )
        threshold = self._settings.layout_score_threshold
        errors: list[str] = []
        order = ["onnx", "transformers"] if backend == "auto" else [backend]
        for candidate in order:
            try:
                if candidate == "onnx":
                    import onnxruntime  # noqa: F401

                    return _build_onnx_detector(model_dir, threshold)
                if candidate == "transformers":
                    return _build_transformers_detector(model_dir, threshold)
            except LayoutModelMissing:
                raise
            except Exception as exc:  # noqa: BLE001 - try the next backend
                errors.append(f"{candidate}: {exc}")
        raise LayoutModelMissing(
            "nenhum backend de layout disponível ("
            + "; ".join(errors)
            + "). Instale onnxruntime ou o extra layout-dev (torch+transformers)."
        )
