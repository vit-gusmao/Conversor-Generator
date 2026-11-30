"""Deterministic fake Ollama clients for tests and e2e (P6-D4/D9).

Enabled by `OLLAMA_FAKE=1` (development and tests only; the packaged desktop
refuses it). The fakes answer the SAME task prompts as the real clients with
deterministic content derived from the input, so the whole hybrid pipeline and
the assistant run end-to-end without Ollama.
"""

from __future__ import annotations

import hashlib
import asyncio
from dataclasses import dataclass


class FakeModelDisabled(RuntimeError):
    """OLLAMA_FAKE outside development/tests or on packaged builds."""


def ensure_fake_allowed() -> None:
    """The fake mode must never run in a packaged production build."""
    from config import settings

    if not settings.ollama_fake:
        return
    if getattr(settings, "packaged_runtime", False):
        raise FakeModelDisabled("OLLAMA_FAKE não é permitido no runtime empacotado")


@dataclass(frozen=True)
class FakeVlmResult:
    text: str
    raw: str
    duration_ms: int
    prompt_eval_count: int
    eval_count: int


class FakeMiniCpmClient:
    """Same surface as `MiniCpmOcrClient` (recognize/lines_of/table_of)."""

    model = "openbmb/minicpm-ocr1.0:f16"

    def __init__(self, **kwargs) -> None:
        ensure_fake_allowed()
        #: optional fixed transcript for prompt-driven tests
        self.transcript: list[tuple[str, str]] = []

    # Same surface as the real client (P6-D4): the pipeline calls these.
    def lines_of(self, result) -> list[str]:
        return [line.strip() for line in result.text.splitlines() if line.strip()]

    def table_of(self, result):
        from engine.ocr.vlm_parsers import looks_like_markdown_table, normalize_table, parse_markdown_table

        if looks_like_markdown_table(result.raw):
            return normalize_table(parse_markdown_table(result.raw))
        return None

    def recognize(self, png: bytes, kind: str = "text") -> FakeVlmResult:
        digest = hashlib.sha256(png).hexdigest()[:8]
        if kind == "table":
            text = (
                "| Item | Qtd |\n| --- | --- |\n"
                "| 01 | 1 |\n| 02 | 2 |\n"
            )
        elif kind == "formula":
            text = "E = mc^2"
        else:
            text = f"[fake-ocr {digest}] Texto reconhecido da região"
        return FakeVlmResult(
            text=text,
            raw=text,
            duration_ms=3,
            prompt_eval_count=1,
            eval_count=len(text.split()),
        )

    def model_present(self) -> bool:
        return True


class FakeQwenClient:
    """Same surface as the assistant's OllamaClient chat/chat_stream/chat_json."""

    model = "qwen3.5:9b-q4_K_M"

    def __init__(self, **kwargs) -> None:
        ensure_fake_allowed()

    def model_status(self, model: str | None = None) -> dict:
        target = model or self.model
        return {
            "available": True,
            "server": "fake",
            "model": target,
            "digest": "fake",
            "size_bytes": 0,
            "installed_models": [target],
            "capabilities": {"vision": True, "thinking": False, "tools": True},
            "loaded": False,
        }

    def _answer(self, messages, images=None) -> str:
        last_user = ""
        for message in reversed(messages or []):
            if (message.get("role") or "user") == "user":
                last_user = str(message.get("content") or "")
                break
        marker = hashlib.sha256(last_user.encode("utf-8")).hexdigest()[:6]
        return (
            f"Resposta determinística (fake) para: {last_user[:120]} [D1 p.1] "
            f"ref:{marker}"
        )

    def chat(self, messages, *, images=None, **kwargs) -> dict:
        return {"message": {"role": "assistant", "content": self._answer(messages, images)}}

    def chat_stream(self, messages, *, images=None, **kwargs):
        content = self._answer(messages, images)
        for chunk in (content[i : i + 24] for i in range(0, len(content), 24)):
            yield {"message": {"role": "assistant", "content": chunk}, "done": False}
        yield {"message": {"role": "assistant", "content": ""}, "done": True}

    async def chat_stream_async(self, messages, *, images=None, **kwargs):
        """Async adapter used by the SSE service while retaining the sync test API."""
        for chunk in self.chat_stream(messages, images=images, **kwargs):
            await asyncio.sleep(0.02)
            yield chunk

    def chat_json(self, messages, schema=None, **kwargs) -> dict:
        question = ""
        for message in reversed(messages or []):
            if (message.get("role") or "user") == "user":
                question = str(message.get("content") or "")
                break
        return {"relevante": bool(question), "trechos": [{"doc": "D1", "pagina": 1, "texto": "trecho fake"}]}

    async def chat_json_async(self, messages, schema=None, **kwargs) -> dict:
        """Async adapter used by the window reader's deterministic E2E path."""
        await asyncio.sleep(0.3)
        return self.chat_json(messages, schema=schema, **kwargs)

    def model_present(self) -> bool:
        return True


def make_vlm_client(**kwargs):
    """Factory used by the hybrid processor and the fakes mode."""
    from config import settings

    if settings.ollama_fake:
        return FakeMiniCpmClient(**kwargs)
    from engine.ocr.minicpm import MiniCpmOcrClient

    return MiniCpmOcrClient(**kwargs)


def make_assistant_client(**kwargs):
    from config import settings

    if settings.ollama_fake:
        return FakeQwenClient(**kwargs)
    from assistant.ollama_client import OllamaClient

    return OllamaClient(**kwargs)
