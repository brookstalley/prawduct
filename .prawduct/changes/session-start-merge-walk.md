---
schema: 1
type: fix
scope: session-start-merge-walk
date: 2026-12-21
title: A session start no longer slows with every merge in a plan's history
---
Deciding which chunks a review's interval carries asked git up to three questions about each merge in it.
In a consuming repo whose active plan's reviews span about 1,700 merges, one evaluation took about 100
seconds, a session start makes several, and the host killed the hook at its 10-minute limit, so the session
waited all that time and then started without its briefing.

Those questions are now answered from one read of the interval under review, kept for the process. The read is
bounded by the interval and the sides merged into it, and a read git cannot finish is tried once rather than once per
review. The rule is unchanged: every chunk of every plan in that repo reads the same state as before, and evaluating them all went from 106 seconds to 6. A side merged from a branch older than
the interval moves the read back to where that branch forked. No path asks git once per merge.

## Consumer note
Nothing to do. `plan status`, `/clear`, the Stop gate and the PR gate share the evaluation, so each is faster
in a repo that works by merging.
