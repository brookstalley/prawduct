---
artifact: build-plan
version: 2
scope: evidence-read-cost
branch: perf/evidence-read-cost
base: develop
working-branches: []
last_validated: 2026-12-25
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: an unreadable or half-written store reads exactly as it did, and a reused parse is used only while the file's bytes are equal, so a gate never answers from a stale store"
      - "Prawduct must never be specific to Python → inapplicable, because no check reads product code"
      - "every fact has one home → conforms: the store is still the one home of every fact; the kept parse is process memory, written nowhere"
      - "the plugin writes nothing into a governed repo except its own state; local-first → conforms: nothing new is written, and one git process per command is removed, none added"
      - "an independent reviewer never mutates the session it reviews; Prawduct never implements; method is advice → inapplicable, because none of those surfaces change"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: the Stop hook, session start and the PR hygiene check each lose the repeated parses of the store"
      - "proportionality ratchets both ways; a control emits its yield observably → conforms, with less than before: no control is added or removed. The record check's raw results on the fact were how that control's yield was recorded, and a test said so. After Chunk 02 what a check fired on is still a query over the store (an entry with `source: record-lint`); a run that found nothing, and a result a verify round dropped, leave no trace. The owner ruled the cut on 2026-12-25 with the loss stated as what that check said at an old review; the link to this norm was found afterwards and reported to the owner"
      - "state-file growth is an advisory → inapplicable, because the store's size and its advisory are unchanged"
      - "review rigor is stage-keyed → inapplicable, because no review's severity or scope changes"
  - artifact: observability-strategy
    dispositions:
      - "text emitted into a governed product names no prawduct-internal identifier → inapplicable, because no emitted text changes"
      - "severity prefixes and channel split; single ledger writer → inapplicable, because neither changes"
      - "a gate's block gives an agent what it needs to act on it or to report the gate as wrong → inapplicable, because no block's text changes"
  - artifact: data-model
    dispositions:
      - "verdicts are computed from the append-only fact ledger, never from mutable model-written state → conforms: the reused parse is the ledger's own bytes, kept only while they are unchanged, and no verdict reads anything else"
      - "facts are immutable and append-only → conforms: no stored fact is edited or removed. New review facts stop carrying one field nothing reads, old facts keep theirs, and a suite-wide guard fails a test whose code edits a fact it was handed"
      - "derived views are disposable and never authoritative → conforms: the kept parse is process memory, written nowhere, and a gate cannot read it stale because it is reused only while the file's bytes are equal"
      - "a fact from a newer schema is surfaced as a loud block, never dropped → conforms: no envelope schema moves, and a newer-schema line reads as it did, which the answer-equality tests pin"
      - "a governance document reaches a terminal state; backlog title rules; two stores, two lifetimes; backlog store selection → inapplicable, because none of those surfaces change"
partition: 01, 02 delegated — one Opus-class delegate at high effort in an isolated worktree; the coordinator integrates on this branch
---

# Build plan: a command parses the evidence store once

## Goals

**Response taken:** Proceed, citing #1398 and the owner's instruction of 2026-12-25 in `.prawduct/owner-rulings.md` ("Please
launch another opus/high subagent to triage and address the recent incoming issue for evidence store size"). The owner said
to triage and address it. The split below is the coordinator's reading of "address", recorded there as such.

**Why:** the evidence store only grows and every gate parses all of it. Triage found the larger cost was repetition: one
command parsed the whole store several times, seven for the Stop hook, six for the PR hygiene check, five at session start,
and started a git process each time to find the same file.

**Success:** within one process the store is parsed once and its location found once, and every caller gets the answer it
got before. A reused parse is used only while the file's bytes are unchanged; when the file has only grown, only the new
lines are parsed. Nothing stored changes: the file's format, its location, the facts in it and what `evidence sync` carries.

**What this plan does not do:** bound what a single read costs as the store grows. That changes how the store is laid out,
and it is a design the owner decides from: `documentation/issues/1398-design.md`, which this branch carries. The owner
decided on 2026-12-25 (`.prawduct/owner-rulings.md`): the archive of settled reviews is not built now; revisit when a store
reaches 100 MB or one parse takes half a second. #1398 stays open at `design` after this merges.

**Also decided by the owner that day:** new review facts stop carrying the record check's results (Chunk 02). They are 5% of
this repo's store and no code reads them there. The loss, stated when asked: what that check said at an old review can no
longer be asked of new facts.

**Constraints:**
- Identical answers, shown on fixtures covering every fact kind, malformed lines, a newer-schema line and duplicates, and
  once against a copy of this repo's real store.
- Never stale: an append from this process or another, a same-size rewrite, a truncation and a deletion are all noticed.
- No new file on disk, no heavy import on a hot path.

**Tradeoff accepted:** callers now share the parsed facts, so a caller that wrote to one would corrupt it for the rest of the
process. The docstring says read-only, and a suite-wide guard fails any test whose code mutates a fact it was handed. A hook
run as a real child process is outside that guard.

**Inferred at first, then ruled by the owner on 2026-12-25** ("Keep the change in 1406", `.prawduct/owner-rulings.md`):
- Remembering the store's location is in scope, as the same kind of fix. What is remembered is that git agreed with a
  reading of the disk, and the disk is re-read on every call. Its limit: if git starts refusing a repository partway through
  a process, the path is still returned, and the next real git call meets the refusal.

**Level:** High for the reused parse; Medium for the location memo, whose key is subtle. The review reading its tests against
git's own answers is what would raise it.

## Verification Strategy

Answer-equality tests that the old reader also passes, parse-count and git-call-count tests, and staleness tests for each
way the file can change under a process. The suite-wide mutation guard was shown red with a deliberate write. Timings are
measurements reported in #1398, never assertions. The declared suite runs once on this branch, at the boundary.

## Build Chunks

### Chunk 01: one parse and one location lookup per process

- **Description:** `read_facts` keeps the last parse for the life of the process and reuses it only while the bytes are
  equal, parsing only appended lines when the file grew; `store_path` skips git when git has already confirmed the same
  reading of the disk; the shared conftest fails a test whose code mutates a fact it was handed.
- **Depends on:** none
- **Deliverables:** `plugin/lib/evidence.py`; `tests/test_evidence_store.py`; `tests/conftest.py`; `tests/_hook_inproc.py`;
  `tests/test_conftest_guards.py`; `tests/test_evidence_notes.py`; `.prawduct/changes/evidence-read-cost.md`;
  `documentation/issues/1398-design.md` (a design, nothing built from it)
- **Tests:** as in the verification strategy
- **Acceptance criteria:** the success line above
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once on this branch and is recorded (the boundary run)
  2. Committed as `perf(evidence-read-cost): … (Chunk 01)`, then `/prawduct:critic cumulative` run and blocking findings
     resolved

### Chunk 02: a review fact no longer carries the record check's results

- **Description:** consolidation stops copying `record_lint` from the live review's manifest onto the fact it appends. The
  manifest keeps it while the review is live. Old facts keep the field; nothing rewrites the store.
- **Depends on:** none
- **Deliverables:** `plugin/lib/critic_consolidate.py`; the documents that describe the field
  (`.prawduct/artifacts/data-model.md`, `.prawduct/artifacts/architecture.md` § The Critic Data Plane);
  `tests/test_critic_consolidate.py`; `.prawduct/changes/evidence-read-cost.md`; `documentation/issues/1398-design.md`
  (the owner's decisions recorded beneath the proposals); the module docstring of `plugin/lib/record_lint.py`, which the
  coordinator corrects on this branch because the delegate's worktree predates another branch's edits to that file
- **Tests:** a consolidated review's fact has no `record_lint`; an old fact that has one still reads
- **Acceptance criteria:** an audit of every reader of the field on a fact, code and skill prose, finds none; both tests pass
- **Done when:**
  1. Acceptance criteria met
  2. Committed as `perf(evidence-read-cost): … (Chunk 02)`; reviewed with Chunk 01 in the one cumulative review

## Decisions made at the boundary review (2026-12-25, `rev-20261225T210556Z-421ad870`: 0 blocking, 1 warning, 4 observations)

The paired native review found nothing. Fixed before the PR, as one commit:
- A record-check entry carries its check's slug in a field of its own, and a merged entry keeps where it came from (O-1).
  The disposition above said what a check fired on is still a query over the store; the review found the slug only inside
  a title, and the source lost when a reviewer raised the same thing. This makes the disposition true.
- Two descriptions of how the store is read say what is true now (O-4).
- The design says its revisit trigger has no reader, and that the 50 MB advisory is the signal to re-measure (O-2).

Put to the owner, because it is scope the coordinator inferred (R-1): remembering the store's location. Its limit is in the
Goals above. No defect was found in it.
The owner answered the same day: "Keep the change in 1406". R-1 is accepted on that ruling, and the Goals line is no longer
an inference.

Accepted as it is: the common-directory reading lives in the evidence module, so two backlog helpers still ask git each
call (O-3). Moving it behind `gitstate` belongs with the Stop latency work on #1401.
