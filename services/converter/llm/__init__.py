"""LLM coordination shared by the OCR and the assistant (plano 01/D14)."""

from __future__ import annotations

from llm.coordinator import (  # noqa: F401
    CHAT_PRIORITY,
    OCR_PRIORITY,
    ModelCoordinator,
    get_coordinator,
    reset_coordinator,
)
