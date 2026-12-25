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
from lib import evidence, learnings_compact, learnings_files, learnings_migrate, record_lint  # noqa: E402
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


def _with(**fields):
    """A record's text with ``fields`` replaced, ``None`` removing one."""
    def damage(text: str) -> str:
        record = {**json.loads(text), **fields}
        return json.dumps({k: v for k, v in record.items() if v is not None})
    return damage


def _begin_session(repo: Path) -> subprocess.CompletedProcess:
    result = _run(repo, "clear", "--session-start")
    assert result.returncode == 0, result.stderr
    return result


def _owes_check(repo: Path) -> bool:
    files = learnings_files.resolve(repo).files
    return learnings_files.untracked_rules_owe_check(repo, repo / ".prawduct", files)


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

    @pytest.mark.parametrize("ignored", [True, False], ids=["ignored", "not-ignored"])
    def test_a_file_created_this_session_is_charged_from_zero(self, tmp_path, ignored):
        repo = _repo(tmp_path) if ignored else _repo(tmp_path, ignore="")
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
        "damage",
        [
            None,
            lambda text: text[:-3],
            lambda text: "[]",
            _with(schema=99),
            _with(schema=1),
            _with(sizes={"a" * 64: "big"}),
            _with(sizes=None),
            _with(in_base_tree=None),
            _with(units=None),
            _with(units={"a" * 64: "one"}),
            _with(budgets=[]),
        ],
        ids=[
            "absent", "truncated", "not-a-mapping", "newer-schema", "older-schema", "bad-size",
            "no-sizes", "no-tracked-list", "no-units", "bad-units", "bad-budgets",
        ],
    )
    def test_an_ignored_file_over_its_cap_is_still_a_finding(self, tmp_path, damage):
        """The record is a real one, broken one way at a time: whole, it clears
        this file (`test_an_unedited_file_under_its_approved_raise_is_not_charged`)."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        _begin_session(repo)
        record = repo / ".prawduct" / RECORD
        if damage is None:
            record.unlink()
        else:
            record.write_text(damage(record.read_text()))

        (detail,) = _over(repo)
        assert f"over its {CAP}B budget" in detail
        assert "cannot tell whether it grew" in detail and "grown from" not in detail
        assert "a fresh session or `/clear`" in detail
        assert f"under {CAP}B now" in detail
        assert "owner_approved" not in detail and "commit" not in detail

    def test_an_uncommitted_file_nobody_ignores_is_told_the_same(self, tmp_path):
        """Not ignoring a file does not give it a base: nobody edited this one, so
        "grown from 0B" would be false, and it would not name what clears it."""
        repo = _repo(tmp_path, ignore=f".prawduct/{RECORD}\n")
        _rules(repo, CORE, CAP + 1000)
        _begin_session(repo)
        assert _over(repo) == []
        (repo / ".prawduct" / RECORD).unlink()

        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "cannot tell whether it grew" in result.stderr
        assert "Ask the user to start a fresh session or `/clear`" in result.stderr
        assert "grown from" not in result.stderr and "grew this session" not in result.stderr
        no_copy, cut = result.stderr.index("Git has no copy"), result.stderr.index("now, by merging")
        assert no_copy < cut, "said before the cut is offered, not after"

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
    def test_it_names_no_file_the_repo_ignores(self, tmp_path):
        """An already-onboarded repo's `.gitignore` does not list the record yet,
        so `git add -A` commits it: whatever it says is published."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _rules(repo, "acme-client.md", 20 * 1024)
        (repo / learnings_files.LEGACY_REL).write_text("# L\n")
        _git(repo, "rm", "-q", "--cached", "-r", "--ignore-unmatch", learnings_files.LEGACY_REL)
        _state(repo, APPROVED + '  acme-client.md: {kb: 24, reason: "their secret plan"}\n')
        _begin_session(repo)

        assert RECORD in _git(repo, "status", "--porcelain", "-uall"), "precondition: not ignored"
        text = (repo / ".prawduct" / RECORD).read_text()
        for private in ("acme", "core", "learnings", "project-state", ".md", "secret"):
            assert private not in text
        assert _over(repo) == [], "and both sizes and both raises are still found in it"

    def test_an_empty_base_tree_records_everything(self, tmp_path):
        """No commit yet: git holds nothing, so all of it is the record's to say."""
        repo = _repo(tmp_path, ignore="")
        _rules(repo, CORE, 100)
        _state(repo, APPROVED)
        record_lint.record_session_base(repo, repo / ".prawduct", "")

        record = json.loads((repo / ".prawduct" / RECORD).read_text())
        assert (list(record["sizes"].values()), record["in_base_tree"]) == ([100], [])
        assert len(record["budgets"]) == 1

    @pytest.mark.parametrize("tree", ["0" * 40, None], ids=["no-such-tree", "git-fails"])
    def test_a_tree_git_cannot_read_leaves_no_record(self, tmp_path, monkeypatch, tree):
        """git answers "missing" for every path of a tree it does not have, which
        must not be recorded as "none of these is tracked"."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, 100)
        if tree is None:
            tree = _git(repo, "rev-parse", "HEAD^{tree}")
            monkeypatch.setattr(evidence, "run_git", lambda *a, **k: (128, "", "fatal: broken"))
        with pytest.raises(OSError, match="could not read the base tree"):
            record_lint.record_session_base(repo, repo / ".prawduct", tree)
        assert not (repo / ".prawduct" / RECORD).exists()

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

    def test_no_record_and_an_over_cap_file_runs_the_check(self, tmp_path):
        """Guards against garbage making the gate pass: a session that loses its
        record cannot grow an ignored file unseen, since the next boundary would
        record the grown size as the base."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP)
        _begin_session(repo)
        (repo / ".prawduct" / RECORD).unlink()

        assert _run(repo, "stop").returncode == 0, "at its cap: nothing to ask"
        _rules(repo, CORE, CAP + 1)
        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "cannot tell whether it grew" in result.stderr

    def test_a_file_the_boundary_could_not_size_is_judged_as_unrecorded(self, tmp_path):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1)
        _begin_session(repo)
        record = repo / ".prawduct" / RECORD
        digest = learnings_files.path_digest(f"{learnings_files.RULES_DIR_REL}/{CORE}")
        assert digest in json.loads(record.read_text())["sizes"]
        record.write_text(_with(sizes={digest: None})(record.read_text()))

        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "cannot tell whether it grew" in result.stderr

    @pytest.mark.parametrize("with_record", [True, False], ids=["record", "no-record"])
    def test_git_failing_to_answer_runs_the_check(self, tmp_path, monkeypatch, with_record):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP)
        _begin_session(repo)
        _rules(repo, CORE, CAP + 1)
        if not with_record:
            (repo / ".prawduct" / RECORD).unlink()
        for failure in (
            lambda *a, **k: subprocess.CompletedProcess(a, 128, "", "fatal"),
            lambda *a, **k: (_ for _ in ()).throw(subprocess.TimeoutExpired("git", 30)),
        ):
            with monkeypatch.context() as patched:
                patched.setattr(subprocess, "run", failure)
                assert _owes_check(repo) is True

    def test_a_tracked_corpus_does_not_trigger_it(self, tmp_path, monkeypatch):
        """Unchanged, it is answered with no subprocess, since every Stop asks. A
        tracked file that arrived since (a pull) is left to the span, which knows
        what this session wrote."""
        repo = _repo(tmp_path, ignore="")
        _rules(repo, CORE, 100)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        _begin_session(repo)

        with monkeypatch.context() as patched:
            patched.setattr(subprocess, "run", lambda *a, **k: pytest.fail(f"spawned {a}"))
            assert _owes_check(repo) is False
        _rules(repo, "critic.md", AREA_BUDGET + 1)
        _git(repo, "add", "-A")
        assert _owes_check(repo) is False
        (repo / ".prawduct" / RECORD).unlink()
        assert _owes_check(repo) is False, "over its ceiling, no record, but tracked"


def _written(repo: Path) -> list[str]:
    ledger = repo / ".prawduct" / ".governance-ledger.jsonl"
    lines = ledger.read_text().splitlines() if ledger.is_file() else []
    events = [json.loads(line) for line in lines]
    return [e["learning"]["unit_hash"] for e in events if e["event"] == "learning.written"]


class TestRulesWritten:
    """`learning.written` in a repo whose corpus git's tree does not hold."""

    def _corpus(self, tmp_path: Path, **repo_args) -> "tuple[Path, Path]":
        repo = _repo(tmp_path, **repo_args)
        core = repo / learnings_files.RULES_DIR_REL / CORE
        core.parent.mkdir(parents=True)
        core.write_text(learnings_files.CORE_HEADER + "\n- an old rule\n- another old rule\n")
        _begin_session(repo)
        return repo, core

    def test_only_the_rule_added_this_session_is_an_event(self, tmp_path):
        repo, core = self._corpus(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        assert _run(repo, "stop").returncode == 0
        assert _written(repo) == [], "unedited corpus"

        core.write_text(core.read_text() + "- a new rule\n")
        assert _run(repo, "stop").returncode == 0
        assert _written(repo) == [learnings_files.unit_hash("a new rule")]

    @pytest.mark.parametrize("repo_args", [{}, {"ignore": ""}], ids=["ignored", "not-ignored"])
    def test_no_record_records_nothing_and_says_so(self, tmp_path, repo_args):
        repo, core = self._corpus(tmp_path, **repo_args)
        (repo / ".prawduct" / RECORD).unlink()
        core.write_text(core.read_text() + "- a new rule\n")
        (repo / "code.py").write_text("x = 2\n")

        result = _run(repo, "stop")
        assert result.returncode == 0, result.stderr
        assert _written(repo) == []
        assert "`learning.written` was not recorded" in result.stderr

    def test_git_failing_to_say_what_it_tracks_records_nothing(self, tmp_path, monkeypatch):
        """The base tree holds this corpus and git cannot say so: a guess would log
        it as written."""
        repo, _core = self._corpus(tmp_path, ignore="")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        _begin_session(repo)
        (repo / ".prawduct" / RECORD).unlink()
        (repo / "code.py").write_text("x = 2\n")
        _break_size_query(monkeypatch, "fails")
        result = _run(repo, "stop")
        assert _written(repo) == [], result.stderr
        (note,) = [ln for ln in result.stderr.splitlines() if "`learning.written` was not" in ln]
        assert "fatal: broken" in note


def _break_size_query(monkeypatch, how: str) -> None:
    """The one git call that reads the base tree's sizes ``fails`` or ``times-out``."""
    real = subprocess.run

    def broken(cmd, *args, **kwargs):
        if isinstance(cmd, list) and cmd[1:3] == ["ls-tree", "-l"]:
            if how == "times-out":
                raise subprocess.TimeoutExpired(cmd, 1)
            return subprocess.CompletedProcess(cmd, 128, "", "fatal: broken")
        return real(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", broken)


class TestGitCannotReadTheBaseTree:
    """A git failure is not an answer about the session's start: the size check says
    it did not run and why, and blocks nobody for it."""

    @staticmethod
    def _tracked(tmp_path: Path, *also: str) -> Path:
        repo = _repo(tmp_path, ignore=".prawduct/.*\n")
        for name in (CORE, *also):
            _rules(repo, name, CAP + 1000)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "rules")
        result = _begin_session(repo)
        assert "could not write" not in result.stderr
        assert (repo / ".prawduct" / RECORD).is_file()
        return repo

    @pytest.mark.parametrize("with_record", [True, False], ids=["record", "no-record"])
    def test_a_newline_in_one_name_changes_no_other_answer(self, tmp_path, with_record):
        """And the boundary still writes its record beside such a name."""
        repo = self._tracked(tmp_path, "odd\nname.md")
        if not with_record:
            (repo / ".prawduct" / RECORD).unlink()
        (repo / "code.py").write_text("x = 2\n")
        result = _run(repo, "stop")
        assert (result.returncode, "unchecked" in result.stderr) == (0, False), result.stderr

        _rules(repo, CORE, CAP + 1001)
        result = _run(repo, "stop")
        assert result.returncode == 2
        assert f"grown from {CAP + 1000}B at the base tree" in result.stderr

    @pytest.mark.parametrize("how", ["fails", "times-out"])
    @pytest.mark.parametrize("with_record", [True, False], ids=["record", "no-record"])
    def test_a_tracked_file_over_its_cap_is_unchecked(
        self, tmp_path, monkeypatch, with_record, how
    ):
        repo = self._tracked(tmp_path)
        if not with_record:
            (repo / ".prawduct" / RECORD).unlink()
        (repo / "code.py").write_text("x = 2\n")
        _break_size_query(monkeypatch, how)

        result = _run(repo, "stop")
        assert result.returncode == 0, result.stderr
        (note,) = [ln for ln in result.stderr.splitlines() if "over-budget unchecked" in ln]
        assert CORE in note and "git could not read the base tree" in note
        assert ("fatal: broken" if how == "fails" else "ls-tree exceeded") in note
        assert "cannot tell whether it grew" not in result.stderr
        assert _written(repo) == []

    def test_the_record_still_answers_for_what_it_holds(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP)
        _begin_session(repo)
        _rules(repo, CORE, CAP + 1)
        _break_size_query(monkeypatch, "fails")
        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert f"grown from {CAP}B when this session began" in result.stderr

    def test_a_tracked_corpus_moved_this_session_is_not_called_new(self, tmp_path, monkeypatch):
        """Its base is the legacy file's size, which only the tree could give."""
        repo = _repo(tmp_path, ignore=".prawduct/.*\n")
        legacy = repo / learnings_files.LEGACY_REL
        legacy.write_text("- a rule we had\n" * 1000)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "legacy")
        _begin_session(repo)
        legacy.unlink()
        _rules(repo, CORE, CAP + 1)
        _break_size_query(monkeypatch, "fails")
        result = _run(repo, "stop")
        assert result.returncode == 0, result.stderr
        assert "over-budget unchecked" in result.stderr


_AREA_REL = f"{learnings_files.RULES_DIR_REL}/area.md"
# Few rules and long ones: each new rule is an append to the ledger.
_BEFORE, _ADDED = "- old rule {} " + "x" * 900 + "\n", "- a rule added this session\n"


class TestTheFourStarts:
    """What a rules file was when the session began is one of four answers, and the
    trigger, the block and the telemetry all take the same one. ``tracked`` is what
    git says NOW, which must not change an answer about then."""

    def _file(self, tmp_path: Path, git_now: str, state: str) -> Path:
        ignore = {"ignored": ".claude/rules/\n"}.get(git_now, "")
        repo = _repo(tmp_path, ignore=ignore + ".prawduct/.*\n")
        area = repo / _AREA_REL
        area.parent.mkdir(parents=True)
        old = "".join(_BEFORE.format(i) for i in range(20))
        assert len(old) > AREA_BUDGET
        if state != "new":
            area.write_text(old)
        if state == "tree":
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "rules")
        _begin_session(repo)
        record = repo / ".prawduct" / RECORD
        if state == "no-record":
            record.unlink()
        elif state == "unreadable-entry":
            digest = learnings_files.path_digest(_AREA_REL)
            fields = json.loads(record.read_text())
            assert digest in fields["sizes"] and digest in fields["units"]
            record.write_text(_with(sizes={digest: None}, units={digest: None})(record.read_text()))
        area.write_text(old + _ADDED)
        if git_now == "tracked":
            _git(repo, "add", "-A")
            _git(repo, "commit", "-q", "-m", "rules, committed since")
        return repo

    @pytest.mark.parametrize(
        ("state", "git_now"),
        [
            (state, git_now)
            for state in ("tree", "record", "new", "no-record", "unreadable-entry")
            for git_now in ("tracked", "ignored", "neither")
            if state != "tree" or git_now == "tracked"
        ],
    )
    def test_every_reader_takes_the_same_one(self, tmp_path, state, git_now):
        repo = self._file(tmp_path, git_now, state)
        size = len((repo / _AREA_REL).read_text())
        base = (repo / ".prawduct" / ".session-base-tree").read_text()
        said, start, events = {
            "tree": (f"grown from {size - len(_ADDED)}B at the base tree", "tree", 1),
            "record": (f"grown from {size - len(_ADDED)}B when this session began", "record", 1),
            "new": ("grown from 0B when this session began (it did not exist then)", "new", 21),
            "no-record": ("cannot tell whether it grew", "unknown", 0),
            "unreadable-entry": ("cannot tell whether it grew", "unknown", 0),
        }[state]

        record = learnings_files.read_session_base(repo / ".prawduct")
        starts, git_error = learnings_files.session_starts(repo, record, [_AREA_REL], base)
        assert (starts[_AREA_REL].state, git_error) == (start, "")
        # The trigger speaks for what the session's own span cannot show.
        assert _owes_check(repo) is (git_now != "tracked")

        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert said in result.stderr
        assert ("grew this session" in result.stderr) is (start != "unknown")
        assert ("Git has no copy" in result.stderr) is (start == "unknown" and git_now != "tracked")
        assert len(_written(repo)) == events

    def test_staging_an_old_file_does_not_make_it_new(self, tmp_path):
        """A session with no record (open when the plugin updated): nobody edited
        this file, and `git add` is not an edit."""
        repo = self._file(tmp_path, "neither", "no-record")
        _git(repo, "add", "-A")
        result = _run(repo, "stop")
        assert result.returncode == 2 and "cannot tell whether it grew" in result.stderr
        assert "grown from 0B" not in result.stderr
        assert _written(repo) == []


class TestALocalMigration:
    """`learnings-migrate --local` is the move prawduct directs in a repo that
    keeps its learnings out of git; the corpus moves, it does not grow."""

    def _migrated(self, tmp_path: Path, legacy: str) -> Path:
        repo = _repo(
            tmp_path,
            ignore=".claude/rules/\n.prawduct/project-state.yaml\n.prawduct/learnings.md\n",
        )
        (repo / learnings_files.LEGACY_REL).write_text(legacy)
        _begin_session(repo)
        result = _run(repo, "learnings-migrate", "--apply", "--local")
        assert result.returncode == 0, result.stdout + result.stderr
        assert (repo / learnings_files.RULES_DIR_REL / CORE).stat().st_size > CAP
        return repo

    @pytest.mark.parametrize(
        "legacy",
        [
            "# Learnings\n\n" + "".join(f"## rule {i} of ours\n\nits body\n\n" for i in range(700)),
            "# Learnings\n\n## Topic\n\n" + "".join(f"- rule {i} of ours\n" for i in range(900)),
            "".join(f"- rule {i} of ours\n" for i in range(900)),
            "\n".join(f"- rule {i} of ours" for i in range(900)),
        ],
        ids=["heading-rules", "topic", "flat", "no-final-newline"],
    )
    def test_moving_the_corpus_is_not_growth(self, tmp_path, legacy):
        """The command's own layout (a header, blank lines, deeper headings, a
        banner) makes the new files bigger than the old one."""
        repo = self._migrated(tmp_path, legacy)
        result = _run(repo, "stop")
        assert result.returncode == 0, result.stderr
        assert len(_written(repo)) <= 1, "the banner at most: every rule is an old one"

    @pytest.mark.parametrize(
        "legacy",
        [
            "# L\n\nwhat this file is for\n\n" + "- a rule we had\n" * 1000,
            "# L\n\n" + "".join(f"## rule {i} of ours\n\n\n\n" for i in range(900)),
        ],
        ids=["bullets", "heading-rules"],
    )
    def test_one_rule_added_on_top_of_the_move_is(self, tmp_path, legacy):
        """One, whatever the corpus looks like: the old file's title, blank lines
        and headings buy no room."""
        repo = self._migrated(tmp_path, legacy)
        core = repo / learnings_files.RULES_DIR_REL / CORE
        core.write_text(core.read_text() + "- new\n")
        result = _run(repo, "stop")
        assert result.returncode == 2, result.stderr
        assert "gate: learnings-over-budget" in result.stderr

    def test_a_moved_file_that_cannot_be_read_is_charged_in_full(self, tmp_path):
        """What cannot be measured is not zero bytes of rules."""
        repo = self._migrated(tmp_path, "- a rule we had\n" * 1000)
        core = repo / learnings_files.RULES_DIR_REL / CORE
        core.write_bytes(core.read_bytes() + b"- caf\xe9\n" * 200)
        (detail,) = _over(repo)
        assert "grown from" in detail

    @pytest.mark.parametrize("mapped", [False, True], ids=["core", "areas"])
    def test_both_sides_of_the_move_measure_the_same(self, tmp_path, mapped):
        """What the command drops, adds or re-levels, in every form it reads."""
        legacy = (
            "# Learnings\n\nWhat this file is for.\n\n- a flat rule  \n  its second line\n"
            "### a flat heading\n\n## Eval & Bake-offs\n\n- one [detail](learnings-detail.md#a).\n"
            "- two\n\n### a subheading\n\n## eval bake offs\n- same slug\n\n"
            "## Unsorted\n\n- filed under the banner's own name\n\n##   a rule é   \n\nbody\n"
            "```sh\n# a comment\n## another\n```\n<!-- prawduct-learning: x -->\n## last"
        )
        sections, _ = learnings_migrate.parse_legacy(legacy)
        mapping = {s.slug: ["src/**"] for s in sections if s.is_topic} if mapped else {}
        outputs, _, _ = learnings_migrate._build_outputs(sections, mapping)
        assert len(outputs) == (3 if mapped else 1)

        before = learnings_migrate.moved_bytes(legacy)
        after = [learnings_migrate.rule_text_bytes(o.content) for o in outputs]
        assert sum(after) == before > 0


class TestWhatTheBlockTellsAnAgent:
    """Each text names what the gate measured, where the "before" came from, and a
    way out that works in this repo: what has to be committed is said only where
    git holds the file."""

    @pytest.mark.parametrize("tracked", [True, False], ids=["tracked", "ignored"])
    def test_a_grown_area_file(self, tmp_path, tracked):
        repo = _repo(tmp_path, **({"ignore": ""} if tracked else {}))
        _rules(repo, "area.md", 100)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "--allow-empty", "-m", "rules")
        _begin_session(repo)
        _rules(repo, "area.md", AREA_BUDGET + 1)

        (detail,) = _over(repo)
        assert f"{AREA_BUDGET + 1}B, over its {AREA_BUDGET}B budget" in detail
        assert f"bring it to {AREA_BUDGET}B or less" in detail
        source = "the commit this session is measured from" if tracked else "recorded then"
        assert source in detail
        raise_counts = "commit it, then start" if tracked else "(start a fresh session or `/clear`)"
        assert raise_counts in detail and ("commit" in detail) is tracked

        _state(repo, 'learnings_budgets:\n  area.md: {kb: 64, reason: "room"}\n')
        (detail,) = _over(repo)
        assert "does not count until the next one" in detail
        assert raise_counts.strip("()") in detail and ("commit" in detail) is tracked

    def test_a_file_already_over_may_go_back_to_its_old_size(self, tmp_path):
        """That is all the gate asks of it, so it is what the text asks."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 500)
        _begin_session(repo)
        _rules(repo, CORE, CAP + 501)
        (detail,) = _over(repo)
        assert f"bring it to {CAP + 500}B or less" in detail
        _rules(repo, CORE, CAP + 500)
        assert _over(repo) == []

    def test_an_unrecorded_file_whose_declared_raise_does_not_count_yet(self, tmp_path):
        """The agent can read 16KB in project-state.yaml while the gate says 12KB."""
        repo = _repo(tmp_path)
        _rules(repo, CORE, CAP + 1000)
        _state(repo, APPROVED)
        (detail,) = _over(repo)
        assert "project-state.yaml does not yet" in detail

    def test_a_migration_that_grew_says_what_it_counted(self, tmp_path):
        repo = _repo(tmp_path, ignore="")
        legacy = "".join(f"- rule {i} of ours\n" for i in range(900))
        (repo / learnings_files.LEGACY_REL).write_text(legacy)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "legacy")
        _begin_session(repo)
        (repo / learnings_files.LEGACY_REL).unlink()
        _rules(repo, CORE, len(legacy) + 40)
        _rules(repo, "area.md", AREA_BUDGET + 1)

        core, area = _over(repo)
        total = len(legacy) + 40 + AREA_BUDGET + 1
        assert f"grown from {len(legacy)}B at the base tree" in core and f"to {total}B now" in core
        assert f"bring it to {CAP}B or less, by merging" in core
        assert f"Taking {total - len(legacy)}B out of that total clears it too" in core
        assert "is credited to core.md alone" in area

    def test_a_ceiling_with_no_reason_offers_no_size_remedy(self, tmp_path):
        repo = _repo(tmp_path)
        _state(repo, "learnings_budgets:\n  area.md: {kb: 64}\n")
        (repo / "code.py").write_text("x = 2\n")
        result = _run(repo, "stop")
        assert result.returncode == 2
        assert "declares 64KB with no `reason:`" in result.stderr
        assert "add the reason, or delete the entry" in result.stderr
        assert "make the room" not in result.stderr and "core.md" not in result.stderr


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
    assert not any("made in it" in r for r in refused)
    if refused:
        assert "a fresh session or `/clear`" in refused[0]
