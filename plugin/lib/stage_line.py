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
#: start of the current turn — written by the session boundary, so the first
#: turn is measured from session start, and rewritten at every Stop that ends a
#: turn. Its own mtime is that moment, compared with other files' mtimes, all
#: dated by the filesystem's clock, so no wall-clock read is mixed in
#: (``lib/clock``: ages against an mtime use the real clock). A file of its own
#: rather than a field in an existing session file, because none is rewritten
#: at each turn end: ``.session-activity.json`` is a transcript-read cache keyed
#: per transcript, and ``.session-start``'s mtime IS the session's identity.
ANCHOR_BASENAME = ".turn-anchor.json"

#: The Stop observation's control name (``evidence.append_stop_observation``).
OBSERVATION_GATE = "stage-line"

#: Turns that compared a stated stage with the observed one, per plugin
#: ``major.minor``, after which the sample is complete. Enough to tell a
#: disagreement that is rare (about one turn in twenty) from one that is common
#: (one in four) (requirements Q2; the builder's choice, for the owner's veto).
SAMPLE_SIZE = 100

#: The most records one version writes, compared or not, so a version whose
#: turns mostly lack the line still stops growing the shared store; reaching it
#: completes the sample too, and the advisory says how few turns compared.
RECORD_CAP = 3 * SAMPLE_SIZE

#: The stages the hook can see; ``understanding`` it cannot, and it never
#: infers ``none``. Only these are compared.
OBSERVABLE: tuple[str, ...] = ("planning", "building", "testing", "critic")

#: Why a turn was recorded: a closed set (``evidence.append_guard_refusal``).
AGREE, DISAGREE = "agree", "disagree"
ABSENT, MALFORMED = standing_block.STAGE_ABSENT, standing_block.STAGE_MALFORMED

# Planning: a change to the product's governed artifacts, or to a requirements
# or design document wherever the repo keeps them (this repo: documentation/).
_PLANNING_PREFIX = ".prawduct/artifacts/"
_PLANNING_NAME_WORDS = ("requirements", "design")
# Files whose write this turn means a test ran: the recorder's record and the
# conventional report (``docs/test-report-contract.md``), so a run made outside
# the recorder but wired to the contract still counts.
_TESTING_FILES = (".test-evidence.json", ".test-report.xml")
# Beside the findings view (named by its owner, ``critic_consolidate``): the
# reflection, whose write this turn means reflecting, which counts as critic.
_REFLECTION_FILE = ".session-reflected"


class _GitFailed(Exception):
    """git could not answer, so this turn cannot be measured — a failure to say,
    never a silent "nothing to record"."""


def _git(project_dir: Path, *args: str) -> str:
    rc, out = gitstate._run_git_text(project_dir, *args)
    if rc != 0:
        raise _GitFailed(f"`git {args[0]}` failed")
    return out


def _snapshot(project_dir: Path) -> dict:
    """HEAD (``None`` before the first commit) and every dirty path's content
    hash, ``"absent"`` for one deleted or not a file. NUL-separated status, so a
    name holding any character survives (``gitstate.git_path_lines``' warning)."""
    entries = _git(project_dir, "status", "--porcelain", "-z", "--untracked-files=all").split("\0")
    paths: list[str] = []
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) < 4:
            continue
        paths.append(entry[3:])
        if "R" in entry[:2] or "C" in entry[:2]:
            # -z prints a rename's source as the next entry, unprefixed.
            if i < len(entries) and entries[i]:
                paths.append(entries[i])
            i += 1
    paths = list(dict.fromkeys(paths))
    files = [p for p in paths if (project_dir / p).is_file()]
    dirty = {p: "absent" for p in paths}
    if files:
        hashes = _git(project_dir, "hash-object", "--", *files).split()
        if len(hashes) != len(files):
            raise _GitFailed("`git hash-object` answered for the wrong number of files")
        dirty.update(zip(files, hashes))
    rc, head = gitstate._run_git_text(project_dir, "rev-parse", "--verify", "-q", "HEAD")
    return {"head": head.strip() if rc == 0 and head.strip() else None, "dirty": dirty}


def _committed_this_turn(project_dir: Path, before: dict, after: dict) -> "tuple[set[str], set[str]]":
    """Paths the commits since the anchor changed, less any whose committed
    content is what was already dirty at the anchor (committing earlier turns'
    work is not this turn's building). A HEAD that is not a descendant of the
    anchor's (a checkout, a rebase) moved by something other than this turn's
    work, so its commits count for nothing. Returns ``(changed, committed)``:
    the paths this turn changed through commits, and every path the commits
    touched."""
    old, new = before.get("head"), after.get("head")
    if old == new or new is None:
        return set(), set()
    if old is None:
        names = _git(project_dir, "ls-tree", "-r", "--name-only", new)
    else:
        rc, _ = gitstate._run_git_text(project_dir, "merge-base", "--is-ancestor", old, new)
        if rc == 1:
            return set(), set()
        if rc != 0:
            raise _GitFailed("`git merge-base` failed")
        names = _git(project_dir, "diff", "--name-only", old, new, "--")
    paths = gitstate.git_path_lines(names)
    if not paths:
        return set(), set()
    prev = before.get("dirty") or {}
    blobs = {}
    for line in gitstate.git_path_lines(_git(project_dir, "ls-tree", new, "--", *paths)):
        meta, _, name = line.partition("\t")
        parts = meta.split()
        if len(parts) == 3:
            blobs[gitstate.unquote_git_path(name)] = parts[2]
    return {p for p in paths if p not in prev or prev.get(p) != blobs.get(p)}, set(paths)


def _changed_paths(project_dir: Path, before: dict, after: dict) -> "set[str]":
    """Paths this turn changed: committed since the anchor, or dirty with other
    content than they had then."""
    changed, committed = _committed_this_turn(project_dir, before, after)
    prev, now = before.get("dirty") or {}, after.get("dirty") or {}
    # A path dirty then and clean now went one of two ways: into a commit, which
    # the commit comparison above has judged, or back to HEAD (a revert), which
    # is a change of its own.
    changed.update(
        p for p in set(prev) | set(now)
        if prev.get(p) != now.get(p) and not (p not in now and p in committed)
    )
    return changed


def _written_since(paths: "list[Path]", since: float) -> bool:
    for path in paths:
        try:
            if path.stat().st_mtime > since:
                return True
        except OSError:
            continue
    return False


def _is_planning(path: str) -> bool:
    if path.startswith(_PLANNING_PREFIX):
        return True
    name = path.rsplit("/", 1)[-1].lower()
    return name.endswith(".md") and any(word in name for word in _PLANNING_NAME_WORDS)


def observed_stages(project_dir: Path, before: dict, after: dict, since: float) -> "tuple[str, ...]":
    """The stages the hook can see this turn did, in cycle order. ``since`` is
    the anchor's mtime: the turn's start. Raises :class:`_GitFailed` when git
    cannot say what changed.

    Building is THE judgeable predicate (``coverage_algebra.is_judgeable_path``),
    so a change review would cover is building and a document is not; planning
    is a governed artifact or a requirements or design document. A path is never
    both: a planning document is not building."""
    from . import coverage_algebra, critic_consolidate, critic_marker  # noqa: PLC0415 — lazy; only a switched-on Stop gets here

    changed = _changed_paths(project_dir, before, after)
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    planning = {p for p in changed if _is_planning(p)}
    seen = {
        "planning": bool(planning),
        "building": any(coverage_algebra.is_judgeable_path(p) for p in changed - planning),
        "testing": _written_since([prawduct_dir / n for n in _TESTING_FILES], since),
        # A review live within its time limit (a crashed one's stale marker does
        # not count), one consolidated this turn, or a reflection written.
        "critic": critic_marker.review_active(prawduct_dir)[0]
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


def _write_anchor(project_dir: Path, session: "str | None", snapshot: dict, complete: "str | None" = None) -> None:
    body = {"session": session, **snapshot}
    if complete:
        body["sample_complete"] = complete
    core.atomic_write_text(
        gitstate.get_prawduct_dir(project_dir) / ANCHOR_BASENAME, json.dumps(body, sort_keys=True)
    )


def _drop_anchor(project_dir: Path) -> None:
    """After a failed snapshot: the next Stop must start a fresh span, never
    measure one that silently covers this turn too."""
    try:
        (gitstate.get_prawduct_dir(project_dir) / ANCHOR_BASENAME).unlink(missing_ok=True)
    except OSError:
        pass  # the NOTE for this turn's failure already says it was not measured


def start_session(project_dir: Path) -> "str | None":
    """At a session boundary: anchor the first turn at session start (R8), when
    the switch is on. Returns a NOTE when it could not, else ``None``."""
    try:
        if not is_on(project_dir):
            return None
        _write_anchor(project_dir, evidence._session_epoch(project_dir), _snapshot(project_dir))
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- anchoring is advice; it must never fail session start
        _drop_anchor(project_dir)
        return f"NOTE: the stage line's first turn will not be measured ({type(exc).__name__}: {exc})"
    return None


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
    states them.

    The two directions are kept apart because they mean different things: a
    stage the turn STATED that the hook did not see is a model error or a gap in
    what the hook can see; one the hook SAW that the turn did not state is a
    model miss. Per direction: compared turns with at least one such stage
    (``turns``) and per stage counts (``by_stage``)."""
    turns = records(facts)
    reasons = Counter((f.get("body") or {}).get("reason") or "unspecified" for f in turns)
    per_stage = {s: {"stated_not_observed": 0, "observed_not_stated": 0} for s in OBSERVABLE}
    direction_turns = {"stated_not_observed": 0, "observed_not_stated": 0}
    for f in turns:
        body = f.get("body") or {}
        if body.get("reason") not in (AGREE, DISAGREE):
            continue
        flags = body.get("observed") if isinstance(body.get("observed"), dict) else {}
        hit = set()
        for s in OBSERVABLE:
            stated, seen = flags.get(f"stated_{s}"), flags.get(f"observed_{s}")
            if stated is True and seen is False:
                per_stage[s]["stated_not_observed"] += 1
                hit.add("stated_not_observed")
            elif stated is False and seen is True:
                per_stage[s]["observed_not_stated"] += 1
                hit.add("observed_not_stated")
        for direction in hit:
            direction_turns[direction] += 1
    compared = reasons.get(AGREE, 0) + reasons.get(DISAGREE, 0)
    return {
        "turns": len(turns),
        "compared": compared,
        "sample_size": SAMPLE_SIZE,
        "complete": compared >= SAMPLE_SIZE or len(turns) >= RECORD_CAP,
        "by_reason": {r: reasons.get(r, 0) for r in (AGREE, DISAGREE, ABSENT, MALFORMED)},
        "by_direction": direction_turns,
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
    always the span since the last one, or since session start for the first
    (:func:`start_session`). A missing anchor or one from another session
    records nothing and starts a span. So does a git failure, after its NOTE,
    so a span never silently covers a turn it did not measure. A turn without a
    close is not compared, because a close is owed only on some turns and its
    absence there is not a missing stage line. Once this version's sample is
    complete the anchor says so, and the Stop does no work at all."""
    try:
        failure = _measure(project_dir, message)
    except _GitFailed as exc:
        _drop_anchor(project_dir)
        failure = str(exc)
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- a measurement must never end a Stop with a crash
        _drop_anchor(project_dir)
        failure = f"{type(exc).__name__}: {exc}"
    return None if failure is None else f"NOTE: the stage line was not measured this turn ({failure})"


def _measure(project_dir: Path, message: "str | None") -> "str | None":
    """The measurement; ``None`` when it recorded or had nothing to record,
    else why it failed. Raises :class:`_GitFailed` when git cannot answer."""
    if not is_on(project_dir):
        return None
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    previous = _read_anchor(prawduct_dir / ANCHOR_BASENAME)
    version = current_bucket()
    if previous is not None and previous[0].get("sample_complete") == version:
        return None
    session = evidence._session_epoch(project_dir)
    after = _snapshot(project_dir)
    usable = previous is not None and previous[0].get("session") == session and not previous[0].get("sample_complete")
    observed = observed_stages(project_dir, previous[0], after, previous[1]) if usable else None
    if observed is None or standing_block.disposition(message or "") is None:
        _write_anchor(project_dir, session, after)
        return None
    read = evidence.read_facts(project_dir)
    if read.get("status") == "error":
        _write_anchor(project_dir, session, after)
        return f"the evidence store could not be read: {read.get('reason')}"
    mine = [f for f in records(read.get("facts") or []) if bucket_of(f) == version]
    if summary(mine)["complete"]:
        _write_anchor(project_dir, session, after, complete=version)
        return None
    reason, flags = classify(standing_block.stage(message or ""), observed)
    result = evidence.append_stop_observation(project_dir, OBSERVATION_GATE, reason=reason, observed=flags)
    _write_anchor(project_dir, session, after)
    if result.get("status") != "appended":
        return f"the record was not written: {result.get('reason', 'unknown')}"
    return None
