from __future__ import annotations

import json

from models.db import (
    EngineJobRow,
    PublicConversionRow,
    PublicDocumentRow,
    Run,
    get_session_factory,
)


INTERNAL = {"x-internal-token": "test-internal-token"}


def _conversation(owner: str) -> str:
    from assistant.service import AssistantService

    return AssistantService().create_conversation(owner_id=owner)["conversation_id"]


def _metadata(owner: str, conversion_id: str) -> dict:
    return {
        "owner_id": owner,
        "conversion_id": conversion_id,
        "origin": "chat_attachment",
        "document_id": f"doc-{conversion_id}",
        "filename": f"{conversion_id}.pdf",
        "mime_type": "application/pdf",
        "size_bytes": 10,
        "sha256": (conversion_id[:1] or "a") * 64,
        "storage_key": f"documents/{owner}/{conversion_id}",
        "page_count": 1,
    }


def _engine_run(owner: str, conversion_id: str, run_id: str, *, add_job: bool = True,
                status: str = "completed", attempt: int = 1) -> None:
    session = get_session_factory()()
    try:
        session.add(Run(id=run_id, conversion_id=conversion_id, status=status, attempt=attempt))
        session.flush()
        if add_job:
            payload = _metadata(owner, conversion_id)
            payload.update({"run_id": run_id, "options": {}})
            session.add(EngineJobRow(run_id=run_id, unit_key="document", job_type="conversion",
                                     state="done", payload_ref=json.dumps(payload)))
        session.commit()
    finally:
        session.close()


def _add_engine_job(owner: str, conversion_id: str, run_id: str, *, state: str = "queued") -> None:
    payload = _metadata(owner, conversion_id)
    payload.update({"run_id": run_id, "options": {}})
    session = get_session_factory()()
    try:
        session.add(EngineJobRow(run_id=run_id, unit_key="document", job_type="conversion",
                                 state=state, payload_ref=json.dumps(payload)))
        session.commit()
    finally:
        session.close()


def _conversion(owner: str, conversion_id: str, run_id: str, *, origin: str = "upload") -> None:
    _engine_run(owner, conversion_id, run_id)
    metadata = _metadata(owner, conversion_id)
    session = get_session_factory()()
    try:
        session.add(PublicDocumentRow(
            id=metadata["document_id"], filename=metadata["filename"], mime_type=metadata["mime_type"],
            size_bytes=metadata["size_bytes"], sha256=metadata["sha256"],
            storage_key=metadata["storage_key"], owner_id=owner, page_count=1,
        ))
        session.flush()
        session.add(PublicConversionRow(
            id=conversion_id, document_id=metadata["document_id"], owner_id=owner,
            status="completed", quality="validated", active_run_id=run_id, origin=origin,
        ))
        session.commit()
    finally:
        session.close()


def test_internal_attachment_list_delete_and_owner_scope(api_client):
    owner = "internal-attachment-owner"
    conversation_id = _conversation(owner)
    registered = api_client.post(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/text",
        headers=INTERNAL,
        json={"owner_id": owner, "filename": "notes.txt", "text": "ready text"},
    )
    assert registered.status_code == 200, registered.text
    attachment_id = registered.json()["attachment_id"]

    assert api_client.get(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments",
        headers=INTERNAL,
    ).status_code == 422
    owner_headers = {**INTERNAL, "x-owner-id": owner}
    listing = api_client.get(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments",
        headers=owner_headers,
    )
    assert listing.status_code == 200
    assert listing.json()["items"][0]["attachment_id"] == attachment_id
    assert listing.json()["items"][0]["status"] == "ready"

    denied = api_client.delete(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/{attachment_id}",
        headers={**INTERNAL, "x-owner-id": "other-owner"},
    )
    assert denied.status_code == 404
    deleted = api_client.delete(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/{attachment_id}",
        headers=owner_headers,
    )
    assert deleted.status_code == 204
    assert api_client.get(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments",
        headers=owner_headers,
    ).json()["items"] == []


def test_internal_attachment_retry_auth_and_owner_scope(api_client, monkeypatch):
    from assistant.attachments import AssistantAttachmentService

    owner = "internal-retry-owner"
    conversation_id = _conversation(owner)
    registered = api_client.post(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/text",
        headers=INTERNAL,
        json={"owner_id": owner, "filename": "retry.txt", "text": "retry body"},
    ).json()
    url = f"/internal/v1/chat/conversations/{conversation_id}/attachments/{registered['attachment_id']}/retry"
    assert api_client.post(url, headers={"x-owner-id": owner}).status_code == 401
    assert api_client.post(url, headers={**INTERNAL, "x-owner-id": "different"}).status_code == 404
    assert api_client.post(url, headers={**INTERNAL, "x-owner-id": owner}).status_code == 409

    # Failed attachment retry must return the resulting attachment item.
    service = AssistantAttachmentService()
    session = get_session_factory()()
    try:
        from models.db import ChatAttachmentRow
        row = session.get(ChatAttachmentRow, registered["attachment_id"])
        row.status = "failed"
        session.commit()
    finally:
        session.close()
    monkeypatch.setattr(service, "retry", lambda owner_id, conversation_id, attachment_id: {
        **registered, "status": "converting", "error_code": None,
    })
    monkeypatch.setattr("assistant.attachments.AssistantAttachmentService", lambda: service)
    retried = api_client.post(url, headers={**INTERNAL, "x-owner-id": owner})
    assert retried.status_code == 200
    assert retried.json()["attachment_id"] == registered["attachment_id"]
    assert retried.json()["status"] == "converting"


def test_internal_conversion_attachment_registration_lifecycle(api_client):
    owner = "internal-registered-attachment-owner"
    conversation_id = _conversation(owner)
    _engine_run(owner, "attachment-conv", "attachment-run", add_job=False)
    url = f"/internal/v1/chat/conversations/{conversation_id}/attachments/register"
    metadata = _metadata(owner, "attachment-conv")
    request = {**metadata, "run_id": "attachment-run"}
    waiting_for_outbox = api_client.post(url, headers=INTERNAL, json=request)
    assert waiting_for_outbox.status_code == 409
    session = get_session_factory()()
    try:
        assert session.get(PublicDocumentRow, metadata["document_id"]) is None
        assert session.get(PublicConversionRow, "attachment-conv") is None
    finally:
        session.close()

    # The synthetic job has no corresponding storage object. Keep it terminal
    # so the inline worker cannot race the registration/idempotency assertions.
    _add_engine_job(owner, "attachment-conv", "attachment-run", state="done")
    wrong_owner = api_client.post(url, headers=INTERNAL, json={
        **request, "owner_id": "another-owner",
    })
    assert wrong_owner.status_code == 404
    foreign_conversation = _conversation("another-owner")
    foreign_owner_request = api_client.post(
        f"/internal/v1/chat/conversations/{foreign_conversation}/attachments/register",
        headers=INTERNAL,
        json={**request, "owner_id": "another-owner"},
    )
    assert foreign_owner_request.status_code == 409
    bad_run = api_client.post(url, headers=INTERNAL, json={**request, "run_id": "old-run"})
    assert bad_run.status_code == 404
    registered = api_client.post(url, headers=INTERNAL, json=request)
    assert registered.status_code == 200, registered.text
    assert registered.json()["status"] == "ready"
    repeated = api_client.post(url, headers=INTERNAL, json=request)
    assert repeated.status_code == 200, repeated.text
    assert repeated.json()["attachment_id"] == registered.json()["attachment_id"]
    session = get_session_factory()()
    try:
        assert session.get(PublicDocumentRow, metadata["document_id"]) is not None
        assert session.get(PublicConversionRow, "attachment-conv") is not None
    finally:
        session.close()
    listed = api_client.get(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments",
        headers={**INTERNAL, "x-owner-id": owner},
    )
    assert listed.json()["items"][0]["attachment_id"] == registered.json()["attachment_id"]
    assert listed.json()["items"][0]["conversion_id"] == "attachment-conv"


def test_internal_metadata_sync_preserves_terminal_failure(api_client):
    owner = "internal-failed-attachment-owner"
    conversation_id = _conversation(owner)
    _engine_run(owner, "failed-attachment-conv", "failed-attachment-run", add_job=False)
    session = get_session_factory()()
    try:
        run = session.get(Run, "failed-attachment-run")
        run.status = "failed"
        run.error_code = "CONVERSION_FAILED"
        session.commit()
    finally:
        session.close()
    # This test manually moves Run through terminal states; the queued inline
    # worker must not consume a synthetic job whose storage object is absent.
    _add_engine_job(owner, "failed-attachment-conv", "failed-attachment-run", state="done")
    request = {
        **_metadata(owner, "failed-attachment-conv"),
        "run_id": "failed-attachment-run",
    }
    response = api_client.post(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/register",
        headers=INTERNAL,
        json=request,
    )
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "failed"
    assert response.json()["error_code"] == "CONVERSION_FAILED"
    session = get_session_factory()()
    try:
        conversion = session.get(PublicConversionRow, "failed-attachment-conv")
        assert conversion is not None
        assert conversion.status == "failed"
        assert conversion.error_code == "CONVERSION_FAILED"
    finally:
        session.close()

    # A verified next attempt can advance the failed conversion without
    # creating duplicate public document or attachment rows.
    _engine_run(owner, "failed-attachment-conv", "retry-attachment-run", add_job=False,
                status="received", attempt=2)
    _add_engine_job(owner, "failed-attachment-conv", "retry-attachment-run", state="done")
    retry_request = {
        **_metadata(owner, "failed-attachment-conv"),
        "run_id": "retry-attachment-run",
    }
    retried = api_client.post(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/register",
        headers=INTERNAL,
        json=retry_request,
    )
    assert retried.status_code == 200, retried.text
    assert retried.json()["status"] == "converting"
    assert retried.json()["attachment_id"] == response.json()["attachment_id"]
    session = get_session_factory()()
    try:
        conversion = session.get(PublicConversionRow, "failed-attachment-conv")
        assert conversion.active_run_id == "retry-attachment-run"
        assert session.query(PublicDocumentRow).filter_by(id="doc-failed-attachment-conv").count() == 1
    finally:
        session.close()

    session = get_session_factory()()
    try:
        run = session.get(Run, "retry-attachment-run")
        run.status = "completed"
        run.quality = "validated"
        run.stage = "done"
        run.progress = 1.0
        session.commit()
    finally:
        session.close()
    completed = api_client.post(
        f"/internal/v1/chat/conversations/{conversation_id}/attachments/register",
        headers=INTERNAL,
        json=retry_request,
    )
    assert completed.status_code == 200, completed.text
    assert completed.json()["status"] == "ready"
    session = get_session_factory()()
    try:
        from models.db import ConversationDocumentRow
        links = session.query(ConversationDocumentRow).filter_by(
            attachment_id=completed.json()["attachment_id"], removed_at=None,
        ).all()
        assert len(links) == 1
        assert links[0].run_id == "retry-attachment-run"
    finally:
        session.close()
def test_internal_enqueue_requires_owner_document_metadata_for_chat_attachment(api_client):
    response = api_client.post(
        "/internal/v1/jobs/incomplete-chat-run/enqueue",
        headers=INTERNAL,
        json={
            "run_id": "incomplete-chat-run",
            "conversion_id": "incomplete-chat-conversion",
            "storage_key": "documents/owner/incomplete.pdf",
            "filename": "incomplete.pdf",
            "origin": "chat_attachment",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "INVALID_ATTACHMENT_METADATA"


def test_internal_conversation_document_run_links_and_collection_lifecycle(api_client):
    from assistant.collections_repository import CollectionsRepository

    owner = "internal-doc-owner"
    conversation_id = _conversation(owner)
    _conversion(owner, "internal-conv-1", "internal-run-1")
    owner_headers = {**INTERNAL, "x-owner-id": owner}
    documents_url = f"/internal/v1/chat/conversations/{conversation_id}/documents"
    assert api_client.get(documents_url).status_code == 401
    assert api_client.get(documents_url, headers={**INTERNAL, "x-owner-id": "wrong"}).status_code == 404

    mismatch = api_client.put(documents_url, headers=owner_headers, json={
        "documents": [{"conversion_id": "internal-conv-1", "run_id": "stale-run"}],
    })
    assert mismatch.status_code == 404
    assert api_client.get(documents_url, headers=owner_headers).json()["items"] == []

    linked = api_client.put(documents_url, headers=owner_headers, json={
        "documents": [{"conversion_id": "internal-conv-1", "run_id": "internal-run-1"}],
    })
    assert linked.status_code == 200, linked.text
    assert linked.json()["items"][0]["run_id"] == "internal-run-1"
    assert api_client.get(documents_url, headers=owner_headers).json()["items"] == linked.json()["items"]

    collection = CollectionsRepository().create_collection(owner_id=owner, name="Internal docs")
    collection_id = collection["collection_id"]
    collection_url = f"/internal/v1/knowledge/collections/{collection_id}/documents"
    assert api_client.get(collection_url).status_code == 401
    add_bad = api_client.post(collection_url, headers=owner_headers, json={
        "conversion_id": "internal-conv-1", "run_id": "stale-run",
    })
    assert add_bad.status_code == 404
    added = api_client.post(collection_url, headers=owner_headers, json={
        "conversion_id": "internal-conv-1", "run_id": "internal-run-1",
    })
    assert added.status_code == 201, added.text
    assert added.json()["run_id"] == "internal-run-1"
    listed_collection = api_client.get(collection_url, headers=owner_headers).json()["items"]
    assert listed_collection[0]["conversion_id"] == "internal-conv-1"
    assert listed_collection[0]["run_id"] == "internal-run-1"
    assert api_client.get(collection_url, headers={**INTERNAL, "x-owner-id": "wrong"}).status_code == 404

    # Idempotent add refreshes the stored run link when the conversion has a new active run.
    from models.db import PublicConversionRow
    session = get_session_factory()()
    try:
        session.add(Run(id="internal-run-2", conversion_id="internal-conv-1", status="completed"))
        conversion = session.get(PublicConversionRow, "internal-conv-1")
        conversion.active_run_id = "internal-run-2"
        session.commit()
    finally:
        session.close()
    refreshed = api_client.post(collection_url, headers=owner_headers, json={
        "conversion_id": "internal-conv-1", "run_id": "internal-run-2",
    })
    assert refreshed.status_code == 201
    assert refreshed.json()["run_id"] == "internal-run-2"
    assert api_client.get(collection_url, headers=owner_headers).json()["items"][0]["run_id"] == "internal-run-2"
    removed = api_client.delete(
        f"{collection_url}/internal-conv-1", headers=owner_headers,
    )
    assert removed.status_code == 204
    assert api_client.get(collection_url, headers=owner_headers).json()["items"] == []
