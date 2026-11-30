"""Durable bundle dispatcher for deployments using the Celery conversion queue.

Bundle jobs stay in ``engine_jobs`` and use the same leases/fences as inline
conversion work. The dedicated scheduler claims only ``job_type='bundle'`` so
it cannot steal conversion jobs from Celery workers.
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor

from config import settings
from jobqueue.repository import JobRepository
from jobqueue.scheduler import DurableScheduler


class BundleDispatcher:
    def __init__(self) -> None:
        self.repository = JobRepository()
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, settings.converter_workers),
            thread_name_prefix="pdf2x-bundle",
        )
        self.scheduler = DurableScheduler(
            executor=self.executor,
            repository=self.repository,
            worker_id=f"bundle-worker-{threading.get_ident()}",
            slots=max(1, settings.converter_workers),
            job_type="bundle",
            runner=self._run,
        )

    def start(self) -> None:
        self.scheduler.start()

    def wake(self) -> None:
        self.scheduler.wake()

    def stop(self) -> None:
        self.scheduler.stop(timeout=2.0)
        self.executor.shutdown(wait=False, cancel_futures=True)

    @staticmethod
    def _run(*, lease, repo, lease_lost=None) -> None:
        from jobqueue.inline import InlineQueue

        InlineQueue._run_bundle_lease(lease, repo, lease_lost)


_dispatcher: BundleDispatcher | None = None


def get_bundle_dispatcher() -> BundleDispatcher:
    global _dispatcher
    if _dispatcher is None:
        _dispatcher = BundleDispatcher()
    return _dispatcher


def stop_bundle_dispatcher() -> None:
    global _dispatcher
    if _dispatcher is not None:
        _dispatcher.stop()
        _dispatcher = None


__all__ = ["BundleDispatcher", "get_bundle_dispatcher", "stop_bundle_dispatcher"]
