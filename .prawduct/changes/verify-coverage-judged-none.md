---
schema: 1
type: fix
scope: verify-coverage-judged-none
date: 2026-12-03
title: verify-coverage no longer reports a coverage pass when it judged no changed file
---
Owner ruling 2026-12-03 (`.prawduct/owner-rulings.md`) brought this site forward from the LNG-5W8R sweep. When a change was entirely in a language the evidence's verifier does not read (Swift under the symbol-grep verifier, which reads Python), every file was out of the verifier's remit and the gate judged nothing. It still closed on `ok: 0 judged changed file(s) covered` with exit 0. That reads as a pass, and architecture.md's per-file dispatch norm forbids reporting a language with no rules as passed.

The gate now closes on `unchecked:` and says how many of the out-of-remit files a test could execute (Swift, or a config file such as `pyproject.toml`) went unread. It still exits 0, because it never gates on files its evidence producer cannot vouch for. Prose keeps `ok: 0`, since nothing there needs a test, and so does a deleted file. A change with some judged files keeps `ok: N`.

The Critic is the line's reader, and its Symbol coverage row acted only on exit 1. Both of its payloads (`goals-1-3.md`, `review-protocol.md`) now say an exit-0 `unchecked:` is neither a pass nor a finding, as the 2026-12-02 ruling has it, and a test pins both copies. That adds +14 tokens to every reviewer route, a declared raise.

## Consumer note
In a product whose changes are in a language prawduct's floor verifier does not read, `prawduct-hook verify-coverage` now ends with an `unchecked:` line instead of `ok: 0 … covered`, and so does a config-only change the floor verifier did not read. Its exit code is unchanged (0), so nothing that keys on the exit status moves. A language-native coverage tool that writes `coverage_level: executed` evidence is still the way to get a real verdict.
