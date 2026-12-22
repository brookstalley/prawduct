# Release Plan — v3.11.0

**Status:** COMPLETE as measured 2026-11-29: `main` promoted at `b33b8c45`, tag and Release
`v3.11.0` published in one call, `check-released v3.11.0` verified 3 of 3, develop reopened on
`3.11.1-dev`. Re-derive rather than reading this as a measurement: `prawduct-hook check-released v3.11.0`.

**Version:** v3.11.0, a **minor**, on the owner's "yes to all recommendations" of 2026-11-29
(`.prawduct/owner-rulings.md`), which accepted cutting v3.11.0 next. Conservative versioning
(`operational-spec.md` `## Direction`) makes a minor a recorded decision, not a reflex. Why it is one here:
- `boundary-review-per-release` adds a review lane a consumer opts into (`boundary_review:
  per_release`). It moves the boundary review from each PR to the release, and `check-releasability`
  gains a `boundary-uncovered:` refusal for it. Release history treats a new capability that changes
  when a consumer's review runs as a minor.
- `critic-good-faith-severity` changes what the Critic may rate blocking or warning in every
  consumer's reviews.
Nothing breaks a persisted format or removes a command, so it is not a major.

**Why now:** 10 scopes have waited since v3.10.0 (2026-11-25), including `fork-project-dir` (#1253:
a forked Critic reviewed the wrong tree when called from a worktree) and `git-quotepath` (#1257).
Two of the most active consumers run the released build from `main`, so they get neither until
this release ships.

## Release classification

| Scope | Disposition | Blocker |
|---|---|---|
| agent-runnable-doctor-janitor | ships | |
| boundary-coverage-transfer | ships | |
| boundary-review-per-release | ships | |
| ci-pr-dedupe | ships | |
| critic-good-faith-severity | ships | |
| fork-project-dir | ships | |
| git-quotepath | ships | |
| release-v3.10.0 | ships | |
| test-cacheability-patterns | ships | |
| testament-cache-dogfood | ships | |

## Notes

- Nothing is withheld, so `K = 0` and Phase 2 promotes the whole of `develop`.
- `release-v3.10.0` is the fragment the v3.10.0 reopen commit added. It is pending by design and
  ships here.
- Scopes that shipped to `develop` without a build plan draw a `check-releasability` warning each.
  Accepted, as at v3.9.0 and v3.10.0: the work is merged and reviewed.
- Phase 1 step 2: the three `none:` reasons were read and are true. `ci-pr-dedupe` changes only
  this repository's CI workflow, `release-v3.10.0` is release mechanics, and `testament-cache-dogfood`
  keeps the id form.
- Step 10 (minor bump): `README.md` re-read. Two lines updated: `/prawduct:doctor` now runs the fix you approve (`agent-runnable-doctor-janitor`), and `/prawduct:pr`'s coverage sentence names the opt-in `boundary_review: per_release` (`boundary-review-per-release`).
- Step 11: `plan-backfill --apply` archived 3 plans; all their chunks read `done` at step 6.
- Step 11a: the first record went red on three `tests/test_release_gate.py::TestTheDescriptionsAgree` tests.
  They read `.prawduct/changes/boundary-review-per-release.md`, which the cut consumes, so they could pass only
  until the release that ships their scope. They now read the scope's change record through
  `change_fragments.scope_change_record`, which returns the fragment before a cut and the archive entry after.
  This is a 15-line test helper; no Critic round. It was red before the fix and green after, and the full
  re-record passed: 14176 passed, 0 failed.
