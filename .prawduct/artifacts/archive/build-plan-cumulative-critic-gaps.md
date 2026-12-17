---
artifact: build-plan
version: 2
scope: cumulative-critic-gaps
branch: fix/cumulative-critic-1305
base: develop
working-branches: []
last_validated: 2026-12-08
depends_on:
  - artifact: data-model
governed_by:
  - artifact: data-model
    dispositions:
      - "governance verdicts come from the append-only fact ledger → conforms: the demotion reads review facts and git, and writes no new kind of fact"
      - "facts are immutable and append-only → conforms: nothing rewrites a fact; a pass that would have written a misleading one is refused before it exists"
      - "derived views are never authoritative → conforms: no view is read; plan_status computes from facts and git as it already does"
      - "a governance document is archived, never deleted → inapplicable, because no document is retired"
      - "chunk state (ruled 2026-10-24, extended 2026-10-27, departure 2026-11-18) → conforms: certification is unchanged; the new reader asks which chunks a verify interval builds first, by the same subject rule `built` uses"
      - "every issue written to the backlog store conforms to the title rules → inapplicable, because no issue is written"
      - "a fact from a newer schema is a loud block → conforms: the demotion reads facts through the store's own read, which surfaces schema-ahead records as it already does"
      - "two stores, two lifetimes → conforms: the one new persisted field is `surplus_files` on a transfer grant, a clone-local guard-refusal fact read back by its one reader (`recorded_transfer_grant`); the tree-key memo the gate already keeps is untouched"
      - "backlog_service_repo selects the authoritative store → inapplicable, because no backlog is read"
partition: "serial, because 03 touches the gate 01 changes; the #1287 reproduction ran as a background investigation (sonnet, read-only, scratch dir) whose findings 02 builds on"
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the cumulative gate's three upstream defects (#1305, #1304, #1287)

## Goals

**Response taken:** proceed. Each is a bug a governed product reported with a reproduction, and the
owner approved fixing all three on one branch (2026-12-08). The governing ruling is
`.prawduct/owner-rulings.md` 2026-11-24 item 2: "A verify-resolutions pass is trusted to carry only
fixes, so a verify-only tail after the boundary review keeps the merge covered. A tail containing a new
chunk review does not."

**Product.** A chunk's work never ships reviewed at BLOCKING-only depth because it landed inside a fix
round (#1305); a branch that syncs its base mid-fix-round is not charged a full re-review of unchanged
work (#1304); the PR gate exits when it has answered (#1287).

**Architecture.**
- #1305 is fixed at dispatch, not in composition. The ruling trusts a verify pass to carry only fixes;
  nothing enforced it. `critic-begin --mode verify-resolutions` now refuses (exit 2, with the covering
  mode, as a widened scope does) when its interval holds the first commit of a plan chunk that no full
  review has seen. Composition, chunk certification and the #466 chain stay as they are.
  *Inferred:* "new chunk" is decided by commit subject with the rule `plan status` uses for "built"
  (scoped, falling back to every subject when none carries the scope). A fix commit for a reviewed chunk
  names that chunk too (a governed product's `fix(<scope>): … (Chunk 21b)`), so the property is a chunk
  whose naming commits ALL fall inside the interval, and none is a tree a full review saw nor named by a
  full review. A product whose commits name no chunk gets no detection; the size threshold still bounds
  its verify passes.
- #1304: the first inference was wrong, found by reading `coverage.diagnose_base_advance_transfer`
  before building. The transfer already composes endpoints across a cumulative-then-verify chain. It
  fails #1304's shape in two places, both because base merges sit INSIDE the covered facts' intervals:
  (a) the cost prune drops every fact whose judgeable `files_changed` is not a subset of the required
  span's, and an interval holding a base merge carries the base's files; (b) condition 1 demands the
  prior span's judgeable file set EQUAL the required one, and a composed span `T_B1→T_H2` holds the
  whole base advance. The fix needs a definition of "the branch's own diff" over a span with base merges
  inside it (likely: subtract what the base's own first-parent line changed between the two merge-bases,
  then apply conditions 1 and 2 to the remainder). That definition sits inside the transfer's soundness
  argument (byte equality across contexts, the 2026-07-29 ruling COV-3M8Q), so it is designed and put to
  the owner before code, in a fresh session. The CAUSE-line wording fix ("earlier on the branch" when
  the break is a base merge inside the interval) ships with it.
  **Ruled (owner, 2026-12-09, `owner-rulings.md`):** #895's design is the definition, and #895 closes
  with this chunk. Condition 1 becomes `required ⊆ judgeable(prior span)`; every surplus file must be
  byte-identical between the prior span's head and the current base (the base arriving, not branch
  work). The subtraction-of-the-base's-first-parent-line idea above is dropped: the byte check is
  simpler and needs no walk. *Inferred (mine, cost side):* #895's superset widening of the prune does
  not reach #1304 when a fix touches only some branch files (that fact's set is neither ⊆ nor ⊇), so
  the prune also admits a fact whose `head_commit` is one of the branch's own commits
  (`rev-list <merge-base>..<tip>`, not `--ancestry-path`: a pre-sync review's head is no descendant of
  the new merge-base). The prune still only denies; every admitted fact meets the same checks.
- #1287: built from the background investigation's root cause (Chunk 02), confirmed by reading
  `coverage.diagnose_fix_churn` and counting real stores. Not a hang at exit: silence that grows with
  the store. *Inferred:* the reporter's store was large enough to pass 120 s on Linux aarch64; their
  store size is unknown.

**Tradeoffs accepted.** #1305's third expectation (honour `--force` on a `chunk` review at a covered
HEAD) is out: that mode's interval starts at HEAD, so forcing it reaches an empty diff. With the
demotion, the state arises only from facts older plugins wrote, where `cumulative --force` already
works. Recorded on #1305.

**Decisions made mid-build:** Chunks 01–02 review (rev-20261209T055712Z-217209a6): 0 blocking; its
observations 2, 5 and 7 fixed in a follow-up commit that Chunk 03's review covers; 1 (the reader
restates the subject rule per commit — the helper's fallback works over a whole list, and per-commit
attribution needs it), 3 (an unreadable mode string counts as a full review) and 4 (a stale local base
with unscoped subjects can falsely refuse, costing one round) accepted. Chunks renumbered before any commit — #1287 proved small and landed
second, #1304 is the boundary chunk. Chunk 02 — a fact naming a commit this clone lacks is a
non-candidate, no longer a degradation: every lineage commit is held here, so it is provably off it.
Chunk 03 — the test `test_a_stacked_branch_with_a_pruned_candidate_is_not_could_not_run` pinned #895's
denial; renegotiated in the open to `..._still_transfers` (the pruned candidate still never reads as
"could not run"; its denial twin stands). `surplus_files` is carried by all three copies of the match
shape (the Stop verdict, the recorded grant, its readback), so one shape stays one. The CAUSE line's
merge is the first commit on `--ancestry-path <merge-base>..HEAD`; it prints only when an earlier
branch review predates the merge-base and the newest does not.
Cumulative review rev-20261209T115855Z-1980a5be (0 blocking, R-1 and R-2 warnings) and its native
pass: both warnings fixed (the merge-inside CAUSE fires only when no branch review starts at the
merge-base; `evidence.branch_lineage` owns "this branch's commits"), and the native pass's two #1305
gaps fixed in Chunk 01's check (uncommitted chunk work, an unscoped plan borrowing a sibling's
review), with its nits. The widened check first refused a fix to a file the verified review read;
the rule is now that only paths outside the prior review's `files_reviewed` can be a new chunk's
work. Verified by rev-20261209T123430Z-f1f4100a (which asked for the pinning test pair) and the
pass after it. Observations accepted as observations: the surplus rendered only by the PR gate, the
transfer match shape built at four sites, the superset prune admission growing with the store,
three fail-closed error paths untested, `covered_frontier`'s bounded first-parent walk outside the
lineage owner.

**Level:** High for #1305 (ruling in hand, repro in the issue) and #1287 (reproduced, red on the old
code); low for #1304 until "the branch's own diff" is defined and confirmed.

## Verification Strategy

Each fix gets a fixture repo test that goes red without the change: a branch, a plan, review facts
written through the store's own append, and the dispatch or gate called as the CLI calls it.
Inner loop: the touched test files. The declared suite runs once at the boundary.

## Build Chunks

### Chunk 01: a verify pass that carries a new chunk demotes (#1305)

- **Description:** `critic-begin --mode verify-resolutions` refuses with exit 2 and the covering mode
  when its committed interval holds a chunk's first naming commit that no full review saw.
- **Depends on:** none
- **Deliverables:** a `plan_status` reader answering which chunks a commit interval builds first; the
  demotion in `critic_consolidate.begin_review` beside the widened-scope one; `review-cycle.md`'s
  demotion table gains the row; tests.
- **Tests:** the reader over a fixture branch (new chunk inside the interval → named; a fix commit naming
  an already-reviewed chunk → not; the verbatim commit of a dirty-tree review → not; no plan → nothing);
  one dispatch test entering at `begin_review` that goes red without the call.
- **Acceptance criteria:** #1305's reproduction refuses at dispatch with exit 2 naming the chunk and a
  mode whose interval sees it; an ordinary fix round still dispatches.
- **Done when:**
  1. Acceptance criteria met; the touched tests pass
  2. Committed as `fix(cumulative-critic-gaps): … (Chunk 01)`; `/prawduct:critic` run and blocking
     findings resolved

### Chunk 02: the gate's diagnosis reads the lineage once (#1287)

- **Description:** the reported hang is the post-verdict fix-churn diagnosis asking git two ancestry
  questions per review fact in the clone-shared store. Reproduced by the background investigation (300
  facts: 14 s of silence after `CAUSE:`, 602 `merge-base` spawns); real stores hold 500–2,600 review
  facts. The diagnosis reads `rev-list --ancestry-path <merge-base>..<tip>` once and tests membership.
- **Depends on:** none
- **Deliverables:** the change in `coverage.diagnose_fix_churn`; tests.
- **Tests:** git spawns do not grow with the store (red on the old code: 6 vs 120); a fact naming a
  commit this clone lacks is a non-candidate, not a degradation (red on the old code); the
  `unavailable` producer test renegotiated to the lineage read.
- **Acceptance criteria:** the diagnosis costs one lineage read plus one count per on-lineage candidate,
  whatever the store holds.
- **Done when:**
  1. Acceptance criteria met; the touched tests pass
  2. Committed as `fix(cumulative-critic-gaps): … (Chunk 02)`; reviewed with Chunk 01

### Chunk 03: coverage carries across a clean base merge inside a fix round (#1304)

- **Description:** the base-advance transfer judges a covered span whose facts' intervals hold base
  merges by the branch's own diff, not the whole interval's, and the CAUSE line names a base merge
  inside the interval when that is the gap. Definition ruled 2026-12-09 (Goals, #1304 bullet); closes
  #895 (stacked branch after a parent merge) with the same change.
- **Depends on:** Chunk 01
- **Type:** cumulative-final
- **Deliverables:** the transfer change in `coverage` (prune, condition 1, surplus check, a
  `surplus_files` field), the branch commits passed by its three callers, the grant sentence made true
  when surplus is non-empty (#895 Decision 6: "none of them yours" only when it is empty), the CAUSE
  wording, the docstring's conditions list and prune guarantee, tests.
- **Tests:** #1304's abstracted reproduction as a fixture (boundary review, base sync, fix commits,
  verify pass) → satisfied, also with two branch files and a fix touching one; the same with a
  conflict resolution editing a judgeable file → still uncovered, with the CAUSE naming the merge;
  #895's stacked branch → satisfied, and a surplus file the base changed again after the review →
  denied; each widening (superset prune, lineage prune, condition 1) seen red alone.
- **Acceptance criteria:** #1304's reproduction reads satisfied with no new review; nothing the transfer
  denied before for a judgeable difference is granted.
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `fix(cumulative-critic-gaps): … (Chunk 03)`, then `/prawduct:critic cumulative` run
     and blocking findings resolved
