---
schema: 1
type: chore
scope: cut-session-reflection
date: 2026-12-24
title: the session reflection, its Stop gate and its handoff section are removed
closes: [brookstalley/prawduct#908, brookstalley/prawduct#1070]
---
Every session that changed judgeable code had to write `.prawduct/.session-reflected`. The Stop hook
graded the text by keywords ("expected", "actual", "root cause" or "no defect"), and `/clear` copied
it into the generated handoff. An audit matched 8% of the reflections
carried to a next session to something reused there, against 41% of forward notes, and reading the
matches by hand put real use near 2%, so the mechanism is removed. The
few that helped are lost unless the agent writes the fact in its forward notes. The story behind a
learnings rule goes in the commit message that adds it, and the learnings-format gate says so.

The Stop hook's other gates are unchanged, so changed code with no build plan no longer blocks a Stop
by itself. The session's authored work span, which the reflection gate shared, stays: the Critic gate,
the learnings gates, the dropped-commit note and the forward-note advisory read it. The `RUNNING` · `DO NOT CLEAR` close now defers one gate, the Critic's. The experimental
Codex Stop ran only the reflection gate, so it runs none, never blocks on one, and says so.

`methodology/reflection.md` stays as the learning-loop guide: when to look back, how to find a root
cause, and where a product rule, upstream friction or a portable discipline goes. The build cycle asks
for a root cause only when something went wrong. Forward notes in `.prawduct/.handoff-notes.md` work
as before.

`.session-reflected` stays in the git-ignore contract and is deleted at the next session boundary. A
`reflection` key in `.gates-waived` is reported as retired. Recorded gate facts that name
`reflection` still list and count.

## Consumer note
The Stop hook no longer asks for a session reflection, and sessions no longer write
`.prawduct/.session-reflected`. There is nothing to change: a leftover file is deleted at the next
session boundary, and a `reflection` waiver has no effect. What the next session needs still goes in
`.prawduct/.handoff-notes.md`.
