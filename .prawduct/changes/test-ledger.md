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
  reader of suite runs, in this plugin or an older one, takes one command's run for the suite.

## Consumer note

If you declare more than one test command, each is now recorded on its own as well as together.
`test-evidence record --command 2` runs or ingests just the second one, and
`test-evidence record --parallel` runs them all at once, which suits suites on a remote test
pool. Nothing you rely on reads these records yet, so your gates behave as before.
