import pytest

from assistant.context_builder import build_documents
from assistant.window_reader import read_windows
from llm.coordinator import ModelCoordinator


class FakeClient:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def chat_json(self, messages, schema):
        self.calls.append(messages)
        return self.outputs.pop(0)


@pytest.mark.asyncio
async def test_map_discards_quotes_not_found_literally():
    client = FakeClient([{"relevante": True, "trechos": [
        {"doc": "D1", "pagina": 1, "texto": "valor é 42"},
        {"doc": "D1", "pagina": 1, "texto": "valor é 99"},
    ]}])
    docs = build_documents([{"name": "a.txt", "pages": {1: "O valor é 42 reais."}}])
    quotes = await read_windows(client, docs, "qual valor?", coordinator=ModelCoordinator(), model="qwen")
    assert quotes == [{"doc": "D1", "pagina": 1, "texto": "valor é 42"}]


@pytest.mark.asyncio
async def test_map_retries_invalid_payload_then_uses_valid_payload():
    client = FakeClient(["invalid", {"relevante": True, "trechos": [
        {"doc": "D1", "pagina": 1, "texto": "Base factual."}]}])
    docs = build_documents([{"pages": {1: "Base factual."}}])
    quotes = await read_windows(client, docs, "pergunta", coordinator=ModelCoordinator(), model="qwen")
    assert len(client.calls) == 2
    assert quotes[0]["texto"] == "Base factual."
