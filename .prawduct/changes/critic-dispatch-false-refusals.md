---
schema: 1
type: fix
scope: critic-dispatch-false-refusals
date: 2026-12-21
title: Two reviews were refused for changes that were not work
closes: [brookstalley/prawduct#1362, brookstalley/prawduct#1364]
---
Editing a build plan no longer counts as building a chunk whose Deliverables list the directory the plan lives in, so
a fix round that also edits the plan is not refused as `new-chunk` (#1362). A plan listed by its own path still counts.

A tree capture leaves out `.claude/worktrees/`, where the host keeps its agents' checkouts. In a clone where git was
not already told to ignore that folder, a paired native review's worktree read as a change to the reviewed tree, and
the review could not be consolidated until someone removed it (#1364).

## Consumer note
Nothing to do. A fix round is no longer refused because the build plan was edited too, and an agent's worktree under
`.claude/worktrees/` no longer reads as a changed tree.
