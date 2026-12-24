---
schema: 1
type: chore
scope: quiet-advisories
date: 2026-12-24
title: the session briefing drops eight advisories nobody acted on
---
Over 30 days the session briefing showed advisories 1,614 times and they were dismissed 19 times. One,
about tests that cannot be cached, was 47% of the showings, and the session that saw it could not
resolve it. Eight are removed, each asking something a command or a skill already answers on demand:

| Dropped advisory | What answers it now |
|---|---|
| `uncacheable-tests` | the test runner's own report; the `test-uncacheable` check in review, with `Test caching` on |
| `strategy-artifact-missing`, `norm-registry-unratified` | `/prawduct:doctor`'s coverage check (`prawduct-hook coverage-status`) |
| `contract-drift` (the install reference), `tripwire-missing` | `/prawduct:doctor`'s install-reference check |
| `dead-why`, `stalled-transition` | `/prawduct:janitor`'s Norm Health theme |
| `norm-health-sweep-overdue` | nothing announces it; the sweep runs when asked for |

`revisit-due` stays: it is the only thing that announces a dated re-check, on either backlog backend.
The reader of `## Direction` sections stays with it, and so does the reader behind the
test-caching switch, now `lib/testament_snapshots.py`.

An advisory whose owner line starts "Nothing to decide" is now run by the agent and reported as done,
instead of being put to the owner as a question. The `.gitignore` repair becomes one, joining the
change-log archive and the backlog sync. No hook writes a committed file for it. Two advisory lines
still belong to the owner however small they look: a `.gitignore` rule of their own that hides files
prawduct needs committed, and anything that says what it will change and asks for a go-ahead.

GV8 in `documentation/backlog-service-requirements.md` had required `dead-why` and `stalled-transition` to
survive the move to GitHub Issues; it now records that they were dropped by decision.

## Consumer note
The session briefing shows fewer advisories. Eight that were rarely acted on are gone, and any still
open resolve themselves at the next session start. Ask `/prawduct:doctor` about missing strategy
artifacts, an unratified norm registry or a drifted install reference, and `/prawduct:janitor` about
norms whose reason has lapsed or whose migration has stalled. Nothing reminds you any more that a norm
sweep is due. When prawduct's own entries in `.gitignore` fall behind, or a long change log can be
archived, the agent does it and tells you, rather than asking first; the diff is yours to review.
