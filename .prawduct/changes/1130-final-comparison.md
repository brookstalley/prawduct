---
schema: 1
type: chore
scope: 1130-final-comparison
date: 2026-12-23
title: The native-review comparison's final blind check, and the owner's decision to cede no goal
closes: [brookstalley/prawduct#1130]
---
Adds the tooling for #1130's final blind check of the Critic against the host's native review.
`sample.py` draws a stratified sample of the blind sheet, by stage, item type and source.
`join.py --weights` weights the verified sample back to the whole sheet and gives each goal's
shares bootstrap intervals. The random source is passed in, so the tests stay cacheable. A goal
missing from some resamples reports how many resamples its interval covers. A stratum with no
answers is named, an item without a tree is never carried or sorted, and a missing `--repo`
refuses rather than giving a silent census.

The owner ruled on 2026-12-23 that the Critic cedes no goal: the native review joins it as a
correctness instrument under #1355's accepted design. The decision, the table and the reasoning
are posted on #1130 and recorded in `.prawduct/owner-rulings.md`.

## Consumer note
none: research tooling and an owner ruling in prawduct's own repo; installed behaviour is unchanged.
