"""Compare ONNX layout detections with Transformers references on image fixtures.

Run from ``services/converter``. With ``--write-reference-dir`` the script
records PP-DocLayoutV3 Transformers outputs as JSON; a subsequent run checks
the ONNX backend against those immutable references.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image

from engine.hybrid.layout_detector import _build_onnx_detector, _build_transformers_detector

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}


def _region_payload(regions) -> list[dict]:
    return [
        {
            "label": region.label_raw,
            "score": float(region.score),
            "bbox_pt": [float(value) for value in region.bbox_pt],
            "reading_index": int(region.reading_index),
        }
        for region in regions
    ]


def _iou(left, right) -> float:
    x0 = max(left[0], right[0])
    y0 = max(left[1], right[1])
    x1 = min(left[2], right[2])
    y1 = min(left[3], right[3])
    intersection = max(0.0, x1 - x0) * max(0.0, y1 - y0)
    area_left = max(0.0, left[2] - left[0]) * max(0.0, left[3] - left[1])
    area_right = max(0.0, right[2] - right[0]) * max(0.0, right[3] - right[1])
    union = area_left + area_right - intersection
    return intersection / union if union else 1.0


def _read_reference(path: Path) -> dict:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload.get("regions"), list):
        raise ValueError(f"referência sem lista regions: {path}")
    return payload


def check_parity(
    images_dir: Path,
    *,
    onnx_dir: Path,
    reference_model_dir: Path | None = None,
    reference_dir: Path | None = None,
    min_iou: float = 0.9,
    min_images: int = 20,
    score_threshold: float = 0.45,
) -> tuple[bool, dict]:
    images = sorted(
        (path for path in Path(images_dir).iterdir() if path.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda path: path.name.casefold(),
    )
    if len(images) < min_images:
        return False, {"error": f"esperadas pelo menos {min_images} imagens; encontradas {len(images)}"}
    if reference_dir is None and reference_model_dir is None:
        raise ValueError("informe --reference-dir ou --reference-model-dir")

    reference_detector = (
        _build_transformers_detector(Path(reference_model_dir), score_threshold)
        if reference_dir is None else None
    )
    onnx_detector = _build_onnx_detector(Path(onnx_dir), score_threshold)
    results = []
    try:
        for image_path in images:
            with Image.open(image_path) as source:
                image = source.convert("RGB")
            size_pt = (float(image.width), float(image.height))
            if reference_dir is not None:
                ref_path = Path(reference_dir) / f"{image_path.stem}.json"
                reference_payload = _read_reference(ref_path)
                expected = reference_payload["regions"]
            else:
                reference_payload = {
                    "image": image_path.name,
                    "width": image.width,
                    "height": image.height,
                    "regions": _region_payload(reference_detector.detect(image, size_pt)),
                }
                expected = reference_payload["regions"]
            actual = _region_payload(onnx_detector.detect(image, size_pt))
            count_match = len(expected) == len(actual)
            label_order_match = count_match and all(
                left.get("label") == right.get("label")
                and left.get("reading_index") == right.get("reading_index")
                for left, right in zip(expected, actual, strict=False)
            )
            ious = [
                _iou(left["bbox_pt"], right["bbox_pt"])
                for left, right in zip(expected, actual, strict=False)
            ]
            mean_iou = sum(ious) / len(ious) if ious else (1.0 if count_match else 0.0)
            results.append({
                "image": image_path.name,
                "expected_regions": len(expected),
                "actual_regions": len(actual),
                "labels_and_order_match": label_order_match,
                "mean_iou": mean_iou,
                "passed": label_order_match and mean_iou >= min_iou,
            })
    finally:
        onnx_detector.close()
        if reference_detector is not None:
            reference_detector.close()
    passed = bool(results) and all(result["passed"] for result in results)
    return passed, {
        "images": len(results),
        "score_threshold": score_threshold,
        "min_iou": min_iou,
        "mean_iou": sum(item["mean_iou"] for item in results) / len(results) if results else 0,
        "all_labels_and_order_match": all(item["labels_and_order_match"] for item in results),
        "results": results,
    }


def write_references(
    images_dir: Path,
    *,
    reference_model_dir: Path,
    output_dir: Path,
    score_threshold: float = 0.45,
    min_images: int = 20,
) -> dict:
    """Write immutable HF references separately to keep peak memory bounded."""
    images = sorted(
        (path for path in Path(images_dir).iterdir() if path.suffix.lower() in IMAGE_SUFFIXES),
        key=lambda path: path.name.casefold(),
    )
    if len(images) < min_images:
        raise ValueError(f"esperadas pelo menos {min_images} imagens; encontradas {len(images)}")
    detector = _build_transformers_detector(Path(reference_model_dir), score_threshold)
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    written = []
    try:
        for image_path in images:
            with Image.open(image_path) as source:
                image = source.convert("RGB")
            payload = {
                "image": image_path.name,
                "width": image.width,
                "height": image.height,
                "regions": _region_payload(
                    detector.detect(image, (float(image.width), float(image.height)))
                ),
            }
            path = output_dir / f"{image_path.stem}.json"
            path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            written.append(path.name)
    finally:
        detector.close()
    return {
        "mode": "write_reference_only",
        "images": len(written),
        "score_threshold": score_threshold,
        "reference_dir": str(output_dir),
        "files": written,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--images-dir", type=Path, required=True)
    parser.add_argument("--onnx-dir", type=Path)
    parser.add_argument("--reference-model-dir", type=Path)
    parser.add_argument("--reference-dir", type=Path, help="JSON references geradas pelo Transformers")
    parser.add_argument("--write-reference-dir", type=Path,
                        help="gera referências HF e encerra (sem carregar ONNX; permite execução sequencial)")
    parser.add_argument("--min-iou", type=float, default=0.90)
    parser.add_argument("--min-images", type=int, default=20)
    parser.add_argument("--score-threshold", type=float, default=0.45)
    args = parser.parse_args(argv)
    try:
        if args.write_reference_dir is not None:
            if args.reference_model_dir is None:
                parser.error("--write-reference-dir requer --reference-model-dir")
            report = write_references(
                args.images_dir,
                reference_model_dir=args.reference_model_dir,
                output_dir=args.write_reference_dir,
                score_threshold=args.score_threshold,
                min_images=args.min_images,
            )
            print(json.dumps(report, indent=2, ensure_ascii=False))
            return 0
        if args.onnx_dir is None:
            parser.error("--onnx-dir é obrigatório no modo de comparação")
        passed, report = check_parity(
            args.images_dir,
            onnx_dir=args.onnx_dir,
            reference_model_dir=args.reference_model_dir,
            reference_dir=args.reference_dir,
            min_iou=args.min_iou,
            min_images=args.min_images,
            score_threshold=args.score_threshold,
        )
    except Exception as exc:  # give actionable CLI diagnostics
        parser.exit(2, f"falha na verificação de paridade: {exc}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
