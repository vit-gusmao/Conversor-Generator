from datetime import UTC, datetime, timedelta

from automation.models import AutomationScheduleRow
from automation.repository import AutomationRepository
from automation.scheduler import AutomationScheduler
from models.db import get_session_factory, init_db


def test_global_pause_suppresses_occurrences_and_resume_allows_due_work():
    init_db()
    repo = AutomationRepository()
    session = get_session_factory()()
    try:
        schedule = AutomationScheduleRow(
            id="sch_pause_v2", owner_id="owner-pause", name="pause", source_id="src-pause",
            enabled=True, archived=False, revision=1,
            rule_json={"kind": "interval", "every_seconds": 3600}, timezone="UTC",
            next_run_at=datetime.now(UTC) - timedelta(seconds=1), options_json={}, outputs_json={},
            rule_version=1,
        )
        session.add(schedule)
        repo.set_paused(session, True)
        session.commit()
        now = datetime.now(UTC)
        assert AutomationScheduler().create_due_occurrences(session, now=now) == []
        repo.set_paused(session, False)
        session.commit()
        assert len(AutomationScheduler().create_due_occurrences(session, now=now)) == 1
    finally:
        session.close()


def test_public_and_tray_pause_controls_are_global_and_ownerless(api_client):
    token = api_client.post("/api/v1/auth/anonymous", json={}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    internal = {"x-internal-token": "test-internal-token"}
    assert api_client.get("/api/v1/automation/settings", headers=headers).json() == {"paused": False}
    updated = api_client.put("/api/v1/automation/settings", json={"paused": True}, headers=headers)
    assert updated.status_code == 200 and updated.json()["paused"] is True
    assert api_client.get("/internal/v1/automation/status", headers=internal).json()["paused"] is True
    assert api_client.post("/internal/v1/automation/resume", headers=internal).json() == {"paused": False}
    assert api_client.get("/api/v1/automation/settings", headers=headers).json() == {"paused": False}
