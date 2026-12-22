---
artifact: build-plan
version: 2
scope: narrow-verify
branch: fix/1277-narrow-verify
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: api-contract
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the recorder writes one test-run fact; the precondition only reads"
      - "authority fails closed; advice fails soft → conforms: the relief applies only when every condition holds; a capped, degraded, older-session or partially cleared record still refuses"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: one fact in the shared store"
      - "never specific to Python → conforms: the narrow run is any runner's JUnit report, ingested; no runner is invoked"
      - "prawduct guides and reviews; it never implements → inapplicable because this is framework code"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the relief's conditions live in one gates function the precondition and the refusal's hint both read"
partition: serial — one chunk; the recorder flag and the precondition share the fact's shape
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: a fixed failing test clears the verify pass without a whole-suite rerun

## Goals

**Response taken:** Proceed, citing #1277, its triage comment of 2026-12-02 and the owner's yes the same day
(`.prawduct/owner-rulings.md`).

**Product.** After a review finds a failing test and the builder fixes it, `verify-resolutions` refuses (exit 7)
until a whole-suite record lands: two extra whole-suite runs in one session for a one-test fix (#1277). The fix
lets a narrow run of the previously failing tests, on the fixed tree, clear that refusal for the verify pass only.
The whole suite stays owed at the PR boundary, where it already runs once.

**Architecture.** The narrow run is a JUnit report the builder produces with their own runner, ingested with
`test-evidence record --narrow --from-junit <report>`. Runner-neutral: the saved failing ids carry no command
index, so a recorder-run rerun could not pick the right template on a product with several suites.

**Constraints.** `test-status`, `.test-evidence.json`, the PR's coverage gate and every other reader of the
verdict are unchanged. The relief is read only by the verify-resolutions precondition.

**Decisions made mid-build:**
- `--narrow` reuses the scratch-worktree path (`_record_narrowed_run`: one `narrowed: true` fact, no write-ahead
  void, no `.test-evidence.json` write) and adds `cleared`: the saved failing ids the report shows passing.
  Confirmed by the owner 2026-12-02 (the triage comment proposed a recorder-run selection; the command-index gap
  moved it to ingest).
- The relief requires the saved record to be from this session, not degraded, and to list every failure
  (`failed_tests` not capped). Each is a case where "only the failures are stale" cannot be shown.
- Found mid-build: the reviewer's protocol rates failures in evidence as BLOCKING, so a dispatched verify pass would
  have reported what the relief cleared. `test-status` prints `narrow-cleared:` after its stale verdict, and the
  protocol's failing-evidence rule (both carriers) says none in `verify-resolutions` after it: +6 tokens per review,
  a declared raise. The `review-cycle.md` sentence first drafted was cut: the exit-7 message carries the route.
- From the cumulative review (rev-20261202T161118Z-8f714b9a): `--narrow` bypasses only the `partial` scope refusal; a
  narrow fact clears only from after the record it clears; a pass on retry clears nothing; a --narrow that records
  nothing exits non-zero and the recorder names what it left uncleared; `test-status` no longer lists a --narrow fact
  as a delegate run. The verify reviewers' directive (`VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`) and the inner BLOCKING
  set are a norm (`nonfunctional-requirements.md`), so rather than reword the set, the dispatch records
  `narrow_cleared` in the manifest and renders `NARROW_CLEARED_DIRECTIVE` after it only then — no other review pays.

**Level:** High.

**Out of scope:** #1096's narrow overlay (a ledger-wide composition); a recorder-run `--narrow` selection.

## Build Chunks

### Chunk 01: `record --narrow`, and the verify pass reads it

- **Description:** `test-evidence record --narrow --from-junit <report>` appends a narrowed fact carrying
  `cleared`, accepts a narrowed scope record, and leaves the saved record untouched. `gates.narrow_clearance`
  answers whether such a fact met this tree and cleared every failure the session's record holds; the
  verify-resolutions precondition dispatches on it, and the exit-7 refusal names the route when the record's only
  problem is failing tests.
- **Deliverables:** `plugin/bin/prawduct-hook`; `plugin/lib/gates.py`; `plugin/lib/critic_consolidate.py`;
  `plugin/skills/critic/goals-1-3.md`; `plugin/skills/critic/review-protocol.md`;
  `.prawduct/artifacts/api-contract.md`; new `tests/test_narrow_verify.py`; `tests/test_reviewer_payload_budget.py`;
  `tests/test_v5_methodology.py`; `.prawduct/changes/narrow-verify.md`
- **Tests:** the relief dispatches; each missing condition still refuses (an id not cleared, a fact on another
  tree, a capped list, a degraded record, an earlier session's record, a narrow report with a failure); `--narrow`
  writes no `.test-evidence.json` and leaves `test-status` stale; `--narrow` without `--from-junit` is refused.
- **Type:** cumulative-final
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved
