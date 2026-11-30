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

from engine.hybrid.layout_labels import category_for_label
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

    def release_for_ocr(self) -> None:  # pragma: no cover - interface
        """Optional memory release between layout inference and page OCR."""
        return None


def _pixel_to_pt(bbox_px, page_w_px, page_h_pt, page_w_pt) -> tuple[float, float, float, float]:
    x0, y0, x1, y1 = bbox_px
    if page_w_px <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    factor = page_w_pt / float(page_w_px)
    return (x0 * factor, y0 * factor, x1 * factor, y1 * factor)


def _regions_from_outputs(
    boxes, scores, labels, id2label, image: Image.Image, page_size_pt: tuple[float, float],
    polygons=None,
) -> list[LayoutRegion]:
    page_w_pt, page_h_pt = page_size_pt
    regions: list[LayoutRegion] = []
    unknown: list[str] = []
    for index, (box, score, label_id) in enumerate(zip(boxes, scores, labels, strict=True)):
        label = id2label.get(int(label_id), str(label_id))
        category, known = category_for_label(label)
        if not known:
            unknown.append(label)
        x0, y0, x1, y1 = _pixel_to_pt(box, image.width, page_h_pt, page_w_pt)
        polygon_pt = None
        if polygons is not None and index < len(polygons) and polygons[index] is not None:
            polygon = polygons[index]
            polygon_pt = tuple(
                (float(point[0]) * page_w_pt / max(1, image.width),
                 float(point[1]) * page_h_pt / max(1, image.height))
                for point in polygon
            )
        regions.append(
            LayoutRegion(
                region_id=f"lr_{uuid.uuid4().hex[:10]}",
                label_raw=label,
                category=category,
                score=float(score),
                bbox_pt=(x0, y0, x1, y1),
                polygon_pt=polygon_pt,
                reading_index=index,
                source="layout",
            )
        )
    if unknown:
        logger.info("LAYOUT_LABEL_UNKNOWN: %s", sorted(set(unknown)))
    return regions


def _postprocess_pp_doclayoutv3(logits, boxes, order_logits, *, score_threshold: float):
    """Match PPDocLayoutV3ImageProcessor postprocessing without Torch.

    PP-DocLayoutV3 uses independent sigmoid class scores, top-k over query/class
    pairs, and a pairwise reading-order head. It does not use DETR softmax with
    a background class.
    """
    import numpy as np

    logits = np.asarray(logits, dtype=np.float32)[0]
    boxes = np.asarray(boxes, dtype=np.float32)[0]
    order_logits = np.asarray(order_logits, dtype=np.float32)
    if order_logits.ndim == 4:
        order_logits = order_logits[:, -1]
    order_logits = order_logits[0]
    scores_all = np.empty_like(logits)
    positive = logits >= 0
    scores_all[positive] = 1.0 / (1.0 + np.exp(-logits[positive]))
    exp_logits = np.exp(logits[~positive])
    scores_all[~positive] = exp_logits / (1.0 + exp_logits)

    query_count, class_count = scores_all.shape
    flat_indices = np.argsort(-scores_all.reshape(-1), kind="stable")[:query_count]
    selected_scores = scores_all.reshape(-1)[flat_indices]
    selected_labels = flat_indices % class_count
    selected_queries = flat_indices // class_count

    order_scores = np.empty_like(order_logits)
    positive_order = order_logits >= 0
    order_scores[positive_order] = 1.0 / (1.0 + np.exp(-order_logits[positive_order]))
    exp_order = np.exp(order_logits[~positive_order])
    order_scores[~positive_order] = exp_order / (1.0 + exp_order)
    # The source tensors are [batch, row, column]; dim=1 in Torch maps to
    # axis=0 after selecting a single batch item.
    order_votes = np.triu(order_scores, k=1).sum(axis=0)
    order_votes += np.tril(1.0 - order_scores.T, k=-1).sum(axis=0)
    order_pointers = np.argsort(order_votes, kind="stable")
    query_order = np.empty(query_count, dtype=np.int64)
    query_order[order_pointers] = np.arange(query_count, dtype=np.int64)

    keep = selected_scores >= score_threshold
    keep_indices = np.flatnonzero(keep)
    sorted_indices = keep_indices[np.argsort(query_order[selected_queries[keep_indices]], kind="stable")]
    return [
        {
            "score": float(selected_scores[index]),
            "label_id": int(selected_labels[index]),
            "query_index": int(selected_queries[index]),
            "reading_index": reading_index,
            "box_cxcywh": boxes[selected_queries[index]],
        }
        for reading_index, index in enumerate(sorted_indices)
    ]


def _polygons_from_masks(detections, masks, image_size, input_size, threshold):
    """Recover PP-DocLayoutV3 polygons from exported last-layer masks."""
    import numpy as np

    try:
        import cv2
    except ImportError:  # optional OCR extra; boxes remain usable without OpenCV
        cv2 = None

    masks = np.asarray(masks, dtype=np.float32)[0]
    image_w, image_h = image_size
    input_w, input_h = input_size
    polygons = []
    for detection in detections:
        cx, cy, width, height = detection["box_cxcywh"]
        x_min = int((cx - width / 2) * image_w)
        y_min = int((cy - height / 2) * image_h)
        x_max = int((cx + width / 2) * image_w)
        y_max = int((cy + height / 2) * image_h)
        rect = [(x_min, y_min), (x_max, y_min), (x_max, y_max), (x_min, y_max)]
        if cv2 is None or x_max <= x_min or y_max <= y_min:
            polygons.append(rect)
            continue
        query_mask = masks[detection["query_index"]]
        mask_probs = np.empty_like(query_mask, dtype=np.float32)
        positive_mask = query_mask >= 0
        mask_probs[positive_mask] = 1.0 / (1.0 + np.exp(-query_mask[positive_mask]))
        exp_mask = np.exp(query_mask[~positive_mask])
        mask_probs[~positive_mask] = exp_mask / (1.0 + exp_mask)
        query_mask = mask_probs
        query_mask = (query_mask > threshold).astype(np.uint8)
        mask_h, mask_w = query_mask.shape
        scale_x = mask_w / float(max(1, input_w))
        scale_y = mask_h / float(max(1, input_h))
        x_start = int(np.clip(round(x_min * scale_x), 0, mask_w))
        x_end = int(np.clip(round(x_max * scale_x), 0, mask_w))
        y_start = int(np.clip(round(y_min * scale_y), 0, mask_h))
        y_end = int(np.clip(round(y_max * scale_y), 0, mask_h))
        cropped = query_mask[y_start:y_end, x_start:x_end]
        if cropped.size == 0 or not np.any(cropped):
            polygons.append(rect)
            continue
        resized = cv2.resize(cropped, (x_max - x_min, y_max - y_min), interpolation=cv2.INTER_NEAREST)
        contours, _ = cv2.findContours(resized, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        if not contours:
            polygons.append(rect)
            continue
        contour = max(contours, key=cv2.contourArea)
        epsilon = 0.004 * cv2.arcLength(contour, True)
        points = cv2.approxPolyDP(contour, epsilon, True).reshape(-1, 2)
        if len(points) < 4:
            polygons.append(rect)
        else:
            polygons.append([(int(x + x_min), int(y + y_min)) for x, y in points])
    return polygons


def _build_transformers_detector(model_dir: Path, score_threshold: float):
    """Transformers backend (D6/D-A1): HF image processor + object detection."""
    import gc

    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    processor = None
    model = None

    def load_model() -> None:
        nonlocal processor, model
        if processor is None:
            processor = AutoImageProcessor.from_pretrained(str(model_dir))
        if model is None:
            model = AutoModelForObjectDetection.from_pretrained(str(model_dir))
            model.eval()

    class _Transformers(LayoutDetector):
        def detect(self, image: Image.Image, page_size_pt: tuple[float, float]):
            nonlocal processor, model
            import torch

            load_model()
            inputs = processor(images=image, return_tensors="pt")
            with torch.inference_mode():
                outputs = model(**inputs)
            target_sizes = [(image.height, image.width)]
            results = processor.post_process_object_detection(
                outputs, threshold=score_threshold, target_sizes=target_sizes
            )[0]
            boxes = results.get("boxes", []).detach().cpu().tolist() if results.get("boxes") is not None else []
            scores = results.get("scores", []).detach().cpu().tolist() if results.get("scores") is not None else []
            labels = results.get("labels", []).detach().cpu().tolist() if results.get("labels") is not None else []
            polygons = results.get("polygon_points")
            if polygons is not None:
                polygons = [
                    polygon.detach().cpu().tolist() if hasattr(polygon, "detach")
                    else (polygon.tolist() if hasattr(polygon, "tolist") else polygon)
                    for polygon in polygons
                ]
            id2label = getattr(model.config, "id2label", {}) or {}
            id2label = {int(k): str(v) for k, v in id2label.items()}
            return _regions_from_outputs(
                boxes, scores, labels, id2label, image, page_size_pt, polygons=polygons
            )

        def release_for_ocr(self) -> None:
            """Release Torch weights before OCR when the corpus opts in."""
            nonlocal processor, model
            model = None
            processor = None
            gc.collect()

        def close(self) -> None:
            self.release_for_ocr()

    load_model()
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

    def target_size(value, fallback):
        if isinstance(value, int) and value > 0:
            return value
        return fallback

    def preprocess(image: Image.Image, input_shape):
        from PIL import Image as PilImage

        _, _, graph_h, graph_w = input_shape
        configured = preprocessor.get("size") or {}
        if isinstance(configured, int):
            configured = {"shortest_edge": configured}
        if not isinstance(configured, dict):
            configured = {}
        out = image.convert("RGB")
        if preprocessor.get("do_resize", True):
            size_h = target_size(configured.get("height"), None)
            size_w = target_size(configured.get("width"), None)
            if size_h is not None and size_w is not None:
                resize_to = (size_w, size_h)
            else:
                short = configured.get("shortest_edge")
                long = configured.get("longest_edge") or configured.get("max_size")
                if short:
                    scale = float(short) / min(out.size)
                    if long:
                        scale = min(scale, float(long) / max(out.size))
                    resize_to = (max(1, round(out.width * scale)), max(1, round(out.height * scale)))
                elif long:
                    scale = float(long) / max(out.size)
                    resize_to = (max(1, round(out.width * scale)), max(1, round(out.height * scale)))
                else:
                    fallback_h = graph_h if isinstance(graph_h, int) else None
                    fallback_w = graph_w if isinstance(graph_w, int) else None
                    resize_to = (fallback_w, fallback_h) if fallback_h and fallback_w else out.size
            resampling = int(preprocessor.get("resample", 2))
            resampling = {
                0: PilImage.Resampling.NEAREST,
                1: PilImage.Resampling.LANCZOS,
                2: PilImage.Resampling.BILINEAR,
                3: PilImage.Resampling.BICUBIC,
                4: PilImage.Resampling.BOX,
                5: PilImage.Resampling.HAMMING,
            }.get(resampling, PilImage.Resampling.BILINEAR)
            out = out.resize(resize_to, resampling)
        arr = np.asarray(out, dtype=np.float32)
        if preprocessor.get("do_rescale", True):
            arr *= float(preprocessor.get("rescale_factor", 1.0 / 255.0))
        if preprocessor.get("do_normalize", True):
            mean = np.asarray(preprocessor.get("image_mean", [0.485, 0.456, 0.406]), dtype=np.float32)
            std = np.asarray(preprocessor.get("image_std", [0.229, 0.224, 0.225]), dtype=np.float32)
            arr = (arr - mean) / std
        return arr.transpose(2, 0, 1)[None, ...]

    class _Onnx(LayoutDetector):
        def detect(self, image: Image.Image, page_size_pt: tuple[float, float]):
            input_meta = session.get_inputs()[0]
            arr = preprocess(image, input_meta.shape)
            outputs = session.run(None, {input_meta.name: arr})
            if len(outputs) < 4:
                raise ValueError("ONNX PP-DocLayoutV3 deve expor logits, boxes, order_logits e masks")
            detections = _postprocess_pp_doclayoutv3(
                outputs[0], outputs[1], outputs[2], score_threshold=score_threshold
            )
            target_h, target_w = arr.shape[-2:]
            pixel_boxes = []
            for detection in detections:
                cx, cy, width, height = detection["box_cxcywh"]
                pixel_boxes.append([
                    (cx - width / 2) * image.width,
                    (cy - height / 2) * image.height,
                    (cx + width / 2) * image.width,
                    (cy + height / 2) * image.height,
                ])
            polygons = _polygons_from_masks(
                detections, outputs[3], (image.width, image.height), (target_w, target_h), score_threshold
            )
            return _regions_from_outputs(
                pixel_boxes,
                [detection["score"] for detection in detections],
                [detection["label_id"] for detection in detections],
                id2label,
                image,
                page_size_pt,
                polygons=polygons,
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
