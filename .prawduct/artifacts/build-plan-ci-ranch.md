---
artifact: build-plan
version: 2
scope: ci-ranch
branch: chore/ci-ranch
base: develop
working-branches: []
last_validated: 2026-12-07
partition: "one builder; the integrator is the main session"
---

# Build plan: CI runs on the owner's self-hosted CI; GitHub Actions keeps fork pull requests

## Goals

**Level:** Small, one chunk. The owner ruled the design (owner rulings 2026-12-07 "prawduct CI on
the ranch, the design" and "#1323's asks, and CI on the ranch"): one check on the owner's
self-hosted CI, in which a full clone sends the suite to testament's pool and the local-only tests
run beside it, plus the collector's node tests; GitHub Actions kept only for fork pull requests,
which the self-hosted CI drops by design; its own testament client key; a nightly census. The
self-hosted side is built in the owner's infrastructure repository, which is not this one.

**Response taken:** proceed citing the rulings.

**This branch is the cutover.** The self-hosted CI runs first in a shadow phase beside today's
`tests.yml`, posting its statuses under prefixed names. This branch merges only after the shadow has shown
the same verdicts on the same commits; the owner merges it.

**Constraints.**
- The CI key rule (`project-preferences.md`, owner-confirmed 2026-11-14) holds in substance: the key
  is held only by a step that runs no test and installs nothing from a package index, and a fork's
  code never reaches it. On the self-hosted CI that step is its own pod; the row is amended to say
  so, with an "Amended" note citing the design ruling.
- No infrastructure detail (host names, addresses, secret names) in this public repository: it says
  "the owner's self-hosted CI".
- Coverage no lower than today: every push to a branch, and a pull request's merge result when it
  is not the head's tree, run the whole suite and the collector on the self-hosted CI; a fork's pull
  request runs both on GitHub.

**Inferred (mine, for the owner's veto):**
- `tests.yml` keeps the two pytest jobs it has (`pytest-local`, `pytest-fallback`) and `collector`,
  each gated to a pull request from a fork, rather than one new `pytest` job: between them the two
  shares are the whole suite, the runner stays the one place that decides what runs where, and the
  diff is a deletion. `pytest-fallback` is given no word, which the runner reads as "the pool did
  not run its share".
- `tools/ci-suite.py`'s `plan` stage is removed with its tests: it existed only to skip a GitHub
  pull request run that repeated a push run, and no GitHub push run exists any more. The
  self-hosted CI decides the same question itself.
- Release tags are not a trigger on the self-hosted CI: a tag names a commit its branch's push
  already ran, and `verify-release.yml` stays on GitHub for tags.

**Decisions made mid-build:**
- `tools/ci-suite.py` keeps its `GITHUB_OUTPUT` and `GITHUB_STEP_SUMMARY` reads: the self-hosted CI
  sets the first to a file it reads back and leaves the second unset (the summary goes to the log),
  so the stages behave identically on both and the shadow phase could run the merged runner as-is.

## Chunks

### Chunk 1: The suite's CI moves to the self-hosted CI, and GitHub keeps fork pull requests

**Acceptance Criteria:**
- `.github/workflows/tests.yml` triggers only on `pull_request`; every job runs only when the head is
  in another repository; no job names a secret or `github.token`; jobs are `pytest-local`,
  `pytest-fallback` and `collector`; no `plan` or `pool` job.
- `tools/ci-suite.py` has stages `pool`, `local`, `fallback`; `plan` and its GitHub API lookup are
  gone; its docstring describes the self-hosted CI's steps and the fork path.
- `tests/preferences/test_ci_workflow_conventions.py` pins the new shape: fork-only gating, no secret
  in any workflow, no `pull_request_target`, the floor in both matrices, the dev extra, no pytest
  flags, and the runner as the only way pytest runs.
- `documentation/running-tests.md` § In CI, `.testament.toml`'s header, `pyproject.toml`'s comments
  and `project-preferences.md` (the "CI (test)" paragraph and the CI key row, amended) describe the
  self-hosted CI and the fork path; nothing describes `plan`, the `pool` job or GitHub push runs.
- A change fragment `.prawduct/changes/ci-ranch.md`.

**Done when:** the changed tests pass, the Critic has reviewed the chunk, and the whole suite is
recorded at the PR.
