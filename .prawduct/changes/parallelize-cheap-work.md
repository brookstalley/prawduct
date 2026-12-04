---
schema: 1
type: governance
scope: parallelize-cheap-work
date: 2026-12-03
title: Agents overlap cheap-to-redo work instead of waiting out the suite and the Critic
---
Agents held housekeeping — the change-log fragment, the PR description, release notes, backlog
updates — until a 30–60 minute suite and Critic round landed, because prawduct's own rules made
that the cheaper path (owner ruling 2026-12-03, "parallelize cheap-to-redo work").

### Chunk 01: non-judgeable drift consolidates

`critic-consolidate` no longer refuses a review whose working tree moved only in paths that need
no review coverage (`coverage_algebra.is_judgeable_path` false: everything under `.prawduct/`,
build plans included, and unprotected prose). The drift is written into the review fact as
unattested and shown by the PR hygiene check's `review-tree-changed` line. Judgeable drift still
refuses until `--tree-changed-by-builder`, and the refusal now names which paths need it.
`review-cycle.md`, `building.md` and `/prawduct:pr` Step 2 tell the agent to do that prep while
the review runs, the PR description included.

### Chunk 02: Principle 27, Parallelize When Rework Is Cheap

A new principle in Governance and Stance: overlap work when the chance a pending result
invalidates it, times the cost of redoing it, is less than the wait it removes — bounded by "a
failed thread damages no other" and by Principle 15. The digest roster carries it; the release
runbook overlaps Phase 1's preview and headline draft with a Phase 0 suite run; `delegation.md`
names its default as this principle applied.

## Consumer note
Agents now write the change record, PR description and release notes while the suite and the
Critic run instead of after, and a review no longer refuses to record because those files moved
under it — only a code, test, config or governance-prose change still needs the builder's
attestation. New Principle 27, Parallelize When Rework Is Cheap.
