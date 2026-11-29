"""Manual smoke test for the MiniCPM-OCR prompts (plano 01/P1-T5).

Runs the three task prompts (`Text Recognition:`, `Table Recognition:`,
`Formula Recognition:`) against a single PNG through the real Ollama service
and prints the raw outputs. Not part of the suite: it exists to calibrate
`HYBRID_TARGET_XHEIGHT_PX` and crop limits against observed quality
(`docs/TESTING.md` records the observed optimum).

Usage:
    .venv/Scripts/python scripts/vlm_smoke.py CAMINHO.png
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PIL import Image  # noqa: E402

from engine.ocr.minicpm import MiniCpmOcrClient  # noqa: E402


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("uso: vlm_smoke.py CAMINHO.png", file=sys.stderr)
        return 2
    image = Image.open(argv[1]).convert("RGB")
    buffer = __import__("io").BytesIO()
    image.save(buffer, format="PNG")
    png = buffer.getvalue()

    client = MiniCpmOcrClient()
    for kind in ("text", "table", "formula"):
        try:
            result = client.recognize(png, kind=kind)  # type: ignore[arg-type]
            print(f"=== {kind} ({result.duration_ms} ms, eval {result.eval_count} tokens) ===")
            print(result.text)
            print()
        except Exception as exc:  # noqa: BLE001 - smoke reports, never raises
            print(f"=== {kind}: FALHOU — {exc} ===\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
