---
schema: 1
type: fix
scope: chunks-named-at-boundary
date: 2026-11-30
title: A boundary review is told which chunks it certifies
closes: [brookstalley/prawduct#1268]
---
Owner rulings 2026-11-30, except where marked. Replaying chunk state over the archived plans of the local repos, most chunks
still reading open had a clean `final` or `cumulative` of their plan that named no such chunk, so built
work was archived as unbuilt. The close already said a review had named no chunk (#1081), after it had run.

- **Told before.** The plan template's "Done when", `plan new`, both last-chunk steps and `building.md`
  carry the subject form (`plan_status.CHUNK_SUBJECT_FORM`), and the Critic skill's argument hint names
  `--chunks`.
- **Asked at dispatch.** `critic-begin` in `final`/`cumulative` with `--chunks` omitted refuses (exit 8,
  `chunks-unnamed`, before anything is written) when its proposal leaves open chunks unnamed, with a
  line to paste per answer. `--chunks proposed` takes the proposal as it stands.
- **Subjects read.** A bracket may name any of the plan's chunks, lettered or several: `(Chunk E2)`,
  `(Chunk 01, Chunk 02)`, `(Chunks 1, 2, and 3)`. Every item must be a chunk the plan declares, so
  `(Chunk 01, M7)` and `(Chunk 05, part 2)` name none: a part says the chunk is not finished, so the
  commit that completes a chunk names it.
- **The stamp** says no review certifies the chunks, not that they are not done.

- **A fully built plan's clean tree is the boundary (#1268).** When every open chunk is built and the last
  is `cumulative-final`, inference (never an explicit token) answers `cumulative`, whatever the plan's length or the surfaces it
  touches; it answered `chunk`, or `deferred` when an earlier chunk had been reviewed. #1268 reported a
  plan touching no risk surface, and that case already answered `cumulative`: the plan it came from had
  changed one.

- **A review reads the checkout it reviews.** On a declared working branch the proposal, the #1268 answer, the
  per-release lane and the short-plan deferral walked the plan's `branch:`, which holds none of its commits.

Reviews that recorded no scope are not addressed; #1261 stays open for them.

## Consumer note
Before a `final` or `cumulative` review, the Critic now asks which chunks it completes when neither the
commit subjects nor `--chunks` say. Commit each chunk as `<type>(<scope>): … (Chunk <id>)` and it has
nothing to ask. A plan whose chunks are all committed, with a `cumulative-final` last chunk, gets its one
boundary review instead of a `chunk` review first. An archived plan's `unbuilt_at_archive` now says which chunks no review certifies.
