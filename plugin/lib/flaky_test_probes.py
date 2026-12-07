"""Post-sync advisory probe: a test seen flaky that has no backlog item yet.

A flake is a test that failed and then passed on a retry: the recorder's own
(``test-evidence record --rerun-failed``) or the runner's (``<flakyFailure>`` in its
report, which testament writes for a test its ``[retry]`` passed). A retry keeps the
run green, which is the point of it, and is also how a flake goes unfixed: nothing
holds it red, so nothing makes it anyone's work. The owner's answer (owner ruling
2026-12-07, "flakes and tier 2") is a backlog item per flaky test. This probe finds
the flakes that have none and names them; its agent action files one item per test
through ``/prawduct:backlog``. The probe itself writes nothing and posts nothing.

A test that fails on every attempt is not a flake and is not this probe's: it stays
red and is fixed as a defect, by the gates that already hold a red run.

**Where a flake is seen.** Every product: the saved record's ``flaky`` entries, a
narrowed run's ``flaky`` entries in the evidence store, and each recorded command
run's per-test results (``suite_ledger``'s retried outcome), which the store keeps
for :data:`suite_ledger.RETENTION_DAYS` days. Where the repo runs its tests on
testament: the flakiest list testament keeps across every client and CI run, read
from a snapshot the recorder refreshes after each record (:func:`refresh_testament`).
The probe reads local files only, because it runs at every session start and the
network must not be on that path.

**One test, one id.** The recorder names a test ``classname::name`` (JUnit's own
attributes, so every ecosystem reads the same); testament names a pytest test by its
node id (``tests/test_x.py::TestY::test_z``). :func:`names` turns either into the
recorder's form, the advisory's key, and recovers the node id where the test file
is known. An item counts as filed for a test when its title or body names either
form, so the item's fixed title (:data:`TITLE_PREFIX` plus the id) is one way to
name it, never the only one.

**Still in the tree.** A flake in a test that has since been deleted or renamed
needs no item. A test whose file is known is kept only while the file exists and
holds the test's name; a test whose file cannot be found (no ``file`` in the report,
and a classname that names no file here, as in most non-Python reports) is kept,
since a missed flake costs more than a stale line.

**Only checked ids reach the briefing.** A test id is foreign-written text arriving
at a governance surface that renders into the model's context (testament's snapshot
most of all). An id is carried only when every character is a word character or one
of :data:`_ID_RE`'s few punctuation marks; anything else is dropped and counted.

**One advisory, its id following the set of unfiled tests.** Evidence is the sorted
keys, so a dismissal holds until a flake is newly seen or gets its item, and filing
an item for one test takes that test out of the next sync's advisory.

Registered at the composition root (``lib/probe_families.register_all``).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

from . import clock, core, evidence, gitstate, suite_ledger
from .advisory_store import AdvisoryCandidate, Codebase, CouldNotLook, ProjectState, register_probe
from .backlog.legacy import parse_backlog
from .backlog_probes import _backlog_path, _read_text, post_cutover

FEATURE = "flaky-tests"
PROBE_TYPE = "unfiled-flaky-tests"
PROBE_VERSION = 1

#: The title an item for one flaky test is filed under: this, then the test's id.
TITLE_PREFIX = "Flaky test: "

#: What a test id may hold to be carried: word characters and the punctuation test
#: ids are made of (paths, ``::``, parameters, dotted classnames).
_ID_RE = re.compile(r"^[\w./:\[\]\-,=+@ ()]{1,300}\Z")

#: How far back a flake counts: the per-test results' own retention.
LOOKBACK_DAYS = suite_ledger.RETENTION_DAYS

#: Ids named in the summary; the rest are counted.
_SUMMARY_IDS = 5

#: testament's flakiest list, as the recorder last fetched it, beside the evidence store.
SNAPSHOT_NAME = "testament-flakiest.json"
_SNAPSHOT_V = 1
#: How long one ``testament tests flakiest`` may take before the refresh gives up.
TESTAMENT_SECONDS = 30
#: Rows asked of testament per suite.
TESTAMENT_LIMIT = 200


def checked_id(test_id: object) -> bool:
    """Whether a test id may reach the briefing."""
    return isinstance(test_id, str) and bool(_ID_RE.match(test_id))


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


def still_in_tree(name: str, path: "str | None", root: Path) -> bool:
    """Whether the test is still there: its file exists and holds the test's name
    (its parameters dropped). Unknown when no file is known, and then kept."""
    if path is None:
        return True
    try:
        text = (root / path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    return name.split("[", 1)[0] in text


def _recorder_flakes(root: Path) -> "tuple[list[tuple[str, str | None]], int]":
    """``[(id, file)]`` of every flake the recorder saw in the lookback, and how many
    ids failed the check: the saved record's, a narrowed run's, and each command run's
    retried tests."""
    from . import gates  # noqa: PLC0415 — lazy: gates is heavy, and only this reader needs it

    found: list[tuple[str, "str | None"]] = []
    record, _why = gates._parse_test_evidence(gitstate.get_prawduct_dir(root))
    for entry in gates.flaky_entries((record or {}).get("flaky")):
        found.append((entry["id"], entry.get("file")))
    # Facts carry `ts` as `YYYY-MM-DDTHH:MM:SSZ`, which sorts as the time it names.
    since = (clock.now() - timedelta(days=LOOKBACK_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store = evidence.read_facts(root)
    for fact in store.get("facts") or []:
        if not isinstance(fact.get("ts"), str) or fact["ts"] < since:
            continue
        body = fact.get("body") or {}
        if fact.get("kind") == "test-run":
            for entry in gates.flaky_entries(body.get("flaky")):
                found.append((entry["id"], entry.get("file")))
        elif fact.get("kind") == suite_ledger.KIND:
            rows = suite_ledger.read_results(root, body) or {}
            for test_id, (outcome, _secs, file) in rows.items():
                if outcome == suite_ledger.RETRIED:
                    found.append((test_id, file))
    kept = [(i, f if isinstance(f, str) else None) for i, f in found if checked_id(i)]
    return kept, len(found) - len(kept)


def snapshot_path(root: Path) -> "Path | None":
    """Where the recorder keeps testament's flakiest list: beside the clone-shared store."""
    store = evidence.store_path(root)
    return None if store is None else store.parent / SNAPSHOT_NAME


def _testament_flakes(root: Path) -> "tuple[list[str], int]":
    """The ids in the recorder's snapshot of testament's flakiest list, and how many
    failed the check. Nothing when there is no snapshot (testament not used, or never
    recorded here) or it is not one this reader knows."""
    path = snapshot_path(root)
    if path is None:
        return [], 0
    try:
        snapshot = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return [], 0
    if not isinstance(snapshot, dict) or snapshot.get("v") != _SNAPSHOT_V:
        return [], 0
    if snapshot.get("project") != _project(root):
        return [], 0
    ids = [i for suite in (snapshot.get("suites") or {}).values() if isinstance(suite, list) for i in suite]
    kept = [i for i in ids if checked_id(i)]
    return kept, len(ids) - len(kept)


def _project(root: Path) -> "str | None":
    """The testament project this repo's tests run under: ``name`` in its manifest."""
    from .testament_cache_probes import _project as manifest_project  # noqa: PLC0415 — one reader of the manifest

    project = manifest_project(root)
    return project or None


def refresh_testament(root: Path, run=subprocess.run) -> "str | None":
    """Fetch testament's flakiest list for each suite the manifest declares and keep
    it as this clone's snapshot. Called by the recorder after a record whose declared
    commands run testament, which already needed the coordinator. Returns a note when
    it could not refresh; the previous snapshot is then left as it was."""
    from .testament_cache_probes import _declared_suites  # noqa: PLC0415 — one reader of the manifest

    project = _project(root)
    path = snapshot_path(root)
    suites = _declared_suites(root)
    if project is None or path is None or suites is None:
        return None
    found: dict[str, list[str]] = {}
    for suite in suites:
        argv = [
            "testament", "tests", "flakiest", "--project", project, "--suite", suite,
            "--since", f"{LOOKBACK_DAYS}d", "--limit", str(TESTAMENT_LIMIT), "--json",
        ]
        try:
            done = run(  # noqa: S603 — list-form argv, no shell (project preference)
                argv, cwd=root, capture_output=True, encoding="utf-8", errors="replace",
                timeout=TESTAMENT_SECONDS, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return f"testament's flakiest list was not refreshed ({type(exc).__name__})"
        try:
            answer = json.loads(done.stdout)
        except ValueError:
            answer = None
        rows = ((answer or {}).get("result") or {}).get("rows") if isinstance(answer, dict) else None
        if done.returncode != 0 or not (isinstance(answer, dict) and answer.get("ok")) or not isinstance(rows, list):
            return f"testament's flakiest list for suite `{suite}` was not refreshed (exit {done.returncode})"
        found[suite] = sorted({r["item_id"] for r in rows if isinstance(r, dict) and isinstance(r.get("item_id"), str)})
    snapshot = {"v": _SNAPSHOT_V, "project": project, "at": clock.now().isoformat(), "suites": found}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = core.temp_sibling(path)
        tmp.write_text(json.dumps(snapshot, sort_keys=True) + "\n", encoding="utf-8")
        tmp.replace(path)
    except OSError as exc:
        return f"testament's flakiest list could not be kept ({exc})"
    return None


class _BacklogUnreadable(Exception):
    """The backlog could not be read, so which flakes are filed is unknown."""


def _open_item_texts(state: ProjectState, codebase: Codebase) -> "list[str]":
    """The title and body of every open backlog item, from whichever backend this repo
    uses. Raises :class:`_BacklogUnreadable` when the Issues cache cannot answer."""
    from .norm_probes import _is_dead, _live_scope  # noqa: PLC0415 — the backends' one open-item rule

    scope = _live_scope(state)
    if scope is not None:
        from .backlog import cachequery  # noqa: PLC0415 — lazy: only a repo on an issue backlog

        result = cachequery.open_items(codebase.root, scope=scope, now=clock.now())
        if result.get("status") != "ok":
            raise _BacklogUnreadable((result.get("error") or {}).get("code") or "unavailable")
        return [
            f"{item.get('title') or ''}\n{item.get('body') or ''}"
            for item in (result.get("data") or {}).get("items") or []
        ]
    if post_cutover(state):
        raise _BacklogUnreadable("cut over to Issues with no backlog_service_repo named")
    text = _read_text(_backlog_path(codebase))
    if not text:
        return []
    return [f"{item.title}\n{item.body}" for item in parse_backlog(text).items if not _is_dead(item)]


def _note(why: str) -> None:
    print(f"NOTE: flaky-test probe could not look: {why} — no open unfiled-flaky-tests advisory resolves", file=sys.stderr)


def unfiled(state: ProjectState, codebase: Codebase) -> "tuple[list[tuple[str, str | None]], int] | None":
    """``([(key, node id)], dropped)`` for each flake still in the tree with no open
    item naming it, sorted by key; ``None`` when the backlog could not be read."""
    root = codebase.root
    recorded, dropped = _recorder_flakes(root)
    from_testament, dropped_t = _testament_flakes(root)
    seen: dict[str, "str | None"] = {}
    for test_id, file in [*recorded, *[(i, None) for i in from_testament]]:
        key, node, path = names(test_id, file, root)
        name = key.rsplit("::", 1)[-1]
        if not still_in_tree(name, path, root):
            continue
        seen[key] = seen.get(key) or node
    if not seen:
        return [], dropped + dropped_t
    try:
        texts = _open_item_texts(state, codebase)
    except _BacklogUnreadable as exc:
        _note(f"the backlog could not be read ({exc})")
        return None
    out = [
        (key, node) for key, node in sorted(seen.items())
        if not any(_names(text, key) or (node and _names(text, node)) for text in texts)
    ]
    return out, dropped + dropped_t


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
    if not tests:
        return CouldNotLook([]) if dropped else []
    shown = [node or key for key, node in tests]
    named = ", ".join(f"`{i}`" for i in shown[:_SUMMARY_IDS])
    more = len(shown) - _SUMMARY_IDS
    candidate = AdvisoryCandidate(
        type=PROBE_TYPE,
        evidence=tuple(key for key, _node in tests),
        trigger_summary=(
            f"{len(tests)} test(s) passed only on a retry and have no backlog item: {named}"
            + (f"; and {more} more" if more > 0 else "")
            + (f"; {dropped} flaky test id(s) could not be shown" if dropped else "")
            + f". File one item per test, titled `{TITLE_PREFIX}<id>` with the id as shown here, "
            "its body the first failure and where it was seen (`testament history '<id>'` where "
            "the repo uses testament)."
        ),
        owner_action=(
            "Say go and each of these tests gets a backlog item of its own, so its flakiness is "
            "fixed as work rather than retried away. Dismissing this hides it until another test "
            "is seen flaky."
        ),
        recommended_action="/prawduct:backlog add",
        priority="info",
    )
    return CouldNotLook([candidate]) if dropped else [candidate]


def register() -> None:
    """Register the flaky-test probe. Idempotent (register_probe overwrites)."""
    register_probe(FEATURE, PROBE_TYPE, PROBE_VERSION, probe_unfiled_flaky_tests)
