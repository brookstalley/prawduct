---
schema: 1
type: feature
scope: review-gates-native-rating
date: 2026-12-23
title: The paired native review rates its findings, and the ones it rates BLOCKING gate
closes: [brookstalley/prawduct#1363]
---
#1355 decision 2 (`documentation/issues/1355-design.md`; owner rulings 2026-12-23), built in four
chunks of `build-plan-review-gates-native-rating.md`.

### Chunk 01: the wrapper rates its own findings
After the native `/code-review` lands, its wrapper runs `native-review brief`. The brief prints each
native finding beside the Critic's items and the rule they are rated by. The wrapper writes a rated
list: BLOCKING or observation, and which Critic item each one duplicates. `native-review submit`
checks that list and puts it into the round.

### Chunk 02: the round waits for the rated list
Once every Critic reviewer has reported, consolidation waits up to five minutes for the rated list,
so whichever lands last consolidates the round. Past the limit, the round closes without the list
and records that it was not read (`critic-consolidate --without-native` closes it early). The fact's
`native` block records how the list was rated and how long the round waited. An inner round names
only native items rated BLOCKING; a boundary round points to the whole rated list.

### Chunk 03: calibration
Opus raters standing in for the wrapper rated a sample of #1130's paired reviews. Their ratings were
compared with #1130's blind verdicts (`.prawduct/research/native-review-rating/`). The owner then
ruled that native BLOCKING gates, at both stages.

### Chunk 04: native BLOCKING gates, and every correctness round pairs
A native item rated BLOCKING is a BLOCKING finding of the round (`source: native`, its own `R-n`).
The coverage gate holds the round until a verify pass resolves it, as it does for a Critic finding.
If the native item duplicates a Critic BLOCKING finding, it only annotates that finding. On a
development build, every `chunk` and `verify-resolutions` review now pairs, in place of the
one-in-six sample. The owner ruled this a trial whose cost per round is recorded.

## Consumer note
Nothing changes on a released build: only development builds pair a native review. On a development
build:

- Every correctness review starts the host's native review beside the Critic.
- The round can wait up to five more minutes for the native rated list.
- A native finding rated BLOCKING blocks the review like a Critic BLOCKING. Clear it the same way:
  fix it, then `/prawduct:critic verify-resolutions`.
- To opt a repo out, set `native_review_pairing: false` in `project-state.yaml`.
