---
artifact: build-plan
version: 2
scope: question-framing
branch: feature/question-framing-judgment
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: question-framing-design
governed_by:
  - artifact: architecture
    dispositions:
      - "every fact has one home → exception, owner-ruled 2026-12-02 for the digest and 2026-12-03 for the four skills (the readers are not disjoint, so the pinned-carrier exception does not cover it): the rule's home is `docs/principles.md` § Agent Stance; the digest states its one clause word for word because the rule fires on every question and the digest is the only surface read every session; the four skills the owner named state it too, beside their pointer, because onboard runs with no digest and the forked backlog skill cannot follow a pointer (owner-rulings.md 2026-12-03, the skills' copies); one test pins every copy; the guides point at the home by heading"
      - "goals and verification bind; prescribed method is advice → conforms: the rule says what a question owes its reader, and its wording is free"
      - "authority fails closed; advice fails soft → inapplicable because no gate changes"
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review mechanism changes"
      - "local-first, no network, no daemon → conforms: prose only"
      - "the plugin writes nothing into a governed repo but its own state → conforms: no state is written; the guess about a person is kept out of `.prawduct/`"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → conforms"
partition: serial — three prose chunks, each refining the one before
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: questions are posed in terms the owner can judge from

## Goals

**Level:** High. The owner's request settles what, and the ruling of 2026-12-02 on this design's
five forks settles where and how.
**Response taken:** Proceed, on the owner's request of 2026-12-02 ("question framing") and the
ruling of the same day (`.prawduct/owner-rulings.md`, "question framing, the delegate's forks").
Design: `.prawduct/artifacts/question-framing-design.md`.

**Product.** In every governed repo, at its next session, the agent poses each question to the
owner in product, business or technical terms they can judge from, by a per-domain read of their
expertise learned from what they ask. The terms are used, never named; another angle is brought
in only where it would help them decide, as a plain sentence; a bare proceed yes/no carries
nothing (refined by the owner's ruling of 2026-12-03, "judgment not labels").

**Architecture.** Prose only. One home (§ Agent Stance in `docs/principles.md`), one pinned
clause in the always-injected digest and in the four skills the owner named, and pointers from
the two guides that pose questions.

**Constraints.** The digest keeps a 500-character reserve under its 10,000-character wall
(`tests/test_plugin_methodology_digest.py`) and has token ceilings; `discovery.md` and
`session-hygiene.md` carry recorded token readings (`tests/test_v5_methodology.py`).

**Constraint from the ruling.** The digest's cost is offset by cuts in place, and the ceilings are
lowered with them in the same commit.

**Ruled 2026-12-03:** a durable read of the person goes in the harness's memory and not in
`.prawduct/`. Everything else in the design is the owner's request or covered by the ruling's
answer 5.

**Out of scope:** code, state keys, a Critic check and advisory `owner →` lines.

## Build Chunks

### Chunk 01: the rule, its digest clause and the pointers

- **Description:** § Agent Stance gains the clause and the paragraph "Framing a question"; the
  digest's stance block and the four skills carry the clause; `session-hygiene.md` and
  `discovery.md` point at the paragraph; one test pins the clause in every carrier and the
  pointers.
- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `plugin/methodology/session-hygiene.md`; `plugin/methodology/discovery.md`;
  `plugin/skills/report-bug/SKILL.md`; `plugin/skills/doctor/SKILL.md`;
  `plugin/skills/onboard/SKILL.md`; `plugin/skills/backlog/migration-scrub.md`;
  `tests/test_stop_verdict_defer.py`; `.prawduct/cross-cutting-concerns.md`;
  `tests/test_plugin_methodology_digest.py`; `tests/test_v5_methodology.py` (readings);
  `.prawduct/changes/question-framing.md`
- **Tests:** the clause guard, seen red with the digest clause reworded and with a pointer removed.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass (inner loop)
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved

### Chunk 02: judgment, not labels

- **Description:** the owner's ruling of 2026-12-03 ("judgment not labels") retires the line that
  named a question's framing and offered the other two. The clause becomes "pose each question in
  product, business or technical terms they can judge from, without naming the framing; add another angle only
  where it helps them decide" in every carrier; "Framing a question" says when another angle earns
  a sentence; `session-hygiene.md`'s example labels nothing; the tests pin the new clause and the
  label's absence.
- **Deliverables:** `plugin/docs/principles.md`; `plugin/methodology/session-digest.md`;
  `plugin/methodology/session-hygiene.md`; `plugin/lib/standing_block.py` (docstring);
  `plugin/skills/report-bug/SKILL.md`; `plugin/skills/doctor/SKILL.md`;
  `plugin/skills/onboard/SKILL.md`; `plugin/skills/backlog/migration-scrub.md`;
  `tests/test_plugin_methodology_digest.py`; `tests/test_stop_verdict_defer.py`;
  `tests/test_v5_methodology.py` (readings); `.prawduct/changes/question-framing.md`;
  `.prawduct/artifacts/question-framing-design.md`
- **Tests:** the clause guard and the example guard, each seen red with a labelling line restored.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass (inner loop)
  2. Committed, its subject ending `(Chunk 02)`, then `/prawduct:critic cumulative` and blocking findings resolved

### Chunk 03: the recommendation visible

- **Description:** the owner's ruling of 2026-12-03 ("asks: the recommendation visible"): in a
  `**Needs you:**` block each ask's decision is its bold first line, and the recommendation opens
  on *Recommend* in an indented paragraph under it with its reason, or on the same line when the
  answer is plain. Layout, not labels. `session-hygiene.md`'s asks paragraph and example carry it;
  the digest's closing section names it in a few words, paid for in place.
- **Deliverables:** `plugin/methodology/session-hygiene.md`; `plugin/methodology/session-digest.md`;
  `tests/test_stop_verdict_defer.py`; `tests/test_v5_methodology.py` (readings and ceilings);
  `.prawduct/changes/question-framing.md`
- **Tests:** the example guard, seen red with the recommendation not opening on *Recommend* and
  with a decision not in bold.
- **Type:** cumulative-final
- **Done when:**
  1. The changed files' tests and the digest, budget, fragment and whole-tree guards pass (inner loop)
  2. Committed, its subject ending `(Chunk 03)`, then `/prawduct:critic cumulative` and blocking findings resolved
