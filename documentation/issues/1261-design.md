# Issue #1261: a review that recorded no scope can credit the chunks it covered (design)

Status: **proposed, for the owner**. Written 2026-12-25 against develop 961184f9. The cause was
reproduced and the read-side change prototyped in throwaway repos (results below); no plugin code has
changed. Two decisions are for the owner, each with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1261. Related: #1082 (span credit), #1199
(delegate merges), #1203 (which commits are the branch's own), #1268.

## The goal

When a clean review covered a chunk's commits, and those commits name the plan and the chunk, the chunk
reads `done` wherever the review ran. Today a plan built through delegates and an integration branch can
be reviewed in full and still be archived as `unbuilt_at_archive`, and that record is permanent.

## What is left of this issue

Two parts have shipped: merged delegate commits are credited (#1199, v3.9.0), and a boundary review is
asked which chunks it completes (`chunks-named-at-boundary`, v3.12.0). The second left this open on
purpose: "Reviews that recorded no scope are not addressed". That plan's replay counted 22 local plans
with such reviews, at least three of them covered by those reviews.

## Cause

1. A checkout whose branch no plan claims is unbound (`work_unit.resolve`). `critic-begin` then records
   `scope: null`. An integration branch missing from `working-branches:` is the usual case; a delegate's
   worktree is unbound by design (BR6).
2. `plan_status.chunk_states` skips every review whose `scope` is not the plan's, before it looks at the
   commits. The skip leaves no `reason`, so `plan status` shows a plain open chunk.
3. The PR gate composes coverage by tree and ignores scope. The plan branch is therefore already covered,
   nobody owes another review, and no review with a scope is ever written.

Same commits and same review interval, with only the fact's `scope` changed. Each chunk was built on a
delegate branch and merged `--no-ff` into `int/x`:

| Situation | `scope: unit` | `scope: null` today | `scope: null`, prototype |
|---|---|---|---|
| One review of all of `int/x`, merged to the plan's branch | done | **open** | done |
| The same, then the plan's branch merged to base and deleted | done | **open** | done |
| One review per delegate branch, then merged | done | **open** | done |
| `int/x` merged straight to base, both branches deleted | done | **open** | done |
| `int/x` merged straight to base, plan's branch **kept** | open | open | open (decision 2) |
| `int/x` squashed into the plan's branch | open | open | open (documented rule) |
| `int/x` not merged yet | open | open | open (correct) |
| The commit names another plan's scope | not run | not run | open (correct) |
| The review has an unresolved blocker | not run | not run | open (correct) |

## Design

### D1. A review with no scope may credit by span, never by name

In `chunk_states`, a `review` fact whose `scope` is null joins the `spanning` list, not `candidates`.
Every existing condition still applies: it is a coverage edge, its blockers are resolved, its anchor is on
the plan's branch (or the base, once the branch is gone), it was not declared `--chunks none`, and a
commit in its own interval has a subject carrying **this plan's scope and the chunk**.

That subject supplies the link the missing scope would have given. The owner's #1082 ruling asks for "a
clean review fact that is a coverage edge" and a scoped subject; the requirement that the fact's own scope
match came from the code. Decision 1 asks the owner to confirm that reading.

- A fact recording a **different** scope still credits nothing. That is a statement about whose work it
  was; null is the absence of one.
- A review recorded in a scratch worktree (`evidence.is_ephemeral_fact`) is left out. BR6 says such a tree
  owes no review; the review of the branch it merged into does the crediting.
- Scoped facts are read first. Unscoped ones are read only for chunks still open.
- The `done` reason reads "by span: a review that recorded no scope carries a commit whose subject names
  the chunk". The route stays `span`.

### D2. The review records which plans its commits name

`chunk_states` runs at every Stop, and a store can hold many unscoped reviews. Probing each would cost a
`merge-base` and a `git log` apiece. So when `critic-begin` resolves no scope, it records one additive
field in the manifest and the fact:

`interval_scopes`: the sorted scopes found on subjects in `base_commit..dispatch_commit` that also carry a
chunk form. It is `[]` when there are none, and null when git could not answer or there is no base commit.

D1 considers an unscoped fact only when this list holds the plan's scope. The field is a **filter, never
evidence**: `_Spans` still reads the commits, so a wrong entry costs two git calls and credits nothing. The
walk uses all parents, so it can only list too much. The subject grammar stays with `_CHUNK_COMMIT_RE` and
`_COMMIT_SCOPE_RE`, in one new `plan_status` function covering both forms `_carries_scope` accepts.

Limits, both of which leave the chunk open:

- A dirty-tree review whose chunk commit comes afterwards does not list it.
- Facts written before the field are not considered. A live plan in that state needs one scoped review
  naming its chunks.

### D3. Say so at dispatch

When an unbound dispatch finds live plans' scopes in `interval_scopes`, `critic-begin` adds one note:

> commits here name chunks of `<scope>`, but no plan claims `<branch>`, so this review records no scope.
> Its chunks are credited once these commits reach the plan's branch. To bind this branch, add it to
> `working-branches:` in `<plan>`.

The note is printed only when a live plan is named, so ordinary chore branches stay quiet. It is advice and
refuses nothing.

### D4. Retraction reaches these facts

`plan retract` refuses any fact whose scope differs from the plan's. With D1 alone, a wrong credit could
not be withdrawn: the prototype answered `other-scope` for a chunk it had just marked done.
`retraction_target` must accept an unscoped fact that certifies the chunk by span now. The
`chunk-retracted` fact needs no change; the prototype honoured one written by hand.

## Rejected

- **Give the review the plan's scope at dispatch.** An unbound checkout "never borrows another unit's"
  scope. Borrowing would also charge the round to that plan's review budget, and an integration branch
  often holds several plans.
- **Only tell people to declare `working-branches:`.** It is the better habit, and D3 says so. It cannot
  help after the review, and a plan that forgot it would still be archived wrongly.
- **Reword the stamp only.** v3.12.0 did that ("no review certifies…"). For these plans it is still false.
- **Credit any chunk whose commit the PR gate covers.** Broader than the #1082 ruling, and it would credit
  past `--chunks none`.
- **Correct archives already written.** An archived plan is not edited later.

## Decisions for the owner

1. **May a review that recorded no scope credit a chunk by its commits' subjects?** This widens what
   certifies a chunk, so the build must not start without a recorded ruling. *Recommended: yes, by span
   only, as in D1.*
2. **When a plan's work reached the base but its own branch was never deleted, should the base be asked
   too?** Today it is not, so the chunks stay open even with a correctly scoped review. This applies to
   every review, not only unscoped ones. *Recommended: leave it out and file it separately if it is seen
   in practice. Deleting the merged branch already resolves it.*

## Norms reconciled

- *Authority fails closed* → conforms: every unknown (no field, no base, failed git) leaves the chunk open.
- *Verdicts come from the append-only fact ledger; facts are immutable* → conforms: one additive field, and
  no old fact is rewritten.
- *A review counts only for its own unit* (`work_unit`) → conforms: the fact stays unscoped. Round budgets,
  dispositions and `plan_lifecycle` read it exactly as today.
- *Every fact has one home* → conforms: one subject grammar, one certifying rule (`cannot_certify`).

An older plugin ignores the new field and keeps today's answer, so two versions may disagree about a chunk
until both update. The older one errs toward open.

## Build outline

| Chunk | Content | The test that matters most |
|---|---|---|
| 1 | D2, then D1 and D4: the field through manifest, validator and fact; the span route; retraction | The first four table rows read `done` through a real `critic-begin` → consolidate. They must fail on today's code. |
| 2 | D3, and the prose: `plan_status` docstring, `planning.md` "Chunk state", `data-model.md` D1 with the ruling, `api-contract.md` | An unbound chore branch prints no note; a branch carrying a live plan's chunk commits prints one. |

Further rows for `tests/test_chunk_state_table.py`: another plan's subject, an unresolved blocker, `--chunks
none`, a scratch-worktree review and a missing `interval_scopes` each leave the chunk open; `plan retract`
reopens a chunk credited this way; and an unscoped fact that does not name the plan costs **no** git call.

Chunk 1 can turn a chunk `done` that is open today. Its review should check each `chunk_states` caller that
feeds a gate: `gates.py`, `pr_gate.py`, `critic_mode.py` and `buildplan_refs.py`. #1203 changes the same
commit-walking code, so build the two one after the other.

## Done when

- A plan built through delegates and an unclaimed integration branch, reviewed there and merged with merge
  commits, archives with no `unbuilt_at_archive`.
- No chunk is credited by a review whose commits do not name it.

## Not in scope

Squash-merged parts (`planning.md` already says they reopen), reviews recorded under another plan's scope,
and archives already written.
