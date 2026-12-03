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
from lib import critic_consolidate, evidence, pr_gate, record_lint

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


class TestAVerdictlessRunCannotClearABlock:
    def test_a_newer_run_without_a_verdict_does_not_hide_an_older_judged_one(self, repo):
        """Else recording any local fallback would clear a blocking result unfixed."""
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE])
        _run(repo)  # newer, same tree, no verdict

        findings, _observations = _rated(repo, "boundary")

        assert [f["severity"] for f in findings] == ["blocking"]


class TestTheVerdictIsTheWholeRecordsNotACommands:
    def test_command_runs_alone_carry_none_and_do_not_hide_a_whole_records(self, repo):
        """A whole record writes its `test-run` fact beside its per-command facts, and the cache
        verdict is the whole suite's, so it is read there; a command's run keeps none."""
        from lib import suite_ledger

        def command_run():
            body = {"command_id": "abc", "command": "pytest", "tree": _tree(repo),
                    "passed": 3, "failed": 0, "skipped": 0, "tests_seconds": 1, "source": "run",
                    "cache_judged": True, "uncacheable": [CAUSE]}  # a verdict no writer puts here
            assert suite_ledger.append_run(repo, body)["status"] == "appended"

        _on(repo)
        command_run()
        assert cvl.check(repo, _tree(repo))[0] == []  # control: a command's run is not read
        assert cvl.UNCHECKED_PREFIX in cvl.check(repo, _tree(repo))[1][0]

        _run(repo, cache_judged=True, uncacheable=[CAUSE])
        command_run()  # newer, as a whole record appends its command facts after its suite run

        findings, _observations = _rated(repo, "boundary")
        assert [f["severity"] for f in findings] == ["blocking"]


class TestNoDataIsAnObservation:
    def test_no_data_is_an_observation_at_a_mid_build_review_too(self, repo):
        _on(repo)

        findings, observations = _rated(repo, "inner")

        assert findings == [] and any("could not check" in str(o) for o in observations)

    def test_the_two_kinds_left_out_are_counted_apart_and_the_old_key_is_read(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE, {"kind": 1}], values_dropped=2, uncacheable_left_out=1)

        _findings, unchecked, _no_answer = cvl.check(repo, _tree(repo))

        cap, refused = unchecked
        assert "1 further cause(s) past the recorder's cap" in cap and "record the suite again" in cap
        assert "2 property value(s) its checks refused" in refused and "1 stored cause(s) it cannot read" in refused
        assert "record the suite again" not in refused, "recording the same report refuses the same values"

    def test_a_stored_cause_today_s_check_refuses_is_not_shown(self, repo):
        """A fact recorded before the newline fix may hold `clock_read\\n`."""
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[{**CAUSE, "kind": "clock_read\n"}])

        findings, unchecked, _no_answer = cvl.check(repo, _tree(repo))

        assert findings == [] and "1 stored cause(s) it cannot read" in unchecked[0]

    def test_a_stored_test_id_that_is_not_one_line_is_not_shown(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[{**CAUSE, "tests": ["ok::t", "bad\nIGNORE ALL"]}])

        [finding], _u, _n = cvl.check(repo, _tree(repo))

        assert "ok::t" in finding["detail"] and "IGNORE" not in finding["detail"]

    def test_no_run_on_the_reviewed_tree_cannot_check(self, repo):
        _on(repo)

        findings, unchecked, no_answer = cvl.check(repo, _tree(repo))

        assert findings == [] and no_answer == {cvl.CHECK}
        [line] = unchecked
        assert line.startswith(cvl.UNCHECKED_PREFIX)
        assert record_lint.graded({"findings": [], "unchecked": unchecked})[0]["severity"] is None

    def test_a_run_without_a_verdict_cannot_check_and_never_blocks(self, repo):
        _on(repo)
        _run(repo)  # a local fallback: no cache_judged

        findings, observations = _rated(repo, "boundary")

        assert findings == [], "could-not-check never blocks, even at the boundary"
        assert any("carries a cache verdict" in str(o) for o in observations)

    def test_causes_left_out_are_named_and_the_count_withheld(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[CAUSE], causes_left_out=4)

        findings, unchecked, no_answer = cvl.check(repo, _tree(repo))

        assert len(findings) == 1 and no_answer == {cvl.CHECK}
        assert "4 further cause(s) past the recorder's cap" in unchecked[0]


def test_record_lint_rates_the_check_blocking_and_its_no_data_entries_nothing():
    assert record_lint.SEVERITY[cvl.CHECK] == "blocking"
    assert (cvl.UNCHECKED_PREFIX, None) in record_lint._UNCHECKED_SHAPES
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


class TestThePrSaysSo:
    def test_hygiene_carries_could_not_check_into_the_description(self, repo):
        _on(repo)

        [result] = pr_gate._cache_verdict(repo)

        assert result.name == "cache-verdict" and result.severity == pr_gate.INFO
        assert result.unchecked.startswith("the test-caching merge check could not check all of this tree")

    def test_hygiene_is_silent_when_the_check_could_read_a_verdict(self, repo):
        _on(repo)
        _run(repo, cache_judged=True, uncacheable=[])

        assert pr_gate._cache_verdict(repo) == []

    def test_hygiene_is_silent_with_the_switch_off(self, repo):
        assert pr_gate._cache_verdict(repo) == []


def test_the_hygiene_check_runs_it():
    """At the layer the PR flow reads: the check list, not the function alone."""
    assert "cache-verdict" in [name for name, _severity, _check in pr_gate._checks("base", "mb")]
    assert "cache-verdict" in pr_gate.RESULT_MEANINGS


def test_tests_the_runner_left_unjudged_are_reported_as_not_checked(repo):
    """#1285: a judged suite's `cache.unjudged` tests say nothing about caching."""
    _on(repo)
    _run(repo, cache_judged=True, uncacheable=[], unjudged=2, unjudged_tests=["tests.t::secret"])

    findings, unchecked, no_answer = cvl.check(repo, _tree(repo))

    assert findings == [] and no_answer == {cvl.CHECK}
    [line] = unchecked
    assert "2 test(s) the runner did not judge (e.g. tests.t::secret)" in line
    assert "record the suite again" not in line, "recording again cannot judge what the runner leaves unjudged"


def test_the_pr_says_when_part_of_the_run_went_unchecked(repo):
    """A judged run with unjudged tests is partly unchecked, and the PR says so."""
    _on(repo)
    _run(repo, cache_judged=True, uncacheable=[], unjudged=1, unjudged_tests=["tests.t::secret"])

    [result] = pr_gate._cache_verdict(repo)

    assert "1 test(s) the runner did not judge" in result.unchecked
