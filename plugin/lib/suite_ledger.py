"""The test ledger: one ``test-command-run`` fact per declared command run, with its per-test
results in content-addressed files beside the evidence store.

Design: ``.prawduct/artifacts/test-evidence-ledger-design.md`` (L1-L4, L7-L9). The consumers'
questions it answers are listed there; this module writes what they read, composes the verdicts,
prunes the per-test files, and names the slow tests in changed test files the Critic is handed.

**Why a kind of its own.** A run of one of several declared commands is not the suite. Today's
readers take every ``test-run`` fact as a whole-suite run, so a per-command run written under
that kind would vouch for commands that never ran. An older plugin keeps a kind it does not know
and lets it coexist, never satisfy a gate (``evidence.KNOWN_KINDS``), so it reads stale rather
than wrong. A schema bump would have been refused by ``gates._store_precheck``, which blocks
every gate, Critic coverage included, on a fact it cannot read.

**Why sidecar files.** Every gate reads the store whole, and a run's per-test rows are about a
megabyte for a suite of fourteen thousand tests. The fact carries counts and a pointer; the rows
live under ``<git-common-dir>/prawduct/test-runs/``, never transported, like the fact. Each file
is named by the SHA-256 of its canonical JSON, and a reader that finds a file missing or not
matching its name gets no data, never an empty run. The id list is a file of its own, because
consecutive runs of one command usually select the same tests and then share it.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
from datetime import timedelta
from pathlib import Path

from . import caching_switch
from . import clock
from . import core
from . import entropy
from . import evidence

KIND = "test-command-run"

#: Directory beside the evidence store that holds the per-test files.
SIDECAR_SUBDIR = "test-runs"

#: The command id of a run made by the interpreter fallback, with no command declared.
FALLBACK_COMMAND_ID = "default"

#: Per-test outcome codes in a results file. ``r`` is a test that failed and then passed on a
#: retry within the same run (the runner's own, marked ``<flakyFailure>``/``<flakyError>``, or
#: the recorder's ``--rerun-failed``); whether that counts as green is the composer's question,
#: judged by ``flaky_policy``, so the file records what happened rather than a verdict.
PASS, FAIL, ERROR, SKIP, RETRIED = "p", "f", "e", "s", "r"

#: When one id appears more than once in a report, the outcome that stands is the worst.
_SEVERITY = {SKIP: 0, PASS: 1, RETRIED: 2, FAIL: 3, ERROR: 4}

#: Ids carried on the fact itself, so a run whose results file is gone still names its
#: failures the way a ``test-run`` fact always has.
FACT_IDS_CAP = 100

MANIFEST_VERSION = 1
RESULTS_VERSION = 1


def case_id(case) -> str:
    """A ``<testcase>``'s id as ``classname::name``, or ``name`` alone when the reporter wrote
    no classname.

    The one namer of test ids: the recorder's failing ids, its flaky entries, the cache verdict
    and the ledger's manifests all read this, so an id named in one cannot be spelled another
    way in the next. Built from JUnit's own attributes rather than a runner's id (a pytest node
    id) so it reads the same for every ecosystem; the fallbacks exist because not every reporter
    fills both."""
    name = case.get("name") or "(unnamed)"
    classname = case.get("classname")
    return f"{classname}::{name}" if classname else name


def command_id(command: "str | None") -> str:
    """The identity of a declared command: the first 12 hex of the SHA-256 of its text as
    declared, or :data:`FALLBACK_COMMAND_ID` for the interpreter fallback (``None``).

    Keyed on the text because a record is current for a command only while it ran what is
    declared now: an edited command selects differently, so it is a different command."""
    if command is None:
        return FALLBACK_COMMAND_ID
    return hashlib.sha256(command.encode("utf-8", "surrogateescape")).hexdigest()[:12]


def select_command(declared: "list[str]", selector: str) -> "tuple[int | None, str]":
    """The index in ``declared`` that ``selector`` names — its 1-based position, or its
    :func:`command_id` — or ``(None, reason)``."""
    if not declared:
        return None, "--command needs test_command or test_commands declared in project-state.yaml"
    sel = selector.strip()
    if sel.isdigit() and 1 <= int(sel) <= len(declared):
        return int(sel) - 1, ""
    matches = [i for i, command in enumerate(declared) if command_id(command) == sel]
    if len(matches) == 1:
        return matches[0], ""
    listing = "; ".join(
        f"{i + 1} = {command_id(command)} ({command})" for i, command in enumerate(declared)
    )
    return None, f"--command {selector!r} names no declared command. Declared: {listing}"


def case_outcome(case) -> str:
    """The outcome code of one ``<testcase>``, from its child elements."""
    if case.find("error") is not None:
        return ERROR
    if case.find("failure") is not None:
        return FAIL
    if case.find("skipped") is not None:
        return SKIP
    if any(el.tag in ("flakyFailure", "flakyError") for el in case):
        return RETRIED
    return PASS


def _seconds(case) -> float:
    try:
        return max(0.0, float(case.get("time") or 0))
    except ValueError:
        return 0.0


def rows_from_root(root, retried: "set[str] | None" = None) -> "dict[str, tuple[str, float, str | None]]":
    """Every ``<testcase>`` under one report root, as ``{id: (outcome, seconds, file)}``.

    ``retried`` names ids the recorder's own ``--rerun-failed`` passed on a retry: the report
    still holds their first failure, so they are rewritten to :data:`RETRIED`. An id reported
    twice keeps the worse outcome and the summed time. ``file`` is the report's own ``file``
    attribute, or ``None``."""
    retried = retried or set()
    rows: dict[str, tuple[str, float, "str | None"]] = {}
    for case in root.iter("testcase"):
        test_id = case_id(case)
        outcome = case_outcome(case)
        if test_id in retried and outcome in (FAIL, ERROR):
            outcome = RETRIED
        seconds = _seconds(case)
        file_attr = case.get("file") or None
        if test_id in rows:
            prior, prior_seconds, prior_file = rows[test_id]
            if _SEVERITY[prior] > _SEVERITY[outcome]:
                outcome = prior
            seconds += prior_seconds
            file_attr = file_attr or prior_file
        rows[test_id] = (outcome, seconds, file_attr)
    return rows


def resolve_files(
    rows: "dict[str, tuple[str, float, str | None]]", tracked: "list[str]"
) -> "dict[str, str | None]":
    """Each id's repo-relative file: the report's ``file`` attribute when it names a tracked
    path, else the one tracked file found from the case's classname, else ``None``.

    The classname is read as a path, never parsed by language: its ``.``-separated components
    joined by ``/``, longest prefix first, must equal the end of exactly one tracked path with
    its suffix removed. That finds ``tests/test_x.py`` for ``tests.test_x.TestFoo`` and
    ``src/test/java/com/a/BarTest.java`` for ``com.a.BarTest`` alike. A classname that is
    already a tracked path is taken as it is. Anything ambiguous or unmatched is ``None``:
    unknown, which a reader treats as unchecked rather than as no file."""
    tracked_set = set(tracked)
    by_suffix: dict[str, list[str]] = {}
    for path in tracked:
        stem = path.rsplit(".", 1)[0] if "." in path.rsplit("/", 1)[-1] else path
        parts = stem.split("/")
        for start in range(len(parts)):
            by_suffix.setdefault("/".join(parts[start:]), []).append(path)
    files: dict[str, "str | None"] = {}
    for test_id, (_outcome, _seconds, file_attr) in rows.items():
        if file_attr and file_attr in tracked_set:
            files[test_id] = file_attr
            continue
        classname = test_id.rsplit("::", 1)[0] if "::" in test_id else ""
        found = None
        if classname in tracked_set:
            found = classname
        elif classname:
            parts = [p for p in classname.split(".") if p]
            for end in range(len(parts), 0, -1):
                candidates = by_suffix.get("/".join(parts[:end]), [])
                if len(candidates) == 1:
                    found = candidates[0]
                    break
                if len(candidates) > 1:
                    break  # ambiguous at the most specific match: unknown, never a guess
        files[test_id] = found
    return files


def sidecar_dir(project_dir: Path) -> "Path | None":
    """The directory holding the per-test files, or ``None`` outside a git repo."""
    store = evidence.store_path(project_dir)
    return None if store is None else store.parent / SIDECAR_SUBDIR


def _canonical(document: dict) -> bytes:
    return json.dumps(document, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _write_document(directory: Path, document: dict) -> str:
    """Write ``document`` under its content address and return the address. A file already
    there is that same content, so it is left alone."""
    raw = _canonical(document)
    digest = hashlib.sha256(raw).hexdigest()
    target = directory / f"{digest}.json.gz"
    if not target.exists():
        directory.mkdir(parents=True, exist_ok=True)
        # Unique per writer, not `core.temp_sibling`'s one name: commands run with
        # `--parallel` can write the same shared manifest at the same moment.
        tmp = target.with_name(f".{digest}.{entropy.token_hex(4)}{core.TEMP_SUFFIX}")
        tmp.write_bytes(gzip.compress(raw, mtime=0))
        os.replace(tmp, target)
    return digest


def read_document(project_dir: Path, digest: str) -> "dict | None":
    """The document stored under ``digest``, or ``None`` when it is missing, unreadable, or
    its bytes do not hash to its name — no data, never a document someone altered."""
    directory = sidecar_dir(project_dir)
    if directory is None or not isinstance(digest, str) or len(digest) != 64:
        return None
    try:
        raw = gzip.decompress((directory / f"{digest}.json.gz").read_bytes())
    except (OSError, EOFError, gzip.BadGzipFile):
        return None
    if hashlib.sha256(raw).hexdigest() != digest:
        return None
    try:
        document = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return document if isinstance(document, dict) else None


def write_sidecars(
    project_dir: Path,
    rows: "dict[str, tuple[str, float, str | None]]",
    files: "dict[str, str | None]",
) -> dict:
    """Store one run's per-test rows: ``{"manifest", "results", "count"}`` on success, else
    ``{"error": reason}``. The manifest holds the sorted ids and their files; the results
    file holds the outcomes and times aligned to it and names the manifest it aligns to."""
    directory = sidecar_dir(project_dir)
    if directory is None:
        return {"error": "not a git repository, so there is no evidence store to sit beside"}
    ids = sorted(rows)
    manifest = {"v": MANIFEST_VERSION, "ids": ids, "files": [files.get(i) for i in ids]}
    try:
        manifest_digest = _write_document(directory, manifest)
        results = {
            "v": RESULTS_VERSION,
            "manifest": manifest_digest,
            "columns": ["outcome", "seconds"],
            "outcome": "".join(rows[i][0] for i in ids),
            "seconds": [round(rows[i][1], 3) for i in ids],
        }
        results_digest = _write_document(directory, results)
    except OSError as exc:
        return {"error": f"could not write the per-test files ({exc})"}
    return {"manifest": manifest_digest, "results": results_digest, "count": len(ids)}


def read_results(project_dir: Path, fact_body: dict) -> "dict[str, tuple[str, float, str | None]] | None":
    """A ``test-command-run`` fact's per-test rows as ``{id: (outcome, seconds, file)}``, or
    ``None`` when the fact has no files, a file is gone or altered, or the two disagree."""
    pointer = fact_body.get("tests") if isinstance(fact_body, dict) else None
    if not isinstance(pointer, dict):
        return None
    results = read_document(project_dir, pointer.get("results"))
    if results is None or results.get("manifest") != pointer.get("manifest"):
        return None
    manifest = read_document(project_dir, pointer.get("manifest"))
    if manifest is None:
        return None
    ids, files = manifest.get("ids"), manifest.get("files")
    outcome, seconds = results.get("outcome"), results.get("seconds")
    if not (
        isinstance(ids, list) and isinstance(files, list) and isinstance(outcome, str)
        and isinstance(seconds, list)
        and len(ids) == len(files) == len(outcome) == len(seconds)
        and all(code in _SEVERITY for code in outcome)
    ):
        return None
    return {
        test_id: (code, float(secs), file)
        for test_id, code, secs, file in zip(ids, outcome, seconds, files)
    }


# --- retention (design L8) -----------------------------------------------------------------

#: Days a per-test results file is kept after its fact was recorded, whatever newer runs exist.
RETENTION_DAYS = 30

_SIDECAR_NAME = re.compile(r"([0-9a-f]{64})\.json\.gz")


def prune_sidecars(project_dir: Path) -> dict:
    """Delete the per-test files no reader is owed: ``{"deleted": n}``, with ``"error"`` naming
    what was left undone. Facts are never touched.

    A results file is kept while a ``test-command-run`` fact naming it is the newest of its
    (command, branch) and that branch still exists — the newest whole run and the newest narrow
    rerun each, since a gate reads both — or was recorded within :data:`RETENTION_DAYS`; a
    manifest while a kept results file names it. A deleted branch's files fall to the window:
    every reader of per-test rows asks about a branch that is checked out, so nothing reads
    them. A file written within the window is kept whatever names it, because its fact may not
    have landed yet. Everything else under the directory that reads as a results file or a
    manifest is deleted. A file that cannot be read, or that is neither, is left alone: nothing
    is deleted on a guess. So is everything, when the store cannot be read whole or holds facts
    a newer plugin wrote, which may name files this reader cannot see.

    A pruned file reads as no per-test data, so a verdict replayed after pruning can only read
    staler (design L4 rule 6), never greener."""
    directory = sidecar_dir(project_dir)
    if directory is None or not directory.is_dir():
        return {"deleted": 0}
    read = evidence.read_facts(project_dir)
    if read.get("status") == "error":
        return {"deleted": 0, "error": f"the evidence store is unreadable ({read.get('reason')})"}
    if read.get("schema_ahead"):
        return {"deleted": 0, "error": "a newer plugin wrote facts this one cannot read, which may name these files"}
    now = clock.now()
    cutoff = (now - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    newest: dict = {}
    kept: set = set()
    for fact in read.get("facts") or []:
        body = fact.get("body")
        pointer = body.get("tests") if fact.get("kind") == KIND and isinstance(body, dict) else None
        if not isinstance(pointer, dict):
            continue
        named = {pointer.get("results"), pointer.get("manifest")} - {None}
        actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
        key = (body.get("command_id"), actor.get("branch"), body.get("narrowed") is True)
        newest[key] = named  # store order is append order
        if str(fact.get("ts") or "") >= cutoff:
            kept |= named
    live: dict = {}  # branch -> whether its ref still resolves, asked once per branch
    for (_command, branch, _narrowed), named in newest.items():
        if isinstance(branch, str) and branch and branch not in live:
            live[branch] = evidence.run_git(
                project_dir, "rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"
            )[0] == 0
        if live.get(branch):
            kept |= named
    horizon = clock.now().timestamp() - RETENTION_DAYS * 86400
    old: list = []
    try:
        for entry in os.scandir(directory):
            match = _SIDECAR_NAME.fullmatch(entry.name)
            if match is None or match.group(1) in kept or not entry.is_file(follow_symlinks=False):
                continue
            digest = match.group(1)
            if entry.stat(follow_symlinks=False).st_mtime < horizon:
                old.append(digest)
                continue
            document = read_document(project_dir, digest)  # recent: keep what it names
            if document is not None and isinstance(document.get("manifest"), str):
                kept.add(document["manifest"])
    except OSError as exc:
        return {"deleted": 0, "error": f"the per-test directory could not be listed ({exc})"}
    deleted, failures = 0, []
    for digest in old:
        if digest in kept:
            continue
        document = read_document(project_dir, digest)
        is_results = document is not None and "manifest" in document and "outcome" in document
        is_manifest = document is not None and "ids" in document and "files" in document
        if not (is_results or is_manifest):
            continue  # unreadable or unknown: left alone
        try:
            (directory / f"{digest}.json.gz").unlink()
            deleted += 1
        except OSError as exc:
            failures.append(str(exc))
    result: dict = {"deleted": deleted}
    if failures:
        result["error"] = f"{len(failures)} file(s) could not be deleted ({failures[0]})"
    return result


def sidecar_footprint(project_dir: Path) -> "tuple[int, int] | None":
    """``(bytes, files)`` under the per-test directory, ``(0, 0)`` when it does not exist, or
    ``None`` outside git or when it cannot be listed. One ``stat`` per file, no file read."""
    directory = sidecar_dir(project_dir)
    if directory is None:
        return None
    if not directory.is_dir():
        return 0, 0
    total = count = 0
    try:
        for entry in os.scandir(directory):
            if entry.is_file(follow_symlinks=False):
                total += entry.stat(follow_symlinks=False).st_size
                count += 1
    except OSError:
        return None
    return total, count


def run_body(
    project_dir: Path,
    *,
    command: "str | None",
    root,
    counts: "tuple[int, int, int]",
    tree: "str | None",
    head: "str | None",
    source: str,
    wall_seconds: "float | None",
    retried: "set[str] | None" = None,
    degraded: "str | None" = None,
    blocked: "set[str] | None" = None,
) -> "tuple[dict, str | None]":
    """The body of one command's ``test-command-run`` fact, and a note when its per-test files
    could not be kept.

    ``counts`` are ``(passed, failed, skipped)`` as the recorder counted that command's report,
    summary-only suites included. When the report's ``<testcase>`` elements do not account for
    every counted test, the per-test rows would describe less than the run, so none are kept and
    the fact is summary-only, as a ``test-run`` fact always was.

    ``blocked`` names tests that passed only on a retry and that ``flaky_policy: block`` counts as
    failed: the counts and ``failed_tests`` carry that verdict, as the suite's record does, so a
    reader of this fact agrees with it; the results file keeps what happened (``r``).

    ``tree`` is ``None`` when the run could not be shown to have met one (the tree moved while it
    ran, or an ingested report predates a file the suite reads). The fact is still kept, without
    a tree: it vouches for no tree, and says only that the command ran, when and how it went."""
    passed, failed, skipped = counts
    rows = rows_from_root(root, retried)
    policy_failed = [i for i, (o, _s, _f) in rows.items() if o == RETRIED and i in (blocked or set())]
    passed, failed = passed - len(policy_failed), failed + len(policy_failed)
    body: dict = {
        "command_id": command_id(command),
        "command": command if command is not None else "(interpreter fallback)",
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "tests_seconds": round(sum(seconds for _o, seconds, _f in rows.values()), 3),
        "source": source,
    }
    if tree:
        body["tree"] = tree
    if head:
        body["head"] = head
    if wall_seconds is not None:
        body["wall_seconds"] = round(wall_seconds, 3)
    if degraded:
        body["degraded"] = degraded
    # What the runner's cache served of this command's run, where its report says (testament
    # from v0.103.0); absent means no data. Its reader is tools/measure-test-runs.py. A degraded
    # run did not cover what its counts imply, so it keeps none, as the suite keeps no verdict.
    if not degraded:
        body.update(caching_switch.cache_share(root) or {})
    failing = [i for i, (o, _s, _f) in rows.items() if o in (FAIL, ERROR)] + policy_failed
    if failing:
        body["failed_tests"] = failing[:FACT_IDS_CAP]
    if len(rows) != counts[0] + counts[1] + counts[2]:
        return body, (
            f"{len(rows)} test case(s) in the report of {body['command']!r} for "
            f"{sum(counts)} counted, so its per-test results were not kept"
        )
    tracked = evidence.tree_entries(project_dir, tree) if tree else None
    files = resolve_files(rows, [path for _m, _o, path in tracked] if tracked else [])
    stored = write_sidecars(project_dir, rows, files)
    if "error" in stored:
        return body, f"per-test results of {body['command']!r} not kept: {stored['error']}"
    body["tests"] = stored
    return body, None


def append_run(project_dir: Path, body: dict) -> dict:
    """Append one ``test-command-run`` fact. Returns :func:`evidence.append_fact`'s result."""
    fact_id = "test-command-run-{}-{}".format(
        clock.now().strftime("%Y%m%dT%H%M%SZ"),
        entropy.token_hex(8),
    )
    return evidence.append_fact(project_dir, KIND, fact_id, body)


# --- composition (design L4) ---------------------------------------------------------------

#: The ``command`` a fallback run records, and the key a repo with nothing declared composes on.
FALLBACK_COMMAND_TEXT = "(interpreter fallback)"


def declared_commands(project_dir: Path) -> "tuple[str, ...]":
    """The commands a suite verdict must cover, as the recorder resolves the declaration:
    each declared command's text, or :data:`FALLBACK_COMMAND_TEXT` alone when nothing is
    declared or the declaration is one the recorder refuses (it then records no command run,
    so only whole-suite runs can answer)."""
    from . import gitstate  # noqa: PLC0415 — lazy, as the rest of lib
    from . import testament_evidence_probes  # noqa: PLC0415

    state = gitstate.get_prawduct_dir(project_dir) / "project-state.yaml"
    declared = testament_evidence_probes.resolve_declared(state)
    if declared is None or not declared.commands:
        return (FALLBACK_COMMAND_TEXT,)
    return tuple(declared.commands)


def run_scope(fact: dict) -> "tuple[bool, str | None]":
    """Whether a store fact is a run a suite verdict may weigh as a BASE, and which command it
    ran: ``(True, None)`` for a whole-suite ``test-run``, ``(True, command)`` for a
    ``test-command-run``, ``(False, None)`` for anything else. A narrowed run of either kind
    is a selection, not a command's run, and is never a base: a narrowed command run is an
    overlay (:func:`narrow_scope`)."""
    body = fact.get("body")
    if not isinstance(body, dict) or body.get("narrowed") is True:
        return False, None
    if fact.get("kind") == "test-run":
        return True, None
    if fact.get("kind") == KIND and isinstance(body.get("command"), str):
        return True, body["command"]
    return False, None


def narrow_scope(fact: dict) -> "str | None":
    """The command a narrowed ``test-command-run`` fact reran (``record --narrow``), or
    ``None`` for any other fact. Such a run may overlay its command's base (:func:`compose`)
    and answer a fix round (``gates.fix_round_clearance``); it is never a base itself."""
    body = fact.get("body")
    if (
        fact.get("kind") == KIND and isinstance(body, dict) and body.get("narrowed") is True
        and isinstance(body.get("command"), str)
    ):
        return body["command"]
    return None


def command_label(command: str) -> str:
    """How a refusal names a declared command: its :func:`command_id`, or
    :data:`FALLBACK_COMMAND_ID` for the interpreter fallback's text."""
    return FALLBACK_COMMAND_ID if command == FALLBACK_COMMAND_TEXT else command_id(command)


#: ``flaky_policy:`` values, as the recorder accepts them.
FLAKY_POLICIES = ("accept", "warn", "block")


def failing_ids(rows: dict, run: dict) -> "set[str]":
    """The ids a run counts as failed: each ``f``/``e`` row, plus each id its fact names in
    ``failed_tests`` that its rows hold (a flake ``flaky_policy: block`` counted as failed keeps
    its ``r`` row, and its fact carries the verdict)."""
    named = run.get("failed_tests") if isinstance(run, dict) else None
    named = {i for i in named if isinstance(i, str)} if isinstance(named, list) else set()
    return {i for i, row in rows.items() if row[0] in (FAIL, ERROR) or i in named}


def compose(
    commands, candidates, met, refusal, *, overlays=(), results=None, flaky_policy="warn"
) -> "list[dict]":
    """Each command's verdict from the runs that could answer for it: the ONE rule every suite
    currency reader applies, per declared command. ``gates.tests_are_current``,
    ``gates.suite_vouches_for_tree`` and ``gates.branch_run_vouching`` build the candidates and
    render this answer; none decides beside it.

    ``candidates`` are dicts with ``order`` (sortable, newer greater; store order breaks a tie in
    one second), ``tree`` (``None`` when the run met no tree), ``run`` (the body or record),
    ``where`` (prose) and ``command`` (``None`` for a whole-suite run, which answers for every
    command, else the command it ran), and optionally ``excludes``: commands a whole-suite run
    does not answer for, because a run of their own from the same record attempt does.
    ``met(tree)`` answers ``(True|False|None, why)`` for a
    tree; ``refusal(run)`` is why a run may not vouch, or ``""``.

    Per command, newest first, the first run that met the target is the BASE and decides: a
    green one vouches, a refused one denies. "Cannot tell" (``met`` is ``None``, or the run names
    no tree) denies for a refused run and proves nothing for a green one. So a newer green run of
    one command supersedes an older red suite run for that command alone, and a red run anywhere
    newer denies.

    **Overlays** (design L4 rules 2-4). ``overlays`` are narrow reruns, dicts with ``command``,
    ``tree``, ``ran_at`` (when the run began, the plugin's UTC stamp), ``run`` and optionally
    ``where``; ``results(run)`` reads a run's per-test rows, ``{id: (outcome, seconds, file)}``,
    or ``None``. On a base that met the target, its command's reruns that also met it and began
    no earlier than the base (``order[0]``; a rerun naming no time is not trusted to be later) are
    composed onto it, oldest first: per test the latest result wins, so a later failure always
    turns a green base red. A test that failed on this tree and then passed on it is FLAKY, not
    fixed: under ``flaky_policy`` ``block`` (or a value that is none of the three) it stays
    failed, under ``warn`` and ``accept`` it passes, and ``warn`` names it in ``why``. A rerun
    cannot add tests: an id outside the base's results is reported in ``outside``, and its pass is
    not composed, but its failure denies the command (authority fails closed), named in ``why``.
    A rerun refused for anything but its failures (``degraded``) contributes no pass; its failures
    still deny. A base whose results cannot be read composes as a whole and takes no passing
    overlay (rule 6), and ``results`` is called only once a rerun applies, so a gate with nothing
    to overlay opens no per-test file. With NO base, a rerun that met the target and failed still
    decides its command: a failure on this tree is the newest word on it.

    Returns one ``{"command", "vouches", "why", "where", "order", "run", "flaky", "outside"}`` per
    command, in the given order. ``where`` is ``None`` exactly when no run decided the command,
    and ``why`` is then ``""``; a verdict with a ``where`` that does not vouch is a refused run's,
    and ``run`` is the run that decided."""
    verdicts = []
    memo: dict = {}

    def met_once(tree):
        if tree not in memo:
            memo[tree] = met(tree)
        return memo[tree]

    for command in commands:
        mine = sorted(
            (
                c for c in candidates
                if (c["command"] is None and command not in c.get("excludes", ()))
                or c["command"] == command
            ),
            key=lambda c: c["order"], reverse=True,
        )
        reruns = [o for o in overlays if o.get("command") == command]
        verdict = {
            "command": command, "vouches": False, "why": "", "where": None, "order": None,
            "run": None, "flaky": [], "outside": [],
        }
        for candidate in mine:
            refused = refusal(candidate["run"])
            met_it, why = (None, "") if candidate["tree"] is None else met_once(candidate["tree"])
            if met_it is None:
                met_it = bool(refused)
            elif met_it is True and reruns and results is not None:
                overlaid = _overlaid(
                    candidate, refused, why, reruns, met_once, refusal, results, flaky_policy
                )
                if overlaid is not None:
                    verdict.update(
                        overlaid, where=candidate["where"], order=candidate["order"],
                        run=candidate["run"],
                    )
                    break
            if not met_it:
                continue
            verdict.update(
                vouches=not refused, why=refused or why,
                where=candidate["where"], order=candidate["order"], run=candidate["run"],
            )
            break
        if verdict["where"] is None:
            failed_here = [
                o for o in reruns
                if _failed_refusal(o["run"], refusal) and o.get("tree") is not None
                and met_once(o["tree"])[0] is True
            ]
            if failed_here:
                newest = max(failed_here, key=lambda o: str(o.get("ran_at") or ""))
                verdict.update(
                    why=f"a narrow rerun on this tree is refused: {refusal(newest['run'])}",
                    where=newest.get("where") or "by a narrow rerun",
                    order=(str(newest.get("ran_at") or ""), 0), run=newest["run"],
                )
        verdicts.append(verdict)
    return verdicts


def _failed_refusal(run, refusal) -> bool:
    """Whether ``refusal`` refuses ``run`` for its FAILURES (a failing count, or a count that is
    not one), as against only for something else such as ``degraded``: the refusal that may
    deny on a test's behalf."""
    refused = refusal(run)
    return bool(refused) and refused != refusal({**run, "failed": 0, "failed_tests": []})


def _overlaid(base, refused, met_why, reruns, met, refusal, results, flaky_policy) -> "dict | None":
    """The verdict fields once ``reruns`` are composed onto ``base``, or ``None`` when none
    applies (none began after the base and met the target, or the base's results cannot be
    read) and the base's own verdict stands."""
    order = base.get("order")
    base_time = order[0] if isinstance(order, tuple) and order else None
    if not isinstance(base_time, str) or not base_time:
        return None
    later = sorted(
        (
            o for o in reruns
            if isinstance(o.get("ran_at"), str) and o["ran_at"] >= base_time  # one stamp format
            and o.get("tree") is not None and met(o["tree"])[0] is True
        ),
        key=lambda o: o["ran_at"],
    )
    if not later:
        return None
    # A later failure always beats an earlier pass, and denying needs no per-test rows: a red
    # rerun that met the target denies even a base whose results cannot be read (rule 6 stops
    # only a rerun's PASS from answering for failures it cannot see).
    red_later = next((o for o in later if _failed_refusal(o["run"], refusal)), None)
    base_rows = results(base["run"])
    if base_rows is None:
        if red_later is not None:
            return {"vouches": False, "flaky": [], "outside": [], "why": (
                f"a narrow rerun on this tree after the base is refused: {refusal(red_later['run'])}"
            )}
        return None  # rule 6: the base composes as a whole
    failed_first = failing_ids(base_rows, base["run"])
    counted = base["run"].get("failed")
    if not isinstance(counted, int) or isinstance(counted, bool) or counted > len(failed_first):
        return None  # failures the rows cannot place: no rerun can show them answered
    history = {test_id: [test_id in failed_first] for test_id in base_rows}  # True = failed
    outside: list[str] = []
    # A rerun cannot ADD a test to what the base vouches for, so an outside id's pass is only
    # reported; its failure still denies: authority fails closed, and a later failure always
    # beats an earlier pass, wherever the test was selected.
    outside_seen: dict = {}
    for rerun in later:
        rows = results(rerun["run"])
        if rows is None:
            if _failed_refusal(rerun["run"], refusal):
                # Its failures cannot be placed, but it is this command's latest word.
                return {"vouches": False, "flaky": [], "outside": outside, "why": (
                    "a narrow rerun on this tree, whose per-test results cannot be read, "
                    f"is refused: {refusal(rerun['run'])}"
                )}
            continue
        rerun_failed = failing_ids(rows, rerun["run"])
        # A rerun refused for anything but its failures (it reports itself degraded) is not
        # trusted to have run what it passed: its failures count, its passes do not.
        passes_count = not refusal({**rerun["run"], "failed": 0, "failed_tests": []})
        for test_id, (outcome, _seconds, _file) in rows.items():
            if test_id not in base_rows:
                if test_id not in outside:
                    outside.append(test_id)
                if test_id in rerun_failed:
                    outside_seen.setdefault(test_id, []).append(True)
                elif passes_count and outcome != SKIP and test_id in outside_seen:
                    outside_seen[test_id].append(False)
            elif test_id in rerun_failed:
                history[test_id].append(True)
            elif passes_count and outcome != SKIP:  # a skip says nothing about whether it passes
                history[test_id].append(False)
    history.update(outside_seen)  # only outside ids that failed at least once
    flaky = sorted(i for i, seen in history.items() if not seen[-1] and any(seen))
    failing = sorted(i for i, seen in history.items() if seen[-1])
    if flaky_policy not in ("warn", "accept"):
        failing = sorted({*failing, *flaky})
    reported = [i for i in outside if i not in failing]
    note = (
        f"; narrow rerun(s) named {len(reported)} test(s) outside the base run, not composed: "
        + ", ".join(reported[:5]) + ("…" if len(reported) > 5 else "")
    ) if reported else ""
    # The base may be refused for more than its failures (degraded, an in-progress stamp); a
    # rerun can answer only for failures.
    others = refusal({**base["run"], "failed": 0, "failed_tests": []}) if refused else ""
    if others:
        return {"vouches": False, "why": others + note, "flaky": flaky, "outside": outside}
    if failing:
        shown = ", ".join(failing[:5]) + ("…" if len(failing) > 5 else "")
        blocked = (
            " (failed, then passed on a rerun of this tree: BLOCKED by flaky_policy)"
            if set(failing) & set(flaky) else ""
        )
        return {"vouches": False, "flaky": flaky, "outside": outside, "why": (
            f"{len(failing)} test(s) failing once narrow reruns on this tree are composed: "
            f"{shown}{blocked}{note}"
        )}
    flaky_note = (
        "; flaky on this tree (failed, then passed on a rerun), flaky_policy: warn: "
        + ", ".join(flaky[:5]) + ("…" if len(flaky) > 5 else "")
    ) if flaky and flaky_policy == "warn" else ""
    return {"vouches": True, "why": met_why + flaky_note + note, "flaky": flaky, "outside": outside}


# --- what the Critic gets (design L9) -------------------------------------------------------

#: A test in a changed test file whose newest recorded time is over this many seconds is named
#: to the Critic, whatever the suite's spread.
SLOW_TEST_SECONDS = 1.0

#: The most slow tests the Critic's line names; the rest are counted.
SLOW_TESTS_SHOWN = 10


def slow_changed_tests(project_dir: Path, facts: list, branch: "str | None", changed) -> "list[dict]":
    """The slow tests in changed test files: the tests in ``changed`` files whose newest
    recorded time is slow, slowest first: ``{"id", "seconds", "file", "command"}`` each, or
    ``[]``.

    By FILE, not by test: design L9 asks for the tests the diff adds or changes, and knowing which
    test functions a diff touched needs a parser per language, which the architecture forbids. So
    every slow test in a file the diff changed is named, and the words say so (plan decision,
    review rev-20261203T070937Z-97a6935d R-5).

    Per declared command, the times are read from its newest whole run on ``branch`` whose
    per-test files can be read; narrow reruns are selections, so they set no spread. A test is
    slow when it took over :data:`SLOW_TEST_SECONDS`, or sits in that run's slowest decile (a
    run of fewer than ten timed tests has none). A skip, a test whose file is unknown, and a
    file outside ``changed`` are never named. Advice only: nothing here can refuse a review,
    and with nothing to name it returns ``[]``, so a review with cheap tests pays no tokens."""
    wanted = {path for path in changed or () if isinstance(path, str)}
    if not wanted or not branch:
        return []
    commands = set(declared_commands(project_dir))
    newest: dict = {}
    for fact in reversed(facts or []):  # store order is append order
        if fact.get("kind") != KIND:
            continue
        weighed, command = run_scope(fact)
        actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
        if not weighed or command not in commands or command in newest or actor.get("branch") != branch:
            continue
        rows = read_results(project_dir, fact["body"])
        if rows is not None:
            newest[command] = rows
            if len(newest) == len(commands):
                break
    found: list = []
    for command, rows in newest.items():
        timed = sorted((secs for code, secs, _file in rows.values() if code != SKIP), reverse=True)
        decile = timed[len(timed) // 10 - 1] if len(timed) >= 10 else None
        for test_id, (code, secs, file) in rows.items():
            if code == SKIP or file not in wanted:
                continue
            if secs > SLOW_TEST_SECONDS or (decile is not None and decile > 0 and secs >= decile):
                found.append({"id": test_id, "seconds": secs, "file": file, "command": command_label(command)})
    return sorted(found, key=lambda t: (-t["seconds"], t["id"]))


def slow_tests_clause(slow, left_out: int = 0) -> str:
    """The reviewer-facing words for :func:`slow_changed_tests`' answer, or ``""`` for none."""
    named = [
        t for t in slow or ()
        if isinstance(t, dict) and isinstance(t.get("id"), str)
        and isinstance(t.get("seconds"), (int, float)) and not isinstance(t.get("seconds"), bool)
    ]
    if not named:
        return ""
    more = f" (+{left_out} more)" if isinstance(left_out, int) and left_out > 0 else ""
    return "test-economy: slow tests in changed test files, newest recorded run: " + ", ".join(
        f"{t['id']} {t['seconds']:.1f}s" for t in named
    ) + more


# --- unfinished --command attempts ----------------------------------------------------------
#
# The suite record is voided ahead of every whole record attempt (#679), so a killed or refused
# run leaves the checkout stale rather than vouching on an older green. A `--command` attempt
# never touches that record, so it needs a void of its own, per command: a marker written
# before the run and removed only when the command's fact lands. Kept beside the store, keyed by
# worktree, so nothing new appears in a governed repo's working tree.

ATTEMPTS_SUBDIR = "command-attempts"


def _attempts_dir(project_dir: Path) -> "Path | None":
    store = evidence.store_path(project_dir)
    if store is None:
        return None
    worktree = hashlib.sha256(str(Path(project_dir).resolve()).encode("utf-8", "surrogateescape")).hexdigest()[:12]
    return store.parent / ATTEMPTS_SUBDIR / worktree


def mark_attempt(project_dir: Path, command: "str | None") -> None:
    """Record that a ``--command`` attempt of ``command`` has started in this worktree."""
    directory = _attempts_dir(project_dir)
    if directory is None:
        return
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / f"{command_id(command)}.json"
    tmp = target.with_name(f".{target.name}.{entropy.token_hex(4)}{core.TEMP_SUFFIX}")
    tmp.write_text(json.dumps({"command": command, "timestamp": clock.now_iso()}))
    os.replace(tmp, target)


def clear_attempts(project_dir: Path, commands: "list[str | None] | None" = None) -> None:
    """Remove this worktree's markers for ``commands`` (all of them when ``None``): their runs
    landed."""
    directory = _attempts_dir(project_dir)
    if directory is None or not directory.is_dir():
        return
    wanted = None if commands is None else {f"{command_id(c)}.json" for c in commands}
    for marker in directory.glob("*.json"):
        if wanted is None or marker.name in wanted:
            try:
                marker.unlink()
            except OSError:
                pass


def unfinished_attempt(project_dir: Path, record: "dict | None") -> "str | None":
    """Why the checkout's newest word on its tests is an attempt that never landed, or ``None``.

    The ONE question every path that would reuse or retire evidence asks: the saved record is a
    void (a whole attempt that did not land, #679), or a ``--command`` attempt here is still
    open. A path that runs nothing (``--restamp``) must refuse while this answers, and only a
    run that lands may clear it, or the unfinished attempt is laundered into a fresh green."""
    void = record.get("void") if isinstance(record, dict) else None
    if isinstance(void, str) and void.strip():
        return f"the last {void.strip()}"
    opened = open_attempts(project_dir)
    if opened:
        names = ", ".join(command_id(a["command"]) if a["command"] else "an unreadable marker" for a in opened)
        return f"a `--command` record attempt here has not landed ({names})"
    return None


def open_attempts(project_dir: Path) -> "list[dict]":
    """This worktree's unfinished ``--command`` attempts: ``{"command", "timestamp"}`` each. A
    marker that cannot be read still counts, as an attempt of an unknown command: it denies
    rather than vanishes."""
    directory = _attempts_dir(project_dir)
    if directory is None or not directory.is_dir():
        return []
    found = []
    for marker in sorted(directory.glob("*.json")):
        try:
            data = json.loads(marker.read_text())
        except (OSError, json.JSONDecodeError, UnicodeDecodeError):
            data = None
        if not (isinstance(data, dict) and isinstance(data.get("timestamp"), str)):
            # Unreadable: it may be the newest word on any command, so it sorts newest.
            data = {"command": None, "timestamp": "\uffff"}
        found.append({"command": data.get("command"), "timestamp": data["timestamp"]})
    return found
