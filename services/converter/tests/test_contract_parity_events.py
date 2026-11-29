"""P6-D2 — unified contract details between the engine and the gateway.

- SSE events carry ``event_id``, ``conversion_id`` and ``run_id`` (BE-06), so
  the client-side filter by run works;
- the retry conflict uses the same ``ALREADY_ACTIVE`` code on both sides
  (BE-05).
"""

from __future__ import annotations

import time

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


def _upload_and_wait(api_client, pdf_paths, name: str, device: str) -> str:
    with open(pdf_paths[name], "rb") as handle:
        created = api_client.post(
            "/api/v1/conversions",
            headers={"x-device-id": device},
            files={"file": (f"{name}.pdf", handle, "application/pdf")},
        )
    assert created.status_code == 202, created.text
    conversion_id = created.json()["conversion_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        detail = api_client.get(
            f"/api/v1/conversions/{conversion_id}", headers={"x-device-id": device}
        ).json()
        if detail["status"] in TERMINAL:
            return conversion_id
        time.sleep(0.15)
    raise AssertionError("conversion did not finish")


def test_sse_events_carry_event_conversion_and_run_ids(api_client, pdf_paths):
    """BE-06: the gateway filter by run is a no-op without run_id."""
    device = "dev_sse_ids"
    conversion_id = _upload_and_wait(api_client, pdf_paths, "simple_field", device)

    # The same source the SSE stream serialises (api/service.events).
    from api.service import ConversionService

    service = ConversionService()
    # Resolve the owner the way resolve_user does: by device id.
    from sqlalchemy import create_engine, select

    from config import settings
    from models.db import PublicUserRow

    engine = create_engine(settings.converter_database_url)
    try:
        with engine.connect() as conn:
            owner_id = conn.execute(
                select(PublicUserRow.id).where(PublicUserRow.device_id == device)
            ).scalar_one()
    finally:
        engine.dispose()

    items = service.events(owner_id=owner_id, conversion_id=conversion_id, since=0)
    assert items, "no events recorded"
    for item in items:
        assert item["event_id"], item
        assert item["conversion_id"] == conversion_id
        assert item["run_id"], item
    run_ids = {item["run_id"] for item in items}
    assert len(run_ids) == 1
