"""Ollama model tag comparison shared by the assistant, OCR and diagnostics.

Ollama reports every model with a tag (``name:tag``) and treats a bare name as
``name:latest``.  Matching compares the full tag INCLUDING the namespace
(plano 01/P1-T5): ``openbmb/minicpm-ocr1.0:f16`` only exists under the
``openbmb/`` namespace, and ``qwen3.5:4b`` is not installed just because
``qwen3.5:9b`` is.
"""

from __future__ import annotations


def normalize_model_tag(name: str | None) -> str:
    cleaned = (name or "").strip().lower()
    if not cleaned:
        return ""
    # Keep the namespace; only the final segment may gain an implicit :latest.
    namespace, _, last_segment = cleaned.rpartition("/")
    if ":" not in last_segment:
        last_segment = f"{last_segment}:latest"
    return f"{namespace}/{last_segment}" if namespace else last_segment


def model_tag_matches(installed: str | None, wanted: str | None) -> bool:
    current = normalize_model_tag(installed)
    return bool(current) and current == normalize_model_tag(wanted)


__all__ = ["model_tag_matches", "normalize_model_tag"]
