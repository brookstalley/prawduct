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
whole token was existence-checked. A `:name` suffix (`:helper`, `:Klass.method`, `:build-and-test`,
`:helper()`, also after a line, `:12:helper`) is now read the same way when the part before it is a
file: one the repo holds, whatever its name (`docker/Dockerfile:builder`), or a filename with an
extension that is not a git ref. The file half is what gets checked. An image tag, or a `rev:path`
on a branch whose name has a dot (`release/1.x:CHANGELOG.md`), is judged whole as before. A removal
that names one function (`` removed `lib/foo.py:old_helper` ``) no longer exempts its file from the
check, because that exemption never expires. The plan-status deliverable reader shares the same
reduction.

A `governed_by:` entry written `- artifact: docs/example.md` raised `governed-by-gap` for every
entry, because the resolver looked for `docs/example.md.md`. A value ending in `.md` that is also a
path (`docs/example.md`) is now read from that path, including a file not yet committed; a
name with its extension (`data-model.md`) is looked for where a bare name is, never as
`data-model.md.md`. Quoted values read the same as unquoted ones, and a value pointing outside the
repo (`../x.md`, an absolute path) is never opened. A bare artifact name resolves as before.

## Consumer note

Plans may cite code as `path/file.ext:name`, and `governed_by:` entries may name a governing
document by its path (`- artifact: docs/example.md`); neither raises a false finding any more.
