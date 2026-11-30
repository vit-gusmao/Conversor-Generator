"""Local Ollama adapter for Qwen3.5 9B.

The client is deliberately small: cached status, streaming chat and schema chat.  It
never downloads a model as a side effect of opening a page, and it never
claims GPU usage from configuration — only measured responses are reported.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from config import settings
from models.model_tags import model_tag_matches

_STATUS_CACHE: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


class OllamaError(Exception):
    def __init__(self, code: str, message: str, *, detail: str | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.detail = detail


class OllamaClient:
    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout: float | None = None,
        model: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.assistant_base_url).rstrip("/")
        self.timeout = timeout or settings.assistant_timeout_seconds
        self.model = model or settings.assistant_model

    # -- status ------------------------------------------------------------
    def server_version(self) -> str | None:
        try:
            with httpx.Client(timeout=3.0) as client:
                response = client.get(f"{self.base_url}/api/version")
                response.raise_for_status()
                return str(response.json().get("version") or "unknown")
        except Exception:  # noqa: BLE001
            return None

    def list_models(self) -> list[dict[str, Any]]:
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.get(f"{self.base_url}/api/tags")
                response.raise_for_status()
                return list(response.json().get("models") or [])
        except Exception:  # noqa: BLE001
            return []

    def model_status(self, model: str | None = None) -> dict[str, Any]:
        target = model or self.model
        cache_key = (self.base_url, target)
        cached = _STATUS_CACHE.get(cache_key)
        if cached and time.monotonic() - cached[0] < 30:
            return dict(cached[1])
        models = self.list_models()
        match = next(
            (
                item
                for item in models
                if model_tag_matches(item.get("name"), target)
                or model_tag_matches(item.get("model"), target)
            ),
            None,
        )
        result = {
            "available": match is not None,
            "server": self.server_version(),
            "model": target,
            "digest": (match or {}).get("digest"),
            "size_bytes": (match or {}).get("size"),
            "modified_at": (match or {}).get("modified_at"),
            "installed_models": [item.get("name") for item in models][:20],
        }
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.post(f"{self.base_url}/api/show", json={"model": target})
                response.raise_for_status()
                show = response.json()
                details = " ".join(str(show.get(k, "")) for k in ("capabilities", "modelfile", "template")).lower()
                result["capabilities"] = {key: key in details for key in ("vision", "thinking", "tools")}
        except Exception:  # noqa: BLE001
            result["capabilities"] = {"vision": False, "thinking": False, "tools": False}
        try:
            with httpx.Client(timeout=5.0) as client:
                response = client.get(f"{self.base_url}/api/ps")
                response.raise_for_status()
                result["loaded"] = any(model_tag_matches(m.get("name"), target) for m in response.json().get("models", []))
        except Exception:  # noqa: BLE001
            result["loaded"] = False
        _STATUS_CACHE[cache_key] = (time.monotonic(), dict(result))
        return result

    # -- chat --------------------------------------------------------------
    async def chat_stream(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        options: dict[str, Any] | None = None,
    ) -> AsyncIterator[dict[str, Any]]:
        payload = {
            "model": model or self.model,
            "messages": messages,
            "stream": True,
            "keep_alive": settings.assistant_keep_alive,
            # Qwen3.5 emits a long `thinking` stream before the answer; with a
            # small output budget the answer content would be empty.
            "think": settings.assistant_thinking,
            "options": {
                "num_ctx": settings.assistant_context_tokens,
                "num_predict": settings.assistant_max_output_tokens,
                "temperature": settings.assistant_temperature,
                **(options or {}),
            },
        }
        if settings.assistant_num_gpu is not None:
            payload["options"]["num_gpu"] = settings.assistant_num_gpu
        if settings.assistant_num_batch is not None:
            payload["options"]["num_batch"] = settings.assistant_num_batch
        timeout = httpx.Timeout(self.timeout, connect=5.0)
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                async with client.stream(
                    "POST", f"{self.base_url}/api/chat", json=payload
                ) as response:
                    if response.status_code == 404:
                        raise OllamaError(
                            "MODEL_UNAVAILABLE",
                            f"O modelo {payload['model']} não está instalado no Ollama.",
                        )
                    if response.status_code >= 400:
                        body = (await response.aread()).decode("utf-8", errors="ignore")[:400]
                        raise OllamaError(
                            "MODEL_ERROR",
                            "O servidor local recusou a geração.",
                            detail=body,
                        )
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            event = json.loads(line)
                        except ValueError:
                            continue
                        yield event
                        if event.get("done"):
                            break
        except httpx.TimeoutException as exc:
            raise OllamaError("MODEL_TIMEOUT", "A geração excedeu o tempo limite.") from exc
        except httpx.ConnectError as exc:
            raise OllamaError(
                "MODEL_UNAVAILABLE",
                "O servidor local do modelo não está acessível.",
                detail=str(exc),
            ) from exc
        except httpx.HTTPError as exc:
            # Dropped or malformed connections (RemoteProtocolError, ReadError, ...).
            raise OllamaError(
                "MODEL_UNAVAILABLE",
                "A conexão com o servidor local do modelo foi interrompida.",
                detail=str(exc),
            ) from exc

    async def chat_json(self, messages: list[dict[str, str]], schema: dict[str, Any], *, model: str | None = None) -> dict[str, Any]:
        options = {"num_ctx": settings.assistant_context_tokens,
                   "num_predict": settings.assistant_max_output_tokens,
                   "temperature": settings.assistant_temperature}
        if settings.assistant_num_gpu is not None:
            options["num_gpu"] = settings.assistant_num_gpu
        if settings.assistant_num_batch is not None:
            options["num_batch"] = settings.assistant_num_batch
        payload = {"model": model or self.model, "messages": messages, "stream": False,
                   "format": schema, "keep_alive": settings.assistant_keep_alive,
                   "think": settings.assistant_thinking, "options": options}
        async with httpx.AsyncClient(timeout=httpx.Timeout(60.0, connect=5.0)) as client:
            response = await client.post(f"{self.base_url}/api/chat", json=payload)
            if response.status_code == 404:
                raise OllamaError(
                    "MODEL_UNAVAILABLE", f"O modelo {payload['model']} não está instalado.",
                )
            response.raise_for_status()
            message = response.json().get("message", {})
            content = message.get("content", "")
            return json.loads(content)


__all__ = ["OllamaClient", "OllamaError"]
