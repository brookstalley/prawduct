"""Tests for ``lib/record_lint.py``: the machine-answered checks a review carries,
and the learnings size cap the Stop hook reads.

* **No governance record is graded in review** (owner ruling, 2026-12-24).
* **An unrun check reports itself**, in ``unchecked`` with a reason, and its count
  is ``None``, never a zero.
* **A crash never takes the dispatch down**, and never reads as clean.
* **The size cap** compares the working tree against the session's base tree.

Real git repos, sterile config, mirroring ``test_dispositions.py``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"

sys.path.insert(0, str(ROOT))
from lib import determinism_lint, learnings_files, record_lint  # noqa: E402
from conftest import scrubbed_env  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402


def _run_hook(repo: Path, *args: str) -> subprocess.CompletedProcess:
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


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _make_repo(base: Path, name: str = "repo") -> Path:
    repo = base / name
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
    (repo / ".prawduct" / "backlog.md").write_text(
        "# Backlog\n\n## Open\n\n- **[GOV-8C3W]** a real item\n"
        "- **[CRT-3X9D]** another real item\n"
    )
    (repo / "code.py").write_text("x = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    return repo


def _tree(repo: Path, ref: str = "HEAD") -> str:
    return _git(repo, "rev-parse", f"{ref}^{{tree}}")


def _commit(repo: Path, message: str = "c") -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _tree(repo)


def _lint(repo: Path, paths: list[str], base: str, head: str) -> dict:
    return record_lint.lint_records(repo, paths, base, head)


def _budget(repo: Path, base: str) -> dict:
    """The size check as Stop calls it."""
    findings, unchecked, no_answer = record_lint._check_learnings_budget(
        repo, repo / ".prawduct", base
    )
    return {"findings": findings, "unchecked": unchecked, "no_answer": no_answer}


def _checks(result: dict, check: str) -> list[dict]:
    return [f for f in result["findings"] if f["check"] == check]


# ---------------------------------------------------------------------------
# Added-line scoping — the cost boundary
# ---------------------------------------------------------------------------


class TestAddedLineScoping:
    """`_added_lines`, which `check-pr-hygiene`'s credential scan reads: a line on the
    wrong file or number sends the reader to a file that never held it."""

    def _doc(self, repo: Path, name: str, text: "str | bytes") -> str:
        rel = f".prawduct/artifacts/{name}"
        (repo / rel).write_bytes(text if isinstance(text, bytes) else text.encode())
        return rel

    def test_only_added_lines_are_read(self, tmp_path):
        repo = _make_repo(tmp_path)
        rel = self._doc(repo, "log.md", "a\nb\nc\n")
        base = _commit(repo, "seed")
        self._doc(repo, "log.md", "a\nb\nc\nnew\n")
        assert record_lint._added_lines(repo, base, _commit(repo), [rel]) == {rel: [(4, "new")]}

    def test_many_files_are_attributed_correctly_from_one_diff(self, tmp_path, monkeypatch):
        """One `git diff` for every path: a subprocess per file would make the cost
        scale with file count rather than with the diff."""
        repo = _make_repo(tmp_path)
        rels = [self._doc(repo, f"{n}.md", "seed\n") for n in ("a", "b", "c")]
        base = _commit(repo, "seed")
        self._doc(repo, "a.md", "seed\none\n")
        self._doc(repo, "c.md", "seed\nfiller\ntwo\n")
        head = _commit(repo, "add")

        calls = []
        real = record_lint.evidence.run_git
        monkeypatch.setattr(
            record_lint.evidence, "run_git",
            lambda *a, **k: calls.append(a[1]) or real(*a, **k),
        )
        assert record_lint._added_lines(repo, base, head, rels) == {
            rels[0]: [(2, "one")], rels[2]: [(2, "filler"), (3, "two")],
        }
        assert calls == ["diff"]

    def test_an_added_line_starting_with_plusplus_is_not_a_header(self, tmp_path):
        """`+++ b/x` is file metadata; `++foo` as content produces the same
        three leading `+` in the diff. Hunk-gating tells them apart."""
        repo = _make_repo(tmp_path)
        rel = self._doc(repo, "notes.md", "seed\n")
        base = _commit(repo, "seed")
        self._doc(repo, "notes.md", "seed\n++ b/other.md\n")
        assert record_lint._added_lines(repo, base, _commit(repo), [rel]) == {
            rel: [(2, "++ b/other.md")]
        }

    def test_a_non_utf8_byte_does_not_hide_the_lines_beside_it(self, tmp_path):
        """`git diff` output carries file CONTENT, so one non-UTF-8 byte is
        ordinary input. It used to make the whole diff unreadable (#1188)."""
        repo = _make_repo(tmp_path)
        rel = self._doc(repo, "notes.md", "seed\n")
        base = _commit(repo, "seed")
        self._doc(repo, "notes.md", "seed\nlatin1: caf\xe9\nplain\n".encode("latin-1"))
        added = record_lint._added_lines(repo, base, _commit(repo), [rel])
        assert added is not None and added[rel][1] == (3, "plain")

    def test_an_interval_git_cannot_diff_is_none_not_empty(self, tmp_path):
        repo = _make_repo(tmp_path)
        assert record_lint._added_lines(repo, "0" * 40, _tree(repo), ["code.py"]) is None

    def test_a_non_ascii_pathname_is_attributed_to_itself(self, tmp_path):
        """`core.quotepath` defaults on, and git then C-quotes the whole
        `diff --git` header for a non-ASCII name. `a.md` sorts first, so a header
        the parser missed would land `café.md`'s line on it."""
        repo = _make_repo(tmp_path)
        rels = [self._doc(repo, n, "seed\n") for n in ("a.md", "café.md")]
        base = _commit(repo, "seed")
        self._doc(repo, "a.md", "seed\nfirst\n")
        self._doc(repo, "café.md", "seed\nsecond\n")
        assert record_lint._added_lines(repo, base, _commit(repo), rels) == {
            rels[0]: [(2, "first")], rels[1]: [(2, "second")],
        }

    def test_a_quoted_header_names_its_own_file(self):
        """git C-quotes a header's name when it holds `"` or `\\`, whatever `core.quotepath`
        says. The header is decoded (`gitstate.diff_header_path`), so the file's added lines
        land under its real name, never on the previous file. Parsed at the unit rather than
        through a repo because git will not let a pathname with a quote in it exist on every
        platform this runs on."""
        diff = (
            'diff --git a/one.md b/one.md\n'
            "--- a/one.md\n"
            "+++ b/one.md\n"
            "@@ -1,0 +2 @@\n"
            "+belongs to one\n"
            'diff --git "a/we\\"ird.md" "b/we\\"ird.md"\n'
            '--- "a/we\\"ird.md"\n'
            '+++ "b/we\\"ird.md"\n'
            "@@ -1,0 +2 @@\n"
            "+belongs to we\"ird\n"
        )
        by_path = record_lint._parse_diff(diff)
        assert by_path == {"one.md": [(2, "belongs to one")], 'we"ird.md': [(2, 'belongs to we"ird')]}

    def test_an_unreadable_header_still_drops_its_file_rather_than_misattributing(self):
        """The invariant the decoder does not change: a header it cannot read (malformed
        quoting here) drops that file. Losing one file's findings is recoverable; attaching its
        lines to the previous file is a confident finding against a record that never held
        the text."""
        diff = (
            'diff --git a/one.md b/one.md\n'
            "@@ -1,0 +2 @@\n"
            "+belongs to one\n"
            'diff --git "a/bad\\q.md" "b/bad\\q.md"\n'
            "@@ -1,0 +2 @@\n"
            "+must not land on one.md\n"
        )
        assert record_lint._parse_diff(diff) == {"one.md": [(2, "belongs to one")]}


# ---------------------------------------------------------------------------
# Governance records — refused by their own gates, never graded in review
# ---------------------------------------------------------------------------


class TestNoRecordIsGradedInReview:
    """Owner ruling, 2026-12-24: no review grades a record's form. Each record below
    broke a check a review used to carry."""

    PLAN = (
        "---\nartifact: build-plan\nscope: demo\nbranch: demo\ngoverned_by:\n"
        "  - artifact: no-such-artifact\n---\n\n# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
        "### Chunk 01: do it\n\n- **Deliverables:** `src/never.py`\n\nFull suite: 1812 tests pass.\n\n"
        "## Late requirements\n\n- **LR-1** (2026-11-18) — Missing its why.\n"
    )

    def _repo(self, tmp_path: Path) -> "tuple[Path, list[str], str, str]":
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        plan, fragment = ".prawduct/artifacts/build-plan-demo.md", ".prawduct/changes/demo.md"
        (repo / plan).write_text(self.PLAN)
        (repo / ".prawduct" / "changes").mkdir()
        (repo / fragment).write_text("---\nschema: 1\ntype: nonsense\nscope: demo\n---\nNo note.\n")
        return repo, [plan, fragment], base, _commit(repo, "bad records")

    def test_no_malformed_record_reaches_the_review(self, tmp_path):
        repo, paths, base, head = self._repo(tmp_path)
        result = _lint(repo, paths, base, head)
        assert result["findings"] == [] and result["unchecked"] == []
        assert set(result["counts"]) == set(record_lint.CHECKS)
        assert set(result["counts"].values()) == {0}

    def test_what_answers_for_each_record_outside_a_review_still_does(self, tmp_path):
        """The change record by its merge gate, a chunk's cited paths by the command
        a builder runs by hand."""
        repo, _paths, _base, _head = self._repo(tmp_path)
        (repo / "code.py").write_text("x = 'judgeable work'\n")
        _commit(repo, "work")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "demo")
        _git(repo, "branch", "-f", "main", "HEAD~2")

        chunk = _run_hook(repo, "verify-chunk-refs", "01")
        assert chunk.returncode != 0 and "src/never.py" in chunk.stdout + chunk.stderr
        change = _run_hook(repo, "check-change-log-entry")
        assert change.returncode == 1 and "fragment-invalid" in change.stdout + change.stderr


# ---------------------------------------------------------------------------
# Unchecked reporting — an unrun check is never a clean one
# ---------------------------------------------------------------------------


class TestUncheckedReporting:
    def test_undiffable_interval_reports_unchecked(self, tmp_path):
        repo = _make_repo(tmp_path)
        result = _lint(repo, ["code.py"], "0" * 40, _tree(repo))
        assert result["findings"] == []
        assert any("could not be listed" in reason for reason in result["unchecked"])

    def test_a_change_with_nothing_to_check_is_all_zeros(self, tmp_path):
        """The whole block, because `verify-records --json` prints it: the four
        record keys stay, always empty, until a major version drops them."""
        repo = _make_repo(tmp_path)
        assert _lint(repo, ["notes.txt"], _tree(repo), _tree(repo)) == {
            "records": [],
            "chunk_graded": None,
            "chunks_graded": [],
            "plan_graded": None,
            "findings": [],
            "unchecked": [],
            "counts": {
                "test-scope-conftest": 0,
                "test-scope-autouse": 0,
                "test-scope-init": 0,
                "test-clock-fake": 0,
                "test-clock-import": 0,
                # This fixture has no `Test caching` switch: off reads nothing and
                # counts zero rather than "did not run".
                "test-uncacheable": 0,
            },
            "not_run_because": {},
        }

    @pytest.mark.parametrize("family", ["determinism_lint", "cache_verdict_lint"])
    def test_a_crash_degrades_to_unchecked_never_taking_dispatch_down(
        self, tmp_path, monkeypatch, family
    ):
        """`lint_records_safe` is the only form the dispatch path may call. A crash
        in either family is named, counts nothing as clean, and is rated."""
        repo = _make_repo(tmp_path)

        def boom(*_a, **_k):
            raise RuntimeError("git exploded")

        monkeypatch.setattr(getattr(record_lint, family), "check", boom)
        result = record_lint.lint_records_safe(repo, ["a.py"], _tree(repo), _tree(repo))
        assert result["findings"] == []
        # Zeros here would be the crash reporting itself as a clean check.
        assert result["counts"] == {check: None for check in record_lint.CHECKS}
        [reason] = result["unchecked"]
        assert "record-lint did not run" in reason and "git exploded" in reason
        [item] = record_lint.graded(result)
        assert item["severity"] == "warning"

    def test_safe_is_transparent_when_nothing_throws(self, tmp_path):
        repo = _make_repo(tmp_path)
        head = _tree(repo)
        assert record_lint.lint_records_safe(repo, [], head, head) == record_lint.lint_records(
            repo, [], head, head
        )


# ---------------------------------------------------------------------------
# Result shape — what the manifest and the fact carry
# ---------------------------------------------------------------------------


def _conftest_import(repo: Path) -> "tuple[list[str], str, str]":
    """A change that adds one test-scope finding: ``(paths, base tree, head tree)``."""
    base = _tree(repo)
    (repo / "tests").mkdir()
    (repo / "tests" / "conftest.py").write_text("import myapp\n")
    (repo / "myapp").mkdir()
    (repo / "myapp" / "__init__.py").write_text("")
    return ["tests/conftest.py", "myapp/__init__.py"], base, _commit(repo, "conftest import")


class TestResultShape:
    def test_a_finding_is_counted_under_its_check(self, tmp_path):
        repo = _make_repo(tmp_path)
        result = _lint(repo, *_conftest_import(repo))
        assert [f["check"] for f in result["findings"]] == ["test-scope-conftest"]
        assert result["counts"]["test-scope-conftest"] == 1
        assert result["counts"]["test-scope-init"] == 0

    def test_a_partial_run_withholds_its_tally(self):
        """A check can be BOTH skipped and productive. Reporting the partial tally
        as a bare integer says "this check ran and found N". Nothing is lost: the
        findings stay in `findings`, and only the count withholds."""
        finding = {"check": "test-scope-init", "path": "b.py", "line": 1, "detail": "x"}
        assert record_lint._count([finding], {"test-scope-init"})["test-scope-init"] is None
        # A check that genuinely ran still counts normally.
        assert record_lint._count([finding], {"test-uncacheable"})["test-scope-init"] == 1

    def test_format_findings_names_location_and_unchecked(self):
        assert record_lint.format_findings({
            "findings": [{"check": "test-scope-init", "path": "a.py", "line": 7, "detail": "why"}],
            "unchecked": ["test-uncacheable unchecked — reason"],
        }) == ["test-scope-init: a.py:7: why", "unchecked: test-uncacheable unchecked — reason"]


# ---------------------------------------------------------------------------
# The `verify-records` CLI — the by-hand form of what critic-begin computes
# ---------------------------------------------------------------------------


class TestVerifyRecordsCLI:
    """`api-contract.md` records a three-way exit contract plus a
    `--json`-equals-the-manifest-block claim. Both are pinned here."""

    def _repo(self, tmp_path, name="cli"):
        repo = _make_repo(tmp_path, name=name)
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "work")
        _conftest_import(repo)
        return repo

    def test_findings_exit_zero_because_the_command_is_a_preview(self, tmp_path):
        """Exit 1 is reserved for could-not-run, so a failure to check is never
        confusable with a clean check."""
        result = _run_hook(self._repo(tmp_path), "verify-records")
        assert result.returncode == 0, result.stderr
        assert "test-scope-conftest: tests/conftest.py:1:" in result.stdout
        assert "2 changed file(s) checked, 1 finding(s)" in result.stdout

    def test_an_unresolvable_interval_exits_one(self, tmp_path):
        result = _run_hook(self._repo(tmp_path), "verify-records", "--base", "definitely-not-a-ref")
        assert result.returncode == 1
        assert "cannot resolve" in result.stderr

    def test_json_is_the_manifest_record_lint_block_verbatim(self, tmp_path):
        repo = self._repo(tmp_path)
        result = _run_hook(repo, "verify-records", "--json")
        assert result.returncode == 0, result.stderr
        base, head = _tree(repo, "main"), _tree(repo)
        changed = _git(repo, "diff", "--name-only", base, head).splitlines()
        assert json.loads(result.stdout) == record_lint.lint_records_safe(repo, changed, base, head)

    def test_the_retired_flags_are_accepted_and_change_nothing(self, tmp_path):
        """`--chunk` and `--scope` chose whose deliverables a removed check graded.
        A script that still passes them must not start failing."""
        repo = self._repo(tmp_path)
        plain = _run_hook(repo, "verify-records", "--json")
        flagged = _run_hook(repo, "verify-records", "--chunk", "01", "--scope", "gone", "--json")
        assert flagged.returncode == 0, flagged.stderr
        assert flagged.stdout == plain.stdout
        assert "--chunk" in flagged.stderr and "--scope" in flagged.stderr
        assert "no effect" in flagged.stderr and "no effect" not in plain.stderr

    def test_outside_an_onboarded_repo_it_is_a_clean_no_op(self, tmp_path):
        bare = tmp_path / "bare"
        bare.mkdir()
        _git(bare, "init", "-q")
        result = _run_hook(bare, "verify-records")
        assert result.returncode == 0, result.stderr
        assert "not an onboarded repo" in result.stdout

    def test_a_null_count_says_did_not_run_and_why(self, tmp_path):
        """A test file in a language without rules answers None with no unchecked
        line; the tally carries the reason. `=None` beside integers would scan as
        a tally, and a tally of nothing reads as clean."""
        repo = _make_repo(tmp_path, name="unruled")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "work")
        (repo / "web").mkdir()
        (repo / "web" / "cart.test.ts").write_text("test('x', () => {})\n")
        _commit(repo, "work")

        result = _run_hook(repo, "verify-records")
        assert result.returncode == 0, result.stderr
        assert "test-scope-conftest=did-not-run" in result.stdout
        assert "=None" not in result.stdout
        assert "test-uncacheable=0" in result.stdout, "a check that ran still reports a number"
        assert f"did not run: {determinism_lint.UNRULED_NOTE}" in result.stdout, result.stdout


class TestEveryCheckCarriesASeverity:
    """`CHECKS` and the severity table cannot drift apart."""

    def test_every_check_has_exactly_one_rating(self):
        assert set(record_lint.SEVERITY) == set(record_lint.CHECKS), (
            "record_lint.SEVERITY and CHECKS disagree — a check with no rating "
            "reaches the review as an observation whatever it means"
        )
        assert set(record_lint.SEVERITY.values()) <= {"blocking", "warning", None}

    def test_a_check_that_could_not_run_is_rated_one_step_below_itself(self):
        grade = record_lint._unchecked_severity
        assert grade("test-scope-init unchecked — x") == ("test-scope-init", "warning")
        assert grade("test-clock-fake unchecked — x") == ("test-clock-fake", None)
        assert grade("an unknown check unchecked — x")[1] is None
        # A pool outage must not block a merge (owner ruling, 2026-12-02).
        assert record_lint.SEVERITY["test-uncacheable"] == "blocking"
        assert grade("test-uncacheable unchecked — x") == ("test-uncacheable", None)


# ---------------------------------------------------------------------------
# The learnings budget — over AND grown blocks the next addition
# ---------------------------------------------------------------------------


def _rules_file(repo: Path, name: str, size: int) -> Path:
    """A rules file of exactly ``size`` bytes under the resolver's directory."""
    path = repo / learnings_files.RULES_DIR_REL / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * size)
    return path


_CORE_REL = f"{learnings_files.RULES_DIR_REL}/{learnings_files.CORE_NAME}"
_BUDGET = record_lint._LEARNINGS_BUDGET_DEFAULT_KB * 1024
_CORE_CAP = learnings_files.CORE_CAP_KB * 1024


def _state(repo: Path, block: str) -> None:
    (repo / ".prawduct" / "project-state.yaml").write_text(
        f"project_name: t\n{block}"
    )


class TestLearningsBudget:
    """The curation gate. Direction of travel is the finding, not size.

    Every fixture writes the CURRENT size into the working tree and compares it
    against a committed base tree, because that is the pair the check reads: a
    session's growth is only visible as working-tree-vs-base, and a check that
    compared two commits would go quiet for exactly the session that is adding
    the rule.
    """

    def _lint_budget(self, repo: Path, base: str) -> dict:
        return _budget(repo, base)

    def test_over_budget_and_grown_blocks(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 1000)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert findings[0]["path"] == _CORE_REL
        detail = findings[0]["detail"]
        # Both sizes and the cap, so the author can see the trade without
        # re-deriving any of the three. core.md is judged against ITS cap, not
        # an area file's default.
        assert str(_BUDGET + 500) in detail and "1000B" in detail
        assert f"{_CORE_CAP}B budget" in detail
        # The payment rule: what paying looks like, and who raises the cap.
        assert "merging or retiring a rule" in detail
        assert "owner_approved" in detail
        # Renegotiated 2026-09-24 (learnings-one-line): the finding used to say
        # "never trim a rule to fit" and offer an agent-written raise. The corpus
        # regrew four times under that advice; the owner ruled core.md's cap is
        # theirs alone, and a rule is now one line, so trimming is the method.
        assert "never trim" not in detail

    def test_over_budget_but_shrunk_passes(self, tmp_path):
        """An inherited corpus is not asked to stop the world and compact.

        The two prior sweeps were one-time subtractions against a continuous
        addition and the file regrew both times; what this gate buys is payment
        for the NEXT addition, so a file moving in the right direction is quiet
        even while it is still over.
        """
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 5000)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_unchanged_over_budget_file_is_quiet(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)
        base = _commit(repo, "seed rules")

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_under_budget_growth_passes(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 100)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, 8000)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_absent_at_base_counts_as_grown(self, tmp_path):
        """A file that did not exist before is all addition.

        Exempting the first commit of an area file would let a repo land a 40KB
        one and be told from then on that it may never touch it.
        """
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        record_lint.record_session_base(repo, repo / ".prawduct", base)
        _rules_file(repo, "critic.md", _BUDGET + 1)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert findings[0]["path"].endswith("critic.md")
        assert "grown from 0B" in findings[0]["detail"]

    def test_the_migration_commit_measures_against_the_legacy_file(self, tmp_path):
        """core.md absent at base while .prawduct/learnings.md was present is the
        relayout every fleet repo passes through once: the corpus moved, it did not
        grow. Read as "grown from 0B" the gate would block the migration the
        framework itself directed (this repo, 2026-09-02: 100KB, first run)."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        legacy_size = legacy.stat().st_size
        assert legacy_size > _BUDGET
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules_file(repo, learnings_files.CORE_NAME, legacy_size - 200)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_a_migration_that_also_grew_still_pays(self, tmp_path):
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        legacy_size = legacy.stat().st_size
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules_file(repo, learnings_files.CORE_NAME, legacy_size + 200)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert f"grown from {legacy_size}B" in findings[0]["detail"]

    def test_an_area_file_absent_at_base_gets_no_legacy_credit(self, tmp_path):
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        base = _commit(repo, "legacy corpus")
        record_lint.record_session_base(repo, repo / ".prawduct", base)
        _rules_file(repo, "critic.md", _BUDGET + 1)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1 and "grown from 0B" in findings[0]["detail"]

    def test_an_area_file_is_budgeted_beside_core(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _rules_file(repo, "critic.md", 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 1)
        _rules_file(repo, "critic.md", _BUDGET + 1)

        paths = {
            f["path"] for f in _checks(self._lint_budget(repo, base), "learnings-over-budget")
        }
        assert paths == {_CORE_REL, f"{learnings_files.RULES_DIR_REL}/critic.md"}

    def test_a_declared_budget_raises_an_area_ceiling(self, tmp_path):
        """Area files keep raise-with-reason (owner, 2026-09-24): they load only
        on a matching read, so an agent may buy room there."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, "critic.md", 10)
        _state(
            repo,
            'learnings_budgets:\n'
            '  critic.md: {kb: 32, reason: "the review rules, sweep is done"}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, "critic.md", _BUDGET + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert _checks(result, "learnings-budget-unreasoned") == []

    def test_the_nested_form_is_read_too(self, tmp_path):
        """A user writing ordinary block YAML must not have the override
        silently dropped — a half-read declaration applies the default while the
        operator believes their number is in force."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, "critic.md", 10)
        _state(
            repo,
            "learnings_budgets:\n"
            "  critic.md:\n"
            "    kb: 32\n"
            '    reason: "reviewers read this file every cycle"\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, "critic.md", _BUDGET + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert result["unchecked"] == []

    def test_an_agent_raise_of_core_is_ignored_and_named(self, tmp_path):
        """No `owner_approved:` → the declared number is inert, core.md keeps its
        cap, and the finding says so. The agent-written raise is the control that
        never held: six of them in five days on this repo."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _state(
            repo,
            'learnings_budgets:\n  core.md: {kb: 32, reason: "room for more"}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)

        result = self._lint_budget(repo, base)
        over = _checks(result, "learnings-over-budget")
        assert len(over) == 1 and f"{_CORE_CAP}B budget" in over[0]["detail"]
        named = _checks(result, "learnings-core-raise-unapproved")
        assert len(named) == 1
        assert "IGNORED" in named[0]["detail"] and "owner_approved" in named[0]["detail"]

    def test_an_owner_approved_core_raise_counts_from_the_next_interval(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "owner raised it", owner_approved: 2026-09-24}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert _checks(result, "learnings-core-raise-unapproved") == []

    def test_a_raise_written_with_the_growth_does_not_count_yet(self, tmp_path):
        """Growth and the raise that would excuse it cannot land in one interval,
        or the raise is just a way to write the growth. Holds for an owner-approved
        core raise and for an area raise alike."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _rules_file(repo, "critic.md", 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)
        _rules_file(repo, "critic.md", _BUDGET + 500)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "owner raised it", owner_approved: 2026-09-24}\n'
            '  critic.md: {kb: 32, reason: "room"}\n',
        )

        over = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert {f["path"].rsplit("/", 1)[1] for f in over} == {"core.md", "critic.md"}
        assert all("does not count until the next one" in f["detail"] for f in over)

    def test_owner_approved_must_be_a_date(self, tmp_path):
        """`owner_approved: yes` would let an approval be written without saying
        when anyone gave it; it is unparseable, and unparseable is loud."""
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            'learnings_budgets:\n  core.md: {kb: 32, reason: "r", owner_approved: yes}\n',
        )

        assert any(
            "learnings_budgets.core.md" in r and "NOT applied" in r
            for r in self._lint_budget(repo, base)["unchecked"]
        )

    def test_a_declared_budget_without_a_reason_blocks(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(repo, "learnings_budgets:\n  core.md: {kb: 32}\n")

        findings = _checks(self._lint_budget(repo, base), "learnings-budget-unreasoned")
        assert len(findings) == 1
        assert findings[0]["path"] == ".prawduct/project-state.yaml"
        assert "learnings_budgets.core.md" in findings[0]["detail"]
        assert "`reason:`" in findings[0]["detail"]

    def test_an_empty_reason_is_no_reason(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(repo, 'learnings_budgets:\n  core.md: {kb: 32, reason: ""}\n')

        assert _checks(self._lint_budget(repo, base), "learnings-budget-unreasoned")

    def test_a_reason_holding_a_comma_or_hash_survives(self, tmp_path):
        """The reason is prose, and both separators this file's other readers
        split on appear in prose. Truncating inside the quotes and then
        reporting the truncation as "no reason given" manufactures a blocking
        finding out of punctuation."""
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "merged, deduped # see PR 12"}\n',
        )

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-budget-unreasoned") == []
        assert result["unchecked"] == []
        budgets, malformed = record_lint.parse_learnings_budgets(
            (repo / ".prawduct" / "project-state.yaml").read_text()
        )
        assert malformed == []
        assert budgets["core.md"]["reason"] == "merged, deduped # see PR 12"

    def test_a_legacy_layout_yields_no_finding(self, tmp_path):
        """The unmigrated state is the migration directive's business (R4).
        Two controls naming the same state teach a reader to skip both."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("x" * (_BUDGET * 4))
        base = _tree(repo)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert result["unchecked"] == []

    def test_an_unparseable_entry_is_unchecked_never_a_silent_default(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)
        _state(repo, "learnings_budgets:\n  core.md: 32\n")

        result = self._lint_budget(repo, base)
        loud = [
            r for r in result["unchecked"]
            if r.startswith("learnings-over-budget, learnings-budget-unreasoned unchecked")
        ]
        assert len(loud) == 1, result["unchecked"]
        assert "learnings_budgets.core.md" in loud[0], "it must name the entry"
        assert "NOT applied" in loud[0] and "default governs" in loud[0], (
            "the operator has to be told their declaration is inert and which "
            "ceiling took over — a silent fallback is the failure mode"
        )
        assert result["no_answer"] == {"learnings-over-budget", "learnings-budget-unreasoned"}

    def test_each_unreadable_entry_gets_its_own_line(self, tmp_path):
        """Joining several into one line buries the one the operator must fix.

        This is the only branch here a person triggers by hand, and it fails in
        the dangerous direction: the declaration stays in the file, looks
        applied, and the default ceiling quietly governs instead.
        """
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            "learnings_budgets:\n  core.md: 32\n  critic.md: {kb: big}\n",
        )

        lines = [
            r for r in self._lint_budget(repo, base)["unchecked"]
            if "learnings_budgets." in r
        ]
        assert len(lines) == 2, lines
        assert {"core.md", "critic.md"} == {
            r.split("learnings_budgets.")[1].split("`")[0] for r in lines
        }

    def test_an_unresolvable_base_tree_is_unchecked_not_a_wall_of_blockers(
        self, tmp_path
    ):
        """Reading a per-file `cat-file` failure as "absent at base" would make
        every rules file look grown-from-nothing whenever the interval itself is
        the broken thing. The tree is validated once, before any file is."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        result = _budget(repo, "0" * 40)
        assert _checks(result, "learnings-over-budget") == []
        assert any(
            "learnings-over-budget unchecked" in r and "base tree" in r
            for r in result["unchecked"]
        ), result["unchecked"]
        assert result["no_answer"] == {"learnings-over-budget"}


def _rules(repo: Path, name: str, lines: "list[str]", header: str = "# Learnings\n\n") -> Path:
    """A rules file built from real rule lines."""
    path = repo / learnings_files.RULES_DIR_REL / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "".join(line + "\n" for line in lines))
    return path


_LONG = "- " + "a long rule " * 30  # over 250 characters


class TestLearningsBudgetAcrossAMove:
    """What a rule's shape, a lowered budget and a migration do to the size check:
    nothing, nothing, and a judgement on the corpus total. Each test names the change
    that turns it red.
    """

    def _lint_budget(self, repo: Path, base: str) -> dict:
        return _budget(repo, base)

    def test_a_rules_shape_is_no_finding(self, tmp_path):
        """A 300-character rule with a body under it, added to a compacted
        corpus. Red if a format check returns."""
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- short rule"])
        base = _commit(repo, "compliant")
        _rules(repo, "core.md", ["- short rule", _LONG, "The story of how we learned it."])

        result = self._lint_budget(repo, base)
        assert [f for f in result["findings"] if f["check"].startswith("learnings-")] == []

    def test_a_lowered_budget_does_not_block_a_file_that_did_not_grow(self, tmp_path):
        """The file is over the new ceiling and nobody wrote to it. Red if "over" alone
        blocks, which told the owner who tightened a budget that the file had grown. The
        control is one byte of growth past the same ceiling."""
        repo = _make_repo(tmp_path)
        _state(repo, 'learnings_budgets:\n  critic.md: {kb: 32, reason: "room"}\n')
        _rules_file(repo, "critic.md", 20 * 1024)
        base = _commit(repo, "a raised budget")
        _state(repo, "")
        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

        _rules_file(repo, "critic.md", 20 * 1024 + 1)
        (over,) = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert over["path"].endswith("critic.md")

    def test_the_post_migration_move_into_core_blocks(self, tmp_path):
        """Outside the migration session, core.md is judged per file: moving rules
        into an over-cap core.md from an area file blocks, even though the
        corpus total shrank. discodon moved 19 rules area→core right after its
        migration; its migration session itself is judged on the total (next
        test), so this pins every session after it. Red if the total-corpus
        judgement leaks past the session whose base lacks core.md."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- a legacy rule\n" * 3000))
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 1000)
        _rules_file(repo, "eval.md", 4000)
        base = _commit(repo, "migrated (legacy still in the tree)")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 4000)
        _rules_file(repo, "eval.md", 1000)

        over = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert [f["path"] for f in over] == [_CORE_REL]

    def test_the_migration_session_is_judged_on_the_total(self, tmp_path):
        """The migration commit moves the corpus into core.md, so core.md is
        over its cap without having grown. Red if the migration session judges
        core.md alone (it would block the migration the framework directs)."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + (_LONG + "\n") * 60)
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules(repo, "core.md", [_LONG] * 50)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []


class TestCorpusStatus:
    """What the session briefing prints. Red if a violation stops counting."""

    def test_counts_and_compliance(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, "core.md", _CORE_CAP + 500)
        status = record_lint.corpus_status(repo, repo / ".prawduct")
        assert status["compliant"] is False
        assert status["over"] == ["core.md"]
        assert status["core_cap_bytes"] == _CORE_CAP

    def test_a_compliant_corpus(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- ok", _LONG, "a body line"])
        assert record_lint.corpus_status(repo, repo / ".prawduct")["compliant"] is True

    def test_no_rules_tree_is_none(self, tmp_path):
        assert record_lint.corpus_status(_make_repo(tmp_path), tmp_path / ".prawduct") is None


class TestBudgetDeclarationParsing:
    def test_absent_key_is_no_budgets_and_no_complaint(self):
        assert record_lint.parse_learnings_budgets("project_name: t\n") == ({}, [])

    def test_comments_and_blanks_are_inert_inside_the_block(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            "learnings_budgets:\n"
            "  # why these are raised\n"
            "\n"
            '  core.md: {kb: 24, reason: "swept"}\n'
            "next_key: 1\n"
            "  core.md: {kb: 99}\n"
        )
        assert malformed == []
        # A column-0 key ends the block; anything after it belongs to that key.
        assert budgets == {"core.md": {"kb": 24, "reason": "swept"}}

    def test_an_unknown_field_makes_the_entry_malformed_not_partial(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            'learnings_budgets:\n  core.md: {kb: 24, why: "swept"}\n'
        )
        assert budgets == {}
        assert malformed == ["core.md"]

    def test_a_non_integer_kb_is_malformed(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            'learnings_budgets:\n  core.md: {kb: big, reason: "swept"}\n'
        )
        assert budgets == {}
        assert malformed == ["core.md"]


def test_a_mixed_change_reports_python_findings_and_says_why_the_counts_are_none(tmp_path):
    """A Python finding and a test file no rule reads in one change: the finding stands,
    every count is None, and the reason given is true of the mixed case too."""
    repo = _make_repo(tmp_path)
    base = _tree(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "conftest.py").write_text("import myapp\n")
    (repo / "myapp").mkdir(exist_ok=True)
    (repo / "myapp" / "__init__.py").write_text("")
    (repo / "web").mkdir(exist_ok=True)
    (repo / "web" / "cart.test.ts").write_text("test('x', () => {})\n")
    head = _commit(repo, "mixed")
    result = _lint(repo, ["tests/conftest.py", "myapp/__init__.py", "web/cart.test.ts"], base, head)
    assert [f["check"] for f in _checks(result, "test-scope-conftest")] == ["test-scope-conftest"]
    assert result["counts"]["test-scope-conftest"] is None
    assert result["not_run_because"]["test-scope-conftest"] == determinism_lint.UNRULED_NOTE
    assert "only" not in determinism_lint.UNRULED_NOTE
