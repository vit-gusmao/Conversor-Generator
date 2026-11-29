"""P6-A1 — XLSX as a first-class export.

The workbook produced by the pipeline must be visible in
``available_formats`` and in ``/exports`` (registered as an
``ExportArtifactRow`` pointing at the same storage key, without duplicating
bytes), and ``POST /exports {format: "xlsx"}`` must return the existing
export instead of erroring. Also covers the Alembic backfill that registers
xlsx exports for runs persisted by the previous version.
"""

from __future__ import annotations

import io
import time
import zipfile

from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


def _wait(client, conversion_id: str, device: str, timeout: float = 60.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(
            f"/api/v1/conversions/{conversion_id}", headers={"x-device-id": device}
        )
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.15)
    raise AssertionError(f"timeout waiting for conversion: {last}")


def _convert(api_client, pdf_paths, name: str) -> str:
    device = f"dev_xlsx_{name}"
    with open(pdf_paths[name], "rb") as handle:
        created = api_client.post(
            "/api/v1/conversions",
            headers={"x-device-id": device},
            files={"file": (f"{name}.pdf", handle, "application/pdf")},
        )
    assert created.status_code == 202, created.text
    return created.json()["conversion_id"]


def test_xlsx_appears_in_available_formats_and_exports(api_client, pdf_paths):
    conversion_id = _convert(api_client, pdf_paths, "mixed_report")
    final = _wait(api_client, conversion_id, "dev_xlsx_mixed_report")
    assert final["status"] == "completed"
    headers = {"x-device-id": "dev_xlsx_mixed_report"}

    summary = api_client.get(
        f"/api/v1/conversions/{conversion_id}/result-summary", headers=headers
    ).json()
    assert "xlsx" in summary["available_formats"], summary["available_formats"]

    exports = api_client.get(
        f"/api/v1/conversions/{conversion_id}/exports", headers=headers
    ).json()
    xlsx_items = [item for item in exports["items"] if item["format"] == "xlsx"]
    assert xlsx_items, "xlsx export not listed"
    xlsx = xlsx_items[0]
    assert xlsx["publication_status"] == "approved"
    assert xlsx["download_url"]

    workbook = api_client.get(
        f"/api/v1/conversions/{conversion_id}/download", headers=headers
    )
    assert workbook.status_code == 200
    assert b"PK" in workbook.content[:2]

    via_export = api_client.get(xlsx["download_url"], headers=headers)
    assert via_export.status_code == 200
    assert via_export.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert zipfile.ZipFile(io.BytesIO(via_export.content)).namelist() == zipfile.ZipFile(
        io.BytesIO(workbook.content)
    ).namelist()


def test_post_exports_xlsx_returns_existing_export(api_client, pdf_paths):
    device = "dev_xlsx_post"
    with open(pdf_paths["mixed_report"], "rb") as handle:
        created = api_client.post(
            "/api/v1/conversions",
            headers={"x-device-id": device},
            files={"file": ("mixed_report.pdf", handle, "application/pdf")},
        )
    assert created.status_code == 202, created.text
    conversion_id = created.json()["conversion_id"]
    _wait(api_client, conversion_id, device)
    headers = {"x-device-id": device}

    response = api_client.post(
        f"/api/v1/conversions/{conversion_id}/exports",
        headers=headers,
        json={"format": "xlsx"},
    )
    assert response.status_code in {200, 201}, response.text
    body = response.json()
    assert body["format"] == "xlsx"
    assert body["publication_status"] == "approved"

    # Idempotent: a second call returns the same export.
    again = api_client.post(
        f"/api/v1/conversions/{conversion_id}/exports",
        headers=headers,
        json={"format": "xlsx"},
    ).json()
    assert again["export_id"] == body["export_id"]

    exports = api_client.get(
        f"/api/v1/conversions/{conversion_id}/exports", headers=headers
    ).json()
    assert len([i for i in exports["items"] if i["format"] == "xlsx"]) == 1


def test_backfill_registers_xlsx_export_for_legacy_runs(tmp_path):
    """A run persisted by the previous version (ArtifactRow only) gains an
    ExportArtifactRow(format='xlsx') when the new migration upgrades."""
    import hashlib
    import os
    import subprocess
    import sys
    from pathlib import Path

    from models.db import ArtifactRow, Run

    service_dir = Path(__file__).resolve().parents[1]
    db = tmp_path / "legacy.db"

    def _alembic(*args: str) -> None:
        env = dict(os.environ)
        env["CONVERTER_DATABASE_URL"] = f"sqlite:///{db.as_posix()}"
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(service_dir / "alembic.ini"), *args],
            cwd=str(service_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"

    # Build a database at the previous head and seed it the way the old
    # version persisted a conversion: workbook artifact, no export row.
    _alembic("upgrade", "d5e0a7c31b92")
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    session = sessionmaker(bind=engine)()
    run_id = "run_legacy_xlsx"
    storage_key = f"runs/{run_id}/output.xlsx"
    payload = b"PK\x03\x04 legacy workbook bytes"
    sha256 = hashlib.sha256(payload).hexdigest()
    session.add(Run(id=run_id, conversion_id="conv_legacy_xlsx", status="completed"))
    session.add(
        ArtifactRow(
            run_id=run_id,
            artifact_id="art_legacy",
            kind="xlsx",
            path=storage_key,
            sha256=sha256,
            size_bytes=len(payload),
            version=1,
            retention_days=30,
        )
    )
    session.commit()
    session.close()
    engine.dispose()

    _alembic("upgrade", "head")

    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        rows = conn.execute(
            text(
                "SELECT format, storage_key, sha256, publication_status, filename"
                " FROM export_artifacts WHERE run_id = :run"
            ),
            {"run": run_id},
        ).all()
    engine.dispose()
    xlsx_rows = [row for row in rows if row[0] == "xlsx"]
    assert xlsx_rows, "backfill did not register the xlsx export"
    assert xlsx_rows[0][1] == storage_key
    assert xlsx_rows[0][2] == sha256
    assert xlsx_rows[0][3] == "approved"
    assert xlsx_rows[0][4] == f"conversao-{run_id}.xlsx"
