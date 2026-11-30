"""Application configuration.

Every value is read from environment variables (see the repository `.env.example`
for the full list).  Nothing here requires a network service: the defaults are
chosen so that the whole converter runs with a single `uvicorn` process, SQLite
and the local filesystem.
"""

from __future__ import annotations

import os
from functools import lru_cache
import os
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_DIR = Path(__file__).resolve().parent


def _env_files() -> tuple[str, ...]:
    """Load the monorepo `.env` first, then the service-local one."""
    candidates = [SERVICE_DIR.parent.parent / ".env", SERVICE_DIR / ".env"]
    return tuple(str(p) for p in candidates if p.exists()) or (".env",)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_env_files(),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # -- runtime -----------------------------------------------------------
    runtime_mode: str = Field(default="standalone", alias="RUNTIME_MODE")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    converter_port: int = Field(default=8000, alias="CONVERTER_PORT")
    web_origin: str = Field(default="http://localhost:5173", alias="WEB_ORIGIN")
    allow_origins: str = Field(
        default="http://localhost:5173,http://localhost:3000", alias="ALLOWED_ORIGINS"
    )

    # -- storage -----------------------------------------------------------
    converter_database_url: str = Field(
        default="sqlite:///./data/converter.db", alias="CONVERTER_DATABASE_URL"
    )
    storage_backend: str = Field(default="local", alias="STORAGE_BACKEND")
    storage_local_root: str = Field(default="./data/storage", alias="STORAGE_LOCAL_ROOT")
    s3_endpoint: str | None = Field(default=None, alias="S3_ENDPOINT")
    s3_region: str = Field(default="us-east-1", alias="S3_REGION")
    s3_access_key: str | None = Field(default=None, alias="S3_ACCESS_KEY")
    s3_secret_key: str | None = Field(default=None, alias="S3_SECRET_KEY")
    s3_bucket: str = Field(default="pdf2x", alias="S3_BUCKET")
    s3_secure: bool = Field(default=False, alias="S3_SECURE")

    # -- queue -------------------------------------------------------------
    converter_queue: str = Field(default="inline", alias="CONVERTER_QUEUE")
    converter_workers: int = Field(default=2, alias="CONVERTER_WORKERS")
    #: Whole-document wall-clock limit. 0 disables it: a document is no longer
    #: bounded by time, only each OCR call and each unit have their own timeout.
    converter_task_timeout_seconds: int = Field(
        default=0, alias="CONVERTER_TASK_TIMEOUT_SECONDS"
    )
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")

    # -- limits ------------------------------------------------------------
    #: Deprecated page ceiling. `None` (the default) means the whole document
    #: is processed. A positive value is *not* applied while the full-document
    #: pipeline is enabled; it is only honoured as a legacy compatibility cap.
    converter_max_pages: int | None = Field(default=None, alias="CONVERTER_MAX_PAGES")
    converter_max_pdf_bytes: int = Field(
        default=52_428_800, alias="CONVERTER_MAX_PDF_BYTES"
    )
    converter_render_dpi: int = Field(default=300, alias="CONVERTER_RENDER_DPI")
    converter_ocr_enabled: bool = Field(default=True, alias="CONVERTER_OCR_ENABLED")
    converter_ocr_min_confidence: float = Field(
        default=0.45, alias="CONVERTER_OCR_MIN_CONFIDENCE"
    )
    converter_ocr_max_pixels: int = Field(
        default=40_000_000, alias="CONVERTER_OCR_MAX_PIXELS"
    )
    converter_max_fallback_attempts: int = Field(
        default=2, alias="CONVERTER_MAX_FALLBACK_ATTEMPTS"
    )
    # -- generalized ingestion --------------------------------------------
    #: Frame/pixel budgets are resource guards, not page-count ceilings.
    converter_max_image_frames: int = Field(default=500, alias="CONVERTER_MAX_IMAGE_FRAMES")
    converter_max_image_megapixels: float = Field(
        default=40.0, alias="CONVERTER_MAX_IMAGE_MEGAPIXELS"
    )
    converter_max_job_megapixels: float = Field(
        default=200.0, alias="CONVERTER_MAX_JOB_MEGAPIXELS"
    )

    # -- large documents / batches -----------------------------------------
    #: Master switch for incremental full-document processing.
    large_document_pipeline_enabled: bool = Field(
        default=True, alias="LARGE_DOCUMENT_PIPELINE_ENABLED"
    )
    batch_upload_enabled: bool = Field(default=True, alias="BATCH_UPLOAD_ENABLED")
    #: `None` means "no product ceiling on files per batch".
    max_files_per_batch: int | None = Field(default=None, alias="MAX_FILES_PER_BATCH")
    upload_part_bytes: int = Field(default=8_388_608, alias="UPLOAD_PART_BYTES")
    upload_concurrency: int = Field(default=3, alias="UPLOAD_CONCURRENCY")
    upload_session_ttl_hours: int = Field(default=24, alias="UPLOAD_SESSION_TTL_HOURS")
    #: Reuse per-page checkpoints when the same run is re-executed after a crash.
    checkpoint_reuse_enabled: bool = Field(default=True, alias="CHECKPOINT_REUSE_ENABLED")
    #: Pages processed per checkpoint window. Affects fairness/latency only.
    converter_page_window: int = Field(default=25, alias="CONVERTER_PAGE_WINDOW")
    converter_target_formats: str = Field(
        default="xlsx,txt,csv,fields_xlsx,fields_csv", alias="CONVERTER_TARGET_FORMATS"
    )

    # -- assistant (local Qwen3.5 9B via Ollama) -------------------------
    # --- Upgrade feature flags (published through /capabilities) ------------
    # Enabling/disabling never deletes definitions or history; disabled
    # features reject new work and explain the state.
    source_imports_enabled: bool = Field(default=True, alias="SOURCE_IMPORTS_ENABLED")
    spreadsheet_input_enabled: bool = Field(default=True, alias="SPREADSHEET_INPUT_ENABLED")
    automation_executor_enabled: bool = Field(
        default=False, alias="AUTOMATION_EXECUTOR_ENABLED"
    )
    desktop_host_enabled: bool = Field(default=False, alias="DESKTOP_HOST_ENABLED")
    #: Per-start secret the Electron host presents as `x-desktop-host` on every
    #: HTTP request (see api/desktop_guard.py). Never logged, never sent to a page.
    desktop_bootstrap_secret: str | None = Field(
        default=None, alias="DESKTOP_BOOTSTRAP_SECRET"
    )
    automation_poll_seconds: float = Field(default=5.0, alias="AUTOMATION_POLL_SECONDS")
    automation_history_retention_days: int = Field(
        default=90, alias="AUTOMATION_HISTORY_RETENTION_DAYS"
    )
    automation_failure_retention_days: int = Field(
        default=7, alias="AUTOMATION_FAILURE_RETENTION_DAYS"
    )

    assistant_enabled: bool = Field(default=True, alias="ASSISTANT_ENABLED")
    assistant_provider: str = Field(default="ollama", alias="ASSISTANT_PROVIDER")
    assistant_host: str = Field(default="127.0.0.1", alias="ASSISTANT_HOST")
    assistant_port: int = Field(default=11434, alias="ASSISTANT_PORT")
    assistant_model: str = Field(default="qwen3.5:9b-q4_K_M", alias="ASSISTANT_MODEL")
    # Keep the Qwen 9B default within Ollama's documented 4K tier below 24 GiB VRAM.
    # Operators with more memory can raise ASSISTANT_CONTEXT_TOKENS explicitly.
    assistant_context_tokens: int = Field(
        default=4096, alias="ASSISTANT_CONTEXT_TOKENS", ge=1024, le=32768
    )
    assistant_max_output_tokens: int = Field(
        default=2048, alias="ASSISTANT_MAX_OUTPUT_TOKENS"
    )
    # None leaves Ollama's automatic placement intact. Set this only for the
    # assistant model when the host needs bounded GPU residency for other models.
    assistant_num_gpu: int | None = Field(
        default=None, alias="ASSISTANT_NUM_GPU", ge=0, le=128
    )
    # Lower batch sizes reduce llama.cpp prompt-evaluation workspace on hosts
    # whose Windows commit headroom is constrained.
    assistant_num_batch: int | None = Field(
        default=None, alias="ASSISTANT_NUM_BATCH", ge=1, le=2048
    )
    assistant_timeout_seconds: int = Field(default=120, alias="ASSISTANT_TIMEOUT_SECONDS")
    assistant_max_concurrent: int = Field(default=1, alias="ASSISTANT_MAX_CONCURRENT")
    #: Qwen3.5 emits a separate `thinking` stream by default. It is disabled so
    #: the answer content is not starved of tokens; enable only for debugging.
    assistant_thinking: bool = Field(default=False, alias="ASSISTANT_THINKING")
    assistant_temperature: float = Field(default=0.2, alias="ASSISTANT_TEMPERATURE")
    assistant_keep_alive: str = Field(default="0", alias="ASSISTANT_KEEP_ALIVE")
    assistant_require_sources: bool = Field(default=True, alias="ASSISTANT_REQUIRE_SOURCES")
    assistant_send_images: bool = Field(default=True, alias="ASSISTANT_SEND_IMAGES")

    @field_validator("assistant_model")
    @classmethod
    def _reject_deprecated_assistant_models(cls, value: str) -> str:
        if (value or "").strip().lower() in {"qwen3.5:4b", "nomic-embed-text"}:
            raise ValueError("ASSISTANT_MODEL_DEPRECATED: use 'qwen3.5:9b-q4_K_M'")
        return value

    @model_validator(mode="before")
    @classmethod
    def _reject_legacy_embedding_model(cls, values):
        if isinstance(values, dict) and str(values.get("EMBEDDING_MODEL", "")).strip().lower() == "nomic-embed-text":
            raise ValueError("ASSISTANT_MODEL_DEPRECATED: nomic-embed-text embeddings are no longer supported")
        return values

    @field_validator("assistant_keep_alive", "ocr_vlm_keep_alive")
    @classmethod
    def _require_immediate_ollama_unload(cls, value: str) -> str:
        if value.strip() != "0":
            raise ValueError("Ollama keep_alive must be 0 so the model unloads after each response")
        return "0"

    # -- OCR: MiniCPM-OCR via Ollama (visão, GPU) ---------------------------
    # O modelo híbrido obrigatório (plano 01). O validador rejeita os
    # modelos descontinuados (glm-ocr*, gemma*) com OCR_MODEL_DEPRECATED.
    #: Interruptor do pipeline híbrido (perfil desktop). O padrão é ligado;
    #: desligado, páginas digitalizadas falham com aviso explícito (nunca
    #: degradam silenciosamente). Não aparece na UI web (plano 01/D2).
    ocr_vlm_enabled: bool = Field(default=True, alias="OCR_VLM_ENABLED")
    ocr_vlm_model: str = Field(default="openbmb/minicpm-ocr1.0:f16", alias="OCR_VLM_MODEL")
    ocr_vlm_host: str = Field(default="127.0.0.1", alias="OCR_VLM_HOST")
    ocr_vlm_port: int = Field(default=11434, alias="OCR_VLM_PORT")
    ocr_vlm_timeout_seconds: int = Field(default=300, alias="OCR_VLM_TIMEOUT_SECONDS")
    ocr_vlm_num_ctx: int = Field(default=8192, alias="OCR_VLM_NUM_CTX")
    ocr_vlm_num_predict: int = Field(default=4096, alias="OCR_VLM_NUM_PREDICT")
    ocr_vlm_keep_alive: str = Field(default="0", alias="OCR_VLM_KEEP_ALIVE")
    ocr_vlm_num_gpu: int | None = Field(default=None, alias="OCR_VLM_NUM_GPU")
    ocr_vlm_max_concurrent: int = Field(default=1, alias="OCR_VLM_MAX_CONCURRENT")
    #: P6-D4: clients determinísticos para testes/e2e; recusado no build empacotado.
    ollama_fake: bool = Field(default=False, alias="OLLAMA_FAKE")
    #: Set by the desktop entry for packaged runs; fakes refuse it (P6-D4).
    packaged_runtime: bool = Field(default=False, alias="PACKAGED_RUNTIME")

    # -- layout: PP-DocLayoutV3 --------------------------------------------
    layout_model_dir: str = Field(default="", alias="LAYOUT_MODEL_DIR")
    layout_score_threshold: float = Field(default=0.45, alias="LAYOUT_SCORE_THRESHOLD")
    layout_base_dpi: int = Field(default=144, alias="LAYOUT_BASE_DPI")
    #: auto = ORT → transformers → erro explícito (ajuste D-A1 registrado no
    #: RELATORIO-EXECUCAO: onnxruntime não tem wheels para Python 3.15 nesta
    #: máquina, então o produto usa TransformersLayoutDetector via torch CPU).
    layout_backend: str = Field(default="auto", alias="LAYOUT_BACKEND")

    # -- hybrid pipeline (plano 01) ----------------------------------------
    hybrid_strict: bool = Field(default=True, alias="HYBRID_STRICT")
    hybrid_target_xheight_px: float = Field(default=28.0, alias="HYBRID_TARGET_XHEIGHT_PX")
    hybrid_min_dpi: int = Field(default=150, alias="HYBRID_MIN_DPI")
    hybrid_max_dpi: int = Field(default=600, alias="HYBRID_MAX_DPI")
    hybrid_max_crop_side: int = Field(default=1792, alias="HYBRID_MAX_CROP_SIDE")
    hybrid_max_crop_pixels: int = Field(default=3_200_000, alias="HYBRID_MAX_CROP_PIXELS")
    hybrid_tile_overlap: float = Field(default=0.12, alias="HYBRID_TILE_OVERLAP")
    hybrid_agree_ratio: float = Field(default=0.92, alias="HYBRID_AGREE_RATIO")
    hybrid_mixed_ratio: float = Field(default=0.60, alias="HYBRID_MIXED_RATIO")
    hybrid_min_image_px: int = Field(default=24, alias="HYBRID_MIN_IMAGE_PX")
    hybrid_min_image_area_ratio: float = Field(default=0.005, alias="HYBRID_MIN_IMAGE_AREA_RATIO")
    hybrid_cache_max_mb: int = Field(default=2048, alias="HYBRID_CACHE_MAX_MB")
    hybrid_save_crops: bool = Field(default=False, alias="HYBRID_SAVE_CROPS")

    # -- security ----------------------------------------------------------
    converter_internal_token: str = Field(
        default="dev-internal-token-change-me", alias="CONVERTER_INTERNAL_TOKEN"
    )
    jwt_secret: str = Field(default="dev-jwt-secret-change-me", alias="JWT_SECRET")
    jwt_expires_in_seconds: int = Field(default=604800, alias="JWT_EXPIRES_IN_SECONDS")
    auth_mode: str = Field(default="optional", alias="AUTH_MODE")

    # -- retry/retention ---------------------------------------------------
    retention_pdf_days: int = Field(default=7, alias="RETENTION_PDF_DAYS")
    retention_xlsx_days: int = Field(default=30, alias="RETENTION_XLSX_DAYS")
    retention_audit_days: int = Field(default=90, alias="RETENTION_AUDIT_DAYS")
    artifact_compression: bool = Field(default=True, alias="ARTIFACT_COMPRESSION")

    # -- integration -------------------------------------------------------
    converter_public_url: str = Field(
        default="http://localhost:8000", alias="CONVERTER_PUBLIC_URL"
    )
    public_api_url: str = Field(default="http://localhost:3000", alias="PUBLIC_API_URL")
    converter_callback_url: str | None = Field(
        default=None, alias="CONVERTER_CALLBACK_URL"
    )
    upload_max_bytes: int = Field(default=52_428_800, alias="UPLOAD_MAX_BYTES")
    #: Deprecated page ceiling (see `converter_max_pages`).
    upload_max_pages: int | None = Field(default=None, alias="UPLOAD_MAX_PAGES")

    @field_validator("ocr_vlm_model")
    @classmethod
    def _reject_deprecated_ocr(cls, v: str) -> str:
        # Plano 01/D1: modelos descontinuados não têm alias nem compatibilidade.
        import re

        if re.search(r"(glm-ocr|gemma)", v or "", flags=re.IGNORECASE):
            raise ValueError(
                "OCR_MODEL_DEPRECATED: modelo de OCR descontinuado; "
                "use 'openbmb/minicpm-ocr1.0:f16'"
            )
        return v

    @field_validator("layout_model_dir", mode="before")
    @classmethod
    def _default_layout_dir(cls, v: str | None) -> str:
        if v:
            return v
        return ""  # resolved lazily via layout_model_dir_resolved

    @property
    def layout_model_dir_resolved(self) -> Path:
        if self.layout_model_dir:
            return Path(self.layout_model_dir)
        return self.data_dir / "models" / "layout" / "pp-doclayoutv3"

    @field_validator("layout_backend")
    @classmethod
    def _layout_backend(cls, v: str) -> str:
        v = (v or "auto").lower()
        if v not in {"auto", "onnx", "transformers", "fake"}:
            raise ValueError("LAYOUT_BACKEND must be auto|onnx|transformers|fake")
        return v

    @field_validator("hybrid_strict")
    @classmethod
    def _hybrid_strict_required(cls, v: bool) -> bool:
        if not v:
            raise ValueError("HYBRID_STRICT cannot be disabled for PDF conversions")
        return v

    @field_validator("runtime_mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        v = (v or "standalone").lower()
        if v not in {"standalone", "full"}:
            raise ValueError("RUNTIME_MODE must be 'standalone' or 'full'")
        return v

    @field_validator("storage_backend")
    @classmethod
    def _storage(cls, v: str) -> str:
        v = (v or "local").lower()
        if v not in {"local", "s3"}:
            raise ValueError("STORAGE_BACKEND must be 'local' or 's3'")
        return v

    @property
    def ocr_vlm_base_url(self) -> str:
        return f"http://{self.ocr_vlm_host}:{self.ocr_vlm_port}"

    @property
    def assistant_base_url(self) -> str:
        return f"http://{self.assistant_host}:{self.assistant_port}"

    def target_formats(self) -> list[str]:
        raw = (self.converter_target_formats or "").split(",")
        allowed = {"xlsx", "txt", "csv", "fields_xlsx", "fields_csv"}
        result = [item.strip().lower() for item in raw if item.strip()]
        return [item for item in result if item in allowed] or ["xlsx"]

    @property
    def insecure_default_secrets(self) -> list[str]:
        """Secrets still set to their documented development defaults.

        They are kept as defaults so the standalone mode needs zero setup, but
        a deployment that exposes the service must replace them.
        """
        insecure: list[str] = []
        if self.converter_internal_token == "dev-internal-token-change-me":
            insecure.append("CONVERTER_INTERNAL_TOKEN")
        if self.jwt_secret == "dev-jwt-secret-change-me":
            insecure.append("JWT_SECRET")
        return insecure

    @property
    def origins(self) -> list[str]:
        return [o.strip() for o in self.allow_origins.split(",") if o.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.converter_database_url.startswith("sqlite")

    @property
    def data_dir(self) -> Path:
        # Packaged desktop passes an absolute APP_DATA_DIR before import.
        explicit = os.environ.get("APP_DATA_DIR")
        if explicit:
            return Path(explicit)
        if self.is_sqlite:
            raw = self.converter_database_url.replace("sqlite:///", "")
            p = Path(raw)
            if not p.is_absolute():
                p = SERVICE_DIR / p
            return p.parent
        return SERVICE_DIR / "data"

    @property
    def storage_dir(self) -> Path:
        explicit = os.environ.get("APP_DATA_DIR")
        if explicit and not Path(self.storage_local_root).is_absolute():
            return Path(explicit) / "storage"
        p = Path(self.storage_local_root)
        if not p.is_absolute():
            p = SERVICE_DIR / p
        return p

    def max_pages(self) -> int | None:
        """Effective page ceiling, or `None` for "process everything".

        The full-document pipeline never truncates. A positive value in the
        environment is kept only so an operator that explicitly disables the
        new pipeline keeps the old behaviour; it also produces a deprecation
        warning (see `deprecated_page_limits`).
        """
        if self.large_document_pipeline_enabled:
            return None
        configured = [v for v in (self.converter_max_pages, self.upload_max_pages) if v]
        return min(configured) if configured else None

    @property
    def deprecated_page_limits(self) -> dict[str, int]:
        """Configured page ceilings that no longer apply to the default flow."""
        found: dict[str, int] = {}
        if self.converter_max_pages:
            found["CONVERTER_MAX_PAGES"] = int(self.converter_max_pages)
        if self.upload_max_pages:
            found["UPLOAD_MAX_PAGES"] = int(self.upload_max_pages)
        return found

    def max_bytes(self) -> int:
        return min(self.converter_max_pdf_bytes, self.upload_max_bytes)

    def ensure_dirs(self) -> None:
        for path in (self.data_dir, self.storage_dir):
            path.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.ensure_dirs()
    return settings


settings = get_settings()

__all__ = ["Settings", "get_settings", "settings", "SERVICE_DIR"]
