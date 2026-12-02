---
schema: 1
type: feature
scope: test-caching-wave-b
date: 2026-12-02
title: Products on testament can turn on test caching, so the agent keeps every test cacheable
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

## Consumer note

If your tests run on testament, run `/prawduct:doctor`. Once every suite has no undeclared
uncacheable tests, it offers the `Test caching` switch. If some remain, `/prawduct:janitor
scope=tests` works them through first. Products not on testament see no change.
