"""SHA-keyed governance evidence store — kernel v3 (GOV-4C7X plan 1, chunk 01).

The append-only store every v3 gate composes over. Design:
``.prawduct/artifacts/kernel-v3-evidence-design.md`` (D1–D3, D9) — fields were
derived from the ten consumer queries enumerated there, not from the mechanism.

**Location (D1).** ``<git-common-dir>/prawduct/evidence.jsonl`` — the one
filesystem location every worktree of a clone already shares. Never committed
(inside ``.git``), no gitignore contract, isolated between unrelated repos by
construction (R9), lazily initialized (an absent file IS the empty store — no
consumer migration, C9 tier 1).

**Envelope (D2).** One JSON object per line::

    {"schema": 1, "kind": "review", "id": "...", "ts": "...",
     "actor": {"session": ..., "worktree": ..., "plugin": ..., "branch": ...,
               "build": ...},
     "body": {...}}

``schema`` rides on every record so readers can reject-or-skip explicitly
(C7); ``kind`` namespaces the store (:data:`KNOWN_KINDS` is the set written
today; ``promotion`` is reserved for a later constituent plan);
``id`` is fixed at dispatch time so consolidation is idempotent
(CRT-4B7X) and readers dedupe. ``actor`` answers the debugging question
("who wrote this, when, from where, under which plugin") — Q7. Its ``branch``
is OPTIONAL and omitted (never null) when HEAD is detached or unreadable; it
was added by #648 because ``worktree`` alone stopped being able to say whether
a tree was disposable, and no reader can probe a tree that is already deleted.
Its ``build`` is OPTIONAL by the same rule: the plugin checkout's commit sha
(12 hex), ``+dirty`` when the plugin tree has uncommitted changes, omitted when
the plugin is not a git checkout (a marketplace install) or git fails (#1086).

**Keying (D3).** Facts reference *tree SHAs* captured via a temporary index
(``capture_tree``): objects are written to the shared odb, the session's real
index and working tree are never touched (R1 — a reviewer must never mutate
the session under review), and a verbatim commit preserves the tree, so a
pre-commit fact vouches for the commit from any checkout. Verified by the
2026-07-12 D3 spike (plain repo + linked worktree).

**Error posture (D9).** Every path resolves to exactly one of: self-heal (a
torn tail line from a crashed writer — healed by the next append), no-op with
stderr attribution (excluded malformed/unknown records), or loud block left
to the *caller* (no store outside a git repo; schema-ahead records surfaced
in the read result so gates can block with the C7 remedy). No path leaves
state a later reader would mistake for current; exclusion can only make gates
stricter (missing coverage), never looser.

Errors are return values (``{"status": ..., "reason": ...}``) per
project-preferences; exceptions escape only at parse/OS boundaries and are
converted here.
"""

from __future__ import annotations

import atexit
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from . import clock
from . import entropy
from . import gitstate

SCHEMA_VERSION = 1
SUPPORTED_SCHEMAS = frozenset({1})
# Kinds this plugin version writes/understands. Unknown kinds under a
# SUPPORTED schema are kept in the facts list (a newer minor may add kinds —
# Q9 forward-compat); gate consumers filter by the kinds they know, so an
# unknown kind can never satisfy a gate, only coexist.
#
# ``disposition`` records the builder's ACCEPT/FILE answer to a finding that
# was never fixed (``dispositions.py``). It is deliberately a separate kind
# from ``resolution``: only ``resolution`` facts with a resolving disposition
# can unblock a BLOCKING finding, and the coverage algebra filters on kind
# before reading any body — so no disposition can ever weaken a gate.
#
# ``guard-refusal`` records that a PRE-DISPATCH GUARD fired — a control that
# declined to spend something (a reviewer, a build) before spending it. It is
# purely observational: no gate reads it, and it CANNOT be read into one,
# because ``coverage_algebra`` derives graph edges from ``kind == "review"``
# facts alone, so a refusal contributes neither an edge nor a node. It lives
# here rather than in the per-worktree governance ledger because these guards
# fire in worktrees that are then deleted — see :func:`append_guard_refusal`.
#
# ``test-run`` records one recorded suite run: the tree it ran against and its
# counts (:func:`append_test_run`). It is how a freshness check finds a green
# run for a tree after the per-worktree ``.test-evidence.json`` has moved on to
# another branch. Like ``guard-refusal`` it is observational to the COVERAGE
# data plane — ``coverage_algebra`` never reads it. Its readers are the
# test-evidence composition (``gates._suite_composition``),
# :func:`newest_suite_run` (through which consolidate waives a failure the base
# tree already had, and checks the reviewed tree's own run accounts for every
# failure), and ``evidence list``, which only displays it.
#
# ``test-command-run`` records one run of ONE declared test command, with its per-test
# results in files beside the store (``suite_ledger``; design:
# ``.prawduct/artifacts/test-evidence-ledger-design.md``). A kind of its own because every
# ``test-run`` reader takes a fact as the whole suite, and one of several commands is not; a
# plugin that does not know this kind lets it coexist and never vouches from it. Observational
# to the coverage data plane, and kept in the clone that ran it, as ``test-run`` is.
#
# ``session-start`` records one session boundary (startup or /clear, never a
# resume) — the denominator that turns a count of Stop-hook blocks or guard
# firings into a per-session rate (:func:`append_session_start`). No gate reads
# it.
#
# ``chunk-imported`` records one ``## Status`` box the MG2 migration converted
# (``{scope, chunk, source: "status-box", imported_at}``), so a ticked box
# keeps answering "done" after the block is removed. Its one reader is
# ``plan_status.chunk_states`` (``plan_status.IMPORTED_KIND``); it spans no
# trees, so the coverage verdict never sees it. Added as a kind, not a schema
# bump: an older reader keeps an unknown kind in the digest and lets it coexist,
# never satisfy a gate (build-plan-chunk-status.md, Level item 2).
#
# ``chunk-retracted`` withdraws one fact's certification of one chunk
# (``{scope, chunk, fact_id, reason, retracted_at}``, written by ``plan
# retract``): facts are never edited, so a wrong certification is answered by a
# new one. Same reader and same footing as ``chunk-imported``; an older reader
# keeps it in the digest and goes on reading the chunk as done, which is what
# that reader did before the retraction existed.
KNOWN_KINDS = frozenset(
    {
        "review",
        "resolution",
        "disposition",
        "guard-refusal",
        "test-run",
        "test-command-run",
        "session-start",
        "chunk-imported",
        "chunk-retracted",
    }
)

#: Kinds the coverage verdict never reads, so their lines are left out of
#: ``coverage_fingerprint`` (:func:`read_facts`). Membership is a claim about
#: ``coverage_algebra.coverage_verdict``'s inputs — review edges and the
#: resolution index — and a kind joins only if that function cannot see it.
OBSERVATIONAL_KINDS = frozenset(
    {
        "guard-refusal",
        "test-run",
        "test-command-run",
        "session-start",
        "chunk-imported",
        "chunk-retracted",
    }
)

#: Kinds whose facts travel between clones on ``refs/notes/prawduct``
#: (:mod:`evidence_notes`). ``review`` and ``resolution`` are what the coverage
#: verdict composes; ``chunk-imported`` and ``chunk-retracted`` ride too because
#: ``plan_status.chunk_states`` reads them, and one made in one clone is
#: otherwise invisible to every other — an unseen retraction leaves those clones
#: certifying the chunk it withdrew. ``disposition`` rides because a finding's
#: answer (ACCEPT, FILE, a free fix) is about the finding, not the clone: left
#: behind, every other clone reports the finding unanswered, re-raises it to its
#: reviewers and sweeps it again. No gate reads one, so carrying it lifts none.
#:
#: The kinds left out each describe the clone that wrote them, and stay in its
#: store: a ``guard-refusal`` is a control firing here, and its yield question
#: is asked per clone (:func:`append_guard_refusal`); a ``test-run`` or ``test-command-run`` is a suite
#: result about the machine and environment that ran it; a ``session-start`` is
#: a session boundary of this clone, the denominator of its per-session rates.
TRANSPORTED_KINDS = frozenset(
    {"review", "resolution", "disposition", "chunk-imported", "chunk-retracted"}
)


def review_anchor(body: object) -> "str | None":
    """The commit a review fact is anchored on: ``head_commit``, else — for a
    dirty-tree review, which records none — ``dispatch_commit``.

    The one home of that rule: the note a fact travels on hangs here, and
    chunk status, lifecycle and the verify anchor all ask the same question.
    ``None`` when the body is not a dict or carries neither; a caller putting
    the answer in a git argv still passes it through ``gitstate.is_object_id``.
    """
    if not isinstance(body, dict):
        return None
    anchor = body.get("head_commit") or body.get("dispatch_commit")
    return anchor if isinstance(anchor, str) and anchor else None


def branch_lineage(
    project_dir: Path, merge_base: str, tip: str = "HEAD", *, ancestry_path: bool = False
) -> "tuple[list[str] | None, str]":
    """The branch's commits from ``merge_base`` to ``tip``, children before
    parents (``--topo-order``), and ``""``; or ``None`` and git's error text.

    The one reader of "this branch's commits", because two questions share the
    range and answer differently after a base sync. The default is
    ATTRIBUTION, ``merge_base..tip``: every commit the branch carries, its
    merges included, so a review taken before a sync stays the branch's after
    it. ``ancestry_path`` is DESCENT, the strict descendants of the merge-base:
    a review the new merge-base is not an ancestor of drops out. A reader
    picks the question by name here, never by re-deriving the argv. In topo
    order the descent list ends at the commit that brought the merge-base in.
    """
    args = ["rev-list", "--topo-order"]
    if ancestry_path:
        args.append("--ancestry-path")
    rc, out, err = run_git(project_dir, *args, f"{merge_base}..{tip}")
    if rc != 0:
        return None, err.strip() or f"git rev-list exited {rc}"
    return out.split(), ""


STORE_SUBDIR = "prawduct"
STORE_BASENAME = "evidence.jsonl"

_GIT_TIMEOUT_DEFAULT = 15
_GIT_TIMEOUT_ENV = "PRAWDUCT_GIT_TIMEOUT"
#: The floor for a call that talks to a remote. The default above is priced
#: for a local disk; a fetch or a ``push --delete`` pays a network round-trip
#: (and possibly a credential helper), which 15s routinely does not cover.
NETWORK_TIMEOUT_FLOOR = 60
#: git subcommands that reach a remote, and so take the network floor.
_NETWORK_SUBCOMMANDS = frozenset({"fetch", "push", "ls-remote", "pull", "clone"})


def network_timeout() -> "tuple[int | None, str | None]":
    """The budget for one call that reaches a remote — git's network legs and
    ``gh`` alike. It is the local budget raised to :data:`NETWORK_TIMEOUT_FLOOR`,
    so ``PRAWDUCT_GIT_TIMEOUT`` still raises it past the floor but cannot drop it
    below; a malformed override is refused here exactly as :func:`_git_timeout`
    refuses it."""
    timeout, unusable = _git_timeout()
    if unusable is not None:
        return None, unusable
    return max(timeout, NETWORK_TIMEOUT_FLOOR), None


def _git_timeout() -> "tuple[int | None, str | None]":
    """The per-call git budget in seconds, or ``(None, reason)`` when the
    environment override is unusable.

    Read per call rather than frozen at import, so an operator on a slow
    filesystem can raise the budget for one invocation without a restart —
    which is the whole point of the knob: a working tree reached over a
    network or bind mount pays mount latency per file, and the default is
    priced for a local disk.

    A malformed override is REFUSED, never silently replaced by the default.
    Someone who set the variable wanted a different budget; quietly restoring
    the default hands them back the timeout they were trying to escape, with
    nothing on screen to say why."""
    raw = os.environ.get(_GIT_TIMEOUT_ENV)
    if raw is None or not raw.strip():
        return _GIT_TIMEOUT_DEFAULT, None
    try:
        value = int(raw.strip())
    except ValueError:
        return None, _attribute_bad_timeout(
            f"{_GIT_TIMEOUT_ENV} is not a whole number of seconds "
            f"({raw.strip()!r}) — set it to a positive integer, or unset it "
            f"for the {_GIT_TIMEOUT_DEFAULT}s default"
        )
    if value <= 0:
        return None, _attribute_bad_timeout(
            f"{_GIT_TIMEOUT_ENV} must be a positive number of seconds, got "
            f"{value} — unset it for the {_GIT_TIMEOUT_DEFAULT}s default"
        )
    return value, None


def _attribute_bad_timeout(reason: str) -> str:
    """Say a refused override out loud, once, and hand the reason back.

    A refusal has to be visible at the SOURCE, not only wherever it first bites.
    Every ``run_git`` call fails while the variable is malformed, and not every
    caller reports the reason — ``coverage`` and ``record_lint`` both read a
    nonzero rc as an honest 'no answer' and go quiet, which is right for a real
    git failure and wrong for a typo in the operator's own environment. Without
    this line an unnoticed `PRAWDUCT_GIT_TIMEOUT=1O` mutes two advisories with
    nothing on screen. Deduped per process: the variable is read on every git
    call, and the tenth identical line teaches nothing."""
    if reason not in _ATTRIBUTED_BAD_TIMEOUTS:
        _ATTRIBUTED_BAD_TIMEOUTS.add(reason)
        print(f"evidence: {reason}", file=sys.stderr)
    return reason


_ATTRIBUTED_BAD_TIMEOUTS: set[str] = set()


def store_path(project_dir: Path) -> Path | None:
    """The clone-shared store path, or ``None`` outside a git repo (callers
    fail loud with their own attribution — there is no fallback location; a
    per-worktree fallback would silently reintroduce the split this store
    exists to fix).

    git is asked once per repository and process, not once per call: a command
    asks for this path many times over, and each ask is a git child. What is
    kept is not the answer but git's agreement with :func:`_repository_at`'s
    reading, so the path is read from the disk every time."""
    here = _repository_at(project_dir)
    if here is not None and here in _confirmed_repositories:
        return Path(here[0]) / STORE_SUBDIR / STORE_BASENAME
    common = gitstate.git_common_dir(project_dir)
    if common is None:
        return None
    if here is not None and here[0] == str(common):
        _confirmed_repositories.add(here)
    return common / STORE_SUBDIR / STORE_BASENAME


#: The :func:`_repository_at` readings git gave the same common directory for in
#: this process.
_confirmed_repositories: "set[tuple]" = set()


def _repository_at(project_dir: Path) -> "tuple | None":
    """The repository whose ``.git`` stands in ``project_dir``, read from the
    disk as it is now: ``(common dir, git dir, .git file, commondir file, HEAD)``,
    the first two resolved and the last three the files' bytes (``None`` where
    there is no such file). ``None`` when only git can say which repository this
    is, and :func:`store_path` then asks it.

    The tuple holds everything git picks the common directory by when it starts
    here. A ``.git`` in the starting directory is the first thing it looks at,
    before any parent and whatever ``GIT_CEILING_DIRECTORIES`` says; it is
    either the git directory or a file naming it (a linked worktree, a
    submodule); a ``commondir`` file in the git directory names the common one;
    and git passes over a directory without a valid ``HEAD``, ``objects`` and
    ``refs``. So a repository made again at the same path, turned into a linked
    worktree, hollowed out or reached through a moved symlink either reads
    differently here, or is one whose common directory is this one.

    ``None`` for a variable that aims git elsewhere
    (:data:`gitstate.REPO_LOCATING_ENV`), and for a directory that holds no
    ``.git`` of its own, where the answer depends on every parent.

    What this does not read is git's reasons to refuse a repository outright (an
    owner it does not trust, a format it does not know). One arising after git
    answered is met by the next git call; it could never move the store."""
    if any(name in os.environ for name in gitstate.REPO_LOCATING_ENV):
        return None
    git_dir = os.path.join(project_dir, ".git")
    pointer = shared = None
    try:
        if not os.path.isdir(git_dir):
            if not os.path.isfile(git_dir):
                return None
            pointer = Path(git_dir).read_bytes()
            if not pointer.startswith(b"gitdir: "):
                return None
            named = os.fsdecode(pointer[len(b"gitdir: "):].rstrip(b"\r\n"))
            git_dir = os.path.join(project_dir, named)
        git_dir = common = os.path.realpath(git_dir)
        if os.path.isfile(os.path.join(git_dir, "commondir")):
            shared = Path(git_dir, "commondir").read_bytes()
            common = os.path.realpath(os.path.join(git_dir, os.fsdecode(shared.rstrip(b"\r\n"))))
        head_file = os.path.join(git_dir, "HEAD")
        if os.path.islink(head_file):
            return None  # git judges a linked HEAD by where it points, not by its bytes
        head = Path(head_file).read_bytes()
        if not all(os.access(os.path.join(common, part), os.X_OK) for part in ("objects", "refs")):
            return None
    except (OSError, ValueError):
        return None
    return common, git_dir, pointer, shared, head


def _plugin_root() -> Path:
    """The plugin tree this module runs from (the directory holding ``VERSION``)."""
    return Path(__file__).resolve().parent.parent


def _plugin_version() -> str | None:
    """The bundled VERSION, nullable — never invented.

    ``UnicodeDecodeError`` beside ``OSError`` because undecodable IS unreadable,
    and :mod:`verdict_cache` derives its memo key from this value — a raise here
    would crash the gate rather than null a field.
    """
    try:
        text = (_plugin_root() / "VERSION").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    return text.strip() or None


#: Length of the commit sha ``actor.build`` records.
BUILD_SHA_LENGTH = 12
#: Suffix on ``actor.build`` when the plugin tree differs from its commit.
BUILD_DIRTY_SUFFIX = "+dirty"
_UNREAD = object()
_build_memo: object = _UNREAD

#: The environment variable that pins the running plugin's build, so a suite need not ask git
#: about the checkout it runs from (that answer moves with every commit, and testament cannot
#: reuse a result that read it). Test-only by name, like ``lib.clock.FROZEN_ENV``: nothing a
#: consumer's shell sets for another reason carries it. Read once, when the memo first fills,
#: so a test that sets :data:`_build_memo` directly still wins.
PINNED_BUILD_ENV = "PRAWDUCT_TEST_ONLY_PINNED_PLUGIN_BUILD"


def read_plugin_build(plugin_root: Path) -> str | None:
    """The build ``plugin_root`` is: its checkout's commit sha (first
    :data:`BUILD_SHA_LENGTH` hex), plus :data:`BUILD_DIRTY_SUFFIX` when the
    plugin tree has uncommitted or untracked-unignored changes. ``None`` when
    it is not a git checkout, or any git call fails or times out.

    A plugin root merely sitting inside some unrelated repository (a home
    directory under version control holding a marketplace copy) must not
    borrow that repository's sha, so the root's own ``VERSION`` has to be a
    tracked file of the checkout. The dirty check is scoped to the plugin
    directory: a dirty sibling outside it did not change the code that ran.
    Runs with ``GIT_OPTIONAL_LOCKS=0``, so it never rewrites that index.
    Never raises (:func:`run_git` converts every failure)."""
    # A hook can run under a git hook, or a caller that exported git's location
    # variables for the PRODUCT repo; git would then answer about the product
    # rather than the plugin checkout.
    env = gitstate.env_without_repo_location()
    # A read must never refresh the checkout's index: this one is often a
    # developer's working tree, where a lock collides with their own git and a
    # rewritten index reads as activity to whatever watches its mtime.
    env["GIT_OPTIONAL_LOCKS"] = "0"
    rc, _, _ = run_git(plugin_root, "ls-files", "--error-unmatch", "--", "VERSION", env=env)
    if rc != 0:
        return None
    rc, out, _ = run_git(
        plugin_root, "status", "--porcelain=v2", "--branch", "--", ".", env=env, strip=False
    )
    if rc != 0:
        return None
    sha, dirty = None, False
    for line in out.splitlines():
        if line.startswith("# branch.oid "):
            sha = line[len("# branch.oid "):].strip()
        elif line and not line.startswith("#"):
            dirty = True
    if not sha or not re.fullmatch(r"[0-9a-f]{40,64}", sha):
        return None  # "(initial)": a checkout with no commit has no build
    return sha[:BUILD_SHA_LENGTH] + (BUILD_DIRTY_SUFFIX if dirty else "")


def _plugin_build() -> str | None:
    """:func:`read_plugin_build` of the running plugin, read once per process:
    the code that runs cannot change under a running process, so neither can
    its build, and a hook appending several facts pays the git calls once."""
    global _build_memo
    if _build_memo is _UNREAD:
        pinned = os.environ.get(PINNED_BUILD_ENV)
        _build_memo = pinned if pinned is not None else read_plugin_build(_plugin_root())
    return _build_memo  # type: ignore[return-value]


def running_plugin_build() -> str | None:
    """The running plugin's build, read once per process (:func:`_plugin_build`), for callers
    outside this module that stamp the same value a fact's ``actor.build`` carries."""
    return _plugin_build()


def _session_epoch(project_dir: Path) -> str | None:
    """The session identity available on disk: the ``.session-start`` marker's
    mtime as UTC ISO. Nullable when no session marker exists (headless probes,
    fixtures) — never invented."""
    marker = gitstate.get_prawduct_dir(project_dir) / ".session-start"
    try:
        mtime = marker.stat().st_mtime
    except OSError:
        return None
    return datetime.fromtimestamp(mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append_fact(
    project_dir: Path, kind: str, fact_id: str, body: dict
) -> dict:
    """Append one fact. Returns ``{"status": "appended", "path", "id"}`` or
    ``{"status": "error", "reason"}``. One ``O_APPEND``-mode ``write()`` keeps
    concurrent appends whole (same idiom as the governance ledger). Unknown
    kinds are rejected — fail-closed at the write boundary, mirroring
    ``ledger-append`` (escape hatches in classification create silent
    failures)."""
    if kind not in KNOWN_KINDS:
        allowed = ", ".join(sorted(KNOWN_KINDS))
        return {
            "status": "error",
            "reason": f"unknown fact kind {kind!r} (this plugin writes: {allowed})",
        }
    if not isinstance(fact_id, str) or not fact_id.strip():
        return {"status": "error", "reason": "fact id must be a non-empty string"}
    if not isinstance(body, dict):
        return {"status": "error", "reason": "fact body must be an object"}
    path = store_path(project_dir)
    if path is None:
        return {
            "status": "error",
            "reason": f"no git repository at {project_dir} — the evidence store "
            "lives in the clone's git common dir and has no fallback location",
        }

    actor = {
        "session": _session_epoch(project_dir),
        "worktree": str(project_dir),
        "plugin": _plugin_version(),
    }
    # `actor.branch` (#648) — additive, and OMITTED (never null) on a detached
    # HEAD or a failed probe. Since #648 the worktree path alone cannot say
    # whether a tree was disposable: an `agent-<hex>` path is disposable on the
    # harness's scratch branch and durable on a real named one. The reader
    # cannot probe a tree that is usually deleted by the time it looks, so the
    # answer has to be captured here, at write time, or it is unavailable
    # forever. Omitted-not-null makes "no branch recorded" mean exactly one
    # thing on read — the historical shape and the unreadable-branch shape
    # agree, and `gitstate.ephemeral_kind_of` lands both on the restrictive
    # answer. No schema version moves: absent is a valid, meaningful state.
    branch = gitstate.current_branch(project_dir)
    if branch:
        actor["branch"] = branch
    # `actor.build` (#1086) — the plugin checkout's commit, same omitted-not-
    # null rule. Every dev build of one version shares `plugin`, so without it
    # facts from different builds are indistinguishable. A marketplace install
    # is no git checkout and records none; its released version identifies it.
    build = _plugin_build()
    if build:
        actor["build"] = build
    envelope = {
        "schema": SCHEMA_VERSION,
        "kind": kind,
        "id": fact_id,
        "ts": clock.now_iso(),
        "actor": actor,
        "body": body,
    }
    failed = _append_line(path, envelope_line(envelope))
    if failed is not None:
        return failed
    # `envelope` is handed back so a caller that forwards the fact (the notes
    # transport) sends the record the store holds rather than a rebuilt one.
    return {"status": "appended", "path": str(path), "id": fact_id, "envelope": envelope}


def envelope_line(envelope: dict) -> str:
    """The store's serialisation of one envelope: one JSON object on one
    newline-terminated line. The one home of that format, shared by the store's
    writers and the notes transport, so a fact read back from a note and
    appended here is byte-identical to the line the note carries — its
    writer's line less the actor's locator fields
    (:func:`evidence_notes.sent_envelope`)."""
    return json.dumps(envelope) + "\n"


def append_envelope(project_dir: Path, envelope: dict) -> dict:
    """Append an envelope another writer built — a fact read from the notes
    transport — as it stands. Returns what :func:`append_fact` returns.

    Unlike :func:`append_fact` it refuses neither an unknown kind nor a schema
    ahead of this reader: the record was valid where it was written, and
    dropping it here would hide a newer plugin's write from the
    ``schema_ahead`` block :func:`read_facts` raises for it. It refuses only a
    record that is not an envelope (no ``kind``/``id``, a non-integer
    ``schema``, a non-object ``body``) — a line :func:`read_facts` would
    exclude anyway. It does not dedupe: the caller holds the store it read and
    decides what is new."""
    if not isinstance(envelope, dict):
        return {"status": "error", "reason": "an envelope must be an object"}
    kind, fact_id, schema = envelope.get("kind"), envelope.get("id"), envelope.get("schema")
    if not isinstance(kind, str) or not kind.strip():
        return {"status": "error", "reason": "envelope kind must be a non-empty string"}
    if not isinstance(fact_id, str) or not fact_id.strip():
        return {"status": "error", "reason": "envelope id must be a non-empty string"}
    if not isinstance(schema, int) or isinstance(schema, bool):
        return {"status": "error", "reason": "envelope schema must be an integer"}
    if not isinstance(envelope.get("body"), dict):
        return {"status": "error", "reason": "envelope body must be an object"}
    path = store_path(project_dir)
    if path is None:
        return {
            "status": "error",
            "reason": f"no git repository at {project_dir} — the evidence store "
            "lives in the clone's git common dir and has no fallback location",
        }
    failed = _append_line(path, envelope_line(envelope))
    if failed is not None:
        return failed
    return {"status": "appended", "path": str(path), "id": fact_id, "envelope": envelope}


def _append_line(path: Path, line: str) -> "dict | None":
    """Append one serialised record to the store at ``path``. ``None`` on
    success, else the ``{"status": "error", "reason"}`` the caller returns."""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Self-heal a torn tail (D9): a crashed writer can leave a final line
        # without a newline; gluing this record onto it would corrupt BOTH.
        # Lead with a newline in that one case — the torn fragment stays an
        # excluded (attributed) line, this record stays whole.
        if path.is_file() and path.stat().st_size > 0:
            with open(path, "rb") as fh:
                fh.seek(-1, os.SEEK_END)
                if fh.read(1) != b"\n":
                    line = "\n" + line
                    print(
                        f"evidence: healed torn final line in {path.name} "
                        "(crashed writer) — fragment excluded, store consistent",
                        file=sys.stderr,
                    )
        # One os.write() on an O_APPEND fd — a single unbuffered syscall, so
        # concurrent appends interleave whole lines even for D4-sized review
        # facts (the buffered ``open(..., "a")`` idiom only guarantees this
        # below the text-IO buffer size — Critic ch.01 finding).
        fd = os.open(str(path), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode("utf-8", "surrogateescape"))
        finally:
            os.close(fd)
    except OSError as exc:
        return {"status": "error", "reason": f"store unwritable ({exc})"}
    return None


def append_guard_refusal(
    project_dir: Path,
    guard: str,
    body: dict,
    *,
    dedupe_key: "str | None" = None,
    known_facts: "list[dict] | None" = None,
    reason: "str | None" = None,
    observed: "dict | None" = None,
) -> dict:
    """Record that a pre-dispatch guard fired. One sink for the whole class.

    A guard that declines to spend something leaves no trace by default: its
    message goes to stderr, the shell exits, and the question "has this guard
    ever fired, and did it ever refuse something that turned out to be needed?"
    has no answer but memory. The nonfunctional norm *a control names the yield
    it expects and emits it observably* makes that answer load-bearing — a
    yield claim nothing can falsify is not a yield claim.

    **Why this store and not the governance ledger** (#596, and the
    gate-as-dispatcher build plan's R-26, whose ``ledger-append`` proposal this
    ruling overrides). Four reasons, in the order they decided it:

    1. *Durability.* The ledger lives at ``.prawduct/.governance-ledger.jsonl``
       — inside the worktree. The guards in this class fire in worktrees that
       are then deleted (``_check_ephemeral_worktree`` is the naming case), and
       a record deleted with its worktree answers nothing. This store is at the
       clone's git common dir, which every worktree shares and none owns.
    2. *A reader already exists.* ``prawduct-hook evidence list --kind
       guard-refusal`` is the yield query. The ledger's reader
       (``telemetry.review-stats``) reports ``review.*`` kinds only, so that
       route needed a new event kind AND a whole new reader; this one needed the
       lister taught to render `guard=` and `free=` off a nested interval — a
       column, not a reader. Counting and grouping worked unchanged; the payload
       did not, and a query that shows only "a refusal happened, at this time"
       cannot answer the retirement question, so the claim would have been false
       without it.
    3. *Envelope fit.* The ledger's envelope is review-cost-shaped
       (``duration_seconds``, ``actor.model``, roster). A refusal has no
       reviewer, no model and no duration; it would be a mostly-null row. This
       store's envelope — ``ts``, ``actor.{session,worktree,plugin}`` — is
       exactly what a firing record wants, and ``actor.worktree`` makes
       :func:`is_ephemeral_fact` classify these retroactively for free.
    4. *One path per event class.* #596 owns pre-dispatch-guard telemetry as a
       class and names this sink; a second path for the same class is the thing
       it forbids.

    **A refusal stays in the clone that recorded it** — this store lives inside
    ``.git`` and is never committed, and ``guard-refusal`` is not among the
    kinds the notes transport carries (``TRANSPORTED_KINDS``). The axis this
    ruling turns on is cross-*worktree* durability plus an existing reader, not
    cross-clone reach, and a yield question spanning clones still needs an
    exporter nobody has built.

    Safe by construction: ``coverage_algebra`` builds its graph from
    ``kind == "review"`` facts alone, so no refusal can add an edge, a node, or
    a hop to any coverage path.

    ``guard`` names the control (stable across firings — it is the grouping
    key); ``body`` carries whatever that guard needs to answer its own yield
    question later. Returns :func:`append_fact`'s result. Callers must treat a
    failure as **soft**: a guard's refusal is correct whether or not the record
    lands, so a store error must never convert it into an error exit. It must
    not be silent either (``core.md``: "'advice fails soft' is not 'advice
    fails silent'") — attribute it on stderr and carry on.

    **``reason`` and ``observed`` say WHY it fired**, for every control alike, so
    "is this firing a catch or a slip?" is a read rather than a transcript
    search. ``reason`` names which of the control's checks failed, from a closed
    set the control declares; ``observed`` holds the few facts the control could
    see when it fired (is work running? is a note on disk?). The verdict a
    reader draws from them is derived at read time and never stored here, so
    its definition can change without the record losing anything. Both are
    machine-shaped (a slug, and a flat map of slug keys to booleans, integers,
    slugs or ``None``). That shape keeps a sentence out but not a short phrase:
    what keeps turn text out is that producers pass declared constants and
    observations, never the turn's words. A value of the wrong shape is DROPPED,
    not the firing: its name goes in ``refused_fields`` and the firing still
    counts, as ``unspecified``, because a lost count is the worse error. The
    result carries ``refused_fields`` too, so the caller can say so. Each
    accepted value lands in the body under its own name.

    **``dedupe_key`` is for a guard that fires on a POLLED path**, where the
    default one-record-per-firing shape is wrong twice over. ``critic-begin``
    runs once per dispatch, so a fresh id per firing counts dispatches; a gate
    is re-asked several times a session about an unchanged repo, so the same id
    per *observation* is what counts events. With a key, the id is a digest of
    ``(guard, dedupe_key)`` — no timestamp, no random token — and the second
    observation of the same event appends nothing at all, so the store does not
    grow a line per poll. (``verdict_cache``'s key leaves ``guard-refusal``
    lines out — ``read_facts``'s ``coverage_fingerprint`` — so a firing never
    evicts a cached verdict either way.)

    A deduped call returns ``{"status": "duplicate", "id": ...}``, which is a
    SUCCESS: the event is already on the record. Callers checking for a degraded
    write must test for it (``status not in ("appended", "duplicate")``), not
    for ``!= "appended"``.

    ``known_facts`` is the probe's input when the caller has already read the
    store — every gate caller has, and on a large store that read is a
    substantial fraction of the gate's whole budget, so re-reading it here would
    charge the transfer's observability to the latency the memo exists to
    protect. Passing the same read the caller is acting on also keeps one moment
    (the pairing :meth:`verdict_cache.VerdictCache.for_read` makes structural for
    the same reason). Omit it and the probe reads the store itself. Either way
    the failure direction is a redundant line, never a missing one: two
    processes racing the same event can both append, and ``read_facts`` dedupes
    ``(kind, id)`` on the way back out.
    """
    if not isinstance(guard, str) or not guard.strip():
        return {"status": "error", "reason": "guard name must be a non-empty string"}
    if not isinstance(body, dict):
        return {"status": "error", "reason": "fact body must be an object"}
    refused = []
    if reason is not None:
        if _is_slug(reason):
            body = {**body, "reason": reason}
        else:
            refused.append("reason")
    if observed is not None:
        if _is_observation(observed):
            body = {**body, "observed": dict(observed)}
        else:
            refused.append("observed")
    if refused:
        body = {**body, "refused_fields": refused}
        return {**_append_guard_fact(project_dir, guard, body, dedupe_key, known_facts),
                "refused_fields": refused}
    return _append_guard_fact(project_dir, guard, body, dedupe_key, known_facts)


def _append_guard_fact(project_dir, guard, body, dedupe_key, known_facts) -> dict:
    """:func:`append_guard_refusal`'s write, after its arguments are checked."""
    if dedupe_key is not None:
        if not isinstance(dedupe_key, str) or not dedupe_key.strip():
            return {
                "status": "error",
                "reason": "dedupe key must be a non-empty string",
            }
        digest = hashlib.sha256(
            "\0".join((guard.strip(), dedupe_key)).encode("utf-8", "surrogateescape")
        ).hexdigest()[:16]
        fact_id = f"guard-{guard.strip()}-{digest}"
        already = (
            any(
                f.get("id") == fact_id and f.get("kind") == "guard-refusal"
                for f in known_facts
            )
            if isinstance(known_facts, list)
            else has_fact(project_dir, "guard-refusal", fact_id)
        )
        if already:
            return {"status": "duplicate", "id": fact_id}
        return append_fact(
            project_dir, "guard-refusal", fact_id, {**body, "guard": guard.strip()}
        )
    fact_id = "guard-{}-{}-{}".format(
        guard.strip(),
        clock.now().strftime("%Y%m%dT%H%M%SZ"),
        entropy.token_hex(8),
    )
    # `guard` LAST, not first: the id was minted from the parameter, so a body
    # carrying its own "guard" key must not win — a record whose grouping key
    # disagrees with its own id is worse than a rejected write.
    return append_fact(
        project_dir, "guard-refusal", fact_id, {**body, "guard": guard.strip()}
    )


#: A machine-shaped value: lowercase words joined by hyphens or underscores,
#: capped in length. It keeps a sentence out, not a short phrase.
_SLUG = re.compile(r"[a-z0-9]+(?:[-_][a-z0-9]+)*")
_SLUG_MAX = 48


def _is_slug(value) -> bool:
    return isinstance(value, str) and len(value) <= _SLUG_MAX and bool(_SLUG.fullmatch(value))


def _is_observation(value) -> bool:
    """A flat map of slug keys to booleans, integers, slugs or ``None``."""
    if not isinstance(value, dict):
        return False
    return all(
        _is_slug(k) and (v is None or isinstance(v, (bool, int)) or _is_slug(v))
        for k, v in value.items()
    )


def append_test_run(project_dir: Path, body: dict) -> dict:
    """Record one suite run as a ``test-run`` fact. Returns
    :func:`append_fact`'s result.

    ``body`` carries ``tree`` (the working tree the run met, as
    :func:`capture_tree` returned it), ``passed``/``failed``/``skipped``,
    ``duration_seconds``, ``source`` (``run`` | ``from-junit``), ``head``
    (the commit checked out, when there is one), ``attempt`` (the record
    attempt its ``test-command-run`` facts also name; no gate reads it),
    ``degraded`` when the run reported itself so, and ``failed_tests`` — the evidence record's failing
    ids, under the same cap, omitted when it has none — which
    :func:`run_failed_tests` reads, with ``failed`` telling whether the cap cut it. A narrowed
    run's fact also carries ``flaky``, the record's flakes, which ``test-status`` lists. With the
    `Test caching` switch on, a whole-suite run also carries the runner's cache verdict
    (``cache_judged``, ``uncacheable``, and ``causes_left_out``/``values_dropped`` when
    non-zero; ``caching_switch.cache_verdict``). A restamp records no fact: it measures nothing, and the
    run whose counts it reuses already has its own. A later run on the same
    tree is a NEW fact, and the newest one for a tree decides it, so a red
    re-run supersedes an earlier green without editing the store.

    Callers treat a failure as soft: the per-worktree record is already
    written, so a lost fact costs a later re-run and never a wrong verdict.
    """
    if not isinstance(body, dict) or not isinstance(body.get("tree"), str):
        return {"status": "error", "reason": "a test-run fact needs a tree"}
    fact_id = "test-run-{}-{}".format(
        clock.now().strftime("%Y%m%dT%H%M%SZ"),
        entropy.token_hex(8),
    )
    return append_fact(project_dir, "test-run", fact_id, body)


def newest_suite_run(store: dict, tree: str) -> "tuple[dict | None, str]":
    """The newest whole-suite ``test-run`` fact recorded on ``tree``, as
    ``(fact, "")`` — or ``(None, reason)`` naming why there is none to trust.

    The NEWEST run on a tree decides, so a later green run supersedes an older
    red one. A narrowed run (a scratch worktree's, or a ``--narrow`` report) is skipped, as the freshness
    reader (``gates._suite_composition``) skips it: a few files' run is not
    the suite, and it must not overrule a run that was.

    ``store`` is :func:`read_facts`' answer. Fails closed when that read failed,
    and when a newer plugin wrote a ``test-run`` fact this reader cannot see:
    that fact may be the newest run on ``tree``, and a reader that skipped it
    would answer from an older one."""
    if store.get("status") == "error":
        return None, f"the evidence store is unreadable ({store.get('reason')})"
    if any(entry.get("kind") == "test-run" for entry in store.get("schema_ahead") or []):
        return None, (
            "a newer plugin recorded a test-run this reader cannot see — update "
            "the plugin (/reload-plugins or restart Claude Code)"
        )
    newest: "dict | None" = None
    for fact in facts_of_kind(store, "test-run"):
        body = fact.get("body")
        if not isinstance(body, dict) or body.get("narrowed") is True:
            continue
        if body.get("tree") == tree and isinstance(fact.get("id"), str):
            newest = fact  # store order is append order: the last one is newest
    if newest is None:
        return None, f"no whole-suite test run is recorded on tree {tree[:12]}"
    return newest, ""


def run_failed_tests(fact: dict) -> "tuple[set[str], bool]":
    """A ``test-run`` fact's failing ids, and whether they are ALL of its failures.

    The ids are capped at 100 when recorded, so a run whose ``failed`` count
    exceeds the ids it carries is incomplete: the dropped ids are unknown, and
    a reader proving something of EVERY failure must not take the visible ones
    for the set. A run with no usable ``failed`` count is incomplete too."""
    body = fact.get("body") or {}
    listed = body.get("failed_tests")
    ids = (
        {t for t in listed if isinstance(t, str) and t}
        if isinstance(listed, list)
        else set()
    )
    failed = body.get("failed")
    complete = (
        isinstance(failed, int) and not isinstance(failed, bool) and failed <= len(ids)
    )
    return ids, complete


def inherited_failures(
    store: dict, base_tree: str, test_ids: "list[str] | set[str]"
) -> "tuple[str | None, set[str], str]":
    """Which of ``test_ids`` the base tree already failed, and the run that says so.

    Returns ``(run_fact_id, subset, "")``: the id of :func:`newest_suite_run`
    on ``base_tree`` and the ids of ``test_ids`` in its ``failed_tests``. The
    run must have met that tree — a clean checkout of the base. Matching on
    ``head`` would accept a run on a dirty checkout of the base commit, which
    proves nothing about the base. A later green run supersedes an older red
    one, and its empty set waives nothing; an id the run's 100-id cap dropped
    is not in its set, so it is never matched.

    Fails closed — ``(None, set(), reason)`` — whenever :func:`newest_suite_run`
    finds no run to trust. WHICH tree is the base is not this reader's question:
    its one caller, ``critic_consolidate._waive_inherited_failures``, resolves
    it with ``coverage.resolve_merge_base_tree`` and refuses a "base" that is not
    before the reviewed work.
    """
    run, reason = newest_suite_run(store, base_tree)
    if run is None:
        return None, set(), reason
    base_set, _complete = run_failed_tests(run)
    return run["id"], {t for t in test_ids if t in base_set}, ""


#: Observation keys a clear check records, named once so its writer (the Stop
#: hook) and its reader (``stats``' verdict rules) cannot drift apart.
OBSERVED_WORK_LIVE = "work_live"
OBSERVED_NOTES_PRESENT = "notes_present"
OBSERVED_SESSION_CHANGED = "session_changed"

#: Prefix of the ``guard`` a Stop-hook block is recorded under; the gate id
#: follows it. Readers select Stop blocks from other control firings by it.
STOP_GATE_PREFIX = "stop-gate:"

#: Prefix of the ``guard`` a Stop-hook check that OBSERVES without blocking is
#: recorded under; the check's id follows it. Kept apart from
#: :data:`STOP_GATE_PREFIX` so a reader counting blocked Stops never counts a
#: Stop that was let through.
STOP_OBSERVED_PREFIX = "stop-observed:"

#: The ``guard`` a base-advance transfer's GRANT is recorded under. It shares
#: the guard-refusal sink with the refusals, but it is a pass that saves a
#: review round, so readers that count friction must leave it out.
TRANSFER_GRANT_GUARD = "base-advance-transfer"


def append_stop_block(
    project_dir: Path, gates: "list[str]", details: "dict | None" = None
) -> "list[dict]":
    """Record one blocked Stop: a ``guard-refusal`` fact per blocking gate.

    A Stop gate is a control like any pre-dispatch guard, so it records through
    the same class sink (:func:`append_guard_refusal`) rather than a kind of its
    own — one shape for every control firing, and a kind every plugin already
    in the field reads as observational. One fact per gate, not per Stop, so
    "how often does gate G block?" is a count rather than a parse; ``stop`` ties
    the facts of one Stop together and ``co_gates`` names the others, so "which
    gates fire together?" needs no join. Each blocked Stop is a separate event
    (the model was sent back once per block), so there is no dedupe key.
    ``details`` maps a gate id to the ``reason`` and ``observed`` that gate
    reported, passed to the sink as they are; a gate absent from it records
    neither.

    Returns each sink result. Callers treat a failure as soft: the block is
    correct whether or not its record lands.
    """
    stop_id = "{}-{}".format(
        clock.now().strftime("%Y%m%dT%H%M%SZ"), entropy.token_hex(8)
    )
    results = []
    for gate in gates:
        results.append(
            append_guard_refusal(
                project_dir,
                f"{STOP_GATE_PREFIX}{gate}",
                {
                    "gate": gate,
                    "stop": stop_id,
                    "co_gates": [g for g in gates if g != gate],
                },
                reason=(details or {}).get(gate, {}).get("reason"),
                observed=(details or {}).get(gate, {}).get("observed"),
            )
        )
    return results


def append_stop_observation(
    project_dir: Path,
    gate: str,
    *,
    reason: "str | None" = None,
    observed: "dict | None" = None,
    dedupe_key: "str | None" = None,
    known_facts: "list[dict] | None" = None,
) -> dict:
    """Record that a non-blocking Stop check found what it looks for.

    The firing goes through the same control sink as a block
    (:func:`append_guard_refusal`), under :data:`STOP_OBSERVED_PREFIX`, with the
    same ``reason`` and ``observed`` a block of that check records. That way a
    check retired from blocking keeps answering its yield question
    (``stats``' catch/slip rules read it unchanged) without counting as
    friction. The check itself does not block, so there is no ``stop`` id or
    ``co_gates``; another gate may still block the same Stop, and the two
    facts are not linked. Callers treat a failure as soft.

    ``dedupe_key`` is for a check that meets one standing event at every Stop
    (a commit it goes on leaving out of the span): the event is recorded once,
    and a later Stop's call returns ``{"status": "duplicate"}``, which is a
    success (:func:`append_guard_refusal`). ``known_facts`` is that dedupe
    probe's input when the caller has read the store already, as it is there:
    a caller recording several events at one Stop reads the store once.
    """
    return append_guard_refusal(
        project_dir,
        f"{STOP_OBSERVED_PREFIX}{gate}",
        {"gate": gate},
        reason=reason,
        observed=observed,
        dedupe_key=dedupe_key,
        known_facts=known_facts,
    )


def append_session_start(project_dir: Path) -> dict:
    """Record one session boundary. The envelope (``ts``, ``actor.session``,
    ``actor.plugin``) is the whole record. The body is empty: the per-session
    rates this fact exists for need only that a session began, so the
    SessionStart payload's ``source`` (``startup`` or ``clear``) is not read."""
    fact_id = "session-start-{}-{}".format(
        clock.now().strftime("%Y%m%dT%H%M%SZ"), entropy.token_hex(8)
    )
    return append_fact(project_dir, "session-start", fact_id, {})


def read_facts(project_dir: Path) -> dict:
    """Read the store. Returns::

        {"status": "ok"|"empty"|"error", "reason"?: str,
         "facts": [envelope, ...],          # schema-supported, deduped, in order
         "schema_ahead": [{"line", "schema", "kind", "id"}, ...],
         "excluded": int, "duplicates": int,
         "coverage_fingerprint": str | None}

    ``coverage_fingerprint`` is a SHA-256 over the text these facts were parsed
    from, minus the lines the coverage verdict cannot read (below), and
    ``None`` whenever there was none to parse (no repo, no store, unreadable).
    Deterministic over what was parsed rather than over the bytes on disk:
    :func:`_store_text` applies universal-newline translation, so on a CRLF store the
    digest is of the normalized text — which is the right subject, since it is
    the parse the caller is keying a function of.

    It exists so a caller memoizing a function OF these facts can key on it
    without hashing the parsed structure — and, more to the point, without
    opening the store a second time: the store is shared by every worktree of
    the clone, so a separate read is a separate moment, and a sibling's append
    between the two silently decouples the key from the facts it is supposed to
    describe. Handing it back from the one read makes that impossible rather
    than unlikely.

    It covers the file, not the returned ``facts``, and the two differ on
    purpose: ``schema_ahead`` lines are filtered out of what this returns, so a
    digest over the filtered view would be blind to a newer plugin's appends —
    the exact writes a reader most needs to notice it has not seen.

    The one carve-out is a well-formed schema-1 fact of an
    :data:`OBSERVATIONAL_KINDS` kind. ``verdict_cache`` keys on this digest, and
    the coverage verdict never reads those kinds, so leaving them out keeps the
    memo's contract exact — its key still covers every input the verdict is a
    function of — while a recorded suite run or a guard firing no longer makes
    every cached verdict unreachable. What the carve-out may NOT take is
    anything the verdict could depend on: an unparseable line, an unknown kind
    or a schema-ahead line stays in.

    ``schema_ahead`` records were written by a NEWER plugin than this reader —
    they are never silently dropped into ``excluded``: gate callers must treat
    their presence as a loud block with the C7 remedy (this reader cannot know
    what they attest). Malformed lines are excluded with one stderr note each;
    duplicate (kind, id) keeps the FIRST occurrence (idempotent-append
    tolerance, CRT-4B7X).

    Every call reads the file; only the parse is reused (:func:`_parse_store`).
    One command asks for the store several times over, so **the fact dicts are
    shared between this process's calls: read them, never write to them.** A
    caller that wants a changed fact builds its own. The lists around them are
    the caller's to filter or extend."""
    path = store_path(project_dir)
    if path is None:
        return {
            "status": "error",
            "reason": f"no git repository at {project_dir}",
            "facts": [],
            "schema_ahead": [],
            "excluded": 0,
            "duplicates": 0,
            "coverage_fingerprint": None,
        }
    if not path.is_file():
        return {
            "status": "empty",
            "facts": [],
            "schema_ahead": [],
            "excluded": 0,
            "duplicates": 0,
            "coverage_fingerprint": None,
        }
    try:
        parse = _parse_store(path, path.read_bytes())
    except (OSError, UnicodeDecodeError) as exc:
        # `UnicodeDecodeError` is a `ValueError`, not an `OSError`, and this
        # function's whole contract is that a degraded store comes back as a
        # status dict — callers such as `dispositions.prior_dispositions` rely
        # on that and do not wrap the call.
        return {
            "status": "error",
            "reason": f"store unreadable ({exc})",
            "facts": [],
            "schema_ahead": [],
            "excluded": 0,
            "duplicates": 0,
            "coverage_fingerprint": None,
        }
    # Said on every read, a reused parse included: a caller whose store has a
    # line nobody can read must not go quiet because an earlier one was told.
    for note in parse.notes:
        print(note, file=sys.stderr)
    return {
        "status": "ok",
        "facts": list(parse.facts),
        "schema_ahead": [dict(entry) for entry in parse.schema_ahead],
        "excluded": parse.excluded,
        "duplicates": parse.duplicates,
        "coverage_fingerprint": parse.coverage_hash.hexdigest(),
    }


class _StoreParse:
    """What the bytes ``raw`` of the store at ``path`` parse to.

    Never changed once :func:`_parse_store` hands it out. A store that has grown
    gets a parse of its own, begun from copies of the earlier one's containers,
    so an interrupted parse leaves nothing half-extended behind."""

    __slots__ = (
        "path", "raw", "line_count", "facts", "schema_ahead", "excluded",
        "duplicates", "seen", "coverage_hash", "notes",
    )

    def __init__(self, path: Path, raw: bytes, begun: "_StoreParse | None"):
        self.path = path
        self.raw = raw
        self.line_count = begun.line_count if begun else 0
        self.facts: list[dict] = list(begun.facts) if begun else []
        self.schema_ahead: list[dict] = list(begun.schema_ahead) if begun else []
        self.excluded = begun.excluded if begun else 0
        self.duplicates = begun.duplicates if begun else 0
        self.seen: set[tuple[str, str]] = set(begun.seen) if begun else set()
        self.coverage_hash = begun.coverage_hash.copy() if begun else hashlib.sha256()
        self.notes: list[str] = list(begun.notes) if begun else []


#: The last store this process parsed. One slot, because a command works on one
#: clone; a sweep over several (``aggregate``) must not hold every store it met.
_kept_parse: "_StoreParse | None" = None


@atexit.register
def _release_kept_parse() -> None:
    """Drop the kept parse before the interpreter shuts down. Its closing garbage
    collection walks every object still alive, so without this a command that
    reads the store once, and so gains nothing from keeping it, exits slower."""
    global _kept_parse
    _kept_parse = None


def _parse_store(path: Path, raw: bytes) -> _StoreParse:
    """The parse of ``raw``, reusing what this process already parsed of it.

    The reuse is decided by comparing the bytes themselves, never a size or an
    mtime: other processes append while a command runs, and a stat two writes
    share would hand a gate the store as it was. Equal bytes are the same parse.
    Bytes that begin with the kept ones, up to a finished line, parse only what
    follows, so a command that appends and reads back in a loop does not pay for
    the whole store each time. Anything else (a truncation, a rewrite, a healed
    torn tail) is parsed from the start.

    Raises ``UnicodeDecodeError``, which :func:`read_facts` answers for."""
    global _kept_parse
    kept = _kept_parse
    if kept is not None and kept.path != path:
        kept = None
    if kept is not None and kept.raw == raw:
        return kept
    if kept is not None and not (kept.raw.endswith(b"\n") and raw.startswith(kept.raw)):
        kept = None
    if kept is not None:
        try:
            text = _store_text(raw[len(kept.raw):])
        except UnicodeDecodeError:
            kept = None  # decode it whole, so the error names the position in the file
    if kept is None:
        text = _store_text(raw)
    parse = _StoreParse(path, raw, kept)
    _parse_lines(parse, text)
    _kept_parse = parse
    return parse


def _store_text(raw: bytes) -> str:
    """``raw`` decoded as a text-mode read of the file decodes it, universal
    newlines included: ``coverage_fingerprint`` is a digest of that text."""
    return io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8").read()


def _parse_lines(parse: _StoreParse, text: str) -> None:
    """Add the store lines in ``text`` to ``parse``. ``text`` starts at a line
    boundary and runs to the end of the file."""
    path = parse.path
    note = parse.notes.append
    raw_lines = text.splitlines()
    first_lineno = parse.line_count + 1
    parse.line_count += len(raw_lines)
    max_supported = max(SUPPORTED_SCHEMAS)
    # A torn tail is specifically an UNTERMINATED final line (crashed writer
    # mid-append) — that one heals on the next append. A newline-terminated
    # malformed final line is ordinary corruption and will not heal.
    torn_tail_lineno = (
        parse.line_count if text and not text.endswith("\n") else None
    )
    for lineno, raw in enumerate(raw_lines, start=first_lineno):
        raw = raw.strip()
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            parse.coverage_hash.update(raw.encode("utf-8", "surrogateescape") + b"\n")
            parse.excluded += 1
            tail = (
                " (torn tail from a crashed writer — heals on next append)"
                if lineno == torn_tail_lineno
                else ""
            )
            note(
                f"evidence: excluding unparseable line {lineno} of "
                f"{path.name}{tail}"
            )
            continue
        if not _is_observational(record):
            parse.coverage_hash.update(raw.encode("utf-8", "surrogateescape") + b"\n")
        if not isinstance(record, dict):
            parse.excluded += 1
            note(
                f"evidence: excluding non-object line {lineno} of {path.name}"
            )
            continue
        schema = record.get("schema")
        if not isinstance(schema, int) or isinstance(schema, bool):
            parse.excluded += 1
            note(
                f"evidence: excluding line {lineno} of {path.name} "
                "(missing/invalid schema field)"
            )
            continue
        if schema > max_supported:
            parse.schema_ahead.append(
                {
                    "line": lineno,
                    "schema": schema,
                    "kind": record.get("kind"),
                    "id": record.get("id"),
                }
            )
            note(
                f"evidence: line {lineno} of {path.name} carries schema "
                f"{schema} (> {max_supported}, this reader) — written by a "
                "newer prawduct; update the plugin (/reload-plugins or restart)"
                " before trusting gates in this session"
            )
            continue
        if schema not in SUPPORTED_SCHEMAS:
            # Below the supported floor (no such version ever shipped) —
            # malformed, not future: exclude with attribution.
            parse.excluded += 1
            note(
                f"evidence: excluding line {lineno} of {path.name} "
                f"(schema {schema} was never a valid store version)"
            )
            continue
        kind = record.get("kind")
        fact_id = record.get("id")
        if (
            not isinstance(kind, str)
            or not kind
            or not isinstance(fact_id, str)
            or not fact_id
            or not isinstance(record.get("body"), dict)
        ):
            parse.excluded += 1
            note(
                f"evidence: excluding line {lineno} of {path.name} "
                "(invalid envelope: kind/id/body)"
            )
            continue
        key = (kind, fact_id)
        if key in parse.seen:
            parse.duplicates += 1
            continue
        parse.seen.add(key)
        parse.facts.append(record)


def _is_observational(record: object) -> bool:
    """Whether a parsed store line is a well-formed schema-1 fact of a kind
    the coverage verdict never reads — the only lines ``coverage_fingerprint``
    may leave out.

    Everything else stays in: a non-object, an unknown kind, and a schema-ahead
    line of ANY kind, because a newer plugin may give a kind a meaning this
    reader cannot see, and the digest must never be blind to a write the
    verdict might depend on. (An unparseable line never reaches here; the
    caller hashes it before asking.)
    """
    return (
        isinstance(record, dict)
        and record.get("schema") == SCHEMA_VERSION
        and record.get("kind") in OBSERVATIONAL_KINDS
        and isinstance(record.get("id"), str)
        and isinstance(record.get("body"), dict)
    )


#: The range `evidence status` counts facts with no note over, said on the line.
UNATTACHED_SCOPE = ", on this branch's commits (merge base..HEAD)"


def facts_of_kind(read_result: dict, kind: str) -> list[dict]:
    """Filter a ``read_facts`` result to one kind — the consumer-side filter
    that makes unknown future kinds harmless (they can coexist, never satisfy)."""
    return [f for f in read_result.get("facts", []) if f.get("kind") == kind]


def findings_index(read_result: dict) -> dict[tuple[str, str], dict]:
    """``(review_id, fid)`` → the finding entry its review fact recorded.

    The one walk over recorded findings, shared by every consumer that joins
    on a finding: the existence check a resolution must pass before it may
    weaken a gate (``critic_consolidate``) needs only the key set, while a
    census needs each finding's severity and title (``dispositions``). Keeping
    the richer structure here stops the two from drifting into separate walks
    that disagree about what "recorded" means.

    Findings without a usable ``fid`` are skipped — nothing can join to them,
    which is exactly why the writer always assigns one.
    """
    index: dict[tuple[str, str], dict] = {}
    for fact in facts_of_kind(read_result, "review"):
        review_id = fact.get("id")
        if not isinstance(review_id, str) or not review_id:
            continue
        body = fact.get("body") or {}
        findings = body.get("findings")
        if not isinstance(findings, list):
            continue
        for finding in findings:
            if not isinstance(finding, dict):
                continue
            fid = finding.get("fid")
            if isinstance(fid, str) and fid.strip():
                index[(review_id, fid)] = finding
    return index


def observations_index(read_result: dict) -> dict[tuple[str, str], dict]:
    """``(review_id, oid)`` → the observation entry its review fact recorded.

    The sibling of :func:`findings_index`, kept a SEPARATE walk on purpose.
    An observation is what an inner-stage pass demoted: real, worth
    reading, and deliberately not work the record demands. It is recorded so a
    builder can answer it and so the demotion's yield is queryable — never so a
    gate can read it. Merging the two indexes would put observations one
    ``.get`` away from every consumer that joins on a finding, and the only
    thing keeping an observation out of a verdict would be each caller
    remembering to filter. Two indexes, and the callers that want both say so:
    the resolution existence check does, because a verify pass may confirm an
    observation fix — and it accepts only ``fixed`` for one, which no gate
    reads, since gates filter blocking findings and an observation is never one.

    Observation ids live in their own namespace (``O-1``), so a
    ``(review_id, id)`` pair is unambiguous across both.
    """
    index: dict[tuple[str, str], dict] = {}
    for fact in facts_of_kind(read_result, "review"):
        review_id = fact.get("id")
        if not isinstance(review_id, str) or not review_id:
            continue
        body = fact.get("body") or {}
        observations = body.get("observations")
        if not isinstance(observations, list):
            continue
        for observation in observations:
            if not isinstance(observation, dict):
                continue
            oid = observation.get("oid")
            if isinstance(oid, str) and oid.strip():
                index[(review_id, oid)] = observation
    return index


def finding_title(finding: dict, default: str = "") -> str:
    """A finding's one-line statement, whichever layer's name it is carrying.

    The same sentence travels under three keys: ``name`` in a reviewer's
    partial, ``title`` once consolidation writes the review fact, and
    ``summary`` again in the derived `.critic-findings.json` a human reads.
    Every reader downstream of a rename used to re-derive the chain itself, and
    the compensations were the only thing carrying the contract — five of them,
    each a comment pointing at the last. That is not a redundancy, it is a
    countdown: the reader that forgets writes ``title: null`` into the record
    someone checks a disposition against, which it has already done once.

    This is the one place the aliases are known. Deliberately additive rather
    than a schema fix — keeping the key stable at the projection would have been
    the deeper repair, but `.critic-findings.json`'s ``summary`` is a published
    shape with consumers outside this module, so the accessor closes the class
    without moving anything a consumer reads.
    """
    for key in ("title", "summary", "name"):
        value = finding.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return default


def has_fact(project_dir: Path, kind: str, fact_id: str) -> bool:
    """True if a fact with this (kind, id) is already in the store — the
    idempotency probe consolidation uses before appending (CRT-4B7X)."""
    result = read_facts(project_dir)
    return any(f.get("id") == fact_id for f in facts_of_kind(result, kind))


# ---------------------------------------------------------------------------
# Tree capture (D3)
# ---------------------------------------------------------------------------


#: Commits listed per ``git log`` call by :func:`commits_since`.
COMMITS_SINCE_PAGE = 256


def commits_since(
    project_dir: Path, epoch: int, *, no_merges: bool = False
) -> "list[tuple[str, str, int, str]] | None":
    """The commits reachable from HEAD committed at or after ``epoch``, newest first, as
    ``(sha, abbreviated sha, commit epoch, subject)``; ``None`` when git cannot list them.

    The cut is made here, on each commit's own ``%ct``, and not by git's ``--since`` or
    ``--max-age``: those compare a date with the time now, which is the one kind of git option a
    test runner cannot replay (``docs/test-determinism.md`` P10), and an epoch is already an
    instant. History is read a page at a time and the walk stops at the first page whose last
    commit is older than ``epoch``, so a long history costs one call, not a full listing. A commit
    dated out of order behind such a page is not seen, as git's own date cut does not see it
    either."""
    # The first page reads HEAD, and every later page reads the commit that page opened with, so a
    # HEAD that moves between pages cannot repeat or lose commits: from that commit on, the
    # listing is the same rows, merges (if excluded) being the only commits ahead of it.
    found: list[tuple[str, str, int, str]] = []
    ref, skip = "HEAD", 0
    while True:
        rc, out, _err = run_git(
            project_dir, "log", *(["--no-merges"] if no_merges else []),
            f"--max-count={COMMITS_SINCE_PAGE}", f"--skip={skip}",
            "--format=%H%x00%h%x00%ct%x00%s", ref,
        )
        if rc != 0:
            return None
        rows: list[tuple[str, str, int, str]] = []
        # Split on "\n" alone: `str.splitlines` also cuts at form feed, U+2028 and the like, which a
        # commit subject may carry, and one cut record would read as git failing.
        for line in out.split("\n"):
            if not line:
                continue
            sha, abbrev, committed, subject = (line.split("\0", 3) + ["", "", "", ""])[:4]
            if not (sha and abbrev and committed.isdigit()):
                return None
            rows.append((sha, abbrev, int(committed), subject))
        found.extend(row for row in rows if row[2] >= epoch)
        if len(rows) < COMMITS_SINCE_PAGE or rows[-1][2] < epoch:
            return found
        if ref == "HEAD":
            ref = rows[0][0]
        skip += COMMITS_SINCE_PAGE


def run_git(
    project_dir: Path,
    *args: str,
    env: dict | None = None,
    strip: bool = True,
    input: str | None = None,
    bounded: bool = True,
) -> tuple[int, str, str]:
    """One git call; (returncode, stdout, stderr). Never raises — converts
    subprocess failures to a nonzero returncode with the message in stderr.
    Public: the dispatch side of the review data plane (critic_consolidate)
    shares it — per the module-boundary rule, only this module and git
    helpers touch disk/git, so callers borrow the runner rather than
    growing their own (promoted at first external use, chunk 03).

    ``strip=False`` returns stdout verbatim. Porcelain formats need it: the
    first entry of ``git status --porcelain`` can open with a space that is
    part of its status code, and stripping it shifts the whole parse.

    A subcommand that reaches a remote (fetch, push, ls-remote…) takes
    :func:`network_timeout` instead of the local budget.

    ``bounded=False`` runs with no time limit at all, and is for a write that
    must never be killed partway: a timeout that lands mid-``git worktree
    remove`` leaves a half-deleted tree still registered as a worktree. Its
    caller owns proving, under the budget, that the write is safe to start.

    Output decodes as UTF-8 with ``surrogateescape``, as every subprocess in
    the plugin does (``tests/test_text_codec_policy.py``): git hands back
    file content, commit messages and pathnames as raw bytes, so one byte of a
    legacy encoding in a consuming repo must not turn a whole diff into "could
    not be read" — and a pathname must survive the round trip back into a git
    argument byte for byte."""
    network = bool(args) and args[0] in _NETWORK_SUBCOMMANDS
    if bounded:
        timeout, unusable = network_timeout() if network else _git_timeout()
        if unusable is not None:
            return 1, "", unusable
    else:
        timeout = None
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(project_dir),
            capture_output=True,
            encoding="utf-8",
            errors="surrogateescape",
            timeout=timeout,
            env=env,
            input=input,
        )
    except subprocess.TimeoutExpired:
        # Named before the generic branch below (TimeoutExpired IS a
        # SubprocessError). The default message says only that a command timed
        # out, which reads as a git fault; the budget is prawduct's, so the
        # remedy is prawduct's to state — and the cause differs by leg: a
        # network call waited on the remote, a local one on file reads.
        if network:
            return 1, "", (
                f"git {args[0]} exceeded the {timeout}s budget waiting on the "
                f"remote — raise it with {_GIT_TIMEOUT_ENV}=<seconds> on a slow "
                "network"
            )
        return 1, "", (
            f"git {args[0]} exceeded the {timeout}s budget — raise it with "
            f"{_GIT_TIMEOUT_ENV}=<seconds> if this working tree is reached "
            "over a network or bind mount, where each file read pays mount "
            "latency"
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return 1, "", str(exc)
    stdout = proc.stdout.strip() if strip else proc.stdout
    return proc.returncode, stdout, proc.stderr.strip()


def _attribute_bad_tree(value: object) -> None:
    """Name a shape-rejected tree id on stderr — skip WITH attribution, this
    module's posture for malformed input.

    Truncated and repr'd: the value came from a file on disk and is untrusted,
    so it is never pasted raw into a message. Deduped per process, because a
    single corrupt fact is probed once per gate pass per composition path and
    the tenth copy of the same line teaches nothing."""
    key = repr(value)[:80]
    if key in _ATTRIBUTED_BAD_TREES:
        return
    _ATTRIBUTED_BAD_TREES.add(key)
    print(
        f"evidence: ignoring a fact whose tree id is not a git object id ({key}) — "
        "it contributes no review coverage; the store may have been hand-edited",
        file=sys.stderr,
    )


_ATTRIBUTED_BAD_TREES: set[str] = set()


def _attribute_slow_seed(cause: str, fallback: str, *, in_repo: bool) -> None:
    """Say that the fast seed was lost, and name what replaced it.

    Every route into the fallback goes through here so none of them can be the
    quiet one — a silent degradation reproduces the exact symptom this whole
    change exists to remove, and it is the operator, not the code, who has to
    tell "the fix did not engage" from "the fix was not enough". The message
    names the ACTUAL fallback: on an unborn HEAD nothing is re-hashed, so
    claiming a full ``read-tree`` there would be a scarier lie than the truth.

    ``empty`` is reached two ways and only one of them makes it *correct*: an
    unborn HEAD, where there is nothing to seed from, and a git-dir lookup that
    failed, where the directory may not be a repository at all. ``in_repo``
    separates them, passed by the caller that knows rather than sniffed out of
    ``cause`` — a consequence clause keyed on the wording of a message is one
    rephrasing away from asserting a repository state nobody observed."""
    consequence = (
        "re-hashes the whole working tree and may exceed the capture budget on a "
        "slow filesystem"
        if fallback == "read-tree"
        else "starts from an empty index"
    )
    if fallback == "empty" and in_repo:
        consequence += ", which is correct on an unborn HEAD"
    print(
        f"evidence: {cause} — seeding the capture with `{fallback}` instead, which "
        f"{consequence}",
        file=sys.stderr,
    )


def _seed_temp_index(
    project_dir: Path, tmp_name: str, env: dict, has_head: bool
) -> "tuple[bool, str | None, str]":
    """Fill the temporary index so the ``add -A`` that follows re-hashes only
    what actually changed. Returns ``(ok, reason, seed)``, where ``seed`` names
    which path was taken — ``index-copy``, ``read-tree``, or ``empty``.

    **The seed is reported because the fallback is the failure that looks like
    success.** A capture that silently degrades to ``read-tree`` is slow again,
    and on the filesystem this whole change exists for that means the timeout
    comes back — at which point an operator raises the budget, gets a working
    capture, and closes the bug while the fix never engaged. Naming the seed in
    the result (and in the timeout message) is what makes that distinguishable
    from the fix simply not being enough.

    **Preferred: copy the repo's own index.** Its entries carry STAT DATA —
    size, mtime, inode, device — so ``git add -A`` can compare a file's stat
    against the recorded one and skip re-reading it. ``read-tree HEAD`` writes
    entries with that stat data ZEROED, which makes every tracked file a cache
    miss and forces a full re-hash of the working tree. On a local disk that is
    merely wasteful; on a network or bind-mounted tree each read pays mount
    latency, the capture blows through its budget, and every ``critic-begin``
    fails — so no review can record and the PR gate becomes unsatisfiable.
    Measured on this repo's own tree by
    ``.prawduct/research/tree-capture-2026-08-19/measure.py``.

    **Fallback: ``read-tree HEAD``.** Used when the index cannot be copied — a
    clone that has never staged anything, or a concurrent git that is mid-
    rename. Correct, only slower: ``add -A`` overwrites either seed for every
    path that differs from the working tree.

    **Where the two seeds genuinely disagree, the copy is the RIGHT answer.**
    An index entry flagged ``--skip-worktree`` (sparse checkout) or
    ``--assume-unchanged`` is one ``add -A`` deliberately leaves alone. Copying
    preserves the flag, so the captured tree matches what ``git add -A && git
    commit`` in that repo would produce — which is exactly the invariant
    :func:`capture_tree` promises. Seeding from ``read-tree`` drops the flags,
    so a sparse checkout captured that way stages a DELETION for every file
    outside the cone.

    An **unmerged** index (mid-conflict) is the third case where the seeds
    differ on their way in and agree on their way out: the copy carries stage
    1/2/3 entries that ``read-tree HEAD`` would have flattened, and ``add -A``
    resolves them to the working tree either way, so the capture is the
    conflicted file as it sits on disk — markers included
    (``test_capture_during_a_merge_conflict_resolves_to_the_working_tree``)."""
    fallback = "read-tree" if has_head else "empty"
    rc, git_dir, err = run_git(project_dir, "rev-parse", "--absolute-git-dir")
    if rc != 0 or not git_dir:
        _attribute_slow_seed(
            f"could not locate the git dir ({err or 'no output'})", fallback, in_repo=False
        )
    else:
        try:
            # copy2, NOT copyfile — the index's own MTIME has to survive the
            # copy. Git's racily-clean rule ("an entry whose mtime is not
            # older than the index file's own may have changed since it was
            # recorded — re-read it") is what catches a file edited in the
            # same filesystem-timestamp tick as the index write, and git
            # compares whole seconds on platforms built without USE_NSEC.
            # A copy stamped with the CURRENT time makes every entry look
            # comfortably older than its index, silences that rule, and lets
            # `add -A` skip re-hashing a same-second, same-size edit — so the
            # captured tree would carry the file's PREVIOUS content and the
            # review would vouch for a tree that never existed.
            shutil.copy2(Path(git_dir) / "index", tmp_name)
            return True, None, "index-copy"
        except OSError as exc:
            # Absent, unreadable, or racing a writer. A copy that failed
            # PART-way leaves a truncated index that git would reject as
            # corrupt, so clear it before handing the slot to the fallback.
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            _attribute_slow_seed(
                f"could not copy the repo index ({exc})", fallback, in_repo=True
            )
    if not has_head:
        return True, None, "empty"  # unborn HEAD: the empty temp index is correct
    rc, _, err = run_git(project_dir, "read-tree", "HEAD", env=env)
    if rc != 0:
        return False, f"read-tree failed: {err}", "read-tree"
    return True, None, "read-tree"


def capture_tree(project_dir: Path) -> dict:
    """Capture the working tree (tracked changes + untracked, gitignored
    excluded) as a tree object in the shared odb, via a TEMPORARY index.

    Returns ``{"status": "ok", "tree", "head_commit", "head_tree", "clean",
    "seed", "untracked"}`` or ``{"status": "error", "reason", "seed"}``. ``seed`` names how
    the temp index was filled (:func:`_seed_temp_index`) — it rides on both
    outcomes because a capture that degraded to the slow seed and a capture
    that never had a fast one to lose are the same symptom and different
    bugs. The session's real index and working tree are never touched (R1) —
    asserted by tests, verified by the D3 spike.
    ``clean`` is True when the captured tree equals ``HEAD^{tree}`` (a verbatim
    commit of this state will carry the same tree SHA).

    ``untracked`` lists the files the capture took in that the repo's own index
    does not track (gitignored and ``.git/info/exclude``-d files are in neither).
    They are what "verbatim" quietly includes: ``git commit`` of the tracked files
    alone records a tree WITHOUT them, which is not the tree a review of this
    capture vouched for. Kept in the capture rather than dropped from it, because
    the common case is a new source file nobody has ``git add``-ed yet, and that
    is real work a review must see. ``None`` when the listing failed — unknown,
    not empty. The review data plane reads it from here rather than asking git
    again, so the list always describes the very tree this capture returned."""
    tmp_fd, tmp_name = tempfile.mkstemp(prefix="prawduct-idx-")
    os.close(tmp_fd)
    os.unlink(tmp_name)  # git wants to create the index file itself
    env = dict(os.environ)
    env["GIT_INDEX_FILE"] = tmp_name
    try:
        rc, head_commit, _ = run_git(project_dir, "rev-parse", "--verify", "HEAD")
        head_commit = head_commit if rc == 0 else None
        head_tree = None
        if head_commit:
            rc, head_tree_out, _ = run_git(project_dir, "rev-parse", "HEAD^{tree}")
            head_tree = head_tree_out if rc == 0 else None
        ok, reason, seed = _seed_temp_index(project_dir, tmp_name, env, bool(head_commit))
        if not ok:
            return {"status": "error", "reason": reason, "seed": seed}
        rc, _, err = run_git(project_dir, "add", "-A", env=env)
        if rc != 0:
            return {
                "status": "error",
                "reason": f"temp-index add failed (seed: {seed}) — {err}",
                "seed": seed,
            }
        rc, tree, err = run_git(project_dir, "write-tree", env=env)
        if rc != 0 or not tree:
            return {
                "status": "error",
                "reason": f"write-tree failed (seed: {seed}) — {err}",
                "seed": seed,
            }
        # The REAL index, not the temp one: "untracked" means what a commit of
        # the session's own index would leave out.
        rc, listed, _ = run_git(
            project_dir, "ls-files", "-z", "--others", "--exclude-standard", strip=False
        )
        untracked = sorted(p for p in listed.split("\0") if p) if rc == 0 else None
        return {
            "status": "ok",
            "tree": tree,
            "head_commit": head_commit,
            "head_tree": head_tree,
            "clean": tree == head_tree,
            "seed": seed,
            "untracked": untracked,
        }
    finally:
        # The lock as well as the index. `GIT_INDEX_FILE` moves git's index
        # lock alongside it, so a capture killed mid-`add` (the timeout above)
        # leaves `<tmp>.lock` behind — never `.git/index.lock`, which is why
        # this cleanup cannot wedge the session's own repo and why a stale
        # `.git/index.lock` in the field is NOT this code path.
        for leftover in (tmp_name, tmp_name + ".lock"):
            try:
                os.unlink(leftover)
            except OSError:
                pass  # already absent — git may never have created it


def _split_z(out: str) -> list[str]:
    return [p for p in out.split("\0") if p]


def report_predates_tree(project_dir: Path, reports: "list[str | Path]") -> "str | None":
    """Why the working tree may hold content these reports never ran against,
    or ``None`` when every file the suite reads predates the start of the run
    behind every report (#848 R-4).

    ``--from-junit`` stamps the CURRENT tree onto the run it ingests, and that
    stamp is what lets a later session or another worktree reuse the run. A
    report's existence licenses "a run happened, with the scope its record
    states"; it never licensed "against this tree", so the ingest stamps only
    what this check cannot fault.

    **The bound is when the run STARTED, not when its report was written**
    (:func:`_report_run_start_ns`). A report's mtime is when the run ended, so an
    edit made while the suite ran predated it and was stamped onto a run that
    never read it. The start is the earlier of the report's mtime less its
    recorded duration and a ``<testsuite timestamp>`` carrying its offset; a
    report naming neither withholds. The duration and timestamp are the
    producer's, and the mtime the reader's own observation; the earlier reading
    wins, so a producer can only make the bound stricter by under-reporting.
    A file the suite itself writes into a path it reads, not ignored, now
    withholds too — as the live run path's before/after tree capture does.

    Three questions, each over the paths ``coverage_algebra.affects_test_outcome``
    keeps (with the declarations in force, ``coverage.suite_declarations``),
    the predicate the tree clause itself judges by:

    1. **Edits.** A tracked or untracked (not ignored) file newer than the
       earliest run start — other than the reports and their scope records,
       the run's own output, which a report kept in the tree always is.
    2. **Uncommitted deletions.** A file in the index but gone from disk, or
       deleted relative to ``HEAD``. A deleted file has no mtime; the directory
       it left does, so each is dated by its nearest existing ancestor.
    3. **Deletions that moved with ``HEAD``.** A commit, merge, checkout or
       reset after the run started takes a file out of both of the above. Where
       ``HEAD`` was when the run started (its reflog) is diffed against
       ``HEAD`` now, and each path that left is dated the same way — so a
       deletion made before the run and committed after it does not count.
       A directory the run itself wrote into (a ``__pycache__`` beside the
       tests) is dated by that write, so a deletion there made before the run
       withholds too: the safe direction, paid only when something was deleted.

    **Directories are consulted only for deletions, deliberately.** A bound over
    every ancestor directory reads every entry created beside a test-affecting
    file as a change to it: the producer's scope record is replaced in
    ``.prawduct/`` after the JUnit writer runs, and ``.prawduct/`` holds
    ``project-state.yaml``, so that bound withholds the stamp on every ingest of
    the conventional report path — the double run the stamp exists to save.

    **Blind spots, both toward a stamp:** a tool that preserves old mtimes
    (``rsync -a``, archive extraction) makes new content look old; and an
    untracked file removed after the run is in no listing to miss. A
    filesystem whose mtime resolution is coarse can tie an edit with the run's
    start, and a tie stamps. A start read from a duration rounded to the
    millisecond can sit that much late. Every failure to ask (git, a stat, the
    report's start) returns a
    reason, which withholds the stamp: the safe direction costs a later re-run,
    never a false green.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy: leaf modules, ingest-only

    if not reports:
        return None
    starts: list[int] = []
    for report in reports:
        start_ns, why = _report_run_start_ns(Path(report))
        if start_ns is None:
            return why
        starts.append(start_ns)
    report_ns = min(starts)
    root = Path(project_dir)
    from . import coverage  # noqa: PLC0415 — lazy: coverage imports this module

    declared = coverage.suite_declarations(project_dir, "HEAD")

    def coupled(paths: "list[str]") -> "list[str]":
        return coverage_algebra.suite_coupled_files(
            sorted(set(paths)), declared.coupled, declared.static
        )

    rc, out, err = run_git(
        project_dir, "ls-files", "-z", "--cached", "--others", "--exclude-standard",
        strip=False,
    )
    if rc != 0:
        return f"the files the suite reads could not be listed ({err or 'git ls-files failed'})"
    # The run's own output is written after it started by construction: a
    # report (and its scope record) kept inside the tree is not an edit.
    from . import report_scope  # noqa: PLC0415 — lazy, as above

    own_output: set[Path] = set()
    for report in reports:
        resolved = Path(report).resolve()
        own_output.update({resolved, report_scope.record_path(resolved).resolve()})
    gone: list[str] = []
    for rel in coupled(_split_z(out)):
        if (root / rel).resolve() in own_output:
            continue
        try:
            mtime = (root / rel).lstat().st_mtime_ns
        except FileNotFoundError:
            gone.append(rel)
            continue
        except OSError as exc:
            return f"{rel} could not be read ({exc})"
        if mtime > report_ns:
            return (
                f"{rel}, a file the suite reads, changed after the run behind this "
                "report started"
            )

    rc, head, _ = run_git(project_dir, "rev-parse", "--verify", "-q", "HEAD")
    head = head if rc == 0 else ""
    if head:
        rc, out, err = run_git(
            project_dir, "diff", "-z", "--no-renames", "--diff-filter=D", "--name-only",
            "HEAD", strip=False,
        )
        if rc != 0:
            return f"deletions since HEAD could not be listed ({err or 'git diff failed'})"
        gone += _split_z(out)
        # One second earlier than the run's start, because the reflog keeps
        # whole seconds: a HEAD move in that second must count as after.
        when = report_ns // 1_000_000_000 - 1
        rc, then, err = run_git(
            project_dir, "rev-parse", "--verify", "-q", f"HEAD@{{@{when} +0000}}"
        )
        if rc != 0 or not then:
            return (
                "where HEAD stood when the run behind this report started is not in the reflog "
                f"({err or 'no entry'}), so a file removed by a later commit or "
                "checkout cannot be ruled out"
            )
        if then != head:
            rc, out, err = run_git(
                project_dir, "diff", "-z", "--no-renames", "--diff-filter=D",
                "--name-only", then, head, strip=False,
            )
            if rc != 0:
                return f"what HEAD's move removed could not be listed ({err or 'git diff failed'})"
            gone += _split_z(out)

    for rel in coupled(gone):
        parent = (root / rel).parent
        while not parent.exists() and parent != root:
            parent = parent.parent
        try:
            mtime = parent.stat().st_mtime_ns
        except OSError as exc:
            return f"the directory {rel} was deleted from could not be read ({exc})"
        if mtime > report_ns:
            return (
                f"{rel}, a file the suite reads, was deleted after the run behind "
                "this report started"
            )
    return None


def _report_run_start_ns(report: Path) -> "tuple[int | None, str]":
    """When the run behind a JUnit report STARTED, in ns, as early as the report
    lets it be read — or ``(None, why)`` when it cannot be read at all.

    The report's mtime is when the run ENDED, so a file edited while the suite
    ran predates it and would be stamped as if the run had read it. Two
    readings of the start, the earlier wins, because a start read too late is
    the side that stamps:

    * the report's mtime less its duration — the root ``<testsuites time>``
      where given, else the sum of the ``<testsuite time>`` values (a sum
      overstates suites that ran in parallel, which errs early, the safe way);
    * the earliest ``<testsuite timestamp>`` that carries a UTC offset (pytest
      writes the run's start that way). A naive timestamp is a local time on an
      unknown clock, so it is not read — reading it would be the guess.

    Neither present, or the report unparseable, withholds rather than guesses.
    """
    import xml.etree.ElementTree as ET  # noqa: PLC0415 — lazy: ingest-only

    try:
        mtime_ns = report.stat().st_mtime_ns
        root = ET.parse(report).getroot()
    except (OSError, ET.ParseError) as exc:
        return None, f"when the run behind this report started could not be read ({exc})"
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    candidates: list[int] = []

    def seconds(value: "str | None") -> "float | None":
        try:
            parsed = float(value) if value is not None else None
        except ValueError:
            return None
        return parsed if parsed is not None and parsed >= 0 else None

    total = seconds(root.get("time")) if root.tag == "testsuites" else None
    if total is None:
        times = [seconds(s.get("time")) for s in suites]
        total = sum(times) if times and all(t is not None for t in times) else None
    if total is not None:
        candidates.append(mtime_ns - int(total * 1_000_000_000))
    for suite in suites:
        stamp = suite.get("timestamp")
        if not stamp:
            continue
        try:
            started = datetime.fromisoformat(stamp)
        except ValueError:
            continue
        if started.tzinfo is not None:
            candidates.append(int(started.timestamp() * 1_000_000_000))
    if not candidates:
        return None, (
            "when the run behind this report started cannot be read (no testsuite "
            "`time`, and no `timestamp` with a UTC offset), so an edit made while "
            "it ran cannot be ruled out"
        )
    return min(candidates), ""


def tree_diff(
    project_dir: Path, tree_a: str, tree_b: str, paths: "list[str] | None" = None,
    *, renames: bool = True,
) -> "list[str] | None":
    """Paths changed between two tree objects (``git diff --name-only``),
    or ``None`` when the diff cannot be computed (missing object, git
    failure) — never guessed, matching ``coverage_algebra.DiffFn``'s
    contract. This is the diff the gates inject into the algebra and the
    dispatch side uses for its ``files_changed`` snapshot, so the recorded
    set and the composed edge-validity check agree by construction.

    ``renames=False`` passes ``--no-renames``, so a renamed file lists both its
    old and its new path; by default git's rename detection lists only the new
    one. A relaxation asking whether a path set touches a risk surface wants it
    off (``gates.fix_tail_deferral``), or a surface renamed away goes unseen.
    The default stays on because the recorded ``files_changed`` snapshots and
    the algebra's edge check were all taken with it, and must keep agreeing.

    ``paths`` narrows the question to a pathspec: *do these two trees differ on
    THESE files?* Asked of a whole tree the answer costs a full tree walk; asked
    of a handful of paths it costs a pruned one, which is what makes a per-file
    equality check affordable across many candidate trees — asked of many pairs
    at once through :func:`tree_diffs`, the batched form
    ``coverage.diagnose_base_advance_transfer`` uses. The comparison stays git's
    own, so a mode-only change (``chmod +x``, a file becoming a symlink at the
    same blob) still reports as a difference — the fail-OPEN that a
    ``(path, object id)`` comparison would introduce, and that
    :func:`tree_entries` documents at length, never arises.

    **A path this function reports must be a path it can be asked back about,
    and two separate git conventions break that round trip.** Both matter here
    because the returned list becomes the pathspec of the next call
    (``coverage.diagnose_base_advance_transfer`` asks :func:`tree_diffs` "do
    these trees differ on the files you just told me changed?", with the same
    ``-z`` and ``:(literal)``), and both are answered at this boundary rather
    than by each caller.

    - ``-z``, so paths come back RAW. ``--name-only`` alone honours
      ``core.quotepath``, which is on by default, so a non-ASCII filename is
      returned C-quoted — ``"caf\\303\\251.py"``, surrounding quotes included.
      Handed back as a pathspec that string matches nothing on disk, git
      reports no difference over a file it never compared, and a caller reading
      emptiness as agreement gets a fail-OPEN. ``-c core.quotepath=false`` is
      NOT sufficient: a name containing ``"`` or ``\\`` stays quoted regardless.
      A line reader decodes it with ``gitstate.unquote_git_path``; this one takes
      ``-z``, which needs no decoding. Same reasoning, same fix as :func:`tree_entries`.
    - ``:(literal)`` on each pathspec, because pathspecs are wildmatch patterns
      and real filenames carry glob metacharacters (``app/[id]/page.tsx`` is an
      ordinary route convention). Measured rather than assumed (2026-08-13):
      git compares a pathspec literally *as well as* by wildmatch, so a path
      does select its own spelling — but ``x[a].py`` ALSO selects ``xa.py``, so
      an unrelated file can answer a question asked about this one. That
      direction is a spurious *denial* rather than a wrong pass, but it is
      silent, and ``:(literal)`` removes the class instead of leaving
      correctness resting on git's match ORDER.

    (``--`` stops option injection; it does nothing about either of these.)

    A tree id that is not a full-length object id never reaches git argv — it
    is a malformed fact, and a malformed fact yields no answer here for the
    same reason it yields no edge in the algebra. Rejection is **attributed**
    to stderr per this module's error posture: a store holding an unreadable
    tree id is corrupted, and silently answering ``None`` would present that as
    an ordinary "cannot compute"."""
    for value in (tree_a, tree_b):
        if not gitstate.is_object_id(value):
            _attribute_bad_tree(value)
            return None
    pathspec = ["--", *(f":(literal){p}" for p in paths)] if paths else []
    rc, out, _err = run_git(
        project_dir, "diff", "--name-only", "-z", *([] if renames else ["--no-renames"]),
        tree_a, tree_b, *pathspec,
        strip=False,
    )
    if rc != 0:
        return None
    return [path for path in out.split("\0") if path]


def tree_diffs(
    project_dir: Path, pairs: "list[tuple[str, str]]", paths: "list[str]"
) -> "dict[tuple[str, str], list[str] | None]":
    """:func:`tree_diff` over many tree pairs and ONE path set, from one
    ``git diff-tree --stdin`` however many pairs are asked — so a caller
    comparing N candidate trees against an anchor pays one subprocess, not N
    (#937: ~140 diffs, ~2.9 s of a warm Stop, growing with the review facts).

    Each pair's answer has :func:`tree_diff`'s shape: the paths that differ,
    ``[]`` for agreement, ``None`` when it cannot be computed. The comparison
    is still git's own tree-to-tree diff, so a mode-only change still reports
    — never ``cat-file --batch-check <tree>:<path>``, which ignores modes and
    would pass one (fail-open). Plumbing reads none of the porcelain's
    ``diff.*`` config, so the LIST can differ from :func:`tree_diff`'s where
    that config applies — ``diff.renames`` pairs a rename into one name where
    this reports both, ``diff.ignoreSubmodules`` hides a gitlink change this
    reports — and whether it is empty differs only toward "they differ", the
    side that denies.

    **A pair git did not answer is asked again the slow way, never read as
    agreement.** ``diff-tree --stdin`` skips a pair whose tree it cannot read
    — it prints an error and moves on, exit 0 — so silence is not "no
    difference". Every pair's answer starts with a header echoing the pair
    (``<a> <b>\\n``); a pair with no header goes to :func:`tree_diff`, which
    returns ``None`` for an unreadable tree and attributes a malformed one,
    exactly as before. So does every pair when the batch as a whole fails or
    its output cannot be parsed: a miss costs time, never a verdict.

    **Why the parse is unambiguous.** Paths come back raw under ``-z``, and a
    raw path may hold a newline, so a path must never read as a header. Each
    reported path is a pathspec path or lies beneath one (``:(literal)``
    matches a path and the directory it names, never a wildcard), and a header
    holds neither ``/`` nor ``\\0``. So when no requested path contains a
    newline, no reported path can begin with a header line: one that is a
    requested path has no newline to end a header at, and one beneath it has a
    ``/`` before any newline it could hold. A path set that does contain a
    newline, or an empty one (which reports every path in the tree), skips the
    batch and asks per pair — a rare name costs time, not soundness.

    Only well-formed tree ids are sent: a line that is not two object ids is
    echoed back by git verbatim (it reads as a commit-log query), so a
    malformed id could forge output. Those pairs go to :func:`tree_diff`,
    which rejects them with attribution."""
    unique = list(dict.fromkeys(pairs))
    answers: "dict[tuple[str, str], list[str] | None]" = {}
    batch = [
        pair for pair in unique
        if gitstate.is_object_id(pair[0]) and gitstate.is_object_id(pair[1])
    ]
    if batch and paths and not any("\n" in p for p in paths):
        rc, out, _err = run_git(
            project_dir,
            "diff-tree", "--stdin", "-r", "--name-only", "-z",
            "--", *(f":(literal){p}" for p in paths),
            input="".join(f"{a} {b}\n" for a, b in batch),
            strip=False,
        )
        if rc == 0:
            parsed = _parse_diff_tree_stdin(out, batch)
            if parsed is not None:
                answers.update(parsed)
    for tree_a, tree_b in unique:
        if (tree_a, tree_b) not in answers:
            answers[(tree_a, tree_b)] = tree_diff(project_dir, tree_a, tree_b, paths=paths)
    return answers


def _parse_diff_tree_stdin(
    out: str, batch: "list[tuple[str, str]]"
) -> "dict[tuple[str, str], list[str]] | None":
    """Split ``diff-tree --stdin -z --name-only`` output into per-pair path
    lists. Pairs whose header never appears are left out (the caller re-asks
    them). ``None`` when the output does not read as headers in input order
    followed by NUL-terminated paths — then nothing from this batch is
    trusted."""
    order = {f"{a} {b}\n": i for i, (a, b) in enumerate(batch)}
    longest = max(len(header) for header in order)
    parsed: "dict[tuple[str, str], list[str]]" = {}
    current: "list[str] | None" = None
    last = -1
    pos = 0
    while pos < len(out):
        newline = out.find("\n", pos, pos + longest)
        index = order.get(out[pos:newline + 1]) if newline != -1 else None
        if index is not None:
            if index <= last:
                return None  # out of order or repeated: not the shape asked for
            last = index
            current = parsed[batch[index]] = []
            pos = newline + 1
            continue
        end = out.find("\0", pos)
        if current is None or end == -1:
            return None  # a path before any header, or one never terminated
        if end > pos:
            current.append(out[pos:end])
        pos = end + 1
    return parsed


def missing_objects(project_dir: Path, object_ids: "list[str]") -> "set[str] | None":
    """The subset of ``object_ids`` the repository does not hold, from ONE
    ``git cat-file --batch-check`` however many ids are asked; ``None`` when
    git cannot answer, so a caller falls back to asking per object.

    A store outlives its objects: a rebased or deleted branch's trees are
    garbage-collected, and a clone's store keeps naming them. Each one costs
    a failed ``git ls-tree`` whenever it is keyed, and a key is never
    remembered for an unreadable tree, so without this check every hook paid
    for every missing tree again (198 of 1,326 in this repo's store).

    Only well-formed ids are sent, since a line git cannot parse would read as
    a different question; a malformed id is reported missing, because
    :func:`tree_entries` refuses it too.
    """
    wanted = [oid for oid in object_ids if gitstate.is_object_id(oid)]
    missing = {oid for oid in object_ids if not gitstate.is_object_id(oid)}
    if not wanted:
        return missing
    rc, out, _err = run_git(
        project_dir, "cat-file", "--batch-check", input="\n".join(wanted) + "\n"
    )
    if rc != 0:
        return None
    lines = out.splitlines()
    if len(lines) != len(wanted):
        return None
    for oid, line in zip(wanted, lines):
        if line == f"{oid} missing":
            missing.add(oid)
    return missing


def tree_entries(project_dir: Path, tree: str) -> "list[tuple[str, str, str]] | None":
    """``(mode, object_id, path)`` for every entry in ``tree``, or ``None``
    when the tree cannot be read (missing object, git failure) — never
    guessed, the same direction as :func:`tree_diff`.

    **Mode is part of the identity, not decoration.** ``git diff`` reports a
    path whose mode changed even when its blob is byte-identical (``chmod
    +x``, a file becoming a symlink at 120000, a gitlink at 160000). A caller
    comparing trees by ``(object_id, path)`` alone would call those trees
    equal where git calls them different — and for a caller deciding whether
    a change needs review, that difference is a fail-OPEN. Carrying the mode
    keeps this function's notion of "same content" no looser than git's.

    Lets a caller decide whether two trees agree on some *subset* of their
    content without asking git to diff the pair: equal content over a subset
    is equality of a per-tree value, so n trees cost n calls rather than n².

    ``-z`` because git quotes paths containing spaces or non-ASCII bytes in
    its default output, and a quoted path classifies differently from the
    real one — the same trap ``gitstate.parse_porcelain_line`` exists to
    absorb, met here before it can bite.

    Shape-gated like :func:`tree_diff`: a tree id that is not a full-length
    object id is unreadable by definition, so it denies a free edge rather
    than being handed to git, and the rejection is attributed.
    """
    if not gitstate.is_object_id(tree):
        _attribute_bad_tree(tree)
        return None
    rc, out, _err = run_git(project_dir, "ls-tree", "-r", "-z", "--full-tree", tree, strip=False)
    if rc != 0:
        return None
    entries: list[tuple[str, str, str]] = []
    for record in out.split("\0"):
        if not record:
            continue
        meta, _tab, path = record.partition("\t")
        if not path:
            continue
        fields = meta.split()
        if len(fields) < 3:
            continue
        mode, _type, object_id = fields[0], fields[1], fields[2]
        entries.append((mode, object_id, path))
    return entries


# ---------------------------------------------------------------------------
# CLI (``prawduct-hook evidence <status|list|ingest>``). ``status`` and ``list``
# are reads, the stable allowlistable surface (R4); ``ingest`` appends to the
# store, a data-plane write. A ``Bash(prawduct-hook evidence*)`` grant therefore
# admits a write — a read-only skill scopes to ``evidence status`` and
# ``evidence list`` by name.
# ---------------------------------------------------------------------------

# The store is append-only, shared by every worktree of the clone, and never
# pruned. Composition cost is linear in the number of distinct TREES it
# mentions, not facts: a `git ls-tree` the first time a clone meets a tree and
# a `tree_key_memo` lookup after that. So trees are the number worth watching,
# and watching it is the whole point: a deferral whose trigger nothing measures fires only if
# someone happens to notice, which is the same silence the gates exist to end.
# Advisory, never a block: `nonfunctional-requirements` makes state-file growth
# something that prompts compaction, not something that stops work.
TREE_COUNT_ADVISORY = 10_000


def distinct_trees(facts: list[dict]) -> set[str]:
    """Every tree id the store's REVIEW facts mention, on either side of an
    edge — the node set coverage composition actually walks.

    The kind filter is the whole contract, not a detail: only review facts
    become edges (``coverage_algebra`` line-one filter), so only their trees
    are nodes. Reading every kind's body for a ``base_tree`` key would let a
    purely observational fact — a ``guard-refusal``, a ``test-run`` —
    inflate ``evidence status``'s tree count with trees no review covers,
    which reads as coverage that does not exist.
    """
    trees: set[str] = set()
    for fact in facts:
        if fact.get("kind") != "review":
            continue
        body = fact.get("body") or {}
        for key in ("base_tree", "head_tree"):
            value = body.get(key)
            if isinstance(value, str) and value:
                trees.add(value)
    return trees


#: Every op ``prawduct-hook evidence`` takes, as the hook's own usage line
#: offers them (a test holds the two rosters equal) — the text an unknown op,
#: or a ``list`` or ``ingest`` usage error, prints.
_CLI_USAGE = (
    "Usage: prawduct-hook evidence {status|list [--kind <k>] [--id <fact-id>] [-n <count>] [--json]"
    "|ingest [--all] [--json]|sync [--no-push] [--json]|configure [--apply] [--json]}"
)


def evidence_cmd(project_dir: Path, argv: list[str]) -> int:
    """``prawduct-hook evidence <op>`` — the one router for every op; the hook
    calls it and nothing else.

    Exit codes, one convention for every op: **0** ok, **1** a reported
    failure, **2** usage (an unknown op, a bad flag). ``status`` adds its
    documented sentinel, **2** = schema-ahead records present; it takes no
    flags and ignores any argument, so no usage error shares that code.

    ``ingest`` lives in :mod:`evidence_notes`, ``sync`` and ``configure`` in
    :mod:`evidence_sync`; each is imported only when its op runs, so a store
    read never loads the transport."""
    sub = argv[0] if argv else "status"
    if sub == "status":
        return _cmd_status(project_dir)
    if sub == "list":
        return _cmd_list(project_dir, argv[1:])
    if sub == "ingest":
        from . import evidence_notes  # noqa: PLC0415 — lazy; evidence_notes imports this module

        return evidence_notes.ingest_cmd(project_dir, argv[1:], usage=_CLI_USAGE)
    if sub in ("sync", "configure"):
        try:
            from . import evidence_sync  # noqa: PLC0415 — lazy; only these two ops reach it
            run = getattr(evidence_sync, f"cmd_evidence_{sub}")
        except (ImportError, AttributeError) as exc:
            # A writer: a lib that cannot run it fails closed rather than
            # reading as a sync that ran.
            print(
                f"evidence {sub} unavailable (the plugin lib/ does not provide it: {exc}) "
                "— nothing was fetched, pushed or configured",
                file=sys.stderr,
            )
            return 1
        return run(project_dir, argv[1:])
    print(f"evidence: unknown op {sub!r}\n{_CLI_USAGE}", file=sys.stderr)
    return 2


def is_ephemeral_fact(fact: dict) -> bool:
    """Whether one fact was recorded from a disposable worktree.

    The per-fact predicate is the public one so no caller has to hold a
    collection to ask the question — an earlier version marked list rows by
    matching ``id()`` against a prebuilt set, which was correct only while
    ``ephemeral_facts`` returned the very dicts the caller still held, and would
    have failed silently the moment anything normalized or re-parsed a fact on
    the way out.
    """
    actor = fact.get("actor")
    if not isinstance(actor, dict):
        return False  # opaque envelope — never crash a reader on one
    worktree = actor.get("worktree")
    if not isinstance(worktree, str):
        return False
    # `actor.branch` when the writer recorded one (#648). A non-string is
    # treated as absent rather than rejected: same reader convention as the
    # opaque envelope above, and absence lands on the restrictive answer, so a
    # malformed field cannot quietly promote a disposable tree to durable.
    branch = actor.get("branch")
    if not isinstance(branch, str) or not branch:
        branch = None
    return gitstate.ephemeral_kind_of(worktree, branch) is not None


def ephemeral_facts(facts: list[dict]) -> list[dict]:
    """Facts recorded from a disposable worktree, by ``actor`` path + branch.

    Classification is derived on READ, so no schema version moves and every
    fact already in the store still classifies. What #648 changed is that the
    *inputs* now include ``actor.branch``, which only facts written since then
    carry — a branch-less record keeps exactly the reading it always had (see
    :func:`gitstate.ephemeral_kind_of`), and is almost always genuinely
    disposable, since the guard refused the durable case for as long as that
    shape existed. Two carve-outs make that "almost": a write forced with
    ``PRAWDUCT_ALLOW_EPHEMERAL_WRITES=1``, and the harness-invoked commands the
    guard exempts — either could have recorded a branch-less fact from a tree
    that was not disposable. Both are rare and neither is worth a schema move;
    the classification is restrictive, so such a fact reads as covering
    nothing, which understates coverage rather than overstating it.

    These facts are **not** filtered out of anything. Tree-keying already makes
    them cover nothing — a fact recorded against a disposable worktree's tree
    matches no branch the dispatcher will ever have — so the gates compose
    correctly today and suppressing the facts would *change* gate behavior
    rather than describe it (`data-model.md` § Direction: derived views are
    disposable and never authoritative). What is missing is only that such a
    fact reads in `evidence status` exactly like a review that covers the
    branch, so a full-cost review that vouched for nothing looks like coverage.
    """
    return [f for f in facts if is_ephemeral_fact(f)]


def _store_size_line(path: Path) -> str | None:
    """``size: <MB> MB, <n> lines; largest kinds: review <MB> MB, …`` for the store.

    Bytes per kind, because parse cost tracks bytes and the kinds differ ~30x in
    fact size (#953). A line that is not a JSON object with a string ``kind`` is
    counted in the total and left out of the per-kind split, so the kinds sum
    to the file size within the bytes of excluded lines. ``None`` when the file
    cannot be read — the rest of the report stands without it.
    """
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    by_kind: dict[str, int] = {}
    lines = raw.splitlines(keepends=True)
    for line in lines:
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, UnicodeDecodeError):
            continue
        kind = record.get("kind") if isinstance(record, dict) else None
        if isinstance(kind, str):
            by_kind[kind] = by_kind.get(kind, 0) + len(line)
    ranked = sorted(by_kind.items(), key=lambda item: (-item[1], item[0]))
    kinds = ", ".join(f"{kind} {size / 1_000_000:.2f} MB" for kind, size in ranked) or "none"
    return f"size: {len(raw) / 1_000_000:.2f} MB, {len(lines)} lines; largest kinds: {kinds}"


def _print_note_transport(project_dir: Path, path: Path, result: dict) -> None:
    """The durable view of the two legs a fact travels after the store, each
    otherwise said once, in the output of the act that lost it: how many of
    this branch's transported facts have no note on their commit (an attach
    that failed or never ran), and how many note commits the push remote's
    tracking ref does not hold (a push that failed or never ran).

    Both read the roster ingest reads — the local ref and every fetched
    tracking ref — so a fact that arrived on a fetched note is not called
    unsent. A clone with no notes ref pays no subprocess here: the roster is
    read from the files under the git common dir (the store sits at
    ``<common>/prawduct/evidence.jsonl``), and the store count already in hand
    stands in for the bounded one. The unpushed count costs nothing unless
    the local ref exists; then one ``rev-list --count`` — over the local ref
    alone when no tracking ref does (a first push that failed or never ran),
    else against the push remote's tracking ref."""
    from . import evidence_notes  # noqa: PLC0415 — lazy; evidence_notes imports this module

    remedy = "  `prawduct-hook evidence sync` attaches this branch's and sends them"
    refs = evidence_notes.notes_refs(project_dir, common_dir=path.parent.parent)
    if refs is not None and not refs:
        transported = sum(1 for f in result["facts"] if f.get("kind") in TRANSPORTED_KINDS)
        if transported:
            print(
                f"notes: no {evidence_notes.NOTES_REF} (or fetched "
                f"refs/notes/<remote>/prawduct) in this clone — none of the "
                f"store's {transported} transported fact(s) is on a note"
            )
            print(remedy)
        return
    found = evidence_notes.unattached(project_dir, known=result, refs=refs)
    if found["status"] != "ok":
        print(f"notes: facts with no note not counted — {found['reason']}")
    else:
        # Counted over this branch's commits only (`evidence_notes.unattached`
        # bounds it, as sync's reconcile does): older facts with no note are not
        # owed one, and a bare count read as the whole store's after a sync.
        print(
            f"{len(found['missing'])} transported fact(s) with no note on their commit"
            f"{UNATTACHED_SCOPE}"
        )
        if found["missing"]:
            print(remedy)
    ahead = evidence_notes.unpushed(project_dir, refs or [])
    sync = " — run `prawduct-hook evidence sync`"
    if ahead is None:
        return
    if not ahead["tracked"]:
        print(f"{ahead['count']} note commit(s) never pushed from this clone{sync}")
    else:
        print(f"{ahead['count']} note commit(s) not yet pushed{sync if ahead['count'] else ''}")


def _cmd_status(project_dir: Path) -> int:
    path = store_path(project_dir)
    if path is None:
        print(
            f"evidence: no git repository at {project_dir} — no store here",
            file=sys.stderr,
        )
        return 1
    result = read_facts(project_dir)
    if result["status"] == "error":
        print(f"evidence: {result['reason']}", file=sys.stderr)
        return 1
    print(f"store: {path}")
    if result["status"] == "empty":
        print("empty store (created lazily on the first recorded fact)")
        return 0
    by_kind: dict[str, int] = {}
    for fact in result["facts"]:
        by_kind[fact["kind"]] = by_kind.get(fact["kind"], 0) + 1
    counts = ", ".join(f"{k}={n}" for k, n in sorted(by_kind.items())) or "none"
    print(f"facts: {counts}")
    size_line = _store_size_line(path)
    if size_line:
        print(size_line)
    from . import suite_ledger  # noqa: PLC0415 — lazy: suite_ledger imports this module

    footprint = suite_ledger.sidecar_footprint(project_dir)
    if footprint and footprint[1]:
        print(f"per-test result files: {footprint[0] / 1_000_000:.2f} MB in {footprint[1]} file(s)")
    trees = distinct_trees(result["facts"])
    print(f"trees referenced: {len(trees)}")
    _print_note_transport(project_dir, path, result)
    # Only COVERAGE-BEARING kinds belong in the wasted-cost sentence. A
    # `guard-refusal` recorded from a disposable worktree covers no branch
    # either, but saying "the review cost was spent" of it is exactly backwards
    # — no reviewer ran, which is the entire point of the record.
    ephemeral = [f for f in ephemeral_facts(result["facts"]) if f.get("kind") == "review"]
    if ephemeral:
        print(
            f"from ephemeral worktrees: {len(ephemeral)} (these COVER NO BRANCH — "
            "recorded in a disposable agent/workflow worktree whose trees no "
            "branch will ever carry; the review cost was spent, the coverage was "
            "not gained). Run reviews and test-evidence from the dispatching "
            "session instead."
        )
    if len(trees) >= TREE_COUNT_ADVISORY:
        print(
            f"NOTE: {len(trees)} distinct trees. Coverage composition is linear in this "
            "count, so the store has reached the size where compaction is worth "
            "scheduling. Advisory only — nothing is blocked, and a fact may only be "
            "dropped if no surviving path can traverse it (reachability, not age)."
        )
    if result["duplicates"]:
        print(f"duplicate appends tolerated: {result['duplicates']}")
    if result["excluded"]:
        print(f"excluded malformed lines: {result['excluded']} (see stderr)")
    if result["schema_ahead"]:
        print(
            f"SCHEMA-AHEAD records: {len(result['schema_ahead'])} — written by "
            "a newer prawduct than this reader. Gates must not be trusted in "
            "this session until the plugin is updated (/reload-plugins or "
            "restart Claude Code)."
        )
        return 2
    return 0


def _cmd_list(project_dir: Path, argv: list[str]) -> int:
    """``evidence list``: newest first, one row per fact. ``--id`` narrows to
    one fact, and ``--json`` prints each matching envelope whole as a JSON
    line, body included, for a reader that needs a fact's fields (the
    bug-report intake asks for a certifying review's chunk fields, #1141-R10)."""
    kind_filter: str | None = None
    id_filter: str | None = None
    as_json = False
    limit = 20
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--kind" and i + 1 < len(argv):
            kind_filter = argv[i + 1]
            i += 2
        elif arg == "--id" and i + 1 < len(argv):
            id_filter = argv[i + 1]
            i += 2
        elif arg == "--json":
            as_json = True
            i += 1
        elif arg == "-n" and i + 1 < len(argv):
            try:
                limit = max(1, int(argv[i + 1]))
            except ValueError:
                print(_CLI_USAGE, file=sys.stderr)
                return 2
            i += 2
        else:
            print(_CLI_USAGE, file=sys.stderr)
            return 2
    result = read_facts(project_dir)
    if result["status"] == "error":
        print(f"evidence: {result['reason']}", file=sys.stderr)
        return 1
    facts = result["facts"]
    if kind_filter is not None:
        facts = [f for f in facts if f.get("kind") == kind_filter]
    if id_filter is not None:
        facts = [f for f in facts if f.get("id") == id_filter]
    if as_json:
        for fact in list(reversed(facts))[:limit]:
            print(json.dumps(fact, sort_keys=True))
        return 0
    if not facts:
        print("no matching facts")
        return 0
    for fact in list(reversed(facts))[:limit]:
        body = fact.get("body", {})
        tree = body.get("head_tree") or body.get("at_tree")
        # Opaque bodies stay opaque: a non-string value here is a valid
        # envelope whose body this lister doesn't understand — never crash.
        if not (isinstance(tree, str) and tree):
            # A refusal nests its interval under `body.interval` ON PURPOSE, so
            # no edge-walker can mistake it for a coverage edge — which also
            # means the top-level lookup above finds nothing. Reach for it
            # explicitly rather than leaving the row blank: a listing that shows
            # only "a refusal happened, at this time" cannot answer the question
            # this record exists for ("did it ever refuse a round that turned
            # out to be needed?"), and the claim that this command IS the yield
            # query would be false.
            interval = body.get("interval")
            if isinstance(interval, dict):
                tree = interval.get("head_tree")
        tree_note = f" tree={tree[:12]}" if isinstance(tree, str) and tree else ""
        guard = body.get("guard") if isinstance(body, dict) else None
        guard_note = f" guard={guard}" if isinstance(guard, str) and guard else ""
        free = body.get("free_files") if isinstance(body, dict) else None
        if isinstance(free, list) and free:
            shown = ", ".join(str(p) for p in free[:3])
            more = f" +{len(free) - 3}" if len(free) > 3 else ""
            guard_note += f" free=[{shown}{more}]"
        # What the interval EXCLUDED, beside what it waved through. A refusal
        # taken over a committed-tree anchor while judgeable work sat
        # uncommitted is a different event from one over a clean tree — the
        # guard was still right, but the round it saved is the one most likely
        # to have been wanted, which is exactly what this query is asked to
        # settle. Recorded and unlisted, it could not settle it.
        excluded = body.get("excluded_wip") if isinstance(body, dict) else None
        if isinstance(excluded, list) and excluded:
            shown = ", ".join(str(p) for p in excluded[:3])
            more = f" +{len(excluded) - 3}" if len(excluded) > 3 else ""
            guard_note += f" excluded=[{shown}{more}]"
        elif isinstance(body, dict) and "excluded_wip" in body and excluded is None:
            # A recorded null means the check could not run, which is a third
            # answer and not the empty one. A row that renders it as silence
            # tells this query the refusal excluded nothing — the fail-open the
            # writer already refused to take.
            guard_note += " excluded=?"
        # What the ROUND-BUDGET refusal carries, for the same reason as
        # `free=`/`excluded=` above: without its own columns this guard lists as
        # a bare timestamped `guard=` row, and the retirement question ("did it
        # ever end a loop that turned out to need another round?") is answerable
        # only from how many rounds had been spent and what the refusal
        # suppressed. `blocking_left` is the safety property's own reading — a
        # nonzero there is a refusal that correctly left a gate blocked.
        spent, ceiling = body.get("spent"), body.get("budget")
        if isinstance(spent, int) and isinstance(ceiling, int):
            guard_note += f" rounds={spent}/{ceiling}"
        # The rounds the plan's cadence bought, which `spent` leaves out. A
        # record without the key predates that allowance, and its `spent`
        # counted them, so absence renders as nothing rather than as zero.
        cadence = body.get("cadence")
        if isinstance(cadence, int):
            guard_note += f" cadence={cadence}"
        bound = body.get("bound")
        if isinstance(bound, str) and bound:
            guard_note += f" bound={bound}"
        # WHICH set those rounds were counted from. The budget bounds by branch
        # lineage, or — where the span holds no commits — by the worktree the
        # rounds were recorded in. Those are different questions, so a firing
        # row that does not say which one answered cannot settle the retirement
        # question above: "six rounds" means one thing about a branch and
        # another about a worktree that has been running for a month.

        accepted = body.get("auto_accepted")
        if isinstance(accepted, int):
            guard_note += f" accepted={accepted}"
        blocking_left = body.get("blocking_left")
        if isinstance(blocking_left, int) and blocking_left:
            guard_note += f" blocking-left={blocking_left}"
        # A suite run: which tree, what it measured, and whether it measured
        # anything at all (a restamp reuses an older run's counts).
        if fact.get("kind") == "test-run" and isinstance(body, dict):
            run_tree = body.get("tree")
            if isinstance(run_tree, str) and run_tree:
                tree_note = f" tree={run_tree[:12]}"
            counts = [body.get(k) for k in ("passed", "failed", "skipped")]
            if all(isinstance(c, int) for c in counts):
                guard_note += " passed={} failed={} skipped={}".format(*counts)
            source = body.get("source")
            if isinstance(source, str) and source:
                guard_note += f" source={source}"
            duration = body.get("duration_seconds")
            if isinstance(duration, (int, float)) and not isinstance(duration, bool):
                guard_note += f" dur={duration:g}s"
            degraded = body.get("degraded")
            if isinstance(degraded, str) and degraded:
                guard_note += " DEGRADED"
        # Marked inline rather than filtered: the fact is real and stays listed;
        # what it does not do is cover a branch.
        origin = " [ephemeral — covers no branch]" if is_ephemeral_fact(fact) else ""
        print(
            f"{fact.get('ts', '-')}  {fact['kind']:<10} {fact['id']}"
            f"{tree_note}{guard_note}{origin}"
        )
    return 0
