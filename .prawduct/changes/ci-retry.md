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

## Consumer note
none: this repository's own CI workflow.
