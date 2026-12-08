---
schema: 1
type: fix
scope: root-proof-tests
date: 2026-12-08
title: The suite passes when it runs as root, and the guard that should have kept it so now sees every permission fixture
closes: [brookstalley/prawduct#1333]
---
A CI run on a runner that executes the suite as root failed four tests. Three asserted that a
read-only or unreadable fixture refuses a write or read, and root walks through any mode, so the
refusal never happened. They now carry `@pytest.mark.non_root`, which the shared conftest hook skips
under root. The marker already existed for this. Its guard test, though, looked for the literal
`chmod(0o000)` in a file, so a read-only directory written as `stat.S_IRUSR | stat.S_IXUSR` or
`0o500` went unseen. The guard now reads each test's own body, and any same-module helper it calls,
for a `chmod` whose mode lacks owner read or write. It requires the mark on the test, its class or
the module, and it refuses a hand-written `geteuid` skip, since that is a second copy of the rule.
The seven that existed became the marker. One more test that drops its own access, read-only
scratch cleanup, was unmarked and now carries the mark: under root it proved nothing.

The fourth failure was not about root. The plugin-cache size test counts allocated blocks, as `du`
does, and its payload was 5000 repeated bytes, which a compressing filesystem (ZFS, btrfs) stores in
almost nothing. That is inferred from the failure and the design; the runner's filesystem was not
inspected. The payload is now deterministic and incompressible, and a test pins that it does not
compress.

Checked as real root in a container: on develop the three permission tests fail as CI reported;
on this branch they pass.

## Consumer note

none: test-suite and test-guard changes only; nothing a product runs changes.
