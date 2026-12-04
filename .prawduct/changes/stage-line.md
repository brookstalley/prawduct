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

## Consumer note
New, and off unless you turn it on: the `Stage line` row in `project-preferences.md`. Set it to
`on` when a program that reads your sessions' turn text (Draupnir, for one) should show which
build-cycle stage each session is in. Sessions in that repo then write a one-line `Stage:` above
their closing line. Repos that leave it unset see no change.
