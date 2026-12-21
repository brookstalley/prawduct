---
schema: 1
type: fix
scope: hook-reads-take-no-lock
date: 2026-12-21
title: A slow git status can no longer leave a repo locked
closes: [brookstalley/prawduct#1360]
---
Prawduct's hooks run `git status` with a time limit. Git refreshes its index during a status and holds
`.git/index.lock` while it does, so on a slow disk a status stopped at the limit could leave that file behind with
no git running, and every later commit in the checkout failed with "Unable to create index.lock: File exists".
Every git a Prawduct hook or `prawduct-hook` command starts now runs with `GIT_OPTIONAL_LOCKS=0`, which skips the
refresh. Git commands that must write the index still lock it, and a product's own test command does not inherit it.

## Consumer note
A lock left by an earlier version is not removed for you. If commits fail with that message and no git process is
running, delete the empty `index.lock` it names.
