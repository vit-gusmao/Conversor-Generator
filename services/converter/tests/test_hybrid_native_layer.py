"""P1-T2 — dual native layer (pdfplumber + PyMuPDF) reconciled."""

from __future__ import annotations

from pathlib import Path

import pdfplumber
import pymupdf
import pytest

from engine.hybrid.native_layer import (
    extract_plumber_words,
    extract_pymupdf_words,
    reconcile_words,
    words_source_summary,
)


def _reconcile_page(pdf_path):
    with pdfplumber.open(str(pdf_path)) as plumber_doc:
        plumber_page = plumber_doc.pages[0]
        plumber_words = extract_plumber_words(plumber_page)
    doc = pymupdf.open(str(pdf_path))
    try:
        page = doc[0]
        pymupdf_words = extract_pymupdf_words(page)
        width, height = page.rect.width, page.rect.height
    finally:
        doc.close()
    return reconcile_words(plumber_words, pymupdf_words), (width, height)


def test_clean_native_page_reads_both_sources(pdf_paths):
    words, (width, height) = _reconcile_page(pdf_paths["form_kv_page"])
    assert words, "no words reconciled"
    # At least 95% of words agree across both readers (plano 01/P1-T2 aceite).
    summary = words_source_summary(words)
    total = sum(summary.values())
    assert total > 0
    assert summary["both"] / total >= 0.95, summary
    # Coordinates live inside the page rect (top-left origin, y down).
    for word in words:
        x0, y0, x1, y1 = word.bbox_pt
        assert -1 <= x0 <= width + 1
        assert -1 <= y0 <= height + 1
    texts = [word.text for word in words]
    joined = " ".join(texts)
    assert "Nome:" in joined and "José" in joined


def test_hybrid_page_reconciliation(pdf_paths):
    words, _ = _reconcile_page(pdf_paths["hybrid_page"])
    summary = words_source_summary(words)
    total = sum(summary.values())
    assert summary["both"] / total >= 0.95, summary


def _work_copy(path):
    """Bake /Rotate into the content exactly like pipeline._work_copy."""
    from pypdf import PdfReader, PdfWriter

    writer = PdfWriter(clone_from=str(path))
    for page in writer.pages:
        if page.get("/Rotate"):
            page.transfer_rotation_to_content()
    import tempfile

    target = Path(tempfile.mkdtemp()) / "work.pdf"
    with open(target, "wb") as handle:
        writer.write(handle)
    return target


def test_rotated_page_keeps_visual_coordinates(pdf_paths):
    # Plano 01/P1-T2: the two readers must agree AFTER _work_copy derotates.
    work = _work_copy(pdf_paths["rotated_page"])
    words, (width, height) = _reconcile_page(work)
    assert words
    summary = words_source_summary(words)
    total = sum(summary.values())
    assert summary["both"] / total >= 0.9, summary
    for word in words:
        _, y0, _, y1 = word.bbox_pt
        assert 0 <= y0 <= height + 2, (word.text, word.bbox_pt)
        assert y1 <= height + 2


def test_cid_glyphs_mark_suspicious(pdf_paths):
    words, _ = _reconcile_page(pdf_paths["cid_font_page"])
    # The readable line must survive; the dingbat garbage is suspicious.
    readable = [word for word in words if "corrompida" in word.text or "4707" in word.text]
    assert readable
    garbage = [word for word in words if any(ch in word.text for ch in ("\\x28", "\ufffd"))]
    assert all(word.suspicious for word in garbage) or not garbage


@pytest.mark.parametrize("fixture", ["form_kv_page", "hybrid_page"])
def test_pdfplumber_and_pymupdf_geometry_agrees(pdf_paths, fixture):
    """Same origin (top-left, y down); horizontal geometry within 1pt and the
    vertical difference stays inside the readers' ascender conventions
    (bbox overlap ≥ 0.5), which is what `reconcile_words` requires."""
    with pdfplumber.open(str(pdf_paths[fixture])) as plumber_doc:
        plumber_words = extract_plumber_words(plumber_doc.pages[0])
    doc = pymupdf.open(str(pdf_paths[fixture]))
    try:
        pymupdf_words = extract_pymupdf_words(doc[0])
    finally:
        doc.close()
    matched = 0
    for other in pymupdf_words:
        same_text = [w for w in plumber_words if w.text == other.text]
        for candidate in same_text:
            dx = abs(candidate.bbox_pt[0] - other.bbox_pt[0])
            dy = abs(candidate.bbox_pt[1] - other.bbox_pt[1])
            if dx <= 1 and dy <= 4:
                matched += 1
                break
    assert matched >= max(1, int(0.9 * len(pymupdf_words)))
