---
artifact: build-plan
version: 2
scope: principles-roster
branch: feat/principles-roster-1306
base: develop
working-branches: []
last_validated: 2026-12-03
governed_by:
  - artifact: architecture
    dispositions:
      - "every fact has one home → conforms: each retired principle's operative sentence moves into its absorber, and the retired number keeps a pointer there"
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review mechanism changes"
      - "authority fails closed; advice fails soft → inapplicable because no gate changes"
      - "local-first, no network, no daemon → conforms: prose only"
      - "the plugin writes nothing into a governed repo but its own state → conforms: prose only"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → conforms"
      - "goals and verification bind; prescribed method is advice → conforms: the absorbed text states what documents must make clear, not how"
partition: serial — one prose chunk; stacked on feat/parallelize-cheap-work (Principle 27 is on the same roster), merged after it
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: fold overlapping principles (#1306)

## Goals

**Level:** High. **Response taken:** Proceed, on the owner's ruling of 2026-12-03
(`.prawduct/owner-rulings.md`, "principles roster, #1306") answering a read-only audit's proposals.

**Product.** The roster every session reads names one principle per idea: #17 Automatic
Reflection becomes #18's first step (reflect at each work boundary, not "ending a session"), and
#3 Living Documentation becomes part of #13 Coherent Artifacts. #3's "what IS, not what SHOULD BE"
is not carried as a ban: documentation may describe future state (plans, specs, norms) and must
make clear which state it describes (owner, 2026-12-03: "we can't ban planning").

**Ruled:** #25 and #26 stay separate. Retired numbers keep a pointer to their absorber, so every
citation still resolves; historical records citing them are left as written.

**Out of scope:** any other principle; renumbering.

## Build Chunks

### Chunk 01: retire #3 and #17 into their absorbers

- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `plugin/docs/norms.md`; `plugin/docs/waivers.md`; `plugin/docs/runbook-authoring.md`;
  `plugin/skills/runbook/SKILL.md`; `plugin/lib/retired_state_probes.py`;
  `tests/test_v5_methodology.py`; `.prawduct/changes/principles-roster.md`; and, carrying
  parallelize-cheap-work's last review observation (`rev-20261204T060110Z-aaa93f40`):
  `plugin/skills/critic/review-cycle.md` (prep paragraph) and `documentation/issues/928-requirements.md`
  (R-8(c), D-5's 2026-12-03 ruling, D-11 and inventory row 21); and `documentation/one-home-per-fact-requirements.md`
  (R10, a live draft, so it is retargeted to #13 rather than left as a historical record)
- **Tests:** the roster contract (live set, retired pointers, genera, digest roster) and the
  absorbed-text test, which pins the current/target clause the owner ruled.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest and budget guards pass
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved
