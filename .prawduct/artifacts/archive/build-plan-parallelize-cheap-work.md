---
artifact: build-plan
version: 2
scope: parallelize-cheap-work
branch: feat/parallelize-cheap-work
base: develop
working-branches: []
last_validated: 2026-12-03
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: the drift check still refuses judgeable drift and an unverifiable tree, and fails closed toward attestation for a path it cannot place"
      - "an independent reviewer never mutates the session it reviews → exception, owner-ruled 2026-12-03 (option b): a reviewer's write to a non-judgeable path now consolidates; it is recorded in the review fact as `attested: false` and surfaces as `review-tree-changed` at the PR hygiene check. Narrowed by the builder (review rev-20261204T043722Z-da3a5a8b, native finding): `.claude/settings.json` and `.prawduct/project-state.yaml` still need attestation, since a reviewer write there re-arms its harness or switches a gate — outside what the ruling weighed"
      - "every fact has one home → conforms: the free-write set is `coverage_algebra.is_judgeable_path`, read, not restated"
      - "local-first, no network, no daemon → conforms: a path classification over two local trees"
      - "the plugin writes nothing into a governed repo but its own state → conforms: consolidation writes only the review fact it already wrote, with the drift recorded on it"
      - "never specific to Python → conforms: the free set is classified by path, never by language or content"
      - "prawduct guides and reviews; it never implements → conforms: governance mechanism and prose only"
      - "goals and verification bind; prescribed method is advice → conforms: Principle 27 states a test (expected rework against time saved) and two bounds, not a prescribed order of steps"
partition: serial for the build (each chunk is small and the prose cites the mechanism); the principles-roster audit runs in parallel as one read-only Opus delegate, integrated by the main session
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: overlap work whose rework is cheap

## Goals

**Level:** High. **Response taken:** Proceed, on the owner's ruling of 2026-12-03
(`.prawduct/owner-rulings.md`, "parallelize cheap-to-redo work" and its answers).

**Product.** Agents stop holding housekeeping — the change-log fragment, the PR body, release
notes, backlog updates — until a 30–60 minute suite + Critic round lands. They overlap any work
whose expected rework (chance it is invalidated × cost to redo) is smaller than the wall clock it
saves, provided a failed thread cannot damage the others.

**Architecture.** One mechanism change and prose. `critic_consolidate` stops refusing a review
whose tree drifted only in non-judgeable paths (the set `coverage_algebra.is_judgeable_path`
already frees after a review): the drift is written into the review fact as unattested. A new
numbered principle states the rule; the guides that sequence the wait (review-cycle prep, the
build cycle's Critic paragraph, `/prawduct:pr` Step 2, the release runbook) are rewritten to
overlap.

**Ruled 2026-12-03:** option (b) — build plans and every other non-judgeable path included; the
owner accepts that a plan can move under its own review. A new numbered principle, not an
amendment. The roster is audited for obsolete or combinable principles; merges are proposed to
the owner, not made unilaterally.

**Inferred:** the principle's name, "Parallelize When Rework Is Cheap", from the owner's
"maximize parallelism when cost is low" (the cost meant is the cost of a thread's rework).

**Out of scope:** making heavy test runs concurrent (machine contention is the case the principle
names as not cheap); any change to what a reviewer reads.

## Build Chunks

### Chunk 01: non-judgeable drift consolidates

- **Description:** `drift_needing_attestation` classifies drift; consolidation records
  records-only drift unattested and refuses only on judgeable drift, naming which paths need the
  flag; the directive, `review-cycle.md`, `building.md` and `/prawduct:pr` Step 2 say so.
- **Deliverables:** `plugin/lib/critic_consolidate.py`; `tests/test_critic_consolidate.py`;
  `plugin/skills/critic/review-cycle.md`; `plugin/methodology/building.md`;
  `plugin/skills/pr/SKILL.md`; `.prawduct/changes/parallelize-cheap-work.md`
- **Tests:** a records-only drift consolidates with `attested: false`; mixed drift refuses naming
  only the judgeable path; a nested project's path outside it needs attestation.
- **Type:** chunk — reviewed by Chunk 02's cumulative (short plan: one boundary review)

### Chunk 02: the principle, and overlap in the sequences

- **Description:** Principle 27 in `docs/principles.md` and the digest roster; the release runbook
  overlaps Phase 1's preview and headline draft with a Phase 0 suite run. Roster merges from the
  audit are the owner's to decide and land on their own branch, not here.
- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `.prawduct/runbooks/cut-and-publish-a-plugin-release.md`; `tests/test_v5_methodology.py`
  (roster and budget readings)
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass
  2. Committed, its subject ending `(Chunk 02)`, then `/prawduct:critic cumulative` and blocking findings resolved
