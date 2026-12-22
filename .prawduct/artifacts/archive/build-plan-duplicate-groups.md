---
artifact: build-plan
version: 2
scope: duplicate-groups
branch: fix/1170-duplicate-groups
partition: serial — one chunk; the matcher, its two readers and the verify roll-call share one function
last_validated: 2026-11-29
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

## Goals

**Response taken:** Proceed, citing #1170 and its design (`documentation/issues/1170-design.md`), whose
three open questions the owner answered 2026-11-29 (`.prawduct/owner-rulings.md`, "#1170").

**Product:** One defect raised by several reviewers reads as one defect to the builder, to a verify
pass, and to the #1130 comparison, before #1130's final check (about 2026-12-10). Duplicate handling
stays advisory: every finding keeps its `fid`, its fact entry and its own resolution (#166's ruling).

**Architecture:** D1–D4 of the design. D1 puts the groups in `next_action` and a per-entry
`same_defect_as`, because on the three-reviewer path consolidation runs under `SubagentStop` and its
stdout has no reader. D2 adds two matcher routes. D3 lists a group under one entry in the verify
roll-call, each folded id with its title. D4 adds a `distinct` count to `stats`.

**D2 calibration (done 2026-11-29, before the build):** replay of this clone's recorded reviews.
- Recommendation route: file sets that intersect (identical or overlapping, per the ruling), Jaccard
  over significant recommendation words ≥ **0.285**. Every checked pair at or above it was a real
  duplicate (all pairs in [0.285, 0.29), 40 sampled at ≥ 0.29); the highest non-duplicate found sits at
  0.2848, so the bar's margin over a known false group is thin, and said so in its comment.
- Disjoint-files route: title Jaccard ≥ **0.45**. Pairs from 0.29 up were all real but a handful,
  and the design keeps this route stricter than the 0.4 overlap route, so the bar is the lowest clean
  value above 0.4.
- With both, the observed review groups as the full anchor `[[R-1, R-5, R-6], [R-2, R-4]]`.
- The derivation is committed as `tools/measure-duplicate-calibration.py`, so the numbers are
  re-derived by a command, not transcribed.

**Constraints:** No change to the persisted fact (groups are computed at render time). `--json` and
findings-file keys are additive. `stats`' per-severity counts keep their meaning.

**Decisions made mid-build:**
- 2026-11-29, from the cumulative review's paired native review: the shared instruction reads
  "handle each group once (one fix or one decision)" rather than "fix", since accepting is the
  default below blocking; the `next_action` clause leaves out blockers waived as inherited; the
  verify roll-call groups only carried blockers (a non-carried finding could link two that do not
  match) and keeps each folded id's title on a sub-line; `stats` groups the whole finding list, as
  the findings file does. The calibration tool asks the matcher's `_same_defect` instead of
  restating its rules (the Critic's warning).

**Level:** High — the issue's acceptance is explicit and the owner answered the design's forks.

## Status

- [ ] Chunk 01: Duplicate groups reach the builder, the matcher reads recommendations, verify and stats see groups

Context: Single chunk. Done when: the tests below pass, the design doc records the answers and
calibration, a change fragment exists, and `/prawduct:critic` passes.

## Chunk 01: Duplicate groups reach the builder

**Delivers:**
1. `likely_duplicate_groups`: a recommendation route (intersecting files, recommendation Jaccard ≥
   `DUPLICATE_RECOMMENDATION_SIMILARITY`, shorter recommendation ≥ `DUPLICATE_MIN_WORDS`) and a
   disjoint-files route (title Jaccard ≥ `DUPLICATE_DISJOINT_SIMILARITY`), each constant carrying its
   calibration record.
2. `duplicate_groups_clause(groups)`; `next_action_line` takes the groups and appends it;
   `fact_to_cache_record` passes them and adds `same_defect_as` to each grouped entry.
3. `carried_blocking` / `account_for_prior_blockers_directive`: blockers of one review that the
   matcher groups (over that review's recorded findings) print as one line naming every id.
4. `stats`: an additive `findings_distinct` per version, printed beside the per-severity lines;
   `REPORT_SCHEMA_VERSION` 4 → 5.
5. `plugin/methodology/building.md` "Resolve findings": a group is handled once and resolved per id.
6. `plugin/docs/governance-telemetry.md` defines `findings_distinct`; `.prawduct/artifacts/data-model.md`
   names `same_defect_as` and `likely_duplicate_groups` on the findings view.
7. `tools/measure-duplicate-calibration.py`; the design doc's questions marked answered.

**Acceptance:**
- The observed R-1/R-5/R-6 and R-2/R-4 findings (verbatim fixtures) group as `[[R-1, R-5, R-6], [R-2, R-4]]`.
- A consolidation with groups writes a `next_action` naming each group and `same_defect_as` on every
  grouped entry; with no groups, neither appears.
- Recommendation route: same/overlapping files and shared recommendation group under unrelated
  titles; disjoint files, or a recommendation under the word floor, do not.
- Disjoint route: a near-identical title on a code file and its test groups; a 0.4-level title pair on
  disjoint files does not.
- A verify roll-call with grouped blockers prints the group under one entry and still names every id with its title.
- `stats` reports `findings_distinct` ≤ the raised total, equal when nothing groups.
- The fact body is unchanged; existing duplicate tests stay green.
- A test pins that `building.md`'s sentence and the clause share the instruction (fix once, resolve every id).
