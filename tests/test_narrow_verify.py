"""A fix round passes verify-resolutions on narrow runs; the whole suite stays owed at the PR.

Design L6, as the owner ruled F2 (`.prawduct/artifacts/test-evidence-ledger-design.md`): after a
review finds a failing test and the builder fixes it, `critic-begin --mode verify-resolutions`
refused (exit 7) until a new whole-suite record landed (#1277). `test-evidence record --narrow
--from-junit <report>` ingests the builder's own run of the fixed tests as a narrowed run of one
declared command, with its per-test results, and `gates.fix_round_clearance` lets the verify pass
dispatch when narrow runs on this tree reran green every test the branch's last whole run failed
and every test file changed since. `test-status`'s verdict and the PR's gate are untouched: they
still owe the whole suite, once, at the boundary.

Each condition the relief rests on has a case that must still refuse, naming what is missing.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from test_critic_consolidate import (
    PARTIALS_REL,
    _git,
    _init_repo,
    _run_begin,
    _seed_prior_review_with_blocker,
    _store_facts,
)
from test_plugin_runtime import _run_in
from test_suite_ledger import _report

from lib import critic_consolidate, evidence, gates, report_scope, suite_ledger

STALE_EVIDENCE_EXIT = 7
COMMAND = "pytest --junit-xml={junit_xml} -q"
X_A, X_B, Y_C = "tests.test_x::test_a", "tests.test_x::test_b", "tests.test_y::test_c"
#: The branch's last whole run: one failure, in a suite of two test files.
BASE = {X_A: "pass", X_B: "fail", Y_C: "pass"}
CODE_FIX = {"src/app.py": "x = 2  # the fix\n"}


def _cases(cases: "dict[str, str]") -> str:
    """``<testcase>`` elements for ``{id: "pass" | "fail" | "skip" | "flaky"}``."""
    inner = {"fail": "<failure/>", "skip": "<skipped/>", "flaky": "<flakyFailure/>"}
    out = []
    for case_id, outcome in cases.items():
        classname, _, name = case_id.partition("::")
        out.append(
            f'<testcase classname="{classname}" name="{name}" time="0.1">{inner.get(outcome, "")}</testcase>'
        )
    return "".join(out)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "r"
    _init_repo(repo)
    for rel, text in {
        "src/app.py": "x = 1\n",
        "tests/test_x.py": "def test_a():\n    pass\n\ndef test_b():\n    pass\n",
        "tests/test_y.py": "def test_c():\n    pass\n",
        ".prawduct/project-state.yaml": f"test_command: {COMMAND}\n",
    }.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "init")
    return repo


def _record(repo: Path, name: str, cases: "dict[str, str]", *args: str):
    return _run_in(
        repo, "test-evidence", "record", *args, "--from-junit", str(_report(repo, name, _cases(cases)))
    )


def _narrow(repo: Path, name: str, cases: "dict[str, str]", *args: str):
    return _record(repo, name, cases, "--narrow", *args)


def _edit(repo: Path, edits: "dict[str, str]") -> None:
    for rel, text in edits.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)


def _fixed(tmp_path: Path, edits: "dict[str, str] | None" = None, *base_args: str) -> Path:
    """A branch whose last whole run (on T0) failed ``X_B``, then the fix on top: T1."""
    repo = _repo(tmp_path)
    base = _record(repo, "base", BASE, *base_args)
    assert base.returncode == 1, base.stdout + base.stderr  # red: X_B
    _edit(repo, CODE_FIX if edits is None else edits)
    return repo


def _narrow_runs(repo: Path) -> list[dict]:
    return [f for f in _store_facts(repo, suite_ledger.KIND) if f["body"].get("narrowed") is True]


def _legacy_narrow_facts(repo: Path) -> list[dict]:
    return [f for f in _store_facts(repo, "test-run") if (f.get("body") or {}).get("narrowed") is True]


class TestAFixRoundClears:
    def test_a_narrow_run_rerunning_the_failures_and_every_changed_test_file_clears(self, tmp_path):
        repo = _fixed(tmp_path, {**CODE_FIX, "tests/test_x.py": "def test_a():\n    assert 1\n\ndef test_b():\n    pass\n"})

        assert _narrow(repo, "n", {X_A: "pass", X_B: "pass"}).returncode == 0

        round_ = gates.fix_round_clearance(repo)
        [run] = _narrow_runs(repo)
        assert round_.cleared is True, round_.why
        assert round_.facts == (run["id"],)
        assert "the 1 test(s) the branch's last whole run failed and the 1 test file(s)" in round_.why

    def test_a_code_only_fix_clears_once_its_failures_are_rerun(self, tmp_path):
        repo = _fixed(tmp_path)
        before = gates.fix_round_clearance(repo)
        assert (before.cleared, before.route) == (False, True)
        assert "no --narrow run of a declared command met this tree" in before.why

        _narrow(repo, "n", {X_B: "pass"})

        assert gates.fix_round_clearance(repo).cleared is True

    def test_a_deleted_test_file_owes_no_rerun(self, tmp_path):
        """Nothing is left on this tree to select from a test file the fix removed."""
        repo = _fixed(tmp_path)
        (repo / "tests/test_y.py").unlink()

        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)
        assert round_.cleared is True, round_.why

    def test_a_base_from_an_earlier_session_still_anchors_the_round(self, tmp_path):
        """A fix round is scoped by the branch's own whole run, not by the session: a base
        recorded before this session began still anchors it."""
        repo = _fixed(tmp_path)
        (repo / ".prawduct" / ".session-start").write_text("2999-01-01T00:00:00Z")

        _narrow(repo, "n", {X_B: "pass"})

        assert gates.fix_round_clearance(repo).cleared is True


class TestAFixRoundRefusesNamingWhatIsMissing:
    def test_a_failure_the_narrow_runs_did_not_rerun_green(self, tmp_path):
        repo = _fixed(tmp_path)
        _narrow(repo, "n", {X_A: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert (round_.cleared, round_.route) == (False, True)
        assert f"not rerun green on this tree: {X_B}" in round_.why

    def test_a_pass_on_a_retry_or_a_skip_is_not_a_rerun(self, tmp_path):
        """And the older plugin's `cleared` agrees: a flake or a skip clears nothing."""
        repo = _fixed(tmp_path)
        _narrow(repo, "n1", {X_B: "flaky"})
        _narrow(repo, "n2", {X_B: "skip"})

        round_ = gates.fix_round_clearance(repo)

        assert f"not rerun green on this tree: {X_B}" in round_.why
        assert [f["body"]["cleared"] for f in _legacy_narrow_facts(repo)] == [[], []]

    def test_a_changed_test_file_no_narrow_run_selected(self, tmp_path):
        repo = _fixed(tmp_path, {**CODE_FIX, "tests/test_y.py": "def test_c():\n    assert 2\n"})
        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert round_.cleared is False
        assert "changed test file(s) no narrow run on this tree selected: tests/test_y.py" in round_.why
        assert "not rerun" not in round_.why  # the failure itself was rerun

    def test_an_unmapped_changed_file_under_tests_is_unchecked(self, tmp_path):
        repo = _fixed(tmp_path, {**CODE_FIX, "tests/helpers.py": "VALUE = 1\n"})
        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert round_.cleared is False
        assert "no run's manifest maps to a test, so unchecked: tests/helpers.py" in round_.why

    def test_a_tree_whose_files_cannot_be_listed(self, tmp_path, monkeypatch):
        """Unlisted, every changed path would read as deleted and owe no rerun."""
        repo = _fixed(tmp_path, {**CODE_FIX, "tests/test_y.py": "def test_c():\n    assert 2\n"})
        _narrow(repo, "n", {X_B: "pass"})
        assert "no narrow run on this tree selected: tests/test_y.py" in gates.fix_round_clearance(repo).why

        monkeypatch.setattr(gates.evidence, "tree_entries", lambda *_a, **_k: None)
        round_ = gates.fix_round_clearance(repo)

        assert (round_.cleared, round_.route) == (False, True)
        assert "this tree's files cannot be listed" in round_.why

    def test_no_base_on_this_branch(self, tmp_path):
        repo = _fixed(tmp_path)
        _git(repo, "switch", "-qc", "other")
        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert (round_.cleared, round_.route) == (False, False)
        assert (
            f"no whole run of {suite_ledger.command_id(COMMAND)} is recorded on other" in round_.why
        )

    def test_a_narrow_run_with_a_failure_of_its_own(self, tmp_path):
        """The fix broke something the narrow run also ran."""
        repo = _fixed(tmp_path)
        _narrow(repo, "n", {X_B: "pass", X_A: "fail"})

        round_ = gates.fix_round_clearance(repo)

        assert round_.cleared is False
        assert f"on this tree is not green: {X_A}" in round_.why

    def test_a_narrow_run_on_an_earlier_tree(self, tmp_path):
        repo = _fixed(tmp_path)
        _narrow(repo, "n", {X_B: "pass"})
        (repo / "src/app.py").write_text("x = 3  # edited after the narrow run\n")

        round_ = gates.fix_round_clearance(repo)

        assert "no --narrow run of a declared command met this tree" in round_.why

    def test_a_base_that_does_not_name_every_failure(self, tmp_path):
        """A summary-only whole run, newest on the branch, failed five and names one: the rest
        cannot be shown rerun."""
        repo = _fixed(tmp_path)
        tree = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())["evidence_tree"]
        assert evidence.append_test_run(repo, {
            "tree": tree, "passed": 1, "failed": 5, "skipped": 0, "duration_seconds": 1,
            "source": "from-junit", "failed_tests": [X_B],
        })["status"] == "appended"
        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert "does not name every test it failed" in round_.why

    def test_a_degraded_base(self, tmp_path):
        repo = _fixed(tmp_path, None, "--degraded", "two workers died")
        _narrow(repo, "n", {X_B: "pass"})

        assert "reports itself degraded (two workers died)" in gates.fix_round_clearance(repo).why

    def test_a_red_whole_run_on_this_very_tree_is_not_a_fix(self, tmp_path):
        """A rerun on the tree that failed is the flaky guard's question, never a fix."""
        repo = _fixed(tmp_path)
        assert _record(repo, "again", BASE).returncode == 1  # the whole suite, red on T1
        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)

        assert "failed on this very tree" in round_.why

    @pytest.mark.parametrize("ran_at, clears", [
        (None, False),                      # names no start: not trusted to be later
        ("2000-01-01T00:00:00Z", False),    # began before the base
        ("2999-01-01T00:00:00Z", True),     # control
    ])
    def test_only_a_narrow_run_begun_after_the_base_counts(self, tmp_path, ran_at, clears):
        repo = _fixed(tmp_path)
        root = ET.fromstring(f"<testsuite>{_cases({X_B: 'pass'})}</testsuite>")
        body, note = suite_ledger.run_body(
            repo, command=COMMAND, root=root, counts=(1, 0, 0),
            tree=evidence.capture_tree(repo)["tree"], head=None, source="from-junit",
            wall_seconds=None,
        )
        assert note is None, note
        body["narrowed"] = True
        if ran_at:
            body["ran_at"] = ran_at
        assert suite_ledger.append_run(repo, body)["status"] == "appended"

        assert gates.fix_round_clearance(repo).cleared is clears

    def test_another_commands_pass_of_the_same_id_reruns_nothing(self, tmp_path):
        """Two declared commands are often one suite under two environments, sharing ids: a
        failure is rerun only by its own command (review rev-20261203T070937Z-97a6935d R-2)."""
        repo = _repo(tmp_path)
        other = f"{COMMAND} -p no:cacheprovider"
        (repo / ".prawduct" / "project-state.yaml").write_text(
            f"test_commands:\n  - {COMMAND}\n  - {other}\n"
        )
        _git(repo, "commit", "-qam", "two environments")
        base = _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "a", _cases(BASE))),
            "--from-junit", str(_report(repo, "b", _cases({**BASE, X_B: "pass"}))),
        )
        assert base.returncode == 1, base.stdout + base.stderr  # red in the first command only
        _edit(repo, CODE_FIX)

        _narrow(repo, "nb", {X_B: "pass"}, "--command", "2")

        round_ = gates.fix_round_clearance(repo)
        assert round_.cleared is False
        assert f"not rerun green on this tree by {suite_ledger.command_id(COMMAND)}: {X_B}" in round_.why

        _narrow(repo, "na", {X_B: "pass"}, "--command", "1")  # control: its own command reruns it
        assert gates.fix_round_clearance(repo).cleared is True


class TestARestampKeepsItsRunsMoment:
    def test_a_fix_round_after_a_restamp_still_finds_the_run_it_restamped(self, tmp_path, monkeypatch):
        """A restamp writes no fact, by design; the record names the moment of the run it reused
        (`run_timestamp`), so the round still reads that run as the branch's base."""
        from conftest import set_suite_clock

        repo = _repo(tmp_path)
        assert _record(repo, "base", BASE).returncode == 1
        set_suite_clock(monkeypatch, 60)
        restamp = _run_in(repo, "test-evidence", "record", "--restamp")
        assert "restamped" in restamp.stdout, restamp.stdout + restamp.stderr
        _edit(repo, CODE_FIX)
        set_suite_clock(monkeypatch, 120)

        _narrow(repo, "n", {X_B: "pass"})

        round_ = gates.fix_round_clearance(repo)
        assert round_.cleared is True, round_.why


class TestTheVerifyPassReadsIt:
    def test_the_precondition_dispatches_on_a_cleared_round_and_refuses_naming_what_is_missing(self, tmp_path):
        repo = _repo(tmp_path)
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(repo, head, head_tree=head_tree, head_commit=head)
        assert _record(repo, "base", BASE).returncode == 1
        _edit(repo, CODE_FIX)

        refused = _run_begin(repo, "--mode", "verify-resolutions")
        assert refused.returncode == STALE_EVIDENCE_EXIT, refused.stdout
        assert f"Or clear it as a fix round — not yet: no --narrow run" in refused.stdout
        assert "record --narrow --from-junit <report>" in refused.stdout

        assert _narrow(repo, "n", {X_A: "pass"}).returncode == 0
        short = _run_begin(repo, "--mode", "verify-resolutions")
        assert short.returncode == STALE_EVIDENCE_EXIT
        assert f"not rerun green on this tree: {X_B}" in short.stdout

        assert _narrow(repo, "n2", {X_B: "pass"}).returncode == 0
        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["narrow_cleared"] == ", ".join(r["id"] for r in _narrow_runs(repo))
        directives = critic_consolidate.dispatch_directives(manifest, [])
        assert critic_consolidate.NARROW_CLEARED_DIRECTIVE in directives
        without = critic_consolidate.dispatch_directives({**manifest, "narrow_cleared": None}, [])
        assert critic_consolidate.NARROW_CLEARED_DIRECTIVE not in without

    def test_a_branch_with_no_base_is_refused_naming_it_and_offered_no_narrow_route(self, tmp_path):
        repo = _repo(tmp_path)
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
        _seed_prior_review_with_blocker(repo, head, head_tree=head_tree, head_commit=head)
        assert _record(repo, "base", BASE).returncode == 1
        _git(repo, "switch", "-qc", "other")
        _edit(repo, CODE_FIX)

        refused = _run_begin(repo, "--mode", "verify-resolutions")

        assert refused.returncode == STALE_EVIDENCE_EXIT, refused.stdout
        assert "No fix round to clear it: no whole run of" in refused.stdout
        assert "record --narrow --from-junit <report>" not in refused.stdout

    def test_test_status_and_the_pr_gate_still_owe_the_suite_and_say_the_round_cleared(self, tmp_path):
        """The reviewer's protocol keys on the label line; the exit code, and so the PR gate
        (`tests_are_current`), still owe the whole suite on the same state."""
        repo = _fixed(tmp_path)
        _narrow(repo, "n", {X_B: "pass"})
        assert gates.fix_round_clearance(repo).cleared is True

        result = _run_in(repo, "test-status")

        assert result.returncode == 1
        assert gates.tests_are_current(repo)[0] is False
        [label_line] = [l for l in result.stdout.splitlines() if l.startswith(gates.NARROW_CLEARED_LABEL)]
        assert label_line.startswith(f"{gates.NARROW_CLEARED_LABEL}: narrow run(s) ")
        assert "delegate runs" not in result.stdout  # a --narrow fact is no delegate's run

    def test_without_a_cleared_round_test_status_prints_no_label(self, tmp_path):
        repo = _fixed(tmp_path)
        _narrow(repo, "n", {X_A: "pass"})

        result = _run_in(repo, "test-status")

        assert result.returncode == 1 and gates.NARROW_CLEARED_LABEL not in result.stdout

    def test_the_test_status_line_and_both_protocol_carriers_name_one_label(self):
        """The reviewer's rule keys on the line `test-status` prints: one literal,
        in the code, the directive and both carriers of the failing-evidence rule."""
        root = Path(__file__).resolve().parents[1] / "plugin"
        label = f"`{gates.NARROW_CLEARED_LABEL}:`"
        clause = f"(none in `verify-resolutions` after {label})"
        for rel in ("skills/critic/goals-1-3.md", "skills/critic/review-protocol.md"):
            text = (root / rel).read_text(encoding="utf-8")
            assert text.count(f"Test failures in evidence → **BLOCKING** {clause}") == 1, rel
        assert label in critic_consolidate.NARROW_CLEARED_DIRECTIVE


class TestTheRecorder:
    def test_a_narrow_report_leaves_the_record_and_says_where_the_round_stands(self, tmp_path):
        repo = _fixed(tmp_path)
        saved = (repo / ".prawduct" / ".test-evidence.json").read_bytes()

        short = _narrow(repo, "n1", {X_A: "pass"})
        done = _narrow(repo, "n2", {X_B: "pass"})

        assert short.returncode == 0 and done.returncode == 0, short.stderr + done.stderr
        assert f"fix round not cleared yet: not rerun green on this tree: {X_B}" in short.stdout
        assert "fix round cleared: narrow run(s)" in done.stdout
        assert (repo / ".prawduct" / ".test-evidence.json").read_bytes() == saved
        # The older plugin's fact, still written, with what it reads.
        assert [f["body"]["cleared"] for f in _legacy_narrow_facts(repo)] == [[], [X_B]]

    def test_narrow_without_a_report_is_refused(self, tmp_path):
        repo = _fixed(tmp_path)

        result = _run_in(repo, "test-evidence", "record", "--narrow")

        assert result.returncode == 2
        assert "--narrow ingests a report of the run you made" in result.stderr
        assert _narrow_runs(repo) == [] and _legacy_narrow_facts(repo) == []


def _scope_record(for_report: Path, scope: str, **extra) -> None:
    record = {"v": report_scope.SCHEMA_VERSION, "scope": scope, "report": str(for_report), **extra}
    report_scope.record_path(for_report).write_text(json.dumps(record))


class TestWhatANarrowReportMayCarry:
    def test_a_partial_scope_record_is_the_expected_case(self, tmp_path):
        """Products following the report contract write `partial` beside a narrowed
        run; --narrow takes it, where a whole-suite ingest refuses it."""
        repo = _fixed(tmp_path)
        report = _report(repo, "n", _cases({X_B: "pass"}))
        _scope_record(report, report_scope.PARTIAL, why="-k narrow", at="2026-08-13T13:00:00Z")

        assert _run_in(repo, "test-evidence", "record", "--narrow", "--from-junit", str(report)).returncode == 0
        assert len(_narrow_runs(repo)) == 1

    def test_any_other_scope_refusal_stands(self, tmp_path):
        """A record describing another report is not a narrow run's record."""
        repo = _fixed(tmp_path)
        report = _report(repo, "n", _cases({X_B: "pass"}))
        _scope_record(report, report_scope.PARTIAL, report=str(tmp_path / "other.xml"))

        result = _run_in(repo, "test-evidence", "record", "--narrow", "--from-junit", str(report))

        assert result.returncode == 2, result.stdout
        assert "refusing to record" in result.stderr
        assert _narrow_runs(repo) == [] and _legacy_narrow_facts(repo) == []

    def test_a_report_that_cannot_be_tied_to_this_tree_records_nothing_and_fails(self, tmp_path):
        """The fact is a --narrow record's whole purpose: none written is not a success."""
        repo = _fixed(tmp_path)
        report = _report(repo, "n", _cases({X_B: "pass"}))
        (repo / "src/app.py").write_text("x = 4  # edited after the run\n")
        future = report.stat().st_mtime + 30
        os.utime(repo / "src/app.py", (future, future))

        result = _run_in(repo, "test-evidence", "record", "--narrow", "--from-junit", str(report))

        assert result.returncode != 0, result.stdout
        assert "not recorded" in result.stderr
        assert _narrow_runs(repo) == [] and _legacy_narrow_facts(repo) == []
