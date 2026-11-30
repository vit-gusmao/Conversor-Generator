"""Hybrid page processor: the mandatory per-page pipeline (plano 01/P1-T9).

Dependencies are injectable so tests run with fakes:

    HybridPageProcessor(layout, vlm, coordinator, cache).process(
        doc, plumber_pdf, page_no, cancel_check, progress
    ) -> HybridPageResult

The model coordinator acquisition happens per PAGE at the caller (D14): all
regions of the page run while the model is held, then it is released.
"""

from __future__ import annotations

import logging
import ctypes
import os
import time
import uuid

from engine.hybrid.aligner import deduplicate_tile_lines
from engine.hybrid.embedded_images import extract_embedded_images
from engine.hybrid.fusion import fuse_region
from engine.hybrid.native_layer import (
    extract_plumber_words,
    extract_pymupdf_words,
    reconcile_words,
)
from engine.hybrid.render import open_document, render_clip_png, render_page_png
from engine.hybrid.region_planner import RegionPlanner
from engine.hybrid.types import (
    EmbeddedImage,
    FusedRegion,
    HybridPageResult,
    LayoutRegion,
    NativeWord,
    RegionOcrResult,
)
from engine.ocr.vlm_parsers import looks_like_otsl_table

logger = logging.getLogger(__name__)


class HybridPreflightError(RuntimeError):
    """A strict-mode requirement is missing (model, layout, service)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class HybridResourceLimitError(RuntimeError):
    """Opt-in corpus guard prevents rendering/model calls at unsafe commit."""


def _available_commit_bytes() -> int | None:
    if os.name != "nt":
        return None
    class _MemoryStatusEx(ctypes.Structure):
        _fields_ = [
            ("dwLength", ctypes.c_ulong),
            ("dwMemoryLoad", ctypes.c_ulong),
            ("ullTotalPhys", ctypes.c_ulonglong),
            ("ullAvailPhys", ctypes.c_ulonglong),
            ("ullTotalPageFile", ctypes.c_ulonglong),
            ("ullAvailPageFile", ctypes.c_ulonglong),
            ("ullTotalVirtual", ctypes.c_ulonglong),
            ("ullAvailVirtual", ctypes.c_ulonglong),
            ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
        ]

    status = _MemoryStatusEx()
    status.dwLength = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        return None
    return int(status.ullAvailPageFile)


def _corpus_resource_checkpoint(stage: str) -> None:
    threshold = os.environ.get("CORPUS_ABORT_BELOW_FREE_COMMIT_GB")
    if threshold is None:
        return
    try:
        available = _available_commit_bytes()
        if available is None:
            raise OSError("available commit could not be measured")
        available_gb = available / 1024**3
        logger.info(
            "CORPUS_RESOURCE stage=%s free_commit_gb=%.2f threshold_gb=%s",
            stage,
            available_gb,
            threshold,
        )
        if available_gb < float(threshold):
            raise HybridResourceLimitError(
                f"CORPUS_RESOURCE_LIMIT stage={stage} free_commit_gb={available_gb:.2f}"
            )
    except HybridResourceLimitError:
        raise
    except Exception as exc:  # noqa: BLE001 - an enabled guard fails closed
        raise HybridResourceLimitError(
            f"CORPUS_RESOURCE_UNAVAILABLE stage={stage}: {type(exc).__name__}"
        ) from exc


class HybridPageProcessor:
    def __init__(self, layout, vlm, coordinator, cache=None, settings=None) -> None:
        self.layout = layout
        self.vlm = vlm
        self.coordinator = coordinator
        self.cache = cache
        self.settings = settings
        if self.settings is None:
            from config import settings as app_settings

            self.settings = app_settings
        self._planner = RegionPlanner()

    # ------------------------------------------------------------------ #
    def process(
        self,
        doc,
        plumber_pdf,
        page_no: int,  # 0-based
        *,
        native_quality: float = 1.0,
        cancel_check=None,
        progress=None,
        run_id: str = "",
    ) -> HybridPageResult:
        started = time.monotonic()
        timings: dict[str, int] = {}
        warnings: list[str] = []
        page = doc.load_page(page_no)
        page_size_pt = (float(page.rect.width), float(page.rect.height))

        # -- 1. dual native layer ----------------------------------------
        t0 = time.monotonic()
        plumber_page = plumber_pdf.pages[page_no]
        plumber_words = extract_plumber_words(plumber_page)
        pymupdf_words = extract_pymupdf_words(page)
        words = reconcile_words(plumber_words, pymupdf_words)
        timings["native"] = int((time.monotonic() - t0) * 1000)

        # -- 2. base render ------------------------------------------------
        t0 = time.monotonic()
        _corpus_resource_checkpoint(f"before_page_render_p{page_no + 1:03d}")
        rendered = render_page_png(doc, page_no, self.settings.layout_base_dpi)
        timings["render"] = int((time.monotonic() - t0) * 1000)

        # -- 3. embedded images -------------------------------------------
        t0 = time.monotonic()
        images = extract_embedded_images(
            doc,
            page_no,
            min_px=self.settings.hybrid_min_image_px,
            min_area_ratio=self.settings.hybrid_min_image_area_ratio,
        )
        timings["images"] = int((time.monotonic() - t0) * 1000)

        # -- 4. layout -------------------------------------------------------
        t0 = time.monotonic()
        try:
            layout_regions = self.layout.detect(rendered.image, page_size_pt)
        except Exception as exc:  # noqa: BLE001
            warnings.append(f"LAYOUT_DETECT_FAILED: {exc}")
            layout_regions = []
        layout_regions = add_full_page_quality_fallback(
            layout_regions,
            images,
            page_size_pt=page_size_pt,
            native_quality=native_quality,
            page_number=page_no + 1,
        )
        # Layout detection is the last consumer of the full-page render. The
        # region crops are rendered from the PDF on demand, so retaining both
        # the full-page PNG and RGB image through OCR only inflates peak memory.
        image_close = getattr(rendered.image, "close", None)
        if callable(image_close):
            image_close()
        del rendered
        timings["layout"] = int((time.monotonic() - t0) * 1000)

        # -- 5. plan --------------------------------------------------------
        plans, coverage = self._planner.plan_page(
            page_size_pt=page_size_pt,
            layout_regions=layout_regions,
            words=words,
            images=images,
            settings=self.settings,
        )

        # The corpus harness can opt into a two-phase page pass: finish layout
        # planning, release PP-DocLayout/Torch weights, then load MiniCPM for
        # OCR. A multipage document lazily reloads layout at its next page.
        if os.environ.get("CORPUS_RELEASE_LAYOUT_BEFORE_OCR", "").lower() in {"1", "true", "yes"}:
            release_layout = getattr(self.layout, "release_for_ocr", None)
            if callable(release_layout):
                release_layout()
            _corpus_resource_checkpoint(f"after_layout_release_p{page_no + 1:03d}")

        # -- 6. OCR per region/tile/imagem ----------------------------------
        t0 = time.monotonic()
        fused: list[FusedRegion] = []
        ocr_failures: list[str] = []
        images_read = 0
        for index, plan in enumerate(plans):
            if cancel_check is not None:
                try:
                    should_cancel = bool(cancel_check())
                except Exception:  # noqa: BLE001 - a broken check never blocks
                    should_cancel = False
                if should_cancel:
                    raise _Cancelled()
            if progress is not None:
                progress(
                    f"Página {page_no + 1} · região {index + 1}/{len(plans)}",
                )
            region_ocr = self._read_region(doc, page_no, plan, images_by_id=images)
            failure = _required_ocr_failure(plan, region_ocr, images)
            if failure:
                ocr_failures.append(f"{plan.region.region_id}:{failure}")
            if plan.region.source == "embedded_image" and region_ocr is not None:
                images_read += 1
            outcome = fuse_region(
                page_number=page_no + 1,
                region=plan.region,
                native_words=plan.native_words,
                ocr=region_ocr,
                engine_name=f"hybrid:{self.settings.ocr_vlm_model.split('/')[-1]}",
            )
            fused.append(outcome.fused)
            for decision in [outcome.decision]:
                self._emit_decision(run_id, decision)
        timings["ocr"] = int((time.monotonic() - t0) * 1000)
        timings["total"] = int((time.monotonic() - started) * 1000)

        return HybridPageResult(
            page_number=page_no + 1,
            regions=fused,
            coverage_ratio=round(coverage, 4),
            timings=timings,
            warnings=warnings + [f"IMAGES_READ={images_read}"],
            ocr_failures=ocr_failures,
        )

    # ------------------------------------------------------------------ #
    def _read_region(self, doc, page_no: int, plan, *, images_by_id: list[EmbeddedImage]) -> RegionOcrResult | None:
        kind = plan.prompt_kind
        if kind == "skip":
            return None
        region = plan.region
        model_name = getattr(self.vlm, "model", "")

        if region.source == "embedded_image":
            image = self._embedded_png(region)
            if image is None:
                return RegionOcrResult(
                    region_id=region.region_id,
                    raw_text="",
                    lines=[],
                    model=model_name,
                    error="embedded image bytes unavailable",
                )
            return self._call_vlm(image, kind, region.region_id, tiles=1, model=model_name)

        region_id = region.region_id
        lines: list[str] = []
        raw_parts: list[str] = []
        duration = 0
        tiles = 0
        tile_errors: list[str] = []
        table = None
        latex = None
        for tile in plan.tiles:
            tiles += 1
            _corpus_resource_checkpoint(
                f"before_crop_p{page_no + 1:03d}_{region_id}_tile{tiles}"
            )
            crop = render_clip_png(doc, page_no, tile, plan.zoom)
            region_result: RegionOcrResult | None = None
            if self.cache is not None:
                cache_key = self.cache.key_for(crop.png, self.settings.ocr_vlm_model, kind)
                region_result = self.cache.get(cache_key)
            if region_result is None:
                call = self._call_vlm(crop.png, kind, region_id, tiles=1, model=model_name)
                if call is not None and call.error is None and self.cache is not None:
                    self.cache.put(cache_key, call)
                region_result = call
            if region_result is None:
                tile_errors.append(f"tile {tiles} returned no result")
                continue
            if region_result.error is not None:
                tile_errors.append(f"tile {tiles}: {region_result.error}")
                continue
            lines.extend(region_result.lines)
            raw_parts.append(region_result.raw_text)
            duration += region_result.duration_ms
        lines = deduplicate_tile_lines(lines)
        parsed_table = None
        if raw_parts:
            parsed_table = self.vlm.table_of(
                type("R", (), {"raw": "\n".join(raw_parts), "text": "\n".join(lines)})()
            )
        return RegionOcrResult(
            region_id=region_id,
            raw_text="\n".join(raw_parts),
            lines=lines,
            table=parsed_table,
            structured_rows=looks_like_otsl_table("\n".join(raw_parts)),
            latex=latex,
            duration_ms=duration,
            model=model_name,
            tiles=tiles,
            error=(
                "; ".join(tile_errors)
                if tile_errors
                else None
            ),
        )

    def _embedded_png(self, region: LayoutRegion) -> bytes | None:
        # The processor keeps the extracted PNGs keyed by region id:
        # `img_<xref>_<index>`.
        parts = region.region_id.split("_")
        if len(parts) >= 3:
            xref = int(parts[1])
            index = int(parts[2])
            for image in self._current_images:
                if image.xref == xref:
                    return image.png
        return None

    _current_images: list[EmbeddedImage] = []

    def _call_vlm(self, png: bytes, kind: str, region_id: str, *, tiles: int, model: str):
        try:
            _corpus_resource_checkpoint(f"before_ollama_{kind}_{region_id}")
            result = self.vlm.recognize(png, kind=kind)
        except HybridResourceLimitError:
            raise
        except Exception as exc:  # noqa: BLE001 - region-level failures recorded
            return RegionOcrResult(
                region_id=region_id,
                raw_text="",
                lines=[],
                duration_ms=0,
                model=model,
                tiles=tiles,
                error=str(exc),
            )
        lines = self.vlm.lines_of(result)
        table = None
        try:
            table = self.vlm.table_of(result)
        except Exception:  # noqa: BLE001
            table = None
        latex = None
        if kind == "formula":
            latex = result.text
        return RegionOcrResult(
            region_id=region_id,
            raw_text=result.raw,
            lines=lines,
            table=table,
            latex=latex,
            duration_ms=result.duration_ms,
            model=model,
            tiles=tiles,
            structured_rows=looks_like_otsl_table(result.raw),
        )

    def _emit_decision(self, run_id: str, decision: dict) -> None:
        try:
            recorder = getattr(self, "_recorder", None)
            if recorder is not None:
                recorder.record_decision(**decision)
        except Exception:  # noqa: BLE001 - audit must never break the run
            pass


class _Cancelled(RuntimeError):
    pass


def _required_ocr_failure(plan, result, images: list[EmbeddedImage]) -> str | None:
    """Explain missing OCR for required image-backed regions, not blank areas."""
    if plan.prompt_kind == "skip":
        return None
    if result is not None and result.error:
        return f"OCR failed: {result.error}"
    has_output = bool(
        result
        and (
            any(line.strip() for line in result.lines)
            or result.raw_text.strip()
            or result.table is not None
        )
    )
    if has_output:
        return None
    if _region_has_image(plan.region, images) and _region_has_visible_ink(
        plan.region, images
    ):
        return "empty OCR result for image-backed region"
    return None


def _region_has_image(region: LayoutRegion, images: list[EmbeddedImage]) -> bool:
    if region.source == "embedded_image":
        return True
    x0, y0, x1, y1 = region.bbox_pt
    area = max(1.0, (x1 - x0) * (y1 - y0))
    for image in images:
        ix0, iy0, ix1, iy1 = image.bbox_pt
        overlap = max(0.0, min(x1, ix1) - max(x0, ix0)) * max(
            0.0, min(y1, iy1) - max(y0, iy0)
        )
        if overlap / area >= 0.20:
            return True
    return False


def _region_has_visible_ink(region: LayoutRegion, images: list[EmbeddedImage]) -> bool:
    """Distinguish an OCR miss from a genuinely blank scanned crop."""
    from io import BytesIO

    from PIL import Image

    x0, y0, x1, y1 = region.bbox_pt
    for image in images:
        ix0, iy0, ix1, iy1 = image.bbox_pt
        left, top = max(x0, ix0), max(y0, iy0)
        right, bottom = min(x1, ix1), min(y1, iy1)
        if right <= left or bottom <= top:
            continue
        try:
            a, b, c, d, e, f = image.transform
            determinant = a * d - b * c
            if abs(determinant) < 1e-9:
                return True

            def to_pixel(x: float, y: float) -> tuple[float, float]:
                dx, dy = x - e, y - f
                u = (d * dx - c * dy) / determinant
                v = (-b * dx + a * dy) / determinant
                return (u * image.width_px, v * image.height_px)

            corners = [
                to_pixel(left, top),
                to_pixel(left, bottom),
                to_pixel(right, top),
                to_pixel(right, bottom),
            ]
            crop_box = (
                max(0, int(min(point[0] for point in corners))),
                max(0, int(min(point[1] for point in corners))),
                min(image.width_px, int(max(point[0] for point in corners) + 1)),
                min(image.height_px, int(max(point[1] for point in corners) + 1)),
            )
            if crop_box[2] <= crop_box[0] or crop_box[3] <= crop_box[1]:
                return True
            crop = Image.open(BytesIO(image.png)).convert("L").crop(crop_box)
            crop.thumbnail((256, 256))
            pixels = list(crop.getdata())
            if not pixels:
                return True
            dark_ratio = sum(pixel < 220 for pixel in pixels) / len(pixels)
            if dark_ratio >= 0.002:
                return True
        except Exception:  # noqa: BLE001 - unknown pixels cannot justify a blank pass
            return True
    return False


def add_full_page_quality_fallback(
    layout_regions: list[LayoutRegion],
    images: list[EmbeddedImage],
    *,
    page_size_pt: tuple[float, float],
    native_quality: float,
    page_number: int,
) -> list[LayoutRegion]:
    """Add full-page table OCR when a full-page scan has a weak native layer.

    Layout detectors can return a tight equipment-grid box while omitting the
    key/value form directly above it. In a scanned page with poor native text,
    the full image needs an independent OCR plan so those rows are not lost to
    the detector's crop geometry.
    """
    if native_quality >= 0.55 or not images:
        return layout_regions
    width, height = page_size_pt
    page_area = max(1.0, width * height)
    full_page_scan = any(
        max(0.0, min(width, image.bbox_pt[2]) - max(0.0, image.bbox_pt[0]))
        * max(0.0, min(height, image.bbox_pt[3]) - max(0.0, image.bbox_pt[1]))
        / page_area
        >= 0.80
        for image in images
    )
    if not full_page_scan:
        return layout_regions
    if any(
        region.region_id in {
            f"quality_fallback_table_p{page_number:03d}",
            f"quality_fallback_text_p{page_number:03d}",
        }
        for region in layout_regions
    ):
        return layout_regions
    # Form headers and equipment rows on the corpus EPI scans extend below
    # 30% of the page. Keep the whole upper form/table block in the table
    # prompt; the 30% split clipped later equipment rows and their values.
    boundary = height * 0.40
    return [
        *layout_regions,
        LayoutRegion(
            region_id=f"quality_fallback_table_p{page_number:03d}",
            label_raw="poor_native_form_and_grid",
            category="table",
            score=1.0,
            bbox_pt=(0.0, 0.0, width, boundary),
            reading_index=len(layout_regions),
            source="layout",
        ),
        LayoutRegion(
            region_id=f"quality_fallback_text_p{page_number:03d}",
            label_raw="poor_native_remaining_page",
            category="text",
            score=1.0,
            bbox_pt=(0.0, boundary, width, height),
            reading_index=len(layout_regions) + 1,
            source="layout",
        ),
    ]
