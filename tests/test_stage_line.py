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
