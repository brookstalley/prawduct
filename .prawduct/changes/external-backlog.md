---
schema: 1
type: feature
scope: external-backlog
date: 2026-12-08
title: backlog_backend: external moves a product's backlog to Jira or another tracker, and prawduct stops reading and writing GitHub Issues and backlog.md for it
closes: [brookstalley/prawduct#1327]
---
### One owner decides which backlog is live (Chunk 1)

`plugin/lib/backlog_selector.py` answers `markdown`, `issues` or `external` for every reader, from
`backlog_backend` and `backlog_service_repo`. `backlog_backend: external` decides first; otherwise a
set `backlog_service_repo` means Issues, and anything else the markdown file, which is every product
that has never set the key. `post_cutover` is gone: readers that retire on the cutover ask
`markdown_is_live`, readers that pick a store ask `backend` or `issues_repo`. A test fails when a
module other than the selector reads either key, by literal or through the selector's exported names.

### The external backend, hook side (Chunk 2)

Under `backlog_backend: external` prawduct reads and writes neither GitHub Issues nor
`.prawduct/backlog.md`, whatever `backlog_service_repo` still says from an earlier cutover. The
session briefing names the tracker (`backlog_external_tracker`) instead of a count. The backlog
adapter refuses every op with `external-backend` (exit 2) before touching GitHub, except
`file-upstream`, which reports bugs to prawduct's own tracker. Release blockers read as unverifiable,
never closed; the retired-claims check reports itself unchecked on the backlog; flaky-test and
norm-citation probes read neither store. A stray `TODO.md` is offered to the tracker instead of
`/prawduct:backlog import`. A new advisory, `backlog-backend-declaration`, names a declaration that
cannot be honoured: `external` with no tracker or `issues` with no repo (`info`), or a value
prawduct does not know (`warn`). The value is read case-insensitively, and an unknown one is read as
`external`, so a typo with a leftover repo cannot send work to GitHub. The selector and the probes
read `project-state.yaml` through one parse (`core.parse_top_level_scalars`), so a key set twice
reads the same at every door.
Norm-lifecycle signals (`revisit-due` and the two citation probes) do not fire for items kept in the
tracker; reading it from the hook needs a credential path, which #1329 (wave 3) tracks.

### `closes:` and the close at merge (Chunk 3)

A tracker key (`ABC-123`) is the shape `closes:` already accepts. Under an external backend the PR
gate reports each key owed at merge, with its link where `backlog_external_item_url` gives a
`{key}` template, and reports an `owner/repo#N` id as a finding, since GitHub is not the live
backlog. The `bad-closes` message names the tracker's key form. `/prawduct:pr`'s Merge Flow moves
each owed key to its done state through the tracker's connector and comments the PR on it, or
names the owed keys to the owner when no connector is available.

### The skills and the docs (Chunk 4)

`/prawduct:backlog` routes three ways; its external route says where the backlog lives and how to
work with it, and runs nothing. The janitor, doctor and pr skills, the backlog runbooks and the
session digest name the external case where they routed on `backlog_service_repo` alone.
`project-state-keys.md` and the project-state template document `backlog_backend` as the selector
with its three values, and the two external keys; the advisory spec lists the new advisory and the
probes external retires.

## Consumer note
Nothing changes for a product that does not set `backlog_backend: external`. To keep a product's
backlog in Jira or another tracker, set `backlog_backend: external` and `backlog_external_tracker:
Jira` in `.prawduct/project-state.yaml`, and optionally `backlog_external_item_url:
https://<site>.atlassian.net/browse/{key}`. Work the tracker through its connector; a change's
`closes:` then carries the tracker's keys.
