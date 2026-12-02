---
schema: 1
type: feature
scope: test-caching-wave-b
date: 2026-12-02
title: Products on testament can turn on test caching, so the agent keeps every test cacheable
closes: [brookstalley/prawduct#1276]
---
Owner rulings 2026-12-02. A product whose tests run on testament can turn on one switch, the
`Test caching` row in `project-preferences.md`. With it on, the agent keeps every test cacheable
while it writes it. A product without the switch, or not on testament, sees nothing new.

- **The switch.** `Test caching: on` turns it on; unset reads as off, and only a repo with a
  `.testament.toml` reads the row at all. `/prawduct:doctor` offers it (its *Test caching* check) only once
  every suite has no undeclared uncacheable tests, which `prawduct-hook test-caching` reports from
  testament's own snapshots. Otherwise doctor names the counts and the janitor's test sweep.
- **What it tells the agent.** With the switch on, the session briefing carries one line: read each
  test's cache note on every run of tests you write or change, and fix or declare every undeclared
  cause. The step is in `docs/test-determinism.md` § Cacheable tests. Turning the switch on also
  offers a section for the product's testing document (`templates/testing-cacheable-section.md`).
- **The recorder keeps the runner's verdict.** The test report contract defines two JUnit
  properties any runner can write: `cache-judged` on each suite it checked, and `uncacheable`
  (`<kind> <site> <scope>`) on each test per undeclared cause. With the switch on, a whole-suite run
  keeps them on its `test-run` fact, grouped by cause with a count and the first few tests. A run
  is checked only when every suite carries the marker; a degraded or narrowed run keeps nothing;
  values that fail the token check are dropped and counted.
- **The merge check (`test-uncacheable`).** An undeclared cause on the reviewed tree's whole-suite
  run blocks at the merge boundary and is an observation at mid-build reviews. No run there, or
  one without a verdict, is an observation that the review could not check, never a pass and never
  a block, and `check-pr-hygiene` carries it into the PR description. A newer run without a verdict
  never hides an older one that has one. A cause the static determinism detector also sees appears
  as two findings: one names a line and the other a function.
  testament does not write the properties yet (brookstalley/testament#1174), so until it does the
  check reports that it could not check.

## Consumer note

If your tests run on testament, run `/prawduct:doctor`. Once every suite has no undeclared
uncacheable tests, it offers the `Test caching` switch. If some remain, `/prawduct:janitor
scope=tests` works them through first. Products not on testament see no change.
