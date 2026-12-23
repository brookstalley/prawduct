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
      - "review rigor is stage-keyed → conforms: native items are rated by the inner BLOCKING set in every round, the rigor the 2026-12-15 amendment gives fix deltas"
      - "state-file growth is advisory → inapplicable, because no state file's size handling changes"
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the native wrapper writes only its partial and its text, as the Critic's reviewers write only theirs"
      - "authority fails closed; advice fails soft → conforms, with one recorded limit: a native run that never lands within the limit leaves the round with the Critic's verdict alone (the released builds' gate), and the fact and NEXT-ACTION say its list was not read; it never reads as a clean native run"
      - "local-first, no network, no daemon → conforms: the wait is a no-op consolidation finished by the next stop event, not a process"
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
      - "the fact's new `native` block is a persisted format → conforms: its queries are listed under chunk 02 before its fields"
dropped: []
partition: "serial — 02 and 04 edit consolidation in plugin/lib/critic_consolidate.py, 01's brief is 02's input, and 03 calibrates what 02 wires"
---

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
  as the Critic's reviewers do, and consolidation merges it.
- Released builds are unchanged: they never pair, so nothing here runs there.
- A native list that was not read never reads as a clean native run.

**Inferred: the wait limit is 5 minutes, counted from the last Critic partial landing** (proposed in the ask,
not restated in the ruling). Measured 2026-12-23 across the governed repos' ledgers (721 paired reviews):
the native text lands after the Critic's consolidation by a median 34 s at the boundary (p95 227 s; 3% over
300 s) and 81 s on inner rounds (p95 252 s; 2% over 300 s). The rating step adds to that, and chunk 02
measures it.

**[DECISION: the native wrapper rates its own findings, rather than a separate small adjudicator | no agent
is alive to dispatch one when the native text lands — the coordinator stops after dispatch and a subagent
cannot dispatch another — and a new dispatch hop would add its own start-up to the wait the owner just
accepted; the wrapper is already holding the review text, so the added cost is one short pass on its cached
context. The risk is self-rating leniency, which chunk 03's calibration measures before anything gates on
it | user can veto/override: decision 2 said "small adjudicator"]**

**Constraints.**
- The SubagentStop hook consolidates only for agents matching `(^|:)critic-reviewer$`
  (`plugin/hooks/hooks.json`), and the wrapper is dispatched as a general-purpose Agent today, so its end
  triggers nothing. The wrapper becomes a plugin agent the matcher also names.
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

**Level: Medium.** The dispatch, consolidation and SubagentStop paths were read for this plan
(`critic_consolidate.native_review_pairing`, `native_review_prompt`, `native_review_line`, `consolidate`,
`cmd_subagent_stop`, `native_review.record` and `next_action_clause`). Not yet read: how consolidation
merges and dedupes partials across roles today (#1170's fix), how `verify-resolutions` addresses prior
findings by id, and whether the host's `/code-review` skill forks (which decides how much of its own
reasoning the wrapper sees when it rates). Reading those three is chunk 01's first step, and what would
raise this to High.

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
  item is answered once: `duplicate_of: <Critic finding id>`, or rated `blocking` or `observation` with a
  one-line reason. `validate-partial` accepts the role and refuses an item answered twice or not at all.
- **Deliverables:** `brief` in plugin/lib/native_review.py and its `prawduct-hook native-review brief`
  verb; the `native` partial schema and its validation in plugin/lib/critic_consolidate.py.
- **Tests:** in `tests/test_native_review_pairing.py`: the brief numbers every native finding and lists every
  Critic finding id; a text with no countable findings gives a brief that says so and asks for an empty
  partial; validation refuses a missing item, a doubled item, a `duplicate_of` naming no Critic finding,
  and a rating outside the two.
- **Acceptance criteria:** a brief rendered for a real past paired review in this repo names every finding in
  its native text and its Critic fact, and a partial answering it validates.

### Chunk 02: consolidation waits for the rated native partial and records it

- **Description:** When the manifest pairs a native review, consolidation counts the `native` partial among
  the partials it waits for, until the limit (inferred 5 minutes after the last Critic partial). The wrapper
  becomes a plugin agent (new `plugin/agents/native-reviewer.md`, tools: the two `native-review` verbs, the
  Skill tool, Write and Read) and the SubagentStop matcher names it, so its end consolidates. A
  consolidation reached past the limit with no native partial closes the round and records the list as
  unread; NEXT-ACTION says so and names `native-review show`. Native items merge into the fact with
  `source: native` and ids of their own; a `duplicate_of` item merges into the Critic finding it names. In
  this chunk every native item gates as an observation whatever its rating: the switch is chunk 04's.
- **The fact's `native` block answers these queries** (its consumers: chunk 03's calibration, chunk 04's
  cost checkpoint, #1355's "Measured after it ships", and the PR gate): was this round paired, and was its
  list read, unread at the limit, or refused; how many native items were merged as duplicates, rated
  BLOCKING, rated observation; how long consolidation waited for it; and which findings on the fact came
  from it.
- **Surfaces:** plugin/lib/critic_consolidate.py (manifest, wait, merge, NEXT-ACTION),
  plugin/lib/native_review.py (module docstring: an inner list is now put to the builder), new
  `plugin/agents/native-reviewer.md`, plugin/hooks/hooks.json (matcher), plugin/bin/prawduct-hook
  (`cmd_subagent_stop`'s agent-type check), plugin/skills/critic/coordinator.md and
  plugin/skills/critic/SKILL.md (the dispatch line and the in-flight wait).
- **Tests:** in `tests/test_native_review_pairing.py`: a consolidation with the Critic's partials and no
  native partial, inside the limit, no-ops and says what it waits for; the wrapper's stop then consolidates;
  past the limit it consolidates and records the list unread; a native duplicate merges into the named
  finding; a native item rated BLOCKING is recorded as rated BLOCKING and gates as an observation; an
  unpaired review consolidates as today.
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

## Governance Checkpoints

- After chunk 02: the wait and the rating pass are measured on real rounds before calibrating.
- Chunk 03's owner ruling, before chunk 04.
- About two weeks after chunk 04 ships to development builds: the every-round trial's cost per round and
  added wait are put to the owner, who decides whether it stays.
