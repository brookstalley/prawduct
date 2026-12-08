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
under root. The marker already existed for this. Its guard looked for the literal `chmod(0o000)` in
a file, so a read-only directory written as `stat.S_IRUSR | stat.S_IXUSR` or `0o500` went unseen.

Which tests need the mark is now observed instead of parsed. The conftest wraps `os.chmod` (which
`Path.chmod` calls), and every mode change made by test code is judged against what it is applied
to: a directory needs owner read, write and search; a file needs read and write. A test that takes
its own access away during setup, call or teardown and carries no mark fails at teardown, naming
the mark. That sees every route a source scan misses: fixtures, helpers calling helpers, modes in
variables or parameters, tests in subdirectories. A hand-written `geteuid`/`getuid` skip is refused
as a second copy of the rule; the seven that existed became the marker, and one more unmarked test
(read-only scratch cleanup, which proves nothing under root) gained it.

The fourth failure was not about root. The plugin-cache size test asserted that each stale
directory occupies at least its payload's 5000 bytes. It counts allocated blocks, as `du` does, and a
compressing filesystem (or ZFS before its write group commits) allocates far fewer. The test now
asserts what it is named for, per-directory sizes and their total, and leaves the magnitude to the
test that compares it with `du`. The runner's filesystem was not inspected; this holds either way.

Checked as real root in a container: on develop the three permission tests fail as CI reported;
on this branch the affected files pass.

## Consumer note

none: test-suite and test-guard changes only; nothing a product runs changes.
