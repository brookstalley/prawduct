---
schema: 1
type: fix
scope: change-record-scope
date: 2026-11-30
title: change-record answers with the newest release's entry for a scope, and can name a release
closes: [brookstalley/prawduct#1272]
---
A scope name is reused from release to release, and `change-record` picked a cut scope's "newest"
entry by the date its fragment was written. Two releases' entries sharing a date answered with the
older one, and so did a later release whose entry carried the earlier date. The PR flow reads that
answer for the description's `Closes` lines and for the close at merge, so it could leave the item
just shipped open and name one an earlier release closed.

Entries are now ordered by `release=` version (`change_log.release_order`, which `boundary_coverage`
also calls). `change-record --release vX.Y.Z` names a release, reading the archive only, and the PR
skill passes the one Step 1d cut. Every entry the chosen release holds for a scope is printed with its heading;
`--json` keeps its shape, with `closes` their union. `plan_backfill.shipped_scopes` had the same
ordering by date and now stamps an archived plan with the highest release, written with its `v`,
and withholds a scope with untagged work newer than that release's entries. A `release=` that
names no version (`unreleased`, `TBD`) counts as untagged there, so it holds the scope back too.
Both readers rank through one function, `change_log.release_rank`. For change-record, entries
with no readable version rank below every versioned one, and only the newest of them answers.

## Consumer note
On a trunk repo that cuts change fragments, the items a merge closes now come from the release just
cut, even when an earlier release used the same scope name. `prawduct-hook change-record <scope>
--release vX.Y.Z` names one release's record.
