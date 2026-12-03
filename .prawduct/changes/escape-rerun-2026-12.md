---
schema: 1
type: docs
scope: escape-rerun-2026-12
date: 2026-12-03
title: The governance ROI study's full escape re-run upholds its first conclusion
closes: [brookstalley/prawduct#987]
---
Owner ruling 2026-12-03. Re-scored the post-cutoff escape metric once every October landing's 30-day window had closed, and ran the study's fix-or-evolution classification on 60 sampled rework edges per group. The new section in `.prawduct/artifacts/governance-roi-study-2026-10.md` ("Escape re-run 2026-12-03 (full)") supersedes the 2026-11-10 partial run. Repo F's fast, ungoverned work lets no more defects escape than governed work. With outsized landings capped the intervals overlap, so "no worse" is supported and "better" is not.

Research tooling under `.prawduct/research/escape-2026-10/`: `rerun_batches.py` samples the re-run window's edges per group, `rerun_fixshare.py` derives every number in the section, and `build_batches.render` is split out of `edges()` unchanged so both samplers render an edge the same way. `escape.py` and `stats.py` are untouched.

## Consumer note
none: internal research artifact and tooling; nothing changes for products.
