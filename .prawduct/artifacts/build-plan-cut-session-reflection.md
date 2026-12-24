---
artifact: build-plan
version: 2
scope: cut-session-reflection
branch: chore/cut-session-reflection
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: one gate is removed whole; no remaining gate loosens"
  - artifact: nonfunctional-requirements
    dispositions:
      - "proportionality ratchets both ways → conforms: a control whose output nothing reads is removed"
  - artifact: api-contract
    dispositions:
      - "additive-first evolution → conforms: a `reflection` key in `.gates-waived` stays accepted and is named as retired"
partition: one Opus delegate in an isolated worktree builds chunk 01; the coordinator integrates, reviews and governs
---

# Build plan: the session reflection goes

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-24 in `.prawduct/owner-rulings.md`
(the audit's deletions 1–6, run as #181: deletions only). This plan is decision 3. It settles #908
(does the reflection gate earn its cost) and makes #1070 (a new episode format) moot.

**Why:** sessions are made to write a reflection and nothing uses it. Over 30 days, 62% of consumer
sessions wrote one; about 2% of those carried to the next session were used, against 41% for forward
notes; and rules or backlog items were no more likely near a reflection than at random points in the
same sessions.

**Success:** no hook, guide or skill asks for, grades, carries or reads a session reflection, and
forward notes work exactly as before.

**What stays:** finding a root cause when something goes wrong, writing a product rule that was earned,
filing framework friction upstream, and the forward notes. Principle 18 keeps its practice; only the
file, its gate and its handoff section go.

**Constraints:** deletions only, no new backlog items (#181). A leftover `.session-reflected` in a
consuming repo stays git-ignored and is removed at its next session boundary.

**Tradeoff accepted:** the few reflections that did help a next session (3–4 found in 30 days) are lost
unless the agent puts the fact in its forward notes, which is where the guides now send it.

**Inferred:** principle 22's clause "every work boundary gets a reflection" goes with the mechanism. The
principle texts are the owner's, so the pull request shows both wording changes.

**Level:** High.

## Verification Strategy

`git grep` for the mechanism's names over shipped code and prose returns only the retired-key entry, the
ignore and cleanup entries, and history. The Stop hook is run for real on a session that changed code
and wrote no reflection. The declared suite runs once, at the boundary.

## Build Chunks

### Chunk 01: the gate, the file and the handoff section go

- **Description:** delete the reflection gate on both hosts, the shape grader, the handoff's section and
  its delivery states, the previous-session warning, and every instruction to write the file.
- **Depends on:** none
- **Deliverables:** `plugin/bin/prawduct-hook`, `plugin/lib/gates.py`, `plugin/lib/briefing.py`,
  `plugin/lib/stage_line.py`, `plugin/lib/host.py`; the methodology guides, digest, `AGENTS.md` and
  principles; the strategy artifacts that describe the mechanism
- **Tests:** `tests/test_reflection_gate.py` goes, except any test of the work span the Critic gate still
  reads, which moves; a session that changed code with no build plan is not blocked; a leftover file is
  removed at the boundary; a `reflection` waiver key is named as retired
- **Acceptance criteria:** the success line above; plugin Python and shipped prose both shrink
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(cut-session-reflection): … (Chunk 01)`, then `/prawduct:critic cumulative` run
     and blocking findings resolved
