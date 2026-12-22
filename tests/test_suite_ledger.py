"""One record per declared test command, with its per-test results (wave 2 of test proportionality).

Design: `.prawduct/artifacts/test-evidence-ledger-design.md` L2, L3, L7. `test-evidence record`
appends a `test-command-run` fact for each declared command whose report it read, carrying that
command's counts and a pointer to two content-addressed files beside the evidence store: the
sorted test ids with their files, and the outcomes and times aligned to them. `--command` records
one command alone and leaves the saved suite record untouched. No reader of `test-run` facts sees
the new kind, so one command's run never vouches for the suite.
"""

from __future__ import annotations

import gzip
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin"))

from conftest import TEST_NOW_EPOCH  # noqa: E402
from test_plugin_runtime import _git, _run_in, as_just_run  # noqa: E402

from lib import evidence, suite_ledger  # noqa: E402

UNIT = "uv run pytest tests/unit --junit-xml={junit_xml}"
WEB = "npm test -- --reporter=junit --output={junit_xml}"


def _root(cases: str):
    return ET.fromstring(f'<testsuites><testsuite name="s">{cases}</testsuite></testsuites>')


class TestCommandIdentity:
    def test_a_command_is_named_by_its_text_and_the_fallback_by_a_fixed_id(self):
        assert suite_ledger.command_id(UNIT) == suite_ledger.command_id(UNIT)
        assert suite_ledger.command_id(UNIT) != suite_ledger.command_id(UNIT + " -x")
        assert len(suite_ledger.command_id(UNIT)) == 12
        assert suite_ledger.command_id(None) == "default"

    def test_a_command_is_selected_by_position_or_id_and_an_unknown_one_lists_them(self):
        declared = [UNIT, WEB]
        assert suite_ledger.select_command(declared, "2") == (1, "")
        assert suite_ledger.select_command(declared, suite_ledger.command_id(UNIT)) == (0, "")
        index, why = suite_ledger.select_command(declared, "3")
        assert index is None and suite_ledger.command_id(WEB) in why and WEB in why


class TestRowsFromAReport:
    def test_each_outcome_is_read_from_the_case_and_a_retry_marked_by_the_recorder_too(self):
        rows = suite_ledger.rows_from_root(_root(
            '<testcase classname="t" name="ok" time="0.5"/>'
            '<testcase classname="t" name="bad"><failure/></testcase>'
            '<testcase classname="t" name="boom"><error/><failure/></testcase>'
            '<testcase classname="t" name="skip"><skipped/></testcase>'
            '<testcase classname="t" name="flake"><flakyFailure/></testcase>'
            '<testcase classname="t" name="rerun"><failure/></testcase>'
        ), retried={"t::rerun"})
        assert {i: o for i, (o, _s, _f) in rows.items()} == {
            "t::ok": "p", "t::bad": "f", "t::boom": "e", "t::skip": "s",
            "t::flake": "r", "t::rerun": "r",
        }
        assert rows["t::ok"][1] == 0.5

    def test_an_id_reported_twice_keeps_the_worse_outcome_and_the_summed_time(self):
        rows = suite_ledger.rows_from_root(_root(
            '<testcase classname="t" name="x" time="1"/>'
            '<testcase classname="t" name="x" time="2"><failure/></testcase>'
            '<testcase classname="t" name="x" time="3"/>'
        ))
        assert rows == {"t::x": ("f", 6.0, None)}


class TestFilesAreFoundWithoutReadingALanguage:
    TRACKED = [
        "tests/test_x.py",
        "src/test/java/com/a/BarTest.java",
        "web/test/cart.test.mjs",
        "a/dup.py",
        "b/dup.py",
    ]

    def _files(self, *ids, file_attr=None):
        rows = {i: ("p", 0.0, file_attr) for i in ids}
        return suite_ledger.resolve_files(rows, self.TRACKED)

    def test_a_classname_read_as_a_path_finds_the_one_file_it_ends(self):
        files = self._files("tests.test_x.TestFoo::test_a", "com.a.BarTest::works")
        assert files == {
            "tests.test_x.TestFoo::test_a": "tests/test_x.py",
            "com.a.BarTest::works": "src/test/java/com/a/BarTest.java",
        }

    def test_the_reports_own_file_and_a_classname_that_is_a_path_are_taken_as_they_are(self):
        assert self._files("web/test/cart.test.mjs::adds") == {
            "web/test/cart.test.mjs::adds": "web/test/cart.test.mjs"
        }
        assert self._files("weird::case", file_attr="a/dup.py") == {"weird::case": "a/dup.py"}

    def test_an_ambiguous_or_unknown_classname_is_unknown_never_a_guess(self):
        assert self._files("dup::t", "nowhere.at_all::t") == {"dup::t": None, "nowhere.at_all::t": None}


def _store_repo(tmp_path: Path) -> Path:
    repo = tmp_path / "ledger"
    repo.mkdir()
    (repo / "tests").mkdir()
    (repo / "tests" / "test_x.py").write_text("def test_a():\n    pass\n")
    (repo / ".prawduct").mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "c1")
    return repo


class TestSidecarFiles:
    ROWS = {"tests.test_x::test_a": ("p", 0.25, None), "tests.test_x::test_b": ("f", 1.5, None)}

    def test_results_round_trip_and_two_runs_of_the_same_tests_share_one_manifest(self, tmp_path):
        repo = _store_repo(tmp_path)
        files = {i: "tests/test_x.py" for i in self.ROWS}
        first = suite_ledger.write_sidecars(repo, self.ROWS, files)
        second = suite_ledger.write_sidecars(
            repo, {**self.ROWS, "tests.test_x::test_b": ("p", 1.0, None)}, files
        )
        assert first["manifest"] == second["manifest"] and first["results"] != second["results"]
        assert len(list(suite_ledger.sidecar_dir(repo).iterdir())) == 3
        assert suite_ledger.read_results(repo, {"tests": first}) == {
            "tests.test_x::test_a": ("p", 0.25, "tests/test_x.py"),
            "tests.test_x::test_b": ("f", 1.5, "tests/test_x.py"),
        }

    def test_an_altered_or_missing_file_is_no_data(self, tmp_path):
        repo = _store_repo(tmp_path)
        pointer = suite_ledger.write_sidecars(repo, self.ROWS, {})
        assert suite_ledger.read_results(repo, {"tests": pointer}) is not None
        path = suite_ledger.sidecar_dir(repo) / f"{pointer['results']}.json.gz"
        document = json.loads(gzip.decompress(path.read_bytes()))
        document["outcome"] = "pp"  # the failure, laundered green
        path.write_bytes(gzip.compress(json.dumps(document).encode()))
        assert suite_ledger.read_results(repo, {"tests": pointer}) is None
        path.unlink()
        assert suite_ledger.read_results(repo, {"tests": pointer}) is None

    def test_a_report_whose_cases_do_not_account_for_its_counts_keeps_no_results(self, tmp_path):
        repo = _store_repo(tmp_path)
        body, note = suite_ledger.run_body(
            repo, command=UNIT, root=_root('<testcase classname="t" name="a"/>'),
            counts=(5, 0, 0), tree=None, head=None, source="run", wall_seconds=None,
        )
        assert "tests" not in body and "1 test case(s)" in note and "5 counted" in note
        assert body["passed"] == 5


# --- the recorder ---------------------------------------------------------------------------


def _declared_repo(tmp_path: Path, *commands: str) -> Path:
    repo = _store_repo(tmp_path)
    (repo / ".prawduct" / "project-state.yaml").write_text(
        "test_commands:\n" + "".join(f"  - {c}\n" for c in commands)
    )
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "declare")
    return repo


def _report(repo: Path, name: str, cases: str) -> Path:
    path = repo.parent / f"{name}.xml"
    path.write_text(f'<?xml version="1.0"?><testsuite name="{name}" time="1">{cases}</testsuite>')
    return as_just_run(path, tree=repo)


UNIT_CASES = (
    '<testcase classname="tests.test_x" name="test_a" time="0.2"/>'
    '<testcase classname="tests.test_x" name="test_b" time="0.3"><failure/></testcase>'
)
WEB_CASES = '<testcase classname="web" name="renders" time="0.1"/>'


def _runs(repo: Path, kind: str) -> list[dict]:
    return evidence.facts_of_kind(evidence.read_facts(repo), kind)


class TestTheRecorderRecordsEachCommand:
    def test_one_report_per_declared_command_is_one_run_each_with_its_own_counts(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        res = _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES)),
            "--from-junit", str(_report(repo, "web", WEB_CASES)),
        )
        assert res.returncode == 1, res.stderr  # the unit report holds a failure
        unit, web = (f["body"] for f in _runs(repo, suite_ledger.KIND))
        assert (unit["command_id"], unit["command"]) == (suite_ledger.command_id(UNIT), UNIT)
        assert (unit["passed"], unit["failed"], unit["skipped"]) == (1, 1, 0)
        assert unit["failed_tests"] == ["tests.test_x::test_b"]
        assert (web["command_id"], web["passed"], web["failed"]) == (suite_ledger.command_id(WEB), 1, 0)
        assert unit["tree"] == web["tree"] and unit["source"] == "from-junit"
        # The pairing is by position, so it is printed where the operator can see a wrong one.
        assert f"unit.xml recorded as command 1 ({suite_ledger.command_id(UNIT)}): {UNIT}" in res.stderr
        assert f"web.xml recorded as command 2 ({suite_ledger.command_id(WEB)}): {WEB}" in res.stderr
        assert suite_ledger.read_results(repo, unit) == {
            "tests.test_x::test_a": ("p", 0.2, "tests/test_x.py"),
            "tests.test_x::test_b": ("f", 0.3, "tests/test_x.py"),
        }
        # The suite's own record and fact are still written, for the readers that take them.
        assert len(_runs(repo, "test-run")) == 1

    def test_reports_that_do_not_pair_with_the_commands_record_no_command_run(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(repo, "test-evidence", "record", "--from-junit", str(_report(repo, "all", UNIT_CASES)))
        assert _runs(repo, suite_ledger.KIND) == [] and len(_runs(repo, "test-run")) == 1

    def test_command_records_one_alone_and_leaves_the_suite_record_and_readers_alone(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))),
            "--from-junit", str(_report(repo, "web", WEB_CASES)),
        )
        record_path = repo / ".prawduct" / ".test-evidence.json"
        saved = record_path.read_bytes()

        res = _run_in(
            repo, "test-evidence", "record", "--command", "2",
            "--from-junit", str(_report(repo, "web2", WEB_CASES.replace("/>", "><failure/></testcase>"))),
        )

        assert res.returncode == 1 and "One command's run is not the suite" in res.stdout
        runs = [f["body"] for f in _runs(repo, suite_ledger.KIND)]
        assert [r["command_id"] for r in runs] == [
            suite_ledger.command_id(UNIT), suite_ledger.command_id(WEB), suite_ledger.command_id(WEB)
        ]
        assert runs[-1]["failed"] == 1
        assert record_path.read_bytes() == saved  # neither voided nor rewritten
        assert len(_runs(repo, "test-run")) == 1
        # Today's suite reader finds no suite run on the tree the single command met: the
        # command's red run there neither vouches nor denies for the suite.
        newest, why = evidence.newest_suite_run(evidence.read_facts(repo), runs[-1]["tree"])
        assert newest is None and "no whole-suite test run" in why

    @pytest.mark.parametrize("args, says", [
        (["--command", "1", "--no-rerun"], "carry no results"),
        (["--narrow", "--from-junit", "a.xml", "--from-junit", "b.xml"], "once, one command's report"),
        (["--command", "1", "--from-junit", "a.xml", "--from-junit", "b.xml"], "pass --from-junit once"),
        (["--command"], "needs a declared command's position or id"),
        (["--parallel", "--from-junit", "r.xml"], "nothing to run"),
        (["--parallel", "--command", "1"], "nothing to run"),
    ])
    def test_each_combination_with_nothing_to_record_is_refused(self, tmp_path, args, says):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        res = _run_in(repo, "test-evidence", "record", *args)
        assert res.returncode == 2 and says in res.stderr, res.stderr
        assert not (repo / ".prawduct" / ".test-evidence.json").exists()

    def test_command_refuses_a_source_without_results_and_an_unknown_command(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        counts = _run_in(repo, "test-evidence", "record", "--command", "1", "--from-counts", "passed=1", "failed=0")
        unknown = _run_in(repo, "test-evidence", "record", "--command", "9", "--from-junit", "x.xml")
        assert counts.returncode == 2 and "carry no results" in counts.stderr
        assert unknown.returncode == 2 and suite_ledger.command_id(WEB) in unknown.stderr
        assert _runs(repo, suite_ledger.KIND) == []


WRITER = """import sys
name, count, path = sys.argv[1], int(sys.argv[2]), sys.argv[3]
cases = "".join(f'<testcase classname="{name}" name="t{i}"/>' for i in range(count))
open(path, "w").write(f'<testsuite name="{name}">{cases}</testsuite>')
"""


class TestParallel:
    @pytest.mark.uncacheable(
        "its subject is the commands running side by side in worker threads, each a real child"
    )
    def test_parallel_runs_every_command_and_records_each_with_its_wall_time(self, tmp_path):
        script = tmp_path / "writer.py"
        script.write_text(WRITER)
        a = f"{sys.executable} {script} a 1 {{junit_xml}}"
        b = f"{sys.executable} {script} b 2 {{junit_xml}}"
        repo = _declared_repo(tmp_path, a, b)

        res = _run_in(repo, "test-evidence", "record", "--parallel")

        assert res.returncode == 0, res.stderr
        runs = [f["body"] for f in _runs(repo, suite_ledger.KIND)]
        assert [(r["command"], r["passed"], r["source"]) for r in runs] == [(a, 1, "run"), (b, 2, "run")]
        assert all(isinstance(r["wall_seconds"], float) for r in runs)


# --- composition ----------------------------------------------------------------------------


def _candidate(order, command=None, tree="T", red=False):
    return {"order": (order, 0), "tree": tree, "run": {"red": red}, "where": f"run{order}", "command": command}


def _compose(commands, candidates, met=lambda tree: (tree == "T", f"met {tree}")):
    return suite_ledger.compose(commands, candidates, met, lambda run: "red" if run["red"] else "")


class TestComposition:
    def test_a_newer_green_run_of_one_command_supersedes_an_older_red_suite_run_for_it_alone(self):
        verdicts = _compose(["unit", "web"], [_candidate("1", red=True), _candidate("2", "web")])
        assert [(v["command"], v["vouches"], v["where"]) for v in verdicts] == [
            ("unit", False, "run1"), ("web", True, "run2"),
        ]

    def test_a_green_suite_run_answers_for_every_command_and_a_newer_red_command_run_denies_its_own(self):
        verdicts = _compose(["unit", "web"], [_candidate("1"), _candidate("2", "unit", red=True)])
        assert [(v["vouches"], v["why"]) for v in verdicts] == [(False, "red"), (True, "met T")]

    def test_a_run_that_did_not_meet_the_tree_is_passed_over(self):
        verdicts = _compose(["unit"], [_candidate("1"), _candidate("2", tree="OTHER", red=True)])
        assert verdicts[0]["vouches"] is True and verdicts[0]["where"] == "run1"

    def test_cannot_tell_denies_for_a_red_run_and_proves_nothing_for_a_green_one(self):
        unknown = lambda tree: (None, "no diff")  # noqa: E731
        assert _compose(["unit"], [_candidate("1", tree=None)], unknown)[0]["where"] is None
        red = _compose(["unit"], [_candidate("1"), _candidate("2", red=True)], unknown)[0]
        assert (red["vouches"], red["where"]) == (False, "run2")

    def test_a_suite_run_steps_aside_for_a_command_its_own_attempt_recorded_on_its_own(self):
        record = {**_candidate("1", red=True), "excludes": frozenset({"web"})}
        verdicts = _compose(["unit", "web"], [_candidate("0", "web"), record])
        assert [(v["vouches"], v["where"]) for v in verdicts] == [(False, "run1"), (True, "run0")]

    def test_a_command_no_run_answers_for_is_unvouched_with_no_reason(self):
        assert _compose(["unit"], [_candidate("1", "web")]) == [
            {"command": "unit", "vouches": False, "why": "", "where": None, "order": None,
             "run": None, "flaky": [], "outside": []}
        ]


BASE_AT, BEFORE, AFTER, LATER = (
    "2026-12-02T10:00:00Z", "2026-12-02T09:00:00Z", "2026-12-02T11:00:00Z", "2026-12-02T12:00:00Z",
)


def _rows(**outcomes):
    return {test_id: (outcome, 0.1, None) for test_id, outcome in outcomes.items()}


def _with_rows(rows):
    """A run as a fact body: its counts from its rows, and the rows a reader returns."""
    failed = [i for i, row in rows.items() if row[0] in ("f", "e")]
    return {"failed": len(failed), "failed_tests": failed, "rows": rows}


def _overlay(ran_at, rows, command="unit", tree="T"):
    return {"command": command, "tree": tree, "ran_at": ran_at, "run": _with_rows(rows)}


def _overlaid(base_rows, *overlays, policy="warn", reads=None):
    """One command composed from a base on tree T, recorded at ``BASE_AT``, and ``overlays``."""
    base = {
        "order": (BASE_AT, 0), "tree": "T", "where": "base", "command": "unit",
        "run": _with_rows(base_rows) if base_rows is not None else {"failed": 0, "rows": None},
    }

    def results(run):
        if reads is not None:
            reads.append(run)
        return run["rows"]

    [verdict] = suite_ledger.compose(
        ["unit"], [base], lambda tree: (tree == "T", f"met {tree}"),
        lambda run: f"{run['failed']} failing" if run["failed"] else "",
        overlays=list(overlays), results=results, flaky_policy=policy,
    )
    return verdict


class TestNarrowRerunsOverlayTheirBase:
    """Design L4 rules 2-4 and 6: a command's narrow reruns on the base's tree compose per test."""

    def test_the_latest_result_wins_so_a_later_failure_turns_a_green_base_red(self):
        verdict = _overlaid(
            _rows(a="p", b="p"),
            _overlay(LATER, _rows(a="f")),  # given out of order: the composer sorts by start
            _overlay(AFTER, _rows(a="p")),
        )
        assert (verdict["vouches"], verdict["flaky"]) == (False, [])
        assert verdict["why"].startswith("1 test(s) failing once narrow reruns") and "a" in verdict["why"]

    @pytest.mark.parametrize("policy, vouches, named", [
        ("block", False, "BLOCKED by flaky_policy"),
        ("warn", True, "flaky_policy: warn: a"),
        ("accept", True, None),
    ])
    def test_a_pass_on_the_tree_a_test_failed_on_is_flaky_judged_by_policy(self, policy, vouches, named):
        verdict = _overlaid(_rows(a="f", b="p"), _overlay(AFTER, _rows(a="p")), policy=policy)
        assert (verdict["vouches"], verdict["flaky"]) == (vouches, ["a"])
        if named:
            assert named in verdict["why"]
        else:
            assert "flaky" not in verdict["why"] and verdict["why"] == "met T"

    def test_an_id_outside_the_base_is_reported_and_its_pass_not_composed_but_its_failure_denies(self):
        """A rerun cannot add a test to what the base vouches for, so an outside pass is only
        reported; an outside failure is still a failure on this tree, and authority fails
        closed: it denies, named."""
        passed = _overlaid(_rows(a="p"), _overlay(AFTER, _rows(a="p", z="p")))
        assert (passed["vouches"], passed["outside"]) == (True, ["z"])
        assert "1 test(s) outside the base run, not composed: z" in passed["why"]

        failed = _overlaid(_rows(a="p"), _overlay(AFTER, _rows(a="p", z="f")))
        assert (failed["vouches"], failed["outside"]) == (False, ["z"])
        assert failed["why"].startswith("1 test(s) failing once narrow reruns on this tree are composed: z")
        assert "not composed" not in failed["why"]

        # The latest result wins outside the base too: a later pass of it is a flake, not a fix.
        flaky = _overlaid(
            _rows(a="p"), _overlay(AFTER, _rows(z="f")), _overlay(LATER, _rows(z="p")), policy="block",
        )
        assert (flaky["vouches"], flaky["flaky"]) == (False, ["z"])

    def test_a_base_with_no_results_takes_no_passing_overlay_but_a_later_failure_denies_it(self):
        """A later failure always beats an earlier pass, and denying needs no rows; only a
        rerun's PASS, which would answer for failures the base cannot place, is kept out."""
        green = _overlaid(None, _overlay(AFTER, _rows(a="p")))
        red = _overlaid(None, _overlay(AFTER, _rows(a="f")))
        assert (green["vouches"], green["why"], green["outside"]) == (True, "met T", [])
        assert red["vouches"] is False and "refused" in red["why"]

    def test_a_rerun_begun_before_the_base_or_naming_no_start_is_ignored_and_opens_no_file(self):
        reads: list = []
        stale = _overlaid(
            _rows(a="p"), _overlay(BEFORE, _rows(a="f")), _overlay(None, _rows(a="f")), reads=reads,
        )
        assert stale["vouches"] is True and reads == []
        # Control: the same failure begun after the base is composed.
        assert _overlaid(_rows(a="p"), _overlay(AFTER, _rows(a="f")))["vouches"] is False

    @pytest.mark.parametrize("base_run", [
        {"failed": 1, "failed_tests": ["a"], "degraded": "workers died"},
        {"failed": 2, "failed_tests": ["a"]},  # a failure its rows cannot place
    ], ids=["degraded", "unplaced-failure"])
    def test_a_rerun_answers_only_for_failures_the_base_rows_place(self, base_run):
        base = {
            "order": (BASE_AT, 0), "tree": "T", "where": "base", "command": "unit",
            "run": {**base_run, "rows": _rows(a="f", b="p")},
        }
        [verdict] = suite_ledger.compose(
            ["unit"], [base], lambda tree: (True, "met"),
            lambda run: "degraded" if run.get("degraded") else ("red" if run["failed"] else ""),
            overlays=[_overlay(AFTER, _rows(a="p"))], results=lambda run: run["rows"],
        )
        assert verdict["vouches"] is False

    def test_a_rerun_on_another_tree_or_of_another_command_is_ignored(self):
        verdict = _overlaid(
            _rows(a="p"),
            _overlay(AFTER, _rows(a="f"), tree="OTHER"),
            _overlay(AFTER, _rows(a="f"), command="web"),
        )
        assert verdict["vouches"] is True

    @pytest.mark.parametrize("degraded", [True, False], ids=["degraded", "control"])
    def test_a_rerun_refused_for_more_than_its_failures_passes_nothing_and_its_failures_deny(self, degraded):
        """A rerun that reports itself degraded is not trusted to have run what it passed."""
        from lib import gates

        def composed(base_rows, rerun_rows):
            base = {"order": (BASE_AT, 0), "tree": "T", "where": "base", "command": "unit",
                    "run": _with_rows(base_rows)}
            rerun = _overlay(AFTER, rerun_rows)
            if degraded:
                rerun["run"]["degraded"] = "workers died"
            [verdict] = suite_ledger.compose(
                ["unit"], [base], lambda tree: (True, "met"), gates.run_refusal,
                overlays=[rerun], results=lambda run: run["rows"],
            )
            return verdict

        cleared = composed(_rows(a="f"), _rows(a="p"))
        # Not degraded, the pass makes `a` a flake `warn` accepts; degraded, it clears nothing.
        assert (cleared["vouches"], cleared["flaky"]) == ((False, []) if degraded else (True, ["a"]))
        assert composed(_rows(a="p"), _rows(a="f"))["vouches"] is False  # its failure denies

    def test_with_no_base_a_rerun_that_failed_on_the_tree_decides_its_command(self):
        """No run met the tree, so the command is not vouched for either way; but a failure on
        this tree is the newest word on it, and a reader must be able to tell that apart."""
        def composed(*overlays):
            [verdict] = suite_ledger.compose(
                ["unit"], [{**_candidate("1", "unit", tree="OLD"), "run": _with_rows(_rows(a="p"))}],
                lambda tree: (tree == "T", f"met {tree}"),
                lambda run: f"{run['failed']} failing" if run["failed"] else "",
                overlays=list(overlays), results=lambda run: run["rows"],
            )
            return verdict

        red = composed(_overlay(AFTER, _rows(a="f")))
        assert (red["vouches"], red["where"]) == (False, "by a narrow rerun")
        assert red["why"] == "a narrow rerun on this tree is refused: 1 failing"
        # Controls: a green rerun, and a red one on another tree, decide nothing.
        assert composed(_overlay(AFTER, _rows(a="p")))["where"] is None
        assert composed(_overlay(AFTER, _rows(a="f"), tree="OTHER"))["where"] is None


def _narrow_command_runs(repo: Path) -> list[dict]:
    return [f["body"] for f in _runs(repo, suite_ledger.KIND) if f["body"].get("narrowed") is True]


class TestARecordedNarrowRunIsItsCommands:
    def test_narrow_command_records_a_narrowed_command_run_with_its_results(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)

        unnamed = _run_in(repo, "test-evidence", "record", "--narrow",
                          "--from-junit", str(_report(repo, "n1", WEB_CASES)))
        assert unnamed.returncode == 0, unnamed.stderr
        assert "--narrow --command <n|id>" in unnamed.stderr
        assert _narrow_command_runs(repo) == []

        named = _run_in(repo, "test-evidence", "record", "--narrow", "--command", "2",
                        "--from-junit", str(_report(repo, "n2", WEB_CASES)))

        assert named.returncode == 0, named.stderr
        [run] = _narrow_command_runs(repo)
        assert run["command"] == WEB and isinstance(run["ran_at"], str) and run["tree"]
        assert suite_ledger.read_results(repo, run) == {"web::renders": ("p", 0.1, None)}
        # Never a base, and the record and whole-run facts are untouched.
        assert suite_ledger.run_scope({"kind": suite_ledger.KIND, "body": run}) == (False, None)
        assert suite_ledger.open_attempts(repo) == []  # a narrow run voids no command
        assert not (repo / ".prawduct" / ".test-evidence.json").exists()
        assert [f["body"].get("narrowed") for f in _runs(repo, "test-run")] == [True, True]

    def test_with_one_declared_command_the_narrow_run_is_that_commands(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT)

        res = _run_in(repo, "test-evidence", "record", "--narrow",
                      "--from-junit", str(_report(repo, "n", UNIT_CASES.replace("<failure/>", ""))))

        assert res.returncode == 0, res.stderr
        [run] = _narrow_command_runs(repo)
        assert run["command"] == UNIT and run["tests"]["count"] == 2


class TestTheGatesComposePerCommand:
    def test_re_recording_the_one_red_command_on_the_same_tree_makes_the_suite_current(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        red_web = WEB_CASES.replace("/>", "><failure/></testcase>")
        _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))),
            "--from-junit", str(_report(repo, "web", red_web)),
        )
        assert _run_in(repo, "test-status").returncode == 1

        _run_in(repo, "test-evidence", "record", "--command", "2",
                "--from-junit", str(_report(repo, "web2", WEB_CASES)))

        status = _run_in(repo, "test-status")
        assert status.returncode == 0, status.stdout + status.stderr
        assert status.stdout.startswith("current (tree-valid)")

    def test_a_branch_is_vouched_for_only_when_every_command_has_a_green_run_on_its_tip(self, tmp_path):
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(repo, "test-evidence", "record", "--command", "1",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        tip = evidence.capture_tree(repo)["tree"]
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()

        half = gates.branch_run_vouching(repo, tip, frozenset({head}))
        _run_in(repo, "test-evidence", "record", "--command", "2",
                "--from-junit", str(_report(repo, "web", WEB_CASES)))
        whole = gates.branch_run_vouching(repo, tip, frozenset({head}))

        assert half[0] is False and "1 of 2 declared commands" in half[1], half
        assert whole[0] is True, whole

    @pytest.mark.parametrize("policy, current", [("warn", True), ("block", False)])
    def test_a_narrow_pass_on_the_tree_its_command_failed_on_is_composed_as_flaky(self, tmp_path, policy, current):
        """The gates hand the store's narrow reruns and the repo's policy to the composer."""
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        state = repo / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + f"flaky_policy: {policy}\n")
        _git(repo, "commit", "-qam", "policy")
        _run_in(repo, "test-evidence", "record", "--from-junit", str(_report(repo, "unit", UNIT_CASES)))
        assert gates.tests_are_current(repo)[0] is False  # control: red on test_b

        _run_in(repo, "test-evidence", "record", "--narrow", "--from-junit", str(_report(
            repo, "rerun", '<testcase classname="tests.test_x" name="test_b" time="0.1"/>'
        )))

        # Under `block` the read policy keeps it red; were it not read, the default (`warn`)
        # would make it current, so each case pins one half of the wiring.
        is_current, reason, _clause = gates.tests_are_current(repo)
        assert is_current is current, reason
        if current:
            assert "flaky_policy: warn: tests.test_x::test_b" in reason

    def test_a_flake_the_policy_blocks_is_a_failure_in_its_commands_record(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        state = repo / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + "flaky_policy: block\n")
        _git(repo, "commit", "-qam", "block flakes")
        # A flake in a file this repo lacks is unknown to the branch judgment, which blocks it.
        flake = '<testcase classname="tests.test_x" name="test_a" file="gone/test_x.py"><flakyFailure/></testcase>'
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", flake)),
                "--from-junit", str(_report(repo, "web", WEB_CASES)))
        unit = _runs(repo, suite_ledger.KIND)[0]["body"]
        assert (unit["passed"], unit["failed"], unit["failed_tests"]) == (0, 1, ["tests.test_x::test_a"])
        assert suite_ledger.read_results(repo, unit)["tests.test_x::test_a"][0] == "r"

    def test_a_repo_recorded_only_command_by_command_has_evidence_a_fix_round_must_answer_to(self, tmp_path):
        from lib import critic_consolidate

        repo = _declared_repo(tmp_path, UNIT, WEB)
        assert critic_consolidate._stale_test_evidence(repo) is None  # no suite recorded at all
        _run_in(repo, "test-evidence", "record", "--command", "1",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        stale = critic_consolidate._stale_test_evidence(repo)
        assert stale is not None and "1 of 2 declared commands" in stale, stale


class TestTheRecordIsOneCandidateAmongTheRuns:
    """Every suite verdict comes from the composer, with this worktree's record weighed among the
    store's runs rather than answering ahead of them (review rev-20261203T070937Z-97a6935d R-1,
    R-4)."""

    def _green(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))),
            "--from-junit", str(_report(repo, "web", WEB_CASES)),
        )
        return repo

    def test_a_red_command_run_after_a_green_record_denies_at_both_readers(self, tmp_path):
        from lib import gates

        repo = self._green(tmp_path)
        tree = evidence.capture_tree(repo)["tree"]
        assert gates.tests_are_current(repo)[0] is True  # control
        assert gates.suite_vouches_for_tree(repo, tree)[0] is True  # control

        _run_in(repo, "test-evidence", "record", "--command", "2", "--from-junit",
                str(_report(repo, "web2", WEB_CASES.replace("/>", "><failure/></testcase>"))))

        assert evidence.capture_tree(repo)["tree"] == tree  # the same tree, so the run met it
        current, reason, clause = gates.tests_are_current(repo)
        assert (current, clause) == (False, "none"), reason
        assert "web::renders" in reason
        vouches, why = gates.suite_vouches_for_tree(repo, tree)
        assert vouches is False and "web::renders" in why, why

    def test_a_red_command_run_that_met_no_tree_still_denies_its_command(self, tmp_path):
        """A run whose report predates the tree lands with no tree: it may be this tree's newest
        word, so a red one denies ("cannot tell" is never a waiver)."""
        import os

        from conftest import TEST_NOW_EPOCH
        from lib import gates

        repo = self._green(tmp_path)
        assert gates.tests_are_current(repo)[0] is True  # control
        report = repo.parent / "web2.xml"
        report.write_text(
            '<?xml version="1.0"?><testsuite name="web2" time="1">'
            + WEB_CASES.replace("/>", "><failure/></testcase>") + "</testsuite>"
        )
        old = TEST_NOW_EPOCH - 3600  # begun before the files the suite reads were written
        os.utime(report, (old, old))

        res = _run_in(repo, "test-evidence", "record", "--command", "2", "--from-junit", str(report))

        assert "on no tree" in res.stdout, res.stdout + res.stderr
        assert "tree" not in _runs(repo, suite_ledger.KIND)[-1]["body"]
        assert suite_ledger.open_attempts(repo) == []  # it landed, so its marker is gone
        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False and "web::renders" in reason, reason

    def test_a_failing_rerun_on_this_tree_denies_the_session_answer(self, tmp_path):
        """No run met the edited tree, so the green record of this session was enough for the
        weaker answer; a narrow rerun that failed on that tree is the newest word on it."""
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        (repo / ".prawduct" / ".session-start").write_text("2000-01-01T00:00:00Z")
        (repo / "tests" / "test_x.py").write_text("def test_a():\n    assert 2\n")
        assert gates.tests_are_current(repo)[2] == "session"  # control

        _run_in(repo, "test-evidence", "record", "--narrow",
                "--from-junit", str(_report(repo, "rerun", UNIT_CASES)))

        current, reason, clause = gates.tests_are_current(repo)
        assert (current, clause) == (False, "none"), reason
        assert "tests.test_x::test_b" in reason

    @pytest.mark.parametrize("facts_kept", [True, False], ids=["with-its-facts", "its-facts-lost"])
    def test_a_restamp_after_a_failing_rerun_stays_not_current(self, tmp_path, monkeypatch, facts_kept):
        """A restamp measured nothing, so the record is ordered by the run whose counts it
        carries (`run_timestamp`), and a rerun that failed after that run still overlays it."""
        from conftest import set_suite_clock
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        store = evidence.store_path(repo)
        before = store.read_bytes() if store.exists() else b""
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        if not facts_kept:
            store.write_bytes(before)  # the record alone carries its run
        set_suite_clock(monkeypatch, 60)
        _run_in(repo, "test-evidence", "record", "--narrow",
                "--from-junit", str(_report(repo, "rerun", UNIT_CASES)))
        assert gates.tests_are_current(repo)[0] is False  # control

        set_suite_clock(monkeypatch, 120)
        restamp = _run_in(repo, "test-evidence", "record", "--restamp")

        assert restamp.returncode == 0, restamp.stderr
        record = json.loads((repo / ".prawduct" / ".test-evidence.json").read_text())
        assert record["run_timestamp"] < record["timestamp"]
        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False, reason


class TestAnUnfinishedAttemptDenies:
    """A record attempt that never landed is the checkout's newest word (#679): a whole attempt
    voids the suite record, a `--command` attempt its own command, and neither may let an older
    green run of the same commands vouch."""

    def _green(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(
            repo, "test-evidence", "record",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))),
            "--from-junit", str(_report(repo, "web", WEB_CASES)),
        )
        return repo

    def test_a_void_record_does_not_step_aside_for_its_old_attempts_command_runs(self, tmp_path):
        from lib import gates

        repo = self._green(tmp_path)
        assert gates.tests_are_current(repo)[0] is True  # control: the landed record
        refused = _run_in(repo, "test-evidence", "record",
                          "--from-junit", str(tmp_path / "gone.xml"), "--from-junit", str(tmp_path / "gone2.xml"))
        assert refused.returncode == 2

        assert gates.tests_are_current(repo)[0] is False

    def test_an_unfinished_command_attempt_denies_its_command_until_its_run_lands(self, tmp_path):
        from lib import gates

        repo = self._green(tmp_path)
        assert gates.tests_are_current(repo)[0] is True  # control
        refused = _run_in(repo, "test-evidence", "record", "--command", "2",
                          "--from-junit", str(tmp_path / "gone.xml"))
        assert refused.returncode == 2

        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False, reason

        _run_in(repo, "test-evidence", "record", "--command", "2",
                "--from-junit", str(_report(repo, "web2", WEB_CASES)))
        assert gates.tests_are_current(repo)[0] is True

    def test_a_void_an_older_plugin_wrote_still_denies_though_it_kept_the_attempt(self, tmp_path):
        """An older plugin's voider keeps every field but the tree, `attempt` included; the gate
        must still read the void as the checkout's newest word on every command."""
        from lib import gates

        repo = self._green(tmp_path)
        record_path = repo / ".prawduct" / ".test-evidence.json"
        record = json.loads(record_path.read_text())
        assert record.get("attempt"), "the landed record carries no attempt, so this proves nothing"
        record.pop("evidence_tree")
        record.update(void="record attempt did not complete", degraded="record attempt did not complete")
        record_path.write_text(json.dumps(record))

        assert gates.tests_are_current(repo)[0] is False

    def test_a_restamp_cannot_launder_an_unfinished_command_attempt(self, tmp_path):
        from lib import gates

        repo = self._green(tmp_path)
        _run_in(repo, "test-evidence", "record", "--command", "2", "--from-junit", str(tmp_path / "gone.xml"))

        restamp = _run_in(repo, "test-evidence", "record", "--restamp")

        assert restamp.returncode == 2 and "has not landed" in restamp.stderr, restamp.stderr
        assert gates.tests_are_current(repo)[0] is False

    def test_an_unreadable_marker_denies_though_a_green_run_met_the_tree(self, tmp_path):
        from lib import gates

        repo = self._green(tmp_path)
        assert gates.tests_are_current(repo)[0] is True  # control
        suite_ledger.mark_attempt(repo, WEB)
        marker = next(suite_ledger._attempts_dir(repo).glob("*.json"))
        marker.write_text("{not json")

        assert gates.tests_are_current(repo)[0] is False


class TestALaterFailureBeatsAGreenRecord:
    """The worktree's record holds no per-test rows, so a rerun's PASS cannot answer for it; a
    rerun's FAILURE still must, because a later failure always beats an earlier pass."""

    def test_a_red_narrow_rerun_on_the_tree_of_a_green_record_makes_it_not_current(self, tmp_path):
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        assert gates.tests_are_current(repo)[0] is True  # control: the green record

        _run_in(repo, "test-evidence", "record", "--narrow",
                "--from-junit", str(_report(repo, "rerun", UNIT_CASES)))  # test_b fails now

        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False, reason

    def test_a_red_narrow_rerun_from_another_worktree_on_the_same_tree_denies_too(self, tmp_path):
        """The newest run that met the tree decides wherever it was recorded: a rerun that
        failed on this tree in a sibling worktree is a failure on this tree."""
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        other = tmp_path / "sibling"
        _git(repo, "worktree", "add", "-q", "--detach", str(other))
        assert gates.tests_are_current(repo)[0] is True  # control: the green record
        res = _run_in(other, "test-evidence", "record", "--narrow",
                      "--from-junit", str(_report(other, "rerun", UNIT_CASES)))  # test_b fails there
        [fact] = [f for f in _runs(repo, suite_ledger.KIND) if f["body"].get("narrowed")]
        assert fact["actor"]["worktree"] == str(other), res.stderr  # it reached the shared store
        assert fact["body"].get("failed") == 1 and fact["body"].get("tree")

        current, reason, _clause = gates.tests_are_current(repo)
        assert current is False, reason
        assert "tests.test_x::test_b" in reason


# --- retention (design L8) --------------------------------------------------------------------

DAY = 86400


def _age(repo: Path, *names: str) -> None:
    """Date per-test files (every one when none is named) as written long ago, on the
    filesystem's clock, so only a fact can keep them."""
    import os

    old = TEST_NOW_EPOCH - 40 * DAY
    directory = suite_ledger.sidecar_dir(repo)
    for path in [directory / f"{n}.json.gz" for n in names] or list(directory.iterdir()):
        os.utime(path, (old, old))


class TestRetention:
    """A results file is kept while its fact is the newest of its (command, branch) or recorded
    within the window; a manifest while a kept results file names it. Facts are never touched,
    and nothing is deleted on a guess."""

    @staticmethod
    def _run(repo, monkeypatch, days_ago, rows, **body):
        from conftest import set_suite_clock

        set_suite_clock(monkeypatch, -days_ago * DAY)
        pointer = suite_ledger.write_sidecars(repo, rows, {})
        fact = {"command_id": "c1", "command": UNIT, "passed": 1, "failed": 0, "skipped": 0,
                "tests_seconds": 0.1, "source": "run", "tests": pointer, **body}
        assert suite_ledger.append_run(repo, fact)["status"] == "appended"
        set_suite_clock(monkeypatch, 0)
        return pointer

    def test_an_old_superseded_run_loses_its_files_and_the_newest_and_young_keep_theirs(self, tmp_path, monkeypatch):
        repo = _store_repo(tmp_path)
        gone = self._run(repo, monkeypatch, 40, {"t::a": ("p", 0.1, None)})
        shares = self._run(repo, monkeypatch, 39, {"t::a": ("f", 0.1, None), "t::b": ("p", 0.1, None)})
        young = self._run(repo, monkeypatch, 10, {"t::a": ("p", 0.2, None), "t::b": ("p", 0.1, None)})
        newest = self._run(repo, monkeypatch, 1, {"t::a": ("p", 0.3, None), "t::b": ("p", 0.1, None)})
        _git(repo, "switch", "-qc", "other")
        elsewhere = self._run(repo, monkeypatch, 50, {"t::z": ("p", 0.1, None)})  # newest on its branch
        _git(repo, "switch", "-q", "main")
        narrow = self._run(repo, monkeypatch, 45, {"t::q": ("p", 0.1, None)}, narrowed=True)
        _age(repo)
        facts_before = evidence.read_facts(repo)["facts"]

        result = suite_ledger.prune_sidecars(repo)

        left = {p.name.split(".")[0] for p in suite_ledger.sidecar_dir(repo).iterdir()}
        assert result == {"deleted": 3}, result
        assert gone["results"] not in left and gone["manifest"] not in left
        assert shares["results"] not in left
        assert shares["manifest"] in left  # named by the kept runs' results
        for kept in (young, newest, elsewhere, narrow):  # the newest narrow run of (c1, main) too
            assert {kept["results"], kept["manifest"]} <= left
        assert evidence.read_facts(repo)["facts"] == facts_before  # facts are never touched
        assert suite_ledger.read_results(repo, {"tests": gone}) is None  # pruned reads as no data

    def test_an_unknown_an_unreadable_and_a_recent_unnamed_file_are_left_alone(self, tmp_path, monkeypatch):
        repo = _store_repo(tmp_path)
        self._run(repo, monkeypatch, 1, {"t::a": ("p", 0.1, None)})
        directory = suite_ledger.sidecar_dir(repo)
        unknown, unreadable = "notes.txt", "0" * 64 + ".json.gz"
        (directory / unknown).write_text("mine")
        (directory / unreadable).write_bytes(b"not gzip")
        _age(repo)
        # Written just now and named by no fact yet: its run may still be landing.
        in_flight = suite_ledger.write_sidecars(repo, {"t::new": ("p", 0.1, None)}, {})
        # Named by no fact, and old: the one run here whose files may go.
        orphan = suite_ledger.write_sidecars(repo, {"t::old": ("f", 0.1, None)}, {})
        _age(repo, orphan["results"], orphan["manifest"])

        result = suite_ledger.prune_sidecars(repo)

        left = {p.name for p in directory.iterdir()}
        assert result == {"deleted": 2}, result
        assert {unknown, unreadable} <= left
        assert {f"{in_flight['results']}.json.gz", f"{in_flight['manifest']}.json.gz"} <= left
        assert f"{orphan['results']}.json.gz" not in left

    def test_a_file_is_aged_from_the_plugins_clock(self, tmp_path):
        """An unnamed file dated a day before the suite's instant is inside the window and kept
        (the wall clock would call it eleven months old); one dated past the window goes; one
        written during the run, dated after the pinned instant, is kept."""
        import os

        repo = _store_repo(tmp_path)
        day = suite_ledger.write_sidecars(repo, {"t::day": ("p", 0.1, None)}, {})
        month = suite_ledger.write_sidecars(repo, {"t::month": ("f", 0.1, None)}, {})
        written = suite_ledger.write_sidecars(repo, {"t::now": ("p", 0.2, None)}, {})
        directory = suite_ledger.sidecar_dir(repo)
        for pointer, age in ((day, DAY), (month, (suite_ledger.RETENTION_DAYS + 5) * DAY)):
            for name in (pointer["results"], pointer["manifest"]):
                os.utime(directory / f"{name}.json.gz", (TEST_NOW_EPOCH - age, TEST_NOW_EPOCH - age))
        assert (directory / f"{written['results']}.json.gz").stat().st_mtime > TEST_NOW_EPOCH

        suite_ledger.prune_sidecars(repo)

        left = {p.name for p in directory.iterdir()}
        assert f"{day['results']}.json.gz" in left
        assert f"{written['results']}.json.gz" in left
        assert f"{month['results']}.json.gz" not in left

    def test_a_landing_runs_results_keep_the_old_manifest_they_share(self, tmp_path):
        """A run writes its files before its fact, and a manifest it shares is not rewritten, so
        an old manifest named only by a results file still landing is kept."""
        repo = _store_repo(tmp_path)
        orphan = suite_ledger.write_sidecars(repo, {"t::s": ("f", 0.1, None)}, {})
        _age(repo)
        landing = suite_ledger.write_sidecars(repo, {"t::s": ("p", 0.1, None)}, {})
        assert landing["manifest"] == orphan["manifest"]  # the precondition: one shared manifest

        assert suite_ledger.prune_sidecars(repo) == {"deleted": 1}

        directory = suite_ledger.sidecar_dir(repo)
        assert not (directory / f"{orphan['results']}.json.gz").exists()
        assert suite_ledger.read_results(repo, {"tests": landing}) is not None

    def test_a_deleted_branchs_newest_run_loses_its_files_after_the_window(self, tmp_path, monkeypatch):
        """Newest per (command, branch) keeps a file only while that branch exists: no reader
        asks about a branch that is gone, so its files fall to the 30-day rule."""
        repo = _store_repo(tmp_path)
        _git(repo, "switch", "-qc", "gone")
        gone = self._run(repo, monkeypatch, 40, {"t::a": ("p", 0.1, None)})
        _git(repo, "switch", "-qc", "alive")
        alive = self._run(repo, monkeypatch, 40, {"t::b": ("p", 0.1, None)})
        _git(repo, "switch", "-q", "main")
        _git(repo, "branch", "-D", "gone")
        _age(repo)

        result = suite_ledger.prune_sidecars(repo)

        left = {p.name.split(".")[0] for p in suite_ledger.sidecar_dir(repo).iterdir()}
        assert result == {"deleted": 2}, result
        assert not {gone["results"], gone["manifest"]} & left
        assert {alive["results"], alive["manifest"]} <= left  # control: its branch exists

    def test_a_store_holding_a_newer_plugins_facts_prunes_nothing(self, tmp_path, monkeypatch):
        repo = _store_repo(tmp_path)
        self._run(repo, monkeypatch, 40, {"t::a": ("p", 0.1, None)})
        self._run(repo, monkeypatch, 1, {"t::a": ("f", 0.1, None)})
        _age(repo)
        before = sorted(p.name for p in suite_ledger.sidecar_dir(repo).iterdir())
        store = evidence.store_path(repo)
        store.write_text(store.read_text() + json.dumps(
            {"schema": 99, "kind": suite_ledger.KIND, "id": "future", "ts": "2026-01-01T00:00:00Z",
             "actor": {}, "body": {}}) + "\n")

        result = suite_ledger.prune_sidecars(repo)

        assert result["deleted"] == 0 and "newer plugin" in result["error"]
        assert sorted(p.name for p in suite_ledger.sidecar_dir(repo).iterdir()) == before

    def test_the_recorder_prunes_after_its_facts_land(self, tmp_path):
        """Wired, with nothing injected: an old file no fact names is gone after a record."""
        repo = _declared_repo(tmp_path, UNIT)
        orphan = suite_ledger.write_sidecars(repo, {"t::old": ("f", 0.1, None)}, {})
        _age(repo)

        res = _run_in(repo, "test-evidence", "record",
                      "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))

        assert res.returncode == 0, res.stderr
        [run] = _runs(repo, suite_ledger.KIND)
        assert suite_ledger.read_results(repo, run["body"]) is not None  # its own files stay
        assert not (suite_ledger.sidecar_dir(repo) / f"{orphan['results']}.json.gz").exists()
        assert "not pruned" not in res.stderr


# --- the Critic's slow-test line (design L9) ------------------------------------------------


def _timed_run(repo: Path, rows: dict, files: dict, **body) -> None:
    fact = {"command_id": suite_ledger.command_id(UNIT), "command": UNIT, "passed": len(rows),
            "failed": 0, "skipped": 0, "tests_seconds": 1, "source": "run",
            "tests": suite_ledger.write_sidecars(repo, rows, files), **body}
    assert suite_ledger.append_run(repo, fact)["status"] == "appended"


#: Twenty timed tests: three in a changed file, seventeen cheap ones elsewhere, and a skip.
SPREAD_ROWS = {
    "x::slow": ("p", 1.5, None), "x::mid": ("p", 0.5, None), "x::fast": ("p", 0.02, None),
    "x::skipped": ("s", 3.0, None),
    **{f"y::t{i}": ("p", 0.01 * i, None) for i in range(1, 18)},
}
SPREAD_FILES = {i: ("tests/test_x.py" if i.startswith("x::") else "tests/test_y.py") for i in SPREAD_ROWS}


class TestSlowChangedTests:
    def test_a_slow_or_slowest_decile_changed_test_is_named_and_a_fast_one_is_not(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT)
        _timed_run(repo, SPREAD_ROWS, SPREAD_FILES)
        facts = evidence.read_facts(repo)["facts"]

        slow = suite_ledger.slow_changed_tests(repo, facts, "main", ["tests/test_x.py"])

        # Over a second, and in the slowest decile (0.5 s is the run's second slowest timed test).
        assert [(t["id"], t["seconds"]) for t in slow] == [("x::slow", 1.5), ("x::mid", 0.5)]
        assert slow[0]["command"] == suite_ledger.command_id(UNIT)
        # Control: the same run names nothing in a file the diff did not change.
        assert suite_ledger.slow_changed_tests(repo, facts, "main", ["tests/test_y.py"]) == []

    def test_the_newest_whole_run_on_the_branch_decides(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT)
        _timed_run(repo, {"x::a": ("p", 2.0, None)}, {"x::a": "tests/test_x.py"})
        assert suite_ledger.slow_changed_tests(
            repo, evidence.read_facts(repo)["facts"], "main", ["tests/test_x.py"]
        ) != []  # control: slow in the only run
        _timed_run(repo, {"x::a": ("p", 0.1, None)}, {"x::a": "tests/test_x.py"})  # newer: fast now
        _timed_run(repo, {"x::a": ("p", 9.0, None)}, {"x::a": "tests/test_x.py"},
                   narrowed=True, ran_at="2026-01-01T12:00:00Z")  # a rerun sets no spread
        facts = evidence.read_facts(repo)["facts"]

        assert suite_ledger.slow_changed_tests(repo, facts, "main", ["tests/test_x.py"]) == []
        assert suite_ledger.slow_changed_tests(repo, facts[:1], "other", ["tests/test_x.py"]) == []

    def test_no_per_test_files_means_no_line(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT)
        _timed_run(repo, SPREAD_ROWS, SPREAD_FILES)
        for path in suite_ledger.sidecar_dir(repo).iterdir():
            path.unlink()

        facts = evidence.read_facts(repo)["facts"]
        assert suite_ledger.slow_changed_tests(repo, facts, "main", ["tests/test_x.py"]) == []
        assert suite_ledger.slow_tests_clause([]) == ""

    def test_the_line_reaches_the_signals_every_reviewer_is_handed(self, tmp_path):
        """`critic-begin` renders it into the manifest's `signals`, which the coordinator copies
        into every reviewer's prompt verbatim."""
        from test_critic_consolidate import PARTIALS_REL, _run_begin

        repo = _declared_repo(tmp_path, UNIT)
        _timed_run(repo, SPREAD_ROWS, SPREAD_FILES)
        (repo / "tests" / "test_x.py").write_text("def test_a():\n    assert 1\n")

        result = _run_begin(repo, "--mode", "chunk")

        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        manifest = json.loads((repo / PARTIALS_REL / "manifest.json").read_text())
        assert manifest["signals"].endswith(
            " · test-economy: slow tests in changed test files, newest recorded run: x::slow 1.5s, x::mid 0.5s"
        )
        assert f"PRAWDUCT: signals — {manifest['signals']}" in result.stdout
        assert "x::fast" not in manifest["signals"]


def test_a_red_run_that_met_no_tree_at_a_branch_commit_denies_the_branch(tmp_path):
    """The branch reader weighs a run that named no tree (its tree moved while it ran) by its
    commit, as the checkout reader does: red, it may be that commit's newest word."""
    from lib import gates

    repo = _declared_repo(tmp_path, UNIT)
    _run_in(repo, "test-evidence", "record", "--command", "1",
            "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
    tip = evidence.capture_tree(repo)["tree"]
    head = _git(repo, "rev-parse", "HEAD").stdout.strip()
    assert gates.branch_run_vouching(repo, tip, frozenset({head}))[0] is True  # control

    suite_ledger.append_run(repo, {
        "command_id": suite_ledger.command_id(UNIT), "command": UNIT, "head": head,
        "passed": 1, "failed": 1, "skipped": 0, "source": "run",
        "failed_tests": ["tests.test_x::test_b"],
    })

    vouches, reason = gates.branch_run_vouching(repo, tip, frozenset({head}))
    assert vouches is False, reason
