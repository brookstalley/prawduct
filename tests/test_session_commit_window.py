"""`evidence.commits_since`: the commits made since an instant, cut on each commit's own date.

Git's `--since` and `--max-age` compare a date with the time now, the one kind of git option a
test runner cannot replay (P10 in `docs/test-determinism.md`), so the cut is made here on `%ct`.
These tests hold it to what `--since` selected, on a real repository: inclusive at the instant's own
second, nothing before it, and a history longer than one page.
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from lib import evidence

STAMP_EPOCH = 1_767_268_800  # 2026-01-01T12:00:00Z


def _commit_at(repo: Path, name: str, epoch: int, *args: str) -> str:
    (repo / name).write_text(name)
    subprocess.run(["git", "add", name], cwd=repo, check=True, capture_output=True)
    when = f"@{epoch} +0000"
    subprocess.run(
        ["git", "commit", "-q", "-m", name, *args], cwd=repo, check=True, capture_output=True,
        env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when},
    )
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=repo, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "main", "."], cwd=path, check=True, capture_output=True)
    return path


def test_the_cut_is_inclusive_at_the_instant_and_excludes_what_is_before_it(repo):
    before = _commit_at(repo, "before", STAMP_EPOCH - 1)
    at = _commit_at(repo, "at", STAMP_EPOCH)
    after = _commit_at(repo, "after", STAMP_EPOCH + 1)
    listed = evidence.commits_since(repo, STAMP_EPOCH)
    assert [row[0] for row in listed] == [after, at], "newest first, as git log lists them"
    assert before not in [row[0] for row in listed]
    assert listed[0][2] == STAMP_EPOCH + 1 and listed[0][3] == "after"
    assert listed[0][0].startswith(listed[0][1])


def test_a_history_longer_than_one_page_is_walked_to_the_instant(repo, monkeypatch):
    monkeypatch.setattr(evidence, "COMMITS_SINCE_PAGE", 2)
    old = [_commit_at(repo, f"old{i}", STAMP_EPOCH - 100 + i) for i in range(3)]
    new = [_commit_at(repo, f"new{i}", STAMP_EPOCH + i) for i in range(5)]
    listed = evidence.commits_since(repo, STAMP_EPOCH)
    assert [row[0] for row in listed] == list(reversed(new)), "five new commits span three pages of two"
    assert not set(old) & {row[0] for row in listed}


def test_the_walk_stops_at_the_first_page_that_ends_before_the_instant(repo, monkeypatch):
    monkeypatch.setattr(evidence, "COMMITS_SINCE_PAGE", 2)
    for i in range(6):
        _commit_at(repo, f"old{i}", STAMP_EPOCH - 100 + i)
    new = _commit_at(repo, "new", STAMP_EPOCH)
    calls = []
    real = evidence.run_git
    monkeypatch.setattr(evidence, "run_git", lambda *a, **k: calls.append(a) or real(*a, **k))
    assert [row[0] for row in evidence.commits_since(repo, STAMP_EPOCH)] == [new]
    assert len(calls) == 1, "one page ends in a commit older than the instant: nothing further is read"


def test_merges_are_listed_unless_excluded(repo):
    _commit_at(repo, "base", STAMP_EPOCH)
    subprocess.run(["git", "checkout", "-q", "-b", "side"], cwd=repo, check=True, capture_output=True)
    _commit_at(repo, "side", STAMP_EPOCH + 1)
    subprocess.run(["git", "checkout", "-q", "main"], cwd=repo, check=True, capture_output=True)
    _commit_at(repo, "main2", STAMP_EPOCH + 2)
    when = f"@{STAMP_EPOCH + 3} +0000"
    subprocess.run(
        ["git", "merge", "-q", "--no-ff", "-m", "merge", "side"], cwd=repo, check=True,
        capture_output=True, env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when},
    )
    subjects = [row[3] for row in evidence.commits_since(repo, STAMP_EPOCH)]
    assert "merge" in subjects
    assert "merge" not in [row[3] for row in evidence.commits_since(repo, STAMP_EPOCH, no_merges=True)]


def test_git_that_cannot_list_answers_none_and_not_an_empty_history(tmp_path):
    assert evidence.commits_since(tmp_path, STAMP_EPOCH) is None


def test_it_selects_what_since_the_instant_selected(repo):
    """The equivalence the swap rests on, asked of git itself (this test is the one place the
    option is used, and so the one that cannot be reused from a cache)."""
    for i in range(4):
        _commit_at(repo, f"c{i}", STAMP_EPOCH - 2 + i)
    by_git = subprocess.run(
        ["git", "log", "--format=%H", "--since=2026-01-01T12:00:00Z"], cwd=repo, check=True,
        capture_output=True, text=True,
    ).stdout.split()
    assert [row[0] for row in evidence.commits_since(repo, STAMP_EPOCH)] == by_git


def test_a_subject_with_a_line_separator_is_one_record(repo):
    """`str.splitlines` cuts at form feed and U+2028 too; a commit subject may carry either."""
    sha = _commit_at(repo, "odd", STAMP_EPOCH, "-m", "second paragraph")
    subprocess.run(
        ["git", "commit", "-q", "--amend", "-m", "fix\u2028thing\x0cmore"], cwd=repo, check=True,
        capture_output=True, env={**os.environ, "GIT_COMMITTER_DATE": f"@{STAMP_EPOCH} +0000"},
    )
    listed = evidence.commits_since(repo, STAMP_EPOCH)
    assert listed is not None and len(listed) == 1
    assert listed[0][3] == "fix\u2028thing\x0cmore"
    assert listed[0][0] != sha, "control: the amend made a new commit, so the subject read is the new one"


def test_a_head_that_moves_between_pages_does_not_repeat_or_lose_commits(repo, monkeypatch):
    monkeypatch.setattr(evidence, "COMMITS_SINCE_PAGE", 2)
    made = [_commit_at(repo, f"c{i}", STAMP_EPOCH + i) for i in range(5)]
    real = evidence.run_git
    state = {"logs": 0}

    def moving(project_dir, *args, **kwargs):
        if args[:1] == ("log",):
            state["logs"] += 1
            if state["logs"] == 2:  # a commit lands after the first page was read
                _commit_at(repo, "late", STAMP_EPOCH + 99)
        return real(project_dir, *args, **kwargs)

    monkeypatch.setattr(evidence, "run_git", moving)
    listed = evidence.commits_since(repo, STAMP_EPOCH)
    assert [row[0] for row in listed] == list(reversed(made)), "the walk stays on the HEAD it began at"
