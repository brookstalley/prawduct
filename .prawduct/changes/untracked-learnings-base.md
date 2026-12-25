---
schema: 1
type: fix
scope: untracked-learnings-base
date: 2026-12-25
title: The learnings size cap works in a repo that keeps its learnings out of git
closes: [brookstalley/prawduct#1394]
---
The `learnings-over-budget` gate asks whether a rules file grew this session, and whether a raise
predates it, and it read both answers from git's tree. A repo that ignores `.claude/rules/` and
`.prawduct/project-state.yaml` has neither there, so an unedited `core.md` over 12 KB blocked every
session and an `owner_approved:` raise never counted. `learnings-compact` applied the same wrong
ceiling.

Session start now records, in `.prawduct/.session-learnings-base.json`, the size of each rules file and
the budgets that git's tree does not hold. The gate and `learnings-compact` read them for those files
alone. The rule is unchanged: growth is charged, and a raise counts only from the next session. Tracked
files are still judged by git's tree. When the gate runs with no readable record, an ignored file over
the cap still blocks, and the message says that growth could not be ruled out and what clears it.

The gate also runs when the only thing a session changed is a rules file git ignores, which `git
status` never shows. Without a record that trigger is off: a session that changed nothing git can see
is not blocked because of an upgrade or a lost record.

## Consumer note
If your repo ignores its learnings or `project-state.yaml`, a session no longer blocks on a rules file
nobody edited, and an approved raise counts from the session after you write it, without a commit. A
session that only grows an ignored rules file past its budget now blocks, where before it took a code
change as well. A session already open when you update may still block once; the next session start
clears it. Each session start now writes `.prawduct/.session-learnings-base.json`, which names your rules files and
their sizes. Until your `.gitignore` lists it, git shows it as untracked: the session briefing raises
its usual `.gitignore` advisory, and `prawduct-hook update-gitignore` adds the line.
