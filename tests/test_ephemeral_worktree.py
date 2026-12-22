"""#594 — a disposable agent worktree must not silently strand governance state.

Claude Code gives a subagent dispatched with ``isolation: "worktree"`` its own
git worktree forked from HEAD, of which only the code commit is merged back.
``lib.gitstate.is_ephemeral_worktree`` is the predicate that recognizes one, and
``bin/prawduct-hook``'s pre-dispatch guard turns every ``.prawduct/`` write from
inside one into a loud refusal instead of a write that dies at merge.

The load-bearing tests here are the NEGATIVE ones. ``EnterWorktree`` creates
legitimate, user-requested, long-lived session worktrees under the SAME
``.claude/worktrees/`` parent, and the source bug report proposed detecting on
exactly that parent — which would have silenced governance in every one of them.
A false positive is strictly worse than the bug being fixed, so the
EnterWorktree-shaped cases are pinned as regressions.

Real ``git`` repos, sterile env, mirroring ``tests/test_project_dir_resolution.py``.
"""

from __future__ import annotations

import functools
import importlib.machinery
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import scrubbed_env  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"
sys.path.insert(0, str(ROOT))


@functools.lru_cache(maxsize=1)
def _hook_module():
    """The extensionless hook script, imported for its classification tables.

    SourceFileLoader because the script has a shebang and no ``.py`` extension;
    the module name is not ``__main__``, so its CLI dispatch does not run at
    import. Same idiom as ``test_hook_session_file_registry.py``.
    """
    loader = importlib.machinery.SourceFileLoader("prawduct_hook_ephemeral", str(HOOK))
    spec = importlib.util.spec_from_loader("prawduct_hook_ephemeral", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


#: The apply-gated family, read from the hook's OWN table rather than listed here.
#: A transcribed copy is what this file carried before, and it had drifted by
#: three commands (`lifecycle-repair`, `plan-backfill`, `reanchor`) while its
#: docstring still said "these four" — a green suite over an unpinned classifier,
#: whose failure mode is a read-only dry run refused inside a worktree.
_APPLY_GATED = frozenset(_hook_module()._EPHEMERAL_APPLY_GATED_COMMANDS)


# ---------------------------------------------------------------------------
# Helpers (real git, sterile env)
# ---------------------------------------------------------------------------


def _git_env(repo: Path) -> dict[str, str]:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return scrubbed_env(home)


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True,
        env=_git_env(repo), check=True, timeout=10,
    )


def _init_repo(repo: Path) -> None:
    repo.mkdir(parents=True, exist_ok=True)
    _git(repo, "init", "--quiet", "-b", "main")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "Test")
    _git(repo, "config", "commit.gpgsign", "false")
    prawduct = repo / ".prawduct"
    prawduct.mkdir(exist_ok=True)
    (prawduct / "project-state.yaml").write_text("product_name: Test\n")
    (prawduct / "backlog.md").write_text("# Backlog\n")
    (repo / "seed.txt").write_text("seed\n")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-m", "init", "--quiet")


def _add_worktree(repo: Path, dest: Path, branch: str) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    _git(repo, "worktree", "add", "-q", "-b", branch, str(dest), "HEAD")
    return dest.resolve()


def _agent_worktree(repo: Path, wid: str = "a287823214767feaa") -> Path:
    """The shape Claude Code's Agent tool produces, as observed in the field.

    Both halves are the harness's own: the `agent-<hex>` directory AND the
    `worktree-agent-<hex>` scratch branch. That pairing is what makes the tree
    disposable, so this fixture is the DISPOSABLE case specifically — see
    :func:`_agent_worktree_on_named_branch` for the agent-path tree that is not.
    """
    return _add_worktree(
        repo, repo / ".claude" / "worktrees" / f"agent-{wid}", f"worktree-agent-{wid}"
    )


def _agent_worktree_on_named_branch(
    repo: Path, branch: str = "fix/real-thing", wid: str = "b391f7c0d2e84a15c"
) -> Path:
    """An agent-path worktree holding a REAL named branch (#648).

    The field shape that path-only classification got wrong: four concurrent
    agents in one devcontainer, each with a durable branch checked out under
    `.claude/worktrees/agent-*` (brookstalley/discodon#2213). Nothing about
    such a tree is disposable — the branch is what lands, and it carries the
    whole tree including `.prawduct/`.
    """
    return _add_worktree(
        repo, repo / ".claude" / "worktrees" / f"agent-{wid}", branch
    )


@pytest.fixture
def gitstate():
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lib import gitstate as gs
    return gs


def _hook_env(repo: Path, env_extra: dict[str, str] | None = None) -> dict[str, str]:
    """The sterile env every hook invocation in this file must use.

    Extracted because hand-building it drifted vacuous TWICE: an inherited
    `PRAWDUCT_ALLOW_EPHEMERAL_WRITES` makes a "not refused" assertion pass for
    the wrong reason, and an inherited `CLAUDE_PLUGIN_ROOT` makes the hook print
    BLOCKED from the *skew* guard rather than this one. Both failures look like
    a passing test. One helper, so a third caller cannot diverge.
    """
    env = {**os.environ}
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    env.pop("PRAWDUCT_ALLOW_EPHEMERAL_WRITES", None)
    env["CLAUDE_PROJECT_DIR"] = str(repo)
    env.update(env_extra or {})
    return env


def _run(repo: Path, *args: str, env_extra: dict[str, str] | None = None,
         input: str | None = None, stubs=None):
    """The hook, in this process. `run_hook` strips what `_hook_env` pops (an inherited
    `CLAUDE_PLUGIN_ROOT` or `PRAWDUCT_ALLOW_EPHEMERAL_WRITES`), so the overlay is the rest of
    `_hook_env`: the project dir and the caller's additions."""
    from _hook_inproc import run_hook  # noqa: PLC0415

    return run_hook(
        *args, cwd=repo, env={"CLAUDE_PROJECT_DIR": str(repo), **(env_extra or {})},
        input=input, stubs=stubs,
    )


#: A `gh` that cannot reach GitHub. A service-backed backlog command asks it, and what the real
#: one answers depends on the machine's login and network; a test of the write guard needs neither.
_GH_UNAVAILABLE = {"gh": lambda argv, stdin: (1, "", "gh: not logged in\n")}


def _run_child(repo: Path, *args: str, env_extra: dict[str, str] | None = None):
    """The hook as a real `python3` child, for a test whose subject a shared process cannot
    give: an interpreter that has never imported the plugin's `lib/`."""
    env = _hook_env(repo, env_extra)
    return subprocess.run(
        [sys.executable, str(HOOK), *args],
        cwd=str(repo), capture_output=True, text=True, env=env, timeout=60,
    )


# ---------------------------------------------------------------------------
# The predicate
# ---------------------------------------------------------------------------


class TestPredicatePositive:
    def test_agent_worktree_detected(self, tmp_path, gitstate):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        assert gitstate.is_ephemeral_worktree(wt) == "agent"

    def test_workflow_checkout_detected(self, tmp_path, gitstate):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "wf_abc123", "wf-branch"
        )
        assert gitstate.is_ephemeral_worktree(wt) == "workflow"

    def test_branch_signal_survives_a_directory_rename(self, tmp_path, gitstate):
        """The dir shape is the primary signal; the branch is the fallback, so a
        harness change to directory naming degrades to one more signal rather
        than to silence."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary,
            primary / ".claude" / "worktrees" / "renamed-by-a-future-harness",
            "worktree-agent-a287823214767feaa",
        )
        assert gitstate.is_ephemeral_worktree(wt) == "agent"


class TestBranchIdentityDecides:
    """#648 — the discriminator is what carries the write out, not the path.

    #594 closed a real defect: an `isolation: "worktree"` agent's code commit
    returns while its `.prawduct/` write dies at the merge, so the write is
    stranded and the agent is told it succeeded. That separation is what makes
    a tree disposable — and it exists only for the harness's own scratch
    branch. On a REAL named branch the two are inseparable: the branch is what
    lands, so a `.prawduct/` write on it is carried; and if the branch is
    discarded the code goes with it, leaving nothing silently ungoverned.

    Classifying on the directory alone conflated the two and made the Critic
    gate unsatisfiable for every durable branch worked in an agent worktree.
    """

    def test_agent_path_on_a_named_branch_is_not_ephemeral(self, tmp_path, gitstate):
        """THE #648 regression."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree_on_named_branch(primary)
        assert gitstate.is_ephemeral_worktree(wt) is None

    def test_agent_path_on_the_scratch_branch_is_still_ephemeral(self, tmp_path, gitstate):
        """The other half — #594's defect must not reopen."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        assert gitstate.is_ephemeral_worktree(_agent_worktree(primary)) == "agent"

    def test_workflow_path_stays_path_only_regardless_of_branch(self, tmp_path, gitstate):
        """A workflow stage gets no named branch of its own, so for `wf_*` the
        path IS the identity. Adding the branch conjunct there would classify
        every workflow worktree as durable and reopen #594 for all of them."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "wf_abc123", "feat/looks-real"
        )
        assert gitstate.is_ephemeral_worktree(wt) == "workflow"

    def test_agent_path_with_detached_head_is_ephemeral(self, tmp_path, gitstate):
        """Fail closed. A detached HEAD has no branch to carry a write out, so
        the restrictive answer is the correct one — and it is also what an
        unreadable-git probe degrades to, which must not become an accidental
        way to unlock the guard."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree_on_named_branch(primary, branch="tmp/detach-me")
        _git(wt, "checkout", "--detach", "--quiet")
        assert gitstate.is_ephemeral_worktree(wt) == "agent"

    @pytest.mark.parametrize("branch", [17, b"fix/bytes", object(), True, []])
    def test_a_non_string_branch_normalizes_to_absent_in_the_decision_body(
        self, gitstate, branch
    ):
        """`ephemeral_kind_of` guards BOTH its arguments, not just `path`.

        The function already defends `path` with `try/except TypeError`; before
        this it passed `branch` straight to a regex, so a non-string raised
        from a lib whose convention is to answer rather than raise. Every live
        caller normalized first, which is exactly the arrangement that outlives
        the caller who remembers to.

        The normalized answer is ABSENT, not "not ephemeral" — a malformed
        field lands on the restrictive side, so it can never promote a
        disposable tree to durable. Asserted against the agent path, where the
        two answers actually differ (`"agent"` vs `None`); on a non-worktree
        path both branches return `None` and the test would pass vacuously.
        """
        agent_path = "/repo/.claude/worktrees/agent-abc123"
        assert gitstate.ephemeral_kind_of(agent_path, branch) == "agent"
        assert gitstate.ephemeral_kind_of(agent_path, None) == "agent"
        assert gitstate.ephemeral_kind_of(agent_path, "fix/real-thing") is None


class TestPredicateNegative:
    """A false positive silences governance in a worktree someone is really
    working in — strictly worse than the stranding this predicate prevents."""

    def test_enter_worktree_session_is_not_ephemeral(self, tmp_path, gitstate):
        """THE regression. `EnterWorktree` sites its worktrees under the same
        `.claude/worktrees/` parent; matching on that parent alone (what the
        source report proposed) would refuse every governance write in a
        legitimate, user-requested session worktree."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "my-feature", "feat/my-feature"
        )
        assert gitstate.is_ephemeral_worktree(wt) is None

    def test_enter_worktree_with_nested_name_is_not_ephemeral(self, tmp_path, gitstate):
        """`EnterWorktree` names may carry `/` segments, so the ancestor test must
        not be the whole test at any depth."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "brooks" / "spike", "spike"
        )
        assert gitstate.is_ephemeral_worktree(wt) is None

    def test_named_sibling_worktree_is_not_ephemeral(self, tmp_path, gitstate):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(primary, tmp_path / "wt-feature", "feature")
        assert gitstate.is_ephemeral_worktree(wt) is None

    def test_primary_checkout_is_not_ephemeral(self, tmp_path, gitstate):
        primary = tmp_path / "primary"
        _init_repo(primary)
        assert gitstate.is_ephemeral_worktree(primary.resolve()) is None

    def test_non_git_directory_does_not_raise(self, tmp_path, gitstate):
        plain = tmp_path / "plain"
        plain.mkdir()
        assert gitstate.is_ephemeral_worktree(plain) is None

    def test_agent_shaped_dir_outside_claude_worktrees_is_not_ephemeral(
        self, tmp_path, gitstate
    ):
        """The `.claude/worktrees` ancestor is necessary as well as insufficient —
        a product is free to have a directory called `agent-<hex>`."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(primary, tmp_path / "agent-a287823214767feaa", "feature")
        assert gitstate.is_ephemeral_worktree(wt) is None


class TestPredicateIsCheapOffThePath:
    def test_no_subprocess_when_path_test_fails(self, tmp_path, gitstate, monkeypatch):
        """The guard runs pre-dispatch on EVERY hook invocation, `clear` and
        `stop` included, and NFR § Direction forbids noticeable session-start
        delay. The pure-string ancestor test must therefore gate the git probe:
        outside `.claude/worktrees/` the predicate spawns nothing."""
        def _explode(*args, **kwargs):  # pragma: no cover - must never run
            raise AssertionError("is_ephemeral_worktree spawned a subprocess")

        monkeypatch.setattr(gitstate.subprocess, "run", _explode)
        assert gitstate.is_ephemeral_worktree(tmp_path / "some" / "repo") is None


# ---------------------------------------------------------------------------
# The pre-dispatch guard
# ---------------------------------------------------------------------------


class TestGuardRefusesWrites:
    def test_backlog_write_refuses_and_writes_nothing(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        before = (wt / ".prawduct" / "backlog.md").read_text()

        result = _run(wt, "backlog", "file", "--title", "T", "--body", "B")

        assert result.returncode == 1
        assert "BLOCKED" in result.stderr
        assert "ephemeral agent worktree" in result.stderr
        assert (wt / ".prawduct" / "backlog.md").read_text() == before

    def test_service_backed_backlog_write_is_allowed(self, tmp_path):
        """The other half of the backlog branch, and the reason it exists.

        On the Issues backend every live-backlog op is a network write against
        `--repo owner/repo`. It lands on the server and outlives the worktree,
        so it cannot strand — refusing it would be the false refusal this
        change treats as its worst available outcome. Only the markdown
        backend, which writes `.prawduct/backlog.md` in THIS tree, is refused
        (covered by `test_backlog_write_refuses_and_writes_nothing`).
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        state = primary / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + "backlog_service_repo: owner/repo\n")
        _git(primary, "add", "-A")
        _git(primary, "commit", "-m", "service backend", "--quiet")
        wt = _agent_worktree(primary)

        assert "BLOCKED" not in _run(wt, "backlog", "file", "--title", "T").stderr

    @pytest.mark.parametrize("op", ["export", "restructure-preview"])
    def test_service_backed_local_write_ops_still_refuse(self, tmp_path, op):
        """"Issues backend ⇒ every backlog op is a network call" is FALSE.

        `export`/`restructure-preview` write their output into this tree. The
        service-backed allowance must not cover them, or it reintroduces the
        strand it was carved out to avoid. (`refresh-counts` left this list in
        #624 — its snapshot write is clone-shared; see the test below.)
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        state = primary / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + "backlog_service_repo: owner/repo\n")
        _git(primary, "add", "-A")
        _git(primary, "commit", "-m", "service backend", "--quiet")
        wt = _agent_worktree(primary)

        assert "BLOCKED" in _run(wt, "backlog", op, "--repo", "owner/repo").stderr

    def test_sync_is_not_refused_because_its_write_cannot_strand(self, tmp_path):
        """The session-start cache warm must survive an agent worktree.

        `pick` reaches `sync.incremental_sync` on every invocation and is
        classified read-only because the cache lives under `--git-common-dir`;
        `sync` runs the identical write to the identical path. Blocking one and
        allowing the other made the guard contradict itself, and the failure was
        SILENT — `briefing._spawn_cache_warm` spawns `backlog sync` detached with
        stderr on DEVNULL, so nothing surfaced and the cache simply never warmed
        in the tree where a dispatched reviewer reads it.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        state = primary / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + "backlog_service_repo: owner/repo\n")
        _git(primary, "add", "-A")
        _git(primary, "commit", "-m", "service backend", "--quiet")
        wt = _agent_worktree(primary)

        result = _run(wt, "backlog", "sync", "--repo", "owner/repo", stubs=_GH_UNAVAILABLE)
        assert "BLOCKED" not in result.stderr

    @pytest.mark.parametrize("service_backed", [True, False], ids=["issues", "markdown"])
    def test_refresh_counts_is_not_refused_because_its_write_cannot_strand(
        self, tmp_path, service_backed
    ):
        """#624: `refresh-counts` is decided on the same test as `sync`.

        Its one local write is `snapshot.snapshot_path`, keyed off
        `--git-common-dir` like the cache `sync` writes, so it lands in the clone
        and survives this worktree. The old refusal said the write "is discarded
        when it merges", which was false for it. On BOTH backends — the markdown
        fall-through must not refuse it either.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        if service_backed:
            state = primary / ".prawduct" / "project-state.yaml"
            state.write_text(state.read_text() + "backlog_service_repo: owner/repo\n")
            _git(primary, "add", "-A")
            _git(primary, "commit", "-m", "service backend", "--quiet")
        wt = _agent_worktree(primary)
        # Control: the guard IS live in this tree — a local write still refuses.
        assert "BLOCKED" in _run(wt, "backlog", "export", "--repo", "owner/repo").stderr

        result = _run(wt, "backlog", "refresh-counts", "--repo", "owner/repo", stubs=_GH_UNAVAILABLE)
        assert "BLOCKED" not in result.stderr
        assert "discarded when it merges" not in result.stderr

    def test_refusal_names_the_consequence_and_the_override(self, tmp_path):
        """A refusal that does not explain itself just moves the confusion.

        Renegotiated for #1051 (DG2): this was driven through `test-evidence
        record`, which the guard now ADMITS from a scratch tree (it writes only
        a narrowed fact to the shared store — `TestScratchTreeTestEvidence`).
        The refusal's wording is unchanged, so it is pinned on a writer that
        is still refused."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)

        result = _run(wt, "norm-index-scaffold", "--apply")
        stderr = result.stderr

        assert result.returncode == 1
        assert "discarded when it merges" in stderr
        # The message must not overclaim: a review or disposition persists to the
        # clone-shared evidence store and survives the worktree — it covers no
        # branch rather than vanishing, and saying otherwise would teach an agent
        # to distrust a store that did keep its fact.
        assert "clone-shared evidence store" in stderr
        assert "PRAWDUCT_ALLOW_EPHEMERAL_WRITES=1" in stderr

    @pytest.mark.parametrize(
        "argv",
        [
            ("critic-begin", "--mode", "chunk"),
            ("advisory", "dismiss", "some-id"),
            ("disposition", "rev-x", "F1", "--accept", "why"),
            ("norm-index-scaffold", "--apply"),
        ],
    )
    def test_state_writers_refuse(self, tmp_path, argv):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)

        result = _run(wt, *argv)

        # Assert the MESSAGE, not just the exit code. Every command here also
        # exits 1 for its own reasons (missing args, no active review), so a
        # returncode assertion passes with the guard removed entirely and
        # proves nothing — caught by red-verifying this file against a
        # disabled guard.
        assert result.returncode == 1
        assert "BLOCKED" in result.stderr
        assert "ephemeral agent worktree" in result.stderr

    def test_a_delegate_is_told_the_coordinator_runs_the_critic(self, tmp_path):
        """A build delegate dispatched with worktree isolation sits on the
        harness scratch branch, so this guard is what stops it running the
        Critic its brief may have asked for. The refusal must say WHO runs it
        instead — a delegate told only "not here" goes looking for a tree where
        it is allowed. Control: the same command from the coordinator's own
        checkout reaches its own logic, unrefused and unnamed."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)

        refused = _run(wt, "critic-begin", "--mode", "chunk")
        blocked = next(
            (ln for ln in refused.stderr.splitlines() if ln.startswith("BLOCKED")), ""
        )
        assert refused.returncode == 1
        assert "build delegate" in blocked
        assert "the coordinator" in blocked
        assert "runs Critic reviews" in blocked

        unrefused = _run(primary, "critic-begin", "--mode", "chunk")
        assert "BLOCKED" not in unrefused.stderr
        assert "build delegate" not in unrefused.stderr

    @pytest.mark.parametrize(
        "argv",
        [
            ("critic-begin", "--mode", "chunk"),
            ("advisory", "dismiss", "some-id"),
            ("disposition", "rev-x", "F1", "--accept", "why"),
            ("norm-index-scaffold", "--apply"),
            pytest.param(
                ("test-evidence", "record"),
                marks=pytest.mark.uncacheable(
                    "its subject is the recorder's own run of `python -m pytest`, a real pytest child"
                ),
            ),
        ],
    )
    def test_state_writers_proceed_on_a_named_branch(self, tmp_path, argv):
        """#648 — the same writers the guard refuses on a scratch branch must
        reach their own logic on a durable one.

        Asserts the REFUSAL did not fire, not that the command succeeded: every
        one of these still exits nonzero here for its own reasons (no active
        review, no such advisory). Conflating the two is how the mirror-image
        test in `test_state_writers_refuse` was found vacuous.

        Matched on `BLOCKED: refusing`, not on the bare phrase "ephemeral agent
        worktree" — that phrase also occurs in the HEAD-snapshot NOTICE, so the
        looser assertion forbade the notice as well, which is precisely the
        regression this change had to avoid. An assertion whose wording quietly
        covers a second, wanted behaviour is how that behaviour gets deleted.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree_on_named_branch(primary)

        stderr = _run(wt, *argv).stderr

        # "BLOCKED" alone, never the bare word "refusing": a writer's own logic
        # may refuse for its own reasons (`test-evidence record` refuses a run
        # whose exit status its report cannot explain), and that is the
        # command reaching its logic, which is what this test asks for.
        assert "BLOCKED" not in stderr

    def test_a_durable_agent_worktree_still_gets_the_snapshot_notice(self, tmp_path):
        """The refusal and the notice answer DIFFERENT questions — "may I write
        here" versus "how old is what I am reading" — and only the first one
        stops applying on a named branch. The tree is still one the harness
        forked from a commit, so the dispatching session's uncommitted
        artifacts are exactly as invisible in it as in a disposable one.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree_on_named_branch(primary)

        stderr = _run(wt, "test-evidence", "record", "--from-counts",
                      "passed=1", "failed=0", "skipped=0").stderr

        assert "snapshot of the commit it was forked from" in stderr
        # ...and it must not call a durable tree ephemeral while doing so.
        assert "ephemeral" not in stderr

    def test_an_enter_worktree_session_gets_no_notice(self, tmp_path):
        """Scope pin. The notice addresses trees the HARNESS forked for an
        agent; an `EnterWorktree` session worktree is the user's own and has
        never carried it. Widening that population is a separate decision, not
        a side effect of #648."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "my-feature", "feat/mine"
        )

        stderr = _run(wt, "test-evidence", "record", "--from-counts",
                      "passed=1", "failed=0", "skipped=0").stderr

        assert "snapshot of the commit it was forked from" not in stderr

    def test_unknown_command_refuses_fail_closed(self, tmp_path):
        """The allowlist is of READS, so a command added later defaults to
        refused here rather than to a silent strand."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        result = _run(wt, "some-future-write-command")
        assert result.returncode == 1
        assert "BLOCKED" in result.stderr


class TestConcurrentLanesDoNotCollide:
    """#649's decider — and the reason #649 closes rather than gets built.

    The upstream report (brookstalley/discodon#2213 §B3) read this as a
    single-slot defect in `.test-evidence.json`: last writer defines the record,
    so a gate vouches for a tree nobody ran. The slot is real, but it is not
    shared — `gates.get_prawduct_dir` is `project_dir / ".prawduct"`, and
    STH-4K7N already resolves `project_dir` per worktree. The overwriting was a
    SYMPTOM of the guard: agent worktrees could not write their own
    `.prawduct/` at all, so every lane's evidence funnelled into the one clone.

    Once the classification is right, lanes separate with no format change. If
    this test ever fails, #649 is a real defect after all and this is the
    concrete failure to build against.
    """

    def test_two_agent_lanes_keep_independent_test_evidence(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        lane_a = _agent_worktree_on_named_branch(
            primary, branch="fix/lane-a", wid="aaaa1111bbbb2222c"
        )
        lane_b = _agent_worktree_on_named_branch(
            primary, branch="fix/lane-b", wid="cccc3333dddd4444e"
        )

        for lane, passed in ((lane_a, "11"), (lane_b, "22")):
            result = _run(
                lane, "test-evidence", "record",
                "--from-counts", f"passed={passed}", "failed=0", "skipped=0",
            )
            assert result.returncode == 0, result.stderr

        import json

        def _passed(tree: Path) -> int:
            return json.loads(
                (tree / ".prawduct" / ".test-evidence.json").read_text()
            )["passed"]

        assert _passed(lane_a) == 11
        assert _passed(lane_b) == 22
        # The clone collects nothing — the failure mode the report described is
        # each lane overwriting one shared record, which would show up here.
        assert not (primary / ".prawduct" / ".test-evidence.json").exists()


class TestGuardAllowsReads:
    @pytest.mark.parametrize("argv", [("version",), ("evidence", "status")])
    def test_read_commands_proceed(self, tmp_path, argv):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        assert "BLOCKED" not in _run(wt, *argv).stderr


    def test_the_apply_gated_family_is_non_empty(self):
        """Both parametrisations below are over `_APPLY_GATED`, so an empty set
        turns each into zero silently-passing cases."""
        assert len(_APPLY_GATED) >= 2, _APPLY_GATED

    @pytest.mark.parametrize("command", sorted(_APPLY_GATED))
    def test_read_only_flag_form_proceeds(self, tmp_path, command):
        """These mutate only under `--apply`; the dry run is a report.

        Parametrized over the whole family because two members once shipped
        missing from the allowlist: their dry runs were refused with a message
        asserting a discarded write, about commands that write nothing. That is
        the false refusal the guard's own comment says it must never produce,
        and it is the fail-closed default's most exposed edge — so the family is
        pinned rather than one representative of it.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        assert "BLOCKED" not in _run(wt, command).stderr

    @pytest.mark.parametrize("command", sorted(_APPLY_GATED))
    def test_apply_form_still_refuses(self, tmp_path, command):
        """The other half of the same branch — `--apply` is the writing form."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        assert "BLOCKED" in _run(wt, command, "--apply").stderr

    @pytest.mark.parametrize(
        "argv",
        [
            ("audit-learnings",),
            ("audit-learnings", "--apply", "--json"),
            ("learnings-obligation",),
            ("learnings-obligation", "--apply"),
            ("check-learnings-pairing", "--json"),
        ],
    )
    def test_the_inert_learnings_verbs_proceed_even_under_apply(self, tmp_path, argv):
        """Their contract is exit 0 for ANY input, and this is the environment
        where that is hardest to keep.

        `--apply` is the case worth pinning: these were apply-gated, so the flag
        was the guard's own signal to refuse, and it is still the flag a copied
        doctor flow passes. A stub that exits 1 here breaks that caller in the
        one tree a dispatched Critic reviewer runs in — a behavioural pin, where
        `tests/test_retired_hook_subcommands.py` pins the source-level
        classification that produces it.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        result = _run(wt, *argv)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "BLOCKED" not in result.stderr

    def test_allowed_command_carries_the_head_snapshot_notice(self, tmp_path):
        """The silence that produced the source report: an isolated agent reads
        every tracked file as a fork-point snapshot. This is the only channel
        that reaches it without the dispatcher's cooperation."""
        stderr = _run(_agent_worktree(_seeded(tmp_path)), "version").stderr
        assert "snapshot of the commit it was forked from" in stderr
        assert "your prompt is newer" in stderr


def _all_backlog_ops():
    """The op tuple the CLI dispatches from — so a new op inherits the help rule."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugin"))
    from lib.backlog import cli
    return cli._ALL_OPS


class TestBacklogOpClassificationIsBound:
    """The guard's backlog tables must stay a PARTITION of the CLI's op surface.

    `lib/backlog/cli.py` owns the ops; `bin/prawduct-hook` classifies them into
    read-only, writes-locally, and the implicit service-only remainder. They
    agree today and nothing kept them agreeing — and the drift is asymmetric:
    an op added later that writes locally but is missed in
    `_BACKLOG_LOCAL_WRITE_OPS` is **allowed** on a service-backed repo, because
    the service-backed early return fires before the per-op set. That silently
    reintroduces the stranded write this whole guard exists to refuse, and the
    fail-closed posture does not cover it.

    So the remainder is named here rather than left implicit: adding an op to
    `cli._ALL_OPS` fails this test until someone classifies it, which is the
    decision the drift was skipping.
    """

    #: Ops that only ever talk to the service — no local write, so they cannot
    #: strand and the service-backed allowance covers them correctly.
    #: `file-upstream` is here on the same test — no local write, so it cannot
    #: strand — even though its target is prawduct's own public tracker rather
    #: than the product's service. The guard asks one question and that is it.
    #: Whether an agent worktree should be filing upstream at all is a different
    #: control with a different answer (the op is attended-only, and `cli._WRITE_OPS`
    #: withholds it under an unattended trigger); classifying it as a local write
    #: here to get that effect would misdescribe what it touches.
    SERVICE_ONLY = frozenset({
        "file", "file-upstream", "status", "update", "comment",
        "link", "unlink", "provision", "reconcile-labels", "merge",
    })

    def _tables(self):
        hook = _hook_module()
        return (
            frozenset(hook._EPHEMERAL_READ_ONLY_OPS["backlog"]),
            frozenset(hook._BACKLOG_LOCAL_WRITE_OPS),
        )

    def test_the_three_classifications_partition_the_cli_op_surface(self):
        from lib.backlog import cli

        read_only, local_write = self._tables()
        all_ops = frozenset(cli._ALL_OPS)
        classified = read_only | local_write | self.SERVICE_ONLY

        assert all_ops - classified == frozenset(), (
            "backlog op(s) the ephemeral guard does not classify — decide whether "
            "each writes into THIS tree (add to _BACKLOG_LOCAL_WRITE_OPS, or it "
            "will be ALLOWED on a service-backed repo and strand), is read-only "
            "(_EPHEMERAL_READ_ONLY_OPS['backlog']), or is service-only (add to "
            "this test's SERVICE_ONLY)"
        )
        assert classified - all_ops == frozenset(), (
            "the guard classifies backlog op(s) `cli.run` no longer dispatches"
        )

    @pytest.mark.parametrize(
        "a,b",
        [("read_only", "local_write"), ("read_only", "service_only"),
         ("local_write", "service_only")],
    )
    def test_the_classifications_are_disjoint(self, a, b):
        read_only, local_write = self._tables()
        sets = {"read_only": read_only, "local_write": local_write,
                "service_only": self.SERVICE_ONLY}
        assert sets[a] & sets[b] == frozenset(), (
            f"{a} and {b} both claim an op — one of them is wrong about whether "
            "it writes into this tree"
        )

    @pytest.mark.parametrize("op", sorted(_all_backlog_ops()))
    def test_help_is_a_read_for_every_op_on_every_backend(self, op, tmp_path):
        """Usage is never a write, whatever it is usage FOR.

        The guard classifies by the first positional, and `--help` is not one — so
        without an explicit rule `backlog import --help` reads as the local-writing
        `import` on every backend, and `backlog file --help` falls through to the
        fail-closed remainder on a markdown-backend repo. Both are refusals of a
        command that prints text and exits.

        This is worth a rule rather than an accepted rough edge because of what the
        referent is for: the adapter's instruction surface bounds a model to "the ops
        in the usage table `backlog --help` prints". A bound whose referent cannot be
        reached is not a bound, and the agent likeliest to hit the refusal is one
        working in a worktree it did not create — the case where guessing the op set
        is least safe. The adapter answers `--help` before dispatching an op or
        parsing a flag; this asserts the guard agrees with it.
        """
        hook = _hook_module()
        for service_backed in (True, False):
            project = tmp_path / f"svc-{service_backed}"
            (project / ".prawduct").mkdir(parents=True, exist_ok=True)
            state = "backlog_format_version: 2\n"
            if service_backed:
                state += "backlog_service_repo: owner/repo\n"
            (project / ".prawduct" / "project-state.yaml").write_text(state)

            assert hook._ephemeral_command_writes("backlog", [op, "--help"], project) is False, (
                f"`backlog {op} --help` classified as a write on a "
                f"{'service-backed' if service_backed else 'markdown-backend'} repo"
            )

    def test_a_help_token_in_a_value_slot_is_still_a_write(self, tmp_path):
        """The guard and the adapter must agree on what a help request IS.

        A membership test here would call `backlog import --from --help` a read while
        the adapter treats it as a real import — `--help` fills `--from`'s value slot —
        and the disagreement resolves the unsafe way: a local write waved through in a
        tree that discards it, with the caller told it succeeded. The guard asks the
        adapter instead of re-spelling the rule, so there is one answer.
        """
        hook = _hook_module()
        project = tmp_path / "markdown"
        (project / ".prawduct").mkdir(parents=True)
        (project / ".prawduct" / "project-state.yaml").write_text("backlog_format_version: 2\n")

        assert hook._ephemeral_command_writes(
            "backlog", ["import", "--from", "--help"], project
        ) is True, (
            "`--help` in a value slot read as a help request — the adapter would run "
            "the import, and the guard would have let it strand"
        )

    def test_the_guard_asks_the_adapter_rather_than_re_spelling_its_rule(self):
        """One predicate, so the two cannot drift into disagreeing.

        The guard decides whether to refuse a call before the runner ever sees it. If
        it carries its own notion of what a help request is, the two can disagree —
        and the disagreement resolves the unsafe way, since the guard is the one that
        can wave a write through. Asserting the call site rather than the behaviour is
        deliberate: behaviour tests pass while two copies happen to agree, which is
        exactly the state that precedes the drift.
        """
        source = Path(_hook_module().__file__).read_text(encoding="utf-8")
        assert "_backlog_cli.is_help_request(argv)" in source, (
            "the guard no longer asks the adapter's published predicate — if it has "
            "started deciding for itself what a help request is, the two can disagree"
        )
        assert "_take_global_flag" not in source, (
            "the guard reaches into the adapter's private helper; use the published "
            "`is_help_request` so the rule has one home"
        )

    def test_a_real_op_is_still_classified_when_help_is_absent(self, tmp_path):
        """The floor under the test above: without `--help`, the ops it exercises are
        still judged on their merits. A rule that made every backlog call a read
        would satisfy the parametrized test and destroy the guard."""
        hook = _hook_module()
        project = tmp_path / "markdown"
        (project / ".prawduct").mkdir(parents=True)
        (project / ".prawduct" / "project-state.yaml").write_text("backlog_format_version: 2\n")

        assert hook._ephemeral_command_writes("backlog", ["import"], project) is True
        assert hook._ephemeral_command_writes("backlog", ["file"], project) is True

    @pytest.mark.parametrize("leftover_repo", ["", "backlog_service_repo: owner/repo\n"])
    def test_file_upstream_is_admitted_under_an_external_tracker(self, tmp_path, leftover_repo):
        """Under `backlog_backend: external` the adapter refuses every op before it
        writes, except `file-upstream`, a network write to prawduct's own tracker:
        nothing can strand, so refusing it would be a false refusal. Before #1327 a
        leftover repo admitted it; the external answer must not take that away.
        Local-write ops stay refused. Control: the same op on the markdown backend."""
        hook = _hook_module()
        external = tmp_path / "external"
        (external / ".prawduct").mkdir(parents=True)
        (external / ".prawduct" / "project-state.yaml").write_text(
            leftover_repo + "backlog_backend: external\nbacklog_external_tracker: Jira\n"
        )
        markdown = tmp_path / "markdown"
        (markdown / ".prawduct").mkdir(parents=True)
        (markdown / ".prawduct" / "project-state.yaml").write_text("backlog_format_version: 2\n")

        assert hook._ephemeral_command_writes("backlog", ["file-upstream"], external) is False
        assert hook._ephemeral_command_writes("backlog", ["import"], external) is True
        assert hook._ephemeral_command_writes("backlog", ["file-upstream"], markdown) is True

    def test_the_op_surface_is_the_one_the_unknown_op_message_names(self):
        """`_ALL_OPS` builds that message, so it cannot go stale silently — this
        pins the coupling rather than the list, which would just be a second
        copy of the thing that drifts."""
        from lib.backlog import cli

        source = (ROOT / "lib" / "backlog" / "cli.py").read_text()
        assert "'|'.join(_ALL_OPS)" in source, (
            "the unknown-op message no longer derives from _ALL_OPS — the list "
            "is now free to drift from what `run` dispatches"
        )
        # And the dispatcher really does handle each one (a name in the tuple
        # that `run` never branches on would classify a phantom).
        for op in cli._ALL_OPS:
            assert f'"{op}"' in source, f"{op!r} is in _ALL_OPS but `run` never names it"


class TestGuardScope:
    def test_normal_worktree_is_unaffected(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(primary, tmp_path / "wt-feature", "feature")
        result = _run(wt, "backlog", "list")
        assert "BLOCKED" not in result.stderr
        assert "ephemeral" not in result.stderr

    def test_enter_worktree_session_governs_normally_end_to_end(self, tmp_path):
        """The chunk's acceptance criterion, proved THROUGH the guard.

        `TestPredicateNegative` proves the predicate returns None for an
        EnterWorktree-shaped worktree; that is not the same claim as "the
        command actually runs". This exercises the whole path — a worktree
        living under `.claude/worktrees/` with a non-agent name must be
        governed exactly like the primary checkout, refusal and notice alike.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _add_worktree(
            primary, primary / ".claude" / "worktrees" / "my-feature", "feat/my-feature"
        )

        result = _run(wt, "backlog", "file", "--title", "T", "--body", "B")

        assert "BLOCKED" not in result.stderr
        assert "ephemeral" not in result.stderr

    def test_read_only_backlog_alias_is_not_refused(self, tmp_path):
        """`show` is `get`'s alias; refusing it told a pure read that its write
        had been discarded."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        assert "BLOCKED" not in _run(wt, "backlog", "show", "ABC-1234").stderr

    def test_harness_command_is_exempt_from_the_refusal_but_not_the_notice(self, tmp_path):
        """The carve-out is a hole in the REFUSAL only.

        `clear`/`stop` are the harness's calls, not the agent's — refusing one
        breaks the session outright. But an earlier form returned before the
        detection ran, so those invocations emitted no ephemeral signal at all,
        while the carve-out's own comment justified itself partly by "a human
        driving it who can see the banner". Nothing in the banner or the session
        digest mentions ephemerality, so that channel carried the fact nowhere —
        a justification naming an empty channel reads as coverage the guard does
        not have. The notice is the channel; this pins that it fires.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        result = _run(wt, "clear", "--brief-only")
        assert "BLOCKED" not in result.stderr  # still exempt from the refusal
        assert "snapshot of the commit it was forked from" in result.stderr

    def test_session_start_says_the_notice_once_on_stdout(self, tmp_path):
        """SessionStart's stdout is what reaches the agent; stderr is only logged.

        The notice rides stdout at `clear --session-start` (the one owner,
        `_emit_pre_dispatch_notice`, shared with the skew guard), exactly once,
        and not on stderr where nothing reads it.
        """
        wt = _agent_worktree(_seeded(tmp_path))
        result = _run(wt, "clear", "--session-start", "--brief-only")
        assert result.stdout.count("snapshot of the commit it was forked from") == 1
        assert "snapshot of the commit it was forked from" not in result.stderr
        assert "BLOCKED" not in result.stderr

    @pytest.mark.parametrize("command", ["stop", "subagent-stop"])
    def test_stop_hooks_are_silent_about_the_snapshot(self, tmp_path, command):
        """Stop fires every turn and the agent has nothing to act on: no repeat."""
        wt = _agent_worktree(_seeded(tmp_path))
        result = _run(wt, command)
        for channel in (result.stdout, result.stderr):
            assert "snapshot of the commit it was forked from" not in channel
        assert "BLOCKED" not in result.stderr

    def test_durable_agent_tree_follows_the_same_policy(self, tmp_path):
        wt = _agent_worktree_on_named_branch(_seeded(tmp_path))
        start = _run(wt, "clear", "--session-start", "--brief-only")
        assert start.stdout.count("snapshot of the commit it was forked from") == 1
        assert "snapshot of the commit it was forked from" not in start.stderr
        stop = _run(wt, "stop")
        assert "snapshot of the commit it was forked from" not in stop.stdout + stop.stderr

    def test_override_env_reverses_the_refusal_but_keeps_the_notice(self, tmp_path):
        """The override waives permission to write, not the staleness warning.

        They answer different questions — "may I write here" versus "how old is
        what I am reading" — and a dispatcher who deliberately opted into writing
        has not thereby learned that every tracked file it reads is a fork-point
        snapshot. Silencing both on one env var loses the half nobody opted out of.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        # Driven through a writer the guard still refuses (#1051 admits
        # `test-evidence record`, so it no longer shows the override working);
        # the control shows the refusal is live without the override.
        assert "BLOCKED" in _run(wt, "norm-index-scaffold", "--apply").stderr
        stderr = _run(
            wt, "norm-index-scaffold", "--apply",
            env_extra={"PRAWDUCT_ALLOW_EPHEMERAL_WRITES": "1"},
        ).stderr
        assert "BLOCKED" not in stderr
        assert "snapshot of the commit it was forked from" in stderr

    @pytest.mark.uncacheable(
        "its subject is a fresh interpreter with no importable lib/: in-process, lib is already imported"
    )
    def test_fails_open_when_lib_is_unimportable(self, tmp_path):
        """Bootstrap resilience — the contract `get_project_dir` documents.

        The guard runs BEFORE command dispatch, so a broken or absent plugin
        `lib/` must not crash there. An unguarded `_gitstate()` call here took
        down `test_views`'s import-error path and five binary-skew tests, all of
        which run the hook with no importable `lib/`; failing open is also the
        right answer on the merits, since an install too broken to import cannot
        be classified as ephemeral either.
        """
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        empty_plugin = tmp_path / "no_lib"
        empty_plugin.mkdir()

        result = _run_child(wt, "version", env_extra={"CLAUDE_PLUGIN_ROOT": str(empty_plugin)})

        assert "Traceback" not in result.stderr
        assert "ModuleNotFoundError" not in result.stderr

    def test_harness_invoked_commands_are_never_refused(self, tmp_path):
        """`stop`/`clear` are the harness's, not the agent's. Refusing one would
        break the session rather than protect it."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        # Shares `_run`'s env construction rather than rebuilding it — a
        # hand-built copy here drifted vacuous twice before.
        result = _run(wt, "stop", input="{}")
        assert "BLOCKED" not in result.stderr


def _seeded(tmp_path: Path) -> Path:
    primary = tmp_path / "primary"
    _init_repo(primary)
    return primary


# ---------------------------------------------------------------------------
# The Stop gate's binding in a scratch worktree (#648, #1050 BR6)
# ---------------------------------------------------------------------------

_POINTED_PLAN = (
    "---\nartifact: build-plan\nscope: pointed\n---\n\n"
    "# Build Plan\n\n## Status\n- [ ] Chunk 01: In flight\n\n"
    "### Chunk 01: In flight\n**Type:** code\n\nBody.\n"
)


def _pointer_plan_repo(tmp_path: Path) -> Path:
    """A repo whose plan governs through the `active_build_plan` POINTER and
    declares no `branch:` — the legacy window, where a durable checkout of any
    branch is bound to it. Its one chunk is unticked, so a bound checkout with
    code changes and no review owes the Critic gate."""
    primary = tmp_path / "primary"
    _init_repo(primary)
    prawduct = primary / ".prawduct"
    (prawduct / "artifacts").mkdir(exist_ok=True)
    (prawduct / "artifacts" / "build-plan-pointed.md").write_text(_POINTED_PLAN)
    (prawduct / "project-state.yaml").write_text(
        "product_name: Test\nactive_build_plan: artifacts/build-plan-pointed.md\n"
    )
    # Session files stay out of the porcelain span, as onboarding arranges.
    (primary / ".gitignore").write_text(".prawduct/.*\n")
    _git(primary, "add", "-A")
    _git(primary, "commit", "-m", "plan", "--quiet")
    return primary


def _stop_with_code_changes(wt: Path, tmp_path: Path) -> subprocess.CompletedProcess:
    """Run `stop` in ``wt`` after an uncommitted code change, reflection
    pre-satisfied so the only gate a block can come from is the Critic's. A
    fake `gh` shadows the real one: the PR gate's probe must not reach a
    network from a test."""
    from conftest import SHAPED_REFLECTION  # noqa: PLC0415 — test-local import

    (wt / "src").mkdir(exist_ok=True)
    (wt / "src" / "app.py").write_text("print('work')\n")
    (wt / ".prawduct" / ".session-reflected").write_text(SHAPED_REFLECTION)
    fake_bin = tmp_path / "_fake_bin"
    fake_bin.mkdir(exist_ok=True)
    gh = fake_bin / "gh"
    gh.write_text("#!/bin/bash\necho '[]'\nexit 0\n")
    gh.chmod(0o755)
    return _run(
        wt, "stop", env_extra={"PATH": f"{fake_bin}:{os.environ.get('PATH', '')}"}, input="{}",
        stubs={"gh": lambda argv, stdin: (0, "[]\n", "")},  # the script above, in-process
    )


class TestScratchWorktreeArmsNoCriticGate:
    """A harness scratch worktree is unbound by construction (#1050 BR6).

    #648's trap: forked from a repo whose plan governs through the pointer, a
    scratch tree resolved that plan, armed the Critic gate on its unticked
    chunk, and could satisfy it by no route — `critic-begin` is refused there,
    by design, because the coordinator reviews the merged work. The binding
    answers `unbound` for the scratch tree, so the gate never arms.
    """

    def test_a_scratch_worktree_arms_no_critic_gate(self, tmp_path):
        primary = _pointer_plan_repo(tmp_path)
        wt = _agent_worktree(primary)
        result = _stop_with_code_changes(wt, tmp_path)
        assert "CRITIC" not in result.stderr, (
            "a scratch worktree owes no review, so the Critic gate must not arm "
            f"against the pointer's plan. stderr={result.stderr!r}"
        )
        assert result.returncode == 0, result.stderr

    def test_the_control_a_named_branch_worktree_still_owes_the_review(self, tmp_path):
        """Same repo, same fork point, same change — but the agent-path tree
        holds a REAL branch, which the legacy window binds to the pointer's
        plan. The gate fires, so the scratch case's silence is the binding's
        doing and not a fixture that never reached the gate."""
        primary = _pointer_plan_repo(tmp_path)
        wt = _agent_worktree_on_named_branch(primary)
        result = _stop_with_code_changes(wt, tmp_path)
        assert result.returncode == 2, (
            f"stdout={result.stdout!r} stderr={result.stderr!r}"
        )
        assert "CRITIC REVIEW" in result.stderr


# ---------------------------------------------------------------------------
# DG2 (#1051): `test-evidence record` from a scratch tree → shared store only
# ---------------------------------------------------------------------------

#: `time="0.0"`: the report is written right after the tree is checked out, and
#: the ingest bounds the tree by the run's START (mtime less duration). A run
#: claiming to have begun half a second before its report would have begun
#: before the checkout, so the stamp would rightly be withheld.
_JUNIT_GREEN = (
    '<?xml version="1.0" encoding="utf-8"?>\n<testsuites><testsuite name="s" time="0.0">'
    '<testcase classname="tests.test_a" name="t1"/><testcase classname="tests.test_a" name="t2"/>'
    '<testcase classname="tests.test_a" name="t3"/></testsuite></testsuites>\n'
)


def _store_test_runs(repo: Path) -> list[dict]:
    from lib import evidence

    return evidence.facts_of_kind(evidence.read_facts(repo), "test-run")


class TestScratchTreeTestEvidence:
    """The guard admits `record` on a narrower promise than a read: from a
    harness scratch tree the per-worktree `.test-evidence.json` — which would be
    discarded with the tree — is NOT written, and the run lands in the
    clone-shared store as one `test-run` fact marked `narrowed` with its
    ceiling. A durable (named-branch) agent tree is the control: it writes its
    record exactly as before and its fact is not narrowed."""

    def _report(self, tmp_path: Path) -> Path:
        report = tmp_path / "report.xml"  # outside every tree: not part of the work
        report.write_text(_JUNIT_GREEN)
        return report

    def test_a_scratch_tree_appends_one_narrowed_fact_and_writes_no_record(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        report = self._report(tmp_path)
        before = len(_store_test_runs(primary))

        result = _run(wt, "test-evidence", "record", "--from-junit", str(report))

        assert result.returncode == 0, result.stderr
        assert "BLOCKED" not in result.stderr
        assert "recorded (narrowed, shared store only): 3 passed, 0 failed, 0 skipped" in result.stdout
        assert not (wt / ".prawduct" / ".test-evidence.json").exists()
        runs = _store_test_runs(primary)
        assert len(runs) == before + 1
        body, actor = runs[-1]["body"], runs[-1]["actor"]
        assert body["narrowed"] is True
        assert body["ceiling"] == f"--from-junit {report}"
        assert (body["passed"], body["failed"], body["skipped"]) == (3, 0, 0)
        assert isinstance(body.get("tree"), str) and body["tree"]
        assert Path(actor["worktree"]).resolve() == wt

    def test_a_scratch_trees_line_carries_the_runners_cache_share(self, tmp_path):
        """The narrowed line prints the cache share beside its counts, from a report whose suite
        the runner judged and counted; the report above, with no counts, is the control."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        report = tmp_path / "judged.xml"
        report.write_text(_JUNIT_GREEN.replace(
            "<testcase",
            '<properties><property name="cache.judged" value="true"/>'
            '<property name="cache.served" value="2"/><property name="cache.ran" value="1"/>'
            "</properties><testcase",
            1,
        ))
        control = _run(wt, "test-evidence", "record", "--from-junit", str(self._report(tmp_path)))
        assert "0 skipped in " in control.stdout, control.stdout

        result = _run(wt, "test-evidence", "record", "--from-junit", str(report))

        assert result.returncode == 0, result.stderr
        assert (
            "recorded (narrowed, shared store only): 3 passed, 0 failed, 0 skipped "
            "(66% from cache) in "
        ) in result.stdout, result.stdout + result.stderr

    @pytest.mark.uncacheable(
        "its subject is the recorder's own run of `python -m pytest`, a real pytest child"
    )
    def test_a_live_narrowed_run_records_its_test_paths_as_the_ceiling(self, tmp_path):
        """The delegate's real path: the fallback runner over the files it was
        told to run. The ceiling is the command, so the paths are in it."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        (primary / ".gitignore").write_text(".pytest_cache/\n__pycache__/\n")
        (primary / "tests").mkdir()
        (primary / "tests" / "test_one.py").write_text("def test_one():\n    assert True\n")
        _git(primary, "add", "-A")
        _git(primary, "commit", "-qm", "a test")
        wt = _agent_worktree(primary)

        result = _run(wt, "test-evidence", "record", "--", "-p", "no:cacheprovider", "tests/test_one.py")

        assert result.returncode == 0, result.stderr
        assert "recorded (narrowed" in result.stdout, result.stdout + result.stderr
        assert not (wt / ".prawduct" / ".test-evidence.json").exists()
        body = _store_test_runs(primary)[-1]["body"]
        assert body["narrowed"] is True and body["passed"] == 1
        assert body["ceiling"].endswith("tests/test_one.py")
        assert body["source"] == "run"

    @pytest.mark.parametrize(
        "argv",
        [
            ("--from-counts", "passed=3", "failed=0", "skipped=0"),
            ("--no-rerun",),
        ],
    )
    def test_sources_that_record_no_fact_are_refused_there(self, tmp_path, argv):
        """Neither source records a fact, and from a scratch tree the fact is the
        only write — so they would write nothing and say `recorded`."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        before = len(_store_test_runs(primary))

        result = _run(wt, "test-evidence", "record", *argv)

        assert result.returncode == 2, result.stderr
        assert "records no test-run fact" in result.stderr
        assert "BLOCKED" not in result.stderr
        assert not (wt / ".prawduct" / ".test-evidence.json").exists()
        assert len(_store_test_runs(primary)) == before

    def test_the_durable_tree_control_writes_its_record_and_no_narrowed_fact(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree_on_named_branch(primary)
        report = self._report(tmp_path)

        result = _run(wt, "test-evidence", "record", "--from-junit", str(report))

        assert result.returncode == 0, result.stderr
        assert (wt / ".prawduct" / ".test-evidence.json").is_file()
        assert "narrowed" not in result.stdout
        assert "narrowed" not in _store_test_runs(primary)[-1]["body"]

    def test_test_status_lists_the_narrowed_run_by_tree(self, tmp_path):
        """The coordinator's `test-status` names the delegate's tree, when, the
        counts and the ceiling — one line — and leaves the verdict line first
        and the exit code as the verdict made it. An un-narrowed run (the
        durable control) is not listed."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        scratch = _agent_worktree(primary)
        durable = _agent_worktree_on_named_branch(primary)
        report = self._report(tmp_path)
        assert _run(scratch, "test-evidence", "record", "--from-junit", str(report)).returncode == 0
        assert _run(durable, "test-evidence", "record", "--from-junit", str(report)).returncode == 0
        # Its own code, so the durable tree's run cannot vouch for this one.
        (primary / "own.py").write_text("x = 1\n")

        result = _run(primary, "test-status")

        lines = result.stdout.splitlines()
        assert lines[0].startswith(("stale:", "current")), lines
        assert result.returncode == 1, result.stdout  # no record here: the verdict is unchanged
        assert lines[1].startswith("delegate runs (narrowed")
        listed = [ln for ln in lines[2:] if ln.startswith("  ")]
        assert len(listed) == 1, lines
        assert str(scratch) in listed[0]
        assert "3 passed 0 failed 0 skipped" in listed[0]
        assert f"ceiling: --from-junit {report}" in listed[0]
        assert str(durable) not in result.stdout

    def test_test_status_lists_nothing_extra_when_no_delegate_ran(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        result = _run(primary, "test-status")
        assert "delegate runs" not in result.stdout
        assert len(result.stdout.splitlines()) == 1

    def test_critic_begin_from_a_scratch_tree_is_still_refused(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        result = _run(wt, "critic-begin", "--mode", "chunk", "--chunks", "01,02")
        assert result.returncode == 1
        assert "BLOCKED: refusing `critic-begin`" in result.stderr


class TestPlanImportStatusUnderTheGuard:
    """`plan import-status` previews anywhere and writes only under `--apply`;
    `plan check-claims` is a read."""

    def _plan(self, primary: Path) -> str:
        plan = primary / ".prawduct" / "artifacts" / "build-plan-unit.md"
        plan.parent.mkdir(parents=True, exist_ok=True)
        plan.write_text(
            "---\nartifact: build-plan\nscope: unit\nbranch: main\n---\n\n"
            "## Status\n\n- [x] Chunk 01: a\n\n## Build Chunks\n\n### Chunk 01: a\n"
        )
        _git(primary, "add", "-A")
        _git(primary, "commit", "-qm", "plan")
        return ".prawduct/artifacts/build-plan-unit.md"

    def test_the_preview_and_check_claims_proceed(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        rel = self._plan(primary)
        wt = _agent_worktree(primary)
        preview = _run(wt, "plan", "import-status", rel, "--remove-block")
        assert preview.returncode == 0, preview.stderr
        assert "would write: chunk 01" in preview.stdout
        claims = _run(wt, "plan", "check-claims")
        assert "BLOCKED" not in claims.stderr
        assert claims.returncode == 0, claims.stdout + claims.stderr

    def test_apply_is_refused_and_writes_nothing(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        rel = self._plan(primary)
        wt = _agent_worktree(primary)
        before = (wt / rel).read_bytes()
        result = _run(wt, "plan", "import-status", rel, "--apply", "--remove-block")
        assert result.returncode == 1
        assert "BLOCKED: refusing `plan`" in result.stderr
        assert (wt / rel).read_bytes() == before


class TestPlanRetractUnderTheGuard:
    """`plan retract` appends a `chunk-retracted` fact to the clone-shared
    store, so a scratch tree is refused it; `plan status` stays a read there.
    The refusal is the guard's, before any argument is checked."""

    def test_retract_is_refused_and_status_proceeds(self, tmp_path):
        primary = tmp_path / "primary"
        _init_repo(primary)
        TestPlanImportStatusUnderTheGuard()._plan(primary)
        wt = _agent_worktree(primary)
        refused = _run(wt, "plan", "retract", "01", "--reason", "x")
        assert refused.returncode == 1
        assert "BLOCKED: refusing `plan`" in refused.stderr
        status = _run(wt, "plan", "status", ".prawduct/artifacts/build-plan-unit.md")
        assert "BLOCKED" not in status.stderr
        assert status.returncode == 0, status.stdout + status.stderr


# ---------------------------------------------------------------------------
# `evidence`: one read set decides both pre-dispatch guards
# ---------------------------------------------------------------------------


class TestEvidenceOpsUnderTheGuards:
    """`evidence status|list` read; every other op writes — `ingest` appends to
    the clone's store, `sync` merges and pushes the notes ref, `configure`
    writes `.git/config`. Both guards derive the answer from the hook's one
    read set, so a new op is a write on both sides until it is listed."""

    OPS = ([], ["status"], ["list"], ["list", "--kind", "review"], ["ingest"],
           ["ingest", "--all"], ["sync"], ["sync", "--no-push"], ["configure"],
           ["configure", "--apply"], ["no-such-op"])

    def test_both_guards_give_one_answer_for_every_op(self, tmp_path):
        hook = _hook_module()
        answers = {
            tuple(argv): (
                hook._ephemeral_command_writes("evidence", list(argv), tmp_path),
                hook._is_data_plane_write("evidence", list(argv)),
            )
            for argv in self.OPS
        }
        assert all(a == b for a, b in answers.values()), answers
        writes = {argv for argv, (w, _) in answers.items() if w}
        assert writes == {
            ("ingest",), ("ingest", "--all"), ("sync",), ("sync", "--no-push"),
            ("configure",), ("configure", "--apply"), ("no-such-op",),
        }

    @pytest.mark.parametrize("argv", [("evidence", "sync"), ("evidence", "configure", "--apply")])
    def test_sync_and_configure_are_refused_from_a_scratch_tree(self, tmp_path, argv):
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        result = _run(wt, *argv)
        assert result.returncode == 1
        assert "BLOCKED: refusing `evidence`" in result.stderr

    def test_the_refusal_states_its_real_reason_for_a_store_write(self, tmp_path):
        """A store or `.git` write outlives the tree, so "discarded when it
        merges" would be false here. The refusal says what it protects."""
        primary = tmp_path / "primary"
        _init_repo(primary)
        wt = _agent_worktree(primary)
        refused = _run(wt, "evidence", "ingest").stderr
        assert "BLOCKED: refusing `evidence`" in refused
        assert "discarded when it merges" not in refused
        assert "main checkout" in refused
        assert "PRAWDUCT_ALLOW_EPHEMERAL_WRITES=1" in refused
        # Control: a write into this tree still gets the strand reason.
        other = _run(wt, "norm-index-scaffold", "--apply").stderr
        assert "discarded when it merges" in other
        assert "main checkout" not in other
