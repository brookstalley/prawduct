---
schema: 1
type: perf
scope: session-start-probes
date: 2026-12-24
title: Session start no longer derives every plan's chunk state or walks every worktree
closes: [brookstalley/prawduct#1266]
---
Session start stopped doing most of the work whose cost grew with the clone. Removed: the staleness
scan's two build-plan checks, which derived chunk state for every plan claiming a branch; the
`tidy-available` and `unfiled-flaky-tests` advisories; and the count of sibling worktrees. A whole
test run's stored fact no longer carries `flaky`, whose only reader was one of those advisories.

Each question keeps an owner that asks it on demand: `prawduct-hook plan status` and
`plan check-claims`, `git-tidy`, `worktrees`, and `/prawduct:pr`, which files a backlog item for each
flaky test the branch did not touch, before the push so a markdown backlog's item is in the pull
request. The `stranded-branch` and `finished-branch-unlanded` advisories stay, the second now asking
whether a branch merged before it reads any chunk state. When git cannot list the worktrees, the
briefing says so instead of dropping its orientation line.

## Consumer note
Session start is faster, most of all in a repo with many build plans or worktrees. Two advisories
(tidy-up and unfiled flaky tests) are gone, and any still open resolve themselves at the next session
start. The briefing no longer suggests archiving a finished build plan (`/prawduct:pr` or the release
does that), names a plan whose branch does not exist (`prawduct-hook plan check-claims` does), or
counts idle worktrees (`prawduct-hook worktrees` does). Flaky-test items already filed stay as they
are. When a test flakes again after its item closed, the agent no longer reopens that item: `/prawduct:pr`
tells you, because a run from before the fix flakes too, and reopening it is your call.
