---
artifact: build-plan
version: 2
scope: question-framing
branch: feature/question-framing
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: question-framing-design
governed_by:
  - artifact: architecture
    dispositions:
      - "every fact has one home → conforms, with one pinned copy the owner is asked to ratify: the rule's home is `docs/principles.md` § Agent Stance; the digest states its one clause word for word because the rule fires on every question and the digest is the only surface read every session; one test pins the two; the guides point at the home by heading"
      - "goals and verification bind; prescribed method is advice → conforms: the rule says what a question owes its reader, and the wording of the line is free"
      - "authority fails closed; advice fails soft → inapplicable because no gate changes"
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review mechanism changes"
      - "local-first, no network, no daemon → conforms: prose only"
      - "the plugin writes nothing into a governed repo but its own state → conforms: no state is written; the guess about a person is kept out of `.prawduct/`"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → conforms"
partition: serial — one prose chunk
---

# Build plan: every question says how it is pitched and offers the other levels

## Goals

**Level:** Medium. The owner's request settles what; where and how are this plan's proposals.
**Response taken:** Proceed, on the owner's request of 2026-12-02 ("question framing"). Design:
`.prawduct/artifacts/question-framing-design.md`.

**Product.** In every governed repo, at its next session, the agent poses each question to the
owner in product, business or technical terms by its best guess of their expertise, says which,
and offers the other two.

**Architecture.** Prose only. One home (§ Agent Stance in `docs/principles.md`), one pinned
clause in the always-injected digest, pointers from the two guides that pose questions.

**Constraints.** The digest keeps a 500-character reserve under its 10,000-character wall
(`tests/test_plugin_methodology_digest.py`) and has token ceilings; `discovery.md` and
`session-hygiene.md` carry recorded token readings (`tests/test_v5_methodology.py`).

**Agent-originated (no owner ruling):** every *Inferred:* line in the design. The ones that shape
behaviour: the framing changes terms and never the options or the recommendation; the guess is
held in no prawduct state; one line may cover a batch that shares a framing; a bare go-ahead or
a request for access carries no line.

**Out of scope:** code, state keys, a Critic check, the skills that ask the user, advisory
`owner →` lines, and the future of `project-state.yaml`'s `user_expertise` block.

## Build Chunks

### Chunk 01: the rule, its digest clause and the pointers

- **Description:** § Agent Stance gains the clause and the paragraph "Framing a question"; the
  digest's stance block carries the clause; `session-hygiene.md` and `discovery.md` point at the
  paragraph; one test pins the clause in both carriers and the pointers.
- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `plugin/methodology/session-hygiene.md`; `plugin/methodology/discovery.md`;
  `tests/test_plugin_methodology_digest.py`; `tests/test_v5_methodology.py` (readings);
  `.prawduct/changes/question-framing.md`
- **Tests:** the clause guard, seen red with the digest clause reworded and with a pointer removed.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass (inner loop)
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved
