---
schema: 1
type: perf
scope: evidence-read-cost
date: 2026-12-25
title: a command parses the evidence store once and asks git where it is once, however many of its checks read it
---
One command asks for the evidence store several times over: the Stop hook, session start,
`check-pr-hygiene` and `test-status` each parsed the whole file on every ask, and a verify round that
records resolutions parsed it again for each one. `evidence.read_facts` now keeps the last parse for
the life of the process and reuses it only when the file's bytes equal the bytes it was parsed from.
A store that has only grown costs its new lines; a truncated, rewritten or unreadable one is read
from the start, as before. Answers, the notes on stderr and every error are unchanged, and nothing
new is written to disk. The first read in a process costs what it did.

Finding the store started a git process on every ask too. `evidence.store_path` now asks git once per
repository and process, and reads the repository's own pointers from the disk each time, so a
repository made again at the same path, or turned into a linked worktree, is still found where it is.

On this repo's 21 MB store the Stop hook went from 3.7 s to 2.6 s, session start from 2.6 s to 1.8 s and
`check-pr-hygiene` from 2.2 s to 1.2 s. A gate that reads the store once, such as
`check-cumulative-critic`, gains little.

Callers now share the facts they read. The test suite fails any test whose code writes to one.

A new review fact no longer carries a copy of the record check's results (`record_lint`), which no code
read. What the check found is still on the fact, as findings and observations with
`source: record-lint` and, new here, the check's name in `check`; both stay when a reviewer raised the
same thing.
Facts already in a store keep the copy and read as before.

Part of #1398, which stays open: what one read costs still grows with the store. The options for
bounding that, and the owner's decision to wait, are in `documentation/issues/1398-design.md`.

## Consumer note
The Stop hook, session start, `/prawduct:pr`'s hygiene check and `test-status` are faster in a repo with
a large evidence store. New review facts are smaller; nothing in an existing store is
rewritten.
