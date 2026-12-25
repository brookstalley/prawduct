---
artifact: build-plan
version: 2
scope: pair-first-verify
branch: chore/pair-first-verify
base: develop
working-branches: []
last_validated: 2026-12-25
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: a verify round whose anchor's mode cannot be read still pairs, so an unreadable fact never ends the measurement"
      - "Prawduct must never be specific to Python → inapplicable, because no check reads product code"
      - "every fact has one home → conforms: `native_review_pairing` stays the one place a pairing is decided, and docs/project-state-keys.md states the rule"
      - "the plugin writes nothing into a governed repo except its own state; local-first → conforms: nothing new is written and no network call is added"
      - "an independent reviewer never mutates the session it reviews; Prawduct never implements; method is advice → inapplicable, because none of those surfaces change"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: a later verify round no longer waits up to five minutes for a native list"
      - "proportionality ratchets both ways → conforms: a control is narrowed where its findings per round did not fall and its loop did not end; the first verify round keeps it"
      - "review rigor is stage-keyed → conforms: no severity changes; only which rounds the second instrument reads"
      - "state-file growth is an advisory → inapplicable, because no state file is involved"
  - artifact: observability-strategy
    dispositions:
      - "text emitted into a governed product names no prawduct-internal identifier → conforms: the dispatch note names review modes, which are the CLI's own words"
      - "severity prefixes and channel split; single ledger writer → inapplicable, because neither changes"
partition: serial — one builder, one predicate
---

# Build plan: only the first verify round after a boundary or chunk review pairs the native review

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-25 in `.prawduct/owner-rulings.md` (ask 1) and #1372,
whose checkpoint this decides in part and early.

**Why:** since 2026-12-23 every `verify-resolutions` round on a development build pairs the native review, and a native
BLOCKING gates the round. On 151 paired verify rounds in four product repos the native review raised 202 blocking
findings to the Critic's 10, almost all on the lines the fix changed, and the count per successive round did not fall. A
branch ran a median of three more rounds after a gating one. The findings are mostly real, so the pairing is kept where
it buys most: on the first fix round.

**Success:** on a development build, a `verify-resolutions` round whose verified review is a `cumulative`, `chunk` or
`final` review pairs as before. One whose verified review is itself a `verify-resolutions` round does not pair, says why
at dispatch, and is otherwise an ordinary verify round. `cumulative` and `chunk` rounds are unchanged.

**What stays:** the opt-out key, the released-build rule, the rating and gating of a paired round's native findings, and
how a later verify round checks the fixes to them: they are findings of the earlier round's fact like any other.

**Constraints:** one decision point. No new key, fact field or telemetry: #1372 reads the new shape from what review facts
already hold (mode, the review each verifies, and whether a `native` block is present).

**Tradeoff accepted (owner, 2026-12-25):** defects a second or later fix introduces are no longer read by the native
review before the next paired boundary review (a repeat boundary review that carries files forward does not pair). In simulation over the trial's rounds the shape keeps 58 of the 72 blocking
findings raised on rounds that would have happened anyway. The simulation used the data that suggested the shape.

**Inferred:**
- A verify round after a `final` review still pairs. The ruling named `cumulative` and `chunk`; the rule built is "the
  review this round verifies is not itself a verify round", which leaves everything the ruling did not name as it was.
- A later verify round's dispatch says in a note why it did not pair, as a development build's unpaired `cumulative` does.
- The audit's suggestion that a native finding outside product source never gates is not built: the owner was not asked.
- The rule reads only the verified review's mode, which is wider than the ruling's "the same run of fixes" in two ways the
  review named. Work dispatched as a verify round after a verify round that left nothing open does not pair. And a first
  verify round that closed with its native list unread still ends the pairing for the rounds after it. Both follow the
  ruling's words; #1372's checkpoint should count unread first rounds apart from first rounds that found nothing.

**Level:** Medium.

## Verification Strategy

The predicate is tested directly for each kind of verified review. One test runs the real dispatch twice on one branch:
the first verify round after a rated `cumulative` carries a `native_review` block, and the verify round after that one
carries none and a note. The declared suite runs once, at the boundary.

## Build Chunks

### Chunk 01: a verify round that follows a verify round does not pair

- **Description:** `native_review_pairing` takes the review a verify round verifies and answers "not paired" when that
  review is itself a verify round; the dispatch passes it and adds the note.
- **Depends on:** none
- **Deliverables:** `plugin/lib/critic_consolidate.py`; `plugin/docs/project-state-keys.md`; the pairing tests'
  module docstring; `.prawduct/changes/pair-first-verify.md`
- **Tests:** in `tests/test_native_review_pairing.py`: the predicate for a verify round after each of `cumulative`,
  `chunk`, `final` and `verify-resolutions`, and with no readable mode; the dispatch on a second verify round
- **Acceptance criteria:** the success line above
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(pair-first-verify): … (Chunk 01)`, then `/prawduct:critic cumulative` run and blocking findings
     resolved
