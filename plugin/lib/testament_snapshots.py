"""Reads testament's cacheability snapshots: how many tests each suite cannot cache.

The `Test caching` switch asks this before it turns on (``caching_switch.status``), and
:func:`checked_cause` is the token check the run recorder and the verdict lint share.
Nothing here runs at session start.

**Offline, apart from one local git call.** After each run testament writes one snapshot
per project and suite, ``<home>/client/cacheability/<project>.<suite>.json``
(testament #287, ``cache_advice.write``), holding the coordinator's cacheability row as
``row``. The project is the ``name`` in this repo's ``.testament.toml``, which testament
requires.

**A snapshot counts only when its ``tree`` is the tree of a commit on this branch.** The
file may be any worktree's or clone's last run. Its ``commit`` cannot say which: it is a
synthetic commit in testament's own store, never one of this repo's. Its ``tree`` is the
git tree of the content the run shipped, so it equals a commit's tree exactly when the run
was of that commit with nothing uncommitted. One whose tree is no tree of HEAD's last
:data:`_HISTORY_TREES` commits is skipped, and the reason names it. In a repo whose git
filters change file bytes (autocrlf or eol, LFS, ident) no run may ever match, so the
switch cannot be shown at zero there.

**A suite speaks through its newest usable file.** An envelope is unusable when it is of an
unknown version, holds no ``row``, is narrowed only, or is not of this branch's history.
Each file is checked before any is chosen, so a stale backup or a later narrowed or
off-branch run beside a good snapshot changes nothing.

**Foreign text is checked before it is echoed.** Kinds and scopes must be plain words and
sites ``path:function`` tokens; a reason echoes a snapshot's version, tree or file name
only when it passes the same kind of check.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from . import core, evidence

#: The envelope version this reader knows (testament #287).
_ENVELOPE_V = 1

#: Anchored with ``\Z``, not ``$``: ``$`` also matches before a final newline, and
#: a percent-decoded token can end in one.
_WORD_RE = re.compile(r"^[a-z][a-z0-9_-]{0,39}\Z")
_SITE_RE = re.compile(r"^[A-Za-z0-9_./-]{1,200}:[A-Za-z_<][A-Za-z0-9_.<>]{0,120}\Z")
#: What a note may echo of a snapshot: its file's name, and its tree.
_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9 _.+-]{1,120}\Z")
_TREE_RE = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")

#: How far back a snapshot's tree may be: HEAD's last this-many commits. One git
#: call lists them; a clean run older than this reports causes too stale to act on,
#: so it is skipped like an off-branch one.
_HISTORY_TREES = 500

#: The manifest testament reads at the project root, and so the project's name.
_MANIFEST = core.TESTAMENT_MANIFEST


def snapshot_dir() -> Path:
    """Where testament writes its cacheability snapshots: testament's
    ``cache_advice.snapshot_dir``, ``<home>/client/cacheability`` with ``<home>``
    ``$TESTAMENT_HOME`` when set, else ``~/.local/share/testament``. testament names
    each file ``<project>.<suite>.json``; :func:`_snapshots` does not rely on that
    name, and reads which project a file is from its content."""
    home = os.environ.get("TESTAMENT_HOME")
    base = Path(home) if home else Path.home() / ".local" / "share" / "testament"
    return base / "client" / "cacheability"


def _project(root: Path, notes: "list[str]") -> "str | None":
    """The project testament files this repo's snapshots under: ``name`` in its
    manifest. testament has no fallback name: its manifest loader refuses a manifest
    without one, so no snapshot of this repo can exist under any other. ``None`` when
    there is no manifest (testament is not used here), and ``""`` when one exists but
    names no project, with why in ``notes``."""
    try:
        data = tomllib.loads((root / _MANIFEST).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        notes.append(f"{_MANIFEST} could not be read ({type(exc).__name__})")
        return ""
    name = data.get("name")
    if not (isinstance(name, str) and name and "/" not in name and not name.startswith(".")):
        notes.append(f"{_MANIFEST} names no project, and testament refuses a manifest without a name")
        return ""
    return name


def _snapshots(root: Path, notes: "list[str]") -> "list[tuple[Path, dict]] | None":
    """This project's envelopes, each with its file, unchecked; ``None`` when it
    could not look at all (the manifest names no project, or the directory would
    not list).

    The one home of "which files are this repo's". Every ``*.json`` in
    :func:`snapshot_dir` is opened and kept when its ``project`` is the manifest's
    name, whatever the file is called; any other file, one that will not parse
    included, is passed over and never costs this one anything. ``[]`` when testament
    has written nothing for this project. Which file speaks for a suite is
    :func:`_speaking`'s question.
    """
    directory = snapshot_dir()
    if not directory.is_dir():
        return []
    project = _project(root, notes)
    if project is None:
        return []
    if not project:
        return None
    try:
        paths = sorted(p for p in directory.iterdir() if p.suffix == ".json")
    except OSError as exc:
        notes.append(f"the snapshot directory {directory} could not be listed ({exc})")
        return None
    found = []
    for path in paths:
        try:
            envelope = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError):
            continue
        if isinstance(envelope, dict) and envelope.get("project") == project:
            found.append((path, envelope))
    return found


def _generated(envelope: dict) -> "tuple[int, datetime]":
    """A sort key for ``generated_at`` read as a time: an ISO 8601 string (``Z`` or
    an offset, any fraction; a naive one is UTC) or epoch seconds. One that is
    neither sorts before every time, so it never outranks a readable one."""
    value = envelope.get("generated_at")
    when = None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        try:
            when = datetime.fromtimestamp(value, timezone.utc)
        except (OverflowError, OSError, ValueError):
            when = None
    elif isinstance(value, str):
        try:
            text = value[:-1] + "+00:00" if value.endswith("Z") else value
            when = datetime.fromisoformat(text)
        except ValueError:
            when = None
        if when is not None and when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
    return (1, when) if when is not None else (0, datetime.min.replace(tzinfo=timezone.utc))


def _shown(path: Path) -> str:
    """A snapshot's file as a note may name it: its path when its name is plain."""
    return str(path) if _SAFE_NAME_RE.match(path.name) else f"a file in {path.parent}"


class _NoHistory(Exception):
    """git could not list this branch's history, so no tree can be checked."""


def _history_trees(root: Path) -> "frozenset[str] | None":
    """The trees of HEAD's last :data:`_HISTORY_TREES` commits, or ``None`` when git
    could not list them. A snapshot is this branch's when its ``tree`` is one."""
    rc, out, _err = evidence.run_git(
        root, "log", f"--max-count={_HISTORY_TREES}", "--format=%T", "HEAD"
    )
    if rc != 0:
        return None
    return frozenset(out.split())


def checked_cause(kind: object, site: object, scope: object) -> bool:
    """Whether a cause's tokens may reach a governance surface: kinds and scopes
    plain words, sites ``path:function``. The one check, shared by the
    recorder that keeps a run's cache verdict (``caching_switch.cache_verdict``) and
    the lint that rates it (``cache_verdict_lint``), so foreign text reaches neither."""
    return (isinstance(kind, str) and bool(_WORD_RE.match(kind))
            and isinstance(scope, str) and bool(_WORD_RE.match(scope))
            and isinstance(site, str) and bool(_SITE_RE.match(site)))


def _count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _problem(path: Path, envelope: dict, suite: "str | None", trees) -> "str | None":
    """Why ``envelope`` cannot speak for its suite, as a note says it, or ``None``.
    ``trees()`` gives this branch's trees, asked only of an envelope that reaches
    the tree check, so a directory of narrowed runs costs no git call."""
    version = envelope.get("v")
    if version != _ENVELOPE_V:
        if _count(version):
            return f"{_shown(path)}'s snapshot version {version} is not one this reader knows"
        return f"{_shown(path)}'s snapshot is of an unknown version"
    if not isinstance(envelope.get("row"), dict):
        return f"{_shown(path)} is not a cacheability snapshot"
    if suite is None:
        return f"{_shown(path)}'s suite name is not a plain word"
    if envelope.get("selection") != "full":
        # A narrowed run (`-k`, a path) is not the suite's state, and its absence
        # of causes proves nothing; testament writes one only where the suite has
        # no full run.
        return f"suite `{suite}` has only a narrowed run's snapshot; run the whole suite once"
    tree = envelope.get("tree")
    if isinstance(tree, str) and tree in trees():
        return None
    shown = repr(tree[:12]) if isinstance(tree, str) and _TREE_RE.match(tree) else "an unreadable tree"
    return (
        f"suite `{suite}`'s snapshot is of tree {shown}, which is no commit of this "
        "branch's recent history (a run with uncommitted work, perhaps another "
        "worktree's, or another branch's); run the suite here on a clean commit"
    )


def _speaking(root: Path, notes: "list[str]") -> "list[tuple[str | None, dict | None, str | None]] | None":
    """Per suite, the envelope that speaks for it — its newest usable file — or
    ``None`` and why the newest file is unusable: ``[(suite, envelope, problem)]``.
    ``None`` when it could not look at all, with why in ``notes``."""
    found = _snapshots(root, notes)
    if found is None:
        return None
    groups: dict[object, list[tuple[Path, dict]]] = {}
    for path, envelope in found:
        suite = envelope.get("suite")
        key = suite if isinstance(suite, str) and _WORD_RE.match(suite) else ("file", path)
        groups.setdefault(key, []).append((path, envelope))

    history: list = []

    def trees() -> "frozenset[str]":
        if not history:
            listed = _history_trees(root)
            if listed is None:
                raise _NoHistory
            history.append(listed)
        return history[0]

    out: list = []
    try:
        for key, files in groups.items():
            suite = key if isinstance(key, str) else None
            files.sort(key=lambda item: (_generated(item[1]), str(item[0])), reverse=True)
            problems = [_problem(path, envelope, suite, trees) for path, envelope in files]
            chosen = next((env for (_p, env), why in zip(files, problems) if why is None), None)
            out.append((suite, chosen, None if chosen is not None else problems[0]))
    except _NoHistory:
        notes.append("git could not list this branch's history")
        return None
    return out


def _declared_suites(root: Path) -> "list[str] | None":
    """The suites ``.testament.toml`` declares — its ``[suites.<name>]`` tables, or
    testament's one ``default`` suite when it declares none — or ``None`` when the
    manifest cannot be read."""
    try:
        data = tomllib.loads((root / _MANIFEST).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError):
        return None
    suites = data.get("suites")
    if isinstance(suites, dict) and suites:
        return sorted(name for name in suites if isinstance(name, str))
    return ["default"]


def undeclared_by_suite(root: Path) -> "tuple[dict[str, int] | None, str]":
    """Each suite's undeclared uncacheable test count, from a whole-suite run of
    HEAD's tree — the `Test caching` switch's precondition (owner ruling
    2026-12-02: it turns on only at zero). ``(None, why)`` when zero cannot be
    vouched for: no manifest, a suite the manifest declares with no usable
    snapshot, or one whose newest usable snapshot is not of HEAD's tree (turning
    a gate on asks for the tree it will guard). A snapshot naming no suite belongs to none and is passed over.
    A suite's ``uncacheable`` count excludes what the project declared: testament
    splits ``items`` into ``cacheable``, ``uncacheable`` and ``declared``."""
    if not (root / _MANIFEST).is_file():
        return None, "no .testament.toml here, so testament does not run these tests"
    declared = _declared_suites(root)
    if declared is None:
        return None, f"{_MANIFEST} could not be read"
    for name in declared:
        if not _WORD_RE.match(name):
            # A snapshot under a name the token check refuses belongs to no suite
            # here, so this suite could never be shown at zero.
            return None, f"suite `{name[:60]}` has a name testament's snapshot cannot be matched by (a plain lowercase word)"
    notes: "list[str]" = []
    chosen = _speaking(root, notes)
    if chosen is None:
        return None, "; ".join(notes) or "testament's cacheability snapshots could not be read"
    rc, head, _ = evidence.run_git(root, "rev-parse", "HEAD^{tree}")
    if rc != 0 or not head.strip():
        return None, "HEAD's tree could not be read"
    head = head.strip()
    by_suite = {suite: (envelope, problem) for suite, envelope, problem in chosen if suite}
    counts: dict[str, int] = {}
    for suite in declared:
        envelope, problem = by_suite.get(suite, (None, "testament has no whole-suite run of it here"))
        if envelope is None:
            return None, f"suite `{suite}`: {problem}; run it in full at HEAD"
        if envelope.get("tree") != head:
            return None, f"suite `{suite}`'s newest run is not of HEAD's tree; run it in full at HEAD"
        n = ((envelope.get("row") or {}).get("counts") or {}).get("uncacheable")
        if not isinstance(n, int) or isinstance(n, bool):
            return None, f"suite `{suite}`'s snapshot carries no uncacheable count"
        counts[suite] = n
    return counts, ""


