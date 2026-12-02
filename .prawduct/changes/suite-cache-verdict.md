---
schema: 1
type: fix
scope: suite-cache-verdict
date: 2026-12-02
title: The test-caching merge check reads testament's suite-level cache verdict
closes: [brookstalley/prawduct#1285]
---
Owner ruling 2026-12-02 (#1285). testament v0.86.0 writes the cache verdict in each
`<testsuite>`'s properties, because pytest's default `xunit2` JUnit allows none inside a
`<testcase>`. prawduct's reader expected a per-test shape no runner writes, so every testament
run read as "not checked".

- **The contract** (`docs/test-report-contract.md` § Cache verdict) now states the suite-level
  shape: `cache.judged` on a judged suite, one `uncacheable` per undeclared cause as
  `ID KIND SITE SCOPE`, and one `cache.unjudged` per test a judged suite left unjudged. Tokens are
  percent-encoded UTF-8, and `-` is empty.
- **The recorder** joins each cause to its test by `ID`, and drops one that names no test in the
  report. It keeps unjudged tests as a count with their first ids. The per-test shape is no longer
  read; no released runner wrote it.
- **The merge check** reports tests the runner left unjudged as not checked, an observation.

## Consumer note

If your product has `Test caching` on, use testament v0.86.0 or later: its reports carry the
cache verdict in the shape prawduct now reads. An earlier testament writes none, so the merge check
reports "not checked" and never blocks.
