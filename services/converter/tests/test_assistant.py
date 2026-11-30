"""Assistant: streaming, citations, abstention and disabled mode."""

from __future__ import annotations

import pytest

from assistant.ollama_client import OllamaError
from assistant.service import AssistantService
from config import settings
from exports.text_plan import TextArtifactPlan, TextPage, TextSegment
from assistant.collections_repository import CollectionsRepository
from models.db import init_db


@pytest.fixture(autouse=True)
def _db():
    init_db()


class FakeClient:
    def __init__(self, chunks: list[str] | None = None):
        self.chunks = chunks if chunks is not None else ["Resposta baseada na fonte [D1 p.1]."]
        self.calls: list[list[dict[str, str]]] = []

    def model_status(self, model=None):
        return {
            "available": True,
            "server": "test",
            "model": "qwen3.5:9b-q4_K_M",
            "digest": "sha256:test",
            "installed_models": ["qwen3.5:9b-q4_K_M"],
        }

    async def chat_stream(self, messages, *, model=None, options=None):
        self.calls.append(messages)
        for piece in self.chunks:
            yield {"message": {"content": piece}, "done": False}
        yield {"message": {"content": ""}, "done": True}


class FailingClient(FakeClient):
    async def chat_stream(self, messages, *, model=None, options=None):
        raise OllamaError("MODEL_TIMEOUT", "tempo esgotado")
        yield  # pragma: no cover


def test_assistant_status_reports_configured_gpu_layer_cap(monkeypatch):
    monkeypatch.setattr(settings, "assistant_num_gpu", 10)
    monkeypatch.setattr(settings, "assistant_num_batch", 128)
    result = AssistantService(FakeClient()).status()
    assert result["gpu_layers"] == 10
    assert result["batch_size"] == 128


def _seed(owner_id: str, text: str) -> str:
    repo = CollectionsRepository()
    collection = repo.create_collection(owner_id=owner_id, name="Docs")
    del text
    return collection["collection_id"]


def _use_text_plan(service):
    from assistant.context_builder import build_documents

    service._load_documents = lambda *args: build_documents([{"name": "doc.pdf", "pages": {
        1: "O valor total do contrato é 42 reais. Fonte suficiente para responder."}}])
    return service


async def _collect(service, **kwargs):
    return [item async for item in service.stream_reply(**kwargs)]


@pytest.mark.asyncio
async def test_answer_has_valid_citation(monkeypatch):
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_1"
    collection_id = _seed(owner, "O valor total do contrato é 42 reais.")
    client = FakeClient(["O valor é 42 reais [D1 p.1]."])
    service = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    events = await _collect(
        service,
        owner_id=owner,
        conversation_id=conversation["conversation_id"],
        content="Qual é o valor total?",
        request_id="req_1",
    )
    kinds = [item["type"] for item in events]
    assert "citation" in kinds and "done" in kinds
    done = next(item for item in events if item["type"] == "done")
    assert "42 reais" in done["content"]
    assert done["citations"] and done["citations"][0]["marker"] == "[D1 p.1]"

    stored = service.get_conversation(owner, conversation["conversation_id"])
    assert stored is not None
    assert [message["role"] for message in stored["messages"]] == ["user", "assistant"]
    assert stored["messages"][1]["citations"]


@pytest.mark.asyncio
async def test_attached_original_image_is_forwarded_with_bounded_dimensions(monkeypatch):
    from io import BytesIO
    from PIL import Image

    from assistant.attachments import AssistantAttachmentService

    monkeypatch.setattr(settings, "assistant_enabled", True)
    monkeypatch.setattr(settings, "assistant_send_images", True, raising=False)
    owner = "assistant_owner_image"
    conversation = AssistantService(FakeClient()).create_conversation(owner_id=owner)
    image = Image.new("RGB", (1800, 900), "white")
    encoded = BytesIO()
    image.save(encoded, format="PNG")
    attachment = AssistantAttachmentService().upload(
        owner_id=owner, conversation_id=conversation["conversation_id"],
        files=[("diagram.png", encoded.getvalue())],
    )[0]
    AssistantAttachmentService()._set_ready(attachment["attachment_id"])
    client = FakeClient(["O diagrama contém informação visual [D1 p.1]."])
    service = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]

    events = await _collect(service, owner_id=owner, conversation_id=conversation["conversation_id"],
                             content="Descreva a imagem", request_id="req_image",
                             attachment_ids=[attachment["attachment_id"]])

    message = client.calls[0][-1]
    assert len(message["images"]) == 1
    assert "[D1 p.1]" in message["content"]
    assert message["images"][0] not in message["content"]
    raw = __import__("base64").b64decode(message["images"][0])
    with Image.open(BytesIO(raw)) as sent:
        assert max(sent.size) <= 1536
    done = next(event for event in events if event["type"] == "done")
    assert done["citations"][0]["marker"] == "[D1 p.1]"


@pytest.mark.asyncio
async def test_attachment_image_forwarding_can_be_disabled(monkeypatch):
    from io import BytesIO
    from PIL import Image

    from assistant.attachments import AssistantAttachmentService

    monkeypatch.setattr(settings, "assistant_enabled", True)
    monkeypatch.setattr(settings, "assistant_send_images", False, raising=False)
    owner = "assistant_owner_image_disabled"
    conversation = AssistantService(FakeClient()).create_conversation(owner_id=owner)
    encoded = BytesIO()
    Image.new("RGB", (20, 20), "white").save(encoded, format="PNG")
    attachment = AssistantAttachmentService().upload(
        owner_id=owner, conversation_id=conversation["conversation_id"],
        files=[("diagram.png", encoded.getvalue())],
    )[0]
    AssistantAttachmentService()._set_ready(attachment["attachment_id"])
    client = FakeClient(["Resposta baseada no OCR."])
    service = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]

    await _collect(service, owner_id=owner, conversation_id=conversation["conversation_id"],
                   content="Descreva a imagem", request_id="req_image_disabled",
                   attachment_ids=[attachment["attachment_id"]])

    assert "images" not in client.calls[0][-1]


def test_attachment_image_loader_caps_at_four_and_checks_owner():
    from io import BytesIO
    from PIL import Image

    from assistant.attachments import AssistantAttachmentService

    owner = "assistant_owner_image_cap"
    conversation = AssistantService(FakeClient()).create_conversation(owner_id=owner)
    files = []
    for index in range(5):
        encoded = BytesIO()
        Image.new("RGB", (8, 8), (index, 0, 0)).save(encoded, format="PNG")
        files.append((f"diagram-{index}.png", encoded.getvalue()))
    attachments = AssistantAttachmentService().upload(
        owner_id=owner, conversation_id=conversation["conversation_id"],
        files=files,
    )
    attachment_service = AssistantAttachmentService()
    for item in attachments:
        attachment_service._set_ready(item["attachment_id"])
    service = AssistantService(FakeClient())
    ids = [item["attachment_id"] for item in attachments]

    assert len(service._load_attachment_images(owner, conversation["conversation_id"], ids)) == 4
    assert service._load_attachment_images("another-owner", conversation["conversation_id"], ids) == []


@pytest.mark.asyncio
async def test_abstains_when_no_source(monkeypatch):
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_empty"
    service = AssistantService(FakeClient())  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner)
    events = await _collect(
        service,
        owner_id=owner,
        conversation_id=conversation["conversation_id"],
        content="Pergunta sem documento",
        request_id="req_empty",
    )
    done = next(item for item in events if item["type"] == "done")
    assert done["abstained"] is True
    assert done["citations"] == []


@pytest.mark.asyncio
async def test_disabled_assistant_returns_explicit_error(monkeypatch):
    monkeypatch.setattr(settings, "assistant_enabled", False)
    owner = "assistant_owner_off"
    service = AssistantService(FakeClient())  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner)
    events = await _collect(
        service,
        owner_id=owner,
        conversation_id=conversation["conversation_id"],
        content="Olá",
        request_id="req_off",
    )
    error = next(item for item in events if item["type"] == "error")
    assert error["code"] == "MODEL_DISABLED"


@pytest.mark.asyncio
async def test_generation_failure_is_recoverable(monkeypatch):
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_fail"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    service = _use_text_plan(AssistantService(FailingClient()))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    events = await _collect(
        service,
        owner_id=owner,
        conversation_id=conversation["conversation_id"],
        content="Fonte?",
        request_id="req_fail",
    )
    error = next(item for item in events if item["type"] == "error")
    assert error["code"] == "MODEL_TIMEOUT"


@pytest.mark.asyncio
async def test_replay_after_failed_then_completed_attempt_does_not_crash(monkeypatch):
    # AU2-13: a failed attempt followed by a completed one leaves two assistant
    # rows for the same request; the replay lookup must pick the completed one.
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_replay"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    service = _use_text_plan(AssistantService(FakeClient()))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    cid = conversation["conversation_id"]
    kwargs = {"owner_id": owner, "conversation_id": cid, "content": "Fonte?", "request_id": "req_retry"}

    await _collect(_use_text_plan(AssistantService(FailingClient())), **kwargs)  # type: ignore[arg-type]
    await _collect(_use_text_plan(AssistantService(FakeClient(["Resposta final [D1 p.1]."]))), **kwargs)  # type: ignore[arg-type]
    events = await _collect(_use_text_plan(AssistantService(FakeClient())), **kwargs)  # type: ignore[arg-type]

    done = next(item for item in events if item["type"] == "done")
    assert done["replayed"] is True
    assert "Resposta final" in done["content"]
    stored = service.get_conversation(owner, cid)
    user_rows = [message for message in stored["messages"] if message["role"] == "user"]
    assert len(user_rows) == 1


@pytest.mark.asyncio
async def test_request_id_cannot_be_reused_for_different_payload(monkeypatch):
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_request_id_conflict"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    service = _use_text_plan(AssistantService(FakeClient()))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    cid = conversation["conversation_id"]
    await _collect(
        service, owner_id=owner, conversation_id=cid, content="Pergunta A?\r\n",
        request_id="req_stable", attachment_ids=["att_a"],
    )

    replay = await _collect(
        service, owner_id=owner, conversation_id=cid, content="Pergunta A?\n",
        request_id="req_stable", attachment_ids=["att_a"],
    )
    assert next(item for item in replay if item["type"] == "done")["replayed"] is True
    events = await _collect(
        service, owner_id=owner, conversation_id=cid, content="Pergunta A?\n",
        request_id="req_stable", attachment_ids=["att_b"],
    )

    error = next(item for item in events if item["type"] == "error")
    assert error["code"] == "IDEMPOTENCY_KEY_REUSED"
    stored = service.get_conversation(owner, cid)
    user_rows = [message for message in stored["messages"] if message["role"] == "user"]
    assert [message["content"] for message in user_rows] == ["Pergunta A?\r\n"]


@pytest.mark.asyncio
async def test_concurrent_same_request_creates_one_user_and_one_completed_assistant(monkeypatch):
    import asyncio

    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_concurrent_request"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    client = FakeClient(["Resposta única [D1 p.1]."])
    service = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    kwargs = {
        "owner_id": owner,
        "conversation_id": conversation["conversation_id"],
        "content": "Pergunta simultânea?",
        "request_id": "req_concurrent_once",
    }

    first, second = await asyncio.gather(_collect(service, **kwargs), _collect(service, **kwargs))

    stored = service.get_conversation(owner, conversation["conversation_id"])
    users = [message for message in stored["messages"] if message["role"] == "user"]
    completed = [
        message for message in stored["messages"]
        if message["role"] == "assistant" and message["status"] == "completed"
    ]
    assert len(users) == 1
    assert len(completed) == 1
    assert len(client.calls) == 1
    assert sum(
        bool(next(item for item in events if item["type"] == "done").get("replayed"))
        for events in (first, second)
    ) == 1


@pytest.mark.asyncio
async def test_separate_instances_claim_same_request_once_in_shared_database(monkeypatch):
    """The DB claim must serialize workers that do not share _REQUEST_LOCKS."""
    import asyncio

    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_cross_instance"
    collection_id = _seed(owner, "Fonte suficiente para responder.")

    class SlowFakeClient(FakeClient):
        async def chat_stream(self, messages, *, model=None, options=None):
            self.calls.append(messages)
            await asyncio.sleep(0.1)
            yield {"message": {"content": "Resposta única [D1 p.1]."}, "done": False}
            yield {"message": {"content": ""}, "done": True}

    client = SlowFakeClient()
    service_a = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    service_b = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    conversation = service_a.create_conversation(owner_id=owner, collection_id=collection_id)
    kwargs = {
        "owner_id": owner,
        "conversation_id": conversation["conversation_id"],
        "content": "Pergunta simultânea entre workers?",
        "request_id": "req_cross_instance_once",
    }

    # Calling the worker body directly models separate processes, where the
    # module-level asyncio lock is not shared, while both use the same DB.
    async def collect_worker(service):
        return [event async for event in service._stream_reply(**kwargs)]

    first, second = await asyncio.gather(collect_worker(service_a), collect_worker(service_b))

    stored = service_a.get_conversation(owner, conversation["conversation_id"])
    users = [message for message in stored["messages"] if message["role"] == "user"]
    completed = [
        message for message in stored["messages"]
        if message["role"] == "assistant" and message["status"] == "completed"
    ]
    assert len(users) == 1
    assert len(completed) == 1
    assert len(client.calls) == 1
    assert sum(
        any(event["type"] == "error" and event["code"] == "REQUEST_IN_PROGRESS" for event in events)
        for events in (first, second)
    ) == 1


@pytest.mark.asyncio
async def test_expired_claim_takeover_fences_late_worker_completion(monkeypatch):
    import asyncio
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import select, update

    from models.db import AssistantRequestClaimRow, get_session_factory

    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_expired_claim"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    started = asyncio.Event()
    release = asyncio.Event()

    class LateFakeClient(FakeClient):
        async def chat_stream(self, messages, *, model=None, options=None):
            self.calls.append(messages)
            started.set()
            await release.wait()
            yield {"message": {"content": "Resposta tardia [D1 p.1]."}, "done": False}
            yield {"message": {"content": ""}, "done": True}

    stale_client = LateFakeClient()
    current_client = FakeClient(["Resposta do claim atual [D1 p.1]."])
    stale_service = _use_text_plan(AssistantService(stale_client))  # type: ignore[arg-type]
    current_service = _use_text_plan(AssistantService(current_client))  # type: ignore[arg-type]
    conversation = stale_service.create_conversation(owner_id=owner, collection_id=collection_id)
    kwargs = {
        "owner_id": owner,
        "conversation_id": conversation["conversation_id"],
        "content": "Pergunta após lease expirar?",
        "request_id": "req_expired_takeover",
    }

    async def collect_worker(service):
        return [event async for event in service._stream_reply(**kwargs)]

    stale_task = asyncio.create_task(collect_worker(stale_service))
    await asyncio.wait_for(started.wait(), timeout=2)
    session = get_session_factory()()
    try:
        session.execute(
            update(AssistantRequestClaimRow)
            .where(
                AssistantRequestClaimRow.conversation_id == conversation["conversation_id"],
                AssistantRequestClaimRow.request_id == kwargs["request_id"],
            )
            .values(lease_until=datetime.now(UTC) - timedelta(seconds=5))
        )
        session.commit()
    finally:
        session.close()

    takeover_events = await collect_worker(current_service)
    release.set()
    stale_events = await stale_task

    stored = current_service.get_conversation(owner, conversation["conversation_id"])
    completed = [
        message for message in stored["messages"]
        if message["role"] == "assistant" and message["status"] == "completed"
    ]
    assert next(event for event in takeover_events if event["type"] == "done")["content"] == (
        "Resposta do claim atual [D1 p.1]."
    )
    assert any(
        event["type"] == "error" and event["code"] == "REQUEST_SUPERSEDED"
        for event in stale_events
    )
    assert len(completed) == 1
    assert completed[0]["content"] == "Resposta do claim atual [D1 p.1]."
    session = get_session_factory()()
    try:
        claim = session.get(
            AssistantRequestClaimRow,
            session.execute(
                select(AssistantRequestClaimRow.id).where(
                    AssistantRequestClaimRow.conversation_id == conversation["conversation_id"],
                    AssistantRequestClaimRow.request_id == kwargs["request_id"],
                )
            ).scalar_one(),
        )
        assert claim.attempt == 2
        assert claim.status == "completed"
    finally:
        session.close()


@pytest.mark.asyncio
async def test_request_heartbeat_prevents_takeover_during_slow_generation(monkeypatch):
    import asyncio
    import threading

    import assistant.service as assistant_service_module

    monkeypatch.setattr(settings, "assistant_enabled", True)
    monkeypatch.setattr(assistant_service_module, "_REQUEST_CLAIM_LEASE_SECONDS", 1.0)
    monkeypatch.setattr(assistant_service_module, "_REQUEST_CLAIM_HEARTBEAT_SECONDS", 0.1)
    owner = "assistant_owner_heartbeat"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    started = asyncio.Event()
    release_generation = asyncio.Event()
    heartbeat_renewed = threading.Event()

    class SlowFakeClient(FakeClient):
        async def chat_stream(self, messages, *, model=None, options=None):
            self.calls.append(messages)
            started.set()
            await release_generation.wait()
            yield {"message": {"content": "Resposta após heartbeat [D1 p.1]."}, "done": False}
            yield {"message": {"content": ""}, "done": True}

    client = SlowFakeClient()
    service_a = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    service_b = _use_text_plan(AssistantService(client))  # type: ignore[arg-type]
    renew_claim = service_a._renew_claim_lease

    def track_heartbeat(conversation_id, request_id, claim_attempt):
        renewed = renew_claim(conversation_id, request_id, claim_attempt)
        if renewed:
            heartbeat_renewed.set()
        return renewed

    monkeypatch.setattr(service_a, "_renew_claim_lease", track_heartbeat)
    conversation = service_a.create_conversation(owner_id=owner, collection_id=collection_id)
    kwargs = {
        "owner_id": owner,
        "conversation_id": conversation["conversation_id"],
        "content": "Pergunta com geração demorada?",
        "request_id": "req_heartbeat",
    }

    async def collect_worker(service):
        return [event async for event in service._stream_reply(**kwargs)]

    first_task = asyncio.create_task(collect_worker(service_a))
    await asyncio.wait_for(started.wait(), timeout=2)
    assert await asyncio.to_thread(heartbeat_renewed.wait, 3), "the active claim was never renewed"
    try:
        second = await collect_worker(service_b)
    finally:
        release_generation.set()
    first = await first_task

    assert len(client.calls) == 1
    assert any(event.get("code") == "REQUEST_IN_PROGRESS" for event in second)
    assert next(event for event in first if event["type"] == "done")["content"].startswith("Resposta após")


@pytest.mark.asyncio
async def test_client_disconnect_persists_reply_as_cancelled(monkeypatch):
    # AU2-14: closing the stream while it is suspended at a yield must still
    # persist the assistant row (status cancelled) instead of leaving it pending.
    monkeypatch.setattr(settings, "assistant_enabled", True)
    owner = "assistant_owner_disconnect"
    collection_id = _seed(owner, "Fonte suficiente para responder.")
    service = _use_text_plan(AssistantService(FakeClient(["parte um ", "parte dois [D1 p.1]."])))  # type: ignore[arg-type]
    conversation = service.create_conversation(owner_id=owner, collection_id=collection_id)
    cid = conversation["conversation_id"]

    stream = service.stream_reply(
        owner_id=owner, conversation_id=cid, content="Fonte?", request_id="req_disconnect"
    )
    async for item in stream:
        if item["type"] == "delta":
            break
    await stream.aclose()

    stored = service.get_conversation(owner, cid)
    assistant_rows = [message for message in stored["messages"] if message["role"] == "assistant"]
    assert assistant_rows
    assert assistant_rows[-1]["status"] == "cancelled"


@pytest.mark.asyncio
async def test_transport_error_maps_to_model_unavailable(monkeypatch):
    # AU2-15: any httpx transport failure is a MODEL_UNAVAILABLE, not a crash.
    import httpx

    from assistant import ollama_client as module

    def handler(request):
        raise httpx.RemoteProtocolError("connection dropped by server")

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    client = module.OllamaClient(base_url="http://ollama.test", model="qwen3.5:4b")
    with pytest.raises(OllamaError) as info:
        async for _ in client.chat_stream([{"role": "user", "content": "oi"}]):
            pass
    assert info.value.code == "MODEL_UNAVAILABLE"


@pytest.mark.asyncio
async def test_ollama_client_passes_image_field_in_chat_message(monkeypatch):
    import httpx

    from assistant import ollama_client as module

    captured = {}

    def handler(request):
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(200, content=b'{"message":{"content":"ok"},"done":true}\n')

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    image_payload = "cG5nLWJ5dGVz"
    client = module.OllamaClient(base_url="http://ollama.test", model="qwen3.5:9b-q4_K_M")
    async for _ in client.chat_stream([{"role": "user", "content": "Descreva", "images": [image_payload]}]):
        pass

    assert captured["messages"][-1]["images"] == [image_payload]
    assert captured["keep_alive"] == "0"
    assert "num_gpu" not in captured["options"]
    assert "num_batch" not in captured["options"]


@pytest.mark.asyncio
async def test_ollama_json_chat_unloads_model_after_response(monkeypatch):
    import httpx

    from assistant import ollama_client as module

    captured = {}

    def handler(request):
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(200, json={"message": {"content": '{"ok":true}'}, "done": True})

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    client = module.OllamaClient(base_url="http://ollama.test", model="qwen3.5:9b-q4_K_M")
    result = await client.chat_json([{"role": "user", "content": "extraia"}], {"type": "object"})

    assert result == {"ok": True}
    assert captured["keep_alive"] == "0"


@pytest.mark.asyncio
async def test_ollama_client_passes_configured_assistant_gpu_layer_cap(monkeypatch):
    import httpx

    from assistant import ollama_client as module

    captured = {}

    def handler(request):
        captured.update(__import__("json").loads(request.content))
        return httpx.Response(200, content=b'{"message":{"content":"ok"},"done":true}\n')

    real_async_client = httpx.AsyncClient
    monkeypatch.setattr(
        module.httpx,
        "AsyncClient",
        lambda **kwargs: real_async_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setattr(module.settings, "assistant_context_tokens", 4096)
    monkeypatch.setattr(module.settings, "assistant_num_gpu", 10)
    monkeypatch.setattr(module.settings, "assistant_num_batch", 128)
    client = module.OllamaClient(base_url="http://ollama.test", model="qwen3.5:9b-q4_K_M")
    async for _ in client.chat_stream([{"role": "user", "content": "Say OK"}]):
        pass

    assert captured["options"]["num_ctx"] == 4096
    assert captured["options"]["num_gpu"] == 10
    assert captured["options"]["num_batch"] == 128


@pytest.mark.asyncio
async def test_chat_route_forwards_requested_attachment_ids(monkeypatch):
    from api import knowledge_routes
    from api.schemas import ChatMessageRequest

    captured = {}

    class Service:
        async def stream_reply(self, **kwargs):
            captured.update(kwargs)
            yield {"type": "done", "content": "ok"}

    monkeypatch.setattr(knowledge_routes, "assistant", Service())
    body = ChatMessageRequest(content="Descreva", attachment_ids=["att_image_1"])
    response = knowledge_routes.build_chat_response(
        owner_id="owner", conversation_id="conversation", body=body
    )
    chunks = [chunk async for chunk in response.body_iterator]

    assert captured["attachment_ids"] == ["att_image_1"]
    assert chunks and b'"type": "done"' in chunks[0]


def test_model_status_requires_exact_tag_match(monkeypatch):
    # AU2-16: configured qwen3.5:4b is not available when only qwen3.5:9b is installed.
    from assistant.ollama_client import OllamaClient
    from assistant import ollama_client as module

    module._STATUS_CACHE.clear()

    client = OllamaClient(base_url="http://ollama.test", model="qwen3.5:4b")
    monkeypatch.setattr(client, "server_version", lambda: "0.5.1")
    monkeypatch.setattr(client, "list_models", lambda: [{"name": "qwen3.5:9b"}])
    assert client.model_status()["available"] is False

    monkeypatch.setattr(client, "list_models", lambda: [{"name": "qwen3.5:4b"}])
    module._STATUS_CACHE.clear()
    assert client.model_status()["available"] is True

    untagged = OllamaClient(base_url="http://ollama.test", model="qwen3.5")
    module._STATUS_CACHE.clear()
    monkeypatch.setattr(untagged, "server_version", lambda: "0.5.1")
    monkeypatch.setattr(untagged, "list_models", lambda: [{"name": "qwen3.5:latest"}])
    assert untagged.model_status()["available"] is True


def test_citation_parser_accepts_model_spacing_inside_marker():
    service = AssistantService(FakeClient())  # type: ignore[arg-type]
    from assistant.context_builder import build_documents

    documents = build_documents([{"name": "scan.png", "pages": {1: "TOTAL: 42"}}])
    citations = service._cited(documents, "Valor 42 [ D1 p.1 ].")

    assert citations and citations[0]["marker"] == "[D1 p.1]"
