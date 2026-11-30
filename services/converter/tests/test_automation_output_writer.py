from pathlib import Path

import pytest

from automation.output_writer import (
    OutputPublicationAborted,
    _PublicationBatch,
    _atomic_write,
    _conflict_path,
    _destination,
)
from sources.path_policy import PathPolicyError


def test_automation_outputs_accept_canonical_consolidated_csv():
    from automation.service import ScheduleService

    outputs = ScheduleService._validate_outputs({
        "formats": ["fields_xlsx"],
        "consolidated": {"enabled": True, "format": "csv"},
    })
    assert outputs["consolidated"]["format"] == "csv"


def test_export_writer_passes_csv_to_bundle_service(monkeypatch):
    from types import SimpleNamespace

    import automation.output_writer as writer
    from bundles.service import BundleService
    from sources.importer import ImportService

    class Session:
        def get(self, _model, _conversion_id):
            return SimpleNamespace(owner_id="owner", active_run_id="run-1")

        def close(self):
            pass

    monkeypatch.setattr(writer, "get_session_factory", lambda: lambda: Session())
    monkeypatch.setattr(
        ImportService,
        "items",
        lambda _self, _import_id, _owner_id: [
            {"status": "completed", "conversion_id": "conv-1", "relative_path": "a.pdf"}
        ],
    )
    captured = {}

    def create(_self, request, *, enqueue):
        captured["format"] = request.consolidated_format
        captured["enqueue"] = enqueue
        return {"bundle_id": "bundle-1"}

    monkeypatch.setattr(BundleService, "create", create)
    monkeypatch.setattr(BundleService, "execute", lambda _self, _bundle_id: {"bundle_id": "bundle-1", "status": "ready", "filename": "a.csv"})

    result = writer.export_run_outputs(
        owner_id="owner",
        import_id="import-1",
        outputs={
            "formats": [],
            "consolidated": {"enabled": True, "format": "csv"},
            "write_to_folder": {"enabled": False},
        },
    )

    assert result["bundle"]["status"] == "ready"
    assert captured == {"format": "csv", "enqueue": False}


def test_suffix_conflict_and_owned_overwrite(tmp_path: Path):
    target = tmp_path / "a.xlsx"
    target.write_bytes(b"old")
    suffixed, reason = _conflict_path(target, "suffix", {})
    assert suffixed == tmp_path / "a (2).xlsx" and reason is None
    skipped, reason = _conflict_path(target, "skip", {})
    assert skipped is None and reason == "skipped_existing"
    owned, reason = _conflict_path(target, "overwrite_generated", {str(target): __import__("hashlib").sha256(b"old").hexdigest()})
    assert owned == target and reason is None
    foreign, reason = _conflict_path(target, "overwrite_generated", {str(target): "0" * 64})
    assert foreign is None and reason == "conflict_not_generated"


def test_atomic_write_and_output_containment(tmp_path: Path):
    output = tmp_path / "nested" / "file.xlsx"
    _atomic_write(output, b"complete")
    assert output.read_bytes() == b"complete"
    try:
        _destination(tmp_path, "../outside.xlsx")
    except PathPolicyError:
        raise
    except Exception as exc:
        assert getattr(exc, "detail", {}).get("error", {}).get("code") == "TRAVERSAL_DENIED"
    else:
        raise AssertionError("traversal should be refused")


def test_lease_loss_during_export_rolls_back_attempt_files(tmp_path: Path):
    first = tmp_path / "first.xlsx"
    second = tmp_path / "second.xlsx"
    first.write_bytes(b"previous approved output")
    fence_is_current = True

    def check_fence():
        if not fence_is_current:
            raise OutputPublicationAborted("run lease was reclaimed")

    calls = 0

    def lose_lease_between_outputs():
        nonlocal calls, fence_is_current
        calls += 1
        if calls == 2:
            fence_is_current = False
        check_fence()

    with pytest.raises(OutputPublicationAborted, match="reclaimed"):
        with _PublicationBatch(lose_lease_between_outputs) as batch:
            batch.write(first, b"owned by stale attempt")
            batch.write(second, b"must never publish")

    assert first.read_bytes() == b"previous approved output"
    assert not second.exists()
