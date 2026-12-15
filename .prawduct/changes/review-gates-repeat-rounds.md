---
schema: 1
type: feature
scope: review-gates-repeat-rounds
date: 2026-12-15
title: A repeat boundary review reads only what no boundary review has read
---
The first half of #1355 (`documentation/issues/1355-design.md`, decisions 2, 3, 5 and 6; owner rulings
2026-12-15). Its goal is review that ends: after a bundle's first boundary review, a later one does
not ask again what was already answered. Written when the plan was drawn, before any chunk was built;
the plan's last chunk rewrites this to what shipped.

Each review records, per gate, the files it rated and the content of each. A later `cumulative` on the
same branch sorts the bundle's files by that record. A file no boundary review has read gets the full
read. A file that was read and has changed is read for BLOCKING correctness only. A file that was read
and has not changed is not rated again, and that holds after the base branch moves, once a suite run
has met the merged tree. The "Review rigor is stage-keyed" norm carries the amendment beneath its
clause. Where the native review is paired, its findings are rated before the builder sees them.

## Consumer note
After a branch's first boundary review, `/prawduct:critic cumulative` reads less: new files in full,
changed files for BLOCKING findings only, and unchanged files not at all. `/prawduct:critic cumulative
full` still reads everything.
