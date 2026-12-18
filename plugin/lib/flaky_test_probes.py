"""Post-sync advisory probe: a test seen flaky that has no backlog item yet.

A flake is a test that failed and then passed on a retry: the recorder's own
(``test-evidence record --rerun-failed``) or the runner's (``<flakyFailure>`` in its
report, which testament writes for a test its ``[retry]`` passed). A retry keeps the
run green, which is the point of it, and is also how a flake goes unfixed: nothing
holds it red, so nothing makes it anyone's work. The owner's answer (owner ruling
2026-12-07, "flakes and tier 2") is a backlog item for each flaky test no branch
touched. This probe finds those with none and names them; its agent action files one
item per test through ``/prawduct:backlog``. The probe itself writes nothing and posts
nothing.

A test that fails on every attempt is not a flake and is not this probe's: it stays
red and is fixed as a defect, by the gates that already hold a red run.

**Where a flake is seen.** The saved record's ``flaky`` entries, and the ``flaky``
entries every ``test-run`` fact in the evidence store carries (a whole run's and a
narrowed run's), for the last :data:`LOOKBACK_DAYS` days. Files only, read once: the
probe runs at every session start, so neither the network nor the per-test results
are on its path. A flake the entry marks ``touched`` (the branch that recorded it
changed the test) is that branch's to explain, as ``/prawduct:pr`` says; it gets an
item only once a run no branch touched sees it again.

**One test, one id.** The recorder names a test ``classname::name`` (JUnit's own
attributes, so every ecosystem reads the same); a pytest report also gives the file,
so :func:`names` recovers the node id (``tests/test_x.py::TestY::test_z``) the advisory
shows. An item counts as filed for a test when its title carries the test's mark
(:func:`mark`), or its title or body names either form of the id. The mark is what
:func:`item_title` prescribes, because a full id often does not fit an issue title, and
the cache lists a closed issue by its title alone: an item naming the test only in its
body would stop counting once it closed (#1354). A closed item counts too: its test was
filed once, so a flake that comes back after its fix raises nothing here: the backlog
skill says to reopen that item rather than start another.

**Still in the tree.** A flake in a test that has since been deleted or renamed needs
no item. A test whose file is known is kept only while that file exists, at the
repo's root or one or two directories down (a runner started in a subdirectory names
files from there), and holds the test's name as a whole word; a test whose file cannot
be known (no ``file`` in the report, and a classname that names no file here, as in
most non-Python reports) is kept, since a missed flake costs more than a stale line.

**Only checked ids reach the briefing.** A test id is the product's own text arriving
at a governance surface that renders into the model's context. An id is carried only
when :func:`checked_id` passes it (one printable line, bounded, no backtick: the
check the cache verdict uses too, ``caching_switch.TEST_ID_RE``); anything else is dropped, counted in the summary and named in a NOTE. The probe still looked,
so a dropped id never holds an advisory open.

**One advisory, its id following the set of unfiled tests.** Evidence is the sorted
keys, so a dismissal holds until a flake is newly seen or gets its item, and filing
an item for one test takes that test out of the next sync's advisory.

Registered at the composition root (``lib/probe_families.register_all``).
"""

from __future__ import annotations

import glob
import hashlib
import re
import sys
from datetime import timedelta
from pathlib import Path

from . import caching_switch, clock, evidence, gitstate, suite_ledger
from .advisory_store import AdvisoryCandidate, Codebase, ProjectState, register_probe
from .backlog import issuefmt
from .backlog.legacy import parse_backlog
from . import backlog_selector
from .backlog_probes import _backlog_path, _read_text

FEATURE = "flaky-tests"
PROBE_TYPE = "unfiled-flaky-tests"
PROBE_VERSION = 1

#: How an item's title for one flaky test starts (:func:`item_title`).
TITLE_PREFIX = "Flaky test"

#: Room the title leaves under the issue standard's limit for the ``area: `` prefix
#: ``backlog file`` puts in front of it.
_AREA_ROOM = 32

#: How far back a flake counts: the evidence store's own per-run retention.
LOOKBACK_DAYS = suite_ledger.RETENTION_DAYS

#: Ids named in the summary; the rest are counted.
_SUMMARY_IDS = 5

#: How many directories below the root a test file is looked for when the report's
#: path is not at the root: a runner started in ``backend/`` names ``tests/x.py``.
_SUBDIR_DEPTH = 2


def checked_id(test_id: object) -> bool:
    """Whether a test id may reach the briefing."""
    return isinstance(test_id, str) and bool(caching_switch.TEST_ID_RE.fullmatch(test_id))


def mark(key: str) -> str:
    """The short mark standing for one test in a title, from its ``classname::name`` key,
    so it is the same whichever form the report gave the id in."""
    digest = hashlib.sha256(key.encode("utf-8", "backslashreplace")).hexdigest()
    return f"[{digest[:8]}]"


def item_title(key: str) -> str:
    """The title to file one flaky test under: its mark, then as much of the test's bare
    name as fits. The mark alone when the name would fail the title check ``backlog file``
    blocks on: a name is the product's text, and may read as two claims or a placeholder."""
    head = f"{TITLE_PREFIX} {mark(key)}"
    name = " ".join(key.rsplit("::", 1)[-1].split())
    title = f"{head} {name}"[: issuefmt.TITLE_MAX - _AREA_ROOM].rstrip()
    return head if issuefmt.lint_title(title) else title


def names(test_id: str, file: "str | None", root: Path) -> "tuple[str, str | None, str | None]":
    """``(key, node id, test file)`` for one flake.

    ``key`` is the recorder's ``classname::name`` form. A pytest node id
    (``tests/test_x.py::TestY::test_z``) becomes ``tests.test_x.TestY::test_z``. A
    ``classname::name`` id gets its node id and file from ``file`` when the report gave
    one, else from the longest dotted prefix of the classname that is a ``.py`` file
    under ``root``; with neither, both are ``None``."""
    parts = test_id.split("::")
    if len(parts) >= 2 and parts[0].endswith(".py"):
        module = parts[0][: -len(".py")].replace("/", ".")
        classname = ".".join([module, *parts[1:-1]])
        return f"{classname}::{parts[-1]}", test_id, parts[0]
    if len(parts) != 2:
        return test_id, None, None
    classname, name = parts
    path = file.strip() if isinstance(file, str) and file.strip().endswith(".py") else None
    if path is None:
        dotted = classname.split(".")
        for end in range(len(dotted), 0, -1):
            candidate = "/".join(dotted[:end]) + ".py"
            if (root / candidate).is_file():
                path = candidate
                break
    if path is None:
        return test_id, None, None
    module = path[: -len(".py")].replace("/", ".")
    if classname != module and not classname.startswith(module + "."):
        return test_id, None, path
    classes = classname[len(module) + 1 :].split(".") if classname != module else []
    return test_id, "::".join([path, *classes, name]), path


def _test_files(path: str, root: Path) -> "list[Path]":
    """Where ``path`` is in this tree: at the root, else up to :data:`_SUBDIR_DEPTH`
    directories down, which is where a runner started in a subdirectory found it."""
    direct = root / path
    if direct.is_file():
        return [direct]
    found: list[Path] = []
    for depth in range(1, _SUBDIR_DEPTH + 1):
        found.extend(p for p in root.glob("*/" * depth + glob.escape(path)) if p.is_file())
    return found


def still_in_tree(name: str, path: "str | None", root: Path) -> bool:
    """Whether the test is still there: a file at ``path`` holds the test's name (its
    parameters dropped) as a whole word. Unknown when no file is known, and then kept."""
    if path is None:
        return True
    pattern = re.compile(r"(?<![\w])" + re.escape(name.split("[", 1)[0]) + r"(?![\w])")
    for candidate in _test_files(path, root):
        try:
            text = candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if pattern.search(text):
            return True
    return False


def _recorder_flakes(root: Path) -> "tuple[list[tuple[str, str | None]], int]":
    """``[(id, file)]`` of every flake the recorder saw in the lookback that no branch
    touched, and how many ids failed the check: the saved record's and every
    ``test-run`` fact's ``flaky`` entries."""
    from . import gates  # noqa: PLC0415 — lazy: gates is heavy, and only this reader needs it

    entries: list[dict] = []
    record, _why = gates._parse_test_evidence(gitstate.get_prawduct_dir(root))
    entries.extend(gates.flaky_entries((record or {}).get("flaky")))
    # Facts carry `ts` as `YYYY-MM-DDTHH:MM:SSZ`, which sorts as the time it names.
    since = (clock.now() - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    for fact in evidence.facts_of_kind(evidence.read_facts(root), "test-run"):
        if isinstance(fact.get("ts"), str) and fact["ts"] >= since:
            entries.extend(gates.flaky_entries((fact.get("body") or {}).get("flaky")))
    found = [(e["id"], e.get("file")) for e in entries if e.get("touched") is not True]
    kept = [(i, f if isinstance(f, str) else None) for i, f in found if checked_id(i)]
    return kept, len(found) - len(kept)


class _BacklogUnreadable(Exception):
    """The backlog could not be read, so which flakes are filed is unknown."""


def _item_texts(state: ProjectState, codebase: Codebase) -> "list[str]":
    """What names a test as filed: every open item's title and body and every closed
    item's title, from whichever backend this repo uses. Raises
    :class:`_BacklogUnreadable` when the Issues cache cannot answer, or when the
    backlog lives in an external tracker."""
    from .norm_probes import _live_scope  # noqa: PLC0415 — the backends' one scope rule

    scope = _live_scope(state)
    if scope is not None:
        from .backlog import cachequery  # noqa: PLC0415 — lazy: only a repo on an issue backlog

        now = clock.now()
        open_ = cachequery.open_items(codebase.root, scope=scope, now=now)
        every = cachequery.by_area(codebase.root, scope=scope, now=now, open_only=False)
        for result in (open_, every):
            if result.get("status") != "ok":
                raise _BacklogUnreadable((result.get("error") or {}).get("code") or "unavailable")
        texts = [
            f"{item.get('title') or ''}\n{item.get('body') or ''}"
            for item in (open_.get("data") or {}).get("items") or []
        ]
        texts.extend(
            item.get("title") or ""
            for group in (every.get("data") or {}).get("groups") or []
            for item in group.get("items") or []
        )
        return texts
    if not backlog_selector.markdown_is_live(state):
        # Neither the Issues cache nor the file: an external tracker, which prawduct
        # cannot read, so whether a flake is filed there is unknown.
        raise _BacklogUnreadable("the backlog lives in an external tracker prawduct cannot read")
    text = _read_text(_backlog_path(codebase))
    if not text:
        return []
    return [f"{item.title}\n{item.body}" for item in parse_backlog(text).items]


def _note(text: str) -> None:
    print(f"NOTE: flaky-test probe: {text}", file=sys.stderr)


def unfiled(state: ProjectState, codebase: Codebase) -> "tuple[list[tuple[str, str | None]], int] | None":
    """``([(key, node id)], dropped)`` for each flake still in the tree that no item
    names, sorted by key, and how many ids could not be checked; ``None`` when the
    backlog could not be read."""
    root = codebase.root
    recorded, dropped = _recorder_flakes(root)
    seen: dict[str, "str | None"] = {}
    for test_id, file in recorded:
        key, node, path = names(test_id, file, root)
        name = key.rsplit("::", 1)[-1]
        if not still_in_tree(name, path, root):
            continue
        seen[key] = seen.get(key) or node
    if not seen:
        return [], dropped
    try:
        texts = _item_texts(state, codebase)
    except _BacklogUnreadable as exc:
        _note(f"could not look: the backlog could not be read ({exc}) — no open "
              "unfiled-flaky-tests advisory resolves")
        return None
    out = [
        (key, node) for key, node in sorted(seen.items())
        if not any(
            mark(key) in text or _names(text, key) or (node and _names(text, node))
            for text in texts
        )
    ]
    return out, dropped


def _names(text: str, test_id: str) -> bool:
    """Whether ``text`` names ``test_id`` as a whole id: ``tests.a::test_b`` is not named by
    a line about ``tests.a::test_b2``, nor ``x::t`` by ``tests.x::t``."""
    return re.search(r"(?<![\w./])" + re.escape(test_id) + r"(?![\w\[])", text) is not None


def probe_unfiled_flaky_tests(state: ProjectState, codebase: Codebase):
    """One advisory naming every flaky test still in the tree with no backlog item."""
    found = unfiled(state, codebase)
    if found is None:
        return None
    tests, dropped = found
    if dropped:
        # Looked at, never shown: the id is the product's text and failed the check. It
        # cannot be filed from here, so it is said, and it holds nothing open.
        _note(f"{dropped} flaky test id(s) were not shown: each is more than one printable "
              "line, holds a backtick or is over the length bound")
    if not tests:
        return []
    named = ", ".join(
        f"`{node or key}` (title `{item_title(key)}`)" for key, node in tests[:_SUMMARY_IDS]
    )
    more = len(tests) - _SUMMARY_IDS
    candidate = AdvisoryCandidate(
        type=PROBE_TYPE,
        evidence=tuple(key for key, _node in tests),
        trigger_summary=(
            f"{len(tests)} test(s) passed only on a retry and have no backlog item: {named}"
            + (f"; and {more} more" if more > 0 else "")
            + (f"; {dropped} flaky test id(s) could not be shown" if dropped else "")
            + ". File one item per test under the title shown, whose bracketed mark is how this "
            "advisory knows the test is filed, open or closed; its body the full id, the first "
            "failure and where it was seen (`testament history '<id>'` where the repo uses testament)."
        ),
        owner_action=(
            "Say go and each of these tests gets a backlog item of its own, so its flakiness is "
            "fixed as work rather than retried away. Dismissing this hides it until another test "
            "is seen flaky."
        ),
        recommended_action="/prawduct:backlog add",
        priority="info",
    )
    return [candidate]


def register() -> None:
    """Register the flaky-test probe. Idempotent (register_probe overwrites)."""
    register_probe(FEATURE, PROBE_TYPE, PROBE_VERSION, probe_unfiled_flaky_tests)
