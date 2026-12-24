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
      - "review wall-clock is a P0 constraint → conforms: the plan removes repeat reads and adds no round; chunk 01 adds one tree diff per earlier review at dispatch and chunk 04 a rating step, both measured"
      - "proportionality ratchets both ways → conforms: every narrowing records what it withheld (chunk 01's sort on the fact, chunk 02's demoted observations), so its yield and its cost are both queryable"
      - "state-file growth is advisory → inapplicable, because no state file's size handling changes"
      - "review rigor is stage-keyed → amendment proposed: owner-ruled 2026-12-15 (decision 3), recorded beneath the clause in chunk 02 with the code it governs; the clause keeps its ratified words"
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: reviewers still write only their partial and marker"
      - "authority fails closed; advice fails soft → conforms: when the read record cannot be derived the review reads everything, and a fact carrying a key an older plugin does not know yields no coverage edge there"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms"
      - "Prawduct is written in Python and must never be specific to Python → conforms: the rule keys on paths and git's own tree comparison, never on a language"
      - "Prawduct guides and reviews; it never implements → conforms"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: which files a review rated at which rigor is recorded once, on its fact; the inner BLOCKING set keeps its one sentence, which both the verify directive and the new one embed"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning → conforms: new manifest and fact keys are additive; no schema version moves"
      - "exit codes are the contract → conforms: no exit code changes meaning; a narrowed cumulative still exits as a cumulative"
      - "additive-first evolution → conforms: no flag, key or exit code is repurposed; `cumulative full` keeps its meaning and `files_reviewed` keeps meaning rated by this review"
dropped:
  - 04: "waits on #1130's final blind comparison, which calibrates the rater and was not recorded on #1130 when chunk 03 closed (2026-12-15); it stays with #1355"
partition: "serial — every chunk edits the dispatch path in plugin/lib/critic_consolidate.py, and 02 to 04 each build on the record 01 writes"
lifecycle: completed
archived: 2026-12-24
released_in: v3.14.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: repeat rounds read only what was not read

Backlog item #1355. Design: `documentation/issues/1355-design.md` (decisions 2 to 6 and 8 to 10). This
plan builds the half of that design that does not depend on its open questions. The plan review
before a first chunk (decision 7) is its own backlog item, #1358, and the record gate's place at the
end is not in this plan.

## Goals

**Response taken:** Proceed, citing #1355 and its design. The owner ruled the design's decisions on
2026-12-15, approved this plan's scope the same night, and ruled its last open forks after the replay
(`.prawduct/owner-rulings.md`, entries "late night" item 3 and "after the replay").

**Product:** Review that ends, and decisions that stay made (the design's goal). For the builder in a
governed repo: after a branch's first boundary review, a later one reads only what no boundary review
has read, and asks of a file it has read only whether the change to it ships something broken.

**Architecture:** What must hold:

- **Three classes, one sort.** On a repeat `cumulative`, each judgeable file of the bundle is one of:
  *never read* (no boundary review on this branch rated it on every goal; it gets the full read,
  once), *changed* (it was read, and its bytes differ from the last review on this branch that rated
  it; correctness at BLOCKING-only rigor), or *unchanged* (read, and byte-identical to what a review
  rated; not rated again, handed to the reviewer as context). One function decides it, and the
  bounded and moved-base paths both call it.
- **Bytes are compared by git, per tree.** "Unchanged since rated" means the path is absent from
  git's diff of the rating review's head tree against HEAD's tree, and from the diff of the
  bundle base it was rated against to the current merge-base (both ends of the change; see chunk
  03's decisions). Nothing is normalised and no blob
  id is stored on a fact: the review's `head_tree` and the path already determine it. A tree git no
  longer holds makes its files never read. A renamed file is a new path, so it is never read.
- **The record is per pass, and only boundary reviews write it.** A `cumulative`'s fact names the
  files it rated on every goal and the files it rated at BLOCKING-only rigor. A BLOCKING-only pass
  over a fixed file is therefore a rating of those bytes, and a later repeat rates the file only if it
  changed again (the design's goal 2). A `verify-resolutions` pass does not feed the record: decision
  5 keys on what the bundle's boundary reviews read, and a verify pass is an inner-stage review.
- **Reads are remembered by the branch's history** (owner ruling, decision 10). The record is read
  from review facts whose head commit is one of this branch's commits since the merge-base, the set
  `gates.boundary_frontier` already reads. A rebase forgets what was read and the next review reads
  everything. A sibling branch's review never counts. The whole-diff transfer in
  `coverage.diagnose_base_advance_transfer` keeps selecting by content and is not changed.
- **A fact written before this plan records nothing as read.** *Inferred:* the keys are absent on
  older facts, and absent means not read, so each live branch gets one full read after this ships.
  Deriving reads from an older fact's mode and `files_reviewed` would save that read and would trust a
  field shape this plan did not write.
- **`files_reviewed` keeps its meaning: rated by this review.** Coverage needs more than that on a
  moved base, so chunk 03 adds a second, separate key for files vouched by an earlier review.
- **A review is narrowed, never refused** (#167's D3). `cumulative full` reads everything and records
  that it was asked to.
- **Unreadable means read everything.** Any failure to derive the sort falls back to today's span,
  with the reason on the dispatch.
- **The record leads the behaviour.** Chunk 01 writes the record and the sort and changes no review,
  so the classes can be checked on real dispatches before chunk 02 narrows anything.

Must stay possible: the plan review (decision 7) and the record gate land later without changing the
keys chunk 01 writes.

**Constraints:**

- The stage-keyed norm is amended by a note beneath its clause, in the commit that carries the code,
  never by editing the clause (`.claude/rules/learnings/authoring.md`; owner ruling, decision 3).
- The reviewer payload files are under token ceilings (`tests/test_reviewer_payload_budget.py`), so
  protocol prose is paid for in place.
- No gate keys on a file or line count (the design's constraint).
- This branch changes the code that reviews it. Guarded commands are run from this worktree's own
  plugin (`python3 plugin/bin/prawduct-hook …`), and the branch's boundary review is dispatched as
  `cumulative full`, so the narrowing under review does not narrow its own review.

**Tradeoffs accepted:**

- A file that was read and has not changed is not read again, at any rigor. Across five repos, 130
  repeats that re-read mostly such files returned 32 correctness BLOCKING, and 2 of the 32 named only
  files that had been read and not changed; the same repeats returned 1 shape BLOCKING. Both counts
  are the price of decision 6, and an earlier diagnosis withdrew this same narrowing over one such miss
  (`.prawduct/artifacts/review-loop-nontermination-diagnosis.md`, fix 7). Revisit if the sampled
  re-read (the design's open question 2) is built and shows more.
- Growth inside a file that was read is rated for BLOCKING correctness only (the design's "What it
  costs"). No backlog item: the same sampled re-read is what would price it.
- A renamed file gets a full read it may not have needed. That costs a read and loses nothing.
- On a moved base, a file the base merge changed under the branch counts as changed and gets the
  BLOCKING-only pass, where the whole-diff transfer would have denied outright.

**Ruled by the owner after the plan review** (2026-12-15, "after the replay"):

- Reads are keyed by the branch's history, not by content (decision 10).
- A delta that touches a declared risk surface reopens the shape goals for that delta, and a reopened
  read can return only BLOCKING (decisions 4 and 9).

**Not settled by the owner, and how this plan treats each** (the design's open questions):

- What a narrowed pass prints (question 1): this plan keeps today's verify-resolutions behaviour,
  where a demoted item is an observation in the report and on the record. *Inferred.*
- When shape counts as closed (question 3): *inferred* as rated on every goal by a boundary review. A
  shape BLOCKING from that review is a blocker like any other and is cleared the usual way; a WARNING
  left undispositioned does not keep a file unread.
- What reopens shape where `boundary-patterns.md` is unfilled (question 4): this plan reopens on what
  `plugin/lib/risk.py` already resolves and on a changed dependency manifest, and builds no reader of
  the contract registry. *Inferred;* a finding class `shape` from the correctness reviewer is the
  other route and needs no registry.
- The record gate's place (the design's "Record: once, at the end"): not built here. Until it is, a
  changed file is still asked Goal 4's BLOCKING class, the Records Pass and the framework checks at
  BLOCKING-only rigor, and record-lint grades the whole bundle as it does on a bounded repeat today.
  *Inferred,* on the side that loses nothing.
- Which spans are narrowed: a bounded repeat (chunk 02) and a base-moved one (chunk 03). A cumulative
  after a blocked round stays full, because only a review spanning the bundle may clear a blocker it
  supersedes (`plugin/skills/critic/review-cycle.md`, "A repeat cumulative is bounded"). A cumulative
  asked for on a HEAD already reviewed also stays full: nothing has changed, so every file would sort
  as unchanged, and answering "nothing to review" is the refusal #167 rules out. *Inferred;* it leaves
  one way to buy a whole re-read by habit, and the dispatch says so before it runs.
- What the paired native review reads: it takes a commit range and cannot take a file list. On a
  bounded repeat its range is already the delta. On a base-moved repeat narrowed by chunk 03 its only
  range is the whole bundle, so it is not paired there and the fact says so. *Inferred.*

**Decisions made mid-build:**

- Chunk 01: "unchanged" means byte-identical to ANY rating of the file on this branch, at any rigor,
  not only the newest; those bytes were rated either way, and a file changed and changed back needs
  no special case.
- Chunk 01: a branch with no boundary review on its history answers `first` and records no
  `read_sort`; that is not "every file never read", which is the answer when reviews exist and record
  nothing (facts written before the keys).
- Chunk 01: the sort runs on every branch cumulative, the `full` override and a HEAD already reviewed
  included, so the record is the same whatever the span.
- Chunk 01: `read_full`/`read_blocking` on a manifest below the boundary stage is refused at
  validation, so only a boundary review can write them.
- For chunk 02, from chunk 01's review (observations, gating nothing): a rated file the branch later
  deleted sorts as `changed`, so decide what a BLOCKING-only pass over a deleted path asks; and
  `read_sort` re-reads the merge-base and lineage that `boundary_frontier` just read in the same
  dispatch, which chunk 02 can share when it touches that path. Also open for chunk 02: right after
  this ships a bounded repeat's frontier is an older fact without the keys, so every bundle file sorts
  as never read while the bounded subject is only the delta; the Goals' "each live branch gets one
  full read" says never-read files outside the delta join the subject.
- Chunk 02: never-read files outside a bounded delta join the subject by sending the repeat to the
  full span (`span_reason: never-read`), not by adding them to a bounded subject: the reviewer then
  sees each file's whole change, the native review's range still matches the subject, and the
  next repeat is bounded and narrowed again. In steady state no file is outside the delta and
  never read, so this fires once per live branch.
- Chunk 02: BLOCKING-only is every judgeable subject file the sort does not call never read. That
  includes a file the delta brought back to bytes already rated, and one the bundle no longer holds
  (deleted, or back at the base): what such a change can still break is a test or a requirement it
  took with it, which the inner BLOCKING set asks. A non-judgeable subject file keeps the full read.
- Chunk 02: a reopen signal is per file. A BLOCKING-only file reopens when it is itself on a
  declared risk surface or a dependency manifest (`compliance.is_dependency_file`, now public, so
  the canary and the review share one list). An unparseable `risk_surfaces:` reopens every one.
  Consolidation demotes a reopened file's findings below BLOCKING like any other: decision 9.
- Chunk 02: a finding's file with a line reference (`src/x.py:42`) names that file for the
  demotion; a finding naming no file stands at its rating.
- Chunk 02: `dispatch_directives` is now written on the manifest for a three-reviewer roster as
  well as on a reviewer model. A narrowed repeat whose never-read files buy the coordinator would
  otherwise hand its reviewers no rule: they read the manifest, never the fork's printed output.
- Chunk 02: not done, the inherited observation that `read_sort` and `boundary_frontier` each read
  the merge-base and the lineage. It costs two git calls per cumulative dispatch (not measured),
  and sharing it would widen both functions' signatures; chunk 03 touches the same path and can
  take it if the carried span reads them a third time.
- Chunk 02: the session digest's "the boundary review runs everything and is never skipped" became
  "boundary reviews run everything once per file, never skipped", in this chunk rather than chunk
  05, because the narrowing made the old sentence false (a correction is not deferred).
- For chunk 05, from chunk 02's review (rev-20261215T192108Z-01998480, observations only): the
  sentences still saying the boundary rates as written are `review-protocol.md`'s and
  `review-cycle.md`'s "the table(s) stand as written" at `boundary`, and `review-cycle.md`'s "only
  `verify-resolutions` reviews a delta the framework asked for"; the governance anchor written into
  products (`plugin/lib/migrate_plugin.py`) carries the digest's old stage-keyed sentence, and
  `/prawduct:doctor` treats that sentence as load-bearing, so changing it marks every product's
  anchor stale (decide that with the anchor's version, not as a prose edit). `findings_narrowed` and
  `files_shape_reopened` have no reader yet: chunk 05's before-and-after queries are it. Fixed after
  the review, riding chunk 03's: the directive's two readings of "BLOCKING" (Goals 1-3 by the inner
  set; Goal 4, the Records Pass and the framework checks by what they rate BLOCKING), a demotion
  count inflated by promote-then-demote, and the amendment's missing ruling citations.

- Chunk 03: the clean-path condition asks the newest boundary review on this branch's history,
  from its own bundle base to its head (`boundary_frontier` now returns it as `last_review` on a
  `base-moved` answer, so no third read of the merge-base and lineage). Older reviews are covered
  by induction: each was full, bounded from a clean path, or carried under this same condition.
- Chunk 03: a base-moved repeat is carried only when it would rate something and narrow
  something (`carries_anything`): with every judgeable file unchanged the subject would rate
  nothing, so it reads the whole span, as a HEAD already reviewed does. A carried repeat with no
  unchanged file still narrows its changed files to BLOCKING-only.
- Chunk 03: carried files leave `judged` too, so they buy no roster and are not counted in the
  signals line's judgeable files; the native review's skip is recorded by `span_reason: carried`
  and a note, not a new key, because nothing would read one.
- Chunk 03, from its review (rev-20261215T194930Z-2ada09ad, BLOCKING): "unchanged" compared only
  HEAD's bytes with the rated head, so after a base merge resolved to the branch's side a file kept
  its rated bytes while its change against the new base reverted the base's edit, unread, and was
  carried. `read_sort` now also requires the file's base side to match the bundle base the rating
  was taken against; a base side git cannot read vouches for nothing. The Goals' "bytes are
  compared by git, per tree" bullet named one end and is corrected above. On a bounded span the
  base has not moved, so nothing changes there.
- Chunk 03: the narrowed dispatch line said "never read" of a non-judgeable subject file, which
  the read record does not track; it now says "never read … or not judgeable" (bounded spans too).
- Chunk 05: the product anchor's boundary clause is corrected (owner ruling 2026-12-15, "yes fix
  governance language") and made load-bearing (`anchor_repair.BOUNDARY_PROBE`, "once per file"). Archiving the
  v3.8.0-v3.12.x text alone would grade it `stale` while naming nothing it lacks, which falsifies
  doctor's definition of `stale`; with the probe, the detail names the clause.
- Chunk 05: the derive script's before/after split keys on `read_full` on a cumulative fact, not a
  date, and an escape is a `fix(<scope>)` commit after a bundle's last review (a heuristic: only
  plan-scoped bundles count). Positive-controlled on a synthetic store before trusting its zeros.

**Level:** High for chunks 01 and 02, Medium for 03 and 04. The dispatch path was read before this
plan was written: how `begin_review` picks a cumulative's span, what `gates.boundary_frontier`
requires, how `coverage_algebra.review_edges` decides a fact is a coverage edge, and where the
BLOCKING-only rule lives today (a reviewer directive, `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`, with no
consolidation step behind it). Chunk 03 changes edge validity, which is soundness-critical; the owner
ruled its mechanism acceptable, and its tests are what would raise it. Chunk 04 waits on a measurement
that does not exist yet.

**Plan review, 2026-12-15.** This plan was read before its first chunk by the reviewer the design's
decision 7 describes (one pass, Opus at high effort, the brief in
`.prawduct/research/review-gates-1355/replay-briefs.md`). It asked seven questions. Five were answered
from the design and are folded in above. Two went to the owner and were ruled the same night: reads by
history, and a reopened read that returns only BLOCKING.

## Verification Strategy

Each chunk is proved on real dispatches as well as tests. Chunk 01 is checked by running
`critic-begin` on a scratch branch that has a boundary review recorded by this branch's code, and
reading the sort it records against `git diff`. Chunks 02 and 03 are checked the same way with a fix
commit, a new file and a base merge. Tests run through `testament run`
(`documentation/running-tests.md`); a chunk's inner-loop run is the test files its section names, and
the declared suite runs once, at the boundary.

Every chunk review is `chunk` mode, the inferred one. No chunk asks for a `final`: a mid-plan review
at boundary rigor is what this design removes, and the plan review was this plan's early look.

## Build Chunks

### Chunk 01: every boundary review records what it rated, and a repeat is sorted by it

- **Description:** The persisted record and the sort, with no change to what any reviewer reads.
  Two additive keys on a review fact and its manifest: `read_full` (the judgeable subject files this
  review rated on every goal at boundary rigor) and `read_blocking` (those it rated at BLOCKING-only
  rigor). In this chunk a `cumulative` writes its whole subject as `read_full` and nothing as
  `read_blocking`, which is what it does today. One new function beside
  `gates.boundary_frontier`, reading the same store and the same branch lineage, answers for the
  bundle at HEAD: which files are never read, changed, unchanged. `begin_review` calls it on every
  repeat cumulative, writes the answer on the manifest and the fact as `read_sort`
  (`{never_read, changed, unchanged}`), and prints the three counts on the dispatch. The questions the
  record must answer, which are its requirements: has a boundary review on this branch rated this
  path on every goal; at which tree was it last rated at any rigor; which reviews were narrowed and by
  how many files in each class; which class a later finding's files fell in (the yield query the
  ratchet norm asks for); and does another worktree of the clone reach the same answer.
- **Depends on:** none
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decisions 5, 6 and 10),
  `.prawduct/artifacts/api-contract.md` (Critic data plane), `.prawduct/artifacts/architecture.md`
  (The Critic Data Plane), `plugin/skills/critic/review-cycle.md` (the dispatch manifest and the
  evidence model)
- **Deliverables:** the two fact keys and the sort; `validate_manifest` accepts the new keys and
  refuses malformed ones; the sort's rules as the Goals state them (lineage only, boundary stage only,
  a release batch review never counts, absent keys mean not read, an unreadable tree means never
  read, any failure means no sort and today's dispatch); `review-stats` reports the class counts; the
  api-contract and review-cycle name the keys and their absent case. Surfaces:
  plugin/lib/critic_consolidate.py, plugin/lib/gates.py, plugin/lib/telemetry.py,
  plugin/docs/governance-telemetry.md, plugin/skills/critic/review-cycle.md,
  .prawduct/artifacts/api-contract.md.
- **Tests:** in `tests/test_bounded_cumulative.py` and `tests/test_review_stats.py`: the sort over a
  fixture branch holding each class, a rename, a file changed and changed back (unchanged), a
  BLOCKING-only pass followed by no change (unchanged) and by a change (changed), a fact without the
  keys (never read), a sibling branch's review of the same bytes (never read), a release batch review
  (never read), and an unreadable store (no sort, dispatch as today). Red-verify the sibling and the
  absent-key cases: each must fail against a sort that ignores lineage or trusts `files_reviewed`.
- **Acceptance criteria:** on a branch with a boundary review recorded by this code and one later
  fix commit that also adds a file, `critic-begin --mode cumulative` records the fixed file as
  changed, the added file as never read and the rest as unchanged; the reviewer's subject, oracle and
  context sets and the roster are what they are on `develop` for the same branch.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 01)`

### Chunk 02: a bounded repeat reads a changed file for BLOCKING only and a new file in full

- **Description:** Decision 5 as behaviour, on the bounded span. A bounded repeat's subject is still
  the delta since the last boundary review, so its coverage edge is unchanged; what changes is the
  rigor per file. The manifest gains `files_blocking_only` (the subject files sorted as changed) and
  `files_shape_reopened` (those of them a reopen signal fired on). Never-read files get all seven
  goals at boundary rigor. A changed file is rated on Goals 1 to 3 by the inner BLOCKING set, with
  Goal 4's BLOCKING class, the Records Pass and the framework checks at BLOCKING-only rigor. The
  shape goals (5, 6, 7) are not asked of it unless a reopen signal fired, and then only of its delta
  and only for BLOCKING. The reopen signals: the delta touches a declared risk surface
  (`risk.paths_touch_risk_surface`), or it changes a dependency manifest. The fact records never-read
  subject files as `read_full` and changed ones as `read_blocking`.
- **Depends on:** Chunk 01
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decisions 3, 4, 5 and 9),
  `.prawduct/artifacts/nonfunctional-requirements.md` (the stage-keyed norm and its Amended notes),
  `plugin/skills/critic/review-protocol.md`
- **Deliverables:**
  1. *The directive.* A directive for a narrowed cumulative, rendered by `dispatch_directives` when
     `files_blocking_only` is not empty, naming the files and the rule. The inner BLOCKING set's
     sentence gets one home that this directive and `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE` both embed.
  2. *The roster.* The escalators in `_derive_roster` count only never-read files, so with none the
     review is a single pass. A reopened file adds the shape goals to whichever reviewer holds them,
     for its delta and for BLOCKING only; it does not by itself buy the three-reviewer roster.
  3. *The enforcement.* Consolidation demotes a finding rated below BLOCKING whose files are all in
     `files_blocking_only` to an observation, and counts it on the fact. A BLOCKING finding stands on
     any file. A finding on a never-read file stands at its rated severity. A directive alone is the
     weakest form of this rule, which is why consolidation carries it.
  4. *The dispatch line,* in the builder's words: which files are read in full, which for BLOCKING
     only, which are not rated, and that `cumulative full` re-reads everything.
  5. *The amendment,* beneath the stage-keyed clause, with the evidence and the ruling it cites.
  6. *Every sentence this falsifies.* The promise that a boundary review re-reads a fix delta at full
     severity is made in the verify directive's own text, in the comments around it and around
     `demote_note_findings`, and in the protocol's account of a bounded repeat. Find it by the claim,
     not by these sites, and correct each where it stands.

  Surfaces: plugin/lib/critic_consolidate.py, plugin/skills/critic/review-cycle.md,
  plugin/skills/critic/review-protocol.md, plugin/skills/critic/coordinator.md,
  plugin/agents/critic-reviewer.md, .prawduct/artifacts/nonfunctional-requirements.md,
  tests/test_reviewer_payload_budget.py.
- **Tests:** in `tests/test_bounded_cumulative.py` and `tests/test_severity_bounded_rules.py`: roster
  and directives for each mix of classes; a WARNING filed on a changed file is demoted and counted; a
  BLOCKING on it stands; a WARNING on a never-read file stands; a finding naming one changed and one
  never-read file stands; a risk-surface delta puts the file in `files_shape_reopened` and a shape
  WARNING on it is still demoted; a dependency-manifest delta does the same; the two directives embed
  one sentence for the set. Red-verify the demotion and the roster tests against `develop`'s behaviour.
- **Acceptance criteria:** a builder who fixes two warnings after a clean boundary review and asks
  for a `cumulative` gets a single-pass review of the two files that can return only BLOCKING, and the
  PR gate reads `satisfied` afterwards; adding a new source file to the same fix brings the full read
  back for that file alone.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 02)`

### Chunk 03: a moved base does not reopen what was read

- **Description:** Decision 6. Today a repeat whose merge-base moved reads the whole bundle, because
  the delta since the last boundary review would carry the base's own changes. With this chunk the
  span stays whole (new merge-base to HEAD, so the base's files never enter it) and the sort decides
  the subject: never-read and changed files are rated as chunk 02 rates them, and unchanged files are
  carried. A carried file is listed on the manifest and the fact under a new key, `files_carried`,
  and rides to the reviewer as context. `coverage_algebra.review_edges` accepts a fact as an edge
  when every judgeable changed file is in `files_reviewed` or `files_carried`. A plugin that predates
  the key sees no edge and asks for more review, which is the safe direction.
  The claim a carried file makes is the one the whole-diff transfer makes, per file: these exact
  bytes were rated by a boundary review on this branch, and a suite run has met the merged tree.
  Three conditions, all at dispatch, and failing any one reads the whole span as today with the
  reason printed:
  1. a suite run vouches for HEAD's tree (`gates.suite_vouches_for_tree`);
  2. no blocker the gate still counts is open at an earlier boundary review of this branch. A bounded
     repeat already requires a clean path (`gates.boundary_frontier`); here the new fact spans the
     bundle alone, so without this condition it would route around a blocker on a file it carried and
     did not re-read;
  3. the sort could be derived.
- **Depends on:** Chunk 02
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decision 6 and evidence point 7),
  `.prawduct/artifacts/api-contract.md` (Critic data plane), the docstring of
  `coverage.diagnose_base_advance_transfer` in `plugin/lib/coverage.py` (its soundness boundary is
  this chunk's too)
- **Deliverables:** the carried span in `begin_review`, with a span reason that tells a carried
  base-moved repeat from a full one; `files_carried` on manifest and fact, validated; the edge rule;
  the printed remedy when the suite run is missing (run the suite on this tree, then ask again); the
  native review not paired on a carried repeat, recorded; `review-stats` counts carried repeats.
  Surfaces: plugin/lib/critic_consolidate.py, plugin/lib/gates.py, plugin/lib/coverage_algebra.py,
  plugin/skills/critic/review-cycle.md, .prawduct/artifacts/api-contract.md.
- **Tests:** in `tests/test_coverage_algebra.py` and `tests/test_bounded_cumulative.py`: a fact with
  `files_carried` covering the rest of its interval is an edge, and the same fact with one judgeable
  file in neither list is not; a branch reviewed, then merged with a base that changes one branch file
  and one unrelated file, sorts into one changed file and the rest carried, and the PR gate reads
  `satisfied` after a clean pass; the same dispatch with no suite run for the merged tree reads the
  whole span and names the run; the same dispatch with an open blocker from the earlier review reads
  the whole span; after a rebase everything is never read. Red-verify the blocker case: it must fail
  against an implementation that carries without checking the path.
- **Acceptance criteria:** after merging the base into a reviewed branch and running the suite, a
  `cumulative` rates only the branch files the merge changed and anything added since, and the gate
  that reads the result agrees it covers the branch.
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
  yet run. This chunk does not start until that comparison is recorded on #1130. If it is still owed
  when chunk 03 closes, this chunk is recorded under `dropped:` with that reason, stays with #1355,
  and the plan goes to its last chunk.
- **Artifacts consumed:** `documentation/issues/1355-design.md` (decision 2),
  `.prawduct/research/native-review-paired/compare.py`
- **Deliverables:** the rating step, its place in the consolidation sequence, what the builder is
  shown, and its measured cost per round. Surfaces: plugin/lib/critic_consolidate.py,
  plugin/lib/native_review.py, plugin/skills/critic/review-cycle.md.
- **Tests:** in `tests/test_native_review_pairing.py`: a native finding matching a Critic finding is
  merged, one naming a shipped failure is BLOCKING, the rest are observations; a missing or late
  native text leaves consolidation as it is.
- **Acceptance criteria:** after a paired boundary review the builder's findings hold no unrated
  native list, and the fact records how many native items were merged, rated BLOCKING and demoted.
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. `/prawduct:critic` run and blocking findings resolved
  3. Committed as `feat(review-gates-repeat-rounds): … (Chunk 04)`

### Chunk 05: the record, the methodology prose and the boundary

- **Description:** Everything that describes the changed mechanism agrees with it: the methodology
  guides and the session digest where they say what a repeat review reads or that the boundary review
  runs everything, the change fragment rewritten to what shipped, and the design's "Measured after it
  ships" list turned into the queries that answer it.
- **Depends on:** Chunk 03, and Chunk 04 if it was built
- **Artifacts consumed:** `documentation/issues/1355-design.md` ("Measured after it ships")
- **Deliverables:** a search for the claims "a repeat cumulative reads the delta at full rigor" and
  "the boundary review re-reads" across prose, tests, templates and registries, in more than those
  words, with every hit corrected or deleted; the fragment's narrative and consumer note, which says
  that each live branch gets one full read after upgrading and that an older plugin reading a newer
  store asks for more review; the before-and-after queries added to the derive script under
  .prawduct/research/review-gates-1355.
- **Tests:** the suite's existing prose and budget tests; no new behaviour.
- **Acceptance criteria:** the falsifying search returns nothing; the derive script prints rounds and
  review hours per bundle for facts before and after the change.
- **Type:** cumulative-final
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `docs(review-gates-repeat-rounds): … (Chunk 05)`, then `/prawduct:critic cumulative
     full` run and blocking findings resolved. `full`, because the narrowing is the code under review.

## Early Feedback Milestone

**Milestone chunk:** 01
**What the owner can do:** run `critic-begin` on a branch that has had a boundary review under this
code and read, before any review changes, which files a repeat would read in full, which for BLOCKING
only and which not at all.

## Governance Checkpoints

**Commit & PR cadence:** commit per chunk after its review passes. The last chunk's `cumulative full`
makes the branch PR-ready; `/prawduct:pr create` runs when the owner asks for a PR.

**Who builds:** an Opus agent, one chunk at a time and in order, in the worktree this branch is
checked out in (owner instruction, 2026-12-15). The partition is serial, so there is one builder.

- After chunk 01: read the recorded sort on a real branch before chunk 02 narrows anything.
- After chunk 02: the owner reads the amendment's wording beneath the norm before it merges.
- Chunk 03 changes which facts count as a coverage edge (the `files_carried` rule and its three
  conditions). The owner ruled the mechanism acceptable on 2026-12-15 (`.prawduct/owner-rulings.md`,
  "after the plan was rewritten"), so nothing holds it.
- Before chunk 04: #1130's final comparison is recorded.
