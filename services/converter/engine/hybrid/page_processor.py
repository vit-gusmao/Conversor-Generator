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

logger = logging.getLogger(__name__)


class HybridPreflightError(RuntimeError):
    """A strict-mode requirement is missing (model, layout, service)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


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
        timings["layout"] = int((time.monotonic() - t0) * 1000)

        # -- 5. plan --------------------------------------------------------
        plans, coverage = self._planner.plan_page(
            page_size_pt=page_size_pt,
            layout_regions=layout_regions,
            words=words,
            images=images,
            settings=self.settings,
        )

        # -- 6. OCR per region/tile/imagem ----------------------------------
        t0 = time.monotonic()
        fused: list[FusedRegion] = []
        images_read = 0
        for index, plan in enumerate(plans):
            if cancel_check is not None:
                try:
                    if cancel_check():
                        raise _Cancelled()
                except Exception:  # noqa: BLE001 - a broken check never blocks
                    pass
            if progress is not None:
                progress(
                    f"Página {page_no + 1} · região {index + 1}/{len(plans)}",
                )
            region_ocr = self._read_region(doc, page_no, plan, images_by_id=images)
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
                return None
            return self._call_vlm(image, kind, region.region_id, tiles=1, model=model_name)

        region_id = region.region_id
        lines: list[str] = []
        raw_parts: list[str] = []
        duration = 0
        tiles = 0
        table = None
        latex = None
        for tile in plan.tiles:
            tiles += 1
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
            if region_result is None or region_result.error is not None:
                continue
            lines.extend(region_result.lines)
            raw_parts.append(region_result.raw_text)
            duration += region_result.duration_ms
        if not lines and not raw_parts:
            return None
        lines = deduplicate_tile_lines(lines)
        parsed_table = None
        if kind == "table" and raw_parts:
            parsed_table = self.vlm.table_of(
                type("R", (), {"raw": "\n".join(raw_parts), "text": "\n".join(lines)})()
            )
        return RegionOcrResult(
            region_id=region_id,
            raw_text="\n".join(raw_parts),
            lines=lines,
            table=parsed_table,
            latex=latex,
            duration_ms=duration,
            model=model_name,
            tiles=tiles,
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
            result = self.vlm.recognize(png, kind=kind)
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
        if kind == "table":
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
