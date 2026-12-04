"""The `Stage line` switch: one ``project-preferences.md`` row, unset reading off.

A repo that turns it on asks every session in it, whoever runs it, to write a
``Stage:`` line directly above each turn's closing line, naming the build-cycle
stages the turn was in. A program that reads only the turn's text (Draupnir,
which draws each session's stage on a ring; #1309) reads the stage from there.
The shape and its reader live in ``lib/standing_block`` and
``methodology/session-hygiene.md`` § The stage line.

The switch is per repo, and committed, because a per-user setting leaves out
everyone who did not set it, with no sign why (Draupnir's objection, adopted by
the owner's ruling of 2026-12-04, `.prawduct/owner-rulings.md`).

**Off is silent.** A repo without the row, or with any value but ``on``, sees
nothing new: no briefing line, and the always-injected digest never mentions
the line, so a repo that feeds no such reader pays nothing for it.

The model writes the stage. Nothing here checks it (owner ruling, 2026-12-04:
a check only if the self-report proves unreliable).
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from . import core, evidence, gitstate, standing_block

#: The ``project-preferences.md`` label. One home: the template row and every
#: reader name the switch by it.
LABEL = "Stage line"

#: What the briefing says when the switch is on. It is the whole instruction,
#: because the rule's full text lives in an on-demand guide a session may never
#: open.
BRIEFING_LINE = (
    "Stage line: on — directly above each closing line, with a blank line between, write "
    "`Stage: <stages>`: what THIS turn did, from understanding, planning, building, testing "
    "and critic (reflecting counts as critic), joined with ` + ` in that order; "
    "`Stage: none` outside a build cycle. Never carry the last turn's stage forward "
    "(prawduct's methodology/session-hygiene.md § The stage line)"
)


def switch(project_dir: Path) -> str:
    """``on``, ``off``, ``unset``, ``unreadable``, or ``other`` (a value neither
    ``on`` nor ``off``). Only ``on`` turns anything on."""
    row = core.read_preference_row(project_dir, LABEL)
    if row.state == core.PREF_ROW_PRESENT and row.value:
        return row.value if row.value in ("on", "off") else "other"
    return "unreadable" if row.state == core.PREF_ROW_UNREADABLE else "unset"


def is_on(project_dir: Path) -> bool:
    return switch(project_dir) == "on"


def briefing_line(project_dir: Path) -> "str | None":
    return BRIEFING_LINE if is_on(project_dir) else None


# =============================================================================
# Measuring the self-report (non-blocking; owner ruling 2026-12-04)
# =============================================================================
#
# With the switch on, each turn that ends on a close is compared with what the
# Stop hook can see the turn did. Nothing blocks on the comparison: it is the
# evidence for deciding whether a check is ever needed. Recording stops once a
# plugin version's sample is complete, and an advisory (`stage_line_probes`)
# tells the owner the result.

#: The per-worktree turn anchor: HEAD and the hash of every dirty path at the
#: last Stop that ended a turn. Its own mtime is the moment of that Stop, which
#: is compared with other files' mtimes — all dated by the filesystem's clock,
#: so no wall-clock read is mixed in (``lib/clock``: ages against an mtime use
#: the real clock).
ANCHOR_BASENAME = ".turn-anchor.json"

#: The Stop observation's control name (``evidence.append_stop_observation``).
OBSERVATION_GATE = "stage-line"

#: Recorded turns per plugin ``major.minor`` after which recording stops. Enough
#: to tell a disagreement that is rare (about one turn in twenty) from one that
#: is common (one in four), and it bounds the shared store at that many small
#: facts per version (requirements Q2; the builder's choice, for the owner's veto).
SAMPLE_SIZE = 100

#: The stages the hook can see; ``understanding`` it cannot, and it never
#: infers ``none``. Only these are compared.
OBSERVABLE: tuple[str, ...] = ("planning", "building", "testing", "critic")

#: Why a turn was recorded: a closed set (``evidence.append_guard_refusal``).
AGREE, DISAGREE = "agree", "disagree"
ABSENT, MALFORMED = standing_block.STAGE_ABSENT, standing_block.STAGE_MALFORMED

# Paths whose change this turn means planning: the product's governed artifacts.
_PLANNING_PREFIX = ".prawduct/artifacts/"
# Paths whose change is never building: prawduct's own state and the harness's.
_NOT_BUILDING_PREFIXES = (".prawduct/", ".claude/")
# Files whose write this turn means a test ran: the recorder's record and the
# conventional report (``docs/test-report-contract.md``), so a run made outside
# the recorder but wired to the contract still counts.
_TESTING_FILES = (".test-evidence.json", ".test-report.xml")
# Beside the findings view (named by its owner, ``critic_consolidate``): the
# reflection, whose write this turn means reflecting, which counts as critic.
_REFLECTION_FILE = ".session-reflected"


def _snapshot(project_dir: Path) -> "dict | None":
    """HEAD (``None`` before the first commit) and every dirty path's content
    hash, ``"absent"`` for one deleted or not a file. ``None`` when git could not
    say, which skips this turn's measurement rather than guessing."""
    rc, status = gitstate._run_git_text(project_dir, "status", "--porcelain", "--untracked-files=all")
    if rc != 0:
        return None
    paths: list[str] = []
    for line in status.splitlines():
        parsed = gitstate.parse_porcelain_line(line)
        if parsed is None:
            continue
        paths.extend(p for p in (parsed[2], parsed[1]) if p)
    files = [p for p in dict.fromkeys(paths) if (project_dir / p).is_file()]
    hashes: list[str] = []
    if files:
        rc, out = gitstate._run_git_text(project_dir, "hash-object", "--", *files)
        hashes = out.split()
        if rc != 0 or len(hashes) != len(files):
            return None
    dirty = {p: "absent" for p in paths}
    dirty.update(zip(files, hashes))
    rc, head = gitstate._run_git_text(project_dir, "rev-parse", "--verify", "-q", "HEAD")
    return {"head": head.strip() if rc == 0 and head.strip() else None, "dirty": dirty}


def _changed_paths(project_dir: Path, before: dict, after: dict) -> "set[str] | None":
    """Paths this turn changed: committed since the anchor's HEAD, or dirty with
    other content than they had then. ``None`` when the commits can't be read."""
    changed: set[str] = set()
    if before.get("head") != after.get("head"):
        if before.get("head") is None or after.get("head") is None:
            return None
        rc, out = gitstate._run_git_text(
            project_dir, "diff", "--name-only", before["head"], after["head"], "--"
        )
        if rc != 0:
            return None
        changed.update(gitstate.git_path_lines(out))
    prev, now = before.get("dirty") or {}, after.get("dirty") or {}
    changed.update(p for p in set(prev) | set(now) if prev.get(p) != now.get(p))
    return changed


def _written_since(paths: "list[Path]", since: float) -> bool:
    for path in paths:
        try:
            if path.stat().st_mtime > since:
                return True
        except OSError:
            continue
    return False


def observed_stages(project_dir: Path, before: dict, after: dict, since: float) -> "tuple[str, ...] | None":
    """The stages the hook can see this turn did, in cycle order, or ``None``
    when it could not look. ``since`` is the anchor's mtime: the previous Stop."""
    from . import critic_consolidate, critic_marker  # noqa: PLC0415 — lazy; only a switched-on Stop gets here

    changed = _changed_paths(project_dir, before, after)
    if changed is None:
        return None
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    seen = {
        "planning": any(p.startswith(_PLANNING_PREFIX) for p in changed),
        "building": any(not p.startswith(_NOT_BUILDING_PREFIXES) for p in changed),
        "testing": _written_since([prawduct_dir / n for n in _TESTING_FILES], since),
        # A live review, or one consolidated this turn, or a reflection written.
        "critic": critic_marker.marker_present(prawduct_dir)
        or _written_since(
            [critic_consolidate.findings_cache_path(prawduct_dir), prawduct_dir / _REFLECTION_FILE],
            since,
        ),
    }
    return tuple(s for s in OBSERVABLE if seen[s])


def classify(reading: standing_block.StageReading, observed: "tuple[str, ...]") -> "tuple[str, dict]":
    """``(reason, observed-map)`` for the record: machine-shaped values only, so
    no turn text is ever stored. Stated and observed are compared on the
    observable stages alone, because the hook cannot see ``understanding``."""
    flags: dict = {f"observed_{s}": s in observed for s in OBSERVABLE}
    if reading.state in (ABSENT, MALFORMED):
        return reading.state, flags
    flags.update({f"stated_{s}": s in reading.stages for s in standing_block.STAGES})
    flags["stated_none"] = reading.state == standing_block.STAGE_IS_NONE
    agree = all((s in reading.stages) == (s in observed) for s in OBSERVABLE)
    return (AGREE if agree else DISAGREE), flags


def _read_anchor(path: Path) -> "tuple[dict, float] | None":
    try:
        mtime = path.stat().st_mtime
        anchor = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return None
    return (anchor, mtime) if isinstance(anchor, dict) else None


def _is_record(fact: dict) -> bool:
    body = fact.get("body")
    return (
        fact.get("kind") == "guard-refusal"
        and isinstance(body, dict)
        and body.get("guard") == f"{evidence.STOP_OBSERVED_PREFIX}{OBSERVATION_GATE}"
    )


def records(facts: "list[dict]") -> "list[dict]":
    """The stage-line records among ``facts``."""
    return [f for f in facts if _is_record(f)]


def bucket_of(fact: dict) -> str:
    """The plugin ``major.minor`` a record was written by (``stats``' rule)."""
    from . import stats  # noqa: PLC0415 — lazy; the bucket rule's one home

    actor = fact.get("actor")
    return stats.version_bucket(actor.get("plugin") if isinstance(actor, dict) else None)


def current_bucket() -> str:
    """The running plugin's ``major.minor``: the sample being filled."""
    return bucket_of({"actor": {"plugin": evidence._plugin_version()}})


def summary(facts: "list[dict]") -> dict:
    """The stage-line numbers over ``facts`` (which a caller has already scoped
    to one plugin version). The one home of the definitions ``stats`` and the
    sample-complete advisory both report; ``docs/governance-telemetry.md``
    states them. Per observable stage: turns that stated it and the hook did not
    see it (a model error, or a gap in what the hook can see), and turns where
    the hook saw it and the turn did not state it (a model miss)."""
    turns = records(facts)
    reasons = Counter((f.get("body") or {}).get("reason") or "unspecified" for f in turns)
    per_stage = {}
    for s in OBSERVABLE:
        stated_unseen = seen_unstated = 0
        for f in turns:
            body = f.get("body") or {}
            if body.get("reason") not in (AGREE, DISAGREE):
                continue
            flags = body.get("observed") if isinstance(body.get("observed"), dict) else {}
            stated, seen = flags.get(f"stated_{s}"), flags.get(f"observed_{s}")
            if stated is True and seen is False:
                stated_unseen += 1
            elif stated is False and seen is True:
                seen_unstated += 1
        per_stage[s] = {"stated_not_observed": stated_unseen, "observed_not_stated": seen_unstated}
    return {
        "turns": len(turns),
        "sample_size": SAMPLE_SIZE,
        "by_reason": {r: reasons.get(r, 0) for r in (AGREE, DISAGREE, ABSENT, MALFORMED)},
        "by_stage": per_stage,
    }


def measure(project_dir: Path, message: "str | None") -> "str | None":
    """Measure one turn that the Stop let end, returning a NOTE for the user when
    the measurement failed, else ``None``. Advice: it never raises, never blocks
    and never changes another gate's verdict. The caller delivers the NOTE
    through the Stop's advisory channel, because at exit 0 plain stderr reaches
    nobody, and a measurement that silently kept failing would leave the
    sample — and the owner's decision it feeds — waiting for ever.

    The anchor moves at every such Stop with the switch on, so "this turn" is
    always the span since the last one. The first Stop of a session, or one
    whose anchor is missing or unreadable, records nothing: there is no span to
    measure. A turn without a close is not measured either, because a close is
    owed only on some turns and its absence there is not a missing stage line."""
    try:
        failure = _measure(project_dir, message)
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- a measurement must never end a Stop with a crash
        failure = f"{type(exc).__name__}: {exc}"
    return None if failure is None else f"NOTE: the stage line was not measured this turn ({failure})"


def _measure(project_dir: Path, message: "str | None") -> "str | None":
    """The measurement; ``None`` when it recorded or had nothing to record,
    else why it failed."""
    if not is_on(project_dir):
        return None
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    anchor_path = prawduct_dir / ANCHOR_BASENAME
    session = evidence._session_epoch(project_dir)
    previous = _read_anchor(anchor_path)
    after = _snapshot(project_dir)
    observed = None
    if previous is not None and after is not None and previous[0].get("session") == session:
        observed = observed_stages(project_dir, previous[0], after, previous[1])
    if after is not None:
        core.atomic_write_text(anchor_path, json.dumps({"session": session, **after}, sort_keys=True))
    if observed is None or standing_block.disposition(message or "") is None:
        return None
    read = evidence.read_facts(project_dir)
    if read.get("status") == "error":
        return f"the evidence store could not be read: {read.get('reason')}"
    version = current_bucket()
    if sum(1 for f in records(read.get("facts") or []) if bucket_of(f) == version) >= SAMPLE_SIZE:
        return None
    reason, flags = classify(standing_block.stage(message or ""), observed)
    result = evidence.append_stop_observation(project_dir, OBSERVATION_GATE, reason=reason, observed=flags)
    if result.get("status") != "appended":
        return f"the record was not written: {result.get('reason', 'unknown')}"
    return None
