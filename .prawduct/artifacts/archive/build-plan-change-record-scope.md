---
artifact: build-plan
version: 2
scope: change-record-scope
branch: fix/1272-change-record-scope
base: develop
working-branches: []
last_validated: 2026-11-30
depends_on:
  - artifact: api-contract
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review state is read or written"
      - "authority fails closed; advice fails soft → conforms: `--release` answers exit 1 rather than another release's entry, and `shipped_scopes` withholds a scope with untagged work newer than its highest release. Without `--release`, an unreadable month file is named on stderr and a lower release can answer, as before (pinned by `TestAnUnreadableArchiveBucket`); the PR flow passes `--release` where it cut"
      - "local-first, no network, no daemon → conforms: reads the committed tree only"
      - "the plugin writes nothing into a governed repo but its own state → conforms: read-side only"
      - "never specific to Python → conforms: no language is read"
      - "prawduct guides and reviews; it never implements → inapplicable because this is framework code"
      - "goals and verification bind; prescribed method is advice → conforms: the plan binds the answers, not the functions"
      - "every fact has one home → conforms: release order, its rank and version normalization live in `change_log`; `boundary_coverage`, `plan_backfill` and `change_fragments` call them"
partition: serial — one chunk
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: change-record answers with the newest release's entry

## Goals

**Level:** High (reproduced, and the report and triage state success). **Response taken:** Proceed, citing #1272 (stage ready) and the owner's 2026-11-30 ruling that it, #1261 and
#1268 are the current work. **Success:** for a scope cut in two releases, the PR flow's close reads the second
release's `closes:`, whatever the entries' dates. **Out of scope:** #1261 and #1268.

**Agent-originated (no owner ruling):**
- Entries are chosen by `release=` version (`v` optional), never by authored date or file order; entries with no
  readable version rank below every versioned one, and among themselves the newest alone answers, as before.
- `--release` names one release and searches the archive only. A release that holds no entry for the scope
  is "no record" (exit 1), never another release's.
- Several entries for one scope in the chosen release are all printed. `--json` keeps its shape: `closes`
  is their union, newest date first, `path` the newest entry's, so no field changes meaning for a scope with one.
- `plan_backfill.shipped_scopes` names the highest release, and untagged work is compared with that release's
  newest entry, so a scope whose highest release carries an earlier date can now be withheld where a lower
  release's later date shipped it. Withholding is the fail-safe direction its docstring names.
- Two PRs that cut one scope into one release both print; the PR skill takes only the entry its own cut added.

## Build Chunks

### Chunk 01: Order by release, name a release, print every entry

- **Description:** one release-order function in `change_log`; `scope_change_records` in `change_fragments`;
  `change-record --release`; the PR skill passes the release Step 1d cut; `shipped_scopes` names the highest release.
- **Deliverables:** `plugin/lib/change_log.py`; `plugin/lib/boundary_coverage.py`; `plugin/lib/change_fragments.py`;
  `plugin/lib/plan_backfill.py`; `plugin/bin/prawduct-hook`; `plugin/skills/pr/SKILL.md`;
  `.prawduct/artifacts/api-contract.md`; `tests/test_change_record.py`; `tests/test_plan_backfill.py`;
  `.prawduct/changes/change-record-scope.md`
- **Tests:** through the real `cut-change-log` and `change-record` commands, the four rows of #1272's triage
  comment, each seen red where it fails today; two entries for one scope in one release; `--release` hit, miss
  and malformed; a prerelease below its release; unversioned entries; `shipped_scopes` with an inverted date.
- **Acceptance criteria:** every row answers the second release's `closes`; `--release` answers the named one.
- **Type:** cumulative-final
- **Done when:**
  1. Acceptance criteria met and tests pass
  2. Committed, then `/prawduct:critic cumulative` run and blocking findings resolved
