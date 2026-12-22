---
schema: 1
type: fix
scope: review-counts-from-its-base
date: 2026-12-21
title: A review no longer counts commits it already began from
---
A review certifies a chunk when the commits it covered name that chunk. Where a side branch merged during the
review had itself merged older work, that older work was counted too, even when the review's starting commit already
contained it, so the review had read none of it. Those commits no longer count. A side that forked early but was
merged during the review still does, because its work is new to the review.

Measured before the change, old rule against new, on 911 build plans across 26 governed repos: about 17,700 commits
stopped being counted in 26 review intervals, and no chunk changed state. One read of the interval now always
settles every merge, so stepping the read further back, and the whole-history read behind it, are gone.

`.prawduct/project-state.yaml` also loses the comments copied from the template (owner ruling 2026-12-21).

## Consumer note
In rare histories a chunk shown as `done` may read `open`: its only work was already in the commit its review began
from, so that review never read it. Review the chunk to certify it.
