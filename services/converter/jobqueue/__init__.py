"""Queue factory."""

from __future__ import annotations

import json

from config import settings

from .base import JobQueue
from .inline import InlineQueue

_queue: JobQueue | None = None


def get_queue() -> JobQueue:
    global _queue
    if _queue is None:
        if settings.converter_queue.lower() == "celery":
            from .celery_queue import CeleryQueue

            _queue = CeleryQueue()
        else:
            _queue = InlineQueue()
    return _queue


def set_queue(queue: JobQueue | None) -> None:
    global _queue
    if _queue is not None:
        _queue.shutdown()
    _queue = queue


def enqueue_bundle(bundle_id: str, anchor_run_id: str) -> None:
    """Wake the durable bundle worker without routing work to a conversion task."""
    if settings.converter_queue.lower() == "celery":
        from .bundles import get_bundle_dispatcher
        from .repository import JobRepository

        JobRepository().enqueue_once(
            anchor_run_id,
            unit_key=f"b:{bundle_id}",
            job_type="bundle",
            payload_ref=json.dumps({"bundle_id": bundle_id}),
        )
        dispatcher = get_bundle_dispatcher()
        dispatcher.start()
        dispatcher.wake()
        return
    queue = get_queue()
    queue.submit_bundle(bundle_id, anchor_run_id)


def cancel_bundle(bundle_id: str) -> bool:
    """Cancel a bundle queue unit without cancelling its anchor conversion."""
    if settings.converter_queue.lower() == "celery":
        from sqlalchemy import select

        from models.db import EngineJobRow, get_session_factory

        session = get_session_factory()()
        try:
            job_id = session.execute(
                select(EngineJobRow.id).where(
                    EngineJobRow.job_type == "bundle",
                    EngineJobRow.unit_key == f"b:{bundle_id}",
                )
            ).scalar_one_or_none()
        finally:
            session.close()
        if job_id is None:
            return False
        from .bundles import get_bundle_dispatcher
        from .repository import JobRepository

        cancelled = JobRepository().cancel_job(int(job_id))
        get_bundle_dispatcher().wake()
        return cancelled
    return bool(get_queue().cancel_bundle(bundle_id))


__all__ = ["get_queue", "set_queue", "enqueue_bundle", "cancel_bundle", "JobQueue", "InlineQueue"]
