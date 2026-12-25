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
      - "review wall-clock is a P0 constraint → conforms: product modules are read only when a change adds or edits a conftest import; about half a second more on the largest change timed (214 files), none on one of 90"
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
- An import of a module every test already depended on is not reported, in a root conftest or an autouse fixture.
- An autouse import that runs only when a module is already loaded is not reported.
- One module imported by two statements in one place is one finding.
- An import that does widen every test's dependencies still blocks.

**Decided by the builder, for the owner's veto:**
- The check only takes away. It drops a finding it can excuse and raises none it did not raise before, with one
  exception: a guarded import does not stand in for an unguarded one from the same package, so an import that loses its
  `sys.modules` guard, or is added beside a guarded one, is reported. (Decided after three review rounds, 7, 4 and 6
  blocking, on a version that compared what every import loaded before and after, followed renames and worked out
  which guards held. Most findings were on those parts, which #1371 does not ask for, so they were deleted.)
- What excuses a new import is an unchanged top-level import of the same `conftest.py`, and nothing else: that line
  runs for every test beneath it, so no condition has to be read. A name the new import takes from a module must be
  one that module's source plainly defines; anything unread, lazy or unclear is reported. A module whose source mentions
  `__getattr__` or `sys.modules` excuses no name, harmless or not: following its deletions cost a blocker in
  each of rounds 6 and 7, so that was removed.
- **Ruled by the owner, 2026-12-24** (`owner-rulings.md`): the check may miss a module that loads more code when a name
  is imported from it by means its own source does not show, such as a `__getattr__` a helper in another file attaches, or
  a module other code swaps out. Any further miss of this kind is the same known limit, not a defect to fix here.
- `from app import db` may load a module or take a value, and the check does not try to tell which: it never proves
  `app.db` loaded, and a new one is excused only when something else loads `app.db` by its full name. Harmless imports
  written that way stay reported. (Decided after rounds 4 and 5, 7 and 3 blocking, most of them on telling the two
  apart. It costs one of the ten recorded false findings the version before it removed.)
- Of the runtime conditions, only one on `sys.modules` exempts an autouse import, and it is taken at its word, as a
  waiver's reason is: whether the module it names is always loaded is not asked. A marker or environment condition still
  counts. The conftest behind the calibrated false blocker also imports a large module under `if not <docker
  test>`, which nearly every test runs, so exempting every condition would hide real cases.
- Every other harmless import is still reported, as before. Known kinds: one that follows a renamed module, one that
  only another fixture already loads, one the conftest loads only through a `from app import db` line, and a nested
  conftest's autouse import that a conftest above it already loads.
- An old limit stays: an import line edited to take something else from the same package (`from app import core` to
  `from app import core, db`) is matched to the old line and not reported. Reporting it would add findings, and this
  change only takes them away.

**Out of scope:** #1295 (exempting a leaf module, one that imports nothing first-party), which waits on the
owner's answers. An import that adds only a leaf is still reported.

**Level:** High.

## Verification Strategy

The changed detector runs over the three calibrated test-scope cases at their reviewed trees, before and
after: the two judged not real go, the one judged real stays. The declared suite runs once, at the boundary.

## Build Chunks

### Chunk 01: an import that adds nothing is not a site

- **Description:** drop a new import the conftest's unchanged top-level imports already load, skip an autouse
  import under a `sys.modules` guard, and report a module once per place.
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
