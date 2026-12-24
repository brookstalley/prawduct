---
schema: 1
type: chore
scope: preference-rows-decide
date: 2026-12-24
title: agents stop asking to open or merge a pull request a preference row already allows
---
Agents asked before opening or merging pull requests even where the owner had set the repo's
`PR creation` or `PR merge` row to `automatic`. The build guide and `/prawduct:pr` read a row each,
but the session digest, which every session reads, said "Don't create PRs unless asked". The digest,
the build guide, the closing-line guide, the build-plan template and the janitor skill now defer to
the rows. The instruction to hand the turn
back when a pull request is the next step now applies only where the rows do not allow it.

The rows and their defaults are unchanged. A repo set to `wait_for_user`, or with no row, is still
asked. Spend, other repos and a release or deploy with a step of its own are still asked for. Where
merging to `main` is itself the release or the deploy, `PR merge: automatic` covers that too.

## Consumer note
If your `project-preferences.md` sets `PR creation` or `PR merge` to `automatic`, agents now act on it
without asking again. In a repo that ships from `main`, that includes the release a merge makes, so keep
`PR merge` at `wait_for_user` there if you want to be asked first. If you want agents to act
and have not set the row, set it to `automatic`: `wait_for_user`, the default, still asks every time.
