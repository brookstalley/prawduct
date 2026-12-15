# Release Plan — v3.12.0

**Status:** COMPLETE as measured 2026-12-07: `main` promoted at `26535c95`, tag and Release
`v3.12.0` published in one call, `check-released v3.12.0` verified 3 of 3, develop reopened on
`3.12.1-dev`. Re-derive rather than reading this as a measurement: `prawduct-hook check-released v3.12.0`.

**Version:** v3.12.0, a **minor**, on the owner's "Yes to all recommendations" of 2026-12-07
(`.prawduct/owner-rulings.md`, "landing, release and the stage-line sample"), which accepted cutting
v3.12.0 once the stage line (#1309) and #1272's fix had landed. Conservative versioning
(`operational-spec.md` `## Direction`) makes a minor a recorded decision, not a reflex. Why it is one
here, from the scope set below:
- `test-proportionality` changes how every consumer's agent tests: each behaviour proved once, the
  declared suite run once at the boundary and no longer at session start. `test-ledger` records and
  judges each declared test command on its own.
- `test-caching-wave-b` adds a switch a consumer turns on (`Test caching`), and `stage-line` adds
  another (`Stage line`): new capabilities a consumer opts into.
- `question-framing` and `question-framing-judgment` change how the agent asks every owner a question.
Nothing breaks a persisted format or removes a command, so it is not a major.

**Why now:** 20 scopes have waited since v3.11.0 (2026-11-29). The fleet's active products have run
`develop` as 3.11.1-dev.1 since about 2026-12-03 with no upstream report filed against it, and
Draupnir is waiting on the stage line, which does nothing until a release carries it.

## Release classification

| Scope | Disposition | Blocker |
|---|---|---|
| change-record-scope | ships | |
| chunks-named-at-boundary | ships | |
| clear-verdict-reminder | ships | |
| duplicate-groups | ships | |
| escape-rerun-2026-12 | ships | |
| narrow-verify | ships | |
| parallelize-cheap-work | ships | |
| principles-roster | ships | |
| question-framing-judgment | ships | |
| question-framing | ships | |
| release-v3.11.0 | ships | |
| scope-temp-cacheable | ships | |
| stage-line | ships | |
| suite-cache-verdict | ships | |
| test-caching-wave-a | ships | |
| test-caching-wave-b | ships | |
| test-ledger | ships | |
| test-proportionality | ships | |
| testament-cache | ships | |
| verify-coverage-judged-none | ships | |

## Notes

- Nothing is withheld, so `K = 0` and Phase 2 promotes the whole of `develop`.
- `release-v3.11.0` is the fragment the v3.11.0 reopen commit added. It is pending by design and
  ships here.
- Deferred, not withheld (no fragment, so no row): the twenty causes the `testament-cache` advisory
  lists wait until after this release, per the same 2026-12-07 ruling.
- Phase 1 step 2: the three `none:` reasons were read and are true. `escape-rerun-2026-12` is an
  internal research artifact, `release-v3.11.0` is release mechanics, and `testament-cache` is
  test-suite work whose production changes keep every behaviour a consumer sees.
- Step 10 (minor bump): `README.md` re-read against the scope set. Nothing it claims became false:
  it says nothing of when the suite runs, how questions are framed, the principle count, or opt-in
  switches, so no line changed.
- Step 6: every chunk of the 13 shipping plans reads `done`.
- Step 11: `plan-backfill --apply` archived 13 plans; `archive-change-log` had nothing to move (18KB of 40KB).
- Step 11a: the staged tree recorded 14642 passed, 0 failed, 26 skipped. Against the Phase 0 run
  (14655 passed, 25 skipped) the difference is accounted for: 13 `test_markdown_markers` cases
  parametrized over live build plans left with the plans step 11 archived, and
  `test_every_live_fragment_is_valid_against_the_repo_s_plans` skips with no fragment pending.
