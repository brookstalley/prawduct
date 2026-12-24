"""Every Stop-hook block, and every session boundary, leaves a countable fact.

A gate that blocks a turn used to leave nothing behind but the model's
transcript, so "does this gate earn its cost?" had no answer short of mining
Claude Code's session logs, which are kept for weeks. The nonfunctional norm
*a control names the yield it expects and emits it observably* asks for the
answer to be queryable, so:

* a blocked Stop appends one ``guard-refusal`` fact per blocking gate, through
  the class sink every other control already uses (``guard`` is
  ``stop-gate:<gate id>``; facts from one Stop share a ``stop`` id);
* a session boundary appends one ``session-start`` fact, the denominator that
  turns a block count into a rate.

Recording is advice: it never changes the Stop exit code, and a deferred gate
records nothing because it did not block. Fixture shape mirrors
``tests/test_session_work_span.py``: a real git repo, the hook called in-process.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent / "plugin"

sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from lib import evidence  # noqa: E402
from lib import gates as lib_gates  # noqa: E402

_hook_loader = importlib.machinery.SourceFileLoader(
    "prawduct_hook_stop_block_facts", str(_ROOT / "bin" / "prawduct-hook")
)
_hook_spec = importlib.util.spec_from_loader("prawduct_hook_stop_block_facts", _hook_loader)
_hook = importlib.util.module_from_spec(_hook_spec)
_hook_loader.exec_module(_hook)


def _block(disposition: str, verdict: str) -> str:
    return (
        "Did the work.\n\n---\n\n`STATE` — one file changed.\n\n"
        f"`{disposition}` — the next thing.\n\n`{verdict}` — the reason."
    )


DNC_TURN = _block("RUNNING", "DO NOT CLEAR")
ASK_DNC_TURN = _block("YOUR TURN", "DO NOT CLEAR")
SAFE_TURN = _block("COMPLETE", "SAFE TO CLEAR")


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo), capture_output=True, text=True, timeout=15, check=True,
    ).stdout.strip()


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "code.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    (repo / ".prawduct").mkdir()
    (repo / ".prawduct" / ".session-git-baseline").write_text(
        _git(repo, "status", "--porcelain")
    )
    (repo / ".prawduct" / ".session-base-tree").write_text(
        _git(repo, "rev-parse", "HEAD^{tree}")
    )
    return repo


def _commit_code(repo: Path) -> None:
    (repo / "code.py").write_text("x = 2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c2")


def _arm_critic(repo: Path, monkeypatch) -> None:
    """An active plan and an uncovered verdict, so judgeable work blocks."""
    artifacts = repo / ".prawduct" / "artifacts"
    artifacts.mkdir()
    (artifacts / "build-plan.md").write_text("# Build Plan\n\n## Status\n- [ ] Chunk 01: Demo\n")
    monkeypatch.setattr(
        lib_gates, "session_review_verdict",
        lambda *_a, **_k: {"status": "uncovered", "reason": "no composed review coverage"},
    )


def _stop_facts(repo: Path) -> list[dict]:
    return [
        f
        for f in evidence.facts_of_kind(evidence.read_facts(repo), "guard-refusal")
        if str(f["body"].get("guard", "")).startswith("stop-gate:")
    ]


def _stop(repo: Path, message: "str | None" = None) -> int:
    stop_input = {} if message is None else {"last_assistant_message": message}
    return _hook.cmd_stop(repo, stop_input)


class TestABlockedStopIsRecorded:
    def test_one_fact_per_blocking_gate(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        assert _stop(repo) == 2
        facts = _stop_facts(repo)
        assert [f["body"]["gate"] for f in facts] == ["critic"]
        assert facts[0]["body"]["guard"] == "stop-gate:critic"
        assert facts[0]["body"]["co_gates"] == []

    def test_gates_blocking_one_stop_share_its_id_and_name_each_other(
        self, tmp_path, capsys, monkeypatch
    ):
        """The Critic and the unmigrated-learnings gate block together: two
        facts, one Stop."""
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        (repo / ".prawduct" / "learnings.md").write_text("# L\n\n## a rule\n")
        _commit_code(repo)
        assert _stop(repo) == 2
        facts = _stop_facts(repo)
        gates = sorted(f["body"]["gate"] for f in facts)
        assert gates == ["critic", "learnings-unmigrated"]
        assert len({f["body"]["stop"] for f in facts}) == 1
        by_gate = {f["body"]["gate"]: f["body"] for f in facts}
        assert by_gate["critic"]["co_gates"] == ["learnings-unmigrated"]
        assert by_gate["learnings-unmigrated"]["co_gates"] == ["critic"]

    def test_two_blocked_stops_are_two_events(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        _stop(repo)
        _stop(repo)
        facts = _stop_facts(repo)
        assert len(facts) == 2
        assert facts[0]["body"]["stop"] != facts[1]["body"]["stop"]


SELF_CITING_TURN = _block("COMPLETE", "SAFE TO CLEAR").replace(
    "the reason.", "the open questions are in this message."
)


def _observations(repo: Path) -> list[dict]:
    return [
        f["body"]
        for f in evidence.facts_of_kind(evidence.read_facts(repo), "guard-refusal")
        if str(f["body"].get("guard", "")).startswith(evidence.STOP_OBSERVED_PREFIX)
    ]


def _observed_fact(repo: Path, gate: str) -> dict:
    (fact,) = [b for b in _observations(repo) if b["gate"] == gate]
    return fact


def _system_messages(out: str) -> list[str]:
    """The user-facing notes an exit-0 Stop printed (`host.emit_stop_advisory`)."""
    found = []
    for line in out.splitlines():
        try:
            payload = json.loads(line)
        except ValueError:
            continue
        if isinstance(payload, dict) and "systemMessage" in payload:
            found.append(payload["systemMessage"])
    return found


class TestTheClearVerdictNoteToTheUser:
    """Owner ruling 2026-11-29: when the hold protects nothing the hook can see,
    the reader of the close is told a clear is safe if the notes carry the work.
    Every branch of the note is pinned, including each that prints none."""

    def test_the_note_has_one_line_per_state_and_none_where_it_would_be_false(self):
        from lib import standing_block as sb

        agents = ("subagent:porter", "workflow:wf-1", "teammate:ana", "cloud session:s1")
        assert sb.clear_verdict_note(False, ()) == sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING
        assert sb.clear_verdict_note(False, agents) == sb.CLEAR_VERDICT_NOTE_BACKGROUND
        assert sb.clear_verdict_note(False, None) is None  # the host sent no task list
        assert sb.clear_verdict_note(False, ("shell:pytest",)) is None  # a clear's effect is undocumented
        assert sb.clear_verdict_note(False, ("subagent:a", "monitor:logs")) is None  # every task must be an agent
        assert sb.clear_verdict_note(True, ()) is None  # a clear would lose something
        assert sb.clear_verdict_note(None, ()) is None  # the hook could not tell
        assert "background agents" in sb.CLEAR_VERDICT_NOTE_BACKGROUND
        assert "no review or background task is running" in sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING

    @staticmethod
    def _shown(capsys, note: str) -> bool:
        return any(note in m for m in _system_messages(capsys.readouterr().out))

    def test_an_empty_task_list_tells_the_user_nothing_is_running(self, tmp_path, capsys):
        from lib import standing_block as sb

        repo = _repo(tmp_path)
        stop_input = {"last_assistant_message": ASK_DNC_TURN, "background_tasks": []}
        assert _hook.cmd_stop(repo, stop_input) == 0
        assert self._shown(capsys, sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING)

    def test_a_missing_task_list_gets_no_note(self, tmp_path, capsys):
        """No `background_tasks` field: the host could not say what runs, so
        "nothing is running" is not known. The check still records."""
        from lib import standing_block as sb

        repo = _repo(tmp_path)
        assert _stop(repo, ASK_DNC_TURN) == 0
        assert _observed_fact(repo, "clear-verdict")["reason"] == "handed-over-your-turn"
        out = capsys.readouterr().out
        assert sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING not in out and sb.CLEAR_VERDICT_NOTE_BACKGROUND not in out

    def test_background_agents_the_notes_carry_tell_the_user(self, tmp_path, capsys):
        from lib import standing_block as sb

        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text(
            "# notes\ndelegate in ../wt-a: porting the parser, so chunk 3 can land\n")
        stop_input = {
            "last_assistant_message": ASK_DNC_TURN,
            "background_tasks": [{"id": "t1", "type": "subagent", "description": "delegate"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        assert self._shown(capsys, sb.CLEAR_VERDICT_NOTE_BACKGROUND)

    def test_a_background_shell_command_gets_no_note(self, tmp_path, capsys):
        from lib import standing_block as sb

        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text("# notes\nsuite running\n")
        stop_input = {
            "last_assistant_message": ASK_DNC_TURN,
            "background_tasks": [{"id": "t1", "type": "shell", "command": "pytest"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        out = capsys.readouterr().out
        assert sb.CLEAR_VERDICT_NOTE_BACKGROUND not in out and sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING not in out

    def test_a_live_review_gets_no_note(self, tmp_path, capsys):
        """`COMPLETE` beside a live review is recorded, but a clear would lose the
        review, so telling the user a clear is safe would be false."""
        from lib import critic_marker, standing_block as sb

        repo = _repo(tmp_path)
        assert critic_marker.write_marker(repo / ".prawduct")
        stop_input = {"last_assistant_message": _block("COMPLETE", "DO NOT CLEAR"), "background_tasks": []}
        assert _hook.cmd_stop(repo, stop_input) == 0
        out = capsys.readouterr().out
        assert sb.CLEAR_VERDICT_NOTE_BACKGROUND not in out and sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING not in out

    def test_a_coherent_close_gets_no_note(self, tmp_path, capsys):
        from lib import standing_block as sb

        repo = _repo(tmp_path)
        assert _hook.cmd_stop(repo, {"last_assistant_message": SAFE_TURN, "background_tasks": []}) == 0
        out = capsys.readouterr().out
        assert sb.CLEAR_VERDICT_NOTE_NOTHING_RUNNING not in out and sb.CLEAR_VERDICT_NOTE_BACKGROUND not in out


class TestAClearGateRecordsWhyItFired:
    """The clear checks record which check fired and what the hook could see,
    so `stats` can tell a catch from a slip without any turn text. Both
    observe without blocking: a firing is a `stop-observed:` fact, never a
    `stop-gate:` block."""

    def test_clear_verdict_names_the_disposition_it_paired(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, ASK_DNC_TURN) == 0
        assert _stop_facts(repo) == []  # observed, not blocked
        fact = _observed_fact(repo, "clear-verdict")
        assert fact["guard"] == "stop-observed:clear-verdict"
        assert fact["reason"] == "handed-over-your-turn"
        assert fact["observed"] == {
            "work_live": False, "notes_present": False, "session_changed": False,
        }

    def test_complete_is_its_own_reason(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, _block("COMPLETE", "DO NOT CLEAR")) == 0
        assert _observed_fact(repo, "clear-verdict")["reason"] == "handed-over-complete"

    def test_background_work_is_observed_as_live(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        # `COMPLETE`: a `YOUR TURN` beside observed live work is not recorded.
        stop_input = {
            "last_assistant_message": _block("COMPLETE", "DO NOT CLEAR"),
            "background_tasks": [{"id": "t1", "description": "suite"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        assert _observed_fact(repo, "clear-verdict")["observed"]["work_live"] is True

    def test_background_work_the_notes_carry_is_not_live(self, tmp_path, capsys):
        """A clear stops no background agent; once the forward notes say what the
        work is, a clear loses nothing they do not hold, so the hold is no longer
        right and the pair is recorded."""
        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text(
            "# notes\ndelegate in ../wt-a: porting the parser, so chunk 3 can land\n")
        stop_input = {
            "last_assistant_message": ASK_DNC_TURN,
            "background_tasks": [{"id": "t1", "description": "delegate"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        observed = _observed_fact(repo, "clear-verdict")["observed"]
        assert observed["work_live"] is False and observed["notes_present"] is True

    def test_an_unreadable_marker_beside_notes_is_could_not_tell(self, tmp_path, capsys, monkeypatch):
        """A review this hook cannot read may be live, so background work beside
        written notes is not a confident 'not live'."""
        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text("# notes\ndelegate porting the parser\n")

        class Broken:
            def review_active(self, _d):
                raise OSError("marker unreadable")

        monkeypatch.setattr(_hook, "_critic_marker", lambda: Broken())
        stop_input = {
            "last_assistant_message": ASK_DNC_TURN,
            "background_tasks": [{"id": "t1", "description": "delegate"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        assert _observed_fact(repo, "clear-verdict")["observed"]["work_live"] is None

    def test_a_live_review_stays_live_beside_written_notes(self, tmp_path, capsys):
        from lib import critic_marker

        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text("# notes\nreview running\n")
        assert critic_marker.write_marker(repo / ".prawduct")
        assert _stop(repo, _block("COMPLETE", "DO NOT CLEAR")) == 0
        assert _observed_fact(repo, "clear-verdict")["observed"]["work_live"] is True

    def test_a_live_critic_review_is_observed_as_live(self, tmp_path, capsys):
        from lib import critic_marker

        repo = _repo(tmp_path)
        assert critic_marker.write_marker(repo / ".prawduct")
        assert _stop(repo, _block("COMPLETE", "DO NOT CLEAR")) == 0
        assert _observed_fact(repo, "clear-verdict")["observed"]["work_live"] is True

    def test_your_turn_beside_observed_work_is_not_recorded(self, tmp_path, capsys):
        """The hold is right while work a clear would kill runs, so the pair is
        not a firing: recording it would score correct turns as slips."""
        repo = _repo(tmp_path)
        stop_input = {
            "last_assistant_message": ASK_DNC_TURN,
            "background_tasks": [{"id": "t1", "description": "suite"}],
        }
        assert _hook.cmd_stop(repo, stop_input) == 0
        assert _observations(repo) == []

    def test_a_coherent_close_records_no_observation(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, DNC_TURN) == 0
        assert _stop(repo, SAFE_TURN) == 0
        assert _observations(repo) == []

    def test_written_handoff_notes_are_observed(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text("# notes\nwhere I stopped\n")
        assert _stop(repo, SELF_CITING_TURN) == 0
        assert _observed_fact(repo, "clear-reason")["observed"]["notes_present"] is True

    def test_empty_handoff_notes_are_not_notes(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".handoff-notes.md").write_text("  \n")
        assert _stop(repo, SELF_CITING_TURN) == 0
        assert _observed_fact(repo, "clear-reason")["observed"]["notes_present"] is False

    def test_a_session_that_changed_nothing_is_observed_as_unchanged(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, SELF_CITING_TURN) == 0
        assert _observed_fact(repo, "clear-reason")["observed"]["session_changed"] is False

    def test_a_session_that_committed_work_is_observed_as_changed(self, tmp_path, capsys):
        """Committed counts: the span is the session base tree, not porcelain."""
        repo = _repo(tmp_path)
        _commit_code(repo)
        _stop(repo, SELF_CITING_TURN)
        assert _observed_fact(repo, "clear-reason")["observed"]["session_changed"] is True

    def test_clear_reason_names_the_citation_kind_and_never_the_phrase(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, SELF_CITING_TURN) == 0
        assert _stop_facts(repo) == []  # observed, not blocked
        fact = _observed_fact(repo, "clear-reason")
        assert fact["guard"] == "stop-observed:clear-reason"
        assert fact["reason"] == "in-this-message"
        assert "are in this message" not in json.dumps(fact)

    def test_a_self_citing_one_line_close_is_recorded_and_does_not_block(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        turn = "Done.\n\n`YOUR TURN` · `SAFE TO CLEAR` — the questions are in this message."
        assert _stop(repo, turn) == 0
        assert _stop_facts(repo) == []
        assert _observed_fact(repo, "clear-reason")["reason"] == "in-this-message"
        assert "clear-reason" not in capsys.readouterr().err

    def test_a_self_citation_beside_a_blocking_gate_is_recorded_apart(
        self, tmp_path, capsys, monkeypatch
    ):
        """The Critic still blocks; the self-citation rides no block fact."""
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        assert _stop(repo, SELF_CITING_TURN) == 2
        (block,) = _stop_facts(repo)
        assert block["body"]["gate"] == "critic"
        assert block["body"]["co_gates"] == []
        assert _observed_fact(repo, "clear-reason")["reason"] == "in-this-message"

    def test_a_gate_with_no_reason_records_none(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        assert _stop(repo) == 2
        (fact,) = _stop_facts(repo)
        assert "reason" not in fact["body"] and "observed" not in fact["body"]


class TestTheSinkKeepsOnlyMachineShapedDetail:
    """`reason` and `observed` must be machine-shaped. A value that is not is
    dropped and named in `refused_fields`, and the firing still lands: a lost
    count is the worse error, and the dropped value never reaches the store."""

    @pytest.mark.parametrize("reason", ["", "Has Spaces", "x" * 49, "trailing-", 3])
    def test_a_reason_that_is_not_a_slug_is_dropped_and_the_firing_kept(self, tmp_path, reason):
        repo = _repo(tmp_path)
        result = evidence.append_guard_refusal(repo, "g", {}, reason=reason)
        assert result["status"] == "appended"
        assert result["refused_fields"] == ["reason"]
        (fact,) = evidence.facts_of_kind(evidence.read_facts(repo), "guard-refusal")
        assert "reason" not in fact["body"]
        assert fact["body"]["refused_fields"] == ["reason"]

    @pytest.mark.parametrize(
        "observed",
        [
            {"note": "the questions are in this message"},
            {"nested": {"a": True}},
            {"Bad Key": True},
            ["not", "a", "dict"],
        ],
    )
    def test_an_observation_that_could_carry_prose_is_dropped(self, tmp_path, observed):
        repo = _repo(tmp_path)
        result = evidence.append_guard_refusal(repo, "g", {}, reason="spent", observed=observed)
        assert result["status"] == "appended" and result["refused_fields"] == ["observed"]
        (fact,) = evidence.facts_of_kind(evidence.read_facts(repo), "guard-refusal")
        assert "observed" not in fact["body"] and fact["body"]["reason"] == "spent"
        assert "this message" not in json.dumps(fact)

    def test_well_formed_values_land_in_the_body(self, tmp_path):
        repo = _repo(tmp_path)
        result = evidence.append_guard_refusal(
            repo, "g", {"k": 1}, reason="spent",
            observed={"live": True, "count": 2, "mode": "chunk", "seen": None},
        )
        assert result["status"] == "appended" and "refused_fields" not in result
        (fact,) = evidence.facts_of_kind(evidence.read_facts(repo), "guard-refusal")
        assert "refused_fields" not in fact["body"]
        assert fact["body"]["reason"] == "spent"
        assert fact["body"]["observed"] == {"live": True, "count": 2, "mode": "chunk", "seen": None}
        assert fact["body"]["k"] == 1

    def test_a_dropped_detail_on_a_stop_block_says_so_and_keeps_the_count(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        blocker = _hook._GateMessage("x", "g", reason="spent", observed={"Bad Key": True})
        _hook._record_stop_block(repo, [blocker])
        assert "this block was recorded without its observed" in capsys.readouterr().err
        (fact,) = _stop_facts(repo)
        assert fact["body"]["reason"] == "spent"
        assert "observed" not in fact["body"]

    def test_a_well_formed_block_prints_no_dropped_detail_note(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        blocker = _hook._GateMessage("x", "g", reason="spent", observed={"live": True})
        _hook._record_stop_block(repo, [blocker])
        assert "recorded without its" not in capsys.readouterr().err
        (fact,) = _stop_facts(repo)
        assert fact["body"]["observed"] == {"live": True}

    def test_a_well_formed_observation_prints_no_dropped_detail_note(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _stop(repo, SELF_CITING_TURN) == 0
        assert "recorded without its" not in capsys.readouterr().err

    def test_a_dropped_detail_on_an_observation_says_so_and_keeps_the_count(
        self, tmp_path, capsys, monkeypatch
    ):
        repo = _repo(tmp_path)
        monkeypatch.setattr(_hook, "_clear_observations", lambda *a: {"Bad Key": True})
        assert _stop(repo, ASK_DNC_TURN) == 0
        assert "observation was recorded without its observed" in capsys.readouterr().err
        fact = _observed_fact(repo, "clear-verdict")
        assert fact["reason"] == "handed-over-your-turn"
        assert "observed" not in fact


def _one_line(disposition: str, verdict: str, reason: str) -> str:
    return f"Did the work.\n\n`{disposition}` · `{verdict}` — {reason}"


class TestACloseThatPointsIsRecorded:
    """A close whose reason points at the asks by position — "the one ask
    above is for you" — is recorded as ``close-pointer``, under any
    disposition, and never blocks. It records the pointer's kind, never the
    phrase."""

    def test_the_owners_example_is_recorded(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        turn = _one_line("YOUR TURN", "SAFE TO CLEAR", "the one ask above is for you.")
        assert _stop(repo, turn) == 0
        assert _stop_facts(repo) == []  # observed, not blocked
        fact = _observed_fact(repo, "close-pointer")
        assert fact["guard"] == "stop-observed:close-pointer"
        assert fact["reason"] == "points-above"
        assert fact["observed"] == {
            "work_live": False, "notes_present": False, "session_changed": False,
        }
        assert "ask above" not in json.dumps(fact)

    def test_a_running_close_pointing_below_is_recorded(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        turn = _one_line("RUNNING", "DO NOT CLEAR", "the review runs; the asks below need you.")
        assert _stop(repo, turn) == 0
        assert _observed_fact(repo, "close-pointer")["reason"] == "points-below"

    def test_a_sound_close_records_nothing(self, tmp_path, capsys):
        """Control: the same turn shape, with a reason that says what."""
        repo = _repo(tmp_path)
        turn = _one_line("YOUR TURN", "SAFE TO CLEAR", "one decision on the release flag.")
        assert _stop(repo, turn) == 0
        assert _observations(repo) == []


class TestEveryDeclaredReasonIsRecordable:
    """A declared reason the sink would drop is a firing counted as
    unspecified forever, and no single-case test would notice."""

    @pytest.mark.parametrize(
        "reason_text, kind",
        [
            ("the open questions are in this message.", "in-this-message"),
            ("this reply holds the plan.", "message-holds"),
            ("the questions are above.", "above-below"),
        ],
    )
    def test_each_citation_form_records_its_kind(self, tmp_path, capsys, reason_text, kind):
        repo = _repo(tmp_path)
        turn = _block("COMPLETE", "SAFE TO CLEAR").replace("the reason.", reason_text)
        assert _stop(repo, turn) == 0
        assert _observed_fact(repo, "clear-reason")["reason"] == kind

    def test_the_parametrized_kinds_are_every_kind(self):
        from lib import standing_block

        assert set(standing_block.SELF_CITATION_KINDS) == {
            "in-this-message", "message-holds", "above-below"
        }

    def test_every_declared_reason_is_a_slug(self):
        from lib import standing_block

        declared = (
            *standing_block.SELF_CITATION_KINDS,
            *standing_block.CLEAR_VERDICT_REASONS,
            *standing_block.POSITIONAL_POINTER_KINDS,
        )
        assert declared and all(evidence._is_slug(r) for r in declared)

    @pytest.mark.parametrize(
        "reason_text, kind",
        [("the one ask above is for you.", "points-above"), ("see below.", "points-below")],
    )
    def test_each_pointer_kind_records(self, tmp_path, capsys, reason_text, kind):
        repo = _repo(tmp_path)
        assert _stop(repo, _one_line("YOUR TURN", "SAFE TO CLEAR", reason_text)) == 0
        assert _observed_fact(repo, "close-pointer")["reason"] == kind

    def test_the_parametrized_pointer_kinds_are_every_kind(self):
        from lib import standing_block

        assert set(standing_block.POSITIONAL_POINTER_KINDS) == {"points-above", "points-below"}

    def test_the_telemetry_doc_lists_every_declared_reason_in_its_gate_row(self):
        from lib import standing_block

        doc = (_ROOT / "docs" / "governance-telemetry.md").read_text()
        rows = {
            line.split("|")[1].strip(" `"): line
            for line in doc.splitlines()
            if line.startswith(("| `clear-", "| `close-"))
        }
        assert set(rows) == {"clear-verdict", "clear-reason", "close-pointer"}
        for reason in standing_block.CLEAR_VERDICT_REASONS:
            assert f"`{reason}`" in rows["clear-verdict"]
        for kind in standing_block.SELF_CITATION_KINDS:
            assert f"`{kind}`" in rows["clear-reason"]
        # Both directions for the pointer row: the reason cell's slugs are
        # exactly the declared kinds, so neither side can drift alone.
        reason_cell = rows["close-pointer"].split("|")[2]
        named = set(re.findall(r"`(points-[a-z-]+)`", reason_cell))
        assert named == set(standing_block.POSITIONAL_POINTER_KINDS), named


class TestNothingIsRecordedWithoutABlock:
    def test_a_clean_stop_records_nothing(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _commit_code(repo)
        assert _stop(repo, SAFE_TURN) == 0
        assert _stop_facts(repo) == []

    def test_a_deferred_gate_records_nothing(self, tmp_path, capsys, monkeypatch):
        """RUNNING + DO NOT CLEAR defers the Critic gate: it did not block."""
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        assert _stop(repo, DNC_TURN) == 0
        assert _stop_facts(repo) == []


class TestRecordingIsAdvice:
    def test_a_store_failure_keeps_the_block_and_says_so(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)
        monkeypatch.setattr(
            evidence, "append_fact",
            lambda *a, **k: {"status": "error", "reason": "disk full"},
        )
        assert _stop(repo) == 2
        err = capsys.readouterr().err
        assert "NOTE:" in err and "disk full" in err


class TestSessionStartFacts:
    def _starts(self, repo: Path) -> list[dict]:
        return evidence.facts_of_kind(evidence.read_facts(repo), "session-start")

    def test_a_boundary_appends_one(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _hook.cmd_clear(repo, ["--session-start"]) == 0
        assert len(self._starts(repo)) == 1

    def test_a_continuation_appends_none(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        assert _hook.cmd_clear(repo, ["--session-start", "--brief-only"]) == 0
        assert self._starts(repo) == []

    def test_a_session_start_line_does_not_move_the_coverage_fingerprint(self, tmp_path, capsys):
        """Observational: a session boundary must not evict every cached verdict."""
        repo = _repo(tmp_path)
        assert evidence.append_session_start(repo)["status"] == "appended"
        before = evidence.read_facts(repo)["coverage_fingerprint"]
        assert before is not None
        assert evidence.append_session_start(repo)["status"] == "appended"
        assert evidence.read_facts(repo)["coverage_fingerprint"] == before


class TestEdges:
    def test_a_blocker_without_a_gate_id_records_as_unattributed(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _hook._record_stop_block(repo, ["a plain-string blocker"])
        assert [f["body"]["gate"] for f in _stop_facts(repo)] == ["unattributed"]

    def test_an_unexpected_error_while_recording_keeps_the_block(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        _arm_critic(repo, monkeypatch)
        _commit_code(repo)

        def boom(*a, **k):
            raise ValueError("surprise")

        monkeypatch.setattr(evidence, "append_stop_block", boom)
        assert _stop(repo) == 2
        assert "ValueError: surprise" in capsys.readouterr().err

    def test_a_failed_session_start_append_says_so(self, tmp_path, capsys, monkeypatch):
        repo = _repo(tmp_path)
        monkeypatch.setattr(
            evidence, "append_session_start",
            lambda *a, **k: {"status": "error", "reason": "disk full"},
        )
        assert _hook.cmd_clear(repo, ["--session-start"]) == 0
        err = capsys.readouterr().err
        assert "NOTE:" in err and "disk full" in err

    def test_an_unexpected_error_while_recording_a_session_does_not_fail_session_start(
        self, tmp_path, capsys, monkeypatch
    ):
        repo = _repo(tmp_path)

        def boom(*a, **k):
            raise ValueError("surprise")

        monkeypatch.setattr(evidence, "append_session_start", boom)
        assert _hook.cmd_clear(repo, ["--session-start"]) == 0
        assert "ValueError: surprise" in capsys.readouterr().err

    def test_evidence_list_shows_both(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        evidence.append_session_start(repo)
        evidence.append_stop_block(repo, ["critic"])
        assert evidence.evidence_cmd(repo, ["list"]) == 0
        out = capsys.readouterr().out
        assert "session-start" in out
        assert "guard=stop-gate:critic" in out
