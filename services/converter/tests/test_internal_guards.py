"""P6-D1 — internal run endpoints enforce terminal state and quarantine.

The Nest gateway proxies these endpoints; the enforcement lives here because
the engine owns the publication policy. Terminal and quarantine guards apply
to result, result-summary, exports listing, text and the workbook download,
and the workbook Content-Disposition carries the document name (BE-09).
"""

from __future__ import annotations

import io
import time
import zipfile

from sqlalchemy import text as sql_text

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}
INTERNAL = {"x-internal-token": "test-internal-token"}


def _upload_and_wait(api_client, pdf_paths, name: str, device: str) -> str:
    with open(pdf_paths[name], "rb") as handle:
        created = api_client.post(
            "/api/v1/conversions",
            headers={"x-device-id": device},
            files={"file": (f"{name}.pdf", handle, "application/pdf")},
        )
    assert created.status_code == 202, created.text
    conversion_id = created.json()["conversion_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        detail = api_client.get(
            f"/api/v1/conversions/{conversion_id}", headers={"x-device-id": device}
        ).json()
        if detail["status"] in TERMINAL:
            return conversion_id
        time.sleep(0.15)
    raise AssertionError("conversion did not finish")


def _set_run_status(api_client, run_id: str, status: str) -> None:
    from models.db import get_session_factory  # noqa: PLC0415
    from models.db import Run  # noqa: PLC0415

    session = get_session_factory()()
    try:
        session.execute(
            sql_text("UPDATE runs SET status = :status WHERE id = :id"),
            {"status": status, "id": run_id},
        )
        session.commit()
    finally:
        session.close()


def _set_quarantined(api_client, run_id: str) -> None:
    from models.db import get_session_factory  # noqa: PLC0415

    session = get_session_factory()()
    try:
        session.execute(
            sql_text(
                "UPDATE runs SET stats_json = json_set(stats_json, '$.publication_status',"
                " 'quarantined') WHERE id = :id"
            ),
            {"id": run_id},
        )
        session.commit()
    finally:
        session.close()


def _run_id_of(api_client, conversion_id: str) -> str:
    from sqlalchemy import create_engine  # noqa: PLC0415

    from config import settings  # noqa: PLC0415

    engine = create_engine(settings.converter_database_url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                sql_text(
                    "SELECT active_run_id FROM public_conversions WHERE id = :id"
                ),
                {"id": conversion_id},
            ).scalar_one()
    finally:
        engine.dispose()


def test_non_terminal_run_is_not_ready(api_client, pdf_paths):
    conversion_id = _upload_and_wait(api_client, pdf_paths, "simple_field", "dev_guard1")
    run_id = _run_id_of(api_client, conversion_id)
    _set_run_status(api_client, run_id, "extracting")

    for path in ("result", "result-summary", "text", "exports"):
        response = api_client.get(
            f"/internal/v1/runs/{run_id}/{path}", headers=INTERNAL
        )
        assert response.status_code == 409, (path, response.status_code, response.text)
        assert response.json()["error"]["code"] == "NOT_READY"

    download = api_client.get(f"/internal/v1/runs/{run_id}/download", headers=INTERNAL)
    assert download.status_code == 409
    assert download.json()["error"]["code"] == "NOT_READY"


def test_quarantined_run_blocks_the_workbook_download(api_client, pdf_paths):
    conversion_id = _upload_and_wait(api_client, pdf_paths, "simple_field", "dev_guard2")
    run_id = _run_id_of(api_client, conversion_id)
    _set_quarantined(api_client, run_id)

    download = api_client.get(f"/internal/v1/runs/{run_id}/download", headers=INTERNAL)
    assert download.status_code == 409
    assert download.json()["error"]["code"] == "ARTIFACT_QUARANTINED"

    # The audit trail keeps working for diagnosis.
    audit = api_client.get(f"/internal/v1/runs/{run_id}/audit", headers=INTERNAL)
    assert audit.status_code == 200


def test_terminal_download_uses_the_document_name(api_client, pdf_paths):
    conversion_id = _upload_and_wait(api_client, pdf_paths, "mixed_report", "dev_guard3")
    run_id = _run_id_of(api_client, conversion_id)

    download = api_client.get(f"/internal/v1/runs/{run_id}/download", headers=INTERNAL)
    assert download.status_code == 200
    disposition = download.headers["content-disposition"]
    assert "mixed_report" in disposition, disposition
    assert zipfile.ZipFile(io.BytesIO(download.content)).namelist()
