"""The standalone contract capture uses deterministic internal OCR fakes."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


def test_capture_contract_fixtures_completes_and_writes_live_api_payloads(tmp_path: Path):
    output = tmp_path / "live"
    env = {**os.environ, "PDF2X_CONTRACT_FIXTURE_DIR": str(output)}
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "capture-contract-fixtures.py")],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=90,
        check=False,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "captured 8 fixtures" in result.stdout
    capabilities = json.loads((output / "capabilities.json").read_text(encoding="utf-8"))
    assert capabilities["assistant"]["model"] == "qwen3.5:9b-q4_K_M"
