---
schema: 1
type: chore
scope: critic-roster
date: 2026-12-24
title: a large Critic review runs two reviewers, and no review grades a plan or a change record
closes: [brookstalley/prawduct#771, brookstalley/prawduct#1201]
---
Part of the deletion program (#181), decision 5 of the 2026-12-23 audit. The plugin is about 2,200 lines
shorter.

- **Two reviewers (Chunk 01).** The third role's two goals and the Records Pass are gone; they produced
  1,759 of this store's 6,674 findings, 34 of them blocking. Three of their checks stay. The correctness
  reviewer blocks work that departs from a goal or ruling the owner stated. The design reviewer blocks a
  new capability with no way to detect its failure. Goal 4 rates a record that ships: a breaking change
  with no changelog entry, a runbook step that cannot work, a wrong API contract.
- **Record checks left review (Chunk 02).** `chunk-ref-missing`, `governed-by-gap`, `suite-total-claim`,
  `change-fragment`, `late-requirement-record`, `retired-claim-survives` and the learnings rows no longer
  run at dispatch. The PR check still refuses a malformed change record and Stop still enforces the
  learnings size cap. The test-scope, test-clock and test-caching checks are unchanged. The `Retires:`
  field on a norm goes with the check that read it, which undoes the mechanism #641 was closed on: an
  amendment now corrects every copy of the old phrase itself. Two gaps are accepted: nothing checks that a
  `reopens:` value names a real scope, and learnings growth over the cap that was committed in a session
  with no recorded starting point is not caught at the boundary (Stop prints a note when that happens).
- **A fix with no test no longer blocks a verify round (Chunk 03).** It is an observation naming the fix.
  It was 59% of what verify rounds blocked on. A test deleted or weakened still blocks everywhere. An
  untested change that is not the fix of a finding still blocks too, in a verify round as in any other.

A review dispatched by an older version still consolidates, and old facts still load and count.

## Consumer note
A large or risky Critic review now runs two reviewers instead of three. Reviews no longer raise findings
about a build plan's file paths or norm list, a change fragment's format, late-requirement records or
retired phrases; the PR check still refuses a malformed change fragment. They also no longer ask
why a dependency or pattern was chosen (an unlisted dependency or an unrecorded architectural decision still
blocks), whether you investigated a change's consumers, about missing error handling or logging, about
collections that grow without limit, or whether a capability traces to a requirement. They still raise a
broad catch that logs nothing, a read whose cost grows with the data, and a new capability whose failure
nobody could notice. In a verify round, a fix with no test is an observation, not a blocker. `prawduct-hook verify-records` still runs, but `--chunk` and
`--scope` do nothing and will be removed in the next major version. A `Retires:` line on a norm is no
longer read, and a `prawduct:allow prawduct/retired-claim-survives` comment can be deleted.
