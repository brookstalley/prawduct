---
schema: 1
type: fix
scope: untracked-learnings-base
date: 2026-12-25
title: The learnings size cap works in a repo that keeps its learnings out of git
closes: [brookstalley/prawduct#1394, brookstalley/prawduct#1399]
---
The `learnings-over-budget` gate asks whether a rules file grew this session, and whether a raise
predates it, and it read both answers from git's tree. A repo that ignores `.claude/rules/` and
`.prawduct/project-state.yaml` has neither there, so an unedited `core.md` over 12 KB blocked every
session and an `owner_approved:` raise never counted. `learnings-compact` applied the same wrong
ceiling, and `learning.written` telemetry logged the whole ignored corpus as new.

A fresh session or `/clear` now records, in `.prawduct/.session-learnings-base.json`, what git's tree
does not hold: the size and rule hashes of each rules file and of a legacy `.prawduct/learnings.md`, and
the declared budgets. The gate, `learnings-compact` and the telemetry read it for those files alone. The
rule is unchanged: growth is charged, and a raise counts only from the next session. Tracked files are
still judged by git's tree. The record names files only by hash.

- **The gate also runs when a session changed nothing but an ignored rules file**, which `git status`
  never shows.
- **No usable record is not a pass.** An untracked file over its default cap then blocks, ignored or not,
  and the message says that growth could not be ruled out and what to ask the user for.
- **`learnings-migrate --local` is not growth, and leaves no room for any.** The rule text it moves is
  measured the same way before and after, so one rule added on top is charged.
- **A file neither git's tree nor the record can answer for gets no `learning.written` events**, even if
  it was committed since, and Stop says so.
- **Every Stop block a gate raises says how to report a gate that is wrong**, with `/prawduct:report-bug`, and the
  learnings gate's own blocks say where their "before" came from and what size clears them.

## Consumer note
If your repo ignores its learnings or `project-state.yaml`, a session no longer blocks on a rules file
nobody edited, and an approved raise counts from the session after you write it, without a commit. A
session that only grows an ignored rules file past its budget now blocks, where before it took a code
change as well. A session already open when you update, or resumed after it, has nothing recorded, so an
untracked rules file over its default cap blocks each turn until you start a fresh session or run
`/clear`. Each of those now writes `.prawduct/.session-learnings-base.json`: sizes, rule hashes and
budgets, with no file name, path or rule text in it. Until your `.gitignore` lists it, git shows it as
untracked: the session briefing raises its usual `.gitignore` advisory, and
`prawduct-hook update-gitignore` adds the line.
