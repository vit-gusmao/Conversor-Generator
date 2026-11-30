"""P2-T3 — extended label/value separators (plano 02/D6).

One positive and one negative case per rule, plus the anchor pipeline flow.
"""
from __future__ import annotations

import pytest

from engine.fields.label_detector import (
    KNOWN_LABELS,
    Segment,
    is_label_like,
    split_label_value,
)
from models.document import Line, Token


_COUNTER = {"n": 0}


def _token(text: str, x: float, font: str = "Helvetica", size: float = 11.0) -> Token:
    from models.document import BBox

    _COUNTER["n"] += 1
    width = max(4.0, len(text) * 5.0)
    return Token(
        f"tok_{_COUNTER['n']}",
        text,
        BBox(x, 0, x + width, size),
        1,
        font=font,
        size=size,
    )


def _line(*words: Token) -> Line:
    from models.document import BBox

    return Line(words=list(words), bbox=BBox(0, 0, max(w.bbox.x1 for w in words), 20))


def test_dash_separator_positive():
    line = _line(_token("Setor", 0), _token("-", 40), _token("Financeiro", 50))
    segments = split_label_value(line)
    assert segments, "dash pair not detected"
    segment = segments[0]
    assert segment.label == "Setor"
    assert segment.value == "Financeiro"
    assert segment.separator == "dash"
    assert "dash_separator" in segment.reason_codes


def test_dash_range_is_not_a_pair():
    line = _line(_token("2020", 0), _token("-", 40), _token("2021", 50))
    assert split_label_value(line) == []


def test_long_uppercase_document_heading_before_dash_is_not_a_field():
    words = [
        _token("RESPONSABILIDADE", 0),
        _token("RECIBO", 105),
        _token("E", 150),
        _token("TERMO", 165),
        _token("DE", 205),
        _token("RESPONSABILIDADE", 230),
        _token("-", 340),
        _token("EPI'S", 350),
    ]
    assert split_label_value(_line(*words)) == []


def test_dotted_leader_positive():
    line = _line(
        _token("Nome", 0),
        _token("..........:", 40),
        _token("José", 110),
        _token("da", 145),
        _token("Silva", 165),
    )
    segments = split_label_value(line)
    assert segments, "dotted leader not detected"
    segment = segments[0]
    assert segment.label == "Nome"
    assert segment.value == "José da Silva"
    assert segment.separator == "dotted"
    assert "dotted_leader" in segment.reason_codes


def test_dotted_leader_negative_colon_still_works():
    line = _line(_token("Nome:", 0), _token("José", 50))
    segments = split_label_value(line)
    assert segments and segments[0].separator == "colon"


def test_checkbox_positive():
    line = _line(
        _token("Status:", 0),
        _token("(", 55),
        _token("X", 62),
        _token(")", 70),
        _token("Aprovado", 85),
        _token("(", 150),
        _token(")", 158),
        _token("Pendente", 172),
    )
    segments = split_label_value(line)
    assert segments, "checkbox not detected"
    segment = segments[0]
    assert segment.separator == "checkbox"
    assert segment.value == "Aprovado"
    assert "checkbox" in segment.reason_codes


def test_checkbox_single_mark_is_not_a_pair():
    line = _line(_token("Ok", 0), _token("(", 20), _token("X", 26), _token(")", 34))
    assert split_label_value(line) == []


def test_known_label_boosts_confidence():
    plain = _line(_token("Observação:", 0), _token("verificado", 90))
    segment = split_label_value(plain)[0]
    assert "known_label" in segment.reason_codes
    assert segment.confidence >= 0.8


def test_unknown_label_has_no_boost():
    line = _line(_token("Zxqvw Trlmp:", 0), _token("valor", 100))
    segment = split_label_value(line)[0]
    assert "known_label" not in segment.reason_codes


def test_short_ocr_garbage_is_not_a_label_but_epi_labels_are():
    assert not is_label_like("il,.")
    assert is_label_like("RE")
    assert is_label_like("CA")


# -- pipeline-level fixtures ------------------------------------------------- #

TERMINAL = {"completed", "completed_with_warnings", "failed", "cancelled"}


def _run(api_client, pdf_paths, name, device):
    import time

    with open(pdf_paths[name], "rb") as handle:
        created = api_client.post(
            "/api/v1/conversions",
            headers={"x-device-id": device},
            files={"file": (f"{name}.pdf", handle, "application/pdf")},
        )
    assert created.status_code == 202, created.text
    conversion_id = created.json()["conversion_id"]
    deadline = time.time() + 60
    while time.time() < deadline:
        detail = api_client.get(
            f"/api/v1/conversions/{conversion_id}", headers={"x-device-id": device}
        ).json()
        if detail["status"] in TERMINAL:
            return detail
        time.sleep(0.15)
    raise AssertionError("conversion did not finish")


def test_dash_fixture_detects_setor_pair(api_client, pdf_paths):
    from repositories.conversion_repository import ConversionRepository
    from sqlalchemy import create_engine, select

    from config import settings
    from models.db import PublicConversionRow

    detail = _run(api_client, pdf_paths, "kv_dash_page", "dev_dash")
    engine = create_engine(settings.converter_database_url)
    try:
        with engine.connect() as conn:
            run_id = conn.execute(
                select(PublicConversionRow.active_run_id).where(
                    PublicConversionRow.id == detail["conversion_id"]
                )
            ).scalar_one()
    finally:
        engine.dispose()
    fields = ConversionRepository().fields_for_run(run_id)
    pairs = {(field["label"], field["value"]) for field in fields}
    assert ("Setor", "Financeiro") in pairs, pairs
    # The range `2020 - 2021` must NOT become a pair.
    assert not any(label in {"2020", "2021"} for label, _ in pairs)
