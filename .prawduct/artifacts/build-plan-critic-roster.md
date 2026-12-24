---
artifact: build-plan
version: 2
scope: critic-roster
branch: chore/critic-roster
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: nonfunctional-requirements
  - artifact: architecture
governed_by:
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: one reviewer fewer per boundary review, less text for each that stays, and fewer verify rounds"
      - "proportionality ratchets both ways → conforms: controls whose findings were rarely real are removed on that evidence"
      - "review rigor is stage-keyed → amended by the owner's ruling of 2026-12-24: at `verify-resolutions` a fix with no test is an observation. The statement keeps its words and the ruling is recorded beneath it"
      - "state-file size threshold is advisory → conforms: the learnings cap still blocks at Stop, which is where the owner's 2026-09-24 ruling put it"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: what still blocks keeps its could-not-check rating"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no reviewer's access changes"
      - "local-first: governance coordination uses no network → inapplicable, because no call is added"
      - "the plugin writes nothing into a governed repo except its own state → inapplicable, because no write is added"
      - "Prawduct must never be specific to Python → conforms: the checks that stay are the ones already ruled"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here writes product code"
      - "goals and verification bind; prescribed method is advice → conforms: a plan's bookkeeping is method"
      - "every fact has one home → conforms: a record problem is reported by the gate that owns it, once"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning; persisted data is schema-versioned → conforms: old facts naming the third role, a dropped goal or a removed check still load, list and count"
      - "exit codes are the contract; message severity is a stable prefix vocabulary → conforms: no exit code changes"
      - "additive-first evolution → conforms: `verify-records` keeps its name, flags, exit codes and keys; `--chunk` and `--scope` change nothing and say so on stderr until a major version drops them"
partition: serial — one builder; the chunks share the review text and its size budgets
---

# Build plan: two reviewers, and records stay out of review

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-24 in `.prawduct/owner-rulings.md`
(the audit's deletions 1–6, run as #181: deletions only). This plan is decision 5.

**Why:** the third reviewer's warnings were product defects about 7% of the time. Of the record checks'
blocking results, at most 4% were real. "The fix has no test" was 59% of what verify rounds blocked on.

**Success:**
- A large or risky boundary review runs two reviewers, correctness and design.
- A departure from the owner's stated goals or a ruling still blocks, from the correctness reviewer.
- No review carries a finding about plan or change-record bookkeeping. A record that ships (a breaking
  change with no changelog entry, a runbook step that cannot work, a wrong API contract) is still one.
- A verify round no longer blocks because a fix has no test. The boundary review still does.

**What stays:** the verify round, the design reviewer, the paired native review, the test-determinism and
test-caching checks (each separately ruled by the owner; they read code, not records), "a test deleted or
weakened" as a blocker at every stage, and every gate outside review.

**Constraints:** deletions only, no new backlog items. A review dispatched by the old version and
consolidated by the new one still completes: the roster is read from its own manifest.

**Inferred, then confirmed by the owner:** Goals 5 and 6 go with the role that held them, in every mode, except the goals-and-rulings
check. `retired-claim-survives` goes with the other record checks, although a 2026-11 ruling closed #641
by pointing at it; it has raised nothing in this repo's store. The `Retires:` field it read goes with it:
an amendment now corrects every copy of the old phrase itself. Goal 6's one bullet that kept finding real
defects, a new capability with no way to detect its failure, stays in Goal 5 and still blocks. The owner
said yes to all three on 2026-12-24 (`.prawduct/owner-rulings.md`).

**Level:** High.

## Verification Strategy

Each chunk drives the real `critic-begin` and `critic-consolidate` on a fixture repo, on `develop` and on
this branch, and compares the manifest's roster and the recorded findings. Conditions in code that stays
are forced both ways on both versions, to find any check only a deleted test made. The declared suite
runs once, at the boundary.

## Build Chunks

### Chunk 01: two reviewers

- **Description:** the coordinator roster is `correctness` and `design`; Goals 5 and 6 and the Records Pass
  go. The goals-and-rulings check moves to the correctness reviewer's boundary-only reconciliation step
  (Goal 2 would load it onto every mid-build review), and "a record that ships" becomes one bullet in Goal 4.
- **Depends on:** none
- **Deliverables:** `plugin/lib/critic_consolidate.py`, `plugin/agents/critic-reviewer.md`,
  `plugin/skills/critic/`, the token table's retired `scope-trace` instruction
- **Tests:** a risky cumulative dispatches two roles; a three-role manifest still consolidates; the
  goals-and-rulings check is in the correctness reviewer's goals; the size budgets come down
- **Acceptance criteria:** the reviewer text and the plugin both shrink
- **Done when:**
  1. Acceptance criteria met and committed as `chore(critic-roster): … (Chunk 01)`

### Chunk 02: record checks leave review

- **Description:** `chunk-ref-missing`, `governed-by-gap`, `suite-total-claim`, `change-fragment`,
  `late-requirement-record`, `retired-claim-survives` and the learnings rows are no longer review findings.
  A check no gate reads any more is deleted; the learnings cap stays with Stop, the change record's form
  with the PR check.
- **Depends on:** Chunk 01
- **Deliverables:** `plugin/lib/record_lint.py`, `plugin/lib/retired_claims.py`,
  `plugin/lib/late_requirements.py`, the guides that name them
- **Tests:** a fixture with each record problem raises none of them in a review; the PR check still refuses
  a malformed change record; Stop still blocks an over-cap rules file that grew; the determinism and
  caching checks still reach the review at their severities
- **Acceptance criteria:** no guide says a review checks a record's form
- **Accepted costs:** nothing checks that a `reopens:` value names a real scope. Learnings growth over the
  cap, committed in a session with no `.session-base-tree`, is no longer caught at the boundary; Stop
  prints a note when it cannot measure from the session's start.
- **Done when:**
  1. Acceptance criteria met and committed as `chore(critic-roster): … (Chunk 02)`

### Chunk 03: a fix with no test does not block a verify round

- **Description:** at `verify-resolutions` a fix with no test is an observation naming the fix. `chunk` and
  `cumulative` are unchanged, and so is a test deleted or weakened. An untested change that is not the fix
  of a prior finding still blocks at verify.
- **Depends on:** Chunk 02
- **Deliverables:** the verify directive in `plugin/lib/critic_consolidate.py`, the native rating text in
  `plugin/lib/native_review.py`, the norm's Amended line, the guides that list the set
- **Tests:** the verify directive and the inner set differ by exactly this one exception
- **Acceptance criteria:** the two lists cannot drift apart unnoticed
- **Accepted cost:** a fix made after the last `cumulative` can merge with no test, on an observation alone
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(critic-roster): … (Chunk 03)`, then `/prawduct:critic cumulative` run and blocking
     findings resolved
