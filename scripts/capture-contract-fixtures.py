"""Capture live contract fixtures from the running standalone engine (P6-D2/D8).

Boots the FastAPI app in-process against a throwaway data directory, converts
a fixture PDF with the OCR engine disabled, and writes the real API responses
to ``packages/contracts/fixtures/live/*.json``. Both the zod tests (web) and
``services/converter/tests/test_contract_live_fixtures.py`` validate these
captures, so a fixture that drifts from the backend fails a test.

Usage:
    services/converter/.venv/Scripts/python scripts/capture-contract-fixtures.py
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SERVICE = ROOT / "services" / "converter"
OUT = Path(
    os.environ.get(
        "PDF2X_CONTRACT_FIXTURE_DIR",
        str(ROOT / "packages" / "contracts" / "fixtures" / "live"),
    )
)

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


def main() -> int:
    data_root = Path(tempfile.mkdtemp(prefix="pdf2x-capture-"))
    os.environ["CONVERTER_DATABASE_URL"] = f"sqlite:///{(data_root / 'capture.db').as_posix()}"
    os.environ["STORAGE_LOCAL_ROOT"] = str(data_root / "storage")
    os.environ["RUNTIME_MODE"] = "standalone"
    # This private capture path exercises the strict hybrid pipeline without
    # loading Ollama models. Production/public conversion behavior remains
    # strict and never enables test mode from a request payload.
    os.environ["OCR_VLM_ENABLED"] = "true"
    os.environ["OLLAMA_FAKE"] = "1"
    os.environ["CONVERTER_QUEUE"] = "inline"
    os.environ["CONVERTER_INTERNAL_TOKEN"] = "capture-internal-token"
    os.environ["LOG_LEVEL"] = "WARNING"

    sys.path.insert(0, str(SERVICE))

    from fastapi.testclient import TestClient

    from api.main import app
    from tests.fixtures.generate_pdfs import generate_all
    from worker import tasks

    # The deterministic OCR fake is only allowed by ConversionPipeline when
    # the in-process capture marks this conversion as internal test work.
    original_options_from = tasks._options_from

    def internal_capture_options(raw, probe=None):
        options = original_options_from(raw, probe)
        options.internal_test_mode = True
        return options

    tasks._options_from = internal_capture_options

    fixtures = generate_all(data_root / "fixtures")
    pdf_path = fixtures["mixed_report"]
    OUT.mkdir(parents=True, exist_ok=True)

    device = "dev_capture"
    captured: dict[str, object] = {}

    with TestClient(app) as client:
        with open(pdf_path, "rb") as handle:
            created = client.post(
                "/api/v1/conversions",
                headers={"x-device-id": device},
                files={"file": ("mixed_report.pdf", handle, "application/pdf")},
            )
        assert created.status_code == 202, created.text
        conversion_id = created.json()["conversion_id"]

        deadline = time.time() + 60
        detail: dict = {}
        while time.time() < deadline:
            detail = client.get(
                f"/api/v1/conversions/{conversion_id}", headers={"x-device-id": device}
            ).json()
            if detail["status"] in TERMINAL:
                break
            time.sleep(0.15)
        assert detail["status"] in {"completed", "completed_with_warnings"}, detail

        headers = {"x-device-id": device}

        def capture(name: str, response, parse=json.loads) -> object:
            assert response.status_code == 200, (name, response.status_code, response.text[:300])
            body = parse(response.content)
            captured[name] = body
            (OUT / f"{name}.json").write_text(
                json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return body

        capture("conversion", client.get(f"/api/v1/conversions/{conversion_id}", headers=headers))
        capture(
            "result_summary",
            client.get(f"/api/v1/conversions/{conversion_id}/result-summary", headers=headers),
        )
        capture("exports", client.get(f"/api/v1/conversions/{conversion_id}/exports", headers=headers))
        capture("sheets", client.get(f"/api/v1/conversions/{conversion_id}/sheets", headers=headers))
        capture("preview", client.get(f"/api/v1/conversions/{conversion_id}/preview", headers=headers))
        capture("capabilities", client.get("/api/v1/capabilities", headers=headers))
        capture("settings", client.get("/api/v1/settings", headers=headers))

        events_response = client.get(
            f"/api/v1/conversions/{conversion_id}/events?last_event_id=0", headers=headers
        )
        # The SSE endpoint streams; capture the SAME payloads from the service
        # layer that the stream serialises.
        from api.service import ConversionService
        from sqlalchemy import create_engine, select

        from config import settings as app_settings
        from models.db import PublicUserRow

        engine = create_engine(app_settings.converter_database_url)
        try:
            with engine.connect() as conn:
                owner_id = conn.execute(
                    select(PublicUserRow.id).where(PublicUserRow.device_id == device)
                ).scalar_one()
        finally:
            engine.dispose()
        service = ConversionService()
        items = service.events(owner_id=owner_id, conversion_id=conversion_id, since=0)
        body = {"items": items, "total": len(items)}
        captured["events"] = body
        (OUT / "events.json").write_text(
            json.dumps(body, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(f"captured {len(captured)} fixtures in {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
