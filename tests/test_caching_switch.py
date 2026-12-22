"""The `Test caching` switch (owner rulings 2026-12-02, wave B Chunk 01).

One ``project-preferences.md`` row, unset reading off. Off is silent: a repo
without ``.testament.toml`` reads nothing else, and one with it but without the
row gets no line. With the row ``on``, the session briefing tells the agent to
keep every test cacheable. ``prawduct-hook test-caching`` answers whether the
switch may be turned on: only when testament's snapshot of every suite shows no
undeclared uncacheable test.
"""

from __future__ import annotations

import json
from pathlib import Path

from test_testament_cache_probes import git, repo, snapshot  # noqa: F401 — `repo` is a fixture

from lib import briefing, core, caching_switch
from lib import testament_cache_probes as tcp


def _prefs(repo: Path, row: str) -> None:
    artifacts = repo / ".prawduct" / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (artifacts / "project-preferences.md").write_text(f"# Preferences\n\n## Workflow\n\n{row}\n")


def _manifest(repo: Path, *suites: str) -> None:
    tables = "".join(f"\n[suites.{name}]\n" for name in suites)
    (repo / ".testament.toml").write_text(f'manifest_version = 2\nname = "prawduct"\n{tables}')


def _counts(repo: Path, **suites: int) -> None:
    """One whole-suite snapshot of HEAD per suite, its counts split as testament
    splits them: cacheable + uncacheable + declared = items."""
    for suite, n in suites.items():
        snapshot(
            repo, [], name=f"prawduct.{suite}.json", suite=suite,
            row={"project": "prawduct", "suite": suite,
                 "counts": {"items": 10, "cacheable": 9 - n, "uncacheable": n, "declared": 1},
                 "causes": [], "declared": []},
        )


class TestOffIsSilent:
    def test_without_testament_the_row_is_never_read(self, tmp_path, monkeypatch):
        """R3: no new read where testament does not run the tests."""
        _prefs(tmp_path, "- **Test caching**: on")
        calls = []
        monkeypatch.setattr(core, "read_preference_row", lambda *a, **k: calls.append(a))

        assert caching_switch.briefing_line(tmp_path) is None
        assert calls == []

    def test_with_testament_and_the_row_unset_there_is_no_line(self, repo):
        _prefs(repo, "- **Test caching**: (unset — reads as off.)")

        assert caching_switch.switch(repo) == "unset"
        assert caching_switch.briefing_line(repo) is None

    def test_any_value_but_on_is_off(self, repo):
        _prefs(repo, "- **Test caching**: off")
        assert caching_switch.switch(repo) == "off"
        assert caching_switch.briefing_line(repo) is None
        _prefs(repo, "- **Test caching**: yes")
        assert caching_switch.switch(repo) == "other"
        assert caching_switch.briefing_line(repo) is None

    def test_the_switch_is_reported_as_written_where_testament_is_not_used(self, tmp_path):
        _prefs(tmp_path, "- **Test caching**: on")

        assert caching_switch.status(tmp_path).switch == "on"


class TestOnTellsTheAgent:
    def test_the_briefing_carries_the_line(self, repo):
        _prefs(repo, "- **Test caching**: on")

        assert caching_switch.briefing_line(repo) == caching_switch.BRIEFING_LINE
        assert "docs/test-determinism.md § Cacheable tests" in caching_switch.BRIEFING_LINE

    def test_the_line_points_at_a_section_that_exists(self):
        doc = Path(__file__).resolve().parents[1] / "plugin" / "docs" / "test-determinism.md"
        assert "\n## Cacheable tests\n" in doc.read_text(encoding="utf-8")

    def test_the_session_briefing_renders_it(self, repo):
        """At the layer the agent reads, not only the function."""
        _prefs(repo, "- **Test caching**: on")
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")

        assert caching_switch.BRIEFING_LINE in briefing.assemble_session_briefing(repo, [])
        _prefs(repo, "- **Test caching**: off")
        assert "Test caching:" not in briefing.assemble_session_briefing(repo, [])


class TestItTurnsOnOnlyAtZero:
    def test_every_suite_at_zero_is_ready(self, repo):
        _manifest(repo, "unit", "browser")
        _counts(repo, unit=0, browser=0)

        current = caching_switch.status(repo)

        assert current.readiness == caching_switch.READY, current
        assert "suite `browser`: 0" in current.detail and "suite `unit`: 0" in current.detail

    def test_one_suite_with_undeclared_tests_is_not_ready(self, repo):
        _manifest(repo, "unit", "browser")
        _counts(repo, unit=0, browser=3)

        assert caching_switch.status(repo).readiness == caching_switch.NOT_READY

    def test_no_snapshot_cannot_tell(self, repo):
        assert caching_switch.status(repo).readiness == caching_switch.UNKNOWN

    def test_a_suite_without_a_usable_snapshot_cannot_tell(self, repo):
        """One suite's newest file is from a dirty tree: zero cannot be vouched for."""
        _manifest(repo, "unit", "browser")
        _counts(repo, unit=0)
        snapshot(repo, [], name="prawduct.browser.json", suite="browser", tree="f" * 40)

        assert caching_switch.status(repo).readiness == caching_switch.UNKNOWN

    def test_a_declared_suite_with_no_run_here_cannot_tell(self, repo):
        """A suite never run in full on this machine is not a suite at zero."""
        _manifest(repo, "unit", "browser")
        _counts(repo, unit=0)

        current = caching_switch.status(repo)

        assert current.readiness == caching_switch.UNKNOWN
        assert "suite `browser`" in current.detail

    def test_a_manifest_with_no_suites_is_testaments_default_suite(self, repo):
        _counts(repo, default=0)

        assert caching_switch.status(repo).readiness == caching_switch.READY

    def test_a_run_of_an_earlier_commit_cannot_tell(self, repo):
        """The advisory accepts a recent commit's run; turning a gate on asks for HEAD."""
        _manifest(repo, "unit")
        _counts(repo, unit=0)
        (repo / "b.txt").write_text("b")
        git(repo, "add", "b.txt")
        git(repo, "commit", "-q", "-m", "b")

        current = caching_switch.status(repo)

        assert current.readiness == caching_switch.UNKNOWN
        assert "not of HEAD's tree" in current.detail

    def test_a_snapshot_naming_no_suite_is_passed_over(self, repo):
        _manifest(repo, "unit")
        _counts(repo, unit=0)
        snapshot(repo, [], name="prawduct.odd.json", suite="Not A Word")

        assert caching_switch.status(repo).readiness == caching_switch.READY

    def test_not_on_testament_does_not_apply(self, tmp_path):
        assert caching_switch.status(tmp_path).readiness == caching_switch.NOT_USED

    def test_the_command_exits_by_readiness(self, repo, capsys):
        _manifest(repo, "unit")
        _counts(repo, unit=2)
        assert caching_switch.status_cmd(repo, []) == 1
        assert "janitor's test sweep" in capsys.readouterr().out
        _counts(repo, unit=0)
        assert caching_switch.status_cmd(repo, []) == 0


def test_the_manifest_has_one_home():
    from lib import testament_evidence_probes as tep

    from lib import core as _core

    home = _core.TESTAMENT_MANIFEST
    assert tcp._MANIFEST is home and tep.MANIFEST is home and caching_switch.MANIFEST is home


def test_the_template_row_names_the_label_the_reader_reads():
    template = Path(__file__).resolve().parents[1] / "plugin" / "templates" / "project-preferences.md"
    assert f"- **{caching_switch.LABEL}**: (unset" in template.read_text(encoding="utf-8")


def test_the_real_snapshots_counts_split_as_readiness_assumes():
    """`uncacheable` leaves out what the project declared: the three counts sum to items."""
    import json as _json

    real = _json.loads((Path(__file__).parent / "fixtures" / "testament_cacheability_snapshot.json").read_text())
    counts = real["row"]["counts"]
    assert counts["declared"] > 0, "control: the real snapshot declares something"
    assert counts["cacheable"] + counts["uncacheable"] + counts["declared"] == counts["items"]
