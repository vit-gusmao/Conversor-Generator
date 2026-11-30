"""Security and lifecycle checks for conversation uploads."""
from __future__ import annotations

import pytest

from api.deps import ApiError
from assistant.attachments import AssistantAttachmentService
from assistant.service import AssistantService
from models.db import PublicConversionRow, PublicDocumentRow, Run, get_session_factory, init_db


@pytest.fixture(autouse=True)
def _db():
    init_db()


def _conversation(owner: str = "attachment-owner") -> str:
    return AssistantService().create_conversation(owner_id=owner)["conversation_id"]


def test_text_upload_is_ready_and_bound_to_owner_conversation():
    owner = "attachment-owner-ready"
    conversation = _conversation(owner)
    service = AssistantAttachmentService()

    result = service.upload(owner_id=owner, conversation_id=conversation,
                            files=[("notas.txt", "José".encode("cp1252"))])[0]

    assert result["status"] == "ready"
    assert result["kind"] == "text"
    assert service.list(owner, conversation)[0]["attachment_id"] == result["attachment_id"]
    with pytest.raises(ApiError) as error:
        service.list("another-owner", conversation)
    assert error.value.status_code == 404


def test_declared_pdf_with_text_signature_is_rejected():
    owner = "attachment-owner-signature"
    conversation = _conversation(owner)
    with pytest.raises(ApiError) as error:
        AssistantAttachmentService().upload(owner_id=owner, conversation_id=conversation,
                                            files=[("fake.pdf", b"this is not a PDF")])
    assert error.value.status_code in {400, 415}


def test_removed_attachment_no_longer_validates_for_a_message():
    owner = "attachment-owner-remove"
    conversation = _conversation(owner)
    service = AssistantAttachmentService()
    item = service.upload(owner_id=owner, conversation_id=conversation,
                          files=[("notes.md", b"hello")])[0]
    service.validate_message_attachments(owner, conversation, [item["attachment_id"]])

    assert service.remove(owner, conversation, item["attachment_id"])
    with pytest.raises(ApiError) as error:
        service.validate_message_attachments(owner, conversation, [item["attachment_id"]])
    assert error.value.status_code == 404


def test_internal_conversion_registration_checks_origin_owner_and_run_link():
    owner = "attachment-owner-register"
    conversation = _conversation(owner)
    session = get_session_factory()()
    try:
        session.add(Run(id="run-chat-register", conversion_id="conv-chat-register", status="completed"))
        session.flush()
        session.add(PublicDocumentRow(
            id="doc-chat-register", filename="scan.pdf", mime_type="application/pdf",
            size_bytes=12, sha256="a" * 64, storage_key="documents/scan.pdf", owner_id=owner,
        ))
        session.flush()
        session.add(PublicConversionRow(
            id="conv-chat-register", document_id="doc-chat-register", owner_id=owner,
            status="completed", quality="validated", active_run_id="run-chat-register",
            origin="chat_attachment",
        ))
        session.commit()
    finally:
        session.close()

    service = AssistantAttachmentService()
    registered = service.register_conversion(owner_id=owner, conversation_id=conversation,
                                             conversion_id="conv-chat-register", run_id="run-chat-register")
    assert registered["status"] == "ready"
    service.validate_message_attachments(owner, conversation, [registered["attachment_id"]])
    with pytest.raises(ApiError) as error:
        service.register_conversion(owner_id="wrong-owner", conversation_id=conversation,
                                    conversion_id="conv-chat-register", run_id="run-chat-register")
    assert error.value.status_code == 404
