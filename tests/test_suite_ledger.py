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
             "flaky": [], "outside": []}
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

    def test_a_red_narrow_rerun_from_another_worktree_leaves_this_worktrees_green_record_current(self, tmp_path):
        """The store is clone-shared: another worktree's rerun is its own checkout's word, so
        it does not unseat the record here, though it ran the same tree."""
        from lib import gates

        repo = _declared_repo(tmp_path, UNIT)
        _run_in(repo, "test-evidence", "record",
                "--from-junit", str(_report(repo, "unit", UNIT_CASES.replace("<failure/>", ""))))
        other = tmp_path / "sibling"
        _git(repo, "worktree", "add", "-q", "--detach", str(other))
        res = _run_in(other, "test-evidence", "record", "--narrow",
                      "--from-junit", str(_report(other, "rerun", UNIT_CASES)))  # test_b fails there
        [fact] = [f for f in _runs(repo, suite_ledger.KIND) if f["body"].get("narrowed")]
        assert fact["actor"]["worktree"] == str(other), res.stderr  # it reached the shared store
        assert fact["body"].get("failed") == 1 and fact["body"].get("tree")

        current, reason, _clause = gates.tests_are_current(repo)
        assert current is True, reason
