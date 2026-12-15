"""Session-end governance gates + test-evidence/critic-findings validators.

Extracted from ``bin/prawduct-hook`` (STH-9V4K, Chunk 6). Holds the gate
*decision helpers* the Stop hook orchestrates — test-evidence currency + schema
validation, the critic-findings cache schema (validated at its writers:
``critic-consolidate`` and ``ledger-append``), the kernel-v3 composition
gates, build-plan chunk counting, and the build-plan state probes —
plus the four self-contained gate CLI commands (``test_status`` /
``validate_evidence`` / ``check_cumulative_critic`` / ``verify_coverage``).
The hook keeps thin ``cmd_*`` wrappers delegating here via the lazy
``_gates()`` accessor.

**Review gates answer by composition** (kernel-v3-evidence-design.md D6,
chunk 04). Both review gates load facts via ``lib.evidence`` and delegate the
verdict to ``lib.coverage_algebra`` — the PR gate asks Q1 (does composed
coverage span merge-base tree → HEAD tree with zero unresolved blocking
findings?), the Stop-hook Critic gate asks Q2 (session base tree → current
working tree). No gate reads ``.critic-findings.json`` (a derived cache for
builders/briefings, D7), branches on a review's mode label, or compares file
mtimes against ``.session-start`` — those mechanisms (mode-label acceptance,
``extends_cumulative`` chains, ``_record_covers_head``, verify-resolutions
scope subsets, the ledger fallback) are deleted by design, not preserved.

``cmd_stop`` itself STAYS in the hook (it is the deliberately-inline hot-path
gate per design constraint 1 + Chunk 7, and it uses the hook-resident gate
*attribution* machinery shared with ``cmd_clear``); it calls these helpers via
``_gates()``. Whether those gates arm is ``plan_status.gate_arms`` (#1051).

Depends only on its lib siblings and the stdlib — the import block below is the
list, so it is not copied here to drift (a copy did, naming removed imports).
"""


from __future__ import annotations

import json
import os
from datetime import datetime, timezone
import re
import shlex
import sys
import time
from pathlib import Path
from typing import NamedTuple

from . import (
    core,
    coverage,
    coverage_algebra,
    evidence,
    gitstate,
    host,
    plan_status,
    standing_block,
    suite_ledger,
    tree_key_memo,
    verdict_cache,
    work_unit,
)
from .core import FLAG_UNREADABLE, read_bool_flag


_EVIDENCE_REQUIRED_FIELDS: dict[str, tuple[type, ...]] = {
    "timestamp": (str,),
    "passed": (int,),
    "failed": (int,),
    "skipped": (int,),
    "duration_seconds": (int, float),
    "command": (str,),
}
_EVIDENCE_COVERAGE_FIELDS: dict[str, tuple[type, ...]] = {
    "verifier": (str,),
    "tests_executed": (list,),
    "changes_referenced": (list,),
    "coverage_level": (str,),
}
_EVIDENCE_COVERAGE_LEVELS = frozenset({"referenced", "executed"})
# Optional fields — validated when present, never required. ``changes_unjudged``
# (gate-soundness ch.1) lists changed files the evidence producer could not judge
# (symbol-less Python, deleted; evidence the Python floor wrote before
# ``changes_out_of_remit`` existed also lists non-Python here); absent means
# empty, so product-authored evidence and ``executed``-level verifiers that
# predate the field keep their existing gate behavior. ``changes_out_of_remit``
# (#682) lists changed paths outside the producing verifier's remit — files it
# never reads, out of scope by construction rather than missing evidence (the
# Python floor's case: every non-Python file) — and ``changes_out_of_remit_reason``
# is the record's own statement of why. The gate treats both lists identically
# (reported, never gated).
_EVIDENCE_OPTIONAL_FIELDS: dict[str, tuple[type, ...]] = {
    "changes_unjudged": (list,),
    "changes_out_of_remit": (list,),
    "changes_out_of_remit_reason": (str,),
    # ``changes_unreferenced`` (#556): changed Python files declaring symbols no
    # test mentions. With ``changes_referenced``, ``changes_unjudged`` and
    # ``changes_out_of_remit`` it partitions the changed set. Absent means empty; no gate reads it —
    # ``verify-coverage`` derives "missing" from the diff itself, so a record
    # without it gates exactly as before.
    "changes_unreferenced": (list,),
    # ``evidence_tree`` (spike-tree-validated-test-evidence.md): the working-tree
    # SHA the recorded run ran against, captured via ``evidence.capture_tree`` just
    # before a live run starts (omitted when a path that affects the test outcome
    # changed before it ended — ``_test_evidence_tree_valid``'s test, a superset of
    # judgeable except for declared static content), or at ingest for ``--from-junit`` and a restamp. Read by the
    # tree-validity clause of ``tests_are_current`` and ``suite_vouches_for_tree``
    # (through ``_suite_composition``, where the record is one candidate), and by the restamp guard
    # in ``test-evidence record``. A str when present, always omitted (never null)
    # when capture failed or the on-ramp is ``--from-counts``, so old and
    # count-only records keep exactly their pre-clause timestamp-only behavior.
    "evidence_tree": (str,),
    # ``degraded``: WHY this run did not cover what its counts imply — a worker
    # that died under contention, a shard that never reported, a suite cut short.
    # A run like that exits 0 and reports a plausible total, so nothing in the
    # counts can distinguish it from a clean pass; the record therefore CARRIES
    # the observation rather than deriving it (a report has no notion of what was
    # *collected*, and parsing a runner's summary would need per-runner
    # knowledge the framework refuses to hold). The coordinator, which can see
    # the box, supplies it.
    #
    # **Presence is the flag**, so a degraded record cannot exist without saying
    # why — and the emptiness check in ``_validate_evidence_schema`` makes that
    # true of ``""`` too. Omitted entirely (never null, never false) on an
    # ordinary run, which is what keeps every pre-existing record's behavior
    # exactly what it was. Every evidence reader refuses a record carrying it
    # (:func:`run_refusal`), so a degraded run reads as stale rather
    # than as a pass.
    #
    # **It moves a verdict current → stale, which is the direction the standing
    # rule about new evidence fields forbids** — and the exemption is worth
    # stating, because the next field will not have one. That rule exists for
    # the removed content-hash and ``git_sha`` mechanisms, which DERIVED
    # staleness from the tree and so produced false positives nobody asked for.
    # This field derives nothing from the tree. It is present only because a
    # coordinator wrote it, or because ``test-evidence record`` wrote it ahead
    # of a record attempt that then did not land (the write-ahead void, #679:
    # an observation of the recorder's own run, kept with the earlier counts,
    # or a zero-count stub where no usable record stood).
    # Neither fires on the tree's say-so, so there is no false-stale class for
    # it to reintroduce. The only ways to a wrong stale here are to assert a
    # degradation that did not happen, or to begin a record attempt and abandon
    # it, which one record that lands clears.
    "degraded": (str,),
}

#: How many failing ids a printed reason names before counting the rest.
_FAILING_NAMES_SHOWN = 10


def name_failing_tests(ids: object, failed: int) -> str:
    """The first few failing test ids, and how many more there are.

    Reads the record's ``failed_tests``: the failing ids (``classname::name``)
    in report order, capped by the recorder. Present only when the recorder saw
    at least one failing id; absence means no per-test ids were available,
    never that nothing failed — ``failed`` stays the count of record.

    **Deliberately NOT in the schema.** The key is only ever printed, and a
    record carrying ``failed > 0`` is refused before this runs, so the key can
    never move a verdict. Validating its type would give it one: a writer that
    put something else under the name would turn a passing record stale. So a
    malformed value is ignored here — ``""`` for anything that is not a list of
    strings — rather than refused there.

    The unprinted remainder is counted from ``failed``, not from the list,
    because the list is capped: a record that kept 100 of 130 names left 90
    names unprinted and 30 unnamed, and both halves are reported.
    """
    if not isinstance(ids, list):
        return ""
    names = [i for i in ids if isinstance(i, str)]
    if not names:
        return ""
    shown = names[:_FAILING_NAMES_SHOWN]
    # Two different remainders, counted apart: names the record holds but this
    # line did not print, and failures the record holds no name for (a
    # summary-only suite, or the recorder's cap).
    in_record = len(names) - len(shown)
    unnamed = failed - len(names)
    rest = [
        *([f"{in_record} more in .prawduct/.test-evidence.json"] if in_record > 0 else []),
        *([f"{unnamed} unnamed"] if unnamed > 0 else []),
    ]
    return ", ".join(shown) + (f" (+{'; +'.join(rest)})" if rest else "")


def flaky_entries(value: object) -> list[dict]:
    """The well-formed entries of a record's ``flaky`` value, in record order.

    ``flaky`` lists the tests that passed only after failing — on the
    recorder's own retry or, per the report, the runner's. Like
    ``failed_tests`` it is **deliberately NOT in the schema**: it is printed and
    carried, never read for a verdict, so a malformed value is dropped here
    rather than refused there, where it could turn a passing record stale."""
    if not isinstance(value, list):
        return []
    return [e for e in value if isinstance(e, dict) and isinstance(e.get("id"), str)]


def name_flaky_tests(value: object) -> str:
    """The first few flakes as ``id (failed N×)``, and how many more there are."""
    entries = flaky_entries(value)
    shown = entries[:_FAILING_NAMES_SHOWN]
    parts = []
    for e in shown:
        attempts = e.get("attempts")
        n = attempts if isinstance(attempts, int) and not isinstance(attempts, bool) else "?"
        parts.append(f"{e['id']} (failed {n}×)")
    rest = len(entries) - len(shown)
    return ", ".join(parts) + (f" (+{rest} more in .prawduct/.test-evidence.json)" if rest else "")


def flaky_lines(value: object, *, prefix: str = "flaky: ") -> list[str]:
    """One line per flake for a status surface: what passed only on retry, how
    often it failed first, the branch judgment and the policy's outcome, and
    the first failure's text. Every surface that lists flakes renders them
    through this, so the handoff, ``test-status`` and the PR payload say the
    same thing about the same run; each surface picks its own ``prefix``."""
    lines = []
    for e in flaky_entries(value):
        attempts = e.get("attempts")
        n = attempts if isinstance(attempts, int) and not isinstance(attempts, bool) else "?"
        via = "the runner's retry" if e.get("source") == "junit" else "the recorder's retry"
        first = e.get("first_failure") if isinstance(e.get("first_failure"), str) else ""
        lines.append(
            f"{prefix}{e['id']} — passed on {via} after {n} failure(s)"
            + _flake_judgment_tag(e)
            + (f"; first: {first}" if first else "")
        )
    return lines


#: The printed judgment, by ``touched``. A record written before the judgment
#: existed has no ``touched`` key and gets no tag, which is not the same claim
#: as ``null``: judged, and the answer could not be found.
_FLAKY_TOUCH_TEXT = {
    True: "touched by this branch",
    False: "outside this branch's diff",
    None: "branch touch unknown",
}

#: The policy's answer, decided at record time and printed with the flake, so
#: the Critic reads it rather than re-deriving it from a policy that may have
#: changed since. Its rule matches ``flaky_policy: warn`` and nothing else.
_FLAKY_OUTCOME_TEXT = {
    "warn": "; flaky_policy: warn",
    "accepted": "; accepted by flaky_policy",
    "blocked": "; BLOCKED by flaky_policy, counted as failed",
}


def _flake_judgment_tag(entry: dict) -> str:
    """`` [<touch>[ — why][; <outcome>]]``, or ``""`` when never judged. A
    value of the wrong type is read as not judged: these fields are printed,
    never a verdict, so a malformed one must not take the status line down."""
    touched = entry.get("touched", "absent")
    if not (touched is None or isinstance(touched, bool)):
        return ""
    why = entry.get("touched_why") if touched is None else ""
    outcome = entry.get("outcome")
    return (
        f" [{_FLAKY_TOUCH_TEXT[touched]}"
        + (f" — {why}" if isinstance(why, str) and why else "")
        + (_FLAKY_OUTCOME_TEXT.get(outcome, "") if isinstance(outcome, str) else "")
        + "]"
    )


def saved_flaky_lines(project_dir: Path, *, prefix: str = "flaky: ") -> list[str]:
    """:func:`flaky_lines` for the saved run, whatever its freshness — the one
    answer ``test-status``, the session handoff and the PR payload print. A
    record that cannot be read or fails its schema has no flakes to report;
    its other readers say why."""
    record, _ = _parse_test_evidence(gitstate.get_prawduct_dir(project_dir))
    return flaky_lines((record or {}).get("flaky"), prefix=prefix)


def _parse_test_evidence(prawduct_dir: Path) -> "tuple[dict | None, str]":
    """The saved test-evidence record, or ``(None, reason)`` saying why there is none: on
    disk, parseable, an object, a valid schema — WHAT the saved run says, before anything
    decides whether it may vouch (:func:`run_refusal`) or is current (the composition,
    :func:`_suite_composition`, where a refused record is still a candidate and so is parsed
    through this same validation rather than a second, laxer one).

    The schema check catches writer typos (``ran_at`` for ``timestamp``,
    ``num_passed`` for ``passed``): without it a missing field falls through
    ``.get()`` and the record parses as "no failures, no timestamp", which the
    caller then rejects for the wrong reason."""
    evidence_path = prawduct_dir / ".test-evidence.json"
    if not evidence_path.is_file():
        return None, "no .test-evidence.json on disk"
    try:
        record = json.loads(evidence_path.read_text())
    except (json.JSONDecodeError, OSError, UnicodeDecodeError) as exc:
        return None, f"unreadable evidence ({exc})"
    if not isinstance(record, dict):
        return None, "evidence is not a JSON object"
    schema_ok, schema_err = _validate_evidence_schema(record)
    if not schema_ok:
        return None, schema_err
    return record, ""


#: ``test-status``'s labels for a record attempt that has not landed (#1178):
#: its recorder is alive, or it is gone and nothing landed. Both exit 1, like
#: ``stale:`` — the run is not evidence yet — and ``interrupted`` keeps the
#: ``stale`` prefix because that is what it is.
RUNNING_LABEL = "running"
INTERRUPTED_LABEL = "stale (interrupted)"


#: What to do about a suite verdict, by the state of this worktree's record —
#: :func:`suite_remedy`'s ``state``, and the closed set the stale-evidence
#: guard records as its ``reason`` slug.
SUITE_RUNNING = "running"
SUITE_INTERRUPTED = "interrupted"
SUITE_FAILING = "failing"
SUITE_DEGRADED = "degraded"
SUITE_NOT_CURRENT = "not-current"
SUITE_STATES = (
    SUITE_RUNNING, SUITE_INTERRUPTED, SUITE_FAILING, SUITE_DEGRADED, SUITE_NOT_CURRENT,
)

#: The two remedies, stated once (#1178 R-4). Lower-case imperative clauses: a
#: caller capitalises or embeds them, never rewords them.
RUN_AND_RECORD = (
    "run the suite and record it (`prawduct-hook test-evidence record`, or ingest "
    "the report of a whole-suite run with `--from-junit`)"
)
WAIT_FOR_RUN = (
    "wait for it to record — `prawduct-hook test-status --wait`, which exits 75 if "
    "its timeout passes first (then wait again) — and do not start another run"
)


class SuiteStep(NamedTuple):
    """:func:`suite_remedy`'s answer: which :data:`SUITE_STATES` member the
    record is in, and the remedy clause for it."""

    state: str
    remedy: str


def _cap(clause: str) -> str:
    return clause[:1].upper() + clause[1:]


def _in_progress_parts(run: dict) -> "tuple[str, str, str] | None":
    """``(state, finding, remedy)`` for a record carrying the recorder's
    ``in_progress`` stamp, or ``None`` when it carries none. The one place the
    in-flight sentence is composed: :func:`record_in_progress` hands the
    finding to the refusal, :func:`suite_remedy` the remedy to whichever
    surface prints it."""
    stamp = run.get("in_progress")
    if stamp is None:
        return None
    from . import record_progress  # noqa: PLC0415 — lazy: only an in-flight record needs it

    previous = run.get("duration_seconds")
    state, why = record_progress.recorder_state(stamp, previous)
    who = record_progress.describe(stamp)
    if state == record_progress.GONE:
        return state, (
            f"the record attempt ({who}) did not land, and its recorder is no longer "
            f"running ({why}): it was refused, failed, or was killed"
        ), RUN_AND_RECORD
    where = f" ({why})" if why else ""
    finding = (
        f"a suite run is in progress ({who}; "
        f"{record_progress.progress(stamp, previous)}){where}"
    )
    if state == record_progress.ELSEWHERE:
        host = stamp.get("host") if isinstance(stamp.get("host"), str) else ""
        return state, finding, (
            f"{WAIT_FOR_RUN}; or, if no run is going on {host or 'that machine'}, "
            f"{RUN_AND_RECORD} now"
        )
    return state, finding, (
        f"{WAIT_FOR_RUN} (if it hangs, stop pid {stamp.get('pid')}: it then reads "
        "as interrupted)"
    )


def record_in_progress(run: dict) -> "tuple[str, str] | None":
    """``(state, finding)`` for a record carrying the recorder's ``in_progress``
    stamp, or ``None`` when it carries none. ``state`` is
    ``record_progress.RUNNING``, ``ELSEWHERE`` (another machine's, which cannot
    be checked: treated as running until ``record_progress.unverified_bound``,
    then as gone) or ``GONE``. One owner for the sentence, so the refusal every
    gate prints and ``test-status``'s line say the same.

    The finding only, never the remedy: every surface that prints this appends
    :func:`suite_remedy`'s clause itself, so a finding that carried one too
    printed it twice."""
    parts = _in_progress_parts(run)
    if parts is None:
        return None
    return parts[0], parts[1]


def suite_remedy(project_dir: Path) -> SuiteStep:
    """What to do about this worktree's suite verdict — the ONE owner (#1178 R-4).

    Every caller that prints a remedy after :func:`tests_are_current`,
    :func:`suite_vouches_for_tree` or :func:`run_refusal` takes it from here
    rather than writing its own "run the suite": a record attempt in progress is
    told to wait, and a reader that wrapped the verdict in its own remedy told
    it to start a second suite on top of the first. The state is read off this
    worktree's record in the order :func:`run_refusal` refuses it, so the two
    cannot disagree about which condition answers.

    **Those readers return the finding alone; the remedy is this function's
    only.** Each surface prints finding + this clause once — ``test-status``
    joins them, and the exit-7 refusal, the release gate's ``unproven-suite``
    line and :func:`transfer_remedy` append it after the verdict. A reason that
    also carried its own remedy printed it twice.
    """
    record, _ = _parse_test_evidence(gitstate.get_prawduct_dir(project_dir))
    if record is None:
        return SuiteStep(SUITE_NOT_CURRENT, RUN_AND_RECORD)
    parts = _in_progress_parts(record)
    if parts is not None:
        from . import record_progress  # noqa: PLC0415 — lazy, as in _in_progress_parts

        state = SUITE_INTERRUPTED if parts[0] == record_progress.GONE else SUITE_RUNNING
        return SuiteStep(state, parts[2])
    failed = record.get("failed")
    if isinstance(failed, int) and not isinstance(failed, bool) and failed > 0:
        return SuiteStep(SUITE_FAILING, f"fix the failing test(s), then {RUN_AND_RECORD}")
    degraded = record.get("degraded")
    if isinstance(degraded, str) and degraded.strip():
        return SuiteStep(SUITE_DEGRADED, f"{RUN_AND_RECORD}, uncontended")
    return SuiteStep(SUITE_NOT_CURRENT, RUN_AND_RECORD)


#: ``test-status``'s line when :func:`fix_round_clearance` clears the tree; the
#: Critic's protocol keys on it, so a verify pass does not rate failures the
#: fix round's narrow runs showed fixed.
NARROW_CLEARED_LABEL = "narrow-cleared"


def flaky_policy(project_dir: Path) -> str:
    """``flaky_policy:`` from ``project-state.yaml``, as the recorder reads it
    (default ``warn``). A value the recorder would refuse reads ``block``: a
    gate composing a flake must not relax a repo that may have asked for the
    strictest answer."""
    raw = core.read_str_yaml_key(
        gitstate.get_prawduct_dir(project_dir) / "project-state.yaml", "flaky_policy"
    )
    policy = (raw or "warn").strip()
    return policy if policy in suite_ledger.FLAKY_POLICIES else "block"


def _tests_dirs(project_dir: Path) -> "list[str]":
    """``tests_dirs:`` as the recorder reads it (whitespace-separated), or the
    reference verifier's default, ``tests``."""
    raw = core.read_str_yaml_key(
        gitstate.get_prawduct_dir(project_dir) / "project-state.yaml", "tests_dirs"
    )
    dirs = [d.strip("/") for d in raw.split()] if raw else []
    return [d for d in dirs if d] or ["tests"]


class FixRound(NamedTuple):
    """:func:`fix_round_clearance`'s answer. ``cleared``: a verify pass may
    dispatch on this tree. ``why``: what cleared it, or everything still
    missing. ``route``: every declared command has a base on this branch, so a
    narrow run could clear the round (the refusal then says how). ``facts``:
    the narrow runs that cleared it."""

    cleared: bool
    why: str
    route: bool
    facts: "tuple[str, ...]" = ()


def fix_round_clearance(project_dir: Path) -> FixRound:
    """Whether a fix round on this tree is covered by narrow runs (design L6,
    owner-ruled F2), so ``verify-resolutions`` may dispatch over a stale suite.

    The current tree T1 clears when all three hold, per declared command:

    (a) every declared command has a BASE on this branch: its newest whole run
        recorded on the current branch (``actor.branch``; a whole-suite
        ``test-run`` fact counts for every command, as in
        :func:`suite_ledger.compose`), not degraded, naming every test it
        failed (that command's set F), and not red on T1 itself (a rerun on the
        tree that failed is the flaky guard's question, never a fix);
    (b) that command's OWN narrow runs (``record --narrow --command``) that met
        T1 and began no earlier than its base are read through their per-test
        files, are all green, and together passed every id in its F. A pass of
        the same id by another command's narrow run reruns nothing here: the
        commands a repo declares are often one suite under two environments,
        sharing ids (review rev-20261203T070937Z-97a6935d R-2). A narrow run of
        a command no longer declared is ignored, as the composer ignores it;
    (c) every test file the diff T0→T1 changes, and T1 still holds, is in
        the manifests of those narrow runs (any declared command's). A changed
        path is a test file when any base or narrow manifest lists it, or when
        it lies under ``tests_dirs`` (default ``tests``); one no manifest maps
        is unchecked, and refuses: authority fails closed. So does a T1 whose
        files cannot be listed, since a changed file it holds would otherwise
        read as deleted.

    The refusal names everything missing: a command with no base, a failure
    not rerun (by its command, when several are declared), a changed test file
    not covered. A code-only fix is checked only for the failures it was
    fixing; which tests exercise a source line is not knowable from the ledger.
    The PR gate never reads this: it asks :func:`tests_are_current`, so the
    whole suite is still owed, once, at the boundary. ``test-status`` prints
    :data:`NARROW_CLEARED_LABEL` when this clears, and leaves its exit code
    alone.
    """
    read = evidence.read_facts(project_dir)
    if read.get("status") == "empty":
        return FixRound(False, "this clone's evidence store records no test run", False)
    precheck = _store_precheck(read)
    if precheck is not None:
        return FixRound(False, f"evidence store not consulted: {precheck[1]}", False)
    branch = gitstate.current_branch(project_dir)
    if not branch:
        return FixRound(False, "no branch is checked out, so no run is this branch's", False)
    record, _ = _parse_test_evidence(gitstate.get_prawduct_dir(project_dir))
    progress = record_in_progress(record) if record is not None else None
    if progress is not None:
        return FixRound(False, progress[1], False)
    unfinished = suite_ledger.unfinished_attempt(project_dir, record)
    if unfinished:
        return FixRound(False, f"{unfinished}, so the newest word on the tests is unknown", False)
    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return FixRound(
            False, f"cannot capture the working tree ({capture.get('reason', 'unknown')})", False
        )
    current = capture["tree"]
    commands = suite_ledger.declared_commands(project_dir)
    several = len(commands) > 1

    bases: dict = {}  # command -> the newest whole run of it on this branch
    narrow: dict = {command: [] for command in commands}  # command -> its narrow runs
    for fact in read.get("facts") or []:
        weighed, scope = suite_ledger.run_scope(fact)
        if weighed:
            actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
            if actor.get("branch") == branch:
                for command in commands if scope is None else (scope,):
                    if command in commands:
                        bases[command] = fact  # store order is append order
        elif suite_ledger.narrow_scope(fact) in narrow:
            narrow[suite_ledger.narrow_scope(fact)].append(fact)
    missing = [c for c in commands if c not in bases]
    if missing:
        return FixRound(False, (
            f"no whole run of {', '.join(suite_ledger.command_label(c) for c in missing)} "
            f"is recorded on {branch}, so nothing says what a fix round fixed"
        ), False)
    newest_base = max(str(f.get("ts") or "") for f in bases.values())
    # Ordered by the run its counts came from: a restamp measured nothing and wrote no fact,
    # so its own moment would read as a run the store does not hold (native review #6).
    stamp = _run_stamp(record) if record is not None else None
    if stamp is not None and stamp > newest_base:
        # A record that met a tree writes its run to the store in the same
        # second; one newer than every base wrote none, so its failures are
        # nowhere a fix round can read them.
        return FixRound(False, (
            f"this worktree's newest record ({stamp}) wrote no run this branch's store "
            "holds, so what it failed cannot be shown rerun"
        ), False)

    met_memo: dict = {}

    def met(tree):
        if tree not in met_memo:
            met_memo[tree] = _tree_met(project_dir, tree, current)
        return met_memo[tree]

    problems: list[str] = []
    failures: dict = {}  # command -> the ids its base failed
    mapped: set = set()  # every path a manifest names as a test's file
    base_trees: list = []
    for command, fact in bases.items():
        body, label = fact["body"], suite_ledger.command_label(command)
        degraded = body.get("degraded")
        if isinstance(degraded, str) and degraded.strip():
            problems.append(
                f"the branch's newest whole run of {label} reports itself degraded "
                f"({degraded.strip()})"
            )
            continue
        rows = suite_ledger.read_results(project_dir, body)
        if rows is not None:
            ids = suite_ledger.failing_ids(rows, body)
            mapped |= {path for _o, _s, path in rows.values() if path}
        else:
            named = body.get("failed_tests") if isinstance(body.get("failed_tests"), list) else []
            ids = {i for i in named if isinstance(i, str)}
        failed = body.get("failed")
        if not isinstance(failed, int) or isinstance(failed, bool) or failed > len(ids):
            problems.append(
                f"the branch's newest whole run of {label} does not name every test it failed, "
                "so a narrow run cannot show them rerun"
            )
            continue
        tree = body.get("tree")
        met_it = met(tree)[0] if isinstance(tree, str) and tree else None
        if met_it is True and ids:
            problems.append(
                f"the branch's newest whole run of {label} failed on this very tree: a rerun "
                "here is judged as flaky (flaky_policy), never as a fix"
            )
            continue
        failures[command] = ids
        if met_it is not True:
            base_trees.append((label, tree))

    covered: set = set()
    cleared_by: list = []
    narrow_problem = False
    rerun_total = 0
    unrerun: list[str] = []
    for command in commands:
        base_at = str(bases[command].get("ts") or "")
        passed: set = set()
        for fact in narrow[command]:
            body = fact["body"]
            ran_at, tree = body.get("ran_at"), body.get("tree")
            # A run naming no start is not trusted to have come after its command's base.
            if not (isinstance(ran_at, str) and ran_at >= base_at and isinstance(tree, str) and tree):
                continue
            if met(tree)[0] is not True:
                continue
            rows = suite_ledger.read_results(project_dir, body)
            if rows is None:
                narrow_problem = True
                problems.append(
                    f"the --narrow run {fact.get('id')} on this tree has no readable per-test results"
                )
                continue
            red = suite_ledger.failing_ids(rows, body)
            refused = run_refusal(body)
            if red or refused:
                narrow_problem = True
                problems.append(
                    f"the --narrow run {fact.get('id')} on this tree is not green: "
                    + (", ".join(sorted(red)) if red else refused)
                )
                continue
            cleared_by.append(str(fact.get("id")))
            passed |= {i for i, (outcome, _s, _f) in rows.items() if outcome == suite_ledger.PASS}
            files = {path for _o, _s, path in rows.values() if path}
            covered |= files
            mapped |= files
        owed = failures.get(command, set())
        rerun_total += len(owed)
        not_rerun = sorted(owed - passed)
        if not_rerun:
            by = f" by {suite_ledger.command_label(command)}" if several else ""
            unrerun.append(
                f"not rerun green on this tree{by}: {', '.join(not_rerun[:10])}"
                + ("…" if len(not_rerun) > 10 else "")
            )
    if not cleared_by and not narrow_problem:
        problems.append(
            "no --narrow run of a declared command met this tree after the branch's last whole run"
        )
    problems.extend(unrerun)

    present: "set | None" = None
    changed_tests: set = set()
    tests_dirs = _tests_dirs(project_dir)
    for label, tree in base_trees:
        changed = (
            evidence.tree_diff(project_dir, tree, current) if isinstance(tree, str) and tree else None
        )
        if changed is None:
            problems.append(f"what changed since the branch's newest whole run of {label} cannot be read")
            continue
        if changed and present is None:
            entries = evidence.tree_entries(project_dir, current)
            if entries is None:
                # Unlisted, every changed path would read as deleted and owe no rerun.
                problems.append(
                    "this tree's files cannot be listed, so which changed test files remain is unknown"
                )
                break
            present = {path for _m, _o, path in entries}
        for path in changed:
            if path not in (present or set()):
                continue  # deleted: nothing left on this tree to rerun
            if path in mapped or any(path.startswith(d + "/") for d in tests_dirs):
                changed_tests.add(path)
    uncovered = sorted(p for p in changed_tests if p in mapped and p not in covered)
    unmapped = sorted(p for p in changed_tests if p not in mapped)
    if uncovered:
        problems.append(
            f"changed test file(s) no narrow run on this tree selected: {', '.join(uncovered)}"
        )
    if unmapped:
        problems.append(
            "changed test file(s) no run's manifest maps to a test, so unchecked: "
            + ", ".join(unmapped)
        )
    if problems:
        return FixRound(False, "; ".join(problems), True)
    return FixRound(True, (
        f"narrow run(s) {', '.join(cleared_by)} on this tree reran green the "
        f"{rerun_total} test(s) the branch's last whole run failed and the "
        f"{len(changed_tests)} test file(s) changed since"
    ), True, tuple(cleared_by))


def run_refusal(run: dict) -> str:
    """Why a recorded run may not vouch for anything, or ``""`` if it may.

    The ONE statement of the
    rule for every run a freshness check can consult — the worktree's record
    and a ``test-run`` fact alike — so the store cannot come to trust a run the
    record's own reader would refuse. A count that is not an integer refuses:
    a fact body is not schema-checked the way the record is. The FINDING only:
    what to do about it is :func:`suite_remedy`'s, which the printing surface
    appends.

    **A record attempt in progress answers first (#1178).** The write-ahead void
    keeps the previous run's counts, so without this a red earlier run would be
    named as the reason and a green one would say "run the suite" — both of
    which send a reader to start a second run on top of the first. While the
    recorder lives the refusal says to wait; once it is gone, that the attempt
    was interrupted. Only the worktree's own record carries the stamp.
    """
    progress = record_in_progress(run)
    if progress is not None:
        return progress[1]
    failed = run.get("failed")
    if not isinstance(failed, int) or isinstance(failed, bool):
        return "the saved run carries no valid failure count"
    if failed > 0:
        names = name_failing_tests(run.get("failed_tests"), failed)
        return f"{failed} test(s) failing in saved evidence" + (
            f": {names}" if names else ""
        )
    degraded = run.get("degraded")
    if isinstance(degraded, str) and degraded.strip():
        return (
            f"the saved run reports itself degraded ({degraded.strip()}) — its "
            "counts do not cover what they appear to"
        )
    return ""


#: What ``test-status`` prints in front of its reason on each exit-0 path.
#: Module constants because three skill files instruct a reader to look for
#: these strings; a test pins that prose against these names, so a reword here
#: cannot leave an instruction pointing at a string the command never prints.
CURRENT_TREE_LABEL = "current (tree-valid)"
CURRENT_SESSION_LABEL = "current (session-fresh, not tree-vouched)"


def tests_are_current(project_dir: Path) -> tuple[bool, str, str]:
    """Decide whether saved test evidence is fresh enough to trust.

    One composition answers (:func:`_suite_composition`: this worktree's record and the
    clone's store, per declared command, by :func:`suite_ledger.compose`), and ``clause`` says
    which of three things it showed:

    - ``"tree"``: every declared command is vouched for by a run that met the working tree.
      A run *met* the tree when the judgeable-scoped diff between them is empty
      (:func:`_tree_met`, the comparison the review gates trust). This is the additive clause
      (spike-tree-validated-test-evidence.md) that only ever relaxes a timestamp-stale verdict
      to current, never the reverse: structurally incapable of a false stale, the failure class
      that retired the removed content-hash "fingerprint" and ``git_sha`` mechanisms. It
      classifies *paths* (git tree-diff + ``affects_test_outcome``), never file *contents* — the
      standing ``coverage_algebra`` rule that kept those mechanisms dead. A run recorded from
      another branch or worktree of the clone that met this tree counts like this worktree's
      own, and the newest run that met it decides, so a red run newer than a green one denies
      wherever it was recorded.
    - ``"session"``: the weaker answer. No command's deciding run is refused (no red, void,
      attempt or unfinished run, and no failing narrow rerun on this tree, decided any
      command), and this worktree's record is green and was written during this session
      (timestamp >= session start). The "trust the cycle" model: write code → run tests →
      Critic reviews is the trust boundary.
    - ``"none"`` otherwise.

    **With no session-start marker, ``"session"`` cannot be answered** (STH-6D4Q). An
    unanchored working copy has no session clock to compare against, and the answer used to
    be an unconditional ``True`` on nothing but a schema check, a zero failure count, and the
    presence of a timestamp. That fail-open was survivable only while the old boundary reset
    accidentally re-anchored a worktree on its way through ``resume``; that repair is gone by
    design, so the path is reachable indefinitely. The tree question needs no clock, which is
    exactly the question the missing marker made unaskable. Evidence with no ``evidence_tree``
    (a ``--from-counts`` on-ramp, or a pre-clause record) therefore reads STALE on the
    unanchored path: nothing about it can be verified, and the documented commitment for an
    absent anchor is that freshness gates fail closed. The remedy is one command: re-record.

    Returns ``(is_current, reason, clause)``. ``reason`` is a short human-readable string
    suitable for printing back to the agent — the finding only; the remedy is
    :func:`suite_remedy`'s, appended by whoever prints it. ``clause`` exists because the two
    current answers are **different guarantees** and a caller that prints only "current" tells
    its reader the stronger one: ``"session"`` answers *when* a run happened, ``"tree"`` *which
    tree* it covered. The tree question is always asked first, so ``"session"`` means it was
    ASKED and could not vouch, never that nobody looked; reporting "session-fresh" of evidence
    that is also tree-identical under-claims, and a caller reading an under-claim pays the
    re-run this exists to avoid. A structural field rather than a marker inside ``reason``:
    ``reason`` is prose a later wording pass is free to change.

    When the runs that decided every command are this worktree's own record and the facts its
    attempt wrote, the reason reads as the record's ("tree-valid, and recorded this session
    …"), as it always has for a one-command repo; otherwise it names the runs that answered.
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    suite = _suite_composition(project_dir)
    record, refusal = suite["record"], suite["refusal"]
    vouched, composed = _composed_answer(suite["verdicts"])
    if vouched and not suite["own"]:
        return True, composed, "tree"
    if record is None or refusal:
        refused = _refused_runs(suite["verdicts"], skip_own=True)
        note = "; ".join(x for x in (refused, suite["note"], composed) if x)
        return False, refusal + (f"; {note}" if note else ""), "none"

    evidence_ts = record.get("timestamp")
    if not isinstance(evidence_ts, str) or not evidence_ts:
        return False, "no timestamp in evidence", "none"
    session_start = _read_session_start(prawduct_dir)
    session_fresh = bool(session_start and evidence_ts >= session_start)
    if vouched:
        why = suite["own_why"]
        if session_fresh:
            return True, f"tree-valid, and recorded this session ({evidence_ts}): {why}", "tree"
        if session_start:
            return True, f"tree-valid despite predating session: {why}", "tree"
        return True, f"tree-valid, no session marker to date it against: {why}", "tree"

    # A refused run decided some command: the newest word on it is not green, whenever this
    # worktree's record was written, so the weaker clause is not asked.
    refused = _refused_runs(suite["verdicts"], skip_own=False)
    if refused:
        note = "; ".join(x for x in (suite["note"], composed) if x)
        return False, refused + (f"; {note}" if note else ""), "none"
    if session_fresh:
        tree_reason = suite["record_why"] if suite["record_met"] is not True else (
            composed or "not every declared command has a run that met this tree"
        )
        return True, f"evidence from this session ({evidence_ts}), but {tree_reason}", "session"

    note = "; ".join(x for x in (suite["note"], composed) if x)
    store_note = f"; {note}" if note else ""
    if session_start:
        return (
            False,
            f"evidence predates session ({evidence_ts} < {session_start}){store_note}",
            "none",
        )
    return False, (
        f"no session marker to date the evidence against ({evidence_ts}), and "
        f"it does not vouch for the current tree{store_note}"
    ), "none"


def _test_evidence_tree_valid(
    project_dir: Path, recorded_tree: str, target_tree: "str | None" = None
) -> tuple[bool, str]:
    """Did the saved record's run, on ``recorded_tree``, meet the tree? The recorder's question
    (the restamp guard, and a live record's stamp: see below); the suite readers ask the same
    comparison of the record, in the same words (:func:`_record_wording`), as one candidate
    among the store's runs (:func:`_suite_composition`).

    ``target_tree`` names the tree the recorded run is compared AGAINST;
    ``None`` (the default) captures the current working tree. The wording differs by target
    because the reason is printed to a builder who needs to know which tree was meant.

    Test evidence is *tree-valid* when the judgeable-scoped diff between the
    working tree the recorded run ran against (``recorded_tree``) and the
    current working tree is empty — nothing that needs test coverage changed
    since the run, so the recorded pass still covers the current state. Uses
    the same primitives the v3 review gates trust: ``evidence.capture_tree``
    (temp index, never touches the session — R1), ``evidence.tree_diff``
    (git-native ``diff --name-only``), and
    ``coverage_algebra.suite_coupled_files`` (metadata/session churn and
    non-protected ``.md`` cannot change a test outcome, so the record's own
    ``.prawduct/.test-evidence.json`` write and doc edits are filtered out).
    Classifies paths, never file contents.

    **The question here is the suite's, not the reviewer's (COV-4H7N).** This
    asks ``affects_test_outcome``, not ``is_judgeable_path``, because a
    non-hermetic test reads live repo state that needs no review: a
    ``.prawduct/project-state.yaml`` edit costs no new review between rounds and can
    still turn ``test_norm_probes`` red, so evidence recorded before it does
    not vouch for the tree after it.

    Fails toward *not valid* (the caller keeps the timestamp verdict) whenever
    the tree cannot be captured or diffed, so a git failure can only leave
    evidence stale — never flip it fresh. Returns ``(is_valid, reason)``.

    **One caller uses this as a REFUSAL authority, not an additive clause**, and
    the coupling is deliberate rather than inherited: ``test-evidence record
    --no-rerun`` asks it whether the restamp's assertion holds, and a ``False``
    hard-blocks at exit 2. That includes the "cannot capture / cannot diff"
    answers — so a git failure refuses a restamp that might have been
    legitimate. Correct by design (a restamp rewrites ``evidence_tree``, so
    permitting an unverifiable one lets stale counts vouch for a tree they never
    ran against), and survivable because the reason string is printed and the
    escape is to run the suite. A live ``record`` also acts on it, asking whether
    the tree held still while the suite ran, and omits ``evidence_tree`` on a
    ``False``. Read this before widening the ``False`` cases: each one is now a
    refusal or a withheld stamp somewhere, not only a stale verdict.
    """
    wording = _record_wording(recorded_tree, target_tree)
    if target_tree is None:
        capture = evidence.capture_tree(project_dir)
        if capture.get("status") != "ok":
            return False, f"cannot capture the working tree ({capture.get('reason', 'unknown')})"
        target_tree = capture["tree"]
    met, reason = _tree_met(project_dir, recorded_tree, target_tree, *wording)
    return bool(met), reason


def _record_wording(recorded_tree: str, target_tree: "str | None") -> "tuple[str, str, str]":
    """:func:`_tree_met`'s ``(same, differ, clean)`` for the saved record's run, as a builder
    reads it: against the working tree when ``target_tree`` is ``None``, else against the tree
    a gate vouches for. One home, so the recorder's guard and the suite readers say the same."""
    if target_tree is None:
        return (
            f"working tree identical to the recorded run ({recorded_tree[:12]})",
            "changed since the run",
            "only paths that cannot change the suite's outcome changed since the run",
        )
    return (
        f"the suite ran against this exact tree ({recorded_tree[:12]})",
        "differ between the saved run and the tree this gate vouches for",
        "only paths that cannot change the suite's outcome differ between the "
        f"saved run and {target_tree[:12]}",
    )


def _tree_met(
    project_dir: Path,
    recorded_tree: str,
    target_tree: str,
    same: str = "the run met this exact tree",
    differ: str = "differ between the run and the target",
    clean: str = "only paths that cannot change the suite's outcome differ between the run and the target",
    *,
    base: "coverage.IntegrationBase | None" = None,
) -> "tuple[bool | None, str]":
    """Did a run on ``recorded_tree`` meet ``target_tree``? ``True`` / ``False``,
    or ``None`` when the comparison itself could not run (a missing object, a
    git failure) — the third answer :func:`_test_evidence_tree_valid` folds into
    ``False`` for its callers, and :func:`_suite_composition` must keep apart:
    "cannot tell" has to deny a red run's claim to this tree, never waive it.
    ``base`` is the integration base when the caller already resolved it."""
    if target_tree == recorded_tree:
        return True, same
    changed = evidence.tree_diff(project_dir, recorded_tree, target_tree)
    if changed is None:
        return None, "tree diff unavailable (missing object or git failure)"
    # The repo's own declarations are passed HERE and NOT at the doc-only PR
    # gate: this is the freshness question. See `affects_test_outcome`. Read
    # whenever anything changed: the coupling in force is a union reaching past
    # the working tree, so no working-tree-only answer can be trusted first.
    declared = coverage.suite_declarations(project_dir, recorded_tree, base=base)
    coupled = coverage_algebra.suite_coupled_files(changed, declared.coupled, declared.static)
    if coupled:
        preview = ", ".join(coupled[:3]) + ("…" if len(coupled) > 3 else "")
        why_not = declared.note_for(coupled)
        why_not = f"; {why_not}" if why_not else ""
        return False, f"{len(coupled)} suite-coupled path(s) {differ} ({preview}){why_not}"
    n_static = sum(
        1 for p in changed
        if coverage_algebra.is_static_content(p, declared.static, declared.coupled)
    )
    if n_static:
        return True, (
            f"{clean} ({len(changed) - n_static} metadata/doc and "
            f"{n_static} declared-static file(s))"
        )
    return True, f"{clean} ({len(changed)} metadata/doc file(s))"


def _run_stamp(record: dict) -> "str | None":
    """When the run whose counts ``record`` carries began to be recorded: its ``run_timestamp``,
    which a restamp carries forward from the run it reuses, else its ``timestamp`` (a record
    that ran, or one written before the field existed). A restamp measured nothing, so it is
    ordered by the run it restamped, never by the moment it rewrote the file."""
    stamp = record.get("run_timestamp")
    # A void (an older plugin's voider keeps every field) is the moment its attempt began.
    if isinstance(stamp, str) and stamp and not record.get("void"):
        return stamp
    stamp = record.get("timestamp")
    return stamp if isinstance(stamp, str) and stamp else None


def _fact_candidate(index: int, fact: dict, elsewhere: str) -> dict:
    """One store fact as a :func:`suite_ledger.compose` candidate — the ONE conversion every
    suite reader uses, so no reader can come to drop a kind of run another weighs. A fact that
    names no tree (its tree moved while it ran) becomes a candidate with ``tree`` ``None``:
    "cannot tell", which denies when refused and proves nothing when green. ``elsewhere`` is the
    phrase for a fact whose actor names no branch."""
    body = fact["body"]
    actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
    tree = body.get("tree")
    return {
        "order": (fact.get("ts") if isinstance(fact.get("ts"), str) else "", index),
        "tree": tree if isinstance(tree, str) and tree else None,
        "run": body,
        "where": f"on {actor['branch']}" if isinstance(actor.get("branch"), str) else elsewhere,
        "command": suite_ledger.run_scope(fact)[1],
    }


def _suite_composition(project_dir: Path, target_tree: "str | None" = None) -> dict:
    """Every suite verdict's one path: this worktree's record and the clone's store, composed
    per declared command by :func:`suite_ledger.compose` (design L4) against ``target_tree``
    (the working tree when ``None``). :func:`tests_are_current` and
    :func:`suite_vouches_for_tree` render its answer; nothing decides currency beside it.

    ``.test-evidence.json`` holds one run per worktree, so a branch switch replaces it; the
    shared store keeps every recorded run as a ``test-run`` fact (a whole-suite run, which
    answers for every command) or a ``test-command-run`` fact (one command's), for every
    worktree of the clone. **The record is one candidate among them**, ordered by the run it
    carries (:func:`_run_stamp`) and winning a tie in one second, as this worktree's newest
    word: so a red run of one command recorded after a green record, here or elsewhere, denies
    that command (review rev-20261203T070937Z-97a6935d R-1/R-4: the record used to answer
    alone, ahead of the store, and a newer red run went unweighed). It steps aside, command
    by command, only where a fact its own attempt wrote is itself a candidate: that fact says
    the same moment command by command, so a suite record red in one command does not deny the
    others its attempt ran green. Each ``--command`` attempt still open here denies its command
    (an unreadable marker, every command), as the void denies the suite.

    From the store, per (scope, key), the newest fact for the exact target tree, for the commit
    checked out, and for the current branch (a working tree rarely matches a run byte-for-byte,
    a second worktree is often detached, and the commit is what both share; diffing every fact
    would be O(store)). A fact that names no tree (its tree moved while it ran) is a candidate
    on the same commit and branch keys, as "cannot tell": refused, it denies, since it may be
    this tree's newest word; green, it proves nothing. A command's ``--narrow`` reruns are never
    candidates: on the same keys they are overlays on that command's base (``flaky_policy``).

    Fails toward *not vouching*: a record on disk that cannot be validated lets nothing through,
    and a capture that fails leaves every run "cannot tell". A store the gate precheck refuses
    (unreadable, or holding a fact a newer schema wrote) is not consulted, and ``note`` says
    why; the record and open attempts are then the only candidates.

    Returns ``record`` (parsed, or ``None``), ``refusal`` (why the record may not vouch, or why
    there is none: ``run_refusal``'s finding or the parse failure), ``verdicts`` (compose's, each
    with ``own``: decided by the record or a fact of its attempt), ``own`` (the record is usable
    and decided every command, itself or through its attempt's facts), ``own_why`` (their
    reasons), ``record_met`` / ``record_why`` (the record's run against the target, or why it
    names no tree) and ``note``.
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    record, parse_failure = _parse_test_evidence(prawduct_dir)
    answer: dict = {
        "record": record, "refusal": parse_failure if record is None else run_refusal(record),
        "verdicts": [], "own": False, "own_why": "", "record_met": None,
        "record_why": "", "note": "",
    }
    if record is None and (prawduct_dir / ".test-evidence.json").exists():
        return answer  # a record that cannot be validated lets nothing through
    read = evidence.read_facts(project_dir)
    facts: list = []
    if read.get("status") != "empty":
        precheck = _store_precheck(read)
        if precheck is not None:
            answer["note"] = f"evidence store not consulted: {precheck[1]}"
        else:
            facts = read.get("facts") or []

    explicit = target_tree is not None
    cannot = ""
    if target_tree is None:
        capture = evidence.capture_tree(project_dir)
        if capture.get("status") == "ok":
            target_tree = capture["tree"]
        else:
            cannot = f"cannot capture the working tree ({capture.get('reason', 'unknown')})"
    record_tree = record.get("evidence_tree") if record is not None else None
    record_tree = record_tree if isinstance(record_tree, str) and record_tree else None
    base: "list[coverage.IntegrationBase]" = []  # resolved once, on first use
    memo: dict = {}

    def met(tree):
        if tree not in memo:
            if target_tree is None:
                memo[tree] = (None, cannot)
            else:
                if not base:
                    base.append(coverage.integration_base(project_dir))
                wording = _record_wording(tree, target_tree if explicit else None) if tree == record_tree else ()
                memo[tree] = _tree_met(project_dir, tree, target_tree, *wording, base=base[0])
        return memo[tree]

    candidates: list[dict] = []
    picked: dict = {}
    reruns: list = []
    if facts:
        rc, head_out, _ = evidence.run_git(project_dir, "rev-parse", "--verify", "-q", "HEAD")
        head = head_out.strip() if rc == 0 else ""
        branch = gitstate.current_branch(project_dir) or ""
        wanted = {key for key in (("tree", target_tree), ("head", head), ("branch", branch)) if key[1]}
        newest: dict = {}  # (scope, names a tree, key kind, value) -> (index, fact)
        for index, fact in enumerate(facts):
            weighed, scope = suite_ledger.run_scope(fact)
            body = fact.get("body") if isinstance(fact.get("body"), dict) else {}
            actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
            keys = (("tree", body.get("tree")), ("head", body.get("head")), ("branch", actor.get("branch")))
            if not weighed:
                # A narrowed run of a few files (a scratch worktree's, DG2, or a `--narrow` report,
                # #1277) is never a base: a green 3-file run is not the suite. One attributed to a
                # command overlays that command's base, bounded by the same keys.
                if suite_ledger.narrow_scope(fact) is not None and any(k in wanted for k in keys):
                    reruns.append(fact)
                continue
            treed = isinstance(body.get("tree"), str) and bool(body["tree"])
            for kind, value in keys:
                if isinstance(value, str) and value:
                    # Store order is append order, so the last write per key is the newest.
                    newest[(scope, treed, kind, value)] = (index, fact)
        picked = {hit[0]: hit[1] for (_s, _t, kind, value), hit in newest.items() if (kind, value) in wanted}
        for index, fact in sorted(picked.items()):
            actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
            candidates.append(
                _fact_candidate(index, fact, f"in {actor.get('worktree', 'another worktree')}")
            )

    # Only a record that LANDED names a run its facts speak for: a void or an attempt in flight
    # is this worktree's newest word on every command.
    landed = record is not None and not record.get("void") and record_in_progress(record) is None
    attempt = record.get("attempt") if landed and isinstance(record.get("attempt"), str) else None
    stamp = _run_stamp(record) if record is not None else None
    if stamp is not None:
        candidates.append({
            # Ordered by the run it carries, and winning a tie in one second: this worktree's
            # newest word, so a red one whose fact never landed still denies.
            "order": (stamp, float("inf")),
            "tree": record_tree,
            "run": record,
            "where": "in this worktree",
            "command": None,
            # A whole-suite run, except for a command a fact of its own attempt can speak for:
            # one naming the record's own tree, or one weighed here as "cannot tell". A
            # tree-less fact this composition does not weigh speaks for nothing, so there the
            # record answers (review rev-20261203T070937Z-97a6935d, native #2).
            "excludes": frozenset(
                fact["body"]["command"] for index, fact in enumerate(facts)
                if attempt is not None and fact.get("kind") == suite_ledger.KIND
                and suite_ledger.run_scope(fact)[0] and fact["body"].get("attempt") == attempt
                and (isinstance(fact["body"].get("tree"), str) and fact["body"]["tree"] or index in picked)
            ),
        })
    for unfinished in suite_ledger.open_attempts(project_dir):
        candidates.append({
            "order": (unfinished["timestamp"], float("inf")),
            "tree": None,
            "run": {"failed": 0, "degraded": (
                f"a `--command` record attempt at "
                f"{unfinished['timestamp'] if unfinished['command'] else '(unreadable marker)'} "
                "did not finish, or is still running"
            )},
            "where": "in this worktree",
            "command": unfinished["command"],
        })

    verdicts = suite_ledger.compose(
        suite_ledger.declared_commands(project_dir), candidates, met, run_refusal,
        **_overlay_inputs(project_dir, reruns),
    )

    def is_own(verdict) -> bool:
        run = verdict["run"]
        return verdict["where"] is not None and (
            run is record or (attempt is not None and isinstance(run, dict) and run.get("attempt") == attempt)
        )

    answer["verdicts"] = [{**v, "own": is_own(v)} for v in verdicts]
    usable = record is not None and not answer["refusal"]
    answer["own"] = usable and bool(verdicts) and all(v["own"] for v in answer["verdicts"])
    whys: list = []
    for v in answer["verdicts"]:
        if v["own"] and v["why"] not in whys:
            whys.append(v["why"])
    answer["own_why"] = "; ".join(whys)
    if usable:
        if record_tree is not None:
            answer["record_met"], answer["record_why"] = met(record_tree)
        else:
            answer["record_why"] = (
                "the saved run records no evidence_tree, so nothing can say which "
                "tree it ran against"
            )
    return answer


def _overlay_inputs(project_dir: Path, reruns: "list[dict]") -> dict:
    """:func:`suite_ledger.compose`'s overlay arguments for these narrowed command-run
    facts: the overlays as data, a reader of per-test files that the composer calls only
    once an overlay applies, and the repo's ``flaky_policy``. Bounded by the caller to the
    reruns that could have met its target, as its bases are, so a gate diffs no more
    trees than it did."""
    if not reruns:
        return {}
    overlays = []
    for fact in reruns:
        actor = fact.get("actor") if isinstance(fact.get("actor"), dict) else {}
        overlays.append({
            "command": suite_ledger.narrow_scope(fact),
            "tree": fact["body"]["tree"] if isinstance(fact["body"].get("tree"), str) else None,
            "ran_at": fact["body"].get("ran_at"),
            "run": fact["body"],
            "where": (
                f"by a narrow rerun on {actor['branch']}" if isinstance(actor.get("branch"), str)
                else "by a narrow rerun"
            ),
        })
    return {
        "overlays": overlays,
        "results": lambda run: suite_ledger.read_results(project_dir, run),
        "flaky_policy": flaky_policy(project_dir),
    }


def _composed_answer(verdicts: "list[dict]") -> "tuple[bool, str]":
    """:func:`suite_ledger.compose`'s verdicts as a reader's ``(vouches, reason)``: every
    declared command vouched for, with the run(s) that did; else ``False``, naming the commands
    left uncovered when some were covered (one command's answer reads as it always has)."""
    vouched = [v for v in verdicts if v["vouches"]]
    if verdicts and len(vouched) == len(verdicts):
        reasons = []
        for v in vouched:
            reason = (
                f"a run recorded {v['where']} at {v['order'][0] or '(unknown)'} "
                f"(evidence store): {v['why']}"
            )
            if reason not in reasons:
                reasons.append(reason)
        return True, "; ".join(reasons)
    if vouched:
        missing = ", ".join(
            suite_ledger.command_label(v["command"]) for v in verdicts if not v["vouches"]
        )
        return False, (
            f"runs vouch for {len(vouched)} of {len(verdicts)} declared commands; "
            f"not for {missing}"
        )
    return False, ""


def _refused_runs(verdicts: "list[dict]", *, skip_own: bool) -> str:
    """The refused runs that decided a command, as one clause each, or ``""``: the reason a
    newer red, void, unfinished or failing narrow run denies. ``skip_own`` leaves out those the
    record's own refusal already states. A run deciding several commands is named once; its
    commands are named only when it did not decide them all."""
    grouped: dict = {}
    for v in verdicts:
        if v["vouches"] or v["where"] is None or (skip_own and v.get("own")):
            continue
        order = v.get("order") or ("",)
        grouped.setdefault((v["where"], str(order[0]), v["why"]), []).append(v["command"])
    parts = []
    for (where, stamp, why), commands in grouped.items():
        of = (
            "" if len(commands) == len(verdicts)
            else " of " + ", ".join(suite_ledger.command_label(c) for c in commands)
        )
        at = f" at {stamp}" if stamp[:1].isdigit() else ""
        parts.append(f"the newest run{of} that could have met this tree, recorded {where}{at}, is refused: {why}")
    return "; ".join(parts)


def suite_vouches_for_tree(
    project_dir: Path, target_tree: "str | None" = None
) -> tuple[bool, str]:
    """Did a suite run actually run against *this* tree?

    Deliberately STRICTER than :func:`tests_are_current`, and the difference is
    the whole point. That function's weaker answer — session-freshness — asks only *when*
    the run happened. That is the right question for "should this session re-run the suite":
    the trust model there is write code → run tests → Critic reviews, and a run from earlier
    in the same session is inside the cycle.

    It is the wrong question for the base-advance transfer
    (:func:`coverage.diagnose_base_advance_transfer`), whose third condition
    exists to price ONE specific exposure: a reviewed diff meeting an advanced
    base in files nobody re-read. Suite at 09:00, base merged at 11:00, gate at
    11:05 satisfies session-freshness while no run has ever seen the merged
    tree — so the condition would vouch for exactly the state it was added to
    cover, and the pass message's "suite current" would be true of the clock and
    false of the repo.

    So only the tree question counts here, asked through the same composition
    (:func:`_suite_composition`): every declared command vouched for by a run, this
    worktree's record or a run recorded from another branch or worktree of the clone, that
    met the tree in question — see ``target_tree`` below for which tree that is. Evidence
    with no ``evidence_tree`` — pre-clause records, and the ``--from-counts`` on-ramp —
    cannot answer the question at all, so it never vouches, and a refused one denies.

    **``target_tree`` is the tree the CALLING GATE vouches for, and the two
    gates do not agree on it.** The PR gate composes to ``HEAD^{tree}``; the
    Stop gate composes to the working tree. Defaulting to the working tree for
    both looked harmless and is not: with a dirty tree they differ, so a suite
    run that met the working tree would have vouched for HEAD at the PR gate
    while never having seen it. Passing the target makes each gate check the
    tree it is actually about. ``None`` means the working tree.

    Returns ``(vouches, reason)``; the reason is printed either way, because a
    denial here is the cheapest remedy the gate has to offer. The reason is the
    finding only: :func:`transfer_remedy` writes the remedy after it.
    """
    suite = _suite_composition(project_dir, target_tree)
    vouched, composed = _composed_answer(suite["verdicts"])
    if vouched:
        return True, suite["own_why"] if suite["own"] else composed
    usable = suite["record"] is not None and not suite["refusal"]
    record_part = suite["refusal"] or (suite["record_why"] if suite["record_met"] is not True else "")
    refused = _refused_runs(suite["verdicts"], skip_own=not usable)
    reason = "; ".join(x for x in (record_part, refused, suite["note"], composed) if x)
    return False, reason


def branch_run_vouching(
    project_dir: Path, target_tree: str, commits: "frozenset[str]"
) -> "tuple[bool, str]":
    """Did a suite run recorded for a BRANCH meet its tip ``target_tree``?

    :func:`suite_vouches_for_tree` asks on behalf of a checkout: this
    worktree's own record is one of its runs, and a void one (a record attempt in
    flight, or one that died) denies every tree, by design, because it is the
    checkout's newest word. A reader asking about a branch that already merged
    (the release's boundary-coverage op) is not asking about its checkout, so
    that record must neither answer nor deny here.

    The candidates are the store's ``test-run`` and ``test-command-run`` facts
    recorded at one of the branch's ``commits`` or on ``target_tree`` itself, newest
    first, composed per declared command (:func:`suite_ledger.compose`), and each is
    asked :func:`_tree_met`, the tolerance the PR gate's own check gives: a run
    whose tree differs from the tip only in paths that cannot change a test
    outcome (a records-only commit after the run) met it. The first that met
    decides, as in :func:`_suite_composition`: green vouches, anything
    :func:`run_refusal` refuses denies, and "cannot tell" denies a refused run
    and proves nothing for a green one. Runs are clone-local (``test-run`` is
    not a transported kind), so a denial may mean the run was recorded in
    another clone. Returns ``(vouches, reason)``."""
    read = evidence.read_facts(project_dir)
    if read.get("status") == "empty":
        return False, "this clone's evidence store records no suite run"
    precheck = _store_precheck(read)
    if precheck is not None:
        return False, f"evidence store not consulted: {precheck[1]}"
    candidates = []
    reruns = []
    for index, fact in enumerate(read.get("facts") or []):
        weighed, scope = suite_ledger.run_scope(fact)
        body = fact.get("body")
        tree, head = (body.get("tree"), body.get("head")) if isinstance(body, dict) else (None, None)
        if not weighed:
            # Never a base, as in _suite_composition; a command's narrow rerun overlays.
            if suite_ledger.narrow_scope(fact) is not None and (
                tree == target_tree or (isinstance(head, str) and head in commits)
            ):
                reruns.append(fact)
            continue
        # A run that named no tree still names its commit: at one of the branch's commits it
        # may be the newest word there, so it is a candidate ("cannot tell"), never skipped.
        if (isinstance(tree, str) and tree and tree == target_tree) or (
            isinstance(head, str) and head in commits
        ):
            candidates.append(_fact_candidate(index, fact, "for the branch"))
    base: "list[coverage.IntegrationBase]" = []

    def met(tree):
        if not base:
            base.append(coverage.integration_base(project_dir))
        return _tree_met(project_dir, tree, target_tree, base=base[0])

    verdicts = suite_ledger.compose(
        suite_ledger.declared_commands(project_dir), candidates, met, run_refusal,
        **_overlay_inputs(project_dir, reruns),
    )
    refused = next((v for v in verdicts if v["where"] is not None and not v["vouches"]), None)
    if refused is not None:
        return False, f"the newest run recorded {refused['where']} that met its tip is refused: {refused['why']}"
    vouches, reason = _composed_answer(verdicts)
    if vouches:
        return True, reason
    return False, reason or "no suite run recorded for the branch in this clone's evidence store met its tip"


#: :func:`base_advance_transfer`'s decisions. Only ``granted`` grants.
TRANSFER_GRANTED = "granted"
#: The diagnosis matched (conditions 1 and 2) and no suite run met the tree.
TRANSFER_SUITE_STALE = "suite-stale"
#: The diagnosis did not match; ``kind`` says how (``absent``, ``unavailable``,
#: ``unknown``).
TRANSFER_DENIED = "denied"


def base_advance_transfer(
    project_dir: Path,
    facts: "list[dict]",
    base_tree: str,
    head_tree: str,
    diff_fn,
    verdict_fn,
    *,
    suite_tree: "str | None",
    suite_branch: "frozenset[str] | None" = None,
    branch_commits: "frozenset[str] | None" = None,
) -> dict:
    """Does the span ``base_tree`` → ``head_tree``, uncovered by composition,
    transfer across a base advance? The one decision function every reader of
    the transfer calls: the PR gate (:func:`_branch_coverage`), the Stop gate
    (:func:`_merge_base_verdict`), and the release's boundary-coverage op,
    which calls it only when it finds no grant either gate recorded for the
    merged span (:func:`recorded_transfer_grant`). A later re-decision can still
    differ from the gate's: its evidence is this clone's store, and grants and
    suite runs are clone-local.

    Conditions 1 and 2 are :func:`coverage.diagnose_base_advance_transfer`'s,
    read through :func:`coverage.classify_transfer`. Condition 3 is asked about
    ``suite_tree``, the tree the caller vouches for. A gate asks
    :func:`suite_vouches_for_tree` on behalf of its checkout (``None`` is the
    working tree, the Stop gate's target); ``suite_tree`` is keyword-only with
    no default for the reason that function states, that the callers do not
    agree on the tree. A reader asking about a merged branch also passes the
    branch's commits as ``suite_branch``, and condition 3 is then
    :func:`branch_run_vouching`, which never reads the caller's own record.

    Records nothing: a caller that is an authority records the grant
    (:func:`record_transfer_grant`), and advice does not. Returns ``decision``
    (``TRANSFER_GRANTED`` / ``TRANSFER_SUITE_STALE`` / ``TRANSFER_DENIED``),
    ``kind`` (the classification), ``transfer`` (the diagnosis, ``None`` when
    no prior span exists) and ``tests_reason`` (the suite's answer, ``None``
    when the diagnosis did not match).

    ``branch_commits`` is the branch's own commits
    (:func:`coverage.branch_commits`), which let the diagnosis find a review
    whose interval a base merge sits inside; ``None`` only narrows its search.
    """
    transfer = coverage.diagnose_base_advance_transfer(
        project_dir, facts, base_tree, head_tree, diff_fn, verdict_fn,
        branch_commits=branch_commits,
    )
    # Every transfer decision reads `coverage.classify_transfer`, so no reader
    # can read one status two ways; anything but `match` lands on the deny side.
    kind = coverage.classify_transfer(transfer)
    if kind != "match":
        return {"decision": TRANSFER_DENIED, "kind": kind, "transfer": transfer, "tests_reason": None}
    if suite_branch is not None and suite_tree is not None:
        tests_ok, tests_reason = branch_run_vouching(project_dir, suite_tree, suite_branch)
    else:
        tests_ok, tests_reason = suite_vouches_for_tree(project_dir, suite_tree)
    return {
        "decision": TRANSFER_GRANTED if tests_ok else TRANSFER_SUITE_STALE,
        "kind": kind,
        "transfer": transfer,
        "tests_reason": tests_reason,
    }


def _read_session_start(prawduct_dir: Path) -> str:
    """Content of the ``.session-start`` marker, or ``""`` when the marker is
    missing or unreadable. Used by the test-evidence freshness check
    (:func:`tests_are_current`), which compares ISO-8601 UTC strings
    against it."""
    try:
        return (prawduct_dir / ".session-start").read_text().strip()
    except OSError:
        return ""


def _validate_evidence_schema(evidence: dict) -> tuple[bool, str]:
    """Reject ``.test-evidence.json`` with missing or wrong-typed fields.

    Catches writer typos that would otherwise silently parse via ``.get()``.
    Examples this catches: ``ran_at`` instead of ``timestamp``; ``num_passed``
    instead of ``passed``; passed/failed/skipped emitted as strings.

    v1.4 F4a: the coverage-evidence fields (``verifier`` / ``tests_executed`` /
    ``changes_referenced`` / ``coverage_level``) are required on every record.
    The pre-v1.4 compat path — which accepted ``verifier``-less "legacy"
    evidence (historically called "fingerprint", a tree-hash mechanism removed
    pre-v1.4) — was dropped in M4 when the file-sync engine was retired: the
    plugin runtime always emits the full F4a shape, so there is no remaining
    writer that produces the legacy shape.

    Returns ``(True, "")`` on success, ``(False, reason)`` on failure. Missing
    fields are reported before wrong-typed fields, so a single fix-it pass
    addresses the highest-priority violations first.
    """
    required = {**_EVIDENCE_REQUIRED_FIELDS, **_EVIDENCE_COVERAGE_FIELDS}

    missing: list[str] = []
    wrong_type: list[str] = []
    for field, allowed_types in required.items():
        if field not in evidence:
            missing.append(field)
            continue
        value = evidence[field]
        # TST-1D5W: bool is a subclass of int, so a writer that emits
        # ``{"passed": true}`` would slip through ``isinstance(value, int)`` and
        # be silently read as the integer 1. Reject a bool wherever the field
        # does not explicitly allow it (none of the numeric fields do) — a JSON
        # boolean in a count/duration slot is always writer drift, not a real
        # test count.
        bool_in_int_slot = (
            isinstance(value, bool) and bool not in allowed_types
        )
        if bool_in_int_slot or not isinstance(value, allowed_types):
            wrong_type.append(
                f"{field} must be {' | '.join(t.__name__ for t in allowed_types)}, "
                f"got {type(value).__name__}"
            )
    for field, allowed_types in _EVIDENCE_OPTIONAL_FIELDS.items():
        if field in evidence and not isinstance(evidence[field], allowed_types):
            wrong_type.append(
                f"{field} must be {' | '.join(t.__name__ for t in allowed_types)}, "
                f"got {type(evidence[field]).__name__}"
            )

    if missing:
        return False, f"evidence missing required field(s): {', '.join(sorted(missing))}"
    if wrong_type:
        return False, f"evidence schema violation: {'; '.join(wrong_type)}"

    # Enum check for coverage_level — the field's type is already known good
    # (str) from the loop above; here we just refuse out-of-set values.
    level = evidence.get("coverage_level")
    if isinstance(level, str) and level not in _EVIDENCE_COVERAGE_LEVELS:
        allowed = ", ".join(sorted(_EVIDENCE_COVERAGE_LEVELS))
        return False, (
            f"evidence schema violation: coverage_level must be one of "
            f"{{{allowed}}}, got {level!r}"
        )

    # ``degraded`` carries its own reason — the field IS the flag, so a blank
    # one is the same defect an absent reason would be: a record that says the
    # run did not cover what it claims and cannot say how. Refused rather than
    # ignored, because a reader that skipped a blank flag would read the run as
    # clean, which is the exact outcome the field exists to prevent. Type is
    # already known good (str) — the wrong-type loop above returns first.
    degraded = evidence.get("degraded")
    if isinstance(degraded, str) and not degraded.strip():
        return False, (
            "evidence schema violation: degraded must carry a non-empty reason "
            "saying what the run did not cover (omit the field entirely for an "
            "ordinary run — its presence is the flag)"
        )

    return True, ""


def _read_gates_waived(prawduct_dir: Path) -> dict[str, str]:
    """Load .gates-waived JSON. Returns {} if missing or invalid.

    Format: {"critic": "reason", "reflection": "reason"}.
    Each present key signals "this gate does not apply to the current work."
    The agent writes this file when work is genuinely N/A for that gate
    (e.g., a docs-only refactor). The file
    is auto-deleted at session start so waivers never carry across sessions.
    """
    waiver_path = prawduct_dir / ".gates-waived"
    if not waiver_path.is_file():
        return {}
    try:
        data = json.loads(waiver_path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}
    if not isinstance(data, dict):
        return {}
    # A waiver requires a non-empty *string* reason. Empty strings, missing
    # reasons, and non-string values (booleans, numbers, nested objects) are
    # all rejected. The reason is required so reviewers can audit *why* the
    # gate was bypassed; an "implicit truthy" form would be a silent escape
    # hatch and exactly the kind of pattern the project's learnings warn
    # against.
    out: dict[str, str] = {}
    for key, val in data.items():
        if not isinstance(key, str):
            continue
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
    return out


def background_tasks_in_flight(event) -> tuple[bool, list[str]]:
    """Decide whether harness-tracked background work is still in flight, from
    the Stop event's ``background_tasks`` labels (``lib/host.read_event``;
    STH-3W7F).

    When a coordinating agent launches a background ``Workflow``/``Task`` and
    yields, the Stop hook fires while the diff is still being produced — the
    Critic/reflection gate would block on "files changed, no review yet" even
    though there is nothing to review yet AND the session cannot actually end
    (the harness re-wakes it when the job lands). This helper detects that state
    so the gate can DEFER (not skip) the block to a later Stop.

    Degradation ladder — the permissive direction (suppressing the block) is
    taken ONLY on a clearly-present, non-empty list; every uncertain case falls
    to the blocking default (fail-closed for a gate = keep blocking):

      - no ``background_tasks`` in the payload (older client, registry
        unreachable, no stdin), or not an event at all → ``(False, [])`` —
        behave exactly as without the signal.
      - present but labelling nothing (genuinely idle, or a malformed array
        with no usable entry) → ``(False, [])`` — block as today; never defer
        on garbage.
      - one or more labels → ``(True, [labels])`` — defer.

    The labels (``<type>:<name|id>``, see ``host.read_event``) feed the
    deferral note. No filtering by task type: a session with any live tracked
    task is "paused waiting" anyway, and the deferral re-arms every Stop, so
    over-deferral is cheap (the gate fires the instant the array empties).
    """
    labels = getattr(event, "background_tasks", None)
    if not labels:
        return False, []
    return True, list(labels)


#: The gates a ``RUNNING`` + ``DO NOT CLEAR`` turn defers — the SESSION-END gates,
#: keyed by their ``hooks/gates.json`` ids. Everything else a Stop can raise
#: (the learnings gates) is not about whether the session is
#: ending, so it keeps blocking on such a turn.
VERDICT_DEFERRED_GATES = frozenset({"reflection", "critic"})


def _last_message(event) -> str | None:
    """The Stop event's last assistant message, or ``None`` when it is not an
    event or the message is absent, non-string or blank."""
    message = getattr(event, "last_assistant_message", None)
    if not isinstance(message, str) or not message.strip():
        return None
    return message


def turn_declares_in_flight(event) -> tuple[bool, str | None]:
    """Decide whether the turn that just ended told the user NOT to end the
    session, from the Stop-hook ``last_assistant_message`` field.

    The Stop hook fires at every turn end, while the reflection and Critic
    gates are about session end. A turn whose close says ``RUNNING`` and
    ``DO NOT CLEAR`` is the agent's own statement that it is
    still working — a review in flight, a delegate the notes do not yet describe — so both
    gates DEFER to the next Stop. Both, by owner ruling: the label is a
    required, user-facing claim, so misusing it to dodge a gate is visible to
    the person it misleads. The deferral is stateless: the next
    turn that closes on anything else is a session end, and the gates fire.

    ``DO NOT CLEAR`` under ``YOUR TURN`` or ``COMPLETE`` does NOT defer. A turn
    that hands the session over is one the reader may clear, hours or days
    later, so it faces the session-end gates like any other. The Stop hook
    records, without refusing, ``COMPLETE`` with ``DO NOT CLEAR``, and
    ``YOUR TURN`` with it unless it observes work a clear would kill
    (:func:`turn_contradicts_its_verdict`). A pending question is never a
    reason not to clear — what it needs is written down.

    Reads the payload field only. Claude Code 2.1.282 carries
    ``last_assistant_message`` beside ``transcript_path``; the transcript is
    deliberately NOT parsed as a fallback, because an older client that lacks
    the field then behaves exactly as before this signal existed.

    Degradation ladder — the permissive direction is taken ONLY on a clearly
    present verdict and disposition; every uncertain case keeps blocking
    (authority fails closed):

      - non-dict input, field absent, non-string or blank → ``(False, None)``;
      - the message's close states no single verdict where the close puts it
        (``standing_block.clear_verdict`` returns ``None``: a label quoted
        mid-prose or inside the asks block, both labels, trailing text after
        the close other than the asks block it may end with) →
        ``(False, None)``;
      - the verdict is ``SAFE TO CLEAR`` → ``(False, None)``;
      - the verdict is ``DO NOT CLEAR`` but the close states no single
        disposition, or one other than ``RUNNING`` → ``(False, None)``;
      - ``RUNNING`` with ``DO NOT CLEAR`` → ``(True, "DO NOT CLEAR")``.
    """
    message = _last_message(event)
    if message is None:
        return False, None
    verdict = standing_block.clear_verdict(message)
    if (
        verdict == standing_block.DO_NOT_CLEAR
        and standing_block.disposition(message) == standing_block.RUNNING
    ):
        return True, verdict
    return False, None


def turn_contradicts_its_verdict(event) -> str | None:
    """The disposition a turn hands the session over with while also saying
    ``DO NOT CLEAR`` — ``YOUR TURN`` or ``COMPLETE`` — or ``None``.

    The reader of ``YOUR TURN`` / ``DO NOT CLEAR`` is told it is their move
    and that they must not end the session, and may sit on both for days. The
    pairing is true only while something a clear would kill is running; if
    nothing is, what only the conversation holds can be written down and the
    verdict is ``SAFE TO CLEAR``. This reads the message alone, so it returns
    ``YOUR TURN`` either way: the Stop hook lets that pair stand when it
    observes the work, and ``COMPLETE`` never. Only a clearly stated pair returns a label
    (``standing_block.contradiction``); a missing field or an ambiguous close
    returns ``None``, because the caller records it as a firing.
    """
    message = _last_message(event)
    if message is None:
        return None
    return standing_block.contradiction(message)


def turn_self_citation(event) -> "tuple[str, str] | None":
    """The phrase by which a turn closing ``SAFE TO CLEAR`` gives itself as the
    record, with the citation's kind beside it
    (``standing_block.self_citation_match``), or ``None``.

    ``SAFE TO CLEAR`` tells a reader who may return days later that a clear
    loses nothing. A reason that points at the turn ("the questions are in this
    message") points at what the clear deletes. The kind is what the
    ``clear-reason`` check records, since the phrase is the turn's own words.
    Same payload handling as :func:`turn_contradicts_its_verdict`: a missing
    field or an unclear close returns ``None``.
    """
    message = _last_message(event)
    if message is None:
        return None
    return standing_block.self_citation_match(message)


def turn_positional_pointer(event) -> "tuple[str, str] | None":
    """The phrase by which a turn's close points at its own content by
    position, under any disposition — "the one ask above is for you" — with
    the pointer's kind beside it (``standing_block.positional_pointer_match``),
    or ``None``.

    The reason owes the reader what the asks are, not where; with the asks
    after the close, an "above" points the wrong way. The kind is what the
    ``close-pointer`` check records, since the phrase is the turn's own words.
    Same payload handling as :func:`turn_self_citation`.
    """
    message = _last_message(event)
    if message is None:
        return None
    return standing_block.positional_pointer_match(message)


_CRITIC_MODE_CHUNK = "chunk (lighter pass, not ready for push)"
_CRITIC_MODE_FINAL = "final (full review, ready for push)"
_CRITIC_MODE_CUMULATIVE = "cumulative (bundle review, ready for merge)"
_CRITIC_MODE_VERIFY_RESOLUTIONS = (
    "verify-resolutions (delta review, prior findings only)"
)
_CRITIC_MODE_VALUES = frozenset({
    _CRITIC_MODE_CHUNK,
    _CRITIC_MODE_FINAL,
    _CRITIC_MODE_CUMULATIVE,
    _CRITIC_MODE_VERIFY_RESOLUTIONS,
})


def validate_critic_findings(findings_path: Path) -> bool:
    """Validate that critic findings JSON has required structure.

    Thin path wrapper over :func:`_validate_critic_findings_data` (the data
    form also validates ledger event payloads — review-proportionality
    ch.02, one schema for both homes of the same record). The file is read
    by the findings cache's one reader,
    ``critic_consolidate.read_findings_record``; anything but a record fails.
    """
    try:
        from . import critic_consolidate  # noqa: PLC0415 — lazy; it imports this module

        read = critic_consolidate.read_findings_record(findings_path)
        return read.record is not None and _validate_critic_findings_data(read.record)
    except Exception:  # prawduct:allow prawduct/broad-except -- validation must not crash gate check
        return False


def _validate_critic_findings_data(data) -> bool:
    """Validate a critic findings record (dict form).

    Requires: non-empty files_reviewed list, findings list where each entry
    has goal/severity/summary, and a non-empty summary string. The `mode`
    field is optional (legacy hooks pre-v1.3.13 omit it) but, when present,
    must be one of the verbose strings in ``_CRITIC_MODE_VALUES``. The bare
    short tokens (``"chunk"`` / ``"final"``) are rejected — those are the
    caller-side input form, not the persistence form.
    """
    try:
        if not isinstance(data, dict):
            return False
        # Must have a findings list
        findings = data.get("findings")
        if not isinstance(findings, list):
            return False
        # Must have non-empty files_reviewed
        files_reviewed = data.get("files_reviewed")
        if not isinstance(files_reviewed, list) or not files_reviewed:
            return False
        # Each finding must have goal, severity, and summary
        for finding in findings:
            if not isinstance(finding, dict):
                return False
            for field in ("goal", "severity", "summary"):
                val = finding.get(field)
                if not isinstance(val, str) or not val.strip():
                    return False
            # review-proportionality ch.02 — optional per-finding `files`
            # (which files the finding is about): finding-level attribution
            # so findings-density-by-path is computable without parsing
            # summary strings. When present: a list of non-empty strings.
            if "files" in finding:
                files = finding["files"]
                if not isinstance(files, list):
                    return False
                for f in files:
                    if not isinstance(f, str) or not f.strip():
                        return False
        # Must have a non-empty summary
        summary = data.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            return False
        # Mode field is optional (back-compat). If present, must be exactly one
        # of the verbose strings — bare tokens, unknown strings, and non-string
        # values are all rejected so writer drift surfaces here, not later.
        if "mode" in data:
            mode = data["mode"]
            if not isinstance(mode, str) or mode not in _CRITIC_MODE_VALUES:
                return False
        # v1.5 Chunk 01 — commit_reviewed / base_reviewed anchor the delta
        # computation for the verify-resolutions mode (Chunk 02). Optional
        # for back-compat with pre-v1.5 findings files (which simply cannot
        # serve as a verify-resolutions baseline). When present, must be a
        # NON-EMPTY string SHA or None — wrong types and empty strings are
        # writer drift (empty string would silently anchor at no commit,
        # breaking Chunk 02's delta computation), surfaced here.
        for sha_field in ("commit_reviewed", "base_reviewed"):
            if sha_field in data:
                val = data[sha_field]
                if val is None:
                    continue
                if not isinstance(val, str) or not val.strip():
                    return False
        # (The CRT-4J8W ``extends_cumulative`` chain anchor was retired with
        # the chain gate itself — kernel-v3 chunk 04: composition over store
        # facts replaced chain bookkeeping, and no writer emits the field.)
        # v1.5 Chunk 03 — mode_chosen_by records which rule fired in the
        # inference helper, or the literal "explicit-args" when the
        # builder overrode inference. Optional for back-compat. When
        # present, must be a non-empty string — empty strings and wrong
        # types are writer drift (the field's whole purpose is post-hoc
        # introspection of mode selection; empty defeats that).
        if "mode_chosen_by" in data:
            val = data["mode_chosen_by"]
            if not isinstance(val, str) or not val.strip():
                return False
        # review-proportionality ch.02 — optional record-level `model` (the
        # model id the reviewer actually ran as; reviewer-tiering telemetry).
        # Nullable like the sha fields; non-empty string when set.
        if "model" in data:
            val = data["model"]
            if val is not None and (not isinstance(val, str) or not val.strip()):
                return False
        return True
    except Exception:  # prawduct:allow prawduct/broad-except -- validation must not crash gate check
        return False


_SESSION_BASE_TREE_MARKER = ".session-base-tree"


def _read_session_base_tree(prawduct_dir: Path) -> str:
    """Content of the ``.session-base-tree`` marker (the ``HEAD^{tree}`` SHA
    ``cmd_clear`` recorded at session start), or ``""`` when missing or
    unreadable — the session gate then degrades to a HEAD-tree base (its
    jurisdiction shrinks to uncommitted work, exactly the v2 scope)."""
    try:
        return (prawduct_dir / _SESSION_BASE_TREE_MARKER).read_text().strip()
    except OSError:
        return ""


def _store_precheck(read: dict) -> "tuple[str, str] | None":
    """``None`` when a ``read_facts`` result is usable by a gate; else the
    ``(status, reason)`` the gate must fail closed on. A schema-ahead fact
    (written by a NEWER plugin) blocks with the exact remedy — this reader
    cannot know what it attests, and it may be the freshest review (C9
    tier 3: never silently drop, never pass)."""
    if read.get("status") == "error":
        return "error", str(read.get("reason", "evidence store unreadable"))
    ahead = read.get("schema_ahead") or []
    if ahead:
        schemas = sorted({a.get("schema") for a in ahead if a.get("schema")})
        return "schema-ahead", (
            f"{len(ahead)} evidence fact(s) carry schema "
            f"{'/'.join(str(s) for s in schemas)}, newer than this plugin "
            "understands — written by a newer prawduct. Update the plugin "
            "(/reload-plugins or restart Claude Code), then re-run the gate."
        )
    return None


def _session_untracked_paths(
    project_dir: Path, status_output: "str | None" = None
) -> list[str]:
    """Paths this session left UNTRACKED — the porcelain ``??`` lines that are
    new since the session baseline.

    ``git diff <base-tree>`` cannot see them: an untracked file is in no tree,
    so a session whose only work is a brand-new module reads as an empty span
    without this. The baseline subtraction is not re-derived here — membership
    is tested against :func:`gitstate._get_session_changed_files`, which owns
    the "new since session start" rule, so a pre-existing untracked file stays
    pre-existing dirt under both spans rather than under only one of them.

    Git reports an untracked DIRECTORY as one entry with a trailing slash
    (``newdir/``) rather than its contents; that entry is carried through
    unchanged, exactly as the porcelain span carries it today.
    """
    current = (
        status_output
        if status_output is not None
        else gitstate.git_status_output(project_dir)
    )
    if current is None:
        return []
    session_new = set(gitstate._get_session_changed_files(project_dir, current))
    paths: list[str] = []
    for line in current.split("\n"):
        if not line.startswith("??"):
            continue
        parsed = gitstate.parse_porcelain_line(line)
        if parsed and parsed[2] in session_new:
            paths.append(parsed[2])
    return paths


def session_work_span(
    project_dir: Path,
    status_output: "str | None" = None,
    transcript_path: "str | None" = None,
) -> dict:
    """What this session CHANGED, committed work included.

    ``{"changed": [non-metadata paths], "judgeable": bool, "source": str,
    "dropped": [{"sha", "paths", "why"}]}``.

    The span is the ``.session-base-tree`` marker (the ``HEAD^{tree}`` recorded
    at session start) against the WORKING TREE, so a session that commits its
    work is still holding that work — which the porcelain span, empty the
    moment you commit, is not. Paths that differ only because a pull, merge,
    branch switch or reset brought in history the session did not write, or
    because another session in the same checkout committed while this one had
    no tool call or ``!`` command running, in a commit touching no file this
    session wrote, are dropped (:func:`_session_authored_paths`; the second
    needs ``transcript_path``, the Stop payload's, and without it those commits
    count), so the span holds what the session AUTHORED, never more than the
    base-tree diff. ``judgeable`` is
    ``coverage_algebra.judgeable_files`` over the non-metadata paths: the one
    judgeability predicate, never a second copy of it.

    ``source`` says which span answered, and it is part of the contract rather
    than debug colour — a caller that blocks on this owes the operator the
    difference between "nothing changed" and "this reader could not tell".
    ``"base-tree"`` is the real answer; ``"porcelain"`` is the degraded one,
    returned whenever the marker is missing, malformed, or git will not diff
    it. Degrading to porcelain SHRINKS this predicate's jurisdiction to
    uncommitted work — it never widens it — which is the direction authority
    must fail in.

    ``dropped`` is the trace of the second kind of drop: each commit left out as
    another session's, with its paths and why, so a wrong drop can be seen
    rather than read as "this session changed nothing". It is empty whenever no
    commit was dropped, including on every degraded span.

    **Cost bound: one ``git status`` and one ``git diff`` when nothing changed,
    one ``rev-parse`` more when HEAD's tree has not moved, and a reflog read,
    one ``log``, one batched ``diff-tree`` and one ``git diff`` beyond that only
    when it has; never a temp-index capture.** A ``transcript_path`` adds, when
    HEAD's tree has moved, one listing of the transcript folder; and only when
    another session wrote beside this one, a read of the bytes this session's
    transcript gained since the previous Stop (the whole transcript at the
    first, through the ``.prawduct/.session-activity.json`` cache that
    ``host.session_tool_activity`` describes) and one batched ``diff-tree`` per
    kind of commit made while this session was idle, plus one ``lstat`` per
    file of those commits that no Edit-family call named. This runs on every Stop, which is every turn.
    ``evidence.capture_tree`` — which writes an index file and walks the whole
    tree — is deliberately not used: it belongs to the review data plane, whose
    callers run once per review rather than once per turn. ``status_output`` is
    the porcelain snapshot ``cmd_stop`` already holds; pass it and the
    ``git status`` is free too, leaving exactly the one ``git diff``. The
    snapshot is taken ONCE here and threaded into both readers below, because
    each of them would otherwise spawn its own.

    Never raises: every failure it can reach is a returned degraded span.
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    snapshot = (
        status_output
        if status_output is not None
        else gitstate.git_status_output(project_dir)
    )
    porcelain = [
        f
        for f in gitstate._get_session_changed_files(project_dir, snapshot)
        if not gitstate._is_metadata_path(f)
    ]

    def _span(changed: list[str], source: str, dropped: "list[dict] | None" = None) -> dict:
        return {
            "changed": changed,
            "judgeable": bool(coverage_algebra.judgeable_files(changed)),
            "source": source,
            "dropped": dropped or [],
        }

    base = _read_session_base_tree(prawduct_dir)
    if not base or not gitstate.is_object_id(base):
        return _span(porcelain, "porcelain")
    # `-z` for the same reason `evidence.tree_diff` uses it: `--name-only`
    # honours `core.quotepath`, so a non-ASCII filename comes back C-quoted and
    # would be classified on a spelling that is not the path.
    rc, out, _err = evidence.run_git(project_dir, "diff", "--name-only", "-z", base, strip=False)
    if rc != 0:
        return _span(porcelain, "porcelain")
    changed = [p for p in out.split("\0") if p]
    untracked = _session_untracked_paths(project_dir, snapshot)
    changed += [p for p in untracked if p not in changed]
    changed = [f for f in changed if not gitstate._is_metadata_path(f)]
    dropped: list[dict] = []
    authored = (
        _session_authored_paths(
            project_dir, prawduct_dir, base, untracked,
            transcript_path=transcript_path, dropped=dropped,
        )
        if changed
        else None
    )
    if authored is not None:
        changed = [p for p in changed if p in authored]
    return _span(changed, "base-tree", dropped)


# HEAD reflog subjects, classified by whether the move carries work this
# session wrote. A pick-type rebase step replays a commit onto a new base, so
# its diff is the commit's own change; the rebase's start/finish only move HEAD
# onto someone else's history. `pull --rebase` logs the same steps under its
# own prefix.
_REBASE_STEP = re.compile(r"^(?:pull --rebase|rebase(?: -i)?) \((\w+)\)")
_REBASE_IMPORTED_STEPS = frozenset({"start", "finish", "abort"})
_AUTHORED_SUBJECTS = (
    "commit:", "commit (amend):", "commit (initial):", "commit (cherry-pick):",
    "cherry-pick:", "revert:",
)
_IMPORTED_SUBJECTS = ("checkout:", "pull:", "pull ", "merge ", "reset:")


def _classify_reflog_subject(subject: str) -> "str | None":
    """``"authored"``, ``"merge-commit"``, ``"imported"``, or ``None`` for a
    subject this reader does not recognise — which makes the caller give up on
    authorship rather than guess, because git's wording is not a contract."""
    step = _REBASE_STEP.match(subject)
    if step:
        return "imported" if step.group(1) in _REBASE_IMPORTED_STEPS else "authored"
    if subject.startswith("commit (merge):"):
        return "merge-commit"
    if subject.startswith(_AUTHORED_SUBJECTS):
        return "authored"
    if subject.startswith(_IMPORTED_SUBJECTS):
        return "imported"
    return None


def _session_started_epoch(prawduct_dir: Path) -> "tuple[str, int] | None":
    """The ``.session-start`` stamp and its epoch seconds, or ``None`` when the
    marker is missing or not the ``YYYY-MM-DDTHH:MM:SSZ`` stamp ``cmd_clear``
    writes."""
    stamp = _read_session_start(prawduct_dir)
    try:
        when = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return stamp, int(when.timestamp())


#: The parsed-transcript cache under `.prawduct/` (``host.session_tool_activity``'s
#: ``cache_path``): gitignored, per clone, keyed inside by transcript path, so a
#: sibling session in the same checkout keeps its own entry.
SESSION_ACTIVITY_FILE = ".session-activity.json"


def _other_session_activity(
    transcript_path: "str | None", started_at: int, prawduct_dir: Path
) -> "host.ToolActivity | None":
    """This session's own activity, when another session may have committed
    beside it, or ``None`` when nothing can be told.

    Two pieces of positive evidence are both required. Another session's
    transcript was written in this checkout since this session started
    (``host.other_session_wrote_since``), and this session's own transcript
    was read in full (``host.session_tool_activity``, through the
    :data:`SESSION_ACTIVITY_FILE` cache, so each Stop parses only what the
    transcript gained since the last). Everything short of that keeps every
    commit this session's.
    """
    if not transcript_path:
        return None
    if not host.other_session_wrote_since(transcript_path, started_at):
        return None
    return host.session_tool_activity(
        transcript_path, cache_path=str(prawduct_dir / SESSION_ACTIVITY_FILE)
    )


def _checkout_paths(project_dir: Path, named: "frozenset[str]") -> "set[str]":
    """The paths in ``named`` that are files of this checkout, relative to it
    as git names them. Both sides are resolved, because one directory can be
    reached by two spellings (``/tmp`` and ``/private/tmp`` on macOS). A
    relative path is kept as it is: no tool names one, and if one did, reading
    it as a checkout path can only keep a commit."""
    try:
        root = Path(project_dir).resolve()
    except (OSError, RuntimeError):
        return set(named)
    paths: set[str] = set()
    for name in named:
        if not Path(name).is_absolute():
            paths.add(name)
            continue
        try:
            paths.add(Path(name).resolve().relative_to(root).as_posix())
        except ValueError:  # outside this checkout
            continue
        except (OSError, RuntimeError):  # unresolvable: keep the literal spelling
            paths.add(name)
    return paths


def _paths_per_commit(
    project_dir: Path, shas: "list[str]", flags: "tuple[str, ...]"
) -> "dict[str, list[str]] | None":
    """Each commit's changed paths from one batched ``diff-tree``, or ``None``
    when git fails or answers in a shape this reader does not follow. A commit
    that changed nothing is listed with no paths."""
    if not shas:
        return {}
    rc, out, _err = evidence.run_git(
        project_dir, "diff-tree", "--stdin", "--name-only", "-z", *flags,
        input="\n".join(shas) + "\n",
        strip=False,
    )
    if rc != 0:
        return None
    wanted = set(shas)
    per_commit: dict[str, list[str]] = {sha: [] for sha in shas}
    current: "str | None" = None
    for token in out.split("\0"):
        if not token:
            continue
        if token in wanted:
            current = token
        elif current is None:
            return None
        else:
            per_commit[current].append(token)
    return per_commit


def _written_moments(project_dir: Path, path: str) -> "tuple[float, ...]":
    """When the checkout's file at ``path`` (as git names it) was last written:
    its modification time, and on POSIX its inode change time too, which a
    rename (``mv``, ``git mv``) or ``cp -p`` moves while keeping the
    modification time. Empty when there is no such file — a deletion leaves
    nothing to read. Windows' ``st_ctime`` is the creation time and is not
    read."""
    try:
        st = os.lstat(Path(project_dir) / path)
    except (OSError, ValueError):
        return ()
    return (st.st_mtime,) if os.name == "nt" else (st.st_mtime, st.st_ctime)


def _drop_other_sessions_commits(
    project_dir: Path,
    activity: "host.ToolActivity",
    commits: "list[tuple[str, int]]",
    merges: "list[tuple[str, int]]",
    dropped: "list[dict] | None",
) -> "tuple[list[tuple[str, int]], list[tuple[str, int]]]":
    """``commits`` and ``merges`` less those another session made.

    A commit is dropped only when all three hold: the transcript covers the
    moment it was made, no tool call or ``!`` command of this session was
    running then, and this session wrote none of its files. The first two say
    who RAN ``git commit``; the gates ask who AUTHORED the change, and a user
    who commits the session's work from a terminal between turns runs it with
    no call open.

    This session wrote a file when its Edit-family calls named it, or when the
    file in the checkout was last written (:func:`_written_moments`) while one
    of its tool calls or ``!`` commands was running, BEFORE the commit was
    made. The second reads a write made by any means — Bash (``sed -i``, a
    heredoc, codegen), a delegate subagent working inside the call that ran
    it, a background command — and it is the same test the commit's own moment
    gets, applied to the moment its file was written.

    The write must precede the commit because the time read is the file's
    LAST write, and a write after a commit cannot be what the commit recorded:
    this session checking out, stash-popping, formatting or copying over the
    other session's committed file later would otherwise claim that session's
    commit, which is #1071's error. Both times are this machine's clock — git
    stamps the commit (``when``, whole seconds, truncated) and the kernel the
    file — so the comparison takes no slack beyond that truncation. It needs
    none in practice either: a commit dropped here was made outside every
    call's slack, so a write inside a call is wholly before it or wholly after.

    What this cannot read is a write overwritten since — by anyone, including a
    later rewrite of the same bytes by this session — or a deleted file: those
    commits are judged on the other two tests alone. That keeps #1071's
    protection for a session that ran nothing while the other one wrote and
    committed; a write at a moment both sessions were acting cannot be told
    apart, and like a commit made then, it stays counted.

    Every dropped commit is appended to ``dropped`` with its paths and why, so
    a wrong drop can be seen. When a commit's paths cannot be listed nothing is
    dropped.
    """
    edited = _checkout_paths(project_dir, activity.edited_paths)
    # Each file's write moments that fell inside one of this session's calls,
    # read once however many commits name the file; which of them a commit can
    # claim depends on the commit's own time, so that test is per commit.
    acting_writes: dict[str, tuple[float, ...]] = {}

    def _written_while_acting(path: str, committed_at: int) -> bool:
        if path not in acting_writes:
            acting_writes[path] = tuple(
                moment for moment in _written_moments(project_dir, path)
                if activity.acting_at(moment) is True
            )
        # `committed_at` is whole seconds, truncated: a write in its second
        # can still precede the commit.
        return any(moment < committed_at + 1 for moment in acting_writes[path])

    kept_commits = list(commits)
    kept_merges = list(merges)
    found: dict[str, dict] = {}
    for moves, flags in ((kept_commits, ("-r", "--root")), (kept_merges, ("--cc",))):
        idle = [(sha, when) for sha, when in moves if activity.acting_at(when) is False]
        if not idle:
            continue
        per_commit = _paths_per_commit(
            project_dir, list(dict.fromkeys(sha for sha, _when in idle)), flags
        )
        if per_commit is None:
            continue
        for sha, when in idle:
            paths = per_commit.get(sha, [])
            if edited.intersection(paths) or any(_written_while_acting(p, when) for p in paths):
                continue
            moves.remove((sha, when))
            found.setdefault(sha, {
                "sha": sha,
                "paths": paths,
                "why": (
                    f"made at {datetime.fromtimestamp(when, timezone.utc):%Y-%m-%dT%H:%M:%SZ}"
                    " while another session was writing in this checkout, with no tool"
                    " call or ! command of this session running, and touching no file"
                    " this session wrote before it"
                ),
            })
    # A sha this session's reflog and its log both list is dropped only when
    # every listing of it was.
    still_counted = {sha for sha, _when in kept_commits + kept_merges}
    if dropped is not None:
        dropped.extend(d for sha, d in found.items() if sha not in still_counted)
    return kept_commits, kept_merges


#: The Stop check id a commit left out of the span as another session's is
#: recorded under (``evidence.append_stop_observation``), and the one reason it
#: records: made while this session ran nothing, touching no file it wrote
#: before it.
DROPPED_COMMIT_CHECK = "other-session-commit"
DROPPED_COMMIT_REASON = "idle-and-unwritten"


def record_dropped_commits(
    project_dir: Path, dropped: "list[dict]", *, session: "str | None"
) -> "list[str]":
    """Record each commit :func:`session_work_span` left out as another
    session's (its ``dropped``) as a stop observation, so a wrong drop is a
    query (``prawduct-hook stats``, ``evidence list --kind guard-refusal``)
    rather than a stderr line at exit 0 that nobody reads.

    One fact per commit per session: the same commit is left out at every Stop
    while it stays in the span, so the record is deduped on ``session`` and the
    sha. ``session`` is the Stop payload's ``transcript_path``, the one
    identity that is this session's alone. The ``.session-start`` stamp is not:
    every session in a checkout writes the same marker, and only a session
    sharing its checkout drops a commit, so a key built on it let a second
    session's drop of the same commit dedupe away. No drop is made
    without a transcript, so ``session`` is always there in practice; when it
    is not, nothing is recorded and a note says so — an unkeyed record would
    count the commit again at every Stop, and a shared key would undercount.

    The store is read once for every commit's dedupe probe (the appender's
    ``known_facts``), not once per commit: this runs at every Stop while a
    dropped commit stays in the span. The record carries the sha and how many
    files the commit touched, never their names. Returns one line per record
    that did not land, for the caller to show; a record is advice, so nothing
    raises.
    """
    if not dropped:
        return []
    if not (isinstance(session, str) and session.strip()):
        return [
            f"NOTE: the {DROPPED_COMMIT_CHECK} observation for {str(d.get('sha'))[:12]} was not "
            "recorded (no session identity to record it once under) — `prawduct-hook stats` "
            "will undercount it"
            for d in dropped
        ]
    try:
        read = evidence.read_facts(project_dir)
        # An error read carries no facts; `[]` would be a valid known set, so
        # the dedupe probe would answer "absent" and re-append at every Stop.
        known = read.get("facts") if read.get("status") != "error" else None
    except Exception:  # prawduct:allow prawduct/broad-except -- an observation is advice; each append below probes the store itself instead
        known = None
    notes: list[str] = []
    for d in dropped:
        sha = d.get("sha")
        try:
            result = evidence.append_stop_observation(
                project_dir,
                DROPPED_COMMIT_CHECK,
                reason=DROPPED_COMMIT_REASON,
                observed={"commit": sha, "files": len(d.get("paths") or [])},
                dedupe_key=f"{session}\0{sha}",
                known_facts=known,
            )
        except Exception as exc:  # prawduct:allow prawduct/broad-except -- an observation is advice; an escape would end the Stop with a crash
            result = {"status": "error", "reason": f"{type(exc).__name__}: {exc}"}
        if result.get("status") not in ("appended", "duplicate"):
            notes.append(
                f"NOTE: the {DROPPED_COMMIT_CHECK} observation for {str(sha)[:12]} was not "
                f"recorded ({result.get('reason', 'unknown')}) — `prawduct-hook stats` "
                "will undercount it"
            )
        elif result.get("refused_fields"):
            notes.append(
                f"NOTE: the {DROPPED_COMMIT_CHECK} observation for {str(sha)[:12]} was "
                f"recorded without its {', '.join(sorted(result['refused_fields']))}"
            )
    return notes


def _session_authored_paths(
    project_dir: Path,
    prawduct_dir: Path,
    base: str,
    untracked: "list[str]",
    why: "list[str] | None" = None,
    transcript_path: "str | None" = None,
    dropped: "list[dict] | None" = None,
) -> "set[str] | None":
    """The paths this session wrote, or ``None`` when that cannot be told —
    the caller then keeps the whole base-tree span.

    A pull, merge, branch switch or reset moves HEAD onto history, and the
    base-tree diff cannot tell those files from the session's own. What it
    brought in that is OLDER than the session cannot be the session's work;
    what is newer may be — a delegate's branch merged back is exactly that — so
    it counts. The session's work is therefore: commits HEAD reaches that were
    made since the session started; the commits its own reflog records it
    making, even ones HEAD has since moved away from; the paths a merge it
    concluded by hand resolved; and whatever the working tree holds against
    HEAD now.

    A second session working in the same checkout moves the same HEAD, so its
    commits look like this session's in both the reflog and the log. Given
    ``transcript_path`` (the Stop payload's), a commit or merge is dropped
    when another session was writing beside this one, this session had no tool
    call or ``!`` command running when it was made, and it touches no file this
    session wrote — named in an Edit-family call, or last written while one of
    its calls or ``!`` commands ran and before the commit was made
    (:func:`_drop_other_sessions_commits`).
    Without that evidence every commit above still counts. Each dropped commit
    is appended to ``dropped``, when a list is passed, as ``{sha, paths, why}``
    — only when this returns a set, since a ``None`` drops nothing.

    The walk is bounded by ``.session-start`` and must reach an entry older than
    it, or the reflog does not cover the session and cannot vouch for it. Every
    failure, and any subject the classifier does not recognise, returns
    ``None``: authorship narrows the span only on a reflog it fully read, so a
    gate loses a false fire and never a real one.

    ``why``, when a list is passed, receives one line saying why authorship
    could not be told, so a caller that declines on ``None`` can say why it
    did. Nothing is appended when HEAD's tree has not moved since session start:
    that is not a failure, only a session no sync touched. Callers that pass no
    list get exactly the ``None`` they always did.

    Cost: one ``rev-parse`` when HEAD's tree has not moved since session start
    — the common case, which returns at once — else a reflog read, one ``log``,
    a batched ``diff-tree`` per kind of commit the session made, and one
    ``diff``. A ``transcript_path`` adds one listing of the transcript folder;
    when another session wrote beside this one, a read of the bytes this
    session's transcript gained since the previous read (the whole transcript
    the first time; see ``host.session_tool_activity``), and one batched
    ``diff-tree`` per kind of commit made while this session was idle, plus
    one ``lstat`` per file of those commits that no Edit-family call named.
    """
    def _cannot_tell(reason: str) -> None:
        if why is not None:
            why.append(reason)
        return None

    rc, head_tree, _err = evidence.run_git(project_dir, "rev-parse", "HEAD^{tree}")
    if rc != 0:
        return _cannot_tell("HEAD's tree could not be read")
    if head_tree == base:
        return None
    started = _session_started_epoch(prawduct_dir)
    if started is None:
        return _cannot_tell("no readable .session-start stamp to bound the reflog walk")
    started_at = started[1]
    rc, out, _err = evidence.run_git(
        project_dir, "reflog", "show", "--date=unix", "--format=%H%x00%gd%x00%gs", "HEAD"
    )
    if rc != 0:
        return _cannot_tell("the HEAD reflog could not be read")
    # (sha, epoch) pairs: when HEAD moved, for a reflog entry; when it was
    # committed, for a commit HEAD reaches.
    commits: list[tuple[str, int]] = []
    merges: list[tuple[str, int]] = []
    reached_start = False
    for line in out.splitlines():
        sha, selector, subject = (line.split("\0") + ["", ""])[:3]
        moved_at = re.search(r"@\{(\d+)\}$", selector)
        if not moved_at:
            return _cannot_tell("a HEAD reflog entry carries no timestamp")
        if int(moved_at.group(1)) < started_at:
            reached_start = True
            break
        kind = _classify_reflog_subject(subject)
        if kind is None:
            shown = subject if len(subject) <= 60 else subject[:57] + "..."
            return _cannot_tell(
                f"a HEAD reflog subject this reader does not recognise ({shown!r})"
            )
        if kind == "authored":
            commits.append((sha, int(moved_at.group(1))))
        elif kind == "merge-commit":
            merges.append((sha, int(moved_at.group(1))))
    if not reached_start:
        return _cannot_tell("the HEAD reflog does not reach back to the session start")
    authored: set[str] = set(untracked)
    listed = evidence.commits_since(project_dir, started_at, no_merges=True)
    if listed is None:
        return _cannot_tell("the session's commits could not be listed")
    for sha, _abbrev, committed_at, _subject in listed:
        if not gitstate.is_object_id(sha):
            return _cannot_tell("the session's commits could not be listed")
        commits.append((sha, committed_at))
    found_dropped: list[dict] = []
    activity = _other_session_activity(transcript_path, started_at, prawduct_dir)
    if activity is not None:
        commits, merges = _drop_other_sessions_commits(
            project_dir, activity, commits, merges, found_dropped
        )
    for moves, flags in ((commits, ("-r", "--root")), (merges, ("--cc",))):
        shas = list(dict.fromkeys(sha for sha, _when in moves))
        if not shas:
            continue
        rc, out, _err = evidence.run_git(
            project_dir, "diff-tree", "--stdin", "--no-commit-id", "--name-only", "-z",
            *flags, input="\n".join(shas) + "\n",
            strip=False,
        )
        if rc != 0:
            return _cannot_tell("the session's commits could not be diffed")
        authored.update(p for p in out.split("\0") if p)
    rc, out, _err = evidence.run_git(project_dir, "diff", "--name-only", "-z", "HEAD", strip=False)
    if rc != 0:
        return _cannot_tell("the working tree could not be diffed against HEAD")
    authored.update(p for p in out.split("\0") if p)
    if dropped is not None:
        dropped.extend(found_dropped)
    return authored


#: The two lines a reflection must carry, and the words the blocker uses for
#: each. A reflection is graded on SHAPE because length graded nothing: the
#: floor it replaces passed any fifty characters, so "did the chunk, tests
#: green" scored the same as a reflection that found a root cause.
#:
#: Substring tests, case-insensitive, anywhere in the text — deliberately the
#: weakest check that can tell the two shapes apart. Anything stronger is
#: prose-parsing, which `docs/norms.md` § Deliberate Non-Design forbids, and
#: which would grade an agent's phrasing rather than whether it did the work.
_REFLECTION_EXPECTED_VS_ACTUAL = (
    'what you expected vs. what actually happened (the words "expected" and '
    '"actual")'
)
_REFLECTION_ROOT_CAUSE = (
    'the root cause when something went wrong, or "no defect" when nothing did'
)
_REFLECTION_CAUSE_TOKENS = ("root cause", "root-cause", "no defect")


def reflection_shape(text: str) -> "tuple[bool, list[str]]":
    """``(ok, missing)`` for a session reflection's SHAPE.

    ``ok`` when the text names both what was expected and what was actual, AND
    either a root cause or its explicit absence. ``missing`` names each absent
    line in the wording the reflection blocker prints, so the operator reads
    one phrasing wherever they meet it rather than two that drifted.

    Never raises: a non-string (a caller that read nothing) is treated as empty
    text, which is the maximally-missing answer and the one that blocks.
    """
    lowered = (text or "").lower() if isinstance(text, str) else ""
    missing: list[str] = []
    if "expected" not in lowered or "actual" not in lowered:
        missing.append(_REFLECTION_EXPECTED_VS_ACTUAL)
    if not any(token in lowered for token in _REFLECTION_CAUSE_TOKENS):
        missing.append(_REFLECTION_ROOT_CAUSE)
    return not missing, missing


def _cached_diff_fn(project_dir: Path):
    """A ``coverage_algebra.DiffFn`` that memoizes ``evidence.tree_diff`` per
    gate invocation.

    Free-edge *connectivity* does not come from here — every call site that
    searches the evidence graph pairs this with :func:`_tree_key_fn`, so the
    search groups trees by key; the uncovered-cause explanation takes this
    alone because it only lists the files of named intervals and searches
    nothing. What reaches this function is every caller that needs a pair's
    actual file list within one gate call, and the memo is what keeps a pair asked by more
    than one of them — or by more than one pass (clean edges, all edges, the
    merge-base fallback) — to one ``git diff``. Removing it makes those callers
    pay their diffs again on every uncovered gate. Cache scope is
    one verdict call, so staleness cannot leak across gates (same one-capture
    discipline as STH-6Q9D)."""
    cache: dict[tuple[str, str], "list[str] | None"] = {}

    def diff_fn(a: str, b: str) -> "list[str] | None":
        key = (a, b)
        if key not in cache:
            cache[key] = evidence.tree_diff(project_dir, a, b)
        return cache[key]

    return diff_fn


def _tree_key_fn(project_dir: Path):
    """A ``coverage_algebra.KeyFn``: a tree's digest over its JUDGEABLE
    content, so free-edge connectivity costs one ``git ls-tree`` per tree
    instead of one ``git diff`` per pair.

    Memoising the pairwise probe was not enough — the *pair count* is the
    problem, not repeat pairs. Measured on this repo's store (672 facts, 293
    trees) the pairwise form issued 5,597 ``git diff`` subprocesses and spent
    316 s of a 318 s verdict inside them; the store is append-only and shared
    by every worktree of the clone, so that degrades monotonically. Keying
    each tree once is linear in trees and asks the same question.

    Linear is still the whole store on every gate call, and the store only
    grows, so a computed key is also kept across processes
    (:mod:`tree_key_memo`): each tree costs one ``git ls-tree`` per clone and
    code identity, and trees git no longer holds are answered together by
    ``prime`` rather than one failed call apiece.

    ``None`` when the tree cannot be read, which denies a free edge rather
    than granting one — the fast path fails in the same direction as the slow
    one, because this gate is authority and authority fails closed. A ``None``
    is never persisted, so an unreadable tree is asked again next time.
    """
    cache: dict[str, "str | None"] = {}
    memo = tree_key_memo.for_project(project_dir)

    def key_fn(tree: str) -> "str | None":
        if tree not in cache:
            remembered = memo.get(tree)
            if remembered is not None:
                cache[tree] = remembered
                return remembered
            entries = evidence.tree_entries(project_dir, tree)
            if entries is None:
                cache[tree] = None
            else:
                cache[tree] = tree_key_memo.judgeable_key(entries)
                memo.put(tree, cache[tree])
        return cache[tree]

    def prime(trees) -> None:
        """Answer every tree the memo lacks whose object git no longer holds,
        in one call, before they are keyed one by one. Such a tree is never
        remembered, so it would otherwise cost a failed ``git ls-tree`` on
        every hook. When git cannot answer, nothing is primed and each tree
        is asked the slow way."""
        unknown = []
        for tree in trees:
            if tree in cache:
                continue
            remembered = memo.get(tree)
            if remembered is not None:
                cache[tree] = remembered
            else:
                unknown.append(tree)
        if not unknown:
            return
        missing = evidence.missing_objects(project_dir, unknown)
        for tree in missing or ():
            cache[tree] = None

    key_fn.prime = prime
    return key_fn


#: Grouping key for the base-advance transfer's yield records. Both review
#: gates emit under this one name, because the question the records answer —
#: "did the transfer ever fire, and did it ever pass something that turned out
#: to need a review?" — is about the control, not about which gate observed it.
_TRANSFER_GUARD = evidence.TRANSFER_GRANT_GUARD


def record_transfer_grant(
    project_dir: Path,
    facts: list[dict],
    transfer: dict,
    base_tree: str,
    target_tree: str,
    gate: str,
) -> dict:
    """Emit the base-advance transfer's yield signal. One call per grant, at
    both gates.

    The transfer's justification is a measurement — a review round costs 4-10
    minutes and the transfer removes one whenever a branch syncs a base it does
    not collide with — and this repo's standing norm is that *a control names
    the yield it expects AND emits that yield observably*, retroactively. The
    sibling control in this subsystem (``critic_consolidate.begin_review``'s
    free-interval refusal) satisfies it through the same sink; without a record
    here, nobody can count the transfer's firings, and a yield claim nothing can
    falsify is not a yield claim.

    **The id is a function of the span, and of nothing else.** The gate is
    polled — several times a session on an unchanged repo — so a record per
    *poll* would count polls, not grants. Keying on ``(base_tree, target_tree,
    prior_base, prior_head)`` makes the second and later observations of one
    grant append nothing at all. (A grant is a ``guard-refusal`` fact, which
    ``verdict_cache``'s key leaves out, so even the first append does not cold-
    start the memo.)

    ``gate`` therefore rides in the BODY and not in the key, which is a
    deliberate undercount rather than an oversight. The two gates ask about
    different spans (the PR gate targets HEAD's tree, the Stop gate the working
    tree), so they usually key apart on their own; when they coincide — a clean
    tree at session end — they describe ONE base sync that would have been paid
    off by ONE cumulative review, and counting it twice would inflate the yield
    of the control the record exists to audit. ``count_branch_rounds`` states
    the same preference for the same reason: undercounting says "at least this
    many", overcounting says something false.

    Fail-soft and never silent, exactly like its sibling: the transfer is
    correct whether or not the record lands, so a store failure must not turn a
    granted pass into a gate failure — but it is attributed on stderr, because a
    firing that vanishes leaves the yield query reading a lower bound it does
    not announce. Returns the sink's result so a caller (and a test) can see
    which of appended / duplicate / error happened.
    """
    prior_base, prior_head = transfer.get("prior_base", ""), transfer.get("prior_head", "")
    recorded = evidence.append_guard_refusal(
        project_dir,
        _TRANSFER_GUARD,
        {
            # Nested for the reason the sibling nests its own: a top-level
            # base_tree/head_tree pair is the shape a coverage EDGE has, and no
            # reader walking bodies for edges may mistake a transfer record for
            # one. (``coverage_algebra`` reads ``kind == "review"`` only, so this
            # is belt-and-braces on a property that already holds.)
            "interval": {"base_tree": base_tree, "head_tree": target_tree},
            "prior_interval": {"base_tree": prior_base, "head_tree": prior_head},
            "gate": gate,
            "prior_fact_id": transfer.get("prior_fact_id"),
            "prior_reviews": transfer.get("prior_reviews"),
            "files": list(transfer.get("files") or []),
            "surplus_files": list(transfer.get("surplus_files") or []),
            "advance_files": transfer.get("advance_files"),
        },
        dedupe_key="\0".join((base_tree, target_tree, prior_base, prior_head)),
        known_facts=facts,
    )
    if recorded.get("status") not in ("appended", "duplicate"):
        print(
            f"{gate}: the base-advance transfer is correct but its firing was NOT "
            f"recorded ({recorded.get('reason', 'unknown')}) — this grant is missing "
            f"from `prawduct-hook evidence list --kind guard-refusal`, so read that "
            f"query as a lower bound.",
            file=sys.stderr,
        )
    return recorded


#: The gates that record a base-advance transfer grant (:func:`record_transfer_grant`).
_PR_GATE = "check-cumulative-critic"
_STOP_GATE = "session-review-verdict"
#: Whose recorded grant decides a merge's transfer at the release: either gate's,
#: for exactly the merged span. Both decide by :func:`base_advance_transfer` and
#: ask the suite about the span's head tree (the Stop gate's working tree is that
#: tree when the spans match), and the record is keyed on the span alone, so when
#: the two coincide (a clean tree at session end) only the first gate's fact
#: exists: reading the PR gate's alone would miss a grant the PR gate also made.
_GRANT_GATES = frozenset({_PR_GATE, _STOP_GATE})


def recorded_transfer_grant(
    facts: "list[dict]", base_tree: str, head_tree: str
) -> "dict | None":
    """A gate's recorded base-advance transfer grant (``_GRANT_GATES``) for
    exactly the span ``base_tree`` → ``head_tree``, or None. The reader of
    :func:`record_transfer_grant`'s facts, beside it so the shape has one home.

    A later reader of a merged branch (the release's boundary-coverage op) asks
    this FIRST: the authority already decided, against the tree it vouched for,
    and re-deciding later from another checkout asks the suite question of
    different evidence. Both endpoints must match: the base is the merge-base
    tree the PR gate saw, which a merge leaves in place, and the head is the
    tree it passed. A branch that moved after the grant (a records-only commit,
    say) has no grant for its tip, and the reader re-decides.

    Returns the grant in :func:`coverage.diagnose_base_advance_transfer`'s
    ``match`` shape (``prior_base``, ``prior_head``, ``prior_fact_id``,
    ``prior_reviews``, ``files``, ``surplus_files``, ``advance_files``) plus
    ``grant_id``, so a reader can treat both alike. Grants are clone-local:
    ``guard-refusal`` is not a transported kind (``evidence.TRANSPORTED_KINDS``),
    so None also means "granted in another clone, perhaps"."""
    for fact in reversed(facts):
        if fact.get("kind") != "guard-refusal":
            continue
        body = fact.get("body")
        if not isinstance(body, dict) or body.get("guard") != _TRANSFER_GUARD:
            continue
        if body.get("gate") not in _GRANT_GATES:
            continue
        interval, prior = body.get("interval"), body.get("prior_interval")
        if not isinstance(interval, dict) or not isinstance(prior, dict):
            continue
        if (interval.get("base_tree"), interval.get("head_tree")) != (base_tree, head_tree):
            continue
        prior_base, prior_head = prior.get("base_tree"), prior.get("head_tree")
        if not (isinstance(prior_base, str) and prior_base and isinstance(prior_head, str) and prior_head):
            continue
        return {
            "grant_id": fact.get("id"),
            "gate": body.get("gate"),
            "prior_base": prior_base,
            "prior_head": prior_head,
            "prior_fact_id": body.get("prior_fact_id"),
            "prior_reviews": body.get("prior_reviews"),
            "files": list(body.get("files") or []),
            # A grant recorded before the surplus existed carried none.
            "surplus_files": list(body.get("surplus_files") or []),
            "advance_files": body.get("advance_files"),
        }
    return None


def commit_coverage(project_dir: Path) -> dict:
    """Does existing review evidence already cover committing the working tree
    verbatim? The coverage half of ``cost-of-commit``: path classification
    alone prices a tree a Critic just reviewed as a fresh round, because it
    cannot see the review.

    Asks the gates' own composition — ``coverage_verdict`` over ``HEAD^{tree}
    → working tree`` — rather than comparing the tree to one fact's
    ``head_tree``. Composition also credits a docs-only edit made after the
    review (a free edge), and settles blockers the same way the gate that
    charges for the commit will. A verbatim commit makes HEAD's tree the
    captured tree, so a covered span here is a span the gate composes after it.

    Returns ``{"status": "covered", "by": [review ids]}``, or ``{"status":
    "blocked" | "uncovered" | "error", "reason"}``. Only ``covered`` is an
    answer a caller may relax on; every other status leaves the path-based
    price standing, which is the conservative one.

    **Coverage from the merge-base counts too.** A review can reach the working
    tree without passing through HEAD's tree — a cumulative spanning merge-base
    → working tree, or a ``chunk``/``final`` review whose interval starts at the
    covered frontier (:func:`covered_frontier`) behind an unreviewed commit. HEAD
    is then on no path, yet the PR gate composes merge-base → the committed tree
    after a verbatim commit. So when HEAD → working tree does not compose, the
    merge-base span is asked as well, and only ``covered`` there relaxes.
    """
    read = evidence.read_facts(project_dir)
    precheck = _store_precheck(read)
    if precheck is not None:
        return {"status": "error", "reason": precheck[1]}
    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return {
            "status": "error",
            "reason": f"cannot capture the working tree: {capture.get('reason', 'unknown')}",
        }
    head_tree = capture.get("head_tree")
    if not head_tree:
        return {"status": "error", "reason": "no HEAD tree to compose from"}
    # A plain `git commit` records the INDEX, not the working tree the review
    # composed to. Nothing staged (the `git add -A && git commit` flow) or
    # everything staged both commit the captured tree; a partial staging
    # commits a tree no review saw, and pricing that as covered is the
    # optimistic error this helper may never make.
    rc, index_tree, err = evidence.run_git(project_dir, "write-tree")
    if rc != 0 or not index_tree:
        return {"status": "error", "reason": f"cannot read the index tree: {err or 'no detail'}"}
    if index_tree not in (head_tree, capture["tree"]):
        return {
            "status": "uncovered",
            "reason": "the index is partially staged, so a commit would not record the reviewed tree",
        }
    diff_fn, key_fn = _cached_diff_fn(project_dir), _tree_key_fn(project_dir)
    verdict = coverage_algebra.coverage_verdict(
        read.get("facts", []), head_tree, capture["tree"], diff_fn, key_fn
    )
    if verdict["status"] != "covered":
        # The Stop gate's own merge-base question, transfer included, so the
        # price and the gate cannot disagree about one state. No grants are
        # recorded: pricing is a read.
        mb_verdict = _merge_base_verdict(
            project_dir, read.get("facts", []), capture["tree"], diff_fn, key_fn
        )
        if mb_verdict is not None and mb_verdict["status"] == "covered":
            verdict = mb_verdict
    if verdict["status"] != "covered":
        return {"status": verdict["status"], "reason": verdict.get("reason", "")}
    return {
        "status": "covered",
        "by": [step["id"] for step in verdict.get("path", []) if step.get("kind") == "review"],
    }


#: How far back from HEAD :func:`covered_frontier` walks before giving up. A
#: bound, not a tuning knob: past it the frontier reads as absent, and where the
#: review then starts is :func:`critic_consolidate.working_tree_interval_base`'s call.
FRONTIER_WALK_LIMIT = 200

#: Which clean ``None`` :func:`covered_frontier` returned, for a caller that
#: passes ``absent``. They differ in what the builder must hear: "unreviewed"
#: is the ordinary first chunk, "blocked" means a review found a blocker nobody
#: has resolved (only ``verify-resolutions`` records resolutions), and "none
#: composes" cannot tell a never-reviewed branch from one whose reviews
#: predate a base sync.
FRONTIER_ABSENT_UNREVIEWED = "unreviewed"
FRONTIER_ABSENT_BLOCKED = "blocked"
FRONTIER_ABSENT_NONE_COMPOSES = "none-composes"


def covered_frontier(
    project_dir: Path,
    why: "list[str] | None" = None,
    absent: "list[str] | None" = None,
    *,
    read: "dict | None" = None,
) -> "dict | None":
    """The newest commit on this branch whose tree a REVIEW already covers.

    ``read`` is the caller's ``evidence.read_facts`` result when it holds one
    (mode inference reads the store once per call and threads it); otherwise
    the store is read here.

    Walks HEAD's first-parent history back toward the merge-base and returns
    ``{"commit", "tree"}`` for the first commit whose tree composition reaches
    from the merge-base tree with zero unresolved blockers along a path that
    includes at least one review — the tree a ``chunk``/``final`` review can
    start from so that one review covers the committed-but-unreviewed commits
    after it as well as the uncommitted work. When that commit is HEAD, nothing
    after it needs covering and the caller's interval is unchanged.

    ``None`` whenever extension from a reviewed tree must not happen. Where the
    review starts instead is the caller's call
    (:func:`critic_consolidate.working_tree_interval_base`): HEAD, or, on a clean
    tree with no blocker-free reviewed state behind it, the merge-base. The
    first three cases below are "nothing to find", and a caller passing
    ``absent`` gets one ``FRONTIER_ABSENT_*`` code naming which:

    - the nearest composing tree carries an unresolved blocker — those clear
      through ``verify-resolutions``, the only mode that records resolutions
      for an earlier review's findings;
    - the nearest composing tree is covered by free edges alone, i.e. nothing
      on the branch has been reviewed yet. Extending there from a dirty tree would
      turn the first inner-stage review into a review of everything the branch
      committed. With nothing judgeable uncommitted the caller does reach that
      span (``critic_consolidate.working_tree_interval_base``), at inner rigor:
      review stage is keyed on the plan's position, not on whether the builder
      committed first, so the alternative is the same span at boundary rigor;
    - no tree on the walk composes at all. After a base sync this is the
      ordinary answer: the merge-base is the new base tip, and a pre-sync review
      composes from it only across a free (non-judgeable) advance, never across
      a judgeable one — that needs the base-advance transfer, which
      :func:`_merge_base_verdict` owns. A never-reviewed branch returns here
      too, and the two are indistinguishable from the walk;
    - the merge-base, the history or the store cannot be read, or the walk
      passes :data:`FRONTIER_WALK_LIMIT`.

    The last group is "could not look", not "nothing to find", and ``None``
    alone cannot say which. A caller that passes ``why`` gets one sentence per
    such failure appended to it, so a degraded answer is named where it is
    shown rather than reading as a clean "no frontier".
    """
    def _unreadable(reason: str) -> None:
        if why is not None:
            why.append(reason)

    def _absent(code: str) -> None:
        if absent is not None:
            absent.append(code)

    if read is None:
        read = evidence.read_facts(project_dir)
    precheck = _store_precheck(read)
    if precheck is not None:
        _unreadable(f"the evidence store could not be read ({precheck[1]})")
        return None
    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        _unreadable(f"the merge-base could not be resolved ({resolved['reason']})")
        return None
    rc, out, err = evidence.run_git(
        project_dir, "rev-list", "--first-parent",
        f"--max-count={FRONTIER_WALK_LIMIT + 1}", f"{resolved['merge_base']}..HEAD",
    )
    if rc != 0:
        _unreadable(f"the branch history could not be read ({err or 'git rev-list failed'})")
        return None
    commits = [line.strip() for line in out.splitlines() if line.strip()]
    if len(commits) > FRONTIER_WALK_LIMIT:
        _unreadable(
            f"the branch has more than {FRONTIER_WALK_LIMIT} commits since the merge-base, "
            "past the walk's bound"
        )
        return None
    facts = read.get("facts", [])
    diff_fn, key_fn = _cached_diff_fn(project_dir), _tree_key_fn(project_dir)
    for commit in commits:
        rc, tree, err = evidence.run_git(project_dir, "rev-parse", f"{commit}^{{tree}}")
        if rc != 0 or not tree:
            _unreadable(f"commit {commit[:12]}'s tree could not be read ({err or 'no tree'})")
            return None
        verdict = coverage_algebra.coverage_verdict(
            facts, resolved["tree"], tree, diff_fn, key_fn
        )
        if verdict["status"] == "covered":
            reviewed = any(step.get("kind") == "review" for step in verdict.get("path", []))
            if reviewed:
                return {"commit": commit, "tree": tree}
            _absent(FRONTIER_ABSENT_UNREVIEWED)
            return None
        if verdict["status"] == "blocked":
            _absent(FRONTIER_ABSENT_BLOCKED)
            return None
    _absent(FRONTIER_ABSENT_NONE_COMPOSES)
    return None


#: Why a ``cumulative`` dispatch reviews the whole bundle rather than the delta
#: since the last boundary review — :func:`boundary_frontier`'s decline codes.
#: Short and stable because the review fact records them (``span_reason``), so
#: how often each fires is a query over the store.
SPAN_FULL_NO_BOUNDARY_REVIEW = "no-boundary-review"
SPAN_FULL_BASE_MOVED = "base-moved"
SPAN_FULL_HEAD_REVIEWED = "head-reviewed"
SPAN_FULL_PATH_NOT_CLEAN = "path-not-clean"
SPAN_FULL_UNREADABLE = "unreadable"
#: Not a decline: the dispatcher asked for the whole bundle
#: (`/prawduct:critic cumulative full`, :data:`critic_mode.FULL_SPAN_RATIONALE`).
SPAN_FULL_OVERRIDE = "override"
#: A frontier was found, but :func:`read_sort` names a file outside the delta
#: that is still owed a read: one no boundary review on this branch rated on
#: every goal (what was read before the read record existed, which each live
#: branch reads once), or one back at bytes a review failed. The whole bundle
#: is the span that reads it with its whole change in view.
SPAN_FULL_NEVER_READ = "never-read"
#: Not a decline: the base moved, and every condition of :func:`carry_verdict`
#: held, so the span is the whole bundle and the files a boundary review on this
#: branch rated, unchanged since, are carried rather than rated again.
SPAN_FULL_CARRIED = "carried"


def _branch_boundary_reviews(
    project_dir: Path, read: dict, lineage: "set[str]"
) -> "list[tuple[dict, dict, str | None]]":
    """This branch's boundary reviews, in store order, as ``(fact, body, bundle
    base tree)``: the one answer :func:`boundary_frontier` and :func:`read_sort`
    both walk, so they cannot disagree about which reviews exist.

    A review counts when it is a ``review`` fact at the boundary stage whose
    ``head_commit`` is one of this branch's commits since the merge-base
    (``lineage``). The store is shared by every worktree of the clone, so a
    sibling branch's review stands beside this branch's. A release batch review
    never counts: it rates merges on the integration base, not this branch's
    bundle, and is never an edge, so neither a frontier nor a read may rest on
    it. The bundle base is the tree of the ``base_reviewed`` commit, else the
    ``base_tree`` (a bounded fact's ``base_tree`` is its own frontier, which is
    why the commit is asked first); ``None`` when git cannot resolve the commit.
    """
    from . import critic_consolidate  # noqa: PLC0415 — lazy: critic_consolidate imports this module

    trees: "dict[str, str | None]" = {}
    out: "list[tuple[dict, dict, str | None]]" = []
    for fact in read.get("facts", []):
        if fact.get("kind") != "review":
            continue
        body = fact.get("body") or {}
        try:
            stage = critic_consolidate.stage_of_manifest(body)
        except ValueError:
            continue
        if stage != critic_consolidate.STAGE_BOUNDARY or body.get("head_commit") not in lineage:
            continue
        if body.get("span") == coverage_algebra.RELEASE_SPAN:
            continue
        commit = body.get("base_reviewed")
        if isinstance(commit, str) and commit:
            if commit not in trees:
                rc, tree, _err = evidence.run_git(project_dir, "rev-parse", f"{commit}^{{tree}}")
                trees[commit] = tree if rc == 0 and tree else None
            bundle_base = trees[commit]
        else:
            tree = body.get("base_tree")
            bundle_base = tree if isinstance(tree, str) and tree else None
        out.append((fact, body, bundle_base))
    return out


def boundary_frontier(project_dir: Path, *, read: "dict | None" = None) -> dict:
    """The boundary review a repeat ``cumulative`` can be bounded from.

    Over the whole span, a ``cumulative`` re-reviewing a long branch would re-rate
    every file an earlier boundary review already rated. When that review still stands
    for the bundle — same base, on this lineage, a clean path to it — the
    interval from its tree to HEAD is the only unrated work, and a fact over
    it composes with the earlier one to the same PR-gate verdict the whole
    span would reach.

    The frontier is the newest ``review`` fact, in append order, that is:

    1. at the ``boundary`` stage (read from its mode when it predates the field);
    2. against the current merge-base — its bundle base, the tree of the
       ``base_reviewed`` commit it records, else its ``base_tree``; a bounded
       fact's ``base_tree`` is its own frontier, so that alone would refuse
       every second repeat;
    3. on this lineage: its ``head_commit`` is one of this branch's commits
       since the merge-base, and not a release batch review
       (:func:`_branch_boundary_reviews` owns 1 and 3);
    4. not already at HEAD's tree — then the bundle is boundary-reviewed and a
       dispatch is today's full span;
    5. reached from the merge-base tree with no unresolved blocker
       (``coverage_verdict`` is ``covered``).

    A fact failing 1-3 is skipped: it belongs to another stage, branch or
    base, and an older fact may still stand. Condition 3 is asked before 2, so
    only this branch's own review can report the base as moved. The newest candidate past them
    is then decided by 4 and 5 and never passed over. Falling back to an older
    frontier would bound the interval around the newer review's blocker, and
    only a review spanning the whole bundle may clear one it supersedes
    (:func:`coverage_algebra._verify_anchor_id`).

    Returns ``{"status": "bounded", "fact_id", "head_tree", "head_commit"}`` or
    ``{"status": "full", "code", "reason"}``: ``code`` is one of the
    ``SPAN_FULL_*`` constants, and ``reason`` the sentence the dispatch prints.
    Anything unreadable is ``full`` with :data:`SPAN_FULL_UNREADABLE` — the
    whole span is today's behaviour, so not finding a frontier never costs
    coverage. A :data:`SPAN_FULL_BASE_MOVED` answer also carries
    ``last_review``: the newest boundary review on this lineage, as
    ``{"fact_id", "head_tree", "base_tree"}`` with ``base_tree`` its bundle
    base (``None`` when git cannot resolve it), which :func:`carry_verdict`
    asks for a clean path.
    """
    def _full(code: str, reason: str) -> dict:
        return {"status": "full", "code": code, "reason": reason}

    if read is None:
        read = evidence.read_facts(project_dir)
    precheck = _store_precheck(read)
    if precheck is not None:
        return _full(SPAN_FULL_UNREADABLE, f"the evidence store could not be read ({precheck[1]})")
    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return _full(SPAN_FULL_UNREADABLE, f"the merge-base could not be resolved ({resolved['reason']})")
    rc, head_tree, err = evidence.run_git(project_dir, "rev-parse", "HEAD^{tree}")
    if rc != 0 or not head_tree:
        return _full(SPAN_FULL_UNREADABLE, f"HEAD's tree could not be read ({err or 'no tree'})")

    # This branch's own commits since the base, read once. A frontier's head
    # descends from the merge-base it was reviewed against, so lineage is
    # membership here — one git call, where an ancestry test per boundary fact
    # in a clone-wide store cost seconds per dispatch.
    commits, err = evidence.branch_lineage(project_dir, resolved["merge_base"])
    if commits is None:
        return _full(SPAN_FULL_UNREADABLE, f"the branch history could not be read ({err})")
    lineage = set(commits)

    facts = read.get("facts", [])
    base_moved = False
    base_unreadable = False
    last_review: "dict | None" = None
    # Lineage before base: another branch's review says nothing about this
    # one, so only a review on this branch may report the base as moved.
    for fact, body, bundle_base in reversed(_branch_boundary_reviews(project_dir, read, lineage)):
        fact_head = body.get("head_commit")
        base_reviewed = body.get("base_reviewed")
        if last_review is None:
            last_review = {
                "fact_id": fact.get("id"), "head_tree": body.get("head_tree"),
                "base_tree": bundle_base,
            }
        if bundle_base is None and isinstance(base_reviewed, str) and base_reviewed:
            # A base commit git cannot resolve (gc'd, or a shallow clone) says
            # nothing about whether the base moved.
            base_unreadable = True
            continue
        if bundle_base != resolved["tree"]:
            base_moved = True
            continue
        fid = fact.get("id")
        frontier_tree = body.get("head_tree")
        if frontier_tree == head_tree:
            return _full(
                SPAN_FULL_HEAD_REVIEWED,
                f"the last boundary review ({fid}) already reviewed HEAD's tree",
            )
        verdict = coverage_algebra.coverage_verdict(
            facts, resolved["tree"], frontier_tree,
            _cached_diff_fn(project_dir), _tree_key_fn(project_dir),
        )
        if verdict["status"] != "covered":
            return _full(
                SPAN_FULL_PATH_NOT_CLEAN,
                f"the path from the merge-base to the last boundary review ({fid}) is "
                f"{verdict['status']}, and only a review spanning the whole bundle can "
                "route around a blocker on it",
            )
        return {
            "status": "bounded", "fact_id": fid,
            "head_tree": frontier_tree, "head_commit": fact_head,
        }
    if base_unreadable and not base_moved:
        return _full(
            SPAN_FULL_UNREADABLE,
            "the base this branch's last boundary review recorded could not be resolved",
        )
    if base_moved:
        return {
            **_full(
                SPAN_FULL_BASE_MOVED,
                "the base has moved since this branch's last boundary review, so the "
                "delta since it would carry the base's own changes",
            ),
            "last_review": last_review,
        }
    return _full(
        SPAN_FULL_NO_BOUNDARY_REVIEW,
        "this branch has no boundary review against its current base yet",
    )


#: The review-fact keys that record what a boundary review rated: the judgeable
#: subject files it rated on every goal at boundary rigor, and those it rated at
#: BLOCKING-only rigor. Only a boundary-stage review writes them. A fact written
#: before they existed carries neither, and so records nothing as read: trusting
#: its `files_reviewed` instead would trust a field written for another question.
READ_FULL_KEY = "read_full"
READ_BLOCKING_KEY = "read_blocking"
#: The manifest and fact key carrying :func:`read_sort`'s answer for a repeat
#: cumulative, so which class a later finding's files fell in is a store query.
READ_SORT_KEY = "read_sort"
#: A repeat cumulative's three classes of bundle file. NEVER: no boundary review
#: on this branch rated it on every goal. CHANGED: one did, and the bytes differ
#: from every rating of it at any rigor. UNCHANGED: byte-identical to a rating, at
#: both ends of its change (HEAD and the bundle base it was rated against).
READ_NEVER = "never_read"
READ_CHANGED = "changed"
READ_UNCHANGED = "unchanged"
READ_CLASSES = (READ_NEVER, READ_CHANGED, READ_UNCHANGED)
#: :func:`read_sort` found no boundary review on this branch: a first review,
#: with nothing to sort against.
READ_SORT_FIRST = "first"
READ_SORT_OK = "ok"
READ_SORT_UNAVAILABLE = "unavailable"


def read_sort(project_dir: Path, head_tree: str, *, read: "dict | None" = None) -> dict:
    """Sort the bundle's judgeable files by what this branch's boundary reviews rated.

    The bundle is merge-base → ``head_tree``. Each judgeable review subject in
    it is one of :data:`READ_CLASSES`: the population a review's read record is
    written from, so a judgeable record (oracle, never rated) is not sorted
    and cannot sit in never-read for good. The reviews that count are
    :func:`_branch_boundary_reviews`, the walk the frontier shares. Unlike the
    frontier, the base they were reviewed against is not asked, so a read
    survives a base advance.

    What a review rated is read only from :data:`READ_FULL_KEY` and
    :data:`READ_BLOCKING_KEY`; absent keys rate nothing. "Unchanged since
    rated" is git's own tree comparison at BOTH ends of the file's change: the
    path is absent from the diff of the rating review's ``head_tree`` against
    ``head_tree``, and from the diff of the bundle base it was rated against
    against the current merge-base. Matching bytes at HEAD alone are not the
    change that was read once the base moved: a merge resolved to the branch's
    side keeps the bytes and reverts the base's edit, which nobody rated.
    A rating whose head tree git cannot diff is dropped, so its files fall to
    never read; one whose base side cannot be read vouches for no file as
    unchanged, so they fall to changed. A renamed file is a new path, and so
    is never read. A rating never vouches as unchanged for a file a BLOCKING
    finding of its own review names: that review read the file and failed it,
    and a resolution is a fact about a fix, so bytes back at the failed ones
    (a reverted fix) are changed, and read again.

    Returns ``{"status": "ok", "sort": {class: [path, ...]}, "reviews": n}``
    (paths in bundle order, ``reviews`` the boundary reviews consulted),
    ``{"status": "first"}`` when the branch has no boundary review, or
    ``{"status": "unavailable", "reason"}``. Unavailable means no sort, and the
    dispatch is what it would have been without one.
    """
    from . import critic_consolidate  # noqa: PLC0415 — lazy: critic_consolidate imports this module

    def _unavailable(reason: str) -> dict:
        return {"status": READ_SORT_UNAVAILABLE, "reason": reason}

    if read is None:
        read = evidence.read_facts(project_dir)
    precheck = _store_precheck(read)
    if precheck is not None:
        return _unavailable(f"the evidence store could not be read ({precheck[1]})")
    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return _unavailable(f"the merge-base could not be resolved ({resolved['reason']})")
    commits, err = evidence.branch_lineage(project_dir, resolved["merge_base"])
    if commits is None:
        return _unavailable(f"the branch history could not be read ({err})")
    lineage = set(commits)
    bundle = evidence.tree_diff(project_dir, resolved["tree"], head_tree)
    if bundle is None:
        return _unavailable(f"the bundle {resolved['tree'][:12]}..{head_tree[:12]} could not be diffed")
    files = coverage_algebra.judgeable_files(coverage_algebra.review_subjects(bundle))

    def _paths(value) -> "set[str]":
        return {p for p in value if isinstance(p, str)} if isinstance(value, list) else set()

    reviews = _branch_boundary_reviews(project_dir, read, lineage)
    if not reviews:
        return {"status": READ_SORT_FIRST}
    # (head_tree, bundle base tree or None, rated on every goal, rated BLOCKING-only,
    # failed by the review's own BLOCKING findings), one per review that rated anything.
    ratings: "list[tuple[str, str | None, set[str], set[str], set[str]]]" = []
    for _fact, body, bundle_base in reviews:
        full, blocking = _paths(body.get(READ_FULL_KEY)), _paths(body.get(READ_BLOCKING_KEY))
        tree = body.get("head_tree")
        if (full or blocking) and isinstance(tree, str) and tree:
            failed: "set[str]" = set()
            for finding in body.get("findings") or []:
                if isinstance(finding, dict) and finding.get("severity") == "blocking":
                    failed |= critic_consolidate.named_files(finding)
            ratings.append((tree, bundle_base, full, blocking, failed))

    rated_paths = sorted({f for f in files if any(f in a or f in b for _t, _b0, a, b, _x in ratings)})
    diffs: "dict[tuple[str, str], list[str] | None]" = {}
    mb_tree = resolved["tree"]
    if rated_paths:
        pairs = {(tree, head_tree) for tree, _b0, _a, _b, _x in ratings}
        pairs |= {(base, mb_tree) for _t, base, _a, _b, _x in ratings if base is not None}
        diffs = evidence.tree_diffs(project_dir, sorted(pairs), rated_paths)

    def _differ(pair: "tuple[str | None, str]") -> "set[str] | None":
        if pair[0] is None:
            return None
        got = diffs.get(pair)
        return None if got is None else set(got)

    # Per readable rating: the paths whose bytes differ from it at HEAD, and the
    # paths whose base side differs from the bundle base it was rated against
    # (None when that cannot be read, which vouches for no file's bytes).
    readable = []
    for tree, base, full, blocking, failed in ratings:
        head_differ = _differ((tree, head_tree))
        if head_differ is not None:
            readable.append((head_differ, _differ((base, mb_tree)), full, blocking, failed))
    sort: "dict[str, list[str]]" = {cls: [] for cls in READ_CLASSES}
    for f in files:
        if not any(f in full for _d, _bd, full, _b, _x in readable):
            sort[READ_NEVER].append(f)
        elif any(
            (f in full or f in blocking) and f not in failed and f not in differ
            and base_differ is not None and f not in base_differ
            for differ, base_differ, full, blocking, failed in readable
        ):
            sort[READ_UNCHANGED].append(f)
        else:
            sort[READ_CHANGED].append(f)
    return {"status": READ_SORT_OK, "sort": sort, "reviews": len(reviews)}


def carry_verdict(
    project_dir: Path, frontier: dict, head_tree: str, sort: "dict | None",
    *, read: "dict | None" = None,
) -> dict:
    """May a base-moved repeat ``cumulative`` carry what this branch already read?

    A repeat whose merge-base moved cannot be bounded: the delta since the last
    boundary review would carry the base's own changes. Its span is the whole
    bundle, new merge-base → HEAD, so the base's files never enter it. Carrying
    lets :func:`read_sort` decide the subject inside that span: a file a
    boundary review on this branch rated, unchanged since at both ends, is listed as
    carried (``coverage_algebra.FILES_CARRIED_KEY``) and not rated again. That
    is the claim :func:`coverage.diagnose_base_advance_transfer` makes for the
    whole diff, made per file, and it rests on the same soundness boundary: git's
    own byte comparison, nothing normalised, and a suite run that met the merged
    tree to price the one thing no re-read of unchanged bytes would catch, those
    bytes meeting the new base. Three conditions, every one asked so the
    dispatch can name all that failed:

    1. ``sort`` was derived (:func:`read_sort` answered ``ok``);
    2. the path from the last boundary review's own bundle base to its head is
       clean (``coverage_verdict`` ``covered``). The new fact spans the bundle
       from the new merge-base, so no tree on that older path is a node of it,
       and without this a blocker on a file it carried would be routed around
       by a review that never re-read the file. Earlier reviews are reached by
       induction: the last one was itself full, bounded from a clean path, or
       carried only under this condition;
    3. a suite run vouches for HEAD's tree (:func:`suite_vouches_for_tree`).

    ``frontier`` is :func:`boundary_frontier`'s ``base-moved`` answer, whose
    ``last_review`` names the review condition 2 asks of. Returns
    ``{"status": "carried"}`` or ``{"status": "declined", "reasons": [...]}``,
    each reason a clause the dispatch prints, the suite's with its remedy.
    Anything unreadable declines: the whole span is today's behaviour.
    """
    if read is None:
        read = evidence.read_facts(project_dir)
    reasons: list[str] = []
    if sort is None:
        reasons.append("the read sort could not be derived")
    last = frontier.get("last_review") or {}
    last_base, last_head = last.get("base_tree"), last.get("head_tree")
    if not (isinstance(last_base, str) and last_base and isinstance(last_head, str) and last_head):
        reasons.append("the base this branch's last boundary review recorded could not be resolved")
    elif _store_precheck(read) is not None:
        reasons.append("the evidence store could not be read")
    else:
        verdict = coverage_algebra.coverage_verdict(
            read.get("facts", []), last_base, last_head,
            _cached_diff_fn(project_dir), _tree_key_fn(project_dir),
        )
        if verdict["status"] != "covered":
            reasons.append(
                f"the path to this branch's last boundary review ({last.get('fact_id')}) is "
                f"{verdict['status']}, and only a review spanning the whole bundle can route "
                "around a blocker on it"
            )
    vouches, why = suite_vouches_for_tree(project_dir, head_tree)
    if not vouches:
        reasons.append(
            f"no suite run has met HEAD's tree ({why or 'no run recorded'}): "
            f"{suite_remedy(project_dir).remedy}, then ask for this cumulative again"
        )
    if reasons:
        return {"status": "declined", "reasons": reasons}
    return {"status": "carried"}


def session_review_verdict(project_dir: Path, *, record_grants: bool = False) -> dict:
    """The Stop-hook Critic gate's question, answered by composition (Q2):
    does composed review coverage span this session's base tree → the current
    working tree, with zero unresolved blocking findings?

    Replaces the mtime-vs-``.session-start`` freshness check, the
    verify-resolutions scope-subset check, and every read of
    ``.critic-findings.json`` at this gate (kernel-v3 chunk 04). Evidence is
    facts in the shared store; the base is the ``HEAD^{tree}`` recorded at
    session start (``.session-base-tree``), so a fact recorded pre-commit
    vouches for the verbatim commit from any worktree or later session.

    Returns one of::

        {"status": "covered", "path": [...], "base": t, "target": t2,
         "base_source": "marker"|"head-fallback"|"merge-base-fallback"}
      | {"status": "blocked", "unresolved": [...], ...}   # findings listed
      | {"status": "uncovered", "reason": str, ...}
      | {"status": "schema-ahead", "reason": str}
      | {"status": "error", "reason": str}                # fail closed

    Degradations and fallbacks (each deliberate):

    - Marker missing (pre-upgrade session, mid-session worktree entry) →
      base = ``HEAD^{tree}`` now, so the primary span is the uncommitted work
      (the v2 scope) rather than wedging a session that cannot re-run
      ``clear``. The merge-base span below is still asked, as for a marker.
    - Session base unreachable but merge-base coverage composes → covered,
      from either base source. A ``chunk``/``final`` review whose interval
      starts at the covered frontier behind an unreviewed commit
      (:func:`covered_frontier`) reaches the working tree without passing
      through the session base or HEAD's tree, so neither can reach it;
      composed coverage of merge-base → working tree is the PR gate's own
      bar — strictly stronger evidence about the current state — so
      requiring an unreachable base instead would only train waivers.
    - Merge-base coverage does not compose but transfers across a base
      advance → covered, with a ``transferred`` key naming what vouched.
      This gate asks the PR gate's composition question, so a span the PR
      gate passes by transfer had to pass here too: without it, syncing a
      base cleared ``/prawduct:pr`` and then blocked the same tree at
      session end, sending the builder to run exactly the cumulative round
      the transfer exists to remove. Conditions and their shape:
      :func:`_merge_base_verdict`.
    - Both arms leave the session span uncovered, but the only interval no
      review spans holds judgeable files this session did not author (a sync
      brought them in) → covered, or blocked when a tree on that path still
      carries a blocker, with an ``imported`` key naming the excused files.
      Never when authorship cannot be read; never at the PR gate, which still
      composes over the whole merge-base span. :func:`_imported_history_verdict`.
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    read = evidence.read_facts(project_dir)
    precheck = _store_precheck(read)
    if precheck is not None:
        status, reason = precheck
        return {"status": status, "reason": reason}
    facts = read.get("facts", [])

    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return {
            "status": "error",
            "reason": f"cannot capture the working tree: {capture.get('reason', 'unknown')}",
        }
    target = capture["tree"]

    base = _read_session_base_tree(prawduct_dir)
    base_source = "marker"
    if not base:
        base = capture.get("head_tree") or ""
        base_source = "head-fallback"
        if not base:
            return {
                "status": "error",
                "reason": (
                    "no session base tree marker and no HEAD to fall back to — "
                    "commit an initial state, then re-run /prawduct:critic"
                ),
            }

    diff_fn = _cached_diff_fn(project_dir)
    key_fn = _tree_key_fn(project_dir)

    verdict = coverage_algebra.coverage_verdict(facts, base, target, diff_fn, key_fn)
    transfer_note: "str | None" = None
    if verdict["status"] != "covered" and base_source in ("marker", "head-fallback"):
        mb_verdict = _merge_base_verdict(
            project_dir, facts, target, diff_fn, key_fn, record_grants=record_grants
        )
        if mb_verdict is not None:
            transfer_note = mb_verdict.pop("transfer_note", None)
        if mb_verdict is not None and (
            mb_verdict["status"] == "covered"
            or (mb_verdict["status"] == "blocked" and verdict["status"] == "uncovered")
        ):
            verdict = mb_verdict
            base, base_source = mb_verdict["base"], "merge-base-fallback"
    # The third arm: history this session did not write. Asked only of the
    # session span (the marker's), only once both arms above left it uncovered,
    # and only on an authorship read that fully completed — so it can turn an
    # uncovered span covered or blocked, never the reverse.
    if verdict["status"] == "uncovered" and base_source == "marker":
        verdict = _imported_history_verdict(
            project_dir, prawduct_dir, facts, base, target, diff_fn, key_fn, verdict
        )
    # The near-miss and could-not-run notes are computed against the merge-base
    # span but carried onto whichever verdict is RETURNED, because that is the
    # one the Stop hook renders (as the `reason` in its block message) and this
    # gate has no stderr of its own — the fallback's own verdict is discarded
    # whenever the primary one already blocks, which would drop the cheapest
    # remedy the gate has to offer on exactly the sessions that need it.
    if transfer_note and verdict["status"] == "uncovered":
        verdict["reason"] = f"{verdict.get('reason', 'no path')} — {transfer_note}"
    verdict.update({"base": base, "target": target, "base_source": base_source})
    return verdict


def _imported_history_verdict(
    project_dir: Path,
    prawduct_dir: Path,
    facts: list[dict],
    base: str,
    target: str,
    diff_fn,
    key_fn,
    verdict: dict,
) -> dict:
    """The session gate's relax-only third arm: an uncovered session span
    passes when the only interval no review spans holds judgeable files this
    session did not author — history a pull, merge or branch switch brought in.

    The session span (base tree → working tree) is the right span for the
    session's OWN work, and the wrong one for what a sync imported: that was
    written, and reviewed or not, on another branch, so demanding a review of
    it here sends the builder to review work that is not theirs. The PR gate
    still composes over the whole merge-base span, so nothing excused here
    leaves a branch unreviewed at merge.

    Authorship is :func:`_session_authored_paths` — the read the firing span
    already trusts — with every untracked file counted as authored, since a
    sync brings in none. When it returns ``None`` (unrecognised or unreadable
    reflog, no session start, HEAD's tree unmoved) ``verdict``'s status is
    returned untouched: the arm narrows only on a read it fully completed. A
    path both authored and imported is authored, so it stays required. A
    blocking finding on any tree the excused path stands on still blocks.

    Returns ``verdict`` unchanged in status, or a ``covered``/``blocked``
    verdict carrying ``imported`` (the excused files). An unchanged verdict's
    ``reason`` names the unreviewed files this session did author, and says why
    the arm declined whenever it declined for a reason other than "this session
    wrote the gap" — an unreadable authorship read, an unlistable untracked set,
    no interval that could be diffed, or the pair-search cap — so a builder
    who synced and is still blocked can see that the excuse was tried and why it
    did not apply. Silent only when HEAD's tree never moved, where no sync
    brought anything in to excuse."""
    rc, out, _err = evidence.run_git(
        project_dir, "ls-files", "--others", "--exclude-standard", "-z",
        strip=False,
    )
    if rc != 0:
        return _excuse_declined(verdict, "untracked files could not be listed")
    untracked = [p for p in out.split("\0") if p]
    why: list[str] = []
    authored = _session_authored_paths(project_dir, prawduct_dir, base, untracked, why)
    if authored is None:
        return _excuse_declined(verdict, *why[:1])
    gapped = coverage_algebra.excused_gap_verdict(
        facts, base, target, diff_fn, key_fn,
        lambda files: not any(f in authored for f in files),
    )
    gap = gapped.get("gap") or {}
    if gapped["status"] == "covered":
        return {"status": "covered", "path": gapped["path"], "imported": gap["files"]}
    if gapped["status"] == "blocked":
        return {
            "status": "blocked",
            "path": gapped["path"],
            "unresolved": gapped["unresolved"],
            "imported": gap["files"],
        }
    own = [f for f in gap.get("files", []) if f in authored]
    if own:
        shown = ", ".join(own[:3]) + (f" (+{len(own) - 3} more)" if len(own) > 3 else "")
        verdict = dict(verdict)
        verdict["reason"] = (
            f"{verdict.get('reason', 'no path')} — unreviewed files this session "
            f"wrote: {shown}"
        )
    if gapped.get("capped"):
        return _excuse_declined(
            verdict,
            f"the interval search stopped at its cap of "
            f"{coverage_algebra.EXCUSED_GAP_MAX_PAIRS} pairs",
        )
    if not gapped.get("gap"):
        return _excuse_declined(verdict, "no interval between reviewed trees could be diffed")
    return verdict


def _excuse_declined(verdict: dict, *reason: str) -> dict:
    """``verdict`` with its ``reason`` saying why the imported-history arm did
    not apply — the status untouched, so the explanation can never move a
    verdict. No reason given (a stubbed authorship read) leaves it as it was."""
    if not reason:
        return verdict
    verdict = dict(verdict)
    verdict["reason"] = (
        f"{verdict.get('reason', 'no path')} — imported-history excuse not "
        f"applied: {reason[0]}"
    )
    return verdict


def session_uncovered_cause(project_dir: Path) -> str:
    """The Stop gate's ``CAUSE:`` line for an ``uncovered`` session verdict —
    the explanation the PR gate prints, asked of the same branch (merge-base →
    HEAD, from the branch's own review rounds) and rendered for a gate whose
    span is the working tree, so uncommitted judgeable paths are named as in
    it.

    Computed only when the Stop gate is about to print an uncovered block, not
    inside :func:`session_review_verdict`: the session-start briefing reads that
    verdict too, and would pay a lineage walk for an explanation it never
    prints. Never raises, and never returns nothing — a failure anywhere is the
    ``CAUSE: unavailable (<reason>)`` line."""
    try:
        read = evidence.read_facts(project_dir)
        precheck = _store_precheck(read)
        if precheck is not None:
            return coverage.format_uncovered_cause(
                {"status": "unavailable", "reason": precheck[1]}, gate="stop"
            )
        resolved = coverage.resolve_merge_base_tree(project_dir)
        if resolved["status"] != "ok":
            return coverage.format_uncovered_cause(
                {"status": "unavailable", "reason": resolved.get("reason", "no merge-base")},
                gate="stop",
            )
        rc, head_tree, err = evidence.run_git(project_dir, "rev-parse", "HEAD^{tree}")
        if rc != 0 or not head_tree:
            return coverage.format_uncovered_cause(
                {"status": "unavailable", "reason": f"HEAD^{{tree}} unresolvable ({err})"},
                gate="stop",
            )
        explained = coverage.explain_uncovered(
            project_dir,
            read.get("facts", []),
            resolved["tree"],
            head_tree,
            resolved["merge_base"],
            _cached_diff_fn(project_dir),
            target="working",
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- advice must never crash the gate that renders it
        explained = {"status": "unavailable", "reason": f"explanation crashed: {exc!r}"}
    return coverage.format_uncovered_cause(explained, gate="stop")


def session_fix_tail_deferral(
    project_dir: Path, why: "list[str] | None" = None
) -> "dict | None":
    """:func:`fix_tail_deferral` asked for the Stop gate: the span is the PR
    gate's with the working tree in place of HEAD's tree, as
    :func:`_merge_base_verdict`'s is, so a tail the PR gate would defer does not
    block session end, and uncommitted work outside the named files does.

    Asked only once :func:`session_review_verdict` reads ``uncovered``, never
    inside it: the session-start briefing reads that verdict too. None when it
    does not defer or anything could not be read; ``why`` gets the predicate's
    could-not-evaluate sentence (:func:`fix_tail_deferral`).

    The policy is asked first, before the store read, the merge-base, the tree
    capture and the composition: condition 1 is the cheap one, and in a
    ``per_pr`` repo it is the whole answer, so every uncovered Stop there must
    not pay the rest to learn it."""
    from . import review_lane  # noqa: PLC0415 — lazy, as in _fix_tail_deferral

    if not review_lane.boundary_review_policy(project_dir).per_release:
        return None
    read = evidence.read_facts(project_dir)
    if _store_precheck(read) is not None:
        return None
    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return None
    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok" or not capture.get("tree"):
        return None
    diff_fn, key_fn = _cached_diff_fn(project_dir), _tree_key_fn(project_dir)

    def verdict_fn(f: list[dict], base: str, tgt: str) -> dict:
        return coverage_algebra.coverage_verdict(f, base, tgt, diff_fn, key_fn)

    facts = read.get("facts", [])
    # The span must not compose, or there is nothing to defer: the session gate
    # can read uncovered over a span the merge-base span covers or blocks.
    if verdict_fn(facts, resolved["tree"], capture["tree"])["status"] != "uncovered":
        return None
    return fix_tail_deferral(
        project_dir, facts, resolved["tree"], capture["tree"], resolved["merge_base"], verdict_fn,
        why=why,
    )


def _merge_base_verdict(
    project_dir: Path,
    facts: list[dict],
    target: str,
    diff_fn,
    key_fn,
    *,
    record_grants: bool = False,
) -> "dict | None":
    """Coverage of merge-base tree → ``target`` — the session gate's
    unwedging fallback (see :func:`session_review_verdict`). ``None`` when
    the merge base cannot be resolved (the primary verdict then stands).

    ``key_fn`` is required, not defaulted: a ``None`` key makes the evidence
    graph (``coverage_algebra._EvidenceGraph.steps_from``, which every coverage
    search walks) probe free edges pairwise, which :func:`_tree_key_fn`
    measures on this repo's store at ~5.6k ``git diff`` subprocesses. It used to default,
    unreachably — the sole caller passes it — and an unreachable default for a
    silent slow path is a hang waiting for its first caller.

    This path is deliberately NOT memoized while the PR gate is: its target is
    the working tree, which moves on nearly every edit, so a keyed entry would
    almost always miss and the store hash would be pure cost.

    **This is also where the base-advance transfer applies, and only here.** The
    gate's own span (session base tree → working tree) is the wrong one to ask:
    its start node is the tree HEAD sat at when the session opened, which no base
    sync moves, and after a sync the diff across it IS the advance rather than
    the branch's own work — so the transfer's first condition (the two spans hold
    the same branch diff) could not hold, and asking would spend git calls to
    learn nothing. The merge-base span is the PR gate's span with the working
    tree in place of HEAD's tree, which is the shape
    :func:`coverage.diagnose_base_advance_transfer` was written for: after a sync
    the merge-base moves to the new base tip and the required diff becomes
    exactly the branch diff. The substitution costs nothing in soundness —
    uncommitted judgeable work makes the required diff differ from any reviewed
    one and condition 1 denies — and condition 3 lands MORE squarely here than at
    the PR gate, because :func:`suite_vouches_for_tree` defaults to the
    working tree, which is this gate's target.

    Attempted only on ``uncovered``: a ``blocked`` span is owed a blocker, and
    no transfer discharges that (the PR gate returns before its own attempt for
    the same reason). Every unverifiable condition denies, so the fallback fails
    closed exactly as it did before.

    Its cost lands on the failing path only, and lands small: the diagnosis's
    extra verdicts run through the ``diff_fn``/``key_fn`` caches this call
    already built, so the ``git ls-tree`` per tree — the expensive part — is
    paid at most once per tree however many verdicts are computed, and once per
    clone across calls (:mod:`tree_key_memo`). What persists across calls is
    only those per-tree keys; the verdict itself is still not memoized here,
    for the reason given above.

    Adds ``transfer_note`` — the near-miss or could-not-run sentence — for the
    caller to carry onto the verdict it actually returns; the caller pops it, so
    it never reaches a consumer as part of the verdict shape."""
    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return None
    mb_tree = resolved["tree"]
    verdict = coverage_algebra.coverage_verdict(facts, mb_tree, target, diff_fn, key_fn)
    verdict["base"] = mb_tree
    if verdict["status"] != "uncovered":
        return verdict

    def verdict_fn(f: list[dict], base: str, tgt: str) -> dict:
        return coverage_algebra.coverage_verdict(f, base, tgt, diff_fn, key_fn)

    # The one transfer decision (:func:`base_advance_transfer`), shared with the
    # PR gate and the release op so none of them reads one span two ways;
    # anything but `granted` reaches the deny path, the side a fail-closed
    # control has to fall on. The suite is asked about the working tree, this
    # gate's target.
    decided = base_advance_transfer(
        project_dir, facts, mb_tree, target, diff_fn, verdict_fn, suite_tree=None,
        branch_commits=coverage.branch_commits(project_dir, resolved.get("merge_base")),
    )
    transfer, tests_reason = decided["transfer"], decided["tests_reason"]
    if decided["decision"] == TRANSFER_DENIED:
        if decided["kind"] == "unavailable":
            verdict["transfer_note"] = transfer_remedy(transfer, None)
        return verdict
    if decided["decision"] != TRANSFER_GRANTED:
        verdict["transfer_note"] = transfer_remedy(
            transfer, tests_reason, suite_step=suite_remedy(project_dir)
        )
        return verdict
    # Recording is OPT-IN, and the reason is the second caller. This verdict is
    # read by the Stop gate (authority, session end) and by the session-start
    # briefing (advice), and the briefing wraps the call in a broad `except` —
    # so an append from that path would be a store write on a session-START read
    # path whose fail-soft attribution is swallowed, filed under a gate that did
    # not run. Authority records its own yield; advice observes and writes
    # nothing.
    if record_grants:
        record_transfer_grant(
            project_dir, facts, transfer, mb_tree, target, _STOP_GATE
        )
    return {
        "status": "covered",
        # No composed path exists over THIS span — the coverage was computed,
        # not walked — so the list is empty rather than borrowed from the prior
        # span, whose steps describe different trees. `transferred` is where a
        # reader (or a test) finds what actually vouched.
        "path": [],
        "base": mb_tree,
        "transferred": {
            "prior_base": transfer["prior_base"],
            "prior_head": transfer["prior_head"],
            "prior_fact_id": transfer["prior_fact_id"],
            "prior_reviews": transfer["prior_reviews"],
            "files": transfer["files"],
            "surplus_files": transfer["surplus_files"],
            "advance_files": transfer["advance_files"],
            "tests_reason": tests_reason,
        },
    }


#: The modes that run the end-of-cycle goals. ``verify-resolutions`` is not
#: among them and is not their opposite either: it resolves an earlier review's
#: findings, so whether synthesis ran is read off the review it resolves
#: (:func:`_review_verified_passes_stand_on`), never off the pass itself.
_CRITIC_MODE_SYNTHESIS = frozenset({
    _CRITIC_MODE_FINAL,
    _CRITIC_MODE_CUMULATIVE,
})


def _review_mode(fact: dict) -> str:
    """A review fact's persisted mode; a fact with none predates the field and
    was a ``final`` (legacy hooks pre-v1.3.13 recorded no mode).

    ``evidence.read_facts`` keeps a review whose body is a dict whatever its
    fields hold, and this feeds the Stop hook, so a mode that is not a string
    (a list or a dict would raise on the set lookup the caller makes) reads as
    ``""``: no known mode, so not synthesis."""
    mode = (fact.get("body") or {}).get("mode", _CRITIC_MODE_FINAL)
    return mode if isinstance(mode, str) else ""


def _review_verified_passes_stand_on(
    reviews: list[dict], fact: dict
) -> "tuple[dict | None, dict]":
    """``(stands_for, last)``: the review whose goals ``fact`` stands for, and
    the fact the walk stopped at. ``stands_for`` is ``fact`` itself unless it
    is a ``verify-resolutions`` pass, else — walked back over every such pass —
    the review the first of them resolves, or ``None`` when the walk reaches no
    review that is not a verify pass; then ``last`` is the pass whose link
    ended it, which the caller asks why (:func:`coverage_algebra.missing_anchor`).

    The walk follows the recorded LINK, not store position:
    ``coverage_algebra.prior_review`` is the one owner of "which review does
    this pass verify" — the review the pass recorded as its anchor, else, on a
    fact from before that record, the newest earlier review at its
    ``base_tree`` — and ``carried_blocking`` takes the same hop to find the
    findings a pass rolls call over. Position would answer a nearby question
    ("what ran before the pass") and differ from it whenever another review
    was recorded between the reviewed one and its verification; the tree alone
    differs from it whenever another worktree reviewed the same tree.
    ``reviews`` is the store's review facts in store order. The steps and the
    walk's end are ``coverage_algebra.walk_links``': a recorded anchor is found
    wherever it sits, so a store naming a cycle of passes ends the walk at a
    revisit, and that reaches no review.
    """
    last = fact
    for current in coverage_algebra.walk_links(reviews, fact):
        if _review_mode(current) != _CRITIC_MODE_VERIFY_RESOLUTIONS:
            return current, last
        last = current
    return None, last


def _critic_session_satisfies_gate(project_dir: Path) -> tuple[bool, str]:
    """Check whether end-of-cycle synthesis has run on a finished plan.

    Returns ``(True, "")`` when the gate is satisfied, ``(False, reason)``
    otherwise. The gate is advisory: it fires when a multi-chunk build plan
    is finished — every chunk ``done`` or ``dropped`` by
    ``plan_status.is_finished``, never by a ticked box (#1051) — but the
    review this session's latest one stands for was not a ``final`` or
    ``cumulative``, so the end-of-cycle goals (Coherence, Design, the Records
    Pass, Framework-Specific Checks) have not run. The mode is telemetry read
    from ``review`` FACTS in the evidence store (kernel-v3 chunk 04: no gate —
    even an advisory one — reads the ``.critic-findings.json`` cache); it
    steers a workflow nudge, never evidence acceptance (D4).

    "The review the latest one stands for" is the latest review fact from this
    worktree and branch, unless it is a ``verify-resolutions`` pass: a pass
    resolves an earlier review's findings and does not undo that review's
    synthesis, so the walk follows each pass back to the review it verifies
    (:func:`_review_verified_passes_stand_on`). Read off the pass itself, every
    clean close of a boundary review that raised findings drew a nudge to run a
    ``final`` nobody owed.

    Specific cases (in order):
    0. A broken work-unit binding (two live plans claim this branch) →
       unsatisfied, naming the claimants.
    1. No build plan bound, or no chunks declared → satisfied (non-chunked work).
    2. Single-chunk plan → satisfied (the one Critic run is the final).
    3. Multi-chunk plan not finished → satisfied (mid-cycle).
    4. Finished multi-chunk plan, no review fact from this worktree and branch
       → satisfied (nothing to judge).
    5. Finished multi-chunk plan, the review the latest one stands for is
       ``final`` or ``cumulative`` → satisfied. A trailing chain of verify
       passes over a ``cumulative`` is this case.
    6. Finished multi-chunk plan, that review is anything else (a ``chunk``,
       directly or under verify passes — including a ``chunk`` recorded after
       a ``cumulative``, which the walk reaches first) → unsatisfied. Run
       ``/prawduct:critic final`` for end-of-cycle synthesis.
    7. Finished multi-chunk plan, the latest review is a verify pass whose
       links reach no other review → unsatisfied. A verify pass runs Goals 1-3
       over a delta; the walk is how it inherits synthesis, and with nothing at
       the end of it there is no record that synthesis ran. Unlike case 4 this
       session DID review, so "nothing to judge" does not apply. When the pass
       that ends the walk names, by a review id's shape, a review this store
       does not hold, the NOTE names that review (and the pass that recorded
       it, when that pass is not the latest review) and offers both repairs: sync it in if another clone recorded it, else
       run a ``final``, since a dropped or unreadable fact never arrives.
    """
    binding = work_unit.resolve(project_dir)
    if binding.state == "broken":
        # Authority fails closed: two plans claiming one branch is not "no
        # plan", so the nudge fires with the binding's reason rather than going
        # quiet — which plan's chunks are complete cannot be known until the
        # claim is repaired.
        return False, (
            f"This branch's work-unit binding is broken: {binding.reason}. Which "
            "plan's chunks are complete cannot be judged until it is repaired; "
            "repair the claim, then run /prawduct:critic final for end-of-cycle "
            "synthesis before pushing."
        )
    if binding.plan_path is None:
        return True, ""
    facts = evidence.read_facts(project_dir)
    states = plan_status.chunk_states(binding.plan_path, facts, repo_dir=project_dir)
    total = len(states)
    if total <= 1:
        return True, ""
    if not plan_status.is_finished(
        binding.plan_path, facts, repo_dir=project_dir, states=states
    ):
        return True, ""

    # The store is clone-global; this session's latest review is the latest one
    # recorded from THIS worktree on THIS branch, so another worktree's review
    # never steers this advisory. A fact with no `actor.branch` (written before
    # it was recorded) is matched on its worktree alone.
    #
    # Only the LATEST review is filtered so. The walk back from a verify pass
    # follows its link over the whole store: the review a pass verifies is the
    # one it stands on wherever it was recorded (a fresh worktree of a reviewed
    # branch verifies a review recorded elsewhere — `verify_anchor`), and that
    # is not a sibling's newer review steering this one.
    here = str(project_dir)
    branch = gitstate.current_branch(project_dir)
    reviews = evidence.facts_of_kind(facts, "review")
    review_facts = [
        f
        for f in reviews
        if (f.get("actor") or {}).get("worktree") == here
        and (f.get("actor") or {}).get("branch", branch) == branch
    ]
    if not review_facts:
        return True, ""
    latest = review_facts[-1]
    stands_for, stopped_at = _review_verified_passes_stand_on(reviews, latest)
    if stands_for is None:
        missing = coverage_algebra.missing_anchor(reviews, stopped_at)
        if missing is not None:
            # The pass names a review this store does not hold. It may be
            # another clone's, not yet synced, or a fact this store dropped or
            # could not read, which no sync brings back, so the NOTE offers
            # both repairs rather than waiting for one that may never come.
            # The pass that named it is the one the walk stopped at, which is
            # the latest only when no other pass stands between them.
            who = (
                "the review it verifies" if stopped_at is latest
                else f"the review that {stopped_at.get('id')}, a pass on its chain, verifies"
            )
            return False, (
                f"All {total} chunks done or dropped; last Critic review was "
                f"'{_CRITIC_MODE_VERIFY_RESOLUTIONS}', and {who} ({missing}) is not "
                "in this clone's evidence store, so nothing here shows end-of-cycle "
                "synthesis ran. If that review was recorded in another clone, run "
                "`prawduct-hook evidence sync` to ingest it and this NOTE re-judges; "
                "otherwise run /prawduct:critic final for end-of-cycle synthesis "
                "(Coherence, Design, the Records Pass) before pushing."
            )
        return False, (
            f"All {total} chunks done or dropped; last Critic review was "
            f"'{_CRITIC_MODE_VERIFY_RESOLUTIONS}', and no review it verifies is "
            "on record, so nothing shows end-of-cycle synthesis ran. Run "
            "/prawduct:critic final for end-of-cycle synthesis (Coherence, "
            "Design, the Records Pass) before pushing."
        )
    mode = _review_mode(stands_for)
    if mode in _CRITIC_MODE_SYNTHESIS:
        return True, ""
    last = (
        f"'{mode}'" if stands_for is latest
        else f"a verify-resolutions pass over a '{mode}' review"
    )
    return False, (
        f"All {total} chunks done or dropped; last Critic review was {last}. "
        "Run /prawduct:critic final for end-of-cycle synthesis (Coherence, "
        "Design, the Records Pass) before pushing."
    )


def _repo_relative(project_dir: Path, path: Path) -> str:
    try:
        return path.relative_to(project_dir).as_posix()
    except ValueError:
        return path.as_posix()


def _in_progress_now(project_dir: Path) -> "tuple[str, str] | None":
    """:func:`record_in_progress` for this worktree's saved record, or None."""
    record, _ = _parse_test_evidence(gitstate.get_prawduct_dir(project_dir))
    return record_in_progress(record) if record is not None else None


def test_status(
    project_dir: Path, *, wait: bool = False, timeout: "float | None" = None
) -> int:
    """Print whether saved test evidence is fresh enough to trust.

    Used by builders and the Critic to decide whether to re-run the test suite.

    stdout: the verdict line first — :data:`CURRENT_TREE_LABEL`,
    :data:`CURRENT_SESSION_LABEL`, or `stale:`, each followed by its reason, and
    a refusal by :func:`suite_remedy`'s clause (this is the one surface that
    joins the two: the readers return the finding alone) —
    then one ``flaky:`` line per test the saved run passed only on retry
    (:func:`flaky_lines`), which inform and never change the exit code.
    The parenthetical names which of :func:`tests_are_current`'s two disjuncts
    answered, because they are different guarantees and a bare `current` told
    every reader it had the stronger one. Both still mean "safe to skip the
    re-run" — this is disclosure, not a new gate, and the exit codes are
    unchanged.

    **A record attempt that has not landed has its own two lines (#1178)**,
    ahead of the freshness verdict: :data:`RUNNING_LABEL` while its recorder is
    alive (with elapsed time against the last run's duration, as an estimate),
    and :data:`INTERRUPTED_LABEL` once it is gone. Both exit 1.

    ``wait`` blocks while a run is in progress — until its record lands, its
    recorder dies, or ``timeout`` seconds pass — then prints the verdict. Never
    called from a hook: a hook must not block on a suite.

    Exit codes:
      0  - tests are current; safe to skip re-running
      1  - tests are stale or no evidence, or a run is in progress
      75 - ``wait`` timed out with the run still in progress
           (``record_progress.WAIT_TIMEOUT_EXIT``)
    """
    from . import record_progress  # noqa: PLC0415 — lazy, as in record_in_progress

    limit = record_progress.WAIT_DEFAULT_SECONDS if timeout is None else timeout
    timed_out = False
    if wait:
        deadline = time.monotonic() + limit
        while True:
            # Each poll asks the process table afresh: the probe is memoised
            # per verdict, and a wait spans many.
            record_progress.forget()
            progress = _in_progress_now(project_dir)
            if progress is None or progress[0] == record_progress.GONE:
                break
            if time.monotonic() >= deadline:
                timed_out = True
                break
            time.sleep(record_progress.WAIT_POLL_SECONDS)
        record_progress.forget()
    progress = _in_progress_now(project_dir)
    if progress is not None:
        state, finding = progress
        label = INTERRUPTED_LABEL if state == record_progress.GONE else RUNNING_LABEL
        print(f"{label}: {finding}. {_cap(suite_remedy(project_dir).remedy)}")
        if timed_out:
            # Ends: a recorder this machine can check ends when its process
            # does, and one it cannot reads as interrupted past its bound.
            print(
                f"timed out after waiting {limit:g}s with the run still in progress — "
                "wait again (a longer --timeout if need be); do not start another run"
            )
            return record_progress.WAIT_TIMEOUT_EXIT
        return 1
    is_current, reason, clause = tests_are_current(project_dir)
    if is_current:
        label = CURRENT_TREE_LABEL if clause == "tree" else CURRENT_SESSION_LABEL
        print(f"{label}: {reason}")
    else:
        print(f"stale: {reason}. {_cap(suite_remedy(project_dir).remedy)}")
    # After the verdict, never instead of it: the saved run's flakes. Printed
    # whatever the verdict, since a stale green that passed only on retry is
    # still worth a backlog item, and never changing the exit code.
    for line in saved_flaky_lines(project_dir):
        print(line)
    return 0 if is_current else 1


def validate_evidence(project_dir: Path) -> int:
    """Schema-only check on ``.test-evidence.json``.

    Useful for CI / pre-commit hooks that want a fast schema sanity check
    without the freshness comparison ``test-status`` performs. Returns
    exit 0 only when the file exists, parses, and matches the required
    schema; exit 1 otherwise.

    **Schema-valid is not gate-passing, and a degraded record is where the two
    part company most sharply**: it is a well-formed record of a run that did
    not cover what its counts imply, so it is valid here and refused by both
    evidence readers. The success line names the flag rather than printing a
    bare ``valid``, so a caller that only reads this output cannot mistake a
    well-formed degraded record for a healthy one.
    """
    evidence_path = gitstate.get_prawduct_dir(project_dir) / ".test-evidence.json"
    if not evidence_path.is_file():
        print(f"missing: {evidence_path}", file=sys.stderr)
        return 1
    try:
        evidence = json.loads(evidence_path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(f"unreadable: {exc}", file=sys.stderr)
        return 1
    if not isinstance(evidence, dict):
        print("evidence is not a JSON object", file=sys.stderr)
        return 1
    ok, err = _validate_evidence_schema(evidence)
    if not ok:
        print(f"invalid: {err}", file=sys.stderr)
        return 1
    degraded = evidence.get("degraded")
    if isinstance(degraded, str) and degraded.strip():
        print(f"valid, and DEGRADED: {degraded.strip()}")
    else:
        print("valid")
    return 0


def _transfer_missing_input(transfer: dict) -> str:
    """The missing input of an unrunnable transfer diff, and how to supply it.

    #1002: "could not run" alone tells the reader the check is unavailable but
    not how to make it available. The producer names the tree objects its
    failed diff was asked about (``unresolved_trees``); this names them and the
    commands that check for and supply one. Empty when the producer named none,
    so a reason with no unrunnable diff behind it reads as before.
    """
    trees = [t for t in transfer.get("unresolved_trees") or [] if isinstance(t, str)]
    if not trees:
        return ""
    shown = ", ".join(t[:12] for t in trees[:4])
    if len(trees) > 4:
        shown += f", and {len(trees) - 4} more"
    return (
        f". The missing input is git tree object(s) {shown}: `git cat-file -t "
        "<id>` shows whether git holds one, and `git fetch origin` supplies one "
        "a remote holds (a base from a shallow or partial clone). A tree from a "
        "garbage-collected review snapshot cannot be restored; a review is then "
        "the route"
    )


def _transfer_advance_clause(transfer: dict) -> str:
    """What a granted transfer can say about the base advance: its size (or
    that it was unreadable), and, when the reviewed span changed more than the
    branch's own diff, that the extra files are the base's own bytes.

    "None of them yours" holds only with no surplus: a base merge inside the
    reviewed span (or a stacked branch reviewed from below its parent) puts
    some of the advance's files in that span, so the claim narrows to the
    branch's own diff and the surplus clause states what was checked."""
    advance = transfer.get("advance_files")
    surplus = transfer.get("surplus_files") or []
    if advance is None:
        clause = "the advance's own diff was unreadable, so its size is unknown"
    elif surplus:
        clause = f"the advance touched {len(advance)} judgeable file(s), none in the branch's own diff"
    else:
        clause = f"the advance touched {len(advance)} judgeable file(s), none of them yours"
    if surplus:
        clause += (
            f"; the reviewed span also changed {len(surplus)} surplus file(s), "
            "each byte-identical to the new base at its head"
        )
    return clause


def transfer_remedy(
    transfer: dict,
    tests_reason: "str | None",
    uncommitted: "list[str] | None" = None,
    *,
    untracked: "list[str] | None" = None,
    index_deleted: "list[str] | None" = None,
    suite_step: "SuiteStep | None" = None,
) -> str:
    """The remedy prose for a base-advance transfer that did not grant.

    ``suite_step`` is :func:`suite_remedy`'s answer for this worktree (#1178).
    When a suite run is already under way, its remedy — wait, from the one
    owner — replaces "run the suite", which would start a second run on top of
    the first; then the reader re-runs the gate.

    Both gates that attempt the transfer render this — the PR gate's `uncovered`
    block and the Stop gate's ``transfer_note`` — so the wording has one home
    and cannot drift at one site only, the same rule
    :func:`blocking_remedy_lines` states for the blocking remedy. It drifted
    before this had one home: the Stop-gate copy lost the closing sentence, so
    the same builder blocked at session end was told less than the one blocked
    at `/prawduct:pr create`, for the identical condition.

    Two conditions, and they prescribe opposite things:

    - ``tests_reason`` given → every transfer condition held except that no
      saved suite run has met this tree. The remedy is a suite run, which is the
      cheapest route the gate has; it names why timing is not the question.
    - ``tests_reason`` None → the check itself could not run. That is not
      evidence the gap is genuine work, and saying so is the whole point: an
      unavailable check reading as a finding is the fail-open shape inverted.

    ``uncommitted`` (the PR gate's only) names suite-coupled paths the working
    tree holds against HEAD. With any of them present, "run the suite and
    record" cannot reach the state: the run records the working tree, which
    those paths make differ from HEAD on exactly what the suite match reads, so
    the remedy repeated in this tree denies again. The route that reaches it is
    to set them aside, run and record against a tree that IS HEAD, re-run the
    gate, and restore them — safe because the PR gate's verdict never read those
    paths. ``untracked`` is the subset git does not track, which ``git stash
    push -- <path>`` refuses without ``--include-untracked``; ``index_deleted``
    is the subset the index has deleted (a ``git rm``, a ``git mv``'s old name),
    which it refuses under any flag — so with one present the route sets the
    whole working tree aside, which also reaches HEAD. The Stop gate
    passes neither: its target is the working tree, so a run there does meet it.

    Returned as one paragraph without a severity prefix or indentation — each
    caller owns how it announces the line.
    """
    if tests_reason is None:
        return (
            f"the base-advance transfer check could not run ({transfer['reason']}) — "
            "that is not a finding that this gap is genuine work, only that the "
            "cheap check was unavailable" + _transfer_missing_input(transfer)
        )
    surplus = transfer.get("surplus_files") or []
    carried = (
        f"; that span's {len(surplus)} other file(s) are the new base's own bytes"
        if surplus else ""
    )
    lead = (
        f"the branch's own diff is byte-identical to the span review "
        f"{transfer['prior_fact_id']} already covered ({len(transfer['files'])} "
        f"judgeable file(s){carried}), and the base advance touched none of them — the ONLY "
        "condition denying the transfer is that no saved suite run has met this "
        f"tree ({tests_reason})."
    )
    if suite_step is not None and suite_step.state == SUITE_RUNNING:
        return (
            f"{lead} A suite run is already under way: {suite_step.remedy}. Then "
            "re-run this gate: if the run met this tree, the coverage transfers and "
            "no review is needed."
        )
    # A red or degraded saved run owes more than a re-run — fix the failures,
    # or run uncontended — and the verdict reason above is the finding only,
    # so the owner's clause is the one place that says so, on every route.
    owed = suite_step is not None and suite_step.state in (SUITE_FAILING, SUITE_DEGRADED)
    if uncommitted:
        flag = "--include-untracked" if untracked else ""
        paths = " ".join(shlex.quote(p) for p in uncommitted)
        if index_deleted:
            # `git stash push -- <path>` refuses a path the index deleted, so
            # no pathspec names this set: the whole working tree goes aside.
            deleted = " ".join(shlex.quote(p) for p in index_deleted)
            aside = (
                f"Set the whole working tree aside (`git stash push{' ' + flag if flag else ''}` "
                f"— a path list cannot name {deleted}, which the index has "
                "deleted and `git stash push -- <path>` refuses)"
            )
        else:
            aside = f"Set them aside (`git stash push {flag + ' ' if flag else ''}-- {paths}`)"
        return (
            f"{lead} {len(uncommitted)} suite-coupled path(s) are uncommitted, so a "
            "suite run in this working tree records the working tree, not HEAD, and "
            f"cannot meet it. {aside}, "
            + (suite_step.remedy if owed else "run the suite, `prawduct-hook test-evidence record`")
            + ", re-run the gate, then `git stash pop`: the coverage transfers "
            "and no review is needed. Re-running on the same committed HEAD is safe "
            "because this gate's verdict never read those paths."
        )
    run = _cap(suite_step.remedy) if owed else "Run the suite and `prawduct-hook test-evidence record`"
    return (
        f"{lead} {run}, then re-run: the coverage transfers and no review is needed. The "
        "suite is what vouches for the reviewed diff meeting the advanced base — a "
        "run from earlier in this session does not, which is why timing is not what "
        "is checked here."
    )


#: The fix order, stated once. Every directive that tells a builder how to land
#: fixes composes it — :func:`blocking_remedy_lines` here and the review-close
#: directives in ``critic_consolidate`` — so no carrier can state a different
#: order: fix in the working tree, verify the UNCOMMITTED fixes, then commit. Committing first
#: leaves a clean tree, and mid-plan inference then has no uncommitted fix to
#: anchor a verify pass on.
FIX_ORDER = (
    "make the fixes in the working tree, run one `/prawduct:critic"
    " verify-resolutions` over the uncommitted fixes, then land them in one commit"
)
#: How to make a fix that does not open the next round (#731), kept beside
#: :data:`FIX_ORDER` and NOT inside it: FIX_ORDER is also printed unwrapped by
#: :func:`blocking_remedy_lines`. Composed by ``critic_consolidate.next_action_line``
#: into the two closes that tell the builder to fix — the blocking arm and the
#: fix tail — and no other carrier restates it. One act per cascade shape.
BLAST_RADIUS_CHECK = (
    " Before the verify pass, check each fix's dependents: a changed signature,"
    " return type or raised error → grep every caller; an added or changed"
    " output, field or surface → check the contract that governs it, including"
    " one this branch added; a reordered, tightened or removed guard → name"
    " what it no longer reaches."
)
#: The one exception to :data:`FIX_ORDER`, kept beside it: after a boundary
#: `cumulative`, inference's rule 1b recognizes a committed fix.
FIX_ORDER_AFTER_CUMULATIVE = (
    "(A fix committed after a `cumulative` still infers that pass; which tree it"
    " then grades: review-cycle.md § Verify-resolutions anchoring and demotion.)"
)
#: What closes a coverage gap after a fix — the post-fix coverage rule's one
#: operator-facing home (#723). Both code carriers compose it: the blocking
#: remedy (:func:`blocking_remedy_lines`, so the PR gate and the Stop hook) and
#: the PR gate's ``uncovered`` remedy. The prose carriers (the PR and Critic
#: skills, ``building.md``) cite the derivation instead of restating it.
#:
#: It is keyed on what a pass PRINTS about work it left out — ``NOT REVIEWED:``
#: from the exit-3 refusal, ``NOT in the reviewed scope`` from
#: ``critic_consolidate._dirty_anchor_note`` — never on a prediction of WHICH
#: tree the pass anchored. That discriminator is derived once, in
#: ``review-cycle.md`` § Verify-resolutions anchoring and demotion, beside the
#: code that computes it (``critic_consolidate.begin_review``). So a correction
#: to the operator sentence edits this string alone, and a correction to the
#: discriminator does not reach it. Printed unwrapped: it carries backticked
#: commands, and a wrap inside one hands the reader half a command.
POST_FIX_COVERAGE = (
    "A pass over uncommitted work covers the tree it graded: commit that tree"
    " verbatim and no further pass is owed, while a selective or further-edited"
    " commit leaves a delta no review saw, which one `/prawduct:critic"
    " verify-resolutions` over it closes. If a pass named uncommitted files it"
    " left out (`NOT REVIEWED:`, or `NOT in the reviewed scope`) or could not"
    " compute them (`UNVERIFIED:`, or `could NOT be computed`), they are"
    " unreviewed: commit them, then run verify-resolutions over the delta that"
    " appears. Which tree a pass grades: `review-cycle.md` § Verify-resolutions"
    " anchoring and demotion."
)


def blocking_remedy_lines(
    unresolved: "list[dict] | None",
    project_dir: "Path | None" = None,
    facts: "list[dict] | None" = None,
) -> list[str]:
    """The whole remedy a blocking verdict prescribes, as unindented lines.

    Both blocking messages render this — this module's PR gate and the Stop
    hook's — so the wording has one home and cannot drift at one site only.
    Each caller owns nothing but its own indentation.

    The standard remedy states the whole golden path, not just the command.
    Naming only "fix them, then verify" leaves the batching to the operator,
    and the loop that actually costs rounds is fix-commit-verify per finding:
    each commit extends HEAD, so each one buys a fresh round whose demoted
    observations tempt the next fix. Fixing everything in the working tree and
    verifying once is sound (``review-cycle.md`` § Verify-resolutions anchoring
    and demotion derives why), and the verified tree is what gets committed. The
    order is composed from :data:`FIX_ORDER` and what committing then owes from
    :data:`POST_FIX_COVERAGE`, their one homes, not restated here.

    A superseded blocker is one carried by a review fact no verify-resolutions
    pass will ANCHOR to again (``coverage_algebra._verify_anchor_id``). Whether
    a verify pass can still clear it depends on whether its roll-call NAMES
    it, and since #334 the roll-call names every blocker the gate's own
    composition counts at the pass's anchor tree
    (``critic_consolidate.carried_blocking`` over ``coverage.open_blockers``).
    So with ``project_dir`` given, a superseded entry that composition counts
    is REACHABLE (:func:`_roll_call_review_ids`) — the standard remedy clears
    it, and the message says the roll-call names it. Only one it does not
    count is STRANDED: no pass will name it again, and the state clears only
    through a spanning review. Without ``project_dir``, or when the answer
    cannot be derived, every superseded entry reads as stranded — the
    pre-#334 advice, which costs a round but never names a route that cannot
    work. ``facts`` is the store the caller already read, else it is read here
    (only when some entry is superseded).

    - none stranded → the standard golden-path remedy, plus one line naming
      the earlier-round blockers the roll-call carries, if any.
    - some stranded → that, then the exception.
    - **all** stranded → the spanning review LEADS. Appending the exception
      after "run verify-resolutions" would hand the operator the one route
      that cannot work as their first instruction, which is the original
      defect in its total case rather than a fix for it.

    Advice, not verdict: a superseded blocker blocks exactly as hard as any
    other, and no exit code moves.
    """
    entries = [e for e in (unresolved or []) if isinstance(e, dict)]
    # The fix-order and post-fix lines are never wrapped: each carries a
    # backticked command, and a wrap inside it hands the reader half a command.
    standard = [
        f"Fix them: {FIX_ORDER}.",
        "The pass records the resolution facts, so this same evidence then passes",
        "with no full re-review.",
        POST_FIX_COVERAGE,
    ]
    superseded = [e for e in entries if e.get("superseded")]
    if not superseded:
        return standard
    reachable = _roll_call_review_ids(project_dir, facts)
    carried = [e for e in superseded if e.get("review_id") in reachable]
    if carried:
        noun, verb = ("finding", "sits") if len(carried) == 1 else ("findings", "sit")
        standard = standard + [
            f"{len(carried)} {noun} above {verb} on an earlier review round of this",
            "branch: run verify-resolutions; its roll-call names these.",
        ]
    n = len(superseded) - len(carried)
    if not n:
        return standard

    spanning = [
        "Fix them, then run /prawduct:critic cumulative — a review spanning the",
        "whole interval supplies a clean path when it records nothing blocking.",
    ]
    if n == len(entries):
        lead = (
            "Superseded: the blocker above sits on an earlier review round"
            if n == 1
            else f"Superseded: all {n} blockers above sit on earlier review rounds"
        )
        return [f"{lead} that no verify-resolutions pass will name again."] + spanning

    noun, verb = ("finding", "belongs") if n == 1 else ("findings", "belong")
    return standard + [
        f"Superseded: {n} {noun} above {verb} to an earlier review round that no",
        "verify-resolutions pass will name again. For those, run",
        "/prawduct:critic cumulative instead — a review spanning the whole",
        "interval supplies a clean path when it records nothing blocking.",
    ]


def _roll_call_review_ids(
    project_dir: "Path | None", facts: "list[dict] | None"
) -> "set[str]":
    """The review ids a ``verify-resolutions`` roll-call names blockers of, or
    the empty set when there is no ``project_dir`` or the answer cannot be
    derived — which :func:`blocking_remedy_lines` reads as "stranded", its
    pre-#334 advice.

    The roll-call names every blocker the gate's composition counts at the tree
    the pass anchors on (``critic_consolidate.carried_blocking`` over
    ``coverage.open_blockers``), and the pass anchors on the branch's newest
    review — so this asks the same owner the same question, at
    ``coverage.newest_review_tree`` of the branch's review set
    (``coverage.branch_review_ids``). Not the set's membership: a set member
    whose blocker that composition no longer counts is named by no roll-call,
    and one the composition counts from outside the set (a review standing at
    the merge base) is."""
    if project_dir is None:
        return set()
    if facts is None:
        read = evidence.read_facts(project_dir)
        if read.get("status") == "error":
            return set()
        facts = read.get("facts") or []
    branch = coverage.branch_review_ids(project_dir, facts)
    if branch.get("status") != "ok":
        return set()
    answer = coverage.open_blockers(
        project_dir, facts, coverage.newest_review_tree(facts, branch["review_ids"])
    )
    if answer.get("status") != "ok":
        return set()
    return {b.get("review_id") for b in answer["blockers"]}


def check_branch_pushed(project_dir: Path, branch: str | None = None) -> int:
    """Pre-merge gate: the branch about to be merged must be fully pushed.

    The gates around it all validate a ref that agrees with itself — the coverage and
    cumulative-Critic gates read local HEAD, CI grades the pushed tip — while the merge
    takes what is on the remote. A commit made after the last push, very often the
    change-log entry a review just forced, is therefore absent from the merge with every
    signal green. Observed 2026-09-12: a PR merged one commit short and the only thing
    that noticed was ``git branch -d`` refusing the delete, after the merge, when the
    remedy had become a second PR against a protected branch.

    ``branch`` names the subject; ``None`` means the checked-out one. A merge flow names
    the PR's branch, because an unscoped answer there is worse than none — a green
    verdict about the integration branch reads as the PR being pushed.

    Reads :func:`lib.gitstate.branch_push_state` and holds no git calls of its own beyond
    naming the push remote for the one remedy that needs it. That probe's docstring owns
    what the question *is* — including why it is answered from this clone rather than
    from the remote, and what therefore remains the caller's ``gh pr view --json
    headRefOid`` comparison to answer.

    Exit 0 — ``pushed``, naming the ref that answered and the bound on the answer, or
    ``no-local-branch``, where the named branch is not in this clone and so has no local
    commit a merge could drop.

    Exit 1 — the state was read and the branch is not fully pushed:
    ``unpushed-commits`` (the reported defect), ``local-behind-remote``, ``diverged``,
    ``no-upstream``, ``upstream-ref-missing``. A push, or an integrate-then-push, is the
    fix in every one, which is what the CLI-gate channel's 1 already promises.

    Exit 3 — the subject could not be read: ``detached-head`` (no branch, so nothing to
    be pushed) or ``git-failed``. Per ``api-contract.md`` § Error Model's standing rule,
    folding these into 0 would report a clean bill off a check that never ran, and
    folding them into 1 would hand the caller a push that cannot apply. **All three
    non-zero outcomes block** — the split buys the caller an accurate remedy, not a
    different decision.
    """
    state = gitstate.branch_push_state(project_dir, branch)
    kind = state["state"]
    branch = state["branch"]
    upstream = state["upstream"]
    local = state["local_sha"][:12]
    upstream_sha = state["upstream_sha"][:12]

    if kind == "pushed":
        print(
            f"pushed: {upstream} is at {branch} ({local}) — every commit on {branch} is "
            "on the remote as far as this clone knows. That the remote has not moved "
            "underneath it is a separate question, and a network one."
        )
        return 0

    if kind == "no-local-branch":
        print(
            f"no-local-branch: {branch} is not a branch in this clone, so it holds no "
            "local commit that a merge could drop. That is all this says — whether the "
            "remote head is the commit that was reviewed is the `headRefOid` comparison, "
            "and it is still owed."
        )
        return 0

    if kind == "unpushed-commits":
        print(
            f"unpushed-commits: {state['ahead']} commit(s) on {branch} are not on "
            f"{upstream} ({branch} {local}, {upstream} {upstream_sha}). The merge takes "
            "what is on the remote, so these would be DROPPED silently. Run "
            "`git push`, then re-run this check.",
            file=sys.stderr,
        )
        return 1

    if kind == "local-behind-remote":
        print(
            f"local-behind-remote: {upstream} is {state['behind']} commit(s) ahead of "
            f"{branch} ({upstream} {upstream_sha}, {branch} {local}). The merge would take "
            "commits that no gate here has validated. Pull, re-run the gates over the "
            "tree that results, and push that — never force-push, which rewrites the "
            "commits the review coverage was recorded against and reopens the gap.",
            file=sys.stderr,
        )
        return 1

    if kind == "diverged":
        print(
            f"diverged: {branch} and {upstream} each carry commits the other lacks "
            f"({state['ahead']} local, {state['behind']} remote; {branch} {local}, "
            f"{upstream} {upstream_sha}). Integrate the remote side, re-run the gates "
            "over the merged tree, and push that — never force-push, which rewrites "
            "the commits the review coverage was recorded against and reopens the "
            "gap.",
            file=sys.stderr,
        )
        return 1

    if kind == "no-upstream":
        # The remedy names the repo's actual push remote. Printing a literal `origin`
        # would be the one assumption this gate was built not to make: the probe reads
        # the branch's configured upstream precisely so a repo whose remote is named
        # otherwise gets an answer, and a remedy naming a remote it lacks undoes that.
        remote = gitstate.push_remote(project_dir)
        print(
            f"no-upstream: {branch} has no upstream configured, so nothing here says "
            f"what a merge of it would take. Run `git push -u {remote} "
            f"{branch}` — safe on a branch that is already on the remote, and it is "
            "what makes this answerable next time.",
            file=sys.stderr,
        )
        return 1

    if kind == "upstream-ref-missing":
        print(
            f"upstream-ref-missing: {branch} is configured to track {upstream}, but "
            "that ref does not exist here — never fetched, or the remote branch was "
            "deleted (the shape a branch reused after its PR merged lands in). Run "
            "`git push` to recreate it, or `git fetch` if you expect it to be there. "
            f"({state['detail']})",
            file=sys.stderr,
        )
        return 1

    if kind == "detached-head":
        print(
            f"detached-head: HEAD is at {local} with no branch checked out and none "
            "named, so there is no branch whose push state can be read and nothing a "
            "push would send. Check out the branch this PR names, or pass it as the "
            "argument, and re-run.",
            file=sys.stderr,
        )
        return 3

    print(
        f"git-failed: could not read this repository's push state ({state['detail']}). "
        "Nothing was checked — confirm by hand that the remote head is the commit you "
        "mean to merge before merging.",
        file=sys.stderr,
    )
    return 3


def check_cumulative_critic(project_dir: Path) -> int:
    """Structural gate for ``/prawduct:pr create`` — Q1, answered by
    composition (kernel-v3-evidence-design.md D6, chunk 04): does composed
    review coverage span ``merge-base(base_branch, HEAD)`` → ``HEAD`` *by
    tree*, with zero unresolved blocking findings on the path?

    Evidence is review/resolution facts in the shared store
    (``lib.evidence``); the verdict is ``coverage_algebra.coverage_verdict``
    over them. No mode label is consulted (CRT-J4PM: chunk + cumulative +
    final facts compose identically), no file mtime is compared, and
    ``.critic-findings.json`` is never read (D7). A review recorded
    pre-commit vouches for the verbatim commit because the commit carries
    the reviewed tree (D3) — so squash-merges stay covered, while a rebase
    leaves a gap composition cannot close (one case of which the transfer
    below closes by computation instead).

    Exit 0 — covered. Exit 1 — anything else, with the specific reason and
    a copy-pasteable remedy on stderr:

    - ``schema-ahead`` — a fact from a newer plugin exists; update the
      plugin before trusting any verdict (C9 tier 3, fail closed).
    - ``blocking`` — coverage composes but carries unresolved BLOCKING
      findings (listed): fix them all in the working tree, then ONE
      ``/prawduct:critic verify-resolutions`` records the resolution facts —
      the same evidence then passes with no full re-review, and the verified
      tree is what gets committed. A blocker on an earlier review round of
      this branch rides the same route — the verify pass's roll-call names
      it (#334). A finding the message marks *superseded* is the exception,
      and the message says so: the verify roll-call does not name it (its
      round is outside this branch's review set, or the gate's composition at
      the anchor does not count it), so it clears only through a spanning
      ``/prawduct:critic cumulative``. When EVERY
      blocker is superseded the message leads with that route instead
      (:func:`blocking_remedy_lines`).
    - ``uncovered`` — no evidence path composes: run ``/prawduct:critic
      cumulative``. If a pre-commit review was followed by a SELECTIVE
      commit (only part of the reviewed state committed), the commit's
      tree was never reviewed — ``/prawduct:critic verify-resolutions``
      reviews that delta and closes the gap.

    One computed exception precedes that verdict: when the span went uncovered
    only because the BASE ADVANCED, coverage **transfers** — decided by
    :func:`base_advance_transfer`, with the conditions and their rationale in
    :func:`coverage.diagnose_base_advance_transfer` and
    :func:`suite_vouches_for_tree`, which own them. All hold → exit 0
    with the transfer named, and the firing recorded
    (:func:`record_transfer_grant` — the transfer's yield has to be countable).
    Any unverifiable → no transfer and the remedy above stands unchanged,
    because authority fails closed.

    A second, after the transfer and only under ``boundary_review: per_release``:
    a blocker-free fix tail is **deferred** to the release check
    (:func:`fix_tail_deferral`) → exit 0, ``satisfied (fix tail deferred to the
    release)`` on stdout and a ``NOTE:`` on stderr naming the review, the tail's
    files and the release check that owes them a read. Never for a BLOCKING
    finding, and never coverage.

    Composed verdicts are memoized across calls (:mod:`verdict_cache`), because
    the gate is polled several times a session and a cold verdict pays for its
    composition and for every tree key the clone has not memoized yet. The wrapper exists to make the flush unconditional: the body has
    four exit paths, three of them failures, and a memo that only persisted on
    success would leave exactly the repeated-poll case it was built for
    uncached.
    """
    read = evidence.read_facts(project_dir)
    cache = verdict_cache.VerdictCache.for_read(project_dir, read)
    try:
        return _cumulative_critic_verdict(project_dir, read, cache)
    finally:
        # A memo that silently stops working is indistinguishable from one that
        # was never built, and the symptom — every call back on the cold path —
        # reads as "the gate is slow again" with nothing to point at.
        # Attributed on the DEGRADED paths only: a working memo says nothing,
        # because a line printed on every successful gate call is noise that
        # trains the reader to skip the block where real remedies live.
        if not cache.enabled:
            print(
                "NOTE: the coverage-verdict memo is inert (no readable evidence "
                "store), so this verdict was computed cold and the next call will "
                "be too.",
                file=sys.stderr,
            )
        elif not cache.flush() and cache.misses:
            print(
                "NOTE: the coverage-verdict memo could not be saved, so the "
                f"{cache.misses} verdict(s) computed here will be recomputed on "
                "the next call. The verdict itself is unaffected.",
                file=sys.stderr,
            )


def fix_tail_deferral(
    project_dir: Path,
    facts: "list[dict]",
    base_tree: str,
    tip_tree: str,
    merge_base: str,
    verdict_fn,
    *,
    tip: str = "HEAD",
    base_tip: "str | None" = None,
    why: "list[str] | None" = None,
) -> "dict | None":
    """May the uncovered span ``base_tree`` → ``tip_tree`` merge now, its fix
    tail owed to the release check rather than to a verify round? (#1222, #1232
    decisions 1 and 5.) The one predicate: the PR gate (:func:`_branch_coverage`)
    and the Stop gate ask it of a live branch (``tip`` is ``HEAD``; the Stop
    gate's ``tip_tree`` is the working tree), and the release's
    boundary-coverage op asks it of a merged branch (``tip`` is the merge's
    second parent, ``base_tip`` its first), so all three read one span one way.

    A DEFERRAL, never coverage: nothing composes over the tail, and the release
    check reads it not covered (``tail-deferred``) until a release batch review
    has read it. Every condition must hold, and each is asked here:

    1. **The policy is ``per_release``**, read where a governance change cannot
       supply its own authority: for a live branch
       :func:`review_lane.boundary_review_policy` (the merge-base with the
       repo's integration branch, its tip, and the working tree); for a merged
       one, the merge-base, the merge's first parent and the tip.
    2. **The tail is fix churn** by :func:`coverage.diagnose_fix_churn`: an
       anchor review taken on this branch after the merge-base, coverage
       composing base → anchor with no blocker, and every judgeable file of the
       tail named by that review's findings (file-level evidence, which is why
       this defers and never grants).
    3. **No BLOCKING finding stands on the branch.** No review whose head tree
       is a tree of the branch (merge-base..tip, or ``tip_tree``) carries an
       unresolved blocker. Condition 2 already refuses a blocked anchor or a
       blocked prefix; this one also refuses a blocker recorded by a review the
       composition never walked (one at the tip itself, say), because a
       BLOCKING finding never defers.
    4. **No tail path is a risk surface** (:func:`risk.paths_touch_held_risk_surface`,
       every path the tail changes, judgeable or not, against the surfaces this
       checkout, the merge-base and the base's tip declare, the repo's
       integration branch included for a stacked unit, so a branch cannot
       remove one): a tail on a risk surface still buys its verify round.

    Returns None when it does not defer, including whenever something could not
    be read (a relaxation that cannot be evaluated relaxes nothing). Otherwise
    ``{"fact_id", "files" (the tail's judgeable files), "path" (the review ids
    composing base → anchor, with the anchor), "warning", "note"}``.

    Never raises: it sits on the PR gate's and inference's path, which must
    answer when a relaxation cannot be evaluated. A crash is None, and a caller
    that passes ``why`` gets one sentence saying so, so it can say the deferral
    never got a look rather than read as "not a fix tail".
    """
    try:
        return _fix_tail_deferral(
            project_dir, facts, base_tree, tip_tree, merge_base, verdict_fn, tip, base_tip
        )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- a relaxation that cannot be evaluated relaxes nothing
        if why is not None:
            why.append(f"the fix-tail deferral could not be evaluated ({type(exc).__name__}: {exc})")
        return None


def _fix_tail_deferral(project_dir, facts, base_tree, tip_tree, merge_base, verdict_fn, tip,
                       base_tip=None):
    """:func:`fix_tail_deferral`'s body, which may raise; see it for the contract."""
    from . import review_lane, risk  # noqa: PLC0415 — lazy: only a per_release repo reaches past condition 1

    if tip == "HEAD":
        if not review_lane.boundary_review_policy(project_dir).per_release:
            return None
    elif not review_lane.boundary_review_policy_of_merge(project_dir, merge_base, tip,
                                                         base_tip).per_release:
        return None

    churn = coverage.diagnose_fix_churn(
        project_dir, facts, tip_tree, base_tree, merge_base, verdict_fn, tip=tip
    )
    if churn is None or churn.get("status") != "churn":
        return None
    anchor = next(
        (f for f in facts if f.get("kind") == "review" and f.get("id") == churn["fact_id"]),
        None,
    )
    anchor_tree = ((anchor or {}).get("body") or {}).get("head_tree")
    if not anchor_tree:
        return None

    rc, trees, _err = evidence.run_git(project_dir, "log", "--format=%T", f"{merge_base}..{tip}")
    if rc != 0:
        return None
    branch_trees = set(trees.split()) | {tip_tree}
    resolved = coverage_algebra.resolution_index(facts)
    for fact in facts:
        if fact.get("kind") != "review":
            continue
        if ((fact.get("body") or {}).get("head_tree")) not in branch_trees:
            continue
        if coverage_algebra.unresolved_blocking(fact, resolved):
            return None

    # Renames off, so a risk surface the tail renamed away is matched by its old path.
    tail = evidence.tree_diff(project_dir, anchor_tree, tip_tree, renames=False)
    if tail is None:
        return None
    # Risk surfaces as the integration branch held them too (the merge-base,
    # and the base's tip or the merged branch's tip and the merge's first
    # parent), so a branch cannot rewrite its own surfaces to buy the deferral.
    # A live branch also reads the repo's integration branch, never only a
    # stacked unit's own base, which an unmerged branch can rewrite.
    held_at = ((merge_base, *review_lane.integration_revs(project_dir)) if tip == "HEAD"
               else (merge_base, base_tip, tip))
    touched, _why = risk.paths_touch_held_risk_surface(
        project_dir, gitstate.get_prawduct_dir(project_dir), tail, held_at
    )
    if touched:
        return None

    upstream = verdict_fn(facts, base_tree, anchor_tree)
    path = [s["id"] for s in upstream.get("path") or [] if s.get("kind") == "review"]
    return {
        "fact_id": churn["fact_id"],
        "files": churn["delta_files"],
        "path": path + ([churn["fact_id"]] if churn["fact_id"] not in path else []),
        "warning": churn["warning"],
        "note": churn["note"],
    }


def fix_tail_deferral_note(deferral: dict) -> str:
    """The sentence both gates print when :func:`fix_tail_deferral` defers: the
    review, the tail's files, and the release check that now owes them a read.
    One home, so the PR gate and the Stop gate cannot describe one deferral two
    ways."""
    files = deferral["files"]
    shown = ", ".join(files[:4]) + (f" (+{len(files) - 4} more)" if len(files) > 4 else "")
    return (
        f"boundary_review is per_release, so this fix tail is DEFERRED to the "
        f"release, not covered: no review has read {shown} since review "
        f"{deferral['fact_id']} ({deferral['warning']} warning + {deferral['note']} "
        f"note finding(s), 0 unresolved BLOCKING). The release check "
        f"(`prawduct-hook check-boundary-coverage`) reads it `tail-deferred` "
        f"until a release batch review (`/prawduct:critic cumulative` on the integration "
        f"branch's own checkout at its tip, with a clean tree) has read it."
    )


def branch_coverage_verdict(
    project_dir: Path, *, record_grants: bool = False, read: "dict | None" = None
) -> dict:
    """:func:`check_cumulative_critic`'s verdict as DATA — the same span, the
    same composition, the same base-advance transfer, with no printing and no
    exit code.

    It exists because a second surface needs the branch-level answer and must
    not compute its own. ``critic_consolidate`` joins it onto a clean
    ``verify-resolutions`` close, where *this delta is clean* and *this branch
    is covered* are different claims and only the first is that review's to
    make. Two implementations of "is the branch covered" would disagree the
    first time either moved, and the copy the builder reads while deciding what
    to report is the advisory one — the worse half to be stale
    (``architecture.md`` § every fact has one home).

    ``record_grants`` defaults False for the reason it does on
    :func:`_merge_base_verdict`: recording a transfer's yield belongs to the
    authority that spent it. An advisory read appending one would file a grant
    under a gate that never ran.

    ``read`` is a :func:`evidence.read_facts` result the caller already holds
    (inference threads its one read), else the store is read here.

    Returns what :func:`_branch_coverage` documents, minus the private
    rendering context: a caller that wants the answer never sees the memo
    closures the printer needs.
    """
    if read is None:
        read = evidence.read_facts(project_dir)
    cache = verdict_cache.VerdictCache.for_read(project_dir, read)
    try:
        answer = _branch_coverage(
            project_dir, read, cache, record_grants=record_grants
        )
    finally:
        # Best-effort by contract (:meth:`VerdictCache.flush`) and worth doing
        # even from an advisory read: the builder's next `check-cumulative-critic`
        # asks this exact question of this exact store, so a memo warmed here is
        # the difference between that call being instant and paying the cold
        # composition twice.
        cache.flush()
    return {k: v for k, v in answer.items() if not k.startswith("_")}


def _branch_coverage(
    project_dir: Path, read: dict, cache, *, record_grants: bool
) -> dict:
    """Compose coverage over ``merge-base(base_branch, HEAD)`` → ``HEAD`` and
    return the verdict as data. Renders nothing: each caller writes it for its
    own audience.

    ``status`` is one of:

    - ``store-precheck`` — the store refuses to be graded at all (schema-ahead
      and friends). ``precheck`` carries the ``(status, reason)`` pair.
    - ``no-base`` / ``no-head`` — the span itself could not be resolved.
    - ``covered`` — a path composes with 0 unresolved blocking.
    - ``blocked`` — a path composes but carries unresolved BLOCKING findings.
    - ``transferred`` — uncovered by composition, granted by the base-advance
      transfer; ``transfer`` and ``tests_reason`` say what vouched.
    - ``deferred`` — uncovered by composition, no transfer, and the fix tail
      after a blocker-free review is deferred to the release check
      (:func:`fix_tail_deferral`, per_release only). Not coverage: the gate
      passes, and ``deferral`` names the review and the tail's files a release
      batch review owes a read. A reader that does not know this status must
      not read it as covered.
    - ``uncovered`` — nothing composes, no transfer holds and nothing defers.
      ``transfer_stale`` is the near-miss reason when byte identity held and
      the suite did not.

    Keys prefixed ``_`` are the rendering context: the verdict closure built
    over this invocation's diff/key memos. They are returned rather than
    rebuilt by the caller because rebuilding discards the diff memo this call
    already filled, and re-pays each ``git diff`` in it.
    """
    precheck = _store_precheck(read)
    if precheck is not None:
        return {"status": "store-precheck", "precheck": precheck}

    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return {"status": "no-base", "resolved": resolved}
    base_tree = resolved["tree"]
    rc, head_tree, err = evidence.run_git(project_dir, "rev-parse", "HEAD^{tree}")
    if rc != 0 or not head_tree:
        return {"status": "no-head", "resolved": resolved, "error": err}

    # Every cached ANSWER is read after the schema-ahead precheck above, and
    # that ordering is the contract: a fact from a newer plugin must block
    # before anything replays a verdict, or the block becomes skippable by
    # having asked the same question once before. (The cache OBJECT is built by
    # the caller, from the same `read_facts` result the precheck grades — it
    # opens nothing and decides nothing.)
    diff_fn = _cached_diff_fn(project_dir)
    key_fn = _tree_key_fn(project_dir)

    def verdict_fn(facts: list[dict], base: str, target: str) -> dict:
        return cache.verdict(facts, base, target, diff_fn, key_fn)

    common = {
        "resolved": resolved,
        "base_tree": base_tree,
        "head_tree": head_tree,
        "_verdict_fn": verdict_fn,
        "_diff_fn": diff_fn,
    }
    verdict = verdict_fn(read.get("facts", []), base_tree, head_tree)

    if verdict["status"] in ("covered", "blocked"):
        return {"status": verdict["status"], "verdict": verdict, **common}

    # A base advance moves the span's START node, so a branch whose own diff did
    # not move a byte reads as uncovered and buys a full re-review. Attempt the
    # transfer BEFORE anything is rendered: when it holds this is a pass, and
    # the remedy block the printer would otherwise write describes a problem the
    # operator does not have. Condition 3 lives in this module rather than in
    # the diagnosis because the test evidence is this module's — and because the
    # near miss (byte identity holds, the suite has not met the merged tree) has
    # a remedy worth naming: a suite run, which is minutes against a
    # cumulative's tens of them. The decision is :func:`base_advance_transfer`'s,
    # shared with the Stop gate and the release op.
    decided = base_advance_transfer(
        project_dir,
        read.get("facts", []),
        base_tree,
        head_tree,
        diff_fn,
        verdict_fn,
        suite_tree=head_tree,
        branch_commits=coverage.branch_commits(project_dir, resolved.get("merge_base")),
    )
    transfer, tests_reason = decided["transfer"], decided["tests_reason"]
    if decided["decision"] == TRANSFER_GRANTED:
        if record_grants:
            record_transfer_grant(
                project_dir,
                read.get("facts", []),
                transfer,
                base_tree,
                head_tree,
                _PR_GATE,
            )
        return {
            "status": "transferred",
            "verdict": verdict,
            "transfer": transfer,
            "tests_reason": tests_reason,
            **common,
        }
    # The transfer failed: a blocker-free fix tail may still merge, owed to the
    # release check (per_release only). Asked after the transfer, the order the
    # release op reads a merged span in too.
    why: list[str] = []
    deferral = fix_tail_deferral(
        project_dir,
        read.get("facts", []),
        base_tree,
        head_tree,
        resolved.get("merge_base", ""),
        verdict_fn,
        why=why,
    )
    if deferral is not None:
        return {"status": "deferred", "verdict": verdict, "deferral": deferral, **common}
    return {
        "status": "uncovered",
        "verdict": verdict,
        "transfer": transfer,
        # Said by the printer, so a deferral that never got a look does not read
        # as one that looked and found no fix tail.
        "deferral_unavailable": why[0] if why else None,
        # The near miss: byte identity held and the suite had not met the tree.
        "transfer_stale": tests_reason if decided["decision"] == TRANSFER_SUITE_STALE else None,
        **common,
    }


def _cumulative_critic_verdict(project_dir: Path, read: dict, cache) -> int:
    """:func:`check_cumulative_critic`'s body; see it for the contract.

    The composition is :func:`_branch_coverage`'s and this function only
    renders it — including every diagnosis below, which is advice about a
    verdict already reached rather than an input to it."""
    answer = _branch_coverage(project_dir, read, cache, record_grants=True)
    status = answer["status"]

    if status == "store-precheck":
        pstatus, reason = answer["precheck"]
        print(f"{pstatus}: {reason}", file=sys.stderr)
        return 1

    if status == "no-base":
        resolved = answer["resolved"]
        remedy = {
            "resolve-base": (
                " — cannot determine the PR span. Fix base_branch in "
                "project-state.yaml (or fetch the base) and re-run."
            ),
            "merge-base": ". Re-run once the branch shares history with its base.",
        }.get(resolved.get("step", ""), ".")
        print(f"no-base: {resolved['reason']}{remedy}", file=sys.stderr)
        return 1

    if status == "no-head":
        print(
            f"no-head: cannot resolve HEAD^{{tree}} ({answer['error']}).",
            file=sys.stderr,
        )
        return 1

    resolved = answer["resolved"]
    base_tree = answer["base_tree"]
    head_tree = answer["head_tree"]
    verdict_fn = answer["_verdict_fn"]
    verdict = answer["verdict"]

    if status == "covered":
        steps = verdict.get("path", [])
        reviews = sum(1 for s in steps if s.get("kind") == "review")
        free = sum(1 for s in steps if s.get("kind") == "free")
        detail = (
            f"{reviews} review fact(s) + {free} free edge(s)"
            if steps
            else "empty span (base tree == HEAD tree)"
        )
        print(
            f"satisfied: composed review coverage spans "
            f"{base_tree[:12]}..{head_tree[:12]} at HEAD ({detail}, 0 unresolved blocking)."
        )
        return 0

    if status == "blocked":
        unresolved = verdict.get("unresolved", [])
        print(
            f"blocking: coverage composes over {base_tree[:12]}..{head_tree[:12]} "
            f"but carries {len(unresolved)} unresolved BLOCKING finding(s):",
            file=sys.stderr,
        )
        for entry in unresolved[:5]:
            print(
                f"  - {entry.get('review_id')}/{entry.get('fid')}: "
                f"{entry.get('title', '<no title>')}",
                file=sys.stderr,
            )
        if len(unresolved) > 5:
            print(f"  (+{len(unresolved) - 5} more)", file=sys.stderr)
        for line in blocking_remedy_lines(
            unresolved, project_dir, read.get("facts") or []
        ):
            print(line, file=sys.stderr)
        return 1

    transfer = answer.get("transfer")
    if status == "transferred":
        advanced = _transfer_advance_clause(transfer)
        print(
            f"satisfied (transferred across base advance "
            f"{transfer['prior_base'][:12]}→{base_tree[:12]}; branch diff "
            f"byte-identical; suite current): {transfer['prior_reviews']} review "
            f"fact(s) already span {transfer['prior_base'][:12]}.."
            f"{transfer['prior_head'][:12]} with 0 unresolved blocking, the "
            f"{len(transfer['files'])} judgeable file(s) this branch changes are "
            f"byte-identical in both spans, and {advanced}. "
            f"Test evidence: {answer['tests_reason']}."
        )
        return 0

    if status == "deferred":
        deferral = answer["deferral"]
        print(
            f"satisfied (fix tail deferred to the release): coverage composes "
            f"{base_tree[:12]}..review {deferral['fact_id']} with 0 unresolved "
            f"blocking, and the {len(deferral['files'])} judgeable file(s) changed "
            "since it are all files its findings named."
        )
        print(f"NOTE: {fix_tail_deferral_note(deferral)}", file=sys.stderr)
        return 0

    transfer_stale = answer.get("transfer_stale")

    print(
        f"uncovered: no composed review evidence spans "
        f"{base_tree[:12]}..{head_tree[:12]} at HEAD "
        f"({verdict.get('reason', 'no path')}).",
        file=sys.stderr,
    )
    if answer.get("deferral_unavailable"):
        print(f"NOTE: {answer['deferral_unavailable']} — the gate is applied in full.", file=sys.stderr)
    # Everything else in this block is a pure function of the current tree, so
    # without this line round five reads exactly like round one — the measured
    # complaint from a six-round branch was that block #6 was indistinguishable
    # from block #1. Printed FIRST because it frames every remedy below it: the
    # question "is another round the right move" is answered differently on
    # round one than on round five, and the reader decides that before choosing
    # among the routes.
    tally = coverage.count_branch_rounds(
        project_dir, read.get("facts", []), resolved.get("merge_base", "")
    )
    # WHY the span is uncovered, directly under the line saying THAT it is: the
    # base advanced, the branch's committed head changed since its last review,
    # an uncommitted file defeats the suite match, or no review exists. Each has
    # a different remedy, and without this line the reader picks one blind. The
    # tally is passed in so the lineage walk is paid once for both lines.
    explained = coverage.explain_uncovered(
        project_dir,
        read.get("facts", []),
        base_tree,
        head_tree,
        resolved.get("merge_base", ""),
        answer["_diff_fn"],
        target="head",
        tally=tally,
    )
    print(coverage.format_uncovered_cause(explained, gate="pr"), file=sys.stderr)
    print(coverage.format_branch_rounds(tally), file=sys.stderr)
    # Surfaced FIRST among the remedies for the reason the two NOTEs below are
    # surfaced before the generic route: the reader acts on the first one they
    # meet, and this is the cheapest of all of them — a suite run against a
    # review round.
    if transfer_stale is not None:
        print(
            "NOTE: "
            + transfer_remedy(
                transfer,
                transfer_stale,
                explained.get("uncommitted"),
                untracked=explained.get("untracked"),
                index_deleted=explained.get("index_deleted"),
                suite_step=suite_remedy(project_dir),
            ),
            file=sys.stderr,
        )
    elif coverage.classify_transfer(transfer) == "unavailable":
        print(f"NOTE: {transfer_remedy(transfer, None)}", file=sys.stderr)
    # COV-7K4N: a stale remote base (origin/<b> behind an ancestor-of-HEAD local
    # <b>) drags already-reviewed work into the required span and reads as
    # uncovered — the cheap, correct remedy is `git push origin <b>`, not a full
    # re-review. Surface it BEFORE the generic remedy so the wrong action isn't
    # the first thing the reader reaches for.
    stale = coverage.diagnose_stale_remote_base(project_dir, resolved["base_branch"])
    if stale is not None and stale["ancestor_of_head"]:
        plural = "" if stale["commits_ahead"] == 1 else "s"
        prep = (
            f" (including an unpushed {stale['release_prep_subject']!r})"
            if stale["release_prep_subject"]
            else ""
        )
        print(
            f"NOTE: {stale['remote']} is {stale['commits_ahead']} commit{plural} behind "
            f"local {stale['local']}, which is an ancestor of HEAD{prep} — the base may "
            f"just be stale, not the code unreviewed. Try `git push origin {stale['local']}` "
            f"and re-check BEFORE a full review; the gate then re-anchors the merge-base to "
            f"{stale['local']}'s tree.",
            file=sys.stderr,
        )
    # A gap whose whole content is the builder's own non-blocking fixes needs a
    # different first sentence than a gap that is unreviewed work. Surface it
    # BEFORE the generic remedy for the same reason the stale-base NOTE is
    # surfaced there: the reader acts on the first route they meet, and the
    # generic route here is a 4-10 minute round that will hand them the next
    # one's findings.
    churn = coverage.diagnose_fix_churn(
        project_dir,
        read.get("facts", []),
        head_tree,
        base_tree,
        resolved.get("merge_base", ""),
        verdict_fn,
    )
    if churn is not None and churn.get("status") == "unavailable":
        # A degraded advisory that says nothing is indistinguishable from one
        # that found nothing, and the builder then runs the round this control
        # exists to prevent with no record that it never ran (core.md:
        # "'Advice fails soft' is not 'advice fails silent'").
        print(
            f"NOTE: the fix-churn diagnosis could not run ({churn['reason']}) — "
            f"this is not a finding that your gap is genuine work, only that the "
            f"cheap check was unavailable.",
            file=sys.stderr,
        )
    elif churn is not None:
        shown = ", ".join(churn["delta_files"][:4])
        if len(churn["delta_files"]) > 4:
            shown += f" (+{len(churn['delta_files']) - 4} more)"
        print(
            f"NOTE: coverage composes all the way to review {churn['fact_id']} "
            f"(taken on this branch, after the merge-base, 0 unresolved BLOCKING), "
            f"and every judgeable change since it is in a file that review's OWN "
            f"findings named ({shown}). That is FILE-level evidence for fix churn: "
            f"it rules out work in a file that review never saw, not new work "
            f"written into one it named. If those commits were only the fixes you "
            f"were closing, they were optional — the {churn['warning']} warning + "
            f"{churn['note']} note "
            f"finding(s) gated nothing. ONE `/prawduct:critic verify-resolutions` "
            f"closes it; fix nothing further first, or you will re-open it. For "
            f"anything still undecided, `prawduct-hook disposition "
            f"{churn['fact_id']} <fid> --accept \"<reason>\"` records a won't-fix, "
            f"moves no tree, and needs no review. Before you make the NEXT commit, "
            f"`prawduct-hook cost-of-commit` says whether it re-opens this gate — "
            f"the answer that used to be learnable only after committing.",
            file=sys.stderr,
        )
    # The generic routes stay available but stop being the LAST imperative when
    # the churn NOTE fired: an agent reading a stderr block commonly acts on the
    # final instruction, and unqualified that is the 4-10 minute round this
    # control exists to displace. The sibling stale-base NOTE solves the same
    # problem with the same instrument — qualifying its own advice rather than
    # suppressing the block, so no remedy is lost when the diagnosis is wrong.
    lead = (
        "If that diagnosis does not fit — you bundled new work into those commits, "
        "or the gap is something else — the general routes are: run "
        if churn is not None and churn.get("status") == "churn"
        else "Run "
    )
    # The post-fix half is POST_FIX_COVERAGE, composed rather than worded here:
    # this carrier once restated which tree a verify pass anchored, and #722's
    # wrong reading of that shipped here and in the PR skill at once (#723).
    print(
        lead + "/prawduct:critic cumulative — it covers the whole span and records "
        "the fact composition needs. When the gap follows a review of uncommitted "
        "work, a narrower route closes it: " + POST_FIX_COVERAGE,
        file=sys.stderr,
    )
    return 1


def _void_without_coverage(evidence: object) -> bool:
    """True for a record that is the recorder's void and carries no run's
    coverage fields: a stub (``void_counts_from`` null — no run ever landed) or
    a void over a record that had no ``verifier``. A void over a run that did
    carry coverage keeps those fields and is judged on them, as
    :func:`verify_coverage` documents for ``degraded`` records. Read off the
    record's own fields, so no proxy decides the branch."""
    if not isinstance(evidence, dict):
        return False
    void = evidence.get("void")
    if not (isinstance(void, str) and void.strip()):
        return False
    return evidence.get("void_counts_from") is None or "verifier" not in evidence


def verify_coverage(project_dir: Path) -> int:
    """Critic Goal-1 helper (v1.4 F4b): when ``coverage_required: true`` in
    project-state.yaml, verify every changed file in the diff appears in
    ``.test-evidence.json``'s ``changes_referenced`` list.

    Exit codes:
      0 — check passed; skipped (``coverage_required: false`` — the v1.4
          default; opt-in by design); or ``unchecked:`` — no changed file was
          judged and some the verifier did not read could execute, so nothing
          was checked. Exit 0 is therefore never by itself a coverage pass.
      1 — at least one changed file the evidence can judge is missing from
          ``changes_referenced``, or a precondition failed (evidence
          missing/invalid, schema lacks F4a fields, git base unresolved).

    Gate-soundness ch.1: the gate only blocks on files its evidence producer
    can vouch for. Files listed in ``changes_out_of_remit`` (outside the producing
    verifier's remit — for the symbol-grep floor, every non-Python file) or
    ``changes_unjudged`` (files it read and could not judge — for the floor,
    symbol-less Python and deleted files; see ``bin/test-reference-verify``)
    and files absent from the working tree (deleted on the branch) are reported
    informationally on stdout, never as ``missing-coverage``, each bucket under
    its own note so out-of-scope is not read as unjudged (#682). Before this split, the whole-branch
    comparison guaranteed false blockers on docs/config changes, which trained
    products to neutralize the gate (scriob 4ca5bd3) — an unsatisfiable gate
    is worse than no gate.

    stderr lists each missing file with language scaled to the declared
    ``coverage_level`` — ``referenced`` (floor) vs ``executed`` (real
    coverage tool) — so the Critic can quote it directly in BLOCKING
    findings without re-deriving the wording.

    **A ``degraded`` record is not refused here, deliberately**, though both
    evidence readers refuse it. At ``referenced`` level this check asks whether
    a changed file is NAMED by a test, which the symbol-grep overlay derives
    from the tree — so which tests actually executed cannot change the answer,
    and refusing would report a failure this check did not find. The reasoning
    does not survive a ``coverage_level: executed`` verifier, whose evidence is
    execution: no in-plugin writer emits that level today, and the day one does
    is the day this needs to ask.
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    state_path = prawduct_dir / "project-state.yaml"

    flag = read_bool_flag(state_path, "coverage_required")
    if flag["status"] == FLAG_UNREADABLE:
        # A state file that exists and cannot be read leaves the opt-in unknown,
        # which is not "false": refuse rather than skip a gate the repo may have
        # turned on. Same form as this function's other refusals (exit 1).
        print(f"error: {flag['reason']}", file=sys.stderr)
        return 1
    if not flag["value"]:
        print("skipped: coverage_required is false (default in v1.4)")
        return 0

    evidence_path = prawduct_dir / ".test-evidence.json"
    if not evidence_path.is_file():
        print(
            f"error: coverage_required=true but {evidence_path} is missing — "
            "run the test suite + verifier first.",
            file=sys.stderr,
        )
        return 1

    try:
        evidence = json.loads(evidence_path.read_text())
    except (json.JSONDecodeError, OSError) as exc:
        print(f"error: cannot read evidence: {exc}", file=sys.stderr)
        return 1

    if _void_without_coverage(evidence):
        # The standing record is a recorder's write-ahead void that carries no
        # run's coverage (#1181): the answer to "what next" is the suite
        # verdict's, which `suite_remedy` owns — wait for a run in progress,
        # run again after an interrupted one — not "emit F4a fields".
        step = suite_remedy(project_dir)
        print(
            "error: coverage_required=true but the saved record is a record "
            f"attempt's void, not a run ({step.state}): {step.remedy}.",
            file=sys.stderr,
        )
        return 1

    if "verifier" not in evidence:
        print(
            "error: coverage_required=true but evidence lacks F4a schema "
            "(no `verifier` field) — emit coverage fields with "
            "`bin/test-reference-verify` (or a stronger product-specific "
            "verifier) before re-running.",
            file=sys.stderr,
        )
        return 1

    ok, reason = _validate_evidence_schema(evidence)
    if not ok:
        print(f"error: {reason}", file=sys.stderr)
        return 1

    coverage_level = evidence["coverage_level"]
    referenced = set(evidence.get("changes_referenced", []))
    unjudged = set(evidence.get("changes_unjudged", []))
    out_of_remit = set(evidence.get("changes_out_of_remit", []))
    reason = evidence.get("changes_out_of_remit_reason")

    base, base_reason = coverage._coverage_resolve_base(project_dir)
    if base is None:
        print(f"error: cannot resolve diff base — {base_reason}", file=sys.stderr)
        return 1

    try:
        changed = coverage._coverage_changed_files(project_dir, base)
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # A file the evidence declares out of remit or unjudgeable, or one no longer
    # on disk (deleted on the branch — nothing to test), is outside the gate's
    # jurisdiction: reported, never blocked on. Out-of-remit paths are split off
    # first so each bucket is reported under its own note; both still leave
    # `missing`.
    out_of_remit_changed = [f for f in changed if f in out_of_remit]
    skipped = [
        f for f in changed
        if f not in out_of_remit
        and (f in unjudged or not (project_dir / f).is_file())
    ]
    # Nothing can execute a prose file, so demanding an executing test for one
    # buys a token reference-test and nothing else (COV-8R2K). Reported like
    # `skipped` rather than gated, and asked of
    # `coverage_algebra.is_executable_path` — the one predicate — so this stays
    # a reading of the CRT-5D8Q boundary rather than a second file-type table
    # beside it. `skipped` and `out_of_remit_changed` keep precedence: a file the
    # verifier disclaimed is out of jurisdiction whatever its suffix. A file the
    # repo declares static content is not executable either, unless a test
    # reads its prefix as data, which the coupling declaration says. The
    # declarations in force are HEAD's, as the diff judged here is, and a
    # static one only once the integration branch carries it
    # (`coverage.suite_declarations`).
    declared = coverage.suite_declarations(
        project_dir, "HEAD", base=coverage.integration_base(project_dir, base)
    )
    static, coupled_prefixes = declared.static, declared.coupled
    nonexecutable = [
        f for f in changed
        if f not in skipped
        and f not in out_of_remit_changed
        and not coverage_algebra.is_executable_path(f, static, coupled_prefixes)
    ]
    missing = [
        f for f in changed
        if f not in referenced
        and f not in skipped
        and f not in out_of_remit_changed
        and f not in nonexecutable
    ]
    if out_of_remit_changed:
        # The record says why its verifier did not read these; a record that
        # does not gets the verifier-neutral fact, never one verifier's reason.
        why = reason if isinstance(reason, str) and reason else (
            "the verifier that wrote this record does not read them, and the "
            "record gives no reason"
        )
        print(
            f"note: {len(out_of_remit_changed)} changed file(s) out of the "
            f"verifier's remit (changes_out_of_remit) — {why}; reported, "
            f"not gated (level: {coverage_level})."
        )
    if skipped:
        print(
            f"note: {len(skipped)} changed file(s) the verifier could not "
            f"judge (changes_unjudged / deleted: symbol-less or gone) — "
            f"reported, not gated (level: {coverage_level})."
        )
    if nonexecutable:
        preview = ", ".join(nonexecutable[:3]) + (
            "…" if len(nonexecutable) > 3 else ""
        )
        print(
            f"note: {len(nonexecutable)} changed file(s) no test can execute "
            f"(prose / framework state / declared static content) — reported, not "
            f"gated ({preview})."
        )
    if not missing:
        judged = len(changed) - len(skipped) - len(out_of_remit_changed) - len(nonexecutable)
        # A file the verifier never read but a test could execute (Swift under a
        # symbol-grep verifier that reads Python, or a config file) is not gated,
        # but closing on "ok … covered" when nothing at all was judged reads as a
        # coverage pass, and architecture.md's per-file dispatch norm says a
        # language without rules is never reported as passed. Prose needs no
        # test and a deleted file has nothing left to test, so neither counts.
        unread = [
            f for f in out_of_remit_changed
            if (project_dir / f).is_file()
            and coverage_algebra.is_executable_path(f, static, coupled_prefixes)
        ]
        if judged == 0 and unread:
            print(
                f"unchecked: no changed file was judged; {len(unread)} of the "
                f"{len(out_of_remit_changed)} out-of-remit file(s) could be executed "
                f"by a test and were not read, so their coverage was not checked. "
                f"Not a pass, and not gated (level: {coverage_level})."
            )
            return 0
        print(
            f"ok: {judged} judged changed file(s) covered (level: {coverage_level})"
        )
        return 0

    # Severity wording is per the F4a spec — the floor (``referenced``)
    # explicitly disclaims execution, the real-coverage level
    # (``executed``) asserts it. Critic quotes these lines verbatim.
    if coverage_level == "executed":
        suffix = "has no executing test."
    else:
        suffix = (
            "is not referenced by any executed test "
            "(floor check — does not prove execution)."
        )

    for m in missing:
        print(
            f"missing-coverage: {m} (coverage_level: {coverage_level}) — {suffix}",
            file=sys.stderr,
        )
    return 1
