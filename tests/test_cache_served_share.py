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
        for bad in ("-1", "1.5", "x", ""):
            assert _share(_report(_suite("a", cache_served=bad, cache_ran="1"))) is None, bad

    def test_a_report_of_no_tests_has_no_share(self):
        assert _share(_report(_suite("a", tests=0, cache_served="0", cache_ran="0"))) is None


class TestTheClause:
    def test_every_report_judged_reads_as_the_runs_share(self):
        shares = [{"cache_served": 83, "cache_ran": 17, "cache_time_served_seconds": 61.4}]
        assert caching_switch.share_clause(shares) == " (83% from cache, saved 61 s of test time)"

    def test_some_reports_unjudged_say_whose_share_it_is(self):
        shares = [{"cache_served": 3, "cache_ran": 1, "cache_time_served_seconds": 2.5}, None]
        assert caching_switch.share_clause(shares) == (
            " (75% of the 4 tests the runner judged came from cache, saved 2.5 s of test time)"
        )

    def test_no_report_judged_adds_nothing(self):
        assert caching_switch.share_clause([None, None]) == ""
        assert caching_switch.share_clause([]) == ""

    def test_time_is_said_only_when_every_judged_report_gives_it(self):
        shares = [{"cache_served": 1, "cache_ran": 1, "cache_time_served_seconds": 9.0},
                  {"cache_served": 1, "cache_ran": 1}]
        assert caching_switch.share_clause(shares) == " (50% from cache)"

    def test_a_sliver_served_is_not_rounded_to_none(self):
        assert caching_switch.share_clause([{"cache_served": 1, "cache_ran": 999}]) == (
            " (<1% from cache)"
        )
        assert caching_switch.share_clause([{"cache_served": 0, "cache_ran": 9}]) == (
            " (0% from cache)"
        )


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
        "facts": 2, "served": 100, "ran": 100, "served_share": 0.5, "time_served_h": 1.0,
    }
    assert tool.summarize([run("t3")])["cache"]["served_share"] is None
