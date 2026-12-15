---
schema: 1
type: fix
scope: stale-evidence-pr-gate
date: 2026-12-15
closes: [brookstalley/prawduct#1356]
title: The PR gate refuses stale test evidence, and a review no longer rates it a WARNING
---
The owner ruled on 2026-12-15 (`.prawduct/owner-rulings.md`, "review lanes, stale evidence, #1354",
item 2). A cumulative review rated stale or missing suite evidence a WARNING, and the PR flow ran the
suite only because the `/prawduct:pr` skill told the agent to. Nothing refused a PR on stale evidence.
In one governed product, 45 review findings since 2026-11-20 were stale-evidence warnings, and each
cost a suite run and often another review round. Recording a run writes only `.prawduct/` state, so
it never needed a review.

- `check-pr-hygiene` has a refusing result, `test-evidence`: the saved run does not vouch for this tree
  by `test-status`'s own verdict, and the line carries `test-status`'s remedy (record a run, or wait
  for the one in flight). A doc-only branch owes no run, by the predicate `check-pr-doc-only` answers.
  A red run is the warning `test-evidence-red`, not a refusal: the review rates failures BLOCKING
  and waives the ones the base already had, which this check cannot see.
- The Critic protocols (`review-protocol.md`, `goals-1-3.md`, the coordinator step in `SKILL.md`) rate
  stale or missing evidence an observation at every stage. Test failures stay BLOCKING.

## Consumer note
`/prawduct:pr` now refuses to open a PR when `prawduct-hook test-status` says the suite evidence is
stale or missing, unless the branch is doc-only. Record a run (`prawduct-hook test-evidence record`)
and re-run the check; recording moves no tree, so no review round follows. Reviews no longer report
stale evidence as a warning.
