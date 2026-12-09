---
schema: 1
type: chore
scope: test-cacheability
date: 2026-12-09
closes: [brookstalley/prawduct#1315, brookstalley/prawduct#1317, brookstalley/prawduct#1320]
title: The recorder's in-progress stamp is on the plugin's clock, and the in-process stand-ins stop letting children escape
---
A follow-on to the test-efficiency sweep (`.prawduct/changes/test-efficiency.md`), taking its
"Findings, not changed here" in the order `testament cacheability` lists the causes (#1315, #1317,
#1320). Three groups of causes, one commit each. The owner ruled the scope at these three (2026-12-09,
`.prawduct/owner-rulings.md`); the rest is #1340 (below).

### The recorder's in-progress stamp is minted on `lib.clock` (#1315)
`_void_test_evidence` stamped the running recorder's start with `datetime.now`, the last wall-clock
read on the recorder's path and the cause blamed for 236 tests. It reads `lib.clock` like the void's
own `timestamp`. `record_progress._probe` compared that stamp with the process's start on the wall
clock; it now compares two elapsed times, the process's age from `ps` and the time since the stamp on
`lib.clock`. Unpinned, and so in production, the verdict is the one the wall-clock comparison gave.
Pinned, a stamp minted during the run is 0 s old, so no process can read as started after it: only
a stamp older than the pin can read as a reused pid (`test_a_reused_pid_is_not_the_recorder` dates
its stamp 2000-01-01), and a recorder that really is running reads as running. `lib/clock.py` and
`tests/test_clock.py` no longer list the hook and `record_progress` as wall-clock readers.

Tests on these paths take the suite's clock: the cache-verdict ingest dates its report from a fixed
instant, the dispatch and release-readiness in-progress records are stamped `suite_stamp()`, the
recorder probe tests stamp from `lib.clock`, and poll deadlines are monotonic. The test that pinned
the stamp to the real clock is renegotiated to the contract that replaced it. Tests that start a real
recorder declare it, and the others probe a `ps` stand-in (`_hook_inproc.process_table`) that answers
the one question `record_progress` asks and refuses any other; a declared test checks its rows against
a real `ps`.

### The in-process child stand-ins (#1317, #1320)
`tests/_hook_inproc.py`: the stub and the Python-child twin refuse what `subprocess.run` refuses
(`input=` beside `stdin=`, `capture_output=` beside a stream, a keyword `Popen` does not know, an
input of the wrong type for the stream's mode, a positional beyond `Popen`'s), checked against
`Popen`'s own signature. The twin also raises `Popen`'s `FileNotFoundError` or `PermissionError` for a
command that cannot launch instead of starting a child, and leaves a stubbed name alone.

Recorder tests whose run was `python -m pytest`: those that only seed a record (tree validity,
degraded, static content, session anchor, the green-is-evidence directive, the untracked-file
warning) ingest a green report through `_record_green`, dated past every write so the tree is
captured; those whose subject is the recorder's own run of pytest, its fallback, or commands side by
side declare it uncacheable with that reason. `git-tidy`'s command tests call the entry point
in-process with one declared real child comparing the two, and the ephemeral-worktree guard tests
answer `gh` with a stand-in that cannot reach GitHub.

### The stop-gate fixtures' mock git has a git directory of its own
The mock git answered every `rev-parse` with `.git`, so `evidence._seed_temp_index` copied the
`.git/index` of whichever checkout the test ran in. The mock, script and stub alike, answers
`rev-parse --absolute-git-dir` with a directory of its own that holds an index (the fix round below
moved the mock into one builder).

### Left for #1340, by the owner's scope ruling
The small subprocess group (`tests/test_host_seam.py:_run`, `git_hygiene._gh_json`,
`tests/test_git_hygiene.py:run_hook`, `gitstate.git_ignore_rules`,
`tools/measure-alignment-yield.py:_saved_blob`), `.prawduct/research/native-review-paired/compare.py`
(clock at `stop_progress`, entropy at `blind_sheet`), and the tail. Seen while measuring:
`critic_marker`'s mtime fallback (5 tests) and a real hook child in `tests/test_clock.py` remain.

### Fix round (review findings R-1, N1 to N7)
- **R-1.** Five test files each built their own mock git, a script and a stub, and a copy not
  taught a new argv answered `.git`. `tests/_hook_inproc.py:write_mock_git` builds the script and
  the stub from one answer table, with a git directory and index of its own, and
  `mock_parity_mismatches` plus one parity test in `tests/test_hook_inproc.py` hold them equal;
  a scan test refuses a hand-built `.git` answer anywhere else. Moved: the stop-gate fixtures of
  `test_critic_gate_fallthrough`, `test_stop_abandoned_critic`, `test_plugin_runtime`,
  `test_atomic_state_writes` and `test_pr_skill`, the last two (and `test_plugin_runtime`) newly
  answering `rev-parse --absolute-git-dir` with the mock's own directory. No further member found.
- **N1.** The `input=` refusal follows `Popen.communicate`'s two paths, checked against the real
  function over 120 stream, mode, input and timeout combinations: empty inputs and `input=b''` with
  `text=True` are accepted, and bytes for a text pipe is an `AttributeError` once there is more than
  one pipe or a timeout.
- **N2.** `prawduct-hook` drops the module-level `datetime`/`timezone` import its only user
  stopped needing.
- **N3.** Reused-pid detection under the pinned clock: a stamp minted in the run is 0 s old, so only
  a stamp older than the pin can read as reused; unpinned (production) the verdict is the
  wall-clock comparison's. The claim above, `lib/clock.py` and the probe's comment say so.
- **N4.** The names a stand-in answers live in `_hook_inproc._stubbed_names`, not on an attribute a
  test's spy around `subprocess.run` drops, so the twin leaves them to their stub on a machine with
  no such binary.
- **N5.** Prose that still described a real-clock stamp is rewritten (the in-progress tests, the
  `_AFTER_THE_PINNED_INSTANT` comment, an ingest's assertion message, `test_clock`'s example).
  `_local()` stamps from the pinned instant, so the 2999 stamp stays only for the tests whose
  subject is a stamp after the pin.
- **N6.** `process_table` answers a `ps` by any path, as `stub_children` routes it.
- **N7.** A `cwd` that is not a directory is the real call's error to raise, not `argv[0]`'s.

## Consumer note
none: prawduct's own tests, plus the recorder's in-progress stamp, which reads the plugin's clock
(identical unpinned) and which `test-status` compares as an elapsed time.
