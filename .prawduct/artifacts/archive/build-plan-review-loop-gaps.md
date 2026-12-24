---
artifact: build-plan
version: 2
scope: review-loop-gaps
branch: fix/review-loop-gaps
base: develop
working-branches: []
last_validated: 2026-12-17
depends_on:
  - artifact: api-contract
governed_by:
  - artifact: api-contract
    dispositions:
      - "critic-begin exit codes keep their meanings → conforms (4 and 8 gain a case, no code changes meaning)"
      - "additive-first evolution → conforms (`--chunks none` is a new value of an existing flag; no key, flag or exit code is repurposed)"
      - "whole-surface semantic versioning → inapplicable, because no persisted schema changes and no per-subcommand version is introduced"
partition: serial — three small fixes, and the first two edit the same module
lifecycle: completed
archived: 2026-12-24
released_in: v3.14.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: three gaps v3.13 use found

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-17 (release readiness) in
`.prawduct/owner-rulings.md`, item (2).

**Why:** the release review of 2026-12-17 read sibling repos' evidence and found two ways the review
loop fails its own rules, plus an open upstream report (#1354). All three ship in v3.14.0.

1. **The budget is off without a plan.** A branch no plan claims ran 33 review rounds in under a day, 13
   of them `cumulative`, under a declared budget of 6: a dispatch with no scope was never counted.
   *Success:* such a branch's full rounds are counted and the next one past the budget is refused.
2. **A half-built chunk cannot be reviewed.** The Stop gate asks for a review of committed work; every
   way to dispatch one names the open chunk as reviewed, so the session had to waive the gate.
   *Success:* a review can say it completes no chunk, the gate accepts its coverage, and
   `plan status` leaves the chunk open.
3. **#1354.** The flaky-test advisory prescribes a title the Issues backend refuses when the test id is
   long, and an item filed under a shorter one stops counting once closed.
   *Success:* the advisory's own title passes the title lint, and is recognised open or closed.

**Decisions:**
- The unplanned unit is the branch: rounds that resolved no scope, recorded on this branch's name, inside
  the set `coverage.branch_review_ids` already calls this branch's. Rounds a plan's scope owns, and rounds
  a merged-in branch bought, are not charged. This replaces "a dispatch that resolves no scope is not
  budgeted" (owner ruling 2026-12-17). A detached HEAD names no branch, so there the count stays
  unavailable and nothing is refused.
- `--chunks none` is recorded with the fields that exist, `chunks: []` with `chunks_declared: true`, so no
  fact schema changes. It must also refuse span credit: a commit subject naming the chunk would otherwise
  complete it.
- The flaky title carries a short hash of the test's key. Matching the hash in a title works on every
  backend without reading closed bodies, which the Issues cache does not hold.

**Constraints:** no exit code changes meaning; a scoped dispatch's budget answer does not change.

## Verification Strategy

Tests beside each change, each seen red against the old code. The declared suite once, at the boundary.

## Build Chunks

### Chunk 01: the round budget counts a branch with no plan

- **Description:** `_round_budget_verdict` answers for an unresolved scope by branch.
- **Depends on:** none
- **Deliverables:** the verdict and its refusal text; the budget's descriptions (key doc, api-contract, review-cycle)
- **Tests:** an unplanned branch is refused at the ceiling; a scoped round, another branch's round and a detached HEAD are not charged
- **Acceptance criteria:** goal 1's success line
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. Committed as `fix(review-loop-gaps): … (Chunk 01)`

### Chunk 02: a review can complete no chunk

- **Description:** `--chunks none`, through dispatch, the fact, chunk state and the verify pass that follows.
- **Depends on:** Chunk 01
- **Deliverables:** the flag, both exit-8 refusals offering it, span credit refused, a verify pass inheriting "none"; its descriptions
- **Tests:** through to chunk state, with a commit subject that names the chunk; a verify pass over it; a later review still completes the chunk
- **Acceptance criteria:** goal 2's success line
- **Done when:**
  1. Acceptance criteria met; the chunk's inner-loop run passes
  2. Committed as `fix(review-loop-gaps): … (Chunk 02)`

### Chunk 03: a flaky test's title fits, and counts after it closes

- **Description:** #1354.
- **Depends on:** none
- **Deliverables:** the title builder and the matcher; the advisory text; the backlog skill and key doc
- **Tests:** a long id's title passes the issue title lint with an area prefix; a closed item titled that way counts; the old title still counts
- **Acceptance criteria:** goal 3's success line
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `fix(review-loop-gaps): … (Chunk 03)`, then `/prawduct:critic cumulative` run and blocking findings resolved
