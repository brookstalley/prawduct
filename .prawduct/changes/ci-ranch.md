---
schema: 1
type: chore
scope: ci-ranch
date: 2026-12-07
title: The suite's CI runs on the owner's self-hosted CI; GitHub Actions keeps only pull requests from forks
---
### CI moves to the owner's self-hosted CI, and GitHub keeps fork pull requests

The owner ruled (2026-12-07) that prawduct's CI runs on the owner's self-hosted CI, which already
runs CI for sibling repositories. It runs the suite on every push to a branch of this repository,
and on a pull request whose merge result is not already its head's tree. Each run posts one
commit status, `tests` (`tests (merge)` for a pull request's merge result, on its head), made of
four steps in containers of their own: `pool` (the only step with
the testament key; it runs no test and installs nothing from a package index), `local`, `fallback`
and `collector`. A pull request from a fork never reaches that CI.

`.github/workflows/tests.yml` now runs only a pull request from a fork: `pytest-local`,
`pytest-fallback` (given no word from a pool, so it runs the pool's share and the two jobs between
them run the whole suite) and `collector`, every job gated to a fork's pull request, with no secret
in any workflow, and no checkout leaves the workflow's token where a test could read it. Its
`plan` and `pool` jobs are gone. So is `tools/ci-suite.py`'s `plan` stage,
which decided whether a GitHub pull request run repeated a GitHub push run: no GitHub push run
exists any more. The CI key row in `project-preferences.md` is amended to name the self-hosted
steps; the rule itself is unchanged. `documentation/running-tests.md` § In CI describes both.

The repository's Actions secret `TESTAMENT_KEY` and the variables `TESTAMENT_COORDINATOR` and
`TESTAMENT_CONSOLE` are unused once this lands; the owner removes them and revokes that key.

## Consumer note

none: this changes where prawduct's own repository runs its CI; a governed product's CI and every
shipped surface are unchanged.
