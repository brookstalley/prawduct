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

from lib import evidence, test_ledger  # noqa: E402

UNIT = "uv run pytest tests/unit --junit-xml={junit_xml}"
WEB = "npm test -- --reporter=junit --output={junit_xml}"


def _root(cases: str):
    return ET.fromstring(f'<testsuites><testsuite name="s">{cases}</testsuite></testsuites>')


class TestCommandIdentity:
    def test_a_command_is_named_by_its_text_and_the_fallback_by_a_fixed_id(self):
        assert test_ledger.command_id(UNIT) == test_ledger.command_id(UNIT)
        assert test_ledger.command_id(UNIT) != test_ledger.command_id(UNIT + " -x")
        assert len(test_ledger.command_id(UNIT)) == 12
        assert test_ledger.command_id(None) == "default"

    def test_a_command_is_selected_by_position_or_id_and_an_unknown_one_lists_them(self):
        declared = [UNIT, WEB]
        assert test_ledger.select_command(declared, "2") == (1, "")
        assert test_ledger.select_command(declared, test_ledger.command_id(UNIT)) == (0, "")
        index, why = test_ledger.select_command(declared, "3")
        assert index is None and test_ledger.command_id(WEB) in why and WEB in why


class TestRowsFromAReport:
    def test_each_outcome_is_read_from_the_case_and_a_retry_marked_by_the_recorder_too(self):
        rows = test_ledger.rows_from_root(_root(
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
        rows = test_ledger.rows_from_root(_root(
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
        return test_ledger.resolve_files(rows, self.TRACKED)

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
        first = test_ledger.write_sidecars(repo, self.ROWS, files)
        second = test_ledger.write_sidecars(
            repo, {**self.ROWS, "tests.test_x::test_b": ("p", 1.0, None)}, files
        )
        assert first["manifest"] == second["manifest"] and first["results"] != second["results"]
        assert len(list(test_ledger.sidecar_dir(repo).iterdir())) == 3
        assert test_ledger.read_results(repo, {"tests": first}) == {
            "tests.test_x::test_a": ("p", 0.25, "tests/test_x.py"),
            "tests.test_x::test_b": ("f", 1.5, "tests/test_x.py"),
        }

    def test_an_altered_or_missing_file_is_no_data(self, tmp_path):
        repo = _store_repo(tmp_path)
        pointer = test_ledger.write_sidecars(repo, self.ROWS, {})
        assert test_ledger.read_results(repo, {"tests": pointer}) is not None
        path = test_ledger.sidecar_dir(repo) / f"{pointer['results']}.json.gz"
        document = json.loads(gzip.decompress(path.read_bytes()))
        document["outcome"] = "pp"  # the failure, laundered green
        path.write_bytes(gzip.compress(json.dumps(document).encode()))
        assert test_ledger.read_results(repo, {"tests": pointer}) is None
        path.unlink()
        assert test_ledger.read_results(repo, {"tests": pointer}) is None

    def test_a_report_whose_cases_do_not_account_for_its_counts_keeps_no_results(self, tmp_path):
        repo = _store_repo(tmp_path)
        body, note = test_ledger.run_body(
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
        unit, web = (f["body"] for f in _runs(repo, test_ledger.KIND))
        assert (unit["command_id"], unit["command"]) == (test_ledger.command_id(UNIT), UNIT)
        assert (unit["passed"], unit["failed"], unit["skipped"]) == (1, 1, 0)
        assert unit["failed_tests"] == ["tests.test_x::test_b"]
        assert (web["command_id"], web["passed"], web["failed"]) == (test_ledger.command_id(WEB), 1, 0)
        assert unit["tree"] == web["tree"] and unit["source"] == "from-junit"
        # The pairing is by position, so it is printed where the operator can see a wrong one.
        assert f"unit.xml recorded as command 1 ({test_ledger.command_id(UNIT)}): {UNIT}" in res.stderr
        assert f"web.xml recorded as command 2 ({test_ledger.command_id(WEB)}): {WEB}" in res.stderr
        assert test_ledger.read_results(repo, unit) == {
            "tests.test_x::test_a": ("p", 0.2, "tests/test_x.py"),
            "tests.test_x::test_b": ("f", 0.3, "tests/test_x.py"),
        }
        # The suite's own record and fact are still written, for the readers that take them.
        assert len(_runs(repo, "test-run")) == 1

    def test_reports_that_do_not_pair_with_the_commands_record_no_command_run(self, tmp_path):
        repo = _declared_repo(tmp_path, UNIT, WEB)
        _run_in(repo, "test-evidence", "record", "--from-junit", str(_report(repo, "all", UNIT_CASES)))
        assert _runs(repo, test_ledger.KIND) == [] and len(_runs(repo, "test-run")) == 1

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
        runs = [f["body"] for f in _runs(repo, test_ledger.KIND)]
        assert [r["command_id"] for r in runs] == [
            test_ledger.command_id(UNIT), test_ledger.command_id(WEB), test_ledger.command_id(WEB)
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
        (["--command", "1", "--narrow", "--from-junit", "r.xml"], "--narrow records a selection"),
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
        assert unknown.returncode == 2 and test_ledger.command_id(WEB) in unknown.stderr
        assert _runs(repo, test_ledger.KIND) == []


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
        runs = [f["body"] for f in _runs(repo, test_ledger.KIND)]
        assert [(r["command"], r["passed"], r["source"]) for r in runs] == [(a, 1, "run"), (b, 2, "run")]
        assert all(isinstance(r["wall_seconds"], float) for r in runs)
