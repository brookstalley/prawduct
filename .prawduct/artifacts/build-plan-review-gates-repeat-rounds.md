---
artifact: build-plan
version: 2
scope: review-gates-repeat-rounds
branch: feat/1355-repeat-rounds
base: develop
working-branches: []
last_validated: 2026-12-15
governed_by:
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: the plan removes repeat reads and adds no round; chunk 01 adds one git read per dispatch and chunk 05 a rating step, both measured"
      - "proportionality ratchets both ways → conforms: every narrowing emits what it withheld (chunk 01's record, chunk 02's observations), so its yield and its cost are both queryable"
      - "state-file growth is advisory → inapplicable, because no state file's size handling changes"
      - "review rigor is stage-keyed → amendment proposed: owner-ruled 2026-12-15 (decision 3), recorded beneath the clause in chunk 02 with the code it governs; the clause keeps its ratified words"
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: reviewers still write only their partial and marker"
      - "authority fails closed; advice fails soft → conforms: when the read record cannot be derived, the review reads everything, which is today's behaviour"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms"
      - "Prawduct is written in Python and must never be specific to Python → conforms: the rule keys on paths and blob ids, never on a language"
      - "Prawduct guides and reviews; it never implements → conforms"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: which files a review read at which rigor is recorded once, on its fact, and every reader derives from that"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning → conforms: new manifest and fact keys are additive; no schema version moves"
      - "exit codes are the contract → conforms: no exit code changes meaning; a narrowed cumulative still exits as a cumulative"
      - "additive-first evolution → conforms: no flag, key or exit code is repurposed; `cumulative full` keeps its meaning"
partition: "serial — every chunk edits the dispatch path in plugin/lib/critic_consolidate.py, and 02 to 04 each build on the record 01 writes"
---

# Build plan: repeat rounds read only what was not read

Backlog item #1355. Design: `documentation/issues/1355-design.md` (decisions 2, 3, 5 and 6). This plan
builds the half of that design that does not depend on its open questions. The plan review before a
first chunk (decision 7) and the record gate's place at the end are not in it.

## Goals

**Response taken:** Proceed, citing #1355 and its design. The owner ruled the design's decisions on
2026-12-15 and approved this plan's scope the same night (`.prawduct/owner-rulings.md`, "late night"
entry, item 3): "rated native findings, the norm amendment, per-file fix deltas and the base-advance
rule".

**Product:** Review that ends, and decisions that stay made (the design's goal). For the builder in a
governed repo: after the first boundary review, a later review reads only what no boundary review has
read, and asks of a file it has read only whether the change to it ships something broken.

**Architecture:** What must hold:

- **One rule answers both a fix and a moved base.** A file is *read* when a boundary review of this
  bundle rated it at full rigor. On a later review each judgeable file in the bundle is one of three
  things, decided by path and blob id: never read (full read, once), read and changed since the last
  review that rated it (correctness at BLOCKING-only rigor), or read and byte-identical to what a
  review rated (not rated again; context only).
  *Inferred:* blob identity is the test for "the branch's own change is the same" in decision 6. It is
  stricter than the decision's words: a base merge that touches a file the branch also changed makes it
  "changed", and it gets the BLOCKING-only pass.
- **The record is per gate and per pass.** For each file a review rated, its fact records the blob it
  saw and which gate's question it asked (shape, correctness), as the design's `gates_passed` says. A
  BLOCKING-only pass over a fixed file records that blob too, so the next repeat rates the file only if
  it changed again (the design's goal 2: a judgment made once is not made again). A later record gate
  adds a gate name, not a new shape.
- **A bundle's reviews are this branch's.** The record is read from reviews whose head commit is one of
  this branch's commits since the merge-base, as `gates.boundary_frontier` reads them. *Inferred:* a
  rebase therefore forgets what was read and the next review reads everything, which is the safe
  direction; a sibling branch's review of an identical file never counts. Keying by content instead, so
  that a rebase keeps its reads, is the design's open question 6.
- **A review is narrowed, never refused** (#167's D3). `cumulative full` reads everything and records
  that it was asked to.
- **Unreadable means read everything.** Any failure to derive the read record falls back to the whole
  span, with the reason on the dispatch.
- **The PR gate's composition does not change.** A narrowed review's fact composes as a bounded
  repeat's does now.
- **The record leads the behaviour.** Chunk 01 writes what each review read before any review reads
  less, so the classes can be checked against real dispatches first.

Must stay possible: the plan review (decision 7) and the record gate land later without changing the
record chunk 01 writes.

**Constraints:** The stage-keyed norm is amended by a note beneath its clause, in the commit that
carries the code, never by editing the clause (`.claude/rules/learnings/authoring.md`; owner ruling,
decision 3). The reviewer payload files are under token ceilings (`tests/test_reviewer_payload_budget.py`),
so protocol prose is paid for in place. No gate keys on a file or line count (the design's constraint).

**Tradeoffs accepted:**

- A file that was read and has not changed is not read again, at any rigor. Across five repos, 130
  repeats that re-read mostly such files returned 32 correctness BLOCKING, and 2 of the 32 named only
  files that had been read and not changed; the same repeats returned 1 shape BLOCKING. Both counts
  are the price of decision 6, and an earlier diagnosis withdrew this same narrowing over one such miss
  (`.prawduct/artifacts/review-loop-nontermination-diagnosis.md`, fix 7). Revisit if the sampled
  re-read (the design's open question 2) is built and shows more.
- Growth inside a file that was read is rated for BLOCKING correctness only (the design's "What it
  costs"). No backlog item: the same sampled re-read is what would price it.
- A renamed file counts as never read and gets the full read. That costs a read and loses nothing.

**Not settled by the owner, and how this plan treats each** (the design's open questions):

- What a narrowed pass prints (question 1): this plan keeps today's verify-resolutions behaviour,
  where an observation is reported. *Inferred.*
- When shape counts as closed (question 3): *inferred* as the first boundary review with no shape
  BLOCKING. A WARNING left undispositioned does not keep a file unread.
- What reopens shape where `boundary-patterns.md` is unfilled (question 4): this plan reopens on what
  `plugin/lib/risk.py` already resolves (declared risk surfaces, else the derived defaults with the
  registry's paths) and on a changed dependency manifest. *Inferred;* a finding class `shape` from the
  correctness reviewer is the other route and needs no registry. A reopened read asks the shape goals
  of the delta that reopened it and nothing else, as the design says. The trigger is decision 4 as
  ruled, a delta that touches a declared risk surface, and in a repo whose risk surfaces are broad
  (this one declares its skills, its gates module and its hook entry point) every fix to one reopens
  shape on its delta. Whether the trigger should instead be a change to the surface's contract is with
  the owner (the same question).
- The record gate's place (the design's "Record: once, at the end"): not built here. Until it is, a
  read-and-changed file is still asked Goal 4's BLOCKING class, the Records Pass and the framework
  checks at BLOCKING-only rigor, and record-lint grades the whole bundle as it does on a bounded repeat
  today. *Inferred,* on the side that loses nothing: the design moves those findings to a record gate
  this plan does not build.
- What the paired native review reads on a narrowed repeat: only the files the Critic rates, at its
  present level. *Inferred* from the design's "rounds 2+ cover only the delta"; the level "measured
  for small deltas" waits on chunk 04's measurement.
- Which spans are narrowed: a bounded repeat and a base-moved one. A cumulative after a blocked round
  and one on a HEAD already reviewed stay full, because only a review spanning the bundle may clear a
  blocker it supersedes (`plugin/skills/critic/review-cycle.md`, "A repeat cumulative is bounded").

**Decisions made mid-build:** (none yet)

**Level:** Medium. The rule is ruled and measured. What is not yet read closely is how
`begin_review` builds a bounded span's subject, oracle and context sets, which chunk 01 extends. The
cheapest step that raises it: read that block and its tests in `tests/test_bounded_cumulative.py`
before chunk 01's first edit, and run the plan review this plan's own ruling calls for.

**Plan review, 2026-12-15.** This plan was read before its first chunk by the reviewer the design's
decision 7 describes (one pass, Opus at high effort, the brief in
`.prawduct/research/review-gates-1355/replay-briefs.md`). It asked seven questions. Five were answered
by the design and are folded in above: the record is per gate and per pass, a reopened read is scoped
to its delta, Goal 4 and the records checks stay on fix deltas until a record gate exists, the native
review reads what the Critic rates, and which spans are narrowed. Two are the owner's and are marked
above and are the design's open questions 6 and 4: whether reads are keyed by lineage or by content,
and what fires the risk-surface signal.

## Verification Strategy

Each chunk is proved on real dispatches as well as tests. Chunk 01 is checked by running
`critic-begin` on a branch with a prior boundary review and reading the classes it records against
`git diff`. Chunks 02 to 04 are checked by replaying recorded repeats: for a sample of the repeats
`.prawduct/research/review-gates-1355/derive.py` lists, the new dispatch's classes are compared with
what that repeat read. Tests run through `testament run` (`documentation/running-tests.md`).

## Build Chunks

### Chunk 01: every boundary review records what it read, and a repeat is sorted by it

- **Description:** The persisted record, with no change to what any reviewer reads. A review's fact
  names, per gate, the files it rated and the blob of each. `critic-begin` on a repeat sorts the bundle's
  judgeable files into never read, read and changed, and read and unchanged, writes the three sets on
  the manifest and the fact, and prints the count of each. Questions the record must answer, which
  are its requirements: has a full-rigor read seen this path on this bundle, and at which blob; which
  reviews were narrowed and by how many files in each class; which class a later finding's files fell
  in (the yield query the ratchet norm asks for); and whether another clone, holding only the facts
  that travel as notes, reaches the same answer.
- **Depends on:** none
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decisions 5 and 6),
  `.prawduct/artifacts/api-contract.md` (Critic data plane), `.prawduct/artifacts/architecture.md`
  (The Critic Data Plane)
- **Deliverables:** the read record on review facts and the three-way sort on the manifest, derived
  in one place that the bounded and the base-moved paths both call; `review-stats` reports the class
  counts; the api-contract's manifest and fact keys name the new fields and their absent-case meaning.
  Surfaces: plugin/lib/critic_consolidate.py, plugin/lib/gates.py, plugin/lib/evidence.py,
  plugin/docs/governance-telemetry.md, .prawduct/artifacts/api-contract.md,
  .prawduct/artifacts/boundary-patterns.md.
- **Tests:** unit: the sort over a fixture bundle with each class present, a rename, a base merge that
  touches a read file, and a fact that predates the field (absent means not read, never read at full
  rigor); integration: a repeat dispatch after a base advance records the same classes in a second
  worktree of the clone.
- **Acceptance criteria:** on a branch with a clean boundary review and one later fix commit,
  `critic-begin --mode cumulative` records the fixed file as read and changed, an added file as never
  read, and the rest as read and unchanged, and the reviewer's subject set is what it is today.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 01)`

### Chunk 02: a repeat reads a changed file for BLOCKING correctness and a new file in full

- **Description:** Decision 5 as behaviour, on bounded repeats. Read-and-changed files are rated by
  Goals 1 to 3 at the inner BLOCKING set, with Goal 4's BLOCKING class, the Records Pass and the
  framework checks at BLOCKING-only rigor until a record gate exists; never-read files get all seven
  goals at boundary rigor. The paired native review reads the same files the Critic rates. The
  design and sustainability roles are dispatched only when the repeat holds a never-read file or a
  reopen signal fired. A lesser verdict on a read file is an observation, by the rule
  verify-resolutions already applies. The norm amendment lands here, beneath the stage-keyed clause.
- **Depends on:** Chunk 01
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decisions 3, 4 and 5),
  `.prawduct/artifacts/nonfunctional-requirements.md` (the stage-keyed norm and its Amended notes)
- **Deliverables:** the per-class dispatch (roster, directives, signals line), consolidation's
  demotion of a lesser verdict on a read file, the reopen signals, the dispatch line that says in the
  builder's words which files are read how and that `cumulative full` re-reads everything, and the
  amendment. Surfaces: plugin/lib/critic_consolidate.py, plugin/skills/critic/review-cycle.md,
  plugin/skills/critic/review-protocol.md, plugin/skills/critic/coordinator.md,
  plugin/agents/critic-reviewer.md, .prawduct/artifacts/nonfunctional-requirements.md,
  plugin/templates/nonfunctional-requirements.md, tests/test_reviewer_payload_budget.py.
- **Tests:** unit: roster and directives for each mix of classes; a WARNING filed on a read file is
  demoted and counted, a BLOCKING from the inner set on it stands, and any finding on a never-read file
  stands at its rated severity; a reopen signal brings the shape goals back for the delta that fired
  it, and for nothing else.
  Red-verify each against the behaviour before the change.
- **Acceptance criteria:** a builder who fixes two warnings after a clean boundary review and asks for
  a `cumulative` gets a single-pass review of the two files that can return only BLOCKING, and the PR
  gate reads `satisfied` afterwards; adding a new source file to the same fix brings the full read back
  for that file alone; asking again with nothing changed rates nothing.
- **Critic mode:** final
  <!-- Override: this chunk changes what reviews read and amends a norm, so it gets the full
       review when it lands, not only at the boundary. -->
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 02)`

### Chunk 03: a moved base does not reopen what was read

- **Description:** Decision 6. A repeat whose merge-base moved is sorted by the same three classes
  instead of reading the whole span, on the condition `gates.base_advance_transfer` already sets for a
  whole diff: a suite run has met the merged tree. Without that run the dispatch says so and reads
  the whole span.
- **Depends on:** Chunk 02
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decision 6 and evidence point 7)
- **Deliverables:** the base-moved span narrowed per file, the suite-run condition and its printed
  remedy, and the span reason that says which of the two happened. Surfaces:
  plugin/lib/critic_consolidate.py, plugin/lib/gates.py, plugin/skills/critic/review-cycle.md.
- **Tests:** integration: a branch reviewed, then merged with a base that touches one of its files
  and one unrelated file, sorts into one read-and-changed file and the rest unchanged; the same
  dispatch with stale suite evidence reads the whole span and names the run it needs.
- **Acceptance criteria:** after merging the base into a reviewed branch and running the suite,
  `cumulative` rates only what the merge changed in the branch's own files and anything added since.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 03)`

### Chunk 04: the native review's findings are rated at consolidation

- **Description:** Decision 2. On a build where the native review is paired, its findings are deduped
  against the Critic's and rated by the inner BLOCKING set before the builder sees them: a concrete
  failure the change ships is BLOCKING, anything else an observation. Today consolidation never waits
  for the native review and its list reaches the builder unrated.
- **Depends on:** Chunk 02, and #1130's final blind comparison, which calibrates the rater and is not
  yet run. This chunk does not start until that comparison is recorded on #1130.
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decision 2),
  `.prawduct/research/native-review-paired/compare.py`
- **Deliverables:** the rating step, its place in the consolidation sequence, what the builder is
  shown, and its measured cost per round. Surfaces: plugin/lib/critic_consolidate.py,
  plugin/lib/native_review.py, plugin/skills/critic/review-cycle.md.
- **Tests:** unit: a native finding matching a Critic finding is merged, one naming a shipped failure
  is BLOCKING, the rest are observations; a missing or late native text leaves consolidation as it is.
- **Acceptance criteria:** after a paired boundary review the builder's findings hold no unrated
  native list, and the fact records how many native items were merged, rated BLOCKING and demoted.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 04)`

### Chunk 05: the record, the methodology prose and the boundary

- **Description:** Everything that describes the changed mechanism agrees with it: the methodology
  guides and session digest where they say what a repeat review reads, the change fragment, and the
  design's "Measured after it ships" list turned into the queries that answer it.
- **Depends on:** Chunk 03 (and Chunk 04 if it has landed; otherwise it is recorded under `dropped:`
  with its reason and stays with #1355)
- **Artifacts consumed:** `documentation/issues/1355-design.md` ("Measured after it ships")
- **Deliverables:** a search for the claim "a repeat cumulative reads" across prose, tests, templates
  and registries with every hit corrected or deleted; the fragment's narrative and consumer note; the
  before-and-after queries added to the derive script under .prawduct/research/review-gates-1355.
- **Tests:** the suite's existing prose and budget tests; no new behaviour.
- **Acceptance criteria:** the falsifying search returns nothing; the derive script prints rounds and
  review hours per bundle for facts before and after the change.
- **Type:** cumulative-final
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `docs(review-gates-repeat-rounds): … (Chunk 05)`, then `/prawduct:critic cumulative`
     run and blocking findings resolved

## Early Feedback Milestone

**Milestone chunk:** 01
**What the owner can do:** run `critic-begin` on any branch that has had a boundary review and read,
before any review changes, which files a repeat would read in full, which for BLOCKING only and which
not at all.

## Governance Checkpoints

**Commit & PR cadence:** commit per chunk after its review passes. Chunk 02 takes a `final` because it
amends a norm. The last chunk's `cumulative` makes the branch PR-ready; `/prawduct:pr create` runs when
the owner asks for a PR.

- After chunk 01: read the recorded classes on three real branches before chunk 02 narrows anything.
- After chunk 02: the owner reads the amendment's wording beneath the norm before it merges.
- Before chunk 04: #1130's final comparison is recorded.
