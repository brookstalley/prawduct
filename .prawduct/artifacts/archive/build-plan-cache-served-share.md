---
artifact: build-plan
version: 2
scope: cache-served-share
branch: feat/cache-served-share
base: develop
working-branches: []
last_validated: 2026-12-09
depends_on:
  - artifact: data-model
governed_by:
  - artifact: data-model
    dispositions:
      - "governance verdicts come from the append-only fact ledger → inapplicable, because no verdict reads the new fields; they are a measurement"
      - "facts are immutable and append-only → conforms: the fields are written once, on the `test-command-run` fact the record already appends"
      - "derived views are never authoritative → conforms: the recorded line and the measurement tool derive from the fact and the report; neither is read back as a source"
      - "a governance document is archived, never deleted → inapplicable, because no document is retired"
      - "chunk state (ruled 2026-10-24, extended 2026-10-27, departure 2026-11-18) → inapplicable, because chunk certification is untouched"
      - "every issue written to the backlog store conforms to the title rules → inapplicable, because no issue is written"
      - "a fact from a newer schema is a loud block → conforms: the fields are additive on an existing kind, and an older reader ignores keys it does not know"
      - "two stores, two lifetimes → conforms: the fields ride the clone-shared `test-command-run` fact, whose reader is `tools/measure-test-runs.py`"
      - "backlog_service_repo selects the authoritative store → inapplicable, because no backlog is read"
partition: "serial: one chunk, and the reader, the fact and the line share one helper"
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the share of a run testament's cache served, beside its counts (#1341)

## Goals

**Response taken:** proceed, citing #1341. The owner asked (2026-12-09) that whenever prawduct reports
a run's passed and failed counts it also says how much of the run testament served from its cache. The
owner then ruled (`.prawduct/owner-rulings.md`, 2026-12-09) the source, testament's JUnit report (route
A), and the display: the share and the test time the cache saved. testament v0.103.0 ships the
properties (testament#1440); this machine's client was upgraded the same day on the owner's yes.

**Product.** `recorded: N passed, 0 failed, K skipped (83% from cache, saved 61 s of test time) in
…`. A run that reached no cache verdict prints neither, never 0%.

**Architecture.**
- One reader in `lib/caching_switch.py`, which already owns testament's JUnit properties: the share of
  ONE report (one declared command's root). It exists only when every leaf `<testsuite>` holding tests
  carries `cache.judged` and both counts, the predicate `cache_verdict` already applies, now shared.
  `time.served` is read on its own and may be absent. `time.ran` is not read: tests run on the client
  count in `cache.ran` but not in `time.ran`, so no figure here divides one by the other.
- A record is several declared commands (here: testament, the node collector, the local
  `requires_history` pytest), and only testament's report carries the properties. So the recorded line
  sums the reports that have a share, and when some report lacks one it says the share covers the tests
  the runner judged (`83% of the N tests the runner judged came from cache`). Inferred first, then
  **ruled (owner, 2026-12-09, `owner-rulings.md`, "#1341: a partial share, and the `Test caching`
  switch")**, which scopes the same day's "neither is shown when any leaf suite lacks `cache.judged`"
  to each command's report.
- The share prints whether or not the `Test caching` switch is on. Inferred first, then **ruled (the
  same entry)** a carve-out from "Off is silent" (2026-12-02), which keeps governing the
  uncacheable-cause verdict: this reports what a run did and blocks nothing.
- Every line that prints a run's counts (the whole record, `--command`, `--narrow` and a scratch
  worktree's run) takes the clause from one helper, and a degraded run shows and keeps none.
- The counts are stored on each declared command's `test-command-run` fact (`suite_ledger.run_body`),
  the per-command record that already holds `wall_seconds` and `tests_seconds`, never on the suite's
  `test-run` fact, which merges commands. Their reader is `tools/measure-test-runs.py`, which reports
  the served share and the test time served across runs: the test-cost program's (#1338) before/after
  measurement.

**Level:** High. The source, the display and both inferences are owner-ruled, and the reader was
checked against a real run: on an unchanged tree its JUnit-derived counts equalled testament's
`--json` `report.cache` for the same run.

## Verification Strategy

Unit tests for the reader over JUnit fixtures; one recorder test through `test-evidence record
--from-junit` for each shape of the line; one ledger test for the fact fields; one measurement-tool test.
A real recorded run of this repo's suite on testament 0.103.0 shows the line at the boundary.

## Build Chunks

### Chunk 01: read, store and print the cache share (#1341)

- **Description:** the reader, the per-command fact fields, the recorded line and the measurement tool's
  summary, with the docs that describe what the recorder reads.
- **Depends on:** none
- **Deliverables:** `caching_switch.cache_share` and the shared judged-suites predicate;
  `suite_ledger.run_body` writes `cache_served`, `cache_ran` and `cache_time_served_seconds` when the
  report has a share; the recorded line's clause; `tools/measure-test-runs.py` reports `cache`;
  `docs/test-report-contract.md` names the properties; a change record; tests.
- **Tests:** the reader: every leaf judged → the sums; one leaf unjudged → none; judged without counts
  (testament before 0.103) → none; `time.served` absent → counts without time. The line: all reports
  judged → the bare share; some → the labelled share; none → no clause. The fact carries the fields only
  for a judged report. The tool sums them.
- **Acceptance criteria:** #1341's three: a recorded testament run prints the share and the time saved
  beside its counts, and its command fact stores them; a run with no cache data prints no share; a run
  where a report lacks `cache.judged` prints none for it, or one labelled as partial.
- **Done when:**
  1. Acceptance criteria met; the touched tests pass and the declared suite is recorded green
  2. Committed as `feat(cache-served-share): … (Chunk 01)`; `/prawduct:critic` run and blocking
     findings resolved
