"""The Stop hook's reflection gate — what makes it fire, and what it grades.

Two things changed and both are pinned here.

**What makes it fire.** The gate used to ask "is a build plan active, and is
porcelain dirty?" Both were wrong in the same direction. A planless session that
wrote and committed code — the ordinary shape of a bug fix, a sweep, a
one-file change nobody drew a plan for — got an advisory note and ended in
silence, so the sessions least likely to have a plan were the ones whose lesson
was never written down. And porcelain empties the moment you commit, so even a
planned session could satisfy the gate by committing first. It now asks one
question of `gates.session_work_span`: did this session author judgeable code
between its base tree and the working tree, committed work included — history
a pull, merge or branch switch brought in is not its work
(`TestMovesThisSessionDidNotAuthor`).

**What it grades.** The old floor was fifty characters, which graded nothing —
"did the chunk, tests green, shipping it" cleared it, and so did two hundred
characters of the same. It now grades SHAPE
(`gates.reflection_shape`): the text must name what was expected and what was
actual, plus a root cause or its explicit absence. Substring tests, deliberately
the weakest check that can tell the two shapes apart, because anything stronger
grades phrasing rather than whether the work was done.

**The Critic gate reads the same span, pinned in `TestTheCriticGuardReadsTheSpan`.**
Its firing guard and its doc-only carveout moved onto `session_work_span`
together (#304), so a pull-only session leaves both silent.

Fixture shape mirrors `tests/test_learnings_cutover_gate.py`: a real git repo,
`cmd_stop` called in-process, stderr read back.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent / "plugin"

sys.path.insert(0, str(_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from conftest import SHAPED_REFLECTION, TEST_NOW_EPOCH  # noqa: E402 — one home for the shape
from lib import core as lib_core  # noqa: E402
from lib import gates  # noqa: E402
from lib import host as lib_host  # noqa: E402

_hook_loader = importlib.machinery.SourceFileLoader(
    "prawduct_hook_reflection_gate", str(_ROOT / "bin" / "prawduct-hook")
)
_hook_spec = importlib.util.spec_from_loader(
    "prawduct_hook_reflection_gate", _hook_loader
)
_hook = importlib.util.module_from_spec(_hook_spec)
_hook_loader.exec_module(_hook)

#: The blocker's opening word — anchored on, rather than on a paragraph, so a
#: wording fix does not read as a regression.
BLOCKER = "REFLECTION:"

#: The two missing-line phrases the blocker prints, sourced from the module that
#: produces them. Re-typing them here would be a second copy of the contract
#: that could agree with itself while disagreeing with the gate.
MISSING_EXPECTED_VS_ACTUAL = gates._REFLECTION_EXPECTED_VS_ACTUAL
MISSING_ROOT_CAUSE = gates._REFLECTION_ROOT_CAUSE

#: Advisory ids and prawduct-internal requirement ids may not appear in
#: operator-emitted text (same rule, same shapes, as the cutover-gate file).
_ID_SHAPES = (
    re.compile(r"-v\d+-[0-9a-f]{6}\b"),
    re.compile(r"\b[A-Z]{3}-[A-Z0-9]{4}\b"),
)


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    ).stdout.strip()


def _repo(tmp_path: Path) -> Path:
    """A committed repo with no build plan, no reflection and no base marker.

    No build plan on purpose: it is what the gate used to require, so its
    absence is what every "fires anyway" assertion below is about.
    """
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "main")
    (repo / "code.py").write_text("x = 1\n")
    (repo / "notes.md").write_text("notes\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    (repo / ".prawduct").mkdir()
    # The session baseline, as `cmd_clear` records it at session start. Without
    # one, `git_has_session_changes` falls through to `git_has_changes`, which
    # does no metadata filtering — so the fixture's own `.prawduct/` scratch
    # would read as session work and the Critic gate would fire on it. That is
    # pre-existing fallback behaviour, not this gate's, and a fixture that trips
    # it is measuring the fallback rather than the subject.
    (repo / ".prawduct" / ".session-git-baseline").write_text(
        subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=str(repo), capture_output=True, text=True, check=True,
        ).stdout
    )
    return repo


def _mark_base(repo: Path) -> str:
    """Record `HEAD^{tree}` as `.session-base-tree`, the way `cmd_clear` does at
    session start. Called BEFORE the work, so the marker is the session's
    "before" and anything committed after it is inside the span."""
    tree = _git(repo, "rev-parse", "HEAD^{tree}")
    (repo / ".prawduct" / ".session-base-tree").write_text(tree)
    return tree


def _commit_code(repo: Path) -> None:
    (repo / "code.py").write_text("x = 2\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c2")


def _commit_doc(repo: Path) -> None:
    (repo / "notes.md").write_text("notes, revised\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c2")


def _reflect(repo: Path, text: str) -> None:
    (repo / ".prawduct" / ".session-reflected").write_text(text)


def _stop(repo: Path, capsys) -> tuple[int, str]:
    rc = _hook.cmd_stop(repo, {})
    return rc, capsys.readouterr().err


# ---------------------------------------------------------------------------
# The widening: a planless, committed session
# ---------------------------------------------------------------------------


class TestTheGateFiresOnCommittedPlanlessWork:
    def test_committed_code_with_no_plan_and_no_reflection_blocks(
        self, tmp_path, capsys
    ):
        """The target case (#685). Nothing here is uncommitted and nothing is
        planned, which is exactly why the old gate said nothing."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err

    def test_the_blocker_names_both_missing_lines(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        _, err = _stop(repo, capsys)
        assert MISSING_EXPECTED_VS_ACTUAL in err
        assert MISSING_ROOT_CAUSE in err

    def test_a_shaped_reflection_passes(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        _reflect(repo, SHAPED_REFLECTION)
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err

    def test_two_hundred_shapeless_characters_still_block(self, tmp_path, capsys):
        """The floor this replaced: length was never evidence. This text is four
        times the old floor and says nothing the gate asked for."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        filler = "Worked on the chunk today and it went fine, shipping it now. " * 4
        assert len(filler) > 200
        _reflect(repo, filler)
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err

    def test_an_untracked_new_file_is_inside_the_span(self, tmp_path, capsys):
        """`git diff <base-tree>` cannot see a file that is in no tree, so the
        span reads the porcelain `??` lines too. Without that, a session whose
        whole output is a brand-new module ends silent."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        (repo / "brand_new.py").write_text("y = 1\n")
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err


class _Session:
    """A session whose start is pinned on the clock, so the reflog can tell
    history made before it from moves made during it.

    The span bounds its reflog walk by `.session-start`, and git stamps both
    reflog entries and commits with the committer date. Fixture history is
    written at the suite's clock; the session's start and every git move it makes
    sit minutes later, so no fixture step can land in the session's first
    second and be read as the session's own.
    """

    def __init__(self, repo: Path, started: "int | None" = None):
        self.repo = repo
        self.started = TEST_NOW_EPOCH + 600 if started is None else started
        _mark_base(repo)
        (repo / ".prawduct" / ".session-start").write_text(
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.started))
        )

    def git(self, *args: str) -> str:
        return self.git_at(60, *args)

    def git_at(self, offset: int, *args: str) -> str:
        """``git`` with the clock at ``offset`` seconds after the session start."""
        env = dict(os.environ, GIT_COMMITTER_DATE=f"@{self.started + offset} +0000")
        return subprocess.run(
            ["git", *args],
            cwd=str(self.repo), capture_output=True, text=True, timeout=15,
            check=True, env=env,
        ).stdout.strip()


def _their_branch(repo: Path, path: str = "theirs.py") -> None:
    """Someone else's commit on `other`, made before the session; `main` checked
    back out. `add <path>`, not `add -A`: `-A` would stage the untracked
    `.prawduct/` too, and checking `main` back out would then delete the
    session state the fixture is about to write."""
    _git(repo, "checkout", "-q", "-b", "other")
    (repo / path).write_text("their_work = 1\n")
    _git(repo, "add", path)
    _git(repo, "commit", "-q", "-m", "someone else's commit")
    _git(repo, "checkout", "-q", "main")


def _delegate_commits(
    s: "_Session", tmp_path: Path, branch: str = "agent", path: str = "delegate.py"
) -> None:
    """A commit on `branch` made during the session in another worktree — a
    worktree agent's, or a concurrent session's — so it is in that worktree's
    reflog, not this one's."""
    agent = tmp_path / f"{branch}-wt"
    s.git("worktree", "add", "-q", "-b", branch, str(agent))
    (agent / path).write_text("by_the_agent = 1\n")
    env = dict(os.environ, GIT_COMMITTER_DATE=f"@{s.started + 30} +0000")
    for args in (["add", path], ["commit", "-q", "-m", "delegate's work"]):
        subprocess.run(
            ["git", *args],
            cwd=str(agent), check=True, capture_output=True, env=env,
        )


class TestMovesThisSessionDidNotAuthor:
    """Moves that bring in history this session did not write are not its work.

    The span used to be base tree → working tree with no authorship test, so a
    pull, merge or branch switch mid-session fired the reflection gate — and,
    under an active plan, the Critic gate — on files nobody in the session
    touched. That was a recorded assumption, priced at "asking git who wrote
    each hunk on every turn". HEAD's reflog answers it far more cheaply: it
    records why HEAD moved. These cases were the documented false fire and are
    now silent; the ones below them keep the session's own commits firing.
    """

    def test_a_no_ff_merge_of_their_branch_is_silent(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("merge", "-q", "--no-ff", "-m", "merge other", "other")

        span = gates.session_work_span(repo)
        assert span["source"] == "base-tree"
        assert "theirs.py" not in span["changed"]
        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert BLOCKER not in err

    def test_a_fast_forward_pull_is_silent(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("pull", "-q", "--no-rebase", ".", "other")
        assert (repo / "theirs.py").is_file()
        assert gates.session_work_span(repo)["changed"] == []

    def test_switching_to_their_branch_is_silent(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("checkout", "-q", "other")
        assert gates.session_work_span(repo)["changed"] == []

    def test_a_hard_reset_onto_their_commit_is_silent(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("reset", "-q", "--hard", "other")
        assert gates.session_work_span(repo)["changed"] == []

    def test_a_session_commit_still_fires_beside_a_pull(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        (repo / "code.py").write_text("x = 2\n")
        s.git("commit", "-q", "-am", "mine")
        s.git("pull", "-q", "--no-rebase", "--no-edit", ".", "other")

        span = gates.session_work_span(repo)
        assert span["changed"] == ["code.py"]
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err

    def test_a_rebased_session_commit_still_fires(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        (repo / "code.py").write_text("x = 2\n")
        s.git("commit", "-q", "-am", "mine")
        s.git("rebase", "-q", "other")
        assert gates.session_work_span(repo)["changed"] == ["code.py"]

    def test_a_hand_concluded_merge_counts_only_what_it_resolved(self, tmp_path):
        repo = _repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "other")
        (repo / "code.py").write_text("x = 'theirs'\n")
        (repo / "theirs.py").write_text("their_work = 1\n")
        _git(repo, "add", "code.py", "theirs.py")
        _git(repo, "commit", "-q", "-m", "their conflicting commit")
        _git(repo, "checkout", "-q", "main")
        (repo / "code.py").write_text("x = 'ours'\n")
        _git(repo, "commit", "-q", "-am", "our side, before the session")

        s = _Session(repo)
        # The identity matters even though a conflicted merge commits nothing:
        # git checks it before merging, so without one (a runner with no global
        # config) the merge refuses outright and there is nothing to conclude.
        merge = subprocess.run(
            ["git", "merge", "-q", "other"],
            cwd=str(repo), capture_output=True,
        )
        assert merge.returncode != 0, "fixture must conflict"
        assert (repo / ".git" / "MERGE_HEAD").is_file(), merge.stderr
        (repo / "code.py").write_text("x = 'resolved'\n")
        s.git("add", "code.py")
        s.git("commit", "-q", "--no-edit")

        assert gates.session_work_span(repo)["changed"] == ["code.py"]

    def test_a_delegate_branch_merged_back_still_fires(self, tmp_path, capsys):
        """A worktree agent commits on its own branch — in its own worktree's
        reflog, not this one's — and the coordinator merges it back. That work
        was made during the session, so the merge does not launder it."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        _delegate_commits(s, tmp_path)
        # Only the merge is in this checkout's reflog; the agent's commit is
        # in its worktree's, which this session never reads.
        assert "delegate's work" not in s.git("reflog", "show", "--format=%gs", "HEAD")
        s.git("merge", "-q", "--no-ff", "-m", "merge agent", "agent")

        assert gates.session_work_span(repo)["changed"] == ["delegate.py"]
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err

    def test_a_fast_forwarded_delegate_branch_still_fires(self, tmp_path):
        repo = _repo(tmp_path)
        s = _Session(repo)
        _delegate_commits(s, tmp_path)
        s.git("merge", "-q", "--ff-only", "agent")
        assert gates.session_work_span(repo)["changed"] == ["delegate.py"]

    def test_history_pulled_in_from_during_the_session_still_counts(self, tmp_path):
        """The rule is by age, not by who: a commit someone else made after the
        session started is not excluded here. That keeps a delegate's work in;
        a concurrent session's commits are told apart only from the session's
        own transcript (`TestAnotherSessionInThisCheckout`)."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        _delegate_commits(s, tmp_path, branch="other", path="theirs.py")
        s.git("pull", "-q", "--no-rebase", ".", "other")
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_no_session_start_keeps_the_whole_span(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        (repo / ".prawduct" / ".session-start").unlink()
        s.git("merge", "-q", "--no-ff", "-m", "merge other", "other")
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_a_reflog_that_does_not_reach_the_session_start_keeps_the_whole_span(
        self, tmp_path
    ):
        """A reflog that begins after the session started (expired, or the
        repo is younger than the marker) cannot vouch that nothing before its
        first entry was the session's."""
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        # What `git reflog expire --expire=all --all` leaves, without an option that reads the time now.
        for log in (repo / ".git" / "logs").rglob("*"):
            if log.is_file():
                log.write_text("")
        s.git("merge", "-q", "--no-ff", "-m", "merge other", "other")
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_uncommitted_work_on_their_branch_still_fires(self, tmp_path):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("checkout", "-q", "other")
        (repo / "theirs.py").write_text("edited in session\n")
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_an_unrecognised_reflog_subject_keeps_the_whole_span(self, tmp_path):
        """git's reflog wording is not a contract. A move the classifier cannot
        name gives up on authorship and answers the base-tree span."""
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("update-ref", "-m", "frobnicate: something new", "HEAD", "other")
        s.git("reset", "-q", "--hard")
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_a_failing_reflog_keeps_the_whole_span(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("merge", "-q", "--no-ff", "-m", "merge other", "other")
        real = gates.evidence.run_git

        def _no_reflog(project_dir, *args, **kwargs):
            if args and args[0] == "reflog":
                return 1, "", "simulated failure"
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(gates.evidence, "run_git", _no_reflog)
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]

    def test_no_reflog_read_while_heads_tree_is_unmoved(self, tmp_path, monkeypatch):
        """The Stop path runs every turn: a session that has not moved HEAD's
        tree pays one `rev-parse` and never walks the reflog."""
        repo = _repo(tmp_path)
        _Session(repo)
        (repo / "code.py").write_text("x = 2\n")
        calls: list[str] = []
        real = gates.evidence.run_git

        def _recording(project_dir, *args, **kwargs):
            calls.append(args[0] if args else "")
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(gates.evidence, "run_git", _recording)
        assert gates.session_work_span(repo)["changed"] == ["code.py"]
        assert "rev-parse" in calls, "the guard must have been reached"
        assert "reflog" not in calls and "diff-tree" not in calls


def _iso(epoch: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(epoch))


def _transcripts(
    tmp_path: Path,
    s: "_Session",
    windows: "list[tuple[int, int | None]]",
    *,
    background: bool = False,
    concurrent: bool = True,
    covered_from: int = 1,
    extra: "list[dict] | None" = None,
) -> str:
    """This session's host transcript, in the shape Claude Code writes it, with
    one tool call per ``(start, end)`` offset from the session start (``end``
    ``None`` for a call with no result yet), and a second session's transcript
    beside it, last written mid-session when ``concurrent`` and an hour before
    the session otherwise. ``extra`` records (:func:`_edit_call`,
    :func:`_bang_command`) are merged in by timestamp. Returns the path
    the Stop payload carries as ``transcript_path``."""
    folder = tmp_path / "host-projects" / "-repo"
    folder.mkdir(parents=True, exist_ok=True)
    records = [
        {"type": "user", "timestamp": _iso(s.started + covered_from),
         "message": {"role": "user", "content": "look around"}},
    ]
    for n, (start, end) in enumerate(windows):
        call = {"type": "tool_use", "id": f"toolu_{n}", "name": "Bash",
                "input": {"command": "git status"}}
        if background:
            call["input"]["run_in_background"] = True
        records.append({"type": "assistant", "timestamp": _iso(s.started + start),
                        "message": {"role": "assistant", "content": [call]}})
        if end is not None:
            records.append({"type": "user", "timestamp": _iso(s.started + end),
                            "message": {"role": "user", "content": [
                                {"type": "tool_result", "tool_use_id": f"toolu_{n}",
                                 "content": "ok"}]}})
    if extra:
        # A stable sort keeps a use before its result when both share a second.
        records = sorted(records + extra, key=lambda r: r["timestamp"])
    ours = folder / "ours-session.jsonl"
    ours.write_text("".join(json.dumps(r) + "\n" for r in records))
    # Another session's transcript is always there; whether it was written
    # since this session started is what `concurrent` varies, so the age test
    # is what decides, not the file's mere presence.
    theirs = folder / "their-session.jsonl"
    theirs.write_text(json.dumps({"type": "user", "timestamp": _iso(s.started)}) + "\n")
    written = s.started + 400 if concurrent else s.started - 3600
    os.utime(theirs, (written, written))
    return str(ours)


def _edit_call(s: "_Session", at: int, path: Path, name: str = "Edit") -> "list[dict]":
    """An Edit/Write tool call on ``path`` at ``at`` seconds into the session,
    shaped as Claude Code records it: the ``tool_use`` input names the absolute
    ``file_path`` (``notebook_path`` for NotebookEdit), read off this machine's
    transcripts (2026-11-15: 15k Edit and 4k Write calls, all absolute)."""
    key = "notebook_path" if name == "NotebookEdit" else "file_path"
    call_id = f"toolu_edit_{name}_{at}"
    return [
        {"type": "assistant", "timestamp": _iso(s.started + at),
         "message": {"role": "assistant", "content": [
             {"type": "tool_use", "id": call_id, "name": name,
              "input": {key: str(path), "old_string": "x = 1", "new_string": "x = 2"}}]}},
        {"type": "user", "timestamp": _iso(s.started + at + 1),
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": call_id, "content": "ok"}]}},
    ]


def _bang_command(s: "_Session", start: int, end: "int | None", command: str) -> "list[dict]":
    """A command the user ran with Claude Code's ``!`` bash mode. It is not a
    tool call: the transcript records the input as a user message whose content
    is the string ``<bash-input>…</bash-input>``, stamped when it was entered,
    and the output as a later user message starting ``<bash-stdout>``, stamped
    when the command finished (read off this machine's transcripts: a 62-second
    ``afplay`` loop's two stamps are 62 s apart)."""
    records = [{"type": "user", "timestamp": _iso(s.started + start),
                "message": {"role": "user",
                            "content": f"<bash-input>{command}</bash-input>"}}]
    if end is not None:
        records.append({"type": "user", "timestamp": _iso(s.started + end),
                        "message": {"role": "user",
                                    "content": "<bash-stdout>ok</bash-stdout><bash-stderr></bash-stderr>"}})
    return records


def _their_session_commits(s: "_Session", at: int = 300) -> None:
    """#1071's repro: another session in THIS checkout switches branch and
    commits, mid-session, while this session is between tool calls."""
    s.git_at(at, "checkout", "-q", "-b", "their-fix")
    (s.repo / "theirs.py").write_text("their_work = 1\n")
    s.git_at(at, "add", "theirs.py")
    s.git_at(at, "commit", "-q", "-m", "their session's commit")


class TestAnotherSessionInThisCheckout:
    """#1071: a second session committing in the same checkout lands inside
    this session's span, and the reflog cannot tell the two apart: both are
    `commit:` moves of one HEAD. This session's own record of when it acted
    can. A commit made while another session was writing in this checkout, at
    a moment this session had no tool call running, was not made by it.

    The narrowing needs positive evidence on both counts (another session's
    transcript written since this one started, and this session's transcript
    read in full and covering the moment), so every case it cannot settle
    keeps the commit counted."""

    def test_their_commits_are_not_this_sessions_work(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20), (500, 510)])
        _their_session_commits(s)

        assert gates.session_work_span(repo, transcript_path=transcript)["changed"] == []
        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        err = capsys.readouterr().err
        assert rc == 0, err
        assert BLOCKER not in err

    def test_without_the_payload_their_commits_still_count(self, tmp_path, capsys):
        """The control: the same checkout read with no transcript is the span
        #1071 reported, so the narrowing above is the payload's doing."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        assert gates.session_work_span(repo)["changed"] == ["theirs.py"]
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err

    def test_this_sessions_own_commit_still_fires_beside_theirs(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(50, 70)])
        (repo / "code.py").write_text("x = 2\n")
        s.git("commit", "-q", "-am", "mine")  # at +60, inside the call
        _their_session_commits(s)

        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["code.py"]
        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        err = capsys.readouterr().err
        assert rc == 2
        assert BLOCKER in err

    def test_a_delegate_merged_back_still_fires_beside_theirs(self, tmp_path):
        """A worktree agent's commit is made during the call that ran it, and
        the merge back during this session's own command."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(20, 45), (55, 65)])
        _delegate_commits(s, tmp_path)  # committed at +30
        s.git("merge", "-q", "--no-ff", "-m", "merge agent", "agent")  # at +60
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["delegate.py"]

    def test_with_no_other_session_writing_their_commits_count(self, tmp_path):
        """No second transcript written since the session began: nothing says
        anyone else was here, so the commit stays this session's."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)], concurrent=False)
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_a_background_call_keeps_their_commits(self, tmp_path):
        """A background command can commit long after its call returned, so it
        covers everything after it started."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)], background=True)
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_a_call_with_no_result_keeps_their_commits(self, tmp_path):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, None)])
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_a_commit_before_the_transcript_begins_still_counts(self, tmp_path):
        """A transcript that starts after the commit (a resumed session in a
        fresh file) says nothing about who made it."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(450, 460)], covered_from=400)
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_an_unreadable_transcript_keeps_their_commits(self, tmp_path):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        Path(transcript).write_text('not json\n{"type": "user"}\n')
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_a_broken_line_before_the_last_keeps_their_commits(self, tmp_path):
        """Only the final line can be mid-write. A broken one earlier may have
        held a tool call, and losing it would read as an idle moment."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = Path(_transcripts(tmp_path, s, [(10, 20)]))
        lines = transcript.read_text().splitlines(keepends=True)
        transcript.write_text(lines[0] + '{"type": "assistant", "timest\n' + "".join(lines[1:]))
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=str(transcript))
        assert span["changed"] == ["theirs.py"]

    def test_a_half_written_last_line_still_narrows(self, tmp_path):
        """The control for the case above: the host may be mid-append."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = Path(_transcripts(tmp_path, s, [(10, 20)]))
        with transcript.open("a") as fh:
            fh.write('{"type": "assistant", "timest')
        _their_session_commits(s)
        assert gates.session_work_span(repo, transcript_path=str(transcript))["changed"] == []

    def test_a_missing_transcript_keeps_their_commits(self, tmp_path):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        Path(transcript).unlink()
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]

    def test_the_transcript_is_not_read_when_no_other_session_wrote(
        self, tmp_path, monkeypatch
    ):
        """The cost: this runs every Stop. With no sibling transcript newer than
        the session start, one directory listing is the whole price."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)], concurrent=False)
        _their_session_commits(s)

        def _forbidden(*_a, **_k):  # pragma: no cover - must not run
            raise AssertionError("the transcript must not be read")

        monkeypatch.setattr(lib_host, "session_tool_activity", _forbidden)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]


class TestADropAsksWhoAuthoredTheWork:
    """The Critic's R-6 on #1071's narrowing: the transcript says who RAN
    ``git commit``, the gates ask who AUTHORED the change. The user commits the
    session's work from a terminal between turns, or with ``!git commit``; no
    tool call is open, and the paths left the span, disarming the reflection
    and Critic gates in silence. A commit is now kept when any of its paths is
    one this session's Edit/Write calls targeted, and a commit made while a
    ``!`` command ran is the session's own. Whatever is still dropped is
    carried on the span and named at Stop, so a wrong drop can be seen."""

    @pytest.mark.parametrize("tool", ["Edit", "Write", "MultiEdit", "NotebookEdit"])
    def test_a_terminal_commit_of_a_file_this_session_edited_still_counts(
        self, tmp_path, capsys, tool
    ):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_edit_call(s, 100, repo / "code.py", tool)
        )
        (repo / "code.py").write_text("x = 2\n")
        s.git_at(200, "commit", "-q", "-am", "committed from a terminal")  # idle
        _their_session_commits(s)

        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["code.py"]
        assert [d["paths"] for d in span["dropped"]] == [["theirs.py"]]
        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        err = capsys.readouterr().err
        assert rc == 2
        assert BLOCKER in err

    def test_an_edit_in_another_checkout_rescues_nothing(self, tmp_path):
        """The edited path is matched as a path in THIS checkout: the same name
        edited somewhere else is not this checkout's file."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_edit_call(s, 100, elsewhere / "theirs.py")
        )
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []

    def test_an_edit_through_a_symlinked_path_still_rescues(self, tmp_path):
        """macOS hands out ``/tmp`` and ``/private/tmp`` for one directory, so
        the edited path and the checkout are compared resolved."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        alias = tmp_path / "alias"
        alias.symlink_to(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_edit_call(s, 100, alias / "code.py")
        )
        (repo / "code.py").write_text("x = 2\n")
        s.git_at(200, "commit", "-q", "-am", "committed from a terminal")
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["code.py"]

    def test_a_bang_mode_commit_stays_counted(self, tmp_path, capsys):
        """``!git commit`` runs no tool call; the transcript stamps its input
        when it was entered and its output when it ended."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)],
            extra=_bang_command(s, 295, 305, "git commit -am fix"),
        )
        (repo / "code.py").write_text("x = 2\n")
        s.git_at(300, "commit", "-q", "-am", "fix")
        _their_session_commits(s, at=400)

        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["code.py"]
        assert [d["paths"] for d in span["dropped"]] == [["theirs.py"]]
        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        assert rc == 2
        assert BLOCKER in capsys.readouterr().err

    def test_a_bang_command_that_ended_before_the_commit_covers_nothing(self, tmp_path):
        """The control for the case above: the ``!`` window is when the command
        ran, not the rest of the session."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_bang_command(s, 250, 260, "git status"),
        )
        (repo / "code.py").write_text("x = 2\n")
        s.git_at(300, "commit", "-q", "-am", "someone else's")
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []
        assert [d["paths"] for d in span["dropped"]] == [["code.py"]]

    def test_a_bang_command_with_no_output_yet_keeps_what_follows(self, tmp_path):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_bang_command(s, 250, None, "make release"),
        )
        _their_session_commits(s)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["theirs.py"]
        assert span["dropped"] == []

    def test_a_foreign_commit_is_dropped_and_named(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        sha = _git(repo, "rev-parse", "HEAD")

        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []
        assert len(span["dropped"]) == 1
        dropped = span["dropped"][0]
        assert dropped["sha"] == sha
        assert dropped["paths"] == ["theirs.py"]
        assert "another session" in dropped["why"]

        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        err = capsys.readouterr().err
        assert rc == 0, err
        notes = [line for line in err.splitlines() if sha[:12] in line]
        assert len(notes) == 1, err
        assert "theirs.py" in notes[0]

    def test_nothing_dropped_names_nothing(self, tmp_path, capsys):
        """The control: the same commit read without the payload is counted,
        the span carries an empty trace, and Stop prints no drop note."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        sha = _git(repo, "rev-parse", "HEAD")
        assert gates.session_work_span(repo)["dropped"] == []
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert sha[:12] not in err

    def test_a_degraded_span_still_carries_an_empty_trace(self, tmp_path):
        repo = _repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        span = gates.session_work_span(repo)
        assert span["source"] == "porcelain"
        assert span["dropped"] == []


def _tool_call(s: "_Session", start: int, end: int, name: str, args: dict) -> "list[dict]":
    """One finished tool call of ``name`` from ``start`` to ``end`` seconds into
    the session."""
    call_id = f"toolu_{name}_{start}"
    return [
        {"type": "assistant", "timestamp": _iso(s.started + start),
         "message": {"role": "assistant", "content": [
             {"type": "tool_use", "id": call_id, "name": name, "input": args}]}},
        {"type": "user", "timestamp": _iso(s.started + end),
         "message": {"role": "user", "content": [
             {"type": "tool_result", "tool_use_id": call_id, "content": "ok"}]}},
    ]


def _write_at(s: "_Session", path: Path, text: str, at: int) -> None:
    """``path`` written with its modification time ``at`` seconds into the
    session: what a write during the session would leave.

    The session sits on the suite's clock (:class:`_Session`), far behind the
    real one, so a write left undated lands after every call and every commit
    the fixture makes. A write after a commit cannot be its author, so an
    undated write never claims a commit for this session; a test that means a
    write to count dates it here. Its inode change time cannot be dated and
    always reads as after the session, which is why the rename test places its
    session on the real clock instead."""
    path.write_text(text)
    os.utime(path, (s.started + at, s.started + at))


def _drop_observations(repo: Path, read_facts=None) -> "list[dict]":
    """The recorded drops, read through ``read_facts`` when given — a test
    counting calls to a patched reader passes the real one."""
    from lib import evidence  # noqa: PLC0415

    guard = evidence.STOP_OBSERVED_PREFIX + gates.DROPPED_COMMIT_CHECK
    read = (read_facts or evidence.read_facts)(repo)
    return [
        f for f in evidence.facts_of_kind(read, "guard-refusal")
        if f["body"].get("guard") == guard
    ]


class TestAFileThisSessionWroteByAnyMeans:
    """#1184: authorship was read only off the Edit-family tools, so a file this
    session wrote with Bash (``sed -i``, a heredoc, codegen) or through a
    delegate subagent, committed from a terminal while another session wrote
    here, left the span and disarmed the reflection and Critic gates. A file's
    last write is on disk: a commit is now also kept when one of its files was
    last written (modified, or its inode changed: a rename) while this session
    had a tool call or ``!`` command running. A file written while this session
    ran nothing is still not its own, so #1071's protection holds for a
    session that sat idle while the other one worked."""

    @pytest.mark.parametrize("writer", [
        ("Bash", {"command": "sed -i '' 's/1/2/' code.py"}),
        ("Agent", {"description": "delegate", "prompt": "fix code.py"}),
    ], ids=["bash", "delegate"])
    def test_a_terminal_commit_of_a_file_written_during_a_call_still_counts(
        self, tmp_path, capsys, writer
    ):
        name, args = writer
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)], extra=_tool_call(s, 100, 160, name, args)
        )
        _write_at(s, repo / "code.py", "x = 2\n", 130)  # inside the call
        s.git_at(200, "commit", "-q", "-am", "committed from a terminal")  # idle
        _their_session_commits(s)

        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == ["code.py"]
        assert [d["paths"] for d in span["dropped"]] == [["theirs.py"]]
        rc = _hook.cmd_stop(repo, {"transcript_path": transcript})
        err = capsys.readouterr().err
        assert rc == 2
        assert BLOCKER in err

    def test_an_undated_write_never_claims_a_commit(self, tmp_path):
        """What `_write_at` says of a write left on the real clock: inside a call by the
        transcript's reckoning or not, it lands after the commit, so it is not the commit's
        author. The dated write of the same file inside the call is the bash case above."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        # A call still running when the transcript ends, so the real write moment is inside
        # it by the transcript's reckoning: only the write's being after the commit is left
        # to keep it from claiming the commit.
        transcript = _transcripts(tmp_path, s, [(10, 20), (300, None)])
        (repo / "code.py").write_text("x = 2\n")
        assert (repo / "code.py").stat().st_mtime > s.started + 3600, "precondition: real clock"
        s.git_at(200, "commit", "-q", "-am", "committed from a terminal")
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []
        assert [d["paths"] for d in span["dropped"]] == [["code.py"]]

    def test_a_file_written_while_this_session_was_idle_is_still_dropped(self, tmp_path):
        """The control, and #1071's protection: the same terminal commit of a
        file last written between this session's calls is the other one's."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)],
            extra=_tool_call(s, 100, 160, "Bash", {"command": "pytest"}),
        )
        _write_at(s, repo / "code.py", "x = 2\n", 180)  # after the call ended
        s.git_at(200, "commit", "-q", "-am", "their terminal commit")
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []
        assert [d["paths"] for d in span["dropped"]] == [["code.py"]]

    def test_a_write_after_their_commit_does_not_make_it_this_sessions(self, tmp_path):
        """The Critic's finding on #1184's first cut: the file's time is its
        LAST write, so this session rewriting another session's committed file
        later — a checkout, a stash pop, a formatter, ``cp`` over it — moved
        that time into one of its calls and kept the other session's idle
        commit, which is #1071's error again. A write after a commit cannot be
        what the commit recorded, so it is not read as the commit's author."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(
            tmp_path, s, [(10, 20)],
            extra=_tool_call(s, 500, 560, "Bash", {"command": "git stash pop"}),
        )
        _their_session_commits(s)  # idle, at 300
        # The same bytes, rewritten inside this session's call: no diff against
        # HEAD, so only the write's time could claim the commit.
        _write_at(s, repo / "theirs.py", "their_work = 1\n", 530)
        span = gates.session_work_span(repo, transcript_path=transcript)
        assert span["changed"] == []
        assert [d["paths"] for d in span["dropped"]] == [["theirs.py"]]

    @pytest.mark.skipif(os.name == "nt", reason="st_ctime is creation time on Windows")
    @pytest.mark.uncacheable("its subject is an inode change time, which only the OS's real clock sets")
    def test_a_rename_counts_by_its_inode_change(self, tmp_path):
        """``mv`` keeps a file's modification time, so a renamed file is read
        by when its inode last changed. The rename runs on the real clock, so
        the session around it is placed there too."""
        repo = _repo(tmp_path)
        s = _Session(repo, started=int(time.time()) + 600)
        old = repo / "code.py"
        idle = s.started - 700  # before the transcript begins: says nothing
        os.utime(old, (idle, idle))
        # The real clock is ~600 s before the session start.
        transcript = _transcripts(
            tmp_path, s, [(-620, -500)], covered_from=-630,
        )
        os.rename(old, repo / "renamed.py")
        s.git_at(200, "rm", "-q", "--cached", "code.py")
        s.git_at(200, "add", "renamed.py")
        s.git_at(200, "commit", "-q", "-m", "git mv from a terminal")
        span = gates.session_work_span(repo, transcript_path=transcript)
        # `git diff` reports a rename by its new name only.
        assert span["changed"] == ["renamed.py"]
        assert span["dropped"] == []

    def test_each_drop_is_recorded_once_as_a_stop_observation(self, tmp_path, capsys):
        """R-6: the drop's only trace was a stderr line at exit 0, which nobody
        reads. Each dropped commit is now a stop observation in the evidence
        store (``prawduct-hook stats``), once per session however many Stops
        see it."""
        from lib import evidence, stats  # noqa: PLC0415

        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        sha = _git(repo, "rev-parse", "HEAD")

        for _ in range(2):
            assert _hook.cmd_stop(repo, {"transcript_path": transcript}) == 0
        capsys.readouterr()
        recorded = _drop_observations(repo)
        assert len(recorded) == 1, recorded
        body = recorded[0]["body"]
        assert body["reason"] == gates.DROPPED_COMMIT_REASON
        assert body["observed"] == {"commit": sha, "files": 1}
        report = stats.aggregate(evidence.read_facts(repo)["facts"])
        assert any(
            v["stop_observations"]["by_gate"].get(gates.DROPPED_COMMIT_CHECK) == 1
            for v in report.values()
        ), report

    @pytest.mark.parametrize("result, expected", [
        ({"status": "error", "reason": "store locked"}, "was not recorded (store locked)"),
        ({"status": "appended", "refused_fields": ["observed"]}, "without its observed"),
        ({"status": "appended"}, None),
        ({"status": "duplicate", "id": "x"}, None),
    ], ids=["failed", "refused", "appended", "duplicate"])
    def test_a_record_that_did_not_land_says_so(self, tmp_path, monkeypatch, result, expected):
        """Advice fails soft, never silent: each record that did not land is
        one line naming its commit, and a duplicate is a success."""
        from lib import evidence  # noqa: PLC0415

        monkeypatch.setattr(evidence, "append_stop_observation", lambda *a, **k: result)
        notes = gates.record_dropped_commits(
            _repo(tmp_path), [{"sha": "ab" * 20, "paths": ["theirs.py"], "why": "x"}],
            session="/host/ours-session.jsonl",
        )
        if expected is None:
            assert notes == []
        else:
            assert len(notes) == 1 and "abababababab" in notes[0] and expected in notes[0]

    def test_the_store_is_read_once_per_stop(self, tmp_path, monkeypatch):
        """The Critic's cost finding: the dedupe probe read the whole clone-wide
        evidence store once per dropped commit, at every Stop the commits stay
        in the span. One read now serves every commit's probe."""
        from lib import evidence  # noqa: PLC0415

        repo = _repo(tmp_path)
        reads = {"n": 0}
        real = evidence.read_facts

        def _counting(project_dir):
            reads["n"] += 1
            return real(project_dir)

        monkeypatch.setattr(evidence, "read_facts", _counting)
        dropped = [{"sha": c * 40, "paths": ["theirs.py"], "why": "x"} for c in "abc"]
        for _ in range(2):  # the second Stop finds all three already recorded
            assert gates.record_dropped_commits(
                repo, dropped, session="/host/ours-session.jsonl"
            ) == []
        assert reads["n"] == 2, reads
        assert len(_drop_observations(repo, real)) == 3

    def test_an_unreadable_store_names_each_commit_and_raises_nothing(
        self, tmp_path, monkeypatch
    ):
        """The one read failing leaves each append to probe the store itself;
        when that fails too, every commit is named and the Stop goes on."""
        from lib import evidence  # noqa: PLC0415

        def _broken(_project_dir):
            raise OSError("store unreadable")

        monkeypatch.setattr(evidence, "read_facts", _broken)
        dropped = [{"sha": c * 40, "paths": ["theirs.py"], "why": "x"} for c in "ab"]
        notes = gates.record_dropped_commits(
            _repo(tmp_path), dropped, session="/host/ours-session.jsonl"
        )
        assert [n[n.index(" for ") + 5:][:12] for n in notes] == ["a" * 12, "b" * 12]
        assert all("store unreadable" in n for n in notes), notes

    def test_an_error_read_is_not_handed_down_as_an_empty_store(self, tmp_path, monkeypatch):
        """`read_facts` REPORTS an unreadable store as an error envelope with no
        facts. Read as `[]`, that is a valid known set, so the dedupe probe
        answers "absent" and the same observation is re-appended at every Stop.
        An error read hands nothing down, and each append probes for itself."""
        from lib import evidence  # noqa: PLC0415

        monkeypatch.setattr(evidence, "read_facts", lambda _p: {"status": "error", "reason": "torn"})
        seen = []

        def _append(*args, **kwargs):
            seen.append(kwargs.get("known_facts", "absent"))
            return {"status": "appended"}

        monkeypatch.setattr(evidence, "append_stop_observation", _append)
        gates.record_dropped_commits(
            _repo(tmp_path), [{"sha": "a" * 40, "paths": ["theirs.py"], "why": "x"}],
            session="/host/ours-session.jsonl",
        )
        assert seen == [None], seen

    def test_two_sessions_dropping_one_commit_are_two_records(self, tmp_path, capsys):
        """The Critic's dedupe finding. Two sessions in one checkout share its
        ``.session-start`` (each one's SessionStart writes it), and that is the
        only population that drops a commit, so a key built on the stamp let
        the second session's drop of a third session's commit dedupe away. The
        key is now the session's own transcript."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        ours = _transcripts(tmp_path, s, [(10, 20)])
        second = str(Path(ours).with_name("second-session.jsonl"))
        Path(second).write_text(Path(ours).read_text())
        _their_session_commits(s)

        for transcript in (ours, second, ours, second):
            assert _hook.cmd_stop(repo, {"transcript_path": transcript}) == 0
        capsys.readouterr()
        assert len(_drop_observations(repo)) == 2

    def test_no_session_identity_records_nothing_and_says_so(self, tmp_path):
        """With no transcript there is no key that is this session's alone: a
        shared one undercounts, and none at all records the commit at every
        Stop. Neither is recorded, and the note names the commit."""
        repo = _repo(tmp_path)
        notes = gates.record_dropped_commits(
            repo, [{"sha": "ab" * 20, "paths": ["theirs.py"], "why": "x"}], session=None
        )
        assert _drop_observations(repo) == []
        assert len(notes) == 1 and "abababababab" in notes[0]
        assert "no session identity" in notes[0]

    def test_the_telemetry_doc_has_the_checks_row(self):
        """The reader's registry of Stop observations names this check and its
        one reason, read off the module that records them."""
        doc = (_ROOT / "docs" / "governance-telemetry.md").read_text()
        rows = [
            line for line in doc.splitlines()
            if line.startswith(f"| `{gates.DROPPED_COMMIT_CHECK}` |")
        ]
        assert len(rows) == 1, rows
        assert re.findall(r"`([a-z-]+)`", rows[0].split("|")[2])[0] == gates.DROPPED_COMMIT_REASON

    def test_nothing_dropped_records_nothing(self, tmp_path, capsys):
        """The control: the same commit read without the payload is counted."""
        repo = _repo(tmp_path)
        s = _Session(repo)
        _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        _stop(repo, capsys)
        assert _drop_observations(repo) == []


class _CountingFile:
    """A file object that counts the bytes its reader actually took."""

    def __init__(self, real, counter: dict):
        self._real = real
        self._counter = counter

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._real.close()
        return False

    def __iter__(self):
        for line in self._real:
            self._counter["bytes"] += len(line)
            yield line

    def read(self, *args):
        data = self._real.read(*args)
        self._counter["bytes"] += len(data)
        return data

    def readline(self, *args):
        data = self._real.readline(*args)
        self._counter["bytes"] += len(data)
        return data

    def __getattr__(self, name):
        return getattr(self._real, name)


class TestTheTranscriptReadIsBounded:
    """The Critic's R-5: once a sibling had written, every later Stop re-parsed
    this session's whole transcript, which grows to tens of MB. The parsed
    state is now kept in ``.prawduct/.session-activity.json``, keyed by the
    transcript's path, inode and byte offset, and each Stop parses only what
    was appended since. Asserted on the bytes read from the transcript, which
    is the work, not on whether the file was opened."""

    def _count_transcript_reads(self, monkeypatch, transcript: str) -> dict:
        counter = {"bytes": 0}
        real_open = open

        def counting_open(path, *args, **kwargs):
            fh = real_open(path, *args, **kwargs)
            if os.fspath(path) == transcript:
                return _CountingFile(fh, counter)
            return fh

        monkeypatch.setattr(lib_host, "open", counting_open, raising=False)
        return counter

    def test_a_second_stop_reads_only_the_appended_bytes(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        # Padding: the first read must be visibly bigger than the second.
        with open(transcript, "a") as fh:
            for n in range(200):
                fh.write(json.dumps({"type": "user", "timestamp": _iso(s.started + 30),
                                     "message": {"role": "user", "content": "x" * 200}}) + "\n")
        counter = self._count_transcript_reads(monkeypatch, transcript)
        _their_session_commits(s, at=300)
        first_size = os.path.getsize(transcript)
        assert gates.session_work_span(repo, transcript_path=transcript)["changed"] == []
        assert counter["bytes"] >= first_size

        # A call that ran across a second commit, appended after the first Stop.
        appended = "".join(json.dumps(r) + "\n" for r in [
            {"type": "assistant", "timestamp": _iso(s.started + 490), "message": {
                "role": "assistant", "content": [
                    {"type": "tool_use", "id": "toolu_late", "name": "Bash",
                     "input": {"command": "git commit"}}]}},
            {"type": "user", "timestamp": _iso(s.started + 510), "message": {
                "role": "user", "content": [
                    {"type": "tool_result", "tool_use_id": "toolu_late", "content": "ok"}]}},
        ])
        with open(transcript, "a") as fh:
            fh.write(appended)
        (repo / "late.py").write_text("late = 1\n")
        s.git_at(500, "add", "late.py")
        s.git_at(500, "commit", "-q", "-m", "this session's, inside the late call")

        counter["bytes"] = 0
        span = gates.session_work_span(repo, transcript_path=transcript)
        # The answer the appended call gives, so the tail was really parsed...
        assert span["changed"] == ["late.py"]
        # ...and the work was the tail, plus at most the prefix check.
        assert len(appended) <= counter["bytes"] <= len(appended) + lib_host.PREFIX_CHECK_BYTES
        assert counter["bytes"] < first_size

    def test_an_unchanged_transcript_is_not_reparsed(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        s = _Session(repo)
        transcript = _transcripts(tmp_path, s, [(10, 20)])
        _their_session_commits(s)
        gates.session_work_span(repo, transcript_path=transcript)
        counter = self._count_transcript_reads(monkeypatch, transcript)
        assert gates.session_work_span(repo, transcript_path=transcript)["changed"] == []
        assert counter["bytes"] <= lib_host.PREFIX_CHECK_BYTES

    def test_the_cache_is_a_registered_session_file(self):
        assert gates.SESSION_ACTIVITY_FILE in {
            p.rstrip("/").removeprefix(".prawduct/") for p in lib_core.GITIGNORE_ENTRIES
        }


# ---------------------------------------------------------------------------
# What stays silent
# ---------------------------------------------------------------------------


class TestTheGateStaysQuiet:
    def test_a_committed_doc_only_change_is_silent(self, tmp_path, capsys):
        """The companion trap (#304's comment): widening the trigger to
        committed work while asking a PORCELAIN question about docs makes this
        session fire. Porcelain is empty here — the doc change is committed — so
        a `doc_only` read from it is False, and only a span-derived one is
        right."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_doc(repo)
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err

    def test_a_metadata_only_session_is_silent(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _mark_base(repo)
        (repo / ".prawduct" / "scratch.txt").write_text("state\n")
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err

    def test_a_session_that_changed_nothing_is_silent(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _mark_base(repo)
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err

    def test_the_waiver_key_suppresses_the_blocker(self, tmp_path, capsys):
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        (repo / ".prawduct" / ".gates-waived").write_text(
            json.dumps({"reflection": "spike branch, discarded at the end"})
        )
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err
        assert "reflection: waived" in err


# ---------------------------------------------------------------------------
# The fallback, pinned: no marker means exactly today's behaviour
# ---------------------------------------------------------------------------


class TestTheNoMarkerFallback:
    def test_no_marker_plus_dirty_porcelain_blocks(self, tmp_path, capsys):
        """Today's behaviour, unchanged: with no base tree the span degrades to
        the porcelain one, which still sees an uncommitted code edit."""
        repo = _repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err
        assert gates.session_work_span(repo)["source"] == "porcelain"

    def test_the_blocker_says_when_it_read_porcelain_only(self, tmp_path, capsys):
        """`source` is part of the span's contract, and this is its consumer: a
        blocker that fired off the degraded span says so, because the same
        session's COMMITTED work was invisible to it and the reader owes the
        operator that difference (the degradation used to be announced for the
        Critic gate only)."""
        repo = _repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert "uncommitted changes only" in err
        assert "no .prawduct/.session-base-tree" in err

    def test_no_marker_plus_committed_change_is_silent(self, tmp_path, capsys):
        """The other half of today's behaviour, and the direction that matters:
        degrading SHRINKS this gate's jurisdiction to uncommitted work. It never
        widens it, which is how authority is allowed to fail."""
        repo = _repo(tmp_path)
        _commit_code(repo)
        rc, err = _stop(repo, capsys)
        assert rc == 0
        assert BLOCKER not in err
        assert gates.session_work_span(repo)["source"] == "porcelain"

    def test_a_malformed_marker_never_reaches_git_argv(self, tmp_path, monkeypatch):
        """A hand-edited or truncated marker is not a tree id, and the point of
        rejecting it here is that it never becomes an argument.

        Asserting only on the returned span cannot see that: git refuses the
        value too, so the span degrades to porcelain either way and the test
        passes with the shape guard deleted. The assertion is therefore over
        what reaches argv — the thing the guard actually controls.
        """
        from lib import evidence

        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").write_text("--upload-pack=evil")
        _commit_code(repo)

        seen: list[tuple] = []
        real = evidence.run_git

        def spy(project_dir, *args, **kwargs):
            seen.append(args)
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(evidence, "run_git", spy)
        span = gates.session_work_span(repo)

        assert span["source"] == "porcelain"
        assert span["judgeable"] is False
        assert not any("--upload-pack=evil" in a for call in seen for a in call), seen

    def test_an_unresolvable_tree_id_degrades(self, tmp_path):
        """Well-formed but not in this repo — `git diff` fails, and a failed
        diff is not an empty one."""
        repo = _repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").write_text("0" * 40)
        _commit_code(repo)
        assert gates.session_work_span(repo)["source"] == "porcelain"


# ---------------------------------------------------------------------------
# The message
# ---------------------------------------------------------------------------


class TestTheBlockerText:
    def test_with_a_marker_the_blocker_does_not_claim_porcelain(self, tmp_path, capsys):
        """The positive control for the porcelain clause: with the marker in
        place the span is the real one and the clause must not appear."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        (repo / "code.py").write_text("x = 2\n")
        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert BLOCKER in err
        assert "uncommitted changes only" not in err


    def _err(self, tmp_path, capsys) -> str:
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        return _stop(repo, capsys)[1]

    def test_it_names_the_waiver_key(self, tmp_path, capsys):
        assert '{"reflection": "reason — be specific"}' in self._err(tmp_path, capsys)

    def test_it_names_where_a_durable_rule_goes(self, tmp_path, capsys):
        assert ".claude/rules/learnings/" in self._err(tmp_path, capsys)

    def test_it_never_mentions_a_character_count(self, tmp_path, capsys):
        """The gate does not count characters, so the message must not imply it
        does — an operator who reads "50" pads the file and blocks again."""
        err = self._err(tmp_path, capsys)
        block = err[err.index(BLOCKER):]
        assert "50" not in block
        assert "character" not in block.lower()

    def test_it_does_not_promise_an_archive(self, tmp_path, capsys):
        """`reflections.md` is not written any more; a message naming it sends
        the reader to a file that will not appear."""
        err = self._err(tmp_path, capsys)
        assert "reflections.md" not in err[err.index(BLOCKER):]

    def test_it_carries_no_internal_ids(self, tmp_path, capsys):
        err = self._err(tmp_path, capsys)
        block = err[err.index(BLOCKER):]
        block = block[: block.index("\n\n  Escape hatch")]
        for shape in _ID_SHAPES:
            assert not shape.search(block), f"id-shaped token in blocker: {block}"

    def test_the_waiver_recipe_follows_the_blockers_once(self, tmp_path, capsys):
        """The recipe is one footer after the `BLOCKED` list, not a paragraph
        inside each blocker — a copy per blocker made the waiver the loudest
        thing in a two-gate block."""
        err = self._err(tmp_path, capsys)
        assert err.count("Escape hatch") == 1, err
        assert err.index(BLOCKER) < err.index("Escape hatch")


# ---------------------------------------------------------------------------
# The waiver footer, every branch
# ---------------------------------------------------------------------------


def _echoed_waiver(footer: str) -> dict:
    """The JSON object the footer's `echo` line would write."""
    (line,) = [ln for ln in footer.splitlines() if ln.strip().startswith("echo '")]
    return json.loads(shlex.split(line)[1])


class TestTheWaiverFooter:
    def test_every_blocking_waivable_gate_lands_in_one_object(self):
        """Two `echo … >` lines, one per blocker, overwrite each other's file;
        one object carries both keys and survives being run."""
        footer = _hook._waiver_footer(["reflection", "critic", "critic"], False)
        assert footer.count("echo '") == 1
        assert set(_echoed_waiver(footer)) == {"reflection", "critic"}

    def test_a_gate_is_named_by_its_waiver_key_not_its_id(self):
        footer = _hook._waiver_footer(["learnings-unmigrated"], False)
        assert set(_echoed_waiver(footer)) == {"learnings"}

    def test_the_printed_recipe_clears_the_block_it_was_printed_for(
        self, tmp_path, capsys
    ):
        """The recipe is only a remedy if running it reaches the gate: write
        the object the block printed, with a real reason, and stop again."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        rc, err = _stop(repo, capsys)
        assert rc == 2
        footer = err[err.index("  Escape hatch"):]
        waiver = {k: "probe: recipe round-trip" for k in _echoed_waiver(footer)}
        (repo / ".prawduct" / ".gates-waived").write_text(json.dumps(waiver))
        rc, err = _stop(repo, capsys)
        assert rc == 0, err

    def test_nothing_waivable_prints_no_footer(self):
        """The budget floor and the clear verdict have no waiver, so a block
        made only of them offers none."""
        for gate_ids in ([], ["clear-verdict"], ["learnings-over-budget", None]):
            assert _hook._waiver_footer(gate_ids, True) == "", gate_ids

    def test_a_waiver_already_in_the_file_survives_the_printed_recipe(
        self, tmp_path, capsys
    ):
        """The recipe replaces the file, so it must carry what is already
        there: a waiver declared at an earlier Stop, dropped by the next
        recipe, re-blocks its gate and sends the reader round a loop."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        waived = repo / ".prawduct" / ".gates-waived"
        # A live key whose gate is not blocking here, so the recipe must carry
        # it rather than re-print it. (This used `pr` until the PR-review gate
        # was retired; a retired key is dropped from the recipe instead —
        # `tests/test_pr_skill.py` pins that.)
        waived.write_text(json.dumps({"learnings": "not migrating today"}))
        rc, err = _stop(repo, capsys)
        assert rc == 2
        recipe = _echoed_waiver(err[err.index("  Escape hatch"):])
        assert recipe["learnings"] == "not migrating today"
        assert "reflection" in recipe

    def test_every_gate_reads_its_waiver_key_from_the_map(self):
        """The footer prints keys from `_WAIVER_KEY_BY_GATE`; a gate that
        tested a typed literal instead could drift from it, and the printed
        recipe would then stop clearing that gate with the suite green."""
        source = (_ROOT / "bin" / "prawduct-hook").read_text()
        typed = [
            key for key in set(_hook._WAIVER_KEY_BY_GATE.values())
            if f'"{key}" in waivers' in source or f"waivers['{key}']" in source
        ]
        assert not typed, f"waiver keys typed at a check site: {sorted(typed)}"
        assert "_WAIVER_KEY_BY_GATE[\"reflection\"] in waivers" in source

    def test_a_pending_review_is_discarded_never_deleted(self):
        footer = _hook._waiver_footer(["critic"], True)
        assert "prawduct-hook critic-discard" in footer
        assert "critic-restore <id>" in footer

    def test_the_discard_step_needs_both_a_pending_review_and_a_critic_block(self):
        assert "critic-discard" not in _hook._waiver_footer(["critic"], False)
        assert "critic-discard" not in _hook._waiver_footer(["reflection"], True)


# ---------------------------------------------------------------------------
# The Critic composition gate reads the same span (#304)
# ---------------------------------------------------------------------------


class TestTheCriticGuardReadsTheSpan:
    """The Critic gate's firing guard used to be porcelain, so a session that
    committed its work ended without the composition verdict. It now reads
    `session_work_span` — the same span, read once, as the reflection gate —
    and its doc-only carveout moves with it."""

    def _plan_repo(self, tmp_path: Path) -> Path:
        repo = _repo(tmp_path)
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: Demo\n"
        )
        return repo

    @staticmethod
    def _verdict_says_uncovered(monkeypatch) -> None:
        """Force the composition verdict to the blocking answer, so the GUARD is
        the only variable: on a fresh single-branch fixture the real verdict
        composes to `covered` through the merge-base fallback."""
        monkeypatch.setattr(
            gates,
            "session_review_verdict",
            lambda *_a, **_k: {"status": "uncovered", "reason": "no composed review coverage"},
        )

    def test_a_committed_change_fires_the_critic_gate(
        self, tmp_path, capsys, monkeypatch
    ):
        """Active plan, committed judgeable change, clean porcelain, no review:
        the case the porcelain guard left silent."""
        repo = self._plan_repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        _reflect(repo, SHAPED_REFLECTION)
        self._verdict_says_uncovered(monkeypatch)
        assert _git(repo, "status", "--porcelain", "--", "code.py") == ""

        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert "gate: critic" in err
        assert "CRITIC" in err

    def test_a_committed_change_with_no_review_fact_blocks_on_the_real_verdict(
        self, tmp_path, capsys
    ):
        """The same case with nothing forced: a feature branch whose own diff no
        review covers."""
        repo = self._plan_repo(tmp_path)
        (repo / ".gitignore").write_text(".prawduct/\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "ignore")
        _git(repo, "checkout", "-q", "-b", "feature")
        _mark_base(repo)
        _commit_code(repo)
        _reflect(repo, SHAPED_REFLECTION)

        rc, err = _stop(repo, capsys)
        assert rc == 2, err
        assert "gate: critic" in err

    def test_a_pull_only_session_leaves_it_silent(
        self, tmp_path, capsys, monkeypatch
    ):
        """The Critic guard reads the same span, so a session that only pulled
        under an active plan owes no review round for history it did not
        write — the costlier half of the false fire."""
        repo = self._plan_repo(tmp_path)
        _their_branch(repo)
        s = _Session(repo)
        s.git("merge", "-q", "--no-ff", "-m", "merge other", "other")
        self._verdict_says_uncovered(monkeypatch)

        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert "gate: critic" not in err

    def test_a_committed_designer_handoff_chunk_still_skips_it(
        self, tmp_path, capsys, monkeypatch
    ):
        """The `Type: designer-handoff` carveout is read under the same span as
        the guard, so widening the guard to committed work does not drop it."""
        repo = self._plan_repo(tmp_path)
        (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: Demo\n\n"
            "### Chunk 01: Demo\n**Type:** designer-handoff\n\nBody.\n"
        )
        _mark_base(repo)
        _commit_code(repo)
        _reflect(repo, SHAPED_REFLECTION)
        self._verdict_says_uncovered(monkeypatch)

        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert "CRITIC" not in err
        assert "designer-handoff" in err

    def test_a_committed_doc_only_change_leaves_it_silent(
        self, tmp_path, capsys, monkeypatch
    ):
        """The companion trap: widening the trigger without moving `doc_only`
        onto the span makes a docs-only committed session fire."""
        repo = self._plan_repo(tmp_path)
        _mark_base(repo)
        _commit_doc(repo)
        self._verdict_says_uncovered(monkeypatch)

        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert "CRITIC" not in err

    def test_a_merge_of_the_base_over_covered_work_leaves_it_silent(
        self, tmp_path, capsys
    ):
        """Merge-only: the branch's own diff is covered by a cumulative review;
        the session merges the base, bringing judgeable files nobody here wrote.
        The verdict's merge-base fallback confines the demand to the branch's
        own work, so the gate passes."""
        from lib import evidence

        repo = self._plan_repo(tmp_path)
        (repo / ".gitignore").write_text(".prawduct/\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "ignore")
        _git(repo, "checkout", "-q", "-b", "feature")
        (repo / "feature.py").write_text("y = 1\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "feature work")
        result = evidence.append_fact(
            repo,
            "review",
            "rev-cumulative-0001",
            {
                "base_tree": _git(repo, "rev-parse", "main^{tree}"),
                "head_tree": _git(repo, "rev-parse", "HEAD^{tree}"),
                "files_changed": ["feature.py"],
                "files_reviewed": ["feature.py"],
                "findings": [],
            },
        )
        assert result["status"] == "appended", result
        _mark_base(repo)  # the session opens on the reviewed branch tip
        _git(repo, "checkout", "-q", "main")
        (repo / "upstream.py").write_text("z = 1\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "base advances")
        _git(repo, "checkout", "-q", "feature")
        _git(repo, "merge", "-q", "--no-edit", "main")
        _reflect(repo, SHAPED_REFLECTION)
        # The base-advance transfer needs a saved suite run at this tree — the
        # remedy `/prawduct:pr` would demand anyway, not a review round.
        capture = evidence.capture_tree(repo)
        assert capture["status"] == "ok", capture
        (repo / ".prawduct" / ".test-evidence.json").write_text(json.dumps({
            "timestamp": "2026-08-13T12:00:00Z",
            "passed": 1, "failed": 0, "skipped": 0, "duration_seconds": 1,
            "command": "pytest",
            "verifier": "test-reference-verify (floor: symbol-grep)",
            "tests_executed": ["tests/test_x.py"],
            "changes_referenced": ["feature.py"],
            "coverage_level": "referenced",
            "evidence_tree": capture["tree"],
        }))
        assert gates.session_work_span(repo)["judgeable"] is True, (
            "the merge must put judgeable work in the span, or the pass proves nothing"
        )

        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert "CRITIC" not in err

    def test_without_a_base_marker_a_committed_change_stays_silent(
        self, tmp_path, capsys, monkeypatch
    ):
        """Missing `.session-base-tree`: the span degrades to porcelain, so the
        guard behaves as the porcelain guard did — committed work unseen."""
        repo = self._plan_repo(tmp_path)
        _commit_code(repo)
        _reflect(repo, SHAPED_REFLECTION)
        self._verdict_says_uncovered(monkeypatch)
        assert gates.session_work_span(repo)["source"] == "porcelain"

        rc, err = _stop(repo, capsys)
        assert rc == 0, err
        assert "CRITIC" not in err

    def test_without_a_base_marker_a_dirty_change_still_fires(
        self, tmp_path, capsys, monkeypatch
    ):
        """The control for the test above: the porcelain answer still fires on
        uncommitted work, so that silence is the degraded span's, not a fixture
        the gate could never fire on."""
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")   # dirty, not committed
        _reflect(repo, SHAPED_REFLECTION)
        self._verdict_says_uncovered(monkeypatch)

        rc, err = _stop(repo, capsys)
        assert rc == 2
        assert "CRITIC" in err


# ---------------------------------------------------------------------------
# `reflection_shape` — each conjunct on its own
# ---------------------------------------------------------------------------


class TestReflectionShape:
    def test_all_three_present_is_ok(self):
        ok, missing = gates.reflection_shape(
            "Expected a clean merge; actual: three conflicts. Root cause: stale base."
        )
        assert ok and missing == []

    def test_missing_expected_blocks(self):
        """`actual` and a cause, no `expected` — the conjunct on its own."""
        ok, missing = gates.reflection_shape(
            "The actual outcome was three conflicts. Root cause: a stale base."
        )
        assert not ok
        assert missing == [MISSING_EXPECTED_VS_ACTUAL]

    def test_missing_actual_blocks(self):
        ok, missing = gates.reflection_shape(
            "I expected a clean merge. Root cause: a stale base."
        )
        assert not ok
        assert missing == [MISSING_EXPECTED_VS_ACTUAL]

    def test_missing_cause_blocks(self):
        ok, missing = gates.reflection_shape(
            "Expected a clean merge; actual: three conflicts."
        )
        assert not ok
        assert missing == [MISSING_ROOT_CAUSE]

    def test_empty_text_reports_both(self):
        ok, missing = gates.reflection_shape("")
        assert not ok
        assert missing == [MISSING_EXPECTED_VS_ACTUAL, MISSING_ROOT_CAUSE]

    def test_a_non_string_is_treated_as_empty(self):
        """The docstring says it never raises; a caller that read nothing hands
        it None, and the answer must be the blocking one."""
        ok, missing = gates.reflection_shape(None)
        assert not ok and len(missing) == 2

    def test_each_cause_spelling_is_accepted(self):
        for spelling in ("root cause", "root-cause", "no defect"):
            ok, _ = gates.reflection_shape(f"expected x, actual y, {spelling} z")
            assert ok, spelling

    def test_the_check_is_case_insensitive(self):
        ok, _ = gates.reflection_shape("EXPECTED x. ACTUAL y. NO DEFECT.")
        assert ok


# ---------------------------------------------------------------------------
# `session_work_span` — the span itself
# ---------------------------------------------------------------------------


class TestSessionWorkSpan:
    def test_the_base_tree_span_reports_its_source_and_paths(self, tmp_path):
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_code(repo)
        span = gates.session_work_span(repo)
        assert span["source"] == "base-tree"
        assert "code.py" in span["changed"]
        assert span["judgeable"] is True

    def test_metadata_paths_are_dropped_from_the_span(self, tmp_path):
        repo = _repo(tmp_path)
        _mark_base(repo)
        (repo / ".prawduct" / "scratch.txt").write_text("state\n")
        span = gates.session_work_span(repo)
        assert not any(p.startswith(".prawduct/") for p in span["changed"])
        assert span["judgeable"] is False

    def test_a_doc_only_span_is_not_judgeable_but_is_not_empty(self, tmp_path):
        """`judgeable` and "nothing changed" are different answers, and the gate
        needs the first. A doc change is IN the span and does not fire it."""
        repo = _repo(tmp_path)
        _mark_base(repo)
        _commit_doc(repo)
        span = gates.session_work_span(repo)
        assert span["changed"] == ["notes.md"]
        assert span["judgeable"] is False

    def test_its_git_calls_are_bounded_by_what_the_session_did(
        self, tmp_path, monkeypatch
    ):
        """The requirement is a COST — this gate runs on every turn — so the
        assertion is over the operations that cost, not over a side effect that
        usually accompanies them.

        Two readers below need the porcelain snapshot and each would spawn its
        own `git status` if the span did not take one and thread it. Pass the
        snapshot in (what `cmd_stop` does) and even that goes away. `capture_tree`
        must not appear at all: it writes an index file and walks the whole tree,
        which is a review-time cost, not a per-turn one.

        The bound used to be one `git diff`. Telling the session's own commits
        from history a pull or branch switch brought in costs more, and only
        when there is something to tell: an empty span stops at the diff, an
        unmoved HEAD tree at one `rev-parse`, and a moved one reads the reflog,
        diffs the session's commits in one batch, and diffs the working tree.
        """
        from lib import evidence, gitstate

        repo = _repo(tmp_path)
        s = _Session(repo)
        (repo / "code.py").write_text("x = 2\n")
        s.git("commit", "-q", "-am", "c2")

        git_calls: list[tuple] = []
        real_run_git = evidence.run_git
        real_status = gitstate.git_status_output

        def spy_run_git(project_dir, *args, **kwargs):
            git_calls.append(args)
            return real_run_git(project_dir, *args, **kwargs)

        def spy_status(project_dir):
            git_calls.append(("status",))
            return real_status(project_dir)

        def forbidden_capture(*_a, **_k):  # pragma: no cover - must not run
            raise AssertionError("session_work_span must not capture a tree")

        monkeypatch.setattr(evidence, "run_git", spy_run_git)
        monkeypatch.setattr(gitstate, "git_status_output", spy_status)
        monkeypatch.setattr(evidence, "capture_tree", forbidden_capture)

        moved = ["rev-parse", "reflog", "log", "diff-tree", "diff"]
        gates.session_work_span(repo)
        assert [c[0] for c in git_calls] == ["status", "diff", *moved], git_calls

        git_calls.clear()
        snapshot = real_status(repo)
        gates.session_work_span(repo, snapshot)
        assert [c[0] for c in git_calls] == ["diff", *moved], git_calls

        # HEAD's tree back where the session started, the work uncommitted.
        _git(repo, "reset", "-q", "HEAD~1")
        git_calls.clear()
        gates.session_work_span(repo, real_status(repo))
        assert [c[0] for c in git_calls] == ["diff", "rev-parse"], git_calls

        # Nothing changed: no authorship question to ask.
        _git(repo, "checkout", "-q", "--", "code.py")
        git_calls.clear()
        gates.session_work_span(repo, real_status(repo))
        assert [c[0] for c in git_calls] == ["diff"], git_calls

    def test_a_pre_existing_untracked_file_is_not_this_session_s_work(
        self, tmp_path
    ):
        """The baseline rule has one home. An untracked file that was already
        there at session start is dirt under the porcelain span, and it must be
        dirt under this one too — otherwise the same repo answers two ways."""
        repo = _repo(tmp_path)
        (repo / "left_over.py").write_text("z = 1\n")
        # Re-taken so the leftover is INSIDE the baseline — it was already there
        # when this session started, which is the whole premise.
        (repo / ".prawduct" / ".session-git-baseline").write_text(
            subprocess.run(
                ["git", "status", "--porcelain"],
                cwd=str(repo), capture_output=True, text=True, check=True,
            ).stdout
        )
        _mark_base(repo)
        span = gates.session_work_span(repo)
        assert "left_over.py" not in span["changed"]
        assert span["judgeable"] is False
