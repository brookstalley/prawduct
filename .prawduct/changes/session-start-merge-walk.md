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

Those questions are now answered from the commit graph, read in one `git log` and kept for the process. The
rule is unchanged: every chunk of every plan in that repo reads the same state as before, and the evaluation
went from 106 seconds to 9. The whole session-start hook, run in a clone of that repo, takes about 7 seconds.

## Consumer note
Nothing to do. `plan status`, `/clear`, the Stop gate and the PR gate share the evaluation, so each is faster
in a repo that works by merging.
