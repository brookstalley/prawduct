# Release Plan — v3.13.1

**Status:** COMPLETE as measured 2026-12-21: `main` at `69bb9e23`, tag and Release `v3.13.1` published,
`check-released` verified 3 of 3, develop reopened on `3.13.2-dev`. Re-derive: `prawduct-hook check-released v3.13.1`.

**Version:** v3.13.1, a **patch**: two defect fixes, no new capability and no changed gate.

**Why now:** in every release since v3.9.0, a repo with many merges in its reviews can wait minutes at each
session start, up to the host's 10-minute limit, and then start without its briefing. The owner approved
shipping the fix to all users without waiting for the held v3.14.0 (`.prawduct/owner-rulings.md`, 2026-12-21).

**Cut point:** `71436402` (the merge of #1361), the newest commit that delivered withheld work.
**Previous tag:** v3.13.0.

## Release classification

| Scope | Disposition | Blocker |
|---|---|---|
| session-start-merge-walk | ships | |
| hook-reads-take-no-lock | ships | |
| review-gates-repeat-rounds | withheld | brookstalley/prawduct#1355 |
| review-loop-gaps | withheld | collateral-of review-gates-repeat-rounds |
| release-v3.13.0 | withheld | collateral-of review-gates-repeat-rounds |

## Notes

- `review-gates-repeat-rounds` is part of #1355, still open. The owner holds v3.14.0 until repeat boundary
  reviews in at least two governed repos show no missed blocker (ruling 2026-12-17).
- `review-loop-gaps` and `release-v3.13.0` merged at or before the cut point, so they wait with it.
- After the cut point and before this release's PR, three documentation-only commits reached `develop`
  (`45405303`, `a3df74dc`, `d0c388aa`). They sit outside `plugin/`, so no consumer receives them.
- Conflicts when the shipping range was applied to v3.13.0: `plugin/VERSION`, `plugin/.claude-plugin/plugin.json`
  and `pyproject.toml` only, each resolved to `3.13.1`. No import was lost, and the code change in the candidate
  is line for line the change on `develop`.
- The candidate's own full suite: 14957 passed, 0 failed, 26 skipped.
- `develop` failed one test under a bare version: `tests/test_bounded_cumulative.py`, part of the withheld work,
  assumed a `-dev` build. Its class of test now pins the version. The candidate does not carry that test.
