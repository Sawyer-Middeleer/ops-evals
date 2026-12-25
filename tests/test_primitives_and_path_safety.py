"""Tests for primitives and parameterized PathPolicy safety helpers."""

from __future__ import annotations

import stat
from pathlib import Path
from types import SimpleNamespace

import pytest

from ops_evals.path_safety import (
    DEFAULT_POLICY,
    copy_permitted_tree,
    diff_manifest,
    file_manifest,
    linked,
    local_files,
    permitted,
    relative_path,
)
from ops_evals.primitives import digest, read_json, safe_id, save_json


def test_primitives_digest_safe_id_and_json_io(tmp_path: Path):
    assert digest({"b": 1, "a": 2}) == digest({"a": 2, "b": 1})
    assert safe_id("sales-procurement_1.0") == "sales-procurement_1.0"
    for bad in ("", ".", "..", "../escape", "bad/id", "bad id"):
        with pytest.raises(ValueError):
            safe_id(bad)

    target = tmp_path / "out.json"
    meta = save_json(target, {"ok": True, "val": 3})
    assert meta["bytes"] > 0
    assert read_json(target) == {"ok": True, "val": 3}
    with pytest.raises(FileExistsError):
        save_json(target, {"ok": False})


@pytest.mark.parametrize(
    "bad",
    ["", "/abs", "a/../b", "a/./b", r"win\sep", "CON.md", "dir/nul", "a:b", "trail "],
)
def test_relative_path_rejects_unsafe_paths(bad: str):
    with pytest.raises(ValueError):
        relative_path(bad)


def test_default_policy_is_generic_and_extensible():
    # Generic secret/VCS exclusions fail closed.
    for denied in (".git/config", "sub/.env", "sub/.env.local", "keys/id_ed25519", "a/server.pem", "../escape.md"):
        assert permitted(denied) is False
    assert permitted("notes/credentials.md") is True

    # No org-specific paths hardcoded in DEFAULT_POLICY.
    assert "private-journal" not in DEFAULT_POLICY.excluded_directories
    assert DEFAULT_POLICY.excluded_paths == ()
    assert permitted("private-journal/draft.md") is True

    org_policy = DEFAULT_POLICY.extend(
        excluded_directories=("private-journal",),
        excluded_paths=("private/ssh",),
    )
    assert permitted("private-journal/draft.md", policy=org_policy) is False
    assert permitted("org/private/ssh/config", policy=org_policy) is False
    assert permitted(r"C:\vault\Private-Journal\note.md", policy=org_policy) is False
    assert permitted("org/private/ssh-guide.md", policy=org_policy) is True


def test_linked_local_files_copy_tree_and_diff_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    src = tmp_path / "src"
    (src / "notes").mkdir(parents=True)
    (src / "notes" / "keep.md").write_text("# Keep\n", encoding="utf-8")
    (src / ".env").write_text("SECRET=1\n", encoding="utf-8")

    assert local_files(src) == ["notes/keep.md"]
    before = file_manifest(src)

    dst = tmp_path / "dst"
    copy_permitted_tree(src, dst)
    assert local_files(dst) == ["notes/keep.md"]
    assert not (dst / ".env").exists()

    (src / "notes" / "keep.md").write_text("# Updated\n", encoding="utf-8")
    (src / "notes" / "added.md").write_text("# Added\n", encoding="utf-8")
    diff = diff_manifest(src, before)
    assert diff["created"] == ["notes/added.md"]
    assert diff["modified"] == ["notes/keep.md"]
    assert diff["deleted"] == []
    assert diff["contents"]["notes/added.md"] == "# Added\n"

    # local_files and copy_permitted_tree both fail closed on file and directory symlinks.
    outside = tmp_path / "outside.md"
    outside.write_text("SECRET\n", encoding="utf-8")
    sym_file_src = tmp_path / "sym-file-src"
    sym_file_src.mkdir()
    (sym_file_src / "escape.md").symlink_to(outside)
    with pytest.raises(ValueError, match="Linked path denied"):
        local_files(sym_file_src)
    with pytest.raises(ValueError, match="Linked path denied"):
        copy_permitted_tree(sym_file_src, tmp_path / "dst-file-sym")

    outside_dir = tmp_path / "outside-dir"
    outside_dir.mkdir()
    (outside_dir / "leak.md").write_text("SECRET\n", encoding="utf-8")
    sym_dir_src = tmp_path / "sym-dir-src"
    sym_dir_src.mkdir()
    (sym_dir_src / "linked").symlink_to(outside_dir)
    with pytest.raises(ValueError, match="Linked path denied"):
        local_files(sym_dir_src)
    with pytest.raises(ValueError, match="Linked path denied"):
        copy_permitted_tree(sym_dir_src, tmp_path / "dst-dir-sym")

    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    monkeypatch.setattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", reparse_flag, raising=False)
    monkeypatch.setattr(
        Path,
        "lstat",
        lambda self: SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=reparse_flag),
    )
    assert linked(src / "notes" / "keep.md") is True
