---
schema: 1
type: feature
scope: test-ledger
date: 2026-12-02
title: Each declared test command is recorded on its own, with per-test results
closes: [brookstalley/prawduct#1289, brookstalley/prawduct#1096, brookstalley/prawduct#1278]
---
Owner ruling 2026-12-02 ("test proportionality, wave 2 ledger design"); design and its consumers'
questions in `.prawduct/artifacts/test-evidence-ledger-design.md`.

- **One record per command.** `test-evidence record` appends a `test-command-run` fact for each
  declared command whose report it read: that command's counts, wall and summed test time, and a
  pointer to its per-test results, kept in content-addressed files beside the evidence store.
  `record --command <n|id>` runs or ingests one command alone and leaves the saved suite record
  untouched; `record --parallel` runs the declared commands side by side. A kind of its own, so no
  older plugin takes one command's run for the suite.
- **The gates judge each command, from one rule.** Test freshness, the PR and Stop gates and the
  branch-run check all compose the suite's verdict command by command (`suite_ledger.compose`):
  the newest run of each command that met the tree decides it, wherever it was recorded, and a
  re-recorded command supersedes the suite run that was red in it. The worktree's saved record is
  one of those runs, no longer an answer ahead of them, so a red run of one command recorded after
  a green record makes the suite stale, as does a red narrow rerun on the same tree from another
  worktree. A run whose tree moved while it ran still denies when red. A restamp is ordered by the
  run whose counts it reused (`run_timestamp`), so it cannot hide a later failure.
- **A fix round passes on a narrow run.** `record --narrow --from-junit <report>` (with
  `--command <n|id>` when several commands are declared) records one command's narrow rerun with
  its per-test results. On the same tree it overlays that command's last whole run test by test:
  a later failure turns it red, and a test that failed and then passed is flaky, judged by
  `flaky_policy`; a rerun that reports itself degraded clears nothing. After a fix,
  `verify-resolutions` dispatches once each command's narrow runs on the current tree rerun green
  every test that command's last whole run on the branch failed, and they select every test file
  changed since; the refusal names what is still missing. `test-status` and the PR still owe the
  whole suite.
- **Old per-test results are pruned, and the cost is visible.** After each record the recorder
  deletes per-test result files older than 30 days, keeping each command's newest run per branch
  while the branch exists;
  `evidence status` and the store's size advisory report what is left. `stats` counts command runs
  beside suite runs, and `tools/measure-test-runs.py` counts a record as one run and reports wall
  time apart from summed test time.
- **The Critic sees slow tests in changed test files.** When a recorded run timed a test in a
  test file the diff changes at over a second, or among its slowest tenth, the review's signals
  line names it as `test-economy:` evidence. It goes by file, not by test, so a slow test the diff
  left alone in a changed file is named too. Nothing is added when there are none.

## Consumer note

If you declare more than one test command, each is now recorded on its own as well as together,
and the gates judge each command by its own newest run. When one command fails, fix it and
re-record that command alone (`test-evidence record --command 2`); if nothing else changed, your
evidence is current again without re-running the rest. `test-evidence record --parallel` runs
all your commands at once, which suits suites on a remote test pool. A repo with one command
behaves as before, except that a red run recorded after your saved record on the same tree, from
any worktree of the clone, now makes the suite stale.

After a review's fix, rerun through your runner the tests your last whole run failed plus every
test file you changed, with a JUnit report, and ingest it with `test-evidence record --narrow
--from-junit <report>` (add `--command <n>` if you declare several commands). The follow-up
`/prawduct:critic verify-resolutions` then dispatches without a whole-suite run; if something is
missing, its refusal says which test or file. The whole suite still runs once before the PR.

Per-test result files are kept 30 days, or while they are a command's newest run on a branch that
still exists, and the recorder prunes the rest itself. A review may now name the slow tests in the
test files you changed, as your recorded runs timed them; it is evidence for the reviewer, and
nothing is blocked by it.
