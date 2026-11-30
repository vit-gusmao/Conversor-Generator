from __future__ import annotations

import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

from openpyxl import load_workbook


def test_three_nested_pdfs_export_fields_and_consolidated_without_rewrite(api_client, tmp_path: Path, pdf_paths):
    from automation.executor import AutomationExecutor
    from automation.scheduler import AutomationScheduler
    from models.db import AutomationRunRow, get_session_factory
    from tests.test_source_service_routes import INTERNAL_HEADERS, _owner, _owner_id

    owner_headers = _owner(api_client)
    owner_id = _owner_id(api_client, owner_headers)
    read_root = tmp_path / "Notas"
    (read_root / "2025").mkdir(parents=True)
    (read_root / "2026").mkdir()
    shutil.copyfile(pdf_paths["simple_field"], read_root / "2025" / "a.pdf")
    shutil.copyfile(pdf_paths["multi_fields"], read_root / "2025" / "B.PDF")
    shutil.copyfile(pdf_paths["inline_fields"], read_root / "2026" / "c.pdf")
    (read_root / "leia.txt").write_text("fora do escopo PDF", encoding="utf-8")
    write_root = tmp_path / "saida"
    write_root.mkdir()

    grants = []
    for path, access in ((read_root, "read"), (write_root, "write")):
        response = api_client.post("/internal/v1/source-roots", json={
            "canonical_path": str(path), "owner_id": owner_id, "access": access,
            "scope": "directory", "label": path.name,
        }, headers=INTERNAL_HEADERS)
        assert response.status_code == 201, response.text
        grants.append(response.json()["id"])
    source = api_client.post("/api/v1/sources", json={
        "root_id": grants[0], "relative_path": "", "kind": "directory", "name": "Notas",
        "recursive": True, "include_patterns": ["*.pdf"],
    }, headers=owner_headers)
    assert source.status_code == 201, source.text
    validation = api_client.post(f"/api/v1/sources/{source.json()['id']}/validate", headers=owner_headers).json()
    assert validation["total_files"] == 3

    schedule_response = api_client.post("/api/v1/schedules", json={
        "name": "Notas", "source_id": source.json()["id"],
        "rule": {"kind": "daily", "local_time": "08:00"}, "timezone": "UTC",
        "outputs": {
            "formats": ["fields_xlsx"],
            "consolidated": {"enabled": True, "format": "xlsx", "filename_template": "{automacao}_{data}"},
            "write_to_folder": {"enabled": True, "root_id": grants[1], "relative_path": "convertidos",
                                "mirror_subfolders": True, "conflict": "suffix"},
            "collection_id": None,
        },
    }, headers=owner_headers)
    assert schedule_response.status_code == 201, schedule_response.text
    session = get_session_factory()()
    try:
        run = AutomationScheduler().create_manual_occurrence(
            session, schedule_id=schedule_response.json()["id"], owner_id=owner_id,
            request_key=uuid.uuid4().hex,
        )
        session.commit()
        run_id = run.id
        lease = AutomationScheduler(worker_id="folder-e2e").claim_run(
            session, run_id=run_id, owner_id=owner_id,
        )
        session.commit()
    finally:
        session.close()
    assert lease is not None
    result = AutomationExecutor().advance(run_id, owner_id, fence=lease.fence)
    assert result.state == "succeeded", result

    generated = [
        write_root / "convertidos" / "2025" / "a.xlsx",
        write_root / "convertidos" / "2025" / "B.xlsx",
        write_root / "convertidos" / "2026" / "c.xlsx",
    ]
    for path in generated:
        assert path.is_file()
        workbook = load_workbook(path, read_only=True)
        assert workbook.sheetnames
        workbook.close()
    consolidated = list((write_root / "convertidos").glob("Notas_*.xlsx"))
    assert len(consolidated) == 1
    workbook = load_workbook(consolidated[0], read_only=True)
    try:
        assert len(list(workbook["Dados"].iter_rows(values_only=True))) >= 4
    finally:
        workbook.close()

    before = {path: path.stat().st_mtime_ns for path in generated + consolidated}
    session = get_session_factory()()
    try:
        second_run = AutomationScheduler().create_manual_occurrence(
            session, schedule_id=schedule_response.json()["id"], owner_id=owner_id,
            request_key=uuid.uuid4().hex,
        )
        session.commit()
        lease2 = AutomationScheduler(worker_id="folder-e2e").claim_run(
            session, run_id=second_run.id, owner_id=owner_id,
        )
        session.commit()
    finally:
        session.close()
    assert lease2 is not None
    second_result = AutomationExecutor().advance(second_run.id, owner_id, fence=lease2.fence)
    assert second_result.state == "no_changes", second_result
    assert before == {path: path.stat().st_mtime_ns for path in generated + consolidated}
