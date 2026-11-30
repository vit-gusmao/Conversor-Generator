from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

SERVICE_DIR = Path(__file__).resolve().parents[1]


def _alembic(url: str, *args: str) -> None:
    env = dict(os.environ, CONVERTER_DATABASE_URL=url)
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(SERVICE_DIR / "alembic.ini"), *args],
        cwd=SERVICE_DIR, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout + result.stderr


def test_automation_v2_migration_upgrade_downgrade_upgrade(tmp_path: Path):
    url = f"sqlite:///{(tmp_path / 'automation-v2.db').as_posix()}"
    _alembic(url, "upgrade", "head")
    engine = create_engine(url)
    names = {
        "source_roots": {column["name"] for column in inspect(engine).get_columns("source_roots")},
        "automation_schedules": {column["name"] for column in inspect(engine).get_columns("automation_schedules")},
        "automation_runs": {column["name"] for column in inspect(engine).get_columns("automation_runs")},
        "source_imports": {column["name"] for column in inspect(engine).get_columns("source_imports")},
    }
    assert {"access", "scope"} <= names["source_roots"]
    assert {"rule_version", "outputs_json"} <= names["automation_schedules"]
    assert "output_report_json" in names["automation_runs"]
    assert "outputs_json" in names["source_imports"]
    assert "automation_settings" in inspect(engine).get_table_names()

    _alembic(url, "downgrade", "f5a7c1d9e204")
    assert "automation_settings" not in inspect(engine).get_table_names()
    assert "outputs_json" not in {column["name"] for column in inspect(engine).get_columns("automation_schedules")}
    _alembic(url, "upgrade", "head")
    assert "automation_settings" in inspect(engine).get_table_names()
    engine.dispose()
