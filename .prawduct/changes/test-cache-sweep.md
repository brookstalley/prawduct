---
schema: 1
type: chore
scope: test-cache-sweep
date: 2026-12-09
closes: [brookstalley/prawduct#1340]
title: Every test testament could not cache is fixed or declared, and a declared test that ran on every run is cheaper
---
The sweep the owner asked for on 2026-12-09 (`.prawduct/owner-rulings.md`, "#1349's removal
budget, the test-cache sweep, and checking the stage line", item 2, recorded on
`fix/1349-reap-interrupted-removal`, which owns that file): each cause testament's
cacheability report listed is fixed or declared expected, measured before and after. It carries out
the 2026-12-07 ruling (4) and follows the three causes fixed in `.prawduct/changes/test-cacheability.md`.

A full pool run of `develop` at `05d06c21` listed 25 causes over 77 tests, all in suite `default`,
the only testament suite here; no cause sat in a suite that can never be cached. After this change a
full run lists none. Database suites: none here.

### Fixed
- **The research comparison and two tools scripts.** `compare.py`'s `stop_progress` reads
  `lib.clock`; its blind sheet orders each pair, and the sheet, by a hash of the seed and the item's
  own ids instead of `random.Random` (as reproducible per seed, and no draw).
  `measure-duplicate-calibration.py` samples by the same kind of hash, and
  `measure-alignment-yield.py` reads its date from `lib.clock` and its git history through one seam,
  `_git_rev_parse`, which the tests answer.
- **`git-tidy` and stranded-work tests.** The hook runs in-process (`_hook_inproc.run_hook`); `rm`
  children are `shutil.rmtree`; `gh` is answered at the `subprocess.run` that `_gh_json` calls, so its
  parsing and failure paths still run; the unreadable-git test passes `--offline`, `gh` not being
  its subject.
- **Host seam.** The unknown-host cases run the hook, `banner.py` and `digest.py` in-process; the
  deleted-cwd case deletes the directory itself instead of through `sh`.
- **The tail.** CLI tests given `/x` or `/nowhere` get their own temp directory; the deferral tests
  run from a temp directory, not the checkout; the unreachable-collector test fails the transport the
  way a refused connection does (the real refusal stays declared in
  `test_stats_contribution_consent.py`).
- **`critic_marker`'s mtime fallback reads `lib.clock`**, as every other filesystem age does (the
  2026-12-07 ruling (1)). Unpinned it is the same instant; under the pin a marker written in the run
  has a negative age, read as fresh. `tests/test_clock.py`'s list of wall-clock reads is now empty.

### Declared, because the read is the test's subject
This checkout's own repository (the onboarding probes on this repo, the active plan via `.git/HEAD`,
the origin remote in `.git/config`, the git toplevel, the committed alignment baseline's commit
basis); a machine with no git and the caller's own git configuration; a hook child stamping the
session (`test_clock.py`); and one real `prawduct-hook` child under an unknown host, the boundary
the host-seam file otherwise no longer starts.

### Declarations audited
Every declaration was lifted for one pool run (scratch tree, never committed). None is removed: 286
tests still read what their declaration says; 14 in `test_path_reference_resolution.py` came back
cacheable only because a per-process memo (`_tracked`) carries the `git ls-files` read to whichever
test runs first; four `test_hook_inproc.py` parameters that refuse before launching share a marker
with six that launch, for a millisecond of test time.

### Cheaper declared tests
A declared test runs on every run, an unchanged tree included. The input-model test in
`test_hook_inproc.py` checked 120 `input=` combinations against the real `subprocess.run` with an
interpreter child each; it starts `true` (outcomes identical: 46 of 120 raise either way), from
about 8 s to under 0.1 s.

### Tests changed, and what turns each red
- The hook-child scan in `test_hook_inproc.py` proves its reach by the files it read (more than
  250, conftest and itself among them) and by the hook children kept on purpose (the host-seam
  goldens and the unknown host's child): its old floor, more than 50 hook children, fell to 50 as
  this change moved children in-process. Red if the scan reads nothing or its pattern stops
  matching a real hook child.
- The corrupt-baseline test in `test_measure_alignment_yield.py` closes its window with a read date
  and asserts the corrupt file's refusal: with the read date now the pinned clock's, it had passed
  on the open-window refusal without reaching the file. Red if a corrupt baseline is overwritten.
- The SessionStart scripts run in-process through one runner, `_hook_inproc.run_script`, beside
  `run_hook` (the host-seam, digest and banner tests had three of their own), and `fake_gh` answers
  through `stub_children`. A digest started in a deleted directory keeps a real interpreter child,
  declared. Red as before, and the child red if the interpreter's start in a deleted directory
  breaks the digest's message.
- The conftest's mode-change observer is installed once per process. A test that configures a
  second copy of the conftest (`import tests.conftest`) had wrapped the observer in its twin, so a
  later test in the same worker had a product's mode change credited to it; a local run of the
  whole suite failed `test_conftest_guards.py` that way. `test_test_report_scope.py` now asserts
  the configure leaves the observer in place: red if the configure installs it again.
- Every converted test keeps its assertions; each goes red on the production change it pinned
  before (an unknown-host block dropped from `stop`, `clear`, `subagent-stop`, `banner.py` or
  `digest.py`; `_gh_json` no longer mapping a failed `gh`; `_saved_blob` no longer catching a git
  error; `_get` no longer mapping `URLError` to `FetchError`; the marker's mtime fallback removed).

### Measured
One run of each, on 2026-12-10 between 00:08 and 00:32 UTC, on a pool that was not quiet (other
projects' work queued; the `lanes` figure says how much of it this run got). Before is `develop` at
`05d06c21` (tree `cfd881471536`), after is this branch at `abde35c4` (tree `eb3de08888a0`). Each
figure comes from the run's own envelope, `testament run --json --advice always [--no-cache]`, by
the expression beside it.

| Figure | Before | After | Read from the envelope |
|---|---|---|---|
| Wall time, every test run (`--no-cache`) | 91 s on 26 lanes | 23 s on 80 lanes | `report.durations.parallel.execute_s`, `.lanes` |
| Total test time, every test run (`--no-cache`) | 621 s | 842 s | `report.durations.parallel.unit_s` |
| Tests that can be cached | 14,556 of 14,937 (97.4%) | 14,624 of 14,938 (97.9%) | `report.items[].cache.fate` not `declared` or `uncacheable` |
| Tests uncacheable for a cause nobody declared | 77, 25 causes | 0 | `fate == "uncacheable"` |
| Tests declared uncacheable | 304 | 314 | `fate == "declared"` |
| Served from cache, unchanged tree run again | 13,818 of 14,937 (92.5%) | 13,839 of 14,938 (92.6%) | `report.cache.served` |
| Test time of that rerun | 184 s | 140 s | `report.durations.parallel.unit_s` |

- The wall and test-time rows are noise: the pool gave the two runs 26 and 80 lanes, and per-test
  times move with the runner's load. This change saves a few seconds of test time per run (the
  input-model test, about 8 s), which a single run on a loaded pool cannot show.
- The served share barely moves. The 67 tests freed here are under half a percent of the suite;
  the rest that ran are testament's tier-1 spot checks (`checked`, 721 and 768, a random 5%) and
  the declared tests, which run every time.
- An unchanged tree's rerun reads its served share only once the store has caught up: started
  seconds after the `--no-cache` run, the same reruns served 102 (before) and 0 (after), refused as
  `plugin` and `not_stored` (Findings). The figures above are from reruns 8 to 20 minutes later.
- Closure breadth, from the runner's closure data
  (`testament cacheability --project prawduct --suite default --json`, `.result.tier2.suites[0]`):
  no non-test module sits in 90% of closures. The most-shared files are in 244,118 of the
  1,381,821 results that carry a closure over the last seven days (17.7%): 60 files tied at that
  figure, `plugin/VERSION`, `.prawduct/`, `plugin/lib/__init__.py` and 57 `plugin/lib/` modules,
  the list's cap. The window spans every branch's runs for seven days, so this change cannot move
  it yet; the figure is the same before and after.

### Findings, not changed here
For testament:
- A rerun soon after a run serves little. Seconds after a `--no-cache` run of `develop`, a rerun
  served 102 of 14,937 and refused 9,436 as `plugin`; 2.5 minutes later, 98 served and 10,571
  refused the same way (`report.cache.not_served`). On this branch a rerun 40 s after its
  `--no-cache` run served none and refused 4,729 as `not_stored`. Twenty minutes later both trees
  served 92.5%. The `plugin` refusal is `cacheserve.produced_at_floor`: a verdict whose execution the
  store has not matched within `SAME_RESULT_S` reads as below the plugin floor. A waiting agent
  sees a cold cache it cannot tell from a broken one; the refusal could say the execution is not
  stored yet.
- Closure data answers only "the most-shared files": `tier2.suites[].top_files` stops at 60 entries
  (all 60 tied here) and gives no per-test closure size, so "how many modules sit in 90% of
  closures" has to be derived against a denominator it does not print.
- The "keep them true" recipe (lift every decline, run once, keep the ones still uncacheable) calls
  a test stale when it reads through a per-process memo another test filled first: 14 here.
- `testament report --json --project prawduct` timed out (`timeout`, `ran: 0`); `trend`, `time`
  and `tests` answered.

For prawduct and this repo:
- Closure breadth follows the hook's size. A test that runs `bin/prawduct-hook` in-process, which
  is the runner's remedy for a hook child, has all of `plugin/lib/` in its closure, because the
  13,586-line hook imports each module inside the command that needs it and testament counts
  function-level imports. Such a test is reused across test-only and prose changes and reruns on any
  library change. Splitting the hook's commands into modules of their own would narrow it.
- Declared tests run on every run, an unchanged tree included: 314 tests, 110 s of test time in the
  after run (`fate == "declared"`, summed `duration_s`). Most of it is waiting that is their
  subject: the recorder's in-progress tests (20 s), the host-seam goldens (17 s), real pytest
  children.
- The recorder's third `test_commands` entry runs `pytest tests/ -m "requires_history or
  requires_local_cache"` outside testament, so every record collects all of `tests/` to run the
  nine marked tests, uncached.

For files other branches are changing, to apply later:
- `.testament.toml` (`chore/ci-ranch`): nothing stale. The whole-file decline of
  `test_path_reference_resolution.py` stays, because of the memo above.
- `tests/test_ci_suite.py` (`chore/ci-ranch`): the `_SPEAKS_TO_LOOPBACK` marker's reason names the
  loopback server, while the read testament reports is a clock in the stand-in server; the comment
  above it names both and the reason one.
- `documentation/running-tests.md` (`chore/ci-ranch`): the agent block is v8, the current one
  (`testament guide agent-block --raw`); nothing to refresh.
- `plugin/lib/git_hygiene.py` (`fix/1349-reap-interrupted-removal`): `_gh_json` starts `gh` through
  the module's `subprocess.run`, which is where the tests answer it; a seam of its own would let a
  test stand in for `gh` alone.

## Consumer note
none: prawduct's own tests and research scripts, plus the Critic marker's mtime fallback, which
reads the plugin's clock (identical unpinned).
