---
schema: 1
type: feature
scope: review-gates-repeat-rounds
date: 2026-12-15
title: A repeat boundary review reads only what no boundary review has read
---
The first half of #1355 (`documentation/issues/1355-design.md`, decisions 3, 5, 6, 9 and 10, and
decision 4's reopen signals for a declared risk surface and a changed dependency manifest; owner
rulings 2026-12-15). Its goal is review that ends: after a bundle's first boundary review, a later one does
not ask again what was already answered.

Every boundary review now records which judgeable files it rated on every goal (`read_full`) and
which for BLOCKING only (`read_blocking`). A later `cumulative` on the same branch sorts the bundle by
that record (`read_sort`, summed by `review-stats`). A file no boundary review here has read gets the
full read. A file that was read and has changed since is read for the inner BLOCKING set only, with
Goals 5-7 asked of the change, for BLOCKING only, when it touches a declared risk surface or a dependency manifest;
consolidation records a lesser finding on such a file as an observation (`findings_narrowed`). When
the base branch moves, a file read and unchanged at both ends of its change is carried as context
rather than rated again (`files_carried`), provided the last boundary review has a clean path and a
suite run has met the merged tree; otherwise the review reads everything and says why. The "Review
rigor is stage-keyed" norm carries the amendment beneath its clause, and the methodology, the Critic
protocol and the product governance anchor now say the boundary review runs everything once per file.

Not in this change, and staying with #1355: rating the paired native review's findings at
consolidation (decision 2), which waits on #1130's final blind comparison; decision 4's other reopen
signals (a new module or package, a changed contract in `boundary-patterns.md`); and the record gate
at the end.

## Consumer note
After a branch's first boundary review, `/prawduct:critic cumulative` reads less: new files in full,
changed files for BLOCKING findings only, and unchanged files not at all, including after a base
merge. `/prawduct:critic cumulative full` still reads everything. Each live branch gets one full read
after upgrading, because reviews recorded before it carry no record of what they read. A plugin older
than this one reading a store this one wrote does not count carried files toward coverage, so it asks
for more review rather than less. `/prawduct:doctor` reports the governance anchor as stale until you
accept its repair, which replaces the sentence saying the merge-boundary review "runs everything".
