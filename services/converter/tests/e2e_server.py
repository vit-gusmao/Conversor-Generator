"""Isolated FastAPI entry point for browser E2E tests only.

The test process supplies a temporary data root and ``OLLAMA_FAKE=1``. Marking
worker options as internal allows those deterministic fake engines through the
same upload, queue, API, persistence, and export routes used by the product.
This module is never imported by the application entry point.
"""

from __future__ import annotations

import os

if os.environ.get("OLLAMA_FAKE") != "1":
    raise RuntimeError("The E2E backend entry point requires OLLAMA_FAKE=1.")
if os.environ.get("PACKAGED_RUNTIME", "false").lower() in {"1", "true", "yes"}:
    raise RuntimeError("The E2E backend entry point cannot run in packaged mode.")

from worker import tasks

_options_from = tasks._options_from


def _e2e_options_from(raw, probe=None):
    options = _options_from(raw, probe)
    options.internal_test_mode = True
    return options


tasks._options_from = _e2e_options_from

from api.main import app  # noqa: E402

__all__ = ["app"]
