"""Streaming ZIP builder (plano 03/D3).

`zipfile.ZipFile` writes to a temp file with allowZip64; each artifact is
verified against its recorded sha256 before inclusion; `LEIAME.txt` (pt-BR)
and `manifest.json` travel along. ZIP_DEFLATED for text artifacts,
ZIP_STORED for xlsx/pdf (already compressed).
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from bundles.naming import sanitize_component, unique_path
from bundles.models import SkippedItem


@dataclass
class ZipSource:
    """One file to include: `folder/<name>` inside the archive."""

    folder: str
    filename: str
    open_stream: Callable[[], Iterator[bytes]]
    sha256: str | None = None
    size_bytes: int | None = None
    format: str = ""
    compression: int = zipfile.ZIP_STORED


class ZipBuildError(RuntimeError):
    pass


def build_zip(sources: list[ZipSource], target: Path, *, cancel_check=None) -> dict:
    """Write the archive to `target`; returns the manifest data."""
    included: list[dict] = []
    skipped: list[dict] = []
    taken: set[str] = set()
    total = 0

    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as archive:
        for source_index, source in enumerate(sources):
            if cancel_check is not None and cancel_check():
                raise ZipBuildError("cancelled")
            folder = "/".join(
                sanitize_component(part) for part in source.folder.split("/") if part.strip()
            )
            arcname = unique_path(folder, source.filename, taken)
            digest = hashlib.sha256()
            size = 0
            item_tmp = target.with_name(f"{target.name}.{source_index}.part")
            try:
                with item_tmp.open("wb") as handle:
                    for chunk in source.open_stream():
                        if cancel_check is not None and cancel_check():
                            raise ZipBuildError("cancelled")
                        digest.update(chunk)
                        size += len(chunk)
                        handle.write(chunk)
            except ZipBuildError:
                item_tmp.unlink(missing_ok=True)
                raise
            except Exception as exc:  # noqa: BLE001 - item failures skip, not abort
                item_tmp.unlink(missing_ok=True)
                skipped.append(
                    SkippedItem(
                        conversion_id=source.folder,
                        reason="read_failed",
                        detail=str(exc)[:200],
                    ).__dict__
                )
                continue
            if source.sha256 and digest.hexdigest() != source.sha256:
                item_tmp.unlink(missing_ok=True)
                skipped.append(
                    SkippedItem(
                        conversion_id=source.folder,
                        reason="hash_mismatch",
                        detail=f"{source.filename}: sha256 não confere",
                    ).__dict__
                )
                continue
            try:
                if cancel_check is not None and cancel_check():
                    raise ZipBuildError("cancelled")
                archive.write(item_tmp, arcname, compress_type=source.compression)
            finally:
                item_tmp.unlink(missing_ok=True)
            included.append(
                {
                    "path": arcname,
                    "sha256": digest.hexdigest(),
                    "size_bytes": size,
                    "format": source.format,
                }
            )
            total += size

        read_me = (
            "Conversor Generator — pacote de downloads\\n"
            "=" * 40 + "\\n"
            "Este ZIP contém os arquivos gerados das conversões selecionadas.\\n"
            "Cada documento fica em uma subpasta com o nome do documento.\\n"
            f"Total de arquivos: {len(included)} ({total} bytes).\\n"
            "Cada arquivo listado abaixo tem o hash SHA-256 no manifest.json.\\n"
        )
        archive.writestr("LEIAME.txt", read_me)

        manifest = {
            "generator": "conversor-generator",
            "included": included,
            "skipped": skipped,
            "total_files": len(included),
            "total_bytes": total,
        }
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    archive_hash = hashlib.sha256()
    with target.open("rb") as handle:
        while chunk := handle.read(1024 * 1024):
            archive_hash.update(chunk)
    return {
        "included": included,
        "skipped": skipped,
        "total_bytes": total,
        "sha256": archive_hash.hexdigest(),
        "size_bytes": target.stat().st_size,
    }
