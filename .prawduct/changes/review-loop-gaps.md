---
schema: 1
type: fix
scope: review-loop-gaps
date: 2026-12-17
title: Review rounds end without a plan, and a half-built chunk can be reviewed
closes: [brookstalley/prawduct#1354]
---
Three gaps found by reading how v3.13 ran in governed repos (owner ruling 2026-12-17).

Chunk 01: the review round budget counts a branch no build plan claims. A dispatch that resolved no scope
was never counted, so such a branch had no stopping rule. Its unplanned rounds, those that resolved no
scope and were recorded on the branch's own name, are now the count. Rounds a plan's scope owns and rounds
a merged-in branch bought are not charged; a detached HEAD is still not budgeted.

Chunk 02: `critic-begin --chunks none` reviews work that is part of a chunk still being built. The Stop gate
asked for a review of such work while every dispatch would have recorded the chunk as reviewed. The fact is
a declared empty set, and it certifies no chunk by name, by span, or through the verify pass after it. Both
exit-8 refusals and the Stop gate's block offer it. Such a review is not the plan's boundary review, and it is
charged to the round budget. A verify pass after it carries only fixes: the review must have left something to
fix, and the delta must stay in the files it read; the rest of the chunk needs a full review.

Chunk 03: the `unfiled-flaky-tests` advisory shows a title that fits an issue, carrying a short mark of the
test's id, and recognises that mark on open and closed items (#1354). Titles holding the full id still count.

## Consumer note
A branch with no build plan is now held to `review_round_budget` (6 by default): past it, `critic-begin`
exits 4 and accepts the open non-blocking findings, as it already did for planned work. Set the key higher, or to
`null`, if a repo works without plans on purpose. To review part of an unfinished chunk, pass
`/prawduct:critic --chunks none`; the work is covered and the chunk stays open. The flaky-test advisory now
shows the exact title to file each test under.
