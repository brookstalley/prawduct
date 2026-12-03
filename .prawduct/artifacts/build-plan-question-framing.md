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
      - "every fact has one home → conforms, with one pinned copy the owner confirmed 2026-12-02: the rule's home is `docs/principles.md` § Agent Stance; the digest states its one clause word for word because the rule fires on every question and the digest is the only surface read every session; one test pins the two; the guides and the four skills that question the owner point at the home by heading"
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

**Level:** High. The owner's request settles what, and the ruling of 2026-12-02 on this design's
five forks settles where and how.
**Response taken:** Proceed, on the owner's request of 2026-12-02 ("question framing") and the
ruling of the same day (`.prawduct/owner-rulings.md`, "question framing, the delegate's forks").
Design: `.prawduct/artifacts/question-framing-design.md`.

**Product.** In every governed repo, at its next session, the agent poses each question to the
owner in product, business or technical terms they can judge from, by a per-domain read of their
expertise learned from what they ask; a question that takes understanding says which framing it
uses and offers the other two, and a bare proceed yes/no carries nothing.

**Architecture.** Prose only. One home (§ Agent Stance in `docs/principles.md`), one pinned
clause in the always-injected digest, pointers from the two guides that pose questions and
the four skills that question the owner.

**Constraints.** The digest keeps a 500-character reserve under its 10,000-character wall
(`tests/test_plugin_methodology_digest.py`) and has token ceilings; `discovery.md` and
`session-hygiene.md` carry recorded token readings (`tests/test_v5_methodology.py`).

**Constraint from the ruling.** The digest's cost is offset by cuts in place, and the ceilings are
lowered with them in the same commit.

**Agent-originated (no owner ruling):** the lines still marked *Inferred:* in the design. The ones
that shape behaviour: a durable read of the person goes in the harness's memory and not in
`.prawduct/`; the form is one closing line; with a tool, the line goes in the question text.

**Out of scope:** code, state keys, a Critic check and advisory `owner →` lines.

## Build Chunks

### Chunk 01: the rule, its digest clause and the pointers

- **Description:** § Agent Stance gains the clause and the paragraph "Framing a question"; the
  digest's stance block carries the clause; `session-hygiene.md`, `discovery.md` and the four
  skills that question the owner point at the paragraph; one test pins the clause in both
  carriers and the pointers.
- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `plugin/methodology/session-hygiene.md`; `plugin/methodology/discovery.md`;
  `plugin/skills/report-bug/SKILL.md`; `plugin/skills/doctor/SKILL.md`;
  `plugin/skills/onboard/SKILL.md`; `plugin/skills/backlog/migration-scrub.md`;
  `tests/test_stop_verdict_defer.py`;
  `tests/test_plugin_methodology_digest.py`; `tests/test_v5_methodology.py` (readings);
  `.prawduct/changes/question-framing.md`
- **Tests:** the clause guard, seen red with the digest clause reworded and with a pointer removed.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass (inner loop)
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved
