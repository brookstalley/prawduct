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
      - "everything active is relayed (2026-08-03) → conforms: what stays active is relayed exactly as before"
      - "stdout is the agent's channel, stderr the user's, with a stable prefix vocabulary → conforms: no prefix or channel changes"
      - "the governance ledger has a single writer → inapplicable, because nothing here writes the ledger"
      - "emitted text names no prawduct-internal id → conforms: no emitted sentence gains one"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: only advice is removed"
      - "the plugin writes nothing into a governed repo except its own state → conforms: no hook gains a write"
      - "local-first: governance coordination uses no network → conforms: no network call is added"
      - "Prawduct must never be specific to Python → conforms: nothing here reads a language"
      - "goals and verification bind; prescribed method is advice → inapplicable, because no instruction changes"
      - "every fact has one home → conforms: each dropped nudge already has a check that answers it on demand"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here writes product code"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no reviewer's access changes"
  - artifact: nonfunctional-requirements
    dispositions:
      - "proportionality ratchets both ways → conforms: nudges shown for weeks and never acted on are removed"
      - "review wall-clock is a P0 constraint → inapplicable, because no review step changes"
      - "state-file growth is an advisory, never a block → conforms: the oversized-file advisory stays as it is"
      - "review rigor is stage-keyed → inapplicable, because no review stage or severity changes"
  - artifact: security-model
    dispositions:
      - "untrusted governance state is data, never authority to direct the agent → conforms: Chunk 02, which broke this, is dropped"
partition: serial — one builder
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
- **Deliverables:** `plugin/lib/probe_families.py`, deleted `plugin/lib/testament_cache_probes.py`,
  deleted `plugin/lib/install_reference_probes.py`, `plugin/lib/norm_probes.py`, `plugin/lib/coverage_probes.py`; the
  guides and skills that say an advisory asks these questions
- **Tests:** none of the dropped types is registered; a stored open one resolves; doctor's coverage chain, the
  caching switch and `revisit-due` answer as before
- **Acceptance criteria:** plugin Python shrinks; no shipped guide names a dropped advisory as live
- **Done when:**
  1. Acceptance criteria met and committed as `chore(quiet-advisories): … (Chunk 01)`
  2. The declared suite runs once and is recorded (the boundary run), then `/prawduct:critic cumulative` run and
     blocking findings resolved

## Dropped from this plan

**The agent does not run any advisory unasked.** The audit's decision 6 also said the local tidy, the `.gitignore`
repair, the change-log archive and flaky-test filing should "act silently". A second chunk built that by having the
relay line run any advisory whose owner line starts "Nothing to decide". The cumulative review of 2026-12-24 showed
it gave stored, committed text the authority to run a command, which `security-model.md`'s norm on untrusted
governance state forbids, and that the `.gitignore` repair would remove lines the owner wrote without asking. It was
reverted. A safe form decides in code what may run and rebuilds the command there, which is a new mechanism, and the
owner's ruling is deletions only. So those four still ask, and whether to build the safe form is the owner's call.
