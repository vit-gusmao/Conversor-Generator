"""P1-T3 — PyMuPDF rendering of pages and crops."""

from __future__ import annotations

import pymupdf

from engine.hybrid.render import open_document, render_clip_png, render_page_png


def test_render_page_matches_dpi(pdf_paths):
    doc = open_document(pdf_paths["form_kv_page"])
    try:
        rendered = render_page_png(doc, 0, 144)
        page = doc.load_page(0)
        expected_w = int(round(page.rect.width * 2.0))
        assert abs(rendered.width_px - expected_w) <= 2, (rendered.width_px, expected_w)
        assert rendered.png.startswith(b"\x89PNG")
        assert rendered.image.size == (rendered.width_px, rendered.height_px)
    finally:
        doc.close()


def test_render_clip_and_inverse_mapping(pdf_paths):
    doc = open_document(pdf_paths["form_kv_page"])
    try:
        page = doc.load_page(0)
        rect = (60.0, 60.0, 360.0, 210.0)
        zoom = 2.5
        rendered = render_clip_png(doc, 0, rect, zoom)
        expected_w = int(round((rect[2] - rect[0]) * zoom))
        expected_h = int(round((rect[3] - rect[1]) * zoom))
        assert abs(rendered.width_px - expected_w) <= 1, (rendered.width_px, expected_w)
        assert abs(rendered.height_px - expected_h) <= 1
        # Inverse mapping (D4): a pixel maps back to its point coordinate.
        px, py = 100, 50
        x_pt = rect[0] + px / rendered.scale
        y_pt = rect[1] + py / rendered.scale
        assert rect[0] <= x_pt <= rect[2]
        assert rect[1] <= y_pt <= rect[3]
        assert page.rect.contains(pymupdf.Rect(rect))
    finally:
        doc.close()
