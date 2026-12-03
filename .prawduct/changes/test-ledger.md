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
- **The gates judge each command.** Test freshness and the branch-run check compose the suite's
  verdict command by command (`suite_ledger.compose`): the newest run of each command that met the
  tree decides it, and a re-recorded command supersedes the suite run that was red in it.

## Consumer note

If you declare more than one test command, each is now recorded on its own as well as together,
and the gates judge each command by its own newest run. When one command fails, fix it and
re-record that command alone (`test-evidence record --command 2`); if nothing else changed, your
evidence is current again without re-running the rest. `test-evidence record --parallel` runs
all your commands at once, which suits suites on a remote test pool. A repo with one command
behaves exactly as before.
