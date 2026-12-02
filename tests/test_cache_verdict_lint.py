"""The merge check for test caching (wave B Chunk 03; #1244, owner rulings 2026-12-02).

With `Test caching` on, an undeclared uncacheable cause on the reviewed tree's
whole-suite run is `test-uncacheable`: blocking at the merge boundary, an
observation at mid-build reviews. No run, or one with no cache verdict, is an
observation that the review could not check — never a pass and never a block.
Off is silent: no read, a count of zero, no line.
"""

from __future__ import annotations

from pathlib import Path

from test_caching_switch import _prefs
from test_testament_cache_probes import repo  # noqa: F401 — `repo` is a fixture

from lib import cache_verdict_lint as cvl
from lib import critic_consolidate, determinism_lint, evidence, record_lint

CAUSE = {"kind": "clock_read", "site": "tests/conftest.py:now", "scope": "process",
         "count": 3, "tests": ["tests.test_x::test_a"]}


def _tree(repo: Path) -> str:
    return evidence.capture_tree(repo)["tree"]


def _run(repo: Path, **body) -> None:
    fact = {"tree": _tree(repo), "passed": 3, "failed": 0, "skipped": 0,
            "duration_seconds": 1, "source": "run", **body}
    assert evidence.append_test_run(repo, fact)["status"] == "appended"


def _on(repo: Path) -> None:
    _prefs(repo, "- **Test caching**: on")


def _rated(repo: Path, stage: str) -> "tuple[list[dict], list[dict]]":
    """The check through record-lint's grading and the review's stage narrowing."""
    findings, unchecked, no_answer = cvl.check(repo, _tree(repo))
    lint = {"findings": findings, "unchecked": unchecked,
            "counts": {cvl.CHECK: None if no_answer else len(findings)}}
    mode = "cumulative" if stage == "boundary" else "chunk"
    partial = critic_consolidate.record_lint_partial({"mode": mode, "record_lint": lint, "stage": stage})
    return partial.get("findings") or [], partial.get("observations") or []


class TestOffIsSilent:
    def test_without_the_switch_nothing_is_read(self, repo, monkeypatch):
        _run(repo, cache_judged=True, uncacheable=[CAUSE])
        calls = []
        monkeypatch.setattr(evidence, "read_facts", lambda *a, **k: calls.append(a))

        assert cvl.check(repo, _tree(repo)) == ([], [], set())
        assert calls == []


class TestOnItChecks:
    def test_an_undeclared_cause_blocks_at_the_boundary(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE])

        findings, _observations = _rated(repo, "boundary")

        [finding] = findings
        assert finding["severity"] == "blocking"
        assert "clock_read at tests/conftest.py:now" in str(finding)
        assert "may predate this change" in str(finding)

    def test_it_is_an_observation_at_a_mid_build_review(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE])

        findings, observations = _rated(repo, "inner")

        assert findings == []
        assert any("clock_read at tests/conftest.py:now" in str(o) for o in observations)

    def test_a_judged_run_with_no_cause_finds_nothing_and_counts_zero(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[])

        assert cvl.check(repo, _tree(repo)) == ([], [], set())


class TestNoDataIsAnObservation:
    def test_no_run_on_the_reviewed_tree_cannot_check(self, repo):
        _on(repo)

        findings, unchecked, no_answer = cvl.check(repo, _tree(repo))

        assert findings == [] and no_answer == {cvl.CHECK}
        [line] = unchecked
        assert line.startswith(f"{cvl.NO_DATA} unchecked")
        assert record_lint.graded({"findings": [], "unchecked": unchecked})[0]["severity"] is None

    def test_a_run_without_a_verdict_cannot_check_and_never_blocks(self, repo):
        _on(repo)
        _run(repo)  # a local fallback: no cache_judged

        findings, observations = _rated(repo, "boundary")

        assert findings == [], "could-not-check never blocks, even at the boundary"
        assert any("carries no cache verdict" in str(o) for o in observations)

    def test_causes_left_out_are_named_and_the_count_withheld(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE], causes_left_out=4)

        findings, unchecked, no_answer = cvl.check(repo, _tree(repo))

        assert len(findings) == 1 and no_answer == {cvl.CHECK}
        assert "4 further cause(s)" in unchecked[0]


class TestOneFindingPerSite:
    def test_a_static_finding_in_the_same_file_folds_into_the_measured_one(self):
        measured = {"check": cvl.CHECK, "path": "tests/conftest.py", "line": None, "detail": "measured."}
        static = {"check": determinism_lint.CLOCK_FAKE_CHECK, "path": "tests/conftest.py", "line": 7, "detail": "s"}
        elsewhere = {"check": determinism_lint.CLOCK_FAKE_CHECK, "path": "tests/other.py", "line": 2, "detail": "o"}

        kept = cvl.merge_static([measured, static, elsewhere], determinism_lint.CHECKS)

        assert [f["path"] for f in kept] == ["tests/conftest.py", "tests/other.py"]
        assert f"{determinism_lint.CLOCK_FAKE_CHECK} line 7" in kept[0]["detail"]


def test_record_lint_rates_the_check_blocking_and_its_no_data_entries_nothing():
    assert record_lint.SEVERITY[cvl.CHECK] == "blocking"
    assert cvl.NO_DATA not in record_lint.SEVERITY
    assert cvl.CHECK not in record_lint.INNER_BLOCKING
    assert cvl.CHECK in record_lint.CHECKS


def test_record_lint_delivers_it_through_its_arm(repo):
    """At the layer the review reads: `lint_records`, not the module alone."""
    _on(repo)
    _run(repo, cache_judged=True, uncacheable=[CAUSE])
    tree = _tree(repo)

    result = record_lint.lint_records(repo, repo / ".prawduct", ["a.txt"], tree, tree)

    assert [f["check"] for f in result["findings"] if f["check"] == cvl.CHECK] == [cvl.CHECK]
    assert result["counts"][cvl.CHECK] == 1
