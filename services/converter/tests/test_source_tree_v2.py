from pathlib import Path

from sources.path_policy import PathPolicyError
from sources.tree import list_source_tree


def test_tree_lists_only_directories_and_counts_direct_pdfs(tmp_path: Path):
    (tmp_path / "2025").mkdir()
    (tmp_path / "2025" / "a.pdf").write_bytes(b"pdf")
    (tmp_path / "2025" / "B.PDF").write_bytes(b"pdf")
    (tmp_path / "2025" / "child").mkdir()
    (tmp_path / "2025" / "child" / "nested.pdf").write_bytes(b"pdf")
    (tmp_path / "readme.txt").write_text("skip")

    items = list_source_tree(str(tmp_path), "")

    assert items == [{
        "name": "2025", "relative_path": "2025", "pdf_count_direct": 2, "has_children": True
    }]


def test_tree_refuses_parent_and_symlink_escape(tmp_path: Path):
    root = tmp_path / "root"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "secret.pdf").write_bytes(b"secret")
    (root / "escape").symlink_to(outside, target_is_directory=True)

    try:
        list_source_tree(str(root), "../outside")
    except (ValueError, PathPolicyError):
        pass
    else:
        raise AssertionError("parent traversal must be rejected")

    assert list_source_tree(str(root), "") == []
