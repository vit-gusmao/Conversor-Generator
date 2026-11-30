"""Schedule/occurrence HTTP routes (T7/T8, doc 02 §6).

Public routes are owner-scoped; occurrence events replay with SSE. The
calendar and executor never run in this module — routes only read/write state
through the services.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Body, Depends, Header, Request, Response
from fastapi.responses import StreamingResponse

from api.deps import DEVICE_COOKIE, ApiError, current_user, get_db, internal_guard
from api.sse import resolve_stream_user, short_session
from automation.scheduler import AutomationScheduler
from automation.service import ScheduleService

router = APIRouter(prefix="/api/v1", tags=["schedules"])
internal_router = APIRouter(prefix="/internal/v1", tags=["internal"])


@router.get("/automation/settings")
def get_automation_settings(user: dict[str, Any] = Depends(current_user), session=Depends(get_db)) -> dict[str, Any]:
    from automation.repository import AutomationRepository
    return {"paused": AutomationRepository().is_paused(session)}


@router.put("/automation/settings")
def put_automation_settings(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(current_user), session=Depends(get_db)) -> dict[str, Any]:
    from automation.repository import AutomationRepository
    if not isinstance(payload.get("paused"), bool):
        raise ApiError(400, "INVALID_PAYLOAD", "paused deve ser booleano.")
    setting = AutomationRepository().set_paused(session, payload["paused"])
    session.commit()
    return {"paused": bool((setting.value_json or {}).get("paused")), "updated_at": setting.updated_at.isoformat()}


def _service() -> ScheduleService:
    return ScheduleService()


def _dispatch_manual_run(run: Any, *, owner_id: str) -> dict[str, Any]:
    """Hand a freshly queued manual occurrence to the executor, if this process has one.

    With the executor disabled the occurrence stays queued for an external
    runner (``automation.cli`` in full mode, or the desktop app) and the caller
    gets 202 with ``executor_active: false``. Never a 500 for that case.
    """
    from automation.run_service import AutomationRunService, executor_enabled
    from automation.types import FeatureDisabled

    run_id = run.id
    state = run.state
    if not executor_enabled():
        return {"run_id": run_id, "state": state, "executor_active": False}
    try:
        AutomationRunService().start_async(run_id, owner_id)
    except FeatureDisabled:
        return {"run_id": run_id, "state": state, "executor_active": False}
    return {"run_id": run_id, "state": state, "executor_active": True}


@router.get("/schedules")
def list_schedules(
    user: dict[str, Any] = Depends(current_user), session=Depends(get_db)
) -> dict[str, Any]:
    return {"items": _service().list(session, owner_id=user["id"])}


@router.post("/schedules", status_code=201)
def create_schedule(
    payload: dict[str, Any] = Body(default={}),
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    payload.pop("owner_id", None)
    payload.pop("ownerId", None)
    created = _service().create(session, owner_id=user["id"], payload=payload)
    session.commit()
    return created


@router.post("/schedules/preview")
def preview_schedule(
    payload: dict[str, Any] = Body(default={}),
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    del user
    return _service().preview(payload)


@router.get("/schedules/{schedule_id}")
def get_schedule(
    schedule_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    payload = _service().get(session, schedule_id=schedule_id, owner_id=user["id"])
    if payload is None:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    return payload


@router.patch("/schedules/{schedule_id}")
@router.put("/schedules/{schedule_id}")
def update_schedule(
    schedule_id: str,
    payload: dict[str, Any] = Body(default={}),
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    payload.pop("owner_id", None)
    payload.pop("ownerId", None)
    revision = payload.pop("revision", None)
    if not isinstance(revision, int):
        raise ApiError(400, "INVALID_PAYLOAD", "Edição exige o campo 'revision'.")
    updated = _service().update(
        session,
        schedule_id=schedule_id,
        owner_id=user["id"],
        expected_revision=revision,
        changes=payload,
    )
    if updated is None:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    session.commit()
    return updated


@router.delete("/schedules/{schedule_id}")
def archive_schedule(
    schedule_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    archived = _service().archive(session, schedule_id=schedule_id, owner_id=user["id"])
    if not archived:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    session.commit()
    return {"archived": True}


@router.post("/schedules/{schedule_id}/pause")
def pause_schedule(
    schedule_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    paused = _service().pause(session, schedule_id=schedule_id, owner_id=user["id"])
    session.commit()
    return paused


@router.post("/schedules/{schedule_id}/resume")
def resume_schedule(
    schedule_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    resumed = _service().resume(session, schedule_id=schedule_id, owner_id=user["id"])
    session.commit()
    return resumed


@router.post("/schedules/{schedule_id}/run-now", status_code=202)
def run_now(
    schedule_id: str,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    if not idempotency_key or len(idempotency_key) > 128:
        raise ApiError(400, "INVALID_PAYLOAD", "O header Idempotency-Key é obrigatório.")
    from automation.run_service import AutomationRunService
    from automation.scheduler import ClaimError

    scheduler = AutomationScheduler(worker_id="api-run-now")
    try:
        run = scheduler.create_manual_occurrence(
            session,
            schedule_id=schedule_id,
            owner_id=user["id"],
            request_key=idempotency_key,
        )
    except ClaimError as exc:
        code = 404 if exc.code == "SCHEDULE_NOT_FOUND" else 409
        raise ApiError(code, exc.code, exc.message) from exc
    session.commit()
    return _dispatch_manual_run(run, owner_id=user["id"])


@router.get("/schedules/{schedule_id}/runs")
def list_runs(
    schedule_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    return {"items": AutomationRunService().list_runs(session, owner_id=user["id"], schedule_id=schedule_id)}


@router.get("/schedule-runs/{run_id}")
def get_run(
    run_id: str,
    user: dict[str, Any] = Depends(current_user),
    session=Depends(get_db),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    payload = AutomationRunService().get_run(session, owner_id=user["id"], run_id=run_id)
    if payload is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Ocorrência inexistente ou de outro dono.")
    return payload


@router.get("/schedule-runs/{run_id}/events")
def run_events(
    run_id: str,
    request: Request,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    accept: str | None = Header(default=None),
    after: int = 0,
    authorization: str | None = Header(default=None),
    x_device_id: str | None = Header(default=None),
):
    """Events with content negotiation.

    ``Accept: text/event-stream`` gets the SSE stream (replay via
    ``Last-Event-ID``); anything else gets a JSON page, which is what the SPA
    polls. Same data, same sequence numbers.

    No request-scoped session: every read opens a short-lived one, so a run that
    stays open for minutes does not pin a database connection.
    """
    from automation.run_service import AutomationRunService

    owner_id = resolve_stream_user(
        authorization, x_device_id or request.cookies.get(DEVICE_COOKIE)
    )["id"]
    service = AutomationRunService()
    with short_session() as session:
        if service.get_run(session, owner_id=owner_id, run_id=run_id) is None:
            raise ApiError(404, "RUN_NOT_FOUND", "Ocorrência inexistente ou de outro dono.")
    cursor = int(last_event_id) if (last_event_id and last_event_id.isdigit()) else int(after)

    if not accept or "text/event-stream" not in accept:
        with short_session() as session:
            return {"items": service.events(session, run_id=run_id, after=cursor)}
    after = cursor

    def stream():
        import time as _time

        cursor = after
        idle = 0
        while True:
            # One short session per poll; nothing is held while the client reads.
            with short_session() as session:
                events = service.events(session, run_id=run_id, after=cursor)
                run_payload = service.get_run(session, owner_id=owner_id, run_id=run_id)
            for event in events:
                cursor = event["sequence"]
                yield (
                    f"id: {event['sequence']}\n"
                    f"event: {event['type']}\n"
                    f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                )
            if run_payload is None:
                break
            if run_payload["state"] in {"succeeded", "partial", "no_changes", "failed", "cancelled", "skipped"} and not events:
                yield "event: done\ndata: {}\n\n"
                break
            yield ": heartbeat\n\n"
            idle += 1
            _time.sleep(1)
            if idle > 900:
                break

    return StreamingResponse(stream(), media_type="text/event-stream")


@router.post("/schedule-runs/{run_id}/cancel", status_code=202)
def cancel_run(
    run_id: str,
    user: dict[str, Any] = Depends(current_user),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    return AutomationRunService().request_cancel(run_id, user["id"])


# ---------------------------------------------------------------------------
# Internal: same surface for the full-mode gateway proxy
# ---------------------------------------------------------------------------


@internal_router.get("/schedules")
def internal_list_schedules(
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    return {"items": _service().list(session, owner_id=_owner(x_owner_id))}


@internal_router.post("/schedules", status_code=201)
def internal_create_schedule(
    payload: dict[str, Any] = Body(default={}),
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    payload.pop("owner_id", None)
    created = _service().create(session, owner_id=_owner(x_owner_id), payload=payload)
    session.commit()
    return created


@internal_router.get("/schedules/{schedule_id}")
def internal_get_schedule(
    schedule_id: str,
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    payload = _service().get(session, schedule_id=schedule_id, owner_id=_owner(x_owner_id))
    if payload is None:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    return payload


@internal_router.patch("/schedules/{schedule_id}")
@internal_router.put("/schedules/{schedule_id}")
def internal_update_schedule(
    schedule_id: str,
    payload: dict[str, Any] = Body(default={}),
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    revision = payload.pop("revision", None)
    if not isinstance(revision, int):
        raise ApiError(400, "INVALID_PAYLOAD", "Edição exige o campo 'revision'.")
    updated = _service().update(
        session,
        schedule_id=schedule_id,
        owner_id=_owner(x_owner_id),
        expected_revision=revision,
        changes=payload,
    )
    if updated is None:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    session.commit()
    return updated


@internal_router.delete("/schedules/{schedule_id}")
def internal_archive_schedule(
    schedule_id: str,
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    archived = _service().archive(session, schedule_id=schedule_id, owner_id=_owner(x_owner_id))
    if not archived:
        raise ApiError(404, "SCHEDULE_NOT_FOUND", "Agenda inexistente ou de outro dono.")
    session.commit()
    return {"archived": True}


@internal_router.post("/schedules/{schedule_id}/{action}")
def internal_schedule_action(
    schedule_id: str,
    action: str,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    owner_id = _owner(x_owner_id)
    if action == "pause":
        paused = _service().pause(session, schedule_id=schedule_id, owner_id=owner_id)
        session.commit()
        return paused
    if action == "resume":
        resumed = _service().resume(session, schedule_id=schedule_id, owner_id=owner_id)
        session.commit()
        return resumed
    if action == "run-now":
        from automation.scheduler import ClaimError

        key = idempotency_key or "internal-run-now"
        scheduler = AutomationScheduler(worker_id="internal")
        try:
            run = scheduler.create_manual_occurrence(
                session, schedule_id=schedule_id, owner_id=owner_id, request_key=key
            )
        except ClaimError as exc:
            code = 404 if exc.code == "SCHEDULE_NOT_FOUND" else 409
            raise ApiError(code, exc.code, exc.message) from exc
        session.commit()
        response.status_code = 202
        return _dispatch_manual_run(run, owner_id=owner_id)
    raise ApiError(404, "NOT_FOUND", "Ação desconhecida.")


@internal_router.get("/schedules/{schedule_id}/runs")
def internal_list_runs(
    schedule_id: str,
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    return {
        "items": AutomationRunService().list_runs(
            session, owner_id=_owner(x_owner_id), schedule_id=schedule_id
        )
    }


@internal_router.get("/schedule-runs/{run_id}")
def internal_get_run(
    run_id: str,
    x_owner_id: str | None = Header(default=None),
    session=Depends(get_db),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    payload = AutomationRunService().get_run(session, owner_id=_owner(x_owner_id), run_id=run_id)
    if payload is None:
        raise ApiError(404, "RUN_NOT_FOUND", "Ocorrência inexistente ou de outro dono.")
    return payload


@internal_router.get("/schedule-runs/{run_id}/events")
def internal_run_events(
    run_id: str,
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    x_owner_id: str | None = Header(default=None),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    after = int(last_event_id) if last_event_id and last_event_id.isdigit() else 0
    owner_id = _owner(x_owner_id)
    service = AutomationRunService()
    return {"items": service.events_owner(run_id, owner_id, after=after)}


@internal_router.post("/schedule-runs/{run_id}/cancel", status_code=202)
def internal_cancel_run(
    run_id: str,
    x_owner_id: str | None = Header(default=None),
    _guard: None = Depends(internal_guard),
) -> dict[str, Any]:
    from automation.run_service import AutomationRunService

    return AutomationRunService().request_cancel(run_id, _owner(x_owner_id))


def _owner(owner_id: str | None) -> str:
    if not owner_id:
        raise ApiError(400, "INVALID_PAYLOAD", "x-owner-id é obrigatório.")
    return owner_id


__all__ = ["router", "internal_router"]
