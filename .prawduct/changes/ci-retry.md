---
schema: 1
type: feature
scope: ci-retry
date: 2026-12-07
title: A flaky test gets a backlog item of its own; testament retries a failure once and every reader names the flake; CI runs the pool's left-out tests beside it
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

### A flaky test nobody has filed is surfaced, so it gets one backlog item (Chunk 3)

Owner ruling 2026-12-07 ("flakes and tier 2"): "backlog issue per test". A new session-start
advisory, `unfiled-flaky-tests` (`plugin/lib/flaky_test_probes.py`), names each test seen flaky that
is still in the tree and that no open backlog item names, and its action files one item per test
through `/prawduct:backlog`, titled `Flaky test: <id>`. The hook files nothing itself. It reads local
files only: the recorder's flakes (the saved record, narrowed runs' facts, and each command run's
retried tests, over the per-test results' retention), and, where the repo runs on testament,
testament's flakiest list, which `test-evidence record` now refreshes after a run that went to
testament (`testament tests flakiest --json`, per declared suite). One test seen by both is one key
(the recorder's `classname::name`); an item naming either that or the pytest node id counts as filed,
so a test is never filed twice however often it flips, and its item closes when its fix ships. A
test whose file is gone, or no longer holds it, is skipped; one whose file cannot be known is kept.
Repeat failures need nothing new: they stay red and are fixed as defects, as `building.md`'s test
discipline, the `flaky_policy` key and the backlog and PR skills now say.

## Consumer note
A test that passes only on a retry now raises a session-start advisory until it has a backlog item
of its own: say go and one item per flaky test is filed, titled `Flaky test: <id>`. Where your tests
run on testament, `test-evidence record` also keeps testament's list of flaky tests for it.
