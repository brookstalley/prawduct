---
artifact: build-plan
version: 2
scope: test-proportionality
branch: feature/test-proportionality
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: test-proportionality-requirements
governed_by:
  - artifact: nonfunctional-requirements
    dispositions:
      - "proportionality ratchets both ways → conforms: the new Critic check carries a yield token (`test-economy:`) registered with the countable ones"
      - "review rigor is stage-keyed → conforms: test-economy is a WARNING at the boundary and an observation inside, so no inner round is bought by it"
      - "review wall-clock is P0 → conforms: one Goal 1 bullet per carrier; the payload budget is paid or the raise declared"
      - "state-file growth is advisory, never a block → inapplicable because no state file changes shape or size"
  - artifact: architecture
    dispositions:
      - "goals and verification bind; prescribed method is advice → conforms: the norm says what a test must earn, not how a repo splits its suite"
      - "every fact has one home → conforms: the rule lives in building.md Test Discipline; Principles 1 and 11 and the digest name it and point there. The one clause the Critic carriers must state for reviewers who may not follow the pointer (an audience the 2026-08-20 carrier exception covers), what counts as consolidation, is stated verbatim in building.md, Principle 1 and both Critic carriers and pinned identical by one test"
      - "authority fails closed; advice fails soft → inapplicable because wave 1 changes no gate"
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review mechanism changes"
      - "local-first, no network, no daemon → conforms: the measure tool reads the local evidence store"
      - "the plugin writes nothing into a governed repo but its own state → conforms: prose and protocol only"
      - "never specific to Python → conforms: the norm names levels and runs, no runner; the Critic check reads any language's tests"
      - "prawduct guides and reviews; it never implements → conforms: it tells the agent what a test must earn; each repo's agent decides what to delete or defer"
partition: serial — three small prose chunks sharing the budget tests (digest wall, reviewer payload, yield tokens); briefing a delegate costs more than each chunk
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: tests earn their cost (wave 1 of test proportionality)

## Goals

**Response taken:** Proceed, on the owner's request and three rulings of 2026-12-02
(`.prawduct/owner-rulings.md`, "test proportionality"). Requirements:
`.prawduct/artifacts/test-proportionality-requirements.md`; this plan builds its wave 1 (R1–R4).

**Product.** Every governed repo, at its next session, is told that a test must earn its cost and
that a run is sized to what a change can break; the Critic rates duplicate, over-levelled and
suite-wide-costly tests; new specs and plans stop asking for every level and for "tests pass".
Later waves (evidence that composes, stages and detectors, dogfood) are separate plans.

**Architecture.** Prose and protocol only. The norm lives in one home (`building.md` "Test
Discipline"); the digest and principles name it and point there. The Critic check is one Goal 1
bullet per carrier, stage-keyed like every other.

**Constraints.** The digest has a hard 10,000-character wall and token budgets; the reviewer payload
has a budget (`tests/test_reviewer_payload_budget.py`); a new Critic check registers its yield token
(`tests/test_control_yield_tokens.py`). Each is paid by a cut in place or a declared raise.
*Tests Are Contracts* stays a bright line: removal only where another test keeps every assertion.

**Tradeoffs accepted.** The Critic check reads code only; whether it needs per-test durations is
wave 2's question.

The session baseline runs nothing until a narrow run fails (R4), because its only job is to say
whether a failure predates the work and the boundary run answers the rest. Inferred when built;
ruled by the owner 2026-12-02 (`.prawduct/owner-rulings.md`, "test proportionality, wave 1").

**Decisions made mid-build:**
- The Critic check cost every reviewer route +132 tokens as first drafted; cut to +67 (one sentence,
  three costs) and paid a little in place by deleting Goal 1's "Tests verify behavior, not
  implementation", which the well-structured bullet repeats. The rest is a declared raise (review
  wall-clock is P0; the yield token is what lets the next ratchet retire it if it never fires).
- From the cumulative review (rev-20261203T001953Z-2615f576): consolidation ("another test makes
  every assertion at its level or a cheaper one") is one clause, verbatim in building.md,
  Principle 1 and both Critic carriers, pinned identical by one test; the Critic check covers shared
  test configuration and asks for its token on observations; the digest's boundary-run line yields
  to a ratified per-chunk `Inner-loop verification` row; the spec floor's integration bullet is
  conditional on a crossing unit tests cannot observe. Final price: +93 per reviewer route.
  The verify pass held the one-home finding open: Principle 11 and the digest still restated the
  rule. Both now name it and point at Test Discipline, which also drops the digest's
  boundary-run clause (building.md's verification ceiling owns it, with the per-chunk opt-in).

**Level:** High for the content (the owner's rulings settle the forks). Medium on R2's wording
yielding findings in practice — raised by the cumulative review and the first boundary reviews in
consumer repos, which the yield token counts.

## Build Chunks

### Chunk 01: the norm, the baseline, and its measurement

- **Description:** R1 and R4. building.md "Test Discipline" gains the rule (one proof per behaviour at
  the cheapest level that observes it; a run sized to what the change can break; consolidation that
  names the surviving test is not weakening) and replaces "Test at the right level — unit,
  integration, end-to-end". The baseline step stops buying a suite run at session start. Principles 1
  and 11 and the digest's standing rule name it and point there. `tools/measure-test-runs.py` is the
  requirements' derivation.
- **Deliverables:** `plugin/methodology/building.md`; `plugin/docs/principles.md`;
  `plugin/methodology/session-digest.md`; new `tools/measure-test-runs.py`;
  new `tests/test_measure_test_runs.py`; a guard reading the digest and building.md for the rule;
  `.prawduct/changes/test-proportionality.md`
- **Tests:** the measure tool counts only suite runs and stale-evidence refusals since a date (red with
  the narrowed filter removed); the guard finds the rule in both carriers.
- **Done when:**
  1. The changed files' tests and the digest/budget guards pass (inner loop)
  2. Committed, subject ending `(Chunk 01)`

### Chunk 02: the Critic rates test economy

- **Description:** R2. One Goal 1 bullet in `review-protocol.md` and `goals-1-3.md`, titled
  `test-economy:`, WARNING at the boundary and an observation inside, with the remedy set (delete,
  merge, move down a level, defer to a later stage); the deletion bullet names consolidation with a
  surviving test as documented. The yield token is registered.
- **Deliverables:** `plugin/skills/critic/review-protocol.md`; `plugin/skills/critic/goals-1-3.md`;
  `plugin/lib/control_checks.py` (the closed token registry); `tests/test_control_checks.py`;
  `tests/test_reviewer_payload_budget.py`; `tests/test_finding_scope_rule.py`; `tests/test_v5_methodology.py`;
  `tests/test_tests_earn_their_cost.py`; `.prawduct/changes/test-proportionality.md`
- **Tests:** both carriers carry the check and its severities (a guard reading both); the yield token is
  listed.
- **Done when:**
  1. The changed files' tests and the payload/yield guards pass (inner loop)
  2. Committed, subject ending `(Chunk 02)`

### Chunk 03: templates stop asking for every level

- **Description:** R3. `templates/test-specifications.md`'s floor becomes one proof per behaviour plus
  an end-to-end proof of each core flow's wiring; a test above unit says what the lower level could
  not observe. `templates/build-plan.md`'s Done-when names the inner-loop run. `methodology/planning.md`'s
  Test Specifications line matches.
- **Deliverables:** `plugin/templates/test-specifications.md`; `plugin/templates/build-plan.md`;
  `plugin/methodology/planning.md`; `tests/test_tests_earn_their_cost.py`;
  `.prawduct/changes/test-proportionality.md`
- **Type:** cumulative-final
- **Done when:**
  1. The declared suite passes once, recorded (`prawduct-hook test-evidence record`) — the boundary run
  2. Committed, subject ending `(Chunk 03)`, then `/prawduct:critic cumulative` and blocking findings resolved
