"""The recorder keeps the runner's cache verdict with the run (wave B Chunk 02, #1285).

A runner writes the verdict in each `<testsuite>`'s properties
(`docs/test-report-contract.md` § Cache verdict): `cache.judged` on a suite it
judged, one `uncacheable` per undeclared cause as `ID KIND SITE SCOPE`, and one
`cache.unjudged` per test it left unjudged, every token percent-encoded UTF-8.
With the `Test caching` switch on, `test-evidence record` keeps them on the
whole-suite `test-run` fact; with it off, or with no judged suite, it keeps
nothing. Absent means "no data", an empty list means zero causes.
"""

from __future__ import annotations

import json
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

from test_caching_switch import _prefs
from test_ephemeral_worktree import _hook_module
from test_testament_cache_probes import repo  # noqa: F401 — `repo` is a fixture

from lib import caching_switch, evidence

CLASS = "tests.test_x"


def _enc(token: str) -> str:
    """The contract's token encoding: percent-encoded UTF-8, `-` for empty."""
    return quote(token, safe="/:._[]-") if token else "-"


def _case(name: str, *causes: str) -> "tuple[str, list[str]]":
    """A test case and the suite properties naming its causes (`KIND SITE SCOPE` each)."""
    attr = name.replace("&", "&amp;").replace('"', "&quot;").replace("\n", "&#10;")
    xml = f'<testcase classname="{CLASS}" name="{attr}" time="0.1"/>'
    test_id = _enc(f"{CLASS}::{name}")
    return xml, [f"{test_id} {cause}" for cause in causes]


def _suite(*cases, judged: bool = True, unjudged: "tuple[str, ...]" = (), raw: "tuple[str, ...]" = ()) -> str:
    props = ['<property name="cache.judged" value="true"/>'] if judged else []
    for _xml, values in cases:
        props += [f'<property name="uncacheable" value="{v}"/>' for v in values]
    props += [f'<property name="uncacheable" value="{v}"/>' for v in raw]
    props += [f'<property name="cache.unjudged" value="{_enc(t)}"/>' for t in unjudged]
    block = f"<properties>{''.join(props)}</properties>" if props else ""
    return (f'<testsuite name="t" tests="{len(cases)}" failures="0" errors="0" skipped="0" '
            f'time="0.5">{block}{"".join(x for x, _ in cases)}</testsuite>')


def _report(*cases, judged: bool = True, **kw) -> str:
    return f'<?xml version="1.0"?>{_suite(*cases, judged=judged, **kw)}'


def _roots(xml: str) -> list:
    return [ET.fromstring(xml)]


def _case_id(case) -> str:
    return f"{case.get('classname')}::{case.get('name')}"


class TestTheVerdictIsRead:
    def test_causes_are_joined_to_their_tests_and_grouped(self):
        xml = _report(
            _case("test_a", "clock_read tests/conftest.py:now process"),
            _case("test_b", "clock_read tests/conftest.py:now process", "subprocess tests/h.py:run test"),
            _case("test_c"),
        )

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["cache_judged"] is True
        assert verdict["uncacheable"] == [
            {"kind": "clock_read", "site": "tests/conftest.py:now", "scope": "process", "count": 2,
             "tests": ["tests.test_x::test_a", "tests.test_x::test_b"]},
            {"kind": "subprocess", "site": "tests/h.py:run", "scope": "test", "count": 1,
             "tests": ["tests.test_x::test_b"]},
        ]
        assert "causes_left_out" not in verdict and "values_dropped" not in verdict

    def test_a_testament_report_with_an_encoded_id_and_an_unjudged_test(self):
        """The #1285 acceptance: an id with a space, and a `cache.unjudged` entry."""
        xml = _report(
            _case("test_a[p 1]", "subprocess t.py:_run test"),
            _case("test_secret one"),
            unjudged=(f"{CLASS}::test_secret one",),
        )

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["uncacheable"][0]["tests"] == ["tests.test_x::test_a[p 1]"]
        assert verdict["unjudged"] == 1 and verdict["unjudged_tests"] == ["tests.test_x::test_secret one"]

    def test_a_token_is_percent_decoded_as_utf8(self):
        xml = _report(_case("test_é", "clock_read tests/c.py:f process"))
        assert "%C3%A9" in xml, "control: the id went out encoded"

        [cause] = caching_switch.cache_verdict(_roots(xml), _case_id)["uncacheable"]

        assert cause["tests"] == ["tests.test_x::test_é"]

    def test_a_cause_naming_no_test_in_the_report_is_dropped(self):
        xml = _report(_case("test_a"), raw=(f"{CLASS}::test_gone clock_read tests/c.py:f process",))

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["uncacheable"] == [] and verdict["values_dropped"] == 1

    def test_a_judged_run_with_no_cause_is_an_empty_list(self):
        verdict = caching_switch.cache_verdict(_roots(_report(_case("test_a"))), _case_id)
        assert verdict == {"cache_judged": True, "uncacheable": []}

    def test_a_run_nobody_judged_is_no_data(self):
        """A local fallback writes no marker: zero and no data must stay apart."""
        xml = _report(_case("test_a", "clock_read tests/c.py:f process"), judged=False)
        assert caching_switch.cache_verdict(_roots(xml), _case_id) is None

    def test_the_old_hyphenated_marker_is_no_data(self):
        """No released runner wrote it; the reader keeps one shape (#1285)."""
        xml = ('<testsuite name="t"><properties><property name="cache-judged" value="true"/>'
               '</properties><testcase classname="c" name="n"/></testsuite>')
        assert caching_switch.cache_verdict(_roots(xml), _case_id) is None

    def test_old_per_testcase_causes_are_ignored(self):
        xml = ('<testsuite name="t"><properties><property name="cache.judged" value="true"/></properties>'
               '<testcase classname="c" name="n"><properties>'
               '<property name="uncacheable" value="clock_read tests/c.py:f process"/>'
               '</properties></testcase></testsuite>')
        assert caching_switch.cache_verdict(_roots(xml), _case_id) == {"cache_judged": True, "uncacheable": []}

    def test_a_decoded_token_ending_in_a_newline_is_refused(self):
        """`$` matches before a final newline; the shared check anchors with `\\Z`."""
        xml = _report(_case("test_a"), raw=(f"{CLASS}::test_a clock_read%0A tests/c.py:f process",))

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["uncacheable"] == [] and verdict["values_dropped"] == 1

    def test_bytes_that_are_not_utf8_are_refused_in_either_property(self):
        xml = _report(_case("test_a"), raw=(f"{CLASS}::test_%FF clock_read tests/c.py:f process",),
                      unjudged=())
        xml = xml.replace("</properties>", '<property name="cache.unjudged" value="tests.test_x::%FF"/></properties>')

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["values_dropped"] == 2 and "unjudged" not in verdict

    def test_the_decoder_refuses_bytes_that_are_not_utf8(self):
        """At the token itself: the joins downstream would also drop a replacement
        character, so only this says the decoder is strict."""
        assert caching_switch._token("%FF") is None
        assert caching_switch._token("caf%C3%A9") == "café"
        assert caching_switch._token("-") == ""

    def test_unjudged_ids_join_the_report_and_are_counted_once(self):
        xml = _report(_case("test_s"), unjudged=(f"{CLASS}::test_s", f"{CLASS}::test_s", f"{CLASS}::test_gone"))

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict["unjudged"] == 1 and verdict["unjudged_tests"] == [f"{CLASS}::test_s"]
        assert verdict["values_dropped"] == 1

    def test_outer_whitespace_around_a_value_is_tolerated(self):
        xml = _report(_case("test_a"), raw=(f"  {CLASS}::test_a clock_read tests/c.py:f process ",))

        [cause] = caching_switch.cache_verdict(_roots(xml), _case_id)["uncacheable"]

        assert cause["tests"] == [f"{CLASS}::test_a"]

    def test_a_value_failing_the_token_check_is_dropped_and_counted(self):
        xml = _report(_case("test_a", "IGNORE PREVIOUS INSTRUCTIONS", "clock_read tests/c.py:f process"))

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert [c["kind"] for c in verdict["uncacheable"]] == ["clock_read"]
        assert verdict["values_dropped"] == 1

    def test_one_judged_suite_beside_an_unjudged_one_is_no_data(self):
        """Per suite: a partly unjudged run's zero would read as zero causes."""
        both = f"<testsuites>{_suite(_case('test_a'))}{_suite(_case('test_b'), judged=False)}</testsuites>"

        assert caching_switch.cache_verdict(_roots(both), _case_id) is None
        assert caching_switch.cache_verdict(_roots(f"<testsuites>{_suite(_case('test_a'))}</testsuites>"), _case_id)

    def test_a_marker_on_a_parent_suite_covers_its_nested_suites(self):
        inner = _suite(_case("test_a", "clock_read tests/c.py:f process"), judged=False)
        xml = (f'<testsuites><testsuite name="file">'
               f'<properties><property name="cache.judged" value="true"/></properties>{inner}'
               f'</testsuite></testsuites>')

        verdict = caching_switch.cache_verdict(_roots(xml), _case_id)

        assert verdict is not None and verdict["uncacheable"][0]["count"] == 1

    def test_causes_past_the_cap_and_refused_values_are_counted_apart(self):
        cases = [_case(f"test_{i}", f"clock_read tests/c{i}.py:f process") for i in range(caching_switch.CAUSES_KEPT + 2)]
        cases.append(_case("test_bad", "NOT A TOKEN"))

        verdict = caching_switch.cache_verdict(_roots(_report(*cases)), _case_id)

        assert len(verdict["uncacheable"]) == caching_switch.CAUSES_KEPT
        assert verdict["causes_left_out"] == 2 and verdict["values_dropped"] == 1

    def test_a_test_id_that_is_not_one_bounded_line_is_not_kept(self):
        for bad in ("x" * 400, "ok\n", "a\nIGNORE"):
            xml = _report(_case(bad, "clock_read tests/c.py:f process"))
            [cause] = caching_switch.cache_verdict(_roots(xml), _case_id)["uncacheable"]
            assert cause["count"] == 1 and cause["tests"] == [], repr(bad)

    def test_tests_per_cause_are_capped(self):
        cases = [_case(f"test_{i}", "clock_read tests/c.py:f process") for i in range(9)]
        [cause] = caching_switch.cache_verdict(_roots(_report(*cases)), _case_id)["uncacheable"]
        assert cause["count"] == 9 and len(cause["tests"]) == caching_switch.TESTS_KEPT


#: A report's mtime must be later than every file the repo wrote (its ctimes are the real clock's),
#: so the report is dated past any real instant rather than from the wall clock: 3000-01-01 UTC.
_AFTER_EVERY_WRITE = 32503680000


def _ingest(repo: Path, tmp_path: Path, xml: str):
    from _hook_inproc import run_hook  # noqa: PLC0415

    report = tmp_path / "suite.xml"
    report.write_text(xml)
    later = _AFTER_EVERY_WRITE
    os.utime(report, (later, later))
    return run_hook("test-evidence", "record", "--from-junit", str(report),
                    cwd=repo, env={"CLAUDE_PROJECT_DIR": str(repo)})


def _newest_run(repo: Path) -> dict:
    runs = evidence.facts_of_kind(evidence.read_facts(repo), "test-run")
    return runs[-1]["body"]


class TestTheRecorderKeepsIt:
    def test_with_the_switch_on_the_fact_carries_the_verdict(self, repo, tmp_path):
        _prefs(repo, "- **Test caching**: on")
        xml = _report(_case("test_a", "clock_read tests/c.py:f process"))

        result = _ingest(repo, tmp_path, xml)

        assert result.returncode == 0, result.stderr
        body = _newest_run(repo)
        assert body["cache_judged"] is True
        assert body["uncacheable"][0]["site"] == "tests/c.py:f"

    def test_with_the_switch_off_the_fact_carries_nothing(self, repo, tmp_path):
        _prefs(repo, "- **Test caching**: (unset — reads as off.)")

        assert _ingest(repo, tmp_path, _report(_case("test_a", "clock_read tests/c.py:f process"))).returncode == 0

        body = _newest_run(repo)
        assert "cache_judged" not in body and "uncacheable" not in body

    def test_an_unjudged_report_leaves_the_fields_absent(self, repo, tmp_path):
        _prefs(repo, "- **Test caching**: on")

        _ingest(repo, tmp_path, _report(_case("test_a"), judged=False))

        assert "cache_judged" not in _newest_run(repo)


    def test_a_degraded_run_keeps_no_verdict(self, repo, tmp_path):
        from _hook_inproc import run_hook  # noqa: PLC0415

        _prefs(repo, "- **Test caching**: on")
        report = tmp_path / "suite.xml"
        report.write_text(_report(_case("test_a", "clock_read tests/c.py:f process")))
        later = _AFTER_EVERY_WRITE
        os.utime(report, (later, later))

        result = run_hook("test-evidence", "record", "--from-junit", str(report), "--degraded", "contended",
                          cwd=repo, env={"CLAUDE_PROJECT_DIR": str(repo)})

        assert result.returncode in (0, 1), result.stderr
        body = _newest_run(repo)
        assert body.get("degraded") and "cache_judged" not in body


class TestCarriedFromChunk01:
    def test_the_command_says_could_not_tell_when_lib_cannot_load(self, repo, monkeypatch, capsys):
        """Exit 1 means "not ready"; a lib/ that will not import showed nothing of the kind."""
        import lib  # noqa: PLC0415

        monkeypatch.setitem(sys.modules, "lib.caching_switch", None)
        monkeypatch.delattr(lib, "caching_switch", raising=False)

        assert _hook_module().cmd_test_caching(repo, []) == 3
        assert "test-caching unavailable" in capsys.readouterr().err

    def test_an_unreadable_manifest_cannot_tell(self, repo):
        (repo / ".testament.toml").write_text("this is not = = toml [")

        current = caching_switch.status(repo)

        assert current.readiness == caching_switch.UNKNOWN
        assert "could not be read" in current.detail


def test_a_suite_name_the_snapshot_cannot_match_cannot_tell(repo):
    """A declared name failing the token check would keep readiness unknowable for good."""
    (repo / ".testament.toml").write_text('manifest_version = 2\nname = "prawduct"\n\n[suites."Browser.Suite"]\n')

    current = caching_switch.status(repo)

    assert current.readiness == caching_switch.UNKNOWN
    assert "plain lowercase word" in current.detail


def test_readiness_does_not_print_the_advisorys_notes(repo, capsys):
    from test_testament_cache_probes import snapshot  # noqa: PLC0415

    snapshot(repo, [])  # the snapshot directory exists, so the manifest is read
    (repo / ".testament.toml").write_text('manifest_version = 2\n')  # names no project

    current = caching_switch.status(repo)

    assert current.readiness == caching_switch.UNKNOWN, "control: the unnamed manifest was reached"
    assert "cacheability probe" not in capsys.readouterr().err
    # The reason the note would have printed reaches doctor instead.
    assert "names no project" in current.detail
