"""P6-D2/D8 — the captured live fixtures still match the Python contract.

The JSON files in ``packages/contracts/fixtures/live`` are captured by
``scripts/capture-contract-fixtures.py`` from the running standalone backend.
The zod side validates them (``packages/contracts/src/__tests__``); this test
holds the Python side to the same shapes.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

LIVE_DIR = (
    Path(__file__).resolve().parents[3] / "packages" / "contracts" / "fixtures" / "live"
)


def _fixture(name: str) -> dict:
    return json.loads((LIVE_DIR / f"{name}.json").read_text(encoding="utf-8"))


def _require(body: dict, path: str, kind: type | tuple[type, ...]) -> None:
    node: object = body
    for part in path.split("."):
        assert isinstance(node, dict), f"{path}: {part!r} of a non-object"
        assert part in node, f"{path}: missing {part!r}"
        node = node[part]
    assert isinstance(node, kind), f"{path}: expected {kind}, got {type(node).__name__}"


@pytest.mark.parametrize(
    "name",
    ["conversion", "result_summary", "exports", "preview", "sheets", "capabilities", "settings", "events"],
)
def test_live_fixture_matches_the_python_contract(name: str):
    body = _fixture(name)

    if name == "conversion":
        _require(body, "conversion_id", str)
        _require(body, "status", str)
        _require(body, "document.id", str)
        _require(body, "document.filename", str)
        _require(body, "run.run_id", str)
        _require(body, "run.attempt", int)
    elif name == "result_summary":
        # P6-A1: the workbook is a first-class export in real captures too.
        _require(body, "conversion_id", str)
        _require(body, "available_formats", list)
        assert "xlsx" in body["available_formats"], body["available_formats"]
    elif name == "exports":
        _require(body, "total", int)
        assert isinstance(body["items"], list) and body["items"]
        for item in body["items"]:
            _require(item, "export_id", str)
            _require(item, "format", str)
            _require(item, "publication_status", str)
        formats = {item["format"] for item in body["items"]}
        assert "xlsx" in formats, formats
    elif name == "preview":
        _require(body, "sheet", str)
        assert isinstance(body["headers"], list)
        assert isinstance(body["rows"], list)
    elif name == "sheets":
        _require(body, "total", int)
        assert isinstance(body["items"], list)
    elif name == "capabilities":
        _require(body, "inputs", list)
        _require(body, "outputs", list)
        _require(body, "assistant.model", str)
    elif name == "settings":
        _require(body, "runtime_mode", str)
        _require(body, "max_upload_bytes", int)
    elif name == "events":
        assert isinstance(body["items"], list) and body["items"]
        for item in body["items"]:
            # P6-D2/BE-06: the gateway run filter depends on these fields.
            _require(item, "event_id", str)
            _require(item, "conversion_id", str)
            _require(item, "run_id", str)
