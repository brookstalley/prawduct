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
worktree. A retry then read the reap's own deletions as uncommitted work and said "integrate or
discard them", which points at committing them (upstream report #1349; owner ruling 2026-12-09).

- The removal that `--reap` and `--apply` share runs with no time limit
  (`evidence.run_git(..., bounded=False)`). The clean and integration proofs before it keep their
  budget.
- A removal that fails after deleting files says the worktree is partly deleted, how many tracked
  files are gone, and that `git-tidy --reap <worktree>` finishes it.
- `--reap` treats a worktree whose only changes are deleted tracked files, with the index still
  matching HEAD, as an interrupted removal. It runs every proof and then finishes the removal with
  `--force`. No content is lost, because every missing file is in a HEAD proven integrated. Deletions
  next to any modified or untracked file keep the worktree. Untracked files count even when
  `status.showUntrackedFiles=no` hides them. If the interrupted removal deleted `.gitmodules`, the
  worktree is kept and the output names the `git checkout -- .gitmodules` that lets its submodules be
  checked.

## Consumer note
A `git-tidy` worktree removal no longer times out on a slow filesystem. If an older version left a
worktree half-deleted, run `prawduct-hook git-tidy --reap <worktree>` again to finish it. Don't commit
the deletions.
