"""The scratch repository `_shared_ignore_matches` asks git in, where there is no work tree.

It is built under the system temp directory, and what it leaves behind there is the contract:
nothing. The removal names every path in full (not `shutil.rmtree`'s bare relative names, which a
runner cannot place), so the removal is its own code and gets its own test.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest

from lib import core


def _ask(target: Path) -> dict | None:
    return core._shared_ignore_matches(target, "*.log\n", ["a.log", "b.txt"])


def test_the_scratch_repository_is_removed_whole(tmp_path, monkeypatch):
    scratch_base = tmp_path / "scratch-base"
    scratch_base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch_base))
    target = tmp_path / "not-a-repo"
    target.mkdir()
    answer = _ask(target)
    assert answer is not None and set(answer) == {"a.log"}, "control: git was asked and answered"
    assert list(scratch_base.iterdir()) == [], "the scratch repository (its .git too) must not outlive the call"


def test_a_removal_that_fails_leaves_the_answer_standing(tmp_path, monkeypatch):
    scratch_base = tmp_path / "scratch-base"
    scratch_base.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch_base))
    monkeypatch.setattr(os, "rmdir", lambda path: (_ for _ in ()).throw(PermissionError(path)))
    target = tmp_path / "not-a-repo"
    target.mkdir()
    answer = _ask(target)
    assert answer is not None and set(answer) == {"a.log"}


def test_the_removal_takes_a_symlink_and_not_what_it_points_at(tmp_path):
    keep = tmp_path / "keep"
    keep.mkdir()
    (keep / "precious").write_text("x")
    root = tmp_path / "root"
    (root / "sub").mkdir(parents=True)
    (root / "sub" / "file").write_text("y")
    os.symlink(keep, root / "link")
    core._remove_scratch_tree(root)
    assert not root.exists()
    assert (keep / "precious").read_text() == "x", "a symlink to a directory is unlinked, never followed"


@pytest.mark.non_root
def test_a_read_only_entry_is_opened_up_and_removed(tmp_path):
    root = tmp_path / "root"
    (root / "ro-dir").mkdir(parents=True)
    (root / "ro-dir" / "file").write_text("x")
    (root / "ro-dir").chmod(0o500)
    try:
        core._remove_scratch_tree(root)
    finally:
        if (root / "ro-dir").exists():
            (root / "ro-dir").chmod(0o700)
    assert not root.exists()
