"""Pins which build-plan `Type:` values skip the Stop-hook Critic gate.

The carveout is deliberately a single value: `Type: designer-handoff` (v1.4 F6).
Every other declared Type — `code`, `doc-only`, `cleanup`, `cumulative-final` —
falls through to the *default* gate path, so the Critic gate still fires when
code changed against an active plan with no findings.

Today the only behavioral coverage of the carveout is the implicit
`Type: code` default path. There is no test pinning that the *non-handoff*
Types do NOT join the skip-list. A refactor that broadened the branch — e.g.
`if chunk_type in {"designer-handoff", "doc-only"}:` — would silently regress:
a `doc-only`-typed code chunk would stop being reviewed. `TestNonHandoffTypes\
FallThroughToGate` is the regression guard (verified to FAIL under exactly that
broadening). `TestDesignerHandoffSkipsCriticGate` is its contrast partner —
the one value that legitimately skips — so the pair reads as a complete
truth-table for the carveout (Tests Are Contracts).

Harness is an in-process run (`_hook_inproc`) of `bin/prawduct-hook stop` with a mock git
on PATH, because the
gate decision is only observable end-to-end (the Type parse, the empirical
doc-only check, and the findings-freshness check all compose inside `cmd_stop`).
"""
from __future__ import annotations

import json
import sys
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from _hook_inproc import run_hook
from conftest import SHAPED_REFLECTION, scrubbed_env, suite_now

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"

# The empirical diff is a non-`.md` code file. This keeps the gate's *other*
# carveout — a session work span with nothing judgeable
# (`gates.session_work_span(...)["judgeable"]` False) — off, so the only thing
# that could skip the gate is the Type ->
# designer_handoff_skip branch. That isolation is the whole point: we are
# pinning the Type field's effect, not the empirical doc-only shortcut.
_CODE_DIFF = " M src/app.py"


def _mock_git_dir(mock_bin: Path) -> Path:
    """The git directory the mock git answers `rev-parse --absolute-git-dir` with: beside the
    mock, in the test's own temp directory, holding the index the hook copies to seed a capture.
    Answering `.git` sent the hook to read the index of whatever checkout the test ran in."""
    git_dir = mock_bin.parent / "_git_dir"
    git_dir.mkdir(parents=True, exist_ok=True)
    (git_dir / "index").write_bytes(b"DIRC")
    return git_dir


def _write_mock_git(
    mock_bin: Path, *, status: str, branch: str = "main", symbolic_ref: str = "main"
) -> None:
    """A mock git for the stop path.

    ``symbolic_ref`` answers ``git symbolic-ref --short HEAD``, which is what
    ``gitstate.current_branch`` — and so ``work_unit.resolve`` — reads; a
    different probe from ``branch --show-current`` above it. The default is
    ``main``, so a fixture whose plans declare no ``branch:`` sits in the legacy
    window and its conventional plan governs. Empty means the probe fails: a
    detached HEAD, which is unbound and arms no plan gate. Every other
    ``symbolic-ref`` (``origin/HEAD``) fails, as it always has here.
    """
    mock_bin.mkdir(parents=True, exist_ok=True)
    status_file = mock_bin / "_status"
    status_file.write_text(status)
    git_dir = _mock_git_dir(mock_bin)
    git = mock_bin / "git"
    symref = (
        f'if [[ "$1" == "symbolic-ref" && "${{@: -1}}" == "HEAD" ]]; then echo "{symbolic_ref}"; exit 0; fi\n'
        if symbolic_ref
        else ""
    ) + 'if [[ "$1" == "symbolic-ref" ]]; then exit 1; fi\n'
    # f-strings throughout: `+`-concatenating a pre-formatted fragment into a
    # `%`-formatted literal silently applies `%` to the LAST literal only.
    git.write_text(
        "#!/bin/bash\n"
        'if [[ "$1" == "rev-parse" && "$2" == "HEAD" ]]; then echo "deadbeefdeadbeef"; exit 0; fi\n'
        f'if [[ "$1" == "rev-parse" && "$2" == "--absolute-git-dir" ]]; then echo "{git_dir}"; exit 0; fi\n'
        'if [[ "$1" == "rev-parse" ]]; then echo ".git"; exit 0; fi\n'
        f'if [[ "$1" == "status" ]]; then cat "{status_file}"; exit 0; fi\n'
        f'if [[ "$1" == "branch" && "$2" == "--show-current" ]]; then echo "{branch}"; exit 0; fi\n'
        f"{symref}"
        'if [[ "$1" == "worktree" ]]; then exit 0; fi\n'
        'if [[ "$1" == "ls-files" ]]; then exit 1; fi\n'
        "exit 0\n"
    )
    git.chmod(0o755)
    gh = mock_bin / "gh"
    gh.write_text("#!/bin/bash\necho '[]'\nexit 0\n")
    gh.chmod(0o755)


def _mock_stubs(
    mock_bin: Path, *, status: str, branch: str = "main", symbolic_ref: str = "main"
) -> dict:
    """The stubs `_write_mock_git` writes, as `run_hook`'s ``stubs``: the same answer for every
    argv (`TestMockGitParity` holds the two equal), so the stop runs in-process."""
    git_dir = _mock_git_dir(mock_bin)

    def git(argv: list[str], _input):
        args = argv[1:]
        first = args[0] if args else ""
        second = args[1] if len(args) > 1 else ""
        if first == "rev-parse" and second == "HEAD":
            return 0, "deadbeefdeadbeef\n", ""
        if first == "rev-parse" and second == "--absolute-git-dir":
            return 0, f"{git_dir}\n", ""
        if first == "rev-parse":
            return 0, ".git\n", ""
        if first == "status":
            return 0, status, ""
        if first == "branch" and second == "--show-current":
            return 0, f"{branch}\n", ""
        if first == "symbolic-ref" and symbolic_ref and args[-1] == "HEAD":
            return 0, f"{symbolic_ref}\n", ""
        if first == "symbolic-ref":
            return 1, "", ""
        if first == "worktree":
            return 0, "", ""
        if first == "ls-files":
            return 1, "", ""
        return 0, "", ""

    def gh(_argv: list[str], _input):
        return 0, "[]\n", ""

    return {"git": git, "gh": gh}


def _run_stop(
    project_dir: Path, *, status: str, symbolic_ref: str = "main"
) -> subprocess.CompletedProcess:
    """Invoke `bin/prawduct-hook stop` as Claude Code would, with a mock git on
    PATH and the plugin/project roots wired. mock_bin + HOME live OUTSIDE
    project_dir so nothing per-user lands under the fixture."""
    mock_bin = project_dir.parent / "_mock_bin"
    _write_mock_git(mock_bin, status=status, symbolic_ref=symbolic_ref)
    home = project_dir.parent / "_home"
    home.mkdir(exist_ok=True)
    env = scrubbed_env(
        home,
        CLAUDE_PROJECT_DIR=str(project_dir),
        CLAUDE_PLUGIN_ROOT=str(ROOT),
        PATH=f"{mock_bin}:/usr/bin:/bin:/usr/sbin:/sbin",
    )
    return run_hook(
        "stop", env=env,
        stubs=_mock_stubs(mock_bin, status=status, symbolic_ref=symbolic_ref),
    )


class TestMockGitParity:
    """`_mock_stubs` answers the in-process stop; `_write_mock_git`'s script is the fake the
    suite once ran as a child. Two copies of one fake: these hold them equal over every branch
    of the script, with and without a `symbolic-ref` answer."""

    _ARGVS = [
        ["rev-parse", "HEAD"], ["rev-parse", "--show-toplevel"], ["rev-parse", "--git-common-dir"],
        ["rev-parse", "--absolute-git-dir"], ["status", "--porcelain"], ["branch", "--show-current"], ["branch", "-a"],
        ["symbolic-ref", "--short", "HEAD"], ["symbolic-ref", "-q", "HEAD"],
        ["symbolic-ref", "HEAD", "x"], ["worktree", "list"], ["ls-files"], ["log", "-1"],
        ["-C", "somewhere", "status"], [],
    ]

    @pytest.mark.uncacheable("its subject is the shell script's answers, which run as a child")
    @pytest.mark.parametrize("symbolic_ref", ["fix/mine", ""])
    def test_the_two_fakes_answer_every_argv_alike(self, tmp_path, symbolic_ref):
        mock_bin = tmp_path / "_mock_bin"
        status = " M src/app.py\n?? new.txt\n"
        _write_mock_git(mock_bin, status=status, branch="feature/x", symbolic_ref=symbolic_ref)
        stubs = _mock_stubs(mock_bin, status=status, branch="feature/x", symbolic_ref=symbolic_ref)
        mismatched = {}
        for args in self._ARGVS:
            proc = subprocess.run([str(mock_bin / "git"), *args], capture_output=True, text=True,
                                  timeout=30, cwd=mock_bin)
            script = (proc.returncode, proc.stdout, proc.stderr)
            if stubs["git"](["git", *args], None) != script:
                mismatched[tuple(args)] = (stubs["git"](["git", *args], None), script)
        assert mismatched == {}
        gh = subprocess.run([str(mock_bin / "gh"), "pr", "list"], capture_output=True, text=True,
                            timeout=30, cwd=mock_bin)
        assert stubs["gh"](["gh", "pr", "list"], None) == (gh.returncode, gh.stdout, gh.stderr)


def _active_plan_repo(tmp_path: Path, *, chunk_type: str) -> Path:
    """An active-build-plan fixture whose single current chunk declares
    `**Type:** <chunk_type>`. Reflection is pre-satisfied — with
    `SHAPED_REFLECTION`, since the gate grades shape rather than length (#685) —
    so the *only* gate in play is the Critic gate; a non-CRITIC block would be a
    confounder, and after #685 the reflection gate fires on this fixture's code
    diff whether or not its plan is active. No `.critic-findings.json` is
    written: the gate fires unless the Type carves it out."""
    prawduct = tmp_path / ".prawduct"
    artifacts = prawduct / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "build-plan.md").write_text(
        "# Build Plan\n\n"
        "## Status\n- [ ] Chunk 01: Demo\n\n"
        f"### Chunk 01: Demo\n**Type:** {chunk_type}\n\nBody.\n"
    )
    (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
    (prawduct / ".session-git-baseline").write_text("")
    ts = suite_now() - timedelta(seconds=60)
    (prawduct / ".session-start").write_text(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return prawduct


# The four Types that are NOT carveouts. `code` is the fail-closed default but is
# pinned explicitly here so the truth-table is complete and a future default
# change can't quietly drop it from coverage.
_NON_HANDOFF_TYPES = ["code", "doc-only", "cleanup", "cumulative-final"]


class TestNonHandoffTypesFallThroughToGate:
    """Regression guard: only `designer-handoff` skips the gate. Each of the
    four non-handoff Types must STILL trip the Critic gate (exit 2, CRITIC
    block) when code changed against an active plan with no findings. Broaden
    the skip-list to include any of these and the corresponding case fails."""

    @pytest.mark.parametrize("chunk_type", _NON_HANDOFF_TYPES)
    def test_gate_fires_for_non_handoff_type(self, tmp_path, chunk_type):
        _active_plan_repo(tmp_path, chunk_type=chunk_type)
        result = _run_stop(tmp_path, status=_CODE_DIFF)
        assert result.returncode == 2, (
            f"Type: {chunk_type} must NOT skip the Critic gate — only "
            f"designer-handoff does. stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC" in result.stderr, (
            f"Type: {chunk_type} must produce the Critic block (the gate that "
            f"fired), not some other gate. stderr={result.stderr!r}"
        )

    @pytest.mark.parametrize("chunk_type", _NON_HANDOFF_TYPES)
    def test_non_handoff_type_does_not_emit_handoff_skip_note(self, tmp_path, chunk_type):
        # The skip branch also appends a "critic: skipped (… designer-handoff …)"
        # waiver note. A non-handoff Type must never emit it — guards against a
        # refactor that flips the skip flag while leaving the exit code coincidentally
        # at 2 for an unrelated reason.
        _active_plan_repo(tmp_path, chunk_type=chunk_type)
        result = _run_stop(tmp_path, status=_CODE_DIFF)
        assert "designer-handoff" not in result.stdout, (
            f"Type: {chunk_type} must not trigger the designer-handoff skip note. "
            f"stdout={result.stdout!r}"
        )


class TestDesignerHandoffSkipsCriticGate:
    """Contrast partner: the one Type that legitimately skips. Same fixture,
    same code diff — only the declared Type differs — so the pair isolates the
    Type field as the sole cause of the divergent gate decision."""

    def test_designer_handoff_skips_the_gate(self, tmp_path):
        _active_plan_repo(tmp_path, chunk_type="designer-handoff")
        result = _run_stop(tmp_path, status=_CODE_DIFF)
        assert result.returncode == 0, (
            "Type: designer-handoff must skip the Critic gate (v1.4 F6 carveout). "
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC REVIEW" not in result.stderr, (
            f"the Critic block must be absent when skipped. stderr={result.stderr!r}"
        )


# ---------------------------------------------------------------------------
# Cumulative-as-final: the end-of-cycle synthesis advisory accepts cumulative
# ---------------------------------------------------------------------------

# Persisted-side (verbose) mode strings, pinned as literals: the advisory's
# contract is over the `mode` telemetry reviews record in their store FACT
# (kernel-v3 chunk 04 — the advisory reads the latest review fact, never the
# .critic-findings.json cache), so the test must break if either the
# constants or the acceptance set drifts.
_MODE_CHUNK = "chunk (lighter pass, not ready for push)"
_MODE_FINAL = "final (full review, ready for push)"
_MODE_CUMULATIVE = "cumulative (bundle review, ready for merge)"
_MODE_VERIFY = "verify-resolutions (delta review, prior findings only)"


def _all_complete_plan_repo(tmp_path: Path, *, mode: str | None) -> Path:
    """A git repo with a multi-chunk plan, every chunk `[x]`, and (unless
    ``mode`` is None) a latest review FACT in the given persisted-side mode —
    exactly the state the synthesis advisory
    (`_critic_session_satisfies_gate` case 4/5) inspects."""
    import sys

    sys.path.insert(0, str(ROOT))
    from lib import evidence

    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(
        ["git", "init", "-q", "-b", "main"], cwd=str(repo), check=True, timeout=15
    )
    artifacts = repo / ".prawduct" / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "build-plan.md").write_text(
        "# Build Plan\n\n## Status\n- [x] Chunk 01: A\n- [x] Chunk 02: B\n"
    )
    if mode is not None:
        result = evidence.append_fact(
            repo,
            "review",
            "rev-advisory-1",
            {"mode": mode, "findings": [], "files_reviewed": ["a.py"]},
        )
        assert result["status"] == "appended", result
    return repo


class TestSynthesisAdvisoryAcceptsCumulative:
    """Pins `_critic_session_satisfies_gate` case 5 for `cumulative` records
    (review-proportionality ch.01 — cumulative-as-final). The one-review rule
    makes a `Type: cumulative-final` plan's LAST review legitimately
    `cumulative` instead of `final`; if the advisory ever stopped accepting
    cumulative records, every such plan would close with a spurious "run
    /prawduct:critic final" warning — re-introducing the duplicate full review
    the rule removed. Kernel-v3 chunk 04 re-sourced the mode from the latest
    review FACT (no gate reads the findings cache); the acceptance set is
    unchanged."""

    def test_cumulative_fact_satisfies_synthesis_advisory(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_CUMULATIVE)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, f"cumulative must satisfy the synthesis advisory: {reason!r}"

    def test_final_fact_satisfies_synthesis_advisory(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_FINAL)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, f"final must satisfy the synthesis advisory: {reason!r}"

    def test_a_broken_binding_trips_the_advisory_with_its_reason(self, tmp_path):
        """Authority fails closed: two plans claiming the branch is not "no
        plan". The same repo with one claimant is the control — a final review
        on it satisfies the advisory."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_FINAL)
        artifacts = repo / ".prawduct" / "artifacts"
        claimed = (
            "---\nartifact: build-plan\nscope: {s}\nbranch: main\n---\n\n"
            "# Build Plan\n\n## Status\n- [x] Chunk 01: A\n- [x] Chunk 02: B\n"
        )
        (artifacts / "build-plan.md").write_text(claimed.format(s="a"))
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, reason
        (artifacts / "build-plan-rival.md").write_text(claimed.format(s="b"))
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok
        assert "binding is broken" in reason and "2 live plans claim `main`" in reason

    def test_no_review_fact_means_nothing_to_judge(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=None)
        ok, _reason = _critic_session_satisfies_gate(repo)
        assert ok

    @pytest.mark.parametrize("mode", [_MODE_CHUNK, _MODE_VERIFY])
    def test_goals_1_3_modes_still_trip_the_advisory(self, tmp_path, mode):
        # Contrast partner — the advisory's whole job. Goals-1-3-only closers
        # must keep tripping it, or cumulative-as-final would quietly widen
        # into accepting ANY closing mode (a no-review rule). The verify fact
        # here records no `base_tree`, so it links to no review and inherits
        # no synthesis; a pass that DOES link is judged by what it verifies
        # (`TestSynthesisAdvisoryWalksBackOverVerifyPasses`).
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=mode)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok, f"{mode!r} must trip the synthesis advisory"
        assert "/prawduct:critic final" in reason


def _fact_finished_plan_repo(tmp_path: Path) -> "tuple[Path, str]":
    """A committed two-chunk plan with NO boxes ticked — `## Status` lists both
    unticked — whose chunks are finished only by the facts: a clean `chunk`
    review naming both, anchored at HEAD on the plan's `branch:`. Returns the
    repo and HEAD. A box count reads this plan as unfinished; `plan_status`
    reads it as finished — the case that tells the two readers apart."""
    import os
    import sys

    sys.path.insert(0, str(ROOT))
    from lib import evidence

    repo = tmp_path / "repo"
    artifacts = repo / ".prawduct" / "artifacts"
    artifacts.mkdir(parents=True)
    (artifacts / "build-plan-s.md").write_text(
        "---\nartifact: build-plan\nscope: s\nbranch: main\n---\n\n"
        "## Status\n- [ ] Chunk 01: A\n- [ ] Chunk 02: B\n\n"
        "## Build Chunks\n\n### Chunk 01: A\n\n### Chunk 02: B\n"
    )
    env = dict(os.environ)
    for args in (
        ("init", "-q", "-b", "main"),
        ("config", "user.email", "t@example.com"),
        ("config", "user.name", "T"),
        ("add", "-A"),
        ("commit", "-q", "-m", "plan"),
    ):
        subprocess.run(["git", *args], cwd=str(repo), env=env, check=True, timeout=15,
                       capture_output=True)
    head = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=str(repo), capture_output=True, text=True,
        check=True, timeout=15,
    ).stdout.strip()
    appended = evidence.append_fact(repo, "review", "rev-chunks-1", {
        "mode": _MODE_CHUNK, "scope": "s", "chunks": ["01", "02"], "chunk": "01",
        "counts": {"blocking": 0}, "head_commit": head, "findings": [],
    })
    assert appended["status"] == "appended", appended
    return repo, head


class TestSynthesisAdvisoryReadsPlanStatus:
    """#1051 Chunk 04: the nudge fires when `plan_status.is_finished` — every
    chunk done or dropped by the FACTS — and the latest review from here is not
    `final`/`cumulative`. A ticked box no longer decides "finished"."""

    def test_a_fact_finished_plan_whose_latest_review_is_chunk_trips_it(self, tmp_path):
        """Red against the box count: both boxes are unticked, so the old
        reading said "mid-cycle" and stayed quiet."""
        from lib.gates import _critic_session_satisfies_gate

        repo, _head = _fact_finished_plan_repo(tmp_path)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok, "a finished plan closed by `chunk` reviews must nudge a final"
        assert "All 2 chunks done or dropped" in reason
        assert "/prawduct:critic final" in reason

    def test_a_cumulative_after_it_satisfies_it(self, tmp_path):
        """The control: the same plan, plus a later `cumulative` from here."""
        import sys

        sys.path.insert(0, str(ROOT))
        from lib import evidence
        from lib.gates import _critic_session_satisfies_gate

        repo, head = _fact_finished_plan_repo(tmp_path)
        evidence.append_fact(repo, "review", "rev-cumulative-1", {
            "mode": _MODE_CUMULATIVE, "scope": "s", "chunks": [], "counts": {"blocking": 0},
            "head_commit": head, "findings": [],
        })
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, reason

    def test_an_open_chunk_keeps_it_quiet(self, tmp_path):
        """Mid-cycle: a plan whose chunk 02 no fact certifies is not finished,
        so a `chunk` review is the expected latest mode and nothing nudges."""
        from lib.gates import _critic_session_satisfies_gate

        repo, _head = _fact_finished_plan_repo(tmp_path)
        plan = repo / ".prawduct" / "artifacts" / "build-plan-s.md"
        plan.write_text(plan.read_text().replace(
            "### Chunk 02: B\n", "### Chunk 02: B\n\n### Chunk 03: C\n"
        ))
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, reason


def _append_foreign_review(repo: Path, mode: str, *, worktree: str, branch: str) -> None:
    """A review fact recorded from ANOTHER worktree or branch of the same clone:
    the store is clone-global, so it lands in this repo's store too."""
    import sys

    sys.path.insert(0, str(ROOT))
    from lib import evidence

    with open(evidence.store_path(repo), "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "schema": evidence.SCHEMA_VERSION,
            "kind": "review",
            "id": f"rev-foreign-{worktree.strip('/')}-{branch}",
            "ts": "2026-10-21T00:00:00Z",
            "actor": {"session": "s", "worktree": worktree, "plugin": "x", "branch": branch},
            "body": {"mode": mode, "findings": [], "files_reviewed": ["a.py"]},
        }) + "\n")


class TestSynthesisAdvisoryReadsThisSessionsReview:
    """#305(b): the advisory keys its "latest review" to this worktree and
    branch. Another worktree's newer review must not steer it either way."""

    def test_a_newer_final_from_another_worktree_does_not_satisfy_it(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_CHUNK)
        _append_foreign_review(repo, _MODE_FINAL, worktree="/elsewhere", branch="main")
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok, "another worktree's final review steered this session's advisory"
        assert "/prawduct:critic final" in reason

    def test_a_newer_chunk_from_another_worktree_does_not_trip_it(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_FINAL)
        _append_foreign_review(repo, _MODE_CHUNK, worktree="/elsewhere", branch="main")
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, reason

    def test_a_newer_review_on_another_branch_here_does_not_steer_it(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_FINAL)
        _append_foreign_review(repo, _MODE_CHUNK, worktree=str(repo), branch="other")
        ok, reason = _critic_session_satisfies_gate(repo)
        assert ok, reason

    def test_the_control_a_newer_review_from_here_does_steer_it(self, tmp_path):
        from lib.gates import _critic_session_satisfies_gate

        repo = _all_complete_plan_repo(tmp_path, mode=_MODE_FINAL)
        _append_foreign_review(repo, _MODE_CHUNK, worktree=str(repo), branch="main")
        ok, _reason = _critic_session_satisfies_gate(repo)
        assert not ok


# ---------------------------------------------------------------------------
# A verify-resolutions pass stands for the review it verifies
# ---------------------------------------------------------------------------

# Tree ids for the link rule (`coverage_algebra.linked_reviews`): a review that
# names no anchor starts from the review whose `head_tree` is its `base_tree`. The rule compares
# strings, so any distinct non-empty ids do; full-length ones keep the facts
# shaped as production writes them.
_T0, _T1, _T2, _T3, _T4, _T5 = (c * 40 for c in "012345")


def _finished_three_chunk_repo(tmp_path: Path) -> Path:
    """The plan shape the defect was seen on: three chunks, every box ticked,
    no review recorded yet."""
    repo = _all_complete_plan_repo(tmp_path, mode=None)
    (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(
        "# Build Plan\n\n## Status\n"
        "- [x] Chunk 01: A\n- [x] Chunk 02: B\n- [x] Chunk 03: C\n"
    )
    return repo


def _append_review_at(
    repo: Path, fid: str, mode: str, base: str, head: str, *, worktree: str | None = None
) -> None:
    """A review fact over ``base`` → ``head``, from this worktree (through
    ``evidence.append_fact``, which stamps the actor as production does) or,
    given ``worktree``, from another one of the same clone."""
    import sys

    sys.path.insert(0, str(ROOT))
    from lib import evidence

    body = {
        "mode": mode, "findings": [], "files_reviewed": ["a.py"],
        "base_tree": base, "head_tree": head,
    }
    if worktree is None:
        appended = evidence.append_fact(repo, "review", fid, body)
        assert appended["status"] == "appended", appended
        return
    store = evidence.store_path(repo)
    store.parent.mkdir(parents=True, exist_ok=True)  # the first fact may be this one
    with open(store, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "schema": evidence.SCHEMA_VERSION, "kind": "review", "id": fid,
            "ts": "2026-11-23T00:00:00Z",
            "actor": {"session": "s", "worktree": worktree, "plugin": "x", "branch": "main"},
            "body": body,
        }) + "\n")


class TestSynthesisAdvisoryWalksBackOverVerifyPasses:
    """A `verify-resolutions` pass resolves an earlier review's findings and
    does not undo that review's synthesis, so the advisory asks its question of
    the review the pass verifies — followed by the recorded link, never by
    store position. These facts name no anchor (`verifies`), as a fact from
    before that field does, so they link by tree: the pass's `base_tree` is
    that review's `head_tree`. A named anchor is pinned in
    `test_verify_links_review_id.py`.

    Read off the pass itself, a `Type: cumulative-final` plan whose boundary
    `cumulative` raised findings, fixed and closed by one clean verify pass,
    drew a NOTE to run a `final` nobody owed (seen four times on 2026-11-23)."""

    def test_cumulative_then_verify_satisfies_it(self, tmp_path):
        """The regression: the exact shape the false nudge fired on."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-cumulative", _MODE_CUMULATIVE, _T0, _T1)
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T1, _T2)
        assert _critic_session_satisfies_gate(repo) == (True, "")

    @pytest.mark.parametrize("mode", [["cumulative"], {"name": "final"}])
    def test_a_review_whose_mode_is_not_a_string_counts_as_no_synthesis(
        self, tmp_path, mode
    ):
        """The store's reader keeps a review whose body is a dict, whatever its
        fields hold, and this runs inside the Stop hook. So a mode a person or a
        newer schema wrote as a list or a dict reads as no synthesis instead of
        raising on the set lookup. The fact is the store's own last line, from
        this worktree, so it is the review the advisory reads."""
        import sys

        sys.path.insert(0, str(ROOT))
        from lib import evidence
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-good", _MODE_CUMULATIVE, _T4, _T5)
        appended = evidence.append_fact(
            repo, "review", "rev-probe",
            {"mode": _MODE_CHUNK, "base_tree": _T0, "head_tree": _T1},
        )
        assert appended["status"] == "appended", appended
        store = evidence.store_path(repo)
        lines = store.read_text(encoding="utf-8").splitlines()
        probe = json.loads(lines[-1])
        assert probe["id"] == "rev-probe"
        probe["body"]["mode"] = mode
        lines[-1] = json.dumps(probe)
        store.write_text("\n".join(lines) + "\n", encoding="utf-8")
        latest = evidence.facts_of_kind(evidence.read_facts(repo), "review")[-1]
        assert latest["id"] == "rev-probe" and latest["body"]["mode"] == mode

        satisfied, reason = _critic_session_satisfies_gate(repo)
        assert satisfied is False, reason
        assert "end-of-cycle" in reason

    def test_a_chain_of_verify_passes_walks_to_the_cumulative(self, tmp_path):
        """A second round of fixes means a second pass, verifying the first."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-cumulative", _MODE_CUMULATIVE, _T0, _T1)
        _append_review_at(repo, "rev-verify-1", _MODE_VERIFY, _T1, _T2)
        _append_review_at(repo, "rev-verify-2", _MODE_VERIFY, _T2, _T3)
        assert _critic_session_satisfies_gate(repo) == (True, "")

    def test_the_walk_follows_the_link_not_store_position(self, tmp_path):
        """A `chunk` recorded between the cumulative and its verification, over
        trees the pass does not start from, is not what the pass verifies."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-cumulative", _MODE_CUMULATIVE, _T0, _T1)
        _append_review_at(repo, "rev-chunk-elsewhere", _MODE_CHUNK, _T4, _T5)
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T1, _T2)
        assert _critic_session_satisfies_gate(repo) == (True, "")

    def test_a_chunk_under_a_verify_pass_still_trips_it(self, tmp_path):
        """Case (a) with a trailing pass: the pass inherits the `chunk`'s goals,
        and the message names the review that decided, not the pass."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-chunk", _MODE_CHUNK, _T0, _T1)
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T1, _T2)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok
        assert (
            "last Critic review was a verify-resolutions pass over a "
            f"'{_MODE_CHUNK}' review." in reason
        ), reason
        assert "/prawduct:critic final" in reason

    def test_a_chunk_alone_still_trips_it_naming_itself(self, tmp_path):
        """Case (a) without a pass — the control for the message's other state."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-chunk", _MODE_CHUNK, _T0, _T1)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok
        assert f"last Critic review was '{_MODE_CHUNK}'." in reason, reason

    def test_a_chunk_after_the_cumulative_is_what_the_pass_verifies(self, tmp_path):
        """Case (b): the walk stops at the first review that is not a pass. A
        `chunk` recorded after the boundary review is new work the cumulative
        never synthesised, so the nudge is owed."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-cumulative", _MODE_CUMULATIVE, _T0, _T1)
        _append_review_at(repo, "rev-chunk", _MODE_CHUNK, _T1, _T2)
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T2, _T3)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok
        assert f"over a '{_MODE_CHUNK}' review" in reason, reason

    def test_a_verify_pass_verifying_nothing_on_record_trips_it(self, tmp_path):
        """Case (c): only a verify pass, and no review stands at the tree it
        starts from. A pass runs Goals 1-3 over a delta and inherits synthesis
        only through its link; with nothing at the end of it, no record shows
        synthesis ran — unlike "no review at all", this session did review."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T1, _T2)
        ok, reason = _critic_session_satisfies_gate(repo)
        assert not ok
        assert "no review it verifies is on record" in reason, reason
        assert "/prawduct:critic final" in reason

    def test_a_verify_pass_here_over_another_worktrees_cumulative_satisfies_it(
        self, tmp_path
    ):
        """Case (c)'s other half: no earlier review on this worktree, but the
        pass verifies a cumulative recorded on another (a fresh worktree of a
        reviewed branch). The link names it, so its synthesis is this pass's —
        that is not a sibling's newer review steering the advisory, which
        `TestSynthesisAdvisoryReadsThisSessionsReview` still pins."""
        from lib.gates import _critic_session_satisfies_gate

        repo = _finished_three_chunk_repo(tmp_path)
        _append_review_at(
            repo, "rev-cumulative-elsewhere", _MODE_CUMULATIVE, _T0, _T1,
            worktree="/elsewhere",
        )
        _append_review_at(repo, "rev-verify", _MODE_VERIFY, _T1, _T2)
        assert _critic_session_satisfies_gate(repo) == (True, "")


class TestGateReadsTheBranchsPlanNotThePointer:
    """The chunk-level fields the gate acts on come from ONE plan.

    `active_build_plan` answers "which plan is in progress in this repo". On a
    repo running several plans across worktrees that is not "which plan is this
    branch building" — and the gate's Type-driven carveouts were being decided
    by a chunk of a plan the session never touched. Both fields come from the
    checkout's binding (`work_unit.resolve`): the plan whose `branch:` claims
    this branch. A branch no plan claims borrows none — not the pointer's, not a
    name-matched one (#1050 BR3) — unless the repo is in the legacy window,
    where no plan claims anything and the conventional plan governs (every
    other fixture in this file).
    """

    def _two_plan_repo(self, tmp_path: Path, *, branch_type: str, pointer_type: str):
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        # The pointer's plan — legitimately in progress, and not this branch's.
        (artifacts / "build-plan.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: Pointed\n\n"
            f"### Chunk 01: Pointed\n**Type:** {pointer_type}\n\nBody.\n"
        )
        # This branch's plan — it CLAIMS `fix/mine`. A name match alone binds
        # nothing any more; the claim is what makes it the branch's plan.
        (artifacts / "build-plan-mine.md").write_text(
            "---\nartifact: build-plan\nscope: mine\nbranch: fix/mine\n---\n\n"
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: Mine\n\n"
            f"### Chunk 01: Mine\n**Type:** {branch_type}\n\nBody.\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        ts = suite_now() - timedelta(seconds=60)
        (prawduct / ".session-start").write_text(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
        return prawduct

    def test_the_carveout_follows_the_branchs_plan(self, tmp_path):
        """Branch plan says `designer-handoff`, pointer says `code` → skip.

        Reverting the gate-plan threading reads the pointer's `code` and the
        gate fires, so this dies with the fix removed.
        """
        self._two_plan_repo(
            tmp_path, branch_type="designer-handoff", pointer_type="code"
        )
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="fix/mine")
        assert result.returncode == 0, (
            "the branch's chunk declares designer-handoff, so the Critic gate is "
            f"carved out. stdout={result.stdout!r} stderr={result.stderr!r}"
        )

    def test_the_pointers_carveout_does_not_leak_onto_this_branch(self, tmp_path):
        """The mirror, and the one that matters more.

        Pointer says `designer-handoff`, branch says `code`. Reading the pointer
        here SKIPS the Critic gate for a chunk that never asked for it — a
        governance carveout granted by an unrelated plan.
        """
        self._two_plan_repo(
            tmp_path, branch_type="code", pointer_type="designer-handoff"
        )
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="fix/mine")
        assert result.returncode == 2, (
            "this branch's chunk is `code`; the pointer's designer-handoff must "
            f"not carve it out. stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC" in result.stderr

    def test_an_unclaimed_branch_borrows_no_plan(self, tmp_path):
        """Renegotiated for #1050 (it was `..._still_uses_the_pointer`).

        The old contract was the fallback: a branch no scope matched read the
        pointer's plan. That fallback is the defect class — it looks right while
        being wrong — so it is gone. Here a plan in the repo claims `fix/mine`,
        which closes the legacy window, so `fix/unrelated-name` is UNBOUND: no
        plan governs it and the Critic gate does not arm. The pointer's plan is
        `code`, so the old reading blocks; seeing exit 0 needs the binding.
        """
        self._two_plan_repo(
            tmp_path, branch_type="designer-handoff", pointer_type="code"
        )
        result = _run_stop(
            tmp_path, status=_CODE_DIFF, symbolic_ref="fix/unrelated-name"
        )
        assert result.returncode == 0, (
            "no plan claims this branch, so none governs it and no Critic gate "
            f"arms. stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC" not in result.stderr
        assert "designer-handoff" not in result.stderr, (
            "the claimed plan's carveout must not be what let this through"
        )

    def test_a_broken_binding_fails_closed_and_says_why(self, tmp_path):
        """Two live plans claiming one branch is a BROKEN binding (BR5): no plan
        can be chosen, so none may be chosen by precedence — and authority fails
        closed. The gate arms as a bound plan's would, no claimant's carveout
        applies (both declare `designer-handoff` here, so honouring either one
        would let this through), and the block names the reason."""
        self._two_plan_repo(
            tmp_path, branch_type="designer-handoff", pointer_type="designer-handoff"
        )
        pointed = tmp_path / ".prawduct" / "artifacts" / "build-plan.md"
        pointed.write_text(
            pointed.read_text().replace("scope: pointed\n", "scope: pointed\nbranch: fix/mine\n")
        )
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="fix/mine")
        assert result.returncode == 2, (
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        # The note is wrapped to the block's width; compare its words.
        block = " ".join(result.stderr[result.stderr.index("CRITIC REVIEW"):].split())
        assert "plan binding for this checkout is broken" in block
        assert "2 live plans claim `fix/mine`" in block

    def test_the_legacy_window_still_serves_the_conventional_plan(self, tmp_path):
        """The other half of the fallback's demotion (MG3): while NO plan in the
        repo declares `branch:`, the conventional plan still governs every
        branch — so a pre-claims repo keeps its gate until it binds."""
        self._two_plan_repo(
            tmp_path, branch_type="designer-handoff", pointer_type="code"
        )
        mine = tmp_path / ".prawduct" / "artifacts" / "build-plan-mine.md"
        mine.write_text(mine.read_text().replace("branch: fix/mine\n", ""))
        result = _run_stop(
            tmp_path, status=_CODE_DIFF, symbolic_ref="fix/unrelated-name"
        )
        assert result.returncode == 2, (
            "no claims anywhere → the conventional plan (`code`) governs and the "
            f"Critic gate fires. stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC" in result.stderr

    def test_whether_the_gate_runs_follows_the_branchs_plan_too(self, tmp_path):
        """The gate's WHETHER must read the same plan as its WHAT.

        `has_build_plan` decides whether the CRITIC gate runs at all. It
        resolved through `active_build_plan` while the three chunk-level fields
        beneath it came from the branch's plan — one question answered from two
        places, at the gate that decides whether the rest happen.

        **Narrowed on 2026-09-02 (#685), not weakened: this used to say
        "the reflection and Critic gates", and the reflection half is no longer
        true.** That gate stopped asking whether a plan is active and now asks
        whether this session changed judgeable code, so `has_build_plan` decides
        nothing for it — a planless session with a code diff blocks. The
        assertion below is unchanged and still discriminates, because the
        fixture pre-satisfies reflection; the added negative pins that, so the
        exit code can only have come from the gate this test names.

        This fixture was built to discriminate the box-counting arm: the
        POINTER's plan is entirely ticked and the BRANCH's has an open chunk.
        Since #1051 (ST2) no box is read here at all — `has_build_plan` is
        `plan_status.gate_arms(binding)`, and a plan with every box ticked arms
        exactly as one with none ticked (`TestTheGateArmsOnTheBinding` below
        pins that directly). What this still pins is the WHETHER following the
        branch's binding rather than the pointer.
        """
        prawduct = tmp_path / ".prawduct"
        artifacts = prawduct / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Build Plan\n\n## Status\n- [x] Chunk 01: shipped\n\n"
            "### Chunk 01: shipped\n**Type:** code\n\nBody.\n"
        )
        (artifacts / "build-plan-mine.md").write_text(
            "---\nartifact: build-plan\nscope: mine\nbranch: fix/mine\n---\n\n"
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: in progress\n\n"
            "### Chunk 01: in progress\n**Type:** code\n\nBody.\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        ts = suite_now() - timedelta(seconds=60)
        (prawduct / ".session-start").write_text(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))

        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="fix/mine")
        assert result.returncode == 2, (
            "the branch's plan has an open chunk, so there IS governed work and "
            f"the Critic gate must fire. stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC" in result.stderr
        assert "REFLECTION:" not in result.stderr, (
            "the exit code must come from the Critic gate, not from the "
            f"reflection gate this fixture pre-satisfies. stderr={result.stderr!r}"
        )


# ---------------------------------------------------------------------------
# ST2/ST7 (#1051): the gate arms on the binding, never on chunk progress
# ---------------------------------------------------------------------------


def _bound_plan_repo(tmp_path: Path, *, ticked: tuple[bool, ...], claims: str = "main") -> Path:
    """A plan that CLAIMS ``claims`` (frontmatter `branch:`), with one Status box
    per entry of ``ticked`` and a `code` chunk heading for each. Reflection is
    pre-satisfied, so the Critic gate is the only one in play."""
    prawduct = tmp_path / ".prawduct"
    artifacts = prawduct / "artifacts"
    artifacts.mkdir(parents=True)
    boxes = "".join(
        f"- [{'x' if t else ' '}] Chunk 0{i + 1}: C{i + 1}\n" for i, t in enumerate(ticked)
    )
    bodies = "".join(
        f"### Chunk 0{i + 1}: C{i + 1}\n**Type:** code\n\nBody.\n\n" for i in range(len(ticked))
    )
    (artifacts / "build-plan-unit.md").write_text(
        f"---\nartifact: build-plan\nscope: unit\nbranch: {claims}\n---\n\n"
        f"# Build Plan\n\n## Status\n{boxes}\n## Build Chunks\n\n{bodies}"
    )
    (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
    (prawduct / ".session-git-baseline").write_text("")
    ts = suite_now() - timedelta(seconds=60)
    (prawduct / ".session-start").write_text(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
    return prawduct


class TestTheGateArmsOnTheBinding:
    """`cmd_stop`'s `has_build_plan` is `plan_status.gate_arms(binding)` (ST2).

    Renegotiated in the open: the old predicate was "the bound plan has an
    unticked box, OR project-state.yaml's `build_plan.chunks` lists one that is
    not complete". So ticking the last box disarmed the gate before any review
    had run, and a state record no binding names armed a branch no plan claims.
    Both were inputs a builder edits by hand. Now the gate arms when the binding
    is `bound` to a live plan or `broken`, whatever the boxes say. Its verdict
    is still the session's coverage, so a reviewed tree passes; only arming
    moved. Each case pairs with a control that differs in one input only.
    """

    def test_a_bound_plan_with_every_box_unticked_arms(self, tmp_path):
        _bound_plan_repo(tmp_path, ticked=(False, False))
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 2, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "CRITIC REVIEW" in result.stderr, result.stderr

    def test_a_bound_plan_with_every_box_ticked_still_arms(self, tmp_path):
        """The tick no longer disarms: red against the box-counting rule, which
        read this plan as finished and let unreviewed code stop silently."""
        _bound_plan_repo(tmp_path, ticked=(True, True))
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 2, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "CRITIC REVIEW" in result.stderr, result.stderr

    def test_an_unbound_branch_does_not_arm(self, tmp_path):
        """Control for the two above: the same plan claiming another branch
        closes the legacy window and leaves `main` unbound — no plan governs it."""
        _bound_plan_repo(tmp_path, ticked=(False, False), claims="feature/elsewhere")
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "CRITIC REVIEW" not in result.stderr

    def test_a_broken_binding_arms_with_every_box_ticked(self, tmp_path):
        """Two live plans claiming `main`, both fully ticked: `broken` fails
        closed whatever the boxes say, and the block names why."""
        prawduct = _bound_plan_repo(tmp_path, ticked=(True,))
        rival = prawduct / "artifacts" / "build-plan-rival.md"
        rival.write_text(
            (prawduct / "artifacts" / "build-plan-unit.md").read_text().replace(
                "scope: unit", "scope: rival"
            )
        )
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 2, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        block = " ".join(result.stderr[result.stderr.index("CRITIC REVIEW"):].split())
        assert "plan binding for this checkout is broken" in block

    def test_unfinished_state_chunks_on_an_unbound_branch_arm_nothing(self, tmp_path):
        """ST7, red against develop's rule: `project-state.yaml` lists a chunk
        whose `status` is not complete, and the branch is unbound. The state arm
        made this block; with it gone, a record no binding names arms nothing."""
        prawduct = _bound_plan_repo(tmp_path, ticked=(False,), claims="feature/elsewhere")
        (prawduct / "project-state.yaml").write_text(
            "product:\n  name: demo\nbuild_plan:\n  strategy: s\n  chunks:\n"
            "    - id: 1\n      status: in_progress\n"
        )
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "CRITIC REVIEW" not in result.stderr


class TestTheCarveoutReadsTheFirstOpenChunk:
    """The `Type:` carveout reads the CURRENT chunk's type. Since #1051 the
    current chunk is `plan_status.current_chunks(...)[0]`, the first chunk no
    clean review fact certifies, not the first unticked box. Both boxes stay
    unticked here: the box reading names Chunk 01 (`code`) and blocks; the
    fact reading names Chunk 02 (`designer-handoff`) and skips. The control
    without the review fact shows the skip comes from the fact."""

    def _repo(self, tmp_path: Path, *, reviewed: bool) -> Path:
        import sys

        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from lib import evidence

        # The store lives in the clone's git common dir; a real `git init` gives
        # this process one, and the stop subprocess's mock git answers `.git`.
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=str(tmp_path), check=True, timeout=15)
        prawduct = tmp_path / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan-unit.md").write_text(
            "---\nartifact: build-plan\nscope: unit\nbranch: main\n---\n\n"
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: built\n- [ ] Chunk 02: handoff\n\n"
            "## Build Chunks\n\n### Chunk 01: built\n**Type:** code\n\nBody.\n\n"
            "### Chunk 02: handoff\n**Type:** designer-handoff\n\nBody.\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-git-baseline").write_text("")
        ts = suite_now() - timedelta(seconds=60)
        (prawduct / ".session-start").write_text(ts.strftime("%Y-%m-%dT%H:%M:%SZ"))
        if reviewed:
            result = evidence.append_fact(tmp_path, "review", "rev-chunk-01", {
                "scope": "unit", "chunk": "01", "findings": [], "head_commit": "a" * 40,
            })
            assert result["status"] == "appended", result
        return prawduct

    def test_a_reviewed_first_chunk_moves_the_carveout_to_the_next(self, tmp_path):
        self._repo(tmp_path, reviewed=True)
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 0, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "Chunk 02 declares Type: designer-handoff" in result.stdout + result.stderr

    def test_the_control_without_the_review_grades_chunk_01(self, tmp_path):
        self._repo(tmp_path, reviewed=False)
        result = _run_stop(tmp_path, status=_CODE_DIFF, symbolic_ref="main")
        assert result.returncode == 2, f"stdout={result.stdout!r} stderr={result.stderr!r}"
        assert "CRITIC REVIEW" in result.stderr
