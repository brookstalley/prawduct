---
artifact: build-plan
version: 2
scope: test-caching-wave-a
branch: feature/test-caching
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review path changes"
      - "authority fails closed; advice fails soft → conforms: the advisory's new route is advice; Chunk 02 keeps a partial detector run answering no count rather than zero"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: the brief directs an agent the owner said yes to; prawduct writes nothing"
      - "never specific to Python; a language with no populated rules is never reported as passed → conforms: amended by the owner 2026-12-02 (its own commit, before Chunk 02) so a review need not repeat it; counts stay None and the janitor's scan lists the files"
      - "prawduct guides and reviews; it never implements → conforms: the brief is guidance a lead agent follows in the product, at the owner's request"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the sweep's procedure lives in the brief, and the theme and the advisory point at it"
partition: serial — two small chunks; a delegate's setup would cost more than either chunk
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: test caching, wave A — quiet for products that don't use it, findable for those that do

## Goals

**Response taken:** Proceed, citing the owner's rulings of 2026-12-02 (`.prawduct/owner-rulings.md`).

**Product.** Bring test-caching help to governed products without adding noise or work for products
that don't run on testament or don't care about caching. Wave A is the part that needs no new
stored format: a product that gets the `uncacheable-tests` advisory is pointed at the janitor,
which offers the test-efficiency sweep (the brief posted on #1244), and the determinism detector
stops reporting test files in languages it has no rules for. Wave B — the opt-in setting, the
authoring-time step (#1276) and the merge-boundary check (#1244) — is its own plan, drawn from
`documentation/issues/1244-1276-test-caching-requirements.md`.

**Architecture.** The janitor owns the product's test craft (`docs/doctor-vs-janitor.md`, and the
2026-11-24 "Janitor only" ruling), so the sweep is a janitor offer, not a doctor check or a new
skill: a new skill's description loads into every session of every governed repo.

**Constraints.** Nothing new is seen by a product without a `.testament.toml`: the advisory can
fire only where testament's snapshot exists, and the theme's offer is conditioned on the manifest.

**Decisions made mid-build:**
- The brief ships inside the janitor skill (`skills/janitor/test-efficiency-brief.md`), beside
  `themes.md`, rather than in `plugin/templates/`, which holds artifact templates a product copies.
  *Inferred* (the ruling said "a template the janitor offers").
- The brief's Measure section adds closure breadth, which #1244's success check needs and the
  original brief left out. *Inferred.*

**Level:** High.

**Ruled 2026-12-02 (owner):** the architecture norm's unchecked clause is amended so a review need not repeat it
(`.prawduct/owner-rulings.md`); the amendment landed in its own commit before Chunk 02. Chunk 02 also carries two
observations from Chunk 01's review: the owner line promised the sweep would run, where the janitor asks first, and
that sentence was pinned by no test.

**Out of scope:** the `declared-command-skips-testament` advisory keeps no agent route: whether the
declared suite command runs testament is set-up state, which is the doctor's side of the placement
rule, and doctor has no check for it today.

## Build Chunks

### Chunk 01: The cache advisory names the janitor, and the janitor offers the sweep

- **Description:** The `uncacheable-tests` advisory's agent line becomes `/prawduct:janitor
  scope=tests`, and its owner line says the causes can be worked through as one piece of work. The
  Test Fitness theme offers the test-efficiency sweep where the product has a `.testament.toml`,
  pointing at the brief, which the janitor fills and dispatches only on the owner's yes.
- **Deliverables:** `plugin/lib/testament_cache_probes.py`; `plugin/skills/janitor/themes.md`; new
  `plugin/skills/janitor/test-efficiency-brief.md`; `tests/test_testament_cache_probes.py`
- **Tests:** the advisory's agent line; the route it names exists (the scope shorthand, the theme's
  offer conditioned on the manifest, the brief the theme names); seen red with each removed.
- **Type:** code
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 01)`

### Chunk 02: Reviews stop reporting test files in languages without rules

- **Description:** `determinism_lint.check` no longer adds an `unchecked` line for test files in
  languages with no rules, and a change touching only such files reads no tree. Its counts stay
  `None` rather than `0`, so the record never claims the check ran. The janitor's
  `determinism-scan` still lists those files. The owner amended the architecture norm first.
- **Deliverables:** `plugin/lib/determinism_lint.py`; `plugin/docs/test-determinism.md`;
  `tests/test_determinism_lint.py`
- **Tests:** a change to only a `.ts`/`.go`/`.swift` test reports nothing and answers `None` for
  every check; a mixed change still reports its Python sites; the scan still lists the files.
- **Type:** cumulative-final
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 02)`, then `/prawduct:critic cumulative` and blocking
     findings resolved
