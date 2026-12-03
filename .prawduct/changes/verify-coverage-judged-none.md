---
schema: 1
type: fix
scope: verify-coverage-judged-none
date: 2026-12-03
title: verify-coverage no longer reports a coverage pass when it judged no changed file
---
Owner ruling 2026-12-03 (`.prawduct/owner-rulings.md`) brought this site forward from the LNG-5W8R sweep. When a change was entirely in a language the evidence's verifier does not read (Swift under the symbol-grep verifier, which reads Python), every file was out of the verifier's remit and the gate judged nothing. It still closed on `ok: 0 judged changed file(s) covered` with exit 0. That reads as a pass, and architecture.md's per-file dispatch norm forbids reporting a language with no rules as passed.

The gate now closes on `unchecked:` and says how many changed source files the verifier did not read. It still exits 0, because it never gates on files its evidence producer cannot vouch for. Prose out of remit keeps `ok: 0`, since nothing there needs a test, and a change with some judged files keeps `ok: N`.

## Consumer note
In a product whose changes are in a language prawduct's floor verifier does not read, `prawduct-hook verify-coverage` now ends with an `unchecked:` line instead of `ok: 0 … covered`. Its exit code is unchanged (0), so nothing that keys on the exit status moves. A language-native coverage tool that writes `coverage_level: executed` evidence is still the way to get a real verdict.
