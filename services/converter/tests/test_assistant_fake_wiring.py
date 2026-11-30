from __future__ import annotations

import pytest

from assistant.ollama_client import OllamaClient
from assistant.service import AssistantService
from config import settings
from llm.fakes import FakeQwenClient


def test_assistant_service_selects_fake_only_when_fake_mode_is_enabled(monkeypatch):
    monkeypatch.setattr(settings, "ollama_fake", True)
    assert isinstance(AssistantService().client, FakeQwenClient)

    monkeypatch.setattr(settings, "ollama_fake", False)
    assert isinstance(AssistantService().client, OllamaClient)


@pytest.mark.asyncio
async def test_fake_assistant_exposes_async_service_protocol():
    client = FakeQwenClient()
    assert client.model_status()["available"] is True

    chunks = [chunk async for chunk in client.chat_stream_async([{"role": "user", "content": "Pergunta E2E"}])]
    assert chunks[-1]["done"] is True
    assert "Pergunta E2E" in "".join(chunk["message"]["content"] for chunk in chunks)

    mapped = await client.chat_json_async([{"role": "user", "content": "extraia trechos"}])
    assert mapped["relevante"] is True
