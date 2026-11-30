"""Export a local PP-DocLayoutV3 Transformers checkpoint to the product ONNX format.

Run from ``services/converter`` after installing the ``layout-dev`` extra. The
script does not download weights implicitly: ``--model-dir`` must point to a
local Transformers checkpoint so exports are reproducible and reviewable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image

from models.layout_manifest import write_manifest


def _input_size(processor, height: int | None, width: int | None) -> tuple[int, int]:
    size = getattr(processor, "size", None) or {}
    if isinstance(size, int):
        size = {"height": size, "width": size}
    height = height or size.get("height") or size.get("shortest_edge") or 640
    width = width or size.get("width") or size.get("shortest_edge") or height
    return int(height), int(width)


def export_model(model_dir: Path, output_dir: Path, *, opset: int = 18,
                 height: int | None = None, width: int | None = None,
                 source_repo: str = "PaddlePaddle/PP-DocLayoutV3_safetensors",
                 source_revision: str = "e4f489dc536556fc1be02b973ba06756e0d4a2ac",
                 source_license: str = "Apache-2.0") -> Path:
    """Export PP-DocLayoutV3 outputs needed for scores, reading order and masks."""
    import onnx
    import torch
    from transformers import AutoImageProcessor, AutoModelForObjectDetection

    model_dir = Path(model_dir)
    output_dir = Path(output_dir)
    processor = AutoImageProcessor.from_pretrained(str(model_dir), local_files_only=True)
    model = AutoModelForObjectDetection.from_pretrained(str(model_dir), local_files_only=True)
    model.eval()
    target_h, target_w = _input_size(processor, height, width)
    image = Image.new("RGB", (target_w, target_h), "white")
    sample = processor(images=image, return_tensors="pt")["pixel_values"]

    class ExportWrapper(torch.nn.Module):
        def __init__(self, wrapped):
            super().__init__()
            self.wrapped = wrapped

        def forward(self, pixel_values):
            result = self.wrapped(pixel_values=pixel_values)
            return result.logits, result.pred_boxes, result.order_logits, result.out_masks

    output_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = output_dir / "model.onnx"
    torch.onnx.export(
        ExportWrapper(model).eval(),
        (sample,),
        str(onnx_path),
        input_names=["pixel_values"],
        output_names=["logits", "pred_boxes", "order_logits", "out_masks"],
        opset_version=opset,
        do_constant_folding=True,
        dynamo=True,
    )
    exported = onnx.load(str(onnx_path))
    onnx.checker.check_model(exported)
    actual_opsets = [item.version for item in exported.opset_import if item.domain in ("", "ai.onnx")]
    if not actual_opsets or min(actual_opsets) < 18:
        raise RuntimeError(f"ONNX exportou opset inválido: {actual_opsets}; esperado >=18")
    model.config.to_json_file(output_dir / "config.json")
    processor.save_pretrained(output_dir)
    preprocessor_path = output_dir / "preprocessor_config.json"
    if not preprocessor_path.exists():
        preprocessor_path.write_text(
            json.dumps(processor.to_dict(), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    checkpoint = next(
        (model_dir / name for name in ("model.safetensors", "pytorch_model.bin")
         if (model_dir / name).is_file()),
        None,
    )
    checkpoint_sha256 = None
    if checkpoint is not None:
        digest = hashlib.sha256()
        with checkpoint.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        checkpoint_sha256 = digest.hexdigest()
    source = {
        "repo_id": source_repo,
        "revision": source_revision,
        "license": source_license,
        "checkpoint_file": checkpoint.name if checkpoint else None,
        "checkpoint_sha256": checkpoint_sha256,
        "onnx_opset": max(actual_opsets),
    }
    (output_dir / "MODEL_SOURCE.json").write_text(
        json.dumps(source, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    write_manifest(output_dir)
    return onnx_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True, help="checkpoint local Transformers")
    parser.add_argument("--output-dir", type=Path, required=True, help="pasta de saída do ONNX")
    parser.add_argument("--opset", type=int, default=18)
    parser.add_argument("--height", type=int, default=None)
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--source-repo", default="PaddlePaddle/PP-DocLayoutV3_safetensors")
    parser.add_argument("--source-revision", default="e4f489dc536556fc1be02b973ba06756e0d4a2ac")
    parser.add_argument("--source-license", default="Apache-2.0")
    args = parser.parse_args(argv)
    if args.opset < 18:
        parser.error("PP-DocLayoutV3 requer ONNX opset >= 18")
    try:
        path = export_model(
            args.model_dir, args.output_dir, opset=args.opset,
            height=args.height, width=args.width, source_repo=args.source_repo,
            source_revision=args.source_revision, source_license=args.source_license,
        )
    except Exception as exc:  # report model/export failures cleanly to the CLI
        parser.exit(1, f"falha ao exportar PP-DocLayoutV3: {exc}\n")
    print(f"ONNX exportado: {path}")
    print(f"manifesto: {path.parent / 'MANIFEST.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
