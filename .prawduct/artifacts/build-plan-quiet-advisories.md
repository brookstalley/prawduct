---
artifact: build-plan
version: 2
scope: quiet-advisories
branch: chore/quiet-advisories
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: observability-strategy
governed_by:
  - artifact: observability-strategy
    dispositions:
      - "gate activations reach the owner → conforms: no gate's message or channel changes"
      - "everything active is relayed (2026-08-03) → amendment recorded: the owner's 2026-12-24 ruling adopts decision 6; an advisory with nothing to decide is run and reported, and the rest are relayed as before"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: only advice is removed"
      - "the plugin writes nothing into a governed repo except its own state → conforms: no hook gains a write; the agent runs the existing repair, in the owner's session"
      - "local-first: governance coordination uses no network → conforms: no network call is added"
      - "Prawduct must never be specific to Python → conforms: nothing here reads a language"
      - "goals and verification bind; prescribed method is advice → conforms: the relay line names an outcome"
      - "every fact has one home → conforms: each dropped nudge already has a check that answers it on demand"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here writes product code"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no reviewer's access changes"
  - artifact: nonfunctional-requirements
    dispositions:
      - "proportionality ratchets both ways → conforms: nudges shown for weeks and never acted on are removed"
      - "review wall-clock is a P0 constraint → inapplicable, because no review step changes"
partition: serial — two chunks, one builder; the first owns the probe modules, the second the relay line
---

# Build plan: the briefing carries only what someone here can act on

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-24 in `.prawduct/owner-rulings.md`
(the audit's deletions 1–6, run as #181: deletions only). This plan is decision 6.

**Why:** over 30 days advisories were shown 1,614 times and dismissed 19 times. One of them, about tests
that cannot be cached, was 47% of all showings and cannot be resolved in the session that shows it. A
channel that is mostly noise hides the few that matter.

**Success:**
- The briefing no longer shows uncacheable tests, missing strategy artifacts, a drifted install reference
  or a missing tripwire, dead whys, stalled transitions, an unratified registry or an overdue norm sweep.
- An advisory whose `owner →` line has nothing to decide is run and reported, not relayed as a question.
- Each dropped question still has something that answers it when asked.

**What stays:** `revisit-due`; the `.gitignore` rule of the owner's own that hides committed files; the
oversized plan and state files; unintegrated delegates, stranded and finished branches, upstream reports.

**Ruled by the builder, for the owner's veto:** `revisit-due` stays, though the audit row says "the
norm-lifecycle probes". The owner restored it on 2026-11-10 because dated clocks fired nothing without it,
the audit row did not name that ruling, and open items carry booked dates (#1372, 2027-01-08) that only it
announces.

**Constraints:** deletions only, no new backlog items. Code another command uses stays: the norm reader, the
coverage table, and the cacheability snapshot reader behind the test-caching switch.

**Tradeoff accepted:** nobody is told that a norm sweep is due. The janitor runs it when asked.

**Level:** High.

## Verification Strategy

A real session start (`clear --session-start`) runs on a fixture repo that trips every dropped advisory, on
`develop` and on this branch: `develop` lists them, this branch does not, and both list `revisit-due`. An
advisory left open by an older version resolves at the next session start. The declared suite runs once, at
the boundary.

## Build Chunks

### Chunk 01: drop the advisories nobody acts on

- **Description:** remove eight advisory probes and the code only they used.
- **Depends on:** none
- **Deliverables:** `plugin/lib/probe_families.py`, `plugin/lib/testament_cache_probes.py`,
  `plugin/lib/install_reference_probes.py`, `plugin/lib/norm_probes.py`, `plugin/lib/coverage_probes.py`; the
  guides and skills that say an advisory asks these questions
- **Tests:** none of the dropped types is registered; a stored open one resolves; doctor's coverage chain, the
  caching switch and `revisit-due` answer as before
- **Acceptance criteria:** plugin Python shrinks; no shipped guide names a dropped advisory as live
- **Done when:**
  1. Acceptance criteria met and committed as `chore(quiet-advisories): … (Chunk 01)`

### Chunk 02: run what needs no decision

- **Description:** the relay line tells the agent to run an advisory with nothing to decide and report it done;
  the `.gitignore` repair becomes one of those.
- **Depends on:** Chunk 01
- **Deliverables:** `plugin/lib/briefing.py`, `plugin/lib/gitignore_probes.py`; the amended decision in
  `.prawduct/artifacts/observability-strategy.md`
- **Tests:** the relay line keeps every other clause; each advisory with nothing to decide names the command
  that runs it
- **Acceptance criteria:** an advisory that needs the owner is still relayed in the same words
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(quiet-advisories): … (Chunk 02)`, then `/prawduct:critic cumulative` run and blocking
     findings resolved
