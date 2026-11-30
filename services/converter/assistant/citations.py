"""Citation marker validation and literal evidence verification."""
from __future__ import annotations

import re
from rapidfuzz.fuzz import partial_ratio

_MARKER = re.compile(r"\[D(\d{1,3}) p\.(\d{1,4})\]")


def verify_quotes(quotes: list[dict], pages: dict[tuple[str, int], str], threshold: int = 90) -> list[dict]:
    verified = []
    for quote in quotes:
        doc = str(quote.get("doc", ""))
        try:
            page = int(quote.get("pagina"))
        except (TypeError, ValueError):
            continue
        text = str(quote.get("texto", "")).strip()
        original = pages.get((doc, page), "")
        if text and original and partial_ratio(text, original) >= threshold:
            verified.append({"doc": doc, "pagina": page, "texto": text})
    return verified


def citation_markers(answer: str) -> list[tuple[str, int]]:
    return [(f"[D{doc} p.{page}]", int(page)) for doc, page in _MARKER.findall(answer or "")]
