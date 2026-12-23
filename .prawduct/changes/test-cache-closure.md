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
small wrapper (`tests/codex/_as_fresh_child.py`) hides the test process's own `lib` for the run, so a
test of a broken or missing plugin finds only the plugin it names. One real child per entry point
stays, declared uncacheable with its subject (`session_start.py`'s exit status and traceback-free
stderr, `stop.py`'s exit 2 and stderr pipe, `bin/doctor`'s shebang and exec bit). `methodology.py`
keeps none: its tests are about path resolution, not the process boundary. The adapter's receipt
stamp (`observation.record`) and doctor's receipt age read `lib.clock`; doctor falls back to the wall
clock only on an install with no canonical plugin. `codex --version` is answered by a stand-in.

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
any future urllib transport, with the host spelled in the conftest and held equal to the client's
endpoint by a test. `tests/test_lib_lazy_imports.py` renegotiates the flat-API contract in the open:
the package carries no import, dynamic import or module `__getattr__` (with a control per form), and
no former flat name binds or imports on it, all checked in-process. Two fresh-interpreter probes are
consolidated away: `test_package_import_alone_is_light` (the no-edges check makes every assertion it
made, statically) and the flat-name owner probe, which repeated `test_leaf_submodule_does_not_drag_in_heavy`. The determinism guide's P2 names the lazy form;
`documentation/issues/1318-requirements.md` records the attribution (#1318 asked for it).

### What each changed test catches
- Codex `session_start` tests: `_core_learnings` returning `""` turns 8 red; the declared real child
  keeps the OS exit status.
- Codex `stop` tests: `_fail` returning 0 turns 10 red; dropping the block on a failed core turns the
  reflection, waiver and nested-directory tests red.
- Codex doctor tests: widening the staleness bound turns the stale-identity test red; reading the wall
  clock in `doctor._now` turns 5 red (the suite clock reaches doctor); `_remove_expired` removing
  nothing turns the receipt-cleanup test red.
- `test_a_hook_leaves_the_index_as_it_found_it`: the hook setting `GIT_OPTIONAL_LOCKS=1` turns the
  `clear --session-start` and `stop` cases red.
- `test_a_products_own_tests_run_in_the_callers_environment`: dropping the hook's restore of the
  caller's `GIT_OPTIONAL_LOCKS` turns `[1]` red.
- `test_G5_…`, `test_G6_…`: breaking `_IntervalGraph.first_parent_range` turns G5 red; a stream that
  always picks the first item turns G5 and G6 red through the shape assertion.
- `TestLiveCollectorGuard`: inverting the host comparison turns it red.
- `test_doctor_ages_receipts_on_a_canonical_clock_that_will_not_load`: catching only `ImportError`,
  `OSError` and `AttributeError` around the canonical clock turns both cases red.
- `TestThePackageCarriesNoEdges::test_init_reaches_no_module`: any import in `lib/__init__.py` turns
  it red; each form in the control parameters is reported.

## Consumer note
none: prawduct's own tests and package layout. `from lib import <name>` no longer resolves the 51
names `lib/__init__.py` used to re-export; nothing outside this repo's tests imported them.
