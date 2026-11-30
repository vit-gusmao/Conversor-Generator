"""P1-T5 — MiniCPM-OCR client and parsers (no network)."""

from __future__ import annotations

import base64
import json

import pytest

from engine.ocr import minicpm as minicpm_module
from engine.ocr.minicpm import MiniCpmOcrClient, OcrUnavailable, VlmError
from engine.ocr.minicpm import VlmResult
from engine.ocr.vlm_parsers import (
    normalize_table,
    parse_html_table,
    parse_markdown_table,
    parse_otsl_table,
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


def test_show_probe_posts_model_in_json_body():
    calls = []

    def poster(url, *, json=None, timeout=None, **kwargs):
        calls.append((url, json))
        return _Response(200, {"capabilities": []})

    client = MiniCpmOcrClient(
        base_url="http://127.0.0.1:11434", model=MODEL, show_poster=poster,
    )
    assert client._show() == {"capabilities": []}
    assert calls == [("http://127.0.0.1:11434/api/show", {"model": MODEL})]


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
    assert payload["keep_alive"] == "0"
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


def test_http_400_exposes_bounded_service_error_without_request_payload():
    service_error = "image dimensions exceed maximum allowed 10000x10000 " + ("diagnostic " * 80)
    poster = _FakePoster(
        [_Response(400, {"error": service_error})]
    )
    client = MiniCpmOcrClient(
        poster=poster,
        getter=lambda url, **kw: _Response(200, {"capabilities": []}),
    )

    with pytest.raises(VlmError, match="OCR HTTP 400: image dimensions exceed maximum") as exc:
        client.recognize(b"private-image-bytes", kind="text")

    # Error details are useful for diagnosis, but the request image/prompt must
    # never be included in this exception or its logs.
    assert "private-image-bytes" not in str(poster.calls)
    assert "private-image-bytes" not in str(exc.value)
    assert len(str(exc.value)) < 330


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


def test_otsl_table_and_form_rows_are_parsed_without_private_evidence():
    raw = (
        "<otsl><fcel>Comprovante de EPI<lcel><lcel><nl>"
        "<fcel>Nome<fcel>Maria Exemplo<fcel>RE<fcel>1234<lcel><lcel><nl>"
        "<fcel>Data<fcel>Equipamento<fcel>Qtde<fcel>CA<fcel>Validade<fcel>Assinatura<nl>"
        "<fcel>15/05/2023<fcel>Botina de couro<fcel>1<fcel>33519<fcel>08/08/2023<ecel><nl></otsl>"
    )
    rows = parse_otsl_table(raw)
    assert rows == [
        ["Comprovante de EPI", "", ""],
        ["Nome", "Maria Exemplo", "RE", "1234", "", ""],
        ["Data", "Equipamento", "Qtde", "CA", "Validade", "Assinatura"],
        ["15/05/2023", "Botina de couro", "1", "33519", "08/08/2023", ""],
    ]
    client = MiniCpmOcrClient()
    result = VlmResult(text=raw, raw=raw, duration_ms=0, prompt_eval_count=0, eval_count=0)
    assert client.lines_of(result) == [
        "Comprovante de EPI",
        "Nome: Maria Exemplo RE: 1234",
        "Data: 15/05/2023 Equipamento: Botina de couro Qtde: 1 CA: 33519 Validade: 08/08/2023",
    ]
    grid = client.table_of(result)
    assert grid is not None
    assert [[cell.text for cell in row] for row in grid.rows] == [
        ["Data", "Equipamento", "Qtde", "CA", "Validade", "Assinatura"],
        ["15/05/2023", "Botina de couro", "1", "33519", "08/08/2023", ""],
    ]


def test_otsl_disk_cache_rehydrates_structured_rows(tmp_path):
    import json

    from engine.hybrid.vlm_cache import VlmCache

    key = "a" * 64
    raw = (
        "<otsl><fcel>Nome<fcel>Maria Exemplo<fcel>RE<fcel>1234<nl>"
        "<fcel>Data<fcel>Equipamento<fcel>Qtde<fcel>CA<nl>"
        "<fcel>15/05/2023<fcel>Botina de couro<fcel>1<fcel>33519<nl></otsl>"
    )
    (tmp_path / f"{key}.json").write_text(
        json.dumps(
            {
                "region_id": "r1",
                "raw_text": raw,
                "lines": [raw],
                "model": "test",
            }
        ),
        encoding="utf-8",
    )
    result = VlmCache(tmp_path).get(key)
    assert result is not None
    assert result.structured_rows
    assert result.lines == ["Nome: Maria Exemplo RE: 1234", "Data: 15/05/2023 Equipamento: Botina de couro Qtde: 1 CA: 33519"]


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
