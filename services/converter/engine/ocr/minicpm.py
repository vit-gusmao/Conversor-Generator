"""MiniCPM-OCR client over Ollama `/api/chat` (plano 01/D13).

One client, three task prompts (`Text Recognition:`, `Table Recognition:`,
`Formula Recognition:`), deterministic options, and one retry on transport
hiccups. 404/connection-refused are availability failures, not errors. Every
call goes through the model coordinator (D14) at the caller's boundary.
"""

from __future__ import annotations

import base64
import logging
import time
from dataclasses import dataclass
from typing import Callable, Literal

from config import settings
from engine.ocr.vlm_parsers import (
    looks_like_html_table,
    looks_like_markdown_table,
    looks_like_otsl_table,
    normalize_table,
    otsl_data_table,
    otsl_text_lines,
    parse_html_table,
    parse_markdown_table,
    parse_otsl_table,
    parse_text_lines,
    strip_code_fence,
    strip_think,
)
from models.model_tags import model_tag_matches

logger = logging.getLogger(__name__)

PROMPTS: dict[str, str] = {
    "text": "Text Recognition:",
    "table": "Table Recognition:",
    "formula": "Formula Recognition:",
}


class OcrUnavailable(RuntimeError):
    """The OCR service or model cannot be reached — availability, not quality."""


class VlmError(RuntimeError):
    """The VLM answered with an error, timed out or produced nothing usable."""


@dataclass(frozen=True)
class VlmResult:
    text: str
    raw: str
    duration_ms: int
    prompt_eval_count: int
    eval_count: int


class MiniCpmOcrClient:
    """`/api/chat` client shaped for `openbmb/minicpm-ocr1.0:f16`."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
        num_ctx: int | None = None,
        num_predict: int | None = None,
        poster: Callable[..., object] | None = None,
        getter: Callable[..., object] | None = None,
        show_poster: Callable[..., object] | None = None,
    ) -> None:
        self.base_url = (base_url or settings.ocr_vlm_base_url).rstrip("/")
        self.model = model or settings.ocr_vlm_model
        self.timeout = timeout or settings.ocr_vlm_timeout_seconds
        self.num_ctx = num_ctx if num_ctx is not None else settings.ocr_vlm_num_ctx
        self.num_predict = num_predict if num_predict is not None else settings.ocr_vlm_num_predict
        self.keep_alive = settings.ocr_vlm_keep_alive
        self._poster = poster
        self._getter = getter
        # `getter` remains an injection alias for existing offline tests; the
        # Ollama endpoint itself is POST /api/show and receives JSON.
        self._show_poster = show_poster or getter

    # -- transport ---------------------------------------------------------
    def _post(self, path: str, payload: dict) -> object:
        import httpx

        poster = self._poster or httpx.post
        return poster(
            f"{self.base_url}{path}",
            json=payload,
            timeout=httpx.Timeout(self.timeout, connect=5.0),
        )

    def _show(self) -> dict:
        import httpx

        poster = self._show_poster or httpx.post
        response = poster(
            f"{self.base_url}/api/show",
            json={"model": self.model},
            timeout=httpx.Timeout(6.0, connect=2.0),
        )
        status = int(getattr(response, "status_code", 0))
        if status == 404:
            raise OcrUnavailable(f"modelo ausente: {self.model}")
        if status != 200:
            raise VlmError(f"/api/show HTTP {status}")
        return response.json() or {}

    def recognize(self, png: bytes, kind: Literal["text", "table", "formula"] = "text") -> VlmResult:
        """Run one recognition task; returns the cleaned text (D13)."""
        prompt = PROMPTS.get(kind, PROMPTS["text"])
        payload: dict[str, object] = {
            "model": self.model,
            "messages": [
                {
                    "role": "user",
                    "content": prompt,
                    "images": [base64.b64encode(png).decode("ascii")],
                }
            ],
            "stream": False,
            "keep_alive": self.keep_alive,
            "options": {
                "temperature": 0,
                "num_ctx": self.num_ctx,
                "num_predict": self.num_predict,
            },
        }
        # D13: think:false only when the model declares the `thinking` capability.
        try:
            show = self._show()
            capabilities = show.get("capabilities") or []
            if "thinking" in capabilities:
                payload["think"] = False
        except (OcrUnavailable, VlmError):
            raise
        except Exception:  # noqa: BLE001 - capability probe is best-effort
            pass

        started = time.monotonic()
        response = None
        for attempt in (1, 2):
            try:
                response = self._post("/api/chat", payload)
                break
            except Exception as exc:  # noqa: BLE001
                message = str(exc).lower()
                if "timed out" in message or "timeout" in message:
                    raise VlmError(f"timeout do OCR: {exc}") from exc
                if attempt == 1:
                    logger.warning("ocr retry após falha de transporte: %s", exc)
                    continue
                raise OcrUnavailable(f"serviço de OCR inalcançável: {exc}") from exc

        try:
            status = int(getattr(response, "status_code", 0))
            body = response.json()
        except Exception as exc:  # noqa: BLE001
            raise VlmError(f"resposta HTTP inválida do OCR: {exc}") from exc

        if status == 404:
            raise OcrUnavailable(f"modelo ausente: {self.model}")
        if status >= 500:
            raise VlmError(f"serviço de OCR com falha: HTTP {status}")
        if status != 200:
            # Ollama returns a useful structured error for request rejections
            # (for example image dimension/format limits). Keep only its
            # bounded `error` field; never serialize the request, which holds
            # base64 image data and may contain personal information.
            detail = body.get("error") if isinstance(body, dict) else None
            if detail:
                detail = " ".join(str(detail).split())[:300]
                raise VlmError(f"OCR HTTP {status}: {detail}")
            raise VlmError(f"OCR HTTP {status}")

        error = body.get("error") if isinstance(body, dict) else None
        if error:
            raise VlmError(f"erro do serviço de OCR: {error}")

        message = (body.get("message") or {}) if isinstance(body, dict) else {}
        raw = str(message.get("content") or "")
        text = strip_code_fence(strip_think(raw))
        if not text:
            raise VlmError("saída vazia do OCR")
        duration_ms = int((time.monotonic() - started) * 1000)
        return VlmResult(
            text=text,
            raw=raw,
            duration_ms=duration_ms,
            prompt_eval_count=int(body.get("prompt_eval_count") or 0),
            eval_count=int(body.get("eval_count") or 0),
        )

    # -- parsing helpers ---------------------------------------------------
    def lines_of(self, result: VlmResult) -> list[str]:
        if looks_like_otsl_table(result.raw):
            return otsl_text_lines(parse_otsl_table(result.raw))
        return parse_text_lines(result.text)

    def table_of(self, result: VlmResult):
        if looks_like_otsl_table(result.raw):
            return normalize_table(otsl_data_table(parse_otsl_table(result.raw)))
        if looks_like_html_table(result.raw):
            return normalize_table(parse_html_table(result.raw))
        if looks_like_markdown_table(result.raw):
            return normalize_table(parse_markdown_table(result.raw))
        return normalize_table(parse_markdown_table(result.text)) if looks_like_markdown_table(
            result.text
        ) else None

    def model_present(self) -> bool:
        """Exact namespace match against `/api/tags` (P1-T5)."""
        import httpx

        getter = self._getter or httpx.get
        try:
            response = getter(
                f"{self.base_url}/api/tags",
                timeout=httpx.Timeout(4.0, connect=2.0),
            )
            if int(getattr(response, "status_code", 0)) != 200:
                return False
            models = response.json().get("models", [])
        except Exception:  # noqa: BLE001
            return False
        for item in models:
            if model_tag_matches(str(item.get("name", "")), self.model):
                return True
        return False


_PROBE_CACHE: dict[str, tuple[float, bool]] = {}


def probe_service(
    host: str | None = None,
    port: int | None = None,
    model: str | None = None,
    *,
    cache_seconds: float = 60.0,
) -> bool:
    """Available = Ollama up AND the exact namespaced model present (D13)."""
    key = f"{host}:{port}:{model}"
    now = time.monotonic()
    cached = _PROBE_CACHE.get(key)
    if cached and now - cached[0] < cache_seconds:
        return cached[1]
    client = MiniCpmOcrClient(base_url=f"http://{host or settings.ocr_vlm_host}:{port or settings.ocr_vlm_port}", model=model)
    available = client.model_present()
    _PROBE_CACHE[key] = (now, available)
    return available
