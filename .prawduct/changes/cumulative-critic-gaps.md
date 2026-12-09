---
schema: 1
type: fix
scope: cumulative-critic-gaps
date: 2026-12-08
title: A fix round cannot carry a new chunk past review, and the PR gate stops going silent on a busy store
closes: [brookstalley/prawduct#1305, brookstalley/prawduct#1287]
---
A `verify-resolutions` pass re-checks an earlier review's findings and rates its delta at BLOCKING
only. It is trusted to carry only fixes (owner ruling 2026-11-24), and the PR gate composes it as
covered. Nothing enforced that trust. A chunk committed after the last full review rode the next
fix round at that depth, the gate read the branch as covered, and every route to a full review of
it refused (#1305). `critic-begin --mode verify-resolutions` now refuses with exit 2 when its
committed interval builds a plan chunk no full review has seen, and names the chunk to pass as
`--chunks` and the mode whose interval sees it. A chunk is new when every commit naming it falls
inside the interval, none of those commits is a tree a full review read, and no full review names
it. Chunks are matched by commit subject, by the rule `plan status` uses for "built". So the
ordinary fix round, whose commit names the chunk under repair, still dispatches. When the plan's
base or git cannot answer, the pass dispatches as before with a note saying the trust went
unchecked.

`check-cumulative-critic` printed an `uncovered:` verdict and then sat silent long enough to be
killed as hung (#1287). After the verdict, its fix-churn diagnosis asked git two ancestry questions
for every review fact in the clone-shared store, every worktree's and branch's, so the silence grew
with the store. Reproduced at 300 facts: 14 seconds and 602 `git merge-base` calls. Governed
products' stores hold 500 to 2,600 review facts. The diagnosis now reads the branch's lineage once.
A fact naming a commit this clone does not hold, such as one ingested from another clone, is no
longer reported as the diagnosis being unable to run.

## Consumer note

A fix round whose commits start a new chunk (a `(Chunk N)` subject for a chunk no full review has
named or read) is refused at dispatch with exit 2. Re-dispatch in the mode the refusal names, with
its `--chunks`, as you would after a widened scope. Fix commits that name the chunk being repaired
are unaffected.
