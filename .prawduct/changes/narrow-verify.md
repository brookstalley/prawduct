---
schema: 1
type: fix
scope: narrow-verify
date: 2026-12-02
title: A fixed failing test no longer forces a whole-suite rerun before the follow-up review
closes: [brookstalley/prawduct#1277]
---
Owner ruling 2026-12-02. After a review found a failing test and the builder fixed it,
`/prawduct:critic verify-resolutions` refused (exit 7) until a new whole-suite record landed,
so a one-test fix cost a whole-suite run per round.

- **`test-evidence record --narrow --from-junit <report>`.** Run the fixed tests through your own
  runner with a JUnit report, then ingest it with this. It appends one narrowed fact to the shared
  store, carrying the saved record's failing tests that the report shows passing. It leaves
  `.test-evidence.json` alone, so `test-status` and the PR's gate still need the whole suite.
- **The follow-up review reads it.** When narrow runs on this tree reran green every failure of
  the branch's last whole run and every test file changed since (the `test-ledger` fragment),
  `verify-resolutions` dispatches. The exit-7 refusal names what the round still lacks.
  `test-status` prints `narrow-cleared:` after its stale verdict, and the Critic's protocol rates
  no failure finding in a verify pass after that line.

## Consumer note

When a review's only blocker is a test you fixed, you no longer need to rerun the whole suite before
`/prawduct:critic verify-resolutions`. Run the fixed tests through your runner with a JUnit report
(for example `testament run --junit-xml r.xml -- tests/test_x.py`), then run
`prawduct-hook test-evidence record --narrow --from-junit r.xml`. The whole suite still runs once
before the PR.
