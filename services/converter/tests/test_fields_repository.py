"""P2-T2 — extracted_fields v2 persistence and fields_for_run."""
from __future__ import annotations

import time

from sqlalchemy import text as sql_text

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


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


def _run_id_of(api_client, conversion_id: str) -> str:
    from sqlalchemy import create_engine, select

    from config import settings
    from models.db import PublicConversionRow

    engine = create_engine(settings.converter_database_url)
    try:
        with engine.connect() as conn:
            return conn.execute(
                select(PublicConversionRow.active_run_id).where(
                    PublicConversionRow.id == conversion_id
                )
            ).scalar_one()
    finally:
        engine.dispose()


def test_fields_for_run_round_trips_extended_columns(api_client, pdf_paths):
    from repositories.conversion_repository import ConversionRepository

    conversion_id = _upload_and_wait(api_client, pdf_paths, "simple_field", "dev_fields_rt")
    run_id = _run_id_of(api_client, conversion_id)

    fields = ConversionRepository().fields_for_run(run_id)
    assert fields, "no fields persisted"
    for field in fields:
        # D5: separate bboxes, normalized key and grouping metadata survive.
        assert len(field["label_bbox"]) == 4
        assert len(field["value_bbox"]) == 4
        assert field["normalized_key"]
        assert isinstance(field["multiline"], bool)
        assert isinstance(field["record_order"], int)
    labels = {field["label"] for field in fields}
    assert "Nome" in labels, labels
    # Accent/case-insensitive key: "Nome" → "nome".
    assert all(field["normalized_key"] == field["normalized_key"].casefold() for field in fields)


def test_migration_upgrade_and_downgrade(tmp_path):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from sqlalchemy import create_engine, text as sql_text

    service_dir = Path(__file__).resolve().parents[1]
    db = tmp_path / "fields_v2.db"

    def _alembic(*args: str) -> None:
        env = dict(os.environ)
        env["CONVERTER_DATABASE_URL"] = f"sqlite:///{db.as_posix()}"
        result = subprocess.run(
            [sys.executable, "-m", "alembic", "-c", str(service_dir / "alembic.ini"), *args],
            cwd=str(service_dir),
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        assert result.returncode == 0, f"alembic {' '.join(args)} failed:\n{result.stdout}\n{result.stderr}"

    _alembic("upgrade", "c7e1a3f95d02")
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(sql_text("PRAGMA table_info(extracted_fields)"))}
    assert "normalized_key" not in columns
    engine.dispose()

    _alembic("upgrade", "head")
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(sql_text("PRAGMA table_info(extracted_fields)"))}
    assert {
        "label_bbox_json",
        "value_bbox_json",
        "normalized_key",
        "normalized_value",
        "number_format",
        "reason_codes_json",
        "multiline",
        "line_index",
        "record_order",
    } <= columns
    engine.dispose()

    _alembic("downgrade", "c7e1a3f95d02")
    engine = create_engine(f"sqlite:///{db.as_posix()}")
    with engine.begin() as conn:
        columns = {row[1] for row in conn.execute(sql_text("PRAGMA table_info(extracted_fields)"))}
    engine.dispose()
    assert "normalized_key" not in columns
