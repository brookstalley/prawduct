---
artifact: requirements
scope: test-proportionality
drawn: 2026-12-02
status: requirements — owner rulings of 2026-12-02 taken; wave 1 planned
---

# Test proportionality: governed repos test far more than their changes need

## The complaint

The owner, 2026-12-02, verbatim in `.prawduct/owner-rulings.md` ("test proportionality"): governed
products run huge suites after small changes, build staged regimes whose stages overlap so the same
tests run several times in a row, do not use testament's cache, and the Critic only ever asks for
more tests — never for removing a duplicate, merging two, or deferring one to a later stage. Named
examples: discodon, testament (`../testrouter`) and prawduct itself. The fix must reach every
consumer, already-onboarded repos as well as new ones.

## What the evidence says

### Whole-suite runs, measured

`tools/measure-test-runs.py . ../testrouter ../discodon --since 2026-11-01` reads each repo's
evidence store. Measured 2026-12-02, one month:

| repo | suite runs | branches | runs per branch (median / max) | median run | refusals that asked for a run |
|---|---|---|---|---|---|
| prawduct | 271 | 68 | 3 / 16 | 2.4 min (mean 11) | 5 |
| testament | 477 | 243 | 2 / 10 | 26 min (mean 41) | 43 |
| discodon | 500 | 206 | 2 / 18 | 3.2 min | 20 |

testament's durations come from JUnit reports of a pool run and may be summed test time, not wall
time; read its sum (≈329 h) as an upper bound. Runs from disposable worktrees or with no branch
are left out, as the gates leave them out. "Refusals that asked for a run" are
`verify-resolutions` dispatches refused on stale evidence: each one is a whole-suite run a gate
demanded in the middle of a review cycle.

### Consumer regimes, surveyed

A read-only survey of 15 governed repos (2026-12-02). Leads from a subagent; the two quoted below
were re-read at source:

- **Nested stage ladders.** discodon's `CLAUDE.md` "Staged gates" table: Stage 4 is "Lint + Stage 3
  + heavy + vitest", Stage 5 is "Stage 4 + production image build + third_party", and "Stages 4 and
  5 are both required before pushing" — Stage 3's selection runs three times. 3tears chains five
  test scripts before a PR.
- **Every slow suite at every boundary.** testament's `test_commands` is one `testament run`, which
  runs `perf`, `perf-host`, `docker`, `browser` and `swift-mac` — all declared uncacheable — on every
  recorded run.
- **"Tests pass" read as "the whole suite".** Per-chunk "the whole suite passes" lines in arrt,
  swordfishing, cordyceps and discodon plans, several contradicting the repo's own
  `Inner-loop verification` row. The plan template's Done-when says "Acceptance criteria met and
  tests pass".
- **No inner-loop row** in bankmachine (×3), cordyceps, bzzt and arrt-player; agents fall back to
  the full `test_command`.
- **Cache bypassed or unavailable.** bzzt's script skips testament's cache whenever arguments are
  passed; hearsay's `db` suite (≈4,500 s test time per run) is uncacheable as a whole; bankmachine,
  fabulous, scriob2 and puzzles-py314 do not run on testament.
- **No one proposes removal.** No plan, learning or janitor output in any surveyed repo merges
  tests or defers one to a later stage.

## Why prawduct produces this

Each cause was confirmed at the named surface.

1. **The Critic's test checks point one way.** `review-protocol.md` and `goals-1-3.md` Goal 1:
   untested behaviour → BLOCKING; a test deleted without documented reason → BLOCKING; poor
   quality → WARNING. Nothing rates a duplicate, a test at a costlier level than it needs, a test in
   a stage that runs more often than it needs, or a new suite-wide cost. So reviewers ask for tests
   and never for fewer.
2. **The specification floor asks for every level.** `templates/test-specifications.md` makes
   "unit + integration + at least one E2E per core flow" the floor; `building.md` says "Test at the
   right level — unit, integration, end-to-end" without saying a behaviour is proven at *one* level.
3. **The plan template's "tests pass"** is read as the suite. `building.md`'s verification ceiling
   already says otherwise; the template every plan copies does not.
4. **prawduct has no concept of a stage.** One declared suite, one aggregate record, commands run in
   sequence (#1278). Repos that need stages invent ladders outside prawduct, where nothing sees
   their overlap.
5. **Gates demand reruns.** A `verify-resolutions` dispatch over stale evidence is refused (exit 7)
   until a whole-suite record lands. #1277 lets a narrow run clear it when the fix was to the
   failing tests; any other fix still buys a full run, and the PR then needs another.
6. **Session start can buy a full run.** `building.md` "Establish a clean baseline": "else one run
   of the declared suite".
7. **Nothing measures test cost.** Review cost has `review-stats` and a P0 NFR; test cost has no
   signal, no advisory, no trend. The janitor's efficiency sweep is testament-only, on request, and
   about cacheability and speed rather than redundancy.

## Owner rulings (2026-12-02)

1. The Critic rates test cost: **WARNING at the boundary review, observation inside a chunk.**
2. Stages are a mechanism prawduct ships, **never a requirement**. Detecting when a ladder is
   appropriate is prawduct's job ("a 500k LOC project has 50k tests and no ladder, that's a flag
   we should fix"); the owner's "keep it this way" ends the flag. Where stages exist, they must not
   overlap.
3. Rerun economics (#1096, #1278) are part of this work.

## Requirements

Each requirement names how it reaches repos. A template reaches only new repos; the session digest,
the Critic protocol and the gates reach every repo at its next session; doctor and the janitor reach
what each repo has already written down.

### Wave 1 — the norm, the Critic, the templates (guidance; reaches everyone next session)

- **R1. Tests earn their cost.** A behaviour is proven once, at the cheapest level that can observe
  it; a higher level tests only what a lower one cannot (wiring, a seam, a real dependency). A run
  is sized to what the change can break. Removing a test whose every assertion another test makes,
  at the same or a cheaper level, is consolidation, not weakening: the change record names the
  surviving test. Carriers: `docs/principles.md` (Principles 1 and 11), `methodology/building.md`
  "Test Discipline", `methodology/session-digest.md`'s standing rule.
  *Reach:* digest → every repo. *Accept:* each carrier states the rule; a test reads the digest and
  building.md for it.
- **R2. The Critic rates test economy.** A check in Goal 1, both carriers (`review-protocol.md`,
  `goals-1-3.md`), titled `test-economy:` so its yield is countable (NFR "Proportionality ratchets
  both ways"). In tests the diff adds or changes, and in fixtures and configuration they share: an
  assertion an existing test already makes at the same or a cheaper level; a test at a costlier
  level than its subject needs; a test placed in a stage that runs more often than its subject
  needs, where stages are declared; a new suite-wide cost (a session- or process-wide fixture, a
  collection-time scan, a sleep, a subprocess where a call would do). Remedy: delete, merge, move
  down a level, or defer to a later stage. **WARNING at the boundary, observation inside.** The
  deletion rule is restated so a consolidation that names the surviving test is documented.
  *Reach:* the protocol ships with the plugin → every repo. *Accept:* the yield-token test lists
  `test-economy`; a guard reads both carriers.
- **R3. Templates stop asking for every level.** `templates/test-specifications.md`: the floor is
  one proof per behaviour at the cheapest level, plus at least one end-to-end proof per core flow
  *of the wiring*, not re-asserting what unit tests hold; a test above unit says what the lower level
  could not observe. `templates/build-plan.md`: Done-when names the chunk's inner-loop run, not
  "tests pass".
  *Reach:* new repos and new plans.
- **R4. Session start runs nothing it does not need.** The baseline is `test-status` current, else
  nothing until the first narrow run fails; then that failure is checked against the merge-base to
  learn whether it predates the work. *Reach:* building.md → every repo.

### Wave 2 — evidence that composes (code)

- **R5. One record per declared command** (#1278). Each declared command is recorded and
  tree-stamped on its own; commands can run concurrently; one can be re-recorded alone; the PR gate
  is satisfied when every command it reads has a current record.
- **R6. A run ledger that composes** (#1096). Every run is kept with per-test ids, outcomes and
  durations, and the suite state per tree is composed from them by #1096's rules, flaky guard
  included. The ledger is a persisted format: its design lists the consumer queries first (R8's
  overlap, R9's cost signal, the Critic's economy check reading durations, the gates).
- **R7. A fix round does not buy a whole-suite run.** `verify-resolutions` accepts a narrow run on
  the current tree covering the tests the fix touched (extending #1277 beyond fixes to the failing
  tests). The whole suite stays owed once, at the PR. This matches the inner/boundary severity norm
  (NFR "Review rigor is stage-keyed").
  *Accept for wave 2:* `tools/measure-test-runs.py` shows stale-evidence refusals near zero on a
  repo that ran under it, and runs per branch falling.

### Wave 3 — stages and the detectors (mechanism, opt-in; flags, never forces)

- **R8. Declared stages.** A `test_commands` entry may carry a stage: `boundary` (the default; every
  PR), `release` (the release process reads it), or `scheduled` (recorded when it runs, gated by
  nothing). A repo with one command and no stage behaves exactly as today. **Stages partition**: a
  test selected by two stages is a defect, detected from the ledger's per-test ids on one tree, so
  the check is runner-neutral.
- **R9. Ladder detection, advice only.** An advisory fires when a single-stage repo's boundary run
  is large and costly — recorded duration, test count, and the share of boundary time spent in tests
  that cannot be cached by declaration (perf budgets, real Docker, live third parties) — and names
  the candidates for a later stage. The owner's recorded "keep it as it is"
  (a `project-preferences.md` row) ends it. *Inferred:* the thresholds start as defaults stated in
  the advisory and settable per repo; the owner's example (500k LOC, 50k tests) is the scale it must
  catch, not the threshold.
- **R10. Doctor and the janitor reach existing regimes.** Doctor detects a ladder whose stages nest,
  per-chunk whole-suite Done-when lines in live plans, and a missing inner-loop row, and proposes
  the fix for the owner to confirm (it writes only `.prawduct/` state; a ladder in `CLAUDE.md` or a
  script is the janitor's). The janitor's test-efficiency brief gains duplication, merging,
  deferral and ladder flattening, and is offered to repos not on testament for those parts.
- **R11. A test-cost signal.** From the ledger: runs per merged branch, boundary duration trend,
  share served from cache, stage overlap. It feeds R9's advisory and the janitor's offer; it is the
  yield that tells whether this program worked.

### Wave 4 — dogfood

- **R12.** Run the extended sweep on prawduct, testament and discodon, each in its own session and
  repo, with a before/after table from `tools/measure-test-runs.py` and the runner's own report.

## Constraints and norms reconciled

- *Goals and verification bind; prescribed method is advice* → conforms: stages and ladders are
  offered and detected, never required (ruling 2).
- *Authority fails closed; advice fails soft* → conforms: R9 and R11 are advice; R5–R7 change gate
  inputs and fail closed (a ledger that cannot be composed is stale, never green).
- *Never specific to Python* → conforms: overlap and cost are read from recorded per-test ids and
  durations, from any runner's report; testament-specific reads (cacheability) stay where they are.
- *Proportionality ratchets both ways* (NFR) → R2 names its yield token; R11 measures the program.
- *Tests Are Contracts* stays a bright line: removal is allowed only where another test keeps every
  assertion, and the record names it.

## Not in scope

- Requiring any repo to adopt stages (ruling 2).
- Editing consumer repos from here: wave 4 runs in each repo's own session.
- Changing testament. Findings for it are written up and filed there.

## Open questions

- R9's default thresholds — settle in wave 3 against the measured corpus, not before.
- Whether R2's check needs per-test durations (wave 2) to rate "costlier level" well, or reads code
  alone. Wave 1 ships it on code reading; wave 2 decides whether the reviewer gets durations.
