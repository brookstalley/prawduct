---
schema: 1
type: chore
scope: test-cache-closure
date: 2026-12-23
title: Test cacheability: the remaining causes and closure breadth
---
The owner's sweep (owner ruling 2026-12-23, "testament cacheability: sweep every cause in one pass"):
every cause `testament cacheability` listed for `default` on `develop` is fixed or declared, and the
two edges that put all of `plugin/lib/` in every test's dependency closure are cut. No test lost an
assertion.

Chunk 01: the Codex adapter's tests run in-process. Each entry point runs through
`tests/_hook_inproc.py`'s new `run_python`, which runs `python3 <script>` through the in-process twin,
so the canonical banner, digest and hook the adapter starts run in-process too and git is the only
child. They run from a copy of `adapters/codex/` and `plugin/` outside any repository: the banner's
provenance segment reads `git status` of the plugin's own checkout, which no test here is about. A
small wrapper (`tests/codex/_as_fresh_child.py`) hides the test process's own `lib`, adapter modules
and plugin `bin/` modules (the host seam's cache among them) for the run, so a test of a broken or
missing plugin finds only the plugin it names, and each Python child's tree-key memo is saved at
that child's end, as its exit did. One real child per entry point
stays, declared uncacheable with its subject (`session_start.py`'s exit status and traceback-free
stderr, `stop.py`'s exit 2 and stderr pipe, `bin/doctor`'s shebang and exec bit). `methodology.py`
keeps none: its tests are about path resolution, not the process boundary. The adapter's receipt
stamp and doctor's receipt age both read `observation.now`, the canonical plugin's `lib/clock.py`;
the wall clock answers where no canonical plugin is found or its clock will not load, so a broken
install still gets a receipt and a doctor, as before. `codex --version` is answered by a stand-in.

Chunk 02: `tests/test_hook_reads_leave_index.py` runs each registered hook in-process (git, which
writes or leaves the index, is still a real child), and `tests/test_chunk_state_table.py`'s random
histories pick from a counted sha256 stream of their seed instead of `random.Random`, and assert the
merge, octopus and old-fork shapes the property needs, so a collapsed graph cannot pass.

Chunk 03: `plugin/lib/__init__.py` holds a docstring and nothing else. Its lazy `__getattr__` map
named eight modules that reach 104, and every test imports some `lib` submodule and so runs
`__init__`; testament counts a module loaded through `importlib.import_module` against the file that
called it, so all of `lib` sat in every closure. Each former flat name is imported from its own
module (one site in `bin/prawduct-hook`, one test). The root conftest's live-collector guard
imported `lib.contribution` (78 modules through `evidence` and `stats`); it now refuses the
collector's host at `urllib.request.OpenerDirector.open`, which also covers `aggregate`'s reads and
any future urllib transport. The host comes from `lib/collector_endpoint.py`, a new module that
imports nothing and is the address's one home (`lib.contribution` reads it too).
`tests/test_lib_lazy_imports.py` renegotiates the flat-API contract in the open:
the package carries no import, dynamic import or module `__getattr__` (with a control per form), and
no former flat name binds or imports on it, all checked in-process. Two fresh-interpreter probes are
consolidated away: `test_package_import_alone_is_light` (the no-edges check makes every assertion
it made, statically) and the flat-name owner probe, which repeated
`test_leaf_submodule_does_not_drag_in_heavy`. `documentation/issues/1318-requirements.md` records
the attribution and the measurement (#1318 asked for both).

### What each changed test catches
- Codex `session_start` tests: `_core_learnings` returning `""` turns 8 red; the declared real child
  keeps the OS exit status.
- Codex `stop` tests: `_fail` returning 0 turns 10 red; dropping the block on a failed core turns the
  reflection, waiver and nested-directory tests red.
- Codex doctor tests: widening the staleness bound turns the stale-identity test red; reading the wall
  clock in the adapter's clock turns 5 red (the suite clock reaches doctor); `_remove_expired`
  removing nothing turns the receipt-cleanup test red.
- `test_a_hook_leaves_the_index_as_it_found_it`: the hook setting `GIT_OPTIONAL_LOCKS=1` turns the
  `clear --session-start` and `stop` cases red.
- `test_a_products_own_tests_run_in_the_callers_environment`: dropping the hook's restore of the
  caller's `GIT_OPTIONAL_LOCKS` turns `[1]` red.
- `test_G5_…`, `test_G6_…`: breaking `_IntervalGraph.first_parent_range` turns G5 red; a stream that
  always picks the first item turns G5 and G6 red through the shape assertion.
- `TestLiveCollectorGuard`: inverting the host comparison turns it red.
- `test_receipts_are_stamped_and_aged_on_a_canonical_clock_that_will_not_load`: catching only
  `ImportError`, `OSError` and `AttributeError` around the canonical clock turns the syntax-error and
  raising cases red; importing `lib.clock` unguarded in the receipt writer turns all three red.
- `test_the_script_sees_none_of_this_processs_modules`: dropping the `bin/` modules from what the
  wrapper forgets turns it red, and so does `test_a_missing_python_floor_fails_without_blocking`.
- `test_a_script_in_the_adapters_bin_sees_the_adapter_beside_it`: hiding only the modules beside the
  script, not one directory up, turns it red.
- `TestPythonChildren::test_a_childs_memo_is_saved_at_its_end_from_its_own_state` and
  `…_leaves_no_exit_handler`: removing the twin's exit step turns both red.
- `TestThePackageCarriesNoEdges::test_init_reaches_no_module`: any import in `lib/__init__.py` turns
  it red; each form in the control parameters is reported.

### Measured, before (`develop` at `24c52cf3`) and after (this branch), one run each
Base runs from a detached checkout of `24c52cf3`, branch runs from this worktree, back to back.

| | Before | After | Command → field |
|---|---|---|---|
| `default` wall, no cache, quiet pool (5-14 batches running) | 48.3 s | 41.4 s | `testament run --json --no-cache` → `timing.client.total_s` |
| `default` total test time, same runs | 1000.1 s | 961.6 s | same → `report.durations.tests.total_s` |
| Cacheable | 14859 of 15238 (97.5%) | 14927 of 15251 (97.9%) | same → `report.cacheability[0].counts` |
| Uncacheable, not declared | 56 | 0 | same field |
| Declared | 323 | 324 | same field |
| Served on an unchanged tree's rerun, about 9 min later | 14080 (92.4%) | 14159 (92.8%) | `testament run --json` → `report.cache.fates.served` |
| Test time of that rerun | 157.5 s | 93.6 s | same → `report.durations.tests.total_s` |
| Non-test paths in every closure | 106 | 4 | `testament cacheability --project prawduct --since <the no-cache run's start> --limit 400 --json` → `result.tier2.suites[0].top_files`, against the keyed count (`would_hit2` + `no_prior2` verdicts); each window held only that run |
| Non-test paths in at least 90% of closures | 106 | 70 | same |
| Local marked tests (third `test_commands` entry) | — | 56.3 s for 15 tests | `time uv run --extra dev python -m pytest tests/ -m "requires_history or requires_local_cache" -n 0 -q` |
| Collector node suite | — | 0.7 s | `time node --test collector/test/*.test.mjs` |

Noise. Wall time and no-cache test time move with the pool: the same two trees took 108.9 s and
103.6 s (979 s and 753 s of test time) on a busy pool (69-74 batches) twenty minutes earlier, so no
difference in those two rows is this change's. The changed tests are 70 of 15,251. What is not
noise: the 56 undeclared uncacheable tests are gone, and they ran on every rerun, which is the
rerun's 64 s of test time. The branch's local marked tests and the node suite are unchanged by it
and were measured once, on the branch.

Closure breadth: the four paths left in every closure are `.prawduct/`, `lib/__init__.py`,
`lib/clock.py` (the conftest's one lib import, for the suite clock's name) and `tests/conftest.py`.
The 66 others at 92-94% match the modules `bin/prawduct-hook` imports inside its commands (inferred,
not attributed per test); the split in #1352 is what would narrow them. The plan's target, "about a
hundred to a handful", holds for paths in every closure and not at 90%.

### Findings, not changed here
For testament:
- `testament report --json --project prawduct` ran past the coordinator's time limit (`timeout`,
  `ran: 0`); with `--since 2d` it answered, with no flaky test in the window.
- Closure data gives the most-shared files and their counts, but no per-test closure and no
  denominator: the 90% figure above needs a window holding exactly one run and the keyed count
  added up from the verdicts. A printed closure-breadth figure, and "which tests' closures hold
  this path", would have attributed the remaining 92% tier directly.
- The guide names a lazy package `__init__` as a breadth cause, but `cacheability` reports only
  read causes; a breadth cause (one file whose reach is in nearly every closure) could be listed the
  same way. This repo's own earlier attribution measured `sys.modules` and concluded the cause was
  absent.

For prawduct and this repo:
- The remaining closure breadth is `bin/prawduct-hook`'s per-command imports (#1352).
- P2 in `plugin/docs/test-determinism.md` names only an `__init__` that eagerly re-exports its
  submodules, and `determinism_lint.INIT_CHECK`'s message offers "or load them lazily" as the
  remedy. On testament's rule the lazy form, a module `__getattr__` that calls
  `importlib.import_module` (the form removed here), costs the same closure breadth. That is
  measured above: two edges put 106 paths in every closure, and cutting both left 4. Correcting it
  is one change across four surfaces, and it is not made here, because `determinism_lint.py` belongs
  to #1371 and the four have to move together:
  - the guide's P2 row: name the lazy form, and make the remedy "keep a package `__init__` free of
    imports and import each name from its own module";
  - the guide's detector table and "The reviewer judges what the detector did not report", plus the
    reviewer bullets in `review-protocol.md` and `goals-1-3.md`;
  - the detector: flag an `__init__.py` whose module-level `__getattr__` calls
    `importlib.import_module` or `__import__`;
  - its message: "import submodules where they are used, and keep the `__init__` free of imports".
  Nothing for `plugin/lib/buildplan_refs.py`.
- Proportionality: the third `test_commands` entry collects the whole suite to run 15 (56.3 s),
  longer than the pool's whole no-cache run on a quiet pool (41-48 s), so it is the long pole of
  `test-evidence record --parallel`. Naming the files that hold the markers would take it to
  seconds, at the cost that a marked test added elsewhere is missed by the record (CI's
  `pytest-local` job still runs it, since `tools/ci-suite.py` negates the expression over
  `tests/`). That trade is the owner's; not changed.
- Declared tests (324) run on every run, an unchanged tree included; they are most of a warm run's
  93.6 s of test time.

Deferred, because `chore/ci-ranch` (#1325) owns the files:
- `documentation/running-tests.md` carries testament agent block v8; the client's is v12 (`testament
  guide agent-block`). Replace the block, keeping the repo's own sections after it ("Recording
  evidence", "In CI").
- `.testament.toml`: nothing. Every declaration here is a `@pytest.mark.uncacheable(why)` marker in
  its test file.

## Consumer note
none: prawduct's own tests and package layout. `from lib import <name>` no longer resolves the 51
names `lib/__init__.py` used to re-export; nothing outside this repo's tests imported them.
