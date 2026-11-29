"""Embedded image extraction and placement (plano 01/D5).

Every relevant embedded image is exported as PNG and read by the VLM at its
native resolution; tokens are mapped back to the page via the placement
matrix (covers rotation and mirroring).
"""

from __future__ import annotations

import pymupdf
from PIL import Image

from engine.hybrid.types import EmbeddedImage


def extract_embedded_images(
    doc: pymupdf.Document,
    page_no: int,
    *,
    min_px: int = 24,
    min_area_ratio: float = 0.005,
) -> list[EmbeddedImage]:
    """Relevant embedded images of the page (D5 filters, CMYK/alpha→RGB)."""
    page = doc.load_page(page_no)
    page_area = abs(page.rect.width * page.rect.height) or 1.0
    infos = page.get_image_info(xrefs=True) or []
    results: list[EmbeddedImage] = []
    seen_xrefs: set[int] = set()

    for info in infos:
        xref = int(info.get("xref") or 0)
        if not xref or xref in seen_xrefs:
            continue
        seen_xrefs.add(xref)

        width_px = int(info.get("width") or 0)
        height_px = int(info.get("height") or 0)
        if width_px < min_px or height_px < min_px:
            continue

        bbox = info.get("bbox")
        if not bbox:
            continue
        rect = pymupdf.Rect(bbox)
        if rect.is_empty or rect.is_infinite:
            continue
        area_ratio = abs(rect.width * rect.height) / page_area
        if area_ratio < min_area_ratio:
            continue

        try:
            pix = pymupdf.Pixmap(doc, xref)
        except Exception:  # noqa: BLE001 - unreadable image, skip it
            continue
        try:
            if pix.colorspace and pix.colorspace.n > 3:  # CMYK etc.
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            elif pix.alpha:
                pix = pymupdf.Pixmap(pix, 0)
            if pix.colorspace is None or pix.colorspace.n != 3:
                pix = pymupdf.Pixmap(pymupdf.csRGB, pix)
            png = pix.tobytes("png")
        finally:
            pix = None  # type: ignore[assignment]

        transform = info.get("transform") or (1, 0, 0, 1, 0, 0)
        results.append(
            EmbeddedImage(
                xref=xref,
                bbox_pt=(rect.x0, rect.y0, rect.x1, rect.y1),
                transform=tuple(float(v) for v in transform),
                width_px=width_px,
                height_px=height_px,
                png=png,
            )
        )
    return results


def map_image_px_to_page_pt(
    img: EmbeddedImage, x_px: float, y_px: float
) -> tuple[float, float]:
    """Map a pixel inside the embedded image to the page's point space.

    `transform` is the 6-element PDF matrix from `get_image_info`; it maps
    unit-image coordinates onto the page, covering translation, scale,
    rotation and mirroring.
    """
    a, b, c, d, e, f = img.transform
    u = x_px / max(1, img.width_px)
    v = y_px / max(1, img.height_px)
    x = a * u + c * v + e
    y = b * u + d * v + f
    return (x, y)


def upscale_for_xheight(
    img: EmbeddedImage, target_xheight_px: float, *, estimate_fn=None
) -> Image.Image:
    """Lanczos upscale when the estimated x-height is below the target (D5).

    `estimate_fn(image) -> float` returns the estimated x-height in px of the
    image content; the caller supplies a projection-based estimator.
    """
    image = Image.open(__import__("io").BytesIO(img.png)).convert("RGB")
    current = estimate_fn(image) if estimate_fn else max(8.0, image.height / 40.0)
    if current >= target_xheight_px:
        return image
    factor = min(4.0, max(1.0, target_xheight_px / max(1.0, current)))
    if factor <= 1.0:
        return image
    resized = image.resize(
        (max(1, int(image.width * factor)), max(1, int(image.height * factor))),
        Image.LANCZOS,
    )
    return resized
