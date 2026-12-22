---
artifact: build-plan
version: 2
scope: stage-line
branch: feat/stage-line-1309
base: develop
working-branches: []
last_validated: 2026-12-04
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review mechanism changes"
      - "authority fails closed; advice fails soft → conforms: the stage reader feeds no gate, and the measurement is advice that never blocks or fails a Stop (R9)"
      - "local-first, no network, no daemon → conforms: a text line and local records only"
      - "the plugin writes nothing into a governed repo but its own state → conforms: the turn anchor is `.prawduct/` state and the records go to the evidence store; the `Stage line` row is the product's own file, written by its owner"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → conforms"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the grammar's prose home stays session-hygiene.md and its code home standing_block.py; stats definitions stay in docs/governance-telemetry.md"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning; persisted data independently schema-versioned → conforms: the new evidence record carries the store's schema version. Versioning the close grammar itself is #1311, out of scope"
      - "exit codes are the contract → inapplicable because no subcommand's exit semantics change"
      - "additive-first evolution → conforms: a new reader function, a new stats key and a new preference row; no existing key, flag or reader result is repurposed (R3)"
partition: serial — chunk 02 reads chunk 01's reader and switch, and both touch the Stop/briefing seam
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the build-cycle stage in each turn's close (#1309)

## Goals

**Level:** Medium-High. The shape and the rulings are settled. What would raise the level is
chunk 02's "this turn" anchor holding up against blocked-turn continuations and worktrees, and the
first chunk's own turns giving a real specimen (this repo turns the switch on in chunk 01).

**Response taken:** proceed citing the requirements, `documentation/issues/1309-requirements.md`,
ratified by the owner in two rulings dated 2026-12-04 (`.prawduct/owner-rulings.md`) and refined with
the Draupnir session.

**Product.** Draupnir draws each session's stage on a ring from the turn text aidc delivers. prawduct
supplies the first five stages as a visible `Stage:` line directly above the close, in repos that
switch it on. The model writes the stage. The Stop hook measures whether the model's word matches
what it can observe and blocks nothing, so the owner can later decide whether a check is needed.

**Architecture.**
- The stage line is found only through the close the existing reader finds. That is what makes it
  robust against quotes, examples and earlier drafts (R2), and it leaves every existing reader of the
  close unchanged (R3).
- One switch read in one place (`core.read_preference_row`).
- With the switch off, no session's context gets any instruction.

**Constraints and tradeoffs accepted.**
- The stage rests on the model's word until R11's evidence says otherwise (owner ruling).
- Observation has gaps. Tests run outside the recorder look like "stated, not observed", which is why
  disagreement is recorded by direction (R9) rather than as one rate.

**Inferred (mine, for the owner's veto):**
- The sample is complete at **100** turns with a stage line per plugin `major.minor` (Q2). That is
  enough to tell a rare disagreement (about 5%) from a common one (about 25%), and it bounds the store
  at roughly 100 small facts per version.
- The briefing carries the instruction, not the digest, because the digest reaches every repo,
  switched on or not.

**Decisions made mid-build:**
- 2026-12-04. Chunk 01 is not reviewed on its own. Review inferred a `cumulative` over the whole
  branch and asked whether it covers chunk 02. One `cumulative --chunks 01,02` after chunk 02
  certifies both in a single run. Settled by the owner's standing rule that review wall clock is
  the top priority (minimise review runs).
- 2026-12-04. The turn anchor is a file of its own, `.turn-anchor.json`. No existing session file
  is rewritten at each turn end: `.session-activity.json` is a transcript-read cache keyed per
  transcript, and `.session-start`'s mtime is the session's identity. The session boundary writes
  the first anchor, so the first turn is measured from session start as R8 says. Settled by R8,
  after review rev-20261204T192344Z found the first turn unmeasured.
- 2026-12-04. Building is THE judgeable predicate (`coverage_algebra.is_judgeable_path`), per R8's
  "judgeable files". Planning is `.prawduct/artifacts/` plus `.md` named for requirements or
  design, because this repo keeps requirements in `documentation/issues/`. Settled by R8's sources
  and the same review.
- 2026-12-04. The sample counts compared turns (agree plus disagree), with a cap of 300 records
  of any kind, so turns lacking the line can't fill it. Settled by R11: rates over too few
  compared turns don't answer the owner's question.

## Build Chunks

### Chunk 01: the stage line, its reader and its switch

- **Deliverables:**
  - `plugin/lib/standing_block.py`: the stage vocabulary and a reader returning a stage set,
    `none`, absent or malformed (R1, R2, R4), and finding the line only through the close `_read`
    finds.
  - `plugin/methodology/session-hygiene.md`: the stage line's shape, position, vocabulary and switch,
    and how a re-close after a blocked turn keeps it above the close. This is the spec Draupnir
    parses against.
  - The switch (R5):
    - the `Stage line` row in `plugin/templates/project-preferences.md`
    - a reader beside the other preference readers
    - `on` in this repo's `.prawduct/artifacts/project-preferences.md` (R7)
  - `plugin/lib/briefing.py`: the briefing carries the instruction only when the switch is on (R6),
    on startup, `/clear` and the brief-only continuations.
  - `.prawduct/changes/stage-line.md`: a change fragment with a consumer note.
- **Tests:**
  - reader cases:
    - stage set
    - `none`
    - absent
    - malformed (unknown value; `none` with a stage)
    - decoration
    - out-of-order input coming back in cycle order
    - a stage line in a code fence or blockquote, or above an earlier draft close, never read
    - with and without an asks block
  - existing close readers unchanged on texts carrying a stage line (R3)
  - the prose and constants pin (the existing pattern for close labels), extended to the stage
    vocabulary
  - the briefing with the switch on, off and absent
- **Done when:**
  1. The changed files' tests pass, and so do the digest and prose-budget guards.
  2. The chunk is committed, its subject ending `(Chunk 01)`.
  3. `/prawduct:critic` has run and its blocking findings are resolved.
  4. A turn in this repo has shown the line in place (a real specimen), and Draupnir has been told
     where the spec lives.

### Chunk 02: measure the self-report, non-blocking

- **Deliverables:**
  - "This turn" (R8). A per-worktree turn anchor the Stop hook writes at each Stop: time, HEAD and a
    digest of judgeable working-tree state. A new `.prawduct/` dotfile goes into this repo's
    `.gitignore` and the managed `.gitignore` section the plugin reconciles in product repos (find
    that list by query: the entries beside `.session-activity.json`). Alternatively, the anchor
    rides an existing per-session file; record which and why.
  - Observed stages (R8): critic, testing, building and planning from the sources R8 names. It never
    infers understanding or none.
  - `plugin/bin/prawduct-hook` `cmd_stop`: with the switch on and a close present, compare the stated
    and observed sets and record the result through the existing `_record_stop_observation` path
    (R9). The record holds the stated set or its absent or malformed state, the observed set, and
    the two difference sets, all as machine-shaped values only (no turn text). It never blocks, and
    a failure is a NOTE.
  - The bound (R10): stop recording once the version bucket holds the sample.
  - `plugin/lib/stats.py` and `docs/governance-telemetry.md`: the stage-agreement numbers (R11), per
    version, defined in the doc that is their one home.
  - The owner notice (R11): an advisory, through the existing advisory store, raised once when a
    version's sample completes. It carries the rates and says this is the evidence for the check
    decision.
- **Tests:**
  - each observed stage from its source
  - stated vs observed recorded by direction
  - absent and malformed recorded
  - no record with the switch off
  - the bound stops recording
  - a recording failure leaves the Stop's exit and other gates unchanged
  - stats aggregates
  - the advisory fires once at the sample
  - a blocked-turn continuation doesn't double-record a turn
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests pass, plus the declared suite at the boundary.
  2. The chunk is committed, its subject ending `(Chunk 02)`.
  3. `/prawduct:critic cumulative` has run and its blocking findings are resolved.
  4. Reflection is written.
