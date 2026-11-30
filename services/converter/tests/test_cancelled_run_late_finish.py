from __future__ import annotations

from models.db import (
    PublicConversionRow,
    PublicDocumentRow,
    PublicEventRow,
    Run,
    get_session_factory,
)
from repositories.conversion_repository import ConversionRepository


def _seed_run(*, run_id: str, conversion_id: str, cancel_requested: bool = False) -> None:
    session = get_session_factory()()
    try:
        owner_id = f"owner-{run_id}"
        document_id = f"doc-{run_id}"
        session.add(PublicDocumentRow(
            id=document_id,
            filename="synthetic.pdf",
            mime_type="application/pdf",
            size_bytes=10,
            sha256="a" * 64,
            storage_key=f"documents/{run_id}",
            owner_id=owner_id,
        ))
        session.flush()
        session.add(PublicConversionRow(
            id=conversion_id,
            document_id=document_id,
            owner_id=owner_id,
            status="extracting",
            stage="extract",
            progress=0.42,
            active_run_id=run_id,
        ))
        session.add(Run(
            id=run_id,
            conversion_id=conversion_id,
            status="extracting",
            stage="extract",
            progress=0.42,
            quality="pending",
            error_code=None,
            cancel_requested_at=None,
        ))
        session.commit()
    finally:
        session.close()


def _run_snapshot(run_id: str, conversion_id: str):
    session = get_session_factory()()
    try:
        run = session.get(Run, run_id)
        conversion = session.get(PublicConversionRow, conversion_id)
        events = session.query(PublicEventRow).filter_by(conversion_id=conversion_id).order_by(PublicEventRow.sequence).all()
        return run, conversion, events
    finally:
        session.close()


def test_late_worker_finish_cannot_overwrite_cancel_state_or_terminal_progress():
    run_id = "cancel-late-finish-run"
    conversion_id = "cancel-late-finish-conversion"
    _seed_run(run_id=run_id, conversion_id=conversion_id)
    repository = ConversionRepository()

    assert repository.cancel_run(run_id) is True
    cancelled_run, cancelled_conversion, cancel_events = _run_snapshot(run_id, conversion_id)
    assert cancelled_run.stage == cancelled_conversion.stage == "done"
    assert cancelled_run.progress == cancelled_conversion.progress == 1.0
    assert cancel_events[-1].status == "cancelled"
    assert cancel_events[-1].progress == 1.0
    repository.finish_run(
        run_id,
        status="failed",
        quality="failed",
        stats={},
        validation=None,
        error_code="INTERNAL_ERROR",
        error_message="Falha interna durante a conversão.",
    )

    run, conversion, events = _run_snapshot(run_id, conversion_id)
    assert run.status == conversion.status == "cancelled"
    assert run.error_code == conversion.error_code == "CANCELLED"
    assert run.error_message == conversion.error_message == "Conversão cancelada."
    assert run.progress == conversion.progress == 1.0
    assert run.stage == conversion.stage == "done"
    assert events[-1].status == "cancelled"
    assert events[-1].progress == 1.0
    assert events[-1].payload_json.get("code") == "CANCELLED"


def test_uncancelled_worker_error_remains_an_internal_error():
    run_id = "uncancelled-error-run"
    conversion_id = "uncancelled-error-conversion"
    _seed_run(run_id=run_id, conversion_id=conversion_id)
    repository = ConversionRepository()

    repository.finish_run(
        run_id,
        status="failed",
        quality="failed",
        stats={},
        validation=None,
        error_code="INTERNAL_ERROR",
        error_message="Falha interna durante a conversão.",
    )

    run, conversion, events = _run_snapshot(run_id, conversion_id)
    assert run.status == conversion.status == "failed"
    assert run.error_code == conversion.error_code == "INTERNAL_ERROR"
    assert run.progress == conversion.progress == 0.42
    assert events[-1].status == "failed"
    assert events[-1].progress == 0.42
