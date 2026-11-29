"""PP-DocLayoutV3 label mapping (plano 01/P1-T4).

The category mapping table comes from the plan; `id2label` is always read
from the model's `config.json` — never a fixed list here. Unknown labels fall
back to `text` with the `LAYOUT_LABEL_UNKNOWN` audit note.
"""

from __future__ import annotations

import json
from pathlib import Path

LABEL_TO_CATEGORY: dict[str, str] = {
    # text
    "text": "text",
    "paragraph": "text",
    "abstract": "text",
    "content": "text",
    "reference": "text",
    "footnote": "text",
    "number": "text",
    "aside_text": "text",
    "vision_footnote": "text",
    "algorithm": "text",
    # title
    "doc_title": "title",
    "paragraph_title": "title",
    # header / footer
    "header": "header",
    "footer": "footer",
    # table
    "table": "table",
    # formula
    "formula": "formula",
    "display_formula": "formula",
    "inline_formula": "formula",
    "formula_number": "formula",
    # figure
    "image": "figure",
    "chart": "figure",
    "figure": "figure",
    "header_image": "figure",
    "footer_image": "figure",
    # caption
    "figure_title": "caption",
    "table_title": "caption",
    "chart_title": "caption",
    "caption": "caption",
    # seal / list
    "seal": "seal",
    "list": "list",
}

PROMPT_BY_CATEGORY: dict[str, str] = {
    "text": "text",
    "title": "text",
    "header": "text",
    "footer": "text",
    "list": "text",
    "caption": "text",
    "seal": "text",
    "table": "table",
    "formula": "formula",
    "figure": "figure",  # decided later by ink density (D10)
}


def load_id2label(model_dir: Path) -> dict[int, str]:
    """Read `id2label` from config.json (keys may be strings)."""
    config_path = Path(model_dir) / "config.json"
    data = json.loads(config_path.read_text(encoding="utf-8"))
    raw = data.get("id2label") or {}
    if not raw:
        raise ValueError(f"config.json sem id2label em {config_path}")
    return {int(k): str(v) for k, v in raw.items()}


def category_for_label(label: str) -> tuple[str, bool]:
    """(category, known). Unknown labels become `text` (caller warns)."""
    normalized = (label or "").strip().lower()
    known = normalized in LABEL_TO_CATEGORY
    return (LABEL_TO_CATEGORY.get(normalized, "text"), known)
