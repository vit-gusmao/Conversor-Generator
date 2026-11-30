"""Atomic, root-scoped publication of automation conversion artifacts."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from api.deps import ApiError
from models.db import PublicConversionRow, get_session_factory
from sources.models import SourceRootRow
from sources.path_policy import PathPolicyError, resolve_source_path


class OutputPublicationAborted(RuntimeError):
    """The occurrence lost its fence or was cancelled before publication."""


class _PublicationBatch:
    """Track this attempt's file replacements and roll them back on abort."""

    def __init__(self, before_publish=None) -> None:
        self.before_publish = before_publish
        self._published: list[tuple[Path, bytes | None, str, tuple[int, int, int]]] = []
        self._created_directories: list[Path] = []
        self._committed = False

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        if exc_type is not None or not self._committed:
            self.rollback()
        return False

    def write(self, path: Path, payload: bytes, *, root: Path | None = None) -> None:
        previous = path.read_bytes() if path.is_file() else None
        digest = hashlib.sha256(payload).hexdigest()
        missing: list[Path] = []
        parent = path.parent
        while not parent.exists():
            missing.append(parent)
            parent = parent.parent
        try:
            identity = _atomic_write(path, payload, root=root, before_publish=self.before_publish)
        except BaseException:
            for directory in missing:
                try:
                    directory.rmdir()
                except OSError:
                    pass
            raise
        self._created_directories.extend(missing)
        self._published.append((path, previous, digest, identity))

    def commit(self) -> None:
        self._committed = True
        self._published.clear()
        self._created_directories.clear()

    def rollback(self) -> None:
        for path, previous, published_digest, published_identity in reversed(self._published):
            try:
                if not path.is_file():
                    continue
                stat = path.stat()
                identity = (stat.st_dev, stat.st_ino, stat.st_mtime_ns)
                if identity != published_identity or hashlib.sha256(path.read_bytes()).hexdigest() != published_digest:
                    continue
                if previous is None:
                    path.unlink()
                else:
                    _atomic_write(path, previous)
            except Exception:
                # Preserve the original publication failure; the hash guard
                # avoids deleting a file another writer replaced meanwhile.
                continue
        for directory in self._created_directories:
            try:
                directory.rmdir()
            except OSError:
                continue
        self._published.clear()
        self._created_directories.clear()


def _safe_name(value: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    return (cleaned or "resultado")[:180]


def _destination(root: Path, relative: str) -> Path:
    try:
        resolved = resolve_source_path(str(root), relative)
    except PathPolicyError as exc:
        raise ApiError(400, exc.code, exc.message, details=exc.details) from exc
    if resolved.suffix.casefold() == ".pdf":
        raise ApiError(400, "OUTPUT_SOURCE_COLLISION", "A automação nunca sobrescreve PDFs.")
    return resolved


def _conflict_path(path: Path, policy: str, generated: dict[str, str]) -> tuple[Path | None, str | None]:
    if not path.exists():
        return path, None
    if policy == "skip":
        return None, "skipped_existing"
    if policy == "overwrite_generated":
        prior = generated.get(str(path))
        if prior and hashlib.sha256(path.read_bytes()).hexdigest() == prior:
            return path, None
        return None, "conflict_not_generated"
    index = 2
    while True:
        candidate = path.with_name(f"{path.stem} ({index}){path.suffix}")
        if not candidate.exists():
            return candidate, None
        index += 1


def _atomic_write(path: Path, payload: bytes, *, root: Path | None = None, before_publish=None) -> tuple[int, int, int]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        temp_stat = os.stat(temp_name)
        identity = (temp_stat.st_dev, temp_stat.st_ino, temp_stat.st_mtime_ns)
        if root is not None:
            relative = path.relative_to(root).as_posix()
            try:
                resolve_source_path(str(root), relative)
            except PathPolicyError as exc:
                raise ApiError(400, exc.code, exc.message, details=exc.details) from exc
        if before_publish is not None:
            # The callback may return a context manager that holds the run
            # row lock through replace, preventing recovery from changing the
            # fence in the check/publish gap. Plain callbacks remain supported
            # for isolated writers/tests.
            guard = before_publish()
            if hasattr(guard, "__enter__") and hasattr(guard, "__exit__"):
                with guard:
                    os.replace(temp_name, path)
            else:
                os.replace(temp_name, path)
        else:
            os.replace(temp_name, path)
        return identity
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def export_run_outputs(*, owner_id: str, import_id: str, outputs: dict[str, Any], automation_name: str = "automacao", previous_report: dict[str, Any] | None = None, before_publish=None, commit_report=None) -> dict[str, Any]:
    """Create requested formats and atomically copy them inside a write root."""
    from api.service import ConversionService
    from sources.importer import ImportService
    from storage import get_storage

    write = outputs.get("write_to_folder") or {}
    consolidated = outputs.get("consolidated") or {}
    if not write.get("enabled") and not consolidated.get("enabled") and not outputs.get("formats"):
        result = {"status": "skipped", "files": []}
        if commit_report is not None and commit_report(result) is False:
            raise OutputPublicationAborted("run lost its fence before output report commit")
        return result
    if not write.get("enabled"):
        from bundles.models import BundleRequest
        from bundles.service import BundleService
        from repositories.conversion_repository import ConversionRepository
        from sources.importer import ImportService

        rows = ImportService().items(import_id, owner_id)
        session = get_session_factory()()
        try:
            successful = []
            for item in rows:
                if item.get("status") not in {"completed", "skipped"} or not item.get("conversion_id"):
                    continue
                conversion = session.get(PublicConversionRow, item["conversion_id"])
                if conversion and conversion.owner_id == owner_id and conversion.active_run_id:
                    successful.append((item, conversion.active_run_id))
        finally:
            session.close()
        conversion_repo = ConversionRepository()
        files = []
        for item, run_id in successful:
            for fmt in outputs.get("formats") or []:
                artifact = ConversionService().create_export_for_run(run_id, fmt)
                files.append({"source": item["relative_path"], "format": fmt,
                              "export_id": artifact.get("export_id"), "filename": artifact.get("filename"),
                              "sha256": artifact.get("sha256")})
        result: dict[str, Any] = {"status": "completed", "files": files, "conflicts": []}
        if consolidated.get("enabled") and successful:
            bundle_service = BundleService()
            bundle = bundle_service.create(BundleRequest(
                owner_id=owner_id, kind="consolidated",
                conversion_ids=[item["conversion_id"] for item, _ in successful], formats=[],
                consolidated_format="csv" if consolidated.get("format") == "csv" else "xlsx",
                options={}, idempotency_key=f"automation:{import_id}:consolidated",
            ), enqueue=False)
            finished = bundle_service.execute(bundle["bundle_id"])
            result["bundle"] = {"bundle_id": finished["bundle_id"], "filename": finished.get("filename"), "status": finished.get("status")}
            if finished.get("status") != "ready":
                result["status"] = "partial"
        if commit_report is not None and commit_report(result) is False:
            raise OutputPublicationAborted("run lost its fence before output report commit")
        return result
    root_id = write.get("root_id")
    session = get_session_factory()()
    try:
        root = session.get(SourceRootRow, root_id)
        if root is None or root.owner_id != owner_id or root.revoked_at is not None or root.access != "write" or root.scope != "directory":
            raise ApiError(400, "OUTPUT_ROOT_NOT_WRITABLE", "A pasta de saída não está autorizada para escrita.")
        root_path = Path(root.canonical_path)
    finally:
        session.close()

    formats = list(outputs.get("formats") or [])
    old_files = (previous_report or {}).get("files", [])
    generated = {item.get("path"): item.get("sha256") for item in old_files if item.get("path") and item.get("sha256")}
    created: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    imports = ImportService()
    items = imports.items(import_id, owner_id)
    service = ConversionService()
    from repositories.conversion_repository import ConversionRepository
    conversion_repo = ConversionRepository()
    storage = get_storage()
    successful: list[tuple[dict[str, Any], str]] = []
    for item in items:
        if item.get("status") != "completed" or not item.get("conversion_id"):
            continue
        session = get_session_factory()()
        try:
            conversion = session.get(PublicConversionRow, item["conversion_id"])
            run_id = conversion.active_run_id if conversion and conversion.owner_id == owner_id else None
        finally:
            session.close()
        if run_id:
            successful.append((item, run_id))
    publisher = _PublicationBatch(before_publish)
    publisher.__enter__()
    try:
        for item, run_id in successful:
            relative_source = Path(item["relative_path"])
            source_parent = relative_source.parent if write.get("mirror_subfolders", True) else Path()
            output_parent = Path(str(write.get("relative_path") or "")) / source_parent
            for fmt in formats:
                try:
                    meta = service.create_export_for_run(run_id, fmt)
                    stored_meta = conversion_repo.export_by_id(run_id, meta["export_id"])
                    if not stored_meta or stored_meta.get("publication_status") != "approved":
                        raise ApiError(409, "ARTIFACT_QUARANTINED", "A exportação foi reprovada para publicação.")
                    payload = storage.get_bytes(stored_meta["storage_key"])
                    extension = Path(meta["filename"]).suffix
                    relative_out = (output_parent / f"{_safe_name(relative_source.stem)}{extension}").as_posix()
                    path = _destination(root_path, relative_out)
                    chosen, conflict = _conflict_path(path, write.get("conflict", "suffix"), generated)
                    if chosen is None:
                        failures.append({"source": item["relative_path"], "format": fmt, "reason": conflict or "conflict"})
                        continue
                    publisher.write(chosen, payload, root=root_path)
                    digest = hashlib.sha256(payload).hexdigest()
                    created.append({"source": item["relative_path"], "format": fmt, "path": str(chosen), "sha256": digest, "size_bytes": len(payload)})
                except OutputPublicationAborted:
                    raise
                except Exception as exc:  # per-artifact failures do not hide other results
                    failures.append({"source": item["relative_path"], "format": fmt, "reason": str(exc)[:500]})
        if consolidated.get("enabled") and successful:
            from bundles.consolidated_builder import write_consolidated_csv_file, write_consolidated_xlsx_file
            from repositories.conversion_repository import ConversionRepository

            repo = ConversionRepository()
            temporary = Path(tempfile.mkdtemp(prefix="automation-consolidated-"))
            fmt = consolidated.get("format", "xlsx")
            template = str(consolidated.get("filename_template") or "{automacao}_{data}")
            base_name = _safe_name(template.replace("{automacao}", automation_name).replace("{data}", datetime.now(UTC).strftime("%Y-%m-%d")))
            target = temporary / ("consolidado.csv" if fmt == "csv" else "consolidado.xlsx")

            def documents():
                for item, run_id in successful:
                    yield Path(item["relative_path"]).stem, repo.iter_fields_for_run(run_id)

            try:
                if fmt == "csv":
                    filename, size = write_consolidated_csv_file(documents, target, filename_base=base_name)
                else:
                    filename, size = write_consolidated_xlsx_file(documents, target, filename_base=base_name)
                payload = target.read_bytes()
                relative = (Path(str(write.get("relative_path") or "")) / filename).as_posix()
                path = _destination(root_path, relative)
                chosen, conflict = _conflict_path(path, write.get("conflict", "suffix"), generated)
                if chosen is None:
                    failures.append({"source": "(consolidated)", "format": fmt, "reason": conflict or "conflict"})
                else:
                    publisher.write(chosen, payload, root=root_path)
                    created.append({"source": "(consolidated)", "format": fmt, "path": str(chosen),
                                    "sha256": hashlib.sha256(payload).hexdigest(), "size_bytes": size})
            finally:
                try:
                    target.unlink(missing_ok=True)
                    temporary.rmdir()
                except OSError:
                    pass
        result = {"status": "partial" if failures else "completed", "files": created, "conflicts": failures}
        if commit_report is not None and commit_report(result) is False:
            raise OutputPublicationAborted("run lost its fence before output report commit")
        publisher.commit()
        return result
    except BaseException:
        publisher.rollback()
        raise


__all__ = ["OutputPublicationAborted", "export_run_outputs", "_atomic_write", "_conflict_path", "_destination"]
