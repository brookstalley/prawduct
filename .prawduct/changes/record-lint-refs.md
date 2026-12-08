---
schema: 1
type: fix
scope: record-lint-refs
date: 2026-12-08
title: Plan citations by name and governing docs cited by their file stop raising false record-lint findings
closes: [brookstalley/prawduct#1326, brookstalley/prawduct#1330]
---
Two false findings that products reported upstream, both in the checks the Critic's records pass
runs over a build plan.

A chunk that cites code by name, such as `` `pkg/mod.py:helper` ``, raised a blocking
`chunk-ref-missing` against a file that exists: only a `:line` suffix was read as a location, so the
whole token was existence-checked. A `:name` suffix after a filename (`:helper`, `:Klass.method`,
`:helper()`) is now read the same way, and the file half is what gets checked. A colon in anything
that is not a filename, such as an image tag or a `rev:path`, keeps its shape. The plan-status
deliverable reader shares the same reduction.

A `governed_by:` entry written `- artifact: docs/example.md` raised `governed-by-gap` for every
entry, because the resolver looked for `docs/example.md.md`. A value that already ends in `.md` now
names its file and is read from that path, including a file not yet committed. A bare artifact name
resolves as before.

## Consumer note

Plans may cite code as `path/file.ext:name`, and `governed_by:` entries may name a governing
document by its path (`- artifact: docs/example.md`); neither raises a false finding any more.
