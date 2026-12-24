"""What ONE Critic reviewer loads before it sees a line of diff, priced as a sum.

#850. Every governance prose file carries a token budget and every budget is
green; nothing prices the total, and the total is what a reviewer pays. Between
July and September the budgeted set went 3 files / 10,214 tokens to 11 files /
46,964 — 4.6x — with every individual raise scrutinised and approved on its
merits. No single decision looks wrong, which is exactly why the sum needs an
owner: `nonfunctional-requirements.md` § Direction makes review wall-clock a P0
constraint whose two levers are run-count and **unit-cost via the reviewer's
payload**, and this is the only assertion in the repo pointed at the second.

**Route-keyed, because the payload is.** #850 quoted one number (~26k) for what
a reviewer reads. The dispatch path falsifies it: `skills/critic/SKILL.md` sends
a `chunk` / `verify-resolutions` reviewer to `goals-1-3.md` and tells it to read
*"nothing else — not the two files below"*, while `final` / `cumulative` gets
the seven-goal protocol, the lifecycle table and the framework checks. Those are
8,743 and 22,714 tokens respectively, so a single ceiling over the union would
price a payload nobody loads and would let the cheap route's cost double without
anything going red. The split mirrors `review-cycle.md`'s own stage-keyed rigor
rule, and it is the reason the `goals-1-3.md` split was built in the first
place.

**Its expected yield, stated so it can be judged later** (the NFR norm requires
a new control to name the yield it expects and emit it observably): this refuses
an edit that grows a reviewer's payload without the grower saying so. It is
prevention, not relief — it shrinks nothing today. If a year passes with no
entry below moving and no raise declared, it fired zero times and the honest
reading is that per-file budgets were already sufficient; retire it then rather
than defend it on principle. The readings are dated and carry what moved them,
so that question is answerable from `git log -p` on this file.

**What turns this red:** any member file growing past the recorded sum, a
ceiling left above its reading after a cut, and a file joining a route's payload
via an explicit `${CLAUDE_SKILL_DIR}/…` route without joining its sum.

**What it deliberately does NOT cover, because a ceiling that overstates its
reach is worse than none.** `_routed_protocol_files` matches only the explicit
`${CLAUDE_SKILL_DIR}/…` form, so four classes of read are outside these sums
and outside the "cannot join the dispatch without joining a sum" guarantee:

* **Bare-name sibling reads.** `SKILL.md` blesses them explicitly ("When the
  protocol refers to a sibling by bare name, read it from `${CLAUDE_SKILL_DIR}/`")
  and `review-protocol.md` already uses them, so a protocol file can be pulled
  in by a citation this deriver cannot see.
* **Files one level up.** The same paragraph routes reviewers to
  `../../docs/principles.md` and `../../docs/norms.md`; neither is summed
  here.
* **Product-side reads.** A reviewer may open the governed product's own
  `.claude/rules/learnings/` — `core.md` alone is ~22,514 tokens in THIS repo,
  comparable to the whole priced single-pass-full route below, so the largest
  single input to a real review is not in any figure here and varies per product.
  (Recompute rather than trusting that figure: it moves with every rules edit,
  and this sentence's previous version quoted a BYTE count as tokens.)

Widening the deriver to chase citations was considered and not built: it would
have to resolve prose references transitively, and a guard that silently
resolves *some* of them is the false-completeness this note exists to prevent.
The sums below are a floor on the framework-controlled payload, not a total.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"

#: The payload ROUTES, keyed by what actually selects a file set: the protocol
#: a mode routes to, and which actor is reading.
#:
#: **Not `stage`, which was the first cut and was wrong.** `review-cycle.md`
#: puts `final` in the *inner* STAGE ("any review of an uncommitted or delta
#: interval — `chunk`, `final`, `verify-resolutions`") while routing it to the
#: seven-goal protocol, so a STAGE-keyed model priced `final` at a third of
#: what it loads and its keys collided with the manifest's own `stage` field.
#: The governing norm names the right axis: `nonfunctional-requirements.md`
#: § Direction says unit-cost is "the reviewer's *payload* (what a given MODE
#: must load to answer its goals)".
#:
#: **And the actor differs, not just the mode.** On a session at or below the
#: reviewer ceiling, `chunk` and `verify-resolutions` are reviewed inline by the
#: fork, so no `critic-reviewer` body is loaded for them — charging the agent
#: definition to those routes prices ~2.5k nobody reads. Above the ceiling the
#: fork hands the review to one dispatched reviewer, which is a route of its own
#: (`dispatched-reviewer-inner`). Conversely a dispatched reviewer never opens
#: `SKILL.md`; the coordinator does, and then dispatches.
PAYLOAD_ROUTES = {
    # The single-pass fork on the cheap protocol — `chunk`, `verify-resolutions`.
    "single-pass-inner": (
        "skills/critic/SKILL.md",
        "skills/critic/goals-1-3.md",
    ),
    # The single-pass fork on the full protocol — `final`/`cumulative` whose
    # derived roster is single-pass.
    "single-pass-full": (
        "skills/critic/SKILL.md",
        "skills/critic/review-protocol.md",
        "skills/critic/cross-checks.md",
        "skills/critic/framework-checks.md",
    ),
    # The fork on a coordinator roster: it reads what `single-pass-full` reads
    # (the roster is only known after `critic-begin`), then `coordinator.md`,
    # and dispatches. It reviews nothing itself.
    "coordinator-fork": (
        "skills/critic/SKILL.md",
        "skills/critic/review-protocol.md",
        "skills/critic/cross-checks.md",
        "skills/critic/framework-checks.md",
        "skills/critic/coordinator.md",
    ),
    # One dispatched `critic-reviewer` on a coordinator roster, or the one a
    # capped single-pass `final`/`cumulative` is handed to. Its system prompt
    # replaces `SKILL.md`, and a roster multiplies this by its size.
    "dispatched-reviewer": (
        "agents/critic-reviewer.md",
        "skills/critic/review-protocol.md",
        "skills/critic/cross-checks.md",
        "skills/critic/framework-checks.md",
    ),
    # The fork on a capped `chunk`/`verify-resolutions`: it has read the cheap
    # protocol at step 2 (the reviewer model is known only after `critic-begin`),
    # then reads `coordinator.md`, dispatches one reviewer and stops.
    "coordinator-fork-inner": (
        "skills/critic/SKILL.md",
        "skills/critic/goals-1-3.md",
        "skills/critic/coordinator.md",
    ),
    # The reviewer a capped `chunk`/`verify-resolutions` is handed to: the agent
    # definition and the cheap protocol, nothing else.
    "dispatched-reviewer-inner": (
        "agents/critic-reviewer.md",
        "skills/critic/goals-1-3.md",
    ),
}

#: The measured sum per route, and what moved it. Same contract as
#: `LAST_MEASURED_INJECTED_TOKENS`: this is the READING; the ceiling below sits
#: exactly one over it, so nothing is banked.
LAST_MEASURED_PAYLOAD_TOKENS = {
    # Established 2026-09-19 (#850, review-cost-decision Chunk 03), re-keyed the
    # same day from `stage` to route after the cumulative review found `final`
    # is an inner-STAGE mode carrying the full protocol. Baseline, so nothing
    # "paid" for it — it records where each route stood when it first got an
    # owner. All three are AFTER the declared raise in `review-cost-decision`
    # Chunk 02 (naming the plan because a later plan had a Chunk 02 too, and a
    # bare chunk number does not survive the plan being archived).
    # +30 to every route on 2026-09-19: finding R-12's correction to the
    # severity bound, which lands in `goals-1-3.md` and `review-protocol.md` —
    # one of which every route loads. Declared, and the first thing this control
    # priced: the per-file tests saw two +30s, and only this sum shows that a
    # dispatched reviewer on a three-reviewer roster pays it three times.
    # 2026-09-19 (#640 re-apply, review-convergence Chunk 01): the
    # `rule-unenforced` substitution lands in `critic-reviewer.md` (+289) and
    # `review-cycle.md` (+83). A DECLARED raise — the rule is a new obligation,
    # not a restatement, and it exists to REMOVE rounds by substituting one
    # finding for N.
    #
    # This is the first edit the route sums priced that the per-file budgets
    # could not, and the asymmetry is the whole argument for them:
    # `critic-reviewer.md` carries NO per-file ceiling, so its +289 was
    # invisible to every other control — and a coordinator roster pays it once
    # per reviewer, so the dispatched route moves +372 against single-pass-full's
    # +83. The cheap route is untouched, which is the split working.
    # RATCHETED with the readings below (review-interval-extension, 2026-09-22):
    # the chunk/final interval rewording (it now starts at the covered
    # frontier) was paid in place and came out smaller, and the ceilings follow.
    # RAISED (review-interval-extension, 2026-09-22, cumulative finding): the demotion
    # property's list of commits `chunk`/`final` cannot reach — behind an open blocker,
    # before any review, across a base sync — was cut to one case in the same branch and
    # restored. DECLARED, not paid: the sentence has no duplicate to fund it, and a builder
    # reading the one-case version demotes the other three to a mode that cannot see them.
    # RATCHETED (review-interval-extension PR review, 2026-09-22): "the uncommitted interval" dropped from SKILL.md's
    # fall-through sentence, now false for an extended chunk interval.
    # RAISED +29 on both single-pass routes (review-scrub-seams, 2026-09-22),
    # DECLARED: `SKILL.md`'s exit-table row for `critic-begin` 6, which every
    # single-pass review loads and the dispatched route does not. Priced against
    # the SUM: 29 tokens per review against the full round (median ~300s) the
    # exit-1 fallback would buy every time the store is unusable — a round that
    # cannot help. Drafted at +81; the remedy moved to the refusal's stderr.
    # RAISED on 2026-09-23 (#820, suite-at-boundary), DECLARED: the stale-suite verdict is now stated
    # per stage (no finding at the inner stage, WARNING only at `cumulative`) in the protocol file
    # this route loads. Priced against the SUM: 13 tokens per review against a full declared-suite
    # run per chunk that the inner reviewer no longer asks for (minutes each, on this repo ~5), and
    # the round a stale-evidence finding used to ride in. Compressed in place before declaring.
    # +4 more, same PR after its cumulative review, DECLARED: the stale verdict at `final` becomes an
    # observation that the suite is owed before the work lands, so direct-commit and final-only
    # paths are not left with nothing flagging a missing suite run.
    # RAISED on 2026-09-25 (review-friction), DECLARED: +35 tokens, all from SKILL.md,
    # saying a `chunk` interval starts at the merge-base on a clean tree with nothing reviewed, and
    # that mid-plan inference answers `chunk`, not `cumulative`. A reviewer reading its manifest needs
    # that to know why its span reaches back to the merge-base. Priced against the SUM: +35 tokens per
    # review against a boundary `cumulative` per committed chunk (5-6 min median, ~11 findings, each
    # feeding verify rounds). 33 of those ran mid-plan since 09-20. Compressed in place before declaring.
    # +3 on 2026-09-24 (learnings-one-line), DECLARED: see the dispatched-reviewer entry below.
    # +1 on 2026-09-26 (review-friction), DECLARED: the interval's merge-base start is bounded by uncommitted JUDGEABLE work, not by a clean tree (cumulative review rev-20260926T141912Z-875cfe56 R-1): a reviewer told 'clean tree' misreads the interval a records-only close gets.
    # -566 on 2026-09-28 (opus-55-w3): slice C's in-place trims to the Critic files this route loads.
    # -4 in the same wave, DECLARED: fixes from the wave's own review: pointers into deleted
    # text repaired, goals-1-3.md's adopted-norm scope inlined so the file stays self-contained, and
    # critic-reviewer.md's "stay inside your tools: line" contract restored after the trim made it false.
    # -12 on 2026-09-28 (opus-55-w3b), DECLARED: review-cycle.md's builder lifecycle leaves every reviewer route
    # (C-8, into cross-checks.md) and the coordinator's dispatch steps leave the reviewer's protocol (C-20,
    # into coordinator.md, which only the coordinator fork reads).
    # -8 on 2026-10-09 (requirements-alignment w1): Goal 2 checks the plan's Goals in a shorter line.
    # -10 on 2026-10-13 (empty-verify-rounds): goals-1-3.md's `resolutions` paragraph gains observation
    # resolutions, compressed in place, and the observations line drops the builder-facing reason
    # review-cycle.md already owns.
    # +21 the same day, DECLARED (net +11 on the branch): goals-1-3.md states that a verify-mode
    # observation carries `about` or is dropped — the verify reviewer reads nothing else, so without
    # it every observation vanishes. Priced against the SUM: +21 per inner review against the verify
    # round each off-topic observation bought (median ~2 min, about a third of the empty rounds).
    # -12 on 2026-10-19 (change-log-fragments): goals-1-3.md drops a reason cross-checks.md owns, paying
    # for the `change-fragment` check's name on the record-lint line.
    # +30 on 2026-10-21 (#706), DECLARED: Goal 2 checks a declared Exposed API surface against the contract artifact (one clause in goals-1-3.md / review-protocol.md, net of the bullet's tightened decision clauses). Priced against the SUM: ~30 tokens per review against a declared surface shipping with no contract entry (1 of 4 declarations missed in the sweep).
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # -3 on 2026-10-22 (retired-claim-survives): goals-1-3.md names the new record-lint check, paid by
    # tightening the chunk-ref-missing parenthesis. Ceiling lowered with it.
    # -27 on 2026-10-24 (work-unit binding): the Critic skill's scope-derivation passage now states the
    # binding rule in fewer words than the branch-name/pointer rule it replaced. Ceiling lowered with it.
    # -13 on 2026-10-25 (chunk-status, owner ruling D1): the Critic skill's step 4 names its
    # chunks with `--chunks` (the code proposal, confirm-or-edit, `chunks_proposed`) in place of the
    # first-unchecked-box inference, paid in place by the partials archive's retention mechanics;
    # the inferred-chunk caveat names the first open chunk. Ceiling lowered with it.
    # +12 on 2026-10-25 (evidence-transport), DECLARED: the Critic skill's `evidence*` grant (both
    # spellings) narrowed to `evidence status*`/`evidence list*`, so the reviewer side cannot reach
    # `evidence ingest`, a store write. Priced against the SUM: 12 tokens per review, the cost of
    # the grant line naming the two reads it admits rather than a prefix that admits a write.
    # -7 on 2026-10-26 (final-review-chunks, #1072): the Critic skill's step 4 proposal sentence
    # stopped restating the per-mode rule (whole-plan modes no longer propose every open chunk)
    # and points to `plan_status.propose_chunks`, the rule's one home. Ceiling lowered with it.
    # +18 on 2026-10-26 (flaky-rerun, #1087), DECLARED: Goal 1 rates a `flaky:` test-status line
    # carrying `flaky_policy: warn`, the outcome the recorder decided — one clause in
    # goals-1-3.md / review-protocol.md, compressed in place first. Priced against the SUM: ~18 tokens
    # per review against a retry-only green on a test this branch changed reaching a PR unflagged,
    # the race-hiding the recorder's retry would otherwise buy.
    # +5 on 2026-10-27 (chunk-state-table, #1082), DECLARED: the Critic skill's step 4 said
    # `--chunks` names "the chunks this review certifies", which a dispatcher reads as the whole
    # set; a review's span now certifies chunks it does not name, so the sentence says so.
    # review-protocol.md's open-chunk cause was reworded at no net cost. Priced against the SUM:
    # ~5 tokens per review against a narrower `--chunks` passed to hold a chunk back that the span
    # certifies anyway.
    # -4 on 2026-10-28 (second-clone-evidence): the Critic skill's "`critic-consolidate` is the
    # only writer of both" stopped being true when ingest began deriving the findings cache in a
    # clone that never consolidated one; the clause naming writers went, and `deferred`'s
    # "mid-plan nothing is unreviewed" lost "mid-plan" (-1). Ceiling lowered with it.
    # -231 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the reviewer's path; consolidation records record-lint results itself. Ceiling lowered with it.
    # +11 on 2026-11-11 (reviewer-model-cap), DECLARED: the Critic skill's `critic-begin` invocation
    # carries `--session-model` (+11 on every fork route) and the coordinator's dispatch passes the
    # manifest's `reviewer_model` (+30, the coordinator fork only). Priced against the SUM: a few
    # tokens per review against a reviewer run on a tier above Opus-class by accident, which costs
    # more than any payload this table prices.
    # +58 on 2026-11-11 (reviewer-model-cap), DECLARED: a review on a session above the reviewer
    # ceiling is handed from the fork to dispatched reviewers, so the Critic skill routes on the
    # manifest's `reviewer_model` (step 5 skips to step 7; step 7's new branch), `coordinator.md`
    # dispatches the single-pass `reviewer` role too, the reviewer contract learns that role and
    # reads `dispatch_directives`, and `review-protocol.md` says only the fork consolidates.
    # `goals-1-3.md` was paid in place. Priced against the SUM: tens of tokens per review against
    # every capped review running on a tier above Opus-class, which costs more per review than this
    # whole table prices.
    # -5 on 2026-11-11 (pr-reviewer-fold Chunk 03): `goals-1-3.md` stops naming the PR review as a
    # boundary-stage review. Ceiling lowered with it.
    # +11 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: `SKILL.md`'s per-mode `cumulative` entry, which every fork route loads. Priced against the SUM: tens of
    # tokens per review against a repeat cumulative re-rating a whole bundle the earlier boundary review rated
    # (the design measured same-base repeats cutting subject files 32-46%).
    # +20 on 2026-11-11 (bounded-cumulative review round), DECLARED: SKILL step 5's pointer and the exit-3 wording. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +57 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the Critic skill grants and instructs `validate-partial` on the fork's own partial, and its refusal path names the one-reviewer re-dispatch. Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # +13 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: one sentence in `goals-1-3.md`
    # telling the reviewer to list a test-failure finding's failing ids in `failed_tests`. Priced
    # against the SUM: those ids are what lets consolidate waive an inherited failure itself, against a
    # verify-resolutions round per branch whose base is already red.
    # -15 on 2026-11-11 (review-round-cost Critic round): the fork's refusal sentence in SKILL.md names the remedy the fork actually
    # meets (rewrite its own partial, re-run consolidate) in place of the coordinator's re-dispatch
    # remedy (R-8). A READING; ceiling lowered with it.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +7 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: SKILL.md's single-pass write step says what the fork does on exit 3. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +38 on 2026-11-15 (verify-resolutions-lineage, #724), DECLARED: SKILL.md's exit table gains the
    # `critic-begin` 7 row (stale or red test evidence on `verify-resolutions`: stop, never demote) and the
    # exit-4 row's "never refused" is qualified "by the budget", which 7 made false. Priced against the SUM:
    # ~38 tokens per fork review against a verify round (median ~300s) spent reporting a stale suite.
    # -12 on 2026-11-15 (retire-chunk-status-shims, #1055): SKILL.md step 4 lost the retired
    # `--chunk` alias sentence.
    # +24 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (SKILL.md +8, goals-1-3.md +16): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -30 on 2026-11-18 (backlog-roi Chunk 03, #662): SKILL.md step 4 lost the exit-1 "apply the
    # property yourself" sentence — `critic-begin` now names the covering mode on every demotion.
    # -6 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): SKILL.md's exit-3 qualifier stops restating
    # which tree a pass anchored (`review-cycle.md` derives it). A READING; ceiling lowered with it.
    # +22 on 2026-11-22 (chunk-plan-order Chunk 02, #1141), DECLARED: SKILL.md's exit table gains
    # exit 8 (a `chunk` dispatch whose proposal names two chunks is refused), net of cutting step 4's
    # restated definition of the proposal for a pointer to planning.md "Chunk state", which owns it.
    # Priced against the SUM: ~22 tokens per fork review against a `chunk` review that certifies a
    # second chunk nobody built, which costs a retraction and a re-review to undo.
    # +31 on 2026-11-24 (credential-placeholders Chunk 02), DECLARED: SKILL.md's exit table gains
    # exit 9 (a `cumulative` dispatch on a branch the PR's credential check would refuse), one row
    # pointing at the remedy stdout prints. Priced against the SUM: ~31 tokens per review against a
    # waiver met after the boundary review, which costs a verify round and, in a code file, a suite run.
    # +66 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: goals-1-3.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~78 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # -13 on 2026-11-26 (boundary-review-per-release round 6, R-4): SKILL.md's exit-8 row says the
    # `--chunks` line names all chunks under a `per-release lane` rationale, which the lane requires;
    # paid in place by cutting step 4's gloss on what the live-review refusal names (stderr owns
    # it). A READING; ceiling lowered with it.
    # +108 on 2026-11-26 (fork-project-dir, #1253), DECLARED: SKILL.md's frontmatter gains the
    # `git -C * <verb> *` grant for each git verb it already granted and a `--project-dir *` form
    # of each bare hook grant (+104: a grant is a literal prefix, so a fork told to carry
    # `--project-dir` cannot run without them), and step 0 / step 4 say how to carry it and that
    # the report leads with the tree line (+4, net of cutting the #34164 gloss and the duplicated
    # `--force` sentence). Priced against the SUM: ~108 tokens per fork review against a review of
    # the wrong repository reported as "nothing to review", which the caller cannot see.
    # +34 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: SKILL.md's two STOP
    # sentences carry the --project-dir consolidate exception (R-1) and coordinator.md step 3 makes it
    # unconditional with a fallback (R-3). Priced against the SUM: a few tokens per review against a
    # complete roster left unmerged in another tree, whose next critic-begin then refuses.
    # +34 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the argument hint names
    # `--chunks`, step 4 passes on a set the invocation gave, and exit 8's row covers a whole-plan review that leaves chunks unnamed. Priced
    # against archived plans whose reviewed work reads unbuilt because no review named it.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -4 to every route on 2026-12-08 (cumulative-critic-gaps, #1305): SKILL.md's exit table, which
    # every route loads, cut two duplicated clauses while exit 2's row gained the new-chunk demotion.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # -4 on 2026-12-15 (review-gates-repeat-rounds, #1355): review-protocol.md's `files_context`
    # rule now covers every cumulative (a carried repeat's carried files are context too), and
    # SKILL.md's pointer to it says the same in fewer words. A READING; ceiling lowered with it.
    # +4 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), DECLARED: SKILL.md's per-mode
    # scope (every route loads it) said a `cumulative` rates all seven goals over its span, false
    # since a directive holds files a boundary review already read to BLOCKING only; the clause is
    # shorter than its cut for "over the bundle" and the `Span:` pointer. Priced against the SUM:
    # ~4 tokens per review against a coordinator that expects a narrowed repeat to rate everything.
    # -8 on 2026-12-23 (review-gates-native-rating Chunk 02, #1355): SKILL.md no longer restates
    # what consolidation writes, twice; the cut pays for the `--without-native` grants a paired
    # native review's dispatch line names. A READING; ceiling lowered with it.
    # +78 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see goals-1-3.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~78 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "single-pass-inner": 6261,
    # RAISED +43 (reviewer-prompt-file-list, 2026-09-22), DECLARED: all of it the
    # `review-protocol.md` template change that sends coordinator reviewers to the
    # manifest for their file sets; see the dispatched-reviewer entry for the price.
    # RAISED on 2026-09-23 (#820, suite-at-boundary), DECLARED: the stale-suite verdict is now stated
    # per stage (no finding at the inner stage, WARNING only at `cumulative`) in the protocol file
    # this route loads. Priced against the SUM: 7 tokens per review against a full declared-suite
    # run per chunk that the inner reviewer no longer asks for (minutes each, on this repo ~5), and
    # the round a stale-evidence finding used to ride in. Compressed in place before declaring.
    # +17 more, same PR after its cumulative review, DECLARED: the stale verdict at `final` becomes an
    # observation that the suite is owed before the work lands, so direct-commit and final-only
    # paths are not left with nothing flagging a missing suite run.
    # RAISED on 2026-09-25 (review-friction), DECLARED: +120 tokens, all from SKILL.md (+35) and review-cycle.md (+85),
    # saying a `chunk` interval starts at the merge-base on a clean tree with nothing reviewed, and
    # that mid-plan inference answers `chunk`, not `cumulative`. A reviewer reading its manifest needs
    # that to know why its span reaches back to the merge-base. Priced against the SUM: +120 tokens per
    # review against a boundary `cumulative` per committed chunk (5-6 min median, ~11 findings, each
    # feeding verify rounds). 33 of those ran mid-plan since 09-20. Compressed in place before declaring.
    # +48 on 2026-09-24 (learnings-one-line), DECLARED: see the dispatched-reviewer entry below.
    # +3 on 2026-09-26 (review-friction), DECLARED: the interval's merge-base start is bounded by uncommitted JUDGEABLE work, not by a clean tree (cumulative review rev-20260926T141912Z-875cfe56 R-1): a reviewer told 'clean tree' misreads the interval a records-only close gets.
    # -1334 on 2026-09-28 (opus-55-w3): slice C's in-place trims to the Critic files this route loads.
    # +4 in the same wave, DECLARED: fixes from the wave's own review: pointers into deleted
    # text repaired, goals-1-3.md's adopted-norm scope inlined so the file stays self-contained, and
    # critic-reviewer.md's "stay inside your tools: line" contract restored after the trim made it false.
    # -7855 on 2026-09-28 (opus-55-w3b), DECLARED: review-cycle.md's builder lifecycle leaves every reviewer route
    # (C-8, into cross-checks.md) and the coordinator's dispatch steps leave the reviewer's protocol (C-20,
    # into coordinator.md, which only the coordinator fork reads).
    # -9 on 2026-10-09 (requirements-alignment w1): Goal 2 checks the plan's Goals in a shorter line.
    # +104 on 2026-10-09 (requirements-alignment w2, #975), DECLARED: Goal 5 judges the work against
    # the plan's Goals and the brief, reports a goal still marked inferred, and lists the mid-build
    # decisions for the owner, in one bullet compressed in place (+14 of it from the boundary
    # review's own findings: which plan, no-brief products, one BLOCKING filed under Goal 2). Priced against the SUM: +104 per full review against the audit's rework, which sorted
    # almost entirely to goals the plan misread, the level no other check here reads.
    # +24 on 2026-10-19 (change-log-fragments), DECLARED: one `cross-checks.md` severity row for the new
    # `change-fragment` record-lint check, which every check must carry on every reviewer surface. Priced
    # against the SUM: +24 per review against the fragment schema and reopen-target defects reviewers would
    # otherwise have to find by reading the record, each a WARNING-sized round. Net +12 on this route's
    # sibling inner path, which the `goals-1-3.md` cut below paid down. Row shortened in place first.
    # -1 on 2026-10-21 (goal-grounding, #1029): Goal 5 rates a hedged goal like an inferred one,
    # paid by dropping Goal 2's definition from its own parenthesis. Ceiling lowered with it.
    # +30 on 2026-10-21 (#706), DECLARED: Goal 2 checks a declared Exposed API surface against the contract artifact (one clause in goals-1-3.md / review-protocol.md, net of the bullet's tightened decision clauses). Priced against the SUM: ~30 tokens per review against a declared surface shipping with no contract entry (1 of 4 declarations missed in the sweep).
    # -4 on 2026-10-21 (#301): the `trivial` cross-checks row lost its file-set wording with the
    # retired gate; the rationale check gained "missing" at no net cost. Ceiling lowered with it.
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # -10 on 2026-10-22 (retired-claim-survives): the new check's cross-checks row and its goals-1-3.md
    # name, both paid in place (cross-checks -10, goals-1-3 -3). Ceiling lowered with it.
    # -27 on 2026-10-24 (work-unit binding): the Critic skill's scope-derivation passage now states the
    # binding rule in fewer words than the branch-name/pointer rule it replaced. Ceiling lowered with it.
    # -21 on 2026-10-25 (chunk-status, owner ruling D1): the Critic skill's step 4 names its
    # chunks with `--chunks` (the code proposal, confirm-or-edit, `chunks_proposed`) in place of the
    # first-unchecked-box inference, paid in place by the partials archive's retention mechanics;
    # the inferred-chunk caveat names the first open chunk. Ceiling lowered with it.
    # +12 on 2026-10-25 (evidence-transport), DECLARED: the Critic skill's `evidence*` grant (both
    # spellings) narrowed to `evidence status*`/`evidence list*`, so the reviewer side cannot reach
    # `evidence ingest`, a store write. Priced against the SUM: 12 tokens per review, the cost of
    # the grant line naming the two reads it admits rather than a prefix that admits a write.
    # -7 on 2026-10-26 (final-review-chunks, #1072): the Critic skill's step 4 proposal sentence
    # stopped restating the per-mode rule (whole-plan modes no longer propose every open chunk)
    # and points to `plan_status.propose_chunks`, the rule's one home. Ceiling lowered with it.
    # +18 on 2026-10-26 (flaky-rerun, #1087), DECLARED: Goal 1 rates a `flaky:` test-status line
    # carrying `flaky_policy: warn`, the outcome the recorder decided — one clause in
    # goals-1-3.md / review-protocol.md, compressed in place first. Priced against the SUM: ~18 tokens
    # per review against a retry-only green on a test this branch changed reaching a PR unflagged,
    # the race-hiding the recorder's retry would otherwise buy.
    # +5 on 2026-10-27 (chunk-state-table, #1082), DECLARED: the Critic skill's step 4 said
    # `--chunks` names "the chunks this review certifies", which a dispatcher reads as the whole
    # set; a review's span now certifies chunks it does not name, so the sentence says so.
    # review-protocol.md's open-chunk cause was reworded at no net cost. Priced against the SUM:
    # ~5 tokens per review against a narrower `--chunks` passed to hold a chunk back that the span
    # certifies anyway.
    # -4 on 2026-10-28 (second-clone-evidence): the Critic skill's "`critic-consolidate` is the
    # only writer of both" stopped being true when ingest began deriving the findings cache in a
    # clone that never consolidated one; the clause naming writers went, and `deferred`'s
    # "mid-plan nothing is unreviewed" lost "mid-plan" (-1). Ceiling lowered with it.
    # -1762 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the reviewer's path; consolidation records record-lint results itself. Ceiling lowered with it.
    # -5 on 2026-11-10 (critic-trim review round): the Governing-Artifact Reconciliation loses its WARNING arm to record-lint (its one producer) and is assigned to the `correctness` role, which no role owned. Ceiling lowered.
    # A few tokens lower after the boundary review: a finding rated `note` is demoted to an
    # observation rather than refused, and the sentence saying so is shorter.
    # +11 on 2026-11-11 (reviewer-model-cap), DECLARED: the Critic skill's `critic-begin` invocation
    # carries `--session-model` (+11 on every fork route) and the coordinator's dispatch passes the
    # manifest's `reviewer_model` (+30, the coordinator fork only). Priced against the SUM: a few
    # tokens per review against a reviewer run on a tier above Opus-class by accident, which costs
    # more than any payload this table prices.
    # +72 on 2026-11-11 (reviewer-model-cap), DECLARED: a review on a session above the reviewer
    # ceiling is handed from the fork to dispatched reviewers, so the Critic skill routes on the
    # manifest's `reviewer_model` (step 5 skips to step 7; step 7's new branch), `coordinator.md`
    # dispatches the single-pass `reviewer` role too, the reviewer contract learns that role and
    # reads `dispatch_directives`, and `review-protocol.md` says only the fork consolidates.
    # `goals-1-3.md` was paid in place. Priced against the SUM: tens of tokens per review against
    # every capped review running on a tier above Opus-class, which costs more per review than this
    # whole table prices.
    # -26 on 2026-11-11 (pr-reviewer-fold Chunk 03): `review-protocol.md` stops naming the PR review
    # as a boundary-stage review, and `cross-checks.md` stops saying the PR reviewer does not re-run
    # the final-mode passes. Ceiling lowered with it.
    # +87 on 2026-11-11 (read-cost-review), DECLARED: `review-protocol.md` gains the Goal 7
    # read-cost check (owner ruling 2026-11-11). Priced against the SUM: a three-reviewer roster
    # pays it four times, once per reviewer and once in the fork, though only the design
    # reviewer applies it. What that buys is a rated, countable verdict on a class reviewers
    # raised unprompted under four goals and never above a note; its `read-cost:` yield is the
    # evidence it is kept or retired on.
    # +61 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: `review-protocol.md`'s bounded-span bullet (+50) and `SKILL.md`'s per-mode `cumulative` entry (+11). Priced against the SUM: tens of
    # tokens per review against a repeat cumulative re-rating a whole bundle the earlier boundary review rated
    # (the design measured same-base repeats cutting subject files 32-46%).
    # +68 on 2026-11-11 (bounded-cumulative review round), DECLARED: the `files_context` rule's one home in `review-protocol.md` plus SKILL's pointer and exit-3 wording. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +57 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the same SKILL.md edit as `single-pass-inner`. Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # -2 on 2026-11-11 (review-round-cost Critic round): SKILL.md -15 (the fork's own refusal remedy, R-8) against review-protocol.md
    # +13, DECLARED: Goal 1 tells the boundary reviewer to list a test-failure finding's ids in
    # `failed_tests` (R-7/R-9), the one input the inherited-baseline waiver reads. Without it the
    # waiver could not fire at `final`/`cumulative`, and the builder paid the verify-resolutions
    # round #900 removes at the boundary, where it costs most. Net a READING; ceiling lowered.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +7 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: SKILL.md's single-pass write step says what the fork does on exit 3. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +38 on 2026-11-15 (verify-resolutions-lineage, #724), DECLARED: SKILL.md's exit table gains the
    # `critic-begin` 7 row (stale or red test evidence on `verify-resolutions`: stop, never demote) and the
    # exit-4 row's "never refused" is qualified "by the budget", which 7 made false. Priced against the SUM:
    # ~38 tokens per fork review against a verify round (median ~300s) spent reporting a stale suite.
    # -12 on 2026-11-15 (retire-chunk-status-shims, #1055): SKILL.md step 4 lost the retired
    # `--chunk` alias sentence.
    # +17 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (SKILL.md +8, review-protocol.md +9): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -30 on 2026-11-18 (backlog-roi Chunk 03, #662): SKILL.md step 4 lost the exit-1 "apply the
    # property yourself" sentence — `critic-begin` now names the covering mode on every demotion.
    # -6 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): SKILL.md's exit-3 qualifier stops restating
    # which tree a pass anchored (`review-cycle.md` derives it). A READING; ceiling lowered with it.
    # +40 on 2026-11-18 (backlog-roi-wave2 Chunk 02, #847), DECLARED (review-protocol.md +40): the Scope
    # bullet asks for the answer as data (`scope`, `closure`, `members`), which consolidation then
    # grades a `fixed` resolution against. Priced against the SUM: ~40 tokens per review against a
    # class finding closed short of its members, measured well over 3 a month across the fleet
    # (`tools/measure-class-member-closure.py`), each one a further round.
    # +22 on 2026-11-22 (chunk-plan-order Chunk 02, #1141), DECLARED: SKILL.md's exit table gains
    # exit 8 (a `chunk` dispatch whose proposal names two chunks is refused), net of cutting step 4's
    # restated definition of the proposal for a pointer to planning.md "Chunk state", which owns it.
    # Priced against the SUM: ~22 tokens per fork review against a `chunk` review that certifies a
    # second chunk nobody built, which costs a retraction and a re-review to undo.
    # +31 on 2026-11-24 (credential-placeholders Chunk 02), DECLARED: SKILL.md's exit table gains
    # exit 9 (a `cumulative` dispatch on a branch the PR's credential check would refuse), one row
    # pointing at the remedy stdout prints. Priced against the SUM: ~31 tokens per review against a
    # waiver met after the boundary review, which costs a verify round and, in a code file, a suite run.
    # -1 on 2026-11-26 (boundary-review-per-release Chunk 06): review-protocol.md names the
    # release span (`Span: release from <commit>`, its `files_context`), paid in place; SKILL.md
    # names `--span release` at no net cost. A READING; ceiling lowered with it.
    # +48 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: review-protocol.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~56 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # -13 on 2026-11-26 (boundary-review-per-release round 6, R-4): SKILL.md's exit-8 row says the
    # `--chunks` line names all chunks under a `per-release lane` rationale, which the lane requires;
    # paid in place by cutting step 4's gloss on what the live-review refusal names (stderr owns
    # it). A READING; ceiling lowered with it.
    # +108 on 2026-11-26 (fork-project-dir, #1253), DECLARED: SKILL.md's frontmatter gains the
    # `git -C * <verb> *` grant for each git verb it already granted and a `--project-dir *` form
    # of each bare hook grant (+104: a grant is a literal prefix, so a fork told to carry
    # `--project-dir` cannot run without them), and step 0 / step 4 say how to carry it and that
    # the report leads with the tree line (+4, net of cutting the #34164 gloss and the duplicated
    # `--force` sentence). Priced against the SUM: ~108 tokens per fork review against a review of
    # the wrong repository reported as "nothing to review", which the caller cannot see.
    # +34 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: SKILL.md's two STOP
    # sentences carry the --project-dir consolidate exception (R-1) and coordinator.md step 3 makes it
    # unconditional with a fallback (R-3). Priced against the SUM: a few tokens per review against a
    # complete roster left unmerged in another tree, whose next critic-begin then refuses.
    # +34 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the argument hint names
    # `--chunks`, step 4 passes on a set the invocation gave, and exit 8's row covers a whole-plan review that leaves chunks unnamed. Priced
    # against archived plans whose reviewed work reads unbuilt because no review named it.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -4 to every route on 2026-12-08 (cumulative-critic-gaps, #1305): SKILL.md's exit table, which
    # every route loads, cut two duplicated clauses while exit 2's row gained the new-chunk demotion.
    # +14 on 2026-12-09 (per-command evidence findable, owner ruling 2026-12-09), DECLARED:
    # review-protocol.md's Goal 1 clause on a required suite `test_commands` lacks ("no recorded
    # evidence", never "not run"; only an always-owed one is remedied by declaring it). Paid in part
    # by cutting the chunk-type default cross-checks.md states, the `final` bullet whose wall-clock
    # is review-cycle.md's, and two signposts. Priced against the SUM: ~14 tokens per boundary review
    # against a false "not run" finding a builder must argue with.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # -17 on 2026-12-15 (review-gates-repeat-rounds, #1355): review-protocol.md's `files_context`
    # rule now covers every cumulative (a carried repeat's carried files are context too), and
    # SKILL.md's pointer to it says the same in fewer words. A READING; ceiling lowered with it.
    # +4 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), DECLARED: SKILL.md's per-mode
    # scope (every route loads it) said a `cumulative` rates all seven goals over its span, false
    # since a directive holds files a boundary review already read to BLOCKING only; the clause is
    # shorter than its cut for "over the bundle" and the `Span:` pointer. Priced against the SUM:
    # ~4 tokens per review against a coordinator that expects a narrowed repeat to rate everything.
    # -8 on 2026-12-23 (review-gates-native-rating Chunk 02, #1355): SKILL.md no longer restates
    # what consolidation writes, twice; the cut pays for the `--without-native` grants a paired
    # native review's dispatch line names. A READING; ceiling lowered with it.
    # +107 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see review-protocol.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~107 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "single-pass-full": 9780,
    # +2 in the same chunk: adapting the ported prose off the retired
    # `learnings.md` vocabulary onto `.claude/rules/learnings/`, which the
    # single-resolver guard requires and which a near-verbatim port carries
    # in from its source branch by construction.
    #
    # +28 on 2026-09-20, a DECLARED raise, all of it in `critic-reviewer.md`
    # (`review-cycle.md`'s matching edit is token-neutral). The 2026-09-20
    # cumulative found the `rule-unenforced:` instruction naming a field that
    # does not exist: it said to open the finding's `summary`, but a Critic
    # partial has none — `merge_findings` maps the reviewer's `name` to the
    # fact's `title`, and a partial's top-level summary is never persisted. The
    # token therefore landed where no query could read it and the control's
    # yield was structurally ZERO from the day it shipped. The +28 names the
    # right field and carries the reason inline so the next port cannot
    # repeat it. Priced against the SUM and not the file: this is the cheapest
    # possible repair of a control the route is already paying 2791 tokens to
    # carry, and paying that in full for nothing is the actual waste.
    #
    # +119 on 2026-09-22 (reviewer-prompt-file-list), a DECLARED raise: +43 in
    # `review-protocol.md` (the template now names the manifest instead of pasting
    # the file lists) and the rest in `critic-reviewer.md`, which says the sets come
    # from the manifest and adds a guard: an unreadable manifest, one whose `id` is
    # not this review's, or one with no subject files ends in `dispatch-mismatch`.
    # The guard is the price of removing the lists — without it a reviewer that
    # cannot read the manifest reviews nothing and reports clean. Priced against the
    # SUM: the coordinator no longer writes each list three times in a row, which on
    # a large review is thousands of output tokens on the dispatch critical path.
    # +19 more in the same change, DECLARED: the guard's partial must take its
    # commit and review id from the PROMPT, because in every case it covers the
    # manifest's are missing or another review's, and consolidation rejects a
    # partial carrying either — the guard would otherwise never reach the builder.
    # RAISED on 2026-09-23 (#820, suite-at-boundary), DECLARED: the stale-suite verdict is now stated
    # per stage (no finding at the inner stage, WARNING only at `cumulative`) in the protocol file
    # this route loads. Priced against the SUM: 7 tokens per review against a full declared-suite
    # run per chunk that the inner reviewer no longer asks for (minutes each, on this repo ~5), and
    # the round a stale-evidence finding used to ride in. Compressed in place before declaring.
    # +13 more, same PR after its cumulative review, DECLARED: the stale verdict at `final` becomes an
    # observation that the suite is owed before the work lands, so direct-commit and final-only
    # paths are not left with nothing flagging a missing suite run.
    # RAISED on 2026-09-25 (review-friction), DECLARED: +85 tokens, all from review-cycle.md,
    # saying a `chunk` interval starts at the merge-base on a clean tree with nothing reviewed, and
    # that mid-plan inference answers `chunk`, not `cumulative`. A reviewer reading its manifest needs
    # that to know why its span reaches back to the merge-base. Priced against the SUM: +85 tokens per
    # review against a boundary `cumulative` per committed chunk (5-6 min median, ~11 findings, each
    # feeding verify rounds). 33 of those ran mid-plan since 09-20. Compressed in place before declaring.
    # +48 on 2026-09-24 (learnings-one-line), DECLARED, on every route that
    # loads `review-cycle.md` (+3 on the inner route, via `goals-1-3.md`): the
    # record-lint severity table gains the two learnings format checks and the
    # unapproved core-raise warning, and the over-budget row its compacted-corpus
    # regime. Rows compressed in place first (65 -> 48). Priced against the SUM:
    # a reviewer meeting a BLOCKING format finding with no stated severity rates
    # it for itself, and the check exists to stop a corpus that every session
    # pays for, at 15-35k tokens a session, from regrowing a fifth time.
    # +2 on 2026-09-26 (review-friction), DECLARED: the interval's merge-base start is bounded by uncommitted JUDGEABLE work, not by a clean tree (cumulative review rev-20260926T141912Z-875cfe56 R-1): a reviewer told 'clean tree' misreads the interval a records-only close gets.
    # -1123 on 2026-09-28 (opus-55-w3): slice C's in-place trims to the Critic files this route loads.
    # +46 in the same wave, DECLARED: fixes from the wave's own review: pointers into deleted
    # text repaired, goals-1-3.md's adopted-norm scope inlined so the file stays self-contained, and
    # critic-reviewer.md's "stay inside your tools: line" contract restored after the trim made it false.
    # -7843 on 2026-09-28 (opus-55-w3b), DECLARED: review-cycle.md's builder lifecycle leaves every reviewer route
    # (C-8, into cross-checks.md) and the coordinator's dispatch steps leave the reviewer's protocol (C-20,
    # into coordinator.md, which only the coordinator fork reads).
    # -9 on 2026-10-09 (requirements-alignment w1): Goal 2 checks the plan's Goals in a shorter line.
    # +104 on 2026-10-09 (requirements-alignment w2, #975), DECLARED: Goal 5 judges the work against
    # the plan's Goals and the brief, reports a goal still marked inferred, and lists the mid-build
    # decisions for the owner, in one bullet compressed in place (+14 of it from the boundary
    # review's own findings: which plan, no-brief products, one BLOCKING filed under Goal 2). Priced against the SUM: +104 per full review against the audit's rework, which sorted
    # almost entirely to goals the plan misread, the level no other check here reads.
    # +24 on 2026-10-19 (change-log-fragments), DECLARED: one `cross-checks.md` severity row for the new
    # `change-fragment` record-lint check, which every check must carry on every reviewer surface. Priced
    # against the SUM: +24 per review against the fragment schema and reopen-target defects reviewers would
    # otherwise have to find by reading the record, each a WARNING-sized round. Net +12 on this route's
    # sibling inner path, which the `goals-1-3.md` cut below paid down. Row shortened in place first.
    # -1 on 2026-10-21 (goal-grounding, #1029): Goal 5 rates a hedged goal like an inferred one,
    # paid by dropping Goal 2's definition from its own parenthesis. Ceiling lowered with it.
    # +30 on 2026-10-21 (#706), DECLARED: Goal 2 checks a declared Exposed API surface against the contract artifact (one clause in goals-1-3.md / review-protocol.md, net of the bullet's tightened decision clauses). Priced against the SUM: ~30 tokens per review against a declared surface shipping with no contract entry (1 of 4 declarations missed in the sweep).
    # -4 on 2026-10-21 (#301): the `trivial` cross-checks row lost its file-set wording with the
    # retired gate; the rationale check gained "missing" at no net cost. Ceiling lowered with it.
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # -10 on 2026-10-22 (retired-claim-survives): the new check's cross-checks row and its goals-1-3.md
    # name, both paid in place (cross-checks -10, goals-1-3 -3). Ceiling lowered with it.
    # -4 on 2026-10-25 (chunk-status, owner ruling D1): the Critic skill's step 4 names its
    # chunks with `--chunks` (the code proposal, confirm-or-edit, `chunks_proposed`) in place of the
    # first-unchecked-box inference, paid in place by the partials archive's retention mechanics;
    # the inferred-chunk caveat names the first open chunk. Ceiling lowered with it.
    # +18 on 2026-10-26 (flaky-rerun, #1087), DECLARED: Goal 1 rates a `flaky:` test-status line
    # carrying `flaky_policy: warn`, the outcome the recorder decided — one clause in
    # goals-1-3.md / review-protocol.md, compressed in place first. Priced against the SUM: ~18 tokens
    # per review against a retry-only green on a test this branch changed reaching a PR unflagged,
    # the race-hiding the recorder's retry would otherwise buy.
    # -1880 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the reviewer's path; consolidation records record-lint results itself. Ceiling lowered with it.
    # +16 on 2026-11-10 (critic-trim review round), DECLARED: the Governing-Artifact Reconciliation loses its WARNING arm to record-lint (its one producer) and is assigned to the `correctness` role, which no role owned — the role line in the
    # agent definition, and the WARNING arm's cut in cross-checks.md, net. Ceiling raised with it.
    # A few tokens lower after the boundary review: a finding rated `note` is demoted to an
    # observation rather than refused, and the sentence saying so is shorter.
    # +187 on 2026-11-11 (reviewer-model-cap), DECLARED: a review on a session above the reviewer
    # ceiling is handed from the fork to dispatched reviewers, so the Critic skill routes on the
    # manifest's `reviewer_model` (step 5 skips to step 7; step 7's new branch), `coordinator.md`
    # dispatches the single-pass `reviewer` role too, the reviewer contract learns that role and
    # reads `dispatch_directives`, and `review-protocol.md` says only the fork consolidates.
    # `goals-1-3.md` was paid in place. Priced against the SUM: tens of tokens per review against
    # every capped review running on a tier above Opus-class, which costs more per review than this
    # whole table prices.
    # A few tokens lower after the boundary review: the reviewer contract tells a handed-off
    # reviewer that what its protocol file asks of "the fork" is not addressed to it, paid for by
    # dropping why the hand-off happens from the role's entry and the agent's description.
    # -26 on 2026-11-11 (pr-reviewer-fold Chunk 03): the same two cuts as `single-pass-full`.
    # Ceiling lowered with it.
    # +87 on 2026-11-11 (read-cost-review), DECLARED: the same check as `single-pass-full`.
    # +50 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: `review-protocol.md`'s bounded-span bullet. Priced against the SUM: tens of
    # tokens per review against a repeat cumulative re-rating a whole bundle the earlier boundary review rated
    # (the design measured same-base repeats cutting subject files 32-46%).
    # +71 on 2026-11-11 (bounded-cumulative review round), DECLARED: the `files_context` rule's one home plus the reviewer contract's pointer and `Span` field. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +50 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: `critic-reviewer.md`'s `tools:` grants `validate-partial` and its write step says to run it. Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # +34 on 2026-11-11 (review-round-cost Critic round), DECLARED: review-protocol.md's Goal 1 `failed_tests` clause (+13, see
    # single-pass-full) and the field in `critic-reviewer.md`'s partial schema (+21), which says
    # "match it exactly" and so read the field's absence as a ban (R-7/R-9). Priced against the
    # SUM: ~34 tokens per dispatched reviewer — x3 on a roster — against a verify-resolutions
    # round (minutes) per branch whose base is already red. Nothing another file owns was left to
    # cut in the schema block; the Goal 1 clause is the same sentence goals-1-3.md carries.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +5 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: the reviewer contract's write step gives `validate-partial`'s three exits, net of cutting its duplicated closing sentence. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +9 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (review-protocol.md +9): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -10 on 2026-11-16 (coherence-pass Critic round): critic-reviewer.md loses "the builder ran
    # the tests before requesting review" — false since the suite moved to the boundary, and cut
    # from the critic skill for that reason in Chunk 01. Ceiling lowered with it.
    # +73 on 2026-11-18 (backlog-roi-wave2 Chunk 02, #847), DECLARED (review-protocol.md +40, critic-reviewer.md +33): the Scope
    # bullet asks for the answer as data (`scope`, `closure`, `members`), which consolidation then
    # grades a `fixed` resolution against. Priced against the SUM: ~40 tokens per review against a
    # class finding closed short of its members, measured well over 3 a month across the fleet
    # (`tools/measure-class-member-closure.py`), each one a further round.
    # the critic-reviewer.md half: the
    # partial schema admits `scope`, `closure` and `members`, the schema a reviewer is told to match
    # exactly. Priced as `failed_tests` was: ~33 tokens per dispatched reviewer against a class
    # finding closed short of its members (`tools/measure-class-member-closure.py`).
    # -1 on 2026-11-26 (boundary-review-per-release Chunk 06): review-protocol.md names the
    # release span (`Span: release from <commit>`, its `files_context`), paid in place; SKILL.md
    # names `--span release` at no net cost. A READING; ceiling lowered with it.
    # +48 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: review-protocol.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~56 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # +12 on 2026-11-26 (fork-project-dir, #1253, coordinator round), DECLARED: coordinator.md's
    # reviewer prompt passes `--project-dir [dir]` to every hook probe, and critic-reviewer.md gains a
    # `--project-dir *` form of its bare `verify-coverage` grants (a grant is a literal prefix). Priced
    # against the SUM: a few tokens per review against reviewers whose probes read the launch repo's
    # evidence while they rate another tree's code.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +10 on 2026-12-02 (test-ledger Chunk 04, owner ruling "test proportionality, wave 2 ledger
    # design" L9), DECLARED: critic-reviewer.md's description of the `Signals:` line names the
    # `· test-economy: …` part code now renders for slow tests in changed test files. The
    # part itself rides the code-rendered line, so a review whose tests are cheap pays nothing for
    # it and no protocol carrier grew. Priced against the SUM: ~10 tokens per dispatched review
    # against a slow test rated blind to its measured cost.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -2 on 2026-12-03 (parallelize-cheap-work, owner ruling "parallelize cheap-to-redo work"):
    # `agents/critic-reviewer.md` no longer says consolidation refuses the review if anything
    # else changed (records-only drift now consolidates, recorded); its contract sentence got
    # shorter, not longer. Ceiling lowered with it.
    # +14 on 2026-12-09 (per-command evidence findable, owner ruling 2026-12-09), DECLARED:
    # review-protocol.md's Goal 1 clause on a required suite `test_commands` lacks ("no recorded
    # evidence", never "not run"; only an always-owed one is remedied by declaring it). Paid in part
    # by cutting the chunk-type default cross-checks.md states, the `final` bullet whose wall-clock
    # is review-cycle.md's, and two signposts. Priced against the SUM: ~14 tokens per boundary review
    # against a false "not run" finding a builder must argue with.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # -13 on 2026-12-15 (review-gates-repeat-rounds, #1355): review-protocol.md's `files_context`
    # rule now covers every cumulative (a carried repeat's carried files are context too), and
    # SKILL.md's pointer to it says the same in fewer words. A READING; ceiling lowered with it.
    # +107 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see review-protocol.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~107 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "dispatched-reviewer": 9026,
    # New on 2026-09-28 (opus-55-w3b): the fork on a coordinator roster, priced once C-20 gave it a file
    # of its own (coordinator.md). It reads less than single-pass-full did before the split.
    # -9 on 2026-10-09 (requirements-alignment w1): Goal 2 checks the plan's Goals in a shorter line.
    # +104 on 2026-10-09 (requirements-alignment w2, #975), DECLARED: Goal 5 judges the work against
    # the plan's Goals and the brief, reports a goal still marked inferred, and lists the mid-build
    # decisions for the owner, in one bullet compressed in place (+14 of it from the boundary
    # review's own findings: which plan, no-brief products, one BLOCKING filed under Goal 2). Priced against the SUM: +104 per full review against the audit's rework, which sorted
    # almost entirely to goals the plan misread, the level no other check here reads.
    # +24 on 2026-10-19 (change-log-fragments), DECLARED: one `cross-checks.md` severity row for the new
    # `change-fragment` record-lint check, which every check must carry on every reviewer surface. Priced
    # against the SUM: +24 per review against the fragment schema and reopen-target defects reviewers would
    # otherwise have to find by reading the record, each a WARNING-sized round. Net +12 on this route's
    # sibling inner path, which the `goals-1-3.md` cut below paid down. Row shortened in place first.
    # -1 on 2026-10-21 (goal-grounding, #1029): Goal 5 rates a hedged goal like an inferred one,
    # paid by dropping Goal 2's definition from its own parenthesis. Ceiling lowered with it.
    # +30 on 2026-10-21 (#706), DECLARED: Goal 2 checks a declared Exposed API surface against the contract artifact (one clause in goals-1-3.md / review-protocol.md, net of the bullet's tightened decision clauses). Priced against the SUM: ~30 tokens per review against a declared surface shipping with no contract entry (1 of 4 declarations missed in the sweep).
    # -4 on 2026-10-21 (#301): the `trivial` cross-checks row lost its file-set wording with the
    # retired gate; the rationale check gained "missing" at no net cost. Ceiling lowered with it.
    # -1 on 2026-10-21 (#301 integration): a missing Trivial-because rationale is a WARNING, not BLOCKING; only a rationale the diff contradicts blocks. A READING.
    # -10 on 2026-10-22 (retired-claim-survives): the new check's cross-checks row and its goals-1-3.md
    # name, both paid in place (cross-checks -10, goals-1-3 -3). Ceiling lowered with it.
    # -27 on 2026-10-24 (work-unit binding): the Critic skill's scope-derivation passage now states the
    # binding rule in fewer words than the branch-name/pointer rule it replaced. Ceiling lowered with it.
    # -21 on 2026-10-25 (chunk-status, owner ruling D1): the Critic skill's step 4 names its
    # chunks with `--chunks` (the code proposal, confirm-or-edit, `chunks_proposed`) in place of the
    # first-unchecked-box inference, paid in place by the partials archive's retention mechanics;
    # the inferred-chunk caveat names the first open chunk. Ceiling lowered with it.
    # +12 on 2026-10-25 (evidence-transport), DECLARED: the Critic skill's `evidence*` grant (both
    # spellings) narrowed to `evidence status*`/`evidence list*`, so the reviewer side cannot reach
    # `evidence ingest`, a store write. Priced against the SUM: 12 tokens per review, the cost of
    # the grant line naming the two reads it admits rather than a prefix that admits a write.
    # -7 on 2026-10-26 (final-review-chunks, #1072): the Critic skill's step 4 proposal sentence
    # stopped restating the per-mode rule (whole-plan modes no longer propose every open chunk)
    # and points to `plan_status.propose_chunks`, the rule's one home. Ceiling lowered with it.
    # +18 on 2026-10-26 (flaky-rerun, #1087), DECLARED: Goal 1 rates a `flaky:` test-status line
    # carrying `flaky_policy: warn`, the outcome the recorder decided — one clause in
    # goals-1-3.md / review-protocol.md, compressed in place first. Priced against the SUM: ~18 tokens
    # per review against a retry-only green on a test this branch changed reaching a PR unflagged,
    # the race-hiding the recorder's retry would otherwise buy.
    # +5 on 2026-10-27 (chunk-state-table, #1082), DECLARED: the Critic skill's step 4 said
    # `--chunks` names "the chunks this review certifies", which a dispatcher reads as the whole
    # set; a review's span now certifies chunks it does not name, so the sentence says so.
    # review-protocol.md's open-chunk cause was reworded at no net cost. Priced against the SUM:
    # ~5 tokens per review against a narrower `--chunks` passed to hold a chunk back that the span
    # certifies anyway.
    # -4 on 2026-10-28 (second-clone-evidence): the Critic skill's "`critic-consolidate` is the
    # only writer of both" stopped being true when ingest began deriving the findings cache in a
    # clone that never consolidated one; the clause naming writers went, and `deferred`'s
    # "mid-plan nothing is unreviewed" lost "mid-plan" (-1). Ceiling lowered with it.
    # -1779 on 2026-11-10 (critic-trim): the Backlog Reconciliation, the Learnings Cross-Check, the `priors:` note, the relayed record-lint table and NOTE as a finding severity left the reviewer's path; consolidation records record-lint results itself. Ceiling lowered with it.
    # A few tokens lower after the boundary review: a finding rated `note` is demoted to an
    # observation rather than refused, and the sentence saying so is shorter.
    # +41 on 2026-11-11 (reviewer-model-cap), DECLARED: the Critic skill's `critic-begin` invocation
    # carries `--session-model` (+11 on every fork route) and the coordinator's dispatch passes the
    # manifest's `reviewer_model` (+30, the coordinator fork only). Priced against the SUM: a few
    # tokens per review against a reviewer run on a tier above Opus-class by accident, which costs
    # more than any payload this table prices.
    # +123 on 2026-11-11 (reviewer-model-cap), DECLARED: a review on a session above the reviewer
    # ceiling is handed from the fork to dispatched reviewers, so the Critic skill routes on the
    # manifest's `reviewer_model` (step 5 skips to step 7; step 7's new branch), `coordinator.md`
    # dispatches the single-pass `reviewer` role too, the reviewer contract learns that role and
    # reads `dispatch_directives`, and `review-protocol.md` says only the fork consolidates.
    # `goals-1-3.md` was paid in place. Priced against the SUM: tens of tokens per review against
    # every capped review running on a tier above Opus-class, which costs more per review than this
    # whole table prices.
    # -26 on 2026-11-11 (pr-reviewer-fold Chunk 03): the same two cuts as `single-pass-full`.
    # Ceiling lowered with it.
    # +87 on 2026-11-11 (read-cost-review), DECLARED: the same check as `single-pass-full`.
    # +61 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: `review-protocol.md`'s bounded-span bullet (+50) and `SKILL.md`'s per-mode `cumulative` entry (+11). Priced against the SUM: tens of
    # tokens per review against a repeat cumulative re-rating a whole bundle the earlier boundary review rated
    # (the design measured same-base repeats cutting subject files 32-46%).
    # +75 on 2026-11-11 (bounded-cumulative review round), DECLARED: the `files_context` rule's one home plus SKILL's and `coordinator.md`'s pointers. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +93 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the SKILL.md edit (+57) and one sentence in `coordinator.md` naming the one-reviewer re-dispatch remedy (+36). Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # -38 on 2026-11-11 (review-round-cost Critic round): coordinator.md -36 (its refused-partial remedy left: the coordinator stops
    # before consolidation and never meets a refusal, R-8), SKILL.md -15, review-protocol.md +13
    # (declared on single-pass-full). A READING; ceiling lowered with it.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +7 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: SKILL.md's single-pass write step says what the fork does on exit 3. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +38 on 2026-11-15 (verify-resolutions-lineage, #724), DECLARED: SKILL.md's exit table gains the
    # `critic-begin` 7 row (stale or red test evidence on `verify-resolutions`: stop, never demote) and the
    # exit-4 row's "never refused" is qualified "by the budget", which 7 made false. Priced against the SUM:
    # ~38 tokens per fork review against a verify round (median ~300s) spent reporting a stale suite.
    # -12 on 2026-11-15 (retire-chunk-status-shims, #1055): SKILL.md step 4 lost the retired
    # `--chunk` alias sentence.
    # +17 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (SKILL.md +8, review-protocol.md +9): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -30 on 2026-11-18 (backlog-roi Chunk 03, #662): SKILL.md step 4 lost the exit-1 "apply the
    # property yourself" sentence — `critic-begin` now names the covering mode on every demotion.
    # -6 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): SKILL.md's exit-3 qualifier stops restating
    # which tree a pass anchored (`review-cycle.md` derives it). A READING; ceiling lowered with it.
    # +40 on 2026-11-18 (backlog-roi-wave2 Chunk 02, #847), DECLARED (review-protocol.md +40): the Scope
    # bullet asks for the answer as data (`scope`, `closure`, `members`), which consolidation then
    # grades a `fixed` resolution against. Priced against the SUM: ~40 tokens per review against a
    # class finding closed short of its members, measured well over 3 a month across the fleet
    # (`tools/measure-class-member-closure.py`), each one a further round.
    # +22 on 2026-11-22 (chunk-plan-order Chunk 02, #1141), DECLARED: SKILL.md's exit table gains
    # exit 8 (a `chunk` dispatch whose proposal names two chunks is refused), net of cutting step 4's
    # restated definition of the proposal for a pointer to planning.md "Chunk state", which owns it.
    # Priced against the SUM: ~22 tokens per fork review against a `chunk` review that certifies a
    # second chunk nobody built, which costs a retraction and a re-review to undo.
    # +31 on 2026-11-24 (credential-placeholders Chunk 02), DECLARED: SKILL.md's exit table gains
    # exit 9 (a `cumulative` dispatch on a branch the PR's credential check would refuse), one row
    # pointing at the remedy stdout prints. Priced against the SUM: ~31 tokens per review against a
    # waiver met after the boundary review, which costs a verify round and, in a code file, a suite run.
    # -1 on 2026-11-26 (boundary-review-per-release Chunk 06): review-protocol.md names the
    # release span (`Span: release from <commit>`, its `files_context`), paid in place; SKILL.md
    # names `--span release` at no net cost. A READING; ceiling lowered with it.
    # +48 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: review-protocol.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~56 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # -13 on 2026-11-26 (boundary-review-per-release round 6, R-4): SKILL.md's exit-8 row says the
    # `--chunks` line names all chunks under a `per-release lane` rationale, which the lane requires;
    # paid in place by cutting step 4's gloss on what the live-review refusal names (stderr owns
    # it). A READING; ceiling lowered with it.
    # +108 on 2026-11-26 (fork-project-dir, #1253), DECLARED: SKILL.md's frontmatter gains the
    # `git -C * <verb> *` grant for each git verb it already granted and a `--project-dir *` form
    # of each bare hook grant (+104: a grant is a literal prefix, so a fork told to carry
    # `--project-dir` cannot run without them), and step 0 / step 4 say how to carry it and that
    # the report leads with the tree line (+4, net of cutting the #34164 gloss and the duplicated
    # `--force` sentence). Priced against the SUM: ~108 tokens per fork review against a review of
    # the wrong repository reported as "nothing to review", which the caller cannot see.
    # +29 on 2026-11-26 (fork-project-dir, #1253, coordinator round), DECLARED: coordinator.md's
    # reviewer prompt passes `--project-dir [dir]` to every hook probe, and critic-reviewer.md gains a
    # `--project-dir *` form of its bare `verify-coverage` grants (a grant is a literal prefix). Priced
    # against the SUM: a few tokens per review against reviewers whose probes read the launch repo's
    # evidence while they rate another tree's code.
    # +52 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: SKILL.md's two STOP
    # sentences carry the --project-dir consolidate exception (R-1) and coordinator.md step 3 makes it
    # unconditional with a fallback (R-3). Priced against the SUM: a few tokens per review against a
    # complete roster left unmerged in another tree, whose next critic-begin then refuses.
    # +34 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the argument hint names
    # `--chunks`, step 4 passes on a set the invocation gave, and exit 8's row covers a whole-plan review that leaves chunks unnamed. Priced
    # against archived plans whose reviewed work reads unbuilt because no review named it.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -4 to every route on 2026-12-08 (cumulative-critic-gaps, #1305): SKILL.md's exit table, which
    # every route loads, cut two duplicated clauses while exit 2's row gained the new-chunk demotion.
    # +14 on 2026-12-09 (per-command evidence findable, owner ruling 2026-12-09), DECLARED:
    # review-protocol.md's Goal 1 clause on a required suite `test_commands` lacks ("no recorded
    # evidence", never "not run"; only an always-owed one is remedied by declaring it). Paid in part
    # by cutting the chunk-type default cross-checks.md states, the `final` bullet whose wall-clock
    # is review-cycle.md's, and two signposts. Priced against the SUM: ~14 tokens per boundary review
    # against a false "not run" finding a builder must argue with.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # -17 on 2026-12-15 (review-gates-repeat-rounds, #1355): review-protocol.md's `files_context`
    # rule now covers every cumulative (a carried repeat's carried files are context too), and
    # SKILL.md's pointer to it says the same in fewer words. A READING; ceiling lowered with it.
    # +4 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), DECLARED: SKILL.md's per-mode
    # scope (every route loads it) said a `cumulative` rates all seven goals over its span, false
    # since a directive holds files a boundary review already read to BLOCKING only; the clause is
    # shorter than its cut for "over the bundle" and the `Span:` pointer. Priced against the SUM:
    # ~4 tokens per review against a coordinator that expects a narrowed repeat to rate everything.
    # -8 on 2026-12-23 (review-gates-native-rating Chunk 02, #1355): SKILL.md no longer restates
    # what consolidation writes, twice; the cut pays for the `--without-native` grants a paired
    # native review's dispatch line names. A READING; ceiling lowered with it.
    # +107 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see review-protocol.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~107 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "coordinator-fork": 10475,
    # Established 2026-11-11 (reviewer-model-cap). On a session above the
    # reviewer ceiling, a `chunk` or `verify-resolutions` review is handed from
    # the fork to one dispatched reviewer on the capped model, so the cheap
    # route splits in two: the fork that routes and the reviewer that reviews.
    # Baselines, recorded where each stood when it first got an owner.
    # -5 each on 2026-11-11 (pr-reviewer-fold Chunk 03): `goals-1-3.md` stops naming the PR review
    # as a boundary-stage review. Ceilings lowered with them.
    # +11 on 2026-11-11 (bounded-cumulative Chunk 03), DECLARED: `SKILL.md`'s per-mode `cumulative` entry, which every fork route loads. Priced against the SUM: tens of
    # tokens per review against a repeat cumulative re-rating a whole bundle the earlier boundary review rated
    # (the design measured same-base repeats cutting subject files 32-46%).
    # +27 on 2026-11-11 (bounded-cumulative review round), DECLARED: SKILL's pointer and exit-3 wording plus `coordinator.md`'s template. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +93 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the same two edits as `coordinator-fork`. Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # +13 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: one sentence in `goals-1-3.md`
    # telling the reviewer to list a test-failure finding's failing ids in `failed_tests`. Priced
    # against the SUM: those ids are what lets consolidate waive an inherited failure itself, against a
    # verify-resolutions round per branch whose base is already red.
    # -51 on 2026-11-11 (review-round-cost Critic round): coordinator.md -36 and SKILL.md -15 (R-8). A READING; ceiling lowered.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +7 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: SKILL.md's single-pass write step says what the fork does on exit 3. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +38 on 2026-11-15 (verify-resolutions-lineage, #724), DECLARED: SKILL.md's exit table gains the
    # `critic-begin` 7 row (stale or red test evidence on `verify-resolutions`: stop, never demote) and the
    # exit-4 row's "never refused" is qualified "by the budget", which 7 made false. Priced against the SUM:
    # ~38 tokens per fork review against a verify round (median ~300s) spent reporting a stale suite.
    # -12 on 2026-11-15 (retire-chunk-status-shims, #1055): SKILL.md step 4 lost the retired
    # `--chunk` alias sentence.
    # +24 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (SKILL.md +8, goals-1-3.md +16): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -30 on 2026-11-18 (backlog-roi Chunk 03, #662): SKILL.md step 4 lost the exit-1 "apply the
    # property yourself" sentence — `critic-begin` now names the covering mode on every demotion.
    # -6 on 2026-11-18 (backlog-roi-wave2 Chunk 04, #723): SKILL.md's exit-3 qualifier stops restating
    # which tree a pass anchored (`review-cycle.md` derives it). A READING; ceiling lowered with it.
    # +22 on 2026-11-22 (chunk-plan-order Chunk 02, #1141), DECLARED: SKILL.md's exit table gains
    # exit 8 (a `chunk` dispatch whose proposal names two chunks is refused), net of cutting step 4's
    # restated definition of the proposal for a pointer to planning.md "Chunk state", which owns it.
    # Priced against the SUM: ~22 tokens per fork review against a `chunk` review that certifies a
    # second chunk nobody built, which costs a retraction and a re-review to undo.
    # +31 on 2026-11-24 (credential-placeholders Chunk 02), DECLARED: SKILL.md's exit table gains
    # exit 9 (a `cumulative` dispatch on a branch the PR's credential check would refuse), one row
    # pointing at the remedy stdout prints. Priced against the SUM: ~31 tokens per review against a
    # waiver met after the boundary review, which costs a verify round and, in a code file, a suite run.
    # +66 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: goals-1-3.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~78 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # -13 on 2026-11-26 (boundary-review-per-release round 6, R-4): SKILL.md's exit-8 row says the
    # `--chunks` line names all chunks under a `per-release lane` rationale, which the lane requires;
    # paid in place by cutting step 4's gloss on what the live-review refusal names (stderr owns
    # it). A READING; ceiling lowered with it.
    # +108 on 2026-11-26 (fork-project-dir, #1253), DECLARED: SKILL.md's frontmatter gains the
    # `git -C * <verb> *` grant for each git verb it already granted and a `--project-dir *` form
    # of each bare hook grant (+104: a grant is a literal prefix, so a fork told to carry
    # `--project-dir` cannot run without them), and step 0 / step 4 say how to carry it and that
    # the report leads with the tree line (+4, net of cutting the #34164 gloss and the duplicated
    # `--force` sentence). Priced against the SUM: ~108 tokens per fork review against a review of
    # the wrong repository reported as "nothing to review", which the caller cannot see.
    # +29 on 2026-11-26 (fork-project-dir, #1253, coordinator round), DECLARED: coordinator.md's
    # reviewer prompt passes `--project-dir [dir]` to every hook probe, and critic-reviewer.md gains a
    # `--project-dir *` form of its bare `verify-coverage` grants (a grant is a literal prefix). Priced
    # against the SUM: a few tokens per review against reviewers whose probes read the launch repo's
    # evidence while they rate another tree's code.
    # +52 on 2026-11-26 (fork-project-dir Critic round, #1253), DECLARED: SKILL.md's two STOP
    # sentences carry the --project-dir consolidate exception (R-1) and coordinator.md step 3 makes it
    # unconditional with a fallback (R-3). Priced against the SUM: a few tokens per review against a
    # complete roster left unmerged in another tree, whose next critic-begin then refuses.
    # +34 on 2026-11-30 (chunks-named-at-boundary, #1261), DECLARED: the argument hint names
    # `--chunks`, step 4 passes on a set the invocation gave, and exit 8's row covers a whole-plan review that leaves chunks unnamed. Priced
    # against archived plans whose reviewed work reads unbuilt because no review named it.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -4 to every route on 2026-12-08 (cumulative-critic-gaps, #1305): SKILL.md's exit table, which
    # every route loads, cut two duplicated clauses while exit 2's row gained the new-chunk demotion.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # -4 on 2026-12-15 (review-gates-repeat-rounds, #1355): review-protocol.md's `files_context`
    # rule now covers every cumulative (a carried repeat's carried files are context too), and
    # SKILL.md's pointer to it says the same in fewer words. A READING; ceiling lowered with it.
    # +4 on 2026-12-15 (review-gates-repeat-rounds Chunk 05, #1355), DECLARED: SKILL.md's per-mode
    # scope (every route loads it) said a `cumulative` rates all seven goals over its span, false
    # since a directive holds files a boundary review already read to BLOCKING only; the clause is
    # shorter than its cut for "over the bundle" and the `Span:` pointer. Priced against the SUM:
    # ~4 tokens per review against a coordinator that expects a narrowed repeat to rate everything.
    # -8 on 2026-12-23 (review-gates-native-rating Chunk 02, #1355): SKILL.md no longer restates
    # what consolidation writes, twice; the cut pays for the `--without-native` grants a paired
    # native review's dispatch line names. A READING; ceiling lowered with it.
    # +78 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see goals-1-3.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~78 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "coordinator-fork-inner": 6956,
    # +23 on 2026-11-11 (bounded-cumulative review round), DECLARED: the reviewer contract's pointer and `Span` field. Priced against the SUM: tens of
    # tokens per review against reviewers dropping, or double-rating, the stale prose a bounded delta leaves behind.
    # +50 on 2026-11-11 (review-round-cost Chunk 01, #961), DECLARED: the same agent-definition edit as `dispatched-reviewer`. Priced against
    # the SUM: a reviewer that validates its own partial before returning costs one tool call, against
    # an unreadable partial that otherwise discards every reviewer's valid work and re-runs the round.
    # +13 on 2026-11-11 (review-round-cost Chunk 02, #900), DECLARED: one sentence in `goals-1-3.md`
    # telling the reviewer to list a test-failure finding's failing ids in `failed_tests`. Priced
    # against the SUM: those ids are what lets consolidate waive an inherited failure itself, against a
    # verify-resolutions round per branch whose base is already red.
    # +21 on 2026-11-11 (review-round-cost Critic round), DECLARED: `failed_tests` in `critic-reviewer.md`'s partial schema (R-7) —
    # see dispatched-reviewer. goals-1-3.md already instructs the field; the schema the agent
    # is told to match exactly did not admit it.
    # Merged with develop on 2026-11-12 (bounded-cumulative and review-round-cost both landed): no new text; the reading is the
    # two branches' declared raises above, summed (within 1 token of tokenizer rounding). Ceiling one over it.
    # +5 on 2026-11-12 (review-round-cost merge review, R-1/R-3), DECLARED: the reviewer contract's write step gives `validate-partial`'s three exits, net of cutting its duplicated closing sentence. Priced against
    # the SUM: exit 3 (nothing can check the file: the review consolidated, or is not yours) means stop,
    # where one exit code for both sent a reviewer to rewrite a sound partial in a loop.
    # +16 on 2026-11-16 (coherence-pass Chunk 01), DECLARED (goals-1-3.md +16): the Goal 1 /
    # step-5 clauses saying a suite in flight (`running:`, a `(running)` void) is never a
    # finding, net of cutting a duplicated or stale clause in each file. Priced against the SUM: a dozen-odd tokens per review against a WARNING or BLOCKING raised on a run that has not landed, which costs a round to dispose of.
    # -10 on 2026-11-16 (coherence-pass Critic round): critic-reviewer.md loses "the builder ran
    # the tests before requesting review" — false since the suite moved to the boundary, and cut
    # from the critic skill for that reason in Chunk 01. Ceiling lowered with it.
    # +33 on 2026-11-18 (backlog-roi-wave2 Chunk 02, #847), DECLARED (critic-reviewer.md +33): the
    # partial schema admits `scope`, `closure` and `members`, the schema a reviewer is told to match
    # exactly. Priced as `failed_tests` was: ~33 tokens per dispatched reviewer against a class
    # finding closed short of its members (`tools/measure-class-member-closure.py`).
    # +61 to every route on 2026-11-24 (test-determinism Chunk 02), DECLARED: Goal 1 gains the determinism
    # and dependency-scope bullet in both `goals-1-3.md` and `review-protocol.md` (+61 each; every route
    # reads one). It names only what a reviewer judges: the detector's results reach the review through
    # record-lint, whose never-restate rule both files already carry. Priced against the SUM: ~61 tokens
    # per review against a clock read three calls deep in a fake, or a whole-tree scan at collection,
    # shipping unflagged: the shapes no detector reads.
    # +66 on 2026-11-26 (critic-good-faith-severity, owner ruling 2026-11-26), DECLARED: goals-1-3.md's
    # Severity section gains the good-faith cap, net of in-place cuts (see its LAST_MEASURED_TOKENS
    # entry). Priced against the SUM: ~78 tokens per review against a WARNING or BLOCKING raised on
    # a bad-faith premise, each a fix round spent on a defense the owner ruled out.
    # +12 on 2026-11-26 (fork-project-dir, #1253, coordinator round), DECLARED: coordinator.md's
    # reviewer prompt passes `--project-dir [dir]` to every hook probe, and critic-reviewer.md gains a
    # `--project-dir *` form of its bare `verify-coverage` grants (a grant is a literal prefix). Priced
    # against the SUM: a few tokens per review against reviewers whose probes read the launch repo's
    # evidence while they rate another tree's code.
    # +6 on 2026-12-02 (narrow-verify, #1277, owner ruling 2026-12-02), DECLARED: goals-1-3.md and
    # review-protocol.md's failing-evidence rule gains "none in `verify-resolutions` after
    # `narrow-cleared:`", pinned identical in both carriers. Priced against the SUM: a few tokens per
    # review against a whole-suite rerun per fix round, which a verify pass otherwise forced.
    # +93 on 2026-12-02 (test-proportionality Chunk 02, owner ruling "test proportionality"), DECLARED:
    # Goal 1 gains the `test-economy:` check in both `goals-1-3.md` and `review-protocol.md` (+93 each;
    # every route reads one), net of cutting "Tests verify behavior, not implementation", which the
    # well-structured bullet below it already says; the deletion bullet states consolidation in the
    # words every carrier shares. Priced against the SUM: ~93 tokens per review
    # against tests that cost every suite run and cover nothing new, which no reviewer rated before.
    # +10 on 2026-12-02 (test-ledger Chunk 04, owner ruling "test proportionality, wave 2 ledger
    # design" L9), DECLARED: critic-reviewer.md's description of the `Signals:` line names the
    # `· test-economy: …` part code now renders for slow tests in changed test files. The
    # part itself rides the code-rendered line, so a review whose tests are cheap pays nothing for
    # it and no protocol carrier grew. Priced against the SUM: ~10 tokens per dispatched review
    # against a slow test rated blind to its measured cost.
    # +14 to every route on 2026-12-03 (verify-coverage-judged-none, owner ruling 2026-12-03),
    # DECLARED: the Symbol coverage row in goals-1-3.md and review-protocol.md (every route loads
    # one) gains "Exit 0 with `unchecked:` → neither a pass nor a finding." verify-coverage now
    # prints that line when it judged nothing, and the row acted only on exit 1, so a reviewer
    # could record unread files as covered. Cut to its shortest form first; nothing else in the
    # row duplicates it. Priced against the SUM: ~14 tokens per review against a false pass on
    # every product whose language the floor verifier does not read.
    # -2 on 2026-12-03 (parallelize-cheap-work, owner ruling "parallelize cheap-to-redo work"):
    # `agents/critic-reviewer.md` no longer says consolidation refuses the review if anything
    # else changed (records-only drift now consolidates, recorded); its contract sentence got
    # shorter, not longer. Ceiling lowered with it.
    # -5 to every route on 2026-12-15 (stale-evidence-pr-gate, #1356): stale or missing suite
    # evidence is an observation at every stage (the PR gate refuses it), in goals-1-3.md and
    # review-protocol.md, each shorter than the WARNING rule it replaced. Lowered.
    # +78 on 2026-12-24 (learnings-cut), DECLARED: generic learnings rules reviewers quoted most become
    # Critic goal text (see goals-1-3.md's LAST_MEASURED_TOKENS entry). Priced against the SUM: ~78 tokens
    # per review, against the same rules loaded into every session and every read of `.prawduct/`.
    "dispatched-reviewer-inner": 5507,
}

PAYLOAD_CEILINGS = {
    "single-pass-inner": 6262,
    "single-pass-full": 9781,
    "dispatched-reviewer": 9027,
    "coordinator-fork": 10476,
    "coordinator-fork-inner": 6957,
    "dispatched-reviewer-inner": 5508,
}


def estimate_tokens(text: str) -> int:
    """The repo's one token estimator, imported rather than reimplemented.

    A second copy could disagree with the per-file budgets these sums are made
    of, and two estimators disagreeing about one corpus is worse than none —
    the per-file tests would stay green while this one refused an edit they
    permitted.
    """
    from test_v5_methodology import estimate_tokens as canonical  # noqa: PLC0415

    return canonical(text)


def _routed_protocol_files() -> set[str]:
    """Every `skills/critic/*.md` that `SKILL.md` routes a reviewer to.

    Derived from the routing prose, not from `PAYLOAD_ROUTES`, so the two can
    disagree — which is the whole point. A new protocol file added to the
    dispatch and not to a route's sum would otherwise be invisible here, and
    invisible is how the 4.6x happened.
    """
    text = (PLUGIN / "skills" / "critic" / "SKILL.md").read_text(encoding="utf-8")
    return {f"skills/critic/{m}" for m in re.findall(r"\$\{CLAUDE_SKILL_DIR\}/([\w-]+\.md)", text)}


def _payload(route: str) -> dict[str, int]:
    return {f: estimate_tokens((PLUGIN / f).read_text(encoding="utf-8"))
            for f in PAYLOAD_ROUTES[route]}


@pytest.mark.parametrize("route", sorted(LAST_MEASURED_PAYLOAD_TOKENS))
def test_the_payload_is_non_empty_and_holds_what_it_names(route):
    """A check whose subject is a SET asserts the set is non-empty and contains
    what the check names — otherwise green means nothing was summed, forever.

    The per-route entry assertions pin the ACTOR distinction that the first cut
    of this file got wrong: the single-pass fork enters through `SKILL.md` and
    never loads an agent body, while a dispatched reviewer's system prompt IS
    the agent body and it never opens `SKILL.md`.
    """
    payload = _payload(route)
    assert payload, f"the {route} payload is empty — this sum measures nothing"
    for member, tokens in payload.items():
        assert tokens > 0, f"{member} contributed 0 tokens — it was not read"
    if route.startswith(("single-pass", "coordinator-fork")):
        assert "skills/critic/SKILL.md" in payload, (
            "a single-pass fork enters through SKILL.md — a sum omitting it "
            "understates what that route loads"
        )
        assert "agents/critic-reviewer.md" not in payload, (
            "single-pass modes dispatch no subagent, so charging them the agent "
            "definition prices a file nobody reads"
        )
    else:
        assert "agents/critic-reviewer.md" in payload, (
            "the agent definition is a dispatched reviewer's system prompt"
        )
        assert "skills/critic/SKILL.md" not in payload, (
            "a dispatched reviewer never opens SKILL.md — the coordinator does"
        )


@pytest.mark.parametrize("route", sorted(LAST_MEASURED_PAYLOAD_TOKENS))
def test_the_recorded_reading_is_current(route):
    actual = sum(_payload(route).values())
    expected = LAST_MEASURED_PAYLOAD_TOKENS[route]
    assert actual == expected, (
        f"the {route} reviewer payload is ~{actual} tokens; "
        f"LAST_MEASURED_PAYLOAD_TOKENS says {expected}. Update the entry to {actual} "
        f"and say what moved it — and raise the ceiling with it, by declaration and "
        f"with a reason that prices the SUM rather than the file you edited. Funding "
        f"it by trimming an unrelated clause is what this control exists to stop."
    )


@pytest.mark.parametrize("route", sorted(PAYLOAD_CEILINGS))
def test_the_payload_is_under_its_ceiling(route):
    actual = sum(_payload(route).values())
    ceiling = PAYLOAD_CEILINGS[route]
    assert actual < ceiling, (
        f"the {route} reviewer payload is ~{actual} tokens, over its {ceiling} "
        f"ceiling. This is unit-cost under `nonfunctional-requirements.md` § Direction: "
        f"every {route} review pays it, so moving content between members of this same "
        f"set buys nothing — the assertion sums them. Move it OUT of the reviewer's "
        f"path, or declare the raise."
    )


@pytest.mark.parametrize("route", sorted(PAYLOAD_CEILINGS))
def test_each_ceiling_is_exactly_one_over_its_reading(route):
    """The ratchet, asserted rather than remembered — a ceiling left above its
    reading after a cut silently re-funds the growth the cut paid for."""
    reading = LAST_MEASURED_PAYLOAD_TOKENS[route]
    ceiling = PAYLOAD_CEILINGS[route]
    assert ceiling == reading + 1, (
        f"the {route} ceiling is {ceiling} against a recorded reading of {reading}. "
        f"Set it to {reading + 1} in the same edit that moved the reading."
    )


def test_every_routed_protocol_file_belongs_to_a_route():
    """The half a hand-listed set cannot deliver.

    `PAYLOAD_ROUTES` is a claim about what `SKILL.md` routes to. If someone adds
    a sixth protocol file to the dispatch and not here, every assertion above
    stays green while a reviewer loads prose nothing prices — which is the 4.6x
    mechanism, arriving one file at a time.
    """
    routed = _routed_protocol_files()
    assert routed, (
        "no `${CLAUDE_SKILL_DIR}/*.md` routing found in SKILL.md — the deriver "
        "stopped matching, so this guard went blind rather than the dispatch "
        "having shrunk"
    )
    summed = {f for files in PAYLOAD_ROUTES.values() for f in files}
    unpriced = routed - summed
    assert not unpriced, (
        f"SKILL.md routes a reviewer to {sorted(unpriced)}, which no route's sum "
        f"includes — add each to the route that opens it and re-record its reading"
    )


def test_the_cheap_protocol_route_stays_materially_cheaper():
    """The property the `goals-1-3.md` split exists to protect, pinned as a
    RELATION so it survives both numbers moving.

    `SKILL.md` sends `chunk` and `verify-resolutions` to a self-contained
    `goals-1-3.md` precisely so the common case stops paying the whole
    protocol. `verify-resolutions` alone is 58% of review volume, so a cheap
    route creeping toward the full one is the single most expensive regression
    available here — and every per-file budget would stay green through it.

    Stated between the two SINGLE-PASS routes, which differ only by protocol
    file, so the comparison isolates the split rather than mixing in the actor
    difference.
    """
    # Bound moved from 1/2 to 11/20 on 2026-09-28 (opus-55-w3b), because the
    # DENOMINATOR moved, not the cheap route: C-8 took ~7.9k of builder lifecycle
    # out of the full route, and the cheap route shrank too (5818 -> 5806). What
    # must not move, the cheap route's own size, stays pinned by its exact
    # ratchet ceiling above. This relation still catches the cheap route
    # creeping toward the full one.
    # Bound moved from 11/20 to 3/5 on 2026-11-10 (critic-trim), again because the
    # DENOMINATOR moved: the cross-checks the full route alone loaded (~1.7k)
    # left the reviewer's path, and the cheap route shrank too (5806 -> 5575).
    # Bound moved from 3/5 to 2/3 on 2026-12-24 (critic-roster), the DENOMINATOR once
    # more: the third reviewer's goals and the Records Pass left the full route.
    cheap = sum(_payload("single-pass-inner").values())
    full = sum(_payload("single-pass-full").values())
    assert cheap * 3 < full * 2, (
        f"the cheap protocol route ({cheap}) is no longer under two thirds of the full "
        f"one ({full}). The `goals-1-3.md` split exists to keep the common mode "
        f"cheap; if the cheap protocol has genuinely earned this much, say so and "
        f"move this bound — but do not let it drift."
    )
