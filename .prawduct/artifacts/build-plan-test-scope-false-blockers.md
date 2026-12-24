---
artifact: build-plan
version: 2
scope: test-scope-false-blockers
branch: fix/test-scope-false-blockers
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: an import the check cannot resolve or read is still reported"
      - "Prawduct must never be specific to Python → conforms: the rules stay populated per language; a language without rules still answers no count"
      - "every fact has one home → conforms: docs/test-determinism.md states what counts; the module docstring refers to it"
      - "the plugin writes nothing into a governed repo except its own state; local-first → conforms: read-only git calls, no network"
      - "an independent reviewer never mutates the session it reviews; Prawduct never implements; method is advice → inapplicable, because none of those surfaces change"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: product modules are read only when a change adds a site, and the read stops once the added modules are found"
      - "proportionality ratchets both ways → conforms: this narrows a control that blocked on findings that were not real"
      - "review rigor is stage-keyed → conforms: severities are unchanged"
      - "state-file growth is an advisory → inapplicable, because no state file is involved"
  - artifact: observability-strategy
    dispositions:
      - "text emitted into a governed product names no prawduct-internal identifier → conforms: the changed sentences name none"
      - "severity prefixes and channel split; single ledger writer → inapplicable, because neither changes"
partition: serial — one builder, one file
---

# Build plan: the test-scope checks block only on an import that adds a dependency

## Goals

**Response taken:** Proceed, citing #1371 (the owner asked for the fix on 2026-12-23).

**Why:** in the calibration, no record-lint BLOCKING was both real and serious. Each false one costs the
product a review round or a waiver.

**Success:**
- An import the root conftest already loads another way is not reported, in a root conftest or an autouse fixture.
- An autouse import that runs only when a module is already loaded is not reported.
- One module imported by two statements in one place is one finding.
- An import that does widen every test's dependencies still blocks.

**Decided by the builder, for the owner's veto:**
- Of the runtime conditions, only one on `sys.modules` exempts an import. The conftest behind the calibrated
  false blocker also imports a large module under `if not <docker test>`, which nearly every test runs, so
  exempting every condition would hide real cases. A marker or environment condition still counts.
- "Already loaded" applies to both checks. The issue named it for the root conftest; the reason is the same.
- An import is compared with what the conftest loads WITHOUT the imports the change adds, so two new imports
  that load each other are both reported.

**Out of scope:** #1295 (exempting a leaf module, one that imports nothing first-party), which waits on the
owner's answers. An import that adds only a leaf is still reported.

**Level:** High.

## Verification Strategy

The changed detector runs over the three calibrated test-scope cases at their reviewed trees, before and
after: the two judged not real go, the one judged real stays. The declared suite runs once, at the boundary.

## Build Chunks

### Chunk 01: an import that adds nothing is not a site

- **Description:** resolve each import to the modules it loads, drop introduced sites that load nothing new,
  read `sys.modules` guards, and report a module once per place.
- **Depends on:** none
- **Deliverables:** `plugin/lib/determinism_lint.py`, `tests/test_determinism_lint.py`,
  `plugin/docs/test-determinism.md`, `.prawduct/artifacts/architecture.md` (the check's stated cost)
- **Tests:** a fixture shaped like each class, failing before the fix; beside each, the nearest import that
  does widen the dependencies and is still reported
- **Acceptance criteria:** the issue's "Done when" list; the unparsed-file line names the Python that read it
- **Done when:**
  1. Acceptance criteria met and committed as `fix(test-scope-false-blockers): … (Chunk 01)`
  2. The declared suite runs once and is recorded (the boundary run), then `/prawduct:critic cumulative` run and
     blocking findings resolved
