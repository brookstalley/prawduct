---
schema: 1
type: feature
scope: stage-line
date: 2026-12-04
title: A repo can ask each turn's close to name its build-cycle stage, for programs that read turn text
closes: [brookstalley/prawduct#1309]
---
Draupnir draws each session's stage on a ring from the turn text it receives, and only prawduct
knows the first five stages. Owner rulings of 2026-12-04 settled the shape: a visible
`Stage:` line, written by the model, directly above the close, behind a committed per-repo switch.

### Chunk 01: the stage line, its reader and its switch

A new `Stage line` row in `project-preferences.md` (unset reads as off) makes the session briefing
ask for `Stage: <stages>` directly above each closing line. The stages are understanding,
planning, building, testing and critic, joined with ` + ` in cycle order; `Stage: none` is written
outside a build cycle. `standing_block.stage` reads the line only from directly above the close the
Stop hook already finds, so a quoted, fenced or prose stage-shaped line is never read. It reports
a stage set, `none`, absent or malformed, and never guesses. Every existing reader of the close
answers as before. `session-hygiene.md` § The stage line is the spec. This repo turns the switch on.

### Chunk 02: measure the self-report, non-blocking

With the switch on, every Stop that lets a turn end on a close compares the stated stages with
what the hook observed since the last such Stop: planning (a changed `.prawduct/artifacts/`
path), building (a changed path outside `.prawduct/` and `.claude/`), testing (the test record
or report written) and critic (a live review, the findings view written, or a reflection
written). It never infers `understanding` or `none`. A per-worktree `.turn-anchor.json`
marks the last such Stop, and a blocked turn is measured once, at the Stop that ends it. Each
turn is a `stop-observed:stage-line` record of booleans only: agree, disagree, absent or
malformed. Recording stops at 100 turns per plugin version. `prawduct-hook stats` reports it in
its own block, split by direction per stage, and a `stage-line-sample-complete` advisory gives the
owner the result once the sample is in. Nothing blocks on it, and a failed measurement is a NOTE.

## Consumer note
New, and off unless you turn it on: the `Stage line` row in `project-preferences.md`. Set it to
`on` when a program that reads your sessions' turn text (Draupnir, for one) should show which
build-cycle stage each session is in. Sessions in that repo then write a one-line `Stage:` above
their closing line, and the Stop hook measures how often it matches what it observes, blocking
nothing; after 100 turns an advisory reports the result. Repos that leave it unset see no change.
