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
      - "every fact has one home → conforms: release order moves to `change_log`, beside the release value's own pattern, and `boundary_coverage` calls it"
      - "authority fails closed; advice fails soft → conforms: an unreadable bucket is still named, a release that holds no entry answers exit 1 rather than another release's entry"
partition: serial — one chunk
---

# Build plan: change-record answers with the newest release's entry

## Goals

**Response taken:** Proceed, citing #1272 (stage ready) and the owner's 2026-11-30 ruling that it, #1261 and
#1268 are the current work. **Success:** for a scope cut in two releases, the PR flow's close reads the second
release's `closes:`, whatever the entries' dates. **Out of scope:** #1261 and #1268.

**Agent-originated (no owner ruling):**
- Entries are ordered by `release=` version, never by authored date or file order; entries with no readable
  version rank below every versioned one, and among themselves the newest date wins, as before.
- `--release` names one release and searches the archive only. A release that holds no entry for the scope
  is "no record" (exit 1), never another release's.
- Several entries for one scope in the chosen release are all printed. `--json` keeps its shape: `closes`
  is their union in file order, `path` the first entry's, so no field changes meaning for a scope with one.
- `plan_backfill.shipped_scopes` names the highest release; its withholding rule keeps comparing dates,
  because an untagged entry has no release to compare.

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
