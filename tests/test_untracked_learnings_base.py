"""The learnings size cap in a repo whose rules files and state file git ignores.

A public repo can keep its learnings private by ignoring ``.claude/rules/`` and
``.prawduct/project-state.yaml``. Git's base tree then holds neither side of the
cap's comparison, so what stood when the session began is recorded at the session
boundary (``record_lint.record_session_base``) and answers for those files alone.
A tracked file's witness stays git, which ``test_record_lint.py`` covers.

Every fixture takes its record by running the real session boundary, so a record
the hook does not write, or writes in a shape the check cannot read, fails here.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"

sys.path.insert(0, str(ROOT))
from lib import evidence, learnings_compact, learnings_files, record_lint  # noqa: E402
from conftest import scrubbed_env  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402

RECORD = ".session-learnings-base.json"
CAP = learnings_files.CORE_CAP_KB * 1024
AREA_BUDGET = record_lint._LEARNINGS_BUDGET_DEFAULT_KB * 1024
CORE = learnings_files.CORE_NAME
APPROVED = 'learnings_budgets:\n  core.md: {kb: 16, reason: "the owner\'s", owner_approved: 2026-12-01}\n'


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, timeout=15, check=True
    ).stdout.strip()


def _repo(tmp_path: Path, ignore: str = ".claude/rules/\n.prawduct/project-state.yaml\n") -> Path:
    repo = tmp_path / "repo"
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    (repo / ".gitignore").write_text(ignore)
    (repo / "code.py").write_text("x = 1\n")
    _state(repo)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    return repo


def _state(repo: Path, budgets: str = "") -> None:
    (repo / ".prawduct" / "project-state.yaml").write_text(f"project_name: t\n{budgets}")


def _rules(repo: Path, name: str, size: int) -> None:
    path = repo / learnings_files.RULES_DIR_REL / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * size)


def _run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        *args,
        cwd=repo,
        env=scrubbed_env(
            home,
            CLAUDE_PROJECT_DIR=str(repo),
            CLAUDE_PLUGIN_ROOT=str(ROOT),
            PATH=os.environ.get("PATH", "/usr/bin:/bin"),
        ),
    )


def _begin_session(repo: Path) -> subprocess.CompletedProcess:
    result = _run(repo, "clear", "--session-start")
    assert result.returncode == 0, result.stderr
    return result


def _over(repo: Path) -> list[str]:
    """The over-budget findings' details, measured as Stop measures them."""
    findings, unchecked, _ = record_lint._check_learnings_budget(
        repo, repo / ".prawduct", _git(repo, "rev-parse", "HEAD^{tree}")
    )
    assert unchecked == []
    return [f["detail"] for f in findings if f["check"] == "learnings-over-budget"]


class TestWithARecord:
    def test_an_unedited_file_under_its_approved_raise_is_not_charged(self, tmp_path):
        """#1394: every session in such a repo was blocked with nothing edited."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        _begin_session(repo)

        assert _over(repo) == []

    def test_growth_past_the_recorded_size_and_the_budget_is_charged(self, tmp_path):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        _begin_session(repo)
        _rules(repo, CORE, 16 * 1024 + 1)

        (detail,) = _over(repo)
        assert f"over its {16 * 1024}B budget" in detail
        assert f"grown from {CAP + 1000}B when this session began" in detail
        assert "commit" not in detail, "git ignores this file, so no commit pays for it"

    def test_a_raise_written_this_session_counts_from_the_next_one(self, tmp_path):
        """Two boundaries: the raise is absent from this session's record, and
        the next boundary records it without anyone committing it."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP)
        _begin_session(repo)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)

        (detail,) = _over(repo)
        assert f"over its {CAP}B budget" in detail
        assert "does not count until the next one" in detail
        assert "commit" not in detail

        _begin_session(repo)
        _rules(repo, CORE, CAP + 2000)
        assert _over(repo) == []

    def test_a_file_created_this_session_is_charged_from_zero(self, tmp_path):
        repo = _repo(tmp_path)
        _rules(repo, CORE, 100)
        _begin_session(repo)
        _rules(repo, "critic.md", AREA_BUDGET + 1)

        (detail,) = _over(repo)
        assert "grown from 0B" in detail

    def test_a_tracked_file_is_still_measured_against_the_base_tree(self, tmp_path):
        """Growth left uncommitted before the session began is charged, as it is
        with no record: git is the witness for a file it tracks."""
        repo = _repo(tmp_path, ignore="")
        _rules(repo, CORE, 100)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        _rules(repo, CORE, CAP + 1)
        _begin_session(repo)

        (detail,) = _over(repo)
        assert "grown from 100B at the base tree" in detail


class TestWithoutARecord:
    """No witness is never a pass: the finding stands and says what clears it."""

    @pytest.mark.parametrize(
        "content",
        [
            None,
            "{not json",
            "[]",
            '{"schema": 99, "sizes": {}, "budgets": {}}',
            '{"schema": 1, "sizes": {".claude/rules/learnings/core.md": "big"}, "in_base_tree": [], "budgets": {}}',
            '{"schema": 1, "in_base_tree": [], "budgets": {}}',
            '{"schema": 1, "sizes": {}, "budgets": {}}',
        ],
        ids=["absent", "not-json", "not-a-mapping", "unknown-schema", "bad-size", "no-sizes", "no-tracked-list"],
    )
    def test_an_ignored_file_over_its_cap_is_still_a_finding(self, tmp_path, content):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        if content is not None:
            (repo / ".prawduct" / RECORD).write_text(content)

        (detail,) = _over(repo)
        assert f"over its {CAP}B budget" in detail
        assert "cannot tell whether it grew" in detail and "grown from" not in detail
        assert "The next session start records it" in detail
        assert f"under {CAP}B now" in detail
        assert "owner_approved" not in detail and "commit" not in detail

    def test_deleting_the_record_does_not_clear_a_finding(self, tmp_path):
        """And the check does not write a new one, which would reset the base
        to the grown size."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP)
        _begin_session(repo)
        _rules(repo, CORE, CAP + 1000)
        assert len(_over(repo)) == 1

        (repo / ".prawduct" / RECORD).unlink()
        assert len(_over(repo)) == 1
        assert not (repo / ".prawduct" / RECORD).exists()

    def test_the_stop_block_does_not_claim_growth_or_offer_the_raise(self, tmp_path):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        _begin_session(repo)
        (repo / ".prawduct" / RECORD).unlink()
        (repo / "code.py").write_text("x = 2\n")

        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "gate: learnings-over-budget" in result.stderr
        assert "cannot tell whether it grew" in result.stderr
        assert "grew this session" not in result.stderr
        assert "owner_approved" not in result.stderr

    def test_a_tracked_file_whose_ignored_raise_has_no_witness(self, tmp_path):
        """The size has a base and the ceiling does not: the default governs,
        and the message does not claim the raise was written this session."""
        repo = _repo(tmp_path, ignore=".prawduct/project-state.yaml\n")
        _rules(repo, CORE, 100)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        _rules(repo, CORE, CAP + 1)
        _state(repo, APPROVED)

        (detail,) = _over(repo)
        assert "grown from 100B at the base tree" in detail
        assert "not recorded when this session began" in detail
        assert "written this interval" not in detail


class TestTheBoundaryRecord:
    def test_a_failed_write_is_a_note_and_the_session_starts(self, tmp_path):
        repo = _repo(tmp_path)
        _rules(repo, CORE, 100)
        blocked = repo / ".prawduct" / RECORD
        blocked.mkdir()  # the rename into place cannot replace a directory

        result = _begin_session(repo)
        assert f"NOTE: could not write {RECORD}" in result.stderr
        assert (repo / ".prawduct" / ".session-base-tree").is_file()

    def test_it_asks_git_once_however_many_rules_files_there_are(self, tmp_path, monkeypatch):
        """Session start is a hot path: a git call per rules file would grow with
        the corpus."""
        repo = _repo(tmp_path)
        for i in range(5):
            _rules(repo, f"area{i}.md", 10 + i)
        calls = []
        real = evidence.run_git
        monkeypatch.setattr(
            evidence, "run_git", lambda *a, **k: calls.append(a[1:]) or real(*a, **k)
        )

        record_lint.record_session_base(
            repo, repo / ".prawduct", _git(repo, "rev-parse", "HEAD^{tree}")
        )
        assert len(calls) == 1, calls
        sizes = json.loads((repo / ".prawduct" / RECORD).read_text())["sizes"]
        assert sorted(sizes.values()) == [10, 11, 12, 13, 14]


class TestTheStopTrigger:
    """Git status never shows an ignored file, so a session that only grows one
    changes nothing Stop can see there. The next start would record the grown size
    as its base, and nobody would ever be charged for it."""

    @pytest.mark.parametrize(
        ("name", "start", "end"),
        [(CORE, CAP, CAP + 1), ("critic.md", None, AREA_BUDGET + 1)],
        ids=["grown", "created"],
    )
    def test_a_session_that_only_grows_an_ignored_file_is_charged(self, tmp_path, name, start, end):
        repo = _repo(tmp_path)
        _rules(repo, "other.md", 10)
        if start is not None:
            _rules(repo, name, start)
        _begin_session(repo)
        _rules(repo, name, end)

        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "gate: learnings-over-budget" in result.stderr
        assert f"grown from {start or 0}B" in result.stderr

    def test_an_unchanged_corpus_does_not_run_the_check(self, tmp_path):
        """Whether the check ran shows in the NOTE it prints for an unapproved
        raise, which is there in both halves and printed in one."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, 100)
        _state(repo, 'learnings_budgets:\n  core.md: {kb: 16, reason: "r"}\n')
        _begin_session(repo)

        quiet = _run(repo, "stop")
        assert (quiet.returncode, "IGNORED" in quiet.stderr) == (0, False), quiet.stderr
        _rules(repo, CORE, 101)
        ran = _run(repo, "stop")
        assert (ran.returncode, "IGNORED" in ran.stderr) == (0, True), ran.stderr

    def test_no_record_adds_no_trigger(self, tmp_path):
        """A decision, not an oversight: a session that changed nothing must not
        start blocking because the plugin was upgraded or the record was lost."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _begin_session(repo)
        (repo / ".prawduct" / RECORD).unlink()

        result = _run(repo, "stop")
        assert result.returncode == 0, result.stderr

    def test_a_tracked_corpus_does_not_trigger_it(self, tmp_path, monkeypatch):
        """Unchanged, it is answered with no subprocess, since every Stop asks. A
        tracked file that arrived since (a pull) is left to the span, which knows
        what this session wrote."""
        repo = _repo(tmp_path, ignore="")
        _rules(repo, CORE, 100)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        _begin_session(repo)

        def changed() -> bool:
            files = learnings_files.resolve(repo).files
            return learnings_files.untracked_rules_changed(repo, repo / ".prawduct", files)

        with monkeypatch.context() as patched:
            patched.setattr(subprocess, "run", lambda *a, **k: pytest.fail(f"spawned {a}"))
            assert changed() is False
        _rules(repo, "critic.md", AREA_BUDGET + 1)
        _git(repo, "add", "-A")
        assert changed() is False


@pytest.mark.parametrize("raised_before", [True, False], ids=["raise-recorded", "raise-this-session"])
def test_learnings_compact_and_stop_apply_one_ceiling(tmp_path, raised_before):
    """The same file is accepted or refused by both, in a repo git's tree cannot
    answer for."""
    repo = _repo(tmp_path)
    raised = 'learnings_budgets:\n  big.md: {kb: 64, reason: "room"}\n'
    core = repo / learnings_files.RULES_DIR_REL / CORE
    core.parent.mkdir(parents=True)
    core.write_text(learnings_files.CORE_HEADER + "\n- a rule\n")
    if raised_before:
        _state(repo, raised)
    _begin_session(repo)
    _state(repo, raised)

    ws = learnings_compact.build_worksheet(repo)
    ws["new_areas"] = {"big.md": ["src/**"]}
    ws["rows"][0]["disposition"] = {
        "action": "rewrite", "text": "- " + "y" * 240, "file": "big.md",
    }
    ws["rows"].extend(dict(ws["rows"][0], id=f"X{i:03d}") for i in range(80))
    refused = [r for r in learnings_compact.validate(repo, ws).refusals if "big.md would be" in r]
    _rules(repo, "big.md", 241 * 81)

    assert (bool(refused), bool(_over(repo))) == ((False, False) if raised_before else (True, True))
    assert not any("committed" in r for r in refused)
