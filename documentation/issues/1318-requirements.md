# Issue #1318 — Nearly every test's closure holds ~100 plugin paths: Requirements

`status: draft · stage: requirements · area: tests · kind: chore · impact: L · effort: M · added:
2026-12-14 · source: scheduled backlog session · issue:
https://github.com/brookstalley/prawduct/issues/1318`

Related: #1314 / `.prawduct/changes/test-efficiency.md` (the sweep that found this), #1244 / #1276
(test caching for products, `documentation/issues/1244-1276-test-caching-requirements.md`), #1352
(`bin/prawduct-hook` regrew to 13.5k lines), #1322 (testament's cross-run flake history), owner
ruling 2026-12-09 "test cacheability: which causes to fix" (#1318 is outside that pass, not dropped).

## Problem

testament reuses a cached test result only while every path in that test's closure is unchanged.
The test-efficiency sweep measured, on 2026-12-07, that **102 non-test paths sit in at least 90% of
prawduct's test closures** (`testament cacheability --project prawduct --suite default --json` →
`result.tier2.suites[0].top_files`), and the sweep did not move that figure (102 before, 102 after).
So an edit to any one of those paths invalidates nearly the whole suite's cache, and a branch that
touches plugin code gets almost no reuse however cacheable its tests are. Cacheable share (95.2%)
and served share (90.0% on an unchanged tree) are only worth what survives the first edit.

## The issue's stated cause does not hold on today's tree (as read 2026-12-14; superseded by Findings below)

The issue (and the sweep's finding it was filed from) says the cause is that `plugin/lib/__init__.py`
imports its submodules eagerly. It does not:

- `plugin/lib/__init__.py` has been lazy since STH-9V4K: a PEP 562 `__getattr__` imports the owning
  submodule on first access, and `tests/test_lib_lazy_imports.py` pins that no leaf drags in a heavy
  module.
- `determinism_lint.INIT_CHECK` (`test-scope-init`) already blocks, at the boundary, a package
  `__init__` that imports every submodule (`plugin/lib/record_lint.py` `SEVERITY`).
- Measured here (2026-12-14, `python3 -I`, counting `lib*` entries added to `sys.modules`):

  | Imported | lib modules loaded |
  |---|---|
  | `lib` | 1 |
  | `lib.clock`, `lib.core`, `lib.change_log`, `lib.plan_index` | 2 each |
  | `lib.record_progress` / `lib.advisory_store` / `lib.evidence` | 3 / 4 / 5 |
  | `lib.critic_mode` / `lib.gates` | 21 / 26 |
  | executing `plugin/bin/prawduct-hook` (what `tests/_hook_inproc.py` does per call) | 0 |
  | `tests/_hook_inproc.py` itself | 0 |
  | `run_hook("backlog", "list")` in a bare repo | 18 |

No single Python import reaches ~100 plugin modules. The breadth therefore comes from something the
issue has not named. Candidates, none yet confirmed:

1. **Non-Python reads.** testament's closure is what a test read, not only what it imported. The
   hook reads plugin data at run time (methodology and skill text, templates, `gates.json`, the
   session digest's sources); a hook test that reaches session start or a gate may read dozens of
   them.
2. **Process-level attribution.** If a closure includes modules already in `sys.modules` from an
   earlier test in the same worker (or from conftest), breadth reflects the worker's history, not
   the test.
3. **A hub module.** One module many tests reach (`lib.gates` at 26, `lib.critic_mode` at 21, or a
   test helper) pulls a large set transitively, and most tests reach it through the hook.
4. **The hook script itself.** `plugin/bin/prawduct-hook` (13.5k lines, #1352) is one path in every
   hook test's closure; that is one of the 102, not 100 of them, but splitting it is #1352's work.

Which of these dominates decides the change, so this item's first deliverable is the attribution,
not a fix.

## Findings (2026-12-23, `chore/test-efficiency`, plan `test-cache-closure`)

The issue's stated cause holds in testament's terms, though not in `sys.modules` terms, and the
section above measured the wrong thing. testament's closure is static: it counts every import
statement in a file a test reaches, at any depth (function-level imports included), and charges a
module loaded through `importlib.import_module` to the file that called it (`testament guide
optimize`, "Narrow what each test imports": a package `__init__` that loads names lazily puts each
lazily loaded module in every importer's closure). `sys.modules` after an import shows what ran,
not what testament keys.

- R1/R3, the paths. On `develop` at `24c52cf3`, 106 non-test paths sit in at least 90% of
  closures, all at 100%: `.prawduct/`, `plugin/VERSION` and 104 `plugin/lib/` modules
  (`testament cacheability --project prawduct --branch develop --since 1d --limit 400 --json` →
  `result.tier2.suites[0].top_files`, `results` at least 0.9 of the largest).
- R3, the owners. Two edges, either of which alone puts most of `lib/` in every closure. (1) `plugin/lib/__init__.py`'s lazy map: its
  named modules (`core`, `advisory_store`, `advisory_cmd`, `critic_mode`,
  `operator_verification`, `change_log`, `plan_index`, `waivers`) reach 104 lib modules, and every
  test imports some `lib.<x>`, so every test runs `__init__`. (2) `tests/conftest.py`'s autouse
  live-collector guard imported `lib.contribution`, which reaches 78 (through `evidence` and
  `stats`). A static model of the rule above, weighted by each file's test count, reproduces 105
  with both edges and 78 with only the conftest edge. The model is a scratch script, not committed.
- R7, measured after cutting both edges (one no-cache run each, 2026-12-23, each the only run in its
  window; `testament cacheability --project prawduct --since <the run's start> --limit 400 --json`
  → `top_files` against the keyed count): paths in every closure fell from 106 to 4 (`.prawduct/`,
  `lib/__init__.py`, `lib/clock.py`, `tests/conftest.py`); paths in at least 90% fell from 106 to
  70. The 66 others sit at 92-94%. Inferred, not attributed per test: they match the modules
  `bin/prawduct-hook` imports inside its commands, which the runner counts for every test that
  runs or loads the hook. The static model put that share at 82-87%, so the runner reaches the
  hook from more tests than the model sees. That remainder is candidate 4, the hook script, and
  narrowing it is #1352's split.
- R2, process history: not needed to explain the drop; the static rule accounts for it.
- R8: the general shape is a package `__init__` with a module `__getattr__` that calls
  `importlib.import_module`. `determinism_lint.INIT_CHECK` catches only an `__init__` importing every
  submodule, and its message offers lazy loading as the remedy; the change to it, P2's text and
  the reviewer bullets is listed in the change record for #1371, which owns that file. This repo's own guard is
  `tests/test_lib_lazy_imports.py::TestThePackageCarriesNoEdges`.

## Who is affected

- **The framework builder**: every branch that edits plugin code re-runs nearly the full suite on
  the pool, so the 0.9-served rerun figure only holds for an untouched tree.
- **Governed products adopting testament caching (#1244)**: prawduct is the reference case for
  closure breadth (#1244's G5 / R15 measure it on two products); a cause found here is likely in
  their trees too, and `determinism_lint` is where prawduct tells them.

## Goals

- G1. Name, by measurement, why ~100 non-test paths sit in nearly every closure.
- G2. Narrow the closure for the dominant cause, so an edit to a typical plugin module invalidates a
  minority of cached results.
- G3. Keep the narrowing from regrowing, through a check the boundary review already runs.

## Requirements

### Attribution (first, before any code change)

- R1. Take the 102 (or the current) paths in ≥90% of closures from testament's `top_files` on one
  no-cache run at a named commit, and classify each: Python module imported by the test process;
  data file read at run time (and by which call); the hook script; conftest / pyproject / other
  configuration.
- R2. For the Python-module class, establish whether the closure is per test or carries the worker's
  earlier imports (candidate 2), by comparing one test's closure run alone against the same test run
  after others in one worker. If testament attributes process history, that is a testament finding to
  send to the testament session (as #1341 was), not a prawduct change.
- R3. For each class holding more than 10% of the paths, name the one owner (module, function or
  read site) that brings it in. The attribution is recorded in this file under a Findings heading,
  with the command and JSON field behind each number, before design starts.

### Narrowing

- R4. The change targets the classes R3 found, through their owners — not a sweep of every import
  site. If the dominant class is the hook script (candidate 4), this item closes into #1352 instead.
- R5. Behaviour is unchanged: the full declared suite passes, and the hook's run-time reads still
  happen where a test's subject needs them (a test of session start still reads what session start
  reads).
- R6. Any lazy-loading added keeps the hook's "robust on an incomplete plugin install" property: a
  missing or broken module fails only the command that needs it (the property
  `tests/test_lib_lazy_imports.py` pins for `lib/__init__`).

### Measurement and guard

- R7. Before/after on the same command and field: the count of non-test paths in ≥90% of closures,
  and the share of cached results an edit to one representative plugin module invalidates (pick the
  module from R1's list). Done when the after figure is lower on both; record the commits.
- R8. If the cause is a shape `determinism_lint` does not catch (a hub import, a run-time read at
  module scope, a fixture that reads plugin data for every test), extend `determinism_lint` with a
  check for that shape, rated in `record_lint.SEVERITY` beside `INIT_CHECK`; if the cause is one site
  with no general shape, say so and add no check.
- R9. Retitle #1318 to the cause R3 names, and correct the "imports eagerly" sentence in
  `.prawduct/changes/test-efficiency.md` § Findings only if that record is still unreleased;
  otherwise the change record for this item states the correction.

## Non-goals

- Splitting `bin/prawduct-hook` (#1352).
- The remaining uncacheable causes (recorder stamp #1315, `python -m pytest` children, stop-gate mock
  git #1316) — cacheability, not closure breadth.
- testament-side changes; R2 may produce a request to the testament session, nothing more.

## Open question for the owner

**Should #1318 be rescoped from "make `lib/__init__` lazy" to "attribute and narrow the closure"?**

- **(A) Recommended:** rescope as above — attribution first (R1–R3), then narrow the measured cause.
  The stated fix is already in place, so doing it as written changes nothing.
- **(B)** Retire #1318 as already done (STH-9V4K) and file the attribution as a new research item.
- **(C)** Leave it until #1352 splits the hook, then re-measure; the split may move the figure.

## Acceptance

- [ ] R1–R3 findings recorded here with commands and JSON fields
- [ ] Non-test paths in ≥90% of closures lower after than before, same command (R7)
- [ ] An edit to the representative module invalidates fewer cached results (R7)
- [ ] Full suite green; hook robustness property held (R5, R6)
- [ ] A regrowth guard exists, or the reason none is needed is stated (R8)
