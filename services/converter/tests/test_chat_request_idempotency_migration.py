from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect


def test_chat_request_payload_hash_migration_roundtrip(monkeypatch):
    migration_path = Path(__file__).parents[1] / "migrations" / "versions" / "a4b6c8d0e2f1_chat_request_payload_hash.py"
    spec = importlib.util.spec_from_file_location("chat_request_payload_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE conversations (id VARCHAR(64) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE chat_messages (id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL, request_id VARCHAR(64), role VARCHAR(16) NOT NULL, content TEXT NOT NULL)")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        assert "request_payload_hash" in {column["name"] for column in inspect(connection).get_columns("chat_messages")}
        migration.downgrade()
        assert "request_payload_hash" not in {column["name"] for column in inspect(connection).get_columns("chat_messages")}
    engine.dispose()
