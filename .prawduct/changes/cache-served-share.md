---
schema: 1
type: feature
scope: cache-served-share
date: 2026-12-09
title: A recorded run says how much of it testament's cache served, and how much test time that saved
closes: [brookstalley/prawduct#1341]
---
Chunk 01. The owner asked that every report of a run's passed and failed counts also say how much of
the run came from testament's cache, and ruled the source (testament's JUnit report, which writes
`cache.served`, `cache.ran` and `time.served` on each judged suite from v0.103.0) and the display
(the share and the test time saved).

`caching_switch.cache_share` reads one command's report: a share only when every suite holding tests
is judged and carries both counts, so a runner older than the counts, a local fallback or another
runner reads as no data, never 0%. The judged-suites rule is now one helper that the cache verdict
uses too. Every recorded line that prints a run's counts (the whole record, `--command`, `--narrow`
and a scratch worktree's run) carries the clause from one helper (`… 25 skipped (83% from cache,
saved 61 s of test time) in …`); when only some of a record's reports have a share, it says the share
is over the tests the runner judged (owner ruling 2026-12-09), and a degraded run shows and keeps none. Each command's `test-command-run` fact keeps `cache_served`,
`cache_ran` and `cache_time_served_seconds`, and `tools/measure-test-runs.py` reports them across
runs as `cache`. The share prints whether or not the `Test caching` switch is on, an owner-ruled
carve-out from "Off is silent", which keeps governing the uncacheable-cause verdict: this reports what
the run did and blocks nothing. `time.ran` is not read, because tests
a runner ran on its own client count in `cache.ran` but not in it.

## Consumer note
A product whose tests run on testament 0.103.0 or later sees its recorded line say what share of the
run the cache served and how much test time that saved. Nothing changes for other runners.
