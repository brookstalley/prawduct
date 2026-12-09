---
schema: 1
type: fix
scope: cumulative-critic-gaps
date: 2026-12-08
title: A fix round cannot carry a new chunk past review, a base sync inside a fix round keeps its review coverage, and the PR gate stops going silent on a busy store
closes: [brookstalley/prawduct#1305, brookstalley/prawduct#1304, brookstalley/prawduct#895, brookstalley/prawduct#1287]
---
A `verify-resolutions` pass re-checks an earlier review's findings and rates its delta at BLOCKING
only. It is trusted to carry only fixes (owner ruling 2026-11-24), and the PR gate composes it as
covered. Nothing enforced that trust. A chunk committed after the last full review rode the next
fix round at that depth, the gate read the branch as covered, and every route to a full review of
it refused (#1305). `critic-begin --mode verify-resolutions` now refuses with exit 2 when its
interval, committed or not, builds a plan chunk no full review has seen, and names the chunk to
pass as `--chunks` and the mode whose interval sees it. A chunk is new when the interval holds its
work and no full review has seen it: no full review names it, and no commit naming it lies before
the interval or is a tree a full review read. Work is found by commit subject, by the rule `plan
status` uses for "built", and by changed paths that only that chunk's Deliverables list, so work
committed under a subject naming no chunk, or not committed at all, is found too. The ordinary fix
round, whose commit names the chunk under repair, still dispatches, and so does a fix to a file two
chunks list. For a plan with no `scope:`, only reviews on this branch count as having seen a chunk. When the plan's
base or git cannot answer, the pass dispatches as before with a note saying the trust went
unchecked.

A branch that synced its base between its boundary review and the fix round was charged a full
`cumulative` re-review of unchanged work (#1304), and so was a stacked branch reviewed from below
its parent once the parent merged (#895). The PR and Stop gates carry review coverage across a base
advance when the branch's own diff is byte-identical in both spans, but both shapes leave the
reviewed span holding the base's files too, and the gate demanded the two file sets be equal. It
now accepts the reviewed span's extra files when each one, at that span's head, is byte-identical
to the current base, so they are the base arriving and not branch work (owner ruling 2026-12-09).
The comparison is still exact bytes, so a conflict resolution that edits a branch file still needs
a review. When it does, the `CAUSE:` line names the merge inside the reviewed interval rather than
saying the gap is "earlier on the branch".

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

A branch that merges its base during a fix round, cleanly, passes the PR gate with no new review
once a suite run has met the merged tree.
