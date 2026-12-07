"""The stage line (#1309): a repo that turns on its `Stage line` switch asks each
turn's close to name the build-cycle stages the turn was in, on a line directly
above the closing line, for a program that reads only the turn's text.

Three layers, each pinned where it can fail:

* ``standing_block.stage`` reads the line only where the close puts it, so a
  quoted or prose stage-shaped line never sets the stage, and adding the line
  changes nothing any existing reader of the close returns;
* ``stage_line`` reads the switch, and the session briefing carries the
  instruction only when it is on;
* ``session-hygiene.md`` § The stage line states exactly the vocabulary the code
  holds, and its example parses to what it shows.
"""
from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from lib import briefing, stage_line, standing_block
from lib.standing_block import (
    STAGE_ABSENT,
    STAGE_IS_NONE,
    STAGE_MALFORMED,
    STAGE_STATED,
    StageReading,
)

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"

_CLOSE = "`RUNNING` · `DO NOT CLEAR` — the review is in flight, about 6 minutes"
_HANDOVER = "`YOUR TURN` · `SAFE TO CLEAR` — one decision for you"
_ASKS = "**Needs you:**\n1. **Ship it?** Recommend yes."


def _turn(stage_text: "str | None", *, close: str = _CLOSE, asks: bool = False, body: str = "Did the work.") -> str:
    parts = [body]
    if stage_text is not None:
        parts.append(stage_text)
    parts.append(close)
    if asks:
        parts.append(_ASKS)
    return "\n\n".join(parts)


class TestTheReader:
    @pytest.mark.parametrize("asks", [False, True])
    def test_a_stated_set_is_read_in_cycle_order(self, asks):
        text = _turn("Stage: critic + building", close=_HANDOVER if asks else _CLOSE, asks=asks)
        assert standing_block.stage(text) == StageReading(STAGE_STATED, ("building", "critic"))

    def test_none_is_its_own_answer(self):
        assert standing_block.stage(_turn("Stage: none")) == StageReading(STAGE_IS_NONE)

    def test_no_line_above_the_close_is_absent(self):
        assert standing_block.stage(_turn(None)).state == STAGE_ABSENT

    def test_no_close_is_absent_even_with_a_stage_line_last(self):
        assert standing_block.stage("Did the work.\n\nStage: building").state == STAGE_ABSENT

    @pytest.mark.parametrize(
        "line",
        ["**Stage:** building + critic", "`Stage:` building + critic", "stage: Building, critic",
         "**Stage**: building + critic + building", "Stage: `building` + `critic`"],
    )
    def test_decoration_case_commas_and_repeats_are_tolerated(self, line):
        assert standing_block.stage(_turn(line)) == StageReading(STAGE_STATED, ("building", "critic"))

    @pytest.mark.parametrize(
        "line",
        ["Stage: coding", "Stage:", "Stage: building +", "Stage: none + critic",
         "Stage: building — chunk 2"],
    )
    def test_an_unreadable_value_is_malformed_never_a_guess(self, line):
        assert standing_block.stage(_turn(line)) == StageReading(STAGE_MALFORMED)

    def test_every_stage_is_readable(self):
        line = "Stage: " + " + ".join(standing_block.STAGES)
        assert standing_block.stage(_turn(line)).stages == standing_block.STAGES


class TestPositionIsTheWholeRule:
    """Only the line directly above the close the turn ends on counts. Each case
    puts a well-formed stage line somewhere else and must read absent; the
    control beside it is the same text with the line in place."""

    def test_control_the_line_in_place_is_read(self):
        assert standing_block.stage(_turn("Stage: testing")).state == STAGE_STATED

    def test_a_stage_line_in_the_body_is_prose(self):
        text = _turn(None, body="Stage: testing\n\nThen the rest of the turn.")
        assert standing_block.stage(text).state == STAGE_ABSENT

    @pytest.mark.parametrize(
        "quoted",
        ["```\nStage: testing\n```", "> Stage: testing", "    Stage: testing"],
    )
    def test_a_quoted_stage_line_above_the_close_is_not_read(self, quoted):
        assert standing_block.stage(_turn(quoted)).state == STAGE_ABSENT

    def test_a_quoted_example_of_the_whole_layout_does_not_set_the_stage(self):
        example = f"```\nStage: critic\n\n{_CLOSE}\n```"
        text = _turn("Stage: planning", body=f"The format:\n\n{example}")
        assert standing_block.stage(text).stages == ("planning",)

    def test_a_stage_above_an_earlier_draft_close_is_not_read(self):
        """A blocked turn writes its close again; the earlier close and the
        stage above it are history, and only the final close's line counts."""
        earlier = f"Stage: critic\n\n{_CLOSE}"
        assert standing_block.stage(_turn(None, body=earlier)).state == STAGE_ABSENT
        assert standing_block.stage(_turn("Stage: building", body=earlier)).stages == ("building",)

    def test_with_asks_the_line_inside_them_is_not_read(self):
        text = "\n\n".join(["Body.", _HANDOVER, "**Needs you:**\nStage: testing\n1. **Go?**"])
        assert standing_block.stage(text).state == STAGE_ABSENT


class TestExistingReadersAreUnchanged:
    """R3: the line sits above the close, so every reader of the close answers
    exactly as it does without it."""

    @pytest.mark.parametrize("asks", [False, True])
    def test_each_reader_answers_the_same(self, asks):
        close = _HANDOVER if asks else _CLOSE
        without = _turn(None, close=close, asks=asks)
        with_stage = _turn("Stage: building + critic", close=close, asks=asks)
        for reader in (standing_block.disposition, standing_block.clear_verdict,
                       standing_block.verdict_line, standing_block.contradiction,
                       standing_block.self_citation, standing_block.positional_pointer_match):
            assert reader(with_stage) == reader(without), reader.__name__
        assert standing_block.disposition(with_stage) is not None  # control: a close was read


def _git_repo(path: Path) -> Path:
    path.mkdir()
    for args in (["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "a"]):
        subprocess.run(["git", "-C", str(path), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                       check=True, capture_output=True)
    (path / ".prawduct" / "artifacts").mkdir(parents=True)
    (path / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
    return path.resolve()


def _prefs(repo: Path, row: str) -> None:
    (repo / ".prawduct" / "artifacts" / "project-preferences.md").write_text(
        f"# Preferences\n\n## Workflow\n\n{row}\n"
    )


class TestTheSwitch:
    @pytest.mark.parametrize(
        ("row", "state"),
        [("- **Stage line**: on", "on"), ("- **Stage line**: off", "off"),
         ("- **Stage line**: yes", "other"), ("- **Stage line**: (unset — reads as off.)", "unset"),
         ("- **Branching**: direct", "unset")],
    )
    def test_only_on_turns_it_on(self, tmp_path, row, state):
        (tmp_path / ".prawduct" / "artifacts").mkdir(parents=True)
        _prefs(tmp_path, row)
        assert stage_line.switch(tmp_path) == state
        assert (stage_line.briefing_line(tmp_path) is not None) == (state == "on")
        assert stage_line.is_on(tmp_path) == (state == "on")

    def test_no_preferences_file_is_off(self, tmp_path):
        assert stage_line.switch(tmp_path) == "unset"
        assert stage_line.briefing_line(tmp_path) is None

    def test_the_label_is_the_template_row(self):
        template = (PLUGIN / "templates" / "project-preferences.md").read_text(encoding="utf-8")
        assert f"- **{stage_line.LABEL}**: (unset — reads as off." in template

    def test_the_session_briefing_renders_it_only_when_on(self, tmp_path):
        """At the layer the agent reads, not only the function."""
        repo = _git_repo(tmp_path / "repo")
        _prefs(repo, "- **Stage line**: on")
        assert stage_line.BRIEFING_LINE in briefing.assemble_session_briefing(repo, [])
        assert stage_line.BRIEFING_LINE in briefing.assemble_session_briefing(repo, [], continuation=True)
        _prefs(repo, "- **Stage line**: off")
        assert "Stage line:" not in briefing.assemble_session_briefing(repo, [])

    def test_the_instruction_names_every_stage_and_the_guide_section(self):
        for value in (*standing_block.STAGES, standing_block.STAGE_NONE):
            assert value in stage_line.BRIEFING_LINE, value
        assert "session-hygiene.md § The stage line" in stage_line.BRIEFING_LINE
        hygiene = (PLUGIN / "methodology" / "session-hygiene.md").read_text(encoding="utf-8")
        assert "\n## The stage line\n" in hygiene


def _stage_section() -> str:
    text = (PLUGIN / "methodology" / "session-hygiene.md").read_text(encoding="utf-8")
    start = text.index("## The stage line")
    return text[start:text.index("\n## ", start + 1)]


class TestTheGuideIsTheSpec:
    """Draupnir parses against this section, and agents copy its example."""

    def test_the_section_names_exactly_the_vocabulary(self):
        # Every lower-case backticked word is a value, except the switch's
        # own value, which the section names when it says how to turn it on.
        named = set(re.findall(r"`([a-z]+)`", _stage_section())) - {"on"}
        assert named == {*standing_block.STAGES, standing_block.STAGE_NONE}

    def test_the_example_reads_as_it_shows(self):
        fences = re.findall(r"```\n(.*?)```", _stage_section(), re.S)
        assert len(fences) == 1, fences
        assert standing_block.stage(fences[0]) == StageReading(STAGE_STATED, ("building", "critic"))
        assert standing_block.clear_verdict(fences[0]) == standing_block.DO_NOT_CLEAR

    def test_the_section_names_the_reader_and_the_switch(self):
        section = _stage_section()
        assert "`lib/standing_block.stage`" in section
        assert f"`{stage_line.LABEL}`" in section


# ---------------------------------------------------------------------------
# Chunk 02: measuring the self-report, non-blocking
# ---------------------------------------------------------------------------

import importlib.machinery  # noqa: E402
import importlib.util  # noqa: E402
import os  # noqa: E402

from lib import critic_consolidate, critic_marker, evidence  # noqa: E402

_STAGE_CLOSE = "`YOUR TURN` · `SAFE TO CLEAR` — done; notes are in .prawduct/.handoff-notes.md"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True)


@pytest.fixture
def measured(tmp_path):
    """A git repo with the switch on, a session, and a first Stop already taken
    — so its anchor stands, dated back, and the next Stop measures a turn."""
    repo = _git_repo(tmp_path / "repo")
    _prefs(repo, "- **Stage line**: on")
    (repo / "src.py").write_text("a = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "base")
    prawduct = repo / ".prawduct"
    (prawduct / ".session-start").write_text("s")
    assert stage_line.measure(repo, _turn("Stage: none", close=_STAGE_CLOSE)) is None
    anchor = prawduct / stage_line.ANCHOR_BASENAME
    assert anchor.is_file()  # the first Stop of a session only anchors
    assert stage_line.records(evidence.read_facts(repo)["facts"]) == []
    back = anchor.stat().st_mtime - 100
    os.utime(anchor, (back, back))
    return repo


def _recorded(repo: Path) -> "list[dict]":
    return stage_line.records(evidence.read_facts(repo)["facts"])


def _end_turn(repo: Path, stage_text: "str | None") -> dict:
    """End a turn whose close carries ``stage_text``; the one record it made."""
    before = len(_recorded(repo))
    assert stage_line.measure(repo, _turn(stage_text, close=_STAGE_CLOSE)) is None
    after = _recorded(repo)
    assert len(after) == before + 1, after
    return after[-1]["body"]


class TestObservedStages:
    def test_nothing_done_observes_nothing(self, measured):
        body = _end_turn(measured, "Stage: none")
        assert body["reason"] == stage_line.AGREE
        assert not any(body["observed"][f"observed_{s}"] for s in stage_line.OBSERVABLE)

    def test_building_from_a_product_edit(self, measured):
        (measured / "src.py").write_text("a = 2\n")
        body = _end_turn(measured, "Stage: building")
        assert body["observed"]["observed_building"] is True
        assert body["reason"] == stage_line.AGREE

    def test_building_from_a_commit_made_this_turn(self, measured):
        (measured / "src.py").write_text("a = 3\n")
        _git(measured, "commit", "-qam", "work")
        assert _end_turn(measured, "Stage: building")["observed"]["observed_building"] is True

    def test_an_unchanged_dirty_file_is_not_this_turns_work(self, measured):
        """Dirty before the anchor and untouched since: last turn's work."""
        (measured / "src.py").write_text("a = 4\n")
        stage_line.measure(measured, _turn(None, close=_STAGE_CLOSE))
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        assert _end_turn(measured, "Stage: none")["observed"]["observed_building"] is False

    def test_planning_from_an_artifact_and_not_building(self, measured):
        (measured / ".prawduct" / "artifacts" / "build-plan-x.md").write_text("# plan\n")
        flags = _end_turn(measured, "Stage: planning")["observed"]
        assert flags["observed_planning"] is True
        assert flags["observed_building"] is False

    def test_testing_from_a_run_recorded_this_turn_only(self, measured):
        evidence_file = measured / ".prawduct" / ".test-evidence.json"
        evidence_file.write_text("{}")
        old = (measured / ".prawduct" / stage_line.ANCHOR_BASENAME).stat().st_mtime - 50
        os.utime(evidence_file, (old, old))
        assert _end_turn(measured, "Stage: none")["observed"]["observed_testing"] is False
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        evidence_file.write_text('{"run": 2}')
        assert _end_turn(measured, "Stage: testing")["observed"]["observed_testing"] is True

    @pytest.mark.parametrize("source", ["marker", "findings", "reflection"])
    def test_critic_from_a_review_or_a_reflection(self, measured, source):
        prawduct = measured / ".prawduct"
        if source == "marker":
            assert critic_marker.write_marker(prawduct)
        elif source == "findings":
            critic_consolidate.findings_cache_path(prawduct).write_text("{}")
        else:
            (prawduct / ".session-reflected").write_text("reflected")
        assert _end_turn(measured, "Stage: critic")["observed"]["observed_critic"] is True


class TestTheRecord:
    def test_disagreement_is_recorded_by_direction(self, measured):
        (measured / "src.py").write_text("a = 5\n")
        body = _end_turn(measured, "Stage: critic")
        assert body["reason"] == stage_line.DISAGREE
        summary = stage_line.summary(_recorded_facts(measured))
        assert summary["by_stage"]["critic"] == {"stated_not_observed": 1, "observed_not_stated": 0}
        assert summary["by_stage"]["building"] == {"stated_not_observed": 0, "observed_not_stated": 1}
        assert summary["by_direction"] == {"stated_not_observed": 1, "observed_not_stated": 1}
        assert summary["compared"] == 1 and summary["complete"] is False

    def test_understanding_is_never_compared(self, measured):
        assert _end_turn(measured, "Stage: understanding")["reason"] == stage_line.AGREE

    @pytest.mark.parametrize(("line", "reason"), [(None, "absent"), ("Stage: coding", "malformed")])
    def test_a_missing_or_unreadable_line_is_recorded_as_such(self, measured, line, reason):
        body = _end_turn(measured, line)
        assert body["reason"] == reason
        assert not any(k.startswith("stated_") for k in body["observed"])

    def test_no_turn_text_is_stored(self, measured):
        body = _end_turn(measured, "Stage: building")
        assert all(isinstance(v, bool) for v in body["observed"].values())
        assert "refused_fields" not in body

    def test_a_turn_without_a_close_is_not_measured(self, measured):
        stage_line.measure(measured, "Just answering a question.")
        assert _recorded(measured) == []

    def test_with_the_switch_off_nothing_is_written(self, measured):
        _prefs(measured, "- **Stage line**: off")
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        before = anchor.stat().st_mtime
        stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert _recorded(measured) == []
        assert anchor.stat().st_mtime == before

    def test_an_anchor_from_another_session_measures_nothing(self, measured):
        marker = measured / ".prawduct" / ".session-start"
        later = marker.stat().st_mtime + 3600
        os.utime(marker, (later, later))
        stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert _recorded(measured) == []

    def test_recording_stops_at_the_sample(self, measured, monkeypatch):
        monkeypatch.setattr(stage_line, "SAMPLE_SIZE", 2)
        for _ in range(3):
            stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert len(_recorded(measured)) == 2

    def test_a_failure_is_returned_as_a_note_not_raised(self, measured, monkeypatch):
        monkeypatch.setattr(evidence, "read_facts", lambda _p: {"status": "error", "reason": "boom"})
        note = stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert note is not None and note.startswith("NOTE: the stage line was not measured") and "boom" in note
        monkeypatch.setattr(stage_line, "_measure", lambda *_a: 1 / 0)
        assert "ZeroDivisionError" in stage_line.measure(measured, "x")


def _recorded_facts(repo: Path) -> "list[dict]":
    return evidence.read_facts(repo)["facts"]


_HOOK_LOADER = importlib.machinery.SourceFileLoader("prawduct_hook_stage_line", str(PLUGIN / "bin" / "prawduct-hook"))
_hook = importlib.util.module_from_spec(importlib.util.spec_from_loader("prawduct_hook_stage_line", _HOOK_LOADER))
_HOOK_LOADER.exec_module(_hook)


class TestTheStopMeasuresOncePerTurn:
    """Only a Stop that lets the turn end measures it: a block continues the
    same turn into another Stop, which is where it is measured."""

    def _cmd_stop_source(self) -> str:
        src = (PLUGIN / "bin" / "prawduct-hook").read_text(encoding="utf-8")
        body = src[src.index("def cmd_stop("):]
        return body[: body.index("\ndef ", 1)]

    def test_every_clean_exit_measures_and_the_block_does_not(self):
        body = self._cmd_stop_source()
        deliveries = re.findall(r"_deliver_stop_advisories\((.*)\)", body)
        assert len(deliveries) == 3, deliveries
        assert all("turn=(project_dir, event)" in d for d in deliveries), deliveries
        block = body[body.index("if blockers:\n        reason = _stop_block_opening()"):]
        block = block[: block.index("return exit_code")]
        assert "turn=" not in block and "stage_line" not in block

    def test_the_delivery_measures_and_carries_a_failure_once(self, measured, monkeypatch, capsys):
        (measured / "src.py").write_text("a = 6\n")
        event = type("E", (), {"last_assistant_message": _turn("Stage: building", close=_STAGE_CLOSE)})()
        _hook._deliver_stop_advisories([], turn=(measured, event))
        assert _recorded(measured)[-1]["body"]["observed"]["observed_building"] is True
        monkeypatch.setattr(stage_line, "measure", lambda *_a: "NOTE: the stage line was not measured this turn (x)")
        _hook._deliver_stop_advisories(["other advisory"], turn=(measured, event))
        out = capsys.readouterr().out.strip().splitlines()
        assert len(out) == 1, out  # one systemMessage, carrying both
        assert "other advisory" in out[0] and "stage line was not measured" in out[0]


# ---------------------------------------------------------------------------
# The owner is told, and `stats` reports it
# ---------------------------------------------------------------------------

from lib import advisory_store, probe_families, stage_line_probes, stats  # noqa: E402
from lib.advisory_store import ProjectState, make_codebase  # noqa: E402


@pytest.fixture
def _isolated_registry():
    advisory_store.clear_registry()
    yield
    advisory_store.clear_registry()


def _fill(repo: Path, n: int, stage_text: str = "Stage: none") -> None:
    for _ in range(n):
        assert stage_line.measure(repo, _turn(stage_text, close=_STAGE_CLOSE)) is None


def _probe(repo: Path):
    return stage_line_probes.probe_stage_line_sample(ProjectState({}), make_codebase(repo))


class TestTheOwnerIsTold:
    def test_silent_below_the_sample_then_one_advisory_at_it(self, measured, monkeypatch):
        monkeypatch.setattr(stage_line, "SAMPLE_SIZE", 3)
        _fill(measured, 2)
        assert _probe(measured) == []
        (measured / "src.py").write_text("a = 9\n")
        _fill(measured, 1, "Stage: critic")  # building observed, critic stated
        [advisory] = _probe(measured)
        assert advisory.type == stage_line_probes.PROBE_TYPE
        text = advisory.trigger_summary
        assert "3 of them comparing" in text
        assert "(a model miss): 1 of 3 (33%)" in text  # building seen, not stated
        assert "cannot see): 1 of 3 (33%)" in text  # critic stated, not seen
        assert "building: stated, not observed 0, observed, not stated 1" in text
        assert advisory.recommended_action == "prawduct-hook stats"

    def test_the_evidence_names_the_version_not_the_numbers(self, measured, monkeypatch):
        """A rate in the evidence would mint a new id as numbers moved and
        un-dismiss the owner's decision; a new version is a new question."""
        monkeypatch.setattr(stage_line, "SAMPLE_SIZE", 1)
        _fill(measured, 1)
        [advisory] = _probe(measured)
        assert advisory.evidence == ("stage-line", stage_line.current_bucket())

    def test_silent_with_the_switch_off_and_never_reads_the_store(self, measured, monkeypatch):
        _prefs(measured, "- **Stage line**: off")
        monkeypatch.setattr(evidence, "read_facts", lambda _p: pytest.fail("read the store"))
        assert _probe(measured) == []

    def test_registered_at_the_composition_root(self, _isolated_registry):
        probe_families.register_all()
        key = f"{stage_line_probes.FEATURE}:{stage_line_probes.PROBE_TYPE}"
        assert key in advisory_store._REGISTRY


class TestStatsReportsItApart:
    def test_the_block_and_no_firing(self, measured):
        (measured / "src.py").write_text("a = 10\n")
        _fill(measured, 1, "Stage: building")
        _fill(measured, 1, None)
        report = stats.aggregate(evidence.read_facts(measured)["facts"])
        [version] = report.values()
        block = version["stage_line"]
        assert block["turns"] == 2
        assert block["by_reason"] == {"agree": 1, "disagree": 0, "absent": 1, "malformed": 0}
        # A measurement, not a check that fired: never among the firings.
        assert stage_line.OBSERVATION_GATE not in version["stop_observations"]["by_gate"]
        assert version["stop_observations"]["total"] == 0

    def test_the_human_report_prints_it_only_when_measured(self, measured):
        (measured / "src.py").write_text("a = 11\n")
        _fill(measured, 1, "Stage: critic")
        lines = stats._stage_line_lines(stats.aggregate(evidence.read_facts(measured)["facts"])
                                        [stage_line.current_bucket()]["stage_line"])
        assert lines[0].strip().startswith("stage line         1 of 100 compared turn(s) (1 measured): agree 0, disagree 1")
        assert "stated, not observed in 1 turn(s); observed, not stated in 1" in lines[1]
        assert any(line.strip().startswith("building") and "observed, not stated 1" in line for line in lines)
        assert stats._stage_line_lines(stage_line.summary([])) == []


class TestReviewFixes:
    """The cumulative review's findings on chunk 02, each pinned at its cause."""

    def test_the_first_turn_is_measured_from_session_start(self, tmp_path):
        repo = _git_repo(tmp_path / "repo")
        _prefs(repo, "- **Stage line**: on")
        (repo / "src.py").write_text("a = 1\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base")
        (repo / ".prawduct" / ".session-start").write_text("s")
        assert stage_line.start_session(repo) is None
        anchor = repo / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        (repo / "src.py").write_text("a = 2\n")
        assert _end_turn(repo, "Stage: building")["reason"] == stage_line.AGREE

    def test_start_session_is_silent_with_the_switch_off(self, tmp_path):
        repo = _git_repo(tmp_path / "repo")
        assert stage_line.start_session(repo) is None
        assert not (repo / ".prawduct" / stage_line.ANCHOR_BASENAME).exists()

    def test_the_boundary_anchors_after_the_new_session_start(self):
        src = (PLUGIN / "bin" / "prawduct-hook").read_text(encoding="utf-8")
        body = src[src.index("def _boundary_close_session("):]
        body = body[: body.index("\ndef ", 1)]
        assert body.index("stage_line.start_session(project_dir)") > body.index('".session-start", clock.now_iso()')
        resets = src[src.index("_SESSION_RESET_DELETES = ("):]
        assert '".turn-anchor.json"' in resets[: resets.index(")\n")]

    def test_a_git_failure_is_a_note_and_drops_the_anchor(self, measured, monkeypatch):
        real = stage_line.gitstate._run_git_text
        monkeypatch.setattr(stage_line.gitstate, "_run_git_text",
                            lambda d, *a: (128, "") if a[0] == "status" else real(d, *a))
        note = stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert note is not None and "`git status` failed" in note
        assert not (measured / ".prawduct" / stage_line.ANCHOR_BASENAME).exists()
        monkeypatch.setattr(stage_line.gitstate, "_run_git_text", real)
        stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))
        assert _recorded(measured) == []  # the next Stop starts a span, measures nothing

    def test_a_requirements_document_is_planning_not_building(self, measured):
        (measured / "documentation").mkdir()
        (measured / "documentation" / "9-requirements.md").write_text("# R\n")
        flags = _end_turn(measured, "Stage: planning")["observed"]
        assert flags["observed_planning"] is True and flags["observed_building"] is False

    def test_a_plain_document_is_neither(self, measured):
        (measured / "README.md").write_text("# hi\n")
        flags = _end_turn(measured, "Stage: none")["observed"]
        assert flags["observed_planning"] is False and flags["observed_building"] is False

    def test_committing_earlier_work_is_not_this_turns_building(self, measured):
        (measured / "src.py").write_text("a = 7\n")
        stage_line.measure(measured, _turn("Stage: building", close=_STAGE_CLOSE))  # turn 1 edits
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        _git(measured, "commit", "-qam", "turn 2 only commits")
        assert _end_turn(measured, "Stage: none")["observed"]["observed_building"] is False

    def test_a_checkout_is_not_building(self, measured):
        _git(measured, "checkout", "-q", "-b", "other", "HEAD")
        (measured / "other.py").write_text("b = 1\n")
        _git(measured, "add", "other.py")
        _git(measured, "commit", "-q", "-m", "elsewhere")
        _git(measured, "checkout", "-q", "-")
        stage_line.measure(measured, _turn("Stage: building", close=_STAGE_CLOSE))
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        _git(measured, "checkout", "-q", "other")  # not a descendant move from the anchor? it is: control below
        flags = _end_turn(measured, "Stage: none")["observed"]
        assert flags["observed_building"] is True  # control: a forward move counts
        anchor_back = anchor.stat().st_mtime - 100
        os.utime(anchor, (anchor_back, anchor_back))
        _git(measured, "checkout", "-q", "-")  # back: HEAD is not a descendant of the anchor's
        assert _end_turn(measured, "Stage: none")["observed"]["observed_building"] is False

    def test_a_revert_is_a_change(self, measured):
        (measured / "src.py").write_text("a = 8\n")
        stage_line.measure(measured, _turn("Stage: building", close=_STAGE_CLOSE))
        anchor = measured / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        _git(measured, "checkout", "--", "src.py")
        assert _end_turn(measured, "Stage: building")["observed"]["observed_building"] is True

    def test_a_stale_review_marker_is_not_critic(self, measured, monkeypatch):
        assert critic_marker.write_marker(measured / ".prawduct")
        monkeypatch.setattr(critic_marker, "CRITIC_ACTIVE_TTL_SECONDS", -1)
        assert _end_turn(measured, "Stage: none")["observed"]["observed_critic"] is False

    def test_only_compared_turns_fill_the_sample_and_the_cap_bounds_the_rest(self, measured, monkeypatch):
        monkeypatch.setattr(stage_line, "SAMPLE_SIZE", 2)
        monkeypatch.setattr(stage_line, "RECORD_CAP", 4)
        _fill(measured, 3, None)  # absent: recorded, not compared
        assert stage_line.summary(_recorded_facts(measured))["complete"] is False
        _fill(measured, 1, None)
        assert stage_line.summary(_recorded_facts(measured))["complete"] is True
        stage_line.measure(measured, _turn(None, close=_STAGE_CLOSE))
        assert len(_recorded(measured)) == 4

    def test_after_the_sample_the_stop_does_no_work(self, measured, monkeypatch):
        monkeypatch.setattr(stage_line, "SAMPLE_SIZE", 1)
        _fill(measured, 1)
        stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE))  # learns it is complete
        monkeypatch.setattr(stage_line, "_snapshot", lambda _p: pytest.fail("snapshotted"))
        monkeypatch.setattr(evidence, "read_facts", lambda _p: pytest.fail("read the store"))
        assert stage_line.measure(measured, _turn("Stage: none", close=_STAGE_CLOSE)) is None

    def test_the_briefing_attributes_a_failed_switch_read(self, tmp_path, monkeypatch):
        repo = _git_repo(tmp_path / "repo")
        monkeypatch.setattr(stage_line, "briefing_line", lambda _p: 1 / 0)
        text = briefing.assemble_session_briefing(repo, [])
        assert "NOTE: the stage line switch could not be checked (ZeroDivisionError" in text


class TestTheFirstCommit:
    """An anchor taken before a repo's first commit has no HEAD, so the turn's
    commits are every path HEAD now holds, less content already dirty then."""

    @pytest.mark.parametrize(("also_new", "building"), [(False, False), (True, True)])
    def test_only_this_turns_content_is_building(self, tmp_path, also_new, building):
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q")
        (repo / ".prawduct" / "artifacts").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        _prefs(repo, "- **Stage line**: on")
        (repo / ".prawduct" / ".session-start").write_text("s")
        (repo / "a.py").write_text("a = 1\n")  # dirty before the turn: earlier work
        assert stage_line.start_session(repo) is None
        assert json.loads((repo / ".prawduct" / stage_line.ANCHOR_BASENAME).read_text())["head"] is None
        anchor = repo / ".prawduct" / stage_line.ANCHOR_BASENAME
        back = anchor.stat().st_mtime - 100
        os.utime(anchor, (back, back))
        if also_new:
            (repo / "b.py").write_text("b = 1\n")  # written this turn
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "first")
        assert _end_turn(repo, "Stage: none")["observed"]["observed_building"] is building
