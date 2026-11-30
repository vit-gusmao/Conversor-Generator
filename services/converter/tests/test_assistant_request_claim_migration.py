"""Migration tests for durable assistant request claims."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text


def _migration_module():
    path = (
        Path(__file__).parents[1]
        / "migrations"
        / "versions"
        / "b9d3e7f1a6c2_durable_assistant_request_claims.py"
    )
    spec = importlib.util.spec_from_file_location("assistant_request_claim_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migration_deduplicates_legacy_rows_backfills_claims_and_downgrades(monkeypatch):
    migration = _migration_module()
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE conversations (id VARCHAR(64) PRIMARY KEY, owner_id VARCHAR(64) NOT NULL)")
        connection.exec_driver_sql("""
            CREATE TABLE chat_messages (
              id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64) NOT NULL,
              request_id VARCHAR(64), request_payload_hash VARCHAR(64), role VARCHAR(16) NOT NULL,
              content TEXT NOT NULL, status VARCHAR(24) NOT NULL, created_at DATETIME NOT NULL
            )
        """)
        connection.exec_driver_sql("INSERT INTO conversations(id, owner_id) VALUES ('conv', 'owner')")
        connection.exec_driver_sql("""
            INSERT INTO chat_messages(id, conversation_id, request_id, request_payload_hash, role, content, status, created_at)
            VALUES
              ('msg_old', 'conv', 'req_done', 'hash_a', 'user', 'question', 'completed', '2026-01-01'),
              ('msg_new', 'conv', 'req_done', 'hash_a', 'user', 'question', 'completed', '2026-01-02'),
              ('msg_failed', 'conv', 'req_retry', 'hash_b', 'user', 'retry', 'completed', '2026-01-03'),
              ('msg_answer', 'conv', 'req_done', NULL, 'assistant', 'answer', 'completed', '2026-01-04'),
              ('msg_error', 'conv', 'req_retry', NULL, 'assistant', 'partial', 'failed', '2026-01-05')
        """)
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))

        migration.upgrade()

        users = connection.execute(text("SELECT id FROM chat_messages WHERE role='user' AND request_id='req_done'")).scalars().all()
        assert users == ["msg_old"]
        claims = connection.execute(text(
            "SELECT request_id, request_payload_hash, status FROM assistant_request_claims ORDER BY request_id"
        )).all()
        assert [tuple(row) for row in claims] == [
            ("req_done", "hash_a", "completed"),
            ("req_retry", "hash_b", "failed"),
        ]
        indexes = {row["name"] for row in __import__("sqlalchemy").inspect(connection).get_indexes("chat_messages")}
        assert "uq_chat_messages_user_request" in indexes

        migration.downgrade()

        assert connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='assistant_request_claims'"
        ).first() is None
        indexes_after = {row["name"] for row in __import__("sqlalchemy").inspect(connection).get_indexes("chat_messages")}
        assert "uq_chat_messages_user_request" not in indexes_after
        # Downgrade removes schema objects only; it does not invent duplicates
        # that the upgrade had to collapse to enforce idempotency.
        assert connection.execute(text("SELECT COUNT(*) FROM chat_messages WHERE role='user' AND request_id='req_done'")).scalar_one() == 1
    engine.dispose()


def test_startup_schema_upgrade_collapses_legacy_duplicate_user_requests():
    from runtime.db_migrate import _dedupe_legacy_chat_requests

    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE conversations (id VARCHAR(64) PRIMARY KEY)")
        connection.exec_driver_sql("""
            CREATE TABLE chat_messages (
              id VARCHAR(64) PRIMARY KEY, conversation_id VARCHAR(64), request_id VARCHAR(64),
              role VARCHAR(16), created_at DATETIME
            )
        """)
        connection.exec_driver_sql("INSERT INTO conversations(id) VALUES ('conv')")
        connection.exec_driver_sql("""
            INSERT INTO chat_messages(id, conversation_id, request_id, role, created_at)
            VALUES ('older', 'conv', 'req', 'user', '2026-01-01'),
                   ('newer', 'conv', 'req', 'user', '2026-01-02')
        """)

    assert _dedupe_legacy_chat_requests(engine) == 1
    with engine.connect() as connection:
        assert connection.execute(text("SELECT id FROM chat_messages")).scalar_one() == "older"
    engine.dispose()
