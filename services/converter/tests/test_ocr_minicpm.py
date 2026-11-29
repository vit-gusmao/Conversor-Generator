"""P1-T5 — MiniCPM-OCR client and parsers (no network)."""

from __future__ import annotations

import base64
import json

import pytest

from engine.ocr import minicpm as minicpm_module
from engine.ocr.minicpm import MiniCpmOcrClient, OcrUnavailable, VlmError
from engine.ocr.vlm_parsers import (
    normalize_table,
    parse_html_table,
    parse_markdown_table,
    strip_code_fence,
    strip_think,
)


class _Response:
    def __init__(self, status_code=200, body=None):
        self.status_code = status_code
        self._body = body or {}

    def json(self):
        return self._body


class _FakePoster:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls: list[dict] = []

    def __call__(self, url, *, json=None, timeout=None, **kwargs):
        self.calls.append({"url": url, "payload": json})
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


MODEL = "openbmb/minicpm-ocr1.0:f16"


def _chat_body(text, prompt_eval=10, eval_count=42):
    return {
        "message": {"role": "assistant", "content": text},
        "prompt_eval_count": prompt_eval,
        "eval_count": eval_count,
    }


def test_payload_matches_d13_contract():
    poster = _FakePoster([_Response(200, _chat_body("Nome: José"))])
    client = MiniCpmOcrClient(
        base_url="http://127.0.0.1:11434",
        model=MODEL,
        poster=poster,
        getter=lambda url, **kw: _Response(200, {"capabilities": []}),
    )
    png = b"\x89PNG fake"
    result = client.recognize(png, kind="text")

    payload = poster.calls[0]["payload"]
    assert payload["model"] == MODEL
    assert payload["stream"] is False
    assert payload["keep_alive"] == "30m"
    options = payload["options"]
    assert options["temperature"] == 0
    assert options["num_ctx"] == 8192
    assert options["num_predict"] == 4096
    message = payload["messages"][0]
    assert message["content"] == "Text Recognition:"
    assert base64.b64decode(message["images"][0]) == png
    assert result.text == "Nome: José"
    assert result.eval_count == 42


def test_think_false_only_with_capability():
    poster = _FakePoster([_Response(200, _chat_body("ok"))])
    client = MiniCpmOcrClient(
        poster=poster, getter=lambda url, **kw: _Response(200, {"capabilities": ["thinking"]})
    )
    client.recognize(b"x")
    assert poster.calls[0]["payload"]["think"] is False

    poster2 = _FakePoster([_Response(200, _chat_body("ok"))])
    client2 = MiniCpmOcrClient(
        poster=poster2, getter=lambda url, **kw: _Response(200, {"capabilities": []})
    )
    client2.recognize(b"x")
    assert "think" not in poster2.calls[0]["payload"]


def test_retry_once_on_transport_then_unavailable():
    poster = _FakePoster([ConnectionError("conn refused"), ConnectionError("again")])
    client = MiniCpmOcrClient(poster=poster, getter=lambda url, **kw: _Response(200, {}))
    with pytest.raises(OcrUnavailable):
        client.recognize(b"x")
    assert len(poster.calls) == 2


def test_timeout_is_vlm_error_not_retry():
    poster = _FakePoster([TimeoutError("request timed out")])
    client = MiniCpmOcrClient(poster=poster, getter=lambda url, **kw: _Response(200, {}))
    with pytest.raises(VlmError):
        client.recognize(b"x")
    assert len(poster.calls) == 1


def test_http_5xx_and_empty_are_vlm_errors():
    client = MiniCpmOcrClient(
        poster=_FakePoster([_Response(503, {"error": "boom"})]),
        getter=lambda url, **kw: _Response(200, {}),
    )
    with pytest.raises(VlmError):
        client.recognize(b"x")

    client2 = MiniCpmOcrClient(
        poster=_FakePoster([_Response(200, _chat_body(""))]),
        getter=lambda url, **kw: _Response(200, {}),
    )
    with pytest.raises(VlmError):
        client2.recognize(b"x")


def test_404_is_unavailable():
    client = MiniCpmOcrClient(
        poster=_FakePoster([_Response(404, {"error": "model not found"})]),
        getter=lambda url, **kw: _Response(404, {}),
    )
    with pytest.raises(OcrUnavailable):
        client.recognize(b"x")


def test_think_and_fence_removed():
    raw = "<think>let me see</think>```html\n<table><tr><td>A</td></tr></table>\n```"
    cleaned = strip_code_fence(strip_think(raw))
    assert "<think>" not in cleaned
    assert "```" not in cleaned
    assert "<table>" in cleaned


def test_html_and_markdown_tables():
    html = "<table><tr><td>Nome</td><td>CPF</td></tr><tr><td>José</td><td>123</td></tr></table>"
    rows = parse_html_table(html)
    assert rows[0] == ["Nome", "CPF"]
    grid = normalize_table(rows)
    assert grid.n_rows == 2 and grid.n_cols == 2

    md = "| Item | Qtd |\n| --- | --- |\n| 01 | 8 |\n"
    md_rows = parse_markdown_table(md)
    assert md_rows == [["Item", "Qtd"], ["01", "8"]]


def test_model_present_uses_namespace():
    poster = _FakePoster([])
    getter_payload = {
        "models": [{"name": "openbmb/minicpm-ocr1.0:f16"}, {"name": "qwen3.5:9b-q4_K_M"}]
    }
    client = MiniCpmOcrClient(
        poster=poster, getter=lambda url, **kw: _Response(200, getter_payload)
    )
    assert client.model_present() is True

    client2 = MiniCpmOcrClient(
        poster=poster,
        getter=lambda url, **kw: _Response(200, {"models": [{"name": "minicpm-ocr1.0:f16"}]}),
    )
    # The namespaced tag must not match a bare tag (P1-T5).
    assert client2.model_present() is False


def test_probe_service_cached(monkeypatch):
    minicpm_module._PROBE_CACHE.clear()
    poster = _FakePoster([])
    getter_payload = {"models": [{"name": MODEL}]}
    client_calls = {"n": 0}

    def getter(url, **kw):
        client_calls["n"] += 1
        return _Response(200, getter_payload)

    client = MiniCpmOcrClient(poster=poster, getter=getter)
    monkeypatch.setattr(minicpm_module, "MiniCpmOcrClient", lambda **kwargs: client)
    assert minicpm_module.probe_service(cache_seconds=60) is True
    assert minicpm_module.probe_service(cache_seconds=60) is True
    assert client_calls["n"] == 1
