---
schema: 1
type: fix
scope: duplicate-groups
date: 2026-11-29
closes: [brookstalley/prawduct#1170]
title: One defect filed by several reviewers now reads as one defect in the findings file, the verify roll-call and stats
---
#1170, design `documentation/issues/1170-design.md`, owner ruling 2026-11-29. Consolidation already
grouped likely duplicates, but on the three-reviewer path it runs under the `SubagentStop` hook, so
the groups it printed reached nobody, and its matcher compared titles only. On the 2026-11-13
boundary review it returned no group for R-1/R-5/R-6 or R-2/R-4.

- `next_action` names each group ("R-1+R-5+R-6 and R-2+R-4 each look like one defect filed by more
  than one reviewer: handle each group once (one fix or one decision); every id still gets its own
  resolution or disposition"), leaving out blockers waived as inherited, and each grouped entry in
  `.critic-findings.json` carries `same_defect_as`. Both are computed when the view is rendered; the
  review fact is unchanged.
- The matcher gains two routes: findings whose files intersect and whose recommendations share
  words (Jaccard ≥ 0.285), and findings on disjoint files with near-identical titles (title
  Jaccard ≥ 0.45). The bars were calibrated on this repo's recorded reviews to #166's standard;
  `tools/measure-duplicate-calibration.py` re-derives them. The observed review now groups as
  `[[R-1, R-5, R-6], [R-2, R-4]]`.
- A verify dispatch's roll-call lists grouped carried blockers of one review under one entry, each
  folded id on its own sub-line with its title, so the verifier still judges each. Only the carried
  blockers are grouped, so a resolved finding cannot link two that do not match. A member that
  enumerated `members`, or is a class finding, keeps its own entry.
- `prawduct-hook stats` adds `findings_distinct` (schema 5) beside the per-finding counts, which
  keep their meaning.
- `building.md` "Resolve findings" says a group is probably one defect, handled once and resolved
  per id (a declared raise, +38).

Duplicate handling stays advisory: nothing is merged or dropped, and each `fid` keeps its own
resolution.

## Consumer note
When two or three Critic reviewers report the same defect, the review's NEXT-ACTION now says which
findings are probably one defect, and the findings file links them, so you handle it once. Each finding still
needs its own resolution or disposition.
