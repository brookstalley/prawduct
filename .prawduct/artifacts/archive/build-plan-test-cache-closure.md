---
artifact: build-plan
version: 2
scope: test-cache-closure
branch: chore/test-efficiency
base: develop
working-branches: []
last_validated: 2026-12-23
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: no gate's verdict changes; the adapter's two clock reads keep their meaning with an unpinned clock"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: test code, `lib/__init__.py` (no names exported) and two adapter clock reads"
      - "every fact has one home → conforms: the in-process runner stays `tests/_hook_inproc.py`, the clock stays `lib/clock.py`, each flat-API name is imported from the one module that defines it, and the collector's address moves to `lib/collector_endpoint.py`, which the client and the suite's guard both read"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no review machinery changes"
      - "Prawduct is written in Python and must never be specific to Python → inapplicable, because only this repo's own tests, its package layout and the Codex adapter change, no gate"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here reaches a governed product"
      - "goals and verification bind; prescribed method is advice → conforms: every listed cause is fixed or declared, and each changed test names what turns it red"
partition: "chunks 01 and 02 fan out to two worktree-isolated Sonnet delegates by disjoint test files (01: `tests/codex/` and `adapters/codex/`; 02: `tests/test_hook_reads_leave_index.py`, `tests/test_chunk_state_table.py`); the lead owns `tests/_hook_inproc.py` additions both need, chunk 03 (`plugin/lib/__init__.py`, `tests/conftest.py`, the flat-API importers) and chunk 04, and integrates."
lifecycle: completed
archived: 2026-12-24
released_in: v3.14.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the remaining uncacheable causes, and what puts all of lib in every closure

## Goals

**Level:** Medium. The owner's ask (2026-12-23, `.prawduct/owner-rulings.md`, "testament cacheability:
sweep every cause in one pass"): sweep every cause `testament cacheability` lists for `default`, measured
before and after with one run each.

**Response taken:** proceed citing the ruling.

**Product.** `testament cacheability --project prawduct --branch <this branch>` lists no cause to fix for
`default`: each of the 25 causes a full run of `develop` reports (56 items, run `0da859b1`) is fixed or
declared with its reason. No test loses an assertion. And the non-test modules in at least 90% of the
tests' closures fall from about a hundred to a handful.

**Why closure breadth is in scope.** The runner's closure data puts `plugin/lib/__init__.py`, `plugin/VERSION`,
`.prawduct/` and 103 `plugin/lib/` modules in every test's closure (`testament cacheability --project
prawduct --branch develop --since 1d --limit 400 --json` → `result.tier2.suites[0].top_files`, 106 at or
above 0.9 of the largest). Two edges cause it: `lib/__init__.py`'s lazy `__getattr__` map (testament
charges a module that `__init__` loads by `importlib.import_module` to `__init__`, which every importer
of any submodule runs), and the root conftest's autouse guard importing `lib.contribution`, whose
imports reach 78 modules. A static model of testament's rule (every import statement at any depth)
reproduces 105 and predicts 2 with both edges cut. An earlier record (2026-12-09) concluded "lazy
re-exports would narrow that"; the lazy form is what testament's guide names as the cause.

**Constraints.**
- Tests are contracts: a converted test gets what it read (an in-process call through the existing
  twin, a counted stream, a suite-clock instant) and keeps every assertion. For each changed test the
  change record names the change that turns it red.
- A test whose subject is a real process boundary keeps one real child per entry point and is declared
  with `@pytest.mark.uncacheable(why)`.
- Stay out of files other work changes: `chore/ci-ranch` (PR #1325: `.testament.toml`, `pyproject.toml`,
  `documentation/running-tests.md`, `.github/workflows/tests.yml`, `tools/ci-suite.py`,
  `tests/test_ci_suite.py`, `tests/preferences/test_ci_workflow_conventions.py`,
  `project-preferences.md`, `architecture.md`, its plan and change record) and #1371
  (`plugin/lib/buildplan_refs.py`, `plugin/lib/determinism_lint.py`). What would change there is listed
  in the change record.

**Inferred (mine, for the owner's veto; asked at the PR, as built):**
- `lib`'s flat API (`from lib import infer_mode` and 50 other names) is removed rather than kept beside
  explicit imports: nothing in `plugin/` uses it, only tests do, and any form of it keeps the edge. The
  hot-path property it was built for (importing a leaf loads only that leaf) holds more strongly with no
  `__init__` code at all, and `tests/test_lib_lazy_imports.py` is renegotiated to pin that.
- As built, the live-collector guard refuses the collector's host at
  `urllib.request.OpenerDirector.open` for every test, reading the host from a new module that
  imports nothing (`lib/collector_endpoint.py`, now the address's one home), instead of wrapping the
  client's send.
- The determinism guide's P2 and its detector are left as they are. The lazy form's correction is one
  change across the guide, the detector, its message and the reviewer bullets, and the detector
  belongs to #1371, so it is listed in the change record and not made here.

**Decisions made mid-build:**
- The live-collector guard moved from wrapping `contribution._post` to refusing the collector's host
  at `urllib.request.OpenerDirector.open`: a finder that wrapped the module's load would make the
  conftest the module's importer, which the runner charges to every test in the process. It now also
  covers `aggregate`'s reads of the collector, and any future transport through urllib. The host it
  refuses comes from `lib/collector_endpoint.py`, a module that imports nothing and is the
  address's one home (the client reads it too), so the guard's import stays a leaf.
- The Codex tests run the adapter from a copy of `adapters/codex/` and `plugin/` outside any repository,
  through a small fresh-child wrapper (`tests/codex/_as_fresh_child.py`) that hides the test process's
  own `lib` for the run, so a test of a broken or missing plugin finds only the plugin it names.
- Measured, the goal's closure figure holds for paths in every closure (106 to 4) and not at 90%
  (106 to 70): the rest is `bin/prawduct-hook`'s per-command imports, #1352's split, out of scope.
  The static model's 2 undercounted how many tests the runner sees reaching the hook.
- One review covers chunks 01-03 together (wall clock: one round instead of two), then the
  cumulative at chunk 04.

## Build Chunks

### Chunk 01: the Codex adapter's tests run in-process

- **Deliverables:**
  - `tests/codex/test_session_start.py`, `tests/codex/test_stop.py`, `tests/codex/test_skill_doctor.py`
    start the adapter's entry points through the in-process Python twin, so the canonical scripts the
    adapter starts run in-process too; one real child per entry point stays, declared.
  - `adapters/codex/doctor.py` and `adapters/codex/observation.py` read the time through `lib.clock`;
    the `codex --version` probe is answered by a stand-in where the binary is not the subject.
- **Tests:** the three files by path on the pool, reading each item's `cache`.
- **Done when:** no undeclared uncacheable item in those files; reviewed with chunks 02 and 03.

### Chunk 02: the hook-index and chunk-state tests

- **Deliverables:** `tests/test_hook_reads_leave_index.py` runs each registered hook in-process (git stays
  the only child); `tests/test_chunk_state_table.py`'s random histories draw from a counted
  deterministic stream with the same shapes (criss-cross merges, octopuses, forks off old commits).
- **Tests:** the two files by path, reading each item's `cache`.
- **Done when:** no undeclared uncacheable item in those files; reviewed with chunks 01 and 03.

### Chunk 03: lib's package carries no edges, and the root conftest imports leaves only

- **Deliverables:** `plugin/lib/__init__.py` exports nothing; every flat-API importer imports from the
  defining module; `tests/test_lib_lazy_imports.py` pins the new contract (no import statement or
  dynamic import in `__init__`, a leaf import loads only the leaf); `tests/conftest.py`'s collector guard
  applies on load.
- **Tests:** the changed files by path; the guard's own test seen red with the guard disabled.
- **Done when:** the static closure model reports at most a handful of plugin files in 90% of
  closures; one Critic review of chunks 01-03.

### Chunk 04: measurement, findings and the record

- **Type:** cumulative-final
- **Deliverables:** before/after table in `.prawduct/changes/test-cache-closure.md`, each figure with its
  command; findings for testament, the governance tool and libraries, written up, not changed; the
  deferred edits to ci-ranch's files listed.
- **Tests:** the declared suite once, recorded with `prawduct-hook test-evidence record --parallel`.
- **Done when:** the cumulative Critic passes and the PR into `develop` is open.
