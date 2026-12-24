---
schema: 1
type: chore
scope: testament-fly
date: 2026-12-24
title: the test pool may run this repo's suite on rented cloud machines when its own are full
---
The suite carries `fly = true`, testament's consent for a suite to run on machines the pool rents
(Fly, Azure) when its own runners would take too long. The owner asked for it for every suite that
may leave our machines. This repo has one, and it qualifies: it runs in a container, is not
exclusive, needs no browser, Mac or host access, and its code is already public.

Testament takes the key only in a version 3 manifest, so `.testament.toml` moves from version 2 with
its one suite now written as `[suites.default]`, the name testament already gave it. Testament's own
parser reads the two manifests as equal in every field but `fly`. `tools/ci-suite.py` reads the
suite's `command` there, and refuses a manifest that declares any other number of suites, since one
suite's complement says nothing of another's tests.

The first run of each test after this change is not served from the cache.

## Consumer note
none: this repo's own test configuration
