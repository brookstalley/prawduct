---
schema: 1
type: feature
scope: test-proportionality
date: 2026-12-02
title: Tests earn their cost, in the norm, the Critic and the templates
closes: [brookstalley/prawduct#1288]
---
Owner ruling 2026-12-02 ("test proportionality"; requirements in
`.prawduct/artifacts/test-proportionality-requirements.md`, wave 1). Governed repos ran far more
tests than their changes needed (`tools/measure-test-runs.py`), and nothing in prawduct ever asked
for fewer.

- **The norm.** `building.md` Test Discipline: prove each behaviour once, at the cheapest level
  that observes it; delete, merge, move down or defer a test that costs every run and covers
  nothing new; size each run to what the change can break; declared stages never overlap.
  Removing a test whose every assertion another test makes at its level or a cheaper one is
  consolidation, and the change record names that test; every carrier states it in those words. Principles 1 and 11 and the session
  digest's "Tests are contracts" rule name it and point there.
- **The Critic rates test economy.** Goal 1, in both reviewer carriers: an added or changed test,
  or a fixture tests share, that repeats another test's assertion, runs at a costlier level or more
  often than its subject needs, or adds a suite-wide cost is a WARNING whose remedy is delete,
  merge, move down or defer. Inside a chunk review it is an observation. Its findings open with
  `test-economy:`, a registered token, so the check's yield is countable.
- **The templates stop asking for every level.** `templates/test-specifications.md`'s floor proves
  each behaviour once, at the cheapest level that observes it, with one end-to-end test per core
  flow proving its wiring rather than re-asserting lower levels; a test above unit says what the
  lower level could not observe. `templates/build-plan.md`'s Done-when names the chunk's inner-loop
  run, and the last chunk's names the one recorded boundary run.
- **The baseline buys no suite run.** At session start, `test-status` current is the baseline;
  otherwise nothing runs until a narrow run fails, and that failure is rerun on the merge-base to
  learn whether it predates the work.
- **The derivation.** `tools/measure-test-runs.py` counts a repo's recorded suite runs per branch
  and the verify passes refused for stale evidence.

## Consumer note

Your agent now proves each behaviour once, at the cheapest level that can observe it, runs only
what a change can break while it works, and runs your declared suite once, at the boundary. It no
longer runs the whole suite at session start. Removing a test that another test fully covers,
at the same or a cheaper level, is allowed and recorded as consolidation, naming that test. The Critic's
boundary review now warns about a test that repeats another, runs at a costlier level than it
needs, or adds a cost to every run, and recommends deleting, merging, moving or deferring it.
