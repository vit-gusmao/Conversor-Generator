import pytest

from assistant.context_budget import estimate_tokens, fit_messages
from assistant.context_builder import build_documents, page_windows
from assistant.service import AssistantService
from config import settings
from models.db import ChatMessageRow, get_session_factory


def test_page_documents_are_rendered_with_stable_ids_and_page_markers():
    docs = build_documents([{"name": "contrato.pdf", "pages": {1: "Valor 42", 2: "Prazo 30 dias"}}])
    assert "<documento id=\"D1\" nome=\"contrato.pdf\">" in docs[0].text
    assert "[D1 p.1]\nValor 42" in docs[0].text
    assert "[D1 p.2]\nPrazo 30 dias" in docs[0].text


def test_budget_trims_history_then_documents_to_explicit_input_limit():
    messages, included = fit_messages(
        system="s" * 30,
        history=[{"role": "user", "content": "h" * 300}],
        question="q" * 30,
        documents="d" * 900,
        context_tokens=100,
        output_tokens=20,
    )
    assert estimate_tokens(messages) <= 80
    assert included < 900
    assert messages[0]["content"] == "s" * 30


def test_pages_are_grouped_without_splitting_short_pages():
    docs = build_documents([{"name": "d.txt", "pages": {1: "A", 2: "B", 3: "C"}}])
    windows = page_windows(docs, max_tokens=20)
    assert len(windows) == 1
    assert "[D1 p.1]" in windows[0].text and "[D1 p.3]" in windows[0].text


class FakeChat:
    def __init__(self, answer="Resposta [D1 p.1].", map_result=None):
        self.prompts = []
        self.answer = answer
        self.map_result = map_result or {"relevante": True, "trechos": [
            {"doc": "D1", "pagina": 1, "texto": "Evidência literal."}]}
        self.map_calls = 0

    def model_status(self):
        return {"available": True}

    async def chat_json(self, messages, schema):
        self.prompts.append(messages)
        self.map_calls += 1
        return self.map_result

    async def chat_stream(self, messages):
        self.prompts.append(messages)
        yield {"message": {"content": self.answer}, "done": False}
        yield {"message": {"content": ""}, "done": True}


async def _run(service, owner, conversation, question):
    return [event async for event in service.stream_reply(owner_id=owner,
        conversation_id=conversation["conversation_id"], content=question, request_id="req-context")]


def _setup_service(monkeypatch, client, document):
    monkeypatch.setattr(settings, "assistant_enabled", True)
    monkeypatch.setattr(settings, "assistant_context_tokens", 32768)
    monkeypatch.setattr(settings, "assistant_max_output_tokens", 128)
    owner = "context_owner_" + str(id(client))
    service = AssistantService(client)
    conversation = service.create_conversation(owner_id=owner)
    service._load_documents = lambda *args: document
    return service, owner, conversation


@pytest.mark.asyncio
async def test_direct_context_includes_complete_document_and_question_once(monkeypatch):
    docs = build_documents([{"name": "doc.txt", "pages": {1: "Evidência literal."}}])
    client = FakeChat(map_result={"relevante": True, "trechos": [
        {"doc": "D1", "pagina": 1, "texto": "Fato comprovado."}]})
    service, owner, conversation = _setup_service(monkeypatch, client, docs)
    events = await _run(service, owner, conversation, "Qual evidência?")
    assert len(client.prompts) == 1
    prompt = client.prompts[0][-1]["content"]
    assert "Evidência literal." in prompt
    assert prompt.count("Qual evidência?") == 1
    assert next(e for e in events if e["type"] == "done")["citations"][0]["marker"] == "[D1 p.1]"


@pytest.mark.asyncio
async def test_history_uses_only_completed_messages(monkeypatch):
    docs = build_documents([{"pages": {1: "Evidência literal."}}])
    client = FakeChat()
    service, owner, conversation = _setup_service(monkeypatch, client, docs)
    session = get_session_factory()()
    try:
        session.add_all([
            ChatMessageRow(id="old_done_" + str(id(client)), conversation_id=conversation["conversation_id"],
                role="assistant", content="HISTORICO_OK", status="completed"),
            ChatMessageRow(id="old_failed_" + str(id(client)), conversation_id=conversation["conversation_id"],
                role="assistant", content="HISTORICO_FALHOU", status="cancelled"),
        ])
        session.commit()
    finally:
        session.close()
    await _run(service, owner, conversation, "pergunta atual")
    prompt = " ".join(item["content"] for item in client.prompts[0])
    assert "HISTORICO_OK" in prompt
    assert "HISTORICO_FALHOU" not in prompt


@pytest.mark.asyncio
async def test_large_context_maps_windows_then_reduces_verified_evidence(monkeypatch):
    huge = "Fato comprovado. " * 5000
    docs = build_documents([{"name": "doc.txt", "pages": {1: huge, 2: "outra página"}}])
    client = FakeChat(map_result={"relevante": True, "trechos": [
        {"doc": "D1", "pagina": 1, "texto": "Fato comprovado."}]})
    service, owner, conversation = _setup_service(monkeypatch, client, docs)
    monkeypatch.setattr(settings, "assistant_context_tokens", 500)
    monkeypatch.setattr(settings, "assistant_max_output_tokens", 100)
    await _run(service, owner, conversation, "Qual o fato?")
    assert client.map_calls > 1
    assert len(client.prompts) == client.map_calls + 1
    assert all(estimate_tokens(prompt) <= 400 for prompt in client.prompts)
    reduce_prompt = client.prompts[-1][-1]["content"]
    assert "Fato comprovado." in reduce_prompt
    assert huge not in reduce_prompt


@pytest.mark.asyncio
async def test_no_verified_quote_abstains(monkeypatch):
    docs = build_documents([{"pages": {1: "Documento sem relação."}}])
    client = FakeChat(map_result={"relevante": True, "trechos": [
        {"doc": "D1", "pagina": 1, "texto": "citação inventada"}]})
    service, owner, conversation = _setup_service(monkeypatch, client, docs)
    monkeypatch.setattr(settings, "assistant_context_tokens", 300)
    monkeypatch.setattr(settings, "assistant_max_output_tokens", 100)
    events = await _run(service, owner, conversation, "pergunta")
    assert next(e for e in events if e["type"] == "done")["abstained"] is True
