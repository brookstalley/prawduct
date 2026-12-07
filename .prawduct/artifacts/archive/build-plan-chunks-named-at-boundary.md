---
artifact: build-plan
version: 2
scope: chunks-named-at-boundary
branch: fix/1261-chunks-named-at-boundary
base: develop
working-branches: []
last_validated: 2026-11-30
depends_on:
  - artifact: data-model
  - artifact: api-contract
  - artifact: nonfunctional-requirements
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the refusal writes one inert guard-refusal fact, as exit 8 does today"
      - "authority fails closed; advice fails soft → conforms: an unnamed chunk stays open; a proposal that cannot be derived, or a plan with no open chunk, asks nothing and certifies nothing more"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → inapplicable because this is framework code"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the subject form has one constant, which the template test, the last-chunk step, the inference clause and the refusal all read; the subject grammar stays in `_CHUNK_COMMIT_RE`'s neighbourhood"
partition: serial — 01 and 02 both edit `plan_status.py`, 02 and 03 both edit `critic_mode.py`
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: a boundary review is told which chunks it certifies

## Goals

**Level:** High. **Response taken:** Proceed, citing #1261, #1268 and the owner's rulings of 2026-11-30.

**Problem, measured.** Replaying `chunk_states` over the archived plans of the local repos (read-only): of 131
chunks still open on 48 plans with a scoped review since 2026-11-01, up to 101 have a clean `final` or `cumulative`
of their scope naming no such chunk, and 16 have a subject the pattern cannot read. Built work is recorded unbuilt.

**Success.** A boundary review never silently certifies fewer chunks than the plan has open: the builder is told
the form before committing, the proposal and what it leaves out before dispatching, and is asked at dispatch only
when neither worked.

**Bound by:** #1082 (2026-10-27): no path credit on a span, an unnamed chunk needs `--chunks`. 2026-10-25: a
git-derived signal may arm a gate, never disarm one; `built` selecting `cumulative` over `chunk` only arms.

**Agent-originated (no owner ruling):**
- `--chunks proposed` takes the proposal as it stands: it skips the question, declares nothing and promises nothing.
  An earlier `--chunks none` promised that no chunk would be certified, which no flag controls (a range's subjects
  certify by span, #1082); three review rounds kept finding states where it did not hold, so it was removed.
- The ask names every open chunk, not only the ones a guess would pick: which are built is the builder's to say.
- Tried and removed in review: an exemption for a plan's later chunks, narrower than the ruling. It left built chunks
  unnamed without asking, which is #1261. The ask is as ruled; a builder shipping a part passes `--chunks`.
- A bracketed list names its chunks only when every item is one the plan declares, so `(Chunk 08, M7)` names none; the
  same rule lets `(Chunk A)` be read, closing the gap an earlier test pinned.
- #1268 is inference only: an explicit `chunk` or `final` stands. "Built" is what a whole-branch `cumulative` would name,
  so a file two chunks list cannot make the unbuilt one look built.
- A review's proposal walks the commit its dispatch captured, and inference walks HEAD; both walked the plan's
  `branch:`, another ref on a working branch. `built_not_done_notice`, the briefing and `plan status` still read the
  plan's branch: they render a plan, and gate nothing.
- The telling goes where the BUILDER reads. Decided mid-build: not the inference rationale, which the forked
  coordinator reads, and which would be recorded verbatim as `mode_chosen_by`.
- No ask on a plan that declares no `scope:` or no `branch:`: no review can certify its chunks, so naming changes nothing.
- The forked coordinator never answers the ask itself. It reports the printed lines and stops, because it did not
  build the chunks.
- The archive key stays `unbuilt_at_archive` (readers parse it); only its sentence changes.

**Ruled 2026-12-01 (owner):** `(Chunk 05, part 2)` names no chunk. A part says the chunk is not finished, and
crediting it would let a review of one part certify the whole chunk; the builder names the chunk on the commit that
completes it.

**Out of scope:** the per-release lane's `chunk` review, which still drops chunks its proposal leaves out; reviews that record no scope (22 plans, at least three of them covered by such reviews): traced in
#1261 and left open there.

## Build Chunks

### Chunk 01: The subject forms, and what the stamp claims

- **Description:** `(Chunk E2)` and `(Chunk 01, Chunk 02)` / `(Chunks 01, 02)` / `(Chunk 01 and 02)` name their
  chunks; the stamp says no review certifies the chunks rather than that they are not done.
- **Deliverables:** `plugin/lib/plan_status.py`; `plugin/lib/plan_archive.py`; `tests/test_chunk_state_table.py`;
  `tests/test_plan_archive.py`; `tests/test_plan_backfill.py`; `tests/test_handoff_parser_correctness.py`
- **Tests:** each form through `chunk_states` on a real repo, seen red; prose (`carried to Chunk 04`), another scope,
  and `(Chunk 05, part 1)` credit nothing.
- **Type:** code
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 01)`

### Chunk 02: Told before, asked at dispatch

- **Description:** the builder is told at each place it reads before dispatching: the subject form in the template's
  "Done when", `plan new`'s output and both last-chunk steps; `--chunks` in the Critic skill's argument hint and
  `building.md`'s Critic paragraph. `critic-begin` in `final`/`cumulative` with `--chunks` omitted and an open chunk unnamed refuses, exit 8; `--chunks proposed`.
- **Deliverables:** `plugin/lib/critic_mode.py`; `plugin/lib/critic_consolidate.py`; `plugin/bin/prawduct-hook`;
  `plugin/skills/critic/SKILL.md`; `plugin/templates/build-plan.md`; `plugin/methodology/building.md`;
  `.prawduct/artifacts/api-contract.md`; `tests/test_chunks_named_at_boundary.py`
- **Tests:** refusal writes no manifest or marker; each escape (`--chunks`, `proposed`, a complete proposal, no open
  chunk, no plan, `verify-resolutions`, the release span, the per-release lane, a plan no review can certify) dispatches; each line the
  refusal prints, pasted, certifies what it says; each place a builder is told carries the one form.
- **Type:** code
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 02)`

### Chunk 03: A fully built plan's clean tree is the boundary (#1268)

- **Description:** inference answers `cumulative` when every open chunk is built, the tree is clean and the last
  chunk is `Type: cumulative-final`, short plan or not, risk surface or not.
- **Deliverables:** `plugin/lib/critic_mode.py`; `plugin/skills/critic/review-cycle.md`;
  `tests/test_mid_plan_mode.py`; `.prawduct/changes/chunks-named-at-boundary.md`
- **Tests:** the #1268 state (short, risk surface) and a four-chunk plan answer `cumulative`; one unbuilt chunk, or a
  last chunk that is not `cumulative-final`, still answers `chunk`. Found mid-build: with an earlier chunk reviewed,
  extension deferral answered `deferred`.
- **Type:** cumulative-final
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 03)`, then `/prawduct:critic cumulative` and blocking findings resolved
