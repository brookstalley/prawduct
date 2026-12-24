---
schema: 1
type: perf
scope: session-start-probes
date: 2026-12-24
title: Session start no longer sweeps every plan, branch and worktree
closes: [brookstalley/prawduct#1266]
---
Session start stopped doing work whose cost grew with the clone. Removed: the staleness scan's two
build-plan checks, which derived chunk state for every plan claiming a branch; the
`tidy-available` and `unfiled-flaky-tests` advisories; and the count of sibling worktrees. A whole test run's stored fact no longer carries `flaky`, whose only reader was
one of those advisories.

Each question keeps an owner that asks it on demand: `prawduct-hook plan status`, `git-tidy`,
`worktrees`, and `/prawduct:pr`, which files a backlog item for each flaky test the branch did not
touch. The `stranded-branch` and `finished-branch-unlanded` advisories stay.

## Consumer note
Session start is faster, most of all in a repo with many build plans or worktrees. Two advisories (tidy-up and unfiled flaky tests)
are gone and any still open resolve themselves at the next session start. The briefing no longer
says that a build plan is finished or claims a missing branch, or how many worktrees are idle: ask
with `prawduct-hook plan status`, `prawduct-hook git-tidy` and `prawduct-hook worktrees`. Flaky-test
items already filed stay as they are.
