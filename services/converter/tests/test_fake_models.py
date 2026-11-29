"""P6-D4 — deterministic fake model clients."""

from __future__ import annotations

import pytest

from config import Settings, settings
from llm.fakes import (
    FakeMiniCpmClient,
    FakeModelDisabled,
    FakeQwenClient,
    ensure_fake_allowed,
)


def test_fake_clients_are_deterministic():
    first = FakeMiniCpmClient().recognize(b"same-bytes")
    second = FakeMiniCpmClient().recognize(b"same-bytes")
    assert first.text == second.text
    assert first.duration_ms == second.duration_ms

    client = FakeQwenClient()
    answer_a = client.chat([{"role": "user", "content": "Qual o CPF?"}])
    answer_b = client.chat([{"role": "user", "content": "Qual o CPF?"}])
    assert answer_a == answer_b
    assert "CPF" in answer_a["message"]["content"]

    chunks = list(client.chat_stream([{"role": "user", "content": "Qual o CPF?"}]))
    assert chunks[-1]["done"] is True
    joined = "".join(chunk["message"]["content"] for chunk in chunks)
    assert joined == answer_a["message"]["content"]


def test_map_json_shape_matches_schema():
    result = FakeQwenClient().chat_json([{"role": "user", "content": "extraia trechos"}])
    assert set(result) == {"relevante", "trechos"}
    for excerpt in result["trechos"]:
        assert set(excerpt) == {"doc", "pagina", "texto"}


def test_fake_flag_required(monkeypatch):
    # With the flag off the guard is a no-op and the factories hand out the
    # real clients (covered in test_factories_select_by_flag).
    monkeypatch.setattr(settings, "ollama_fake", False)
    ensure_fake_allowed()  # does not raise


def test_packaged_runtime_refuses_fake(monkeypatch):
    monkeypatch.setattr(settings, "ollama_fake", True)
    monkeypatch.setattr(settings, "packaged_runtime", True)
    with pytest.raises(FakeModelDisabled):
        ensure_fake_allowed()


def test_factories_select_by_flag(monkeypatch):
    from llm.fakes import make_assistant_client, make_vlm_client

    monkeypatch.setattr(settings, "ollama_fake", True)
    assert isinstance(make_vlm_client(), FakeMiniCpmClient)
    assert isinstance(make_assistant_client(), FakeQwenClient)

    monkeypatch.setattr(settings, "ollama_fake", False)
    from engine.ocr.minicpm import MiniCpmOcrClient

    assert isinstance(make_vlm_client(), MiniCpmOcrClient)
