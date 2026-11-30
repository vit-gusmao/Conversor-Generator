"""Render conversion text plans into citation-addressable page documents."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from assistant.context_budget import estimate_tokens


@dataclass(frozen=True)
class Document:
    doc_id: str
    name: str
    pages: dict[int, str]
    conversion_id: str | None = None

    @property
    def text(self) -> str:
        body = "\n\n".join(f"[{self.doc_id} p.{n}]\n{text}" for n, text in self.pages.items())
        return f'<documento id="{self.doc_id}" nome="{self.name}">\n{body}\n</documento>'


@dataclass(frozen=True)
class Window:
    text: str
    pages: dict[tuple[str, int], str]


def build_documents(items: list[dict[str, Any]]) -> list[Document]:
    docs = []
    for index, item in enumerate(items, 1):
        pages = {int(k): str(v) for k, v in item.get("pages", {}).items()}
        docs.append(Document(f"D{index}", str(item.get("name") or f"Documento {index}"), pages,
                             item.get("conversion_id")))
    return docs


def page_windows(documents: list[Document], max_tokens: int = 6000) -> list[Window]:
    windows: list[Window] = []
    current: dict[tuple[str, int], str] = {}
    for doc in documents:
        for page, text in doc.pages.items():
            key = (doc.doc_id, page)
            if estimate_tokens(text) > max_tokens:
                if current:
                    windows.append(_window(current)); current = {}
                paragraphs = text.split("\n\n")
                sub = ""
                for paragraph in paragraphs:
                    if estimate_tokens(paragraph) > max_tokens:
                        if sub:
                            windows.append(_window({key: sub})); sub = ""
                        max_chars = max_tokens * 3
                        windows.extend(_window({key: paragraph[i:i + max_chars]})
                                       for i in range(0, len(paragraph), max_chars))
                        continue
                    candidate = f"{sub}\n\n{paragraph}" if sub else paragraph
                    if sub and estimate_tokens(candidate) > max_tokens:
                        windows.append(_window({key: sub})); sub = paragraph
                    else:
                        sub = candidate
                if sub:
                    windows.append(_window({key: sub}))
                continue
            candidate = {**current, key: text}
            if current and estimate_tokens(_format_pages(candidate)) > max_tokens:
                windows.append(_window(current)); current = {key: text}
            else:
                current = candidate
    if current:
        windows.append(_window(current))
    return windows


def _format_pages(pages: dict[tuple[str, int], str]) -> str:
    return "\n\n".join(f"[{doc} p.{page}]\n{text}" for (doc, page), text in pages.items())


def _window(pages: dict[tuple[str, int], str]) -> Window:
    return Window(_format_pages(pages), pages)
