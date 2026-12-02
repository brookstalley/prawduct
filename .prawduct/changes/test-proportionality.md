---
schema: 1
type: feature
scope: test-proportionality
date: 2026-12-02
title: Tests earn their cost, in the norm, the Critic and the templates
---
Owner ruling 2026-12-02 ("test proportionality"; requirements in
`.prawduct/artifacts/test-proportionality-requirements.md`, wave 1). Governed repos ran far more
tests than their changes needed (`tools/measure-test-runs.py`), and nothing in prawduct ever asked
for fewer.

- **The norm.** `building.md` Test Discipline: prove each behaviour once, at the cheapest level
  that observes it; delete, merge, move down or defer a test that costs every run and covers
  nothing new; size each run to what the change can break; declared stages never overlap.
  Removing a test whose every assertion another makes, at its level or a cheaper one, is
  consolidation, and the change record names the survivor. Principles 1 and 11 and the session
  digest's "Tests are contracts" rule carry it in a line each.
- **The baseline buys no suite run.** At session start, `test-status` current is the baseline;
  otherwise nothing runs until a narrow run fails, and that failure is rerun on the merge-base to
  learn whether it predates the work.
- **The derivation.** `tools/measure-test-runs.py` counts a repo's recorded suite runs per branch
  and the verify passes refused for stale evidence.

## Consumer note

Your agent now proves each behaviour once, at the cheapest level that can observe it, runs only
what a change can break while it works, and runs your declared suite once, at the boundary. It no
longer runs the whole suite at session start. Removing a test that another test fully covers
is allowed and recorded as consolidation, naming the test that keeps the assertions.
