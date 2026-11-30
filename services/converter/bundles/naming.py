"""Bundle naming: Windows-safe names with collision suffixes (plano 03/D3)."""

from __future__ import annotations

import re

_MAX_STEM = 120
_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


def sanitize_component(name: str) -> str:
    """One path component: sanitised, truncated, never a reserved name."""
    stem = _FORBIDDEN.sub("_", (name or "").strip())
    stem = stem.strip(" .")
    base, dot, extension = stem.rpartition(".")
    if base.upper() in _RESERVED:
        base = f"_{base}"
    if dot and len(extension) <= 12:
        stem = f"{base[:_MAX_STEM]}.{extension}" if base else stem
    else:
        stem = stem[:_MAX_STEM]
    stem = stem.strip(" .")
    return stem or "documento"


def unique_path(parent: str, filename: str, taken: set[str]) -> str:
    """`nome (2).ext` style collision resolution inside one folder."""
    candidate = sanitize_component(filename)
    key = f"{parent}/{candidate}".casefold()
    if key not in taken:
        taken.add(key)
        return f"{parent}/{candidate}" if parent else candidate
    stem, dot, extension = candidate.rpartition(".")
    base = stem if dot else candidate
    extension = f".{extension}" if dot else ""
    counter = 2
    while True:
        candidate = f"{base} ({counter}){extension}"
        key = f"{parent}/{candidate}".casefold()
        if key not in taken:
            taken.add(key)
            return f"{parent}/{candidate}" if parent else candidate
        counter += 1
