"""Layout model manifest: installed files and their hashes (plano 01/D7)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

MODEL_FILES = ("model.onnx", "model.safetensors", "pytorch_model.bin")
REQUIRED_METADATA_FILES = ("config.json", "preprocessor_config.json")
MANIFEST_NAME = "MANIFEST.json"


class LayoutModelMissing(RuntimeError):
    """The layout model is absent or its manifest does not verify."""


@dataclass(frozen=True)
class LayoutModelStatus:
    ok: bool
    dir: Path | None
    missing: list[str]
    reason: str = ""


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify(model_dir: Path) -> LayoutModelStatus:
    """Check required model artifacts and every manifest hash (D7)."""
    model_dir = Path(model_dir)
    if not model_dir.exists():
        return LayoutModelStatus(False, None, ["dir"], f"diretório ausente: {model_dir}")
    manifest_path = model_dir / MANIFEST_NAME
    if not manifest_path.is_file():
        return LayoutModelStatus(False, model_dir, [MANIFEST_NAME], "manifest ausente")
    try:
        files = (json.loads(manifest_path.read_text(encoding="utf-8")) or {}).get("files")
    except (OSError, ValueError, AttributeError):
        files = None
    if not isinstance(files, dict) or not files:
        return LayoutModelStatus(False, model_dir, [MANIFEST_NAME], "manifest inválido ou sem hashes")

    model_names = [name for name in MODEL_FILES if (model_dir / name).is_file()]
    names = [*REQUIRED_METADATA_FILES, *model_names]
    missing = [name for name in names if not (model_dir / name).is_file()]
    if not model_names:
        missing.append("model.onnx|model.safetensors|pytorch_model.bin")
    present_files = {
        path.name for path in model_dir.iterdir() if path.is_file() and path.name != MANIFEST_NAME
    }
    missing_hashes = sorted(present_files - set(files))
    missing.extend(f"MANIFEST.json:files.{name}" for name in missing_hashes)
    if missing:
        return LayoutModelStatus(False, model_dir, missing, "arquivos ou hashes ausentes")
    for name, expected in files.items():
        if not isinstance(name, str) or Path(name).name != name or not isinstance(expected, str):
            return LayoutModelStatus(False, model_dir, [MANIFEST_NAME], "entrada inválida no manifest")
        path = model_dir / name
        if not path.is_file():
            return LayoutModelStatus(False, model_dir, [name], "manifest aponta para arquivo ausente")
        if _sha256(path) != expected.lower():
            return LayoutModelStatus(False, model_dir, [], f"sha256 divergente para {name}")
    return LayoutModelStatus(True, model_dir, [])


def manifest_data(model_dir: Path) -> dict[str, dict[str, str]]:
    """Return deterministic hashes for every regular artifact beside the manifest."""
    model_dir = Path(model_dir)
    return {
        "files": {
            path.name: _sha256(path)
            for path in sorted(model_dir.iterdir(), key=lambda item: item.name.casefold())
            if path.is_file() and path.name != MANIFEST_NAME
        }
    }


def write_manifest(model_dir: Path) -> Path:
    """Write the complete SHA-256 manifest after model artifacts are finalized."""
    model_dir = Path(model_dir)
    manifest_path = model_dir / MANIFEST_NAME
    manifest_path.write_text(
        json.dumps(manifest_data(model_dir), indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest_path
