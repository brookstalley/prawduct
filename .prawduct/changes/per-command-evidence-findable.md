---
schema: 1
type: docs
scope: per-command-evidence-findable
date: 2026-12-09
title: A second suite's test evidence is findable where agents look
---
A product agent running a second required suite never found that `test_commands` already keeps one
record per declared command (`test-evidence record --command`), because every description framed the
key as "one command per environment"; the boundary review then reported the suite "not run"
(upstream report #1345, triaged 2026-12-09). The owner ruled the three carriers below (2026-12-09).

- `building.md` Verify says several always-owed suites are `test_commands:` entries, the existing
  suite listed too, each recorded alone via `--command <n>`, and that a path-conditional suite has no
  declaration yet.
- `project-state-keys.md`, the `project-state.yaml` template comment, and the recorder's messages and
  comments describe `test_commands` as several suites (a slow suite beside a fast one, not only
  backend + web + mobile); `project-state-keys.md` also says the PR gate wants a current record of
  every declared command.
- `review-protocol.md` Goal 1: a suite the project's instructions require that `test_commands` lacks
  is "no recorded evidence", never "not run"; only an always-owed one is remedied by declaring it.

`tests/test_per_command_evidence_findable.py` pins each carrier to its paragraph. #1345 stays open for
its design question: how a declaration says a suite is owed only when some paths change.

## Consumer note
If your project requires more than one test suite, list each one under `test_commands:` in
`.prawduct/project-state.yaml` (your existing suite included) and record a suite alone with
`prawduct-hook test-evidence record --command <n>`. Every declared suite is then required at every PR;
a suite needed only when certain paths change cannot be declared that way yet.
