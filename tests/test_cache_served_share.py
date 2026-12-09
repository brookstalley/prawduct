"""The share of a run the runner's cache served, read from its JUnit report and shown beside the
counts (#1341; `docs/test-report-contract.md` § Cache verdict, "What the cache served").

testament (from v0.103.0) writes `cache.served`, `cache.ran` and `time.served` on each judged leaf
suite. A share exists for one report only when every suite holding tests is judged and carries both
counts; absent means no data, never 0%. The recorder prints it on the `recorded:` line and keeps the
counts on that command's `test-command-run` fact, which `tools/measure-test-runs.py` sums.
"""

from __future__ import annotations

import importlib.util
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from test_cache_verdict_record import _ingest
from test_testament_cache_probes import repo  # noqa: F401 — `repo` is a fixture

from lib import caching_switch, evidence, suite_ledger

REPO_ROOT = Path(__file__).resolve().parent.parent


def _suite(name: str, tests: int = 2, *, judged: bool = True, **props: str) -> str:
    """A leaf suite of `tests` passing cases; `props` maps a property name, dots written as
    underscores (`cache_served`), to its value."""
    lines = ['<property name="cache.judged" value="true"/>'] if judged else []
    lines += [f'<property name="{k.replace("_", ".")}" value="{v}"/>' for k, v in props.items()]
    block = f"<properties>{''.join(lines)}</properties>" if lines else ""
    cases = "".join(
        f'<testcase classname="tests.test_{name}" name="test_{i}" time="0.1"/>'
        for i in range(tests)
    )
    return (f'<testsuite name="{name}" tests="{tests}" failures="0" errors="0" skipped="0" '
            f'time="0.5">{block}{cases}</testsuite>')


def _report(*suites: str) -> str:
    return f'<?xml version="1.0"?><testsuites>{"".join(suites)}</testsuites>'


def _share(xml: str):
    return caching_switch.cache_share(ET.fromstring(xml))


class TestOneReportsShare:
    def test_every_judged_suite_sums(self):
        xml = _report(
            _suite("a", cache_served="3", cache_ran="1", time_served="2.500"),
            _suite("b", cache_served="5", cache_ran="1", time_served="1.250"),
        )
        assert _share(xml) == {
            "cache_served": 8, "cache_ran": 2, "cache_time_served_seconds": 3.75,
        }

    def test_one_unjudged_suite_means_no_share(self):
        """A suite that fell back to the local machine carries none of the properties; summing
        the judged ones would pass a part off as the run."""
        judged = _suite("a", cache_served="3", cache_ran="1", time_served="2.5")
        assert _share(_report(judged)) is not None, "control: the judged suite alone has one"
        assert _share(_report(judged, _suite("b", judged=False))) is None

    def test_a_runner_older_than_the_counts_has_no_share(self):
        """testament before v0.103.0 writes `cache.judged` and no counts: no data, never 0%."""
        assert _share(_report(_suite("a"))) is None

    def test_without_time_served_the_counts_stand_alone(self):
        assert _share(_report(_suite("a", cache_served="1", cache_ran="1"))) == {
            "cache_served": 1, "cache_ran": 1,
        }

    def test_a_count_that_is_not_one_non_negative_integer_is_no_data(self):
        for bad in ("-1", "+3", "1.5", "1_000", "\uff13", "1e3", "x", ""):
            assert _share(_report(_suite("a", cache_served=bad, cache_ran="1"))) is None, bad

    def test_a_time_spelled_any_other_way_is_left_out(self):
        for bad in ("-1.0", "1e3", "nan", "inf"):
            xml = _report(_suite("a", cache_served="1", cache_ran="1", time_served=bad))
            assert _share(xml) == {"cache_served": 1, "cache_ran": 1}, bad

    def test_a_report_of_no_tests_has_no_share(self):
        assert _share(_report(_suite("a", tests=0, cache_served="0", cache_ran="0"))) is None


def _roots(*reports: str) -> list:
    return [ET.fromstring(xml) for xml in reports]


JUDGED = _report(_suite("a", cache_served="3", cache_ran="1", time_served="2.500"))
UNJUDGED = _report(_suite("b", judged=False))


class TestTheClause:
    def test_every_report_judged_reads_as_the_runs_share(self):
        xml = _report(_suite("a", cache_served="83", cache_ran="17", time_served="61.400"))
        assert caching_switch.share_clause(_roots(xml)) == (
            " (83% from cache, saved 61 s of test time)"
        )

    def test_some_reports_unjudged_say_whose_share_it_is(self):
        assert caching_switch.share_clause(_roots(JUDGED, UNJUDGED)) == (
            " (75% of the 4 tests the runner judged came from cache, saved 2.5 s of test time)"
        )

    def test_a_report_holding_no_tests_is_not_counted_as_unjudged(self):
        """An empty report says nothing about the cache, so it neither adds a share nor turns a
        fully judged run into a partial one."""
        assert caching_switch.share_clause(_roots(JUDGED, _report())) == (
            " (75% from cache, saved 2.5 s of test time)"
        )

    def test_no_report_judged_adds_nothing(self):
        assert caching_switch.share_clause(_roots(UNJUDGED)) == ""
        assert caching_switch.share_clause([]) == ""

    def test_a_degraded_run_carries_no_share(self):
        assert caching_switch.share_clause(_roots(JUDGED)) != "", "control"
        assert caching_switch.share_clause(_roots(JUDGED), degraded=True) == ""

    def test_time_is_said_only_when_every_judged_report_gives_it(self):
        untimed = _report(_suite("c", cache_served="1", cache_ran="1"))
        timed = _report(_suite("d", cache_served="1", cache_ran="1", time_served="9.000"))
        assert caching_switch.share_clause(_roots(timed, untimed)) == " (50% from cache)"

    def test_a_sliver_served_is_not_rounded_to_none(self):
        sliver = _report(_suite("a", tests=1, cache_served="1", cache_ran="999"))
        none = _report(_suite("a", tests=1, cache_served="0", cache_ran="9"))
        assert caching_switch.share_clause(_roots(sliver)) == " (<1% from cache)"
        assert caching_switch.share_clause(_roots(none)) == " (0% from cache)"

    def test_the_time_rounds_once_at_the_ten_second_boundary(self):
        def clause(seconds: str) -> str:
            xml = _report(_suite("a", cache_served="1", cache_ran="1", time_served=seconds))
            return caching_switch.share_clause(_roots(xml))

        assert clause("9.940").endswith("saved 9.9 s of test time)")
        assert clause("9.960").endswith("saved 10 s of test time)")
        assert clause("60.500").endswith("saved 61 s of test time)")


def _recorded_line(stdout: str) -> str:
    [line] = [ln for ln in stdout.splitlines() if ln.startswith("recorded: ")]
    return line


def _newest_command_run(repo: Path) -> dict:
    return evidence.facts_of_kind(evidence.read_facts(repo), suite_ledger.KIND)[-1]["body"]


class TestTheRecorder:
    """Through `test-evidence record --from-junit`, the recorder's own entry point."""

    def test_a_judged_report_prints_the_share_and_keeps_the_counts(self, repo, tmp_path):
        xml = _report(_suite("a", cache_served="1", cache_ran="1", time_served="61.400"))

        result = _ingest(repo, tmp_path, xml)

        assert result.returncode == 0, result.stderr
        line = _recorded_line(result.stdout)
        assert line.startswith(
            "recorded: 2 passed, 0 failed, 0 skipped (50% from cache, saved 61 s of test time) in "
        ), line
        body = _newest_command_run(repo)
        assert (body["cache_served"], body["cache_ran"], body["cache_time_served_seconds"]) == (
            1, 1, 61.4
        )

    def test_a_report_without_the_counts_prints_and_keeps_nothing(self, repo, tmp_path):
        result = _ingest(repo, tmp_path, _report(_suite("a")))

        assert result.returncode == 0, result.stderr
        assert _recorded_line(result.stdout).startswith("recorded: 2 passed, 0 failed, 0 skipped in ")
        body = _newest_command_run(repo)
        assert body["passed"] == 2, "control: the command's fact was written"
        assert not {"cache_served", "cache_ran", "cache_time_served_seconds"} & body.keys()


class TestEveryLineThatPrintsCounts:
    """Each recorded line beside a run's counts carries the clause from one helper: the whole
    record over several declared commands, one `--command`, and never a degraded run."""

    def _repo(self, tmp_path):
        from test_suite_ledger import UNIT, WEB, _declared_repo  # noqa: PLC0415

        return _declared_repo(tmp_path, UNIT, WEB)

    def _xml(self, repo: Path, name: str, xml: str) -> str:
        from test_plugin_runtime import as_just_run  # noqa: PLC0415

        path = repo.parent / f"{name}.xml"
        path.write_text(xml)
        return str(as_just_run(path, tree=repo))

    def _record(self, repo: Path, *args: str):
        from test_plugin_runtime import _run_in  # noqa: PLC0415

        return _run_in(repo, "test-evidence", "record", *args)

    def test_a_record_where_one_command_is_judged_labels_the_share(self, tmp_path):
        repo = self._repo(tmp_path)
        res = self._record(repo, "--from-junit", self._xml(repo, "unit", JUDGED),
                           "--from-junit", self._xml(repo, "web", UNJUDGED))

        assert _recorded_line(res.stdout).startswith(
            "recorded: 4 passed, 0 failed, 0 skipped (75% of the 4 tests the runner judged came "
            "from cache, saved 2.5 s of test time) in "
        ), res.stdout + res.stderr
        bodies = [f["body"] for f in evidence.facts_of_kind(evidence.read_facts(repo), suite_ledger.KIND)]
        assert [b.get("cache_served") for b in bodies] == [3, None], "the unjudged command keeps none"

    def test_every_command_judged_reads_as_the_runs_share(self, tmp_path):
        repo = self._repo(tmp_path)
        res = self._record(repo, "--from-junit", self._xml(repo, "unit", JUDGED),
                           "--from-junit", self._xml(repo, "web", JUDGED))

        assert " skipped (75% from cache, saved 5.0 s of test time) in " in _recorded_line(res.stdout)

    def test_one_commands_line_carries_its_share(self, tmp_path):
        repo = self._repo(tmp_path)
        res = self._record(repo, "--command", "1", "--from-junit", self._xml(repo, "unit", JUDGED))

        [line] = [ln for ln in res.stdout.splitlines() if ln.startswith("recorded command 1 ")]
        assert line.endswith(": 2 passed, 0 failed, 0 skipped (75% from cache, saved 2.5 s of test time)"), line

    def test_a_narrowed_runs_line_carries_its_share(self, tmp_path):
        repo = self._repo(tmp_path)
        res = self._record(repo, "--narrow", "--command", "1",
                           "--from-junit", self._xml(repo, "unit", JUDGED))

        [line] = [ln for ln in res.stdout.splitlines() if ln.startswith("recorded (narrowed")]
        assert ": 2 passed, 0 failed, 0 skipped (75% from cache, saved 2.5 s of test time) in " in line, (
            res.stdout + res.stderr
        )

    def test_a_degraded_record_prints_and_keeps_no_share(self, tmp_path):
        repo = self._repo(tmp_path)
        res = self._record(repo, "--degraded", "a worker died",
                           "--from-junit", self._xml(repo, "unit", JUDGED),
                           "--from-junit", self._xml(repo, "web", JUDGED))

        line = _recorded_line(res.stdout)
        assert line.startswith("recorded: 4 passed, 0 failed, 0 skipped in "), line
        bodies = [f["body"] for f in evidence.facts_of_kind(evidence.read_facts(repo), suite_ledger.KIND)]
        assert len(bodies) == 2, "control: both commands' facts were written"
        assert not any("cache_served" in b for b in bodies)


def test_every_key_a_command_run_fact_carries_is_in_the_data_model(tmp_path):
    """`data-model.md` describes each field of a `test-command-run` body; a field written but not
    described is one the next reader of the facts meets unexplained. Reads the keys the recorder
    actually writes, over the shapes that add optional ones: a failing judged whole record, a
    narrowed run and a degraded one."""
    from test_plugin_runtime import _run_in, as_just_run  # noqa: PLC0415
    from test_suite_ledger import UNIT, WEB, _declared_repo  # noqa: PLC0415

    repo = _declared_repo(tmp_path, UNIT, WEB)

    def xml(name: str, body: str) -> str:
        path = repo.parent / f"{name}.xml"
        path.write_text(body)
        return str(as_just_run(path, tree=repo))

    failing = JUDGED.replace(
        '<testcase classname="tests.test_a" name="test_0" time="0.1"/>',
        '<testcase classname="tests.test_a" name="test_0" time="0.1"><failure/></testcase>',
    )
    assert failing != JUDGED, "fixture: one case fails"
    _run_in(repo, "test-evidence", "record",
            "--from-junit", xml("unit", failing), "--from-junit", xml("web", UNJUDGED))
    _run_in(repo, "test-evidence", "record", "--narrow", "--command", "1",
            "--from-junit", xml("narrow", JUDGED))
    _run_in(repo, "test-evidence", "record", "--degraded", "a worker died",
            "--from-junit", xml("unit2", JUDGED), "--from-junit", xml("web2", JUDGED))
    keys = set().union(*(
        f["body"].keys() for f in evidence.facts_of_kind(evidence.read_facts(repo), suite_ledger.KIND)
    ))
    assert {"cache_served", "failed_tests", "narrowed", "degraded", "attempt"} <= keys, (
        f"fixture: the shapes reached the optional keys, got {sorted(keys)}"
    )

    model = (REPO_ROOT / ".prawduct" / "artifacts" / "data-model.md").read_text()
    start = model.index("- **Test-command-run fact `body`**")
    paragraph = model[start:model.index("\n- **", start + 1)]
    # A key is described when the paragraph names it in a code span, alone or with its value
    # (`narrowed: true`).
    assert sorted(k for k in keys if f"`{k}`" not in paragraph and f"`{k}:" not in paragraph) == []


def _tool():
    path = REPO_ROOT / "tools" / "measure-test-runs.py"
    spec = importlib.util.spec_from_file_location("measure_test_runs_cache", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["measure_test_runs_cache"] = module
    spec.loader.exec_module(module)
    return module


def test_the_measurement_tool_sums_the_command_facts_that_carry_counts():
    tool = _tool()

    def run(ts: str, **body) -> dict:
        return {"kind": tool.COMMAND_RUN, "id": ts, "ts": ts,
                "actor": {"branch": "a", "worktree": "/repo"},
                "body": {"command_id": "c", "command": "testament run", **body}}

    summary = tool.summarize([
        run("t1", cache_served=90, cache_ran=10, cache_time_served_seconds=3600.0),
        run("t2", cache_served=10, cache_ran=90, cache_time_served_seconds=0.0),
        run("t3"),  # another runner's command, or testament before the counts: no data
    ])

    assert summary["cache"] == {
        "facts": 2, "served": 100, "ran": 100, "served_share": 0.5, "time_facts": 2,
        "time_served_h": 1.0,
    }
    assert tool.summarize([run("t3")])["cache"]["served_share"] is None
