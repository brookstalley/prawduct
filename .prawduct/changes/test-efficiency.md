---
schema: 1
type: chore
scope: test-efficiency
date: 2026-12-07
title: More of prawduct's own tests are served from testament's cache, and more of the rest say why
---
testament reuses a test's result only when the test read nothing but the tree. Much of prawduct's
suite read more: tests started the hook as a `python3` child, aged files against the wall clock,
read the user's home, the machine's hostname and managed settings, or ran a fake `gh` as a child.
This scope gives those tests what they read and declares the ones whose subject is the read
(`.prawduct/artifacts/build-plan-test-efficiency.md`, chunks 01 to 05).

### Chunk 01: the in-process runner reaches the hook's Python children
`tests/_hook_inproc.py` runs a Python script the hook starts (the reference verifier, a declared
`python3 <script>` test command) in the test process, with the child's argv, cwd, environment,
streams and exit status, and undoes what the script changed to `sys.path`, the environment and the
hook's module state. `-m`, a worker thread and an unmodelled stream still start a real child. A
seam-loader test no longer leaks its broken seam into later in-process hook calls.

### Chunks 02 and 03: hook-CLI tests run in-process
Six delegates moved their files' helpers from a `prawduct-hook` child to `run_hook`, and fake
`git`/`gh` scripts to in-process twins with a parity test each. A test whose subject is the process
boundary (a fresh interpreter, a locale, a shell, a real child's exit) keeps one real child and is
declared `@pytest.mark.uncacheable(why)`.

### Chunk 04: one clock for filesystem ages
Worktree liveness, handoff age, sidecar retention, send-lock and marker ages read
`lib.clock.now()`; a just-written file reads as fresh under the suite's pin, and a test dates an
old file from the suite clock. The recorder's in-progress stamp is still minted on the real clock
(below), so under the pin one minted during a run reads as just started. The transcript cache's eviction order is a sequence, not a clock
read. The hostname and machine scope have test-only pins (`lib.record_progress`), as the build and
code identity already did. An unmanifested review archive's name carries a token, so two sets
archived in one second stay apart.

### Chunk 05: declarations and the rest
The suite runs with an empty `HOME`, no `CLAUDE_CONFIG_DIR`, and a managed-settings directory of
its own (`lib.plugin_activation.PINNED_MANAGED_DIR_ENV`). `.testament.toml` declares the in-progress
recorder tests and the tripwire's shell test; the host-seam goldens are declared as a module.
`documentation/running-tests.md` carries testament's current agent block and says
`test-evidence record --parallel` runs the three declared commands side by side.

### Measured (one run each, 2026-12-07)
Before is `66e67538`, after is this branch's head. Each figure is the named JSON field of the
command beside it.

| | Before | After | Command and field |
|---|---|---|---|
| Wall, no cache, quiet pool | 39.1 s | 28.6 s | `testament run --json --no-cache` → `timing.client.total_s` |
| Total test time, no cache | 1110.9 s | 582.6 s | same run → `report.durations.tests.total_s` |
| Cacheable | 12649 of 14556 (86.9%) | 13913 of 14608 (95.2%) | same run → `report.cacheability[0].counts` |
| Undeclared uncacheable | 1806 (12.4%) | 464 (3.2%) | same field |
| Declared uncacheable | 101 | 231 | same field |
| Served on an unchanged-tree rerun | 11991 (82.4%), 31.2 s | 13152 (90.0%), 21.4 s | `testament run --json` again → `report.cache.fates.served`, `timing.client.total_s` |
| Causes listed | 267 | 60 | `testament cacheability --project prawduct --suite default --limit 400 --json` → `result.suites[0].causes` |
| Non-test paths in at least 90% of closures | 102 | 102 | same → `result.tier2.suites[0].top_files`, `results` at least 0.9 of the largest |
| Boundary record, three commands side by side | | 48.5 s | `time prawduct-hook test-evidence record --parallel` |

A run with another project's batches on the pool took 62.1 s for the same no-cache suite, so wall
time differences of this size between single runs are within noise; total test time and the
cacheable and served shares do not depend on pool load.

### What still cannot be cached, by first cause
From the after no-cache run's `report.items[].cache` (`why` uncacheable, grouped by `at`); a test
blocked by several causes counts under its first.

| Tests | Cause |
|---|---|
| 239 | the recorder's in-progress stamp, minted on the real clock in `bin/prawduct-hook` |
| 88 | recorder tests whose declared command is `python -m pytest`, a real child the twin does not model |
| 29 | the stop-gate fixtures' mock git, which sends the hook to this checkout's `.git/index` |
| 29 | research and measurement scripts under `.prawduct/research/` and `tools/` reading the clock or randomness |
| 13 | `tests/test_host_seam.py`'s unknown-host tests, a hook child per host value |
| 9 | an executable the in-process stubs pass through to a real child |
| 8 | the recorder's pid probe (`ps`) in `record_progress` |
| 7 | `gh` fakes started as children outside `test_git_hygiene_apply.py` |
| 5 | `critic_marker`'s mtime fallback, on the real clock |
| 37 | single tests: git run in this checkout, a loopback socket, test-side clock reads |

### Findings, not changed here
For testament:
- `testament report --json` ran past the coordinator's time limit, so the slow and flaky ranking
  was unavailable.
- An item's `cache` names only its first cause; fixing one reveals the next (the hostname pin
  uncovered the recorder stamp behind it). Listing every cause per item would let a sweep plan once.
- A seeded `random.Random(seed)` is reported as entropy though its output is fixed by the seed.
- A coordinator restart mid-run fell back to the whole suite on this machine without a bound.

For prawduct:
- The largest remaining cause is the recorder's in-progress stamp in `bin/prawduct-hook`
  (`_void_test_evidence`), minted on the real clock and now aged on `lib.clock`. Moving it means
  re-deriving `record_progress._probe`'s comparison with a process's real start; the file is also
  changed on `codex-phase1-spike-1038`, so it waits.
- The stop-gate fixtures (`tests/test_critic_gate_fallthrough.py`, `tests/test_stop_abandoned_critic.py`)
  answer every `git rev-parse` with `.git`, so the hook copies this checkout's own `.git/index` from
  the test's cwd; with the project directory as cwd the gates go quiet. The fixtures should answer
  with their own paths.
- Recorder tests whose declared command is `python -m pytest` still start a real pytest; the
  in-process twin does not model `-m`. Declare them, or give them a stand-in runner where pytest
  itself is not the subject.
- Nearly every test's import closure holds about a hundred plugin modules, because `lib/__init__`
  imports its submodules eagerly; any edit to one invalidates nearly every cached result. Lazy
  re-exports would narrow that.
- CI runs the `pytest` job after `pool`; the subset it runs needs no key and could run beside it.
- `verify-resolutions` refuses once a branch has widened past its last review, `final` records no
  resolutions, and `disposition --fixed` refuses a path that buys a review: a blocking finding fixed
  before fanned-out branches merge waits for the boundary review. Run the verify before merging.

## Consumer note
none: prawduct's own tests and runner configuration. The plugin reads three new test-only
environment names, which nothing outside a test sets, and an unmanifested review archive's name
now ends in a short token after its timestamp
