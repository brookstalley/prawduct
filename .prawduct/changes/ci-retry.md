---
schema: 1
type: chore
scope: ci-retry
date: 2026-12-07
title: CI runs the tests the pool cannot beside it, and testament retries a failure once and reports the flake
closes: [brookstalley/prawduct#1319]
---
### CI runs the local-only tests beside the pool (Chunk 1)

`.github/workflows/tests.yml`'s `pytest` job waited for the `pool` job, because when the pool did
not run the suite it ran all of it. It is now two jobs. `pytest-local` (`needs: plan`) runs the tests
`.testament.toml` selects out (`requires_history`, `requires_local_cache`) as soon as `plan` allows,
beside the pool: what it runs never depended on the pool. `pytest-fallback` (`needs: [plan, pool]`)
runs the pool's share on GitHub's runner only when the pool did not run it (no key, an outage, a
refusal, a `pool` job that died), and is skipped when it did. The two shares are each other's
complement, read from the manifest's one `-m`. `tools/ci-suite.py`'s `tests` stage became `local`
and `fallback`. No branch protection or ruleset names a required check on `develop` or `main`, so the
rename breaks no requirement.

### testament retries a failure once, and every reader shows the flake (Chunk 2)

`.testament.toml` sets `[retry] failed = 1`: a failed test runs once more, alone, on another runner.
One that fails again is red and fixed as a defect; one that passes is a flake, and the run passes with
`verdict_reason` `passed_flaky`. CI's `pool` job lists each flake under "Passed only on retry" in its
summary, with the first failure's line, and as a warning on the run's page, on a green run and a red
one alike; runners stay unnamed there, as for failing tests, and `testament history '<id>'` names
them. Measured on testament 0.95.0 with a real retried flake: the JUnit report (`--junit-xml`) marks
it with `<flakyFailure>` and a test red on both attempts with `<failure>` beside `<rerunFailure>`,
the Surefire shapes the recorder already reads, so `test-evidence record` keeps testament's flakes as
`flaky` entries with no change; a test now pins testament's shape. The prose that said a failed test
is never rerun now says what is true: one retry, by testament, reported as a flake, and never a rerun
to clear a red.

## Consumer note
none: this repository's own CI workflow.
