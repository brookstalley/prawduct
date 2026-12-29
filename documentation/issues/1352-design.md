# Issue #1352: `bin/prawduct-hook` becomes a dispatcher and stays one (design)

Status: **proposed, for the owner**. Written 2026-12-29 against develop d9cdb894. No plugin code has
changed. Two decisions are for the owner, each with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1352. Related: #462 (the first split), #1318
(closure breadth, whose remainder was handed here), #1401 (Stop's 2.7 s), #1396 (will edit Stop).

## The goal

Editing one command's code reruns that command's tests, not every test that runs the hook. The file does
not grow back.

## The finding that shapes this

**Moving the command bodies out does not, on its own, rerun fewer tests.** testament counts every import
statement in a file a test reaches, at any depth, and charges a module loaded through
`importlib.import_module` to the file that called it (#1318's findings). So a dispatcher that names ten
command modules puts all ten in the closure of every test that runs the dispatcher, whether it uses
`import` or a lookup table. Edits would then miss the cache as they do now, only in a different file.

The gain comes from a second step: **a command's tests call its module and do not go through the hook.**
The split makes that possible. D1 is the split, and D2 is the step that pays.

## What is there today

Parsed with `ast` on develop:

| Part of the 13,645 lines | Lines |
|---|---|
| 79 `cmd_*` functions | 7,554 |
| 131 other top-level functions and classes | 4,676 |
| Constants, comments, blank lines | 1,415 |

- **Growth was mostly inside existing functions.** From v3.4.0 to v3.14.0, `cmd_test_evidence` went from
  746 to 1,660 lines and `cmd_stop` from 666 to 1,214. Helpers went from 1,673 to 4,729 lines in total.
  A rule about new commands alone would have missed most of it.
- **It is a shared edit point.** 65 non-merge commits have touched it since 2026-11-29. The hunks land most
  often in `cmd_test_evidence`, `cmd_stop` and `cmd_critic_begin`.
- **Tests depend on it broadly.** 130 of 325 test files load or run the hook. They hold 6,491 of 11,546
  test functions (56%, by text match on the loaders and helpers).
- **Every call recompiles it.** Python does not cache the bytecode of a script it is handed. Compiling this
  one takes about 52 ms (median of 9). The same source imported as a cached module adds about 3 ms. Both
  were measured on Python 3.13, not the supported 3.14.

## Design

### D1. One module per area, and a table in the hook

Bodies move, with the helpers only they use, to `plugin/lib/<area>_cmd.py`, the convention
`advisory_cmd.py` already follows. "Lib reach" is how many of the 121 `lib` modules the area's code can
import, directly or through others, by a static walk of import statements. The whole hook reaches 120.

| Module | Commands | Lines moved | Lib reach |
|---|---|---|---|
| `test_evidence_cmd` | `test-evidence`, `test-status`, `validate-evidence` | 2,849 | 73 |
| `stop_cmd` | `stop`, `subagent-stop` | 1,832 | 84 |
| `plan_cmd` | `plan`, `archive-plan`, `plan-backfill`, `lifecycle-repair`, `verify-chunk-refs` | 1,726 | 75 |
| `session_start_cmd` | `clear`, `handoff` | 1,081 | 103 |
| `critic_cmd` | the `critic-*` commands, `validate-partial`, `native-review`, `infer-critic-mode`, `check-cumulative-critic`, `jurisdiction`, `classify-diff-risk` | 1,027 | 86 |
| `learnings_cmd` | the `learnings-*` commands, `check-learnings-pairing`, `audit-learnings` | 551 | 74 |
| `install_cmd` | plugin, repo setup and version commands | 506 | 82 |
| `coverage_cmd` | `coverage-*`, `verify-coverage`, `verify-records`, `norm-index-scaffold` | 501 | 76 |
| `release_cmd` | the release, change-log and `check-pr-*` commands, `check-branch-pushed`, `resolve-base` | 385 | 80 |
| `operator_verification_cmd` | its three commands | 179 | 5 |

Line counts exclude helpers that two areas share. Those go to the `lib` module that owns the subject; the
argument guard `_reject_unknown_args` gets a small `cli_args.py`. The other 18 commands (381 lines) are
mostly a call into a `lib` function that already exists, so they need a table row and no new module.

The `if/elif` chain in `_dispatch` becomes one table. A row holds:

- the command's module and function;
- what the command takes: argv, one positional, nothing, or the hook's stdin;
- the exit code when `lib/` cannot be imported.

The last column is needed because today's answers differ: 36 handlers return 1, six return 0 and three
return 3. One loader replaces the copies, and each command's code and message are carried over unchanged.

The argument-shape column replaces `_NO_ARGUMENT_COMMANDS`, `_NO_ARGUMENT_NOTE_ONLY_COMMANDS` and
`_SINGLE_POSITIONAL_COMMANDS`. `test_hook_argument_shape.py` reads the shape out of `_dispatch`'s source
today, and would read the table. The skew and ephemeral-worktree tables stay as they are.

### D2. Tests call the command's module

A new helper, `tests/_command_inproc.py`, gives a test what `run_hook` gives it (streams, cwd, environment,
state reset, exit code) for a function in a `*_cmd` module. **It must not import `_hook_inproc` or name the
hook**, or the edge returns. The parts the two share move to a third file that names neither.

Tests then fall in two groups:

- **Through the hook:** the table, argument shape, `--project-dir`, skew, the ephemeral-worktree refusal,
  the error floor, and one end-to-end run per command.
- **Through the module:** everything else a command does.

**What this buys, and what it does not.** An edit to one `*_cmd` module would rerun its own tests and the
hook group. An edit to `gates.py` or `evidence.py` would still rerun nearly everything: 48 `lib` modules
import each other in one cycle, holding 62,254 of `lib`'s 97,571 lines, and nine of the ten areas reach it.
Breaking that cycle is separate work, and this design does not claim its benefit.

### D3. What stays in the hook

1. **The bootstrap:** the Python floor check, the host-seam loader, `_plugin_root`. These run before `lib`
   can be trusted. The hook must still parse on old interpreters. The moved code no longer has to.
2. **Everything before dispatch:** `--project-dir`, argument shape, skew, ephemeral worktree. The 19
   functions used only here are 901 lines. They stay because a damaged `lib/` must not pre-empt a command's
   own handling (the hook-surface learning on pre-dispatch code).
3. **The table, `main`'s error floor, and the usage text.**

**The inline mirrors go.** The YAML scalar readers and `_SESSION_GITIGNORED_PATHS` are copies of `lib.core`
kept so the hook's top level stays light. Every user of them moves to `lib`, where importing `core` is
ordinary. The hook's own comment already says session start pays for `core` anyway. Their parity tests go
with them. Any case that covers the `core` reader and has no twin there moves first.

Two module variables need care, because the hook starts fresh on each call and `lib` modules do not in a
test process:

- `_CALLER_OPTIONAL_LOCKS` is set in `main` and read when a product's test command is run. It needs an
  owner in `lib` that `main` sets.
- `_PROJECT_DIR_OVERRIDE` stays in the hook. Commands already receive `project_dir`.

`tests/test_hook_inproc.py` derives mutable module state from the code, so it should report any missed one.

### D4. What stops it growing back

One test file, `tests/test_hook_is_a_dispatcher.py`, with three checks:

1. The hook defines no `cmd_*` function.
2. Its top-level function names equal a list in the test. A new helper fails until someone adds it there,
   and the failure message says where command code goes.
3. It is no longer than a pinned number of lines, set at the size the last chunk leaves, plus 5%. This
   catches growth inside a function that is already listed.

Today's file fails all three. The v3.0.0 file, 3,197 lines against 2,002 at v2.0.14, would have failed
check 3, so the regrowth would have been caught early. Checks 1 and 3 are shown
red once on today's file, and check 2 on a planted helper.

Raising the number is a one-line edit, so this makes growth visible in review. It does not prevent it.

A fourth check protects D2: no test outside a named list reaches `_hook_inproc` or loads the hook. Without
it, new tests drift back to the hook and the cache gain erodes unseen.

## Rejected

- **Split only, as in #462.** It gives the 50 ms and a smaller file, and leaves the test cost in the issue
  unchanged.
- **A lazy table to hide the modules from the runner.** #1318 measured this shape in `lib/__init__`: it cost
  the same breadth as eager imports.
- **A lint on the length of a `cmd_*` body.** Helpers nearly tripled between v3.4.0 and v3.14.0, and a body
  lint counts none of that.
- **Breaking up `cmd_test_evidence` and `cmd_stop` in the same change.** A pure move can be reviewed by
  comparing bodies. A move with a rewrite cannot. The long functions stay long, in their own files.
- **A size limit on every `*_cmd` module.** No measured cost supports a number yet.

## Decisions for the owner

**1. Does this item include moving the tests off the hook (D2)?** It is the larger part of the work, up to
130 test files, and the only part that reruns fewer tests. Without it, the issue should be restated as
startup time and file size. **Recommended: yes, area by area, in the chunk that moves the area.**

**2. Does this go before #1396's Stop work?** Both edit Stop, and a moved function turns every open edit to
it into a hand merge. **Recommended: move Stop last, and only when no open branch edits it.** The other
areas do not wait. PR #1408 (#1397) changes nothing under `plugin/`, so it is not in the way.

## Build

Effort L. Each chunk is mergeable alone, and the hook works after each.

1. **Prove the gain on the smallest area.** The table, the loader, `operator_verification_cmd`,
   `_command_inproc.py`, and that area's tests. Then edit a comment in the new module and read how many
   tests testament reruns, against the same edit in the hook on develop. **If the count does not fall to
   about the area's own tests plus the hook group, stop and bring the reading back.** The rest depends on it.
2. `test_evidence_cmd`, the largest area and the most edited.
3. `plan_cmd` and `learnings_cmd`.
4. `critic_cmd` and `coverage_cmd`.
5. `release_cmd`, `install_cmd`, and table rows for the thin commands.
6. `session_start_cmd`, with the mirrors removed.
7. `stop_cmd`, then D4's checks at their final values and the `architecture.md` text.

D4's check 3 lands in chunk 1 at the size that chunk leaves, and each chunk lowers it.

**Every move chunk shows that nothing changed:**

- An `ast` comparison of each moved function before and after, listing the differences. Expected ones are
  import lines and names now read from `lib`.
- The golden tests of SessionStart, Stop and SubagentStop output (`tests/test_host_seam_golden.py`) pass unchanged.
- Tests that patch a name on the loaded hook now patch the module that uses it. Ten test files do this. A
  patch left on the hook would do nothing, so each is checked by breaking the behaviour it guards.
- Tests that read the hook's source text are repointed, and each is seen to fail once on its new target. A
  "this text is absent" check would otherwise pass against an emptied file. About 40 files match a loose
  search for this; the exact list is made in each chunk.

**Done when:**

- The four checks in D4 pass, and each was seen to fail.
- A one-line edit to `test_evidence_cmd.py` reruns fewer tests than the same edit in the hook did on the
  chunk 1 baseline, with both counts in the change record.
- `prawduct-hook version` is timed before and after on Python 3.14, and both figures are recorded.

## Not checked

- **testament's reading of the new shape.** testament is not installed where this was written. The rule is
  quoted from #1318's findings, and chunk 1 measures it.
- **How testament links a test to the hook,** which `_hook_inproc` reads as a file and does not import.
  #1318 found that the runner reaches the hook from more tests than its static model did, for reasons not
  attributed. If something every test loads causes that, D2 does not pay until it is found.
- **Whether installed plugins can write bytecode.** On a read-only plugin directory the 50 ms saving does
  not appear.
- **How much of Stop's 2.7 s this removes.** At most the compile time, about 2%. #1401 owns the rest.
