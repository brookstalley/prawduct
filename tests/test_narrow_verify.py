"""A fixed failing test clears the verify pass without a whole-suite rerun (#1277).

After a review finds a failing test and the builder fixes it, `critic-begin
--mode verify-resolutions` refused (exit 7) until a new whole-suite record
landed. `test-evidence record --narrow --from-junit <report>` ingests the
builder's own run of the fixed tests as one narrowed fact carrying `cleared`,
and the precondition dispatches when that fact met this tree and cleared every
failure this session's record holds. The saved record, `test-status`'s verdict
and the PR's gate are untouched: the whole suite stays owed at the boundary.

Each condition the relief rests on has a case that must still refuse.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from test_critic_consolidate import (
    PARTIALS_REL,
    _commit_file,
    _git,
    _init_repo,
    _run_begin,
    _seed_prior_review_with_blocker,
    _store_facts,
)

from lib import evidence, gates

STALE_EVIDENCE_EXIT = 7
FAILING = ["tests.test_x::test_a", "tests.test_x::test_b"]
SESSION_START = "2026-08-13T00:00:00Z"
RECORDED_AT = "2026-08-13T12:00:00Z"


def _run(repo: Path, *args: str):
    from _hook_inproc import run_hook  # noqa: PLC0415

    return run_hook(*args, cwd=repo, env={"CLAUDE_PROJECT_DIR": str(repo)})


def _repo_with_a_red_record(tmp_path: Path, **record_overrides) -> Path:
    """A review with a blocking finding, a red whole-suite record from this
    session naming its failures, then the fix in the working tree."""
    repo = tmp_path / "r"
    _init_repo(repo)
    head = _commit_file(repo, "src/app.py", "x = 1\n", "init")
    head_tree = _git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
    prawduct = repo / ".prawduct"
    prawduct.mkdir(exist_ok=True)
    _seed_prior_review_with_blocker(repo, head, head_tree=head_tree, head_commit=head)
    record = {
        "timestamp": RECORDED_AT,
        "passed": 10,
        "failed": len(FAILING),
        "skipped": 0,
        "duration_seconds": 3,
        "command": "pytest",
        "verifier": "test-reference-verify (floor: symbol-grep)",
        "tests_executed": ["tests/test_x.py"],
        "changes_referenced": [],
        "coverage_level": "referenced",
        "evidence_tree": evidence.capture_tree(repo)["tree"],
        "failed_tests": list(FAILING),
    }
    record.update(record_overrides)
    record = {k: v for k, v in record.items() if v is not None}
    (prawduct / ".test-evidence.json").write_text(json.dumps(record))
    (prawduct / ".session-start").write_text(SESSION_START)
    (repo / "src/app.py").write_text("x = 2  # the fix\n")
    return repo


def _junit(tmp_path: Path, cases: "dict[str, str]", name: str = "narrow.xml") -> Path:
    """A report of the builder's narrow run: ``{id: "pass" | "fail" | "skip"}``."""
    body = []
    for case_id, outcome in cases.items():
        classname, _, test = case_id.partition("::")
        inner = {"fail": "<failure message='boom'/>", "skip": "<skipped/>"}.get(outcome, "")
        body.append(f'<testcase classname="{classname}" name="{test}" time="0.1">{inner}</testcase>')
    failures = sum(o == "fail" for o in cases.values())
    report = tmp_path / name
    report.write_text(
        f'<?xml version="1.0"?><testsuite name="t" tests="{len(cases)}" failures="{failures}" '
        f'errors="0" skipped="0" time="0.2">{"".join(body)}</testsuite>'
    )
    # The run came after the fix: a report as new as the edit it follows cannot
    # show which tree it met, and the recorder rightly withholds the stamp.
    later = time.time() + 10
    os.utime(report, (later, later))
    return report


def _narrow(repo: Path, report: Path):
    return _run(repo, "test-evidence", "record", "--narrow", "--from-junit", str(report))


def _narrow_facts(repo: Path) -> list[dict]:
    return [f for f in _store_facts(repo, "test-run") if (f.get("body") or {}).get("narrowed") is True]


class TestRecordNarrow:
    def test_it_appends_one_fact_clearing_the_passing_failures_and_leaves_the_record(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        saved = (repo / ".prawduct" / ".test-evidence.json").read_text()
        report = _junit(tmp_path, {FAILING[0]: "pass", FAILING[1]: "pass", "tests.test_y::test_c": "pass"})

        result = _narrow(repo, report)

        assert result.returncode == 0, result.stderr
        assert "cleared 2 of the saved record's failing test(s)" in result.stdout
        [fact] = _narrow_facts(repo)
        assert fact["body"]["cleared"] == FAILING
        assert fact["body"]["failed"] == 0
        # The saved record, and so `test-status` and the PR gate, are untouched.
        assert (repo / ".prawduct" / ".test-evidence.json").read_text() == saved
        assert not gates.tests_are_current(repo)[0]

    def test_a_skipped_or_failing_case_clears_nothing(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        report = _junit(tmp_path, {FAILING[0]: "skip", FAILING[1]: "fail"})

        _narrow(repo, report)

        [fact] = _narrow_facts(repo)
        assert fact["body"]["cleared"] == []

    def test_narrow_without_a_report_is_refused(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)

        result = _run(repo, "test-evidence", "record", "--narrow")

        assert result.returncode == 2
        assert "--narrow ingests a report of the run you made" in result.stderr
        assert _narrow_facts(repo) == []


class TestTheVerifyPassReadsIt:
    def test_a_narrow_run_clearing_every_failure_dispatches(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        refused = _run_begin(repo, "--mode", "verify-resolutions")
        assert refused.returncode == STALE_EVIDENCE_EXIT, refused.stdout
        # The refusal names the route, because the record's only problem is failures.
        assert "record --narrow --from-junit <report>" in refused.stdout

        assert _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING})).returncode == 0
        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert (repo / PARTIALS_REL / "manifest.json").exists()

    def test_test_status_stays_stale_and_says_the_failures_were_cleared(self, tmp_path):
        """The reviewer's protocol keys on this line, so a verify pass does not rate
        failures the narrow run showed fixed; the exit code still owes the suite."""
        repo = _repo_with_a_red_record(tmp_path)
        _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING}))

        result = _run(repo, "test-status")

        assert result.returncode == 1
        assert f"{gates.NARROW_CLEARED_LABEL}: every failing test above passed" in result.stdout

    def test_one_failure_left_uncleared_still_refuses(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        _narrow(repo, _junit(tmp_path, {FAILING[0]: "pass"}))

        result = _run_begin(repo, "--mode", "verify-resolutions")

        assert result.returncode == STALE_EVIDENCE_EXIT, result.stdout

    def test_a_narrow_run_with_a_failure_of_its_own_still_refuses(self, tmp_path):
        """The fix broke something the narrow run also ran: not cleared."""
        repo = _repo_with_a_red_record(tmp_path)
        _narrow(repo, _junit(tmp_path, {**{i: "pass" for i in FAILING}, "tests.test_y::test_c": "fail"}))

        assert gates.narrow_clearance(repo) == (True, None)
        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == STALE_EVIDENCE_EXIT

    def test_a_narrow_run_on_another_tree_still_refuses(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING}))
        (repo / "src/app.py").write_text("x = 3  # edited after the narrow run\n")

        assert gates.narrow_clearance(repo) == (True, None)
        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == STALE_EVIDENCE_EXIT

    def test_a_capped_failure_list_is_not_eligible(self, tmp_path):
        """More failures than ids: the rest cannot be shown cleared."""
        repo = _repo_with_a_red_record(tmp_path, failed=5)
        _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING}))

        assert gates.narrow_clearance(repo) == (False, None)
        refused = _run_begin(repo, "--mode", "verify-resolutions")
        assert refused.returncode == STALE_EVIDENCE_EXIT
        assert "record --narrow" not in refused.stdout

    def test_a_degraded_record_is_not_eligible(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path, degraded="contended run")
        _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING}))

        assert gates.narrow_clearance(repo) == (False, None)
        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == STALE_EVIDENCE_EXIT

    def test_a_record_from_an_earlier_session_is_not_eligible(self, tmp_path):
        repo = _repo_with_a_red_record(tmp_path)
        (repo / ".prawduct" / ".session-start").write_text("2026-08-14T00:00:00Z")
        _narrow(repo, _junit(tmp_path, {i: "pass" for i in FAILING}))

        assert gates.narrow_clearance(repo) == (False, None)
        assert _run_begin(repo, "--mode", "verify-resolutions").returncode == STALE_EVIDENCE_EXIT
