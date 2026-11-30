"""Bounded, one-level directory browser for granted source roots."""

from __future__ import annotations

import os
import time
from pathlib import Path

from sources.path_policy import PathPolicyError, resolve_source_path

MAX_TREE_ENTRIES = 500
TREE_TIMEOUT_SECONDS = 2.0


def list_source_tree(root_canonical_path: str, relative_path: str = "") -> list[dict]:
    """Return direct child directories and immediate PDF counts.

    Hidden directories and all symlink/reparse directories are omitted. Work
    is bounded by both entry count and elapsed time so network or very large
    folders cannot hold an API worker indefinitely.
    """
    base = resolve_source_path(root_canonical_path, relative_path, allow_empty=True)
    root_real = os.path.realpath(root_canonical_path)
    if not base.is_dir():
        raise ValueError("path must identify a directory")
    started = time.monotonic()
    results: list[dict] = []
    try:
        with os.scandir(base) as entries:
            for index, entry in enumerate(entries):
                if index >= MAX_TREE_ENTRIES or time.monotonic() - started >= TREE_TIMEOUT_SECONDS:
                    break
                if entry.name.startswith(".") or not entry.is_dir(follow_symlinks=False):
                    continue
                try:
                    if entry.is_symlink():
                        continue
                    child = Path(entry.path)
                    # Windows junction/reparse dirs can report is_dir(False).
                    st = entry.stat(follow_symlinks=False)
                    if getattr(st, "st_file_attributes", 0) & 0x400:
                        continue
                    resolve_source_path(root_canonical_path, str(child.relative_to(Path(root_canonical_path))).replace("\\", "/"), allow_empty=True)
                    if os.path.commonpath([root_real, os.path.realpath(child)]) != root_real:
                        continue
                    pdf_count = 0
                    has_children = False
                    with os.scandir(child) as children:
                        for child_index, nested in enumerate(children):
                            if child_index >= MAX_TREE_ENTRIES or time.monotonic() - started >= TREE_TIMEOUT_SECONDS:
                                break
                            if nested.name.startswith("."):
                                continue
                            if nested.is_dir(follow_symlinks=False):
                                if not nested.is_symlink():
                                    nested_stat = nested.stat(follow_symlinks=False)
                                    if not (getattr(nested_stat, "st_file_attributes", 0) & 0x400):
                                        has_children = True
                            elif nested.is_file(follow_symlinks=False) and nested.name.casefold().endswith(".pdf"):
                                pdf_count += 1
                    relative = (Path(relative_path) / entry.name).as_posix().lstrip("./")
                    results.append({
                        "name": entry.name,
                        "relative_path": relative,
                        "pdf_count_direct": pdf_count,
                        "has_children": has_children,
                    })
                except (OSError, ValueError, PathPolicyError):
                    continue
    except OSError as exc:
        raise ValueError("directory is not accessible") from exc
    return sorted(results, key=lambda item: item["name"].casefold())


__all__ = ["list_source_tree", "MAX_TREE_ENTRIES", "TREE_TIMEOUT_SECONDS"]
