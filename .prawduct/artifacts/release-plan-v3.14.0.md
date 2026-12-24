# Release Plan — v3.14.0

**Status:** COMPLETE as measured 2026-12-24: `main` promoted at `f0ff8a80`, tag and Release
`v3.14.0` published in one call, `check-released v3.14.0` verified 3 of 3, develop reopened on
`3.14.1-dev`. Re-derive rather than reading this as a measurement: `prawduct-hook check-released v3.14.0`.

**Version:** v3.14.0, a **minor**. Conservative versioning (`operational-spec.md` `## Direction`)
makes a minor a recorded decision. The owner's rulings have named this release v3.14.0 since
2026-12-17; the tier is re-derived here from the scope set:
- `review-gates-repeat-rounds` changes what every repo's repeat boundary review reads (new files in
  full, changed files for BLOCKING only, unchanged files not at all).
- `review-loop-gaps` holds a branch with no build plan to `review_round_budget`, which changes what
  a consumer's agent is stopped by.
Both match the precedent for a minor (v3.13.0's changed refusals). Nothing breaks a persisted format
or removes a command, so it is not a major.

**Why now:** the owner ruled on 2026-12-24 that this release is next, ahead of the deletion program,
and the same day lifted the hold below and approved running the release through to `main`
(`.prawduct/owner-rulings.md`, both 2026-12-24 entries).

## The 2026-12-17 hold

The owner held this cut "until repeat boundary reviews in at least two sibling repos show no missed
blocker" (`.prawduct/owner-rulings.md`, 2026-12-17), and lifted the hold on 2026-12-24 after this
check, made before any release step:
- 29 narrowed `cumulative` rounds recorded between 2026-12-18 and 2026-12-24 in five sibling repos,
  each read by an independent verifier against the code at the round's head, later reviews on the
  branch, and later fix commits. 202 candidates were examined.
- No candidate was confirmed as a blocker missed because the round read less. Two repos show no
  missed blocker of any kind; a third shows none caused by the reduced read.
- Four blockers were missed for reasons other than the reduced read (the file was read in full, or
  for BLOCKING, which is the read that asks the question). One of them had also been missed by an
  earlier full three-reviewer read.
- Two findings were put to the owner with the question of lifting the hold: one defect whose
  severity is arguable and which, if rated BLOCKING, was missed because of the reduced read; and the
  roster effect, below.
- **The roster effect.** A file read for BLOCKING only does not count toward the roster
  (`critic_consolidate.begin_review`), so 14 of the 29 rounds ran with one reviewer. One of those
  (2 files read in full, 32 for BLOCKING only) did not raise a real blocker in a fix that no boundary
  review had read in full. The paired native review caught it, and released builds do not pair.
  The owner released with this known; it is carried to the pairing trial's checkpoint (#1372).
- Limit of the method: it finds a miss only where later evidence exposed one, within nine days.
The evidence is kept outside git because it names private repos.

## Release classification

| Scope | Disposition | Blocker |
|---|---|---|
| 1130-final-comparison | ships | |
| codex-phase1-spike-1038 | ships | |
| critic-dispatch-false-refusals | ships | |
| link-pr-endpoint | ships | |
| release-v3.13.0 | ships | |
| release-v3.13.1 | ships | |
| review-counts-from-its-base | ships | |
| review-gates-native-rating | ships | |
| review-gates-repeat-rounds | ships | |
| review-loop-gaps | ships | |
| test-cache-closure | ships | |

## Notes

- Nothing is withheld, so `K = 0` and Phase 2 promotes the whole of `develop`.
- `release-v3.13.0` and `release-v3.13.1` are the fragments the two reopen commits added. Both are
  pending by design and ship here; v3.13.1 withheld the first as collateral.
- Boundary coverage (advice under `boundary_review: per_pr`): 10 of 11 covered. The one NOTE, read
  before shipping: `release-v3.13.0` reads `direct` because its reopen commit predates the release
  anchor; it changes the three version files and adds its fragment.
- Seven scopes have no build-plan file (small branches built without one); the gate warns and does
  not block.
- Phase 1 step 2: the four `none:` reasons were read and are true (release mechanics for two earlier
  cuts, research tooling that changes nothing under `plugin/`, and prawduct's own test and package
  layout, whose removed re-exports the owner confirmed on 2026-12-23).
- Step 6: every chunk of the four shipping plans with a plan file reads `done`, except chunk 04 of
  `review-gates-repeat-rounds`, which reads `dropped` and was built under `review-gates-native-rating`.
- Step 10 (minor bump): `README.md` re-read against the scope set. It says nothing of what a repeat
  review reads, round budgets, `--chunks`, `backlog link` or the native pairing, so no line changed.
- Step 11: `plan-backfill --apply` archived the four plans.
- Step 11a: the first run on the staged tree was red. Two tests in
  `tests/test_stop_abandoned_critic.py` assumed a development build and failed under the bare
  version; `9af9daed` pins their fixture to one. The second run on the staged tree is green
  (`prawduct-hook test-status` at the prep commit). The same class failed at the v3.13.1 cut.
