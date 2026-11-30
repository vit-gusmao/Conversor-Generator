"""Upgrade migration for assistant documents and legacy index backfill."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, text


def _migration_module():
    path = Path(__file__).parents[1] / "migrations" / "versions" / "f5a7c1d9e204_assistant_documents_drop_rag.py"
    spec = importlib.util.spec_from_file_location("assistant_migration", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_assistant_migration_backfills_members_then_drops_rag_and_downgrades(monkeypatch):
    migration = _migration_module()
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE conversations (id VARCHAR(64) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE knowledge_collections (id VARCHAR(64) PRIMARY KEY)")
        connection.exec_driver_sql("CREATE TABLE public_conversions (id VARCHAR(64) PRIMARY KEY, active_run_id VARCHAR(64), owner_id VARCHAR(64), deleted_at DATETIME)")
        connection.exec_driver_sql("CREATE TABLE knowledge_chunks (id INTEGER PRIMARY KEY, collection_id VARCHAR(64), owner_id VARCHAR(64), document_id VARCHAR(64), run_id VARCHAR(64))")
        connection.exec_driver_sql("CREATE TABLE knowledge_index_jobs (id VARCHAR(64) PRIMARY KEY)")
        connection.exec_driver_sql("INSERT INTO knowledge_collections(id) VALUES ('col1')")
        connection.exec_driver_sql("INSERT INTO public_conversions(id,active_run_id,owner_id) VALUES ('conv1','run1','owner1')")
        connection.exec_driver_sql("INSERT INTO knowledge_chunks(collection_id,owner_id,document_id,run_id) VALUES ('col1','owner1','doc1','run1'),('col1','owner1','doc1','run1')")
        monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(connection)))
        migration.upgrade()
        row = connection.execute(text("SELECT collection_id, owner_id, conversion_id, run_id, document_id FROM collection_documents")).one()
        assert tuple(row) == ("col1", "owner1", "conv1", "run1", "doc1")
        assert connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_chunks'").first() is None
        migration.downgrade()
        assert connection.exec_driver_sql("SELECT name FROM sqlite_master WHERE type='table' AND name='knowledge_chunks'").first() is not None
    engine.dispose()
