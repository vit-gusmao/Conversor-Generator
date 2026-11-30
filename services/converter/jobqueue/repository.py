"""Durable job backlog.

Claims use a compare-and-set `UPDATE ... WHERE state = 'queued'`, which is
atomic on both SQLite and PostgreSQL, so the same code path serves the
single-process product and a multi-instance deployment without Redis.

The lease carries a fencing token: every claim increments `fence`, and a
worker may only publish a result whose fence is still current. A worker that
lost its lease (expired, reassigned, cancelled) therefore cannot overwrite the
new owner's work.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from models.db import EngineJobRow, Run, get_session_factory

LEASE_SECONDS = 120
HEARTBEAT_SECONDS = 30


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(slots=True)
class JobLease:
    job_id: int
    run_id: str
    unit_key: str
    fence: int
    attempt: int
    payload_ref: str | None
    job_type: str = "conversion"


@dataclass(slots=True)
class JobReceipt:
    job_id: int
    run_id: str
    unit_key: str
    state: str
    created: bool


@dataclass(slots=True, frozen=True)
class JobSnapshot:
    """What a claimer observed on a row; a claim must still match it to win."""

    job_id: int
    state: str
    fence: int
    lease_until: datetime | None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class JobRepository:
    """All state transitions of the backlog."""

    def enqueue_once(
        self,
        run_id: str,
        *,
        unit_key: str = "document",
        job_type: str = "conversion",
        payload_ref: str | None = None,
        available_at: datetime | None = None,
    ) -> JobReceipt:
        """Idempotent per (run_id, unit_key): a duplicate delivery is a no-op."""
        session = get_session_factory()()
        try:
            existing = session.execute(
                select(EngineJobRow).where(
                    EngineJobRow.run_id == run_id,
                    EngineJobRow.unit_key == unit_key,
                )
            ).scalar_one_or_none()
            if existing is not None:
                if existing.state in {"failed", "done", "cancelled"}:
                    # A retry after a terminal outcome is a new request: put the
                    # unit back in the queue instead of silently ignoring it.
                    existing.state = "queued"
                    existing.available_at = available_at or utcnow()
                    existing.lease_owner = None
                    existing.lease_until = None
                    existing.last_error = None
                    existing.payload_ref = payload_ref or existing.payload_ref
                    existing.job_type = job_type
                    session.commit()
                    return JobReceipt(existing.id, run_id, unit_key, existing.state, created=False)
                return JobReceipt(existing.id, run_id, unit_key, existing.state, created=False)

            job = EngineJobRow(
                run_id=run_id,
                unit_key=unit_key,
                job_type=job_type,
                state="queued",
                available_at=available_at or utcnow(),
                payload_ref=payload_ref,
                fence=0,
                attempt=0,
            )
            session.add(job)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                existing = session.execute(
                    select(EngineJobRow).where(
                        EngineJobRow.run_id == run_id,
                        EngineJobRow.unit_key == unit_key,
                    )
                ).scalar_one_or_none()
                if existing is None:
                    raise
                return JobReceipt(existing.id, run_id, unit_key, existing.state, created=False)
            session.refresh(job)
            return JobReceipt(job.id, run_id, unit_key, job.state, created=True)
        finally:
            session.close()

    def claim(
        self,
        worker_id: str,
        *,
        job_type: str | None = None,
        now: datetime | None = None,
        lease_seconds: int = LEASE_SECONDS,
    ) -> JobLease | None:
        """Atomically leases one queued (or lease-expired) job."""
        moment = now or utcnow()
        deadline = moment + timedelta(seconds=lease_seconds)
        session = get_session_factory()()
        try:
            query = (
                select(
                    EngineJobRow.id,
                    EngineJobRow.state,
                    EngineJobRow.fence,
                    EngineJobRow.lease_until,
                )
                .where(
                    (
                        (EngineJobRow.state == "queued")
                        & (EngineJobRow.available_at <= moment)
                        & (EngineJobRow.cancel_requested_at.is_(None))
                    )
                    | (
                        (EngineJobRow.state.in_(("leased", "running")))
                        & (EngineJobRow.lease_until.is_not(None))
                        & (EngineJobRow.lease_until < moment)
                    )
                )
                .order_by(EngineJobRow.available_at, EngineJobRow.id)
                .limit(10)
            )
            if job_type is not None:
                query = query.where(EngineJobRow.job_type == job_type)
            candidates = session.execute(query).all()
        finally:
            session.close()

        for job_id, state, fence, lease_until in candidates:
            observed = JobSnapshot(
                job_id=int(job_id),
                state=str(state),
                fence=int(fence),
                lease_until=lease_until,
            )
            if not self.compare_and_claim(observed, worker_id, moment, deadline):
                # Another worker moved this row after we looked; try the next one.
                continue
            session = get_session_factory()()
            try:
                row = session.get(EngineJobRow, observed.job_id)
                if row is None:  # pragma: no cover - defensive
                    continue
                return JobLease(
                    job_id=row.id,
                    run_id=row.run_id,
                    unit_key=row.unit_key,
                    fence=int(row.fence),
                    attempt=int(row.attempt),
                    payload_ref=row.payload_ref,
                    job_type=str(row.job_type or "conversion"),
                )
            finally:
                session.close()
        return None

    def snapshot(self, job_id: int) -> JobSnapshot | None:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(
                    EngineJobRow.id,
                    EngineJobRow.state,
                    EngineJobRow.fence,
                    EngineJobRow.lease_until,
                ).where(EngineJobRow.id == job_id)
            ).first()
            if row is None:
                return None
            return JobSnapshot(
                job_id=int(row[0]), state=str(row[1]), fence=int(row[2]), lease_until=row[3]
            )
        finally:
            session.close()

    def compare_and_claim(
        self,
        observed: JobSnapshot,
        worker_id: str,
        moment: datetime,
        deadline: datetime,
    ) -> bool:
        """Leases the row only if it still matches what the claimer observed.

        The UPDATE repeats every field of the observation (state, fence and
        lease deadline), so two claimers that read the same row cannot both
        win, and a claimer holding a view from before a heartbeat or another
        claim loses instead of bumping the fence again.
        """
        session = get_session_factory()()
        try:
            lease_match = (
                EngineJobRow.lease_until.is_(None)
                if observed.lease_until is None
                else EngineJobRow.lease_until == observed.lease_until
            )
            result = session.execute(
                update(EngineJobRow)
                .where(
                    EngineJobRow.id == observed.job_id,
                    EngineJobRow.state == observed.state,
                    EngineJobRow.fence == observed.fence,
                    lease_match,
                )
                .values(
                    state="leased",
                    lease_owner=worker_id[:128],
                    lease_until=deadline,
                    fence=EngineJobRow.fence + 1,
                    attempt=EngineJobRow.attempt + 1,
                    updated_at=moment,
                )
            )
            if result.rowcount != 1:
                session.rollback()
                return False
            session.commit()
            return True
        finally:
            session.close()

    def heartbeat(self, job_id: int, fence: int, *, lease_seconds: int = LEASE_SECONDS) -> bool:
        """Renews the lease. Returns False when the worker lost ownership."""
        session = get_session_factory()()
        try:
            moment = utcnow()
            result = session.execute(
                update(EngineJobRow)
                .where(
                    EngineJobRow.id == job_id,
                    EngineJobRow.fence == fence,
                    # A finished unit is never resurrected by a late heartbeat.
                    EngineJobRow.state.in_(("leased", "running")),
                )
                .values(
                    state="running",
                    lease_until=moment + timedelta(seconds=lease_seconds),
                    updated_at=moment,
                )
            )
            session.commit()
            return result.rowcount == 1
        finally:
            session.close()

    def complete(self, job_id: int, fence: int, *, result_ref: str | None = None) -> bool:
        """Marks the unit done. Only the current fence may do so."""
        session = get_session_factory()()
        try:
            result = session.execute(
                update(EngineJobRow)
                .where(
                    EngineJobRow.id == job_id,
                    EngineJobRow.fence == fence,
                    EngineJobRow.state.in_(("leased", "running")),
                )
                .values(
                    state="done",
                    payload_ref=result_ref,
                    lease_owner=None,
                    lease_until=None,
                    updated_at=utcnow(),
                )
            )
            session.commit()
            return result.rowcount == 1
        finally:
            session.close()

    def fail(self, job_id: int, fence: int, *, error: str, retry_in: int | None = None) -> bool:
        """Fails the unit, or re-queues it after `retry_in` seconds."""
        session = get_session_factory()()
        try:
            moment = utcnow()
            values = {
                "state": "queued" if retry_in is not None else "failed",
                "last_error": error[:2000],
                "lease_owner": None,
                "lease_until": None,
                "updated_at": moment,
            }
            if retry_in is not None:
                values["available_at"] = moment + timedelta(seconds=retry_in)
            result = session.execute(
                update(EngineJobRow)
                .where(
                    EngineJobRow.id == job_id,
                    EngineJobRow.fence == fence,
                    EngineJobRow.state.in_(("leased", "running")),
                )
                .values(**values)
            )
            session.commit()
            return result.rowcount == 1
        finally:
            session.close()

    def cancel_run(self, run_id: str) -> bool:
        """Records a durable cancellation request for the whole run.

        Returns True when the request is new. The worker observes it between
        units, and the publication transaction refuses to commit after it.
        """
        session = get_session_factory()()
        try:
            moment = utcnow()
            run = session.execute(select(Run).where(Run.id == run_id)).scalar_one_or_none()
            if run is None:
                return False
            changed = run.cancel_requested_at is None
            if changed:
                run.cancel_requested_at = moment
            # A unit that never started ends now: it must not stay in the
            # queued backlog waiting for a claim that the cancel mark forbids.
            session.execute(
                update(EngineJobRow)
                .where(EngineJobRow.run_id == run_id, EngineJobRow.state == "queued")
                .values(
                    state="cancelled",
                    cancel_requested_at=func.coalesce(EngineJobRow.cancel_requested_at, moment),
                    lease_owner=None,
                    lease_until=None,
                    updated_at=moment,
                )
            )
            # A unit already leased or running observes the mark between pages.
            session.execute(
                update(EngineJobRow)
                .where(
                    EngineJobRow.run_id == run_id,
                    EngineJobRow.state.in_(("leased", "running")),
                    EngineJobRow.cancel_requested_at.is_(None),
                )
                .values(cancel_requested_at=moment, updated_at=moment)
            )
            session.commit()
            return changed
        finally:
            session.close()

    def cancel_requested(self, run_id: str) -> bool:
        session = get_session_factory()()
        try:
            value = session.execute(
                select(EngineJobRow.cancel_requested_at).where(
                    EngineJobRow.run_id == run_id,
                    EngineJobRow.cancel_requested_at.is_not(None),
                )
            ).first()
            if value is not None:
                return True
            run = session.execute(
                select(Run.cancel_requested_at).where(Run.id == run_id)
            ).scalar_one_or_none()
            return run is not None
        finally:
            session.close()

    def cancel_job(self, job_id: int) -> bool:
        """Cancel one queue unit without affecting its parent conversion run."""
        session = get_session_factory()()
        try:
            moment = utcnow()
            result = session.execute(
                update(EngineJobRow)
                .where(EngineJobRow.id == job_id, EngineJobRow.state.in_(("queued", "leased", "running")))
                .values(
                    state="cancelled",
                    cancel_requested_at=func.coalesce(EngineJobRow.cancel_requested_at, moment),
                    lease_owner=None,
                    lease_until=None,
                    updated_at=moment,
                )
            )
            session.commit()
            return result.rowcount == 1
        finally:
            session.close()

    def job_cancel_requested(self, job_id: int, fence: int) -> bool:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(EngineJobRow.cancel_requested_at).where(
                    EngineJobRow.id == job_id,
                    EngineJobRow.fence == fence,
                )
            ).first()
            return row is None or row[0] is not None
        finally:
            session.close()

    def owns_lease(self, job_id: int, fence: int) -> bool:
        session = get_session_factory()()
        try:
            row = session.execute(
                select(EngineJobRow.state).where(
                    EngineJobRow.id == job_id,
                    EngineJobRow.fence == fence,
                )
            ).scalar_one_or_none()
            return row in {"leased", "running"}
        finally:
            session.close()

    def backlog(self) -> dict[str, int]:
        """Counts by state plus the age of the oldest queued unit."""
        session = get_session_factory()()
        try:
            rows = session.execute(
                select(EngineJobRow.state, func.count()).group_by(EngineJobRow.state)
            ).all()
            oldest = session.execute(
                select(func.min(EngineJobRow.available_at)).where(EngineJobRow.state == "queued")
            ).scalar()
            counts = {str(state): int(count) for state, count in rows}
            oldest_dt = _aware(oldest)
            counts["oldest_queued_seconds"] = (
                int((utcnow() - oldest_dt).total_seconds()) if oldest_dt else 0
            )
            return counts
        finally:
            session.close()

    def reap_expired(self, *, now: datetime | None = None) -> int:
        """Returns expired leases to `queued` so another worker can take them."""
        moment = now or utcnow()
        session = get_session_factory()()
        try:
            expired = (
                EngineJobRow.state.in_(("leased", "running")),
                EngineJobRow.lease_until.is_not(None),
                EngineJobRow.lease_until < moment,
            )
            # A cancelled unit whose worker died ends as cancelled; re-queuing it
            # would leave a row that claims refuse forever.
            cancelled = session.execute(
                update(EngineJobRow)
                .where(*expired, EngineJobRow.cancel_requested_at.is_not(None))
                .values(
                    state="cancelled",
                    lease_owner=None,
                    lease_until=None,
                    updated_at=moment,
                )
            )
            result = session.execute(
                update(EngineJobRow)
                .where(*expired, EngineJobRow.cancel_requested_at.is_(None))
                .values(
                    state="queued",
                    lease_owner=None,
                    lease_until=None,
                    available_at=moment,
                    updated_at=moment,
                )
            )
            session.commit()
            return int(result.rowcount or 0) + int(cancelled.rowcount or 0)
        finally:
            session.close()


__all__ = [
    "JobRepository",
    "JobLease",
    "JobReceipt",
    "LEASE_SECONDS",
    "HEARTBEAT_SECONDS",
]
