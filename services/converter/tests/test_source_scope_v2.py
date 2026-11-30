from pathlib import Path

from sources.scanner import scan_source
from sources.types import SourceDefinitionSnapshot, validate_source_create


def test_directory_root_source_accepts_empty_and_dot():
    base = {"root_id": "r", "kind": "directory", "name": "root"}
    assert validate_source_create({**base, "relative_path": ""}).relative_path == ""
    assert validate_source_create({**base, "relative_path": "."}).relative_path == ""


def test_scanner_matches_pdf_patterns_case_insensitively(tmp_path: Path):
    (tmp_path / "B.PDF").write_bytes(b"pdf")
    definition = SourceDefinitionSnapshot(
        source_id="s", root_id="r", root_canonical_path=str(tmp_path), relative_path="",
        kind="directory", recursive=True, include_patterns=["*.pdf"],
        exclude_patterns=None, version=1,
    )
    assert [item.relative_path for item in scan_source(definition)] == ["B.PDF"]


def test_single_file_root_is_scoped_to_that_exact_file(api_client, tmp_path: Path):
    from tests.test_source_service_routes import INTERNAL_HEADERS, _owner, _owner_id

    target = tmp_path / "only.pdf"
    target.write_bytes(b"pdf")
    headers = _owner(api_client)
    owner_id = _owner_id(api_client, headers)
    grant = api_client.post("/internal/v1/source-roots", json={
        "canonical_path": str(target), "owner_id": owner_id, "scope": "file", "access": "read",
    }, headers=INTERNAL_HEADERS)
    assert grant.status_code == 201, grant.text
    root_id = grant.json()["id"]

    created = api_client.post("/api/v1/sources", json={
        "root_id": root_id, "relative_path": "", "kind": "file", "name": "only.pdf",
    }, headers=headers)
    assert created.status_code == 201, created.text

    sibling = api_client.post("/api/v1/sources", json={
        "root_id": root_id, "relative_path": "sibling.pdf", "kind": "file", "name": "sibling.pdf",
    }, headers=headers)
    assert sibling.status_code == 400
