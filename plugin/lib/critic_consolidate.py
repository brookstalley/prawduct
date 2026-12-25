"""Deterministic Critic data plane — dispatch manifest + consolidation (D8).

Both ends of the ``.prawduct/.critic-partials/`` contract live here: the
begin side (``begin_review`` — code derives the roster from mode, captures
the reviewed trees, and writes the dispatch manifest) and the consolidate
side (``consolidate`` — merges reviewer partials against that manifest,
appends the review fact to the evidence store, and regenerates the derived
findings cache). Models hand judgment to this data plane as *content* (the
partials), never as file-format authorship.

Two defect families die here rather than being patched:

- **Model-authored persistence** (CRT-W2NV, CRT-J4PM(1)): the v2 coordinator
  hand-wrote ``manifest.json`` (omitting keys) and single-pass reviews
  hand-wrote ``.critic-findings.json`` itself. In v3 ``critic-begin`` writes
  the manifest and ``consolidate`` writes everything downstream — the only
  model-written input is the per-role partial (the judgment payload),
  validated fail-closed.
- **Fork-resume loss** (critic-persistence-redesign, Option A): Claude Code
  v2.1.198 made ``Agent`` subagents background-by-default, so a coordinator
  that persisted findings after dispatch silently never did. Persistence is
  decoupled: reviewers write partials; consolidation is a pure function of
  on-disk state, idempotent, triggered per-reviewer by ``SubagentStop`` and
  floored by the session-end backstop.

**On-disk contract** (all under ``.prawduct/.critic-partials/``, gitignored):

- ``manifest.json`` — written by ``critic-begin`` (code, never a model). The
  single source of truth for the pending review: the fixed review ``id``
  (CRT-4B7X idempotency key), verbose ``mode`` + ``mode_chosen_by``, the
  code-derived ``roster`` + ``roster_chosen_by``, the reviewed interval
  (``base_commit``/``base_tree`` → ``head_tree``/``head_commit``, D3 tree
  keying via ``evidence.capture_tree``), the ``files_changed`` snapshot
  (``git diff`` between exactly those trees, so the recorded set and the
  D6 edge-validity check agree by construction), the subject/oracle split of
  that snapshot (``files_reviewed`` — findings-eligible — and
  ``files_oracle``, delivered to read and not to rate),
  ``rendezvous`` (each role's resolved partial + started paths — see below),
  and telemetry/attribution (``tier``, ``scope``, ``chunk``).
- One partial per roster role, written by that reviewer, at the path
  :func:`partial_path` owns and the manifest's ``rendezvous`` records — keyed
  by review id, so two reviews in one worktree never contend for one name and
  a straggler cannot satisfy a roster it never reviewed. Carries the
  reviewer's findings, the ``dispatch_id`` binding it to the review that
  dispatched it, and — for a verify-resolutions dispatch only — its
  ``resolutions`` judgments (D5). The filename SHAPE is deliberately not
  spelled anywhere but :func:`partial_path`, this sentence included.

**Consolidation is idempotent and fail-closed.** It persists ONLY when every
roster role has reported a schema-valid partial at the manifest's dispatch
commit. Anything else is a no-op naming the missing roles (still in flight)
or a hard error (malformed / inconsistent / off-protocol). Success appends
the review fact (skipped when the id already exists — the CRT-4B7X race dies
here), appends any resolution facts — a verify pass's, and the
inherited-baseline waivers consolidation writes itself in every mode
(:func:`_waive_inherited_failures`) — regenerates ``.critic-findings.json``
as a derived cache carrying its source ``fact_id`` (D7), anchors the ledger,
clears the critic-active marker, and removes the partials so every repeat
call is a clean no-op.

**No staleness refusal (v3 posture change).** The v2 consolidate refused to
persist when the dispatch commit no longer covered HEAD. A review fact is a
true statement about the tree the reviewers saw — it is appended regardless;
whether that tree still suffices is the gate-time coverage composition's
question (design D6), not the writer's. Refusing was the "evidence dies on
staleness" defect class this plan deletes.
"""

from __future__ import annotations

import fnmatch
import itertools
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import NamedTuple

from . import clock, coverage, coverage_algebra, critic_marker, dispositions, entropy, evidence, evidence_notes, gates, gitstate, ledger, model_tier, suite_ledger
from .core import GITIGNORE_ENTRIES, TEMP_SUFFIX, atomic_write_text

PARTIALS_DIRNAME = ".critic-partials"
MANIFEST_NAME = "manifest.json"

# Severity ranking (highest wins on dedup). The stop-hook and PR gate key on
# "blocking". `note` stays ranked because facts recorded before it was retired
# carry it and are read forever.
_SEVERITY_RANK = {"blocking": 3, "warning": 2, "note": 1}

# The severities a partial may rate a FINDING. Restricting the vocabulary means
# a typo'd severity fails partial validation rather than silently downgrading a
# blocker. `note` is not among them at any stage: what a reviewer would have
# rated NOTE goes in `observations`, which needs no disposition — of the notes
# answered over 60 days, 87% were accepted unfixed (#1128).
_FINDING_SEVERITIES = ("blocking", "warning")

# Caller-side short token → persisted verbose string (the two-form rule;
# values match gates._CRITIC_MODE_VALUES — pinned by test).
MODE_TOKEN_TO_VERBOSE = {
    "chunk": "chunk (lighter pass, not ready for push)",
    "final": "final (full review, ready for push)",
    "cumulative": "cumulative (bundle review, ready for merge)",
    "verify-resolutions": "verify-resolutions (delta review, prior findings only)",
}
_VERBOSE_VERIFY_RESOLUTIONS = MODE_TOKEN_TO_VERBOSE["verify-resolutions"]

#: The two review STAGES (`nonfunctional-requirements.md` § Direction, *Review
#: rigor is stage-keyed*). A stage is a fact about the review INTERVAL, and
#: ``begin_review`` chooses the interval by mode — ``chunk``/``final`` review
#: to the working tree from HEAD (or from the covered frontier behind it),
#: ``verify-resolutions`` the delta since the prior fact,
#: ``cumulative`` the committed bundle to HEAD, or the part of it since the last
#: boundary review — so the stage is a function of the mode
#: token. This mapping is that function's one home: the dispatch writes the
#: result onto the manifest as ``stage``, and every reader downstream (the
#: reviewer prompt, the fact, the findings cache, the ledger event,
#: ``review-stats``) READS it rather than re-deriving it.
STAGE_INNER = "inner"
STAGE_BOUNDARY = "boundary"
STAGE_VALUES = frozenset({STAGE_INNER, STAGE_BOUNDARY})

#: A ``cumulative``'s span: the delta since the last boundary review, or the
#: whole bundle (``begin_review``; ``gates.boundary_frontier`` decides), or a
#: release batch on the integration base (``critic-begin --mode cumulative`` at
#: that base's tip under ``boundary_review: per_release`` derives it, as
#: ``--span release`` asks for it: release
#: anchor → HEAD, or from an older owed entry's first parent, rating only the
#: merges no boundary review read).
SPAN_BOUNDED = "bounded"
SPAN_FULL = "full"
SPAN_RELEASE = coverage_algebra.RELEASE_SPAN
SPAN_VALUES = frozenset({SPAN_BOUNDED, SPAN_FULL, SPAN_RELEASE})
#: Said on every dispatch whose release span was derived rather than asked for.
RELEASE_SPAN_DERIVED_NOTE = (
    "this checkout is the integration base at its tip, and the release check reads a release "
    "batch review here (`boundary_review: per_release`, or a fix tail deferred under it), so a "
    "`cumulative` is that review (`--span release` is derived here, not needed)"
)
STAGE_OF_MODE = {
    "chunk": STAGE_INNER,
    "final": STAGE_INNER,
    "verify-resolutions": STAGE_INNER,
    "cumulative": STAGE_BOUNDARY,
}


def stage_of(mode_token: str) -> str:
    """The review stage a mode token dispatches at — ``inner`` for a review of
    an uncommitted or delta interval, ``boundary`` for the committed bundle.

    Raises ``ValueError`` on an unknown token: every caller holds a token that
    :data:`MODE_TOKEN_TO_VERBOSE` already accepted, so an unknown one here is a
    vocabulary drift to fail loudly on, never a value to default.
    """
    try:
        return STAGE_OF_MODE[mode_token]
    except KeyError:
        raise ValueError(
            f"unknown mode token {mode_token!r} — expected one of {sorted(STAGE_OF_MODE)}"
        ) from None


def stage_of_manifest(manifest: dict) -> str:
    """The stage a manifest was dispatched at.

    Reads the recorded ``stage`` first. A manifest written before the field
    existed — a review restored from the archive, or a leftover consolidated by
    the session-end backstop — carries none, and for those the same function
    that would have written it answers from the recorded mode. That is the
    one derivation applied late, not a second home for it.
    """
    stage = manifest.get("stage")
    if isinstance(stage, str) and stage in STAGE_VALUES:
        return stage
    return stage_of(mode_token_of(manifest.get("mode")))


def mode_token_of(mode: object) -> str:
    """The mode TOKEN behind a persisted verbose mode string —
    ``"final (full review, ready for push)"`` → ``"final"``; ``"unknown"`` for
    anything unparseable.

    Facts persist the verbose form, so every reader that wants to ask *which
    mode was this* has to undo the rendering. That parse lives here, beside
    :data:`MODE_TOKEN_TO_VERBOSE` which defines the shape it undoes, so the
    vocabulary has one home — a second copy elsewhere is one edit away from
    two vocabularies that agree until they don't.
    """
    if not isinstance(mode, str) or not mode.strip():
        return "unknown"
    return mode.split(" (", 1)[0].strip()


#: Modes that spend a *full* review round. ``verify-resolutions`` is
#: deliberately absent: it is the pass that CLEARS a blocking finding, so a
#: ceiling that counted or refused one would deadlock the very gate the budget
#: is allowed to end a loop in front of but never to open.
FULL_ROUND_MODES = tuple(t for t in MODE_TOKEN_TO_VERBOSE if t != "verify-resolutions")

# Roster config (D8): protocol roles per execution shape. chunk and
# verify-resolutions are always single-pass; final/cumulative go coordinator
# when the change touches a risk surface, or when it is large in JUDGEABLE
# files.
#
# **Risk first, size second — established by replay, not assumed.** Scoring
# every candidate rule against all 82 final/cumulative review facts in the
# evidence store (35 blocking findings) by the blockers it would have sent to a
# single reviewer:
#
#   current: total files >= 5            80% coordinator,  2 blockers demoted
#   judgeable files >= 12                40% coordinator, 19 blockers demoted
#   judgeable files >= 5                 56% coordinator, 19 blockers demoted
#   risk surface OR judgeable >= 12      78% coordinator,  1 blocker  demoted
#
# Recomputable: `python3 tests/spikes/roster_rule_replay.py`.
#
# That "blockers demoted" column scores every rule the same way — blocking
# findings in reviews the rule would send single-pass — which is what makes the
# rows comparable. The ACTUAL change from the previous rule is smaller than its
# row suggests: 8 reviews move from coordinator to single-pass, and they carried
# 0 blocking and 27 warning findings between them. R3's single scored blocker
# sits in a review that already ran single-pass and found it anyway.
#
# The intuition this refutes — that record files inflate the count, so a
# record-heavy diff is a small diff paying triple review — is backwards. The
# slice it targets (>= 5 files, < 5 judgeable) is 20 reviews carrying 17
# blocking findings, 13 of which point at CODE. Record-heavy diffs are
# governance diffs, and governance diffs are where the blockers are: reviews
# touching the gate kernel yield 0.96 blocking findings each against 0.22 for
# everything else, a 4.4x discriminator that no size cut approaches (blocker-
# bearing and clean reviews overlap across 0-206 and 0-60 judgeable files).
#
# The conflation to avoid re-introducing: ``coverage_algebra.is_judgeable_path``
# answers "does this change need review COVERAGE" — a gate question, and THE
# predicate there. It does not answer "how much review DEPTH does this
# deserve." Depth is a risk question, so the roster asks a risk predicate.
#
# Size is kept only as an escalator, at the one threshold the data supports:
# 5-11 judgeable files with no risk surface touched is 13 coordinator reviews
# with ZERO blocking findings, so it demotes; 12+ escalates on volume alone
# (declared static content not counted: `_derive_roster`).
SINGLE_PASS_ROSTER = ("reviewer",)
COORDINATOR_ROSTER = ("correctness", "design")

# **Scope of that replay.** Every figure above came from THIS repo's evidence
# store, where the declared risk surfaces match 77% of reviews. An onboarded
# product that declares no `risk_surfaces:` has no risk signal of its own — the
# derived defaults are framework-shaped, the `project-state.yaml` template
# ships no list, and the `boundary-patterns.md` template yields no parseable
# paths — so for it the rule is "judgeable >= 12" alone, row 2 of the table.
# Until the review-stages plan that gap was closed by retaining the
# pre-2026-07-30 file-count rule (coordinator at 5+ changed files) as a fallback
# for undeclared repos, on the argument that "no surface matched" and "no
# signal to give" are indistinguishable at the match site and the cheaper
# review was the unsafe direction. The stage-keyed rigor norm
# (`nonfunctional-requirements.md` § Direction) retired that argument: redundant
# review is a cost, not a margin, and the boundary review still runs. Measured
# fleet-wide before retiring, 2026-08-01 → 09-17, six undeclared product repos:
#
#   fallback-only coordinator reviews     87 reviews, 48 blocking   0.55 / review
#   single-pass reviews beside them       18 reviews, 14 blocking   0.78 / review
#
# The reviews the fallback escalated found blockers at a LOWER per-review rate
# than the single-pass reviews in the same repos, so the record shows no yield
# advantage for the third reviewer; how many of the 48 one reviewer would have
# missed is not measurable from the store, and the owner's recorded decision
# accepts that bounded miss as the price of removing three reviewers from the
# commonest product change size. Recomputable:
# `python3 tests/spikes/fallback_roster_yield.py`. A product that wants deeper
# review on particular paths declares `risk_surfaces:` itself, and nothing
# prompts for it: a declared list trades the derived defaults for the owner's
# own paths — for most products, more review spent — and that is a trade to
# make deliberately, not one to be nudged into by default.

#: Judgeable-file count at which volume alone buys the coordinator, with no
#: risk surface touched. Below it the replay shows an empty blocking record.
#: Declared static content in force is not counted (:func:`_derive_roster`).
COORDINATOR_JUDGEABLE_THRESHOLD = 12

# Background reviewers run for minutes after the dispatching fork returns, so
# an early consolidate correctly finds zero partials — a silence the parent
# session can misread as "the reviewers died with the fork" and re-dispatch a
# duplicate roster (observed 2026-07-20: both rosters ran, doubling review
# cost, while the first trio was alive the whole time). The incomplete no-op
# therefore states the dispatch age and whether silence is still the normal
# in-flight state; past this grace window it flips to advising critic-end +
# re-dispatch, since indefinite waiting on genuinely dead reviewers is the
# opposite failure.
#
# Sizing, stated honestly: the guide's nominal range is 4-10 minutes, but the
# 2026-07-20 incident measured reviewers running 5-15. So 15 is the observed
# CEILING with no slack above it, not the "nominal plus slack" it may look
# like — a run at the top of the observed range can tip past the window and be
# advised to abandon while alive. That bias is deliberate: the cost of a late
# abandon-and-re-dispatch is one duplicate review, while the cost of waiting
# past a genuine death is a session that never finishes. Widen it if real runs
# start landing past 15, and prefer widening over telling the caller to wait
# forever.
_INFLIGHT_GRACE_MINUTES = 15

# A session waiting on in-flight reviewers issues no model requests, so its
# prompt cache ages out and the next turn re-reads the entire prefix — the
# token replay adopters hit when a long review finally lands. A brief readout
# on this cadence keeps the prefix warm by making a request against it.
#
# Deliberate stopgap, and the interval is the weak part: it assumes the
# 5-minute prompt cache every current adopter runs on, which nothing here can
# observe (longer-lived caches exist, and on those this cadence buys nothing).
# Sized just under 5 so a slow turn still lands inside the window.
_CACHE_WARM_INTERVAL_MINUTES = 4

#: Appended to the wait-side variants only. Past the grace window the advice is
#: to stop waiting, so warming the cache there would prolong the wrong state.
_CACHE_WARM_DIRECTIVE = (
    " While waiting, print a one-line progress note (what you are waiting on,"
    f" elapsed time) at least every {_CACHE_WARM_INTERVAL_MINUTES} minutes"
    " rather than idling silently — an idle session lets its prompt cache"
    " expire and re-reads its whole context when the partials land."
)

#: Appended wherever a caller meets a review that HAS findings — the moment the
#: fix strategy is chosen, and the only moment at which stating it changes what
#: happens next.
#:
#: The pump it closes is measured and cross-repo (CRT-3W6P): fixing findings one
#: at a time and committing each fix moves the tree per fix, so every commit
#: reopens the coverage gap and buys another 5-10 minute delta round — and each
#: round then reviews the prose the previous round's fix wrote. Observed at four
#: rounds on a ~40-line change here, and independently at four rounds in a
#: consuming repo on v3.2.1, where 100% of rounds 2-3's new findings were
#: self-inflicted by the fixing.
#:
#: It ships from the runtime rather than from a guide because the guide is read
#: hours earlier if at all: on the coordinator path the reviewing fork never
#: writes a findings summary, so `critic-consolidate` output plus
#: `.critic-findings.json` is the ONLY surface the builder is guaranteed to meet.
#: Same reasoning as :data:`_CACHE_WARM_DIRECTIVE`.
#:
#: **Disposition, not "fix everything."** Only unresolved BLOCKING findings gate
#: anything (``coverage_algebra.unresolved_blocking``); warnings and notes gate
#: nothing and are the builder's to fix, accept or file. An earlier draft said
#: "Fix them ALL", which on the common ``0 blocking, 9 warning, 16 note`` review
#: instructed exactly the reflexive fixing that ``methodology/building.md`` and
#: ``skills/critic/review-cycle.md`` tell the builder to stop — a contradiction
#: landing on the surface with the most authority at the decision moment. The
#: verify pass is likewise stated as a *coverage consequence*, not an
#: obligation: a review with nothing blocking and no judgeable fix needs no
#: second pass at all.
#:
#: The free-write list restates ``coverage_algebra.is_judgeable_path`` and would
#: drift from it silently, so ``TestBatchFixDirective`` in
#: ``tests/test_critic_consolidate.py`` parses the backticked path tokens out of
#: this string and drives its assertions from the text — drift in EITHER
#: direction fails (a predicate change, or an edit to this list alone).
#:
#: **It makes no positional cross-reference, and cannot.** There are two
#: emission sites and they print different things after it: :func:`consolidate`
#: follows with the ``NEXT-ACTION:`` line, while
#: :func:`_already_consolidated_note` follows with nothing at all — and that is
#: the coordinator path's normal case, where the reviewing fork has already
#: returned. A clause pointing at "the line below", or naming NEXT-ACTION as
#: where an answer lives, is therefore true on one path and a dangling pointer on
#: the other. Anything this text needs the reader to have must be inside it.
_BATCH_FIX_DIRECTIVE = (
    " Decide every finding in one pass: accept or file what you won't fix, and"
    " for what you will, " + gates.FIX_ORDER + ". Only unresolved BLOCKING findings"
    " gate anything; the verify pass is owed only if the fixes touch judgeable"
    " files and no later review the plan owes will carry them. "
    + gates.FIX_ORDER_AFTER_CUMULATIVE +
    " While a review runs, write what costs no new review and the drift is recorded"
    " without asking; a change that does cost one needs `--tree-changed-by-builder`"
    " at its consolidation. Free of new"
    " review, during a review and after it: everything under `.prawduct/` (change-log,"
    " backlog, project-state, build plans), `.claude/settings.json`, and `.md`"
    " files outside `skills/`, `methodology/`, `templates/`, `agents/` and a"
    " root `CLAUDE.md` or `AGENTS.md`. Everything else moves the tree: code,"
    " config, data, tests and"
    " those protected `.md` files (a comment-only edit to a code file counts)."
)


#: Carried by every zero-blocking variant that does NOT arrive holding the span
#: answer — every mode but a clean `verify-resolutions` close, and that close
#: too whenever the span could not be read (:func:`span_clause`).
#:
#: "The review is over" and "you may merge" are different claims, and only the
#: first is this function's to make: a clean `chunk` mid-plan still owes a
#: `final`/`cumulative` at end of cycle (`review-cycle.md`'s table, and the
#: advisory `_critic_session_satisfies_gate` fires for exactly that case), and
#: `check-cumulative-critic` still needs spanning coverage. Omitting it from
#: the clean branch let two code-owned surfaces assert opposite things in one
#: session, with the newer one saying "stop" — so it is a constant rather than
#: a phrase each branch remembers to repeat.
#:
#: It remains the honest text for a span nobody could read: "go ask the gate" is
#: a degraded answer, not a silent one ("advice fails soft" is not "advice fails
#: silent"). What it is NOT honest for is the case where the framework has
#: already computed the answer — see :func:`span_clause`.
_COVERAGE_IS_A_SEPARATE_QUESTION = (
    " (Whether the PR gate is satisfied, and whether the work cycle still owes a"
    " final/cumulative, are separate questions about coverage — ask them by"
    " running the gate, not by reviewing again.)"
)


#: The half of :data:`_COVERAGE_IS_A_SEPARATE_QUESTION` that survives once the
#: span answer IS in hand. Coverage becomes a statement; whether the work cycle
#: has run the review it owes is a different question over the build plan, which
#: nothing here computes, so it stays a caveat.
_WORK_CYCLE_STILL_OWES = (
    " (A review being over is not a work cycle being over — a plan mid-flight"
    " still owes its final/cumulative at the end of it.)"
)


def fact_body_counts(fact: dict) -> dict:
    """The ``counts`` block of a review fact, never ``None``."""
    return (fact.get("body") or {}).get("counts") or {}


def _span_commits(project_dir: Path, answer: dict) -> "int | None":
    """How wide the branch span is, in commits.

    The verdict itself cannot say: coverage composes over TREES, and a count of
    trees is not a number anyone can picture. ``None`` when it cannot be read,
    which drops the width from the sentence rather than guessing one — the
    clause reads correctly without it, and a wrong width is worse than none.
    """
    merge_base = (answer.get("resolved") or {}).get("merge_base")
    if not merge_base:
        return None
    rc, out, _ = evidence.run_git(
        project_dir, "rev-list", "--count", f"{merge_base}..HEAD"
    )
    out = (out or "").strip()
    if rc != 0 or not out.isdigit():
        return None
    return int(out)


def span_clause(answer: "dict | None", commits: "int | None" = None) -> str:
    """The branch-span verdict, rendered for the builder who just closed a
    clean ``verify-resolutions`` round.

    **The defect it answers.** A verify pass covers its own delta and nothing
    else, and on a clean close it says ``the review is over``. Both halves of
    that are true and the second is routinely read as branch clearance: on one
    measured consumer branch the author relayed "the branch is clean" after
    round 3, and round 4's cumulative found a BLOCKING defect that had been
    present since chunk 1 — structurally invisible to every verify round
    because it never sat inside one of their diffs. Nothing said the second
    fact, because the framework's only carrier for it told the reader to go
    *ask* the gate rather than stating an answer it had already computed.

    ``answer`` is :func:`gates.branch_coverage_verdict`'s dict — rendered here,
    never recomputed. ``commits`` is how wide the span is, passed in for the
    same reason ``price_sentence`` is: this stays a pure function of its
    arguments and the git read happens once, at the call site that already
    holds the repo.

    A span that could not be read falls back to
    :data:`_COVERAGE_IS_A_SEPARATE_QUESTION`, which is the pre-existing text and
    the honest one for "unknown".

    **Why the positive arm is past-tense and the negative arms are not.** Like
    :func:`cost_lead`, this clause is measured live and then FROZEN into
    ``.critic-findings.json``, which ``briefing._summarize_critic_findings``
    replays in later sessions. Those two are the whole class — every argument
    :func:`next_action_line` receives that is not derived from the review fact —
    and the class is decided here rather than one member at a time. The
    asymmetry is deliberate: an *unclear* branch that later became clear costs
    the reader a gate call they were already told to make, while a *covered*
    claim that went stale is read as clearance for work no review has seen,
    which is the misread this clause exists to prevent. So only the arm making
    the durable positive claim is stamped and given its re-derivation; the
    others already name ``check-cumulative-critic`` as the answer.

    **It names no prawduct-internal identifier** (``observability-strategy.md``:
    text emitted into a governed product names none) — no tree hashes, no
    review ids, no fids. A count and a branch name are the product's own facts.
    It invents no severity prefix either: it is a declarative sentence inside
    the ``NEXT-ACTION:`` line, not a second signal competing with it.
    """
    status = (answer or {}).get("status")
    if status not in ("covered", "transferred", "deferred", "blocked", "uncovered"):
        return _COVERAGE_IS_A_SEPARATE_QUESTION

    base = ((answer or {}).get("resolved") or {}).get("base_branch") or "the base"
    width = f"{commits} commit(s) since {base}" if commits is not None else base

    if status in ("covered", "transferred"):
        # An empty span — HEAD at the base, no commits of the branch's own — is
        # the permanent state of a trunk-based governed product, and composition
        # calls it covered because there is nothing to compose. Saying "review
        # evidence spans 0 commit(s)" there is a claim about evidence that was
        # never consulted, made in the review headline rather than behind a gate
        # call the builder chose to make. This chunk's premise is that stating an
        # answer beats inviting a question; that cuts both ways, and this is the
        # arm where it cuts wrong.
        path = ((answer or {}).get("verdict") or {}).get("path")
        if commits == 0 or (status == "covered" and not path):
            return (
                " There is nothing on this branch for a review to span: HEAD"
                f" sits at {base}, so the branch holds no commits of its own."
                " That is not a statement about review evidence — none was"
                " consulted." + _WORK_CYCLE_STILL_OWES
            )
        how = (
            " (granted across a base advance rather than reviewed again)"
            if status == "transferred"
            else ""
        )
        # Says so and stops — no hedge on the verdict itself. A caveat implying
        # the branch might not be covered is the same defect pointing the other
        # way, and it trains the reader to discount the clause on the branch
        # where it is load-bearing.
        #
        # **"at the HEAD this review saw" is precision, not a hedge, and it is
        # the one thing this arm cannot leave out.** The span ends at the last
        # COMMIT, and a verify
        # pass routinely reviews a dirty tree — so the fix the builder is about
        # to commit is not in the span this sentence just called covered, and
        # committing it re-opens the gate. Reporting "the branch is covered"
        # from that state is the very misread this whole clause exists to stop,
        # arriving one minute later by the other door.
        return (
            f" The branch was covered too{how}, at the HEAD this review saw:"
            f" composed review evidence spanned {width} with no blocking findings"
            " outstanding — work you had not committed yet is not in that span."
            " Re-derive with `prawduct-hook check-cumulative-critic` if the"
            " branch has moved since."
            + _WORK_CYCLE_STILL_OWES
        )

    if status == "deferred":
        # Not the covered arm: a deferred tail is unreviewed work the release
        # check still holds, so "the branch was covered" would be the misread
        # this clause exists to stop.
        files = len(((answer or {}).get("deferral") or {}).get("files") or [])
        return (
            " This verdict covers this delta only. The branch is not covered, but"
            f" its PR gate passes: evidence spans {width} up to an earlier"
            f" blocker-free review, and the {files} file(s) changed since it are"
            " a fix tail deferred to the release check (`boundary_review:"
            " per_release`), which holds the release until a release batch review"
            " has read them. Re-derive with `prawduct-hook check-cumulative-critic`."
            + _WORK_CYCLE_STILL_OWES
        )

    if status == "blocked":
        unresolved = len(((answer or {}).get("verdict") or {}).get("unresolved", []))
        return (
            " This verdict covers this delta only, and the branch is not clear:"
            f" evidence spans {width} but carries {unresolved} unresolved BLOCKING"
            " finding(s) from earlier round(s). Don't report the branch clean:"
            " `prawduct-hook check-cumulative-critic` names them and how each one"
            " clears." + _WORK_CYCLE_STILL_OWES
        )

    return (
        " This verdict covers this delta only. The branch is not covered: no"
        f" composed review evidence spans {width} end to end, so anything changed"
        " outside the deltas these rounds looked at has been reviewed by nothing."
        " Both facts are true at once and only one of them is about the branch —"
        " say both if you report this upward. `prawduct-hook"
        " check-cumulative-critic` names the cheapest route to close the gap; do"
        " not assume that route is another full review."
        + _WORK_CYCLE_STILL_OWES
    )


#: The route the fix/accept/file trio was missing, carried by BOTH arms.
#:
#: Fixing now buys a round; accepting and filing buy none. What was never on
#: offer is the option that costs *nothing extra*: when the plan has further
#: judgeable chunks, a small fix carried into the next chunk's commit rides a
#: round that was going to be bought anyway. A builder weighing "fix now or
#: accept" reaches for one of two answers because those are the two the message
#: names.
#:
#: Stated with its condition, because it is not always right — a fix that
#: changes what the bundle claims to ship belongs in the bundle, and a branch
#: with no further judgeable work has nothing to ride. And stated with its
#: failure mode: an unwritten deferral is a drop, not a deferral, so the route
#: names where to write it.
_RIDE_ALONG_ROUTE = (
    " If more judgeable work is coming on this branch, a fix can instead ride"
    " the next chunk's commit; record it in the build plan or"
    " `.prawduct/.handoff-notes.md` so that chunk meets it."
)


#: The lead of a zero-blocking close when the plan still owes a later review.
#:
#: It REPLACES the cost lead, the "if you fix some" sentence, the third route
#: and the round price rather than following them, because under it all four
#: are false: the next ``chunk``/``final`` review starts at the tree this review
#: just covered (``gates.covered_frontier``), so a fix committed now is covered
#: by a review the plan is paying for anyway. Appended after them, it would be
#: an exception trailing advice that still leads with "a fix buys a round".
_RIDES_NEXT_REVIEW_LEAD = (
    "This plan still owes a later review, and it will start from the tree this"
    " review just covered once that tree is a commit. So commit it as it"
    " stands first, then fix what is worth fixing and commit that separately:"
    " the next chunk's review covers the fix, not a round of its own. Don't"
    " run `verify-resolutions` for it. "
)

#: The same lead when what the plan still owes is its boundary ``cumulative``
#: (a ``Type: cumulative-final`` last chunk, or a short plan): that review spans
#: the branch from the merge-base, so it covers a fix committed before it just
#: as a later chunk's review would. Its own text because the chunk wording
#: would promise a chunk review that is not coming.
_RIDES_BOUNDARY_REVIEW_LEAD = (
    "This plan still owes its boundary `cumulative`, which reviews the branch"
    " from the merge-base. So commit this tree as it stands, then fix what is"
    " worth fixing and commit that too: the cumulative covers the fix, not a"
    " round of its own. Don't run `verify-resolutions` for it. "
)


def _rides_lane_review_lead() -> str:
    """The same lead when the review still owed is the per-release lane's
    (``critic_mode.OWED_LANE``): under ``boundary_review: per_release`` an
    eligible plan's boundary moved to the release, so no ``cumulative`` is
    coming, and the lane's whole-branch ``chunk`` starts from the tree this
    review covered once it is a commit. Built on call: ``critic_mode`` is
    imported lazily, as everywhere in this module."""
    from . import critic_mode  # noqa: PLC0415 — lazy; critic_mode imports this module lazily too

    return (
        f"This plan still owes {critic_mode.LANE_REVIEW_NAME}, which starts from the"
        " tree this review just covered once that tree is a commit. So commit it as"
        " it stands, then fix what is worth fixing and commit that too: that review"
        " covers the fix, not a round of its own. Don't run `verify-resolutions` for it. "
    )


#: What fixing a non-blocking item costs, and how to find out before paying it.
#:
#: Shared by every zero-blocking close that still carries something a builder
#: might fix — findings or demoted observations. Fixing is the one response to
#: those items that moves the tree, so a close that offers "accept" without also
#: saying what the alternative costs is weighing one route and hiding the other.
#:
#: **It no longer sends the builder to price the batch.** It used to name
#: ``cost-of-commit <paths>`` and explain that a `free` batch needs no pass —
#: which is the question :func:`cost_lead` now ANSWERS in this message's first
#: sentence. Carrying both made the close state the answer and then ask the
#: reader to go compute it, which is the state #831 was filed about, surviving
#: its own fix. The re-derivation pointer still ships, once, inside the clause
#: that makes the claim needing re-deriving.
_IF_YOU_FIX_SOME = (
    " If you fix some, " + gates.FIX_ORDER + "." + gates.BLAST_RADIUS_CHECK
    + " Dispatch exits 3 (`no review"
    " needed`) when the fixes touch nothing judgeable, so dispatching is how you"
    " find out, and exit 3 is the answer, not a cue to retry in another mode."
    " Judge by the gate after the commit, not by output printed before it."
)


#: Why every clause here is past-tense and carries a re-derivation.
#:
#: This sentence is measured from LIVE state at consolidation and then FROZEN:
#: ``fact_to_cache_record`` writes it into ``.critic-findings.json``, whose
#: designated later reader is ``briefing._summarize_critic_findings`` — the one
#: its own comment calls definitionally the reader who lost the reviewer's
#: report. The modal sequence inverts the advice: a review runs against a dirty
#: judgeable tree, the record freezes "a fix buys no extra round", the builder
#: commits, and a later session reads that against a clean tree where each fix
#: buys the whole round this scope exists to remove.
#:
#: ``core.md``: never write a present-tense state claim into a durable
#: document — write the dated measurement plus the command that re-derives it.
#: So the tense says when it was true and the pointer says how to re-ask, which
#: makes ONE wording honest on both the relayed in-session line and the
#: persisted record. Splitting them into two variants was the alternative and
#: it fails the same file's one-home rule.
_REDERIVE_COST = (
    "Re-derive with `prawduct-hook cost-of-commit` if the tree has moved since."
)


def tree_is_covered_by(capture: "dict | None", anchor_tree: "str | None") -> bool:
    """Does the review that just landed COVER the working tree as it stands?

    Extracted rather than inlined because a mutation sweep found three
    survivors in the inline version, all of them in the comparison rather than
    in the message: the only tests were of the pure renderer and a structural
    check too narrow to see them. An inlined comparison is testable only
    through whatever renders it.

    **Fails soft in the safe direction.** A degraded capture returns False, so
    the close renders its ordinary advice rather than a coverage claim nothing
    verified — an unverifiable "you are covered" is the one answer that would
    send a builder to commit work no review saw.
    """
    if not capture or capture.get("status") != "ok":
        return False
    if not anchor_tree:
        return False
    return capture.get("tree") == anchor_tree


def judgeable_untracked(capture: "dict | None") -> "list[str] | None":
    """The untracked files in ``capture`` that a verbatim commit must carry, or
    ``None`` when the capture could not list them.

    Narrowed to the coverage gate's own predicate because that is the gate the
    advice is about: leaving out a prose or metadata file rides a free edge, so
    naming one would be noise; leaving out anything judgeable (an OS metadata
    file included) opens an interval no review covers.
    """
    if not capture or capture.get("status") != "ok":
        return None
    listed = capture.get("untracked")
    if listed is None:
        return None
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    return [p for p in listed if coverage_algebra.is_judgeable_path(p)]



#: The mechanical question, answered — not handed to the builder to go run.
#:
#: #831's finding: the fix/accept call is EVALUATIVE today ("is this worth
#: fixing?"), which is unanswerable with a complete remedy already in hand —
#: it always feels yes. The mechanical question that replaces it is *"am I
#: already making a judgeable commit?"*, because that is what decides whether
#: a fix is free or costs a whole round. Both inputs were already computed
#: somewhere and neither reached this message: :func:`coverage.commit_cost`
#: prices the tree, :func:`telemetry.round_price` prices a round, and
#: ``_IF_YOU_FIX_SOME`` told the builder to go run the first one himself.
#: Measured 2026-09-19: that decision was made ~30 times across two branches
#: with neither number in front of it.
#:
#: **Why the working tree and not the findings' own files.** Pricing the files
#: the findings NAME answers a different question — "what would fixing all of
#: these cost" — which is not the one the builder is asking and not the one
#: #831 states. The tree is what makes the question answerable without
#: guessing which findings the builder intends to act on.
#:
#: **Why this adds information rather than removing it.** #832 was closed
#: NOT_PLANNED on the ground that suppressing finding content is satisfiable
#: by rating WARNING instead, which displaces work up a severity while every
#: metric reads as success. That closure is the design steer for this whole
#: scope: the lever has to ADD cost information. Nothing here hides a finding.
#:
#: Pure, like :func:`next_action_line` beside it — the caller reads git and the
#: ledger once per consolidation and passes both results in, so the two
#: carriers of this sentence cannot quote different numbers and no digit is
#: restated in this module (``architecture.md``: every fact has one home).
def cost_lead(
    cost: "dict | None",
    tree_now_covered: bool = False,
    untracked: "list[str] | None" = None,
) -> str:
    """The leading sentence of a zero-blocking close: what fixing costs here,
    and what that implies.

    ``cost`` is :func:`coverage.commit_cost`'s verdict for the WORKING TREE. It
    may carry a degraded state, and a degraded state renders its REASON — never
    a reassuring default. What a round COSTS is deliberately not rendered here:
    :func:`telemetry.format_round_price` owns that sentence and the close
    already carries it, so stating it twice would put two carriers on one fact. ``architecture.md`` § Direction makes this advice, so it fails
    soft; ``core.md`` makes "advice fails soft" not "advice fails silent", so
    an unpriceable tree says it could not be priced and recommends the
    conservative read, which is the one that does not spend a round by
    surprise.

    ``tree_now_covered`` says the review just consolidated COVERS the current
    working tree — which inverts the advice, and is #851. ``commit_cost`` asks
    only whether paths are judgeable; it cannot know a review just anchored
    here. Once one has, the commit this lead would call free is already covered,
    and the next edit opens a NEW delta needing its own pass whatever its paths
    are. Measured live on 2026-09-19 building this scope's own predecessor: the
    close said a batch of fixes was free, and it bought a full round.

    ``untracked`` (:func:`judgeable_untracked` of the same capture) is read only
    by that arm: the covered tree includes those files, so "verbatim" has to say
    so, or a commit of the tracked files alone deletes them from the reviewed
    tree and the gate reads ``uncovered``.

    Returns ``""`` when ``cost`` is absent, so a caller that did not compute it
    renders exactly the message it rendered before this existed.
    """
    if not cost:
        return ""
    if cost.get("reason"):
        return (
            "Fixing could not be priced at review time"
            f" ({cost['reason']}) — that is a missing number, not a small one."
            " Decide as if a fix buys a round."
        )
    judgeable = cost.get("judgeable") or []
    if tree_now_covered:
        # Ahead of BOTH ordinary arms: whether the tree is dirty stops being the
        # question once a review has anchored on it. Saying "you are already
        # making a judgeable commit" here is true of the tree and false about
        # the cost, which is the exact inversion #851 records.
        # The operative half is identical either way: the next edit opens a
        # new delta. What differs is whether there is anything to commit —
        # telling a builder with a clean tree to "commit this tree verbatim"
        # names a step they cannot take, and advice that cannot be followed is
        # how a reader learns to discount the rest of the sentence.
        carry = (
            "so the commit that carries it is already paid for"
            if cost.get("paths")
            else "and your tree is clean, so there is nothing left to pay for"
        )
        if not cost.get("paths"):
            act = "Recommended: stop here;"
        elif untracked:
            act = (
                "Recommended: commit this tree verbatim, including the untracked"
                f" {name_paths(untracked)} (`git add -A`), and stop;"
            )
        else:
            act = "Recommended: commit this tree verbatim and stop;"
        return (
            f"This review covers your working tree as it stands, {carry}, and"
            " the next edit after it, judgeable or not, opens a new delta that"
            " needs its own `/prawduct:critic verify-resolutions`."
            f" {act} fix anything further only if it is worth a round of its own."
        )
    if judgeable:
        return (
            f"At review time you were already making a judgeable commit"
            f" ({len(judgeable)} uncommitted judgeable file(s)), so a fix"
            " batched into it bought no extra round."
            f" {_REDERIVE_COST} Recommended while that holds: fix what is worth"
            " fixing, accept the rest."
        )
    tree = (
        "nothing judgeable was uncommitted"
        if cost.get("paths")
        else "your tree was clean"
    )
    return (
        f"At review time you were not making a judgeable commit ({tree}), so the"
        " first judgeable fix bought a whole review round."
        f" {_REDERIVE_COST} Recommended while that holds: accept these unless a"
        " fix is worth that."
    )


def carried_blocking(facts: list[dict], base_tree: "str | None",
                     this_review_id: "str | None",
                     counted: "list[dict] | None" = None,
                     *, anchor_id: "str | None" = None) -> list[dict]:
    """Blocking findings this verify pass inherits and has NOT resolved: every
    blocker the gate still counts at the tree the pass anchors on, given
    ``counted``; the anchor's own unresolved blockers when it is not.

    **The failure this exists for.** A verify pass can discharge one finding by
    reference to another — "R-12 is implicitly closed by R-1's fix, same class"
    — and write a resolution fact for R-1 only. Its own counts are then 0
    blocking, so it reports the review is over, and the operator relays that.
    The gate disagrees: R-12 has no resolution fact and still blocks. Worse, by
    then R-12 sat on a superseded round that no later verify pass named again,
    so the only remaining route was a full ``cumulative`` — a whole review
    round spent on bookkeeping for a defect that was fixed and confirmed fixed
    two rounds earlier. Reported as #711, where it cost exactly that; #334 is
    why a later pass now names it (``counted``, below).

    **Why this reads facts and not the reviewer's prose.** The tempting fix is
    to parse "implicitly closed by" out of the summary and mint R-12's fact from
    it. Two reasons not to. The phrasings are an open set, so a parser that
    misses one fails silently in the same direction as the bug. And
    ``data-model.md`` forbids the result outright: a resolution fact requires a
    ``verify-resolutions`` origin (or an ``inherited-baseline`` one, backed by a
    base-tree test run naming every failing id) and a pre-existing target
    finding — minting one from narration would record a judgment nobody made. So nothing is
    invented here; the pass simply stops being able to claim it finished while a
    blocker it inherited is still outstanding.

    **What it owes is the gate's question, not a second one (#334).**
    ``counted`` is :func:`gate_counted_blockers`' answer at ``base_tree`` —
    ``coverage.open_blockers``, the unresolved blockers the gate's own
    composition counts on the path from the merge base to the anchor's tree.
    That names an earlier round's blocker the anchor alone would strand (the
    gate still counts it, so the pass owes it a verdict), and it does NOT name
    one a clean spanning review routed around (the gate has stopped counting
    it, so naming it would manufacture a round the gate does not need and a
    NOT DONE the gate contradicts). "Has no resolution fact" is half of the
    gate's predicate; asking it alone is the drift this replaces. The pass's
    own review is never carried: its blockers are its counts.

    **Without ``counted`` it is the anchor alone** — the posture before #334,
    for a caller whose composition was unavailable (no merge base, no path to
    the anchor). The anchor is the review the pass verifies, as
    ``coverage_algebra.prior_review`` answers it: ``anchor_id`` is the id the
    pass anchored to — the dispatch's choice before the fact exists (the
    findings cache's pointer, or this branch's newest review), the fact's
    recorded ``verifies`` after — and the probe carries it, so the link
    follows it; an id the store does not hold carries nothing. Only a fact
    from before that record passes ``None`` and is linked by tree: structural,
    without reading ``.critic-findings.json`` (D7), and never "most recent
    fact" — the store is shared by every worktree of the clone, so a sibling's
    newer review would otherwise be picked up as this branch's anchor. Only
    BLOCKING is carried: warnings stay reachable through ``disposition``
    against their own review id.

    Returns ``[]`` when there is nothing to carry, which is the honest answer
    rather than a defensive one. Entries are ``{"review_id", "fid", "title",
    "files", "scope", "closure", "members"}`` (keys present when the finding had
    them), in the order the composition listed them, else in finding order.
    The last three (#847) are read from the recorded finding on both paths —
    the composition lists blockers by id and title, not by what the reviewer
    enumerated — so the roll-call can hand the verifier the member list.
    ``same_defect_as`` is added by :func:`_mark_carried_groups` where carried
    blockers of one review look like one defect.
    """
    keys = ("fid", "title", "files")
    scope_keys = ("scope", "closure", "members")
    if counted is not None:
        recorded = evidence.findings_index({"facts": facts})
        out = []
        for c in counted:
            if c.get("review_id") == this_review_id:
                continue
            entry = {"review_id": c.get("review_id")}
            entry.update({k: c.get(k) for k in keys if k in c})
            finding = recorded.get((c.get("review_id"), c.get("fid"))) or {}
            entry.update({k: finding[k] for k in scope_keys if k in finding})
            out.append(entry)
        return _mark_carried_groups(out, facts)
    reviews = evidence.facts_of_kind({"facts": facts}, "review")
    # The pass as the link rule sees it: its id places it in store order
    # (strictly-before excludes it and anything recorded after it), its base
    # is the caller's — at dispatch it is not in the store yet — and its
    # anchor, when the caller holds one, decides over the tree.
    probe_body: dict = {"base_tree": base_tree}
    if anchor_id is not None:
        probe_body[coverage_algebra.VERIFIES_KEY] = anchor_id
    anchor = coverage_algebra.prior_review(
        reviews, {"id": this_review_id, "body": probe_body}
    )
    if anchor is None or anchor.get("id") == this_review_id:
        return []
    resolved = coverage_algebra.resolution_index(facts)
    out = []
    for finding in coverage_algebra.unresolved_blocking(anchor, resolved):
        entry = {"review_id": anchor.get("id")}
        entry.update({k: finding.get(k) for k in keys + scope_keys if k in finding})
        out.append(entry)
    return _mark_carried_groups(out, facts)


def _mark_carried_groups(carried: list[dict], facts: list[dict]) -> list[dict]:
    """``carried`` with ``same_defect_as`` on each blocker that
    :func:`likely_duplicate_groups` groups with another carried blocker of the
    SAME review, so the roll-call can list one defect under one entry.

    Grouped over the carried blockers' recorded findings ONLY, never the
    review's whole list: grouping is transitive, so a resolved or non-blocking
    finding resembling each of two blockers would otherwise link two blockers
    that resemble nothing of each other, and the roll-call would tell the
    verifier they are one check. Blockers from different reviews are never
    grouped — their ids answer to different review facts. Each id keeps its
    own entry; only the rendering changes."""
    carried_fids: dict = {}
    for c in carried:
        carried_fids.setdefault(c.get("review_id"), set()).add(c.get("fid"))
    for fact in evidence.facts_of_kind({"facts": facts}, "review"):
        review_id = fact.get("id")
        if review_id not in carried_fids:
            continue
        owed = [
            f for f in (fact.get("body") or {}).get("findings") or []
            if isinstance(f, dict) and f.get("fid") in carried_fids[review_id]
        ]
        for group in likely_duplicate_groups(owed):
            for c in carried:
                if c.get("review_id") == review_id and c.get("fid") in group:
                    c["same_defect_as"] = [fid for fid in group if fid != c.get("fid")]
    return carried


def gate_counted_blockers(
    project_dir: Path,
    facts: list[dict],
    base_tree: "str | None",
    *,
    resolved: "dict | None" = None,
    read: "dict | None" = None,
) -> "list[dict] | None":
    """The ``counted`` :func:`carried_blocking` takes: ``coverage.open_blockers``
    at the verify pass's ``base_tree``, or ``None`` when that composition is
    unavailable — which :func:`carried_blocking` reads as "the anchor alone",
    never as "none owed". One adapter, so the dispatch roll-call, the
    actionable count, the consolidation ``NOT DONE`` line and the derived cache
    record ask the gate identically. ``resolved`` and ``read`` pass through
    (:func:`coverage.open_blockers`)."""
    answer = coverage.open_blockers(
        project_dir, facts, base_tree, resolved=resolved, read=read
    )
    return answer["blockers"] if answer.get("status") == "ok" else None


def uncertified_clause(mode: str, open_chunks: "list[str]") -> str:
    """The sentence a whole-plan review that named no chunk ends on, while
    chunks stay open after it (#1081).

    Its proposal prints only to ``critic-begin``'s stderr, inside the forked
    critic, so without this a boundary review that proposed nothing left the
    plan's shipped chunks open in silence until the release archived them as
    unbuilt. The review may still have certified other chunks by its tree span
    (a commit in its interval building them), so the sentence speaks only of
    the chunks ``open_chunks`` lists, which are read after that."""
    ids = ", ".join(open_chunks)
    return (
        f"This {mode} review named no chunk, and the plan still has open chunk(s) "
        f"{ids}. If they are "
        f"this branch's work, pass `--chunks {','.join(open_chunks)}` on the next "
        "`/prawduct:critic` dispatch — without it, a review certifies only the chunks "
        "its interval builds."
    )


def next_action_line(
    fact_id: "str | None",
    blocking: int,
    warning: int,
    note: int,
    price_sentence: "str | None" = None,
    carried: "list[dict] | None" = None,
    span: "str | None" = None,
    observations: int = 0,
    cost: "str | None" = None,
    rides_next_review: "str | None" = None,
    uncertified: "tuple[str, list[str]] | None" = None,
    waived: "list[str] | None" = None,
    rounds_clause: str = "",
    groups: "list[list[str]] | None" = None,
) -> str:
    """:func:`_next_action_core`'s sentence, ending on :func:`uncertified_clause`
    when ``uncertified`` (the review's mode and the plan's open chunks) says a
    whole-plan review certified nothing. Every arm carries it: a fix round does
    not change which chunks this review left open. ``groups`` (the review's
    :func:`likely_duplicate_groups`) adds :func:`duplicate_groups_clause` last,
    on every arm, for the same reason.

    ``waived`` names this review's BLOCKING findings consolidate waived as
    inherited from the base tree. They still count in ``blocking`` on the
    fact, so they are taken out here and named first: told to fix them, the
    builder would buy the very round the waiver exists to save. Its one caller
    is :func:`fact_to_cache_record`, which derives the list from the store
    (:func:`dispositions.inherited_waivers`); the relayed ``NEXT-ACTION:`` line
    is that record's own ``next_action``, so no caller computes it twice."""
    if waived:
        blocking = max(blocking - len(waived), 0)
    line = _next_action_core(
        fact_id, blocking, warning, note, price_sentence, carried, span,
        observations, cost, rides_next_review, rounds_clause,
    )
    if waived:
        line = (
            f"{len(waived)} BLOCKING finding(s) ({', '.join(waived)}) failed on"
            " the merge-base tree too and are waived as inherited (`origin:"
            " inherited-baseline` resolution facts); no fix or verify round is"
            " owed for them. " + line
        )
    if uncertified:
        line += " " + uncertified_clause(*uncertified)
    if groups:
        line += " " + duplicate_groups_clause(groups)
    return line


def _next_action_core(
    fact_id: "str | None",
    blocking: int,
    warning: int,
    note: int,
    price_sentence: "str | None" = None,
    carried: "list[dict] | None" = None,
    span: "str | None" = None,
    observations: int = 0,
    cost: "str | None" = None,
    rides_next_review: "str | None" = None,
    rounds_clause: str = "",
) -> str:
    """The one sentence the BUILDER needs, computed from the fact's own counts
    and written into ``.critic-findings.json`` by :func:`fact_to_cache_record`.

    **Why this field exists at all.** Every other carrier of the
    loop-termination rule is a *pull* carrier, and the builder that most needs
    it is the one least likely to pull. ``methodology/building.md`` states the
    rule under "Resolve findings", but a builder reaches it only by entering a
    build plan — and a branch with no plan (an ordinary framework fix, an
    ad-hoc lane) never does. ``skills/critic/review-cycle.md`` states it more
    fully and is read by nobody in the builder role. :data:`_BATCH_FIX_DIRECTIVE`
    is the runtime carrier and *cannot reach the builder on the single-pass
    path*: ``verify-resolutions`` and ``chunk`` are always single-pass, so
    ``critic-consolidate`` runs in the reviewer's context — the fork's own call,
    or the SubagentStop hook's for a review the fork handed to a dispatched
    reviewer — and the directive prints there, never into the builder's. The docstring above
    :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE` already records that reasoning for
    its own sake; this is the same gap answered where it can be closed.

    Measured on a released version (v3.2.3), one consumer branch: ten Critic
    rounds, of which rounds five onward were the builder fixing WARNINGs that
    gated nothing. The transcript contains zero reads of either prose carrier
    and zero occurrences of the batch-fix directive, against seven occurrences
    inside reviewer forks. The builder did read the findings — so the findings
    file is the carrier that had a reader and no message.

    ``.critic-findings.json`` is a derived VIEW (D7): no gate reads it, so a
    line here can never weaken one. It is advice delivered where the decision
    is made.

    ``price_sentence`` is :func:`telemetry.format_round_price`'s output, passed
    in rather than derived here so this stays a pure function of its arguments
    and the ledger read happens once per consolidation. **Both arms carry it.**
    The blocking arm used to say only that deferring "turns one review into
    several" — a rule, not a price, which is the first of the five failures a
    v3.2.4 consumer reported after reading these carriers and running six rounds
    anyway. For the same reason the blocking arm now also names the accept
    route: it already orders the builder to decide the WARNING/NOTE findings in
    the same pass, and the command for the cheapest of those decisions lived
    only in the arm the builder does not reach when something is blocking.

    ``rounds_clause`` is :func:`coverage.branch_rounds_clause`'s output (#815),
    passed in like ``price_sentence`` and for the same reason. It rides the
    arms that offer a fix (the blocking arm and the fix tail), after the
    price: it is the branch's count of rounds already bought, read where the
    next one is decided. Not on a clean close, where nothing is to be fixed,
    nor under ``rides_next_review``, where a fix buys no round."""
    ref = fact_id or "<review-id>"
    price = f" {price_sentence}" if price_sentence else ""
    # Leads the two zero-blocking arms that still carry a fix decision, and
    # ONLY those. The blocking arm's next move is to fix regardless of price,
    # and the truly-empty close has nothing to fix — a cost verdict on either
    # would be a number with no decision attached to it.
    lead = f"{cost} " if cost else ""
    # When a later review on the plan will cover a fix, the cost lead, the
    # fix-some sentence, the third route and the price all describe a round
    # that will not be bought — so one lead replaces all four (see
    # `_RIDES_NEXT_REVIEW_LEAD`). The blocking arm below never reads either:
    # blockers clear only through `verify-resolutions`, whatever is owed later.
    fix_tail = _IF_YOU_FIX_SOME + _RIDE_ALONG_ROUTE + price + rounds_clause
    if rides_next_review:
        from . import critic_mode  # noqa: PLC0415 — lazy; critic_mode imports this module lazily too

        lead = (
            _RIDES_BOUNDARY_REVIEW_LEAD
            if rides_next_review == critic_mode.OWED_BOUNDARY
            else _rides_lane_review_lead()
            if rides_next_review == critic_mode.OWED_LANE
            else _RIDES_NEXT_REVIEW_LEAD
        )
        fix_tail = ""
    # `span` is :func:`span_clause`'s output, rendered by the caller for the
    # same reason `price_sentence` is. Absent (every mode but a clean
    # `verify-resolutions` close) the clause stays what it always was: go ask
    # the gate.
    coverage_clause = span if span is not None else _COVERAGE_IS_A_SEPARATE_QUESTION
    if carried:
        named = "; ".join(
            f"{c['review_id']}/{c.get('fid', '?')}"
            + (f" — {c['title']}" if c.get("title") else "")
            for c in carried
        )
        # Ordered ABOVE the plain blocking arm on purpose. That arm tells the
        # builder to fix this round's findings, and a builder who fixes only
        # those and re-verifies never looks at the inherited id: this review's
        # findings do not include it. The next pass's roll-call still names it
        # while the gate counts it (#334), but only this line says, NOW, that
        # the review is not over — #711 was a builder relaying "done" here.
        own = (
            f"{blocking} BLOCKING finding(s) of its own and "
            if blocking
            else "no blocking findings of its own, but "
        )
        return (
            f"NOT DONE. This review has {own}{len(carried)} BLOCKING finding(s)"
            f" from this branch's earlier review rounds that are still unresolved: {named}."
            " A verify pass records a resolution only for a finding it names in"
            " `resolutions`. One discharged in prose alone (\"implicitly closed"
            " by\", \"same class as\", \"recorded via\") got no fact, and the"
            " gate reads facts, so it still blocks."
            + (
                " Fix this review's findings, then re-run"
                if blocking
                else " Re-run"
            )
            + " `/prawduct:critic verify-resolutions` and give each finding above"
            " its own entry in `resolutions` (a fix verified by the same edit is"
            " still its own entry). Leave one out only if it is still broken, and"
            " then say so rather than reporting the review complete."
        )

    if blocking:
        return (
            f"{blocking} BLOCKING finding(s) gate this work. Fix them, and decide"
            " every other finding in the same pass (fix, or accept with"
            f' `prawduct-hook disposition {ref} <fid> --accept "<reason>"`,'
            " which needs no review and moves no tree): " + gates.FIX_ORDER + "."
            + gates.BLAST_RADIUS_CHECK
            + _RIDE_ALONG_ROUTE
            + price
            + rounds_clause
        )
    if not (warning or note):
        # "0 findings, N observations" is the modal close of an inner-stage
        # pass, which rates only the inner BLOCKING set as findings. The
        # observations are named so the reviewer's own `### Observations`
        # report and this line agree, and nothing asks for an answer to them:
        # an observation needs no disposition (#1128).
        if observations:
            return (
                lead
                + f"0 blocking, 0 findings — the review is over. Its"
                f" {observations} observation(s) gate nothing and need no answer"
                " (they are under `observations` in `.critic-findings.json`)."
                + coverage_clause
                # This is the one clean close that still carries actionable
                # items, so it is the close where a builder is most likely to
                # fix one — and fixing is the route that buys a round. It
                # therefore owes the same cost of fixing, the same free route
                # and the same price the warnings arm prints.
                + fix_tail
            )
        return (
            "0 blocking, 0 other findings — the review is over, and there is"
            " nothing to disposition."
            + coverage_clause
        )
    obs = (
        f", nor do its {observations} observation(s), which need no answer"
        if observations
        else ""
    )
    # A `note` count is nonzero only on a fact recorded before `note` stopped
    # being a finding severity; such a fact still renders.
    notes = f" and {note} note(s)" if note else ""
    return (
        lead
        + f"0 blocking — the review is over. Its {warning} warning(s){notes}"
        f" gate nothing{obs}. Decide each finding: accept by default with"
        f' `prawduct-hook disposition {ref} <fid> --accept "<reason>"` (no'
        " review, no tree move), or fix."
        + coverage_clause
        + fix_tail
    )


#: Delivered at `verify-resolutions` DISPATCH — before the reviewer judges each
#: prior finding, not after it has.
#:
#: Public because :func:`dispatch_directives` renders it for ``cmd_critic_begin``
#: in ``bin/prawduct-hook`` and for the manifest; it lives here so the
#: directives the review data plane emits are read and edited together.
#:
#: **Why dispatch and not consolidation.** The obvious slot is beside
#: :data:`_BATCH_FIX_DIRECTIVE` in :func:`consolidate`, on a "this review
#: recorded resolutions" trigger. That slot is downstream of the claim on every
#: path that can carry one: the reviewer writes its ``resolutions`` into the
#: partial and only THEN does consolidation run — the reviewing fork's own call,
#: or the SubagentStop hook's when the fork handed the review to a dispatched
#: reviewer — so the directive would reach an agent that has already made the
#: claim and is one step from exiting, or nobody. Nor does it carry to the
#: builder: the Critic skill is ``context: fork``, and the
#: fork's report-back instruction (``skills/critic/goals-1-3.md``) enumerates
#: findings and a summary, not the consolidator's stdout. Dispatch is the same
#: reader in the same review, one step earlier, and upstream of the claim.
#:
#: **Why the rule is worth a directive at all.** A resolution is the only
#: reviewer output that WEAKENS a gate: ``coverage_algebra.resolution_index``
#: admits both ``fixed`` and ``waived``, and either one lifts a blocking finding
#: out of ``unresolved_blocking`` with nothing downstream re-checking it. It is
#: also the judgment most cheaply made from memory — the reviewer read the fix
#: commit minutes ago and remembers it landing.
#:
#: The no-execution clause is not filler. The Critic cannot run the suite (its
#: ``allowed-tools`` grant no test runner — CRT-3X9D), so "the test passes now"
#: is a resolution rationale it structurally cannot have verified;
#: ``TestResolutionIsAClaimDirective`` pins every command this text names
#: against that grant so a future edit cannot instruct the impossible.
#:
#: **Every clause after the general statement is the descent, and it is
#: load-bearing.** An upleveled rule earns its durability by being general and
#: loses all of its effect there: a reader agrees with "a resolution is a claim"
#: and writes the same unchecked ``fixed`` it was going to write, because
#: nothing made it recognize THIS disposition as an instance. So the general
#: sentence is followed by the act to perform ("name the evidence you read")
#: and instances concrete enough to pattern-match against. The act and the
#: instances carry the rule; where the reviewer spends its attention is left to
#: the reviewer.
RESOLUTION_IS_A_CLAIM_DIRECTIVE = (
    "PRAWDUCT: a resolution is a claim about the tree, and it weakens a gate —"
    " `fixed` and `waived` BOTH lift a blocking finding out of"
    " `unresolved_blocking`, and nothing downstream re-checks either. For each"
    " prior finding, name the evidence you read before writing the disposition:"
    " the search that comes back empty, the `git show` of the hunk, the file and"
    " line you opened — not that the fix commit looked right, and not that you"
    " are confident. You cannot run the suite from here, so \"the test passes"
    " now\" is never something you verified. A finding you could not settle from"
    " the tree is LEFT OUT of `resolutions`: omitting it keeps it blocking,"
    " which is the answer that fails closed. Two that read as resolved and are"
    " not — a diff read instead of the file it changed, and a finding that named"
    " a CLASS but was closed at the sites it happened to name: re-run the"
    " finding's own reason as a search before you write `fixed`, because the"
    " members that survive are the ones outside this delta, and a longer list of"
    " names is not a resolution."
)


def account_for_prior_blockers_directive(carried: list[dict]) -> str:
    """The roll-call a verify dispatch hands its reviewer: every blocking
    finding the gate still counts at the tree being verified — the round being
    verified and any earlier round of the branch (:func:`carried_blocking`,
    #334) — by id, each of which must come back with a verdict.

    **Why the consolidation check is not enough on its own.** That check acts
    AFTER the reviewer has written ``resolutions`` — it can refuse to let the
    pass claim it finished, but by then the round is spent and the remedy is
    another round. This acts BEFORE, at the only moment the advice can still
    change what gets written. The two are the same rule at the two times it can
    be applied, which is why the plan asked for both.

    **And why the existing directive pushes the wrong way here.**
    :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE` tells the reviewer that a finding it
    could not settle is LEFT OUT of ``resolutions`` — correct, and load-bearing,
    because omission is the fail-closed answer and a resolution is the only
    reviewer output that WEAKENS a gate. But read alone it frames omission as
    always-safe, and it is not: omitting a finding you believe you FIXED is how
    #711 happened. The distinction is between *could not settle* (omit, and the
    gate keeps blocking, which is right) and *settled by another finding's fix*
    (name it, or the record loses a judgment you actually made). This directive
    supplies the roll-call that makes the difference actionable, and is printed
    adjacent to the other so neither is read without the other.

    Returns ``""`` when there is nothing to account for — a roll-call of nothing
    is noise, and a directive that fires on every dispatch trains its reader to
    skip the block it lives in.

    **Per member, where the finding enumerated them (#847 D3).** A finding the
    reviewer recorded ``members`` for is listed with its ``closure`` and each
    member by id and site, because consolidation will append its ``fixed``
    resolution only when that resolution's ``members`` answers every id — this
    is the before half of that rule. A ``class`` finding with no members is
    named unbounded: no list can close it, only a construction. An instance, or
    a finding that gave no scope, renders as it always did.
    """
    if not carried:
        return ""
    lines = "\n".join(_roll_call_lines(carried))
    member_rule = (
        "\nA finding listed with members is recorded `fixed` only when its"
        " resolution's `members` answers every id: `{\"id\": \"m1\","
        " \"disposition\": \"fixed\", \"evidence\": \"<what you read>\"}`, or"
        " `waived` with a `rationale`. Leave one out and the resolution is not"
        " recorded, so the finding keeps blocking."
        if any(c.get("members") for c in carried) else ""
    )
    return (
        "PRAWDUCT: this branch's reviews — the round you are verifying and any"
        " earlier round — left these BLOCKING finding(s) unresolved. The ids name"
        " their own review, so an earlier round's finding is resolved against"
        " that review. Every one of them must come back with a verdict:\n"
        f"{lines}\n"
        "For each: put it in `resolutions` if it is fixed — INCLUDING one fixed"
        " by another finding's edit, which is still its own entry, because a"
        " resolution is recorded per finding and prose saying \"implicitly closed"
        " by\" or \"same class as\" writes no fact. Leave it OUT only if it is"
        " genuinely still broken, and then say so in your findings. Silence on"
        " one of these ids is the one outcome that is always wrong: it reads as"
        " \"still broken\" to the gate and as \"handled\" to the operator, and"
        " those cannot both be true."
        + member_rule
    )


def _roll_call_lines(carried: list[dict]) -> list[str]:
    """The roll-call's lines, a likely-duplicate group under ONE entry.

    The first member of a group leads and names the others; a later member is
    folded under it, on a sub-line carrying its own id and title, unless it
    enumerated ``members`` or is a class finding, whose own list the verifier
    must answer, so it keeps its own entry. The title stays because the
    grouping is a fuzzy match: the verifier is the one who decides whether the
    ids really are one defect, and it can only do that reading each. The
    directive's instruction that each id needs its own ``resolutions`` entry
    is unchanged: the fold says the ids are probably one check, not one
    resolution."""
    lines = []
    printed: set = set()  # ids already on a line, as a lead or folded into one
    for c in carried:
        key = (c.get("review_id"), c.get("fid"))
        if key in printed:
            continue
        printed.add(key)
        also = [
            other for other in carried
            if other.get("review_id") == c.get("review_id")
            and other.get("fid") in (c.get("same_defect_as") or [])
            and (other.get("review_id"), other.get("fid")) not in printed
            and not other.get("members")
            and other.get("scope") != "class"
        ]
        printed.update((o.get("review_id"), o.get("fid")) for o in also)
        line = _roll_call_line(c, [o.get("fid", "?") for o in also])
        for other in also:
            line += f"\n      likely the same defect: {other.get('fid', '?')}"
            if other.get("title"):
                line += f" — {other['title']}"
        lines.append(line)
    return lines


def _roll_call_line(carried: dict, also: "list[str] | None" = None) -> str:
    """One finding's line in :func:`account_for_prior_blockers_directive`,
    naming ``also`` (other ids folded under it as likely the same defect)."""
    line = f"  - {carried['review_id']}/{carried.get('fid', '?')}"
    if also:
        line += f" (+{', '.join(also)})"
    if carried.get("title"):
        line += f" — {carried['title']}"
    members = carried.get("members") or []
    if members:
        if carried.get("closure"):
            line += f"\n      class: {carried['closure']}"
        line += "\n" + "\n".join(
            f"      {m.get('id')} `{m.get('site')}`" for m in members if isinstance(m, dict)
        )
    elif carried.get("scope") == "class":
        line += "\n      class, unbounded — closes only by a construction"
        if carried.get("closure"):
            line += f": {carried['closure']}"
    return line


#: The inner BLOCKING set, in the stage-keyed rigor norm's own sentence
#: (`.prawduct/artifacts/nonfunctional-requirements.md`, "Review rigor is
#: stage-keyed"). One home in code for every directive that narrows a review
#: to it — a verify pass (with one exception, below), and a boundary repeat's files
#: already read — so the two cannot come to name two sets. `tests/test_v5_methodology.py` pins it to
#: the norm and to the prose carriers.
INNER_BLOCKING_SET = (
    "a test failure in the evidence; a test deleted or weakened; changed behavior with no"
    " test at all; a silently dropped requirement; exploitable security in changed code; a"
    " cross-component contract break; a norm departure without a recorded decision; an"
    " unlisted dependency"
)

#: What a verify pass blocks on: the inner set, except that a prior finding's own
#: fix with no test is an observation there (owner ruling, 2026-12-24: that was
#: most of what verify rounds blocked on, and each block bought another round).
#: Only the fix. Untested behavior that answers no finding still blocks: a verify
#: pass can be the only review it gets (`coverage.diagnose_fix_churn`).
VERIFY_BLOCKING_SET = INNER_BLOCKING_SET.replace(
    "no test at all", "no test at all, unless it is a prior finding's fix"
)


#: Delivered at `verify-resolutions` DISPATCH, before
#: :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE` — same reader, same moment, and the
#: other half of what makes a re-review terminate. That one governs the
#: `resolutions` array; this one governs `findings`.
#:
#: **The pump it closes.** A verify pass exists to answer one question: were the
#: prior findings resolved? It also walks the fix delta at full severity, and
#: the WARNING/NOTE findings it records there are round N+2's supply — the
#: builder fixes them, the fix moves the tree, the moved tree reopens coverage,
#: and the next pass reviews the prose the last fix wrote. Measured at ten
#: rounds on one consumer branch (CRT-3W6P), where rounds five onward were
#: entirely non-gating findings the previous round's fixing had created.
#:
#: **The argument for the narrowing is NOT restated here.** It lives in
#: ``skills/critic/review-cycle.md`` § "A re-review does not manufacture work" —
#: why this mode and not the others, what it does not cost (only
#: ``unresolved_blocking`` is read by any gate), what it does cost (an
#: observation is not a recorded fact), the escalation history, and the
#: how its yield is observed. Both audiences are maintainers and both copies were
#: full-length, which is the shape ``architecture.md``'s one-home norm names: on
#: the next change to the argument, the loser is whichever reader met the stale
#: copy.
#:
#: What stays here is what an editor of THIS STRING needs and that section does
#: not own:
#:
#: **The demotion binds on severity, not on class membership.** The list ADDS to
#: what the protocol blocks and narrows it by one class only. Stating it the other
#: way round made "everything else" take the listed shapes as its antecedent, which
#: literally demoted BLOCKING-rated classes the enumeration happens to omit —
#: test failures in evidence, cross-component contract breaks, unlisted
#: dependencies, norm departures. On the carrier the
#: reviewer reads last before rating, that reading is the expensive one.
#:
#: **Two of the listed shapes are an ESCALATION and this text must keep saying
#: so.** ``goals-1-3.md`` rates *auth/authz on new endpoints* and
#: *known-vulnerable dependencies* WARNING and does not rate fix-by-fudging at
#: all, so for this mode the rating exists nowhere but here — dropping the
#: wording demotes those classes by silence, and claiming they are "already
#: BLOCKING-rated" (an earlier draft did) is circular as well as false.
#: ``test_the_escalated_carve_out_classes_are_named_as_escalations`` pins both
#: halves, per clause rather than per line.
#:
#: **The structural destination is part of the string, not decoration.**
#: ``goals-1-3.md``'s report contract enumerates findings and a summary with no
#: slot for anything else, so "in prose" was not enough — the text names an
#: `### Observations` heading and asks for a count, and both are pinned.
#:
#: **There are now TWO destinations and the text must keep naming both.** The
#: partial's ``observations`` array is where the RECORD goes: it gives each one
#: an id a later verify pass can name, and it makes the demotion rate a query
#: over the store rather than a number the reviewer asserts about its own output. The report heading
#: is where the BUILDER meets them, in the same reading where it decides what
#: to do — and the cost-bound this whole rule rests on is that the builder
#: reads them. The two lose different things when dropped, which is why the
#: count in the report is not redundant with the array.
#:
#: **The descent is load-bearing, for the reason
#: :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE`'s docstring gives at length.** A
#: reviewer agrees that re-reviews should not manufacture work and then records
#: the WARNING in front of it, because nothing made it recognize THIS finding as
#: the instance. So the general sentence is followed by the act, by instances
#: concrete enough to pattern-match against.
VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE = (
    "PRAWDUCT: this pass answers one question — were the prior findings"
    " resolved? A NEW finding here is one of this set, or it is"
    f" not a finding: {VERIFY_BLOCKING_SET}."
    " An untested fix (a `missing-coverage:` line too) is an observation"
    " naming it; a prior finding that WAS the missing test still needs it."
    " **The test is membership in that set, never the severity a table"
    " prints** — a `→ BLOCKING` outside it (an"
    " undocumented decision that departs from no norm) is an observation here,"
    " and so is everything a table rates lower."
    " Observations go in your report under an"
    " `### Observations` heading, in prose, and NOT into `findings` — and only"
    " one that judges a NAMED fix: untested, incomplete, or right in one place and missed"
    " in another. Put each in your partial's `observations` array TOO —"
    " `{name, goal, recommendation, about: {review_id, fid}}`, `about` naming"
    " the prior finding or observation whose fix it judges; one without it is"
    " dropped. A name, tighter prose, another test shape: leave it, because the"
    " boundary review reads unread files in full, and your note would buy a"
    " round to fix it now. An entry you rate"
    " `blocking` is refused there: a BLOCKING item is a finding."
    " The set is exact. Four shapes a fix delta actually"
    " gets wrong sit inside it, and two of them are ESCALATIONS against the"
    " ratings the protocol prints, so they are named: a test weakened or"
    " deleted to make the fix pass; a requirement dropped in the rewrite;"
    " exploitable security in the changed code —"
    " which covers the auth/authz and known-vulnerable-dependency cases the"
    " protocol rates WARNING; and fix-by-fudging — the spec edited to match the"
    " implementation (a dropped requirement), or a workaround where the finding"
    " named the root cause, which is equally grounds to leave that finding OUT"
    " of `resolutions`. Then say how many"
    " observations you demoted, in one line, so the builder meets the number"
    " without opening the record. The demotion is not politeness:"
    " a WARNING recorded here becomes a fix commit, the commit moves the tree,"
    " the moved tree reopens coverage, and the next pass reviews the prose this"
    " fix just wrote — measured at ten rounds on one branch, where rounds five"
    " onward were entirely self-inflicted."
    " **BLOCKING means the tree must not move again without this fix — not"
    " merely that the fix is owed.** The two come apart on RECORD gaps: a"
    " registry row, a doc table, an artifact that lags the code it describes."
    " Those are real and they are owed, but nothing is wrong with the TREE"
    " until they land, so if the chunk has a commit still coming they ride it"
    " — say so under Observations and name where the builder must write it"
    " (the build plan or `.prawduct/.handoff-notes.md`), which is the"
    " ride-along route their own NEXT-ACTION advertises. Rating a one-row doc"
    " gap BLOCKING spends a commit and a full round on it, which is the round"
    " this rule exists to prevent; and it is the failure mode to watch for,"
    " because a reviewer who has just reasoned 'this rides the commit already"
    " owed' and then rates it BLOCKING has contradicted itself, and the gates"
    " read the severity, not the sentence. The shapes above are exempt"
    " and stay BLOCKING: each of them means the tree is ALREADY wrong. Rate a"
    " record gap BLOCKING, and say so, when you meet it while the chunk is"
    " CLOSING with no further commit to ride: it blocks that close."
)


#: Rendered after :data:`VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE` only when the
#: dispatch passed on a fix round (:func:`gates.fix_round_clearance`): the inner
#: BLOCKING set's "a test failure in the evidence" would otherwise re-raise the
#: failures the narrow runs showed fixed, spending the round the relief exists to
#: save. Only in that case, so no other review pays for it; the set itself, a
#: norm, is unchanged.
NARROW_CLEARED_DIRECTIVE = (
    "PRAWDUCT: the tests the branch's last whole run failed, and every test file changed"
    " since, passed in `--narrow` runs on this tree (`test-status` prints `narrow-cleared:`)."
    " They are not a test failure in the evidence for this pass; the whole suite still runs"
    " before the work lands."
)


#: The modes whose reviewer payload is ``skills/critic/goals-1-3.md`` — which is
#: exactly the set that must be handed a finding-format rule at dispatch,
#: because the file they read cannot afford to carry one and the file that does
#: carry one is the file they are forbidden to open. Named here rather than
#: spelled at the emission site, so a fifth mode is a change to THIS line rather
#: than a silent omission at a call site.
#:
#: **This is the CODE home of the mode→payload map, not its only one.** The
#: prose carries it too — ``SKILL.md`` step 2 (what the reviewer reads) and
#: ``review-cycle.md``'s ``Protocol read`` row (the builder's view) — and a re-route edits
#: those, not this. ``tests/test_finding_scope_rule.py`` derives the map from
#: the table and asserts it equals this set, so those two cannot drift; SKILL.md
#: is not yet tied, and a re-route that edits only SKILL.md is the remaining
#: hole. Stated rather than implied, because a comment claiming one home for a
#: fact with three is the defect this module's neighbours keep finding.
GOALS_1_3_MODES = frozenset({"chunk", "verify-resolutions"})

#: Delivered at `chunk` and `verify-resolutions` DISPATCH — the two modes whose
#: payload is ``skills/critic/goals-1-3.md``. `final` and `cumulative` read the
#: same rule from ``review-protocol.md`` § Severity Levels, which they load and
#: these two are forbidden to open.
#:
#: **Why this is code and not payload prose, which is the whole decision.** The
#: rule is ~110 tokens in the form that works; ``goals-1-3.md`` carries a hard
#: token pin and sat 3 tokens under it. Porting the rule there means finding
#: ~110 tokens in the tightest payload in the system, and the receipts for what
#: is already in that file are written into its own pin's docstring. The route
#: is not novel: the GRADING half of this same rule — re-run the finding's own
#: reason as a search before writing `fixed` — took it in
#: :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE` for the identical reason, and
#: :data:`VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`'s docstring records the
#: precedent in general form: for the modes it serves, a rating can live
#: nowhere but here. The closing data clause (#847 D1: ``scope``, ``closure``,
#: ``members``) took the same route: it is the only place a `chunk` or
#: `verify-resolutions` reviewer meets those fields.
#:
#: **It closes an asymmetry that shipped.** Those two directives told a
#: `verify-resolutions` reviewer to GRADE a class finding rigorously while
#: nothing told it to LABEL the ones it raises, so the labelling reached only
#: the modes that read the protocol. A consumer's first post-upgrade
#: `verify-resolutions` raised a site-naming blocking finding with no scope
#: answer, an hour after a `cumulative` labelled 29 of 30.
#:
#: **The descent is load-bearing, for the reason
#: :data:`RESOLUTION_IS_A_CLAIM_DIRECTIVE`'s docstring gives at length.** A
#: reviewer agrees that findings should name their breadth and then writes the
#: two file paths in front of it, because nothing made it recognize THIS
#: finding as the instance. So the rule is followed by the act and by the test
#: that decides it.
FINDING_SCOPE_DIRECTIVE = (
    "PRAWDUCT: a site-naming finding answers `instance` or `class` first in its"
    " `recommendation`. Say why it broke in one sentence — a sentence that does"
    " not name the site you found names a CLASS: bound it, say what to search"
    " for, and expect members outside this delta. An instance closes by being"
    " fixed; an unbounded class closes only by a CONSTRUCTION — one owner every"
    " member passes through, or a check derived from the source of truth —"
    " never by a longer list of names. Record the answer as data too: `scope`,"
    " a one-sentence `closure` (the property deciding membership) and, if you"
    " can enumerate them, `members: [{id, site}]` — a `fixed` resolution must"
    " then answer each id."
)


#: The manifest and fact keys of a narrowed repeat ``cumulative``: the subject
#: files a boundary review on this branch already rated, rated now for BLOCKING
#: only (:func:`narrowed_subject`), and those of them whose change crossed a
#: structural signal, so Goal 5 is asked of that change too, still for
#: BLOCKING only.
FILES_BLOCKING_ONLY_KEY = "files_blocking_only"
FILES_SHAPE_REOPENED_KEY = "files_shape_reopened"
#: The fact key counting the findings consolidation recorded as observations
#: because every file they name is in :data:`FILES_BLOCKING_ONLY_KEY`.
FINDINGS_NARROWED_KEY = "findings_narrowed"


def narrowed_cumulative_directive(blocking_only: "list[str]", reopened: "list[str]") -> str:
    """The rule a narrowed repeat ``cumulative``'s reviewer reads: which subject
    files it rates for BLOCKING only, which of them reopen the shape goals, and
    that everything else in its subject gets the full read. Rendered by
    :func:`dispatch_directives` when the manifest narrows anything; the inner
    BLOCKING set is :data:`INNER_BLOCKING_SET`, the sentence the verify
    directive embeds too. Consolidation enforces the rule
    (:func:`narrow_blocking_only_findings`), so this is how the reviewer knows
    it, not what makes it hold."""
    text = (
        "PRAWDUCT: a boundary review on this branch already rated each of these files on every"
        f" goal, and each has changed since: {', '.join(blocking_only)}. Ask of each only"
        " whether its change ships something broken. From Goals 1-3 a finding on them is one"
        f" of the inner BLOCKING set — {INNER_BLOCKING_SET}; from Goal 4 and"
        " the framework checks, whatever they rate BLOCKING. Anything you would rate lower is"
        " an observation (your report's `### Observations` and your partial's `observations`"
        " array), never a finding. Goal 5 is not asked of them"
    )
    if reopened:
        text += (
            f", except of the change to {', '.join(reopened)}, which touches a declared risk"
            " surface or a dependency manifest: ask Goal 5 of that change too, and report"
            " only what is BLOCKING"
        )
    return text + (
        ". Every other file in `files_reviewed` no boundary review on this branch has read:"
        " rate it on every goal at full severity. Consolidation records a finding below"
        " BLOCKING whose files are all in the list above as an observation."
    )


def dispatch_directives(
    manifest: dict,
    facts: list[dict],
    counted: "list[dict] | None" = None,
    *,
    anchor_id: "str | None" = None,
) -> list[str]:
    """The directives a reviewer of this dispatch reads before assessing, in
    their order. The one renderer: ``critic-begin`` prints this list last in its
    output (the reviewing fork's copy), and :func:`begin_review` writes the same
    list into the manifest as ``dispatch_directives`` when it sets a
    ``reviewer_model`` or a two-reviewer roster, because a reviewer the fork
    hands the review to never sees the fork's tool output.

    Keyed off the manifest's own mode rather than a raw ``--mode`` argument:
    ``begin_review`` canonicalizes the token, and a ``verify-resolutions``
    dispatch that got demoted never renders these at all.

    ORDER IS DELIBERATE, and a future edit must not flip it: the reviewer rates
    the delta BEFORE it judges the prior findings, so the severity narrowing
    comes first; then the rule for how a finding is WRITTEN; then the roll-call
    of ids that must be accounted for; and the resolution warning stays LAST,
    adjacent to the claim it governs — the only one of the four that can weaken
    a gate, and therefore the one the reader must still be holding. The
    roll-call sets the AGENDA (which ids must come back with a verdict) and the
    claim directive the STANDARD each verdict meets; a roll-call read last would
    push toward naming every id on it, which is the over-claiming the standard
    exists to prevent. The order is pinned: ``TestResolutionDirectiveDelivery``
    for the claim directive's last place, ``TestCarriedBlockersReachTheirReaders``
    for the roll-call ahead of it, and ``test_finding_scope_rule`` for the scope
    rule's slot between the narrowing and the claim.

    :data:`FINDING_SCOPE_DIRECTIVE` is owed to whichever modes read
    ``goals-1-3.md``, which has no room for it, and ``verify-resolutions`` is in
    both sets — so it renders outside the verify-only branch while keeping its
    place in the order. ``final`` is owed none, and ``cumulative`` only
    :func:`narrowed_cumulative_directive`, when it narrows anything: a severity
    narrowing, so it renders where the verify pass's does.

    ``counted`` is :func:`gate_counted_blockers`' answer at the manifest's
    ``base_tree``: the roll-call names every blocker the gate still counts
    there, an earlier round's included (:func:`carried_blocking`). ``None`` is
    the anchor alone — ``anchor_id`` when the dispatch chose it.
    """
    verbose_mode = manifest["mode"]
    is_verify = verbose_mode == MODE_TOKEN_TO_VERBOSE["verify-resolutions"]
    directives: list[str] = []
    if is_verify:
        directives.append(VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE)
        if manifest.get("narrow_cleared"):
            directives.append(NARROW_CLEARED_DIRECTIVE)
    if manifest.get(FILES_BLOCKING_ONLY_KEY):
        directives.append(narrowed_cumulative_directive(
            manifest[FILES_BLOCKING_ONLY_KEY], manifest.get(FILES_SHAPE_REOPENED_KEY) or []
        ))
    if verbose_mode in {MODE_TOKEN_TO_VERBOSE[token] for token in GOALS_1_3_MODES}:
        directives.append(FINDING_SCOPE_DIRECTIVE)
    if is_verify:
        roll_call = account_for_prior_blockers_directive(
            carried_blocking(
                facts, manifest.get("base_tree"), manifest.get("id"), counted,
                anchor_id=anchor_id,
            )
        )
        if roll_call:
            directives.append(roll_call)
        directives.append(RESOLUTION_IS_A_CLAIM_DIRECTIVE)
    return directives


#: A review id's dispatch stamp, group 1: only the ``rev-<stamp>-`` prefix, so
#: an id with any suffix still has an age (fixtures and hand-written manifests
#: carry such ids). The whole minted shape, which the link rule asks, is
#: ``coverage_algebra.REVIEW_ID``.
_REVIEW_ID_TS = re.compile(r"^rev-(\d{8}T\d{6}Z)-")


def mint_review_id() -> str:
    """The review id, minted in ONE place so the liveness verdict can read the
    dispatch time back out of it.

    The embedded stamp is not decoration: :func:`dispatch_age_minutes` parses it
    to decide whether missing partials mean "still in flight" or "reviewers
    died". A format change here that :data:`_REVIEW_ID_TS` cannot parse does not
    fail loudly — age silently becomes ``None``, the past-grace branch stops
    being reachable, and the no-op advises waiting forever on dead reviewers.
    Producer and consumer therefore stay adjacent, with a round-trip test.
    """
    return "rev-{}-{}".format(
        clock.now().strftime("%Y%m%dT%H%M%SZ"), entropy.token_hex(8)
    )

_RESOLUTION_DISPOSITIONS = frozenset({"fixed", "waived"})


def split_subject_oracle(files: "list[str]") -> "tuple[list[str], list[str]]":
    """Split an interval's files into the review's SUBJECT set and its ORACLE set.

    A file plays two parts in a review, and only one of them narrows. It is a
    thing that can be *wrong* (subject), and it is the authority the code is
    judged *against* (oracle). Which part it plays is
    ``coverage_algebra.is_review_subject`` — NOT the negation of
    ``is_judgeable_path``, which asks the cost question rather than the
    eligibility one and, used here, silently drops behaviour-governing prose
    and any product whose deliverable is markdown. Every spec this repo has
    is non-judgeable — the build plan, every `.prawduct/artifacts/*.md`,
    `project-preferences.md`, `cross-cutting-concerns.md` — and the reviewer is
    sent to exactly those for the requirement-coverage and norm-departure
    checks, both of which rate BLOCKING. So the oracle set is RETURNED for
    delivery, never discarded: dropping the subject role removes findings whose
    only remedy costs a review round, while dropping the oracle role blinds the
    reviewer, and the two are indistinguishable from outside — both read as
    fewer findings and less reader load, which is the very reading the
    narrowing is trying to produce. A measurement that moves the right way for
    the wrong reason cannot tell them apart; only delivering the oracle can.

    FLOOR — an interval holding no subject file at all keeps its whole list
    as the subject. ``validate_manifest`` requires a non-empty
    ``files_reviewed``, and the only two dispatches that reach here on an
    all-prose interval are the ones that must not be refused: a ``--force``
    run, and a ``verify-resolutions`` pass clearing findings raised on prose,
    whose sole remedy is that pass. Returning an empty subject would fail
    consolidation closed and leave those findings unclearable.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    subject = coverage_algebra.review_subjects(files)
    if not subject:
        return list(files), []
    in_subject = set(subject)
    return subject, [f for f in files if f not in in_subject]


# verify-resolutions scope-widening demotion threshold (unchanged from v2's
# canonical helper): a delta this much larger than the prior surface means a
# partial re-review would mislead — fall back to a full review.
#
# Both counts arrive already narrowed; what they are narrowed TO, and why
# dropping either call fails open, is stated once at the call site below rather
# than restated here. This function only compares two numbers.
def _scope_widened(delta_count: int, prior_count: int) -> bool:
    return delta_count > 2 * prior_count + 5


#: The ``kind`` of a verify-resolutions demotion whose committed interval builds
#: a chunk no full review saw. The CLI exits 2 on it, as on ``scope-widened``.
NEW_CHUNK_KIND = "new-chunk"


def _new_chunk_refusal(
    project_dir: Path,
    plan: "Path | None",
    prior: dict,
    dispatch_commit: "str | None",
    facts: list[dict],
    committed_head_tree: str,
    *,
    declared: "list[str] | None",
    delta: "list[str]",
    graded_tree: str,
    committed_differs: bool,
) -> "tuple[dict | None, str | None]":
    """``(refusal, note)`` for a ``verify-resolutions`` pass whose interval
    builds a plan chunk no full review saw: the demotion and no note, or no
    demotion and — when the check could not run — a note saying so.

    The interval is everything the pass grades, committed or not: ``delta`` is
    its changed paths and ``graded_tree`` the tree it reads them at. Work that
    reaches a pass uncommitted, or under a subject naming no chunk, is found by
    the plan's Deliverables; commit subjects find the rest. A path the prior
    review read is a fix to what it saw, whichever chunk lists it, so only
    paths outside its ``files_reviewed`` are asked about.

    A verify pass is trusted to carry only fixes (owner ruling 2026-11-24): it
    rates its delta at BLOCKING only, and the PR gate composes it as covered.
    New chunk work inside one would ship at that depth with every gate
    satisfied (#1305), so the pass refuses before it writes a fact, naming the
    chunk and the mode that covers it. Which chunks are new is
    ``plan_status.chunks_first_built_in``'s answer; this function decides only
    which reviews count as full (:data:`FULL_ROUND_MODES`; a review whose mode
    does not read is not one) and words the refusal.

    **After a review declared to complete no chunk, the chunk it read part of is
    unfinished**, so a commit naming that chunk may be its fix or its rest, and
    no subject tells them apart. It is a fix when the line of such reviews left
    something to fix (a finding on the prior, or a blocker still open) and the
    delta stays inside the files they read; anything else is more of the chunk,
    and an earlier commit naming it does not make it seen. Nor can such a pass
    name a chunk: that would complete, at BLOCKING only, what nobody reviewed
    whole.

    When the plan or git cannot answer, the pass dispatches as it would have
    before this check existed, and the note names the unchecked trust: the
    alternative refuses every fix round on a misconfigured base, which costs
    more than the escape it guards. No plan (an unbound checkout) has no chunks
    to carry, so it is no failure and gets no note."""
    from . import critic_mode, plan_status  # noqa: PLC0415 — lazy, as this module's other lib imports are

    prior_body = prior.get("body") or {}
    since = evidence.review_anchor(prior_body)
    if plan is None or not gitstate.is_object_id(since) or not gitstate.is_object_id(dispatch_commit):
        return None, None
    full_reviews = [
        fact.get("body") or {}
        for fact in facts
        if isinstance(fact, dict) and fact.get("kind") == "review"
        and mode_token_of((fact.get("body") or {}).get("mode")) in FULL_ROUND_MODES
    ]
    read_before = set(coverage_algebra.reviewed_surface(prior_body))
    unfinished = plan_status.declares_no_chunk(prior_body)
    fixes_only = False
    if unfinished:
        line = list(itertools.takewhile(
            lambda f: plan_status.declares_no_chunk(f.get("body") or {}),
            critic_mode.branch_review_chain(project_dir, facts, prior),
        ))
        for fact in line:
            read_before |= set(coverage_algebra.reviewed_surface(fact.get("body") or {}))
        resolved = coverage_algebra.resolution_index(facts)
        fixes_only = not set(coverage_algebra.judgeable_files(delta)) - read_before and (
            bool(prior_body.get("findings"))
            or any(coverage_algebra.unresolved_blocking(f, resolved) for f in line)
        )
    if unfinished and declared:
        answer: "list[str] | str" = list(declared)
    elif fixes_only:
        answer = []
    else:
        answer = plan_status.chunks_first_built_in(
            plan, project_dir, since=since, head=dispatch_commit, full_reviews=full_reviews,
            paths=[p for p in delta if unfinished or p not in read_before], at=graded_tree,
            unfinished=unfinished,
        )
    if isinstance(answer, str):
        return None, (
            "could not check whether this pass carries new chunk work, so it is "
            f"trusted to carry only fixes, unchecked: {answer}"
        )
    if not answer:
        return None, None
    fallback, why = covering_fallback_mode(project_dir, committed_head_tree, committed_differs)
    ids = ", ".join(answer)
    return {
        "status": "error",
        "kind": NEW_CHUNK_KIND,
        "fallback_mode": fallback,
        "chunks": answer,
        "reason": (
            f"{NEW_CHUNK_KIND}: work since the prior review builds chunk(s) {ids}, "
            "which no full review has seen. A verify-resolutions pass is trusted to "
            "carry only fixes and rates its delta at BLOCKING only, so new work in it "
            f"would pass every gate unreviewed. Re-dispatch as `{fallback}` with "
            f"`--chunks {','.join(answer)}`"
            + (f", or `--chunks {NO_CHUNKS}` if it is still unfinished" if unfinished else "")
            + f": {why}."
        ),
    }, None


def covering_fallback_mode(
    project_dir: Path, committed_head_tree: str, committed_differs: bool
) -> tuple[str, str]:
    """Which full-review mode actually COVERS the work a demoted
    ``verify-resolutions`` leaves — the one recommender for both of its doors.

    **Two doors (#662).** Exit 2 (the delta widened) passes the
    ``committed_differs`` it computed. The exit-1 anchor refusals (no prior
    review on this lineage, a fact with no ``head_tree``, a prior tree that
    cannot be diffed) have no prior tree to compute it from, and pass ``True``:
    assuming committed work moved lets :func:`working_tree_interval_base`
    decide from the store's review facts — independent of the anchor that just
    failed — and is never narrower than the truth. Two of those triggers (a
    branch switch, rewritten history) are by construction the committed case.

    "Run a full review" meant `final`, unconditionally — and `final`'s interval
    was then HEAD-tree → working-tree, the *uncommitted* diff. So a delta that widened
    because commits landed since the prior review demoted to the one mode that
    cannot see them: the refused interval was too wide, and its replacement was
    strictly NARROWER. Observed 2026-08-15 on a 95-file widening (a base-branch
    merge plus the chunk's own fix commit): the demoted `final` reviewed the two
    untracked strays the working tree happened to hold and reported them as the
    chunk's review. Nothing caught it, because both dispatches succeeded.

    Where the delta LIVES decides the mode, and `begin_review` has already
    computed that. Returns ``(mode, why)``; ``why`` ships in the refusal so the
    reader can tell a recommendation from a default.

    ``cumulative`` is not a superset of what widened, and must not be sold as
    one: a base-branch merge moves the merge-base forward, so merge-base…HEAD
    EXCLUDES the merged-in files that inflated the delta. That is the right
    answer rather than a shortfall — those files were reviewed on the base
    branch, and what this branch owes is its own work, which is exactly the
    span.

    ``committed_head_tree`` is spelled out because the caller's own ``head_tree``
    at this point is the ANCHOR head, which may be the working tree — and
    committed-vs-working is the exact distinction this function exists to keep
    straight. Comparing the merge-base against the wrong one of the two would
    reintroduce the defect inside its own fix.
    """
    if not committed_differs:
        return "final", (
            "every change since the prior review is uncommitted, which is "
            "exactly `final`'s HEAD-tree → working-tree interval"
        )
    # `final` is not blind to committed work when its interval reaches back:
    # it starts at the last reviewed state (#167), or at the merge-base when
    # none is behind HEAD and nothing judgeable is uncommitted. Where it starts
    # is `working_tree_interval_base`'s answer, asked rather than re-derived, so
    # this recommendation and the interval `final` then captures cannot differ.
    rc, head_commit, _err = evidence.run_git(project_dir, "rev-parse", "HEAD")
    if rc == 0 and head_commit.strip():
        start = working_tree_interval_base(
            project_dir, head_commit.strip(), committed_head_tree
        )
        if start["origin"] == BASE_AT_HEAD_COVERED:
            # Without this arm a covered HEAD fell through to `cumulative` — a
            # whole-branch review of commits a review already covers.
            return "final", (
                "the committed work is already covered — the last reviewed "
                "state is HEAD's own tree — so only the uncommitted work remains, "
                "which is exactly `final`'s HEAD-tree → working-tree interval"
            )
        if start["origin"] == BASE_AT_FRONTIER:
            return "final", (
                "committed work may be unreviewed, and `final`'s interval starts at "
                f"the last reviewed state ({start['commit'][:12]}), so it covers "
                "those commits and the uncommitted work — a narrower span than "
                "a full `cumulative`'s merge-base…HEAD"
            )
        if start["origin"] == BASE_AT_MERGE_BASE:
            return "final", (
                "committed work may be unreviewed, and with no reviewed state "
                "behind HEAD and nothing judgeable uncommitted, `final`'s interval "
                f"starts at the merge-base ({start['commit'][:12]}), so it covers "
                "the committed work at inner-stage rigor"
            )
    from . import coverage  # noqa: PLC0415 — lazy; coverage pulls git helpers

    resolved = coverage.resolve_merge_base_tree(project_dir)
    # Both guards below keep this from recommending `cumulative` where it would
    # refuse for want of a span — recommending a mode that cannot run being the
    # very failure fixed here. `final` is then the remaining full review rather
    # than the covering one, and says so; on a clean tree it too refuses (empty
    # diff), which is the honest end state when no mode's interval holds the
    # committed remainder. The coverage gate is where that remainder surfaces.
    if resolved["status"] != "ok":
        return "final", (
            "committed work may be unreviewed, but no merge-base resolves "
            f"({resolved['reason']}), so `cumulative` cannot dispatch — `final` "
            "sees only the uncommitted part"
        )
    if resolved["tree"] == committed_head_tree:
        # TREE equality, and the message says so. "HEAD is at the merge-base" is
        # the common cause but not the condition: a branch that commits and then
        # reverts sits far ahead of the merge-base with an identical tree, takes
        # this path correctly, and would be told something false about itself.
        return "final", (
            "committed work may be unreviewed, but HEAD's tree matches the "
            "merge-base's, so `cumulative`'s interval is empty — `final` sees "
            "only the uncommitted part"
        )
    return "cumulative", (
        "committed work may be unreviewed, and `final` cannot reach it — no "
        "reviewed state without an open blocker sits behind it for its interval "
        "to start from; `cumulative` spans merge-base…HEAD, or the delta since "
        "the last clean boundary review — either way the work this branch owes, "
        "composing to the PR gate's own span"
    )


def _anchor_unusable(
    project_dir: Path, committed_head_tree: str, notes: "list[str]", reason: str
) -> dict:
    """``begin_review``'s exit-1 ``verify-resolutions`` refusal: the prior
    anchor is missing or unusable, so the pass demotes — to the mode
    :func:`covering_fallback_mode` names, never to one the reader derives.
    ``committed_differs=True`` because with no usable prior tree "did committed
    work move" cannot be computed (the recommender's docstring says why that is
    the safe assumption). The CLI keeps exit 1 for this kind."""
    fallback, why = covering_fallback_mode(project_dir, committed_head_tree, True)
    return {
        "status": "error",
        "kind": "anchor-unusable",
        "fallback_mode": fallback,
        "notes": list(notes),
        "reason": f"{reason} — Re-dispatch as `{fallback}`: {why}.",
    }


#: The derived findings cache, in ``.prawduct/``: the single slot naming the
#: review this worktree last consolidated or derived (D7 — a VIEW no gate
#: reads). Spelled here once; every module reads it through
#: :func:`read_findings_cache`, and a guard
#: (``tests/test_findings_cache_reader.py``) keeps the path from being built
#: anywhere else.
FINDINGS_CACHE_NAME = ".critic-findings.json"

#: :class:`FindingsCacheRead` states. Only ``FINDINGS_OK`` carries a record.
FINDINGS_OK = "ok"
FINDINGS_ABSENT = "absent"
FINDINGS_UNREADABLE = "unreadable"
FINDINGS_UNDECODABLE = "undecodable"
FINDINGS_INVALID_JSON = "invalid-json"
FINDINGS_NOT_A_RECORD = "not-a-record"


class FindingsCacheRead(NamedTuple):
    """What reading the findings cache found. ``record`` is the parsed object
    when ``state`` is ``FINDINGS_OK``, else ``None``; ``reason`` is ``""`` then,
    and otherwise a short phrase fit for a message — never an absolute path,
    which the raw exception text carried into a reviewer's dispatch note."""

    state: str
    record: "dict | None"
    reason: str


def findings_cache_path(prawduct_dir: Path) -> Path:
    """Where the findings cache lives — for its writers; readers use
    :func:`read_findings_cache`."""
    return prawduct_dir / FINDINGS_CACHE_NAME


def read_findings_record(path: Path) -> FindingsCacheRead:
    """THE reader of a findings record at ``path`` — the cache, or a candidate
    validated before it replaces the cache. Never raises.

    UTF-8 always, and each way of not having a record is its own state rather
    than one ``(OSError, ValueError)`` bucket each caller re-spells: a missing
    file (``FINDINGS_ABSENT``, the ordinary state of a fresh worktree), any
    other OS error, bytes that are not UTF-8, text that is not JSON, and JSON
    that is not an object. The per-site reads this replaces regressed the
    UTF-8 fix three times."""
    try:
        text = path.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return FindingsCacheRead(FINDINGS_ABSENT, None, "no findings cache in this worktree")
    except UnicodeDecodeError:
        return FindingsCacheRead(FINDINGS_UNDECODABLE, None, "the findings cache is not valid UTF-8")
    except OSError as exc:
        why = exc.strerror or type(exc).__name__
        return FindingsCacheRead(FINDINGS_UNREADABLE, None, f"the findings cache could not be read ({why})")
    try:
        record = json.loads(text)
    except ValueError as exc:
        where = f": {exc.msg}, line {exc.lineno}" if isinstance(exc, json.JSONDecodeError) else ""
        return FindingsCacheRead(FINDINGS_INVALID_JSON, None, f"the findings cache is not valid JSON{where}")
    if not isinstance(record, dict):
        return FindingsCacheRead(
            FINDINGS_NOT_A_RECORD, None,
            f"the findings cache is not a findings record (a JSON {type(record).__name__}, not an object)",
        )
    return FindingsCacheRead(FINDINGS_OK, record, "")


def read_findings_cache(prawduct_dir: Path) -> FindingsCacheRead:
    """:func:`read_findings_record` of this worktree's findings cache."""
    return read_findings_record(findings_cache_path(prawduct_dir))


def partials_dir(prawduct_dir: Path) -> Path:
    return prawduct_dir / PARTIALS_DIRNAME


def manifest_path(prawduct_dir: Path) -> Path:
    return partials_dir(prawduct_dir) / MANIFEST_NAME


def _path_component_safe(value: str) -> bool:
    """True when ``value`` can be used as ONE filename component.

    Both halves of a rendezvous filename — the role and the review id — arrive
    from the manifest, and the manifest is a file on disk. Neither was
    constrained before, because a role was the only interpolated component and
    it came straight from a fixed roster; adding the review id widens the
    surface, so both are checked at the one place that can still refuse
    (:func:`validate_manifest`) rather than at the paths themselves, where a
    raise would turn a malformed record into a crash instead of a verdict.
    """
    return bool(value) and "/" not in value and "\\" not in value and ".." not in value


def partial_path(prawduct_dir: Path, role: str, review_id: str) -> Path:
    """Where ``role``'s partial lives for the review ``review_id`` dispatched.

    **Keyed by the review, not by the role alone**, and that is load-bearing.
    A role-only name is one rendezvous shared by every review the worktree ever
    runs: two dispatches contend for it, the loser's only signal is a failed
    write with nothing in the protocol saying what that means, and a straggler
    from an abandoned review lands in a later review's directory where it is
    schema-valid, commit-valid at an unchanged HEAD, and satisfies a roster it
    never reviewed. Keying by review id makes all three unrepresentable: each
    review has its own names, so a straggler can neither overwrite a live
    partial nor be mistaken for one.

    Nothing outside this module builds this name. The resolved paths ride the
    manifest (``rendezvous``), so the instruction surfaces that tell reviewers
    where to write reference that entry instead of spelling the shape — one
    home for the fact, and a future change to it needs no doc edit.
    """
    return partials_dir(prawduct_dir) / f"{role}.{review_id}.json"


def started_path(prawduct_dir: Path, role: str, review_id: str) -> Path:
    """The per-role liveness marker a coordinator-dispatched reviewer writes as
    its FIRST action. Its mtime is the signal (reviewers have no clock tool —
    their toolset is read-only file/git plus Write); the content is irrelevant.
    Without it, "no partial yet" and "reviewer never started" are the same
    on-disk state for the reviewer's whole multi-minute run, and callers infer
    death from the silence (the observed double-dispatch failure).

    Keyed by review id for the same reason as :func:`partial_path`: an abandoned
    review's marker sitting under a shared name would age into a later review's
    liveness verdict and report a reviewer that never started as one at work."""
    return partials_dir(prawduct_dir) / f"{role}.{review_id}.started"


def _rendezvous(project_dir: Path, prawduct_dir: Path, roster: list[str],
                review_id: str) -> dict[str, dict[str, str]]:
    """The per-role write paths recorded in the manifest.

    Project-relative where possible, because the manifest is read from more than
    one place — the coordinator composing dispatch prompts, the reviewer reading
    its own entry, a human inspecting the file — and an absolute path bakes in
    the worktree that wrote it, which is wrong the moment the clone moves. An
    absolute fallback covers the case where ``.prawduct/`` does not resolve under
    the project dir; a wrong path is worse than a long one.

    **The relative form is NOT usable verbatim by a reviewer, and saying so is
    part of the contract.** A reviewer writes with the ``Write`` tool, which
    requires an absolute path. ``agents/critic-reviewer.md`` is the one place
    that says to resolve it — the reviewer is the actor that writes, so the rule
    is a reviewer instruction, and it belongs where "never compose the filenames
    yourself" already lives rather than being restated in the coordinator's
    dispatch template. That resolution used to happen anyway, silently, because a
    coordinator would absolutize without being told to; an unstated
    transformation the mechanism depends on is exactly the class this module's
    review-identity work removes elsewhere, so it is written down rather than
    relied upon.
    """
    def _rel(p: Path) -> str:
        try:
            return str(p.relative_to(project_dir))
        except ValueError:
            return str(p)

    return {
        role: {
            "partial": _rel(partial_path(prawduct_dir, role, review_id)),
            "started": _rel(started_path(prawduct_dir, role, review_id)),
        }
        for role in roster
    }


def started_age_minutes(prawduct_dir: Path, role: str, review_id: str) -> float | None:
    """Minutes since ``role``'s started marker was written, or None when the
    marker is absent/unreadable. Clamped at zero for clock skew."""
    try:
        mtime = started_path(prawduct_dir, role, review_id).stat().st_mtime
    except OSError:
        return None
    age_s = clock.now().timestamp() - mtime
    return max(age_s, 0.0) / 60.0


#: An unconsolidated predecessor's manifest + partials move here instead of
#: being deleted, so a re-dispatch cannot erase the only evidence the first
#: review ever ran (observed 2026-08-02: a premature death verdict led to a
#: re-dispatch that clobbered the first manifest — the first review became
#: unreconstructable from disk). Newest :data:`_ARCHIVE_KEEP` kept.
ARCHIVE_DIRNAME = ".critic-partials-archive"
_ARCHIVE_KEEP = 3


def archive_dir(prawduct_dir: Path) -> Path:
    return prawduct_dir / ARCHIVE_DIRNAME


def had_partials(prawduct_dir: Path) -> bool:
    """Was there reviewer output on disk *before* an archive attempt?

    The one thing :func:`_archive_leftovers`' ``None`` cannot say. Read it
    BEFORE calling that function: together they separate "there was nothing to
    archive" from "there was something and archiving it failed", which is the
    difference between a no-op and a destroyed review.
    """
    pdir = partials_dir(prawduct_dir)
    if not pdir.is_dir():
        return False
    try:
        return any(c.is_file() for c in pdir.iterdir())
    except OSError:
        # Unreadable is not empty. Claiming "nothing was there" off a failed
        # read is the same false reassurance this function exists to prevent.
        return True


def _archive_leftovers(prawduct_dir: Path, caller: str = "critic-begin") -> Path | None:
    """Move a pending review's files aside rather than deleting them.

    Returns the archive directory the files landed in, or None when there was
    nothing to archive (or archiving failed — the caller falls through to
    :func:`remove_partials` either way, so a failed archive degrades to
    exactly the old delete behavior, never to a blocked dispatch).

    ``caller`` names the command in the degraded-archive diagnostic. It is a
    parameter rather than a constant because the two callers reach this by
    opposite routes — a dispatch sweeping someone else's leftovers, and an
    operator deliberately discarding their own review — and an operator who ran
    ``critic-discard`` cannot act on a line that says ``critic-begin``.

    **A None return is three outcomes, and only the middle one is benign.**

    1. Nothing was there to archive.
    2. The directory could not be READ — nothing is archived and, because
       :func:`remove_partials` cannot list it either, nothing is deleted. The
       partials survive, unreachable until the permission is fixed.
    3. An ``OSError`` hit mid-archive (the ``mkdir``/``rename``): this degraded
       to delete, and the caller's ``remove_partials`` finishes the job.

    (An unsafe manifest id is not among them — it falls through to the
    ``unmanifested-`` name and still archives.)

    Only 3 destroys anything, so a caller that reports "nothing was there" on
    it tells the operator their partials are safe on the one path where they are
    gone. :func:`had_partials` separates 1 from 2-and-3; the stderr diagnostic
    printed here is what distinguishes 2 from 3, and it names its ``caller``.

    Named after the abandoned review's id when its manifest is readable, else
    a timestamp — partials can outlive their manifest (a late reviewer writing
    into an already-consolidated review re-creates the directory)."""
    pdir = partials_dir(prawduct_dir)
    if not pdir.is_dir():
        return None
    try:
        children = [c for c in pdir.iterdir() if c.is_file()]
    except OSError as exc:
        # An unreadable partials dir must degrade like any other archive
        # failure, not traceback. This function is the escape hatch's
        # prescribed remedy for a wedged review, so raising here strands the
        # operator in the state the remedy exists to clear — with a stack
        # trace instead of the marker they came to release.
        print(
            f"{caller}: cannot read {pdir} ({exc}) — falling back to delete",
            file=sys.stderr,
        )
        return None
    if not children:
        return None
    name: str | None = None
    mpath = manifest_path(prawduct_dir)
    if mpath.is_file():
        # `manifest_condition`'s parse, not a second one. The hand-read here
        # caught `json.JSONDecodeError`, so an undecodable manifest raised
        # `UnicodeDecodeError` straight out of `begin_review` — the sweep is
        # reached precisely when the manifest is unusable, so this was #676's
        # headline failure surviving one function over from where it was fixed.
        _condition, _detail, raw = manifest_condition(prawduct_dir)
        candidate = raw.get("id") if isinstance(raw, dict) else None
        # Same gate as the rendezvous paths, for the same reason: this id comes
        # off disk and becomes a directory name, so `../../x` walks up and
        # `/tmp/x` replaces the base outright. There is no validator upstream —
        # a STALE-SCHEMA record reaches here by design, precisely because this
        # must also work when the manifest is unusable — and an archive failure
        # degrades to DELETE, so getting it wrong here loses the evidence
        # silently. Falls through to the timestamp name.
        if (isinstance(candidate, str) and candidate.strip()
                and _path_component_safe(candidate.strip())):
            name = candidate.strip()
    if name is None:
        # The token keeps two sets archived in one second apart: the directory is made with
        # `exist_ok`, so a shared name would pour the second set into the first.
        name = "unmanifested-{}-{}".format(
            clock.now().strftime("%Y%m%dT%H%M%SZ"), entropy.token_hex(8)
        )
    dest = archive_dir(prawduct_dir) / name
    try:
        dest.mkdir(parents=True, exist_ok=True)
        for child in children:
            child.rename(dest / child.name)
    except OSError as exc:
        # Name the reason before degrading — a silent fallback would make
        # "why is the archive empty?" undiagnosable after the fact.
        print(
            f"{caller}: leftover archive failed ({exc}) — "
            "falling back to delete",
            file=sys.stderr,
        )
        return None
    # Prune to the newest _ARCHIVE_KEEP by mtime — best-effort, an unprunable
    # archive must not fail the dispatch.
    try:
        entries = sorted(
            (d for d in archive_dir(prawduct_dir).iterdir() if d.is_dir()),
            key=lambda d: d.stat().st_mtime,
            reverse=True,
        )
        for stale in entries[_ARCHIVE_KEEP:]:
            shutil.rmtree(stale, ignore_errors=True)
    except OSError:
        pass
    return dest


def archived_reviews(prawduct_dir: Path) -> tuple[list[str], str]:
    """The archived sets :func:`restore_review` can bring back, newest first.

    The names :func:`_archive_leftovers` wrote: a review id when the archived
    manifest was readable, ``unmanifested-<stamp>-<token>`` when it was not. The list is
    the WHOLE truth about what is restorable — :data:`_ARCHIVE_KEEP` bounds it,
    so a caller that names an older review is not being told "not found" about a
    review that still exists somewhere. The not-found refusal and the bare
    invocation both render it for that reason, rather than leaving the reader to
    `ls` a dot-directory for names nobody memorised.

    **An unreadable archive is not an empty one, and the two must not render
    alike.** An absence-claim is evidence only when the place it read actually
    resolved: a permission error or a non-directory at that path would otherwise
    produce the identical empty list, and the caller — an operator deciding
    whether an unconsolidated review's findings are gone — would be told they
    are and act on it. So the reason rides along with the list, and every
    renderer says which case it is.

    Returns ``(names, problem)`` where ``problem`` is empty when the directory
    was read (including when it simply does not exist, the normal case) and
    names the fault otherwise.
    """
    adir = archive_dir(prawduct_dir)
    if not adir.exists():
        return [], ""
    if not adir.is_dir():
        return [], f"{adir} exists but is not a directory"
    try:
        entries = sorted(
            (d for d in adir.iterdir() if d.is_dir()),
            key=lambda d: d.stat().st_mtime,
            reverse=True,
        )
    except OSError as exc:
        return [], f"the review archive at {adir} could not be read ({exc})"
    return [d.name for d in entries], ""


def archive_listing(available: list[str], problem: str) -> str:
    """The "here is what you could restore" tail, rendered once.

    Both places that report a review they could not find append this, and both
    would otherwise have to remember that an empty list is only an absence-claim
    when the directory actually resolved. One home for that distinction.
    """
    if problem:
        return (
            f"\n  Cannot list what IS restorable: {problem}. That is not the same"
            " as the archive being empty — fix the read before concluding a"
            " review's findings are gone."
        )
    if available:
        return "\n  Restorable now: " + ", ".join(available)
    return "\n  The archive holds nothing to restore."


def restore_refusal(prawduct_dir: Path, present: list[str], active: bool) -> str:
    """Why a restore is refused, and the ONE command that clears the way.

    Restoring writes an archived review's manifest and partials into the
    partials directory. Doing that over files already there merges two reviews
    into one directory — precisely the mis-attribution review-id keying exists to
    make impossible — so restore refuses instead of writing.

    **The remedy is chosen by what is on disk, and one function owns the whole
    message** so no call site can lead with advice that does not reach the state.
    `critic-end` clears the MARKER only: naming it while files are present would
    send the caller straight back to an identical refusal, which is the
    failure mode the sibling dispatch refusal was rewritten to avoid. So files
    present ⇒ consolidate (when the roster is complete and the work is worth
    recording) or discard (otherwise); marker only ⇒ `critic-end`.
    """
    if not present:
        return (
            "refusing — a Critic review is active in this worktree, and restoring\n"
            "  would put a second review's files where that one's belong.\n"
            "  No partials are on disk yet, so clearing the marker is enough:\n"
            "    prawduct-hook critic-end"
        )
    state, missing = pending_state(prawduct_dir)
    native_wait = native_wait_reading(prawduct_dir) if state == "complete" else None
    if native_wait:
        remedy = (
            f"  On disk: {native_wait}\n"
            "  Restore once it has consolidated."
        )
    elif state == "complete":
        remedy = (
            "  On disk: every reviewer has reported. That review is FINISHED and needs\n"
            "  only consolidation — record it first, then restore:\n"
            "    prawduct-hook critic-consolidate"
        )
    else:
        if state == "incomplete":
            waiting = f" still waiting on {', '.join(missing)}"
        else:
            # Same one-fact-many-carriers defect the long reading carried
            # (#676), in miniature: "no readable dispatch manifest" was printed
            # for an ABSENT manifest and for a stale-schema one that parses
            # fine. This surface wants a phrase, not a paragraph, so it derives
            # a short one from the same classifier rather than re-deciding.
            condition, _detail, _m = manifest_condition(prawduct_dir)
            waiting = {
                MANIFEST_STALE_SCHEMA: " a dispatch manifest from an older prawduct",
                MANIFEST_CORRUPT: " a dispatch manifest that is not valid JSON",
            }.get(condition, " no dispatch manifest")
        remedy = (
            f"  On disk:{waiting}. To set that review aside — archived, never deleted\n"
            "  outright — and free the directory:\n"
            "    prawduct-hook critic-discard\n"
            "  (`critic-end` clears the marker only; these files would still be here.)"
        )
    live = " (a review is also still marked active)" if active else ""
    # Says what is THERE, not whose it is. The obvious phrasing — "files from
    # another review" — is false in the path a caller reaches most often: an
    # operator re-running restore to check it worked, or retrying after a
    # consolidation that fail-closed, meets this message about the very files
    # they just restored. The remedy is right in that path either way; the
    # headline was the only part that was not.
    return (
        f"refusing — {len(present)} file(s) are already in the partials\n"
        f"  directory{live}. Restoring on top would put two reviews' files in one\n"
        "  directory, which is the mis-attribution restoring by id exists to avoid.\n"
        "\n"
        + remedy
    )


def restore_review(prawduct_dir: Path, review_id: str) -> dict:
    """Copy an archived review's manifest + partials back so it can consolidate
    AS ITSELF. The inverse of :func:`_archive_leftovers`, and adjacent to it so
    the write and its undo stay in one place.

    **Restores the review as itself, and that is the whole point.** The recovery
    this replaces copied an archived review's partials into the CURRENT review's
    directory; a partial bound only to the commit it reviewed was schema- and
    commit-valid against whatever manifest was there, so one review's findings
    were recorded under another's id. That copy is now inert — correctly, because
    it was always a mis-attribution — and the honest replacement brings the
    manifest back alongside the partials. The same keying that makes the
    mis-attributing copy impossible is what makes this round trip lossless: a
    restored set is self-identifying.

    **Copies, never moves.** The archive is the last trace an unconsolidated
    review ever ran (:func:`_archive_leftovers` exists for exactly that). A
    restore that consumed it would mean a restored-then-swept review leaves
    nothing at all.

    Returns ``{"status": "ok", ..., "consolidatable", "blocked_reason"}`` or
    ``{"status": "error", "kind", "reason"}`` — ``kind`` is ``pending``
    (something is in the way), ``unknown`` (no such archived set), ``unusable``
    (the set is there but holds nothing readable) or ``write-failed`` (the
    destination refused the copy). A successful restore whose set predates this
    hook is ``status: ok`` with ``consolidatable: False``: the files ARE back,
    which is the operation asked for, and the thing that cannot happen next is
    named rather than discovered. Per project convention the failure is a return
    value, not an exception; the CLI renders it.
    """
    pdir = partials_dir(prawduct_dir)
    try:
        present = sorted(p.name for p in pdir.iterdir() if p.is_file())
    except OSError:
        present = []
    # Asking only. `review_active` cannot remove a marker, so refusing here can
    # never also decide that a crashed review is over — which matters because the
    # Stop hook's abandoned-review branch is gated on that marker.
    active, _age = critic_marker.review_active(prawduct_dir)
    if present or active:
        return {
            "status": "error",
            "kind": "pending",
            "reason": restore_refusal(prawduct_dir, present, active),
        }

    available, archive_problem = archived_reviews(prawduct_dir)
    # Same gate the archive's own directory name goes through, for the same
    # reason: this id arrives from a caller and becomes a path segment, so
    # `../../x` walks out of the archive and an absolute one replaces the base.
    src = archive_dir(prawduct_dir) / review_id
    if not _path_component_safe(review_id) or not src.is_dir():
        return {
            "status": "error",
            "kind": "unknown",
            "reason": (
                f"no archived review named {review_id!r}."
                + archive_listing(available, archive_problem)
            ),
        }

    try:
        children = sorted(c for c in src.iterdir() if c.is_file())
    except OSError as exc:
        return {
            "status": "error",
            "kind": "unusable",
            "reason": f"the archived set {review_id!r} is unreadable ({exc}).",
        }
    if not children:
        return {
            "status": "error",
            "kind": "unusable",
            "reason": f"the archived set {review_id!r} holds no files to restore.",
        }

    # All-or-nothing. A copy that dies halfway leaves files in the partials
    # directory, and every subsequent restore reads those as "another review is
    # in the way" and refuses — a failure that converts itself into the refusing
    # state. Nothing re-runs this transition on the caller's behalf, so it has to
    # undo its own leavings rather than rely on a retry that would meet a
    # different refusal than the one that fired.
    written: list[Path] = []
    try:
        pdir.mkdir(parents=True, exist_ok=True)
        for child in children:
            dest = pdir / child.name
            shutil.copy2(child, dest)
            written.append(dest)
    except OSError as exc:
        for path in written:
            try:
                path.unlink()
            except OSError:
                pass
        return {
            "status": "error",
            "kind": "write-failed",
            "reason": (
                f"could not restore {review_id!r} ({exc}) — the partially copied "
                "files were removed, so the archive is still the only copy."
            ),
        }
    # **Whether the restored set can actually be recorded, decided here rather
    # than left to the caller to discover.** Filename presence is not the
    # question — a manifest can be present and still unconsolidatable, and the
    # reachable case is the upgrade this release IS: a set archived by v3.2.6
    # carries no ``rendezvous``, so `consolidate` fail-closes on it. Telling an
    # operator "run critic-consolidate" and letting them meet that refusal would
    # hand them a remedy that cannot reach the state — the exact failure this
    # subsystem's refusals were rewritten to stop producing.
    #
    # Asked by running the consolidator's OWN validator rather than re-deriving
    # the shape here, so this never becomes a second opinion about what a usable
    # manifest is.
    restored_manifest = pdir / MANIFEST_NAME
    if MANIFEST_NAME not in {c.name for c in children}:
        usable, why = False, "the archived set carries no dispatch manifest"
    else:
        # `classify_manifest_file`, not a fourth hand-read: this one takes the
        # binary manifest THIS module's own archive step now preserves, and it
        # runs after the all-or-nothing copy has completed — so a raise here
        # left the files in place with no verdict printed, and the retry met the
        # "another review is in the way" refusal the comment above warns about.
        condition, detail, _m = classify_manifest_file(restored_manifest)
        if condition == MANIFEST_VALID:
            usable, why = True, ""
        elif condition == MANIFEST_ABSENT:
            usable, why = False, "its manifest could not be read from the archive"
        elif condition == MANIFEST_CORRUPT:
            usable, why = False, f"its manifest is unreadable ({detail})"
        else:
            usable, why = False, detail
    return {
        "status": "ok",
        "id": review_id,
        "source": str(src),
        "restored": [c.name for c in children],
        "consolidatable": usable,
        # Advice fails soft, not silent: when the set cannot be recorded the CLI
        # says WHY and what the files are still good for, rather than implying a
        # consolidation is waiting.
        "blocked_reason": "" if usable else why,
    }


#: The keys :func:`_mark_cache_superseded` owns. Named once so the marker is
#: re-stamped rather than stacked when a re-dispatch marks an already-marked
#: record, and so a reader can strip them mechanically.
_SUPERSEDED_KEYS = ("superseded_by", "superseded_at", "superseded_notice")


def _mark_cache_superseded(prawduct_dir: Path, review_id: str) -> bool:
    """Stamp the derived findings view as PREDATING the review being dispatched.

    The partials half of this is solved by :func:`_archive_leftovers`: a
    review's working files are moved aside at dispatch, so nothing from the
    previous review is left where the current one's belong. The derived view
    got no such treatment — it survived every dispatch carrying nothing that
    marked it stale, so between ``critic-begin`` and the consolidation that
    regenerates it a reader met the PREVIOUS review's findings in a file that
    looked exactly like the current one's. That file is the one surface the
    builder is guaranteed to meet (see :data:`_BATCH_FIX_DIRECTIVE`), which is
    what made the ambiguity expensive: the framework answered it procedurally,
    by asking the builder to reason about whether what it was holding was
    current.

    **Mark, never delete.** Deleting at dispatch is the obvious fix and it is
    wrong: :func:`_prior_review_fact` reads this file's ``fact_id`` to anchor a
    ``verify-resolutions`` delta. The steady-state sequence would survive
    (begin reads, deletes; consolidate regenerates), but a review WAIVED or
    ABANDONED before consolidating would leave the next verify with no anchor
    at all — where today it correctly anchors to the last completed review. So
    deletion trades a cosmetic ambiguity for a lost anchor. Everything except
    the marker keys is preserved byte-for-byte.

    **The marker states a fact about the record, not a liveness claim.**
    "A review is in flight" would go false on its own: a dispatched review
    expires by TTL and is swept at a session boundary thereafter, and neither
    path passes through here to retract anything. "Review X was dispatched after this
    record was written, so this is not X's result" stays true forever, and a
    reader that meets it after an abandoned review learns exactly why the
    newest record is older than it expected. Consolidation rewrites the whole
    record from the fact, so the keys clear themselves on the normal path.

    Fail-soft in every direction — the view is advisory, and a dispatch must
    never be blocked by it. Returns whether the marker was written.
    """
    cache = findings_cache_path(prawduct_dir)
    record = read_findings_cache(prawduct_dir).record
    if record is None:
        # No cache yet (first review in this worktree), or one nothing can
        # parse. Either way there is no record to make honest and nothing to lose.
        return False
    now = clock.now_iso()
    prior_id = record.get("fact_id") or "an earlier review"
    marker = {
        "superseded_by": review_id,
        "superseded_at": now,
        "superseded_notice": (
            f"SUPERSEDED — review {review_id} was dispatched at {now}, AFTER"
            " this record was written. Everything below (findings, summary,"
            f" next_action) is the EARLIER review {prior_id} and is NOT"
            f" {review_id}'s result. Run `prawduct-hook critic-consolidate`"
            " once that review's reviewers have reported; it regenerates this"
            " file and these keys disappear. If it was abandoned instead, this"
            f" record is still the newest completed review — {prior_id} is a"
            " live fact_id either way."
        ),
    }
    # Marker keys FIRST: a reader meets them before the findings and the
    # `next_action` they qualify. Rebuilt from the record with any previous
    # marker dropped, so a re-dispatch re-stamps rather than stacks.
    rest = {k: v for k, v in record.items() if k not in _SUPERSEDED_KEYS}
    try:
        # Same form consolidate writes this file in, so a marked record and a
        # regenerated one differ only by the marker keys.
        atomic_write_text(cache, json.dumps({**marker, **rest}, indent=2))
    except OSError as exc:
        # Name the reason before degrading — a silent skip makes "why does the
        # stale view look current?" undiagnosable after the fact, which is the
        # very question this marker exists to answer.
        print(
            f"critic-begin: could not mark {cache.name} superseded ({exc}) — "
            "it still holds the PREVIOUS review's findings",
            file=sys.stderr,
        )
        return False
    return True


# ---------------------------------------------------------------------------
# Dispatch (critic-begin) — code writes the manifest; the model never does.
# ---------------------------------------------------------------------------


#: What the signals line prints when the dispatch read NO chunk type at all —
#: no graded chunk, an unrecognised declaration, or a plan it could not read.
#: A graded chunk whose ``Type:`` field is simply absent renders the parser's
#: own ``code`` default as a plain ``Type: code``; this label marks the case
#: where nothing was read, so the line never claims a declaration it did not
#: see ("never honor an unknown Type" is the protocol's rule for both).
CHUNK_TYPE_DEFAULT_LABEL = "code (default)"


def signals_line(manifest: dict) -> str:
    """The one-line signals summary a coordinator hands each reviewer —
    ``Stage: <stage> · Judgeable files: <n> · Type: <chunk type>``, then
    ``· Span: bounded from <review id>``, ``· Span: full`` or
    ``· Span: release from <anchor commit>`` on a cumulative, and
    ``· test-economy: slow tests in changed test files, …`` when the manifest names some
    (``slow_tests``, design L9).

    Rendered FROM the manifest, by code, so no coordinator composes it: the
    freeform ``Signals: [summary]`` it replaces was the one substitution in the
    reviewer prompt that a model invented per dispatch, and the stage — the
    field the severity table now keys on — was not in it. ``begin_review``
    stores the rendering on the manifest as ``signals`` and the CLI prints it;
    a reader that wants to check the stored line against the fields re-renders
    with this function.
    """
    stage = manifest.get("stage")
    judgeable = manifest.get("judgeable_files")
    chunk_type = manifest.get("chunk_type") or CHUNK_TYPE_DEFAULT_LABEL
    line = (
        f"Stage: {stage if stage in STAGE_VALUES else 'unknown'} · "
        f"Judgeable files: {judgeable if isinstance(judgeable, int) else '?'} · "
        f"Type: {chunk_type}"
    )
    # A cumulative names its span, so the reviewer knows whether its subject is
    # the whole bundle or the delta since a boundary review that already rated
    # the rest. Other modes carry no span and the line is unchanged.
    span = manifest.get("span")
    if span == SPAN_BOUNDED:
        line += f" · Span: bounded from {manifest.get('bounded_from')}"
    elif span == SPAN_FULL:
        line += " · Span: full"
        carried = manifest.get(coverage_algebra.FILES_CARRIED_KEY)
        if carried:
            line += f", {len(carried)} file(s) carried as `files_context`"
    elif span == SPAN_RELEASE:
        line += f" · Span: release from {str(manifest.get('base_commit') or '?')[:12]}"
        since = manifest.get("files_since_anchor")
        if since:
            line += "; " + since_anchor_rule(manifest.get("release_anchor"), manifest.get("head_commit"), since)
    # Test-economy evidence, only when the ledger timed a changed test as slow.
    from . import suite_ledger  # noqa: PLC0415 — lazy; keeps the import graph flat

    slow = suite_ledger.slow_tests_clause(manifest.get("slow_tests"), manifest.get("slow_tests_left_out") or 0)
    if slow:
        line += f" · {slow}"
    return line


def since_anchor_rule(anchor: "str | None", head: "str | None", files: "list[str]") -> str:
    """The instruction for a release batch review's subject files that are back
    at the span start's content but differ from the release anchor: what to
    rate them against, with the exact diff. One home for the dispatch note and
    the signals line every reviewer is handed."""
    anchor, head = str(anchor or "?")[:12], str(head or "HEAD")[:12]
    return (f"rate {', '.join(files)} against the release anchor {anchor}, not the span's "
            f"start (`git diff {anchor} {head} -- {' '.join(files)}`)")


def _dispatch_chunk_type(
    prawduct_dir: Path, plan: "Path | None", chunk_id: "str | None"
) -> "str | None":
    """The reviewed chunk's declared ``Type:`` in the plan this dispatch
    resolved, or ``None`` when no recognised declaration reached it. An
    unrecognised value is ``None`` too: the protocol never honours an unknown
    Type, and the Stop hook is the surface that reports the typo.
    """
    if plan is None or not chunk_id:
        return None
    from . import buildplan_refs  # noqa: PLC0415 — lazy; keeps the import graph flat

    try:
        declared, _error = buildplan_refs._parse_build_plan_chunk_type(
            prawduct_dir, chunk_id, plan
        )
    except (OSError, ValueError):
        return None
    return declared
# ---------------------------------------------------------------------------


def _derive_roster(
    mode_token: str,
    files_changed: list[str],
    prawduct_dir: Path,
    *,
    project_dir: "Path | None" = None,
    head_tree: "str | None" = None,
) -> tuple[list[str], str]:
    """The roster this dispatch requires, plus the rationale (Q7 debugging).

    Risk surface first, judgeable volume second, and nothing else — see the
    roster config block for the replay that ordered them that way and for the
    measured yield of the file-count fallback this used to carry for repos
    with no declaration. A repo that declares nothing runs the same two
    escalators as one that does; what a declaration buys is the paths it names.

    **Declared static content does not count toward the volume escalator**
    (``coverage_algebra.is_static_content``). Depth is a risk question, not a
    judgeability one, and the declaration is the repo saying those paths carry
    none a third reviewer would find: files nothing executes or parses. They
    are still reviewed, by the single pass, and a static file on a risk
    surface still buys the coordinator, because the risk check runs first over
    every changed file. The owner ruled the lighter review on 2026-11-24
    (#1239). The 82-review replay above holds no static content, so how many
    blockers a third reviewer would find there is not measured. The
    declarations in force come from ``coverage.suite_declarations`` for
    ``head_tree``, the tree under review: a static one only once the
    integration branch carries it, so a branch cannot lighten its own review
    by declaring. With no tree, nothing is discounted.
    """
    if mode_token in ("chunk", "verify-resolutions"):
        return list(SINGLE_PASS_ROSTER), f"mode={mode_token} is always single-pass"

    from . import coverage, coverage_algebra, risk  # noqa: PLC0415 — lazy; keeps the import graph flat

    touched, why = risk.paths_touch_risk_surface(prawduct_dir, files_changed)
    if touched:
        return list(COORDINATOR_ROSTER), (
            f"mode={mode_token}, risk surface touched: {why} — coordinator"
        )

    judgeable = coverage_algebra.judgeable_files(files_changed)
    nj, discounted, why_not = len(judgeable), 0, ""
    # Read only when the count would buy the coordinator: below the threshold
    # the answer is single-pass whatever is declared.
    if nj >= COORDINATOR_JUDGEABLE_THRESHOLD and project_dir is not None and head_tree:
        declared = coverage.suite_declarations(project_dir, head_tree)
        nj = sum(
            1 for p in judgeable
            if not coverage_algebra.is_static_content(p, declared.static, declared.coupled)
        )
        discounted = len(judgeable) - nj
        why_not = declared.note_for(judgeable)
        why_not = f"; {why_not}" if why_not else ""
    counted = f"{nj} judgeable file(s)" + (
        f" ({discounted} declared static, not counted)" if discounted else ""
    ) + why_not
    if nj >= COORDINATOR_JUDGEABLE_THRESHOLD:
        return list(COORDINATOR_ROSTER), (
            f"mode={mode_token}, no risk surface, {counted} >= "
            f"{COORDINATOR_JUDGEABLE_THRESHOLD} — coordinator"
        )

    return list(SINGLE_PASS_ROSTER), (
        f"mode={mode_token}, {why}, {counted} < "
        f"{COORDINATOR_JUDGEABLE_THRESHOLD} — single-pass"
    )


def _store_unusable(store: dict) -> "str | None":
    """Why a :func:`evidence.read_facts` result cannot answer a lookup, or
    ``None`` when it can.

    A DEGRADED store is not an absent fact: ``facts_of_kind`` yields nothing
    either way, so a lookup that never asks this reports "not found" — sending
    its reader to re-run a review instead of to the store or the plugin
    version. ``begin_review`` asks it too, to refuse with a distinct exit: a
    demoted review cannot help here, and on an unreadable store it would append
    its fact to a file nothing can parse.
    """
    if store.get("status") == "error":
        return (
            f"the evidence store could not be read ({store.get('reason', 'unknown')}) "
            "— this says nothing about whether the prior review fact exists, only "
            "that nothing could look. No review can repair it: run `prawduct-hook "
            "evidence status` and report its answer to the user"
        )
    if store.get("schema_ahead"):
        return (
            f"{len(store['schema_ahead'])} evidence record(s) carry a newer schema "
            "than this reader, so the prior review may be among the records it "
            "cannot see. Update the plugin (/reload-plugins or restart Claude "
            "Code) before treating the anchor as missing"
        )
    return None


def _prior_review_fact(
    project_dir: Path, prawduct_dir: Path, store: dict
) -> tuple[dict | None, str]:
    """The review fact a verify-resolutions pass anchors to: the derived cache's
    ``fact_id`` pointer (D7 — this is what the pointer is for) when it names
    this branch's review, else this branch's newest review as
    :func:`derive_branch_cache` selects it. Returns ``(fact, note)`` or
    ``(None, reason)``. On success ``note`` is ``""`` unless the anchor was
    re-derived, when it says from which review to which, for the dispatch's
    notes. On failure the caller fails loud, and the skill's exit table routes
    the refusal: a missing or unreachable anchor demotes, an unusable store
    (:func:`_store_unusable`) stops.

    ``store`` is the caller's :func:`evidence.read_facts` result, REQUIRED
    rather than defaulted: the dispatch's prior-dispositions block reads the
    same store and must see the same moment, and a default here is how the two
    would quietly come apart into two reads.

    **The anchor must be an ancestor of HEAD.** The single-slot cache survives a
    branch switch, and a sibling branch's anchor still *resolves* in the shared
    object store — so without this the pass would anchor to a tree off this
    lineage and diff across the divergence, producing phantom findings over work
    this branch never touched. Not-an-ancestor and any git failure both reject
    the pointer, because an anchor we cannot place is one we cannot trust.

    **A rejected pointer is a stale view, not a missing review (#1150).** The
    slot names whichever review this worktree last consolidated or ingested, on
    any branch; the store holds every branch's. So a pointer that is not this
    branch's — off its lineage, a sibling's review at the merge base the two
    share (#1116), or none at all (no readable cache, as in a fresh worktree;
    no ``fact_id``; a fact the store lacks) — defers to
    :func:`select_branch_review`, the one owner of
    "which review is this branch's", and :func:`derive_branch_cache` re-points
    the slot to its answer (the verify reviewer reads its prior findings from
    it). Only when that finds nothing does the pass refuse, with the pointer's
    own reason first.

    The choosing is :func:`verify_anchor`, which writes nothing, so mode
    inference can ask the same question; this function adds the one write the
    dispatch owes when the answer moved.
    """
    answer = verify_anchor(project_dir, prawduct_dir, store)
    fact = answer["fact"]
    if fact is None or not answer["rederived"]:
        return fact, answer["reason"]
    review = fact.get("id")
    derived = derive_branch_cache(
        prawduct_dir, store.get("facts", []), answer["branch_commits"], read=store
    )
    if derived.get("status") not in ("derived", "current") or derived.get("review") != review:
        return None, (
            f"{answer['reason']}; this branch's review {review!r} could not be written "
            f"to the findings cache the verify reviewer reads "
            f"({derived.get('reason') or derived.get('status')})"
        )
    return fact, (
        f"verify anchored on review {review}, the newest on this branch, "
        f"not on the findings cache's pointer: {answer['reason']}. "
        f".prawduct/.critic-findings.json now names {review}, so the prior "
        "findings you verify are this branch's"
    )


def verify_anchor(project_dir: Path, prawduct_dir: Path, store: dict) -> dict:
    """The review a ``verify-resolutions`` pass would anchor to, answered
    WITHOUT writing anything — the one question the dispatch
    (:func:`_prior_review_fact`), mode inference
    (``critic_mode._verify_prior_record``) and the session briefing ask.

    Returns ``{"fact", "reason", "rederived", "branch_commits", "foreign",
    "foreign_branch"}``.
    ``fact`` is the review, or ``None`` with ``reason`` saying why there is none
    (the dispatch's refusal text). ``rederived`` is True when the cache's
    pointer was not this branch's review and ``fact`` is this branch's newest
    instead; then ``reason`` says why the pointer was passed over, and
    ``branch_commits`` is the range the choice was made over, so the writer
    re-points the slot over the same one. The choice is
    :func:`select_branch_review`'s, the selection :func:`derive_branch_cache`
    renders.

    **Every pointer that is not this branch's defers to the owner** — off this
    lineage, a sibling's at the merge base, and equally one that is MISSING:
    no cache, an unreadable or undecodable one, no ``fact_id`` in it, or a
    fact the store does not hold — each said in words by
    :func:`read_findings_cache`, never as a raw exception carrying a path.
    The cache is per-worktree and the store
    clone-shared, so a fresh worktree of a reviewed branch has no cache while
    the store holds the branch's review; a missing pointer is a stale view,
    not a missing review. A cache written before the evidence store (no
    ``fact_id``) is no exception: the owner reads the store, not the cache.

    ``foreign`` is the cached review, and ``foreign_branch`` the branch it was
    recorded on, when the answer is DEFINITIVE that this branch has none and
    the cache holds ANOTHER branch's: the pointer resolved to a review off this
    lineage, the owner found no review on it, and the review was recorded on a
    branch other than the one checked out. Else both are ``None``. Off-lineage
    alone is not enough: an amended commit or a rebase of THIS branch leaves
    its own review's anchor off the rewritten lineage, and that review is
    still the one whose findings the builder owes — so a review recorded on
    this branch, or on no branch (a detached HEAD, a fact older than
    ``actor.branch``), or a check from a detached HEAD, stays an unconfirmed
    pointer for the reader to show hedged. A reader showing the cache uses
    ``foreign_branch`` to say whose review the cache holds rather than "could
    not confirm"."""
    def none(reason: str, foreign: "dict | None" = None,
             foreign_branch: "str | None" = None) -> dict:
        return {"fact": None, "reason": reason, "rederived": False,
                "branch_commits": None, "foreign": foreign, "foreign_branch": foreign_branch}

    def as_cached(fact: dict) -> dict:
        return {"fact": fact, "reason": "", "rederived": False,
                "branch_commits": None, "foreign": None, "foreign_branch": None}

    fact_id = cached = None
    read = read_findings_cache(prawduct_dir)
    if read.record is None:
        # Absent (a fresh worktree), unreadable, undecodable, not JSON, not a
        # record: each as missing a pointer as the others, said in words.
        passed_over = read.reason
    else:
        fact_id = read.record.get("fact_id")
        passed_over = (
            "prior findings cache carries no fact_id — it predates the evidence store"
        )
    unusable = _store_unusable(store)
    if unusable is not None:
        return none(unusable)
    if isinstance(fact_id, str) and fact_id.strip():
        cached = next(
            (f for f in evidence.facts_of_kind(store, "review") if f.get("id") == fact_id),
            None,
        )
        if cached is None:
            passed_over = f"prior review fact {fact_id!r} not found in the evidence store"
        else:
            not_ours = _not_this_branchs(project_dir, cached)
            if not_ours is None:
                return as_cached(cached)
            passed_over = not_ours
    branch_range = evidence_notes._branch_commits(project_dir)
    if branch_range.get("status") != "ok":
        return none(
            f"{passed_over}; this branch's own review could not be looked up "
            f"({branch_range.get('reason')})"
        )
    branch = gitstate.current_branch(project_dir)
    chosen = select_branch_review(store.get("facts", []), branch_range["ordered"], branch)
    if chosen is None:
        recorded = _recorded_branch(cached) if cached is not None else None
        another = recorded is not None and branch is not None and recorded != branch
        return none(f"{passed_over}; no review of this branch's could replace it "
                    "(no review anchors on this branch)",
                    foreign=cached if another else None,
                    foreign_branch=recorded if another else None)
    if cached is not None and chosen.get("id") == fact_id:
        # The merge-base preference is a preference: a sibling's review with
        # none of this branch's beside it is still the answer.
        return as_cached(cached)
    return {"fact": chosen, "reason": passed_over, "rederived": True,
            "branch_commits": branch_range["ordered"], "foreign": None,
            "foreign_branch": None}


def _not_this_branchs(project_dir: Path, fact: dict) -> "str | None":
    """Why the cached review fact cannot stand as this branch's verify anchor
    without asking :func:`derive_branch_cache`, or ``None`` when it can. Two
    ways: its anchor is off this lineage, or it was recorded on another branch
    and sits at the merge base this branch shares with that one — the one
    commit where :func:`select_branch_review` prefers a review recorded here.
    The branch-name comparison runs first, so the common case (a review of this
    branch) lists no commit range."""
    fact_id = fact.get("id")
    anchor = evidence.review_anchor(fact.get("body") or {})
    if not anchor:
        return None
    from . import critic_mode  # noqa: PLC0415 — lazy; avoids an import cycle

    if not critic_mode._commit_is_ancestor(project_dir, anchor):
        return (
            f"prior review fact {fact_id!r} anchors at {anchor[:12]}, "
            "which is not an ancestor of HEAD — it belongs to another "
            "lineage (a branch switch, or rewritten history), so the "
            "delta from it would span the divergence"
        )
    recorded = _recorded_branch(fact)
    branch = gitstate.current_branch(project_dir)
    if recorded is None or branch is None or recorded == branch:
        return None
    branch_range = evidence_notes._branch_commits(project_dir)
    if branch_range.get("status") != "ok" or branch_range["ordered"][-1] != anchor:
        return None
    return (
        f"prior review fact {fact_id!r} was recorded on {recorded!r} and anchors "
        f"at {anchor[:12]}, the merge base {branch!r} shares with it"
    )


#: How many excluded/free paths a message names before it summarises the rest.
#: Enough to recognise your own working tree, short enough to stay one line.
_NAMED_PATHS = 5


def name_paths(paths: "list[str]") -> str:
    """``a, b, c (+2 more)`` — the shared spelling for a path list in a message."""
    shown = ", ".join(paths[:_NAMED_PATHS])
    extra = len(paths) - _NAMED_PATHS
    return shown + (f" (+{extra} more)" if extra > 0 else "")


def _judgeable_wip(project_dir: Path, capture: dict) -> "list[str] | None":
    """The judgeable uncommitted files a COMMITTED-tree anchor leaves unreviewed,
    or ``None`` when the uncommitted diff cannot be computed.

    Both committed anchors — ``cumulative`` always, ``verify-resolutions`` once a
    committed delta exists — grade a tree the builder's dirty files are not in.
    Naming that set is what separates "nothing needs reviewing" from "your work
    is not in the interval I chose", which are the same sentence today and have
    opposite consequences: the second leaves judgeable work uncovered while the
    operator reads a clean exit.

    Same predicate the coverage gate grades with, so this can never name a file
    the gate would wave through, nor omit one it would demand.

    ``None`` propagates rather than collapsing to ``[]`` because the two answers
    drive opposite messages here. ``[]`` licenses the affirmative "no reviewable
    work is excluded"; a diff that could not be computed licenses nothing, and
    folding it into the empty list turns a failed check into a clean bill —
    fail-open, in the one report written to catch work falling outside an
    interval. :func:`evidence.tree_diff` distinguishes them for exactly this
    reason, and its callers in this module already return ``error`` on ``None``.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    wip = evidence.tree_diff(project_dir, capture["head_tree"], capture["tree"])
    if wip is None:
        return None
    return coverage_algebra.judgeable_files(wip)


def _dirty_anchor_note(mode_label: str, excluded: "list[str] | None") -> str:
    """The note a committed-tree anchor owes a dirty working tree.

    Names the files rather than asserting that some exist: an operator who can
    read the list can tell in one glance whether the excluded work is the fix
    they just wrote or a stray editor buffer, and only the first needs action.
    ``None`` gets its own sentence rather than borrowing the empty one — see
    :func:`_judgeable_wip`.
    """
    if excluded is None:
        return (
            f"working tree dirty at {mode_label} dispatch — anchored to committed "
            "HEAD, and the uncommitted diff could NOT be computed, so whether "
            "judgeable work sits outside the reviewed scope is UNKNOWN. Treat this "
            "dispatch as covering the committed tree only"
        )
    if excluded:
        return (
            f"working tree dirty at {mode_label} dispatch — anchored to committed "
            f"HEAD; {len(excluded)} judgeable uncommitted file(s) are NOT in the "
            f"reviewed scope: {name_paths(excluded)}"
        )
    return (
        f"working tree dirty at {mode_label} dispatch — anchored to committed HEAD; "
        "every uncommitted change is non-judgeable, so no reviewable work is excluded"
    )


#: Which bound produced a round-budget count — re-exported from their one home,
#: ``coverage.branch_review_ids``, which derives the set the budget narrows.
BOUND_LINEAGE = coverage.BOUND_LINEAGE
BOUND_WORKTREE = coverage.BOUND_WORKTREE


def _round_budget_verdict(
    project_dir: Path, prawduct_dir: Path, scope: "str | None",
    incoming: "dict | None" = None,
) -> dict:
    """Has this body of work already spent its full-round budget?

    Returns ``{"status": "within", "spent", "budget", "incoming_is_cadence", "cadence_ids", "review_ids", "bound"}``,
    ``{"status": "exhausted", ...the same keys}``,
    ``{"status": "disabled"}`` when the repo set the budget to ``null``, or
    ``{"status": "unavailable", "reason"}``. ``incoming`` is the dispatch being
    asked about, as a fact body's ``mode``, ``chunks`` and ``span``. When it is itself a
    cadence step (:func:`_cadence_round_ids`), ``incoming_is_cadence`` is true
    and the verdict is never ``exhausted``.

    **The unit is the SCOPE where the dispatch has one, not the branch, and the
    two are not the same question.** The declared ceiling bounds one body of
    work, and a branch is only sometimes that: it may carry two scopes, in which case one charges the
    other, and on a trunk-based repo (which ``base_branch:`` supports) the
    ``merge_base..HEAD`` span is zeroed by every push, so a default-ON stopping
    rule could never fire — silently, which is the worst way for a control to be
    absent. Every review fact already records its scope, so the store answers
    the declared question directly and no new counter is added.

    The branch still bounds it: the count is *this scope's* members of the
    branch's review set, ``coverage.branch_review_ids(scope=...)`` — on a
    branch with commits, the rounds ``coverage.count_branch_rounds`` attributes
    to its lineage. Scope alone would sweep in a sibling worktree's rounds on
    the same plan, and the store is shared by every worktree of the clone.
    Taking the set from its one owner is what keeps this refusal and the
    disposition census agreeing about which reviews are this branch's.

    **Where lineage cannot bound it, the WORKTREE does.** An intersection with
    an empty set is empty, so on the trunk shape above the count was always 0
    and the ceiling never fired — the control was declared, documented and
    inert. When the span holds no commits, the owner draws the set from the
    review facts recorded from this worktree, narrowed by this scope.
    That is a second bound, not a dropped one: the store is clone-wide, and the
    thing lineage was separating is worktrees. The swap is keyed on the span
    rather than on a zero count, so a branch that HAS commits and has simply not
    bought a round yet still answers by lineage and nothing about the ordinary
    branch shape moves.

    **With no scope the unit is the branch's UNPLANNED rounds** (owner ruling
    2026-12-17): the members of that same set whose review resolved no scope
    either and was recorded on this branch's name. Uncounted, a branch no plan
    claims had no stopping rule at all. Both narrowings keep one body of work
    from paying for another: a round a plan's scope owns is that scope's to
    charge, and a round bought on a branch since merged in was that branch's.
    Sweep and census stay over this one set. A detached HEAD names no branch,
    so there the count is unavailable.

    **Unavailable never refuses.** A stopping rule whose count cannot be derived
    must fail toward selling the round: the cost of a round that need not have
    run is minutes, and the cost of refusing one that was needed is unreviewed
    work with no command that clears it. That is the opposite direction from the
    coverage gate beside it, and deliberately so — this control ends a loop, it
    does not vouch for a tree.
    """
    from . import core  # noqa: PLC0415 — lazy, matching this module's other lib imports

    budget = core.review_round_budget(prawduct_dir)
    if budget is None:
        return {"status": "disabled"}
    on_branch = None if scope else gitstate.current_branch(project_dir)
    if not scope and not on_branch:
        return {
            "status": "unavailable",
            "reason": "this dispatch resolved no build-plan scope, and HEAD is on "
            "no branch whose rounds could be counted instead",
        }

    store = evidence.read_facts(project_dir)
    if store["status"] == "error":
        return {"status": "unavailable", "reason": store["reason"]}
    facts = store.get("facts") or []
    branch = coverage.branch_review_ids(project_dir, facts, scope=scope or None)
    if branch["status"] != "ok":
        return {"status": "unavailable", "reason": branch["reason"]}

    reviews = {f.get("id"): f for f in facts if f.get("kind") == "review"}
    body_of = {rid: (f.get("body") or {}) for rid, f in reviews.items()}
    in_scope = branch["review_ids"]
    if not scope:
        in_scope = [
            rid for rid in in_scope
            if not body_of[rid].get("scope")
            and (reviews[rid].get("actor") or {}).get("branch") == on_branch
        ]
    cadence = _cadence_round_ids(in_scope, body_of)
    # The dispatch being asked about, walked after every recorded round. The
    # ceiling caps the rounds past the plan's cadence, so a dispatch that is
    # itself a cadence step (a chunk's first review, the first boundary review)
    # is not refused for rounds the loops spent. It is known only when the
    # dispatch says what it reviews: its declared chunks, or none.
    incoming_is_cadence = bool(incoming) and _INCOMING_ROUND in _cadence_round_ids(
        [*in_scope, _INCOMING_ROUND], {**body_of, _INCOMING_ROUND: incoming},
    )
    spent = sum(
        1 for rid in in_scope
        if mode_token_of(body_of[rid].get("mode")) in FULL_ROUND_MODES
        and rid not in cadence
    )
    return {
        "status": "exhausted" if spent >= budget and not incoming_is_cadence else "within",
        "spent": spent,
        "budget": budget,
        "incoming_is_cadence": incoming_is_cadence,
        # The rounds the plan's own cadence bought, which `spent` leaves out.
        # Returned so the refusal can say what it did NOT count: "6 rounds"
        # read against a 7-chunk plan is otherwise a loop that never happened.
        "cadence_ids": [rid for rid in in_scope if rid in cadence],
        # WHICH bound produced the count. The two answer different questions and
        # returned indistinguishable verdicts, so the control's own falsification
        # query — "did it ever refuse a round that turned out to be needed?" —
        # could not separate a fallback firing from a lineage one, which is the
        # question a retirement decision turns on.
        "bound": branch["bound"],
        # Every round in scope, not just the full ones: the findings a verify
        # pass raised are as open as any other, and exhaustion has to answer all
        # of them or the census it renders is not a census.
        "review_ids": in_scope,
    }


def _cadence_round_ids(review_ids: "list[str]", body_of: dict) -> "set[str]":
    """The full rounds a build plan's own cadence buys, which the budget does
    not charge (owner ruling 2026-11-23).

    That is the scope's first boundary review, and each chunk's first review in
    whatever mode it ran. The budget exists to end a review LOOP (re-reviewing
    one body of work), and those reviews are the plan's planned steps, not a
    loop. Charged, they exhausted any plan of more chunks than the budget on
    cadence alone, refusing the boundary review the methodology says is never
    skipped, with ``--force`` its only route.

    **The boundary review is the first review in the boundary stage**
    (:data:`STAGE_OF_MODE`, so the first ``cumulative``), wherever it falls and
    whatever it names. Picked by what a review names instead, the slot went to
    the wrong one both ways: a chunk's second ``final`` named nothing new and
    took it, refusing the real boundary review; and a boundary ``cumulative``
    naming a still-open chunk (a short plan, a ``cumulative-final`` plan's last
    chunk) never took it, so a repeat ``cumulative`` was free. A ``final`` is an
    inner-stage review: free as a chunk's first review, charged as a re-review.

    Walked in ``review_ids`` order, the store's append order, over full rounds
    only (a ``verify-resolutions`` pass neither claims nor spends an
    allowance). A review naming no chunk claims no chunk's step, since no plan
    step can be shown to have bought it. A ``chunk`` review like that is
    charged, so name the chunk with ``--chunks``. Every later round is charged
    as before.

    **A release batch review is never charged** (``span: release``, #1232):
    it is the release's own step, run on the integration branch, not a round
    on any scope's body of work, and refusing it would hold a ``per_release``
    release with ``--force`` its only route. It takes no scope's boundary slot
    either, so the scope's own first boundary review stays free. Nor does a
    ``cumulative`` declared to complete no chunk: it reads work still being
    built, and it is charged.
    """
    from . import buildplan_refs, plan_status  # noqa: PLC0415 — lazy, as this module's other lib imports are

    cadence: "set[str]" = set()
    reviewed: "set[str]" = set()
    boundary_seen = False
    for rid in review_ids:
        body = body_of.get(rid) or {}
        mode = mode_token_of(body.get("mode"))
        if mode not in FULL_ROUND_MODES:
            continue
        if body.get("span") == SPAN_RELEASE:
            cadence.add(rid)
            continue
        named = {
            buildplan_refs._normalize_chunk_id(c)
            for c in plan_status.fact_chunks(body)
        }
        unfinished = plan_status.declares_no_chunk(body)
        if stage_of(mode) == STAGE_BOUNDARY and not boundary_seen and not unfinished:
            cadence.add(rid)
            boundary_seen = True
        elif named - reviewed:
            cadence.add(rid)
        reviewed |= named
    return cadence


#: The id :func:`_round_budget_verdict` gives the dispatch it is asked about,
#: walked last. No fact can carry it, since review ids are minted.
_INCOMING_ROUND = "\x00incoming"


def _refuse_over_budget(
    project_dir: Path,
    budget: dict,
    mode_token: str,
    scope: "str | None",
    chunk: "str | None",
    dispatch_commit: "str | None",
    notes: list,
) -> dict:
    """End the loop: sweep the open non-blocking findings, render the census,
    and refuse the round.

    The sweep is what makes the refusal an ANSWER rather than an abandonment —
    the loop that would have dispositioned those findings is the loop being
    ended, so exhaustion has to disposition them itself. Every accept carries
    the budget as its reason, which is reviewable and re-dispositionable; none
    of them can touch a BLOCKING finding (:func:`dispositions.auto_accept`).

    The firing is recorded as a fact for the same reason its sibling guard's is:
    a control ships under the norm *name the yield you expect and emit it
    observably*, and the yield argument here rests on a measurement taken before
    the budget existed. Only a record of actual firings can ever falsify it — or
    retire the control by answering "did it ever refuse a round that turned out
    to be needed?". Same sink as every other pre-dispatch guard
    (``evidence.append_guard_refusal``), so one query answers the class.
    """
    from . import dispositions  # noqa: PLC0415 — lazy; keeps the import graph flat

    # Naming the bound is not decoration: "this work" denotes two different sets
    # depending on it, and a builder who cannot tell which one was counted cannot
    # tell whether the refusal is about their branch or their worktree.
    counted = (
        "on this branch's lineage" if budget.get("bound") == BOUND_LINEAGE
        else "in this worktree (the branch span holds no commits, so lineage "
             "could not bound the count)"
    )
    cadence = len(budget.get("cadence_ids") or [])
    reason = (
        f"round budget exhausted — this work bought {budget['spent']} full "
        f"review round(s) {counted} against a budget of {budget['budget']}"
        + (
            f", not counting the {cadence} owed whatever the loops spent (each "
            "chunk's first review, and the first boundary review)"
            if cadence else ""
        )
        + ("" if scope else "; this dispatch resolved no build-plan scope, so the branch's rounds that resolved none are the count")
    )
    swept = dispositions.auto_accept(project_dir, budget["review_ids"], reason=reason)
    # Each sweep ACCEPT travels to other clones like any other answer, attached
    # to its review's note as it is recorded. One left with no note is still in
    # the store, so it is said here, in the block critic-begin prints, rather
    # than left for the reader to find.
    unsent = swept.get("unsent", 0)
    if not isinstance(unsent, int):
        unsent = 0
    swept = {**swept, "unsent": unsent}
    if unsent:
        notes = [
            *notes,
            f"{unsent} budget ACCEPT(s) were recorded but not attached to "
            f"{evidence_notes.NOTES_REF}, so other clones do not see them yet; "
            f"{evidence_notes.REPAIR_CLAUSE}",
        ]
    # Rendered over the SWEPT ids, not over the scope: those are the findings
    # this refusal just answered, and the census is the answer's only trace
    # outside the store. Selecting differently from the sweep is how a builder
    # gets told to "re-disposition any of them" with no list of which.
    census = ""
    store = evidence.read_facts(project_dir)
    if store["status"] != "error":
        report = dispositions.census(store, review_ids=budget["review_ids"])
        if report["status"] == "ok":
            census = dispositions.render_markdown(report)

    recorded = evidence.append_guard_refusal(
        project_dir,
        "critic-dispatch-round-budget",
        {
            "mode": mode_token,
            "spent": budget["spent"],
            "budget": budget["budget"],
            # Present from the cadence allowance on. A record without it
            # predates the allowance, and its `spent` counted cadence rounds.
            "cadence": cadence,
            "auto_accepted": swept.get("accepted"),
            "blocking_left": swept.get("skipped_blocking"),
            "scope": scope,
            "chunk": chunk,
            "bound": budget.get("bound"),
            "branch": gitstate.current_branch(project_dir),
            "dispatch_commit": dispatch_commit,
        },
    )
    if recorded.get("status") != "appended":
        # SOFT, like the free-interval guard beside it: the refusal is correct
        # whether or not the record lands. Not silent, though — a firing that
        # vanishes leaves the yield question looking answered at zero.
        print(
            "critic-begin: the budget refusal is correct but was NOT recorded "
            f"({recorded.get('reason', 'unknown')}) — this firing is missing "
            "from `prawduct-hook evidence list --kind guard-refusal`, so read "
            "that query as a lower bound.",
            file=sys.stderr,
        )
    return {
        "status": "budget-exhausted",
        "reason": reason,
        "spent": budget["spent"],
        "budget": budget["budget"],
        "swept": swept,
        "census": census,
        "notes": notes,
        "recorded": recorded.get("status") == "appended",
    }


#: Where a ``chunk``/``final`` interval starts — the ``origin`` key of
#: :func:`working_tree_interval_base`'s answer. The interval always ENDS at the
#: captured working tree; these name its start.
#:
#: - ``BASE_AT_FRONTIER`` — the covered frontier behind HEAD: commits since the
#:   last reviewed state are unreviewed, so the review covers them too.
#: - ``BASE_AT_MERGE_BASE`` — no reviewed state sits behind HEAD and the tree is
#:   clean, so the unreviewed interval is everything the branch committed.
#: - ``BASE_AT_HEAD_COVERED`` — the frontier IS HEAD's tree: nothing committed
#:   is unreviewed, and the interval is the uncommitted work alone.
#: - ``BASE_AT_HEAD`` — no reviewed state to start from and uncommitted work in
#:   the tree (or the frontier could not be looked for): HEAD-anchored.
BASE_AT_FRONTIER = "frontier"
BASE_AT_MERGE_BASE = "merge-base"
BASE_AT_HEAD_COVERED = "head-covered"
BASE_AT_HEAD = "head"


def no_judgeable_wip(project_dir: Path) -> bool:
    """True when the working tree holds no uncommitted JUDGEABLE change.

    The predicate :func:`working_tree_interval_base` asks before reaching back to
    the merge-base, owned here so no caller can hand it a different one. Records
    (a plan tick, a change-log line) are uncommitted in the ordinary chunk close,
    and a HEAD-anchored interval over them holds nothing a review grades, so
    they must not decide where the interval starts. Same predicate the coverage
    gate grades with (``coverage_algebra.judgeable_files``). Fails toward False:
    a status git could not produce is not evidence of a tree free of work.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    rc, out, _err = evidence.run_git(
        project_dir, "status", "--porcelain", "--untracked-files=all",
        strip=False,
    )
    if rc != 0:
        return False
    paths = []
    for line in out.split("\n"):
        if not line:
            continue  # the newline after the last line
        parsed = gitstate.parse_porcelain_line(line)
        if parsed is None:
            return False
        _status, src, path = parsed
        paths.append(path)
        if src:
            paths.append(src)
    return not coverage_algebra.judgeable_files(paths)


def _record_no_review_needed(project_dir: Path, guard: str, body: dict) -> bool:
    """Record an exit-3 firing; True when the guard-refusal fact landed.

    Every ``no-review-needed`` return goes through here, so no path can answer
    "no review is owed" without leaving the record that lets the yield question
    ("did it ever refuse a round that turned out to be needed?") be asked of it.
    SOFT but never silent: the refusal is correct whether or not the record
    lands, and a firing that vanishes leaves that question looking answered at
    zero. Sink ruling and its four reasons: `evidence.append_guard_refusal`.
    """
    return _record_guard_refusal(project_dir, guard, body)


def _record_guard_refusal(
    project_dir: Path, guard: str, body: dict, *, reason: "str | None" = None
) -> bool:
    """Record one ``critic-begin`` refusal; True when the guard-refusal fact
    landed. SOFT but never silent, for every refusal in the class: the refusal
    is correct whether or not the record lands, and a lost one makes the
    guard's yield query read low. ``reason`` is the sink's slug
    (``evidence.append_guard_refusal``)."""
    recorded = evidence.append_guard_refusal(project_dir, guard, body, reason=reason)
    if recorded.get("status") == "appended":
        return True
    print(
        "critic-begin: the refusal is correct but was NOT recorded "
        f"({recorded.get('reason', 'unknown')}) — this firing is missing from "
        "`prawduct-hook evidence list --kind guard-refusal`, so read that query "
        "as a lower bound.",
        file=sys.stderr,
    )
    return False


def _stale_test_evidence(project_dir: Path) -> "str | None":
    """Why the saved test evidence cannot vouch for this tree — the
    :func:`gates.tests_are_current` reason, verbatim — or ``None`` when it is
    current or when there is NO evidence at all.

    Absent is not stale here. A product with no suite has no
    ``.test-evidence.json`` and records no ``test-run`` fact, and refusing
    there would put ``verify-resolutions`` — the only command that clears a
    BLOCKING finding — permanently behind ``--force``. "Evidence exists" is
    this worktree's record on disk (a red or degraded one included: those are
    what this refuses) or a whole-suite ``test-run`` or a ``test-command-run``
    fact anywhere in the clone's store, which the verdict also consults. A narrowed run (a scratch
    worktree's, or a ``--narrow`` report) is not counted: it is never a base, and
    only :func:`gates.fix_round_clearance` asks a fix round of the latter."""
    record = gitstate.get_prawduct_dir(project_dir) / ".test-evidence.json"
    if not record.exists():
        # A run of one declared command (`test-command-run`) is evidence that a
        # suite exists too: a repo recorded only command by command has a suite.
        facts = evidence.read_facts(project_dir).get("facts") or []
        if not any(suite_ledger.run_scope(f)[0] for f in facts):
            return None
    current, reason, _clause = gates.tests_are_current(project_dir)
    return None if current else reason


#: The closed set ``critic-dispatch-stale-evidence`` records as its ``reason``
#: slug — ``gates.suite_remedy``'s states, so the slug and the remedy printed
#: beside it are one reading of the record: a record attempt still running or
#: interrupted, a saved run that is red or reports itself degraded, or —
#: everything else the verdict refuses — one (or the clone's store) that does
#: not vouch for this tree. Before #1178 R-4 this module classified the record
#: itself, and filed an in-flight run's void as ``degraded`` or ``failing``.
STALE_EVIDENCE_REASONS = gates.SUITE_STATES


def working_tree_interval_base(
    project_dir: Path,
    head_commit: str,
    head_tree: str,
    why: "list[str] | None" = None,
    *,
    read: "dict | None" = None,
) -> dict:
    """Where a ``chunk``/``final`` review's interval starts — the one owner.

    ``read`` is the caller's ``evidence.read_facts`` result, passed through to
    ``gates.covered_frontier`` so a caller that already read the store (mode
    inference) does not read it again.

    Returns ``{"origin", "commit", "tree", "absent"}``; ``origin`` is one of the
    ``BASE_AT_*`` constants above, and ``absent`` is the ``gates.FRONTIER_ABSENT_*``
    code saying why no reviewed state was extended from (``None`` when one was,
    or when the frontier could not be looked for). :func:`merge_base_start_reason`
    renders it, so the router's rationale and ``critic-begin``'s note say the
    same thing. :func:`begin_review` derives its interval
    from this, and mode inference asks it (rather than re-deriving it) so the
    mode it names and the interval that mode then captures cannot disagree.

    **The merge-base arm is the unreviewed interval when nothing judgeable is
    uncommitted** (:func:`no_judgeable_wip`, asked here rather than taken from
    the caller). In the middle of a plan a builder who commits the chunk before
    reviewing it leaves nothing judgeable in the working tree, often with a
    plan tick or change-log line still uncommitted. With a reviewed state behind
    HEAD, the frontier arm already covers the commit. With none — the branch's
    first chunk, committed first — the HEAD-anchored interval holds nothing a
    review grades, and the review of that chunk is a review of what the branch
    committed. So then, and only then, the interval starts at the merge-base.

    It is bounded that way on purpose. With judgeable work uncommitted the
    HEAD-anchored interval already holds something to review, and extending it
    to the whole branch would turn every first review of in-flight work into
    the boundary ``cumulative``'s span (``gates.covered_frontier`` says the same
    about its own ``None``). A frontier that could not be LOOKED for (``why`` non-empty)
    does not fall back either: "could not look" is not "nothing reviewed", and
    a whole-branch interval must not be chosen on a failed read.

    ``why`` collects ``gates.covered_frontier``'s could-not-look sentences, so
    the caller can say why an interval was not extended.
    """

    frontier_why: list[str] = []
    absent: list[str] = []
    frontier = gates.covered_frontier(project_dir, frontier_why, absent, read=read)
    if why is not None:
        why.extend(frontier_why)
    absent_code = absent[0] if absent else None
    if frontier is not None:
        if frontier["tree"] == head_tree:
            return {"origin": BASE_AT_HEAD_COVERED, "commit": head_commit, "tree": head_tree,
                    "absent": None}
        return {"origin": BASE_AT_FRONTIER, "commit": frontier["commit"],
                "tree": frontier["tree"], "absent": None}
    if not frontier_why and no_judgeable_wip(project_dir):
        from . import coverage  # noqa: PLC0415 — lazy; coverage pulls git helpers

        resolved = coverage.resolve_merge_base_tree(project_dir)
        if resolved["status"] == "ok" and resolved["tree"] != head_tree:
            return {
                "origin": BASE_AT_MERGE_BASE,
                "commit": resolved["merge_base"],
                "tree": resolved["tree"],
                "absent": absent_code,
            }
    return {"origin": BASE_AT_HEAD, "commit": head_commit, "tree": head_tree,
            "absent": absent_code}


def merge_base_start_reason(absent: "str | None") -> str:
    """Why an interval starts at the merge-base, as one clause.

    One renderer for both surfaces that say it (mode inference's rationale and
    ``critic-begin``'s note), so the two cannot describe the same start
    differently. The three reasons need different words because they need
    different actions. An open blocker is named with its only remedy, since a
    ``chunk`` review records no resolutions and will not clear it.
    """

    if absent == gates.FRONTIER_ABSENT_BLOCKED:
        return (
            "the nearest reviewed state carries an unresolved blocking finding, "
            "which this review will not clear (only `verify-resolutions` records "
            "resolutions)"
        )
    if absent == gates.FRONTIER_ABSENT_NONE_COMPOSES:
        return (
            "no reviewed state on this branch composes from the merge-base "
            "(nothing is reviewed yet, or the reviews predate a base sync)"
        )
    return "nothing on this branch is reviewed yet"


#: The ``scope_unresolved_cause`` code each binding case records, for a
#: dispatch whose binding carried no scope. Keyed on ``Binding.case`` — the
#: resolver's own discriminant — so a reworded reason cannot move a code.
#: ``None`` means the case says only "no plan claims this branch", and the code
#: is :func:`buildplan_refs.unresolved_scope_cause`'s diagnosis of why.
#: ``tests/test_critic_consolidate.py`` pins that every ``work_unit.Case`` has
#: an entry, so a case added to the resolver cannot fall through unmapped.
SCOPE_CAUSE_BY_CASE: "dict[str, str | None]" = {
    "claim": "claim-no-scope",
    "legacy-pointer": "legacy",
    "legacy-default": "legacy",
    "two-claimants": "broken",
    "unreadable-plan": "broken",
    "scratch-worktree": "scratch-worktree",
    "detached-head": "detached-head",
    "no-work-tree": "no-work-tree",
    "no-claim": None,
    "pointer-dangling": None,
}


def _unresolved_scope_cause(
    project_dir: Path, prawduct_dir: Path, binding
) -> "tuple[str, str | None]":
    """``(code, advice)`` for a dispatch whose binding carried no scope.

    ``code`` is the short cause the manifest's ``scope_unresolved_cause``
    records — a code, as it was before the binding existed, so a count over
    the store groups by it (``api-contract.md``: additive-first; the binding's
    sentence goes to the new ``scope_reason`` field instead):

    - ``broken`` — two live plans claim the branch, or one cannot be read;
    - ``legacy`` — a legacy-window plan (pointer or conventional path) that
      declares no ``scope:``;
    - ``claim-no-scope`` — a plan claims the branch and declares no ``scope:``;
    - ``scratch-worktree``, ``detached-head``, ``no-work-tree`` — the unbound
      cases that are not about any plan;
    - for any other unbound checkout, the code
      :func:`buildplan_refs.unresolved_scope_cause` finds (``body-branch``,
      ``pointer-claims-other``, ``no-claim``), else ``unbound``.

    ``advice`` is the remedy to print, or ``None``. A broken binding and a
    bound plan without ``scope:`` are always worth a line: both are a plan the
    author meant to govern this branch, and the binding's own reason names the
    edit. An **unbound** checkout is normal — a chore, a fix, the integration
    branch — so its generic reason would fire on every such review with
    nothing to act on; it gets a line only when ``unresolved_scope_cause``
    finds evidence the branch has a plan that fails to claim it.
    """
    code = SCOPE_CAUSE_BY_CASE.get(binding.case or "")
    if code is not None:
        # A broken binding and a bound plan without `scope:` carry the author's
        # repair in the reason; the unbound cases before any plan is read have
        # nothing to act on.
        return code, (binding.reason if binding.state != "unbound" else None)
    from . import buildplan_refs  # noqa: PLC0415 — lazy; pulls the plan readers

    cause = buildplan_refs.unresolved_scope_cause(project_dir, prawduct_dir)
    if cause is None:
        return "unbound", None
    return cause


#: The refusal ``kind`` for a declared chunk id the reviewed plan does not
#: declare. Not one of the CLI's mapped kinds, so it exits 1 (the generic
#: dispatch error): the remedy is to fix the id, not to demote the mode.
UNKNOWN_CHUNK_KIND = "unknown-chunk"

#: A `chunk` dispatch with `--chunks` omitted whose proposal names more than one
#: chunk. A `chunk` review is one chunk's review, and the plan-order rule
#: cannot tell adjacent chunks apart, so the builder chooses before anything is
#: written. Exit 8 (`api-contract.md`, Error Model).
CHUNKS_AMBIGUOUS_KIND = "chunks-ambiguous"

#: A `final` or `cumulative` dispatch with `--chunks` omitted whose proposal
#: leaves an open chunk unnamed (`plan_status.ChunkProposal.left_out`). Which
#: open chunks are built is the builder's to say, and an unnamed one stays open
#: without a word, so the dispatch asks (#1261). Exit 8, beside the kind above.
CHUNKS_UNNAMED_KIND = "chunks-unnamed"

#: The `--chunks` value accepting the proposal as it stands: nothing is declared,
#: the review names what it would have named, and only the question is skipped.
#: It promises nothing about what stays open: a range's subjects certify by span
#: whatever is named (#1082), unless :data:`NO_CHUNKS` is declared.
PROPOSED_CHUNKS = "proposed"

#: The `--chunks` value declaring that the review completes no chunk: the work it
#: covers is part of one still being built. Recorded as a declared empty set
#: (:func:`plan_status.declares_no_chunk`), which also refuses the span credit a
#: commit subject naming the chunk would give (owner ruling 2026-12-17).
NO_CHUNKS = "none"

#: A `cumulative` dispatch on a branch whose added lines `check-pr-hygiene` would
#: refuse for a credential shape: the waiver or removal belongs before the PR's
#: boundary review, not after it. Exit 9 (`api-contract.md`, Error Model).
CREDENTIAL_REFUSED = "credential-shape-refused"

#: The guard-refusal fact's `guard` for that refusal.
CREDENTIAL_GUARD = "critic-dispatch-credential-shape"


def _declared_chunks(
    project_dir: Path, plan_path: "Path | None", chunks: "list | None"
) -> "tuple[list[str] | None, dict | None]":
    """``(declared, refusal)`` for a dispatch's declared chunk set.

    ``declared`` is ``None`` when nothing was declared (the proposal stands in
    later), :data:`PROPOSED_CHUNKS` alone included, ``[]`` when no plan is bound
    (nothing can be named) or :data:`NO_CHUNKS` was given, else the ids
    as the plan prints them, deduplicated, in plan order. ``refusal`` is the
    ``unknown-chunk`` error result when an id is not one the plan declares —
    read from :func:`plan_status.chunk_states` over no facts, so the roster
    costs no git; a synthetic key (an unreadable plan ``?``, a rejected heading
    ``?L<n>``) is not a chunk id and is refused like any other unknown one.
    """
    if chunks is None:
        return None, None
    wanted = [str(c).strip() for c in chunks if str(c).strip()]
    if wanted == [PROPOSED_CHUNKS]:
        return None, None
    if plan_path is None or wanted == [NO_CHUNKS]:
        return [], None
    from . import buildplan_refs, plan_status, work_unit  # noqa: PLC0415 — lazy; pulls the plan readers

    states = plan_status.chunk_states(Path(plan_path), {"facts": []}, repo_dir=Path(project_dir))
    roster = [k for k, s in states.items() if not s.synthetic]
    by_norm = {buildplan_refs._normalize_chunk_id(k): k for k in roster}
    unknown = [c for c in wanted if buildplan_refs._normalize_chunk_id(c) not in by_norm]
    if unknown:
        unreadable = [s.reason for s in states.values() if s.synthetic and s.reason]
        why = f" ({'; '.join(unreadable)})" if unreadable else ""
        return None, {
            "status": "error",
            "kind": UNKNOWN_CHUNK_KIND,
            "reason": (
                f"chunk id(s) {', '.join(unknown)} are not chunks of "
                f"{work_unit.repo_rel(Path(plan_path), project_dir)}, which declares "
                f"{', '.join(roster) or 'none'}{why} — name a chunk the plan declares, "
                "or omit the flag and the review names the proposed set"
            ),
        }
    named = {by_norm[buildplan_refs._normalize_chunk_id(c)] for c in wanted}
    return [k for k in roster if k in named], None


def _proposed_chunks(
    project_dir: Path,
    plan_path: "Path | None",
    read_store,
    files_changed: list,
    mode_token: str,
    verify_anchor: "dict | None" = None,
    base_commit: "str | None" = None,
    head_tree: "str | None" = None,
) -> "tuple[list[str], tuple[str, ...]]":
    """:func:`_dispatch_proposal`'s chunks and notes alone."""
    proposal = _dispatch_proposal(
        project_dir, plan_path, read_store, files_changed, mode_token, verify_anchor,
        base_commit, head_tree,
    )
    return proposal.chunks, proposal.notes


def _dispatch_proposal(
    project_dir: Path,
    plan_path: "Path | None",
    read_store,
    files_changed: list,
    mode_token: str,
    verify_anchor: "dict | None" = None,
    base_commit: "str | None" = None,
    head_tree: "str | None" = None,
    head_commit: "str | None" = None,
):
    """The chunk set this dispatch proposes to name, as a
    :class:`plan_status.ChunkProposal` — its notes for the dispatch to print,
    and what named each chunk: ``files_changed`` is the interval, ending at
    ``head_tree``, ``read_store`` the dispatch's one store read. ``[]`` with no
    plan bound, or when the store cannot be read (the proposal is advice beside
    a declaration; a store that cannot be read certifies nothing).

    ``chunk``/``final``/``cumulative``: :func:`plan_status.chunk_proposal`.
    ``verify-resolutions`` resolves findings of the review it is anchored to
    (``verify_anchor``), so its proposal is THAT review's chunks — the newest
    naming fact on the anchor's chain (``critic_mode.chain_named_chunks``),
    spelled and ordered as the plan prints them, less any chunk a
    ``chunk-retracted`` fact withdrew from a fact on that chain: a retraction
    withdraws a certification, and a verify pass copying it forward would
    restore it. A verify pass naming the same set is then silent, and one
    naming a new chunk still warns. ``base_commit`` is the interval's base,
    which bounds a whole-plan mode's subject walk to the commits this review
    covers (:func:`plan_status.chunk_proposal`, ``since``)."""
    from . import plan_status  # noqa: PLC0415 — lazy; pulls the plan readers

    none = plan_status.ChunkProposal([])
    if plan_path is None:
        return none
    store = read_store()
    if store.get("status") == "error":
        return none
    if mode_token == "verify-resolutions":
        if verify_anchor is None:
            return none
        from . import buildplan_refs, critic_mode  # noqa: PLC0415 — lazy, as this module's other lib imports are

        chain = critic_mode.branch_review_chain(
            project_dir, store.get("facts") or [], verify_anchor
        )
        named = {
            buildplan_refs._normalize_chunk_id(c) for c in critic_mode.chain_named_chunks(chain)
        }
        # How the verified review named them rides along. The pass names them
        # only because that review did, and the route a `done` row prints is
        # read off the certifying fact, which is this pass once it resolves a
        # blocker. Without it a chunk the builder declared read as a proposal.
        naming = (critic_mode.chain_naming_fact(chain) or {}).get("body") or {}
        inherited_declared = (
            naming.get("chunks_declared")
            if isinstance(naming.get("chunks_declared"), bool) else None
        )
        if isinstance(naming.get("chunks_proposed"), list) and any(
            buildplan_refs._normalize_chunk_id(c) not in {
                buildplan_refs._normalize_chunk_id(p) for p in naming["chunks_proposed"]
            }
            for c in plan_status.fact_chunks(naming)
        ):
            # A chunk outside that review's own proposal was declared, whatever
            # its fact recorded (`plan_status._route`'s first rule).
            inherited_declared = True
        naming_evidence = (
            naming.get("chunks_evidence") if isinstance(naming.get("chunks_evidence"), dict) else {}
        )
        from . import plan_index  # noqa: PLC0415 — lazy, as above

        try:
            content = Path(plan_path).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return none
        _present, scope = plan_index.parse_build_plan_frontmatter_scope(content)
        chain_ids = {f.get("id") for f in chain}
        named -= {
            n for (fid, n) in plan_status.retractions(store, scope) if fid in chain_ids
        }
        roster = plan_status.chunk_states(Path(plan_path), {"facts": []}, repo_dir=Path(project_dir))
        chunks = [
            k for k, s in roster.items()
            if not s.synthetic and buildplan_refs._normalize_chunk_id(k) in named
        ]
        evidence_by_norm = {
            buildplan_refs._normalize_chunk_id(k): v for k, v in naming_evidence.items()
            if _valid_chunk_evidence(k, v)
        }
        return plan_status.ChunkProposal(
            chunks,
            evidence={
                k: dict(evidence_by_norm[buildplan_refs._normalize_chunk_id(k)])
                for k in chunks if buildplan_refs._normalize_chunk_id(k) in evidence_by_norm
            },
            # An empty set is "declared none" only when that review declared it;
            # one emptied by a retraction declares nothing.
            declared=(
                inherited_declared if chunks or plan_status.declares_no_chunk(naming) else None
            ),
        )
    return plan_status.chunk_proposal(
        Path(plan_path), store, list(files_changed), mode_token, repo_dir=Path(project_dir),
        since=base_commit if gitstate.is_object_id(base_commit) else None,
        head_tree=head_tree,  # chunk_proposal guards it: a malformed id names fewer
        head=head_commit,  # the commit this dispatch captured, never a HEAD that moved since
    )


#: The answer both exit-8 refusals offer a builder whose chunk is half built.
_NO_CHUNKS_LINE = (
    f"`--chunks {NO_CHUNKS}` if this is part of a chunk still being built: "
    "the work is reviewed and every chunk stays open"
)


def _chunks_unnamed_reason(proposal, mode_token: str, scope: "str | None") -> str:
    """The `chunks-unnamed` refusal's text: what the review would name, what it
    would leave open, and a pasteable line per answer. It offers no guess at
    which open chunks are built: nothing here knows, and a wrong name certifies
    an unbuilt chunk that is then never reviewed."""
    from . import plan_status  # noqa: PLC0415 — lazy, as in _dispatch_proposal

    names = f"names chunk(s) {', '.join(proposal.chunks)}" if proposal.chunks else "names no chunk"
    everything = [*proposal.chunks, *proposal.left_out]
    lines = [
        f"this `{mode_token}` review {names} and leaves open chunk(s) "
        f"{', '.join(proposal.left_out)} unnamed, and a chunk no review names stays open. "
        "Name the chunks whose work this review covers:",
        f"    `--chunks {','.join(everything)}` if it covers them all",
    ]
    kept = f"chunk(s) {', '.join(proposal.chunks)}" if proposal.chunks else "no chunk"
    lines.append(f"    `--chunks {PROPOSED_CHUNKS}` to name {kept} and leave the others open")
    lines.append(f"    {_NO_CHUNKS_LINE}")
    if mode_token == "cumulative":
        # A `final` reviews work not committed yet, so no subject can name it.
        form = plan_status.CHUNK_SUBJECT_FORM.replace("<scope>", scope or "<scope>")
        lines.append(f"  A commit subject reading `{form}` names its chunk without this question.")
    return "\n".join(lines)


def _chunks_ambiguous_reason(proposal) -> str:
    """The `chunks-ambiguous` refusal's text: per proposed chunk the paths that
    proposed it (three, then a count), then a re-run line per chunk and one for
    them all.

    One line per chunk, not the earliest: the refusal exists for the builder
    who built a later chunk and touched an earlier one's path in passing, and
    offering the earliest as "the chunk you built" would certify the unbuilt one
    (#1141). The builder picks the line naming the chunk they built."""
    lines = [
        f"this `chunk` review's diff proposes {len(proposal.chunks)} chunks "
        f"({', '.join(proposal.chunks)}), and a `chunk` review is one chunk's review:"
    ]
    for c in proposal.chunks:
        ev = proposal.evidence.get(c) or {}
        paths = ", ".join(f"`{p}`" for p in ev.get("paths") or []) or "(no path recorded)"
        more = f" +{ev['paths_more']} more" if ev.get("paths_more") else ""
        lines.append(f"  chunk {c}: {paths}{more}")
    lines.append("  re-run with the line naming the chunk you built:")
    for c in proposal.chunks:
        lines.append(f"    `--chunks {c}`")
    lines.append(
        f"  with `--chunks {','.join(proposal.chunks)}` if this review is all of their work"
    )
    lines.append(f"  with {_NO_CHUNKS_LINE}")
    return "\n".join(lines)


# --- The paired native review (#1130) ------------------------------------------
#
# On a development build, every boundary review, every inner `chunk` review and
# the first `verify-resolutions` review of a run of fixes also runs the host's
# native `/code-review` over the same interval (#1130, #1355, #1372). The native
# review is a second instrument the
# dispatch starts beside the reviewers. Its wrapper rates its findings against
# the Critic's (#1355), and consolidation waits for that rated list, up to a
# limit, so the round's record holds both; an item rated BLOCKING gates like a
# Critic BLOCKING finding (`merge_native`). What the host does, as
# measured rather than documented, is in
# `.prawduct/research/native-review-paired/host-facts-2026-11-12.md` of the
# prawduct repo.

#: The ``project-state.yaml`` key a repo opts out with (``false``).
NATIVE_REVIEW_PAIRING_KEY = "native_review_pairing"
#: The host skill and the level it runs at (owner ruling 2026-11-12). Always
#: passed explicitly: the host remembers the last level typed, so an omitted one
#: would run whatever the last person chose.
NATIVE_REVIEW_SKILL = "code-review"
NATIVE_REVIEW_LEVEL = "high"
#: Never passed: a flag that writes (to the tree under review or to the PR), or
#: a level the host reserves for an explicit request — ``max``, and ``ultra``,
#: the cloud review. The validator refuses a manifest carrying one.
NATIVE_REVIEW_FORBIDDEN = ("--fix", "--comment", "--post", "max", "ultra")
#: The inner reviews that can pair, on a development build. Every `chunk`
#: review does. A `verify-resolutions` review does only when the review it
#: verifies is not itself one (:func:`native_review_pairing`): the native review
#: finds real defects in a fix, and finds as many in the fix to those, so
#: pairing every fix round left the loop with no end. The owner ruled the
#: pairing a trial whose cost per round is recorded so it can be weighed.
NATIVE_REVIEW_INNER_MODES = ("chunk", "verify-resolutions")
#: Why a second or later fix round does not pair: the dispatch says it in a note.
NATIVE_REVIEW_LATER_VERIFY = (
    "this verify-resolutions round follows another verify-resolutions round, "
    "and only the first one pairs"
)


def native_review_pairing(
    prawduct_dir: Path, mode_token: str, *, version: "str | None" = None,
    verified_mode: object = None,
) -> "tuple[bool, str]":
    """Whether this dispatch pairs a native review, and why not when it does
    not. Pairs every ``cumulative`` and ``chunk`` review, and a
    ``verify-resolutions`` review that does not follow another one, on a
    development build (``version``, default the running plugin's), in a repo
    that has not set ``native_review_pairing: false``.

    ``verified_mode`` is the recorded mode of the review a
    ``verify-resolutions`` dispatch verifies, and is read for that mode only.
    A verify round whose verified review is itself a verify round is a second
    or later fix round and does not pair. The findings a paired round rated
    BLOCKING are findings of its fact, so the unpaired rounds after it still
    check their fixes.

    Only an explicit ``false`` opts out, and only a verified review known to be
    a verify round ends the pairing: it is the development build's default, so
    a misspelt value or an unreadable mode keeps the measurement running rather
    than ending it silently.
    """
    from . import core  # noqa: PLC0415 — lazy, matching this module's other lib imports

    if mode_token not in (*NATIVE_REVIEW_INNER_MODES, "cumulative"):
        return False, (
            f"only cumulative, chunk and verify-resolutions reviews pair, and this is {mode_token}"
        )
    if not core.is_dev_version(core.PRAWDUCT_VERSION if version is None else version):
        return False, "a released build never pairs"
    state, raw = core.read_scalar_yaml_key(
        Path(prawduct_dir) / "project-state.yaml", NATIVE_REVIEW_PAIRING_KEY
    )
    if state == core.YAML_SCALAR_VALUE and (raw or "").strip().lower() == "false":
        return False, f"project-state.yaml sets {NATIVE_REVIEW_PAIRING_KEY}: false"
    if mode_token == "verify-resolutions" and mode_token_of(verified_mode) == mode_token:
        return False, NATIVE_REVIEW_LATER_VERIFY
    return True, "paired"


def native_review_prompt(review_id: str, worktree: str, args: str) -> str:
    """The wrapper subagent's whole instruction, rendered once so no skill file
    composes it. The wrapper exists because the native review runs on its
    caller's model and may come back in the background: it holds the model
    fixed and stays alive until the text lands.

    It runs in a worktree of its own (#1177): the native review is forked in
    its caller's directory and checks out the commit it reads, which in the
    session's checkout detached the session's HEAD. ``prepare`` runs first and
    refuses there; the record runs in the session's checkout, where its sidecar
    is (``lib/native_review.py``). The text is written in the wrapper's OWN
    tree, at the path ``prepare`` prints, because the harness refuses an
    isolated agent's Write to the session's files; ``record`` copies it across.
    The session-side path is deliberately not named here, so it cannot be
    written to. The rated list follows the same road (#1355): ``brief`` says
    what to rate and where to write it, and ``submit`` copies it across and
    consolidates the round, which waits for it."""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    return (
        f"Native review for Critic review `{review_id}`. Project (absolute): `{worktree}`. "
        "You run in a git worktree of your own; the session's checkout "
        f"`{worktree}` is not yours, so never run git checkout, switch, reset, stash, rebase or "
        "bisect in it. First, from your own worktree, run "
        f"`{native_review.prepare_command(review_id, worktree)}`: it refuses in the session's "
        "checkout and otherwise detaches your worktree at the reviewed head. If it exits non-zero, "
        "stop, do not invoke the review, and report its output. "
        f"Invoke the Skill tool with skill `{NATIVE_REVIEW_SKILL}` and args `{args}` — exactly "
        "those, adding and changing nothing. If the result says it is running in the "
        "background, stay alive until its completion notification arrives (start a "
        "background `sleep 900`, and stop it once the notification lands). Then write the "
        "review's complete text, everything after `Result:`, verbatim, with the Write tool to "
        f"the path `prepare` printed, `.prawduct/.native-reviews/{review_id}.md` under your own "
        "worktree's root and never in the session's checkout (the harness refuses that Write "
        "from your worktree), and run "
        f"`{native_review_record_command(review_id, worktree)}`: it copies the text into the "
        "session's checkout and records it. Then rate the review's findings: run "
        f"`{native_review.brief_command(review_id, worktree)}`. Exit {native_review.BRIEF_EXIT_WAITING} "
        "means a Critic reviewer has not reported yet: run it again. Exit "
        f"{native_review.BRIEF_EXIT_CLOSED} means the round closed without the list: stop. Exit 0 prints each native finding, the Critic's items, the rule to rate by, the "
        "JSON shape and the path in your own worktree to write it to: write it there with the "
        f"Write tool, then run `{native_review.submit_command(review_id, worktree)}`. If it exits "
        "1, correct the file as its message says and run it again; if it exits "
        f"{native_review.SUBMIT_EXIT_ROUND_REFUSED}, your list is in "
        "and the round itself refused: stop. Edit nothing else and fix nothing. Report one line: "
        "the last command's output."
    )


def native_review_record_command(review_id: str, worktree: "str | None" = None) -> str:
    """The record command, naming the binary that ran this dispatch. The one on
    PATH may be another build (a framework checkout runs its own), and the record
    must be written by the code that wrote the sidecar it reads. Given the
    session's ``worktree`` it runs there (``native_review.record_command``)."""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    return native_review.record_command(review_id, worktree)



#: Who the range's unreachable commits say made them. Passed explicitly, so
#: naming a range never depends on the repo's or the user's git identity.
_NATIVE_RANGE_IDENTITY = {
    "GIT_AUTHOR_NAME": "prawduct", "GIT_AUTHOR_EMAIL": "prawduct@invalid",
    "GIT_COMMITTER_NAME": "prawduct", "GIT_COMMITTER_EMAIL": "prawduct@invalid",
}


def native_review_range(
    project_dir: Path, base_commit: "str | None", base_tree: "str | None",
    head_commit: "str | None", head_tree: "str | None", review_id: str,
) -> dict:
    """The commit range the native review reads for this interval:
    ``{"status": "ok", "base", "head", "synthetic"}`` or
    ``{"status": "error", "reason"}``.

    The native review takes a commit range, and an inner review usually reads a
    working tree no commit holds. Then both ends are named by unreachable
    commits — the base tree's (or the real base commit), and the head tree's
    parented on it — so ``git diff base...head`` is exactly the interval the
    Critic reads. They are objects only: no ref, index or file moves, and
    ``git gc`` collects them; nothing reads them after the run."""
    if base_commit and head_commit:
        return {"status": "ok", "base": base_commit, "head": head_commit, "synthetic": False}
    if not head_tree or not (base_commit or base_tree):
        return {"status": "error", "reason": "the interval has no base or head to name as a range"}
    env = {**os.environ, **_NATIVE_RANGE_IDENTITY}
    message = f"prawduct: the tree Critic review {review_id} read"

    def commit(tree: str, parent: "str | None") -> "tuple[str | None, str]":
        args = ["commit-tree", "--no-gpg-sign", "-m", message]
        if parent:
            args += ["-p", parent]
        rc, out, err = evidence.run_git(project_dir, *args, f"{tree}^{{tree}}", env=env)
        return (out, "") if rc == 0 and out else (None, err or "git commit-tree printed nothing")

    base = base_commit
    if not base:
        base, err = commit(base_tree, None)
        if base is None:
            return {"status": "error", "reason": f"the base tree could not be named: {err}"}
    head, err = commit(head_tree, base)
    if head is None:
        return {"status": "error", "reason": f"the head tree could not be named: {err}"}
    return {"status": "ok", "base": base, "head": head, "synthetic": True}


def native_review_block(
    review_id: str, worktree: str, base_commit: str,
    head_commit: str, reviewer_model: "str | None", *, mode: str = "cumulative",
    synthetic_range: bool = False,
) -> dict:
    """The manifest's ``native_review`` block: everything the coordinator
    dispatches, derived here. ``model`` is the reviewers' model (null means
    the wrapper inherits the session's, as they do), because a comparison
    between instruments on different models measures the models. ``mode`` and
    ``synthetic_range`` ride to the sidecar, so the record says what the run
    was paired with. Where the text lands is not in it: ``record`` derives the
    session-side path (``native_review.text_path``) and the prompt names only
    the wrapper's own."""
    from . import clock  # noqa: PLC0415 — lazy, matching this module's other lib imports

    args = f"{NATIVE_REVIEW_LEVEL} {base_commit}...{head_commit}"
    return {
        "skill": NATIVE_REVIEW_SKILL,
        "level": NATIVE_REVIEW_LEVEL,
        "mode": mode,
        "synthetic_range": synthetic_range,
        "args": args,
        "model": reviewer_model,
        "prompt": native_review_prompt(review_id, worktree, args),
        # The plugin's clock, which stamps the ledger event this rides to: the interval
        # between the two is the native review's measured duration.
        "dispatched_at": clock.now_iso(),
    }


def native_review_line(manifest: dict) -> "str | None":
    """The dispatch line ``critic-begin`` prints when the manifest pairs a native
    review, or ``None``. The fork acts on it in the same message as the reviewers;
    nothing about the pairing is the fork's to decide."""
    native = manifest.get("native_review")
    if not native:
        return None
    model = (
        f"model `{native['model']}`" if native.get("model")
        else "no `model` (it inherits yours, as the reviewers do)"
    )
    return (
        "native review paired (#1130) — in the same message as the reviewers (or, "
        "single-pass, before you start reviewing), dispatch ONE general-purpose Agent, "
        'in the background, with `isolation: "worktree"` (it must never run in this '
        f"checkout), with {model} and the manifest's `native_review.prompt` "
        "verbatim. Do not read its result or mention it in your review. Once every reviewer "
        "has reported, the round waits for its rated list, for at most "
        f"{native_review_wait_minutes()} minutes, and its `submit` consolidates the round. "
        "If `critic-consolidate` says the round is waiting, wait for this agent's completion "
        "notice, then run `critic-consolidate` once more and relay what it says: the round's "
        "NEXT-ACTION, a refusal, or, when the agent's `submit` already closed the round, that "
        "nothing is pending, in which case relay the `next_action` in "
        "`.prawduct/.critic-findings.json`. If it still says the round is waiting, the agent ended "
        f"without its list: run `critic-consolidate {WITHOUT_NATIVE_FLAG}`, which closes the round "
        "now and records the native list as not read."
    )


#: The ``critic-consolidate`` flag that closes a paired round without waiting
#: for its native rated list.
WITHOUT_NATIVE_FLAG = "--without-native"


def native_review_wait_minutes() -> int:
    """The native wait in whole minutes, for the dispatch line."""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    return max(1, round(native_review.NATIVE_WAIT_SECONDS / 60))


def _validate_native_review(block) -> "tuple[bool, str]":
    if not isinstance(block, dict):
        return False, "'native_review' must be an object or absent"
    for key in ("skill", "level", "args", "prompt", "dispatched_at"):
        if not _nonempty_str(block.get(key)):
            return False, f"'native_review.{key}' must be a non-empty string"
    if block.get("model") is not None and not _nonempty_str(block.get("model")):
        return False, "'native_review.model' must be a non-empty string or null"
    if block.get("mode", "cumulative") not in ("cumulative", *NATIVE_REVIEW_INNER_MODES):
        return False, "'native_review.mode' must be a mode that pairs"
    if not isinstance(block.get("synthetic_range", False), bool):
        return False, "'native_review.synthetic_range' must be a boolean"
    tokens = block["args"].split()
    if tokens[0] != block["level"]:
        return False, "'native_review.args' must open with its level, explicitly"
    forbidden = sorted(set(tokens) & set(NATIVE_REVIEW_FORBIDDEN))
    if forbidden:
        return False, f"'native_review.args' carries a forbidden argument: {', '.join(forbidden)}"
    return True, ""


def _read_sort_for_dispatch(
    project_dir: Path, head_tree: str, read: dict
) -> "tuple[dict | None, str | None]":
    """A repeat cumulative's :func:`gates.read_sort`, and the note the dispatch prints.

    ``(sort, note)``: the three class lists to record and a line naming their
    counts; ``(None, None)`` on a first review, which has nothing to sort
    against; ``(None, note)`` when the sort could not be derived, so the
    dispatch says it has none.
    """
    answer = gates.read_sort(project_dir, head_tree, read=read)
    if answer["status"] == gates.READ_SORT_FIRST:
        return None, None
    if answer["status"] != gates.READ_SORT_OK:
        return None, f"no read sort for this cumulative: {answer['reason']}"
    sort = answer["sort"]
    return sort, (
        f"read sort (recorded as `{gates.READ_SORT_KEY}`): of the bundle's judgeable subject files, "
        f"{len(sort[gates.READ_NEVER])} "
        f"never read by this branch's boundary reviews, {len(sort[gates.READ_CHANGED])} "
        f"changed since rated, {len(sort[gates.READ_UNCHANGED])} unchanged since rated"
    )


def unread_outside_delta(
    project_dir: Path, frontier_tree: str, head_tree: str, sort: dict
) -> "list[str]":
    """The bundle files a bounded repeat's delta (``frontier_tree`` →
    ``head_tree``) leaves out that the sort says are still owed a read, in
    bundle order: never read (no boundary review on this branch rated the file
    on every goal: in practice, what was read before the read record existed),
    or changed since every rating that vouches for it (in practice, bytes back
    at ones a review failed with a BLOCKING finding, after a reverted fix).
    Outside the delta, nothing else would read them. A delta git cannot diff
    leaves every such file out, so the caller reads the whole bundle."""
    owed = [f for f in sort[gates.READ_NEVER] + sort[gates.READ_CHANGED]]
    delta = evidence.tree_diff(project_dir, frontier_tree, head_tree)
    if delta is None:
        return owed
    inside = set(delta)
    return [f for f in owed if f not in inside]


def carries_anything(sort: "dict | None") -> bool:
    """Whether a base-moved repeat with this sort would read anything differently
    if it carried (:func:`gates.carry_verdict`): some file to carry or to read
    for BLOCKING only, and some judgeable file left to rate. With no sort the
    carry is still asked, so its decline names the missing sort. With every
    judgeable file unchanged the subject would rate nothing, and answering that
    is the refusal a cumulative never gives; the whole bundle is read instead,
    as for a HEAD already reviewed."""
    if sort is None:
        return True
    narrowed = sort[gates.READ_CHANGED] or sort[gates.READ_UNCHANGED]
    rated = sort[gates.READ_NEVER] or sort[gates.READ_CHANGED]
    return bool(narrowed and rated)


def narrowed_subject(
    prawduct_dir: Path, subject: "list[str]", sort: dict
) -> "tuple[list[str], list[str]]":
    """A bounded repeat's ``(files_blocking_only, files_shape_reopened)``.

    BLOCKING-only is every judgeable subject file :func:`gates.read_sort` does
    not name as never read: one a boundary review on this branch rated on every
    goal and that has changed since; one the delta brought back to bytes a
    review rated; and one the bundle no longer holds (deleted, or back at the
    base), where what a change can still break is a test or a requirement it
    took with it. A never-read file, and a subject file that is not judgeable,
    keep the full read.

    Reopened is the BLOCKING-only files that are themselves a structural
    signal: on a declared risk surface, or a dependency manifest
    (:func:`compliance.is_dependency_file`). A risk declaration that does not
    parse reopens every one: a signal nobody can read is not known not to fire.
    """
    from . import compliance, risk  # noqa: PLC0415 — lazy; keeps the import graph flat

    never = set(sort[gates.READ_NEVER])
    blocking_only = [f for f in coverage_algebra.judgeable_files(subject) if f not in never]
    if not blocking_only:
        return [], []
    surfaces, source = risk.resolve_surfaces(prawduct_dir)
    if source == risk.SOURCE_UNPARSEABLE:
        on_surface = set(blocking_only)
    else:
        on_surface = {path for path, _surface in risk.surface_matches(blocking_only, surfaces)}
    reopened = [f for f in blocking_only if f in on_surface or compliance.is_dependency_file(f)]
    return blocking_only, reopened


def narrowed_dispatch_line(
    subject: "list[str]", blocking_only: "list[str]", reopened: "list[str]", context: "list[str]"
) -> str:
    """What a narrowed repeat, bounded or carried, reads, in the builder's words:
    the files read in full, those read for BLOCKING only (and which of them
    reopen the shape goals), how many are not rated, and how to buy the whole
    re-read."""
    full = [f for f in subject if f not in set(blocking_only)]

    def _names(paths: "list[str]") -> str:
        return ", ".join(paths) if paths else "none"

    line = (
        f"this cumulative reads {len(full)} file(s) in full, never read by a boundary review "
        f"on this branch or not judgeable ({_names(full)}); {len(blocking_only)} for BLOCKING "
        f"only, read before and changed since ({_names(blocking_only)})"
    )
    if reopened:
        line += f", the shape goals reopened for BLOCKING only on {_names(reopened)}"
    return line + (
        f"; and rates none of the other {len(context)} bundle file(s), already read. "
        "`/prawduct:critic cumulative full` re-reads everything"
    )


def begin_review(
    project_dir: Path,
    mode_token: str,
    chosen_by: str | None = None,
    scope: str | None = None,
    tier: str | None = None,
    force: bool = False,
    chunks: "list[str] | None" = None,
    session_model: str | None = None,
    span_request: "str | None" = None,
) -> dict:
    """Derive and write the dispatch manifest for one review. All code.

    **Which model the reviewer runs on.** ``session_model`` is the model the
    dispatcher says it runs as; the manifest's ``reviewer_model`` is
    :func:`model_tier.reviewer_model_for` of it — ``None`` (no override; the
    reviewer inherits the session's model) or the ceiling alias. Without one the
    cap applies and a note says so. ``tier`` never moves it.

    **Which chunks the review names (ST8, #1051).** ``chunks`` is the declared
    set. The code-derived proposal,
    ``chunks_proposed``, is :func:`plan_status.chunk_proposal` over this
    dispatch interval's ``files_changed`` (``chunk`` mode: the open chunks whose
    Deliverables it touches, a path joining only while every earlier open chunk
    is in; ``final``/``cumulative``: those and the open chunks a scoped commit
    subject in the interval names — a mode sets depth, never reach;
    ``verify-resolutions``: the chunks the review it verifies names, inherited
    along that review's chain). The proposal's own notes — why it named fewer
    than a reader might expect — join ``notes``. With nothing declared, the
    declared set IS the proposal — except in ``chunk`` mode when it names more
    than one chunk: that dispatch is refused (``{"status": "error", "kind":
    "chunks-ambiguous"}``, or ``"chunks-unnamed"`` in a whole-plan mode, exit 8) before anything is written, with one
    ``guard-refusal`` fact recorded. ``chunks_declared`` and
    ``chunks_evidence`` ride the manifest beside the two lists: whether a set
    was declared, and what named each proposed chunk. A declared id the reviewed plan does not declare is refused
    (``{"status": "error", "kind": "unknown-chunk"}``, exit 1 through the CLI's
    error path) before the tree is captured; a declared set that leaves the
    proposal is recorded as declared, with a ``WARNING:`` note, so the edit is
    on the record and never silent. Both lists ride the manifest in plan order
    (ids as the plan prints them). No plan to grade (an unbound checkout):
    ``chunks == []``, ``chunks_proposed == []``, and a declared set is noted
    as dropped.

    Returns ``{"status": "ok", "id", "roster", "path", "notes": [...],
    "cleared_leftovers": bool, "manifest": {...}}`` or ``{"status": "error",
    "reason", "kind"?}`` where ``kind`` ``scope-widened`` or
    :data:`NEW_CHUNK_KIND` tells the CLI to exit 2 (the skill's
    demote-to-a-full-review signal), or ``{"status":
    "no-review-needed", "reason", "free_files", "open_warnings"?}`` when the
    interval holds no judgeable file and no blocker this mode could resolve — the
    CLI exits 3. ``open_warnings`` (a ``verify-resolutions`` refusal whose anchor
    has warnings) names them with the disposition that records a free fix.
    That is a NO-OP, not a failure: the coverage gate already composes such an
    interval as a free edge, so the review would record a fact nothing needs.
    A ``verify-resolutions`` anchored to an unchanged tree with nothing
    outstanding takes the same answer, for the same reason.

    ``{"status": "budget-exhausted", ...}`` — the CLI exits 4 — when this
    BODY OF WORK has already bought its declared full-round budget, past the
    rounds its plan's cadence buys (:func:`_cadence_round_ids`). The unit is
    the build-plan scope, else the branch's own unplanned rounds: see
    :func:`_round_budget_verdict` for what bounds the count when lineage cannot. The
    outstanding non-blocking findings are auto-accepted and a census is rendered
    with the refusal; BLOCKING is untouched and still blocks, and
    ``verify-resolutions`` is never refused by the round budget, so the loop
    can end but the gate can never be opened by ending it.
    ``force=True`` dispatches anyway.

    ``{"status": CREDENTIAL_REFUSED, "findings"}`` — the CLI exits 9 — when
    ``mode_token == "cumulative"`` and the branch adds a line `check-pr-hygiene`
    would refuse the PR for (``findings`` are its ``path:line: shape`` items).
    Checked after the in-flight and evidence guards, before anything is derived;
    one ``guard-refusal`` fact is appended. ``force=True`` dispatches anyway,
    with a note naming the lines; an unreadable span dispatches with a note.

    ``{"status": "precondition-failed", "reason"}`` — the CLI exits 7 — when
    ``mode_token == "verify-resolutions"`` and saved test evidence exists but
    is not current (:func:`_stale_test_evidence`; ``reason`` is
    ``gates.tests_are_current``'s, verbatim). Checked right after the in-flight
    guard, so nothing is derived, written or marked; one ``guard-refusal``
    fact is appended. Distinct from ``no-review-needed``: there is something
    to review, which a reviewer would only report the suite stale on. The
    refusal carries ``remedy`` (``gates.suite_remedy``'s: wait for a run in
    progress, else run the suite), then the same mode again; ``force=True`` dispatches
    anyway. Absent evidence does not refuse. A refusal also carries ``anchor`` (the tree
    it graded, in words) and ``excluded_wip`` (judgeable uncommitted files that
    tree does not contain) — without them "no judgeable file" is true of the
    interval and silent about the repo, which reads as "nothing to do" when it
    means "your work is not in the interval I chose".

    Every ``verify-resolutions`` demotion carries ``fallback_mode`` — the
    full-review mode that covers the work (:func:`covering_fallback_mode`),
    named in ``reason`` so the re-dispatch does not have to guess it: a
    ``scope-widened`` or :data:`NEW_CHUNK_KIND` result (exit 2), and an
    ``anchor-unusable`` one (exit 1)
    when the prior anchor is missing, records no ``head_tree``, or cannot be
    diffed. ``store-unusable`` (exit 6) names no mode, because no review
    repairs a store.

    Per-mode interval (design D8, chunk-03 refinements):

    - ``chunk``/``final`` — base = ``HEAD``, or the covered frontier behind it
      when commits since that are unreviewed (``gates.covered_frontier``), or
      the merge-base when no reviewed state sits behind HEAD and the tree is
      clean (:func:`working_tree_interval_base` owns the choice; an extended
      base is recorded as ``base_extended_from``); head = the captured working
      tree (D3 temp-index capture; non-mutating).
    - ``cumulative`` — head = ``HEAD`` (the committed bundle; a dirty working
      tree is noted, not reviewed). base = the last boundary review's tree when
      :func:`gates.boundary_frontier` finds one (``span: bounded``), else
      merge-base(resolve-base, HEAD) (``span: full``, with ``span_reason``). A
      bounded review rates the delta and reads the rest of the bundle as
      oracle; record-lint and the chunk proposal grade the whole bundle either
      way. ``--chosen-by`` equal to ``critic_mode.FULL_SPAN_RATIONALE`` (the
      ``full`` token) asks for the whole bundle. A repeat whose base moved stays
      ``full`` and, when :func:`gates.carry_verdict` allows it, is carried
      (``span_reason`` :data:`gates.SPAN_FULL_CARRIED`): the files
      :func:`gates.read_sort` calls unchanged leave ``files_reviewed`` for
      ``files_carried`` and ride as ``files_context``.
    - ``cumulative`` with ``span_request == "release"`` (``critic-begin --span
      release``, the release batch review, #1232; a ``cumulative`` asked with no
      span derives it where ``boundary_coverage.integration_base_tip`` holds and
      ``review_lane.release_policy`` is ``per_release``) — on the integration base's
      own checkout at its tip, with a clean tree: base = the release anchor
      (``boundary_coverage.release_anchor``), or the first parent of the oldest
      owed entry when one sits at or before it, head = ``HEAD`` (``span: release``,
      ``span_reason`` naming the anchor). ``files_reviewed`` is the subject: the
      changed files of every release entry no boundary review covered that still
      differ at HEAD from that start or from the release anchor
      (``boundary_coverage.release_subject``; one that differs only from the
      anchor is rated against it, and a note says so); the rest of
      the span rides as ``files_context``. Never an edge
      (``coverage_algebra.review_edges``); the release check credits it through
      ``coverage_algebra.batch_review_covers``. Refused before any manifest is
      written, ``{"status": "error", "kind": "release-<code>"}`` (exit 1), off the
      base or behind/ahead of its tip (``off-base``), on a dirty tree
      (``dirty-tree``), with no release anchor (``no-anchor``), when the
      classification cannot be read (``unevaluable``), or when the entries owed a
      read change nothing that still differs from the start or the anchor (``no-subject``);
      ``no-review-needed`` (exit 3) when every entry is already covered. ``force``
      overrides none of these: a release review with no subject would rate nothing.
    - ``verify-resolutions`` — base = the prior review FACT's ``head_tree``;
      head is **intent-aware**, because this mode serves two gate targets that
      diverge once the tree is dirty. When content was committed that the prior
      review never saw, head = committed HEAD (the PR gate's target) and any
      uncommitted work is noted-and-excluded; otherwise head = the captured
      working tree (the Stop-hook gate's target), which is what makes a
      fix-in-progress verify sound and dissolves the v2 "commit first, then
      verify" rule. The reasoning, and the two readings of tree inequality that
      decide it, are at the branch itself.

    ``files_changed`` is uniformly ``git diff --name-only <base_tree>
    <head_tree>``, so the recorded snapshot and the D6 edge-validity check
    agree by construction.
    """
    verbose = MODE_TOKEN_TO_VERBOSE.get(mode_token)
    if verbose is None:
        return {
            "status": "error",
            "reason": (
                f"unknown mode token {mode_token!r} — expected one of "
                f"{sorted(MODE_TOKEN_TO_VERBOSE)}"
            ),
        }
    if span_request is not None and (span_request != SPAN_RELEASE or mode_token != "cumulative"):
        return {
            "status": "error",
            "kind": "span-unsupported",
            "reason": (
                f"--span {span_request!r} with mode {mode_token!r}: the only span a dispatch "
                f"may ask for is `{SPAN_RELEASE}`, with mode `cumulative` (the release batch review)"
            ),
        }
    # Derived, never chosen: a plain `cumulative` on the integration base's own
    # checkout at its tip IS the release batch review. There merge-base…HEAD is
    # empty, so a plain one reviews nothing (an empty diff, or no review needed
    # when the last review covers HEAD) while the release check still holds the
    # release; no model has to know to pass `--span release` for the remedy that
    # check names to reach it. The base-tip test is boundary_coverage's, the one
    # the release subject refuses off, so the two cannot disagree about where
    # the release review runs. Only where the release check reads one: under
    # `per_release` (the release check's own policy reader), or under `per_pr`
    # while it holds a fix tail deferred under `per_release`
    # (`boundary_coverage.held_tails`). Elsewhere under `per_pr` no gate reads a
    # release batch review, so a derived one would be a refusal or a full review
    # nothing uses, and the plain `cumulative` answers as it always did.
    from . import boundary_coverage, review_lane  # noqa: PLC0415 — lazy; they import gates and the release readers

    span_derived = (
        mode_token == "cumulative" and span_request is None
        and boundary_coverage.integration_base_tip(project_dir).at_tip
        and (review_lane.release_policy(project_dir).per_release
             or bool(boundary_coverage.held_tails(boundary_coverage.classify_pending(project_dir))))
    )
    if span_derived:
        span_request = SPAN_RELEASE
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)

    # IN-FLIGHT GUARD — refuse rather than displace a review that is still live.
    # First, because everything below derives state that a refusal would waste,
    # and because the mutation this protects (`_archive_leftovers` + the manifest
    # overwrite, further down) is the single most destructive act against another
    # review. `active_dispatch_refusal` carries the full failure story.
    #
    # Two independent conditions, and the second is the one the observed
    # incidents needed:
    #
    #   (a) a live critic-active marker — reviewers are plausibly still running.
    #   (b) a COMPLETE roster on disk, at ANY age — finished work. Age tells you
    #       whether more reviewers are coming; it says nothing about whether
    #       already-written findings are worth keeping. The review destroyed in
    #       the 2026-08-05 report had all three partials written and was swept a
    #       minute later; a purely time-based guard would still have swept it had
    #       the dispatching agent waited the window out first.
    #
    # Keyed on the MARKER, not on the manifest's age, and that is load-bearing:
    # the standing contract (`test_begin_clears_leftover_partials`) is that an
    # orphaned partial from a waived or stale-failed review IS swept, and that
    # test writes its leftovers fresh — so file age cannot tell orphaned from
    # live, while the marker can. It is also why `_INFLIGHT_GRACE_MINUTES` is NOT
    # reused here despite #171 asking for it: that constant grades per-role
    # `.started` ages on the consolidate side, and the marker already carries its
    # own documented TTL for precisely this question. Reusing the number while
    # changing the signal would CREATE the second notion of "live" rather than
    # avoid it.
    # Refusing a dispatch is not the moment to decide a crashed review is over:
    # the Stop hook's abandoned-review branch is gated on `marker_present` and is
    # what prints the manual-recovery remedy, so a read that deleted on the way
    # past would strip that advice out of the subsystem at the first refused
    # dispatch past the TTL. `review_active` only asks; removal has one home
    # (`critic_marker.boundary_sweep`) and the explicit end/discard acts.
    active, age_s = critic_marker.review_active(prawduct_dir)
    roster_state, _missing = pending_state(prawduct_dir)
    if active or roster_state == "complete":
        return {
            "status": "error",
            "kind": "review-in-flight",
            "reason": active_dispatch_refusal(prawduct_dir, age_s, active),
        }

    # Before anything below lists what is uncommitted, the evidence check
    # included: a paired native review runs in an agent worktree inside this
    # checkout, on disk until after consolidation.
    unignored = gitstate.ignore_agent_worktrees(project_dir)

    # STALE-EVIDENCE PRECONDITION (#724) — verify-resolutions only, and BEFORE
    # anything is derived: no scope, no tree capture, no anchor read, no
    # manifest, no marker. That mode rates new findings from the inner BLOCKING
    # set only, so a stale or red suite the reviewer would report (SKILL.md step
    # 5) costs a whole round to learn what `test-status` knows for free. The
    # verdict is `gates.tests_are_current`, the one `test-status` prints — no
    # second notion of stale is written here. `chunk`/`final`/`cumulative`
    # review code whose value does not hang on the suite, and are untouched.
    if mode_token == "verify-resolutions" and not force:
        stale = _stale_test_evidence(project_dir)
        # A fix round whose narrow runs on this tree reran green what the branch's
        # last whole run failed and every test file changed since lets the verify
        # pass through (design L6, owner-ruled F2): the whole suite stays owed at
        # the PR, where it runs once. The refusal names what the round still lacks.
        fix_round = gates.fix_round_clearance(project_dir) if stale is not None else None
        narrow_fact = ", ".join(fix_round.facts) if fix_round is not None and fix_round.cleared else None
        if stale is not None and narrow_fact is None:
            # What to do about it, and the slug, come from one owner
            # (`gates.suite_remedy`): a run in progress is told to wait, never
            # to start a second suite on top of the first (#1178 R-4).
            step = gates.suite_remedy(project_dir)
            # `reason` is the sink's slug from a closed set (what `stats`
            # groups on); the verdict's prose rides as `verdict`, never there.
            _record_guard_refusal(
                project_dir, "critic-dispatch-stale-evidence",
                {"mode": mode_token, "verdict": stale,
                 "branch": gitstate.current_branch(project_dir)},
                reason=step.state,
            )
            return {
                "status": "precondition-failed", "reason": stale, "remedy": step.remedy,
                "fix_round": fix_round.why if fix_round is not None else None,
                "fix_round_route": fix_round is not None and fix_round.route,
            }

    # CREDENTIAL GUARD — `cumulative` only, before anything is derived. It is the
    # review `/prawduct:pr create` composes, and `check-pr-hygiene` refuses the
    # PR on a credential-shaped line the branch adds. Met there, AFTER this
    # review, the waiver or removal moves HEAD and buys another round; met here,
    # it lands before the round is spent. The check is the PR gate's own, over
    # the same span (merge-base…HEAD, committed lines — this mode's head), so it
    # refuses only what the PR would. A diff it cannot read dispatches with a
    # note: the PR gate still fails closed on it.
    credential_notes: list[str] = []
    # Not a release batch review: it reads the integration base itself, where
    # merge-base…HEAD is empty, and no PR follows it.
    if mode_token == "cumulative" and span_request is None:
        from . import pr_gate  # noqa: PLC0415 — lazy; only this mode reads it

        found, unchecked = pr_gate.branch_credential_shapes(project_dir)
        if found and force:
            # `--force` overrides every pre-dispatch refusal at once, so one
            # forced past the round budget must not lose this one silently.
            credential_notes.append(
                f"dispatched with --force past {len(found)} credential-shaped line(s) "
                "`check-pr-hygiene` will refuse the PR for: "
                + ", ".join(found)
            )
        elif found:
            _record_guard_refusal(
                project_dir, CREDENTIAL_GUARD,
                {"mode": mode_token, "lines": len(found),
                 "branch": gitstate.current_branch(project_dir)},
                reason="credential-shape",
            )
            return {"status": CREDENTIAL_REFUSED, "findings": found}
        if unchecked:
            credential_notes.append(
                "the credential check `check-pr-hygiene` runs could not read this "
                f"branch's lines ({unchecked}); the PR gate will still refuse on that"
            )

    # Which unit this review is OF: the dispatch's explicit override, else the
    # checkout's work-unit binding — computed in code (`work_unit.resolve`), the
    # one answer every gate and record shares, rather than read off a pointer by
    # the dispatching agent, which is where misattribution entered. `chosen_by`
    # is the binding's own route, so the record says which one answered; an
    # unbound or broken checkout records no scope and says so, and never borrows
    # another unit's.
    from . import buildplan_refs, work_unit  # noqa: PLC0415 — lazy; pulls the plan readers

    scope = (scope or "").strip() or None
    scope_chosen_by = "explicit-args" if scope else None
    scope_unresolved_cause: "str | None" = None
    scope_reason: "str | None" = None
    notes_scope: list[str] = []
    # The plan this review's chunks belong to: the scope's when the dispatch
    # named one, the binding's otherwise.
    graded_plan: "Path | None" = None
    if scope is not None:
        graded_plan = buildplan_refs.resolve_reviewed_plan(project_dir, prawduct_dir, scope).path
    else:
        binding = work_unit.resolve(project_dir)
        graded_plan = binding.plan_path
        scope = binding.scope
        scope_chosen_by = binding.chosen_by
        if scope is None:
            # A short code, so how often each cause fires can be counted from
            # the store afterwards, and the binding's sentence beside it.
            scope_unresolved_cause, sentence = _unresolved_scope_cause(
                project_dir, prawduct_dir, binding
            )
            scope_reason = binding.reason
            # Say WHY, and what edit fixes it. Advice: it rides `notes` and
            # changes nothing about the dispatch.
            if sentence:
                notes_scope.append(
                    "this review resolved no build-plan scope, so it records none and "
                    "no plan's chunk can be certified by it (the round budget counts "
                    f"it as this branch's unplanned work): {sentence}"
                )

    # The chunks this review names: validated against the graded plan BEFORE
    # anything is captured, so a typo'd id costs no tree capture. `None` means
    # "nothing declared" — the proposal, computed once the interval is known,
    # stands in for it below.
    declared_chunks, chunk_refusal = _declared_chunks(project_dir, graded_plan, chunks)
    if chunk_refusal is not None:
        return chunk_refusal
    if graded_plan is None and chunks and chunks != [NO_CHUNKS]:
        notes_scope.append(
            f"no build plan resolves for this review, so the declared chunk(s) {', '.join(map(str, chunks))} "
            "name nothing and the review records `chunks: []`"
        )
    # The first chunk named, for the readers keyed on one: the chunk's
    # declared `Type:`, the review budget, and the `guard-refusal` bodies below.
    chunk = declared_chunks[0] if declared_chunks else None

    if unignored is not None:
        notes_scope.append(
            f"an agent worktree under .claude/worktrees/ may read as a change to this tree: {unignored}"
        )

    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return {
            "status": "error",
            "reason": f"tree capture failed: {capture.get('reason', 'unknown')}",
        }
    dispatch_commit = capture.get("head_commit")
    if not dispatch_commit:
        return {
            "status": "error",
            "reason": "no HEAD commit — nothing to anchor a review to "
            "(commit an initial state first)",
        }

    notes: list[str] = list(notes_scope) + credential_notes
    if span_derived:
        notes.append(RELEASE_SPAN_DERIVED_NOTE)
    # Judgeable work the chosen interval EXCLUDES, and the tree it chose, both
    # carried structurally so a REFUSAL can name them. A committed-tree anchor
    # over a dirty working tree grades a tree the builder's files are not in;
    # the free-interval refusal below then says "no judgeable file in a..b",
    # which is true of the interval and says nothing about the repo. Prose in a
    # `notes` entry could not fix that, because the refusal path returns before
    # `notes` reaches any channel.
    excluded_wip: "list[str] | None" = []
    head_anchor = "the working tree"
    # The dirty-tree note is held APART from `notes` because its two delivery
    # paths want different things from it. On a dispatch it is the only carrier
    # of the exclusion and rides `notes` to stderr. On a refusal the stdout block
    # names the same files already, and forwarding it there prints one fact twice
    # in one invocation — which is what "printed LAST, deliberately" was quietly
    # not true of.
    dirty_note: "str | None" = None
    # A plan whose chunks no reader can see, said HERE rather than at release.
    # Advisory by construction — it rides `notes`, changes no exit code and
    # blocks no dispatch — because the review is still worth running.
    notes.extend(buildplan_refs.unreadable_plan_gaps(prawduct_dir, graded_plan))
    base_reviewed = None
    files_reviewed: list[str] | None = None
    prior_oracle: list[str] = []
    # BLOCKING findings a THIS-mode review could still resolve. Only
    # verify-resolutions records resolution facts for an EARLIER review's
    # findings (a review's own inherited-baseline waivers are written when it
    # consolidates), so it is the only mode that can carry a nonzero value; for
    # every other mode there is nothing outstanding that running it would clear.
    # Read by the free-interval refusal below, where it is the conjunct that
    # keeps the gate from deadlocking. Blockers only, and only those the gate
    # still counts (owner ruling 2026-11-23, decision 6 of
    # documentation/issues/1222-1223-design.md): the gate counts no warning, so
    # a warning cannot wedge it, and a warning fixed over a free interval is
    # recorded with `prawduct-hook disposition <review-id> <fid> --fixed
    # <path>[,<path>...]` without a round (the refusal names them, below).
    pending_blocking = 0
    # The anchor's warnings, named by the free-interval refusal so a builder who
    # fixed them in records is told how to record that rather than "Nothing to do".
    prior_warnings: "list[str]" = []
    # The blockers the gate still counts at a `verify-resolutions` dispatch's
    # anchor tree, composed once (#334): they count as actionable below, and the
    # roll-call the reviewer reads names them. `None` for every other mode, and
    # when the composition is unavailable — the anchor alone, as before, with
    # `verify_prior_id` naming that anchor so both readers mean one review.
    counted_blockers: "list[dict] | None" = None
    verify_prior_id: "str | None" = None

    base_extended_from: "str | None" = None
    # A `cumulative`'s span (bounded-cumulative design): `bounded` reviews the
    # delta since the last boundary review (`gates.boundary_frontier`), `full`
    # the whole bundle. `span_reason` is the decline code when full. The bundle
    # interval is kept beside the review's own, because the machine relays —
    # record-lint and the chunk proposal — grade the bundle whatever the span,
    # and the bundle's other files ride to the reviewer as oracle. Every other
    # mode leaves these unset and its manifest carries no span.
    span: "str | None" = None
    bounded_from: "str | None" = None
    span_reason: "str | None" = None
    bundle_base_commit: "str | None" = None
    bundle_base_tree: "str | None" = None
    # A repeat cumulative's bundle files sorted by what this branch's boundary
    # reviews rated (`gates.read_sort`). On a bounded span it decides the rigor
    # per subject file (`narrowed_subject`); on a full one it is recorded only.
    sorted_reads: "dict | None" = None
    # Where a `chunk`/`final` interval started, read at the empty-interval check
    # below: an empty interval whose start is HEAD_COVERED is "the last review
    # already covers HEAD", which is not the same answer as "committed work sits
    # outside this interval".
    interval_origin: "str | None" = None
    # ONE read of the store for the verify-resolutions anchor lookup and the
    # prior-dispositions block. The store is shared by every worktree of the
    # clone, so two reads are two MOMENTS: a sibling's `critic-consolidate`
    # landing between them would let this dispatch anchor to a fact its
    # dispositions block was not built from. LAZY, so a dispatch that reaches
    # neither reader pays no parse.
    _store_slot: "list[dict]" = []
    # The review a `verify-resolutions` pass is anchored to — its recorded
    # chunks are that mode's proposal (ST8), inherited along its chain.
    verify_anchor: "dict | None" = None
    # A release batch review's subject: the changed files of the release entries
    # no boundary review covered, still differing at HEAD from the span's start
    # or from the release anchor (`boundary_coverage.release_subject`), in its
    # order. `None` for every other dispatch.
    release_files: "list[str] | None" = None

    def read_store() -> dict:
        if not _store_slot:
            _store_slot.append(evidence.read_facts(project_dir))
        return _store_slot[0]

    if mode_token in ("chunk", "final"):
        head_tree = capture["tree"]
        head_commit = dispatch_commit if capture["clean"] else None
        # Start at the covered frontier when commits since it are unreviewed —
        # typically a non-blocking fix, or a chunk committed before its review.
        # One review then covers them with the new work, instead of the commit
        # buying a `verify-resolutions` or `cumulative` round of its own; and
        # the edge it records composes, so no gap is left for a `cumulative` to
        # close later. With no reviewed state behind HEAD and nothing judgeable
        # uncommitted, the start is the merge-base instead
        # (`working_tree_interval_base` owns both, and says why the second is
        # bounded that way).
        frontier_why: list[str] = []
        start = working_tree_interval_base(
            project_dir, dispatch_commit, capture["head_tree"], frontier_why
        )
        base_commit, base_tree = start["commit"], start["tree"]
        interval_origin = start["origin"]
        # A frontier that could not be LOOKED FOR is a different fact from one
        # that does not exist, and the difference is invisible in the interval.
        notes.extend(
            f"the review interval was not extended — {reason}" for reason in frontier_why
        )
        if start["origin"] == BASE_AT_FRONTIER:
            base_extended_from = start["tree"]
            notes.append(
                f"this {mode_token} review starts at {start['commit'][:12]}, the last "
                "reviewed state, not at HEAD: the commits since it have not been "
                "reviewed, so this one review covers them together with the "
                "uncommitted work."
            )
        elif start["origin"] == BASE_AT_MERGE_BASE:
            base_extended_from = start["tree"]
            notes.append(
                f"this {mode_token} review starts at the merge-base "
                f"{start['commit'][:12]}, not at HEAD: nothing judgeable is uncommitted and "
                f"{merge_base_start_reason(start.get('absent'))}, so the committed "
                "work is the unreviewed interval."
            )
    elif mode_token == "cumulative" and span_request == SPAN_RELEASE:
        subject = boundary_coverage.release_subject(project_dir, clean=bool(capture["clean"]))
        if subject.status == boundary_coverage.RELEASE_NO_REVIEW_NEEDED:
            recorded = _record_no_review_needed(
                project_dir,
                "critic-dispatch-release-nothing-owed",
                {"mode": mode_token, "span": SPAN_RELEASE, "base": subject.base,
                 "anchor": subject.anchor.commit if subject.anchor else None,
                 "branch": gitstate.current_branch(project_dir),
                 "dispatch_commit": dispatch_commit},
            )
            return {
                "status": "no-review-needed",
                "span": SPAN_RELEASE,
                "reason": subject.reason,
                "free_files": [],
                "anchor": "the release anchor",
                "notes": notes,
                "recorded": recorded,
            }
        if subject.status != boundary_coverage.RELEASE_OK:
            return {
                "status": "error",
                "kind": f"release-{subject.code}",
                "reason": (
                    f"{'the release batch review' if span_derived else '--span release'} "
                    f"refused ({subject.code}): {subject.reason}"
                    + (f" ({RELEASE_SPAN_DERIVED_NOTE})" if span_derived else "")
                ),
            }
        base_commit, base_tree, span_reason = subject.start
        head_commit = dispatch_commit
        head_tree = capture["head_tree"]
        base_reviewed = base_commit
        head_anchor = "committed HEAD"
        span = SPAN_RELEASE
        release_files = list(subject.files)
        notes.append(
            f"this is a release batch review of {subject.base}: it rates the "
            f"{len(subject.owed)} release entr{'y' if len(subject.owed) == 1 else 'ies'} no boundary "
            f"review covered ({', '.join(e.label for e in subject.owed)}) from "
            + (f"the release anchor {base_commit[:12]}" if base_commit == subject.anchor.commit
               else f"{base_commit[:12]}, before the release anchor {subject.anchor.commit[:12]}, "
                    "where the oldest of them starts")
            + " to HEAD, and reads the rest of the span as context"
        )
        if subject.uncreditable:
            notes.append(
                "the release check cannot credit this review for "
                f"{', '.join(e.label for e in subject.uncreditable)}: "
                "each names no commit on the base's first-parent line, so no review brackets it"
            )
    elif mode_token == "cumulative":
        from . import coverage  # noqa: PLC0415 — lazy; coverage pulls git helpers

        resolved = coverage.resolve_merge_base_tree(project_dir)
        if resolved["status"] != "ok":
            return {"status": "error", "reason": resolved["reason"]}
        base_commit = resolved["merge_base"]
        base_tree = resolved["tree"]
        head_commit = dispatch_commit
        head_tree = capture["head_tree"]  # the committed state, not the dirty tree
        base_reviewed = base_commit
        head_anchor = "committed HEAD"
        if not capture["clean"]:
            excluded_wip = _judgeable_wip(project_dir, capture)
            dirty_note = _dirty_anchor_note("cumulative", excluded_wip)
        # Bounded by default, so a repeat cumulative stops re-rating what an
        # earlier boundary review already rated. The fact over frontier → HEAD
        # composes with the frontier's own, so the PR gate's verdict is the one
        # the whole span would reach. `base_reviewed` stays the merge-base: it
        # is the bundle this review stands for, and what the next repeat's
        # frontier search compares.
        from . import critic_mode  # noqa: PLC0415 — lazy; critic_mode imports this module lazily too

        bundle_base_commit, bundle_base_tree = base_commit, base_tree
        span = SPAN_FULL
        sorted_reads, sort_note = _read_sort_for_dispatch(project_dir, head_tree, read_store())
        if (chosen_by or "").strip() == critic_mode.FULL_SPAN_RATIONALE:
            span_reason = gates.SPAN_FULL_OVERRIDE
            notes.append(
                "this cumulative reviews the whole bundle (merge-base → HEAD) because "
                "the dispatch asked for `full` — the override"
            )
        else:
            frontier = gates.boundary_frontier(project_dir, read=read_store())
            if frontier["status"] == "bounded" and sorted_reads is not None:
                # A bounded subject is the delta, so a file still owed a read
                # outside it would stay unread. The whole bundle reads it, with its
                # whole change in view; the next repeat is bounded again.
                unread = unread_outside_delta(
                    project_dir, frontier["head_tree"], head_tree, sorted_reads
                )
                if unread:
                    shown = ", ".join(unread[:5]) + (f" (+{len(unread) - 5} more)" if len(unread) > 5 else "")
                    frontier = {
                        "status": "full", "code": gates.SPAN_FULL_NEVER_READ,
                        "reason": (
                            f"{len(unread)} bundle file(s) outside the delta since boundary "
                            f"review {frontier['fact_id']} were never read by a boundary review "
                            "on this branch that recorded what it read, or are back at bytes one "
                            f"failed ({shown}), so this review reads them, with the whole bundle"
                        ),
                    }
            if frontier["status"] == "bounded":
                span, bounded_from = SPAN_BOUNDED, frontier["fact_id"]
                base_commit, base_tree = frontier["head_commit"], frontier["head_tree"]
                notes.append(
                    f"this cumulative is bounded: it rates what changed since boundary "
                    f"review {bounded_from} at {base_commit[:12]}, and reads the rest of "
                    "the bundle as oracle. Record-lint and the chunk proposal still grade "
                    "the whole bundle. `/prawduct:critic cumulative full` reviews the "
                    "whole bundle instead"
                )
            else:
                span_reason = frontier["code"]
                decline = ""
                if span_reason == gates.SPAN_FULL_BASE_MOVED and carries_anything(sorted_reads):
                    carry = gates.carry_verdict(
                        project_dir, frontier, head_tree, sorted_reads, read=read_store()
                    )
                    if carry["status"] == "carried":
                        span_reason = gates.SPAN_FULL_CARRIED
                    else:
                        decline = "; it carries nothing it read before, because " + "; and ".join(
                            carry["reasons"]
                        )
                if span_reason == gates.SPAN_FULL_CARRIED:
                    unchanged = len(sorted_reads[gates.READ_UNCHANGED])
                    notes.append(
                        "this cumulative spans the whole bundle (merge-base → HEAD), because "
                        "the base has moved since this branch's last boundary review, and "
                        + (
                            f"carries the {unchanged} file(s) this branch's boundary reviews "
                            "rated whose change is the one they read: they ride as context "
                            "and are not rated again"
                            if unchanged else
                            "carries no file, since every file its boundary reviews rated has "
                            "changed since, but reads those for BLOCKING only"
                        )
                    )
                else:
                    notes.append(
                        f"this cumulative reviews the whole bundle (merge-base → HEAD): "
                        f"{frontier['reason']}{decline}"
                    )
        if sort_note:
            notes.append(sort_note)
    else:  # verify-resolutions
        prior, reason = _prior_review_fact(project_dir, prawduct_dir, read_store())
        if prior is not None and reason:
            # A re-derived anchor (#1150): said, so a builder whose cache named
            # another branch's review knows which findings this pass verifies.
            notes.append(reason)
        if prior is None:
            if _store_unusable(read_store()) is not None:
                # Its own kind and exit (6), and no mode: a re-dispatched round
                # cannot repair a store or update a plugin.
                return {
                    "status": "error",
                    "kind": "store-unusable",
                    "reason": f"no prior review to verify: {reason}",
                }
            return _anchor_unusable(
                project_dir, capture["head_tree"], notes,
                f"no prior review to verify: {reason}",
            )
        prior_body = prior.get("body") or {}
        verify_anchor = prior
        base_tree = prior_body.get("head_tree")
        if not isinstance(base_tree, str) or not base_tree:
            return _anchor_unusable(
                project_dir, capture["head_tree"], notes,
                f"prior review fact {prior.get('id')!r} records no head_tree",
            )
        base_commit = prior_body.get("head_commit")

        # Intent-aware head anchor (CRT-7H2W). verify-resolutions serves two gate
        # targets that DIVERGE once the working tree is dirty: the PR gate
        # composes to COMMITTED HEAD, the Stop-hook gate to the WORKING tree. A
        # single working-tree anchor left the PR gate ``uncovered`` whenever a
        # committed fix carried along a stray judgeable uncommitted file. Read
        # intent from git: if the builder COMMITTED content that differs from the
        # reviewed tree (the post-cumulative-fix / PR-gate case), anchor the
        # review edge at committed HEAD so it composes to the PR gate's target
        # and note-and-exclude any WIP, exactly like the cumulative branch.
        # Otherwise (fix-in-progress in a dirty tree) keep the working-tree
        # anchor so the Stop-hook gate composes and the PR gate legitimately
        # stays pending until the fix is committed — preserving CRT-4J8W
        # dirty-tree verify.
        #
        # Intent is TREE inequality, not the commit set. The two disagree in
        # exactly the case that bites: a review of a dirty tree vouches for the
        # commit that materializes it verbatim (`review-cycle.md` says so), and
        # that vouching commit makes a commit-set diff non-empty while the trees
        # are identical. The anchor then moved to committed HEAD, the delta
        # computed EMPTY, and the refusal below announced "nothing changed since"
        # over a working tree holding unreviewed work — a message that reads as
        # "everything is reviewed" while meaning "everything I chose to look at
        # is reviewed". A commit that changes no content is not a change of
        # intent, and now nothing treats it as one.
        #
        # Tree inequality has a SECOND reading, and it is the mirror image of the
        # one above rather than another instance of it. "The committed tree
        # differs from the tree the prior review saw" is true when a commit
        # landed AFTER that review (the anchor is BEHIND — the case this branch
        # was written for), and equally true when the prior review vouched for a
        # DIRTY tree and nothing has been committed since (the anchor is AHEAD).
        # The second is not an edge case: it is the ordinary shape of a
        # `chunk`-mode review, whose fact records `head_commit: null` and a
        # `head_tree` matching no commit. Read as a committed delta it INVERTS
        # the edge — base becomes the dirty snapshot that is ahead, head the
        # committed tree that is behind — so `files_changed` describes the fix
        # being deleted, `record_lint` grades pre-fix content, and, load-bearing,
        # the resolution facts are persisted against a tree in which none of the
        # fixes exist. Resolutions lift BLOCKING findings, so that is unsound
        # rather than merely noisy.
        #
        # The discriminator was already in the prior fact and simply not read: a
        # fact carrying no `head_commit` vouched for a working tree, and if HEAD
        # still stands where that review dispatched, nothing has been committed
        # since. (The fact spells the dispatch anchor `dispatch_commit`; the
        # manifest spells the same value `commit_reviewed`.)
        prior_dispatch = prior_body.get("dispatch_commit")
        anchor_is_ahead = (
            prior_body.get("head_commit") is None
            and isinstance(prior_dispatch, str)
            and bool(prior_dispatch)
            and prior_dispatch == dispatch_commit
        )
        committed_differs = capture["head_tree"] != base_tree and not anchor_is_ahead
        if committed_differs:
            head_tree = capture["head_tree"]  # committed HEAD — the PR-gate target
            head_commit = dispatch_commit
            head_anchor = "committed HEAD"
            if not capture["clean"]:
                excluded_wip = _judgeable_wip(project_dir, capture)
                dirty_note = (
                    _dirty_anchor_note("verify-resolutions", excluded_wip)
                    + " (a committed delta exists since the prior review, so this "
                    "pass composes to the PR gate rather than the Stop-hook gate)"
                )
        else:
            head_tree = capture["tree"]  # working tree — the Stop-hook target
            head_commit = dispatch_commit if capture["clean"] else None
            if not capture["clean"]:
                # In scope here, not excluded — this anchor IS the working tree.
                # Computed all the same: whether any of the dirty files is
                # judgeable is what decides whether the PR-gate warning below
                # is worth printing.
                wip = _judgeable_wip(project_dir, capture)
                if wip is None:
                    # Unknown is not "no". The warning below asserts judgeable
                    # WIP exists, which an uncomputable diff cannot support —
                    # so say what is actually known instead of guessing either way.
                    notes.append(
                        "working tree dirty at verify-resolutions dispatch and the "
                        "uncommitted diff could NOT be computed — whether judgeable "
                        "work is in it is UNKNOWN. This fact vouches for the WORKING "
                        "tree; let the cumulative/PR gate's own verdict tell you "
                        "whether committed HEAD is covered"
                    )
                elif wip:
                    notes.append(
                        "working tree dirty with judgeable uncommitted files and no "
                        "committed delta since the prior review — this fact vouches "
                        "for the WORKING tree, but the cumulative/PR gate targets "
                        "committed HEAD, so it reads `uncovered` until you commit. "
                        # The post-fix rule's one home (#723), so this note and
                        # the gates' remedies cannot word it differently.
                        + gates.POST_FIX_COVERAGE
                    )
        delta = evidence.tree_diff(project_dir, base_tree, head_tree)
        if delta is None:
            return _anchor_unusable(
                project_dir, capture["head_tree"], notes,
                f"cannot diff prior reviewed tree {base_tree[:12]} against "
                "the current tree (rewritten history?) — anchor unreliable",
            )
        from . import coverage_algebra as _ca  # noqa: PLC0415 — lazy; import graph
        prior_files = _ca.reviewed_surface(prior_body)
        # `judgeable_files` directly, NOT through `split_subject_oracle`: that
        # function's all-prose FLOOR returns the whole list, which exists only so
        # `validate_manifest`'s non-empty `files_reviewed` is satisfiable. Counting
        # through it reinstates every prose file on exactly the interval this
        # threshold means to discount — an all-prose delta would refuse as though
        # nothing had narrowed. `critic_mode._rule_postfix_fix_fires` computes the
        # identical bound the same way; two implementations of one threshold have
        # to agree on the edge case or the bound is not one threshold.
        # BOTH sides re-narrowed here, and `prior_files` is NOT already narrow
        # enough to skip: it is what the fact vouched for (its subject set and any
        # carried files), which since the
        # eligibility classifier admits deliverables and behaviour-governing
        # prose that this cost-based threshold must not count. Dropping either
        # call inflates `prior_priced` and LOOSENS the widening bound, which
        # fails open — a re-review that should have fallen back to a full one
        # proceeds as a partial.
        #
        # Named `_priced`, not `_subject`, because that is the question these two
        # numbers answer and the old names said the opposite one — which is how a
        # reader concludes the prior-side call is a no-op and deletes it.
        # `TestWideningBoundCountsTheCostSubset` pins the arithmetic;
        # `TestWideningBoundReachesTheDispatch` enters at THIS door, because a
        # unit test over hand-built lists stays green against a call site that
        # stopped making the call.
        delta_priced = _ca.judgeable_files(delta)
        prior_priced = _ca.judgeable_files(prior_files)
        if _scope_widened(len(delta_priced), len(prior_priced)):
            fallback, why = covering_fallback_mode(
                project_dir, capture["head_tree"], committed_differs
            )
            return {
                "status": "error",
                "kind": "scope-widened",
                "fallback_mode": fallback,
                # WITH the dirty note, unlike the refusal: this return prints a
                # reason and nothing else, so there is no block to say it twice.
                "notes": notes + ([dirty_note] if dirty_note else []),
                "reason": (
                    f"scope-widened: {len(delta_priced)} coverage-priced "
                    f"file(s) changed since the prior review of "
                    f"{len(prior_priced)} — a partial re-review would mislead. "
                    f"Re-dispatch as `{fallback}`: {why}."
                ),
            }
        refusal, unchecked = _new_chunk_refusal(
            project_dir, graded_plan, prior, dispatch_commit,
            read_store().get("facts") or [], capture["head_tree"],
            declared=declared_chunks, delta=delta, graded_tree=head_tree, committed_differs=committed_differs,
        )
        if refusal is not None:
            refusal["notes"] = notes + ([dirty_note] if dirty_note else [])
            return refusal
        if unchecked:
            notes.append(unchecked)
        prior_warnings = [
            str(f.get("fid"))
            for f in (prior_body.get("findings") or [])
            if isinstance(f, dict) and str(f.get("severity", "")).lower() == "warning" and f.get("fid")
        ]
        # An EARLIER round's blocker the gate still counts is as actionable as
        # the anchor's: this pass's roll-call names it (#334), and the gate's
        # remedy routes it here. Not counting it would refuse, as "nothing to
        # verify", the one pass that can clear it. One the gate no longer counts
        # (a clean spanning review routed around it) is NOT actionable: counting
        # it would manufacture the round `no-review-needed` exists to spare.
        # The same holds for the anchor's own blockers, so they come from the
        # same count (below), anchored on the prior THIS dispatch chose.
        store_facts = read_store().get("facts") or []
        verify_prior_id = prior.get("id")
        counted_blockers = gate_counted_blockers(
            project_dir, store_facts, base_tree, read=read_store()
        )
        # One counter for both exits below: the blockers the gate still counts at
        # the anchor's tree, the anchor's own included (`carried_blocking` with no
        # review of its own to exclude), or the anchor's unresolved blockers when
        # that composition is unavailable. Not the anchor's raw count, which still
        # holds a blocker since waived or resolved and so dispatched a round the
        # gate no longer needs. A judgeable fix is reviewed whatever this says,
        # because the free-interval refusal also requires no judgeable file.
        actionable = len(
            carried_blocking(
                store_facts, base_tree, None, counted_blockers, anchor_id=verify_prior_id
            )
        )
        pending_blocking = actionable
        if not delta and not actionable:
            # Name the tree that was compared. Under the tree-inequality anchor
            # above, an empty delta means the working tree AND committed HEAD
            # both hold exactly the reviewed content — so this really is
            # "nothing changed". The message says which tree it read anyway,
            # because the previous wording was true of the anchor and false of
            # the repo, and nothing in it let a builder tell the difference.
            #
            # NO REVIEW NEEDED, not an error — and the distinction costs a round
            # when it is got wrong. Semantically this is the same answer as the
            # free-interval refusal below: nothing here needs a review. It sat
            # above that path and fell out as a bare error, so it surfaced as
            # exit 1 — and `SKILL.md`'s exit table routes a 1 on
            # `verify-resolutions` to a demotion,
            # which here means spending a full `cumulative` on a bundle the gate
            # already reports satisfied. That is a review round manufactured by
            # the framework's own routing.
            recorded = _record_no_review_needed(
                project_dir,
                "critic-dispatch-nothing-to-verify",
                {
                    "interval": {"base_tree": base_tree, "head_tree": head_tree},
                    "mode": mode_token,
                    "scope": scope,
                    "chunk": chunk,
                    "branch": gitstate.current_branch(project_dir),
                    "dispatch_commit": dispatch_commit,
                },
            )
            return {
                "status": "no-review-needed",
                "reason": (
                    "nothing to verify: no blocker the gate counts is open at "
                    "the prior review's tree (its own or an earlier round's), and "
                    f"{head_anchor} ({head_tree[:12]}) is the same "
                    f"tree it reviewed ({base_tree[:12]})"
                ),
                "free_files": [],
                "anchor": head_anchor,
                "excluded_wip": None if excluded_wip is None else list(excluded_wip),
                "notes": notes,
                "recorded": recorded,
            }
        files_reviewed = list(prior_files)
        for f in delta:
            if f not in files_reviewed:
                files_reviewed.append(f)
        # The prior fact's ORACLE carries forward too. `prior_files` is that
        # review's subject set — never the whole diff — so rebuilding the oracle
        # from it alone yields `[]` whenever the fix touched no record, and the
        # reviewer is told in the same breath that the manifest is authoritative
        # and that `files_oracle` is what the code is judged against. A verify
        # pass anchored to a review that read the plan must be handed the plan.
        prior_oracle = [
            f for f in (prior_body.get("files_oracle") or []) if isinstance(f, str)
        ]

    # A release batch review reads renames off, as its subject was read
    # (`boundary_coverage.release_subject`): a renamed file is its old path and its
    # new one there, so here too, or the old path reads as unchanged across the
    # interval. Its fact is never an edge, so the edge check's rename reading is
    # not asked of it.
    files_changed = (evidence.tree_diff(project_dir, base_tree, head_tree) if release_files is None
                     else evidence.tree_diff(project_dir, base_tree, head_tree, renames=False))
    if files_changed is None:
        return {
            "status": "error",
            "reason": f"cannot diff {base_tree[:12]}..{head_tree[:12]}",
        }
    # What the dispatch's refusals judge. For a release batch review that is its
    # subject too: a file back at the span start's content but not at the
    # release anchor's shows no change across the interval and is still owed a
    # read, and `release_subject` already decided there is one, so an interval
    # with no judgeable change is no reason to refuse it.
    since_anchor = [f for f in release_files or [] if f not in files_changed]
    judged = files_changed + since_anchor
    if not files_changed and interval_origin == BASE_AT_HEAD_COVERED:
        # Nothing is unreviewed: the last blocker-free review covers HEAD, so the
        # coverage gate already composes this state and no review is owed. That
        # is exit 3's answer, the one the skill stops on. The generic refusal
        # below names `cumulative`, and following it here would buy a
        # whole-branch review of work that is already covered.
        recorded = _record_no_review_needed(
            project_dir,
            "critic-dispatch-head-covered",
            {
                "interval": {"base_tree": base_tree, "head_tree": head_tree},
                "mode": mode_token,
                "scope": scope,
                "chunk": chunk,
                "branch": gitstate.current_branch(project_dir),
                "dispatch_commit": dispatch_commit,
            },
        )
        return {
            "status": "no-review-needed",
            "reason": (
                f"nothing unreviewed for mode {mode_token!r}: the last review "
                "already covers HEAD, so the coverage gate composes this state "
                "and no review is owed (a `cumulative` would re-review covered work)"
            ),
            "free_files": [],
            "anchor": "HEAD",
            "notes": notes,
            "recorded": recorded,
        }
    if not judged and mode_token != "verify-resolutions":
        return {
            "status": "error",
            "reason": (
                f"empty diff for mode {mode_token!r} — nothing to review "
                "between the base and the current state (already committed? "
                "a committed bundle is cumulative's scope)"
            ),
        }
    # GATE AS DISPATCHER — do not spend a reviewer on a review the gate would
    # not require. `coverage_algebra.is_judgeable_path` already decides which
    # paths need coverage, and `coverage_verdict` already grants a FREE EDGE to
    # an interval holding none; until this check the predicate was consulted
    # only when GRADING coverage, so `check-cumulative-critic` could tell you a
    # round was unnecessary — but only after you had paid for it. Measured
    # 2026-08-06: 62 of 492 review facts (12.6%, ~5.2 opus-hours) covered
    # entirely non-judgeable intervals.
    #
    # THE SAFETY ARGUMENT: this refuses only what the gate would already pass.
    # Same predicate, same inputs, moved upstream of the cost — so nothing that
    # could not already merge becomes mergeable, and this is not a new escape
    # hatch. Do NOT re-key it on "looks like docs": `skills/`, `methodology/`,
    # `templates/`, `agents/` and root `CLAUDE.md` / `AGENTS.md` are judgeable `.md`, and a private
    # notion of "docs" is how a skip-gate and its gate drift apart.
    #
    # BOTH conjuncts are load-bearing. Without the first, reviews of real code
    # are refused. Without the second the gate DEADLOCKS: a `blocked` verdict's
    # only remedy is a verify-resolutions pass, and refusing that pass over a
    # free interval would leave blockers raised on prose permanently
    # unresolvable, with no command that clears them. Warnings are not in it:
    # the gate counts none, so none can deadlock it (`pending_blocking`).
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    if (
        not force
        and not coverage_algebra.judgeable_files(judged)
        and not pending_blocking
    ):
        # Record the firing. The norm this control ships under ("a control
        # names the yield it expects and emits it observably") is what makes
        # this mandatory rather than nice: the yield argument above cites a
        # measurement taken BEFORE the guard existed, and only a record of
        # actual firings can ever falsify it — or answer the question that
        # retires the guard, "did it ever refuse a round that turned out to be
        # needed?". Sink ruling and its four reasons: `evidence.append_guard_refusal`.
        #
        # SOFT: the refusal is correct whether or not the record lands, so a
        # store failure must not turn a correct exit-3 into an error. Not
        # silent, though — a degraded record that vanishes leaves the yield
        # question looking answered at zero.
        recorded = _record_no_review_needed(
            project_dir,
            "critic-dispatch-free-interval",
            {
                # Nested, not spread across the body's top level, because a
                # top-level base_tree/head_tree is the shape a coverage EDGE
                # has. Keeping the interval one level down means no reader that
                # walks bodies looking for edges can mistake a refusal for one.
                "interval": {"base_tree": base_tree, "head_tree": head_tree},
                "mode": mode_token,
                "free_files": list(files_changed),
                # What the refusal did NOT wave through, on the same record. The
                # yield question this guard exists to answer ("did it ever refuse
                # a round that turned out to be needed?") is unanswerable from
                # `free_files` alone once an anchor can exclude work: a refusal
                # over a free interval that left judgeable files outside it is a
                # different event from one over a clean tree.
                "excluded_wip": (
                    None if excluded_wip is None else list(excluded_wip)
                ),
                "scope": scope,
                "chunk": chunk,
                "branch": gitstate.current_branch(project_dir),
                "dispatch_commit": dispatch_commit,
            },
        )
        return {
            "status": "no-review-needed",
            "reason": (
                f"no judgeable file in {base_tree[:12]}..{head_tree[:12]} "
                f"({head_anchor}) — the coverage gate already composes this "
                "interval as a free edge, so a review would record a fact "
                "nothing needs"
            ),
            "free_files": list(files_changed),
            # The refusal stays correct with work outside the interval — a
            # review of THIS interval would not have covered those files either.
            # What was wrong was reporting it as "nothing to do". Both keys ride
            # the result so the CLI can say which tree was graded and what it
            # left out; `notes` rides it because this path returned before the
            # dispatch's own notes reached any channel, so the dirty-tree note
            # was written and then discarded.
            "anchor": head_anchor,
            # `None` — not `[]` — when the uncommitted diff could not be
            # computed, so no consumer can render "nothing excluded" off a
            # check that never ran.
            "excluded_wip": None if excluded_wip is None else list(excluded_wip),
            # WITHOUT `dirty_note`: the block the CLI prints for this result
            # already names the excluded files, and the note would repeat them
            # on a second channel in the same invocation. Every other note still
            # rides — this path used to drop the lot.
            "notes": notes,
            "recorded": recorded,
            # The anchor's warnings, and how to record a fix of them that bought no
            # round. Before decision 6 this pass ran and recorded them; now it is
            # refused, so the refusal is where the builder learns the route.
            **(
                {"open_warnings": {"review_id": verify_prior_id, "fids": list(prior_warnings)}}
                if mode_token == "verify-resolutions" and prior_warnings and verify_prior_id
                else {}
            ),
        }

    # Untracked files inside the tree this review will vouch for, named while
    # leaving one out is still free. "Commit verbatim" is `git add -A`; a commit
    # of the tracked files alone records a tree without them, and the interval
    # from the reviewed tree to that commit deletes a judgeable path, which no
    # edge covers — so excluding a stray file AFTER the review costs a round.
    # Only where the anchor IS the working tree: a committed-HEAD anchor never
    # contained them. Advice, so a listing that failed says so rather than
    # reading as "none".
    if head_tree == capture["tree"]:
        stray = judgeable_untracked(capture)
        if stray is None:
            notes.append(
                "the untracked files in the reviewed tree could not be listed — "
                "if any are not meant to ship, exclude them before this review, "
                "because a commit without them is a tree it did not cover"
            )
        elif stray:
            notes.append(
                f"the reviewed tree includes untracked file(s) {name_paths(stray)}, "
                "so a verbatim commit of it must include them (`git add -A`). If "
                "one should not ship, exclude it NOW — add it to "
                "`.git/info/exclude` or delete it — then abandon this dispatch "
                "(`prawduct-hook critic-end`) and re-run `critic-begin`: "
                "excluding it after the review leaves the commit uncovered and "
                "costs another round"
            )

    if release_files is not None:
        # The release batch review rates only what the release entries owed a
        # read changed; the rest of the span is context, below. A subject file
        # back at the span start's content, which still differs from the release
        # anchor (M15), shows no change across the interval: it is rated all the
        # same, against the anchor, and the note says so.
        files_reviewed = [f for f in files_changed if f in release_files]
        if since_anchor:
            files_reviewed += since_anchor
            notes.append(
                f"{len(since_anchor)} subject file(s) are back at {base_commit[:12]}'s content but "
                "differ from what the last release shipped: "
                + since_anchor_rule(subject.anchor.commit, head_commit, since_anchor)
            )
    if files_reviewed is None:
        files_reviewed = list(files_changed)
    # Records govern review SCOPE, not review READING — eligibility is its own
    # predicate (`coverage_algebra.is_review_subject`), not the negation of the
    # coverage price. `files_reviewed` becomes the findings-eligible subject set; what it sheds is handed over
    # as `files_oracle` rather than dropped, because the reviewer is judging
    # the code against exactly those records. `files_changed` stays whole — it
    # is the interval, and `coverage_algebra.review_edges` validates an edge by
    # quantifying only over `judgeable_files(files_changed)`, so a subject-set
    # `files_reviewed` still covers every file an edge asks about.
    files_reviewed, files_oracle = split_subject_oracle(files_reviewed)
    for f in prior_oracle:
        if f not in files_oracle and f not in files_reviewed:
            files_oracle.append(f)
    # A bounded cumulative's reviewer reads the rest of the bundle without
    # rating it: the earlier boundary review rated those files. They ride as
    # `files_context`, NOT `files_oracle`, because a record that ships is rated
    # from the oracle at the boundary stage; handed over as oracle, the bundle's
    # records would be re-rated, which is the whole-bundle review this span
    # exists to stop buying.
    bundle_files: "list[str] | None" = None
    files_context: list[str] = []
    if span == SPAN_BOUNDED:
        bundle_files = evidence.tree_diff(project_dir, bundle_base_tree, head_tree)
        if bundle_files is None:
            return {
                "status": "error",
                "reason": f"cannot diff the bundle {bundle_base_tree[:12]}..{head_tree[:12]}",
            }
        files_context = [
            f for f in bundle_files if f not in files_reviewed and f not in files_oracle
        ]
    elif span == SPAN_RELEASE:
        # The merges a boundary review already read, read and not rated, as a
        # bounded cumulative reads the rest of its bundle.
        files_context = [
            f for f in files_changed if f not in files_reviewed and f not in files_oracle
        ]
    # A carried repeat's span is the whole bundle, and the files a boundary
    # review on this branch rated, unchanged since, leave the subject: they ride
    # as context, and the fact names them so its edge still covers them
    # (`coverage_algebra.review_edges`).
    files_carried: "list[str]" = []
    if span_reason == gates.SPAN_FULL_CARRIED and sorted_reads is not None:
        unchanged = set(sorted_reads[gates.READ_UNCHANGED])
        files_carried = [f for f in files_reviewed if f in unchanged]
        files_reviewed = [f for f in files_reviewed if f not in unchanged]
        files_context = list(files_carried)

    # A bounded or carried repeat rates a subject file a boundary review already
    # read for BLOCKING only (decision 5 of documentation/issues/1355-design.md).
    # Any other full span narrows nothing: it is a first review, an override, a
    # HEAD already reviewed, or a path only a review spanning the bundle may
    # clear. An underivable sort narrows nothing either, so the review reads as
    # it would have without one.
    files_blocking_only: "list[str]" = []
    files_shape_reopened: "list[str]" = []
    if (span == SPAN_BOUNDED or span_reason == gates.SPAN_FULL_CARRIED) and sorted_reads is not None:
        files_blocking_only, files_shape_reopened = narrowed_subject(
            prawduct_dir, files_reviewed, sorted_reads
        )
        notes.append(narrowed_dispatch_line(
            files_reviewed, files_blocking_only, files_shape_reopened, files_context
        ))

    # `judged`: a release subject file owed only against the anchor is rated, so it
    # counts toward the roster (a risk surface among them buys the coordinator).
    # A carried file is not rated at all, so it leaves `judged` too. A file read
    # for BLOCKING only escalates nothing: the depth the roster buys is for a
    # first read, and a reopened file's shape goals go to whichever reviewer
    # holds them, for BLOCKING only.
    if files_carried:
        judged = [f for f in judged if f not in set(files_carried)]
    roster, roster_chosen_by = _derive_roster(
        mode_token, [f for f in judged if f not in set(files_blocking_only)], prawduct_dir,
        project_dir=project_dir, head_tree=head_tree,
    )
    if files_blocking_only:
        roster_chosen_by += (
            f"; {len(files_blocking_only)} file(s) read for BLOCKING only, not counted"
        )
    if files_carried:
        roster_chosen_by += f"; {len(files_carried)} file(s) carried, not counted"
    review_id = mint_review_id()

    # ST8: the code-derived proposal from THIS interval, then the declared set
    # (the proposal itself when nothing was declared). Declared outside the
    # proposal is recorded as declared, and said: `chunks_proposed` sits beside
    # it on the fact, so the edit is visible on the record. 
    # The machine relays grade the bundle whatever the span (the owner's
    # 2026-11-11 ruling on Decision 2), so a bounded review proposes, and
    # record-lint grades, exactly what a full one would.
    relay_files = bundle_files if bundle_files is not None else files_changed
    relay_base_commit = bundle_base_commit if span == SPAN_BOUNDED else base_commit
    relay_base_tree = bundle_base_tree if span == SPAN_BOUNDED else base_tree
    proposal = _dispatch_proposal(
        project_dir, graded_plan, read_store, relay_files, mode_token, verify_anchor,
        relay_base_commit, head_tree, dispatch_commit,
    )
    chunks_proposed, proposal_notes = proposal.chunks, proposal.notes
    notes.extend(proposal_notes)
    # `--chunks` is the builder's words. Without it, a derived proposal is the
    # code's naming, and a verify pass's is the verified review's, whose own
    # answer it carries (`ChunkProposal.declared`).
    # Ids given with no plan to read them against name nothing and are not a
    # declared none, so they record no answer.
    ids_dropped = graded_plan is None and chunks != [NO_CHUNKS]
    chunks_declared = (
        proposal.declared if declared_chunks is None else None if ids_dropped else True
    )
    accepts_proposal = chunks is not None and [str(c).strip() for c in chunks] == [PROPOSED_CHUNKS]
    # Refused before the manifest, the marker or the archive of leftovers is
    # written, so a refusal leaves nothing behind. Narrowing to the earliest
    # chunk instead would name the wrong one when the builder works out of
    # order and the diff touches an earlier chunk's path in passing.
    if mode_token == "chunk" and declared_chunks is None and len(chunks_proposed) > 1:
        _record_guard_refusal(
            project_dir, "critic-dispatch-chunks-ambiguous",
            {"mode": mode_token, "chunks_proposed": list(chunks_proposed), "scope": scope,
             "branch": gitstate.current_branch(project_dir)},
            reason=CHUNKS_AMBIGUOUS_KIND,
        )
        return {
            "status": "error", "kind": CHUNKS_AMBIGUOUS_KIND,
            "reason": _chunks_ambiguous_reason(proposal), "notes": notes,
        }
    # The whole-plan half of the same rule, refused at the same point. `--force`
    # does not pass it: that answers "review anyway", not "which chunks". A
    # release batch review is not asked: it rates merges whose chunks their own
    # branches' reviews named, and completes none of a live plan's.
    if mode_token in ("final", "cumulative") and declared_chunks is None and (
        span != SPAN_RELEASE and proposal.left_out and not accepts_proposal
    ):
        _record_guard_refusal(
            project_dir, "critic-dispatch-chunks-unnamed",
            {"mode": mode_token, "chunks_proposed": list(chunks_proposed),
             "chunks_left_out": list(proposal.left_out), "scope": scope,
             "branch": gitstate.current_branch(project_dir)},
            reason=CHUNKS_UNNAMED_KIND,
        )
        return {
            "status": "error", "kind": CHUNKS_UNNAMED_KIND,
            "reason": _chunks_unnamed_reason(proposal, mode_token, scope), "notes": notes,
        }
    if declared_chunks is None:
        declared_chunks = list(chunks_proposed)
        chunk = declared_chunks[0] if declared_chunks else None
    else:
        outside = [c for c in declared_chunks if c not in chunks_proposed]
        if outside:
            notes.append(
                f"WARNING: declared chunk(s) {', '.join(outside)} are not in the proposal "
                f"for this {mode_token} interval ({', '.join(chunks_proposed) or 'none'}); "
                "recorded as declared, with the proposal beside them on the fact"
            )

    # ROUND BUDGET — the terminating rule. Yield does not decay (13.5 → 15.4 →
    # 15.5 → 18.4 findings per full round across this clone's store, 99% of them
    # new), so a review loop has no natural fixed point and every "one more
    # round" reads locally reasonable. A declared ceiling is the only principled
    # stop: arbitrary-but-visible beats arbitrary-but-hidden.
    #
    # BELOW the free-interval refusal, and that ordering is load-bearing. "The
    # loop is over" and "there was nothing to review" are different answers —
    # which is why exit 4 is a separate code from exit 3 — and asking the second
    # question is advertised as free (`skills/pr/SKILL.md`: "You do not have to
    # work out whether that pass is needed — asking is free"). Checked first, an
    # exhausted branch charged a records-only dispatch an auto-ACCEPT of every
    # outstanding finding for asking a question the gate answers for nothing,
    # and free dispatches are commonest on exactly the long branches that
    # exhaust a budget (62 of 492 facts, by the exit-3 leg's own measurement).
    #
    # A plan's cadence is not charged: each chunk's first review, in any mode,
    # and the first boundary review are the plan's steps, not a loop, and a
    # dispatch that is itself one passes the ceiling (`_cadence_round_ids`).
    # BELOW the proposal for that reason: whether this dispatch is a chunk's
    # first review depends on the chunks it will name, and with `--chunks`
    # omitted (the skill's default) those are the proposal's. Asked before it,
    # the check saw no chunk, refused the chunk's own first review, and had
    # already swept the findings it auto-accepts. Still before anything is
    # written, as the chunks-ambiguous refusal above is.
    #
    # Only full rounds are counted AND only a full round is refused. A
    # `verify-resolutions` pass is how a BLOCKING finding clears, so refusing
    # one at exhaustion would strand it with no command that resolves it —
    # the same deadlock the free-interval guard's second conjunct avoids.
    if mode_token in FULL_ROUND_MODES and not force:
        budget = _round_budget_verdict(
            project_dir, prawduct_dir, scope,
            incoming={
                "mode": MODE_TOKEN_TO_VERBOSE[mode_token],
                "chunks": list(declared_chunks),
                "chunks_declared": chunks_declared,
                "span": span,
            },
        )
        if budget["status"] == "unavailable":
            notes.append(
                "the review round budget could not be derived "
                f"({budget['reason']}) — this round was NOT counted against it, "
                "so read the budget as not in force for this dispatch"
            )
        elif budget["status"] == "exhausted":
            return _refuse_over_budget(
                project_dir, budget, mode_token, scope, chunk,
                dispatch_commit, notes,
            )

    # The machine-answered test checks, computed HERE so no reviewer re-derives
    # them. The result rides the manifest, and consolidation rates it into the
    # review (`record_lint_partial`); it never refuses this dispatch. A lint that
    # cannot run reports itself ``unchecked`` rather than empty.
    from . import record_lint  # noqa: PLC0415 — lazy; keeps the import graph flat
    lint = record_lint.lint_records_safe(project_dir, relay_files, relay_base_tree, head_tree)

    # Answers already given about findings in these files, so a fresh review can
    # decline to re-litigate them. Dispositions have been facts for a while;
    # nothing put them where a REVIEWER could see one, so a cumulative
    # dispatched after an `--accept` handed its reviewers a diff and no memory.
    # Advisory: it rides the manifest as reviewer input, and nothing downstream
    # gates on it.
    from . import dispositions  # noqa: PLC0415 — lazy; keeps the import graph flat

    try:
        priors = dispositions.prior_dispositions(
            read_store(), files_changed, scope=scope
        )
    except (OSError, ValueError, TypeError) as exc:  # pragma: no cover - defensive
        # A block that cannot be built must not cost a review its dispatch. Loud,
        # though: an empty block and an unbuilt one are different facts about the
        # world, and a reviewer told "nothing was dispositioned here" when the
        # join failed would be told something false. This catches an unexpected
        # shape; the two DEGRADED store states are returned rather than raised,
        # so `prior_dispositions` answers those itself, in the same words.
        priors = dispositions._unavailable(f"{type(exc).__name__}: {exc}")

    manifest = {
        "id": review_id,
        "mode": verbose,
        "mode_chosen_by": (chosen_by or "").strip() or "not-recorded",
        "roster": roster,
        "roster_chosen_by": roster_chosen_by,
        # Where each reviewer writes, resolved HERE so the filename shape has
        # exactly one home. Every instruction surface reads its role's entry
        # instead of composing the name, which is what keeps a change to the
        # shape (this one, and the next) out of four prose files.
        "rendezvous": _rendezvous(project_dir, prawduct_dir, roster, review_id),
        "commit_reviewed": dispatch_commit,
        "base_commit": base_commit,
        "base_tree": base_tree,
        "head_tree": head_tree,
        "head_commit": head_commit,
        "files_changed": files_changed,
        "files_reviewed": files_reviewed,
        # Delivered to the reviewer to READ; never findings-eligible per round.
        # At `final`/`cumulative` a record that ships is rated from this set,
        # which works only because the set is named here rather than silently
        # subtracted.
        "files_oracle": files_oracle,
        # Telemetry only: the reviewer's model follows the session's model and
        # nothing else, so the risk tier never feeds `reviewer_model` below.
        "tier": tier,
        # The model every reviewer this review dispatches runs on, or null for
        # no override (the reviewer inherits the session's model). Dispatch
        # guidance derived by code from the dispatcher's own model; no gate or
        # verdict reads it.
        "reviewer_model": model_tier.reviewer_model_for(session_model),
        "scope": scope,
        "scope_chosen_by": scope_chosen_by,
        "scope_unresolved_cause": scope_unresolved_cause,
        "scope_reason": scope_reason,
        # The plan whose goals the correctness reviewer judges against, repo-relative,
        # or null. `scope` cannot stand in for it: a plan bound by `branch:` alone has none.
        "plan": os.path.relpath(graded_plan, project_dir) if graded_plan else None,
        # The tree a chunk/final interval was extended back to, or null — the
        # yield of the extension, countable from the store.
        "base_extended_from": base_extended_from,
        # The chunks this review names (declared, plan order) and the set the
        # code proposed for its interval.
        "chunks": list(declared_chunks),
        "chunks_proposed": list(chunks_proposed),
        # Whether `--chunks` was passed — without it, a declared set equal to
        # the proposal cannot be told from the proposal — and what named each
        # proposed chunk. Read for the route a `done` row prints and by the
        # bug-report intake; never for state (`chunks` alone is).
        "chunks_declared": chunks_declared,
        "chunks_evidence": {
            c: dict(ev) for c, ev in proposal.evidence.items() if c in chunks_proposed
        },
        "base_reviewed": base_reviewed,
        # Make the resolved target VISIBLE so a wrong-tree review is obvious
        # instead of silent (PDT-WT9K). ``branch`` is None on a detached HEAD.
        "worktree": str(project_dir),
        "branch": gitstate.current_branch(project_dir),
        "record_lint": lint,
        "prior_dispositions": priors,
        # Which seed `capture_tree` used for THIS dispatch. The stderr line a
        # degraded capture prints lives only in scrollback, and the question it
        # answers — did the fast seed engage, or is a slow capture still slow —
        # is asked after the fact, by someone verifying the fix on the machine
        # that reported the symptom. So it rides the durable record the dispatch
        # already writes. Advisory: nothing gates on it, and an older manifest
        # without the key is still valid.
        "seed": capture.get("seed"),
        # The WHOLE working tree at dispatch, whatever interval the mode chose.
        # Consolidation compares it with the tree it finds, because a
        # reviewer's tool grants are a contract the harness does not enforce
        # (`agents/critic-reviewer.md`) and this is the one place that can
        # notice a review that changed the product it was judging.
        "dispatch_tree": capture["tree"],
    }
    if span is not None:
        manifest["span"] = span
        manifest["bounded_from"] = bounded_from
        manifest["span_reason"] = span_reason
        manifest["files_context"] = files_context
    if span in (SPAN_FULL, SPAN_BOUNDED):
        # What this boundary review rates, the record a later repeat's sort reads
        # (`gates.read_sort`): every judgeable subject file, on every goal unless
        # this review reads it for BLOCKING only. A release batch review writes
        # neither, because it rates the base's merges, not a branch.
        manifest[gates.READ_FULL_KEY] = [
            f for f in coverage_algebra.judgeable_files(files_reviewed)
            if f not in set(files_blocking_only)
        ]
        manifest[gates.READ_BLOCKING_KEY] = list(files_blocking_only)
    if files_blocking_only:
        # Read by the reviewer's directive (`narrowed_cumulative_directive`) and
        # by consolidation, which holds a finding on these files to BLOCKING.
        manifest[FILES_BLOCKING_ONLY_KEY] = list(files_blocking_only)
        manifest[FILES_SHAPE_REOPENED_KEY] = list(files_shape_reopened)
    if sorted_reads is not None:
        manifest[gates.READ_SORT_KEY] = sorted_reads
    if files_carried:
        manifest[coverage_algebra.FILES_CARRIED_KEY] = list(files_carried)
    if since_anchor:
        # Rated against the release anchor, not the interval's base; the signals
        # line every reviewer is handed says so (`signals_line`).
        manifest["release_anchor"] = subject.anchor.commit
        manifest["files_since_anchor"] = since_anchor
    if verify_anchor is not None:
        # The review this verify pass anchored to, by id, so its fact says
        # which review it verifies. The interval's base tree cannot: another
        # worktree of the clone may have reviewed the same tree, and every
        # reader that walks from the pass to its review
        # (`coverage_algebra.prior_review`) would otherwise guess the newest.
        manifest[coverage_algebra.VERIFIES_KEY] = verify_anchor.get("id")
    # The review STAGE, derived once here from the mode (which chose the
    # interval above) and read everywhere else — the reviewer prompt's signals
    # line, the review fact, the findings cache, the ledger event and
    # `review-stats`. Nothing downstream re-derives it: the severity table keys
    # on this value, and a second derivation is a second table.
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    manifest["stage"] = stage_of(mode_token)
    if mode_token == "verify-resolutions" and not force and narrow_fact:
        # The verify reviewers' directive follows this: the fix round's narrow
        # runs on this tree reran green what the branch's last whole run failed.
        manifest["narrow_cleared"] = narrow_fact
    manifest["judgeable_files"] = len(coverage_algebra.judgeable_files(judged))
    manifest["chunk_type"] = _dispatch_chunk_type(prawduct_dir, graded_plan, chunk)
    # Test-economy evidence (design L9): the changed tests the ledger timed as slow.
    # Present only when there are some, so a review whose tests are cheap pays nothing.
    from . import suite_ledger  # noqa: PLC0415 — lazy; keeps the import graph flat

    slow = suite_ledger.slow_changed_tests(
        project_dir, read_store().get("facts") or [], manifest["branch"],
        [f for f in files_changed if (project_dir / f).is_file()],
    )
    if slow:
        manifest["slow_tests"] = slow[: suite_ledger.SLOW_TESTS_SHOWN]
        if len(slow) > suite_ledger.SLOW_TESTS_SHOWN:
            manifest["slow_tests_left_out"] = len(slow) - suite_ledger.SLOW_TESTS_SHOWN
    # Rendered from the fields above, so the coordinator copies a line rather
    # than composing one.
    manifest["signals"] = signals_line(manifest)
    # The paired native review (#1130), decided here once so the dispatch fires
    # on code's answer and not on a skill remembering to. A development build's
    # boundary review that does not pair says why, since a silent skip reads as a
    # native review that never landed, and so does a verify round left unpaired
    # because it follows another; a released build says nothing new.
    paired, pairing_reason = native_review_pairing(
        prawduct_dir, mode_token,
        verified_mode=((verify_anchor or {}).get("body") or {}).get("mode"),
    )
    if paired and files_carried:
        # The native review takes a commit range, and a carried repeat's only
        # range is the whole bundle, wider than its subject. The fact's
        # `span_reason` records why this review has no native pair.
        paired, pairing_reason = False, (
            "a carried repeat's only commit range is the whole bundle, wider than "
            "the files it rates"
        )
    if paired:
        named = native_review_range(
            project_dir, base_commit, manifest.get("base_tree"), head_commit,
            manifest.get("head_tree"), review_id,
        )
        if named["status"] == "ok":
            manifest["native_review"] = native_review_block(
                review_id, manifest["worktree"], named["base"], named["head"],
                manifest["reviewer_model"], mode=mode_token, synthetic_range=named["synthetic"],
            )
        else:
            notes.append(f"native review not paired: {named['reason']}")
    else:
        from . import core  # noqa: PLC0415 — lazy, matching this module's other lib imports

        if (mode_token == "cumulative" and core.is_dev_build()) or (
            pairing_reason == NATIVE_REVIEW_LATER_VERIFY
        ):
            notes.append(f"native review not paired: {pairing_reason}")
    # Rendered once: the CLI prints this list to the fork, and a reviewer the
    # fork hands the review to reads the same list here, since it never sees
    # the fork's tool output — one dispatched on a reviewer model, and each of a
    # two-reviewer roster, which a narrowed repeat cumulative can carry. Absent
    # otherwise, because then the fork reviews inline and its copy is the
    # printed one.
    directives = dispatch_directives(
        manifest, read_store().get("facts") or [], counted_blockers,
        anchor_id=verify_prior_id,
    )
    if manifest["reviewer_model"] is not None or roster != list(SINGLE_PASS_ROSTER):
        manifest["dispatch_directives"] = directives
    if not _nonempty_str(session_model):
        notes.append(model_tier.session_model_missing_note("critic-begin"))
    ok, reason = validate_manifest(manifest)
    if not ok:
        # A manifest this function derived failing its own validator is a bug
        # here — fail loudly rather than dispatch a review that can never
        # consolidate.
        return {"status": "error", "reason": f"internal error — derived manifest invalid: {reason}"}

    cleared = False
    archived: Path | None = None
    pdir = partials_dir(prawduct_dir)
    if pdir.is_dir():
        # A manifest still on disk here belongs to a review that never
        # consolidated (consolidate removes everything on success). Deleting
        # it would erase the only trace that review ran — archive first, then
        # sweep whatever archiving left behind.
        # No note appended for the archive: the CLI already renders
        # `archived_leftovers` as its own stdout line, and a note here printed
        # the same fact twice (once per channel).
        archived = _archive_leftovers(prawduct_dir)
        remove_partials(prawduct_dir)
        cleared = True
    # The same act for the derived view: the leftover partials are moved aside,
    # and the leftover FINDINGS say so rather than reading as this review's.
    # After the anchor read above (`_prior_review_fact` runs on the
    # verify-resolutions branch and needs the record as it stands), and after
    # the manifest validated — nothing is marked for a dispatch that fails.
    superseded = _mark_cache_superseded(prawduct_dir, review_id)
    pdir.mkdir(parents=True, exist_ok=True)
    atomic_write_text(manifest_path(prawduct_dir), json.dumps(manifest, indent=2))
    if "native_review" in manifest:
        # The native run's own record, beside its text: the manifest is deleted
        # when the Critic consolidates, which may be before the native run ends.
        # Advice fails soft — an unwritable sidecar costs the experiment one
        # record, never the Critic its review.
        from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

        try:
            native_review.write_dispatch(prawduct_dir, manifest, session_model)
        except OSError as exc:
            notes.append(
                f"native review paired but its dispatch record was not written "
                f"({exc.__class__.__name__}: {exc}); `native-review record` will refuse it"
            )

    # Start this review's stopwatch — LAST, so the mark attests an interval a
    # reviewer actually spends. Every refusal above returns before here, and a
    # mark written for a round that never dispatched would attest time nobody
    # spent and then be consumed by whichever append came next.
    #
    # Fail-soft by construction: a duration is advice, so a marker that cannot
    # be written must never cost a review that was going to run. The degradation
    # is NAMED rather than swallowed — an unnamed one manufactures the false
    # success it exists to prevent — and it rides `notes`, which the CLI already
    # prints to stderr as `PRAWDUCT NOTE: {note}`. The string therefore carries no
    # severity token of its own; every sibling `notes.append` here is a bare
    # sentence for the same reason.
    from . import review_dispatch  # noqa: PLC0415 — lazy, as this module's other lib imports are

    try:
        review_dispatch.begin(
            prawduct_dir, "review.critic", review_dispatch.head_sha(project_dir)
        )
    except OSError as exc:
        notes.append(
            f"the review dispatch clock could not be started ({exc}) — the "
            "review runs normally; its duration will be self-reported by the "
            "reviewer rather than measured."
        )

    return {
        "status": "ok",
        "id": review_id,
        "roster": roster,
        "path": str(manifest_path(prawduct_dir)),
        # The dispatch path IS the dirty note's only carrier — it rides here.
        "notes": notes + ([dirty_note] if dirty_note else []),
        "cleared_leftovers": cleared,
        "archived_leftovers": str(archived) if archived else None,
        "superseded_findings": superseded,
        "manifest": manifest,
        "directives": directives,
    }


# ---------------------------------------------------------------------------
# Schema validation — every validator returns (ok, reason) so the caller can
# name the specific defect. Fail-closed: a malformed record is NEVER treated as
# a complete review.
# ---------------------------------------------------------------------------


def _nonempty_str(val) -> bool:
    return isinstance(val, str) and bool(val.strip())


def _nonempty_str_list(val) -> bool:
    return isinstance(val, list) and bool(val) and all(_nonempty_str(v) for v in val)


def _str_list(val) -> bool:
    """A list — possibly empty — of non-empty strings."""
    return isinstance(val, list) and all(_nonempty_str(v) for v in val)


#: A finding's optional ``scope`` answer (#847 D1). Absent means the reviewer
#: gave none, which is today's behaviour; ``none`` is an answer.
FINDING_SCOPES = ("instance", "class", "none")


def finding_scope_fields(finding: dict) -> "tuple[dict, list[str]]":
    """The ``scope`` / ``closure`` / ``members`` a partial finding carries,
    normalized for the fact, and a warning for each part dropped (#847 D1).

    **Tolerant, never refusing.** These fields are model-written and optional,
    so a malformed one is dropped and said, and the consolidation goes on —
    the same posture as ``files``. Dropping fails toward today: a finding
    whose ``members`` were all dropped is graded as a finding without members.

    A member is ``{id, site, note?}`` with a non-empty ``id`` unique within the
    finding (a resolution answers members BY id, so a duplicate could not be
    answered separately) and a non-empty ``site``. A non-string ``note`` is
    dropped from its member, which is kept. ``scope`` is matched without case,
    the natural encoding variant; any other value is dropped.
    """
    label = evidence.finding_title(finding, "?")
    out: dict = {}
    warnings: list[str] = []
    scope = finding.get("scope")
    if scope is not None:
        norm = scope.strip().lower() if isinstance(scope, str) else None
        if norm in FINDING_SCOPES:
            out["scope"] = norm
        else:
            warnings.append(f"finding {label!r}: scope {scope!r} is not one of "
                            f"{list(FINDING_SCOPES)}; dropped")
    closure = finding.get("closure")
    if closure is not None:
        if _nonempty_str(closure):
            out["closure"] = closure.strip()
        else:
            warnings.append(f"finding {label!r}: closure is not a non-empty string; dropped")
    members = finding.get("members")
    if members is None:
        return out, warnings
    if not isinstance(members, list):
        warnings.append(f"finding {label!r}: members is not a list; dropped")
        return out, warnings
    kept: list[dict] = []
    seen: set[str] = set()
    for idx, m in enumerate(members):
        mid = m.get("id") if isinstance(m, dict) else None
        site = m.get("site") if isinstance(m, dict) else None
        if not (_nonempty_str(mid) and _nonempty_str(site)):
            warnings.append(f"finding {label!r}: member[{idx}] {m!r} needs a non-empty "
                            "`id` and `site`; dropped")
            continue
        mid = mid.strip()
        if mid in seen:
            warnings.append(f"finding {label!r}: member[{idx}] repeats id {mid!r}; dropped")
            continue
        seen.add(mid)
        entry = {"id": mid, "site": site.strip()}
        note = m.get("note")
        if _nonempty_str(note):
            entry["note"] = note.strip()
        elif note is not None:
            warnings.append(f"finding {label!r}: member {mid!r} note is not a string; dropped")
        kept.append(entry)
    if kept:
        out["members"] = kept
    return out, warnings


def resolution_member_answers(resolution: dict) -> "tuple[dict[str, dict], list[str]]":
    """``id`` → the normalized answer a resolution gives one member, and a
    warning for each entry dropped (#847 D2).

    An answer is ``{id, disposition: fixed, evidence?}`` or ``{id, disposition:
    waived, rationale}`` — a waived member carries its reason, as a waived
    finding does. A malformed entry is dropped, never refused: what it would
    have answered is then UNANSWERED, so dropping fails closed (the resolution
    is withheld and names the id) rather than open."""
    ref = f"{resolution.get('review_id')}/{resolution.get('fid')}"
    answers: dict[str, dict] = {}
    warnings: list[str] = []
    members = resolution.get("members")
    if members is None:
        return answers, warnings
    if not isinstance(members, list):
        return answers, [f"resolution {ref}: members is not a list; dropped"]
    for idx, m in enumerate(members):
        mid = m.get("id") if isinstance(m, dict) else None
        disposition = m.get("disposition") if isinstance(m, dict) else None
        if not _nonempty_str(mid) or not isinstance(disposition, str) or (
            disposition not in _RESOLUTION_DISPOSITIONS
        ):
            warnings.append(f"resolution {ref}: member[{idx}] {m!r} needs an `id` and a "
                            f"`disposition` in {sorted(_RESOLUTION_DISPOSITIONS)}; dropped")
            continue
        mid = mid.strip()
        entry = {"id": mid, "disposition": disposition}
        if disposition == "waived":
            if not _nonempty_str(m.get("rationale")):
                warnings.append(f"resolution {ref}: member {mid!r} is waived with no "
                                "`rationale`; dropped")
                continue
            entry["rationale"] = m["rationale"].strip()
        elif _nonempty_str(m.get("evidence")):
            entry["evidence"] = m["evidence"].strip()
        answers.setdefault(mid, entry)
    return answers, warnings


def _warn_dropped(warnings: "list[str]") -> None:
    """Say each dropped part on stderr, the channel consolidation's other
    normalisations speak on; ``validate-partial`` prints the same lines to the
    reviewer, the reader who can still rewrite the field."""
    for line in warnings:
        print(f"critic-consolidate: {line}", file=sys.stderr)


def partial_scope_warnings(data: dict) -> "list[str]":
    """Every drop :func:`finding_scope_fields` and
    :func:`resolution_member_answers` would make on this partial — what
    ``validate-partial`` shows the reviewer while it can still fix the file."""
    warnings: list[str] = []
    for f in data.get("findings") or []:
        if isinstance(f, dict):
            warnings += finding_scope_fields(f)[1]
    for r in data.get("resolutions") or []:
        if isinstance(r, dict):
            warnings += resolution_member_answers(r)[1]
    return warnings


def _validate_observations(observations) -> tuple[bool, str]:
    """Validate a partial's optional ``observations`` array.

    An observation is what a reviewer rated below a finding: at the inner stage
    anything outside the inner BLOCKING set, and at every stage what it would
    once have rated NOTE. It is not a finding, no gate reads it, and it needs no
    disposition. It is recorded anyway, for what the prose destination could not
    serve — an id a later verify pass can name (``prawduct-hook disposition``
    still joins on it, for a builder who chooses to answer one), and the
    demotion's own yield becomes a query over the store instead of a count the
    reviewer asserts about itself.

    **Shape mirrors a finding minus its severity**, deliberately: the reviewer
    writes both arrays in one sitting, and a second vocabulary for the same
    subject is what it would have to remember rather than transcribe.

    **``severity: blocking`` is REFUSED, and that refusal is the safety
    property.** The array is outside ``findings``, so nothing downstream gates
    on it; an item the reviewer itself rates BLOCKING therefore cannot be
    allowed to sit here, where it would read as handled and gate nothing. It is
    a contradiction in the record — the directive that produces observations
    says anything BLOCKING stays a finding — and the fail-closed answer to a
    record that contradicts itself is to refuse the whole consolidation rather
    than to pick a half to believe. A lesser ``severity`` is tolerated here: at
    the boundary a ``warning`` one is promoted into ``findings`` before the
    merge (``promote_rated_observations``), and any other is NOT carried —
    persisting a rating on an observation would only invite the census to
    re-sort on it.
    """
    if observations is None:
        return True, ""
    if not isinstance(observations, list):
        return False, "'observations' must be a list"
    for idx, o in enumerate(observations):
        if not isinstance(o, dict):
            return False, f"observation[{idx}] is not an object"
        for field in ("name", "goal", "recommendation"):
            if not _nonempty_str(o.get(field)):
                return False, f"observation[{idx}] missing/empty '{field}'"
        severity = o.get("severity")
        if isinstance(severity, str) and severity.strip().lower() == "blocking":
            return False, (
                f"observation[{idx}] is rated 'blocking' — a BLOCKING item is a "
                "finding, never an observation. Nothing gates on an observation, "
                "so recording it here would read as handled while blocking "
                "nothing; move it into 'findings'"
            )
        # Same tolerance as a finding's ``files``: optional attribution must
        # never fail-close a whole consolidation, so a malformed element is
        # normalized away downstream rather than refused here.
        if "files" in o and not isinstance(o["files"], list):
            return False, f"observation[{idx}] 'files' must be a list"
    return True, ""


def validate_partial(data) -> tuple[bool, str]:
    """Validate a single reviewer partial.

    Schema: ``{role, goals, dispatch_id, commit_reviewed, model?,
    duration_seconds?, findings:[{name, goal, severity, recommendation, files?,
    failed_tests?, scope?, closure?, members?}],
    resolutions?:[{review_id, fid, disposition, rationale?, members?}], summary}``.
    ``model``/``duration_seconds`` are nullable telemetry; everything else is
    load-bearing. ``severity`` must be ``blocking`` or ``warning`` so a typo
    can't silently persist as a non-blocking finding; ``note`` is tolerated and
    recorded as an observation (``demote_note_findings``). ``resolutions`` is the
    verify-resolutions judgment payload (D5): ``disposition`` is ``fixed`` or
    ``waived``, and ``waived`` REQUIRES a non-empty ``rationale`` (R7 — a
    waiver carries its justification).

    ``scope`` / ``closure`` / ``members`` on a finding and ``members`` on a
    resolution (#847) are NOT checked here: they are optional and model-written,
    so a malformed one is dropped with a warning downstream
    (:func:`finding_scope_fields`, :func:`resolution_member_answers`) and never
    refuses the partial.

    ``observations`` is what a reviewer rated below a finding — validated by
    :func:`_validate_observations`, from any stage. A ``blocking`` entry is
    refused there; at the boundary an entry rated ``warning`` is promoted into
    ``findings`` by :func:`consolidate`. An entry that carries no rating is
    taken as an observation — a WARNING its reviewer left unrated is not
    detectable here.

    ``dispatch_id`` is the id of the review that dispatched this reviewer, and
    it is deliberately NOT named ``review_id``: ``resolutions[].review_id`` in
    this same record means the *prior* review whose finding is being
    dispositioned. Two referents under one token, in a record a model writes
    from prose, is the seam where an identifier degrades silently — so the two
    get different names, and this one matches the module's existing
    ``dispatch_commit``/``dispatch_age_minutes`` vocabulary.
    """
    if not isinstance(data, dict):
        return False, "partial is not a JSON object"
    if not _nonempty_str(data.get("role")):
        return False, "missing/empty 'role'"
    if not _nonempty_str(data.get("dispatch_id")):
        return False, (
            "missing/empty 'dispatch_id' — a partial must name the review that "
            "dispatched it (the manifest's 'id')"
        )
    goals = data.get("goals")
    if not (_nonempty_str(goals) or _nonempty_str_list(goals)):
        return False, "missing 'goals' (non-empty string or list)"
    if not _nonempty_str(data.get("commit_reviewed")):
        return False, "missing/empty 'commit_reviewed'"
    if not _nonempty_str(data.get("summary")):
        return False, "missing/empty 'summary'"
    model = data.get("model")
    if model is not None and not _nonempty_str(model):
        return False, "'model' must be a non-empty string or null"
    dur = data.get("duration_seconds")
    if dur is not None and (not isinstance(dur, (int, float)) or isinstance(dur, bool)):
        return False, "'duration_seconds' must be a number or null"
    findings = data.get("findings")
    if not isinstance(findings, list):
        return False, "'findings' must be a list"
    for idx, f in enumerate(findings):
        if not isinstance(f, dict):
            return False, f"finding[{idx}] is not an object"
        for field in ("name", "goal", "severity", "recommendation"):
            if not _nonempty_str(f.get(field)):
                return False, f"finding[{idx}] missing/empty '{field}'"
        # `note` is not a finding severity, and it is not refused either: a
        # reviewer on an older protocol still writes one, and refusing the
        # partial would cost a whole review round to move an item that gates
        # nothing. `demote_note_findings` records it as an observation.
        if f["severity"] not in _FINDING_SEVERITIES and f["severity"] != "note":
            return False, (
                f"finding[{idx}] severity {f['severity']!r} not in "
                f"{list(_FINDING_SEVERITIES)}"
            )
        # ``files`` is optional attribution, normalized away downstream: a
        # blank/non-string element is dropped in ``merge_findings`` and an
        # all-blank list collapses to no ``files`` at all — exactly like ``[]``
        # or an omitted key. Reject only a value that is not a list; a single
        # malformed element must never fail-close the WHOLE consolidation over
        # optional attribution (a reviewer's ``files:[""]`` on a file-less
        # META-finding otherwise bricked every review).
        if "files" in f and not isinstance(f["files"], list):
            return False, f"finding[{idx}] 'files' must be a list"
        # The test ids a test-failure finding rates, which consolidate matches
        # against the base tree's run to waive an inherited failure. Unlike
        # ``files`` a bad element is refused, not dropped: a dropped id would
        # shrink the set the waiver must cover, so the waiver could fire on
        # less than the reviewer named. Absent, null and ``[]`` all mean "names
        # no test".
        tests = f.get("failed_tests")
        if tests is not None and not _str_list(tests):
            return False, (
                f"finding[{idx}] 'failed_tests' must be a list of non-empty "
                "strings (the failing ids from .test-evidence.json)"
            )
    ok, why = _validate_observations(data.get("observations"))
    if not ok:
        return False, why
    resolutions = data.get("resolutions")
    if resolutions is not None:
        if not isinstance(resolutions, list):
            return False, "'resolutions' must be a list"
        for idx, r in enumerate(resolutions):
            if not isinstance(r, dict):
                return False, f"resolution[{idx}] is not an object"
            for field in ("review_id", "fid"):
                if not _nonempty_str(r.get(field)):
                    return False, f"resolution[{idx}] missing/empty '{field}'"
            if r.get("disposition") not in _RESOLUTION_DISPOSITIONS:
                return False, (
                    f"resolution[{idx}] disposition {r.get('disposition')!r} "
                    f"not in {sorted(_RESOLUTION_DISPOSITIONS)}"
                )
            rationale = r.get("rationale")
            if rationale is not None and not _nonempty_str(rationale):
                return False, f"resolution[{idx}] 'rationale' must be a non-empty string or null"
            if r["disposition"] == "waived" and not _nonempty_str(rationale):
                # R7 — a waiver carries its justification. The requirement id
                # stays here; the message states the reason instead, because
                # an operator downstream cannot resolve "R7".
                return False, (
                    f"resolution[{idx}] disposition 'waived' requires a non-empty "
                    "'rationale' — a waived finding must record why it was waived"
                )
    return True, ""


#: The pseudo-role of the paired native review's rated list (#1355 decision 2).
#: No roster names it: the wrapper writes it in its own worktree and
#: ``native_review.submit`` copies it to :func:`partial_path` under this role.
NATIVE_ROLE = "native"

#: The goals a native item is filed under. The native review reads for
#: correctness only, and its items are rated by the inner BLOCKING set, which
#: Goals 1-3 own.
NATIVE_GOALS = ("Nothing Is Broken", "Nothing Is Missing", "Nothing Is Unintended")


def critic_item_refs(partials: "list[dict]") -> "dict[str, dict]":
    """Every item of the Critic's partials by the reference a native rating
    names it with: ``<role>#F<k>`` for a role's k-th finding and ``<role>#O<k>``
    for its k-th observation, counted from 1 in the partial's order.

    By partial position because the merged ids (``R-n``) do not exist until
    consolidation assigns them, and the native rating is written before it."""
    refs: "dict[str, dict]" = {}
    for partial in partials:
        role = partial.get("role")
        if not _nonempty_str(role):
            continue
        for kind, key in (("F", "findings"), ("O", "observations")):
            for k, item in enumerate(partial.get(key) or [], start=1):
                if isinstance(item, dict):
                    refs[f"{role}#{kind}{k}"] = item
    return refs


def validate_native_partial(data, native_count: int, critic_refs) -> tuple[bool, str]:
    """Validate the native review's rated list: a reviewer partial
    (:func:`validate_partial`) under role :data:`NATIVE_ROLE` in which each of
    the native text's ``native_count`` findings is answered exactly once.

    An item rated BLOCKING is a ``findings`` entry with ``severity:
    blocking``; anything else is an ``observations`` entry. Each carries
    ``native_index`` (1-based, the brief's ``native #k``) and may carry
    ``duplicate_of``, a reference in ``critic_refs`` (:func:`critic_item_refs`)
    to the Critic item it repeats. It keeps its own rating either way: where
    the two instruments rate one defect differently, the higher rating stands,
    as it does across the Critic's own duplicate partials.

    Strict, because the wrapper reads this refusal and rewrites the file
    before it submits: an unanswered native finding would read as rated and
    harmless, and a doubled one as two."""
    ok, why = validate_partial(data)
    if not ok:
        return False, why
    if data["role"] != NATIVE_ROLE:
        return False, f"role {data['role']!r} is not the native review's ({NATIVE_ROLE!r})"
    if data.get("resolutions"):
        return False, "a native partial carries no 'resolutions': it rates its own findings, never prior ones"
    seen: "dict[int, str]" = {}
    for key in ("findings", "observations"):
        for idx, item in enumerate(data.get(key) or []):
            where = f"{key[:-1]}[{idx}]"
            if key == "findings" and item.get("severity") != "blocking":
                return False, (
                    f"{where} is rated {item.get('severity')!r}: a native item is rated blocking "
                    "(a finding) or not (an observation), nothing between"
                )
            if item.get("goal") not in NATIVE_GOALS:
                return False, f"{where} goal {item.get('goal')!r} is not one of {list(NATIVE_GOALS)}"
            index = item.get("native_index")
            if not isinstance(index, int) or isinstance(index, bool):
                return False, f"{where} 'native_index' {index!r} is not a whole number"
            if not 1 <= index <= native_count:
                return False, (
                    f"{where} names native #{index}, which does not exist: the text holds "
                    f"{native_count} finding(s), numbered from 1"
                )
            if index in seen:
                return False, f"native #{index} is answered twice, in {seen[index]} and {where}"
            seen[index] = where
            dup = item.get("duplicate_of")
            if dup is not None and not isinstance(dup, str):
                return False, f"{where} 'duplicate_of' must be one reference string, not {type(dup).__name__}"
            pinned = item.get(DUPLICATE_KEY)
            if pinned is not None and _pinned_key(pinned) is None:
                return False, f"{where} '{DUPLICATE_KEY}' is not [goal, name, [files]]"
            # A pinned reference names its item by identity (`submit` pinned
            # it), so a reviewer who rewrote its partial since cannot make it
            # name another item; an unpinned one is checked by position.
            if dup is not None and pinned is None and dup not in critic_refs:
                return False, f"{where} 'duplicate_of' {dup!r} names no item of the Critic's partials"
    missing = [f"#{n}" for n in range(1, native_count + 1) if n not in seen]
    if missing:
        return False, f"native {', '.join(missing)} not answered: rate every native finding once"
    return True, ""


#: The key ``submit`` writes beside a native item's ``duplicate_of``: the
#: merge key (:func:`_item_key`) of the Critic item the reference named when
#: the list was checked, as ``[goal, name, [files]]``.
DUPLICATE_KEY = "duplicate_key"


def _pinned_key(raw) -> "tuple | None":
    """A ``duplicate_key`` as the merge-key tuple, or ``None`` when malformed."""
    if (isinstance(raw, list) and len(raw) == 3 and all(isinstance(x, str) for x in raw[:2])
            and isinstance(raw[2], list) and all(isinstance(x, str) for x in raw[2])):
        return (raw[0], raw[1], tuple(raw[2]))
    return None


def pin_native_references(data: dict, partials: "list[dict]") -> dict:
    """``data`` with each ``duplicate_of`` pinned to the identity of the item
    it names now (:data:`DUPLICATE_KEY`). A reference is a position in a
    reviewer's partial, and consolidation reads the partials again later: a
    reviewer that rewrote its partial in between would shift every position
    after the change, and a reference could come to name another item — a
    native BLOCKING absorbed into an unrelated Critic blocker as an annotation,
    its own defect gating nothing. :func:`merge_native` merges by the pin."""
    refs = critic_item_refs(partials)
    pinned = dict(data)
    for key in ("findings", "observations"):
        items = []
        for item in data.get(key) or []:
            target = refs.get(item.get("duplicate_of")) if isinstance(item, dict) else None
            if target is not None:
                goal, name, files = _item_key(target)
                item = {**item, DUPLICATE_KEY: [goal, name, list(files)]}
            items.append(item)
        pinned[key] = items
    return pinned


def _item_key(item: dict) -> tuple:
    """The merge key :func:`merge_findings` and :func:`merge_observations` give
    a partial item, so a native reference finds the merged entry it became
    whatever consolidation did to it in between (a note demoted, a warning
    promoted)."""
    files = [x for x in (item.get("files") or []) if isinstance(x, str) and x.strip()]
    return (item.get("goal"), item.get("name"), tuple(files))


def _load_native_partial(prawduct_dir: Path, manifest: dict,
                         partials: "list[dict]") -> "tuple[dict | None, str | None]":
    """``(list, None)``: the round's ``native`` partial when it is there and
    still a rated list this round can take (``native_review.check_rated_list``);
    ``(None, reason)`` when one is there and is not; ``(None, None)`` when
    none is. Never a refusal: a bad list costs its rating, not the Critic's
    round. The reason goes on the fact (``unrated_reason``), which a reader
    opens, as well as to stderr, which a hook-run consolidation loses."""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    path = partial_path(prawduct_dir, NATIVE_ROLE, manifest["id"])
    if not path.is_file():
        return None, None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        why = f"it was not read ({exc})"
    else:
        ok, why = native_review.check_rated_list(prawduct_dir, manifest, data, partials)
        if ok:
            return data, None
    print(f"critic-consolidate: the native rated list was not merged — {why}", file=sys.stderr)
    return None, why


#: Which way a native item was rated, as the fact records it.
NATIVE_RATINGS = ("blocking", "observation")


def merge_native(findings: "list[dict]", observations: "list[dict]", partial: dict,
                 keys: "dict[str, tuple]", *, verify: bool = False) -> "tuple[int, int]":
    """Merge a rated native list into the fact's merged ``findings`` and
    ``observations``, in place (#1355 decision 2).

    An item rated BLOCKING gates like a Critic BLOCKING finding (owner ruling
    2026-12-23, after the calibration in
    ``.prawduct/research/native-review-rating/``): it joins ``findings`` under
    the next ``R-n`` with ``source: native``, so the coverage gate holds the
    round and a verify pass resolves it by that id. One that names a Critic
    item already BLOCKING adds nothing to gate, so it only annotates that
    entry, which gains a ``native`` list of ``{index, rating}``. One that names
    a Critic item rated lower is its own BLOCKING finding, its
    ``duplicate_of`` naming the Critic item's id, so the Critic's rating stays
    as the Critic wrote it.

    An item rated observation that names a Critic item annotates it the same
    way; any other joins ``observations`` with ``source: native``, its
    ``native_index`` and its ``rating``, under the next ``O-n`` — except on a
    ``verify`` pass, where an observation must judge a named fix
    (:func:`scope_verify_observations`) and a native one judges none, so it is
    dropped. A reference resolves by its pin (:data:`DUPLICATE_KEY`) when it
    has one, else by ``keys``, each Critic reference's merge key
    (:func:`_item_key`) as the partials stand. Returns how many items named a
    Critic item the record still holds — an item naming one that consolidation
    dropped stands alone, and is not counted — and how many observations a
    verify pass dropped."""
    merged = dropped = 0
    by_key = {}
    for entry in (*findings, *observations):
        by_key.setdefault((entry.get("goal"), entry.get("title"), tuple(entry.get("files") or [])), entry)
    for rating, items in (("blocking", partial.get("findings")), ("observation", partial.get("observations"))):
        for item in items or []:
            pinned = _pinned_key(item.get(DUPLICATE_KEY))
            target = by_key.get(pinned if pinned is not None else keys.get(item.get("duplicate_of")))
            if target is not None:
                merged += 1
                if rating == "observation" or target.get("severity") == "blocking":
                    target.setdefault("native", []).append({"index": item["native_index"], "rating": rating})
                    continue
            entry = {
                "goal": item["goal"],
                "title": item["name"],
                "recommendation": item["recommendation"],
                "source": NATIVE_ROLE,
                "native_index": item["native_index"],
                "rating": rating,
            }
            files = [x for x in (item.get("files") or []) if isinstance(x, str) and x.strip()]
            if files:
                entry["files"] = files
            if rating == "blocking":
                if target is not None:
                    entry["duplicate_of"] = target.get("fid") or target.get("oid")
                findings.append({"fid": f"R-{len(findings) + 1}", "severity": "blocking", **entry})
            elif verify:
                dropped += 1
            else:
                entry["oid"] = f"O-{len(observations) + 1}"
                observations.append(entry)
    return merged, dropped


def _validate_read_record(data: dict) -> tuple[bool, str]:
    """The read record's keys on a manifest: ``read_full`` and ``read_blocking``
    (what this review rates, each a list of paths, no path in both, written only
    at the boundary stage, because only a boundary review's ratings are sorted
    by), ``files_blocking_only`` (exactly ``read_blocking``'s files) with
    ``files_shape_reopened`` (a subset of it), ``read_sort`` (an object
    holding exactly the three class lists, pairwise disjoint), and
    ``files_carried`` (:func:`_validate_carried`)."""
    full, blocking = data.get(gates.READ_FULL_KEY), data.get(gates.READ_BLOCKING_KEY)
    for key, value in ((gates.READ_FULL_KEY, full), (gates.READ_BLOCKING_KEY, blocking)):
        if value is not None and not _str_list(value):
            return False, f"'{key}' must be a list of non-empty strings or null"
    if full is not None or blocking is not None:
        if stage_of_manifest(data) != STAGE_BOUNDARY:
            return False, (
                f"'{gates.READ_FULL_KEY}'/'{gates.READ_BLOCKING_KEY}' record what a boundary "
                f"review rated, and this manifest is not at the boundary stage"
            )
        both = set(full or []) & set(blocking or [])
        if both:
            return False, (
                f"{sorted(both)} rated both on every goal and BLOCKING-only: "
                f"'{gates.READ_FULL_KEY}' and '{gates.READ_BLOCKING_KEY}' must be disjoint"
            )
    blocking_only = data.get(FILES_BLOCKING_ONLY_KEY)
    reopened = data.get(FILES_SHAPE_REOPENED_KEY)
    for key, value in ((FILES_BLOCKING_ONLY_KEY, blocking_only), (FILES_SHAPE_REOPENED_KEY, reopened)):
        if value is not None and not _str_list(value):
            return False, f"'{key}' must be a list of non-empty strings or null"
    if blocking_only is not None:
        # Consolidation holds a finding on these files to BLOCKING, so a file
        # here that this review does not record as read BLOCKING-only would be
        # narrowed with nothing on the record to say so.
        if sorted(blocking_only) != sorted(blocking or []):
            return False, (
                f"'{FILES_BLOCKING_ONLY_KEY}' must name exactly the files "
                f"'{gates.READ_BLOCKING_KEY}' records"
            )
    if reopened is not None and not set(reopened) <= set(blocking_only or []):
        return False, (
            f"'{FILES_SHAPE_REOPENED_KEY}' names {sorted(set(reopened) - set(blocking_only or []))}, "
            f"which '{FILES_BLOCKING_ONLY_KEY}' does not: only a file read for BLOCKING only reopens"
        )
    sort = data.get(gates.READ_SORT_KEY)
    if sort is not None:
        if not (
            isinstance(sort, dict) and sorted(sort) == sorted(gates.READ_CLASSES)
            and all(_str_list(v) for v in sort.values())
        ):
            return False, (
                f"'{gates.READ_SORT_KEY}' must map exactly {list(gates.READ_CLASSES)} "
                "to lists of non-empty strings, or be null"
            )
        seen: "set[str]" = set()
        for paths in sort.values():
            if seen & set(paths):
                return False, f"'{gates.READ_SORT_KEY}' puts {sorted(seen & set(paths))} in two classes"
            seen |= set(paths)
    return _validate_carried(data, sort)


def _validate_carried(data: dict, sort: "dict | None") -> tuple[bool, str]:
    """``files_carried``: a list of paths, only on a carried repeat
    (``span_reason`` :data:`gates.SPAN_FULL_CARRIED`), each a changed file of the
    interval that the review does not rate and that its read sort calls
    unchanged. An edge counts these files as covered, so a carried file the
    sort did not vouch for would be covered by nothing."""
    key = coverage_algebra.FILES_CARRIED_KEY
    carried = data.get(key)
    if carried is None:
        return True, ""
    if not _str_list(carried):
        return False, f"'{key}' must be a list of non-empty strings or null"
    if data.get("span_reason") != gates.SPAN_FULL_CARRIED:
        return False, (
            f"'{key}' is written only by a carried repeat "
            f"(span_reason '{gates.SPAN_FULL_CARRIED}'), and this manifest's is "
            f"{data.get('span_reason')!r}"
        )
    problems = (
        (set(carried) & set(data.get("files_reviewed") or []), "are also rated"),
        (set(carried) - set(data.get("files_changed") or []), "are not changed files of the interval"),
        (set(carried) - set((sort or {}).get(gates.READ_UNCHANGED) or []),
         "are not unchanged in the read sort"),
    )
    for paths, why in problems:
        if paths:
            return False, f"'{key}' names {sorted(paths)}, which {why}"
    return True, ""


def validate_manifest(data) -> tuple[bool, str]:
    """Validate the dispatch manifest (v3 shape — written by ``begin_review``
    only).

    Required: ``id``, verbose ``mode``, ``mode_chosen_by``, ``roster``,
    ``roster_chosen_by``, ``rendezvous`` (one ``{partial, started}`` entry per
    roster role — the resolved write paths, so no instruction surface has to
    spell the filename shape), ``commit_reviewed``, ``base_tree``, ``head_tree``,
    non-empty ``files_reviewed``, ``files_changed`` (a list, possibly empty —
    a same-tree verify-resolutions pass legitimately changes nothing).
    Nullable: ``base_commit``/``head_commit`` (a prior review of a dirty tree
    has no commit), ``chunks``/``chunks_proposed`` (lists of ids),
    ``tier``/``scope``/``scope_chosen_by``/``chunk`` (a pre-``chunks``
    manifest's bare id)/``model``/
    ``base_reviewed``, ``reviewer_model`` (the model a reviewer is dispatched
    on; null for no override), ``dispatch_directives`` (a list, possibly empty,
    written only beside a reviewer model), ``worktree``/``branch`` (visibility fields; ``branch`` is
    None on a detached HEAD — PDT-WT9K). Optional and typed: ``stage``
    (``inner``/``boundary`` — the severity rule keys on it), ``judgeable_files``,
    ``chunk_type`` and ``signals`` (the code-rendered reviewer line), absent
    only on a manifest written before they existed; ``slow_tests`` and
    ``slow_tests_left_out`` (the test-economy evidence ``signals`` renders),
    absent when the ledger timed no changed test as slow; ``read_full``,
    ``read_blocking``, ``read_sort`` and ``files_carried``
    (:func:`_validate_read_record`).

    The v2 (model-written) manifest shape carries none of the v3 interval
    fields, so it fails here loudly — a stale cached skill hand-authoring a
    manifest can no longer produce something consolidation trusts (CRT-W2NV
    regression pin).
    """

    if not isinstance(data, dict):
        return False, "manifest is not a JSON object"
    mode = data.get("mode")
    if not isinstance(mode, str) or mode not in gates._CRITIC_MODE_VALUES:
        return False, (
            f"'mode' must be a verbose persistence string "
            f"({sorted(gates._CRITIC_MODE_VALUES)}), got {mode!r}"
        )
    for req in ("id", "mode_chosen_by", "roster_chosen_by", "commit_reviewed",
                "base_tree", "head_tree"):
        if not _nonempty_str(data.get(req)):
            return False, f"missing/empty '{req}'"
    if not _nonempty_str_list(data.get("roster")):
        return False, "missing 'roster' (non-empty list of role names)"
    # The id and every role become filename components of the rendezvous paths.
    # Refused here rather than at the paths: a validator returns a verdict the
    # caller can name, while a raise inside path construction would turn a
    # malformed record into a crash on the session-end backstop's read.
    for label, value in [("id", data["id"])] + [
        ("roster entry", r) for r in data["roster"]
    ]:
        # The RAW value, not a stripped copy: what is checked has to be what
        # becomes the filename, or the check grades a string nothing writes.
        if not _path_component_safe(value):
            return False, (
                f"{label} {value!r} is not usable as a filename component "
                "(no '/', '\\' or '..')"
            )
    rendezvous = data.get("rendezvous")
    if not isinstance(rendezvous, dict):
        return False, (
            "missing 'rendezvous' (per-role partial/started paths). A manifest "
            "without it was written by a hook older than this one. If this is the "
            "PENDING review, the sequence is: reload the plugin (/reload-plugins, "
            "or restart the session), then `prawduct-hook critic-end` to abandon "
            "it, then dispatch again — a bare re-dispatch is refused while the "
            "marker is live, so the abandon step is not optional. If this is a "
            "RESTORED review, no dispatch can record it: a dispatch reviews the "
            "tree now, not what that review read"
        )
    if sorted(rendezvous) != sorted(data["roster"]):
        return False, (
            f"'rendezvous' covers {sorted(rendezvous)} but the roster is "
            f"{sorted(data['roster'])} — every role needs exactly one entry"
        )
    for role, entry in rendezvous.items():
        if not isinstance(entry, dict):
            return False, f"rendezvous[{role!r}] is not an object"
        for key in ("partial", "started"):
            if not _nonempty_str(entry.get(key)):
                return False, f"rendezvous[{role!r}] missing/empty {key!r}"
    if not _nonempty_str_list(data.get("files_reviewed")):
        return False, "missing 'files_reviewed' (non-empty list)"
    if not _str_list(data.get("files_changed")):
        return False, "'files_changed' must be a list of non-empty strings"
    # Optional, not required: a manifest restored from before the subject/oracle
    # split carries no oracle set, and refusing it would strand a review that
    # can still be consolidated honestly. Typed when present, because it reaches
    # the fact and a reader that walks it must not meet a non-string.
    if data.get("files_oracle") is not None and not _str_list(data.get("files_oracle")):
        return False, "'files_oracle' must be a list of non-empty strings or null"
    # Read by a bounded cumulative's reviewer, never rated on its own merits. Typed for the
    # same reason as the oracle: a reviewer walks it.
    if data.get("files_context") is not None and not _str_list(data.get("files_context")):
        return False, "'files_context' must be a list of non-empty strings or null"
    if data.get("files_since_anchor") is not None and not _str_list(data.get("files_since_anchor")):
        return False, "'files_since_anchor' must be a list of non-empty strings or null"
    # The chunks the review names and the code's proposal (ST8). Optional, as a
    # manifest restored from before the fields still consolidates (its fact then
    # carries the bare `chunk` it was written with, which
    # `plan_status.fact_chunks` reads); typed when present, because `chunks`
    # reaches the fact `plan_status.chunk_states` certifies from. The manifest
    # no longer writes `chunk`, and beside `chunks` nothing reads one, so it is
    # not cross-checked — only typed, below, for the pre-`chunks` manifest.
    for key in ("chunks", "chunks_proposed"):
        if data.get(key) is not None and not _str_list(data.get(key)):
            return False, f"'{key}' must be a list of non-empty strings or null"
    # The route of each named chunk (#1141). Optional, as a manifest written
    # before the fields still consolidates and its rows say the route is not
    # recorded; typed when present, because the route text reads them.
    if data.get("chunks_declared") is not None and not isinstance(data.get("chunks_declared"), bool):
        return False, "'chunks_declared' must be a boolean or null"
    evidence_map = data.get("chunks_evidence")
    if evidence_map is not None and not (
        isinstance(evidence_map, dict)
        and all(_valid_chunk_evidence(k, v) for k, v in evidence_map.items())
    ):
        return False, (
            "'chunks_evidence' must map a chunk id to "
            "{paths: [str], paths_more: int, commits: [str]} or be null"
        )
    for opt in ("base_commit", "head_commit", "tier", "scope", "scope_chosen_by",
                "scope_unresolved_cause", "scope_reason", "base_extended_from", "chunk", "model", "base_reviewed", "worktree", "branch",
                "chunk_type", "signals", "dispatch_tree", "reviewer_model",
                "bounded_from", "span_reason", "release_anchor", coverage_algebra.VERIFIES_KEY):
        val = data.get(opt)
        if val is not None and not _nonempty_str(val):
            return False, f"'{opt}' must be a non-empty string or null"
    # The review a verify pass anchored to. Optional, as a manifest written
    # before the field still consolidates (its fact then links by tree); only a
    # verify pass may carry one, because the readers follow it as "the review
    # this pass verifies" whatever the fact's mode.
    if data.get(coverage_algebra.VERIFIES_KEY) is not None and (
        mode != MODE_TOKEN_TO_VERBOSE["verify-resolutions"]
    ):
        return False, (
            f"'{coverage_algebra.VERIFIES_KEY}' names a verified review, which only a "
            f"verify-resolutions manifest records (mode is {mode!r})"
        )
    # Optional for the same reason `files_oracle` is — a manifest restored from
    # before the field existed still consolidates — and typed because the value
    # reaches the fact and the severity rule keys on it: a misspelt stage must
    # fail here, not read as "neither stage" downstream.
    # The reviewer's directives, rendered at dispatch when a reviewer model is
    # set. Typed because a handed-off reviewer reads each entry as an
    # instruction; an empty list is a mode owed none.
    if data.get("dispatch_directives") is not None and not _str_list(data.get("dispatch_directives")):
        return False, "'dispatch_directives' must be a list of non-empty strings or null"
    # The paired native review's block, when a development build's boundary
    # review wrote one. Validated because the coordinator hands its arguments to
    # the host verbatim: a manifest carrying a writing flag or a reserved level
    # must fail here, not run.
    if "native_review" in data:
        ok, reason = _validate_native_review(data["native_review"])
        if not ok:
            return False, reason
    # A cumulative's span. Optional, as a manifest from before the field still
    # consolidates; typed, because `bounded` without its frontier is a fact
    # nobody could trace back to the review it extends.
    span = data.get("span")
    if span is not None and span not in SPAN_VALUES:
        return False, f"'span' must be one of {sorted(SPAN_VALUES)} or null, got {span!r}"
    if span == SPAN_BOUNDED and not _nonempty_str(data.get("bounded_from")):
        return False, "'bounded_from' must name the frontier review when 'span' is bounded"
    stage = data.get("stage")
    if stage is not None and stage not in STAGE_VALUES:
        return False, f"'stage' must be one of {sorted(STAGE_VALUES)} or null, got {stage!r}"
    # What a boundary review rates, and a repeat's sort. Optional, as a manifest
    # from before the keys still consolidates (its fact then records nothing as
    # read); typed and disjoint, because a later repeat sorts files by them.
    ok, reason = _validate_read_record(data)
    if not ok:
        return False, reason
    judgeable = data.get("judgeable_files")
    if judgeable is not None and (
        not isinstance(judgeable, int) or isinstance(judgeable, bool) or judgeable < 0
    ):
        return False, "'judgeable_files' must be a non-negative integer or null"
    return True, ""


# ---------------------------------------------------------------------------
# Pending-state inspection — read-only, no git. The session-end backstop
# uses this to decide self-heal vs. block-naming-the-missing-reviewer without
# re-implementing the read.
# ---------------------------------------------------------------------------


#: The four ways the manifest file can present itself, as
#: :func:`manifest_condition` reports them. ``pending_state`` collapses the
#: middle two into its own ``"unreadable"`` — see that function for why the
#: collapse is right THERE and wrong in a message.
MANIFEST_ABSENT = "absent"
MANIFEST_CORRUPT = "corrupt"
MANIFEST_STALE_SCHEMA = "stale-schema"
MANIFEST_VALID = "valid"
#: The fifth value, and it lives HERE rather than at a call site. A caller whose
#: classify call raised needs a word for "could not tell", and letting
#: ``cmd_stop`` invent one locally re-opens in miniature the exact split this
#: module exists to close (a vocabulary is not shared by being mostly shared).
#: :func:`manifest_condition` never returns it; only a caller that caught an
#: exception does.
MANIFEST_UNKNOWN = "unknown"

#: A validation reason can be a paragraph. ``validate_manifest``'s
#: ``missing 'rendezvous'`` branch — the shape a pre-3.3.4 archive actually has —
#: runs ~700 characters and prescribes its OWN recovery sequence. Embedded
#: mid-sentence in an operator message that then gives a different remedy, that
#: is one disk with two recovery stories, which is the defect this module exists
#: to end, arriving through a borrowed string instead of a re-derived fact.
#: Message surfaces take :func:`short_detail`; logs and tests can have it whole.
_DETAIL_MAX_CHARS = 120


#: The excuse a message prints when the manifest cannot lend it a review id.
#: One string because it is one fact ("this disk has no id to name"), and the
#: three notices that print it had each spelled their own — which is how they
#: also each grew their own READ of the manifest to decide it.
MANIFEST_ID_UNAVAILABLE = "(id unavailable — no usable dispatch manifest)"


def manifest_review_id(prawduct_dir: Path) -> str:
    """The review id an operator message names, or the one excuse for lacking it.

    **Built as a class rather than closed site by site.** Three notices
    hand-read the manifest for its `id`, each under its own `except`;
    the widening that made an undecodable manifest classifiable instead of fatal
    reached the classifier and none of them, so one tracebacked and the other
    two silently lost the reading they were about to print (the read ran BEFORE
    `pending_roster_reading` and took its exception with it).

    Never raises for a disk: :func:`manifest_condition` classifies every one,
    and a STALE-SCHEMA record is still asked for its id — no claim is made about
    how often that field is there (the v2 shape #676 reports has none); asking
    costs nothing and naming the review is the whole job here.
    """
    _condition, _detail, manifest = manifest_condition(prawduct_dir)
    if isinstance(manifest, dict) and _nonempty_str(manifest.get("id")):
        return manifest["id"]
    return MANIFEST_ID_UNAVAILABLE


def short_detail(detail: str) -> str:
    """A message-safe one-clause form of a validation reason.

    Keeps the first sentence/clause and hard-caps the length, so a reason that
    carries its own embedded remedy cannot smuggle it into a surface that is
    about to name a different one. Returns ``""`` unchanged for no detail.
    """
    if not detail:
        return ""
    first = detail.split("\n", 1)[0].strip()
    # Cut at the first sentence end that is not a version dot ("v3.2.6").
    for end in (". ", "; "):
        head, sep, _rest = first.partition(end)
        if sep and len(head) >= 20:
            first = head
            break
    if len(first) > _DETAIL_MAX_CHARS:
        first = first[: _DETAIL_MAX_CHARS - 1].rstrip() + "…"
    return first


def anything_worth_keeping(prawduct_dir: Path) -> tuple[bool, str]:
    """Is there reviewer output here worth preserving, and the clause saying so.

    **The one home for the keep-or-discard VERDICT**, added because routing the
    *reading* through one place turned out not to route this (#676 follow-up).
    Five surfaces compose the shared reading; three were repointed at
    :func:`manifest_condition` and two kept a locally-authored tail — so a
    stale-schema manifest printed "any partials beside it are real reviewer
    output" and then, four lines later, "Nothing here is worth keeping". One
    message, both verdicts, discard last. The swept-marker variant is the worse
    of the two: the marker is gone, so that notice is the ONLY report the
    operator ever gets, and one told nothing was attached will not run
    ``critic-restore`` before the archive ring evicts the partials.

    A verdict authored beside a shared sentence is not shared by being adjacent
    to it. So this returns the verdict itself, and callers append the clause
    rather than composing their own.

    Two inputs, and the second is why hedging was not enough: the manifest's
    condition, and whether reviewer partials are actually on disk. A
    stale-schema manifest sitting ALONE has nothing to preserve, and a message
    promising a ``critic-restore`` handle there sends an operator looking for an
    archive with nothing in it.
    """
    condition, _detail, _manifest = manifest_condition(prawduct_dir)
    partials = [
        p for p in partials_dir(prawduct_dir).glob("*.json")
        if p.name != MANIFEST_NAME
    ] if partials_dir(prawduct_dir).is_dir() else []
    if condition == MANIFEST_VALID:
        # A VALID manifest is a real dispatched review, and that is worth
        # keeping whether or not a reviewer has reported yet: it records what
        # is being reviewed, its reviewers may still be writing, and
        # `critic-restore` restores the directory including the manifest. An
        # earlier cut of this counted only partials and so answered "nothing is
        # worth keeping" for a live review with an incomplete roster — which
        # `test_forcing_a_sweep_names_a_recovery_that_can_actually_be_run`
        # caught by losing its recovery instruction entirely. Reviewer output
        # and "is there a review here" are different questions; only the second
        # one licenses a discard.
        if partials:
            return True, (
                f"  A dispatched review is here with {len(partials)} reviewer partial(s) on\n"
                "  disk; the next dispatch archives rather than deletes them.\n"
            )
        return True, (
            "  A dispatched review is here — its reviewers have not reported yet, so\n"
            "  they may still be writing. The next dispatch archives it, never deletes.\n"
        )
    if not partials:
        return False, (
            "  No reviewer output is on disk — nothing here is worth keeping.\n"
        )
    if condition in (MANIFEST_STALE_SCHEMA, MANIFEST_CORRUPT):
        return True, (
            f"  {len(partials)} reviewer partial(s) ARE on disk and are real output. The next\n"
            "  dispatch archives them rather than deleting them, printing a\n"
            "  `critic-restore` handle as it goes — do not delete them by hand.\n"
        )
    # Absent manifest, partials present: orphaned reviewer output. Real, and
    # the only thing here — nothing describes it, so nothing else can.
    return True, (
        f"  {len(partials)} orphaned reviewer partial(s) are on disk with nothing\n"
        "  describing them; the next dispatch archives rather than deletes them.\n"
    )


def manifest_condition(prawduct_dir: Path) -> tuple[str, str, dict | None]:
    """What the manifest FILE is — the one home for that question.

    Returns ``(condition, detail, manifest)`` where ``condition`` is one of
    :data:`MANIFEST_ABSENT`, :data:`MANIFEST_CORRUPT`,
    :data:`MANIFEST_STALE_SCHEMA`, :data:`MANIFEST_VALID`; ``detail`` is the
    parse or validation reason (empty for absent/valid); and ``manifest`` is the
    parsed object when there was one to parse (``None`` for absent/corrupt), so
    a caller that wants the stale record's own fields does not re-read the file.

    **Why this is separate from :func:`pending_state`.** For DECIDING, corrupt
    and stale-schema are the same answer — neither can be consolidated, so
    ``pending_state`` is right to return ``"unreadable"`` for both and callers
    are right to branch on it. For TELLING SOMEONE, they are not remotely the
    same, and three surfaces had each re-derived the distinction on their own:
    the Stop hook's abandoned-review backstop said "unreadable or
    schema-invalid" (accurate), while :func:`pending_roster_reading` — the
    surface that ``critic-begin``'s refusal prints — said "no readable dispatch
    manifest … never recorded what it was reviewing … nothing here is worth
    keeping", which for a stale-schema manifest is three false clauses in a row.
    It is readable JSON; it *did* record ``commit_reviewed`` and
    ``files_reviewed``, in the schema of the version that wrote it; and its
    partials are worth enough that ``_archive_leftovers`` deliberately archives
    rather than deletes them, naming ``critic-restore`` as it goes. A message
    telling an operator to discard what the mechanism beside it is carefully
    preserving is the contradiction this function exists to end.

    That divergence is exactly what :func:`pending_roster_reading`'s docstring
    already forbids ("must not differ in what they say the on-disk state IS"),
    and it had recurred anyway — because the shared thing was the *reading*, and
    a reading cannot be shared for a distinction nobody had computed. So the
    classification lives in one function underneath all of them, and every
    surface derives from it instead of from its own read of the file.

    **Not a liveness check and not a wedge.** Verified rather than assumed
    (2026-08-22, #676): a stale-schema manifest with no marker does NOT block
    dispatch — ``begin_review`` sees ``"unreadable"``, which is neither
    ``active`` nor ``"complete"``, archives the leftovers under a recoverable
    ``unmanifested-<ts>-<token>`` name and proceeds. What the source report experienced
    as a wedge was the MARKER, which expires on its own TTL and which
    ``critic-end`` clears.
    """
    return classify_manifest_file(manifest_path(prawduct_dir))


def classify_manifest_file(mpath: Path) -> tuple[str, str, dict | None]:
    """:func:`manifest_condition` for a manifest that is not the pending one.

    **The classification's parse lives here** — `consolidate` keeps its own,
    which its comment argues — because the class this module kept reopening was
    never "which sites did we list": it was that each site had its own read.
    Closing it at enumerated sites left it alive in `restore_review`, whose path
    is built from the ARCHIVE root and so matches no `manifest_path(` search. A
    caller holding a path now has somewhere to bring it.
    """
    if not mpath.is_file():
        return MANIFEST_ABSENT, "", None
    try:
        manifest = json.loads(mpath.read_text())
    except (OSError, ValueError) as exc:
        # ValueError, not `json.JSONDecodeError` (#676): a manifest
        # that is not decodable UTF-8 raises `UnicodeDecodeError` out
        # of `read_text()`, which the narrower clause let through — so a
        # refusal that called this tracebacked instead of refusing, at the one
        # moment the caller is trying to explain a broken file. JSONDecodeError
        # is itself a ValueError, so the wider clause is a superset, not a swap.
        return MANIFEST_CORRUPT, str(exc), None
    if not isinstance(manifest, dict):
        # STALE-SCHEMA means "an older prawduct wrote this", and the readings
        # say so in those words. A file holding `null`, a number or a string
        # parses and fails validation like a v2 record does, but no prawduct
        # ever wrote it — telling an operator it came from an older version
        # sends them looking for an upgrade story that does not exist.
        _ok, reason = validate_manifest(manifest)
        return MANIFEST_CORRUPT, reason, None
    ok, reason = validate_manifest(manifest)
    if not ok:
        return MANIFEST_STALE_SCHEMA, reason, manifest
    return MANIFEST_VALID, "", manifest


def pending_state(prawduct_dir: Path) -> tuple[str, list[str]]:
    """Classify the on-disk consolidation state, purely by file presence.

    Returns ``(state, missing_roles)``:
      - ``("none", [])`` — no manifest: nothing pending.
      - ``("unreadable", [])`` — manifest present but not valid JSON/schema.
      - ``("incomplete", [roles])`` — manifest valid, some roster partials absent.
      - ``("complete", [])`` — manifest valid, every roster partial present on disk.

    "complete" means every partial FILE exists — it does NOT validate partial
    contents (that is :func:`consolidate`'s job). This is the cheap liveness
    read; the full fail-closed check happens at consolidation.

    **The ``"unreadable"`` collapse is deliberate and stays.** Corrupt JSON and a
    stale-schema record are one answer to the question this function is asked —
    *can this be consolidated?* — and every caller branches on that. The
    distinction they do NOT share is what to SAY about it, which lives in
    :func:`manifest_condition` (whose docstring holds the reasoning) and is
    consumed by the message surfaces. Widening this return vocabulary instead
    would have made four callers handle a case that changes none of their
    decisions.
    """
    condition, _detail, manifest = manifest_condition(prawduct_dir)
    if condition == MANIFEST_ABSENT:
        return "none", []
    if condition in (MANIFEST_CORRUPT, MANIFEST_STALE_SCHEMA):
        return "unreadable", []
    missing = [
        role
        for role in manifest["roster"]
        if not partial_path(prawduct_dir, role, manifest["id"]).is_file()
    ]
    if missing:
        return "incomplete", missing
    return "complete", []


def native_wait_reading(prawduct_dir: Path) -> "str | None":
    """What to say of a complete roster still waiting for its paired native
    review's rated list (``native_review.wait_sentence``), or ``None`` when it
    is not waiting. Beside :func:`pending_state` rather than inside it, for the
    reason its docstring gives: "complete" still answers whether the Critic's
    reviewers are in, and only what a surface SAYS changes while the round waits."""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    condition, _detail, manifest = manifest_condition(prawduct_dir)
    if condition != MANIFEST_VALID or not manifest.get("native_review"):
        return None
    deadline = native_review.native_wait(prawduct_dir, manifest)
    return None if deadline is None else native_review.wait_sentence(deadline)


def pending_roster_reading(prawduct_dir: Path) -> tuple[str, str]:
    """What a pending roster MEANS — the one home, for every surface that advises on one.

    Two functions compose advice from :func:`pending_state`: this module's
    :func:`active_dispatch_refusal` (a ``critic-begin`` that refuses) and the
    retained-marker notice in ``bin/prawduct-hook`` (a session boundary that
    kept a live marker). They should differ in what they tell the reader to DO
    — one is refusing a dispatch, the other is announcing a retention — and
    must not differ in what they say the on-disk state IS. They did: only one
    of them was taught the fact below, and the untaught one sits at the more
    dangerous surface.

    **The ``incomplete`` reading is why this is shared rather than duplicated.**
    A marker survives ``/clear`` while its review could still land
    (``lib/critic_marker`` states why: no session event proves a reviewer died).
    That makes this state reachable two ways — reviewers still writing, or a
    dispatcher that is gone — and only one of them is safe to act on. A message
    naming just the second reads as already-satisfied to someone who has *just*
    run ``/clear``, and the command it points at (``critic-end``) clears the
    marker, which lets the next dispatch archive partials that reviewers are
    still writing. So the reading carries both possibilities and the tell that
    separates them, and it carries them everywhere at once.

    **Being shared means being true at every surface, including the one that
    just acted.** ``critic_marker.boundary_sweep`` DOES release an expired
    marker whose roster is incomplete, and the notice reporting that release
    prints this same reading — so a flat "a ``/clear`` retains the marker"
    lands as "waiting is safe" directly above a paragraph explaining that the
    marker is gone. Every clause here names its condition for that reason. A
    new caller is a new place these sentences have to hold, and the check is to
    read the composed output as that surface's reader.

    Returns ``(state, reading)`` — deliberately NOT the ``missing`` role list.
    The reading already names the outstanding roles in prose, and a third
    element no caller consumed read as an obligation to use it; both call sites
    had bound it to ``_missing``. A caller that needs the roles programmatically
    should ask :func:`pending_state`, which is what this wraps.

    The reading is indented two spaces to match every caller's block, states
    only what is on disk, and deliberately names no command: the remedy is
    surface-specific and stays with the caller.

    **One ``state``, more than one reading (#676).** The returned ``state`` is
    still :func:`pending_state`'s four-value vocabulary, because that is what
    callers branch on — but ``"unreadable"`` covers two genuinely different
    disks and used to print one sentence that was false for one of them. A
    stale-schema manifest is readable and DID record what it was reviewing, so
    being told "no readable dispatch manifest" is simply wrong. The three cases
    now read differently and are classified in one place
    (:func:`manifest_condition`).

    **This describes the MANIFEST and nothing else.** It deliberately makes no
    keep-or-discard claim — that is :func:`anything_worth_keeping`, and the
    separation is load-bearing rather than tidy. A stale-schema reading that
    asserts partials beside it are real reviewer output, composed with a verdict
    computed from the actual disk, produces
    "…printing a `critic-restore` handle" directly above "No reviewer output is
    on disk", which is the same self-contradiction one layer in. The manifest's
    condition and whether reviewer output exists are two independent facts, and
    a sentence that answers both from one of them will be wrong whenever they
    disagree — an orphaned partial set with no manifest is exactly that disk.
    ``test_every_verdict_matches_the_disk`` is what caught it — and it is the
    one that could: its sibling ``test_no_composed_message_contradicts_itself``
    passes on this defect, because once the readings stopped making keep/discard
    claims "says both at once" became unreachable at the notices. It asserts the
    stronger property, that each verdict-bearing surface carries the exact clause
    :func:`anything_worth_keeping` returns for its disk and not the opposite
    disk's.
    """
    state, missing = pending_state(prawduct_dir)
    native_wait = native_wait_reading(prawduct_dir) if state == "complete" else None
    if native_wait:
        reading = f"  On disk: {native_wait}\n"
    elif state == "complete":
        reading = (
            "  On disk: every reviewer has reported. That review is FINISHED and needs\n"
            "  only consolidation.\n"
        )
    elif state == "incomplete":
        reading = (
            f"  On disk: still waiting on {', '.join(missing)}. Either those reviewers\n"
            "  are still running — consolidation fires as they finish, so wait — or the\n"
            "  session that dispatched them ended (a `/clear` keeps the marker while they\n"
            "  could still land, and releases it once the liveness window has passed).\n"
            "  If nothing lands, they are gone.\n"
        )
    else:
        # `state` is "none" (no manifest at all) or "unreadable" (corrupt or
        # stale-schema). Those are one decision and three different facts, so
        # the REMEDY stays shared while the sentence describing disk does not.
        # `manifest_condition` owns the distinction; see its docstring for the
        # three false clauses the single collapsed reading used to print.
        condition, detail, manifest = manifest_condition(prawduct_dir)
        if condition == MANIFEST_STALE_SCHEMA:
            # It parsed. Name what it still tells you, because that is what
            # decides whether the partials beside it are worth restoring —
            # and the archive step preserves them on exactly that bet.
            reviewed = manifest.get("commit_reviewed") if isinstance(manifest, dict) else None
            recorded = (
                f" It says it was reviewing {reviewed}."
                if isinstance(reviewed, str) and reviewed
                else ""
            )
            reading = (
                "  On disk: a dispatch manifest written by an OLDER PRAWDUCT — it parses,\n"
                f"  but not against this version's schema ({short_detail(detail)}).{recorded}\n"
                "  It cannot be consolidated.\n"
            )
        elif condition == MANIFEST_CORRUPT:
            reading = (
                f"  On disk: a dispatch manifest that is not valid JSON ({short_detail(detail)}) —\n"
                "  the write that produced it was interrupted. It cannot be consolidated.\n"
            )
        else:
            reading = (
                "  On disk: no dispatch manifest at all — a review set the marker but\n"
                "  never recorded what it was reviewing.\n"
            )
    return state, reading


def active_dispatch_refusal(
    prawduct_dir: Path, age_seconds: float | None, active: bool = True
) -> str:
    """The message a ``critic-begin`` prints when it refuses to displace a review
    that is still in flight.

    **Why the refusal exists.** ``critic-begin`` resets the partials directory
    (:func:`_archive_leftovers`; :func:`remove_partials` states why). That
    treatment is right for an *orphaned* leftover and catastrophic for a *live*
    review's: dispatching over one archives partials that may be complete,
    overwrites the manifest and re-stamps the marker, so a finished review —
    blocking findings included — leaves no fact and no ledger anchor until
    someone notices and restores it by name (``critic-restore``). Refusing costs
    one command; the alternative costs a whole review round.

    That second-order harm — a displaced review's straggler landing in the new
    review's directory and consolidating as it — is no longer possible, and this
    message no longer argues from it. A partial is keyed by review id and
    declares its ``dispatch_id``, so a straggler is named as foreign rather than
    merged. What survives is the first-order harm above, which is enough: this
    refusal exists to protect findings that have already been written.

    **This message is also the missing observability.** ``methodology/building.md``
    tells an agent whose review looks slow to "wait; if it fails, re-invoke", and
    nothing distinguished *in flight* from *dead* — so the guide's own failure
    path led into the destructive dispatch. The refusal is emitted at exactly the
    moment that judgment is being made, and answers it with the on-disk state
    rather than leaving it to a guess.
    """
    age_note = f"~{int(age_seconds // 60)}m ago" if age_seconds is not None else "recently"
    # The hand-read this replaces caught `json.JSONDecodeError`, so an
    # undecodable manifest — `UnicodeDecodeError`, a ValueError — escaped
    # through `begin_review` as a traceback, at the one moment the caller was
    # trying to explain a broken file. The read is `manifest_review_id`'s,
    # shared with the two boundary notices that carried the same defect.
    prior_id = manifest_review_id(prawduct_dir)
    # The READING is shared with the boundary retained-marker notice
    # (:func:`pending_roster_reading` says why); only the remedy below is local
    # to refusing a dispatch.
    state, situation = pending_roster_reading(prawduct_dir)
    if state == "complete" and native_wait_reading(prawduct_dir):
        situation += (
            "  Dispatching now would discard it. Wait for the native list, or close the round now\n"
            "  without it:\n"
            f"    prawduct-hook critic-consolidate {WITHOUT_NATIVE_FLAG}\n"
        )
    elif state == "complete":
        situation += (
            "  Dispatching now would discard it:\n"
            "    prawduct-hook critic-consolidate\n"
        )
    elif state == "incomplete":
        situation += "  If they are gone, that is `critic-end`, below.\n"

    # The remedy has to REACH the state that is refusing, and the two conditions
    # strand a caller differently. A live marker expires and `critic-end` clears
    # it. A complete roster with NO live marker does neither: consolidation
    # fail-closes without removing partials (its two `remove_partials` call sites
    # are `begin_review` — now behind this guard — and consolidate-on-success),
    # so a failed consolidate leaves a complete roster that `critic-end` cannot
    # touch and no TTL expires. Naming the marker's TTL there would be false, and
    # a refusal whose stated remedy does not work is worse than none.
    if active:
        escape = (
            "  If that review is genuinely dead, abandon it explicitly and re-dispatch:\n"
            "    prawduct-hook critic-end"
        )
        # "Wait it out" is only an escape where waiting reaches something. On a
        # COMPLETE roster this refusal does not turn on the marker at all — a
        # finished review is refused at any age — so naming the TTL there offers
        # a remedy that never arrives, and the situation above has already given
        # the one that does.
        if state != "complete":
            escape += (
                f"\n  The marker also stops blocking after "
                f"{critic_marker.CRITIC_ACTIVE_TTL_SECONDS // 60} minutes — though a `clear`"
                "\n  releases it only once nothing recoverable is attached to it."
            )
    else:
        escape = (
            "  No live marker — these partials are STRANDED, most likely by a\n"
            "  consolidation that failed (it leaves them in place so the fix can retry).\n"
            "  Consolidate them if the cause is fixable; `critic-end` will NOT clear this\n"
            "  state and nothing expires it. To discard them deliberately and dispatch\n"
            "  fresh — archiving first, never deleting outright:\n"
            "    prawduct-hook critic-discard\n"
            "  That archive is not a dead end: `prawduct-hook critic-restore <review-id>`\n"
            "  brings the discarded review back as itself, ready to consolidate."
        )
    opening = (
        f"refusing — a Critic review is already in flight in this "
        f"worktree ({prior_id}, dispatched {age_note}).\n"
        if active
        else f"refusing — a completed review's partials are still on disk ({prior_id}).\n"
    )
    # No "critic-begin:" prefix — the CLI renders this as `f"critic-begin: {reason}"`.
    return (
        opening
        + "  Dispatching now would archive its partials and overwrite its manifest, so\n"
        "  a finished review would leave no fact and no ledger anchor until someone\n"
        "  noticed and ran `prawduct-hook critic-restore` on it by name.\n"
        "\n"
        + situation
        + "\n"
        + escape
    )


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------


def merge_findings(partials: list[dict]) -> list[dict]:
    """Union every reviewer's findings into the fact-body shape,
    de-duplicated by ``(goal, name, files)`` keeping the highest severity,
    with sequential ``fid``s assigned in merge order (deterministic: roster
    order × each partial's findings order).

    Each partial finding ``{name, goal, severity, recommendation, files?,
    failed_tests?}`` maps to ``{fid, goal, severity, title, recommendation,
    files?, failed_tests?}`` — the
    reviewer's ``name`` becomes the fact ``title`` (the field the coverage
    algebra surfaces for unresolved blockers; the derived cache renders it
    as the record ``summary``). The ``fid`` is what resolution facts join on
    (D5) — a blocking finding without one could never be resolved, so the
    writer always assigns them.

    ``check`` is the control the finding is a firing of, derived here from
    the title token by :func:`control_checks.derive_check` and never written
    by a reviewer (#548). Absent, never ``null``, when the title opens with
    no registered token. A record-lint result brings its own
    (:func:`_lint_mark`).

    ``scope``, ``closure`` and ``members`` (#847 D1) are carried as
    :func:`finding_scope_fields` normalizes them, each absent when the
    reviewer gave none, so an old-shape finding merges byte-identically. A
    dropped part is said on stderr.
    """
    from . import control_checks  # noqa: PLC0415 — lazy, matching this module's other lib imports

    merged: dict[tuple, dict] = {}
    marks: dict[tuple, dict] = {}
    dropped: list[str] = []
    for partial in partials:
        for f in partial.get("findings", []):
            # Normalize optional attribution to non-empty string paths, so a
            # blank/non-string element collapses to no ``files`` exactly like
            # ``[]`` or an omitted key — the validator tolerates such elements
            # rather than fail-closing, and normalization happens here.
            files = [
                x for x in (f.get("files") or []) if isinstance(x, str) and x.strip()
            ]
            key = (f["goal"], f["name"], tuple(files))
            entry = {
                "goal": f["goal"],
                "severity": f["severity"],
                "title": f["name"],
                "recommendation": f["recommendation"],
            }
            if files:
                entry["files"] = files
            check = control_checks.derive_check(f["name"])
            if check is not None:
                entry["check"] = check
            tests = [t.strip() for t in (f.get("failed_tests") or [])]
            if tests:
                # What `_waive_inherited_failures` matches against the base run.
                entry["failed_tests"] = tests
            marks.setdefault(key, {}).update(_lint_mark(partial, f))
            scope_fields, warnings = finding_scope_fields(f)
            entry.update(scope_fields)
            dropped += warnings
            existing = merged.get(key)
            if existing is None or (
                _SEVERITY_RANK[f["severity"]] > _SEVERITY_RANK[existing["severity"]]
            ):
                merged[key] = entry
    _warn_dropped(dropped)
    findings = [{**entry, **marks[key]} for key, entry in merged.items()]
    for idx, entry in enumerate(findings, start=1):
        entry["fid"] = f"R-{idx}"
    return findings


#: The goal a record-lint result is filed under. It is the goal that owned the record
#: checks this pass once ran, kept so one check's history stays under one goal.
RECORD_LINT_GOAL = "Nothing Is Missing"

#: The pseudo-role the record-lint partial carries, and the ``source`` its
#: findings and observations are stamped with in the fact. No roster names this
#: role, so no reviewer partial can carry it: only consolidation can mint an
#: entry a later review treats as a prior record-lint result.
RECORD_LINT_SOURCE = "record-lint"


def _lint_mark(partial: dict, item: dict) -> dict:
    """What marks ``item`` as a record-lint result: ``source``, and the slug of
    the ``check`` that fired. Empty for a reviewer's item, whatever keys it
    wrote, because the role is what consolidation alone can mint. The merges
    put it on whichever duplicate stands: a result a reviewer also raised is
    still one the check fired on."""
    if partial.get("role") != RECORD_LINT_SOURCE:
        return {}
    mark = {"source": RECORD_LINT_SOURCE}
    if item.get("check"):
        mark["check"] = item["check"]
    return mark


_TRAILING_LINE_RE = re.compile(r":\d+$")


def _lint_identity(entry: dict) -> "tuple[str, str]":
    """A record-lint result's identity: its check and FILE, and its
    recommendation (every detail, in record-lint's order). A materially changed
    result changes the second half, so it is a new result.

    The line the title shows is not part of it. A file is edited throughout a
    build, so an answered result whose line merely moved would otherwise come back as new every time something above it changed.
    Two results of one check with identical details at different lines of one
    file therefore share an answer, which is the reading an owner who accepted
    one of them meant."""
    return (
        _TRAILING_LINE_RE.sub("", evidence.finding_title(entry)),
        entry.get("recommendation") or "",
    )


def answered_lint_results(store: "dict | None", scope: "str | None") -> dict:
    """``identity`` → a sentence naming the answer already given to an identical
    record-lint result, split by what that answer may suppress::

        {"warning": {identity: sentence}, "blocking": {identity: sentence}}

    **A WARNING is answered by the winning disposition (the greatest
    ``dispositions.answer_key``, the same in every clone) being an accept or a
    file** — the answers ``prior_dispositions`` hands a reviewer so it declines
    to re-raise. A ``fixed`` disposition answers nothing here: the lint still
    reporting the identical result is the evidence it was not fixed.

    **A BLOCKING result is answered only by a ``waived`` resolution fact**, the
    one record ``coverage_algebra.resolution_index`` accepts as clearing a
    blocker that was not fixed. A disposition never clears a blocker at the
    gate, owner ruling or not, so letting one suppress the re-raise would be a
    second, weaker way to clear one.

    Scoped like ``prior_dispositions``: with a scope, only reviews recorded
    under the same scope count.
    """
    from . import dispositions  # noqa: PLC0415 — lazy; keeps the import graph flat

    answered: dict = {"warning": {}, "blocking": {}}
    if not isinstance(store, dict) or store.get("status") == "error":
        return answered
    review_scope = {
        f.get("id"): (f.get("body") or {}).get("scope")
        for f in evidence.facts_of_kind(store, "review")
    }
    latest = dispositions.disposition_index(store)
    resolutions = dispositions.resolution_detail_index(store)
    for key, finding in evidence.findings_index(store).items():
        if finding.get("source") != RECORD_LINT_SOURCE:
            continue
        if scope is not None and review_scope.get(key[0]) != scope:
            continue
        identity = _lint_identity(finding)
        ref = f"{key[0]}/{key[1]}"
        if resolutions.get(key) in (
            dispositions.STATE_WAIVED, dispositions.STATE_WAIVED_INHERITED
        ):
            answered["blocking"].setdefault(
                identity, f"already waived by a resolution of {ref}"
            )
        fact = latest.get(key)
        body = (fact or {}).get("body") or {}
        action = body.get("action")
        if action == dispositions.ACCEPT:
            answered["warning"].setdefault(
                identity, f"already accepted as {ref}: {body.get('reason') or ''}".rstrip(": ")
            )
        elif action == dispositions.FILE:
            answered["warning"].setdefault(
                identity, f"already filed as {ref} ({body.get('backlog_id')})"
            )
    return answered


def record_lint_partial(manifest: dict, store: "dict | None" = None) -> dict:
    """The dispatch's ``record_lint`` results as a partial-shaped
    ``{findings, observations}``, rated for this review's stage.

    **This is where a blocking lint result gets its force.** No gate reads
    ``record_lint``: gates read the fact's ``findings``
    (``coverage_algebra.unresolved_blocking``). A reviewer used to relay each
    result into its partial, so the force arrived only through that relay; it
    arrives from here now, at the severity ``record_lint.SEVERITY`` assigns,
    and nothing depends on a reviewer restating a result the machine computed.

    **One entry per (check, place, severity), carrying every detail.** Several
    results of one check at one place would share a title, and the merge keys on
    the title: all but one detail was lost and the builder met one item per
    round. Details stay in record-lint's order, so the entry is the same on
    every run.

    Stage, as the protocol rates everything else: at the boundary every row
    stands; at the inner stage every result is an observation; and a
    ``verify-resolutions`` pass, whose observations must judge a named fix,
    carries none of them.

    **A result already answered is not re-raised** (``answered_lint_results``,
    over ``store``): it is carried as an observation naming the answer, which a
    ``verify-resolutions`` pass drops like any observation judging no fix.
    """
    from . import record_lint  # noqa: PLC0415 — lazy; keeps the import graph flat

    mode_token = mode_token_of(manifest.get("mode"))
    try:
        stage = stage_of_manifest(manifest)
    except ValueError:
        stage = STAGE_BOUNDARY  # an unknown mode rates at full severity: fail closed
    groups: dict = {}
    for item in record_lint.graded(manifest.get("record_lint")):
        severity = item["severity"]
        if stage == STAGE_INNER:
            severity = None
        group = groups.setdefault(
            (item["check"], item["where"], severity), {"details": [], "files": []}
        )
        detail = item["detail"] or "(no detail)"
        if detail not in group["details"]:
            group["details"].append(detail)
        if item["path"] and item["path"] not in group["files"]:
            group["files"].append(item["path"])
    answered = answered_lint_results(store, manifest.get("scope"))
    findings: list[dict] = []
    observations: list[dict] = []
    for (check, where, severity), group in groups.items():
        details = group["details"]
        entry = {
            "name": f"record-lint {check}: {where}",
            "goal": RECORD_LINT_GOAL,
            "recommendation": (
                details[0] if len(details) == 1
                else "; ".join(f"({n}) {d}" for n, d in enumerate(details, start=1))
            ),
        }
        # An entry's `check` counts a firing of that control, so a check that
        # gave no answer carries none: its title says which one it was.
        if where != "unchecked":
            entry["check"] = check
        if group["files"]:
            entry["files"] = list(group["files"])
        prior = None
        if severity is not None:
            prior = answered["blocking" if severity == "blocking" else "warning"].get(
                _lint_identity(entry)
            )
        if severity is not None and prior is None:
            findings.append({**entry, "severity": severity})
        elif mode_token != "verify-resolutions":
            if prior is not None:
                entry = {**entry, "recommendation": f"{entry['recommendation']} — {prior}"}
            observations.append(entry)
    return {"role": RECORD_LINT_SOURCE, "findings": findings, "observations": observations}


def demote_note_findings(partials: list[dict]) -> "tuple[list[dict], int]":
    """``partials`` with every finding rated ``note`` moved into its partial's
    ``observations`` (the same entry minus ``severity``), and how many moved.

    At every stage. A note is not a finding, so it is recorded where it gates
    nothing and is owed no disposition; a `verify-resolutions` pass then keeps
    it only if it judges a named fix, like any other observation there.
    """
    out: list[dict] = []
    moved = 0
    for partial in partials:
        keep, drop = [], []
        for f in partial.get("findings") or []:
            if isinstance(f, dict) and f.get("severity") == "note":
                drop.append({k: v for k, v in f.items() if k != "severity"})
            else:
                keep.append(f)
        if drop:
            moved += len(drop)
            partial = {
                **partial,
                "findings": keep,
                "observations": list(partial.get("observations") or []) + drop,
            }
        out.append(partial)
    return out, moved


def promote_rated_observations(
    partials: list[dict], narrowed: "frozenset[str] | set[str]" = frozenset()
) -> "tuple[list[dict], int]":
    """``partials`` with every observation rated ``warning`` moved into its
    partial's ``findings`` at that severity, and how many moved. One naming only
    files in ``narrowed`` (a narrowed repeat's ``files_blocking_only``) stays an
    observation: there a WARNING is not a finding, and lifting it only for
    :func:`narrow_blocking_only_findings` to demote it again would count a
    demotion consolidation never had to make.

    For a BOUNDARY dispatch only, where a WARNING is a finding. The validator
    tolerates a lesser ``severity`` on an observation and the merge drops it, so
    without this a rated WARNING parked in ``observations`` closed the review
    0/0 with its rating gone. Promoting fails toward the stricter reading and
    costs no round, where refusing the partial would cost one.
    """
    out: list[dict] = []
    moved = 0
    for partial in partials:
        keep, lift = [], []
        for o in partial.get("observations") or []:
            sev = o.get("severity")
            if isinstance(sev, str) and sev.strip().lower() == "warning" and not names_only(o, narrowed):
                lift.append({**o, "severity": "warning"})
            else:
                keep.append(o)
        if lift:
            moved += len(lift)
            partial = {
                **partial,
                "findings": list(partial.get("findings") or []) + lift,
                "observations": keep,
            }
        out.append(partial)
    return out, moved


#: A path with a reviewer's line reference on it (``src/x.py:42``,
#: ``src/x.py:42-50``), which names the same file for
#: :func:`narrow_blocking_only_findings`.
_LINE_SUFFIX = re.compile(r":\d+(?:-\d+)?$")


def named_files(entry: dict) -> "set[str]":
    """The files ``entry`` (a finding or an observation) names, a line reference
    stripped."""
    return {
        _LINE_SUFFIX.sub("", x.strip())
        for x in ((entry.get("files") or []) if isinstance(entry, dict) else [])
        if isinstance(x, str) and x.strip()
    }


def names_only(entry: dict, files: "set[str]") -> bool:
    """True when ``entry`` (a finding or an observation) names at least one file
    and every file it names is in ``files``, a line reference stripped."""
    named = named_files(entry)
    return bool(named) and named <= files


def narrow_blocking_only_findings(
    partials: list[dict], blocking_only: "list[str]"
) -> "tuple[list[dict], int]":
    """``partials`` with every finding rated below BLOCKING whose files are all
    in ``blocking_only`` moved into its partial's ``observations`` (the same
    entry minus ``severity``), and how many moved.

    A narrowed repeat ``cumulative`` asks of a file a boundary review already
    read only whether its change ships something broken
    (:func:`narrowed_cumulative_directive`). The directive alone is the weakest
    form of that rule, so it is enforced here. A BLOCKING finding stands on any
    file; a finding naming a file outside the list, or no file at all, stands
    at its rating, because nothing says it is about the narrowed files alone.
    """
    narrowed = set(blocking_only)
    out: list[dict] = []
    moved = 0
    for partial in partials:
        keep, drop = [], []
        for f in partial.get("findings") or []:
            if isinstance(f, dict) and f.get("severity") != "blocking" and names_only(f, narrowed):
                drop.append({k: v for k, v in f.items() if k != "severity"})
            else:
                keep.append(f)
        if drop:
            moved += len(drop)
            partial = {
                **partial,
                "findings": keep,
                "observations": list(partial.get("observations") or []) + drop,
            }
        out.append(partial)
    return out, moved


def observation_about(observation: dict) -> "tuple[str, str] | None":
    """The ``(review_id, fid)`` an observation says it judges the fix of, or
    ``None`` when it names none usable. ``fid`` may be a finding's ``R-n`` or an
    observation's ``O-n``."""
    about = observation.get("about")
    if not isinstance(about, dict):
        return None
    review_id, fid = about.get("review_id"), about.get("fid")
    if _nonempty_str(review_id) and _nonempty_str(fid):
        return review_id.strip(), fid.strip()
    return None


def scope_verify_observations(partials: list[dict], store: dict) -> "tuple[list[dict], int]":
    """``partials`` with every observation dropped that does not judge a named
    fix, and how many were dropped.

    A ``verify-resolutions`` pass exists to say whether named fixes held. An
    observation about anything else in the fix delta (a name, prose, a test's
    shape) is what the builder then fixes, which moves the tree and buys the
    next verify round: measured on sibling repos on 3.7.x, about a third of the
    verify rounds with nothing open to verify followed another verify pass.
    The boundary review still reads in full a file no boundary review on the
    branch has read, and asks BLOCKING of one it has. Dropping, not refusing,
    because an observation is advice: a malformed one must never cost the
    round that carried it.

    Kept: an observation whose ``about`` names a finding or an observation the
    store records.
    """
    targets = set(evidence.findings_index(store)) | set(evidence.observations_index(store))
    scoped: list[dict] = []
    dropped = 0
    for partial in partials:
        observations = partial.get("observations") or []
        kept = [o for o in observations if observation_about(o) in targets]
        dropped += len(observations) - len(kept)
        scoped.append({**partial, "observations": kept} if observations else partial)
    return scoped, dropped


def merge_observations(partials: list[dict]) -> list[dict]:
    """Union every reviewer's observations into the fact-body shape,
    de-duplicated by ``(goal, name, files)`` with sequential ``oid``s assigned
    in merge order.

    Deliberately the same rules as :func:`merge_findings`, minus severity:
    same dedupe key, same ``name`` → ``title`` rename, same deterministic
    ordering, so one mental model covers both arrays. The id namespace is
    SEPARATE (``O-1`` against ``R-1``), which is what lets ``disposition`` take
    either kind of id without a second flag and lets a ``(review_id, id)`` pair
    stay unambiguous.

    Severity is dropped rather than carried; :func:`_validate_observations`
    owns that decision and states why. ``check`` is derived as it is there:
    a control whose firings land mostly as observations (``read-cost:``)
    would otherwise read as one that rarely fires.
    """
    from . import control_checks  # noqa: PLC0415 — lazy, matching this module's other lib imports

    merged: dict[tuple, dict] = {}
    marks: dict[tuple, dict] = {}
    for partial in partials:
        for o in partial.get("observations") or []:
            files = [
                x for x in (o.get("files") or []) if isinstance(x, str) and x.strip()
            ]
            key = (o["goal"], o["name"], tuple(files))
            marks.setdefault(key, {}).update(_lint_mark(partial, o))
            if key in merged:
                continue
            entry = {
                "goal": o["goal"],
                "title": o["name"],
                "recommendation": o["recommendation"],
            }
            if files:
                entry["files"] = files
            check = control_checks.derive_check(o["name"])
            if check is not None:
                entry["check"] = check
            about = observation_about(o)
            if about is not None:
                entry["about"] = {"review_id": about[0], "fid": about[1]}
            merged[key] = entry
    observations = [{**entry, **marks[key]} for key, entry in merged.items()]
    for idx, entry in enumerate(observations, start=1):
        entry["oid"] = f"O-{idx}"
    return observations


# Words that carry no discriminating signal in a finding title. Deliberately
# short: over-stopping raises the similarity of unrelated titles, which costs
# precision in the one direction that matters.
_TITLE_NOISE = frozenset(
    """a about above after again against all also an and any are as at be been before
    below between but by can cannot could did do does down during else for from further
    had has have here how if in into is it its may might must never new no not now of
    on once one only or out over own same second should so than that the their then
    there this three through to too two under until up very was were what when where
    which while who with would""".split()
)

#: Title-word overlap above which two findings from DIFFERENT reviewers are
#: reported as probably one defect. Calibrated on this repo's 254 recorded
#: reviews: the true pair that prompted this sat at 0.44, and every pair
#: surfaced at 0.4 spot-checked as a genuine duplicate (23 pairs across 16 of
#: 209 reviews with findings, including one defect found by three reviewers).
#: Set low deliberately — the output is advisory, so a false positive costs a
#: hint while a miss costs a silently double-counted finding.
DUPLICATE_SIMILARITY = 0.4

#: The same bar, applied to the OVERLAP coefficient rather than Jaccard, and
#: only when the two findings cite the same files. Jaccard divides by the union,
#: so it is punished by length asymmetry: three reviewers meeting one defect
#: describe it at whatever length their goal calls for, and a terse title inside
#: a verbose one scores low while sharing every word it has. The observed
#: triplicate (three findings on one branch — same file, same claim) reported as
#: `[]` for exactly that reason. Overlap coefficient — |A∩B| / min(|A|,|B|) — is
#: the length-insensitive form of the same question, and it is gated on
#: identical file attributions because that is the condition under which a
#: contained title is evidence of one defect rather than of two findings about
#: the same subsystem.
DUPLICATE_CONTAINMENT = 0.6

#: Significant words the SHORTER title must carry before containment may group.
#: Without it the rule is degenerate: a one- or two-word title ("Ordering") is
#: trivially contained in any title that happens to use the same word, so every
#: terse finding would join whichever neighbour shared a noun. Three is the
#: floor at which containment says something — the observed triplicate's
#: shortest title carries five.
DUPLICATE_MIN_WORDS = 3

#: Jaccard over significant RECOMMENDATION words above which two findings from
#: different reviewers whose file sets intersect are one defect, whatever their
#: titles say. One defect seen from three goals gets three titles worded from
#: each goal's angle, but the fix each reviewer prescribes, on the same files,
#: is one fix. Calibrated by `tools/measure-duplicate-calibration.py` over this
#: repo's recorded reviews (2026-11-29): the route adds 165 pairs across 110
#: reviews; every pair in [0.285, 0.29) and a sample of 40 at or above 0.29
#: checked as genuine duplicates, while below the bar non-duplicates appear,
#: the highest at 0.2848. The margin over that false group is thin, so a
#: re-calibration that finds a non-duplicate above the bar raises it rather
#: than excusing the pair. Recommendations carry scaffolding words ("instance",
#: "why it broke") every finding shares, which is why the bar sits below the
#: title bar and is not comparable to it.
DUPLICATE_RECOMMENDATION_SIMILARITY = 0.285

#: Title Jaccard at which two findings whose file sets are DISJOINT are still
#: one defect: one reviewer cites the code file, another its test or the doc
#: describing it. Stricter than :data:`DUPLICATE_SIMILARITY`, because disjoint
#: attributions are weaker evidence than shared ones, and a loosely similar
#: title on different files is usually two findings about one subsystem.
#: So #166's standard (the lowest bar at which every checked pair is a real
#: duplicate) is applied ABOVE a floor of the overlap bar, not from zero: the
#: corpus alone would allow 0.29, since the handful of pairs from there up all
#: checked as duplicates, but a handful is too few to justify trusting weaker
#: evidence more than stronger. 0.45 is the lowest clean value above 0.4.
#: Calibrated with the same tool (2026-11-29); it adds 3 pairs across 2
#: reviews.
DUPLICATE_DISJOINT_SIMILARITY = 0.45


def _title_words(title: str) -> frozenset:
    words = re.findall(r"[a-z0-9_]+", (title or "").lower())
    return frozenset(w for w in words if len(w) > 2 and w not in _TITLE_NOISE)


def _same_defect(files_a, words_a, rec_a, files_b, words_b, rec_b) -> bool:
    """Whether two cross-goal findings qualify by one of
    :func:`likely_duplicate_groups`' routes (that docstring states them)."""

    def overlap(a: frozenset, b: frozenset) -> "tuple[float, float, bool]":
        if not a or not b:
            return 0.0, 0.0, False
        shared = len(a & b)
        return (
            shared / len(a | b),
            shared / min(len(a), len(b)),
            min(len(a), len(b)) >= DUPLICATE_MIN_WORDS,
        )

    title_jaccard, containment, title_long = overlap(words_a, words_b)
    if files_a and files_b and not (files_a & files_b):
        return title_long and title_jaccard >= DUPLICATE_DISJOINT_SIMILARITY
    if title_jaccard >= DUPLICATE_SIMILARITY:
        return True
    if files_a and files_a == files_b and title_long and containment >= DUPLICATE_CONTAINMENT:
        return True
    rec_jaccard, _rec_containment, rec_long = overlap(rec_a, rec_b)
    return bool(files_a & files_b) and rec_long and (
        rec_jaccard >= DUPLICATE_RECOMMENDATION_SIMILARITY
    )


def likely_duplicate_groups(findings: list[dict]) -> list[list[str]]:
    """Groups of ``fid``s that probably describe ONE defect, so a finding count
    is not mistaken for a defect count.

    **Advisory only — nothing here merges, drops, or reorders a finding.**
    :func:`merge_findings` keys on ``(goal, name, files)``, and the
    coordinator's goal sets are *disjoint by construction* (each reviewer is
    told to review ONLY its goals), so two reviewers meeting the same defect
    always yield two findings that no exact key can collapse. Collapsing them
    would take fuzzy matching in the *write* path, and a fuzzily-dropped real
    finding is invisible in the output — strictly worse than over-counting. So
    this reports and the builder decides.

    Candidates must come from different goals (hence different reviewers).
    When both cite files and the sets are disjoint, only a title Jaccard ≥
    :data:`DUPLICATE_DISJOINT_SIMILARITY` qualifies them. Otherwise any of
    three routes does, each added because the ones before it missed a real
    duplicate:

    - Jaccard over significant title words ≥ :data:`DUPLICATE_SIMILARITY`.
    - **Identical** file attributions and overlap coefficient ≥
      :data:`DUPLICATE_CONTAINMENT` — the length-insensitive test. Jaccard
      divides by the union, so a terse title wholly contained in a verbose one
      scores low while sharing every word it has, which is exactly how three
      reviewers describing one defect at three levels of detail reported as no
      group at all.
    - File sets that intersect and Jaccard over significant recommendation
      words ≥ :data:`DUPLICATE_RECOMMENDATION_SIMILARITY`: the same fix to the
      same files, however each goal titled it.

    The disjoint-files route and the last two routes need the shorter compared
    text to carry :data:`DUPLICATE_MIN_WORDS` significant words; only the
    first route has no floor. Grouping is transitive, so
    one defect found by all three reviewers reports as a single group.
    """
    entries = [
        (
            f["fid"],
            f.get("goal"),
            frozenset(f.get("files") or []),
            _title_words(evidence.finding_title(f)),
            _title_words(f.get("recommendation") if isinstance(f.get("recommendation"), str) else ""),
        )
        for f in findings
        if isinstance(f, dict)
        and isinstance(f.get("fid"), str)
        and f["fid"].strip()
    ]
    parent = {entry[0]: entry[0] for entry in entries}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for i, (fid_a, goal_a, files_a, words_a, rec_a) in enumerate(entries):
        for fid_b, goal_b, files_b, words_b, rec_b in entries[i + 1 :]:
            if goal_a == goal_b:
                continue
            if _same_defect(files_a, words_a, rec_a, files_b, words_b, rec_b):
                root_a, root_b = find(fid_a), find(fid_b)
                if root_a != root_b:
                    parent[root_a] = root_b

    order = [entry[0] for entry in entries]
    grouped: dict[str, list[str]] = {}
    for fid in order:
        grouped.setdefault(find(fid), []).append(fid)
    return sorted(
        (group for group in grouped.values() if len(group) > 1),
        key=lambda group: order.index(group[0]),
    )


def distinct_finding_count(findings: list[dict], groups: list[list[str]]) -> int:
    """``findings`` counted with each likely-duplicate group collapsed to one."""
    return len(findings) - sum(len(group) - 1 for group in groups)


def _render_duplicate_groups(findings: list[dict], groups: list[list[str]]) -> str:
    """Each likely-duplicate group as ONE defect line carrying N attributions.

    Reporting "2 likely-duplicate groups" and then leaving the builder to read
    three separately-worded findings does not save the second and third
    disposition — the count is a claim about the list, and the list is what gets
    worked. So the group gets a line of its own, with the shortest title as the
    defect (a terse title is the one the three reviewers agree on; the verbose
    ones carry each goal's framing) and every fid named after it.

    Presentation only. `merge_findings` still keys exactly, every finding
    survives in the fact and in `.critic-findings.json`, and each fid is printed
    — so a WRONG group costs a reader one confusing line and can never hide a
    finding. That asymmetry is what lets the grouping bar sit low.
    """
    if not groups:
        return ""
    by_fid = {
        f["fid"]: f
        for f in findings
        if isinstance(f, dict) and isinstance(f.get("fid"), str)
    }
    lines = [
        "",
        f"  {len(groups)} defect(s) below were each filed by more than one reviewer — "
        "dispose of the group once, not once per fid:",
    ]
    for group in groups:
        entries = [by_fid[fid] for fid in group if fid in by_fid]
        if not entries:
            continue
        lead = min(
            entries,
            key=lambda f: len(evidence.finding_title(f)),
        )
        title = evidence.finding_title(lead, "<no title>")
        # The severity is the group's MAXIMUM, never the lead's. The lead is
        # chosen for its wording (shortest = the claim the reviewers agree on),
        # and wording has nothing to do with severity — so a BLOCKING found by
        # one reviewer and noted by another would have printed as [NOTE] and
        # been dispositioned as one. A group is one defect; its severity is the
        # most severe reading any reviewer gave it.
        severity = max(
            (str(f.get("severity") or "").lower() for f in entries),
            key=lambda s: _SEVERITY_RANK.get(s, -1),
            default="",
        ).upper() or "?"
        goals = ", ".join(
            sorted({str(f.get("goal")) for f in entries if f.get("goal")})
        )
        lines.append(
            f"    - [{severity}] {title}  ({'+'.join(group)}"
            + (f"; goals: {goals}" if goals else "")
            + ")"
        )
    return "\n".join(lines)


#: What a builder does with a likely-duplicate group. One rule with two
#: carriers — :func:`duplicate_groups_clause` and `methodology/building.md`
#: "Resolve findings" — and a test reads both, so they cannot drift apart.
DUPLICATE_GROUP_INSTRUCTION = (
    "handle each group once (one fix or one decision); every id still gets its"
    " own resolution or disposition"
)


def duplicate_groups_clause(groups: "list[list[str]] | None") -> str:
    """The sentence ``next_action`` gains when findings group, ``""`` when none do.

    ``next_action`` is the one carrier that reaches the builder however the
    review ran: a reviewing fork relays it, and a hook-run consolidation (the
    two-reviewer roster, whose stdout nobody reads) leaves it in
    ``.critic-findings.json``. The stdout rendering of the groups reaches only
    the inline path, so without this the grouping was invisible exactly where
    cross-reviewer duplicates arise."""
    if not groups:
        return ""
    named = ["+".join(group) for group in groups]
    listed = named[0] if len(named) == 1 else ", ".join(named[:-1]) + " and " + named[-1]
    verb = "looks" if len(named) == 1 else "each look"
    return (
        f"{listed} {verb} like one defect filed by more than one reviewer:"
        f" {DUPLICATE_GROUP_INSTRUCTION}."
    )


def same_defect_as(groups: "list[list[str]]") -> "dict[str, list[str]]":
    """Each grouped ``fid`` → the other members of its group, in group order."""
    return {
        fid: [other for other in group if other != fid]
        for group in groups
        for fid in group
    }


def _severity_counts(findings: list[dict]) -> tuple[int, int, int]:
    blocking = sum(1 for f in findings if f["severity"] == "blocking")
    warning = sum(1 for f in findings if f["severity"] == "warning")
    note = sum(1 for f in findings if f["severity"] == "note")
    return blocking, warning, note


def _valid_chunk_evidence(chunk_id: object, entry: object) -> bool:
    """One ``chunks_evidence`` entry: a chunk id to its paths (a list), the
    count past them (a non-negative int) and its commits (a list)."""
    if not _nonempty_str(chunk_id) or not isinstance(entry, dict):
        return False
    more = entry.get("paths_more")
    return (
        isinstance(entry.get("paths"), list) and all(_nonempty_str(p) for p in entry["paths"])
        and isinstance(entry.get("commits"), list) and all(_nonempty_str(c) for c in entry["commits"])
        and isinstance(more, int) and not isinstance(more, bool) and more >= 0
    )


def _fact_chunk_fields(manifest: dict) -> dict:
    """``chunks`` and ``chunks_proposed`` for a review fact body, with
    ``chunks_declared`` and ``chunks_evidence`` when the manifest recorded them.

    The singular ``chunk`` (``chunks[0]``) is no longer written; facts already
    in a store keep theirs and :func:`plan_status.fact_chunks` still reads it.
    A manifest written before ``chunks`` existed gives ``{"chunk": <its chunk>}``
    alone: inventing ``chunks`` from it
    would claim a declaration nobody made, and
    :func:`plan_status.fact_chunks` reads the bare ``chunk`` the same way.
    """
    chunks = manifest.get("chunks")
    if not isinstance(chunks, list):
        return {"chunk": manifest.get("chunk")}
    fields = {
        "chunks": list(chunks),
        "chunks_proposed": list(manifest.get("chunks_proposed") or []),
    }
    # The route (#1141): copied only when the manifest recorded it, so a fact
    # from a manifest written before the fields renders "not recorded" rather
    # than a route nobody observed.
    if isinstance(manifest.get("chunks_declared"), bool):
        fields["chunks_declared"] = manifest["chunks_declared"]
    if isinstance(manifest.get("chunks_evidence"), dict):
        fields["chunks_evidence"] = {k: dict(v) for k, v in manifest["chunks_evidence"].items()}
    return fields


def build_fact_body(
    manifest: dict,
    partials: list[dict],
    *,
    dispatched_at: "str | None" = None,
    store: "dict | None" = None,
    native: "dict | None" = None,
) -> dict:
    """Assemble the review fact body (design D4) from the manifest interval
    and the merged partials.

    ``native`` is a paired round's native rated list as :func:`_consolidate`
    read it (``partial``, its references' merge ``keys``, and the ``block``
    ``native_review.native_block`` built): its items merge in
    (:func:`merge_native`) and the block rides as ``native``. ``None`` on an
    unpaired round, which carries no ``native`` key at all. The derived cache is rendered FROM this body
    (:func:`fact_to_cache_record`), so it carries everything the cache needs.

    ``dispatched_at`` is this review's dispatch-clock stamp, when the mark
    ``critic-begin`` wrote is still this review's (``review_dispatch.peek``).
    It is written as a body key ONLY when present: an absent key is "not
    measured", and a null would be a value naming the absence, which every
    reader would then have to special-case to keep it out of a real interval.
    """
    # The record-lint results join last, so reviewer findings keep their fids
    # and a result a reviewer also raised under the same name merges into one.
    # `store` is the evidence read before this fact is appended, so a record-lint
    # result already answered on the record is not re-raised.
    rated = partials + [record_lint_partial(manifest, store)]
    findings = merge_findings(rated)
    observations = merge_observations(rated)
    native_merged = native_dropped = None
    if native is not None and native.get("partial") is not None:
        native_merged, native_dropped = merge_native(
            findings, observations, native["partial"], native["keys"],
            verify=mode_token_of(manifest.get("mode")) == "verify-resolutions",
        )
    blocking, warning, note = _severity_counts(findings)
    # Parallel reviewers → wall-clock is the slowest, not the sum. None when no
    # reviewer reported a duration.
    durations = [
        p["duration_seconds"]
        for p in partials
        if isinstance(p.get("duration_seconds"), (int, float))
        and not isinstance(p.get("duration_seconds"), bool)
    ]
    body = {
        "base_commit": manifest.get("base_commit"),
        "base_tree": manifest["base_tree"],
        "head_tree": manifest["head_tree"],
        "head_commit": manifest.get("head_commit"),
        "dispatch_commit": manifest["commit_reviewed"],
        "mode": manifest["mode"],
        "mode_chosen_by": manifest["mode_chosen_by"],
        # The stage the review was dispatched at (`inner` / `boundary`), carried
        # so the store can answer "what did each stage find" without a reader
        # re-deriving it from the mode. Null on a fact consolidated from a
        # manifest written before the field existed.
        "stage": manifest.get("stage"),
        "tier": manifest.get("tier"),
        "roster": [
            {"role": p["role"], "model": p.get("model")} for p in partials
        ],
        "files_reviewed": list(manifest["files_reviewed"]),
        "files_changed": list(manifest["files_changed"]),
        # The set the per-round review did NOT rate, recorded so the exclusion
        # is auditable. A narrowing that leaves no trace of what it dropped is
        # indistinguishable from a reviewer that simply found less.
        "files_oracle": list(manifest.get("files_oracle") or []),
        "findings": findings,
        "counts": {"blocking": blocking, "warning": warning, "note": note},
        # What the reviewer DEMOTED — real, worth reading, and deliberately not
        # work the record demands. Data ABOUT the review, not a finding IN it: it
        # never reaches ``counts``, so it cannot move a verdict, and no gate reads it —
        # ``coverage_algebra`` walks ``findings`` alone. What it buys is an id a
        # later verify pass can name, and a demotion rate that is a query over
        # the store rather than a number the reviewer asserts about its own output.
        "observations": observations,
        "duration_seconds": max(durations) if durations else None,
        "scope": manifest.get("scope"),
        # How the scope was decided, carried so attribution is auditable rather
        # than merely asserted: `explicit-args` when the dispatch named it, else
        # the work-unit binding's route (`binding`, `legacy-pointer`,
        # `legacy-default`, or `none` for an unbound or broken checkout). Facts
        # written before the binding existed carry `branch-name` or
        # `not-resolved`; readers keep accepting them, and nothing writes them.
        "scope_chosen_by": manifest.get("scope_chosen_by"),
        # Why no scope was recorded, when none was: a short cause code (the
        # set is `_unresolved_scope_cause`'s), queryable from the store,
        # and the work-unit binding's own sentence beside it. Facts from before `scope_reason` carry the code alone.
        "scope_unresolved_cause": manifest.get("scope_unresolved_cause"),
        "scope_reason": manifest.get("scope_reason"),
        "base_extended_from": manifest.get("base_extended_from"),
        # The chunks this review names (ST8) — one of the two things
        # `plan_status.chunk_states` certifies from, beside the span — with the code-derived proposal beside them, so a
        # coordinator's edit of the set is visible on the record. `chunk` is the
        # first, for readers older than `chunks`. A manifest from before the
        # fields carries `chunk` alone; its fact keeps that reading.
        **_fact_chunk_fields(manifest),
        "base_reviewed": manifest.get("base_reviewed"),
        # The manifest's `record_lint` block is deliberately not copied here:
        # every gate parses every fact, and nothing read the copy. What the
        # control yielded stays a query over the store: a result this review
        # recorded is an entry above whose `source` is `RECORD_LINT_SOURCE` and
        # whose `check` names the check that fired. An older fact may still carry
        # the block and lack that field; nothing may depend on either.
        # A cumulative's span, the review it was bounded from, and why it ran
        # full when it did — so review-stats can split the two and the decline
        # codes are countable. Absent on every other mode, and on a fact from
        # before the fields, which a reader takes as full.
        "span": manifest.get("span"),
        "bounded_from": manifest.get("bounded_from"),
        "span_reason": manifest.get("span_reason"),
    }
    # What a boundary review rated and, on a repeat, how the bundle sorted
    # (`gates.read_sort`). Written only when the manifest carries them: an
    # absent key is "rated nothing", which a null or an empty list would not say.
    # Which of the BLOCKING-only files reopened the shape goals rides too, so a
    # reopen's yield is a store query; the BLOCKING-only set is `read_blocking`.
    # A carried repeat's carried files ride because its edge counts them
    # (`coverage_algebra.review_edges`): without them the fact covers nothing.
    for key in (gates.READ_FULL_KEY, gates.READ_BLOCKING_KEY, gates.READ_SORT_KEY,
                FILES_SHAPE_REOPENED_KEY, coverage_algebra.FILES_CARRIED_KEY):
        if manifest.get(key) is not None:
            body[key] = manifest[key]
    # The review a verify pass anchored to (``coverage_algebra.prior_review``
    # follows it). Absent on every other mode and on a fact from a manifest
    # written before the field, which the readers link by tree instead.
    verifies = manifest.get(coverage_algebra.VERIFIES_KEY)
    if verifies is not None:
        body[coverage_algebra.VERIFIES_KEY] = verifies
    # What became of a paired round's native list (#1355): read, unrated,
    # unread at the limit or refused, how it was rated, and how long the round
    # waited for it. The calibration and the cost trial read it from the store.
    if native is not None:
        # `duplicates` counts what the record merged, not what the list claimed;
        # a verify pass's dropped native observations are counted apart from
        # the Critic's `observations_dropped`.
        body["native"] = (
            native["block"] if native_merged is None else {
                **native["block"], "duplicates": native_merged,
                **({"observations_dropped": native_dropped} if native_dropped else {}),
            }
        )
    # The dispatch clock, on the one record every worktree of the clone can
    # read. `duration_seconds` above is the reviewers' own estimate; this is
    # the stamp code read before they were spawned, and the interval ends at
    # the fact's envelope `ts` (`review_dispatch.fact_interval_seconds`, the
    # one reader). The ledger carries the same stamp, but a ledger is per
    # worktree, so a tally over the shared store could not see a delegated or
    # parallel worktree's clock without it.
    if dispatched_at is not None:
        body["dispatched_at"] = dispatched_at
    return body


#: The three readings :func:`finding_fix_cost` can return. Phrases rather than
#: tokens because the reader is a model deciding what to do with the finding,
#: and a token would need a legend it will not open.
FIX_COST_FREE = (
    "FIX is free WHERE THIS FINDING POINTS — every file it cites is non-judgeable, "
    "so an edit confined to those moves no coverage and buys no round. If the real "
    "correction lands elsewhere, price the actual batch with `cost-of-commit` first."
)
FIX_COST_CHARGED = (
    "FIX buys a review round — this finding cites a judgeable file, so the fix "
    "moves the tree and re-opens coverage."
)
FIX_COST_UNKNOWN = (
    "FIX cost unknown — this finding cites no file; assume it buys a review round."
)


def finding_fix_cost(files: "list | None") -> str:
    """What acting on one finding costs the builder, from the paths it cites.

    **Why the findings view carries this.** The disposition menu is priced
    backwards from the intuition and nothing said so: ACCEPT is always free,
    while FIX is free on some surfaces and costs a whole round on others —
    coverage is keyed on the tree, so any judgeable edit re-opens the gate that
    the same round was run to close. A builder told to "fix anything cheap"
    reads cheap as *small*, and the smallest fixes (a change-log sentence, a
    stale count) are exactly the ones whose surface decides the price. Measured
    on this repo's evidence store, 36% of all findings cite only non-judgeable
    files — free to fix — and nothing at the decision point distinguished them
    from the rest.

    The predicate is :func:`coverage_algebra.is_judgeable_path`, the same one
    the gate charges by, so the price quoted here and the price charged there
    cannot drift. This function decides only *whether* a round is bought;
    :func:`telemetry.round_price` owns what a round costs, and the record's
    ``next_action`` already carries that sentence — the two are not restated
    per finding.

    **Fails closed toward charged.** An absent or empty ``files`` list reads
    UNKNOWN, never FREE: a wrong "free" is precisely the reading that spends an
    unbudgeted round, while a wrong "charged" only declines a saving.

    **What it prices, and what it cannot.** ``files`` is the finding's
    ATTRIBUTION — where the reviewer saw the problem — and that is not the set a
    remedy lands in. A finding about a record whose real correction is in code
    cites only the record, and this function can see nothing else. So the FREE
    phrase is deliberately relational: it prices an edit *confined to the cited
    files* and says so, rather than asserting the fix is free. Asserting the
    stronger thing would emit exactly the wrong-``free`` the paragraph above
    says must never be emitted, from the one input that cannot detect it.
    ``prawduct-hook cost-of-commit <paths>`` prices the real batch, and the
    phrase routes there.
    """
    from . import coverage_algebra  # noqa: PLC0415 — lazy; keeps the import graph flat

    if not files or not isinstance(files, list):
        return FIX_COST_UNKNOWN
    paths = [f for f in files if isinstance(f, str) and f]
    if not paths:
        return FIX_COST_UNKNOWN
    if any(coverage_algebra.is_judgeable_path(f) for f in paths):
        return FIX_COST_CHARGED
    return FIX_COST_FREE


def _plan_owes_a_later_review(
    project_dir: Path, prawduct_dir: Path, facts: "list[dict] | None" = None,
    fact: "dict | None" = None,
) -> "str | None":
    """Which review the branch's plan owes after the one just consolidated —
    ``critic_mode.OWED_LATER_CHUNK`` or ``OWED_BOUNDARY``, or ``OWED_LANE``
    where the boundary owed is the per-release lane's ``chunk`` — or ``None``:
    ``critic_mode.review_owed_after``'s kind, read as it is returned.

    The close's half of the interval-extension deferral: the review just
    written covers its tree with no blocker (the caller only asks on a
    zero-blocking close), so once that tree is committed a later chunk review
    starts from it, and the boundary ``cumulative`` spans it from the
    merge-base. Either covers a fix committed now; the answer is
    ``critic_mode.review_owed_after``'s, which also says nothing is owed once a
    ``cumulative`` stands on ``fact``'s chain. ``None`` on any failure: this
    changes advice, and advice that cannot be derived keeps the older wording.
    """
    try:
        from . import critic_mode, work_unit  # noqa: PLC0415 — lazy, as this module's other lib imports are

        binding = work_unit.resolve(project_dir)
        if binding.plan_path is None:
            return None
        chain = (
            critic_mode.branch_review_chain(project_dir, facts or [], fact)
            if fact is not None else []
        )
        # Progress is read from the store AFTER this review's fact was appended,
        # so the chunks it just certified read as done (`plan_status`).
        owed = critic_mode.review_owed_after(
            project_dir,
            prawduct_dir,
            binding,
            critic_mode.binding_progress(project_dir, binding),
            chain,
        )
        return owed[0] if owed else None
    except (OSError, ValueError):
        return None


def _uncertified_open_chunks(
    project_dir: Path, prawduct_dir: Path, store: dict, fact: dict
) -> "tuple[str, list[str]] | None":
    """``(mode, open chunk ids)`` when ``fact`` is a whole-plan review that
    named no chunk while its plan still has open ones, else ``None`` — one
    declared to complete none included, whose builder already answered.

    Read after the fact is appended, so it asks the same store every gate does.
    The plan is the one the dispatch graded, resolved as ``begin_review``
    resolves it (the review's scope, else the checkout's binding). ``None``
    on any failure: this is advice, and advice that cannot be derived keeps the
    line as it was."""
    from . import buildplan_refs, plan_status  # noqa: PLC0415 — lazy, as this module's other lib imports are

    body = fact.get("body") or {}
    mode = mode_token_of(body.get("mode"))
    if (
        mode not in plan_status._WHOLE_PLAN_MODES or body.get("chunks")
        or plan_status.declares_no_chunk(body)
    ):
        return None
    try:
        plan = buildplan_refs.resolve_reviewed_plan(
            project_dir, prawduct_dir, body.get("scope")
        ).path
        if plan is None:
            return None
        open_ids = plan_status.current_chunks(plan, store, repo_dir=project_dir)
    except (OSError, ValueError):
        return None
    return (mode, open_ids) if open_ids else None


def _recorded_branch(fact: dict) -> "str | None":
    """The branch a fact's writer had checked out (``actor.branch``), or
    ``None`` when it recorded none — a detached HEAD, a pre-3.8 fact, or a
    malformed field, all of which ``evidence.append_fact`` and its readers
    treat as one absent state."""
    actor = fact.get("actor")
    branch = actor.get("branch") if isinstance(actor, dict) else None
    return branch if isinstance(branch, str) and branch else None


def _this_readers_facts(facts: list[dict]) -> list[dict]:
    """Records of this reader's schema only: a newer plugin's record is not
    this module's to select or render."""
    return [f for f in facts if isinstance(f, dict) and f.get("schema") == evidence.SCHEMA_VERSION]


def select_branch_review(
    facts: list[dict], branch_commits: "list[str]", branch: "str | None"
) -> "dict | None":
    """THE answer to "which review is this branch's": the newest review fact on
    this branch, or ``None`` when none anchors on it. Pure — it reads its
    arguments and writes nothing — so the cache writer
    (:func:`derive_branch_cache`), the verify dispatch and mode inference
    (both through :func:`verify_anchor`) select identically.
    ``branch_commits`` is newest first with the merge base LAST
    (:func:`evidence_notes._branch_commits`'s ``ordered``); ``branch`` is the
    checked-out branch's name, ``None`` on a detached HEAD.

    Ranked by how far along the branch the anchor sits, then — **at the merge
    base only** — by whether the review was recorded on ``branch``, then by
    ``ts`` and store order. The merge base is the one commit in the range that
    every sibling cut from the same base shares, and a fresh branch's first
    dirty-tree review anchors there, so commit range alone cannot tell this
    branch's review from a sibling's that arrived by ingest (#1116). Further
    along, a commit belongs to this branch and depth decides, whatever branch
    name a review carries. A preference, not a filter: with no review of its
    own at the merge base — a renamed branch, a review recorded before
    ``actor.branch`` existed — the sibling's still answers, as it always did."""
    facts = _this_readers_facts(facts)
    depth = {commit: i for i, commit in enumerate(branch_commits)}
    merge_base = branch_commits[-1] if branch_commits else None
    on_branch = [
        (i, f) for i, f in enumerate(evidence.facts_of_kind({"facts": facts}, "review"))
        if evidence.review_anchor(f.get("body")) in depth
    ]
    if not on_branch:
        return None

    def rank(item: "tuple[int, dict]") -> tuple:
        index, fact = item
        anchor = evidence.review_anchor(fact.get("body"))
        ours = bool(branch) and anchor == merge_base and _recorded_branch(fact) == branch
        return (-depth[anchor], ours, str(fact.get("ts") or ""), index)

    return max(on_branch, key=rank)[1]


def settled_branch_review(project_dir: Path, facts: list[dict]) -> "dict | None":
    """:func:`select_branch_review`'s answer for the checked-out branch when it
    SETTLES the question, else ``None``. Read-only, over the same branch range
    the cache writer and the verify dispatch choose over.

    For a caller that relaxes something on the answer — the interval-extension
    deferral and the boundary ``cumulative`` check
    (``critic_mode._newest_branch_review``) — where any doubt must read as "no
    review", so the relaxation does not happen. ``None`` when the branch range
    cannot be listed (no merge base resolves, git fails), when no review
    anchors on the range, and when the owner's answer is its merge-base
    FALLBACK: a review at the merge base that was not recorded on this branch
    (a sibling's arriving by ingest, a renamed branch, a fact older than
    ``actor.branch``, a detached HEAD). The owner keeps that review as the
    verify anchor because nothing better exists; it does not show this
    lineage was reviewed. Past the merge base a commit is this branch's, so
    depth settles it whatever branch name the review carries — which is how a
    merged delegate branch's review and a nameless fact count."""
    branch_range = evidence_notes._branch_commits(project_dir)
    if branch_range.get("status") != "ok":
        return None
    ordered = branch_range["ordered"]
    branch = gitstate.current_branch(project_dir)
    fact = select_branch_review(facts, ordered, branch)
    if fact is None:
        return None
    at_merge_base = evidence.review_anchor(fact.get("body")) == ordered[-1]
    if at_merge_base and not (branch and _recorded_branch(fact) == branch):
        return None
    return fact


def branch_review_record(
    prawduct_dir: Path, fact: dict, facts: list[dict], *, read: "dict | None" = None
) -> dict:
    """The findings record for ``fact``, built without writing it: the one
    renderer :func:`derive_branch_cache` writes into the cache and the session
    briefing shows when the single-slot cache still names another review. A
    verify pass carries the blockers the gate still counts at its anchor's
    tree, as consolidation carries them (:func:`gate_counted_blockers`).

    ``read`` is the :func:`evidence.read_facts` result ``facts`` came from.
    Given it (and ``facts`` is its list), the composition goes through the
    gate's verdict memo over the same facts the gate composes; without it, it
    is paid cold, which on a large store is a minute and more. SessionStart
    and mode inference reach this, so every caller holding a read passes it."""
    usable = _this_readers_facts(facts)
    body = fact.get("body") or {}
    if read is not None and read.get("facts") is facts:
        gate_facts, gate_read = facts, read
    else:
        gate_facts, gate_read = usable, None
    carried = (
        carried_blocking(
            usable, body.get("base_tree"), fact.get("id"),
            gate_counted_blockers(
                prawduct_dir.parent, gate_facts, body.get("base_tree"), read=gate_read
            ),
            anchor_id=body.get(coverage_algebra.VERIFIES_KEY),
        )
        if body.get("mode") == _VERBOSE_VERIFY_RESOLUTIONS
        else []
    )
    return fact_to_cache_record(
        fact, carried=carried, store={"facts": usable}, prawduct_dir=prawduct_dir
    )


def derive_branch_cache(
    prawduct_dir: Path, facts: list[dict], branch_commits: "list[str]",
    *, read: "dict | None" = None,
) -> dict:
    """Point ``.critic-findings.json`` at the newest review fact anchored on
    this branch, rendering it as consolidation would.

    For a clone whose reviews arrive by ingest: its store holds the facts, but
    the derived view every cache reader starts from — the verify dispatch's
    anchor (:func:`_prior_review_fact`), the verify reviewer's "prior findings
    record", inference — names no review, another branch's (the single slot
    survives a branch switch), or one a newer arrival has passed. Any of the
    three stops verify-resolutions in that clone. The record is what
    consolidation renders minus its advice sentences, which need the live
    review; for a verify fact, the anchor's unresolved blockers are carried as
    consolidation carries them.

    Returns ``{"status", "review", "reason"}``. ``status`` is ``derived`` (the
    cache now names ``review``), ``current`` (it already did — this clone's own
    consolidation of the newest review is left exactly as written), ``none``
    (no review anchors on this branch), ``skipped`` (a review is in flight,
    and its consolidation owns the slot), or ``invalid`` (the rendered record
    failed the schema its readers trust, and the cache was left as it was).

    ``branch_commits`` is :func:`evidence_notes._branch_commits`'s ``ordered``
    list, newest first: a review anchored off it belongs to another lineage, and
    "newest" is the review anchored furthest along it. Neither ``ts`` nor store
    order can say that alone — ``ts`` is to the second, and ingest appends in
    the order it reads notes, not the order reviews ran — so they only break
    ties between reviews on one commit. Only records of this reader's schema
    are considered; a newer plugin's record is not this function's to render.

    **The one answer to "which review is this branch's".** The selection is
    :func:`select_branch_review`, which :func:`verify_anchor` also asks for the
    verify dispatch and mode inference, so ingest, dispatch and inference
    cannot pick three different reviews. This function is the only one of them
    that writes; the dispatch calls it to re-point the slot when it re-anchors."""
    if critic_marker.review_active(prawduct_dir)[0]:
        return {"status": "skipped", "review": None, "reason": "a review is in flight"}
    usable = _this_readers_facts(facts)
    fact = select_branch_review(
        usable, branch_commits, gitstate.current_branch(prawduct_dir.parent)
    )
    if fact is None:
        return {"status": "none", "review": None, "reason": "no review anchors on this branch"}
    review = str(fact.get("id"))
    findings_path = findings_cache_path(prawduct_dir)
    held = read_findings_cache(prawduct_dir).record
    if held is not None and held.get("fact_id") == review:
        return {"status": "current", "review": review, "reason": None}
    # Validated before it replaces anything: a record no reader trusts is worse
    # than the one it would displace, since they would anchor on it. The
    # candidate is the staging file renamed into place, so it carries
    # TEMP_SUFFIX (a crash before the rename leaves a file the ignore contract
    # and the session-file exemption cover), and its name is this writer's own
    # (mkstemp): two sessions deriving in one checkout at once must not share a
    # candidate, or one truncates the file the other has just validated and is
    # about to rename into the cache.
    prawduct_dir.mkdir(parents=True, exist_ok=True)
    text = json.dumps(
        branch_review_record(
            prawduct_dir, fact, facts if read is not None and read.get("facts") is facts else usable,
            read=read,
        ), indent=2
    )
    fd, staged = tempfile.mkstemp(
        dir=str(prawduct_dir), prefix=".critic-findings.json.derived.", suffix=TEMP_SUFFIX
    )
    candidate = Path(staged)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="backslashreplace") as handle:
            handle.write(text)
        if not gates.validate_critic_findings(candidate):
            return {"status": "invalid", "review": review,
                    "reason": "the rendered record failed the findings schema"}
        os.replace(candidate, findings_path)
    finally:
        candidate.unlink(missing_ok=True)  # a no-op once the rename consumed it
    return {"status": "derived", "review": review, "reason": None}


def _native_clause(prawduct_dir: "Path | None", fact: dict) -> str:
    """The paired native review's sentence for this record's NEXT-ACTION. A
    fact that read its rated list into itself (``native`` block state
    ``rated``) speaks from the fact (``native_review.rated_clause``); any other
    speaks from the sidecar, which knows whether the run landed since, led at
    either stage by the fact's word that the list was not rated in, and why."""
    if prawduct_dir is None:
        return ""
    from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

    body = fact.get("body") or {}
    native = body.get("native")
    rated, lead = None, ""
    if isinstance(native, dict) and native.get("state") != "rated":
        lead = native_review.unrated_lead(native)
    elif isinstance(native, dict):
        blocking = [f.get("fid") for f in body.get("findings") or [] if f.get("source") == NATIVE_ROLE]
        rated = native_review.rated_clause(fact.get("id"), native, body.get("stage"), blocking)
    return native_review.next_action_clause(prawduct_dir, fact.get("id"), rated, lead)


def fact_to_cache_record(
    fact: dict,
    price_sentence: "str | None" = None,
    carried: "list[dict] | None" = None,
    span: "str | None" = None,
    cost: "str | None" = None,
    rides_next_review: "str | None" = None,
    uncertified: "tuple[str, list[str]] | None" = None,
    *,
    store: dict,
    not_waived: "dict[str, str] | None" = None,
    prawduct_dir: "Path | None" = None,
    rounds_clause: str = "",
) -> dict:
    """Render the derived ``.critic-findings.json`` record from a review fact
    (D7: the cache is a code-regenerated VIEW of the latest fact — builders
    and briefings read it for content; no gate reads it). Carries the source
    ``fact_id`` so staleness is detectable and the verify-resolutions
    dispatch can locate its anchor fact.

    ``store`` (required: a :func:`evidence.read_facts` answer, or ``{"facts":
    [...]}``) is where the review's inherited-baseline waivers are READ from
    (:func:`dispositions.inherited_waivers`), never handed in. Consolidation
    and the ingest path (:func:`derive_branch_cache`) both render through here,
    so a clone that ingested the review shows the same waivers the reviewing
    clone wrote: each waived entry is marked ``waived: inherited-baseline``,
    and the summary and ``next_action`` stop counting it as open.

    ``price_sentence`` rides through to :func:`next_action_line`. It is a
    parameter rather than a ledger read here because this function is a pure
    fact→record projection and the cache is written once per consolidation,
    where the caller already holds the prawduct dir. ``span`` rides through the
    same way and for the same reason — and it must ride, because this record and
    the relayed ``NEXT-ACTION:`` line are two carriers of one sentence, and a
    builder who met them saying different things about the branch would have no
    way to tell which was computed. ``rounds_clause`` rides the same way: only
    consolidation computes it, so a record re-rendered on ingest says nothing
    about this branch's round count rather than something stale."""
    body = fact.get("body") or {}
    waived = dispositions.inherited_waivers(store, fact)
    # Recomputed from the fact's own findings, so this advisory grouping adds
    # nothing to the persisted schema and keeps no model in the write path, and
    # a clone that ingested the review renders the same groups.
    groups = likely_duplicate_groups(body.get("findings") or [])
    grouped_with = same_defect_as(groups)
    findings = []
    for f in body.get("findings", []):
        entry = {
            "fid": f.get("fid"),
            "goal": f.get("goal"),
            "severity": f.get("severity"),
            "summary": f.get("title"),
            "recommendation": f.get("recommendation"),
        }
        if f.get("files"):
            entry["files"] = list(f["files"])
        # Additive, like `fix_cost`: the review.critic ledger row copies this
        # record, which is how a control's yield reaches the ledger (#548).
        if f.get("check"):
            entry["check"] = f["check"]
        # Additive (#847): the verify reviewer reads this record as the prior
        # one, and a member's id is what its resolution answers.
        for key in ("scope", "closure", "members"):
            if f.get(key):
                entry[key] = f[key]
        # Additive (#1355): a native BLOCKING names its instrument, its rating
        # and the Critic item it rates higher; a Critic finding the paired
        # native review also rated says so.
        for key in ("source", "native_index", "rating", "duplicate_of"):
            if f.get(key) is not None:
                entry[key] = f[key]
        if f.get("native"):
            entry["native"] = [dict(n) for n in f["native"]]
        # Additive key; the schema validator checks required fields only and
        # `--json` readers tolerate unknown ones (api-contract § Direction).
        entry["fix_cost"] = finding_fix_cost(f.get("files"))
        # Additive: a builder reading one entry sees which others are probably
        # the same defect without cross-referencing `likely_duplicate_groups`.
        if f.get("fid") in grouped_with:
            entry["same_defect_as"] = grouped_with[f["fid"]]
        if f.get("fid") in waived:
            # So a verify reviewer reading this as the prior record can tell a
            # waived blocker from an open one. Additive, like `fix_cost`.
            entry["waived"] = INHERITED_BASELINE_ORIGIN
        elif f.get("fid") in (not_waived or {}):
            # Why a finding that named failing tests was not waived as
            # inherited. Only the consolidating clone knows it (the reason is
            # computed from its store and git, never persisted), so an
            # ingesting clone's render simply lacks the key. Additive.
            entry["not_waived"] = not_waived[f["fid"]]
        findings.append(entry)
    # The builder's only surface for these. Observation ids are assigned HERE,
    # at consolidation — the reviewer wrote prose and never saw an `O-n` — so
    # this is where a builder or a later verify pass meets the id. Additive, and
    # severity-free by construction: there is nothing to rate.
    observations = []
    for o in body.get("observations", []):
        entry = {
            "oid": o.get("oid"),
            "goal": o.get("goal"),
            "summary": o.get("title"),
            "recommendation": o.get("recommendation"),
        }
        if o.get("files"):
            entry["files"] = list(o["files"])
        if o.get("check"):
            entry["check"] = o["check"]
        # Additive (#1355): a native item names its instrument and its rating,
        # and a Critic observation the native review also rated says so.
        for key in ("source", "native_index", "rating"):
            if o.get(key) is not None:
                entry[key] = o[key]
        if o.get("native"):
            entry["native"] = [dict(n) for n in o["native"]]
        observations.append(entry)
    counts = body.get("counts") or {}
    blocking = counts.get("blocking", 0)
    warning = counts.get("warning", 0)
    note = counts.get("note", 0)
    if blocking - len(waived) > 0:
        verdict = "Blocking findings must be resolved before proceeding."
    else:
        verdict = "Changes ready to proceed."
    roster = body.get("roster") or []
    models = [r.get("model") for r in roster if r.get("model")]
    record = {
        "timestamp": fact.get("ts"),
        "duration_seconds": body.get("duration_seconds"),
        "mode": body.get("mode"),
        "mode_chosen_by": body.get("mode_chosen_by"),
        # Rides the cache because the ledger's `review.critic` event copies this
        # record verbatim — `review-stats --json` groups on it (`by_stage`).
        "stage": body.get("stage"),
        # Beside `stage`, for the same reader: the ledger's copy of this record
        # is what `review-stats`'s `by_span` groups on, and counts full spans by.
        "span": body.get("span"),
        "bounded_from": body.get("bounded_from"),
        "span_reason": body.get("span_reason"),
        # A repeat cumulative's read sort, for the same reader: `review-stats`
        # counts its classes from the ledger's copy of this record.
        gates.READ_SORT_KEY: body.get(gates.READ_SORT_KEY),
        "model": models[0] if models else None,
        "commit_reviewed": body.get("dispatch_commit"),
        "base_reviewed": body.get("base_reviewed"),
        "files_reviewed": list(body.get("files_reviewed") or []),
        # Beside it, for `critic_mode`'s post-fix rules, which price a fix against
        # what the prior review vouched for (`coverage_algebra.reviewed_surface`).
        coverage_algebra.FILES_CARRIED_KEY: list(body.get(coverage_algebra.FILES_CARRIED_KEY) or []),
        "findings": findings,
        "observations": observations,
        "summary": (
            f"{blocking} blocking, {warning} warning, {note} note "
            f"across {len(roster)} reviewer(s). {verdict}"
        ),
        "fact_id": fact.get("id"),
        # The builder's copy of the loop-termination rule, computed from the
        # counts just read. See `next_action_line` for why the findings file is
        # the carrier that had a reader and no message.
        # A paired native review's list (#1130) is named in this one sentence,
        # which reaches the builder however the review ran, so they work from
        # both. Here rather than at one caller, so every path that renders this
        # record from the fact says it; it needs only the review's sidecar.
        "next_action": next_action_line(
            fact.get("id"), blocking, warning, note, price_sentence,
            carried=carried, span=span, observations=len(observations),
            cost=cost, rides_next_review=rides_next_review, uncertified=uncertified,
            waived=waived, rounds_clause=rounds_clause,
            # A waived blocker is owed no fix or round (the sentence says so
            # first), so a group is named only by the ids still owed something.
            groups=[
                kept for kept in ([fid for fid in g if fid not in waived] for g in groups)
                if len(kept) > 1
            ],
        ) + _native_clause(prawduct_dir, fact),
        # Additive key: `--json` readers tolerate unknown fields.
        "likely_duplicate_groups": groups,
    }
    # Only when the tree moved during the review (attested by the builder, or
    # records-only and recorded unattested): the next builder and the PR
    # reviewer read this file, and an absent key means the tree was unchanged.
    if body.get(TREE_CHANGED_KEY):
        record[TREE_CHANGED_KEY] = body[TREE_CHANGED_KEY]
    return record


# ---------------------------------------------------------------------------
# Consolidate — the command body
# ---------------------------------------------------------------------------


def _known_findings_index(store: dict) -> set[tuple[str, str]]:
    """Every ``(review_id, fid)`` recorded in the store — the existence check
    a resolution must pass before it may weaken a gate.

    The key set of the shared walk (``evidence.findings_index``), which the
    census consumer needs in its richer per-finding form. One walk, so the
    gate's notion of "recorded" and the census's cannot drift apart."""
    return set(evidence.findings_index(store))


def dispatch_age_minutes(review_id: str, *, now: datetime | None = None) -> float | None:
    """Minutes since the dispatch timestamp a ``begin_review`` id embeds
    (``rev-%Y%m%dT%H%M%SZ-<hex>``), or ``None`` when the id carries none
    (hand-written manifests). Clock skew can put the stamp in the future;
    clamp to 0 rather than report a negative age."""
    match = _REVIEW_ID_TS.match(review_id)
    if not match:
        return None
    try:
        dispatched = datetime.strptime(match.group(1), "%Y%m%dT%H%M%SZ").replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None
    now = now or clock.now()
    return max(0.0, (now - dispatched).total_seconds() / 60.0)


def _incomplete_noop_message(missing: list[str], present: int, total: int,
                             review_id: str,
                             prawduct_dir: Path | None = None,
                             handed_off: bool = False) -> str:
    """The incomplete no-op with a liveness verdict, not just a partial count.
    Zero partials shortly after dispatch is the NORMAL background-reviewer
    state — say so explicitly, or the caller infers reviewer death from
    silence and double-dispatches. The wait-side variants also direct a
    periodic progress readout, so a session that correctly decides to wait
    does not idle its prompt cache into expiry while doing so.

    Per-role liveness: each coordinator-dispatched reviewer writes the started
    marker :func:`started_path` names as its first action, so a missing role is judged by its
    OWN started-marker age when one exists — a reviewer that started late (e.g.
    resumed against a moved HEAD) is not declared dead by dispatch age. The
    past-grace advice fires only when EVERY missing role is past the grace
    window on its own effective age (marker age when present, dispatch age
    otherwise): one dead reviewer among live ones converges — the live roles
    report and leave ``missing``, and the dead one's age keeps growing.

    ``handed_off`` is a single-pass review the fork dispatched to one reviewer
    (the manifest set ``reviewer_model``): that reviewer writes a started marker
    and runs in the background like a roster reviewer, and the SubagentStop
    trigger consolidates it, so it takes the background story, not the
    fork-consolidates-itself one."""
    age = dispatch_age_minutes(review_id)
    counts = f"{present}/{total} partials present"
    if age is not None:
        counts += f"; dispatched {age:.1f} min ago"
    started: dict[str, float | None] = {}
    dispatched = total > 1 or handed_off
    if prawduct_dir is not None and dispatched:
        started = {
            role: started_age_minutes(prawduct_dir, role, review_id)
            for role in missing
        }

    def _label(role: str) -> str:
        s_age = started.get(role)
        return role if s_age is None else f"{role} (started {s_age:.1f} min ago)"

    line = (
        f"no-op: review incomplete — waiting on "
        f"{', '.join(_label(r) for r in missing)} ({counts})."
    )
    effective = [
        started.get(role) if started.get(role) is not None else age
        for role in missing
    ]
    past_grace = bool(effective) and all(
        e is not None and e > _INFLIGHT_GRACE_MINUTES for e in effective
    )
    if past_grace:
        line += (
            f" Every missing role is past the in-flight grace window"
            f" (~{_INFLIGHT_GRACE_MINUTES} min) on its own age"
            " — the reviewers may have died. Abandon this review with"
            " `prawduct-hook critic-end`, then re-dispatch."
        )
    elif not dispatched:
        # Single-pass roster reviewed inline: the reviewer IS the dispatching
        # fork and consolidates itself — a SubagentStop trigger will never land
        # it, so the background story would be false here.
        line += (
            " The single-pass reviewer (the dispatching fork itself) writes its"
            " partial and consolidates when it finishes — reviews typically take"
            " 4-10 minutes; missing partials are the normal in-flight state, NOT"
            " evidence the reviewer died. Re-run this command later; if the fork"
            " already returned without consolidating, abandon with"
            " `prawduct-hook critic-end`, then re-dispatch."
        )
        line += _CACHE_WARM_DIRECTIVE
    else:
        line += (
            " Reviewers run in the BACKGROUND after the dispatching fork returns"
            " and typically take 4-10 minutes; missing partials are the normal"
            " in-flight state, NOT evidence the reviewers died. Do not"
            " re-dispatch — wait for the SubagentStop trigger to consolidate"
            " (or re-run this command later). A genuine re-dispatch requires"
            " `prawduct-hook critic-end` first."
        )
        line += _CACHE_WARM_DIRECTIVE
    if prawduct_dir is not None:
        line += _stray_partial_note(prawduct_dir, missing, review_id)
    return line


def _stray_partial_note(prawduct_dir: Path, missing: list[str],
                        review_id: str) -> str:
    """Name a partial that is on disk but not this review's, and say what to do.

    Without this, the two ways a reviewer's work goes uncounted are both
    invisible. A **straggler** from an abandoned review sits under that review's
    own name and is correctly ignored — but silence reads as "the reviewer never
    wrote anything", which is the death verdict that produced the double
    dispatch in the first place. A **legacy** partial at the pre-keyed
    ``<role>.json`` is worse: it means the skill that wrote it is older than
    this hook, the reviewer did its whole run, and the file will never be read.
    Accepting it instead would reopen the hole this keying closes, so the answer
    is to say so and name the remedy.

    Advice, so it fails soft: any read error yields no note rather than an
    exception on a message-building path.
    """
    pdir = partials_dir(prawduct_dir)
    try:
        names = {p.name for p in pdir.iterdir() if p.is_file()}
    except OSError:
        return ""
    legacy = [r for r in missing if f"{r}.json" in names]
    foreign: list[str] = []
    for role in missing:
        # `partial_path` owns the shape; asking it for the name this review
        # would use keeps this reader from becoming a second home for it.
        mine = partial_path(prawduct_dir, role, review_id).name
        for name in sorted(names):
            if (name.startswith(f"{role}.") and name.endswith(".json")
                    and name not in (f"{role}.json", mine)):
                foreign.append(name)
    note = ""
    if legacy:
        # The remedy has to REACH the state, and a bare "re-dispatch" does not:
        # this note is appended to a message whose roster branch has just said
        # "do not re-dispatch", and `critic-begin` refuses anyway while the
        # marker is live. So the sequence is stated in full, in order, and the
        # abandon step comes first.
        note += (
            f" NOTE: {', '.join(sorted(f'{r}.json' for r in legacy))} in that"
            " directory is a partial written to the path this hook used before"
            " reviews were keyed by id — the skill that wrote it is older than"
            " this hook, so its work cannot be read and waiting will not"
            " produce it. This one case overrides the wait advice above:"
            " reload the plugin (/reload-plugins, or restart the session),"
            " then `prawduct-hook critic-end` to abandon this review, then"
            " dispatch again."
        )
    if foreign:
        note += (
            f" NOTE: {', '.join(sorted(set(foreign)))} in that directory"
            " belongs to an earlier review, not this one — a straggler that is"
            " correctly ignored here. It is not evidence about whether this"
            " review's reviewers are alive."
        )
    return note


def _already_consolidated_note(prawduct_dir: Path) -> str:
    """What the "no pending manifest" no-op should add about the review that
    already landed.

    This branch is the COORDINATOR path's normal case, not an error: the
    SubagentStop trigger consolidated while the main agent was elsewhere, and
    CLAUDE.md tells that agent to run ``critic-consolidate`` before reading the
    findings precisely so it never reads a stale file. Bare "nothing to
    consolidate" answers a question it did not ask. Naming the review that IS
    recorded — and, when it has findings, how to fix them without buying extra
    rounds — is the answer to the question it did ask.

    Says "newest recorded", never "yours" — nothing here can tell whether the
    recorded review is the caller's or a bystander's. It CAN tell how old it is
    (:func:`dispatch_age_minutes` parses the same id shape sixty lines up), so it
    says: an unqualified "holds N findings" about a week-old review, followed by
    a disposition directive, would manufacture the very round this exists to
    prevent.

    **Absence of the note means "clean", so a failure must never render as
    absence** — that is the swallow-into-``""`` shape ``core.md`` warns
    about by name, and here it would report a truncated cache as a clean review
    to the one caller CLAUDE.md routes through this branch. Read/parse/shape
    failures therefore say so; only a genuinely finding-free cache is silent.
    Diagnostics stay advisory (``architecture.md``: advice fails soft — which
    says do not block, not do not report).
    """
    name = FINDINGS_CACHE_NAME
    read = read_findings_cache(prawduct_dir)
    if read.state == FINDINGS_ABSENT:
        return ""
    record = read.record
    if read.state not in (FINDINGS_OK, FINDINGS_NOT_A_RECORD):
        return f" (`.prawduct/{name}` exists but is unreadable: {read.reason} — not a clean-review signal.)"
    if record is None or not isinstance(record.get("findings"), list):
        return f" (`.prawduct/{name}` is not a findings record — not a clean-review signal.)"
    findings = record["findings"]
    if not findings:
        return ""
    fact_id = record.get("fact_id") or "unknown"
    # DISPATCH age, from the id's own stamp — not the time the fact was
    # recorded, which is later by however long the review took (ten minutes on a
    # coordinator run). Labelled for what it is; the caller's question is "how
    # stale is this?", which the dispatch time answers just as well.
    age = dispatch_age_minutes(str(fact_id))
    age_note = f", dispatched {age:.0f} min ago" if age is not None else ""
    return (
        f" The newest recorded review ({fact_id}{age_note}) holds {len(findings)}"
        f" finding(s) — read `.prawduct/{name}`; if they are already"
        " dispositioned, this is history, not work." + _BATCH_FIX_DIRECTIVE
    )


#: The flag that consolidates a review over a tree that changed after
#: dispatch. Named here because the refusal tells the builder to pass it and
#: the CLI parses it — one spelling for both.
TREE_CHANGED_FLAG = "--tree-changed-by-builder"

#: The review-fact body key (and findings-cache key) recording a tree that moved
#: during the review: the builder's attestation, or records-only drift
#: (``attested: false``, :func:`drift_needing_attestation`).
TREE_CHANGED_KEY = "tree_changed_during_review"


#: Non-judgeable paths that still need an attestation when they move under a
#: review: they configure what the agent may do (permissions, hooks) or what the
#: gates enforce, so a reviewer's write there is not housekeeping. The owner's
#: 2026-12-03 ruling freed records a builder edits beside a review (plans,
#: change log, release notes); it said nothing about a reviewer re-arming its own
#: harness or switching a gate off.
CONFIG_PATHS_NEEDING_ATTESTATION = (".claude/settings.json", ".prawduct/project-state.yaml")

#: The reason a review fact carries when the tree moved during the review only
#: in paths that need no review coverage, so consolidation recorded the drift
#: without asking the builder to attest it.
RECORDS_ONLY_REASON = "only non-judgeable paths changed; recorded without attestation"


def describe_tree_change(changed: dict) -> str:
    """One rendering of a tree change during a review, for every surface that shows one."""
    paths = ", ".join(changed.get("paths") or []) or "(tree unverifiable)"
    if changed.get("attested") is False:
        return f"{paths} — {RECORDS_ONLY_REASON}"
    # `attested` absent: a fact written before the key existed, when every
    # recorded change was the builder's attestation.
    return f"{paths} — builder's reason: {changed.get('reason')}"


def drift_needing_attestation(project_dir: Path, paths: "list[str]") -> "list[str]":
    """The paths in ``paths`` (repo-root relative, as :func:`tree_changed_since_dispatch`
    returns them) that a builder must attest before a review over them consolidates.

    A path is free when an edit there would need no new review anyway
    (:func:`coverage_algebra.is_judgeable_path` is False): a change-log entry,
    release notes, the backlog, a build plan, docs prose. Work that is free right
    after a review is recorded is free while it runs, so a builder can write it
    beside a running review instead of waiting for it (owner ruling 2026-12-03,
    "parallelize cheap-to-redo work"). A build plan is included by that ruling,
    which accepts that the plan a review judges against can move under it; the
    drift is still written into the review fact.

    Two non-judgeable paths still need it: :data:`CONFIG_PATHS_NEEDING_ATTESTATION`.
    Fails closed toward attestation: a path outside this project, or one that
    cannot be placed because git cannot name the project's prefix, needs it."""
    rc, prefix, _err = evidence.run_git(project_dir, "rev-parse", "--show-prefix")
    if rc != 0:
        return list(paths)
    needs = []
    for path in paths:
        if prefix and not path.startswith(prefix):
            needs.append(path)
            continue
        rel = path[len(prefix):]
        if coverage_algebra.is_judgeable_path(rel) or rel in CONFIG_PATHS_NEEDING_ATTESTATION:
            needs.append(path)
    return needs


def tree_changed_since_dispatch(
    project_dir: Path, manifest: dict
) -> "tuple[str, list[str] | str | None]":
    """Compare the working tree recorded at dispatch with the one now.

    Returns ``("unrecorded", None)`` for a manifest written before
    ``dispatch_tree`` existed, ``("unchanged", [])``, ``("changed", paths)``,
    or ``("unverifiable", reason)`` when either tree cannot be read.

    Prawduct's own session files (``core.GITIGNORE_ENTRIES``) are exempt by
    path rather than by trusting the product's ``.gitignore``: dispatch itself
    writes the marker and the dispatch clock after capturing the tree, and the
    reviewer must write its started marker and partial, so a repo missing the
    ignore entries would otherwise refuse every review over them. Nothing else
    is exempt here, because a diff cannot say who changed a path; what the
    caller then lets through unattested is :func:`drift_needing_attestation`'s
    answer, and the rest is the builder's call, made with the flag."""
    dispatch_tree = manifest.get("dispatch_tree")
    if not dispatch_tree:
        return "unrecorded", None
    capture = evidence.capture_tree(project_dir)
    if capture.get("status") != "ok":
        return "unverifiable", f"tree capture failed: {capture.get('reason', 'unknown')}"
    if capture["tree"] == dispatch_tree:
        return "unchanged", []
    # Rename detection off: the list feeds a relaxation (:func:`drift_needing_attestation`),
    # so a judgeable file moved to a free path must list its old path too.
    changed = evidence.tree_diff(project_dir, dispatch_tree, capture["tree"], renames=False)
    if changed is None:
        return "unverifiable", f"could not diff against dispatch tree {dispatch_tree[:12]}"
    # `tree_diff` paths are repo-root relative; the entries are project relative.
    rc, prefix, err = evidence.run_git(project_dir, "rev-parse", "--show-prefix")
    if rc != 0:
        return "unverifiable", f"could not locate the project in its repo ({err})"
    paths = [c for c in changed if not _is_session_file(c, prefix)]
    return ("changed", paths) if paths else ("unchanged", [])


def _attach_note(project_dir: Path, envelope: object, anchor: "str | None") -> None:
    """Put a stored fact on the notes transport (``evidence_notes``) — a fact
    just appended, or one a replayed dispatch found already stored, since only
    the retry can repair an attach the first attempt failed. ``attach`` is a
    no-op when the anchor's note already holds the fact.

    Advice, never authority: the fact is already in this clone's store, which
    is what every gate here reads, so a note that cannot be written costs only
    its reach to other clones. That is said on stderr and consolidation goes
    on; ``evidence status`` counts it and ``evidence sync`` re-attaches it. A
    ``skipped`` or ``present`` attach is silent — nothing failed."""
    if not isinstance(envelope, dict):
        return
    outcome = evidence_notes.attach(project_dir, envelope, anchor)
    if outcome.get("status") == "error":
        print(
            evidence_notes.unwritten_notice(
                "critic-consolidate",
                f"{envelope.get('kind')} fact {envelope.get('id')!r}",
                outcome.get("reason"),
            ),
            file=sys.stderr,
        )


def _is_session_file(path: str, prefix: str) -> bool:
    """Whether a repo-relative ``path`` is one of ``GITIGNORE_ENTRIES``, read
    with gitignore's own anchoring: an entry containing a ``/`` before its end
    is anchored at the project root (``prefix``); one without (``__pycache__/``)
    matches at any depth. A trailing ``/`` names a directory. A glob entry
    (``.prawduct/**/*.prawduct.tmp``, ``core.TEMP_SUFFIX``) is read as gitignore
    reads it: slash-free, against the basename at any depth; anchored, against
    the whole path, where ``**/`` is zero or more directories (``fnmatch``'s
    ``*`` already crosses ``/``, so dropping ``**/`` gives exactly that)."""
    parts = path.split("/")
    for entry in GITIGNORE_ENTRIES:
        is_dir = entry.endswith("/")
        name = entry.rstrip("/")
        if any(ch in name for ch in "*?["):
            if "/" in name:
                if fnmatch.fnmatchcase(path, prefix + name.replace("**/", "")):
                    return True
            elif fnmatch.fnmatchcase(parts[-1], name):
                return True
        elif "/" in name:
            anchored = prefix + name
            if path == anchored or (is_dir and path.startswith(anchored + "/")):
                return True
        elif (name in parts[:-1]) if is_dir else (parts[-1] == name):
            return True
    return False


def _tree_changed_refusal(
    project_dir: Path, review_id: str, state: str, detail: "list[str] | str"
) -> str:
    if state == "changed":
        needs = drift_needing_attestation(project_dir, detail)  # type: ignore[arg-type]
        free = [p for p in detail if p not in needs]
        what = (
            "the working tree changed between dispatch and consolidation: "
            + ", ".join(needs)
            + (f" (and, needing no attestation, {', '.join(free)})" if free else "")
        )
    else:
        what = f"could not confirm the working tree is unchanged since dispatch ({detail})"
    return (
        f"critic-consolidate: {what}. A reviewer may write only its started "
        f"marker and partial, so {review_id} is NOT consolidated; its partials "
        "stay on disk. This is the main session's decision, never a reviewer's:\n"
        "  - If a reviewer made the change: revert it, then `prawduct-hook "
        "critic-discard` and re-run the review.\n"
        "  - If you (the builder) made it while the review ran: `prawduct-hook "
        f'critic-consolidate {TREE_CHANGED_FLAG} "<what you changed and why>"` '
        "— the paths and your reason are written into the review fact."
    )


def _tree_changed_line(body: dict) -> str:
    changed = body.get(TREE_CHANGED_KEY)
    if not changed:
        return ""
    how = "recorded" if changed.get("attested") is False else "builder-attested"
    return f"\nTree changed during the review ({how}): {describe_tree_change(changed)}"


#: The ``origin`` of a resolution fact consolidate writes for a BLOCKING
#: test-failure finding the base tree already failed — the one resolution not
#: written by a ``verify-resolutions`` pass. Its home, and its one reader, is
#: ``dispositions`` (:func:`dispositions.resolution_detail_index`).
INHERITED_BASELINE_ORIGIN = dispositions.INHERITED_BASELINE_ORIGIN


def _inherited_baseline(project_dir: Path, manifest: dict, store: dict) -> dict:
    """The tree before the reviewed work, and what its suite run and the
    reviewed tree's own run say — or why neither can be trusted.

    Returns ``{"reason": str}`` when no waiver may fire, else ``{"run",
    "base_tree", "inherited", "new"}``: the base-tree run's id, the ids it
    failed among the reviewed tree's failures and the findings' named ids, and
    the reviewed tree's failures the base did NOT have (the ones this branch
    caused).

    The base is ``coverage.resolve_merge_base_tree``'s — the one prelude every
    gate anchors its span with — and it is refused unless it is genuinely
    BEFORE the reviewed work. A merge-base is "the tree before this work" only
    when the work is not in it, so three answers are refused: the moving
    ``HEAD~1`` fallback (the base is then this branch's own previous commit); a
    merge-base that is not an ancestor of (or equal to) the review interval's
    own base commit (work committed straight onto the base branch, where the
    merge-base is HEAD, the base tree holds the reviewed commits, and the
    builder's own red record reads as the base's run); and a base tree equal to
    the reviewed tree. Uncommitted work on a branch cut from its base is the
    ordinary case and passes: the merge-base is HEAD, but the interval starts
    there too, so nothing the review judged is in the base tree.

    The reviewed tree's own newest suite run must list EVERY failure (the
    100-id cap fails closed), because the caller also checks that each failure
    this branch caused is still answered by an unwaived finding: a reviewer
    that named only the inherited subset of a mixed red suite must not have the
    whole suite waived.
    """
    from . import coverage  # noqa: PLC0415 — lazy; coverage pulls git helpers

    resolved = coverage.resolve_merge_base_tree(project_dir)
    if resolved["status"] != "ok":
        return {"reason": f"no merge-base to compare against ({resolved['reason']})"}
    if resolved.get("moving"):
        return {"reason": (
            f"the base resolved to the moving {coverage.MOVING_FALLBACK_BASE} "
            "fallback (no origin/main, main or base_branch:), so the \"base\" is "
            "this branch's own previous commit — set base_branch: in "
            ".prawduct/project-state.yaml"
        )}
    merge_base = resolved["merge_base"]
    interval_base = manifest.get("base_commit")
    if not isinstance(interval_base, str) or not interval_base:
        return {"reason": (
            "the review's interval names no base commit, so nothing shows the "
            "merge-base is before the reviewed work"
        )}
    rc, _, _ = evidence.run_git(
        project_dir, "merge-base", "--is-ancestor", merge_base, interval_base
    )
    if rc != 0:
        rc_head, head, _ = evidence.run_git(project_dir, "rev-parse", "--verify", "-q", "HEAD")
        where = (
            "the merge-base is HEAD itself"
            if rc_head == 0 and head.strip() == merge_base
            else "the merge-base"
        )
        return {"reason": (
            f"{where} ({merge_base[:12]}), and this review's interval starts "
            f"before it at {interval_base[:12]}: commits the review judged sit on "
            f"the base branch {resolved['base_branch']}, so the base tree holds "
            "the work"
        )}
    base_tree = resolved["tree"]
    if base_tree == manifest["head_tree"]:
        return {"reason": (
            f"the merge-base tree {base_tree[:12]} is the reviewed tree, so a "
            "run on it is a run of this work"
        )}
    head_run, why = evidence.newest_suite_run(store, manifest["head_tree"])
    if head_run is None:
        return {"reason": f"the reviewed tree's own run cannot vouch: {why}"}
    head_failed, complete = evidence.run_failed_tests(head_run)
    if not complete:
        return {"reason": (
            f"the reviewed tree's run {head_run['id']} failed "
            f"{(head_run.get('body') or {}).get('failed')} test(s) but lists "
            f"{len(head_failed)} id(s) (the 100-id cap) — the unlisted ones may "
            "be new"
        )}
    review = next(
        (r for r in evidence.facts_of_kind(store, "review") if r.get("id") == manifest["id"]),
        {},
    )
    named = {
        t for f in coverage_algebra.blocking_findings(review)
        for t in (f.get("failed_tests") or []) if isinstance(t, str)
    }
    run_id, inherited, why = evidence.inherited_failures(
        store, base_tree, head_failed | named
    )
    if run_id is None:
        # Recording the base run now does not reach back: a waiver is written
        # only at the consolidation of the review whose finding it waives.
        return {"reason": (
            f"no base-tree run to match: {why}. A base run recorded after this "
            "review serves only later reviews' findings; this one clears through "
            "verify-resolutions"
        )}
    return {
        "run": run_id,
        "base_tree": base_tree,
        "inherited": inherited,
        "new": head_failed - inherited,
    }


def _waive_inherited_failures(
    project_dir: Path, manifest: dict, review_id: str, review_anchor: "str | None",
    refusals: "dict[str, str] | None" = None,
) -> "list[str] | None":
    """Waive each BLOCKING finding of ``review_id`` whose failing tests the base
    tree already failed. Returns the waived fids, or ``None`` when an append
    failed (the caller fails closed and a retry heals it).

    A finding qualifies only when it is BLOCKING, names a non-empty
    ``failed_tests``, EVERY id it names failed in :func:`_inherited_baseline`'s
    base-tree run too, and every failure of the reviewed tree's own run that
    the base did NOT have is named by a BLOCKING finding of this review that
    stays unwaived. The finding stays BLOCKING on the review fact; what is
    written is a ``waived`` resolution fact citing that run (``base_run``), so
    the record shows both the rating and why it no longer gates. Its id is
    ``{review_id}:{review_id}:{fid}`` — the resolution-id shape with the review
    as its own verifier — so a re-run finds it held and appends nothing.

    A finding that named tests and was NOT waived gets one line saying why. It
    goes into ``refusals`` (fid → reason), which the caller renders onto that
    finding's ``.critic-findings.json`` entry as ``not_waived`` — the surface a
    builder reads after any roster, where stderr is lost once consolidation
    runs inside SubagentStop — and is mirrored on stderr for the log.

    Runs in every mode, after the review fact is appended, because the review
    is what the waiver resolves: no separate round is owed for a failure the
    branch did not cause.
    """
    store = evidence.read_facts(project_dir)
    fact = next(
        (f for f in evidence.facts_of_kind(store, "review") if f.get("id") == review_id),
        None,
    )
    if fact is None:
        return []
    candidates = [
        f for f in coverage_algebra.blocking_findings(fact)
        if isinstance(f.get("fid"), str)
        and isinstance(f.get("failed_tests"), list)
        and f["failed_tests"]
    ]
    if not candidates:
        return []
    held = {
        f.get("id"): f for f in evidence.facts_of_kind(store, "resolution")
    }
    waived: list[str] = []
    pending: list[dict] = []
    for finding in candidates:
        res_id = f"{review_id}:{review_id}:{finding['fid']}"
        if res_id in held:
            _attach_note(project_dir, held[res_id], review_anchor)
            waived.append(finding["fid"])
        else:
            pending.append(finding)
    if not pending:
        return waived

    def refuse(fid: str, reason: str) -> None:
        if refusals is not None:
            refusals[fid] = reason
        print(
            f"critic-consolidate: {fid} names failing tests but was not waived "
            f"as inherited — {reason}.",
            file=sys.stderr,
        )

    base = _inherited_baseline(project_dir, manifest, store)
    if "reason" in base:
        for finding in pending:
            refuse(finding["fid"], base["reason"])
        return waived
    base_run, inherited = base["run"], base["inherited"]
    eligible: list[tuple[dict, list[str]]] = []
    unwaived_names: set[str] = set()
    for finding in pending:
        ids = [t for t in finding["failed_tests"] if isinstance(t, str)]
        missing = [t for t in ids if t not in inherited]
        if ids and not missing:
            eligible.append((finding, ids))
            continue
        unwaived_names.update(ids)
        refuse(finding["fid"], (
            f"{', '.join(missing) or 'its ids'} did not fail in the newest suite "
            f"run on the merge-base tree {base['base_tree'][:12]} (test-run "
            f"{base_run}; a newer green run supersedes a red one, and an id past "
            "its 100-id cap is never matched)"
        ))
    unanswered = sorted(base["new"] - unwaived_names)
    if unanswered:
        for finding, _ in eligible:
            refuse(finding["fid"], (
                f"the reviewed tree's run also fails {', '.join(unanswered)}, "
                "which the base did not, and no unwaived BLOCKING finding names "
                "them — a waiver would let them ride"
            ))
        return waived
    for finding, ids in eligible:
        fid = finding["fid"]
        named = ", ".join(ids)
        body = {
            "finding": {"review_id": review_id, "fid": fid},
            "disposition": "waived",
            "verified_by": review_id,
            "at_tree": manifest["head_tree"],
            "origin": INHERITED_BASELINE_ORIGIN,
            "base_run": base_run,
            "rationale": (
                f"Inherited failure: {named} also failed on the merge-base tree "
                f"(test-run {base_run}). The finding stays BLOCKING on the "
                "record; this branch did not cause it, so no fix round is owed."
            ),
        }
        result = evidence.append_fact(
            project_dir, "resolution", f"{review_id}:{review_id}:{fid}", body
        )
        if result["status"] != "appended":
            print(
                f"critic-consolidate: could not append the inherited-baseline "
                f"waiver for {fid} — {result['reason']}",
                file=sys.stderr,
            )
            return None
        _attach_note(project_dir, result.get("envelope"), review_anchor)
        print(
            f"critic-consolidate: waived {fid} as an inherited failure — {named} "
            f"also failed on the merge-base tree (test-run {base_run}); it stays "
            "BLOCKING on the record and needs no fix or verify-resolutions round.",
            file=sys.stderr,
        )
        waived.append(fid)
    return waived


def _load_partial(
    prawduct_dir: Path, manifest: dict, role: str, path: Path
) -> "tuple[dict | None, str]":
    """Read one reviewer partial and judge it: ``(data, "")`` when it is sound,
    ``(None, reason)`` when it is not. The body of :func:`check_partial`, kept
    separate only because consolidation needs the parsed record and a second
    read of the file would be a second verdict on bytes that may have changed.

    Every check consolidation makes on ONE partial lives here and nowhere else
    — parse, schema (:func:`validate_partial`), the keyed location, the role,
    the dispatching review's id and the commit it reviewed — so the verb a
    reviewer runs on its own file and the consolidation that later reads it
    cannot disagree. ``reason`` names the role and is a clause, not a sentence
    about what to do next: that is the caller's.
    """
    try:
        if path.resolve() != partial_path(prawduct_dir, role, manifest["id"]).resolve():
            return None, (
                f"partial {role!r} at {path} is not where this review keeps it "
                f"({partial_path(prawduct_dir, role, manifest['id'])})"
            )
        data = json.loads(path.read_text())
    except (OSError, ValueError) as exc:  # ValueError: see the findings-cache read
        return None, f"partial {role!r} unreadable ({exc})"
    valid, preason = validate_partial(data)
    if not valid:
        return None, f"partial {role!r} invalid — {preason}"
    if data["role"] != role:
        return None, (
            f"partial for {role!r} declares role {data['role']!r} — roster mismatch"
        )
    # Belt-and-braces against the commit binding being the ONLY one. The
    # keyed filename already stops a straggler from another review landing
    # here; this catches the case the name cannot — a reviewer handed the
    # wrong id in its dispatch prompt, writing to the right file with the
    # wrong review's identity. Stripped before comparing, because
    # surrounding whitespace normalizes identically and must not abort a
    # whole consolidation (the `files: []` lesson, same module): hard-fail
    # is for genuine ambiguity, which a different id is and a padded one
    # is not.
    review_id = manifest["id"]
    if data["dispatch_id"].strip() != review_id.strip():
        return None, (
            f"reviewer {role!r} was dispatched by {data['dispatch_id'].strip()} "
            f"but this manifest is {review_id} — the partial belongs to a "
            "different review"
        )
    if data["commit_reviewed"] != manifest["commit_reviewed"]:
        return None, (
            f"reviewer {role!r} reviewed {data['commit_reviewed'][:12]} but "
            f"dispatch was at {manifest['commit_reviewed'][:12]} — inconsistent, "
            "re-review"
        )
    return data, ""


def check_partial(
    prawduct_dir: Path, manifest: dict, role: str, path: Path
) -> "tuple[bool, str]":
    """Whether ``path`` is a partial consolidation would accept for ``role``.

    The one verdict on a single partial — :func:`_load_partial`'s, which
    :func:`consolidate`'s read loop and ``prawduct-hook validate-partial`` (a
    reviewer's own check before it returns, which also needs the parsed
    partial) both reach — so a partial the reviewer was told is sound cannot be
    refused when consolidation reads it. ``(True, "")`` or ``(False, reason)``;
    a parse failure's reason carries the decoder's line and column.
    """
    data, reason = _load_partial(prawduct_dir, manifest, role, path)
    return data is not None, reason


def _partial_failure_message(
    prawduct_dir: Path, manifest: dict, role: str, reason: str
) -> str:
    """Why consolidation refused, and the route that costs one reviewer.

    A bad partial leaves the others untouched on disk; the message says so and
    which ones, because nothing else tells the builder that a re-run of the
    whole round is not the only recovery. Every line is derived from the disk:
    the other roles are judged by :func:`check_partial`, so a role still in
    flight, a role that passed and a second failing one each read as what they
    are rather than as "the others passed".
    """
    roster = manifest["roster"]
    review_id = manifest["id"]
    passed: list[str] = []
    pending: list[str] = []
    failing: list[tuple[str, str]] = [(role, reason)]
    for other in roster:
        if other == role:
            continue
        opath = partial_path(prawduct_dir, other, review_id)
        if not opath.is_file():
            pending.append(other)
            continue
        ok, why = check_partial(prawduct_dir, manifest, other, opath)
        if ok:
            passed.append(other)
        else:
            failing.append((other, why))
    lines = [
        f"critic-consolidate: {reason} — fail-closed, not persisting a partial "
        "review as complete."
    ]
    for other, why in failing[1:]:
        lines.append(f"  Also failing: {why}.")
    if passed:
        lines.append(
            f"  The other {len(passed)} partial(s) passed and are kept on disk "
            f"({', '.join(passed)})."
        )
    if pending:
        lines.append(f"  Not yet written: {', '.join(pending)}.")
    names = [name for name, _ in failing]
    paths = ", ".join(str(partial_path(prawduct_dir, name, review_id)) for name in names)
    if roster == ["reviewer"] and not manifest.get("reviewer_model"):
        # The fork reviewed inline, so there is no reviewer to send back.
        lines.append(
            f"  Remedy: rewrite {paths} and re-run `prawduct-hook critic-consolidate`. "
            "Do not run `critic-begin` or `critic-discard` — they archive the "
            "partials that are sound."
        )
    else:
        who = " and ".join(f"`{name}`" for name in names)
        lines.append(
            f"  Remedy: re-dispatch the {who} `critic-reviewer` alone — the same "
            f"manifest and the same dispatch prompt — to rewrite {paths}; its "
            "SubagentStop re-runs consolidation. Do not run `critic-begin` or "
            "`critic-discard` — they archive the partials that are sound."
        )
    return "\n".join(lines)


#: `validate-partial`'s exit when the partial cannot be checked at all — no
#: readable or valid manifest owns it, or it is keyed to another review. Its
#: own code because the remedy differs from exit 1's: a reviewer cannot fix
#: its file into a review that consolidated already or is not its own, so it
#: stops. The same "could not answer" code the hook's other probes use.
VALIDATE_PARTIAL_CANNOT_CHECK = 3


def validate_partial_cmd(project_dir: Path, path_arg: str) -> int:
    """``prawduct-hook validate-partial <path>``: the reviewer's own check.

    Read-only. Finds which roster role of the pending review ``path`` is the
    keyed partial of, then reaches :func:`check_partial`'s verdict — the one
    consolidation will reach on the same file — and, on a pass, warns of each
    optional #847 field (``scope``/``closure``/``members``) consolidation would
    drop rather than refuse.

    The review is read from the partial's OWN ``.prawduct`` directory when the
    path sits in a partials directory (``<prawduct>/.critic-partials/<file>``),
    and from the caller's project only otherwise: a subagent's process can
    resolve a different checkout than the one that dispatched it, and the file
    is the one thing that names its review. A relative path is resolved against
    the project directory.

    Exits: 0 prints ``ok``; 1 means this file fails the check (a parse error
    with its line and column, or the validation reason) — fix it and re-run;
    :data:`VALIDATE_PARTIAL_CANNOT_CHECK` means there is nothing to check it
    against (no readable or valid manifest owns it, or it is keyed to another
    review) — the review consolidated already or is not the caller's, so the
    caller stops rather than rewriting the file.
    """
    target = Path(path_arg)
    if not target.is_absolute():
        target = project_dir / target
    try:
        resolved = target.resolve()
    except OSError as exc:
        print(f"validate-partial: cannot resolve {path_arg!r} ({exc})", file=sys.stderr)
        return VALIDATE_PARTIAL_CANNOT_CHECK
    if resolved.parent.name == PARTIALS_DIRNAME:
        prawduct_dir = resolved.parent.parent
    else:
        prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    mpath = manifest_path(prawduct_dir)
    try:
        manifest = json.loads(mpath.read_text())
    except (OSError, ValueError) as exc:
        print(
            f"validate-partial: no readable review manifest at {mpath} ({exc}) — "
            "there is no pending review to check this partial against (it may "
            "have consolidated already). Nothing to fix in the file: stop.",
            file=sys.stderr,
        )
        return VALIDATE_PARTIAL_CANNOT_CHECK
    ok, reason = validate_manifest(manifest)
    if not ok:
        print(
            f"validate-partial: invalid manifest — {reason}. Nothing to fix in "
            "the file: stop.",
            file=sys.stderr,
        )
        return VALIDATE_PARTIAL_CANNOT_CHECK
    for role in manifest["roster"]:
        if partial_path(prawduct_dir, role, manifest["id"]).resolve() == resolved:
            # :func:`check_partial`'s verdict, read through the loader it wraps
            # so the parsed partial is in hand for the drop warnings below.
            data, reason = _load_partial(prawduct_dir, manifest, role, target)
            if data is not None:
                # Optional #847 fields consolidation will DROP, not refuse — said
                # here, to the reader who can still rewrite them.
                for line in partial_scope_warnings(data):
                    print(f"validate-partial: warning: {line}", file=sys.stderr)
                print("ok")
                return 0
            print(f"validate-partial: {reason}", file=sys.stderr)
            return 1
    # `<role>.<review id>.json` is the keyed shape (:func:`partial_path`); a
    # file keyed to ANOTHER review id is a straggler or a replaced review's,
    # which no edit makes this review's. Any other wrong name is fixable.
    stem = resolved.name[: -len(".json")] if resolved.name.endswith(".json") else ""
    keyed_id = stem.split(".", 1)[1] if "." in stem else None
    if keyed_id is not None and keyed_id != manifest["id"]:
        print(
            f"validate-partial: {path_arg!r} is not keyed to the pending review "
            f"{manifest['id']} — it belongs to another review, which this one "
            "replaced or never was. Nothing to fix in the file: stop.",
            file=sys.stderr,
        )
        return VALIDATE_PARTIAL_CANNOT_CHECK
    print(
        f"validate-partial: {path_arg!r} is not a partial of review {manifest['id']} — "
        "write it at the path your manifest's `rendezvous` names for your role.",
        file=sys.stderr,
    )
    return 1

def _manifest_branch(prawduct_dir: Path) -> "str | None":
    """The ``branch`` the pending dispatch manifest recorded, or ``None`` when
    there is no manifest, it cannot be read, or it names none (a detached
    dispatch). Lenient on purpose: :func:`_consolidate` reads the manifest
    strictly and reports each of those itself."""
    try:
        data = json.loads(manifest_path(prawduct_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    branch = data.get("branch") if isinstance(data, dict) else None
    return branch if isinstance(branch, str) and branch else None


def _lead_with_moved_head(moved: "str | None", text: str) -> str:
    """``text`` led by the moved-HEAD sentence, unless there is none or ``text``
    already carries it (a paired review's native clause may), so it is said
    once. Marked as seen at consolidation: the briefing shows a record as
    written, after the builder may have recovered."""
    if not moved or moved in text:
        return text
    return f"At consolidation: {moved} {text}"


def grade_member_coverage(
    resolutions: "list[dict]", store: dict
) -> "tuple[list[dict], dict, list[dict]]":
    """Which reviewer resolutions may be appended, given the members their
    target findings recorded (#847 D2). Returns ``(kept, answers, withheld)``:

    - ``kept``: the resolutions to append, in order;
    - ``answers``: ``(review_id, fid)`` → the ``members`` array a kept
      resolution's fact carries, one answer per recorded id in the finding's
      order — only where member coverage was graded;
    - ``withheld``: ``{review_id, fid, missing}`` for each ``fixed`` resolution
      NOT appended because its ``members`` left a recorded id unanswered.

    **The rule.** A ``fixed`` resolution of a finding that recorded members is
    appended only when its own ``members`` answers every id — ``fixed``, or
    ``waived`` with a rationale. Otherwise it is withheld: no fact, which is
    the state omitting the finding from ``resolutions`` already produces, so
    the finding keeps blocking (``coverage_algebra.resolution_index`` lifts on
    any ``fixed`` fact). Withholding rather than appending a fact marked
    partial is what fails closed under every plugin version: an older reader
    would lift on a ``partial`` fact, and plugin pins are per project.

    Unchanged: a finding with no members, or a non-blocking one (``members`` on
    its resolution is ignored, never persisted; the roll-call shows members only
    for the blocking findings it names), a finding-level ``waived`` (its rationale covers
    the finding), and an observation's resolution. A malformed answer is
    dropped with a warning, which leaves its id unanswered — closed, not open.
    """
    recorded = evidence.findings_index(store)
    kept: list[dict] = []
    answers: dict = {}
    withheld: list[dict] = []
    warnings: list[str] = []
    for r in resolutions:
        key = (r["review_id"], r["fid"])
        finding = recorded.get(key) or {}
        # Graded only on a BLOCKING finding: those are the ones the verify
        # roll-call names, with their members (`account_for_prior_blockers_
        # directive`), and the only ones whose withheld fix "still blocks". A
        # warning's `fixed` is appended as before.
        members = finding.get("members") if finding.get("severity") == "blocking" else None
        ids = [
            m["id"] for m in members
            if isinstance(m, dict) and _nonempty_str(m.get("id"))
        ] if isinstance(members, list) else []
        if r["disposition"] != "fixed" or not ids:
            kept.append(r)
            continue
        given, dropped = resolution_member_answers(r)
        warnings += dropped
        warnings += [
            f"resolution {key[0]}/{key[1]}: member {mid!r} is not one the finding "
            "recorded; ignored"
            for mid in given if mid not in ids
        ]
        missing = [mid for mid in ids if mid not in given]
        if missing:
            withheld.append({"review_id": key[0], "fid": key[1], "missing": missing})
            continue
        answers[key] = [given[mid] for mid in ids]
        kept.append(r)
    _warn_dropped(warnings)
    return kept, answers, withheld


def withheld_members_clause(withheld: "list[dict]") -> str:
    """The sentence a consolidation that withheld a resolution appends to its
    ``NEXT-ACTION`` (#847 D2): which findings, and which member ids nothing
    answered. ``""`` when nothing was withheld. Said at consolidation only:
    nothing on the record says a resolution was withheld — the finding simply
    still blocks — so a record re-rendered on ingest has nothing to add here."""
    if not withheld:
        return ""
    named = "; ".join(
        f"{w['review_id']}/{w['fid']} (unanswered: {', '.join(w['missing'])})"
        for w in withheld
    )
    return (
        f" A `fixed` resolution was NOT recorded for {named}: that finding listed"
        " members, and its resolution's `members` must answer every id — `fixed`"
        " with the evidence read, or `waived` with a rationale — so it still"
        " blocks. Fix or waive each unanswered member, then verify again."
    )


def consolidate(
    project_dir: Path, *, trigger: str, tree_changed_by_builder: "str | None" = None,
    wait_for_native: bool = True,
) -> int:
    """Consolidate the pending review (:func:`_consolidate`), reporting a HEAD
    that left the review's branch (#1177) on EVERY exit.

    The one owner of that report, because every path that consolidates — the
    explicit command, the SubagentStop hook, the Stop backstop, a paired native
    review's ``submit`` — comes through
    here, and the manifest the branch is read from is deleted on success. HEAD
    is compared with the manifest's ``branch`` ONCE, at entry, and the answer
    rides whatever is emitted:

    - an exit that writes a carrier says it there: the record's
      ``next_action`` (the line a hook path's builder reads and a reviewing
      fork relays) and the in-flight no-op's stdout;
    - every other exit — a refusal (a tree changed since dispatch, a bad
      partial, a failed append, an invalid cache) or an exception — writes no
      carrier, so it is said on stderr AHEAD of whatever the refusal says
      there. A reviewer's ``git checkout <base>`` both detaches HEAD and
      changes the tree, and the tree refusal's remedy alone would send the
      builder to ``--tree-changed-by-builder`` without knowing HEAD is
      detached. stderr is the channel the refusal itself speaks on, and the
      one the Stop backstop hands to the agent when it blocks.
    """
    if trigger not in ledger.CONSOLIDATION_TRIGGERS:
        raise ValueError(
            f"consolidate: trigger must be one of {ledger.CONSOLIDATION_TRIGGERS}, "
            f"got {trigger!r}"
        )
    from . import head_guard  # noqa: PLC0415 — lazy, matching this module's other lib imports

    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    left = head_guard.left_branch(project_dir, _manifest_branch(prawduct_dir))
    moved = head_guard.message(left) if left else None
    if moved is None:
        return _consolidate(
            project_dir, trigger=trigger, tree_changed_by_builder=tree_changed_by_builder,
            moved=None, wait_for_native=wait_for_native,
        )
    import contextlib  # noqa: PLC0415 — only a moved HEAD pays for it
    import io  # noqa: PLC0415

    held = io.StringIO()
    rc: "int | None" = None
    try:
        with contextlib.redirect_stderr(held):
            rc = _consolidate(
                project_dir, trigger=trigger,
                tree_changed_by_builder=tree_changed_by_builder, moved=moved,
                wait_for_native=wait_for_native,
            )
    finally:
        # rc 0 is an exit whose carrier already says it (the record or the
        # in-flight no-op); anything else — a refusal, or an exception on its
        # way out — has none, so the warning leads its stderr.
        if rc != 0:
            print(f"PRAWDUCT WARNING: {moved}", file=sys.stderr)
        sys.stderr.write(held.getvalue())
    return rc


def _consolidate(
    project_dir: Path, *, trigger: str, tree_changed_by_builder: "str | None",
    moved: "str | None", wait_for_native: bool = True,
) -> int:
    """Merge complete reviewer partials into evidence facts + the derived
    cache. Idempotent. Reached only through :func:`consolidate`; ``moved`` is
    its moved-HEAD sentence, or ``None``, for the carriers written here.

    ``trigger`` names the calling path (one of ``ledger.CONSOLIDATION_TRIGGERS``)
    and is recorded on the ``review.critic`` ledger event. Required, and never
    derived here: every path reaches this function with the same state, so only
    the caller knows which one it is. An unknown value raises ``ValueError``
    before anything is read or written — it is a caller bug, not a review state.

    ``wait_for_native`` False closes a paired round without waiting for its
    native rated list, for a caller that knows the list will not come (the
    session is ending with nothing in flight, or the builder saw the native
    agent end without submitting it).

    Exit codes:
      - ``0`` + ``no-op:`` — nothing to do (no manifest, a paired round still
        inside its wait for the native rated list, or roster incomplete —
        the message names the missing roles). The common in-flight case as
        reviewers finish one by one; the incomplete message also states the
        dispatch age and whether silence is still normal (wait) or past the
        grace window (critic-end + re-dispatch).
      - ``0`` + ``consolidated:`` — review fact appended (or already present),
        resolution facts appended (a verify pass's, and any inherited-baseline
        waivers), cache regenerated, ledger anchored, marker cleared, partials
        removed.
      - ``1`` — fail-closed: malformed manifest/partial, a partial reviewed a
        different commit than dispatched, off-protocol resolutions, a
        resolution referencing a finding the store doesn't hold, a working
        tree that changed since dispatch in a path
        :func:`drift_needing_attestation` names, without ``tree_changed_by_builder``
        (:func:`tree_changed_since_dispatch`), a store write failure, or a
        ledger failure. Nothing partial is persisted as
        complete; the manifest is left in place so the fix can retry (fact
        appends already made are healed by the id-idempotency probe).
    """
    prawduct_dir = gitstate.get_prawduct_dir(project_dir)
    mpath = manifest_path(prawduct_dir)
    if not mpath.is_file():
        print(
            "no-op: no pending review manifest — nothing to consolidate."
            + _already_consolidated_note(prawduct_dir)
        )
        return 0

    try:
        manifest = json.loads(mpath.read_text())
    except (OSError, ValueError) as exc:
        # `ValueError`, the same widening `manifest_condition` carries and for
        # the same disk: an undecodable manifest raises `UnicodeDecodeError`,
        # which the narrow tuple let out as a traceback on a path the
        # SubagentStop hook drives — instead of this exit 1.
        print(f"critic-consolidate: manifest unreadable ({exc})", file=sys.stderr)
        return 1
    ok, reason = validate_manifest(manifest)
    if not ok:
        print(f"critic-consolidate: invalid manifest — {reason}", file=sys.stderr)
        return 1

    roster = manifest["roster"]
    review_id = manifest["id"]
    is_verify = manifest["mode"] == _VERBOSE_VERIFY_RESOLUTIONS

    # Collect partials; missing roles → incomplete no-op (still in flight).
    partials: list[dict] = []
    missing: list[str] = []
    for role in roster:
        ppath = partial_path(prawduct_dir, role, review_id)
        if not ppath.is_file():
            missing.append(role)
            continue
        data, why = _load_partial(prawduct_dir, manifest, role, ppath)
        if data is None:
            print(
                _partial_failure_message(prawduct_dir, manifest, role, why),
                file=sys.stderr,
            )
            return 1
        partials.append(data)

    if missing:
        # A moved HEAD is said here too, though no record is written: a review
        # in flight is when a reviewer's checkout would have moved it, and the
        # caller who ran the command is reading this message.
        print(_lead_with_moved_head(
            moved,
            _incomplete_noop_message(
                missing, len(partials), len(roster), review_id, prawduct_dir,
                handed_off=bool(manifest.get("reviewer_model"))),
        ))
        return 0

    # A paired native review's rated list (#1355). The round waits for it past
    # the Critic's roster, up to its limit (`native_review.native_wait`), unless
    # the caller knows it will never come (`wait_for_native=False`). Read
    # against the partials as their reviewers wrote them, which is what its
    # references name; an unreadable list is recorded as unrated and never
    # fails the Critic's round.
    native = None
    if manifest.get("native_review"):
        from . import native_review  # noqa: PLC0415 — lazy, matching this module's other lib imports

        if wait_for_native:
            deadline = native_review.native_wait(prawduct_dir, manifest, start=True)
            if deadline is not None:
                print(_lead_with_moved_head(moved, "no-op: " + native_review.wait_sentence(deadline)))
                return 0
        native_partial, unrated_reason = _load_native_partial(prawduct_dir, manifest, partials)
        native = {
            "partial": native_partial,
            "keys": {ref: _item_key(item) for ref, item in critic_item_refs(partials).items()},
            "block": native_review.native_block(prawduct_dir, manifest, native_partial,
                                                waited_for=wait_for_native, unrated_reason=unrated_reason),
        }

    # Observations arrive from every stage, and a finding a reviewer still
    # rates `note` joins them here rather than being refused.
    partials, demoted = demote_note_findings(partials)
    if demoted:
        print(
            f"critic-consolidate: recorded {demoted} finding(s) rated `note` as "
            "observations — a note is not a finding, gates nothing and is owed "
            "no disposition.",
            file=sys.stderr,
        )
    # What is enforced: `_validate_observations` refuses a `blocking` entry at
    # every stage, and at the boundary an entry rated `warning` is promoted
    # into `findings` (`promote_rated_observations`). An entry that carries no
    # rating at all is taken as the reviewer's observation; nothing here can
    # tell a WARNING the reviewer chose not to rate from a true observation.
    # A narrowed repeat's findings below BLOCKING on files it read for BLOCKING
    # only are observations; the promotion below leaves those files' rated
    # observations where they are, so the count is what consolidation demoted.
    narrowed_count: "int | None" = None
    narrowed_files = frozenset(manifest.get(FILES_BLOCKING_ONLY_KEY) or [])
    if narrowed_files:
        partials, narrowed_count = narrow_blocking_only_findings(partials, sorted(narrowed_files))
        if narrowed_count:
            print(
                f"critic-consolidate: recorded {narrowed_count} finding(s) below BLOCKING "
                "as observations — each names only files this review read for BLOCKING "
                f"only (`{FILES_BLOCKING_ONLY_KEY}`), which a boundary review on this "
                "branch already rated on every goal.",
                file=sys.stderr,
            )
    if stage_of_manifest(manifest) == STAGE_BOUNDARY:
        partials, promoted = promote_rated_observations(partials, narrowed_files)
        if promoted:
            print(
                f"critic-consolidate: promoted {promoted} observation(s) rated "
                "`warning` into findings — at the boundary a WARNING is a "
                "finding, so the rating is kept rather than dropped.",
                file=sys.stderr,
            )

    # A reviewer's resolutions may only arrive from a verify-resolutions
    # dispatch — they WEAKEN gates (they unblock findings), so off-protocol ones
    # fail closed. The one resolution written in other modes is consolidate's
    # own inherited-baseline waiver, computed from facts, never from a partial.
    resolutions: list[dict] = []
    seen_res: set[tuple[str, str]] = set()
    for partial in partials:
        entries = partial.get("resolutions") or []
        if entries and not is_verify:
            print(
                f"critic-consolidate: partial {partial['role']!r} carries "
                f"resolutions but the dispatch mode is {manifest['mode']!r} — "
                "only a verify-resolutions dispatch may carry a reviewer's "
                "resolutions; "
                "fail-closed.",
                file=sys.stderr,
            )
            return 1
        for r in entries:
            key = (r["review_id"], r["fid"])
            if key not in seen_res:
                seen_res.add(key)
                resolutions.append(r)

    store = evidence.read_facts(project_dir)
    if store["status"] == "error":
        print(
            f"critic-consolidate: evidence store unreadable — {store['reason']}",
            file=sys.stderr,
        )
        return 1
    if resolutions:
        known = _known_findings_index(store)
        # A verify pass may also confirm an observation fix, named by its `O-n`
        # id in the same slot. Recording it is what lets the round count as
        # having verified something, and the fix as fixed rather than accepted.
        observed = set(evidence.observations_index(store))
        for r in resolutions:
            key = (r["review_id"], r["fid"])
            if key in observed and key not in known:
                if r["disposition"] != "fixed":
                    print(
                        f"critic-consolidate: resolution of observation "
                        f"{r['fid']!r} of review {r['review_id']!r} is "
                        f"{r['disposition']!r} — an observation gates nothing, so "
                        "the only verdict that records anything is 'fixed'; "
                        "fail-closed.",
                        file=sys.stderr,
                    )
                    return 1
                continue
            if key not in known:
                print(
                    f"critic-consolidate: resolution targets finding "
                    f"{r['fid']!r} of review {r['review_id']!r}, which the "
                    "evidence store does not hold — a resolution must "
                    "reference a recorded finding or observation; fail-closed.",
                    file=sys.stderr,
                )
                return 1
    resolutions, member_answers, withheld = grade_member_coverage(resolutions, store)

    dropped = 0
    if is_verify:
        partials, dropped = scope_verify_observations(partials, store)
        if dropped:
            print(
                f"critic-consolidate: dropped {dropped} observation(s) that judge no "
                "named fix — in `verify-resolutions` an observation carries "
                "`about: {review_id, fid}` naming the prior finding or observation "
                "whose fix it judges; anything else waits for the boundary review.",
                file=sys.stderr,
            )

    # All preconditions met — append the review fact (idempotent by id: the
    # CRT-4B7X double-consolidate race appends exactly one).
    already = any(
        f.get("id") == review_id for f in evidence.facts_of_kind(store, "review")
    )
    if not already:
        # The dispatch mark is READ here and CONSUMED by the ledger append
        # below: the fact is minted first, so the mark `critic-begin` wrote is
        # still on disk. `peek` makes the same tree judgement `consume` will —
        # one judgement, so the fact and the ledger event cannot disagree about
        # whether the mark is this review's — and clears nothing, because the
        # ledger still needs it. A clock is advice: an unreadable mark or a
        # failed git read records the fact as not measured, never fails it.
        from . import review_dispatch  # noqa: PLC0415 — lazy, as this module's other lib imports are

        dispatched_at, _clock_reason = review_dispatch.peek(
            prawduct_dir, "review.critic", review_dispatch.head_sha(project_dir)
        )
        body = build_fact_body(manifest, partials, dispatched_at=dispatched_at, store=store,
                               native=native)
        if dropped:
            # On the fact, not only stderr: without it a verify pass that noticed
            # nothing and one whose every observation was dropped read alike, and
            # the narrowing's own yield could not be measured.
            body["observations_dropped"] = dropped
        if narrowed_count is not None:
            # Zero included, for the same reason: a narrowed review that demoted
            # nothing must read apart from one that was never narrowed.
            body[FINDINGS_NARROWED_KEY] = narrowed_count
        tree_state, tree_detail = tree_changed_since_dispatch(project_dir, manifest)
        if (
            tree_state == "changed"
            and not tree_changed_by_builder
            and not drift_needing_attestation(project_dir, tree_detail)  # type: ignore[arg-type]
        ):
            body[TREE_CHANGED_KEY] = {
                "paths": tree_detail, "reason": RECORDS_ONLY_REASON, "attested": False,
            }
        elif tree_state in ("changed", "unverifiable"):
            if not tree_changed_by_builder:
                print(_tree_changed_refusal(project_dir, review_id, tree_state, tree_detail),
                      file=sys.stderr)
                return 1
            body[TREE_CHANGED_KEY] = {
                "paths": tree_detail if tree_state == "changed" else [],
                "reason": tree_changed_by_builder,
                "attested": True,
            }
            if tree_state == "unverifiable":
                body[TREE_CHANGED_KEY]["unverifiable"] = tree_detail
        result = evidence.append_fact(project_dir, "review", review_id, body)
        if result["status"] != "appended":
            print(
                f"critic-consolidate: could not append review fact — "
                f"{result['reason']}",
                file=sys.stderr,
            )
            return 1
        review_anchor = evidence.review_anchor(body)
        _attach_note(project_dir, result.get("envelope"), review_anchor)
    else:
        stored = next(
            (f for f in evidence.facts_of_kind(store, "review") if f.get("id") == review_id),
            None,
        )
        review_anchor = evidence.review_anchor(stored.get("body")) if stored else None
        _attach_note(project_dir, stored, review_anchor)

    # Resolution facts (D5) — deterministic ids so a retry appends nothing new,
    # but still re-attaches: the retry is the only pass that can repair a note
    # its first attempt failed to write.
    appended_resolutions = 0
    for r in resolutions:
        res_id = f"{review_id}:{r['review_id']}:{r['fid']}"
        held = next(
            (
                f for f in evidence.facts_of_kind(evidence.read_facts(project_dir), "resolution")
                if f.get("id") == res_id
            ),
            None,
        )
        if held is not None:
            _attach_note(project_dir, held, review_anchor)
            continue
        res_body = {
            "finding": {"review_id": r["review_id"], "fid": r["fid"]},
            "disposition": r["disposition"],
            "verified_by": review_id,
            "at_tree": manifest["head_tree"],
            "rationale": r.get("rationale"),
        }
        if (r["review_id"], r["fid"]) in member_answers:
            res_body["members"] = member_answers[(r["review_id"], r["fid"])]
        result = evidence.append_fact(project_dir, "resolution", res_id, res_body)
        if result["status"] != "appended":
            print(
                f"critic-consolidate: could not append resolution fact — "
                f"{result['reason']}",
                file=sys.stderr,
            )
            return 1
        # A resolution rides on the note of the review that verified it, so the
        # fix's verdict travels with the round that judged it.
        _attach_note(project_dir, result.get("envelope"), review_anchor)
        appended_resolutions += 1

    # Inherited-baseline waivers: a BLOCKING test failure the merge-base tree
    # already had is resolved here, from the base run's fact, not by a round.
    # The renderers below read the waivers back from the store re-read next.
    waiver_refusals: dict[str, str] = {}
    if _waive_inherited_failures(
        project_dir, manifest, review_id, review_anchor, waiver_refusals
    ) is None:
        return 1

    # Regenerate the derived cache FROM the stored fact (D7) — re-read so a
    # retry after a partial failure renders the original fact, not a new one.
    store = evidence.read_facts(project_dir)
    fact = next(
        (
            f
            for f in evidence.facts_of_kind(store, "review")
            if f.get("id") == review_id
        ),
        None,
    )
    if fact is None:
        print(
            "critic-consolidate: internal error — appended review fact "
            f"{review_id!r} not readable back from the store.",
            file=sys.stderr,
        )
        return 1
    # One ledger read per consolidation, shared by the cache record and the
    # relayed NEXT-ACTION line, so the two carriers of the same sentence cannot
    # quote different prices. Unavailable is a first-class answer here — the
    # formatter says so out loud rather than dropping the clause.
    from . import telemetry  # noqa: PLC0415 — lazy, matching this module's other lib imports

    price_sentence = telemetry.format_round_price(telemetry.round_price(prawduct_dir))

    # At most two git reads per consolidation (`commit_cost`'s always, and
    # `capture_tree`'s on a verify close, the only arm that reads it), beside
    # the one ledger read, and both feed ONE rendered sentence for the
    # same reason the ledger read is single: the relayed NEXT-ACTION and the
    # cache record must not be able to answer the same question differently.
    # `commit_cost` asks the SAME predicate the coverage gate will charge on —
    # never a cheaper proxy for it — so the sentence cannot promise a price the
    # gate then disagrees with.
    from . import coverage  # noqa: PLC0415 — lazy, matching this module's other lib imports

    # #851: `commit_cost` cannot know a review just anchored on this tree, and
    # after one has, "a fix rides free" is false regardless of paths. The fact
    # was written moments ago, so its head_tree IS the anchor to compare.
    #
    # Gated on `is_verify` deliberately, and this is NARROWER than the tree
    # test alone would allow. #851's evidence is entirely about a
    # `verify-resolutions` anchor, and the arm it renders names that pass as
    # the one closing the next delta. Whether a cumulative anchor should say
    # the same thing — and name which pass — is not established, so the other
    # modes keep the ordinary arms they rendered before this existed. Advice
    # under-claims rather than naming a pass nobody has checked is the closer.
    # Only the verify arm reads this capture, so only it pays for one.
    close_capture = evidence.capture_tree(project_dir) if is_verify else None
    tree_now_covered = is_verify and tree_is_covered_by(
        close_capture,
        (fact.get("body") or {}).get("head_tree"),
    )
    cost_sentence = cost_lead(
        coverage.commit_cost(project_dir),
        tree_now_covered,
        judgeable_untracked(close_capture),
    )
    rides_next_review = _plan_owes_a_later_review(
        project_dir, prawduct_dir, store.get("facts") or [], fact
    )

    # The merge base, resolved ONCE per consolidation and handed to both of
    # its readers below: the carried blockers' composition starts there, and
    # the rounds clause counts the lineage from it (#815) — one lineage walk.
    merge_base = coverage.resolve_merge_base_tree(project_dir)
    carried = (
        carried_blocking(
            store.get("facts") or [], manifest.get("base_tree"), review_id,
            gate_counted_blockers(
                project_dir, store.get("facts") or [], manifest.get("base_tree"),
                resolved=merge_base, read=store,
            ),
            anchor_id=manifest.get(coverage_algebra.VERIFIES_KEY),
        )
        if is_verify
        else []
    )

    # The delta verdict and the span verdict, in one breath — on the one close
    # where the delta verdict is routinely read as branch clearance. A clean
    # `verify-resolutions` pass says the review is over about a diff it chose,
    # and the branch it was run on may never have been reviewed end to end.
    #
    # Scoped to that close on purpose. With blocking findings the next move is
    # to fix them and the branch question is moot; with a carried blocker the
    # line already says NOT DONE; and in the other modes today's "go ask the
    # gate" text is what ships. The cost lands where it is affordable: composing
    # the span can take seconds on a large store, against a review that just
    # took minutes, and the memo it warms is the one the builder's next
    # `check-cumulative-critic` reads.
    span = None
    if is_verify and not (fact_body_counts(fact).get("blocking") or carried):
        answer = gates.branch_coverage_verdict(project_dir)
        span = span_clause(answer, _span_commits(project_dir, answer))

    uncertified = _uncertified_open_chunks(project_dir, prawduct_dir, store, fact)

    # #815: how many rounds this branch has bought, said where the builder
    # decides whether to buy another — the gate prints it only after one is
    # bought. One lineage walk over the store just re-read, so the count
    # includes this review and matches what the gate will print next. Rendered
    # once and handed in like the price, so both carriers say the same thing.
    # `merge_base` is the one resolved above for the carried blockers.
    tally = (
        coverage.count_branch_rounds(
            project_dir, store.get("facts") or [], merge_base["merge_base"]
        )
        if merge_base["status"] == "ok"
        else {"status": "unavailable", "reason": merge_base["reason"]}
    )
    rounds_clause = coverage.branch_rounds_clause(tally)

    record = fact_to_cache_record(
        fact, price_sentence, carried, span, cost_sentence, rides_next_review, uncertified,
        store=store, not_waived=waiver_refusals, prawduct_dir=prawduct_dir,
        rounds_clause=rounds_clause,
    )
    record["next_action"] = _lead_with_moved_head(
        moved, record["next_action"] + withheld_members_clause(withheld)
    )
    findings_path = findings_cache_path(prawduct_dir)
    atomic_write_text(findings_path, json.dumps(record, indent=2))

    # Belt-and-suspenders: the cache we just rendered must satisfy the schema
    # its readers trust. If it doesn't, that is a bug in fact_to_cache_record —
    # fail loudly rather than anchor an invalid record in the ledger.
    if not gates.validate_critic_findings(findings_path):
        print(
            "critic-consolidate: internal error — rendered cache record failed "
            "schema validation; not anchoring in the ledger.",
            file=sys.stderr,
        )
        return 1

    # Anchor in the governance ledger (telemetry + v2 gate continuity), once
    # per review. The fact append is idempotent by (kind, id), but this ledger
    # has neither key nor dedupe, and `review-stats` counts its lines — so a
    # second consolidation would double-count the review in the very instrument
    # review proportionality is measured with. Two paths reach one: a REPLAY
    # (this manifest and its partials re-materializing after success, or a
    # crash between the fact append and remove_partials), which the probe
    # closes; and an OVERLAP past the manifest check, which it only narrows —
    # read-then-write, no lock.
    if ledger.review_event_exists(prawduct_dir, review_id):
        print(
            f"critic-consolidate: {review_id} is already anchored in the "
            "ledger — not appending a second event.",
            file=sys.stderr,
        )
    else:
        models = [p.get("model") for p in partials if p.get("model")]
        argv = ["--event", "review.critic", "--trigger", trigger]
        if manifest.get("scope"):
            argv += ["--scope", manifest["scope"]]
        # The event's one `chunk` is the first the review names — `chunks`, or
        # a pre-`chunks` manifest's bare `chunk` — by the one reader rule.
        from . import plan_status  # noqa: PLC0415 — lazy, matching this module's other lib imports

        named = plan_status.fact_chunks(manifest)
        if named:
            argv += ["--chunk", named[0]]
        if models:
            argv += ["--model", models[0]]
        rc = ledger.ledger_append(project_dir, argv)
        if rc != 0:
            print(
                "critic-consolidate: ledger append failed — leaving the manifest "
                "in place so consolidation can retry.",
                file=sys.stderr,
            )
            return 1

    # Telemetry, not a gate: which RULES fired (`docs/governance-telemetry.md`).
    # A finding that quotes a rule's opening words is a rule doing its job, and
    # counting those is what turns "the corpus helps" from an impression into a
    # number — the join is `learning.written` minus `learning.fired` on the unit
    # hash, which is the list of rules nobody has ever cited.
    #
    # Every file the resolver returns, not just `core.md`: a reviewer reads the
    # area files the harness loaded, so a finding may cite a rule from any of
    # them. BEST-EFFORT — a measurement of a review that already happened must
    # not change the review's exit code, so the failure is one NOTE.
    try:
        from . import learnings_files  # noqa: PLC0415 — lazy, matching this module's other lib imports

        # Citations resolved ONCE for the whole corpus, then matched against
        # each finding: the alternative re-reads and re-normalizes several
        # hundred units per finding, which is the same work N times.
        citations: list[tuple[str, str, str]] = []  # (opening, rel, unit_hash)
        for rules_path in learnings_files.resolve(project_dir).files:
            rel = rules_path.relative_to(project_dir).as_posix()
            for unit in learnings_files.rule_units(
                rules_path.read_text(encoding="utf-8")
            ):
                opening = learnings_files.unit_citation(unit)
                if opening:
                    citations.append((opening, rel, learnings_files.unit_hash(unit)))
        for finding in record.get("findings") or []:
            # `summary` and `recommendation` are the finding's two prose fields
            # (`fact_to_cache_record` builds them from the partial's `title` and
            # `recommendation`); `goal` and `severity` are enums no rule text
            # can appear in. Normalized through the SAME function that made the
            # openings, or the substring test is comparing two spellings.
            text = learnings_files.normalize_unit(
                f"{finding.get('summary') or ''} {finding.get('recommendation') or ''}"
            )
            if not text:
                continue
            for opening, rel, unit in citations:
                if opening in text:
                    # Keyed by (kind, session, file, unit_hash, review_id), so
                    # two findings citing one rule in one review are ONE line:
                    # the question is "did this rule fire in this review", and
                    # a per-finding count would grade reviewers' wording.
                    ledger.append_learning_event(
                        project_dir, "learning.fired",
                        file=rel, unit_hash=unit, review_id=review_id,
                        scope=manifest.get("scope"),
                    )
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- telemetry must never change a review's exit code
        print(
            "critic-consolidate: NOTE: `learning.fired` was not recorded for "
            f"{review_id} ({type(exc).__name__}: {exc}) — this review's rule "
            "citations are missing from the governance ledger, so rules it "
            "exercised will read as never-fired. The review itself is complete.",
            file=sys.stderr,
        )

    # Persisted + anchored. Clear the critic-active marker and remove the
    # partials so a repeat call (or a straggler SubagentStop) is a clean no-op.
    critic_marker.clear_marker(prawduct_dir)
    remove_partials(prawduct_dir)

    fact_body = fact.get("body") or {}
    counts = fact_body.get("counts") or {}
    res_note = f", {appended_resolutions} resolution fact(s)" if resolutions or withheld else ""
    if withheld:
        res_note += f" ({len(withheld)} withheld: members unanswered)"
    all_findings = fact_body.get("findings") or []
    groups = likely_duplicate_groups(all_findings)
    # A finding count is not a defect count: reviewers hold disjoint goals, so
    # two of them meeting one defect produce two findings that no exact merge
    # key can collapse. Say so here rather than let the raw count read as
    # thoroughness and drive disposition work that is partly duplicated.
    dupe_note = (
        f" (~{distinct_finding_count(all_findings, groups)} distinct; "
        f"{len(groups)} likely-duplicate group(s): "
        f"{'; '.join('+'.join(g) for g in groups)})"
        if groups
        else ""
    )
    # ...and then RENDER each group as one defect. The summary line above tells
    # the builder a number; what they act on is the list, and a list of three
    # separately-worded findings reads as three pieces of work no matter what
    # the count said. Every fid stays visible — this is a presentation of an
    # advisory grouping, never a merge, so nothing can be dropped by a wrong
    # group (the standing reason `merge_findings` refuses fuzzy keys in the
    # WRITE path).
    group_lines = _render_duplicate_groups(all_findings, groups)
    print(
        f"consolidated: {counts.get('blocking', 0)} blocking, "
        f"{counts.get('warning', 0)} warning, {counts.get('note', 0)} note"
        f"{dupe_note} "
        f"from {len(partials)} reviewer(s) → fact {review_id}{res_note} + "
        f"{findings_path.name} + ledger anchor; marker cleared."
        + group_lines
        # Only when there is something to fix — a clean pass that ended with a
        # fix strategy attached would read as work it does not have.
        + (_BATCH_FIX_DIRECTIVE if all_findings else "")
        # Last: the directive above continues the summary sentence inline.
        + _tree_changed_line(fact_body)
    )
    # When a reviewing fork runs this command itself, everything above lands in
    # the REVIEWER's context and dies there — the builder never sees a word of
    # it. This one line is the part that has to travel: both protocol files tell
    # that fork to relay `NEXT-ACTION:` verbatim as its closing line. Code owns
    # the wording so it cannot be paraphrased into something weaker, and so it
    # stays identical to the `next_action` the builder reads in
    # `.critic-findings.json` whenever the reviewers were dispatched instead —
    # identical by construction: it IS that record's sentence, rendered once.
    print("NEXT-ACTION: " + record["next_action"])
    return 0


def remove_partials(prawduct_dir: Path) -> None:
    """Remove the manifest + every partial + the partials directory. Best-effort
    and idempotent — a missing file is fine (the point is that nothing pending
    remains). Public: ``critic-begin`` also calls this so every review starts
    from a clean partials dir — consolidate removes partials only on success, so
    a waived or stale-failed review leaves them behind.

    **The reason changed when partials gained review identity, and this is its
    one home.** It used to be a correctness requirement: a leftover partial at
    the same commit as a fresh dispatch would merge as if the new reviewer had
    written it. Keying by review id makes that impossible — a leftover is named
    as foreign, never merged. What remains is hygiene, and it is still worth
    doing: the directory stops accumulating debris no reader can use, and the
    archive stays the single place an unconsolidated review's trace lives."""
    pdir = partials_dir(prawduct_dir)
    if not pdir.is_dir():
        return
    # The LISTING is guarded, not only the per-child unlink. Both callers reach
    # here one line after `_archive_leftovers`, which degrades rather than
    # raising when this same directory cannot be read — so leaving this
    # `iterdir` bare re-raised the exception that function had just absorbed,
    # and did it AFTER its caller had printed that the partials were deleted but
    # BEFORE the marker was cleared. The operator was told the destructive thing
    # happened, and left in the wedged state anyway. Hygiene must never be the
    # step that strands someone.
    try:
        children = list(pdir.iterdir())
    except OSError:
        children = []
    for child in children:
        try:
            child.unlink()
        except OSError:
            pass
    try:
        pdir.rmdir()
    except OSError:
        pass
