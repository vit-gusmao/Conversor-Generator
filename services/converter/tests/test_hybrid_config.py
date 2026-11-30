"""P1-T1 — hybrid configuration and the deprecated-model validator."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from config import Settings, settings


def test_defaults_point_to_minicpm():
    assert settings.ocr_vlm_model == "openbmb/minicpm-ocr1.0:f16"
    assert settings.ocr_vlm_host == "127.0.0.1"
    assert settings.ocr_vlm_port == 11434
    assert settings.ocr_vlm_max_concurrent == 1
    assert settings.hybrid_strict is True
    assert settings.hybrid_target_xheight_px == 28
    assert settings.hybrid_min_dpi == 150
    assert settings.hybrid_max_dpi == 600
    assert settings.hybrid_agree_ratio == 0.92
    assert settings.hybrid_mixed_ratio == 0.60
    assert settings.layout_score_threshold == 0.45
    assert settings.layout_base_dpi == 144


def test_hybrid_strict_cannot_be_disabled_in_runtime_config():
    with pytest.raises(ValidationError, match="HYBRID_STRICT cannot be disabled"):
        Settings(_env_file=None, hybrid_strict=False)


def test_layout_model_dir_defaults_to_data_dir():
    resolved = settings.layout_model_dir_resolved
    assert str(resolved).endswith("pp-doclayoutv3") or resolved.name == "pp-doclayoutv3"


def test_glmocr_env_is_ignored(monkeypatch):
    """The old environment keys have no alias anymore: they must be ignored."""
    monkeypatch.setenv("GLMOCR_MODEL", "glm-ocr:latest")
    fresh = Settings(_env_file=None)
    assert fresh.ocr_vlm_model == "openbmb/minicpm-ocr1.0:f16"


def test_deprecated_model_is_rejected():
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None, ocr_vlm_model="gemma4:e4b")
    assert "OCR_MODEL_DEPRECATED" in str(excinfo.value)

    with pytest.raises(ValidationError):
        Settings(_env_file=None, ocr_vlm_model="GLM-OCR:latest")

    assert Settings(_env_file=None, ocr_vlm_model="openbmb/minicpm-ocr1.0:f16")


def test_no_glm_keys_remain_in_settings():
    dumped = settings.model_dump()
    assert not [key for key in dumped if "glm" in key.lower()], sorted(
        key for key in dumped if "glm" in key.lower()
    )
    assert "converter_ocr_call_timeout_seconds" not in dumped


def test_orientation_hint_reaches_all_four_angles():
    """P1-T11: the hint must distinguish 0/90/180/270 (previously 180/270 were
    unreachable). PIL `rotate` is counter-clockwise: content stored rotated
    by R clockwise needs the complementary hint."""
    from PIL import Image, ImageDraw, ImageFont

    from engine.ocr.preprocess import detect_orientation_hint

    def make(angle_ccw: int) -> Image.Image:
        image = Image.new("RGB", (600, 300), "white")
        draw = ImageDraw.Draw(image)
        try:
            font = ImageFont.truetype("arial.ttf", 28)
        except Exception:  # noqa: BLE001
            font = ImageFont.load_default()
        draw.text((60, 120), "Nome: Joao da Silva  CPF 123.456.789-00", fill="black", font=font)
        return image.rotate(angle_ccw, expand=True, fillcolor="white")

    # Stored rotated CCW by X  → hint reports (360 - X) % 360.
    expected = {0: 0, 90: 270, 180: 180, 270: 90}
    for angle_ccw, hint in expected.items():
        assert detect_orientation_hint(make(angle_ccw)) == hint, angle_ccw
