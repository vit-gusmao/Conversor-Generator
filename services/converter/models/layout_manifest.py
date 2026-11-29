"""Layout model manifest: installed files and their hashes (plano 01/D7)."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

REQUIRED_FILES = ("model.safetensors", "config.json", "preprocessor_config.json")
_MANIFEST_ALTERNATIVE_MODEL = "model.onnx"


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
    """Check the installed layout model (D7): required files + sha256."""
    model_dir = Path(model_dir)
    if not model_dir.exists():
        return LayoutModelStatus(False, None, ["dir"], f"diretório ausente: {model_dir}")
    files: dict[str, str] = {}
    manifest_path = model_dir / "MANIFEST.json"
    if manifest_path.exists():
        try:
            files = (json.loads(manifest_path.read_text(encoding="utf-8")) or {}).get("files") or {}
        except Exception:  # noqa: BLE001 - corrupt manifest is a missing model
            files = {}

    names = list(REQUIRED_FILES)
    if (model_dir / _MANIFEST_ALTERNATIVE_MODEL).exists() and not (model_dir / "model.safetensors").exists():
        names = [_MANIFEST_ALTERNATIVE_MODEL, "config.json", "preprocessor_config.json"]

    missing: list[str] = []
    for name in names:
        if not (model_dir / name).exists():
            missing.append(name)
    if missing:
        return LayoutModelStatus(False, model_dir, missing, "arquivos ausentes")
    for name in names:
        expected = files.get(name)
        if expected:
            actual = _sha256(model_dir / name)
            if actual != expected:
                return LayoutModelStatus(
                    False, model_dir, [], f"sha256 divergente para {name}"
                )
    return LayoutModelStatus(True, model_dir, [])
