---
schema: 1
type: chore
scope: test-cacheability
date: 2026-12-09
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
`rev-parse --absolute-git-dir` with a directory beside it that holds an index, and the parity tests
cover the argv.

### Left for #1340, by the owner's scope ruling
The small subprocess group (`tests/test_host_seam.py:_run`, `git_hygiene._gh_json`,
`tests/test_git_hygiene.py:run_hook`, `gitstate.git_ignore_rules`,
`tools/measure-alignment-yield.py:_saved_blob`), `.prawduct/research/native-review-paired/compare.py`
(clock at `stop_progress`, entropy at `blind_sheet`), and the tail. Seen while measuring: the stop-gate
fixtures in `tests/test_plugin_runtime.py` and `tests/test_atomic_state_writes.py` have the same
`rev-parse` answer as the two fixed here and are not blamed in the files run; `critic_marker`'s
mtime fallback (5 tests) and a real hook child in `tests/test_clock.py` remain.

## Consumer note
none: prawduct's own tests, plus the recorder's in-progress stamp, which reads the plugin's clock
(identical unpinned) and which `test-status` compares as an elapsed time.
