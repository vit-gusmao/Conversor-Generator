"""P1-T3/D5 — embedded image extraction, filters and mapping."""

from __future__ import annotations

from engine.hybrid.embedded_images import (
    extract_embedded_images,
    map_image_px_to_page_pt,
)
import pymupdf

from engine.hybrid.render import open_document


def test_form_kv_page_has_one_relevant_image(pdf_paths):
    doc = open_document(pdf_paths["form_kv_page"])
    try:
        images = extract_embedded_images(doc, 0)
        assert len(images) == 1, [(i.xref, i.bbox_pt) for i in images]
        img = images[0]
        x0, y0, x1, y1 = img.bbox_pt
        page = doc.load_page(0)
        assert page.rect.contains(pymupdf_rect(x0, y0, x1, y1))
        assert img.png.startswith(b"\x89PNG")
        assert img.width_px > 0 and img.height_px > 0
    finally:
        doc.close()


def pymupdf_rect(x0, y0, x1, y1):
    return pymupdf.Rect(x0, y0, x1, y1)


def test_tiny_images_are_filtered(pdf_paths):
    doc = open_document(pdf_paths["form_kv_page"])
    try:
        images = extract_embedded_images(doc, 0, min_px=5000)
        assert images == []
    finally:
        doc.close()


def test_rotated_image_maps_corners(pdf_paths):
    doc = open_document(pdf_paths["embedded_rotated_image_page"])
    try:
        images = extract_embedded_images(doc, 0)
        assert images, "no embedded image found"
        img = images[0]
        corners_px = [(0, 0), (img.width_px, 0), (0, img.height_px), (img.width_px, img.height_px)]
        page = doc.load_page(0)
        rect = pymupdf.Rect(img.bbox_pt)
        for x_px, y_px in corners_px:
            x_pt, y_pt = map_image_px_to_page_pt(img, x_px, y_pt_or_0(y_px))
            # The mapped corner must land on the placement bbox (±1pt) — the
            # transform covers rotation of the IMAGE inside the box.
            assert rect.x0 - 1 <= x_pt <= rect.x1 + 1, (x_px, y_px, x_pt, y_pt)
            assert rect.y0 - 1 <= y_pt <= rect.y1 + 1, (x_px, y_px, x_pt, y_pt)
        assert page.rect.contains(rect)
    finally:
        doc.close()


def y_pt_or_0(value):
    return value
