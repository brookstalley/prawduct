---
artifact: build-plan
version: 2
scope: ci-retry
branch: chore/ci-retry
base: develop
working-branches: []
last_validated: 2026-12-07
partition: "one builder; the integrator is the main session"
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: CI's local-only tests beside the pool, and testament's retry with visible flakes

## Goals

**Level:** Small-to-medium, two chunks. The owner ruled both (owner rulings 2026-12-07 "test-efficiency
sweep outcome", asks 4 and 5): CI's pytest job runs beside the pool instead of after it; testament's
retry is on, a flake is marked and never silent, and a flake and a repeat failure are solved
differently. What makes an untouched flake get fixed is the owner's open decision and not this plan's.

**Response taken:** proceed citing the rulings.

**Constraints.**
- The workflow's own invariants hold: the key lives only in the `pool` job, which runs no test; no
  pytest flags in the workflow; a fork's pull request never reaches the pool.
- `flaky_policy` stays at its default (`warn`).
- Stay out of files unmerged branches change (`origin/codex-phase1-spike-1038`,
  `origin/feat/comment-content-norm`).

**Inferred (mine, for the owner's veto):**
- The tests the pool selects out run in their own job as soon as `plan` allows. The pool's share runs
  on GitHub's runner only when the pool did not run it, in a second job the workflow skips when the
  pool did. The two jobs' selections are each other's complement, read from the manifest's one `-m`.
- The CI summary names each flake's id and the head of its first failure, but no runner: the
  summary is as public as the repository and a runner's name is somebody's machine, the rule the
  runner already keeps for failing tests. `testament history '<id>'` names the runner to whoever
  holds a key.

**Decisions made mid-build:**
- Branch protection names no required check on `develop` or `main` (`gh api
  repos/brookstalley/prawduct/branches/<b>/protection` → 404 for both; no rulesets), so the job
  rename breaks no requirement.
- Measured (testament 0.95.0, a scratch test that fails while it shares its session and passes alone):
  `testament run --json --retry-failed --junit-xml <x> -- <scratch>` writes the retried pass as a
  `<testcase>` holding a `<flakyFailure>` with the first attempt's text, and a test red on both
  attempts as `<failure>` beside `<rerunFailure>`; the envelope lists the first in `report.flaky`
  (also under `--json=summary`), with `verdict_reason` `passed_flaky`, exit 0. The recorder already
  reads both shapes (Surefire's convention), so it needs no change; a test pins testament's shape.
- The flaky-test advisory reads local files only, as every session-start probe must: the saved
  record and the `flaky` entries on `test-run` facts, which a whole run's fact now carries too
  (`plugin/bin/prawduct-hook`, four lines beside `failed_tests`; that file is also changed on
  `origin/codex-phase1-spike-1038`).
- **Descoped at the cumulative review (R-2): testament's flakiest list as a source.** The first cut
  had `test-evidence record` run `testament tests flakiest` after a testament run and keep a
  snapshot for the probe. That makes prawduct's own runtime call testament's coordinator, an egress
  site the architecture's Local-first norm says only an owner decision admits (recorded in
  `security-model.md` and `egress_boundary`). Taken out rather than self-authorised; an owner ask.
  Flakes the recorder sees (every recorded run, testament's included, through its JUnit) still
  reach the advisory; flakes seen only on CI's pool are named in CI's job summary.
- Cumulative review fixes: closed items count as filed (a fixed flake is not filed again inside
  the lookback); a flake tagged `touched` is the branch's (the ruling's "no branch touched"); an
  unshowable id is noted and holds nothing open; the id check is `caching_switch.TEST_ID_RE`; a
  test file is looked for one or two directories down; the test's name matches as a whole word.
- The advisory is one per repo, its evidence the sorted unfiled keys, so filing an item for one test
  takes that test out at the next sync and a dismissal holds until the set changes.
- Live control, 2026-12-07: testament's flakiest list on prawduct's pool returned the scratch
  probe's id (3 flips); its file is not in the tree, so the probe raised nothing. The id is the
  tests' gone-from-the-tree control.

## Build Chunks

### Chunk 1: CI runs the local-only tests beside the pool

- **Deliverables:**
  - `.github/workflows/tests.yml`: a `pytest-local` job (`needs: plan`) runs the tests the manifest
    selects out; a `pytest-fallback` job (`needs: [plan, pool]`) runs the pool's share only when the
    pool did not run it, and is skipped when it did.
  - `tools/ci-suite.py`: the `tests` stage becomes `local` and `fallback`; the docstring's table says
    what runs where.
  - `tests/test_ci_suite.py`, `tests/preferences/test_ci_workflow_conventions.py`: the stages' contracts
    and the workflow's invariants for the two jobs.
  - `documentation/running-tests.md` § In CI, `.testament.toml`'s header.
- **Tests:** the two stages' selections are complements; the fallback runs nothing on the pool's word
  and the pool's share on any other; the local job reads no word from the pool job; neither pytest job
  holds a secret.
- **Done when:** the changed test files pass on the pool; Critic chunk review.

### Chunk 2: testament retries a failure once, and every reader shows the flake

- **Deliverables:**
  - `.testament.toml`: `[retry] failed = 1`.
  - `tools/ci-suite.py`: the pool summary lists each flake under "Passed only on retry" (id, first
    failure's head) and annotates it as a warning, on a green run and a red one alike; the docstring and
    `_pool_verdict` say the one retry there is.
  - `tests/test_ci_suite.py`: a flaky pass passes the job and is listed and annotated; a failure on both
    attempts is red.
  - `tests/test_test_evidence_flaky.py`: testament's own JUnit shape for a retried pass records a flake.
  - `documentation/running-tests.md`: what is retried and what is never rerun by hand.
- **Tests:** as above.
- **Done when:** the changed test files pass on the pool; Critic chunk review.

### Chunk 3: a flaky test nobody has filed is surfaced, so it gets one backlog item

Owner ruling 2026-12-07 "flakes and tier 2": "backlog issue per test", chosen over an advisory that
only lists flakes and over `flaky_policy: block`. Framework-wide, for every product.

- **Deliverables:**
  - A session-start advisory (the `testament-cache` and `untriaged-upstream-reports` pattern) naming
    each test seen flaky that is still in the tree and has no open backlog item naming its id. Its
    agent action files one item per test through `/prawduct:backlog`; the hook posts nothing.
  - The flake sources: the recorder's flaky entries (every product). Testament's flakiest list
    is descoped (see Decisions: it needs an owner-admitted egress site).
  - Dedupe by test id through a fixed, queryable form in the item; the advisory clears per test once
    an open item names it.
  - Docs: `flaky_policy` in `plugin/docs/project-state-keys.md`, building.md's test discipline, the
    PR skill's flake line; repeat failures stay red and are fixed as defects.
- **Tests:** a flake with no item fires; one with an open item does not; one whose test is gone from
  the tree does not (the scratch probe's id is the real-data control); evidence is stable across flips.
- **Done when:** the changed test files pass on the pool; Critic chunk review; the cumulative review
  and the declared suite recorded at the PR.
