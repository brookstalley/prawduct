# Issues #1244 and #1276 — test caching for products that opt in: Requirements

`status: draft · stage: requirements · area: methodology (test-evidence, critic, building) · added:
2026-12-02 · source: owner rulings of 2026-12-02 (`.prawduct/owner-rulings.md`) · issues:
https://github.com/brookstalley/prawduct/issues/1244, https://github.com/brookstalley/prawduct/issues/1276`

Rewritten from the #1244 draft of 2026-11-27, which was parked on a cloud session's branch. That
draft's base-comparison design is replaced by the 2026-12-02 ruling: the switch turns on only at
zero undeclared causes, so the check needs no base list and no #1096 ledger.

Related: #1243 (closed: the patterns, the static detector, the janitor sweep), #1096 (the run
ledger; no longer a gate), wave A (`.prawduct/artifacts/build-plan-test-caching-wave-a.md`: the
advisory points to the janitor, which offers the test-efficiency sweep).

## What exists today (read on `develop` at `414d56ec` and testament 0.85.0, not recalled)

- **The static detector** (`plugin/lib/determinism_lint.py`) reports five shapes a change
  introduces, in Python, through record-lint (`record_lint.SEVERITY`). At the inner stage
  everything but `INNER_BLOCKING` becomes an observation (`critic_consolidate.record_lint_partial`).
- **The advisory** (`plugin/lib/testament_cache_probes.py`) reads testament's per-suite snapshot,
  `<state>/client/cacheability/<project>.<suite>.json`. Its `row.causes` is capped: prawduct's own
  snapshot of 2026-12-01 holds 20 causes and `more_causes: 244`. It carries no per-test notes.
- **Per-test cache notes exist only in `testament run --json`'s stdout**: `report.items[].cache`,
  with `why` (`uncacheable` among others), `reason` (the kind, or `declared`), `at` (the site),
  `via` (the scope) and sometimes `what`. testament's JUnit writer carries none, and its per-worktree
  `client/last/` file holds only failed ids.
- **The run record** (`evidence.append_test_run`, built in `prawduct-hook`'s `cmd_test_evidence`)
  holds `tree`, counts, `source`, `head`, `degraded`, `failed_tests`. It takes any additive field.
  The recorder parses JUnit test cases (`_junit_case_id`) and reads nothing of testament's.
- **Preferences** are read by one parser, `core.read_preference_row`. Doctor offers a preference
  and writes it on the owner's yes (`skills/doctor/SKILL.md`, the delegation policy flow).

## Problem

Agents keep writing tests the runner can't cache for no reason the test needs. Each product then
runs the same cleanup: testament's own `main` suite had 227 undeclared uncacheable tests on
2026-12-02 (#1276). Nothing tells the agent while it writes the test, and nothing stops a new cause at the
merge. The advisory reports what exists, not what a change added.

## Goals

- G1. A product that opts in stays at zero undeclared uncacheable causes: the agent fixes or
  declares each one while writing tests, and the merge boundary blocks one that slips through.
- G2. A product that doesn't opt in sees nothing new: no line, no check, no added read.
- G3. Runner-neutral. testament is one producer of a primitive any runner can emit.
- G4. One vocabulary: a measured cause and a static finding for the same site are one finding.
- G5. Measured: before/after cacheable share and closure breadth on two governed products.

## Non-goals

- Any testament-side change. What this needs from testament is written up for its repo.
- Comparing against a base run, and a ratchet or baseline. Tolerance is zero (ruling on #1244).
- Product cleanups, which the janitor's sweep does (wave A).

## Requirements

**The switch**

- R1. A `project-preferences.md` row, `Test caching`: `on` or `off`, unset reading `off`, read
  through `core.read_preference_row`. Every requirement below applies only when it reads `on`.
- R2. Doctor and onboard offer it only where `.testament.toml` exists, and turn it on only when the
  newest whole-suite run recorded here shows zero undeclared causes. With causes outstanding they
  say how many and name the janitor's sweep instead (ruling 2026-12-02, departing from #1276's
  "onboard turns it on where `.testament.toml` exists").
- R3. Off is silent. With the row unset or `off`, no new code path reads a file or prints a line.
  A test pins it on a fixture product that has a `.testament.toml` and the row unset.
  Carve-out (owner ruling 2026-12-09, #1341): the share of a run the runner's cache served prints
  on the recorded line whatever the row says. It reports what a run did and blocks nothing; R3
  still governs the uncacheable-cause verdict, the briefing line and the merge check.

**Recording**

- R4. The primitive: per test, an undeclared uncacheable cause as `kind`, `site`, `scope`. It
  travels in the JUnit report the recorder already parses, as an optional per-testcase property
  defined in `docs/test-report-contract.md`, so any runner can emit it, with a suite-level marker
  that the run was judged, so zero causes and no data stay distinct. testament is asked to write it
  (brookstalley/testament#1174). Until it does, the recorder may capture `testament run --json`'s
  stdout when the declared command is testament's, as a stopgap only. Declared causes are not
  carried: declaring is the runner's waiver.
- R5. The record stores the list on the `test-run` fact as an additive, optional field: absent
  means the report carried no cache data; an empty list means zero causes. The two must stay
  distinguishable.
- R6. Tokens are sanitised by the rules `testament_cache_probes` applies, through one shared
  function. Free text (`why`, `what`) is never stored.
- R7. A narrowed run's list never stands for the suite. A run that fell back to the local machine
  has no cache data and is recorded as unchecked, never as zero.

**Checking**

- R8. At the merge boundary, every undeclared cause on the run that met the reviewed tree is a
  blocking finding; at mid-build reviews it is an observation (ruling on #1244). It rides
  record-lint's stage narrowing, not a second mechanism.
- R9. No base comparison. A cause present at head is reported whether or not the base had it:
  an opted-in project started at zero, so an undeclared cause at head is the work's own unless the
  base drifted, and a cause the base already carries is fixed under "no pre-existing exception".
  The finding says it may predate the change. The owner's #1244 ruling names causes "the diff
  introduced"; the same day's design ruling (no base list, with the drift trade-off stated) is what
  lets this check read head alone.
- R10. No run, or a run with no cache data: the review says "could not check" and why, as an
  observation. It is never a pass and never a blocker, at any stage, because a pool outage would
  otherwise block every merge; the PR body says the check did not run.
- R11. One finding per site: where the static detector reports the same site, the review shows one
  finding naming both sources.
- R12. The review reads recorded facts only; it runs nothing (the Critic's no-execution contract).

**Authoring**

- R13. When the switch is on, the session briefing carries one line saying so: read each run's
  cache notes for tests you wrote or changed, and fix or declare every undeclared cause. Nothing
  is added to the session digest, which every governed repo reads.
- R14. The building guide gains the step in one place, pointing to `docs/test-determinism.md` for
  the fix patterns and to the runner's own guide for declaring (testament#1013), so prawduct
  stays runner-neutral. A process-scope cause is fixed at the site it names, not on the test it
  shows on.
- R16. Confirmed by the owner (2026-12-02). When the switch is turned on, prawduct offers a default section for
  the product's testing strategy document (several governed products keep a `docs/testing.md`,
  each written from scratch): the cacheable-tests step of R14 and where the runner's own agent
  block goes. The agent adds it on the owner's yes, since prawduct writes nothing into a product
  but its own state; the default lives in `plugin/templates/`. A product without the switch is
  offered nothing (G2). Whether a fuller default testing document is worth offering to every
  product is a separate question for the owner, not part of this work.

**Measuring**

- R15. On two governed products, record cacheable share and closure breadth before the switch is
  turned on and after a sweep, each figure with the command that re-derives it, in
  `documentation/` beside this file. The janitor's sweep brief measures both.

## Acceptance

- A1. A product with `.testament.toml` and the row unset gets no new line, read or finding (R3).
- A2. Doctor refuses to turn the switch on with causes outstanding and names the sweep.
- A3. A JUnit report carrying the property records the list; one without records the field absent;
  one with zero causes records it empty.
- A4. Fixture: a run with one undeclared cause blocks a `cumulative` review and is an observation
  in a `chunk` review. Seen red with the check disabled.
- A5. A fallback run reads "could not check" as an observation in both a `chunk` and a
  `cumulative` review: never a pass, never a blocker.
- A6. A site both detectors report shows as one finding.
- A7. R15's record exists with its commands.
- A8. If R16 is built: turning the switch on offers the testing-document section, and the offer
  can be declined; a product without the switch is offered nothing.

## Risks

- **testament must emit the property.** Until it does, R4's only producer is the stdout stopgap.
- **Runner noise.** A cause that appears between runs of an unchanged tree reads as one the change
  introduced. Design checks two consecutive runs of an unchanged tree first.
- **Unseen children.** testament can't yet see children started by `multiprocessing`
  (testament#1163), so some tests read as cacheable that aren't.
- **Base drift.** If the integration branch goes above zero, the next PR blocks on a cause it didn't
  add (R9). The advisory names the cause first.

## Owner answers (2026-12-02, `.prawduct/owner-rulings.md`)

- **How the notes reach the recorder:** testament writes the R4 property into its JUnit report,
  filed on testament's tracker. Capturing `testament run --json`'s stdout when the declared command
  is testament's is a stopgap only, if that does not land soon.
- **"Could not check" at the boundary:** an observation, never a blocker (a pool outage would
  otherwise block every merge), and the PR body says the check did not run (R10).
- **The authoring reminder:** the briefing line of R13, shown only when the switch is on.
  Also a default section for the product's testing strategy document (R16), confirmed as narrowed.
