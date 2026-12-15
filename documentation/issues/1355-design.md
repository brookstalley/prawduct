# Issue #1355: review gates that stay passed (design)

`status: accepted · stage: design · area: critic · added: 2026-12-15 · source: owner ruling 2026-12-15
(.prawduct/owner-rulings.md, "review lanes, stale evidence, #1354", item 1) · issue:
https://github.com/brookstalley/prawduct/issues/1355`

**The owner's brief, verbatim:** "make sure it considers arch and maintainability ... it makes no
sense to loop on correctness only to reject architecture. We need to really think about this, and have
gates that are final when they pass (barring huge surprises)." Earlier the same day: keep the native
review's benefits and reduce its tax.

Counts below are from discodon's evidence store and governance ledger (2026-11-20 to 2026-12-15), the
#1130 blind checks (issue comments, 2026-11-14 and 11-18), and one builder transcript (2026-12-14).
Re-derive them rather than citing the digits.

## What the evidence says

1. **The native review is a correctness instrument.** In the 11-18 blind check it raised 80% of the
   non-minor verified correctness findings, and 253 the Critic missed. It raised 5 of the Critic's 32
   real BLOCKING findings, and 122 of its 147 design findings were minor. It runs beside the Critic and
   added only 1.0 h of waiting over 60 paired reviews. Its cost is the rounds it causes and its tokens.
2. **Repeat rounds review the previous fix, and only correctness still pays.** On fix deltas
   (bounded repeat cumulatives, 71 runs) per-run findings rose against first reviews: Decisions
   0.40 → 2.94, Design 0.61 → 2.03 (0 BLOCKING), Understood 0.27 → 1.21 (0 BLOCKING). Nothing Is
   Broken stayed productive: 13 BLOCKING in those 71 runs, because fixes break things.
3. **No round runs dry.** Findings per cumulative do not fall with repetition (round 1: 5.4,
   round 4: 7.3). The loop ends by rule or not at all.
4. **Shape is rarely BLOCKING at the boundary, and often a WARNING.** Over 136 first cumulatives:
   Design 2 BLOCKING / 81 WARNING, Decisions 2 / 53, Understood 0 / 37. Those warnings, fixed after
   correctness passed, are what restart the loop.
5. **Advice did not hold.** On 2026-12-14 one branch ran 7 cumulatives and 5 verify passes. After every
   blocker-free round the NEXT-ACTION said "accept these unless a fix is worth that ... ask [coverage]
   by running the gate, not by reviewing again." The builder fixed every warning and every native
   "important" finding, and wrote its own rule into the plan: "A code change after a review needs one
   more review covering it before the PR." It never recorded a disposition, and it ran the gate once,
   at the end, where it read "satisfied". Native findings fed rounds 2–6.

Point 5 decides the design's shape. Finality must be a property of what the next review *does*, not a
sentence the builder may skip.

## Constraints from earlier decisions

- **Never refuse a review so that coverage stays open.** #167's D3 refused a second verify and was
  reverted: the gate stayed `uncovered`, and the only route left was a full cumulative
  (`documentation/issues/167-interval-extension-design.md`). Finality must narrow a later review,
  never block it.
- **Size does not predict yield.** `review-cost-investigation-2026-09-19.md` §8.3: empty verify
  rounds spread evenly across delta-size bands. No gate here keys on line or file counts.
- **A no-diff plan review does not exist.** Every mode is anchored to git (`review-cycle.md`), and
  the pre-code plan review is deferred (`work-model-spec.md`). Shape is judged on code.
- **The norm "Review rigor is stage-keyed"** (`nonfunctional-requirements.md`) says the boundary
  review runs everything and is never skipped. This design changes what "everything" means for a
  bundle's later fix deltas, so it needs the owner's amendment (decision 3, now ruled), not a quiet edit.

## The design: three gates, in order, each final for its tree

| Gate | Asks | Goals | Reviewers | Runs |
|---|---|---|---|---|
| **Shape** | Is this the right structure to build on and maintain? | 7 Design, 6 Understood, 5 Decisions | design + sustainability roles | once, as soon as the structure exists |
| **Correctness** | Does it work? | 1 Broken, 2 Missing, 3 Unintended | correctness role + native review | loops on fix deltas until no BLOCKING |
| **Record** | Do the records and descriptions agree with what shipped? | 4 Coherent, Records Pass, framework checks | one pass | once, last |

The order follows the cost of a fix. A shape fix can move anything, so it comes first and nothing
after it re-asks shape. A correctness fix is local, so it loops. A record fix is mostly
non-judgeable (a free edge), so it comes last and reopens nothing.

### Shape: once, early, closed before correctness loops

- **When.** In a chunked plan, at the first chunk that lays down structure: chunk 01 by default, or the
  chunk declared `Shape: here` (today's keystone `final` override, made explicit). In unchunked or
  short-plan work, in the first boundary round, beside correctness's round 1 (decision 1).
- **Closing it.** Every shape finding is dispositioned at this gate: fixed now, or accepted with a
  recorded reason. Nothing at this gate is "fix later": a shape WARNING fixed after correctness
  passed is the restart in point 4.
- **Final.** A passed shape gate is recorded on the fact for its tree. Later rounds over fix deltas
  never run the shape goals.
- **The surprises that reopen it**, and nothing else:
  1. A correctness finding saying the design cannot meet a requirement (a finding class
     `shape`, rated by the correctness reviewer and rare by construction).
  2. A delta that crosses a structural signal: a new module or package in judgeable source, a changed
     cross-component contract (`boundary-patterns.md`), a risk surface, or a new dependency
     (decision 4).
  3. The owner reopens it.

  A reopened shape gate reviews only the delta that reopened it.

### Correctness: the loop, with the native review inside it

- **Round 1** covers the whole span. The correctness role and the native review run in parallel, the
  native at `high`.
- **The native's findings are rated, not passed through.** Each is deduped against the Critic's, then
  rated by the inner BLOCKING set: a concrete failure the change ships is BLOCKING, anything else is
  an observation (decision 2). That removes the unrated "important" list behind point 5's rounds.
- **Rounds 2+** cover only the fix delta, at BLOCKING-only rigor (today's verify-resolutions rule),
  with the native review at a level measured for small deltas.
- **Final** at the first round with no BLOCKING. A later judgeable fix (a record fix in a code file,
  say) gets one correctness delta pass, rated BLOCKING-only. A non-judgeable one is free.

### Record: once, at the end

It reads the whole bundle's records and descriptions once, after correctness passes. Its fixes are
mostly non-judgeable. A judgeable one gets a correctness delta pass, never shape.

### How finality becomes mechanical (point 5)

- Each review fact records which gates it passed (`gates_passed`), on its tree.
- `critic-begin` reads the path from the merge-base. When shape and correctness have both passed on an
  ancestor and the delta since then crosses no structural signal, a requested `cumulative` runs as the
  correctness delta pass. It is narrowed, never refused (the #167 constraint), and the manifest says
  why in the builder's words: "shape and correctness passed at <tree>; this delta is a fix, so it is
  read for BLOCKING correctness only. `cumulative full` re-reads everything and records why."
- A builder who re-reviews by habit now gets a short pass that can only return BLOCKING. The loop's
  fuel, new warnings on the last fix, is gone without relying on recall.
- The PR gate's composition is unchanged. Gate state is read from the same facts.

## What it costs

- Judgment findings on fix deltas are not raised. Measured on discodon: 3 BLOCKING in 71 repeat runs
  (Decisions 2, Coherent 1). Coherent moves to the record gate, which still reads the final bundle,
  so about 2 in 71 are lost. Under `per_release`, the release batch review still reads the merged
  work.
- In a chunked plan, shape is judged on early code that later chunks extend. Structural signals reopen
  it for the extension.
- Decision 2's rating step adds a pass. Its cost is measured against the rounds it removes.

## Decisions (ruled 2026-12-15)

The owner accepted every recommendation ("yes to all recommendations"; `.prawduct/owner-rulings.md`,
2026-12-15 entry "#1356 PR; #1355's four design decisions").

1. **Unchunked work, round 1: shape and correctness run in parallel.** Shape is BLOCKING in about 3%
   of first reviews (point 4), so correctness work wasted by a shape rejection is rare, and running
   shape strictly first would add a full review's wait to every boundary round. The builder closes
   shape before acting on any correctness finding, and correctness's round 2 reads whatever the shape
   fixes changed.
2. **The native's findings are rated by a small adjudicator at consolidation** that dedupes them
   against the Critic's and rates them by the inner BLOCKING set, calibrated by #1130's final blind
   comparison, which is still owed. Rejected: the correctness reviewer reading the native's list
   first (serial, about +5 min per round 1, and it may anchor on the list), and native findings as
   observations only.
3. **"Review rigor is stage-keyed" is amended** so boundary rigor applies once per gate per bundle, and
   fix deltas after a gate passes are read at inner rigor. The owner's confirmation is the ruling
   above. The amendment lands with this build, recorded beneath the clause with this evidence, not
   as a quiet edit to the clause.
4. **Structural signals that reopen shape:** a new module or package, a changed contract in
   `boundary-patterns.md`, a declared risk surface, and a new dependency. Reopen yield is measured
   afterwards, as the norm on controls asks.

## Measured after it ships

Per branch, before and after, on discodon and prawduct: review rounds, review minutes (Critic and
native), findings per repeat round, BLOCKING found by each gate, shape reopens and their yield, and
post-merge fix commits (escapes). Rollout: development builds first, as #1130 did.

## Out of scope

A no-diff plan review. Changing the PR gate's composition. Ending native pairing on released builds,
where it never ran.
