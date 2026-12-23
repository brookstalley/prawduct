---
schema: 1
type: fix
scope: critic-dispatch-false-refusals
date: 2026-12-21
title: Two reviews were refused for changes that were not work
closes: [brookstalley/prawduct#1362, brookstalley/prawduct#1364]
---
Editing the build plan no longer counts as building a chunk whose Deliverables list the directory the plan lives in,
so a fix round that also edits the plan is not refused as `new-chunk` (#1362). Every chunk's work edits the plan, so
an edit to it is no chunk's work, even one that lists the plan by name. Only the plan being built is exempt.

A paired native review runs in a worktree the host puts under `.claude/worktrees/`. In a clone where git was not
already told to ignore that folder, the worktree read as a change to the reviewed tree, and the review could not be
consolidated until someone removed it (#1364). `critic-begin` now adds the host's own rule, `**/.claude/worktrees/`,
to the clone's `.git/info/exclude` where nothing ignores it yet. That file is local, so nothing is committed.
Where a repo's own `.gitignore` re-includes the folder, the dispatch says so.

A folder git ignores does not make the checkout around it read dirty, so `git-tidy` could remove a finished worktree
with an agent's uncommitted work nested inside. It now keeps any worktree that holds another one, and names it.

## Consumer note
Nothing to do. A fix round is no longer refused because the build plan was edited too. In a clone where git does not
yet ignore `.claude/worktrees/`, the first review adds that rule to `.git/info/exclude`.
`git-tidy` keeps a worktree that has another worktree inside it until the inner one is removed.
