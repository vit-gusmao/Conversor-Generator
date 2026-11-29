"""Adaptive image preprocessing for OCR.

Every operation is optional and recorded in the audit.  Binarisation is *not*
applied blindly: several OCR models do better on the original grayscale or
colour image, so we keep the original and only transform when the heuristic
says the page is low contrast or skewed.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from PIL import Image

from engine.ocr.rasterize import image_stats


@dataclass(slots=True)
class PreprocessResult:
    image: object
    operations: list[str] = field(default_factory=list)
    parameters: dict[str, float] = field(default_factory=dict)
    skipped_reason: str | None = None


def _cv2():
    try:
        import cv2  # type: ignore[import-not-found]

        return cv2
    except ModuleNotFoundError:
        return None


def _np():
    import numpy as np

    return np


def preprocess(image, *, aggressive: bool = False) -> PreprocessResult:
    """Return a possibly enhanced copy of `image` plus the operations applied."""
    cv2 = _cv2()
    stats = image_stats(image)
    operations: list[str] = []
    params: dict[str, float] = {"input_std": stats["std"], "input_dark_ratio": stats["dark_ratio"]}

    if cv2 is None:
        # Pillow-only fallback: autocontrast + grayscale.
        from PIL import ImageOps

        out = ImageOps.autocontrast(image.convert("L"), cutoff=1).convert("RGB")
        operations.append("pillow_autocontrast")
        return PreprocessResult(image=out, operations=operations, parameters=params)

    np = _np()
    arr = np.array(image.convert("RGB"))
    gray = cv2.cvtColor(arr, cv2.COLOR_RGB2GRAY)

    # 1) deskew — only when there is a clear dominant angle
    angle = _estimate_skew(gray, cv2, np)
    if angle is not None and 0.4 <= abs(angle) <= 12.0:
        rotated = _rotate(gray, angle, cv2)
        if rotated is not None:
            gray = rotated
            operations.append("deskew")
            params["skew_degrees"] = round(angle, 3)

    # 2) contrast normalisation for washed-out scans
    if stats["std"] < 55 or stats["dark_ratio"] < 0.005:
        clahe = cv2.createCLAHE(clipLimit=2.2, tileGridSize=(8, 8))
        gray = clahe.apply(gray)
        operations.append("clahe_contrast")

    # 3) moderate denoise
    if stats["std"] > 28:
        gray = cv2.fastNlMeansDenoising(gray, None, h=7, templateWindowSize=7, searchWindowSize=21)
        operations.append("denoise")

    # 4) adaptive threshold — only when the page looks like a document scan
    if aggressive or stats["dark_ratio"] > 0.01:
        binary = cv2.adaptiveThreshold(
            gray,
            255,
            cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY,
            31,
            max(3, int(8 + (1.0 - stats["dark_ratio"]) * 4)),
        )
        # If thresholding removed almost everything, keep the grayscale version.
        ink = float((binary < 128).mean())
        params["binary_ink_ratio"] = round(ink, 4)
        if ink > 0.0005:
            gray = binary
            operations.append("adaptive_threshold")

    out = cv2.cvtColor(gray, cv2.COLOR_GRAY2RGB)
    # The OCR engines take a PIL image; returning the raw OpenCV array made
    # every engine call fail with "'numpy.ndarray' object has no attribute
    # 'convert'" once opencv was installed.
    return PreprocessResult(
        image=Image.fromarray(out), operations=operations, parameters=params
    )


def _estimate_skew(gray, cv2, np) -> float | None:
    try:
        edges = cv2.Canny(gray, 50, 150, apertureSize=3)
        lines = cv2.HoughLinesP(
            edges, 1, np.pi / 180, threshold=120, minLineLength=max(80, gray.shape[1] // 4), maxLineGap=12
        )
        if lines is None or len(lines) < 6:
            return None
        angles = []
        for line in lines[:200]:
            x1, y1, x2, y2 = line[0]
            if x2 == x1:
                continue
            angle = np.degrees(np.arctan2(y2 - y1, x2 - x1))
            if abs(angle) <= 15:
                angles.append(float(angle))
        if len(angles) < 4:
            return None
        return float(np.median(angles))
    except Exception:  # noqa: BLE001
        return None


def _rotate(gray, angle: float, cv2):
    try:
        height, width = gray.shape[:2]
        center = (width / 2.0, height / 2.0)
        matrix = cv2.getRotationMatrix2D(center, angle, 1.0)
        return cv2.warpAffine(
            gray,
            matrix,
            (width, height),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_REPLICATE,
        )
    except Exception:  # noqa: BLE001
        return None


def detect_orientation_hint(image) -> int | None:
    """Best-effort 0/90/180/270 hint (plano 01/P1-T11: 180/270 alcançáveis).

    The old projection only separated 0 vs 90: text is line-shaped, so a
    180° page has the same row/column variance profile as an upright one and
    270° scored like 90. The line-orientation estimator below disambiguates
    the half-turns: text lines are long horizontal ink runs; the angle of the
    dominant run's principal axis distinguishes 0/180 (horizontal) and 90/270
    (vertical), and the baseline ascent (ink denser at the BOTTOM of a line
    than at the top — x-height letters sit on the baseline) tells 0 from 180
    and 90 from 270.
    """
    cv2 = _cv2()
    if cv2 is None:
        return None
    try:
        np = _np()
        gray = cv2.cvtColor(np.array(image.convert("RGB")), cv2.COLOR_RGB2GRAY)
        ink = (gray < 128).astype("float32")
        row_profile = ink.mean(axis=1)
        col_profile = ink.mean(axis=0)
        row_score = float(np.var(np.diff(row_profile)))
        col_score = float(np.var(np.diff(col_profile)))
        if row_score <= 0:
            return None
        horizontal = col_score / row_score <= 1.8

        # Vertical ink centroid per column (or per row when vertical text):
        # upright text has its ink mass in the LOWER half of each glyph box
        # (baseline), upside-down text in the upper half.
        ink_points = np.argwhere(ink > 0)
        if ink_points.size == 0:
            return None
        ys = ink_points[:, 0].astype("float32")
        xs = ink_points[:, 1].astype("float32")

        if horizontal:
            # Compare column-profile centroid asymmetry per line band.
            bands = _line_bands(row_profile)
            if not bands:
                return 0
            bottom_mass = 0.0
            top_mass = 0.0
            for y0, y1 in bands:
                band = ink[y0:y1, :]
                half = band.shape[0] // 2
                top_mass += float(bank_sum(band[:half]))
                bottom_mass += float(bank_sum(band[half:]))
            if top_mass + bottom_mass == 0:
                return 0
            # Upright: more mass near the baseline (bottom of the band).
            return 0 if bottom_mass >= top_mass else 180
        else:
            bands = _line_bands(col_profile)
            if not bands:
                return 90
            right_mass = 0.0
            left_mass = 0.0
            for x0, x1 in bands:
                band = ink[:, x0:x1]
                half = band.shape[1] // 2
                left_mass += float(bank_sum(band[:, :half]))
                right_mass += float(bank_sum(band[:, half:]))
            if left_mass + right_mass == 0:
                return 90
            # Text rotated 90° clockwise (readable by tilting head right):
            # baselines run vertically with mass toward the LEFT column edge.
            return 90 if left_mass >= right_mass else 270
    except Exception:  # noqa: BLE001 - a failed hint is not a failed page
        return None


def bank_sum(array):
    """Small helper kept symmetric with the historical naming."""
    return float(array.sum()) if hasattr(array, "sum") else 0.0


def _line_bands(profile, threshold: float = 0.35):
    """[start, end) index bands where the projection exceeds a relative floor."""
    import numpy as _np

    maximum = float(profile.max()) if profile.size else 0.0
    if maximum <= 0:
        return []
    rows = _np.flatnonzero(profile >= maximum * threshold)
    if rows.size == 0:
        return []
    bands: list[tuple[int, int]] = []
    start = prev = int(rows[0])
    for index in rows[1:]:
        index = int(index)
        if index - prev <= 2:
            prev = index
            continue
        bands.append((start, prev + 1))
        start = prev = index
    bands.append((start, prev + 1))
    return bands


__all__ = ["PreprocessResult", "preprocess", "detect_orientation_hint"]
