"""PyMuPDF rendering: the single rasteriser of the hybrid pipeline (plano 01/D4).

The document is opened ONCE per run (`open_document`) instead of being
re-opened for every page like the previous pypdfium2 path. Pages and crops
are rendered as PNG with the page's embedded rotation applied.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass

import pymupdf
from PIL import Image

from config import settings


class RenderError(RuntimeError):
    """Rendering failed (corrupt page, allocation refused, …)."""


@dataclass(frozen=True)
class RenderedImage:
    png: bytes
    image: Image.Image
    scale: float
    width_px: int
    height_px: int


def open_document(path) -> pymupdf.Document:
    """Open the PDF once per run."""
    doc = pymupdf.open(str(path))
    if doc.needs_pass:
        raise RenderError("PDF protegido por senha não pode ser renderizado.")
    return doc


def _clamp_pixels(width_px: int, height_px: int, zoom: float) -> float:
    """Respect `converter_max_pixels` by scaling the zoom down when needed."""
    max_pixels = settings.converter_ocr_max_pixels
    if max_pixels and width_px * height_px > max_pixels:
        factor = (max_pixels / float(width_px * height_px)) ** 0.5
        return max(0.05, zoom * factor)
    return zoom


def render_page_png(doc: pymupdf.Document, page_no: int, dpi: int) -> RenderedImage:
    """Render the whole page at `dpi` (rotation is applied automatically)."""
    page = doc.load_page(page_no)
    zoom = dpi / 72.0
    zoom = _clamp_pixels(int(page.rect.width * zoom), int(page.rect.height * zoom), zoom)
    matrix = pymupdf.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=matrix, alpha=False, colorspace=pymupdf.csRGB, annots=True)
    return _to_rendered(pix, zoom)


def render_clip_png(
    doc: pymupdf.Document,
    page_no: int,
    rect_pt: tuple[float, float, float, float],
    zoom: float,
) -> RenderedImage:
    """Render one crop at `zoom`; inverse mapping is
    `x_pt = rect.x0 + x_px / zoom` (D4)."""
    page = doc.load_page(page_no)
    rect = pymupdf.Rect(rect_pt)
    width_px = max(1, int(round(rect.width * zoom)))
    height_px = max(1, int(round(rect.height * zoom)))
    zoom = _clamp_pixels(width_px, height_px, zoom)
    matrix = pymupdf.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=matrix, clip=rect, alpha=False, colorspace=pymupdf.csRGB, annots=True)
    return _to_rendered(pix, zoom)


def _to_rendered(pix: pymupdf.Pixmap, zoom: float) -> RenderedImage:
    try:
        png = pix.tobytes("png")
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    except Exception as exc:  # noqa: BLE001
        raise RenderError(f"Falha ao renderizar página: {exc}") from exc
    return RenderedImage(png=png, image=image, scale=zoom, width_px=pix.width, height_px=pix.height)


def png_to_base64(png: bytes) -> str:
    """Ollama accepts raw base64 (no data URI prefix) in `images`."""
    return base64.b64encode(png).decode("ascii")
