---
schema: 1
type: fix
scope: reap-interrupted-removal
date: 2026-12-09
title: git-tidy never kills a worktree removal partway, and a reap finishes one that stopped
closes: [brookstalley/prawduct#1349]
---
`git-tidy --reap` on a large worktree on a slow mount hit the 15s per-call git budget during
`git worktree remove`. The kill landed mid-delete and left a half-deleted tree still registered as a
worktree. A retry then read the reap's own deletions as uncommitted work and said to integrate them,
which points at committing them (upstream report #1349; owner ruling 2026-12-09).

- The removal that `--reap` and `--apply` share runs with no time limit
  (`evidence.run_git(..., bounded=False)`). The clean, integration and submodule proofs before it
  keep their budget.
- Before deleting anything, the removal writes a marker into the worktree's administrative directory,
  recording the commit and what proved it integrated. git deletes that directory last. A removal that
  fails after deleting files says the worktree is partly deleted and names
  `git-tidy --reap <worktree>`.
- `--reap` finishes a tree its marker vouches for. It puts back a `.git` file the earlier removal
  deleted, and keeps the tree if any file was added or edited since, or if a submodule repository now
  holds a commit no remote has. It does not re-prove integration, so a sibling proven by a merged pull
  request is finished too. The branch is deleted only if it is proven integrated now.
- Missing tracked files with no marker are someone's uncommitted deletions as far as git-tidy can
  tell. That worktree is kept, and the output names committing them, restoring them, and the hand
  removal that finishes an older version's interrupted removal.
- Every cleanliness check before a removal, and the sibling scan's dirty count, lists untracked files
  even when `status.showUntrackedFiles=no` would hide them from a plain status. Before this change, a
  forced submodule removal could delete files hidden that way.

## Consumer note
A `git-tidy` worktree removal no longer times out on a slow filesystem, and if one stops partway,
`prawduct-hook git-tidy --reap <worktree>` finishes it. Don't commit the deletions. A worktree an
older version left half-deleted is not finished automatically, because it carries no marker: the
reap output names `git worktree remove --force <worktree>` for it.
