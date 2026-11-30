"""Migration coverage for persisted bundle request fingerprints."""

from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import subprocess
import sys

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text

SERVICE_DIR = Path(__file__).resolve().parents[1]


def _migration_module():
    path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "c1d3e5f7a9b2_bundle_request_fingerprint.py"
    )
    spec = importlib.util.spec_from_file_location("bundle_request_fingerprint_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_bundle_request_fingerprint_migration_preserves_legacy_null_and_downgrades(monkeypatch):
    migration = _migration_module()
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("""
            CREATE TABLE bundle_exports (
                id INTEGER PRIMARY KEY,
                bundle_id VARCHAR(64) NOT NULL,
                owner_id VARCHAR(64) NOT NULL,
                idempotency_key VARCHAR(64)
            )
        """)
        connection.execute(text("""
            INSERT INTO bundle_exports(id, bundle_id, owner_id, idempotency_key)
            VALUES (1, 'bdl_legacy', 'owner', 'legacy-key')
        """))
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))

        migration.upgrade()

        assert "request_fingerprint" in {
            column["name"] for column in inspect(connection).get_columns("bundle_exports")
        }
        assert connection.execute(text(
            "SELECT request_fingerprint FROM bundle_exports WHERE bundle_id='bdl_legacy'"
        )).scalar_one() is None

        migration.downgrade()

        assert "request_fingerprint" not in {
            column["name"] for column in inspect(connection).get_columns("bundle_exports")
        }
    engine.dispose()


def test_bundle_request_fingerprint_is_the_runtime_and_alembic_head():
    from runtime.db_migrate import HEAD_REVISION, KNOWN_REVISIONS

    migration = _migration_module()
    assert migration.down_revision == "b9d3e7f1a6c2"
    assert migration.revision == HEAD_REVISION == KNOWN_REVISIONS[-1]


def test_bundle_request_fingerprint_alembic_upgrade_downgrade_upgrade(tmp_path):
    database = tmp_path / "bundle-fingerprint-roundtrip.db"
    env = dict(os.environ)
    env["CONVERTER_DATABASE_URL"] = f"sqlite:///{database.as_posix()}"

    for command, revision in (
        ("upgrade", "c1d3e5f7a9b2"),
        ("downgrade", "b9d3e7f1a6c2"),
        ("upgrade", "c1d3e5f7a9b2"),
    ):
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

    engine = create_engine(f"sqlite:///{database.as_posix()}")
    with engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == "c1d3e5f7a9b2"
        assert "request_fingerprint" in {
            column["name"] for column in inspect(connection).get_columns("bundle_exports")
        }
    engine.dispose()
