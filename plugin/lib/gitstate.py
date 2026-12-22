"""Read-only git + repository-state probes for the prawduct runtime.

Extracted from ``bin/prawduct-hook`` (STH-9V4K, Chunk 2) — the leaf of the hook
decomposition: every other extracted module depends on these probes, and this
module depends on nothing but the standard library. Pure inspection only — no
mutation of git state (the session-start ``git rm --cached`` untracking stays in
the hook). The hook imports this lazily inside the functions that use it
(``_gitstate()``), keeping the hook's top level lib-free; after the Chunk-1
``lib/__init__`` slim, ``from lib import gitstate`` loads only this module.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

#: Git's repository-locating variables (`git help git`, "The Git Repository"; `GIT_PREFIX` and
#: `GIT_QUARANTINE_PATH` are the ones git itself exports to aliases and receive hooks). A hook
#: can run under a git hook, or under a caller that exported them for ANOTHER repository, and a
#: git child aimed at a different repository would then act on, or answer about, that one. Only
#: these are shed: the rest of git's environment (identity, dates, config isolation such as
#: `GIT_CONFIG_GLOBAL`) is the caller's choice and still applies. That includes the limits on
#: discovery, `GIT_CEILING_DIRECTORIES` and `GIT_DISCOVERY_ACROSS_FILESYSTEM`: they name no
#: repository, they only stop git searching upward for one, so shedding them would WIDEN where
#: a git child looks (into a dotfiles repository at `$HOME`, say) rather than aim it.
REPO_LOCATING_ENV = frozenset({
    "GIT_ALTERNATE_OBJECT_DIRECTORIES",
    "GIT_COMMON_DIR",
    "GIT_DIR",
    "GIT_INDEX_FILE",
    "GIT_NAMESPACE",
    "GIT_OBJECT_DIRECTORY",
    "GIT_PREFIX",
    "GIT_QUARANTINE_PATH",
    "GIT_WORK_TREE",
})


def env_without_repo_location(env: "dict[str, str] | None" = None) -> "dict[str, str]":
    """A copy of ``env`` (default ``os.environ``) without :data:`REPO_LOCATING_ENV`, for a git
    child aimed at a repository other than the one an inherited environment may name."""
    source = os.environ if env is None else env
    return {k: v for k, v in source.items() if k not in REPO_LOCATING_ENV}


def get_prawduct_dir(project_dir: Path) -> Path:
    """``.prawduct/`` under the project dir. Local copy of the hook's bootstrap
    helper so this module stays self-contained (lib never imports from bin/)."""
    return project_dir / ".prawduct"


def declared_product_name(prawduct_dir: Path) -> str | None:
    """``product_identity.name`` from ``project-state.yaml``, or ``None`` when
    it is absent, null or an unfilled template placeholder. The one reader of
    that field: the briefing shows it, and :func:`project_label` derives from
    it.

    The value goes through core's comment-then-quote pair: owners annotate this
    line (``name: "acme"  # owner ruling …``), and a bare quote strip kept the
    comment, so every ledger event carried it as the product's label."""
    from .core import strip_scalar_comment, unquote_scalar  # noqa: PLC0415 — lazy: gitstate's top level stays stdlib-only

    state_path = prawduct_dir / "project-state.yaml"
    try:
        content = state_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    in_identity = False
    for line in content.splitlines():
        if not strip_scalar_comment(line):
            continue  # blank or comment-only: YAML does not end a mapping on one
        if "product_identity:" in line:
            in_identity = True
        elif in_identity and line.strip().startswith("name:"):
            val = unquote_scalar(strip_scalar_comment(line.split(":", 1)[1]))
            if val and val.lower() not in ("null", "~") and not val.startswith("{{"):
                return val
            return None
        elif in_identity and not line.startswith(" ") and line.strip():
            return None
    return None


def project_label(project_dir: Path) -> str:
    """The name telemetry records a governed repo under (the ledger's
    ``project``, the review-stats header).

    Not the directory's name. A devcontainer mounts every workspace at one
    fixed path (discodon's at ``/opt/venv``, so every event read ``venv``), and
    a worktree's directory names the worktree, not the product. So, in order:
    the committed ``product_identity.name``; the push remote's repository name
    (:func:`push_remote`, so a lone remote not called ``origin`` counts), which
    a container keeps; the main checkout's directory, which is what a worktree
    shares; and only then the directory itself. Clones of one repository
    therefore share a label, which is the identity the first two carry.
    """
    declared = declared_product_name(get_prawduct_dir(project_dir))
    if declared:
        return re.sub(r"\s+", "-", declared.strip().lower())
    code, url, _err = _git_text(
        project_dir, "config", "--get", f"remote.{push_remote(project_dir)}.url"
    )
    if code == 0 and url:
        name = re.split(r"[/:]", url.rstrip("/"))[-1]
        name = name[:-4] if name.endswith(".git") else name
        if name:
            return name
    common = git_common_dir(project_dir)
    if common is not None and common.name == ".git":
        return common.parent.name
    return project_dir.resolve().name


def _git_toplevel(cwd: Path) -> Path | None:
    """Resolved ``git rev-parse --show-toplevel`` from ``cwd``.

    Returns the work-tree root (the session's *worktree* root when ``cwd`` is
    inside one), or ``None`` when ``cwd`` is not in a git work tree / git is
    unavailable. Never raises — git failures fall through to ``None`` so callers
    can apply their fallback."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(cwd),
            timeout=10,
        )
        if result.returncode != 0:
            return None
        out = result.stdout.strip()
        return Path(out).resolve() if out else None
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        return None


def git_common_dir(cwd: Path) -> Path | None:
    """Resolved shared git common dir for the repo at ``cwd``, or ``None``.

    Public: the kernel-v3 evidence store keys its location off this path
    (kernel-v3-evidence-design.md D1), so it is a load-bearing contract, not
    an internal helper.

    Worktrees of one repository share a single common dir (the real ``.git``),
    so equality of this path is the identity test for "same repository". The
    git output is relative to ``cwd`` in the primary checkout and absolute in a
    linked worktree; ``Path(cwd) / out`` normalizes both (an absolute right
    operand discards the left in pathlib)."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--git-common-dir"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(cwd),
            timeout=10,
        )
        if result.returncode != 0:
            return None
        out = result.stdout.strip()
        if not out:
            return None
        return (Path(cwd) / out).resolve()
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        return None


def resolve_project_dir(env_project_dir: str | None, cwd: Path) -> Path:
    """Resolve the project root to the session's *active git worktree*.

    The harness pins ``CLAUDE_PROJECT_DIR`` to where ``claude`` was launched (the
    primary checkout). A session that moves into a git worktree (``EnterWorktree``
    / ``cd``) operates — and the agent-side skills already write ``.prawduct/``
    state — from the worktree's cwd. If the hooks kept resolving against the
    launch dir, hook-read state and agent-written state would land in *different*
    ``.prawduct/`` trees, breaking the Stop / cumulative-critic / critic-mode
    gates for worktree work (STH-4K7N). Resolving here against the worktree
    toplevel of ``cwd`` keeps both sides on the same tree.

    Resolution:
      1. If ``cwd`` is not in a git work tree → ``env_project_dir`` (today's
         behavior), or ``cwd`` when the env var is unset.
      2. If the env pin is unset → the work-tree toplevel of ``cwd``.
      3. If the toplevel equals the env pin → the env pin (single-checkout
         fast path; also normalizes launch-in-subdirectory). This is the no-op
         common case.
      4. Otherwise ``cwd``'s work tree differs from the launch dir: follow it
         only when it is a worktree of the *same* repository (shared
         ``--git-common-dir``); an unrelated repo at ``cwd`` honors the env pin.

    Never raises (lib error-handling convention) — every git probe fails open to
    a path."""
    cwd = Path(cwd).resolve()
    env_dir = Path(env_project_dir).resolve() if env_project_dir else None
    top = _git_toplevel(cwd)

    if top is None:
        return env_dir if env_dir is not None else cwd
    if env_dir is None:
        return top
    if top == env_dir:
        return env_dir
    common_cwd = git_common_dir(cwd)
    if common_cwd is not None and common_cwd == git_common_dir(env_dir):
        return top  # worktree of the same repo — follow the session
    return env_dir  # unrelated repo (or undeterminable) — honor the launch pin


# A disposable worktree's directory basename (Claude Code's Agent tool with
# `isolation: "worktree"`) and its branch. Both are observed harness output, and
# both are required to carry the literal `agent-` prefix plus a hex tail.
#
# The prefix is doing load-bearing work, not decoration. `EnterWorktree` creates
# its worktrees under the SAME `.claude/worktrees/` parent, and those are
# legitimate, user-requested, long-lived session worktrees that must keep being
# governed normally. Matching on the parent directory alone — the detection the
# source bug report proposed — would silence governance in every one of them,
# which is a worse failure than the silent strand this predicate exists to
# close. The parent is therefore necessary but never sufficient.
#
# The DIRECTORY is likewise necessary but not sufficient for `agent-`: the
# branch decides, because the branch is what carries a write out of the tree.
# `is_ephemeral_worktree` owns that reasoning; the two patterns below are only
# the harness's naming.
_EPHEMERAL_DIR_PATTERNS = (
    (re.compile(r"^agent-[0-9a-f]{6,}$"), "agent"),
    (re.compile(r"^wf_[0-9a-z_-]{4,}$", re.IGNORECASE), "workflow"),
)
_EPHEMERAL_BRANCH_PATTERN = re.compile(r"^worktree-agent-[0-9a-f]{6,}$")


def is_scratch_branch(name: str | None) -> bool:
    """Whether ``name`` is the harness scratch-branch pattern — by name alone.

    The branch half of :func:`ephemeral_kind_of`, for a caller that has a
    branch name and no tree (a branch about to be created or claimed)."""
    return isinstance(name, str) and _EPHEMERAL_BRANCH_PATTERN.match(name) is not None


def under_claude_worktrees(project_dir: Path) -> bool:
    """True when some ancestor pair of ``project_dir`` is ``.claude/worktrees``.

    Pure string work on an already-resolved path — no filesystem access and no
    subprocess. This is deliberately the FIRST test in
    :func:`is_ephemeral_worktree` so the common case (every session that is not
    inside a harness-managed worktree) costs nothing on the hook's hot path.

    Public because :func:`evidence_notes.sent_envelope` must ask the same
    question of a recorded path — a second spelling there drifted looser.
    """
    parts = project_dir.parts
    return any(
        parts[i] == ".claude" and parts[i + 1] == "worktrees"
        for i in range(len(parts) - 2)
    )


def _dir_label(name: str) -> str | None:
    """``"agent"``/``"workflow"``/``None`` from a worktree's basename alone.

    One body for every caller of :data:`_EPHEMERAL_DIR_PATTERNS`, so the
    directory half can never be spelled two ways.
    """
    for pattern, label in _EPHEMERAL_DIR_PATTERNS:
        if pattern.match(name):
            return label
    return None


def ephemeral_kind_of(path: str | Path, branch: str | None) -> str | None:
    """Classify a worktree from its path and branch — no git, no filesystem.

    THE decision function. :func:`is_ephemeral_worktree` probes git for the
    branch and delegates here; :func:`ephemeral_worktree_kind_of_path` passes
    ``branch=None``. Both answers therefore come from one body, which is what
    keeps a live tree and the historical record of that same tree from
    disagreeing about whether it was disposable (#648).

    ``branch=None`` means *unknown or none* — a detached HEAD, a failed probe,
    or a stored record that predates branch capture. It resolves to the
    restrictive answer for an ``agent-`` path: such a tree has no branch that
    could carry a write out, a failing probe must not become a way to unlock
    the guard, and every agent-path fact recorded before this change was in
    fact disposable (the guard refused the durable case), so historical records
    keep exactly the reading they had.

    Why the branch decides at all, and why only for ``agent-``, is in
    :func:`is_ephemeral_worktree`.
    """
    try:
        candidate = Path(path)
    except TypeError:
        return None
    if not under_claude_worktrees(candidate):
        return None
    dir_label = _dir_label(candidate.name)
    if dir_label == "workflow":
        return "workflow"
    # Normalize `branch` HERE, not in each caller. `path` is already defended
    # two lines up, and a decision function that guards one argument but not
    # the other invites exactly the caller that forgets. A non-string reaches
    # the same answer as absent — the restrictive side — so a malformed field
    # can never promote a disposable tree to durable.
    if not isinstance(branch, str) or not branch:
        branch = None
    scratch = is_scratch_branch(branch)
    if dir_label == "agent":
        return "agent" if (branch is None or scratch) else None
    return "agent" if scratch else None


def ephemeral_worktree_kind_of_path(path: str | Path) -> str | None:
    """Classify a worktree PATH alone as disposable, with no branch to consult.

    Exists for readers that must classify a path they cannot probe: an evidence
    fact records ``actor.worktree`` as a string, and by the time anyone reads it
    that worktree is usually deleted, so no live git probe is possible. Path
    shape is the only signal that survives the tree it describes.

    Prefer :func:`ephemeral_kind_of` wherever a recorded branch IS available —
    since #648 the path alone cannot distinguish a disposable agent worktree
    from a durable one, so this answers the restrictive default for both.
    """
    return ephemeral_kind_of(path, None)


def is_ephemeral_worktree(project_dir: Path) -> str | None:
    """``"agent"``/``"workflow"`` when ``project_dir`` is a DISPOSABLE worktree,
    else ``None``.

    Claude Code gives a subagent dispatched with ``isolation: "worktree"`` — and
    a workflow stage — its own git worktree forked from HEAD, of which only the
    code commit is ever merged back. Such a tree is not a peer checkout:
    everything tracked in it is a HEAD snapshot (so a dispatcher's uncommitted
    governing artifacts are invisible there), and anything written into its
    ``.prawduct/`` dies at merge with no trace. :func:`resolve_project_dir`
    resolves it correctly and has no way to know it is disposable; this is that
    missing predicate.

    Distinct from the cross-worktree mismatch guarded separately (issue #221):
    that asks "is this the session's active worktree", which needs persisted
    session-scoped state. This asks "is this worktree disposable", which is a
    property of the tree itself — true even when it IS correctly resolved — so
    it needs no persisted state and cannot answer #221's question.

    Detection is a conjunction: the ``.claude/worktrees`` ancestor locates the
    harness's worktree root, and the ``agent-``/``wf_`` id shape distinguishes a
    disposable tree from an ``EnterWorktree`` session worktree living under the
    same parent (see :data:`_EPHEMERAL_DIR_PATTERNS`).

    **For ``agent-`` the branch is a second conjunct, not a fallback (#648).**
    What makes a tree disposable is that its code commit returns while its
    ``.prawduct/`` write does not — the two are *separated*, so the write
    strands and the agent is told it succeeded. That separation exists only for
    the harness's own scratch branch. On a real named branch the two are
    inseparable: the branch is what lands, so a ``.prawduct/`` write on it is
    carried; and if the branch is discarded the code goes with it, leaving
    nothing silently ungoverned. Classifying an agent-path tree on
    ``fix/whatever`` as disposable refused every governance write on a branch
    someone was really working — making the Critic gate unsatisfiable with no
    workaround short of evicting the worktree (brookstalley/discodon#2213).

    **That inseparability rests on the worktree tool contract (#648).** The
    falsifier is precise: *if the harness ever merges a code commit off a named
    branch while discarding that branch*, the two are separable after all and
    #594's silent-strand defect returns for exactly that case. The contract
    says it does not:

    - The worktree tool surface has **no merge operation**. ``ExitWorktree``
      offers ``keep`` (worktree and branch both stay) and ``remove`` (both go);
      landing the work is ordinary git in the parent session, which
      necessarily goes *through* the branch.
    - ``remove`` **refuses by default on exactly the separable case** —
      uncommitted files, or commits not on the original branch — unless
      ``discard_changes`` is set. Overridden, it destroys the code with the
      branch, which is the assumption's other half rather than its falsifier.
    - A subagent's ``isolation: "worktree"`` tree is auto-cleaned *only if
      unchanged*, so a tree that wrote anything is retained, not reaped.

    **The residual:** this is the tool contract as documented (checked
    2026-09-22), not a guarantee about future harness behaviour — re-check the
    falsifier when worktree handling changes. ``discard_changes: true`` does
    lose a governance write, but loudly, operator-initiated, and taking the
    code with it, which is not the silent strand #594 named.

    An agent-path tree whose branch cannot be read — detached HEAD, git probe
    failure — is disposable. That is the restrictive answer, and it is the
    right one twice over: a detached HEAD has no branch to carry a write out,
    and a failing probe must not become an accidental way to unlock the guard.

    ``wf_`` stays path-only. A workflow stage gets no named branch of its own,
    so there the path IS the identity; adding the branch conjunct would
    classify every workflow worktree as durable.

    The branch is still consulted as a *fallback* when the directory matches
    nothing, so a future harness change to the directory naming degrades to one
    more signal rather than to silence.

    Never raises (lib convention) — every probe inside fails open to ``None``,
    which is today's behavior: govern the tree normally.
    """
    try:
        project_dir = Path(project_dir)
    except TypeError:
        return None
    # Path shape first, and the ancestor test exactly once: the common case (any
    # tree not under `.claude/worktrees`) answers here having spawned no
    # subprocess, which is what keeps this off the hook's hot path.
    if not under_claude_worktrees(project_dir):
        return None

    # Only an `agent-` tree's answer depends on the branch, so only it pays for
    # the `current_branch` subprocess — a workflow worktree stays exactly as
    # cheap as it was. This skips the PROBE, never the decision: the answer
    # still comes from `ephemeral_kind_of` on every path, so there is one body
    # to change and no second copy that could mask a defect in the first.
    needs_branch = _dir_label(project_dir.name) != "workflow"
    return ephemeral_kind_of(
        project_dir, current_branch(project_dir) if needs_branch else None
    )


def git_status_output(project_dir: Path) -> str | None:
    """Return raw `git status --porcelain` output, or None on failure."""
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
        if result.returncode != 0:
            return None
        return result.stdout
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        return None


def _branch_from_head_file(project_dir: Path) -> tuple[bool, str | None]:
    """``(answered, branch)`` read straight out of git's ``HEAD`` file.

    A fast path for :func:`current_branch`, whose subprocess costs ~70 ms of
    process spawn to read one line — enough that the session briefing calls it
    five times and pays a third of a second for it. This reads the same line.

    ``(False, None)`` means **this reader could not answer**, never "no branch":
    the caller falls back to ``git symbolic-ref``, which searches upward from a
    subdirectory, understands ``.git`` layouts this does not, and is the
    definition of correct. Only ``(True, …)`` is an answer — a detached HEAD
    (raw object id) is ``(True, None)``, which is the same ``None`` the
    subprocess reports, reached without spawning it.

    Linked worktrees are handled because that is where this runs most: their
    ``.git`` is a FILE naming the real git dir, and every worktree has its own
    ``HEAD`` inside it, so reading the shared common dir would report the
    primary checkout's branch — a silent wrong-branch answer, which is exactly
    what :func:`current_branch` exists to prevent.
    """
    git_path = project_dir / ".git"
    try:
        if git_path.is_file():
            pointer = git_path.read_text(encoding="utf-8").strip()
            if not pointer.startswith("gitdir:"):
                return (False, None)
            git_dir = Path(pointer[len("gitdir:"):].strip())
            if not git_dir.is_absolute():
                git_dir = project_dir / git_dir
        elif git_path.is_dir():
            git_dir = git_path
        else:
            return (False, None)
        head = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return (False, None)
    prefix = "ref: refs/heads/"
    if head.startswith(prefix):
        return (True, head[len(prefix):].strip() or None)
    if head.startswith("ref: "):
        return (False, None)  # symbolic, but outside refs/heads — let git name it
    return (True, None)  # a raw object id: detached HEAD


def current_branch(project_dir: Path) -> str | None:
    """The current branch name, ``None`` on a detached HEAD or git failure.

    Used to make the tree a review resolved to VISIBLE (PDT-WT9K) — a silent
    wrong-tree review is the failure this surfaces, so a detached/failed probe
    returns ``None`` rather than a misleading value.

    Answers from git's ``HEAD`` file when it can (:func:`_branch_from_head_file`)
    and shells out otherwise. One function, one contract — the fast path either
    produces the same answer or declines to produce one."""
    answered, branch = _branch_from_head_file(project_dir)
    if answered:
        return branch
    try:
        result = subprocess.run(
            ["git", "symbolic-ref", "--quiet", "--short", "HEAD"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
        if result.returncode != 0:
            return None
        branch = result.stdout.strip()
        return branch or None
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        return None


#: Where the host keeps its agents' checkouts, as the line it adds to a clone's
#: ``info/exclude`` for itself.
AGENT_WORKTREES_RULE = b"**/.claude/worktrees/"


def ignore_agent_worktrees(project_dir: Path) -> "str | None":
    """Have git ignore the host's agent worktrees in this clone; the reason when
    it could not, else ``None``.

    Each is another checkout, so its coming or going is no change to this one.
    The host excludes them itself, but not in every clone, and there each one
    read as uncommitted work (#1364). It is git's own rule and not a filter on
    one read, because a dozen reads list untracked files and a builder's
    ``git add -A`` must agree with all of them. ``info/exclude`` is local to
    the clone, so no product commits a line for it."""
    # git judges a path that does not exist as a file, so a `.gitignore` that
    # ignores files and re-includes directories (`*`, `!*/`) reads as ignored
    # here. Such a file outranks the rule below too: nothing here could help it.
    probe = ("check-ignore", "-q", ".claude/worktrees/agent")
    rc, _out = _run_git_text(project_dir, *probe)
    if rc == 0:
        return None
    if rc != 1:
        return "git could not say whether .claude/worktrees/ is ignored"
    common = git_common_dir(project_dir)
    if common is None:
        return "this clone's git directory could not be found"
    path = common / "info" / "exclude"
    try:
        path.parent.mkdir(exist_ok=True)
        held = path.read_bytes() if path.exists() else b""
        if AGENT_WORKTREES_RULE not in held.splitlines():
            with path.open("ab") as fh:
                fh.write((b"\n" if held and not held.endswith(b"\n") else b"") + AGENT_WORKTREES_RULE + b"\n")
    except OSError as exc:
        return f"{path} could not be written ({exc})"
    if _run_git_text(project_dir, *probe)[0] != 0:
        return "a .gitignore in this repo re-includes it, which outranks the clone's own rule"
    return None


def _run_git_text(project_dir: Path, *args: str) -> tuple[int, str]:
    """``(returncode, stdout)`` of one read-only git call; ``(-1, "")`` when git
    could not be run. Never raises. Decodes with ``surrogateescape`` so a path
    or ref that is not valid UTF-8 parses instead of failing the whole call.
    Runs with ``GIT_OPTIONAL_LOCKS=0``: a read must never refresh an index —
    least of all another worktree's, whose index mtime a caller may be reading
    as a sign of life."""
    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return -1, ""
    return result.returncode, result.stdout


def worktree_records(project_dir: Path) -> list[dict] | None:
    """Parse ``git worktree list --porcelain`` into one dict per worktree — the
    one parser every worktree-aware surface reads (#843 Decision 4). Three
    copies had drifted apart on prunable and detached entries, so two lines of
    one briefing could disagree about the same tree. Read with its own git
    call, not ``evidence.run_git``: this module is the low-level home for git
    primitives, and ``evidence`` imports it.

    Keys are the porcelain's own line labels — ``worktree`` (path), ``HEAD``
    (sha), ``branch`` (full ref) — plus valueless markers (``bare``,
    ``detached``, ``locked``, ``prunable``) mapped to ``""``. Read them with
    :func:`record_branch` and :func:`record_is_gone` rather than by hand.

    ``[]`` when ``project_dir`` is not a git repository, the ordinary case for a
    reader that can be pointed anywhere — and the only case, since a real repo
    always lists at least its own worktree. ``None`` when it IS one and git
    still failed (a timeout, a broken repo). Nothing is printed here, because
    only the caller knows what it just lost: the delegate probe and the
    stranded-work scan each name their own consequence, and
    ``briefing._detect_worktrees`` drops its orientation line, since the
    briefing's worktree line already reports the failure. The repo-ness check
    is paid only on the failure path."""
    rc, out = _run_git_text(project_dir, "worktree", "list", "--porcelain")
    if rc != 0:
        in_repo, _out = _run_git_text(project_dir, "rev-parse", "--git-dir")
        return [] if in_repo != 0 else None
    records: list[dict] = []
    current: dict = {}
    for line in out.split("\n"):
        if not line.strip():
            if current:
                records.append(current)
                current = {}
            continue
        key, _sep, value = line.partition(" ")
        # git prints a worktree path raw here, never C-quoted (measured, git 2.54), so it
        # is not decoded; only a newline in a path, which `-z` (git 2.36+) would carry,
        # breaks this record.
        current[key] = value
    if current:
        records.append(current)
    return records


def record_branch(record: dict) -> str | None:
    """The short branch name a worktree record holds, or None when detached or
    bare. Strips exactly ``refs/heads/`` — never a shortening git applies to a
    name that collides with a tag, which would stop it matching the branch."""
    ref = record.get("branch")
    return ref.removeprefix("refs/heads/") if ref else None


def record_is_gone(record: dict) -> bool | None:
    """True when nobody can be working in this worktree: git marks it prunable,
    or its directory no longer exists. None when that cannot be told: a
    permission error, or a LOCKED worktree whose directory is absent — `git
    worktree lock` exists for trees on removable or network storage that is
    simply not mounted now, which is not abandonment. Callers must not treat
    None as gone."""
    if "prunable" in record:
        return True
    try:
        present = Path(record.get("worktree", "")).is_dir()
    except OSError:
        return None
    if not present and "locked" in record:
        return None
    return not present


def held_branches(records: list[dict]) -> set[str]:
    """Branches checked out in a worktree somebody could be working in — the one
    definition of "held" that the stranded-work scans and git hygiene share.

    A worktree whose directory is gone does not hold its branch: git still lists
    it, but nobody can be working there, and counting it would hide exactly the
    work a deleted tree leaves behind. Unreadable (``record_is_gone`` None) is not
    gone, so that branch stays held."""
    held: set[str] = set()
    for record in records:
        branch = record_branch(record)
        if branch and record_is_gone(record) is not True:
            held.add(branch)
    return held


def local_branches(project_dir: Path) -> set[str] | None:
    """Every local branch name, or ``None`` when git could not be asked.

    ``None`` and ``set()`` are deliberately different answers, and the caller
    must keep them apart: this exists to tell an operator that a plan claims a
    branch nobody has, and "I could not list the branches" is not evidence that
    the branch is missing. Treating the two alike would turn a failed probe into
    a confident accusation on every repo where git is unavailable."""
    try:
        result = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads/"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
        if result.returncode != 0:
            return None
        return {line.strip() for line in result.stdout.splitlines() if line.strip()}
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        return None


def ref_is_branch(ref: str, branch: str) -> bool:
    """Whether the full ref name ``ref`` is exactly ``branch``, local or on one
    remote: ``refs/heads/<branch>`` or ``refs/remotes/<remote>/<branch>``.

    ``for-each-ref`` patterns also match by prefix up to a slash
    (``refs/heads/feature`` lists ``refs/heads/feature/x``), so every ref a
    pattern lists is checked for the exact name here. One rule, shared by the
    plan lifecycle observer and the chunk-state probe (#1065), so a branch
    present to one is present to the other."""
    if ref == f"refs/heads/{branch}":
        return True
    prefix = "refs/remotes/"
    if not ref.startswith(prefix) or not ref.endswith(f"/{branch}"):
        return False
    remote = ref[len(prefix) : -len(branch) - 1]
    return bool(remote) and "/" not in remote


def branch_refs(project_dir: Path, branches: "tuple[str, ...]") -> "dict[str, str] | None":
    """``full ref name → object id`` for every local or single-remote ref that is
    exactly one of ``branches`` (:func:`ref_is_branch`), or ``None`` when git
    could not be asked — which, as for :func:`local_branches`, is not evidence
    that the branches are missing."""
    if not branches:
        return {}
    patterns = [p for b in branches for p in (f"refs/heads/{b}", f"refs/remotes/*/{b}")]
    code, out, _err = _git_text(
        project_dir, "for-each-ref", "--format=%(objectname) %(refname)", *patterns
    )
    if code != 0:
        return None
    refs: dict[str, str] = {}
    for line in out.splitlines():
        sha, _sp, ref = line.strip().partition(" ")
        if is_object_id(sha) and any(ref_is_branch(ref, b) for b in branches):
            refs[ref] = sha
    return refs


def _git_text(project_dir: Path, *args: str) -> tuple[int, str, str]:
    """``(returncode, stdout, stderr)`` from one git call, all stripped.

    Returncode ``-1`` means git could not be run at all (missing binary, timeout),
    which callers must keep distinct from a git that ran and said no — the two
    carry different remedies."""
    try:
        result = subprocess.run(
            ["git", *args],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- a missing/hung git is a state to report, not a crash
        return (-1, "", repr(exc))
    return (result.returncode, result.stdout.strip(), result.stderr.strip())


def _rev_count(project_dir: Path, range_spec: str) -> str:
    """``git rev-list --count <range_spec>``, or ``"?"`` when it could not be read.

    Cosmetic: the count sharpens a human sentence and never decides a verdict, so an
    unreadable one degrades to a character rather than changing an answer."""
    code, out, _ = _git_text(project_dir, "rev-list", "--count", range_spec)
    return out if code == 0 and out else "?"


def push_remote(project_dir: Path) -> str:
    """The remote a bare ``git push`` would reach, or ``"origin"`` when it cannot be
    derived. ``origin`` is the fallback and never the assumption: a repo whose single
    remote is named otherwise must not be handed a remedy naming a remote it lacks."""
    code, out, _ = _git_text(project_dir, "remote")
    remotes = [line.strip() for line in out.splitlines() if line.strip()] if code == 0 else []
    if len(remotes) == 1:
        return remotes[0]
    if not remotes or "origin" in remotes:
        return "origin"
    return remotes[0]


def branch_push_state(project_dir: Path, branch: str | None = None) -> dict[str, str]:
    """How a branch stands against the ref a merge of it would take.

    ``branch`` names the subject; ``None`` means the checked-out one. Naming it is what
    lets a merge flow ask about *the PR's* branch rather than about whatever happens to
    be checked out — where an unscoped answer is worse than none, since a green verdict
    about the integration branch reads as the PR being pushed.

    The answer a merge needs and the other gates cannot give: coverage, cumulative-Critic
    and CI all grade a ref that agrees with itself — local HEAD, local HEAD, and the
    pushed tip respectively — so a commit made after the last push is absent from the
    merge while every signal stays green (observed 2026-09-12: a PR merged one commit
    short, caught only by ``git branch -d`` refusing afterwards).

    **Scope, deliberately narrow: this is what the local object database knows.** The
    authoritative head lives on the remote, and reaching it would put a network call under
    a governance verdict, which ``architecture.md``'s local-first norm forbids. So the
    question answered is *"is every commit on this branch also on its upstream ref, as far
    as this clone has been told"* — which is exactly the shape of the defect above, because
    a push updates the tracking ref, so local-ahead can never hide. A remote that moved
    without this clone's knowledge is a different question, and its home is the caller's
    `gh pr view --json headRefOid` comparison.

    The upstream is read from the branch's own config (``%(upstream:short)``) rather than
    assembled as ``origin/<branch>``: that is the ref an argument-less ``git push``
    targets, so it is the ref whose disagreement with HEAD means "not pushed", on any
    repo whose remote is not named ``origin``. It is read via ``for-each-ref`` rather than
    ``rev-parse @{u}`` because ``@{u}`` conflates *no upstream configured* with
    *configured but the tracking ref is gone* — both exit 128, and the second even prints
    a plausible-looking ``@{u}`` on stdout.

    Returns a dict whose ``state`` is one of:

    ``pushed``
        The upstream ref resolves to exactly HEAD.
    ``unpushed-commits``
        The upstream is an ancestor of HEAD: local commits are not on the remote, so a
        merge would drop them. The reported defect.
    ``local-behind-remote``
        HEAD is an ancestor of the upstream: the merge would include commits this clone
        never validated.
    ``diverged``
        Each side carries a commit the other lacks.
    ``no-upstream``
        The branch has no upstream configured, so nothing here says what would be merged.
    ``upstream-ref-missing``
        An upstream is configured but its ref does not exist here (never fetched, or the
        remote branch was deleted — the shape a reused branch lands in after its PR merged).
    ``detached-head``
        No branch is checked out and none was named, so the question has no subject.
    ``no-local-branch``
        A branch was named and this clone does not have it (a fork PR, a PR nobody here
        checked out). Nothing local can be dropped by the merge, so this is a **pass**
        that certifies only that — never that the remote head is the reviewed commit.
    ``git-failed``
        Git could not be run, or could not resolve HEAD (not a work tree, no commits yet).

    Also present: ``branch``, ``upstream``, ``local_sha``, ``upstream_sha``, ``ahead``,
    ``behind`` and ``detail`` — each empty or ``"?"`` where it does not apply.
    Ancestry, not the counts, decides the direction: a count that fails to read must never
    turn one verdict into another, and an ancestry probe that fails to *answer* (any exit
    beyond git's own 0/1) is ``git-failed`` rather than a confident ``diverged`` — the
    difference between "these histories disagree" and "nobody looked" is the whole reason
    the third outcome exists.
    """
    answer = {
        "state": "git-failed",
        "branch": branch or "",
        "upstream": "",
        "local_sha": "",
        "upstream_sha": "",
        "ahead": "?",
        "behind": "?",
        "detail": "",
    }

    # Unconditional, and load-bearing even where its sha goes unused: this is the probe
    # that establishes git RAN and this is a repository with commits. Without it the
    # named-branch path below cannot read its own 128 — `rev-parse --verify
    # refs/heads/<name>` exits 128 both for "no such branch" and for "not a git
    # repository", so an unreadable repo would answer `no-local-branch`, which is a PASS.
    # An unreadable subject reported as a pass is the defect this gate exists to close.
    head_code, head_sha, head_err = _git_text(project_dir, "rev-parse", "HEAD")
    if head_code != 0 or not head_sha:
        answer["detail"] = head_err or "git rev-parse HEAD produced no commit"
        return answer

    if branch is None:
        answer["local_sha"] = head_sha
        # `current_branch` folds a detached HEAD and an unreadable git into one `None`;
        # the successful `rev-parse HEAD` above is what separates them, so by here
        # `None` is detachment and nothing else.
        branch = current_branch(project_dir)
        if not branch:
            answer["state"] = "detached-head"
            return answer
        answer["branch"] = branch
    else:
        ref_code, local_sha, ref_err = _git_text(
            project_dir, "rev-parse", "--verify", f"refs/heads/{branch}^{{commit}}"
        )
        if ref_code == -1:
            # git itself went away between the two calls. Never a pass.
            answer["detail"] = ref_err or "git could not be run"
            return answer
        if ref_code != 0 or not local_sha:
            # Not this clone's branch — and, because the probe above proved the repo is
            # readable, that is now what a 128 here actually means. There is no local
            # commit a merge could drop, which is a real answer to the question asked and
            # the only one that keeps a fork PR mergeable.
            answer["state"] = "no-local-branch"
            return answer
        answer["local_sha"] = local_sha

    local_sha = answer["local_sha"]

    up_code, upstream, up_err = _git_text(
        project_dir, "for-each-ref", "--format=%(upstream:short)", f"refs/heads/{branch}"
    )
    if up_code != 0:
        answer["detail"] = up_err or "git for-each-ref failed"
        return answer
    if not upstream:
        answer["state"] = "no-upstream"
        return answer
    answer["upstream"] = upstream

    ref_code, upstream_sha, ref_err = _git_text(
        project_dir, "rev-parse", "--verify", f"{upstream}^{{commit}}"
    )
    if ref_code == -1:
        # git could not be run here — the named-branch path's arm, mirrored. Not a
        # missing ref, whose remedy (fetch) would send the operator the wrong way.
        answer["detail"] = ref_err or "git could not be run"
        return answer
    if ref_code != 0 or not upstream_sha:
        answer["state"] = "upstream-ref-missing"
        answer["detail"] = ref_err or f"{upstream} does not resolve to a commit"
        return answer
    answer["upstream_sha"] = upstream_sha

    if upstream_sha == local_sha:
        answer["state"] = "pushed"
        return answer

    # `--is-ancestor` answers in its exit code: 0 yes, 1 no, anything else (128, or
    # `_git_text`'s -1 on a missing binary or the timeout) is not an answer. Collapsing
    # the third into "no" is what would report a confident `diverged` — and its
    # integrate-and-push remedy — off a history nobody read.
    remote_code = _git_text(
        project_dir, "merge-base", "--is-ancestor", upstream_sha, local_sha
    )
    local_code = _git_text(
        project_dir, "merge-base", "--is-ancestor", local_sha, upstream_sha
    )
    for code, out, err in (remote_code, local_code):
        if code not in (0, 1):
            answer["detail"] = (
                err or out or "git merge-base --is-ancestor could not answer"
            )
            return answer

    answer["ahead"] = _rev_count(project_dir, f"{upstream}..{local_sha}")
    answer["behind"] = _rev_count(project_dir, f"{local_sha}..{upstream}")
    if remote_code[0] == 0:
        answer["state"] = "unpushed-commits"
    elif local_code[0] == 0:
        answer["state"] = "local-behind-remote"
    else:
        answer["state"] = "diverged"
    return answer


def git_has_changes(project_dir: Path, status_output: str | None = None) -> str:
    """Check if there are uncommitted changes. Returns first changed file or empty string.

    ``status_output`` lets a hot-path caller pass a single ``git status --porcelain``
    capture so the family of probes shares one subprocess (STH-6Q9D); ``None`` (the
    default) computes it, so every existing caller is unaffected.
    """
    output = status_output if status_output is not None else git_status_output(project_dir)
    if output is None:
        return ""
    lines = output.strip().splitlines()
    return lines[0] if lines else ""


# Paths that are framework/session metadata — changes to these should
# never trigger reflection or Critic gates. Plugin-only: product-owned state
# and the committed install reference. The file-sync-era entries
# (``.claude/skills/`` for synced framework skills, ``tools/product-hook``)
# are intentionally absent — a plugin repo never carries them, and a
# product's *own* skill under ``.claude/skills/`` is product code that must
# be gated, not excused. The single canonical copy — ``lib/critic_mode.py``'s
# mirror was consolidated onto this one (STH-2K8R). Public: the kernel-v3
# coverage algebra's judgeability predicate keys off it (chunk 02), so it is
# a load-bearing contract like ``git_common_dir``.
METADATA_PREFIXES = (
    ".prawduct/",
    ".claude/settings.json",
)


def _is_metadata_path(filepath: str) -> bool:
    """Check if a file path is framework/session metadata (not user code)."""
    return any(filepath.startswith(p) for p in METADATA_PREFIXES)


#: git's C-quoting escapes (``quote.c``): the letter after a backslash, and the byte it stands for.
_C_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _read_quoted(text: str, start: int) -> "tuple[str, int] | None":
    """The name a C-quoted token at ``text[start]`` (a ``"``) stands for, and the index after
    its closing quote; ``None`` when the token is not well-formed git quoting."""
    out = bytearray()
    i = start + 1
    while i < len(text):
        char = text[i]
        if char == '"':
            return out.decode("utf-8", "surrogateescape"), i + 1
        if char != "\\":
            out += char.encode("utf-8", "surrogateescape")
            i += 1
            continue
        escape = text[i + 1:i + 2]
        if escape in _C_ESCAPES:
            out.append(_C_ESCAPES[escape])
            i += 2
            continue
        digits = text[i + 1:i + 4]
        if len(digits) == 3 and all(d in "01234567" for d in digits) and int(digits, 8) < 256:
            out.append(int(digits, 8))
            i += 4
            continue
        return None
    return None


def unquote_git_path(text: str) -> str:
    """A path name as git prints it, decoded to the name on disk.

    git C-quotes a name holding a non-ASCII byte, a double quote, a backslash or a control
    character (``core.quotepath``, on by default): ``skills/café.md`` prints as
    ``"skills/caf\\303\\251.md"``. A reader that compares the printed text with names on disk
    misses the file, and a governance reader that misses a file fails open. This is the one
    decoder of that quoting, and its inverse is exact: escapes become their bytes, and the
    bytes are UTF-8 with ``surrogateescape``, as ``os.fsdecode`` reads a name. Text that is not
    one whole well-formed quoted token is returned unchanged, so a reader sees at worst what
    git printed. ``-z`` output is never quoted and needs none of this."""
    if len(text) >= 2 and text[0] == '"':
        read = _read_quoted(text, 0)
        if read is not None and read[1] == len(text):
            return read[0]
    return text


def git_path_lines(stdout: str) -> list[str]:
    """One decoded name per line of a git command that prints a name per line (``diff
    --name-only``, ``ls-files``, ``ls-tree --name-only``, ``log --name-only``, ``grep -l``).
    Split on git's newline only: a quoted name never holds one, and an unquoted name may hold a
    character ``str.splitlines`` also splits on. Blank lines are dropped."""
    return [unquote_git_path(line) for line in stdout.split("\n") if line]


def diff_header_path(line: str) -> "str | None":
    """The new-side name of a ``diff --git a/<old> b/<new>`` header, decoded; ``None`` when
    ``line`` is not a header this can read. git quotes each side on its own (``"a/caf\\303\\251.md"
    "b/caf\\303\\251.md"``), so a quoted new side is read as one token, and an unquoted header
    is read at its midpoint when both sides name the same file, and otherwise (a rename) split at
    its last `` b/``, which is ambiguous only for a renamed name that itself holds `` b/``."""
    prefix = "diff --git "
    if not line.startswith(prefix):
        return None
    rest = line[len(prefix):]
    new_side: "str | None" = None
    if rest.startswith('"'):
        read = _read_quoted(rest, 0)
        if read is not None and rest[read[1]:read[1] + 1] == " ":
            new_side = rest[read[1] + 1:]
    elif rest.endswith('"') and ' "b/' in rest:
        new_side = rest[rest.rindex(' "b/') + 1:]
    elif rest.startswith("a/") and (len(rest) - 5) % 2 == 0 and \
            rest[2:2 + (len(rest) - 5) // 2] == rest[5 + (len(rest) - 5) // 2:] and \
            rest[2 + (len(rest) - 5) // 2:5 + (len(rest) - 5) // 2] == " b/":
        # The same name on both sides, `a/X b/X`: read at the midpoint, because X itself may
        # hold ` b/` (a folder `notes/a b/`), and git does not quote a space.
        new_side = rest[3 + (len(rest) - 5) // 2:]
    elif " b/" in rest:
        new_side = rest[rest.rindex(" b/") + 1:]  # a rename; ambiguous only if a name holds " b/"
    if new_side is None:
        return None
    name = unquote_git_path(new_side)
    if new_side.startswith('"') and name == new_side:
        return None  # a quoted side that is not well-formed quoting
    return name[2:] if name.startswith("b/") and len(name) > 2 else None


def parse_porcelain_line(line: str) -> tuple[str, str | None, str] | None:
    """Parse one ``git status --porcelain`` line into ``(status, src_path, path)``.

    Each name is decoded by :func:`unquote_git_path`, so it is the name on disk. A rename
    (``R`` or ``C`` in either status column) prints ``old -> new``; ``src_path`` is the old
    name, ``None`` otherwise. Only a rename is split on `` -> ``, because git does not quote
    that text and an ordinary name may hold it; a quoted rename source ends at its closing
    quote, so its own `` -> `` never splits it. An unquoted rename source holding `` -> ``
    is the one ambiguous form git prints, and it splits at the first arrow. Returns ``None``
    for a blank or malformed line.
    """
    if len(line) < 4:
        return None
    status = line[:2]
    rest = line[3:].rstrip("\n")
    src_path: str | None = None
    if "R" in status or "C" in status:
        if rest.startswith('"'):
            read = _read_quoted(rest, 0)
            if read is None or rest[read[1]:read[1] + 4] != " -> ":
                return None  # a quoted source that is not well-formed git quoting
            src_path, rest = read[0], rest[read[1] + 4:]
        elif " -> " in rest:
            src_path, rest = rest.split(" -> ", 1)
    path = unquote_git_path(rest)
    if not path:
        return None
    return status, src_path, path


def git_has_session_changes(project_dir: Path, status_output: str | None = None) -> str:
    """Check if non-metadata uncommitted changes differ from session baseline.

    Compares current git status to the baseline captured at session start.
    Ignores .prawduct/ metadata and framework-managed files.
    Returns first new changed file or empty string. Falls back to
    git_has_changes if no baseline exists (backward compat).

    ``status_output`` (STH-6Q9D): an optional pre-captured ``git status
    --porcelain`` snapshot to reuse instead of spawning git again; ``None``
    computes it (unchanged default behavior).
    """
    prawduct_dir = get_prawduct_dir(project_dir)
    baseline_path = prawduct_dir / ".session-git-baseline"

    if not baseline_path.is_file():
        return git_has_changes(project_dir, status_output)

    current = status_output if status_output is not None else git_status_output(project_dir)
    if current is None:
        return ""

    try:
        baseline = baseline_path.read_text(encoding="utf-8", errors="surrogateescape")
    except (UnicodeDecodeError, OSError):
        return ""  # Corrupted baseline — treat as no baseline (safe: permits session end)
    # No whole-output .strip(): it eats the FIRST line's leading status space
    # (" M x" → "M x"), corrupting the fixed-offset porcelain parse. Both sides
    # unstripped (review-fixes Chunk 1).
    baseline_lines = set(baseline.split("\n"))
    current_lines = current.split("\n")

    for line in current_lines:
        if line not in baseline_lines:
            parsed = parse_porcelain_line(line)
            if parsed and not _is_metadata_path(parsed[2]):
                return line

    return ""


# Whether a session's changes are "doc-only" is not answered here: the Stop
# hook reads `gates.session_work_span(...)["judgeable"]`, which applies the one
# judgeability predicate (`coverage_algebra.is_judgeable_path`), and
# coverage_algebra sits above this module in the import DAG.


def _is_framework_tooling(f: Path, project_dir: Path) -> bool:
    """True if ``f`` is Prawduct framework infrastructure shipped into a product
    repo (``tools/product-hook`` or ``tools/lib/*``), not the product's own code.

    Used by the "has product code?" heuristic so that sync-delivered tooling
    doesn't make a freshly-initialized empty repo look like it contains source.
    Deliberately NOT used by the compliance canary's source detection: in the
    framework repo itself these paths ARE the source under test.
    """
    try:
        rel = f.relative_to(project_dir).as_posix()
    except ValueError:
        return False
    return rel == "tools/product-hook" or rel.startswith("tools/lib/")


# "Is this file the product's own code?" is answered by EXCLUSION (#561): a file
# counts unless it is one of the known non-code shapes below. An allowlist of
# source suffixes went dark on every language nobody had listed (`.cs`, `.tsx`,
# `.php`, ...); an unknown file here speaks, and over-firing costs one nudge.
# A repo whose only non-excluded content is config or data (`package.json`, a
# CSV) therefore reads as started — the accepted cost.
_NON_CODE_SUFFIXES = (".md", ".markdown", ".txt", ".rst", ".adoc")
_NON_CODE_STEMS = frozenset({"LICENSE", "LICENCE", "COPYING", "NOTICE", "AUTHORS", "CODEOWNERS"})

# Conventional documentation roots prawduct recognizes — CLAUDE.md (and the
# MIG-6B0R backlog item) both name docs/ and documentation/ as real product-doc
# trees worth keeping on deploy-to-main.
_DOC_ROOTS = ("docs", "documentation")


def _is_non_code_file(f: Path, project_dir: Path) -> bool:
    """True when ``f`` is a known non-code shape (see :data:`_NON_CODE_SUFFIXES`)."""
    name = f.name
    if name.startswith(".") or name == "conftest.py":
        return True
    suffix = f.suffix.lower()
    if suffix in _NON_CODE_SUFFIXES:
        return True
    if f.stem.upper() in _NON_CODE_STEMS:
        return True
    return _is_framework_tooling(f, project_dir)


def _has_product_code(project_dir: Path) -> bool:
    """True if the repo contains the product's OWN source code — not framework
    tooling, not dot-directory state (``.prawduct``, ``.claude``, ``.git``,
    ``.github``, ``.venv``), not vendored deps, not docs. The single definition
    behind the project-preferences CRITICAL, the discovery-capture nudge and the
    ``risk_surfaces`` declaration status.

    Classifies by exclusion (#561), so a language nobody listed still counts.
    Prunes dot-directories and ``node_modules`` at any depth, and the top-level
    documentation roots, at the directory level (STH-6Q9D) so a large tree is
    never enumerated, and short-circuits on the first product-code file.
    """
    root = str(project_dir)
    for dirpath, dirnames, filenames in os.walk(root):
        # Prune in place so os.walk never descends into excluded trees.
        top = dirpath == root
        dirnames[:] = [
            d for d in dirnames
            if not d.startswith(".") and d != "node_modules" and not (top and d in _DOC_ROOTS)
        ]
        for name in filenames:
            if not _is_non_code_file(Path(dirpath) / name, project_dir):
                return True
    return False


def _has_product_definition_work(project_dir: Path) -> bool:
    """True if the repo shows deliberate product-definition work — source code OR
    markdown under a documentation root (``docs/`` or ``documentation/``).
    Distinguishes a repo someone has started building or specifying (worth a
    discovery nudge) from a freshly-onboarded empty repo (silent). A doc root is a
    deliberate user creation — ``init-product`` never scaffolds one — so markdown
    there is a real "product work happened" signal.
    """
    if _has_product_code(project_dir):
        return True
    for root in _DOC_ROOTS:
        d = project_dir / root
        if d.is_dir() and any(p.suffix == ".md" for p in d.rglob("*") if p.is_file()):
            return True
    return False


def _discovery_uncaptured(state_path: Path) -> bool:
    """True if ``project-state.yaml`` still carries BOTH template sentinels for the
    canonical discovery outputs — ``classification.domain`` and
    ``product_definition.vision`` both ``null``. Discovery filling either one
    clears its sentinel, so requiring BOTH is conservative: it fires only when
    discovery clearly never ran, never mid-discovery. Mirrors the parser-free
    substring heuristic the project-preferences unfilled check uses.
    """
    try:
        content = state_path.read_text()
    except (OSError, UnicodeDecodeError):
        return False
    return "\n  domain: null\n" in content and "\n  vision: null\n" in content


def _read_advisory_store(prawduct_dir: Path) -> dict:
    """Read `.prawduct/.advisories.json` (the post-sync nag log).

    Dependency-light standalone reader: the briefing parses the store directly
    rather than importing the bundled advisory_store, so the hot path stays
    robust even on an incomplete plugin install. (cmd_clear's probe step DOES
    import advisory_store to refresh this file before the briefing is assembled.)
    Missing/unreadable/malformed → empty store; never raises (briefing must not
    break on a bad file).
    """
    path = prawduct_dir / ".advisories.json"
    if not path.is_file():
        return {"schema_version": 1, "advisories": []}
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return {"schema_version": 1, "advisories": []}
    if not isinstance(data, dict) or not isinstance(data.get("advisories"), list):
        return {"schema_version": 1, "advisories": []}
    return data


def _git_head_sha(project_dir: Path) -> str:
    """Return current HEAD SHA, or empty string on failure."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
        if result.returncode == 0:
            return result.stdout.strip()
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash hook
        pass
    return ""


#: A git object id in its two real hex widths: SHA-1 (40) and SHA-256 (64).
#: ``fullmatch`` rather than a ``$``-anchored search on purpose — ``$`` also
#: matches before a trailing newline, so ``"<40 hex>\n"`` would pass a check
#: written the obvious way, and a value read from a line-oriented file is
#: exactly where a stray newline comes from.
_OBJECT_ID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def is_object_id(value: object) -> bool:
    """Whether ``value`` is a full-length git object id.

    The shape gate a tree id passes before it may reach a git argv or
    contribute a coverage edge. Tree ids arrive from the evidence store, which
    is a plain append-only file shared by every worktree of the clone, so a
    corrupted or hand-edited fact can put an arbitrary string where a tree id
    belongs. argv is list-form with no shell, so the exposure is a token git
    reads as an OPTION (``--upload-pack=…``) rather than shell injection —
    hardening and clearer failures, not an active hole.

    Abbreviated ids are rejected deliberately: everything prawduct writes is
    full-length, so a short id means the value did not come from here.
    """
    return isinstance(value, str) and _OBJECT_ID_RE.fullmatch(value) is not None


def git_path_is_ignored(project_dir: Path, rel_path: str) -> bool:
    """True if ``rel_path`` is git-ignored within ``project_dir``.

    Used by the build-plan ref-existence check so an intentionally-gitignored
    managed path (e.g. ``.prawduct/.test-evidence.json``) is not flagged as a missing
    deliverable (BLD-4K7P) — such paths are generated/managed and legitimately
    absent from a fresh checkout. Fail-closed: ``git check-ignore`` exits 0 when
    ignored, 1 when not, and 128 on error (e.g. not a git repo); any non-zero or
    exception returns False ("couldn't prove it's ignored"), so a genuinely
    missing path is still flagged rather than silently passed.
    """
    try:
        result = subprocess.run(
            ["git", "check-ignore", "-q", "--", rel_path],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
        return result.returncode == 0
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash the ref check
        return False


def git_paths_ignored(project_dir: Path, rel_paths: "list[str]") -> "set[str]":
    """The git-ignored subset of ``rel_paths``, in ONE ``git check-ignore`` call.

    The batched sibling of :func:`git_path_is_ignored`, for callers on the
    session-start hot path where a subprocess per candidate would be the cost —
    ``clear`` was deliberately taken from 25 git subprocesses to 11, and a
    per-path loop here would put that back on a large monorepo.

    Same fail-closed direction as the single-path form: any error, timeout, or
    unparseable output returns the empty set ("couldn't prove anything is
    ignored"), so a caller that skips ignored paths keeps reporting rather than
    silently dropping them. ``check-ignore`` exits 0 when something matched, 1
    when nothing did, and 128 on error; only 0 carries output worth reading.
    """
    if not rel_paths:
        return set()
    try:
        result = subprocess.run(
            ["git", "check-ignore", "--stdin", "-z"],
            input="\0".join(rel_paths),
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash a best-effort scan
        return set()
    if result.returncode != 0:
        return set()
    return {p for p in result.stdout.split("\0") if p}


def git_ignore_rules(
    project_dir: Path,
    rel_paths: "list[str]",
    env: "dict[str, str] | None" = None,
) -> "dict[str, tuple[str, int, str]] | None":
    """The ignore rule git settles on for each of ``rel_paths``, or ``None`` if git
    could not be asked.

    ``git check-ignore --no-index -v --stdin -z`` in ONE call. ``--no-index`` asks
    "would a rule ignore this path" without regard to whether it is already
    tracked, which is the question the ``.gitignore`` contract poses (a managed
    file that is committed today is still hidden from the next ``git add -A`` of a
    fresh clone). ``-v`` names the deciding rule, so a caller can tell a shared
    ``.gitignore`` from a per-clone exclude.

    Returns ``{path: (source, line, pattern)}`` for every path some pattern
    matched. A path with no matching pattern is absent. A NEGATED match (a
    ``!re-include``) is present with the ``!`` still on ``pattern``: it is the
    deciding rule and the path is NOT ignored, so the caller must read the prefix.

    ``None`` is a different answer from ``{}``: git missing, timed out, or not a
    work tree (exit 128) means "unknown", not "nothing is ignored", and a caller
    that collapsed them would turn a failed probe into a confident claim.

    ``env`` replaces the child's environment when given (a caller aiming at a
    scratch repo must shed an inherited ``GIT_DIR``, or git answers about the
    wrong repository).
    """
    if not rel_paths:
        return {}
    try:
        result = subprocess.run(
            ["git", "check-ignore", "--no-index", "-v", "--stdin", "-z"],
            input="\0".join(rel_paths),
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
            env=env,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode not in (0, 1):
        return None
    fields = result.stdout.split("\0")
    if fields and fields[-1] == "":
        fields.pop()
    if len(fields) % 4 != 0:
        return None
    rules: dict[str, tuple[str, int, str]] = {}
    for i in range(0, len(fields), 4):
        source, line, pattern, path = fields[i : i + 4]
        try:
            rules[path] = (source, int(line), pattern)
        except ValueError:
            return None
    return rules


def git_path_is_tracked(project_dir: Path, rel_path: str) -> bool | None:
    """True if ``rel_path`` is tracked, False if not, ``None`` if git could not
    be asked.

    Three answers, not two, for the same reason :func:`local_branches` returns
    ``None``: "git says this path is untracked" and "I could not run git" are
    different facts, and a caller that collapses them turns a failed probe into a
    confident claim about the repository. Callers keep them apart.

    ``git ls-files`` exits 0 whether or not anything matched — an empty stdout is
    the "untracked" answer — so only a non-zero exit (no repo, no git, a broken
    index) means unknown. The pathspec is sent ``:(literal)`` because ls-files
    matches wildmatch by default: a path containing ``*``, ``?`` or ``[`` would
    otherwise match some *other* file and report it tracked.
    """
    try:
        result = subprocess.run(
            ["git", "ls-files", "-z", "--", f":(literal){rel_path}"],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash a probe
        return None
    if result.returncode != 0:
        return None
    return any(p for p in result.stdout.split("\0"))


def git_merge_attribute(project_dir: Path, rel_path: str) -> str | None:
    """The ``merge`` gitattribute git resolves for ``rel_path``, or ``None``.

    Returns git's own answer verbatim — a driver name such as ``union``, or
    ``unspecified``/``unset`` when no attribute applies — so the caller compares
    against the value it needs rather than re-implementing attribute precedence.
    ``None`` means **git could not be asked** (no repo, no git, unparseable
    output), which is not the same answer as ``unspecified`` and must not be
    read as one.

    Deliberately the *effective* answer for this working copy: it includes
    ``.git/info/attributes`` and the global attributes file, not only the
    committed ``.gitattributes``. What a caller wants to know is what git will
    actually do at merge time here; a per-clone override genuinely protects this
    clone, and only this one.

    ``-z`` output is ``path NUL attr NUL value NUL``, which sidesteps both the
    C-quoting of non-ASCII paths and the ambiguity of the plain format's
    ``path: attr: value`` when the path itself contains a colon. ``check-attr``
    takes pathnames rather than pathspecs, so nothing here is glob-expanded.
    """
    try:
        result = subprocess.run(
            ["git", "check-attr", "-z", "merge", "--", rel_path],
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            cwd=str(project_dir),
            timeout=10,
        )
    except Exception:  # prawduct:allow prawduct/broad-except -- git failure must not crash a probe
        return None
    if result.returncode != 0:
        return None
    fields = result.stdout.split("\0")
    if len(fields) < 3:
        return None
    return fields[2]


def _get_session_changed_files(project_dir: Path, status_output: str | None = None) -> list[str]:
    """Get files changed since session start. Returns list of file paths.

    ``status_output`` (STH-6Q9D): optional pre-captured porcelain snapshot to
    reuse; ``None`` computes it (unchanged default).
    """
    prawduct_dir = get_prawduct_dir(project_dir)
    current = status_output if status_output is not None else git_status_output(project_dir)
    if current is None:
        return []

    baseline_path = prawduct_dir / ".session-git-baseline"
    baseline_lines: set[str] = set()
    if baseline_path.is_file():
        try:
            # Unstripped on both sides — see git_has_session_changes.
            baseline_lines = set(
                baseline_path.read_text(encoding="utf-8", errors="surrogateescape").split("\n")
            )
        except (UnicodeDecodeError, OSError):
            pass  # Corrupted baseline — same stance as the sibling readers above
    changed = []
    for line in current.split("\n"):
        if line and line not in baseline_lines:
            parsed = parse_porcelain_line(line)
            if parsed:
                changed.append(parsed[2])
    return changed
