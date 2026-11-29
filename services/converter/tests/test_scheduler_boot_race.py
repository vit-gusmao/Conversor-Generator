"""P6-D3/BE-08 — the scheduler survives a boot race with schema creation."""
from __future__ import annotations

import logging
import threading

from sqlalchemy.exc import OperationalError

from jobqueue.scheduler import DurableScheduler


class FlakyRepo:
    """Raises the missing-table error on the first claim, then behaves."""

    def __init__(self) -> None:
        self.calls = 0

    def claim(self, worker_id: str):
        self.calls += 1
        if self.calls == 1:
            raise OperationalError(
                "statement", {}, Exception("no such table: engine_jobs")
            )
        return None


def test_scheduler_tolerates_missing_table_on_first_tick(caplog):
    repo = FlakyRepo()
    scheduler = DurableScheduler(
        executor=None,
        repository=repo,
        slots=1,
        poll_seconds=0.01,
    )
    with caplog.at_level(logging.WARNING, logger="jobqueue.scheduler"):
        thread = threading.Thread(target=scheduler._loop, daemon=True)
        thread.start()
        import time

        deadline = time.time() + 2
        while time.time() < deadline and repo.calls < 2:
            time.sleep(0.02)
        scheduler.stop(timeout=1.0)

    assert repo.calls >= 2, "the loop died after the missing-table error"
    messages = [record.getMessage() for record in caplog.records]
    assert not any("no such table" in m for m in messages), messages
    assert any("primeira inicializacao" in m for m in messages), messages
    assert not any("scheduler dispatch failed" in m for m in messages), messages
