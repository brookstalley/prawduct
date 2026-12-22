# Release Plan — v3.13.0

**Status:** COMPLETE as measured 2026-12-15: `main` promoted at `8e0405f9`, tag and Release
`v3.13.0` published in one call, `check-released v3.13.0` verified 3 of 3, develop reopened on
`3.13.1-dev`. Opened the same day on the owner's ask to merge `develop` to `main`. Re-derive rather than reading this as a measurement:
`prawduct-hook check-released v3.13.0`.

**Version:** v3.13.0, a **minor**. Conservative versioning (`operational-spec.md` `## Direction`)
makes a minor a recorded decision, not a reflex. The agent chose the tier from the scope set below;
the owner asked for the release, not this number. Why it is a minor:
- `external-backlog` and `tracker-definitions` add a third backlog backend: `backlog_backend:
  external` keeps a product's backlog in Jira or another tracker, and `/prawduct:backlog define`
  writes the product's definitions of how that tracker carries prawduct's items. That is a new
  capability a consumer opts into, the precedent for a minor (v3.12.0's opt-in switches).
- `stale-evidence-pr-gate` adds a refusal at the PR boundary (stale suite evidence), and
  `cumulative-critic-gaps` refuses a fix round that starts a new chunk. Both change what a
  consumer's agent is stopped by.
Nothing breaks a persisted format or removes a command, so it is not a major.

**Why now:** 14 scopes have waited since v3.12.0 (2026-12-07), and the owner asked for the release.

## Release classification

| Scope | Disposition | Blocker |
|---|---|---|
| cache-served-share | ships | |
| ci-retry | ships | |
| cumulative-critic-gaps | ships | |
| external-backlog | ships | |
| per-command-evidence-findable | ships | |
| reap-interrupted-removal | ships | |
| record-lint-refs | ships | |
| release-v3.12.0 | ships | |
| root-proof-tests | ships | |
| stale-evidence-pr-gate | ships | |
| test-cache-sweep | ships | |
| test-cacheability | ships | |
| test-efficiency | ships | |
| tracker-definitions | ships | |

## Notes

- Nothing is withheld, so `K = 0` and Phase 2 promotes the whole of `develop`.
- `release-v3.12.0` is the fragment the v3.12.0 reopen commit added. It is pending by design and
  ships here.
- Boundary coverage (advice under `boundary_review: per_pr`): 12 of 14 entries covered. The two
  NOTEs, read before shipping:
  - `test-cache-sweep` (merge `2945f700`) reads `uncovered` because the merge changes one file beyond
    both parents, `tests/test_git_hygiene.py`. Read by hand: it is git's clean auto-merge of two
    non-overlapping hunks, one side's added parametrize case and the other side's import and
    `shutil.rmtree` edits. A test file only; the Phase 0 suite run exercises it.
  - `test-efficiency` reads `inner-only`: its coverage composes through inner-stage reviews. It is
    prawduct's own test-suite work (consumer note `none:`), and the two scopes that built on it,
    `test-cacheability` and `test-cache-sweep`, each had a boundary review at their PR.
- Seven scopes have no build-plan file (small branches built without one); the release gate warns
  and does not block.
- Phase 1 step 2: the five `none:` reasons were read and are true (release mechanics, and
  prawduct's own test-suite work whose production edits keep every behaviour a consumer sees).
- Step 6: every chunk of the six shipping plans with a live plan file reads `done`.
- Step 10 (minor bump): `README.md` re-read against the scope set. It says nothing of backlog
  backends, PR-gate refusals or test evidence, so no line changed.
- Step 11: `plan-backfill --apply` archived 6 plans; `archive-change-log` had nothing to move (18KB of 40KB).
- Step 11a: the staged tree recorded 15046 passed, 0 failed, 26 skipped. Against the Phase 0 run
  (15052 passed, 25 skipped) the difference is the cases parametrized over live build plans that
  left with the six archived plans, and the live-fragment test skipping with no fragment pending.
