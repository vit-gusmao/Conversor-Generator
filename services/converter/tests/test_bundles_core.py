from __future__ import annotations

import os
import io
import subprocess
import sys
import tracemalloc
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

from bundles.service import BundleError, BundleService
from bundles.models import BundleItem, BundleRequest
from bundles.service import _read_chunks
from bundles.zip_builder import ZipBuildError, ZipSource, build_zip
from bundles.idempotency import canonical_bundle_request_hash
from api.batch_service import BatchService
from models.db import (
    BundleExportRow,
    ExportArtifactRow,
    EngineJobRow,
    PublicBatchItemRow,
    PublicBatchRow,
    PublicConversionRow,
    PublicDocumentRow,
    Run,
    get_session_factory,
)
from repositories.conversion_repository import ConversionRepository

SERVICE_DIR = Path(__file__).resolve().parents[1]


def test_run_export_artifacts_includes_storage_key_for_zip_builder():
    run_id = "run_bundle_export_storage_key"
    session = get_session_factory()()
    try:
        session.add(Run(id=run_id, conversion_id="conv_bundle_export_storage_key"))
        session.flush()
        session.add(
            ExportArtifactRow(
                run_id=run_id,
                export_id="exp_bundle_export_storage_key",
                format="fields_csv",
                filename="documento_campos.csv",
                mime_type="text/csv; charset=utf-8",
                storage_key="runs/run_bundle_export_storage_key/fields.csv",
                sha256="a" * 64,
                size_bytes=32,
                publication_status="approved",
            )
        )
        session.commit()
    finally:
        session.close()

    [artifact] = ConversionRepository().run_export_artifacts(run_id, ["fields_csv"])

    assert artifact["storage_key"] == "runs/run_bundle_export_storage_key/fields.csv"


def test_bundle_request_fingerprint_normalizes_ids_formats_and_option_key_order():
    common = {
        "owner_id": " owner ",
        "kind": " ZIP ",
        "batch_id": None,
        "consolidated_format": " XLSX ",
    }
    first = canonical_bundle_request_hash(
        **common,
        conversion_ids=[" conv-a ", "conv-b", "conv-a"],
        formats=[" TXT ", "fields_xlsx"],
        options={"flat": True, "metadata": {"b": 2, "a": 1}},
    )
    replay = canonical_bundle_request_hash(
        **common,
        conversion_ids=["conv-a", " conv-b "],
        formats=["txt", "FIELDS_XLSX"],
        options={"metadata": {"a": 1, "b": 2}, "flat": True},
    )

    assert first == replay


def test_bundle_request_fingerprint_keeps_order_and_body_changes_distinct():
    common = {
        "owner_id": "owner",
        "kind": "zip",
        "batch_id": None,
        "formats": ["txt", "fields_xlsx"],
        "consolidated_format": "xlsx",
        "options": {},
    }
    original = canonical_bundle_request_hash(**common, conversion_ids=["a", "b"])

    assert original != canonical_bundle_request_hash(**common, conversion_ids=["b", "a"])
    assert original != canonical_bundle_request_hash(
        **{**common, "options": {"flat": True}}, conversion_ids=["a", "b"]
    )
    assert original != canonical_bundle_request_hash(
        **{**common, "formats": ["fields_xlsx", "txt"]}, conversion_ids=["a", "b"]
    )
    assert original != canonical_bundle_request_hash(
        **{**common, "formats": ["txt", "fields_xlsx", "txt"]}, conversion_ids=["a", "b"]
    )


def test_authorized_bundle_fingerprint_includes_run_refs_and_display_names():
    common = {
        "owner_id": "owner",
        "kind": "zip",
        "batch_id": None,
        "conversion_ids": [],
        "formats": ["txt"],
        "consolidated_format": "xlsx",
        "options": {},
    }
    original = canonical_bundle_request_hash(
        **common,
        authorized_items=[{"conversion_id": "conv", "run_id": "run-1", "display_name": "a.pdf"}],
    )

    assert original != canonical_bundle_request_hash(
        **common,
        authorized_items=[{"conversion_id": "conv", "run_id": "run-2", "display_name": "a.pdf"}],
    )
    assert original != canonical_bundle_request_hash(
        **common,
        authorized_items=[{"conversion_id": "conv", "run_id": "run-1", "display_name": "renamed.pdf"}],
    )


def test_reusing_bundle_idempotency_key_with_different_body_conflicts():
    service = BundleService()
    request = BundleRequest(
        owner_id="owner_bundle_idempotency_conflict",
        kind="zip",
        conversion_ids=["conv-a"],
        formats=["txt"],
        options={"flat": False},
        idempotency_key="bundle-replay-key",
    )
    first = service.create(request, enqueue=False)

    with pytest.raises(BundleError) as raised:
        service.create(
            BundleRequest(
                owner_id="owner_bundle_idempotency_conflict",
                kind="zip",
                conversion_ids=["conv-b"],
                formats=["csv"],
                options={"flat": True},
                idempotency_key="bundle-replay-key",
            ),
            enqueue=False,
        )

    assert raised.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert raised.value.status == 409
    assert service.get("owner_bundle_idempotency_conflict", first["bundle_id"])["bundle_id"] == first[
        "bundle_id"
    ]


def test_replaying_identical_bundle_request_returns_original_bundle():
    service = BundleService()
    request = BundleRequest(
        owner_id="owner_bundle_idempotency_replay",
        kind="zip",
        conversion_ids=[" conv-a ", "conv-b", "conv-a"],
        formats=[" TXT "],
        options={"flat": True, "metadata": {"b": 2, "a": 1}},
        idempotency_key="bundle-replay-same-key",
    )

    first = service.create(request, enqueue=False)
    replay = service.create(
        BundleRequest(
            owner_id="owner_bundle_idempotency_replay",
            kind=" ZIP ",
            conversion_ids=["conv-a", " conv-b "],
            formats=["txt"],
            options={"metadata": {"a": 1, "b": 2}, "flat": True},
            idempotency_key="bundle-replay-same-key",
        ),
        enqueue=False,
    )

    assert replay["bundle_id"] == first["bundle_id"]


def test_bundle_idempotency_unique_constraint_recovers_same_body_race(monkeypatch):
    service = BundleService()
    request = BundleRequest(
        owner_id="owner_bundle_idempotency_race",
        kind="zip",
        conversion_ids=["missing-conversion"],
        formats=["txt"],
        idempotency_key="bundle-race-key",
    )
    first = service.create(request, enqueue=False)
    original_lookup = service._by_idempotency
    lookups = 0

    def miss_first_lookup(owner_id, key, fingerprint):
        nonlocal lookups
        lookups += 1
        if lookups == 1:
            return None  # Simulate both workers missing the row before either insert.
        return original_lookup(owner_id, key, fingerprint)

    monkeypatch.setattr(service, "_by_idempotency", miss_first_lookup)
    replay = service.create(request, enqueue=False)

    assert lookups == 2
    assert replay["bundle_id"] == first["bundle_id"]


def test_replaying_legacy_bundle_key_without_fingerprint_conflicts():
    service = BundleService()
    request = BundleRequest(
        owner_id="owner_bundle_legacy_idempotency",
        kind="zip",
        conversion_ids=["conv-a"],
        formats=["txt"],
        idempotency_key="legacy-bundle-key",
    )
    created = service.create(request, enqueue=False)
    session = get_session_factory()()
    try:
        row = session.query(BundleExportRow).filter_by(bundle_id=created["bundle_id"]).one()
        row.request_fingerprint = None
        session.commit()
    finally:
        session.close()

    with pytest.raises(BundleError) as raised:
        service.create(request, enqueue=False)

    assert raised.value.code == "IDEMPOTENCY_KEY_REUSED"
    assert raised.value.status == 409


def test_execute_missing_bundle_raises_structured_not_found():
    with pytest.raises(BundleError) as raised:
        BundleService().execute("missing_bundle")

    assert raised.value.code == "NOT_FOUND"
    assert raised.value.status == 404


def test_create_resolves_conversion_ids_from_owned_batch():
    session = get_session_factory()()
    try:
        session.add(
            PublicDocumentRow(
                id="doc_bundle_batch",
                filename="batch.pdf",
                mime_type="application/pdf",
                size_bytes=10,
                sha256="b" * 64,
                storage_key="documents/test/batch.pdf",
                owner_id="owner_bundle_batch",
            )
        )
        session.flush()
        session.add(
            PublicConversionRow(
                id="conv_bundle_batch",
                document_id="doc_bundle_batch",
                owner_id="owner_bundle_batch",
                status="completed",
                quality="validated",
                active_run_id="run_bundle_batch",
            )
        )
        session.add(Run(id="run_bundle_batch", conversion_id="conv_bundle_batch", status="completed"))
        session.add(
            PublicBatchRow(
                id="batch_bundle_batch",
                owner_id="owner_bundle_batch",
                client_batch_key="client_bundle_batch",
                status="sealed",
            )
        )
        session.flush()
        session.add(
            PublicBatchItemRow(
                id="item_bundle_batch",
                batch_id="batch_bundle_batch",
                client_item_id="client_item_bundle_batch",
                filename="batch.pdf",
                size_bytes=10,
                request_fingerprint="c" * 64,
                conversion_id="conv_bundle_batch",
                status="completed",
            )
        )
        session.commit()
    finally:
        session.close()

    bundle = BundleService().create(
        BundleRequest(
            owner_id="owner_bundle_batch",
            kind="consolidated",
            batch_id="batch_bundle_batch",
        ),
    )

    session = get_session_factory()()
    try:
        row = session.query(BundleExportRow).filter_by(bundle_id=bundle["bundle_id"]).one()
        assert [item["conversion_id"] for item in row.items_json] == ["conv_bundle_batch"]
        job = session.query(EngineJobRow).filter_by(unit_key=f"b:{bundle['bundle_id']}").one()
        assert job.job_type == "bundle"
        assert job.run_id == "run_bundle_batch"
    finally:
        session.close()
    assert BundleService()._estimate_bytes(
        [BundleItem("conv_bundle_batch", "run_bundle_batch")], ["original"]
    ) == 10


def test_execute_consolidated_bundle_publishes_workbook():
    owner_id = "owner_bundle_consolidated_storage"
    conversion_id = "conv_bundle_consolidated_storage"
    run_id = "run_bundle_consolidated_storage"
    session = get_session_factory()()
    try:
        session.add(
            PublicDocumentRow(
                id="doc_bundle_consolidated_storage",
                filename="consolidated.pdf",
                mime_type="application/pdf",
                size_bytes=10,
                sha256="d" * 64,
                storage_key="documents/test/consolidated.pdf",
                owner_id=owner_id,
            )
        )
        session.flush()
        session.add(
            PublicConversionRow(
                id=conversion_id,
                document_id="doc_bundle_consolidated_storage",
                owner_id=owner_id,
                status="completed",
                quality="validated",
                active_run_id=run_id,
            )
        )
        session.add(Run(id=run_id, conversion_id=conversion_id, status="completed"))
        session.commit()
    finally:
        session.close()

    created = BundleService().create(
        BundleRequest(owner_id=owner_id, kind="consolidated", conversion_ids=[conversion_id]),
        enqueue=False,
    )

    result = BundleService().execute(created["bundle_id"])

    assert result["status"] == "ready"
    assert result["filename"].endswith(".xlsx")
    assert result["size_bytes"] > 0


def test_create_preserves_failed_selection_as_skipped_reason():
    session = get_session_factory()()
    try:
        session.add(
            PublicDocumentRow(
                id="doc_bundle_failed",
                filename="failed.pdf",
                mime_type="application/pdf",
                size_bytes=10,
                sha256="f" * 64,
                storage_key="documents/test/failed.pdf",
                owner_id="owner_bundle_failed",
            )
        )
        session.flush()
        session.add(
            PublicConversionRow(
                id="conv_bundle_failed",
                document_id="doc_bundle_failed",
                owner_id="owner_bundle_failed",
                status="failed",
                error_code="CONVERSION_FAILED",
            )
        )
        session.commit()
    finally:
        session.close()

    bundle = BundleService().create(
        BundleRequest(
            owner_id="owner_bundle_failed",
            kind="zip",
            conversion_ids=["conv_bundle_failed", "missing_conversion"],
        )
    )

    session = get_session_factory()()
    try:
        row = session.query(BundleExportRow).filter_by(bundle_id=bundle["bundle_id"]).one()
        reasons = {item["conversion_id"]: item["reason"] for item in row.skipped_json}
    finally:
        session.close()
    assert reasons == {"conv_bundle_failed": "failed", "missing_conversion": "not_ready"}

def test_delete_persists_cancelled_status():
    service = BundleService()
    created = service.create(BundleRequest(owner_id="owner_bundle_delete", kind="zip"))

    service.delete("owner_bundle_delete", created["bundle_id"])

    assert service.get("owner_bundle_delete", created["bundle_id"])["status"] == "cancelled"


def test_bundle_list_total_is_not_limited_to_page_size():
    service = BundleService()
    first = service.create(BundleRequest(owner_id="owner_bundle_list_total", kind="zip"), enqueue=False)
    service.delete("owner_bundle_list_total", first["bundle_id"])
    service.create(BundleRequest(owner_id="owner_bundle_list_total", kind="zip"), enqueue=False)

    page = service.list("owner_bundle_list_total", limit=1)

    assert len(page["items"]) == 1
    assert page["total"] == 2


def test_expiry_removes_bytes_and_marks_bundle_expired(monkeypatch):
    from datetime import UTC, datetime, timedelta

    service = BundleService()
    created = service.create(BundleRequest(owner_id="owner_bundle_expiry", kind="zip"))
    session = get_session_factory()()
    try:
        row = session.query(BundleExportRow).filter_by(bundle_id=created["bundle_id"]).one()
        row.status = "ready"
        row.storage_key = "bundles/expiry/artifact.zip"
        row.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        session.commit()
    finally:
        session.close()

    class Storage:
        def __init__(self):
            self.deleted = []

        def delete(self, key):
            self.deleted.append(key)

    storage = Storage()
    monkeypatch.setattr("storage.get_storage", lambda: storage)

    assert service.expire_old() == 1
    assert storage.deleted == ["bundles/expiry/artifact.zip"]
    assert service.get("owner_bundle_expiry", created["bundle_id"])["status"] == "expired"


def test_lost_bundle_fence_cannot_start_or_finalize(monkeypatch):
    service = BundleService()
    created = service.create(BundleRequest(owner_id="owner_bundle_fence", kind="zip"))
    called = False

    def build(*_args, **_kwargs):
        nonlocal called
        called = True
        return {
            "storage_key": "bundles/stale.zip",
            "filename": "stale.zip",
            "mime_type": "application/zip",
            "sha256": "d" * 64,
            "size_bytes": 1,
            "included_count": 1,
        }

    monkeypatch.setattr(BundleService, "_execute_zip", build)
    checks = iter((True, False))
    with pytest.raises(BundleError) as raised:
        service.execute(created["bundle_id"], fence=1, fence_check=lambda: next(checks))

    assert raised.value.code == "LEASE_LOST"
    assert called is True
    assert service.get("owner_bundle_fence", created["bundle_id"])["status"] == "running"


def test_idle_auto_seal_waits_for_uploads_and_seals_after_idle():
    from datetime import UTC, datetime, timedelta

    now = datetime.now(UTC)
    session = get_session_factory()()
    try:
        session.add(
            PublicBatchRow(
                id="batch_auto_seal_idle",
                owner_id="owner_auto_seal_idle",
                client_batch_key="client_auto_seal_idle",
                status="accepting",
                auto_seal=True,
                last_item_at=now - timedelta(seconds=180),
            )
        )
        session.flush()
        session.add(
            PublicBatchItemRow(
                id="item_auto_seal_idle",
                batch_id="batch_auto_seal_idle",
                client_item_id="client_item_auto_seal_idle",
                filename="failed.pdf",
                size_bytes=0,
                request_fingerprint="e" * 64,
                status="upload_failed",
            )
        )
        session.commit()
    finally:
        session.close()

    assert BatchService().auto_seal_idle(at=now) == 1
    session = get_session_factory()()
    try:
        row = session.get(PublicBatchRow, "batch_auto_seal_idle")
        assert row is not None and row.sealed_at is not None
    finally:
        session.close()


def test_completed_batches_trigger_consolidated_bundle_once_per_scan(monkeypatch):
    from datetime import UTC, datetime

    import api.batch_service as batch_module

    session = get_session_factory()()
    try:
        for batch_id in ("batch_consolidate_done", "batch_consolidate_pending"):
            session.add(
                PublicBatchRow(
                    id=batch_id,
                    owner_id=f"owner_{batch_id}",
                    client_batch_key=f"client_{batch_id}",
                    status="completed",
                    sealed_at=datetime.now(UTC),
                    options_json={"consolidate": {"enabled": True, "format": "xlsx"}},
                )
            )
        session.commit()
    finally:
        session.close()

    monkeypatch.setattr(
        batch_module,
        "_counts",
        lambda _session, batch_id: (
            {"total_items": 1, "completed": 1}
            if batch_id == "batch_consolidate_done"
            else {"total_items": 1, "completed": 0}
        ),
    )
    triggered = []
    monkeypatch.setattr(
        batch_module,
        "_create_consolidated_bundle",
        lambda **kwargs: triggered.append(kwargs["batch_id"]) or f"bdl_{kwargs['batch_id']}",
    )

    assert BatchService().create_completed_consolidated_bundles() == 1
    assert triggered == ["batch_consolidate_done"]


def test_bundle_create_returns_accepted_and_reads_idempotency_header(api_client, monkeypatch):
    from api import bundle_routes

    captured = {}

    class FakeService:
        def create(self, request):
            captured["key"] = request.idempotency_key
            captured["options"] = request.options
            captured["consolidated_format"] = request.consolidated_format
            return {"bundle_id": "bdl_route_test", "status": "queued"}

        def enqueue(self, _bundle_id):
            return {"bundle_id": "bdl_route_test", "status": "queued"}

    monkeypatch.setattr(bundle_routes, "_service", lambda: FakeService())
    response = api_client.post(
        "/api/v1/bundles",
        json={
            "conversion_ids": ["conv_route_test"],
            "kind": "zip",
            "formats": ["fields_xlsx"],
            "consolidated_format": "csv",
            "options": {"flat": True},
        },
        headers={"x-device-id": "dev_bundle_route", "Idempotency-Key": "key-route-test"},
    )

    assert response.status_code == 202, response.text
    assert response.json()["bundle_id"] == "bdl_route_test"
    assert captured["key"] == "key-route-test"
    assert captured["options"] == {"flat": True}
    assert captured["consolidated_format"] == "csv"


def test_bundle_create_requires_a_batch_or_conversion_ids(api_client):
    response = api_client.post(
        "/api/v1/bundles",
        json={"kind": "zip", "formats": ["txt"]},
        headers={"x-device-id": "dev_bundle_empty_selection"},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_SELECTION"


def test_internal_create_uses_gateway_authorized_item_refs():
    session = get_session_factory()()
    try:
        session.add(
            Run(
                id="run_internal_bundle",
                conversion_id="conv_internal_bundle",
                status="completed",
                stats_json={"publication_status": "approved"},
            )
        )
        session.commit()
    finally:
        session.close()

    bundle = BundleService().create_authorized(
        owner_id="owner_internal_bundle",
        kind="zip",
        items=[
            {
                "conversion_id": "conv_internal_bundle",
                "run_id": "run_internal_bundle",
                "display_name": "Gateway report.pdf",
            }
        ],
        formats=["txt"],
        consolidated_format="xlsx",
        options={"folders_by_document": True},
    )

    session = get_session_factory()()
    try:
        row = session.query(BundleExportRow).filter_by(bundle_id=bundle["bundle_id"]).one()
        job = session.query(EngineJobRow).filter_by(unit_key=f"b:{bundle['bundle_id']}").one()
        assert row.owner_id == "owner_internal_bundle"
        assert row.items_json == [
            {
                "conversion_id": "conv_internal_bundle",
                "run_id": "run_internal_bundle",
                "display_name": "Gateway report.pdf",
                "document_name": "Gateway report.pdf",
            }
        ]
        assert job.job_type == "bundle"
    finally:
        session.close()


def test_authorized_bundle_idempotency_compares_gateway_body():
    session = get_session_factory()()
    try:
        session.add_all(
            [
                Run(
                    id="run_authorized_idempotency_a",
                    conversion_id="conv_authorized_idempotency_a",
                    status="completed",
                ),
                Run(
                    id="run_authorized_idempotency_b",
                    conversion_id="conv_authorized_idempotency_b",
                    status="completed",
                ),
            ]
        )
        session.commit()
    finally:
        session.close()

    service = BundleService()
    kwargs = {
        "owner_id": "owner_authorized_idempotency",
        "kind": "zip",
        "items": [
            {
                "conversion_id": "conv_authorized_idempotency_a",
                "run_id": "run_authorized_idempotency_a",
                "display_name": "report.pdf",
            }
        ],
        "formats": ["txt"],
        "consolidated_format": "xlsx",
        "options": {"flat": True},
        "idempotency_key": "authorized-bundle-key",
    }
    first = service.create_authorized(**kwargs)
    replay = service.create_authorized(**kwargs)

    assert replay["bundle_id"] == first["bundle_id"]
    with pytest.raises(BundleError) as raised:
        service.create_authorized(
            **{
                **kwargs,
                "items": [
                    {
                        "conversion_id": "conv_authorized_idempotency_b",
                        "run_id": "run_authorized_idempotency_b",
                        "display_name": "report.pdf",
                    }
                ],
            }
        )

    assert raised.value.code == "IDEMPOTENCY_KEY_REUSED"


def test_internal_bundle_route_requires_internal_token_and_returns_async_response(api_client, monkeypatch):
    from api import internal_routes
    from config import settings

    captured = {}

    class FakeService:
        def create_authorized(self, **kwargs):
            assert kwargs["owner_id"] == "gateway-owner"
            captured.update(kwargs)
            return {"bundle_id": "bdl_internal_route", "status": "queued"}

        def enqueue(self, bundle_id):
            assert bundle_id == "bdl_internal_route"
            return {"bundle_id": bundle_id, "status": "queued"}

    monkeypatch.setattr(internal_routes, "BundleService", FakeService)
    request = {
        "owner_id": "gateway-owner",
        "kind": "zip",
        "formats": ["txt"],
        "consolidated_format": "csv",
        "options": {"flat": True},
        "items": [
            {
                "conversion_id": "conv-gateway",
                "run_id": "run-gateway",
                "display_name": "gateway.pdf",
            }
        ],
    }
    denied = api_client.post("/internal/v1/bundles", json=request)
    assert denied.status_code == 401

    accepted = api_client.post(
        "/internal/v1/bundles",
        json=request,
        headers={
            "x-internal-token": settings.converter_internal_token,
            "Idempotency-Key": "internal-bundle-key",
        },
    )
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["bundle_id"] == "bdl_internal_route"
    assert captured["options"] == {"flat": True}
    assert captured["consolidated_format"] == "csv"
    assert captured["idempotency_key"] == "internal-bundle-key"


def test_consolidated_csv_streams_large_synthetic_output_with_bounded_python_memory(tmp_path):
    from bundles.consolidated_builder import write_consolidated_csv_file

    row_count = 50_000
    value = "v" * 100

    def documents():
        def fields():
            for index in range(row_count):
                yield {
                    "normalized_key": "value",
                    "label": "Value",
                    "value": f"{index:06d}-{value}",
                    "record_order": index,
                    "page_number": 1,
                }

        yield "synthetic.pdf", fields()

    output = tmp_path / "large.csv"
    tracemalloc.start()
    try:
        filename, size_bytes = write_consolidated_csv_file(
            documents, output, filename_base="large", profile="interoperable"
        )
        _current, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert filename == "large.csv"
    assert size_bytes == output.stat().st_size
    assert size_bytes > 5 * 1024 * 1024
    assert peak < 8 * 1024 * 1024
    with output.open("r", encoding="utf-8", newline="") as handle:
        import csv

        reader = csv.reader(handle)
        assert next(reader) == ["Arquivo", "Página", "Registro", "Value"]
        first = next(reader)
        assert first == ["synthetic.pdf", "1", "1", f"000000-{value}"]
        last = None
        for last in reader:
            pass
        assert last == ["synthetic.pdf", "1", str(row_count), f"049999-{value}"]


def test_consolidated_xlsx_file_writer_and_cancellation_cleanup(tmp_path):
    from openpyxl import load_workbook

    from bundles.consolidated_builder import write_consolidated_xlsx_file

    def documents():
        def fields():
            yield {"normalized_key": "name", "label": "Name", "value": "Ada", "record_order": 0, "page_number": 1}
            yield {"normalized_key": "age", "label": "Age", "value": 37, "record_order": 0, "page_number": 1}

        yield "sample.pdf", fields()

    path = tmp_path / "out.xlsx"
    filename, size_bytes = write_consolidated_xlsx_file(documents, path, filename_base="sample")
    assert filename == "sample.xlsx"
    assert size_bytes == path.stat().st_size
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        assert list(workbook["Dados"].values)[1] == ("sample.pdf", 1, 1, "Ada", 37)
        detail = list(workbook["Detalhe"].values)
        assert len(detail) == 3
        assert list(workbook["Resumo"].values)[1][:3] == ("sample.pdf", 1, 2)
    finally:
        workbook.close()

    tmp_dir = tmp_path / "attempt"
    tmp_dir.mkdir()
    partial = tmp_dir / "cancelled.csv"
    checks = 0

    def large_documents():
        def fields():
            for index in range(1000):
                yield {
                    "normalized_key": "value", "label": "Value", "value": str(index),
                    "record_order": index, "page_number": 1,
                }

        yield "many.pdf", fields()

    def cancelled():
        nonlocal checks
        checks += 1
        return checks > 1

    from bundles.consolidated_builder import write_consolidated_csv_file

    with pytest.raises(InterruptedError, match="cancelled"):
        write_consolidated_csv_file(large_documents, partial, cancel_check=cancelled)
    # The caller owns a TemporaryDirectory; its cleanup removes partial output.
    import shutil

    shutil.rmtree(tmp_dir)
    assert not partial.exists()


def test_internal_bundle_read_download_and_delete_are_owner_scoped(api_client, monkeypatch):
    from datetime import UTC, datetime, timedelta

    import api.internal_routes as internal_routes
    import jobqueue
    import storage as storage_module
    from config import settings

    bundle_id = "bdl_internal_access"
    session = get_session_factory()()
    try:
        session.add(
            BundleExportRow(
                bundle_id=bundle_id,
                owner_id="gateway-owner-access",
                kind="zip",
                formats_json=["txt"],
                options_json={},
                items_json=[],
                status="ready",
                progress=1,
                storage_key="bundles/internal-access.zip",
                filename="access.zip",
                mime_type="application/zip",
                sha256="a" * 64,
                size_bytes=3,
                included_count=1,
                skipped_json=[],
                created_at=datetime.now(UTC),
                expires_at=datetime.now(UTC) + timedelta(hours=1),
            )
        )
        session.commit()
    finally:
        session.close()

    class Storage:
        def __init__(self):
            self.deleted = []

        def open_read(self, _key):
            return io.BytesIO(b"zip")

        def delete(self, key):
            self.deleted.append(key)

    storage = Storage()
    monkeypatch.setattr(internal_routes, "get_storage", lambda: storage)
    monkeypatch.setattr(storage_module, "get_storage", lambda: storage)
    cancelled = []
    monkeypatch.setattr(jobqueue, "cancel_bundle", lambda value: cancelled.append(value))
    headers = {
        "x-internal-token": settings.converter_internal_token,
        "x-owner-id": "gateway-owner-access",
    }

    listing = api_client.get("/internal/v1/bundles?limit=10", headers=headers)
    assert listing.status_code == 200
    assert listing.json()["items"][0]["bundle_id"] == bundle_id
    wrong_owner = api_client.get(
        f"/internal/v1/bundles/{bundle_id}",
        headers={**headers, "x-owner-id": "different-owner"},
    )
    assert wrong_owner.status_code == 404
    downloaded = api_client.get(f"/internal/v1/bundles/{bundle_id}/download", headers=headers)
    assert downloaded.status_code == 200
    assert downloaded.content == b"zip"
    assert downloaded.headers["content-length"] == "3"
    assert downloaded.headers["content-type"] == "application/zip"

    deleted = api_client.delete(f"/internal/v1/bundles/{bundle_id}", headers=headers)
    assert deleted.status_code == 204
    assert cancelled == [bundle_id]
    assert storage.deleted == ["bundles/internal-access.zip"]


def test_bundle_migration_indexes_engine_job_state(tmp_path: Path):
    database = tmp_path / "bundles-migration.db"
    env = dict(os.environ)
    env["CONVERTER_DATABASE_URL"] = f"sqlite:///{database.as_posix()}"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "alembic",
            "-c",
            str(SERVICE_DIR / "alembic.ini"),
            "upgrade",
            "c9b3e5f72a84",
        ],
        cwd=SERVICE_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"migration failed:\n{result.stdout}\n{result.stderr}"

    engine = create_engine(f"sqlite:///{database.as_posix()}")
    with engine.connect() as connection:
        columns = {
            row[2] for row in connection.execute(text("PRAGMA index_info('ix_engine_jobs_type_state')"))
        }
        bundle_indexes = {
            row[1]: {"unique": row[2], "partial": row[4]}
            for row in connection.execute(text("PRAGMA index_list('bundle_exports')"))
        }
    assert columns == {"job_type", "state"}
    assert bundle_indexes["uq_bundle_active_per_owner"] == {"unique": 1, "partial": 1}
    engine.dispose()

    for command, revision in (("downgrade", "d8a2c4e61b15"), ("upgrade", "c9b3e5f72a84")):
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "alembic",
                "-c",
                str(SERVICE_DIR / "alembic.ini"),
                command,
                revision,
            ],
            cwd=SERVICE_DIR,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, f"alembic {command} failed:\n{result.stdout}\n{result.stderr}"


def test_zip_cancellation_is_not_reported_as_a_skipped_file(tmp_path: Path):
    source = ZipSource(
        folder="doc",
        filename="data.txt",
        open_stream=lambda: iter([b"first", b"second"]),
    )
    calls = 0

    def cancel_after_first_chunk():
        nonlocal calls
        calls += 1
        return calls >= 3

    with pytest.raises(ZipBuildError, match="cancelled"):
        build_zip([source], tmp_path / "cancelled.zip", cancel_check=cancel_after_first_chunk)


def test_zip_applies_requested_compression_per_entry(tmp_path: Path):
    import zipfile

    target = tmp_path / "compression.zip"
    build_zip(
        [
            ZipSource(
                folder="doc",
                filename="data.txt",
                open_stream=lambda: iter([b"text"]),
                compression=zipfile.ZIP_DEFLATED,
            ),
            ZipSource(
                folder="doc",
                filename="book.xlsx",
                open_stream=lambda: iter([b"xlsx"]),
                compression=zipfile.ZIP_STORED,
            ),
        ],
        target,
    )

    with zipfile.ZipFile(target) as archive:
        assert archive.getinfo("doc/data.txt").compress_type == zipfile.ZIP_DEFLATED
        assert archive.getinfo("doc/book.xlsx").compress_type == zipfile.ZIP_STORED


def test_zip_supports_flat_layout(tmp_path: Path):
    import zipfile

    target = tmp_path / "flat.zip"
    build_zip(
        [ZipSource(folder="", filename="report.txt", open_stream=lambda: iter([b"text"]))],
        target,
    )

    with zipfile.ZipFile(target) as archive:
        assert "report.txt" in archive.namelist()
        assert "documento/report.txt" not in archive.namelist()


def test_zip_excludes_an_artifact_whose_hash_does_not_match(tmp_path: Path):
    import zipfile

    target = tmp_path / "hash-mismatch.zip"
    result = build_zip(
        [
            ZipSource(
                folder="doc",
                filename="data.txt",
                open_stream=lambda: iter([b"corrupt"]),
                sha256="0" * 64,
            )
        ],
        target,
    )

    assert result["included"] == []
    assert result["skipped"][0]["reason"] == "hash_mismatch"
    with zipfile.ZipFile(target) as archive:
        assert "doc/data.txt" not in archive.namelist()


def test_storage_chunk_reader_closes_handle():
    class Handle:
        def __init__(self):
            self.chunks = iter((b"a", b"b", b""))
            self.closed = False

        def __enter__(self):
            return self

        def __exit__(self, *_):
            self.closed = True

        def read(self, _size):
            return next(self.chunks)

    class Storage:
        def __init__(self):
            self.handle = Handle()

        def open_read(self, _key):
            return self.handle

    storage = Storage()
    assert list(_read_chunks(storage, "artifact")) == [b"a", b"b"]
    assert storage.handle.closed is True


def test_download_chunk_generator_closes_response_stream():
    from api.bundle_routes import _stream_chunks

    class Stream:
        def __init__(self):
            self.chunks = iter((b"a", b"b", b""))
            self.closed = False

        def read(self, _size):
            return next(self.chunks)

        def close(self):
            self.closed = True

    stream = Stream()
    assert list(_stream_chunks(stream)) == [b"a", b"b"]
    assert stream.closed is True
