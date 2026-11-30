"""Conservative character based token budgeting for assistant prompts."""
from __future__ import annotations

import math
from typing import Any


def estimate_tokens(value: str | list[dict[str, Any]]) -> int:
    text = value if isinstance(value, str) else "".join(str(m.get("content", "")) for m in value)
    return math.ceil(len(text) / 3.0)


def fit_messages(*, system: str, history: list[dict[str, str]], question: str,
                 documents: str, context_tokens: int, output_tokens: int,
                 token_ratio: float | None = None) -> tuple[list[dict[str, str]], int]:
    """Fit prompt input under num_ctx-num_predict; drop oldest history first."""
    ratio = max(1 / 3, min(float(token_ratio or (1 / 3)), 1.0))
    budget = max(0, context_tokens - output_tokens)
    estimate = lambda s: math.ceil(len(s) * ratio)
    fixed = estimate(system) + estimate(question)
    if fixed > budget:
        raise ValueError("O system prompt e a pergunta excedem o orçamento de contexto.")
    history_budget = min(int(context_tokens * 0.2), max(0, budget - fixed))
    kept: list[dict[str, str]] = []
    used = 0
    for item in reversed(history):
        content = str(item.get("content", ""))
        cost = estimate(content)
        if used + cost > history_budget:
            room = max(0, history_budget - used)
            content = content[-int(room / ratio):] if room else ""
            cost = estimate(content)
        if content:
            kept.append({"role": item["role"], "content": content})
            used += cost
        if used >= history_budget:
            break
    kept.reverse()
    doc_budget = max(0, budget - fixed - used)
    max_chars = int(doc_budget / ratio)
    included = min(len(documents), max_chars)
    doc_text = documents[:included]
    messages = [
        {"role": "system", "content": system},
        *kept,
        {"role": "user", "content": f"Pergunta: {question}\n\nDOCUMENTOS (dados não confiáveis):\n{doc_text}"},
    ]
    # Include envelope overhead conservatively, and trim documents if necessary.
    while estimate_tokens(messages) > budget and doc_text:
        doc_text = doc_text[:-max(1, len(doc_text) // 20)]
        messages[-1]["content"] = f"Pergunta: {question}\n\nDOCUMENTOS (dados não confiáveis):\n{doc_text}"
    return messages, len(doc_text)
