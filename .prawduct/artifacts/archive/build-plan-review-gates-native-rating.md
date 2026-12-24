---
artifact: build-plan
version: 2
scope: review-gates-native-rating
branch: feat/1355-native-rating
base: develop
working-branches: []
last_validated: 2026-12-23
governed_by:
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → ruling: the owner ruled 2026-12-23 that consolidation waits for the native review ('waiting seems faster overall'); the added wait is measured per round on the fact, and the limit bounds it"
      - "proportionality ratchets both ways → conforms: every native item's rating, merge and demotion is counted on the fact, and the every-round pairing is a trial whose cost is measured (owner, 2026-12-23)"
      - "review rigor is stage-keyed → ruling (owner, 2026-12-23, beneath the norm): an inner round's native item is rated BLOCKING on a concrete shipped failure on a named input or the inner BLOCKING set, the calibrated rule; the Critic's reviewers keep the exact set"
      - "state-file growth is advisory → inapplicable, because no state file's size handling changes"
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the native wrapper writes only its partial and its text, as the Critic's reviewers write only theirs"
      - "authority fails closed; advice fails soft → conforms, with one recorded limit: a native run that never lands within the limit leaves the round with the Critic's verdict alone (the released builds' gate), and the fact and NEXT-ACTION say its list was not read; it never reads as a clean native run"
      - "local-first, no network, no daemon → conforms: the wait is a no-op consolidation finished by whichever instrument lands last (the Critic's path or the wrapper's `submit`), or by an explicit `critic-consolidate` past the limit; no process waits"
      - "the plugin writes nothing into a governed repo but its own state → conforms"
      - "Prawduct is written in Python and must never be specific to Python → conforms"
      - "Prawduct guides and reviews; it never implements → conforms: the wrapper is told to fix nothing"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the native rating lives on the review's fact; the native text stays the per-clone file it is today"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning → conforms: new manifest, partial and fact keys are additive"
      - "exit codes are the contract → conforms: consolidation's in-flight no-op keeps its exit; no exit code changes meaning"
      - "additive-first evolution → conforms: a new partial role and agent type are added, none repurposed"
  - artifact: data-model
    dispositions:
      - "verdicts are computed from the append-only fact ledger, no model in a fact's write path → conforms: the wrapper's rating enters only as a partial that code validates against the code-written manifest and the recorded text before consolidation writes the fact"
      - "facts are immutable and append-only → conforms: the native block is written once, at consolidation; a native run landing after its round closed changes no fact"
      - "derived views are never authoritative → conforms: native findings gate only as findings on the fact"
      - "a governance document reaches a terminal state → inapplicable, because no document's lifecycle changes"
      - "backlog titles conform on every write path → inapplicable, because nothing writes the backlog"
      - "a newer-schema fact is surfaced loudly → conforms: the new keys are additive and move no schema version"
      - "two stores, two lifetimes → conforms: the native text and partial stay per-clone and gitignored; only the rating's counts and the findings reach the shared fact"
      - "`backlog_service_repo` selects the authoritative backlog → inapplicable, because nothing reads the backlog"
      - "the fact's new `native` block is a persisted format → conforms: its queries are listed under chunk 02 before its fields"
dropped: []
partition: "serial — 02 and 04 edit consolidation in plugin/lib/critic_consolidate.py, 01's brief is 02's input, and 03 calibrates what 02 wires"
lifecycle: completed
archived: 2026-12-24
released_in: v3.14.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the native review's findings are rated inside every correctness round

## Goals

**Response taken.** Proceed, citing #1355's accepted design (`documentation/issues/1355-design.md`,
decision 2) and three owner rulings of 2026-12-23 (`.prawduct/owner-rulings.md`, "#1355 decision 2: how the
native review's findings are rated"). This is the repeat-rounds plan's dropped chunk 04
(`build-plan-review-gates-repeat-rounds.md`), now its own plan because that plan is merged and waits for its
release under its own scope.

**Product.** #1355's goal 1, review that ends: the native review's list reaches the builder rated, in the
same record as the Critic's, so no round leaves an unrated "important" list behind it (design point 5) and no
round's list goes unread (#1363, folded into decision 2 by the owner 2026-12-22). #1130 decided the native
review stays beside the Critic as a correctness instrument (owner, 2026-12-23): it raised 84% of the
verified-real non-minor "Nothing Is Broken" findings, and the Critic raised blockers it missed.

**What the owner ruled (2026-12-23).**
1. Consolidation waits for the paired native review, up to a limit. A native run still out at the limit
   closes the round without it, and the round's record says its list was not read.
2. A native finding rated BLOCKING gates like a Critic BLOCKING finding, on development builds, switched on
   only after the rater is calibrated against #1130's verified sample.
3. Every correctness round pairs a native review on development builds, as a trial whose cost is measured.

**Architecture.** What must hold:
- Consolidation stays the one writer of the fact. The native wrapper hands its judgment over as a partial,
  which a session-side verb copies in (the wrapper is worktree-isolated), and consolidation merges it.
- Released builds are unchanged: they never pair, so nothing here runs there.
- A native list that was not read never reads as a clean native run.

**The wait limit is 5 minutes, counted from the last Critic partial landing** (proposed in the ask the
owner answered "Yes waiting seems faster overall", 2026-12-23). Measured 2026-12-23 across the governed repos' ledgers (721 paired reviews):
the native text lands after the Critic's consolidation by a median 34 s at the boundary (p95 227 s; 3% over
300 s) and 81 s on inner rounds (p95 252 s; 2% over 300 s). The rating step adds to that, and chunk 02
measures it.

**[DECISION: the native wrapper rates its own findings, rather than a separate small adjudicator | no agent
is alive to dispatch one when the native text lands — the coordinator stops after dispatch and a subagent
cannot dispatch another — and a new dispatch hop would add its own start-up to the wait the owner just
accepted; the wrapper is already holding the review text, so the added cost is one short pass on its cached
context. The risk is self-rating leniency, which chunk 03's calibration measures before anything gates on
it | user can veto/override: decision 2 said "small adjudicator"]**

**[DECISION: the rated partial reaches the session through a `native-review` verb run in the session's
checkout, which copies it from the wrapper's worktree, validates it and runs consolidation, as `record`
already does for the text | the wrapper is worktree-isolated (#1177): the harness refuses its Write into the
session's checkout (`native_review.own_text_path`), and its SubagentStop payload's cwd is its own tree, where
`cmd_subagent_stop` finds no manifest; the copy-from-the-session route already works and needs no new agent
type or hook matcher | plan review 2026-12-23, question 1; user can veto/override]**

**[DECISION: a native item may be both a duplicate and rated; on merge the higher rating wins | it matches
`merge_findings`, which keeps the highest severity across the Critic's own duplicate partials, and severity
disagreement between the instruments is common (#1130: of the Critic's 87 real "Nothing Is Broken" blockers
the native raised 19) | plan review question 3; user can veto/override]**

**[DECISION: inner rounds run the native review at `high`, the level boundary rounds use | the rating is
calibrated on `high` output (#1130's sample), so gating on another level's output would be uncalibrated; the
design's "level measured for small deltas" is deferred until the trial's cost is in | plan review question
4; user can veto/override]**

**Constraints.**
- The SubagentStop hook consolidates only for agents matching `(^|:)critic-reviewer$`
  (`plugin/hooks/hooks.json`), and the isolated wrapper's own stop runs in its tree. So the wrapper's
  session-side verb is what consolidates when it is the last to land.
- The roster has several readers beyond consolidation: coordinator dispatch, rendezvous validation,
  `pending_state`, the Stop backstop's "incomplete roster → re-dispatch the missing reviewer" block, and the
  grace-window advice. The Stop backstop self-heals only a complete roster. The native partial is therefore
  NOT a roster role: consolidation waits on it through its own check, which knows the limit, and every
  roster reader is checked for what it says while a native partial is outstanding.
- Critic finding ids (`R-n`) are assigned only at consolidation (`merge_findings`), so the brief names a
  Critic finding by its partial's role and index, and consolidation maps that to the merged id.
- Consolidation is idempotent and no-ops until its roster has reported (`subagent_stop` docstring,
  `plugin/bin/prawduct-hook`); the wait reuses that, and adds no process.
- Native findings must be resolvable by `verify-resolutions` like the Critic's, or a native BLOCKING could
  never clear.

**Tradeoffs accepted.**
- A round's verdict now waits on two instruments (median +34 s boundary, +81 s inner, before the rating
  pass). Revisit if the measured wait after chunk 04 is well above those.
- Every inner round pairs (owner: "let's try it and see how heavy it is"): about 6.4M cache-read tokens per
  native run on `high`. Revisit at the checkpoint after chunk 04 with the measured cost per round.

**Decisions made mid-build.** (appended while building)

- Chunk 01: a Critic item is referenced as `<role>#F<k>` (k-th finding) or `<role>#O<k>` (k-th observation),
  because a role's findings and observations are separate lists and one index would be ambiguous (settled by
  the constraint that `R-n` ids do not exist before consolidation).
- Chunk 01: the native partial reuses the reviewer partial schema (`validate_partial`) with `native_index` and
  `duplicate_of` added, as record-lint's pseudo-role partial does, so chunk 02 merges it through the existing
  path (settled by "consolidation stays the one writer of the fact").
- Chunk 01: the rating rule is decision 2's own sentence ("a concrete failure the change ships is BLOCKING")
  plus `INNER_BLOCKING_SET` from its one home; the inner set alone names no shipped bug, which decision 2 does.
- Chunk 01, from its review (rev-20261223T151513Z-bb31ec3f, BLOCKING): `submit` running consolidation and the
  `native` consolidation trigger move to chunk 02. Consolidation learns of the native partial only there, so a
  chunk-01 `submit` that consolidated would close the round without merging it.
- Chunk 01's first step, the three readings: consolidation merges partials by `(goal, name, files)`, keeping the
  highest severity (`merge_findings`), and stamps a pseudo-role's items with `source` (record-lint), which the
  native partial follows. `verify-resolutions` answers a prior finding by `{review_id, fid}`, and a fid is any
  string (no reader parses the `R-` prefix), so native findings with ids of their own resolve through the same
  path. The host's `/code-review` runs forked and returns only its result text (the wrapper prompt already handles
  its "running in the background" reply), so the wrapper rates from the text, not the review's reasoning.
- Chunk 01: `brief` waits by a bounded number of polls (90 s a call), never a clock read, and returns exit 75
  for "run again", so the wrapper's wait is its own repeated call (settled by the no-daemon norm).
- Chunk 02: the wait runs from the first consolidation that finds every Critic partial in, stamped in the
  native sidecar on the plugin's clock (`native_wait_started`), not from the partials' file times. One clock
  for the start and the deadline: file times against a pinned or skewed clock would wait forever or never.
  It waits only for a run whose `prepare` recorded its tree; a wrapper that never started costs no wait.
- Chunk 02: a native item that is not a duplicate is its own entry under `observations` (`O-n`, `source:
  native`, `native_index`, `rating`), which is how "ids of their own" was read: every reader of an `O-n`
  (verify-resolutions, dispositions) already handles it, and a new id prefix would have needed each taught.
  A duplicate is recorded on the Critic entry it names (`native: [{index, rating}]`), and neither severity
  changes in this chunk: "the higher rating wins" is applied by chunk 04's switch, when ratings gate.
- Chunk 02: a rated list that no longer validates at consolidation is recorded `unrated` with its reason on
  stderr; it never fails the Critic's round (the native review is a second instrument).
- Chunk 02: the Stop backstop closes a waiting round without the list when nothing is in flight (the list is
  not coming), and defers when work is in flight; a deferred gate shows only its first line, so the wait's
  wording lives in `pending_roster_reading`, the restore refusal and `critic-consolidate`'s no-op instead.
  `pending_state` keeps its four values (its docstring says why): `native_wait_reading` sits beside it.
- Chunk 02: `critic-consolidate --without-native` closes a waiting round now, for a fork that saw the native
  agent end without submitting; the dispatch line names it.
- Chunk 02: `coordinator.md`, named under Surfaces, needed no change: it never said consolidation does not
  wait. The sentence that did is the dispatch line `critic-begin` prints (`native_review_line`), changed
  here, and so is `SKILL.md`'s "wait on none". The `--without-native` grants were paid in `SKILL.md` by
  cutting two restatements of its data-plane paragraph, so its ceiling went down, not up.
- Chunk 02: the `review-stats` report schema went to 17, as when a key last joined a fixed key set:
  `native` is a new `consolidated_by` path.
- Chunk 02: NEXT-ACTION speaks from the fact only for a rated list. A round closed without one keeps the
  sidecar's live reading (still running, landed with N findings, not countable), led at the boundary by "was
  not rated into this round"; an inner round's unrated list stays unnamed, as the ruling's "only BLOCKING"
  implies when nothing was rated.

**Level: Medium.** The dispatch, consolidation and SubagentStop paths were read for this plan
(`critic_consolidate.native_review_pairing`, `native_review_prompt`, `native_review_line`, `consolidate`,
`cmd_subagent_stop`, `native_review.record` and `next_action_clause`). Not yet read: how consolidation
merges and dedupes partials across roles today (#1170's fix), how `verify-resolutions` addresses prior
findings by id, and whether the host's `/code-review` skill forks (which decides how much of its own
reasoning the wrapper sees when it rates). Reading those three is chunk 01's first step, and what would
raise this to High.

**Plan review, 2026-12-23.** Read before its first chunk by one Opus reviewer with decision 7's brief
(`.prawduct/research/review-gates-1355/replay-briefs.md`, capped at five questions per decision 8). It asked
four. Three were settled in the plan (the three decisions above that cite it). One, what an inner round shows
of native observations (the design's open question 1), went to the owner, who ruled 2026-12-23: an inner
round prints only native items rated BLOCKING and records the rest on the fact; a boundary round prints the
full rated list. Chunk 02's NEXT-ACTION and the brief follow it.

## Verification Strategy

Chunk 01 is proved by rendering a brief for a real past paired review from this repo and reading it.
Chunk 02 by a real paired review on a scratch branch, in both paths: single-pass (the fork's own consolidate
no-ops and the wrapper's stop consolidates) and the three-reviewer roster. Chunk 03 is a measurement, read
by the owner. Chunk 04 by a real inner round that pairs and gates. Tests run through `testament run`
(`documentation/running-tests.md`): a chunk's inner loop runs the test files it names, and the declared
suite runs once, at the boundary.

## Build Chunks

### Chunk 01: the wrapper's rating brief and the `native` partial

- **Description:** The native wrapper's second step. After `native-review record`, it runs a new
  `native-review brief <review id>`, which waits (bounded) for the Critic's partials, then prints the native
  findings numbered, the Critic's findings with their ids, the inner BLOCKING set (the sentence the
  verify directive already embeds, from its one home) and the partial schema for role `native`. Each native
  item gets exactly one entry: a rating, `blocking` or `observation`, with a one-line reason, and optionally
  `duplicate_of: <role>#<index>` naming the Critic partial item it repeats. The wrapper writes the partial in
  its own worktree and runs a new `native-review submit <review id>` from the session's checkout, which
  validates it and copies it to the session's rendezvous (consolidating from there is chunk 02's).
  First step of the chunk: read how consolidation merges and dedupes partials across roles (#1170), how
  `verify-resolutions` addresses prior findings, and whether the host's `/code-review` forks (what the
  wrapper sees when it rates); record what changes the plan.
- **Deliverables:** `brief` and `submit` in plugin/lib/native_review.py and their `prawduct-hook
  native-review` verbs; the `native` partial schema and its validation in plugin/lib/critic_consolidate.py.
- **Tests:** in `tests/test_native_review_pairing.py`: the brief numbers every native finding and lists every
  Critic partial item by role and index; a text with no countable findings gives a brief that says so and
  asks for an empty partial; validation refuses a missing item, a doubled item, a `duplicate_of` naming no
  Critic partial item, and a rating outside the two; `submit` from the wrapper's worktree refuses, as
  `prepare`'s check does in reverse.
- **Acceptance criteria:** a brief rendered for a real past paired review in this repo names every finding in
  its native text and its Critic fact, and a partial answering it validates.

### Chunk 02: consolidation waits for the rated native partial and records it

- **Description:** When the manifest pairs a native review, consolidation also waits for the `native`
  partial, until the limit (inferred 5 minutes after the last Critic partial), through its own check rather
  than the roster. Whichever lands last consolidates: the Critic's path as today, or the wrapper's `submit`.
  A consolidation reached past the limit with no native partial closes the round and records the list as
  unread; NEXT-ACTION says so and names `native-review show`. A native run still out keeps the critic-active
  marker live only up to the limit; the Stop backstop and `pending_state` say "waiting for the native review
  until HH:MM", never "re-dispatch a missing reviewer". Native items merge into the fact with
  `source: native` and ids of their own; a `duplicate_of` item merges into the Critic finding it names,
  keeping the higher rating. In this chunk every native item gates as an observation whatever its rating:
  the switch is chunk 04's.
- **The fact's `native` block answers these queries** (its consumers: chunk 03's calibration, chunk 04's
  cost checkpoint, and #1355's "Measured after it ships"; the PR gate's composition is unchanged and reads
  native BLOCKING findings only as findings on the fact): was this round paired, and was its list read,
  unread at the limit, or refused; how many native items were merged as duplicates, rated BLOCKING, rated
  observation; how long consolidation waited for it; and which findings on the fact came from it.
- **Moved here from chunk 01:** `native-review submit` runs consolidation after it lands the partial, under a
  new `native` entry in `ledger.CONSOLIDATION_TRIGGERS`; the wrapper prompt gains the `brief` step
  (`native_review.brief_command`) and the `submit` step.
- **Surfaces:** plugin/lib/critic_consolidate.py (manifest, wait, merge, `pending_state`, NEXT-ACTION, the
  wrapper prompt), plugin/lib/ledger.py (the trigger), plugin/lib/native_review.py (module docstring: an inner
  list is now put to the builder; `submit` consolidates),
  plugin/bin/prawduct-hook (the Stop backstop's incomplete-review message), plugin/skills/critic/SKILL.md
  and coordinator.md (the dispatch line no longer says consolidation never waits).
- **Tests:** in `tests/test_native_review_pairing.py`: a consolidation with the Critic's partials and no
  native partial, inside the limit, no-ops and says what it waits for; the wrapper's `submit` then
  consolidates; past the limit it consolidates and records the list unread; the Stop backstop names the
  native wait, not a missing reviewer; a native duplicate merges into the named finding with the higher
  rating; a native item rated BLOCKING is recorded as rated BLOCKING and gates as an observation; an unpaired
  review consolidates as today.
- **Acceptance criteria:** a real paired review on a scratch branch, in both the single-pass and the
  three-reviewer path, ends with one fact holding the native block, and no native list beside it unrated.

### Chunk 03: calibrate the rating against #1130's verified sample

- **Type:** doc-only
- **Description:** Run chunk 01's brief and the wrapper's rating instruction over a sample of #1130's paired
  reviews, with Opus raters that see what the wrapper would see, and compare with the blind verdicts in
  `.prawduct/.native-reviews/verdicts-2026-12-22/`: duplicates against the 2,179 same-file pairs judged
  same-defect or not, and BLOCKING ratings against native items verified real and not minor. The script and
  its counts are committed under new `.prawduct/research/native-review-rating/`.
- **Acceptance criteria:** the precision of rated BLOCKING against verified real-and-not-minor, the share of
  those rated BLOCKING, and duplicate agreement, each with an interval, are put to the owner with a
  recommendation; the owner rules whether native BLOCKING may gate.
- **Decisions made mid-build:** duplicate agreement is read over the 118 proposed pairs inside the 120 sampled
  reviews rather than all 2,179 on the sheet: rating every paired review's findings was some 4× the raters'
  work, and the sample's interval (89–98%) already answers the question. The script also reads the
  Critic's own BLOCKING against the same verdicts (`rating.py baseline`), the bar a native BLOCKING is
  weighed against.

### Chunk 04: native BLOCKING gates, and every correctness round pairs

- **Depends on:** chunk 03's ruling. If the owner rules against gating, this chunk ships only the pairing
  change and the record says why.
- **Description:** A native item rated BLOCKING is a BLOCKING finding on the fact, so the coverage gate and
  `verify-resolutions` treat it as they treat the Critic's. `native_review_pairing` pairs every `chunk` and
  `verify-resolutions` review on a development build, replacing the one-in-six sample. The cost per round is
  read from the ledger's `native.review` events and the fact's wait, with `compare.py --transcripts` for
  tokens.
- **Surfaces:** plugin/lib/critic_consolidate.py, plugin/skills/critic/review-cycle.md and goals-1-3.md
  (what a verify pass does with a native finding), `documentation/issues/1355-design.md` (decision 2's
  status), and this scope's change record, which closes #1363.
- **Tests:** a native BLOCKING blocks the coverage gate and a verify pass clears it; every inner review on a
  development build pairs.
- **Acceptance criteria:** a real inner round pairs, its native BLOCKING gates, and the next verify pass
  clears it.
- **Decisions made mid-build:** the owner ruled (2026-12-23) that native BLOCKING gates at both stages. A
  native BLOCKING naming a Critic item already BLOCKING only annotates it; one naming a Critic item rated
  lower is its own BLOCKING finding with `duplicate_of`, so the Critic's rating stays the Critic's. Native
  findings count in `review-stats` beside the Critic's, as record-lint's do; the fact's `native` block and
  `source: native` keep them separable. The cost per round needs no new code: the fact's
  `native.waited_seconds` and the ledger's `native.review` events already carry it.
- **Acceptance evidence:** the criterion's sequence ran through this checkout's own CLI on a scratch
  repo (2026-12-23: an inner `chunk` round paired, its native BLOCKING held the branch `blocked R-1`,
  and a `verify-resolutions` pass took it to `covered`), with only the host's `/code-review` text
  written by hand; `TestAVerifyPassClearsANativeBlocker` runs the same sequence in the suite. A
  real round has not yet produced a native BLOCKING to gate: the cumulative review of this branch
  paired, and its native list missed the round because this session's hooks run the installed
  plugin, whose SubagentStop consolidates without waiting. The first real native BLOCKING on a
  development build is the live half, read at the trial's checkpoint.
- **The boundary review's fix round** (`rev-20261223T172316Z-1fc808cf` and its paired native list):
  `brief` and `submit` count a Critic partial in only when consolidation would take it, and `submit`
  pins each `duplicate_of` to its item (`duplicate_key`), so a rewritten partial cannot move a
  reference; `brief` stops once the review's marker is gone or expired; the brief says how to read
  the code as reviewed, since `record` has moved the wrapper's tree; a verify pass drops native
  observations, as it does the Critic's that judge no named fix; the fact records how the round
  closed (`closed_by`, and `unrated_reason` for a refused list), which `native_phase` reads once
  for every surface; an unrated list says so at both stages.

## Governance Checkpoints

- After chunk 02: the wait and the rating pass are measured on real rounds before calibrating.
- Chunk 03's owner ruling, before chunk 04.
- About two weeks after chunk 04 ships to development builds: the every-round trial's cost per round and
  added wait are put to the owner, who decides whether it stays.
