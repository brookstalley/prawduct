# Issue #1321 — critic: a blocking fix waits for the boundary review after fan-out: Requirements

`status: draft · stage: requirements · area: critic · added: 2026-12-12 · source: scheduled
backlog session · issue: https://github.com/brookstalley/prawduct/issues/1321`

Related: #1060 (a blocker a spanning review cleared has no record — this issue's sibling on the
record side), #662 (closed: exit-1 demotions recommend a covering mode), #172 (closed: superseded
facts' findings were undispositionable), #1305 (the new-chunk refusal), #1314 / the
`test-efficiency` change record (where this was hit).

## Problem

A coordinator fans work out to delegates, a review on the coordinator's branch finds a BLOCKING
issue, and the coordinator fixes it. If the delegate branches merge before the coordinator runs
`verify-resolutions`, that blocker can no longer be cleared before the boundary review. All three
routes are closed:

1. **`verify-resolutions` refuses.** The merged delegate work makes the gap since the prior review
   too big, so the pass stops with `scope-widened` (exit 2) or `new-chunk`.
2. **The fallback mode it recommends records nothing.** The refusal says to re-dispatch as `final`
   or `cumulative` (`covering_fallback_mode`). Neither writes a `resolution` fact. A `cumulative`
   can clear the blocker at the gate by spanning past it, but the record never shows that (#1060).
   A `final` can't clear it at all if its interval starts after the blocked fact.
3. **`disposition --fixed` refuses.** `dispositions.record` turns down `--fixed` on any BLOCKING
   finding, because a blocker "clears only through a resolution fact".

So the fix exists, a reviewer could check it, and the only door that admits it is the boundary
review. That review can be hours or a whole plan away. The only workaround is to know ahead of time
that the verify has to run before the merges (change record `test-efficiency.md`, "Run the verify
before merging"). Nothing tells the operator this, and once the merges have landed it is too late.

The refusal also breaks the gates rule *"a message naming the caller's next step must ask the gate
that will judge that step"*: it sends the operator to a mode that cannot reach the state they are
after, which is this blocker resolved.

## Grounding facts

Checked against `develop` at `13edccb5` (2026-12-12).

- `critic_consolidate._scope_widened(delta, prior)` is `delta > 2*prior + 5`, counted over
  `coverage_algebra.judgeable_files` on both sides. A handful of merged delegate branches trips
  this easily against one chunk's review.
- If the widening check passes, `_new_chunk_refusal` refuses a verify pass whose interval builds a
  plan chunk that no full review has seen (#1305). Delegate branches that build their own chunks
  trip it.
- Both refusals take `fallback_mode` from `covering_fallback_mode`, which answers "which full
  review covers the widened work". It never asks whether that mode clears the open blockers.
- A verify pass grades the interval from the prior review's tree to the dispatch tree. There is no
  way to grade a past commit, such as the fix commit before the merges.
- `dispositions.record` turns down `action == FIXED` on any BLOCKING finding and gives no
  alternative. It turns down `ACCEPT` unless an `--owner-ruling` is given.
- The `NOT DONE` / carried-blocker text in `critic_consolidate` says blockers "clear only through
  `verify-resolutions`". That holds in general but stops holding in the state described here.

## Requirements

1. **A widened branch can still record a blocker's fix.** There is a supported way to write a real
   `resolution` fact for a BLOCKING finding after the branch has moved past its review with
   unrelated work (merges or new chunks), without waiting for the boundary review. It must be a
   `resolution` fact that a reviewer wrote after reading the fix. It must not be a disposition and
   it must not be an owner ruling.
2. **The fix is graded where it happened.** The pass reviews the fix alone: the interval from the
   finding's review tree up to a commit at or after the fix and before the unrelated work, or the
   fix commits' own diff. It does not review the merged delegate work. The `resolution` fact
   records the tree it actually graded, so coverage composition sees an edge ending at that tree
   and not at HEAD.
3. **No gate weakens.** The new pass covers only what it graded. Merged delegate work and new
   chunks after the graded point stay uncovered until a full review covers them. Both the
   `scope-widened` threshold and the `new-chunk` refusal still apply to the interval the pass
   *does* grade. A regression test pins this: after the pass, the PR / cumulative gate still reads
   `uncovered` for the merged work.
4. **The fixed point must be named and checked.** The operator names the graded endpoint (a commit,
   or a range of fix commits). The endpoint must be an ancestor of HEAD and must descend from the
   finding's reviewed state. If it isn't, the pass refuses and says which check failed. It never
   guesses the endpoint from commit subjects alone. If the framework can propose a likely endpoint
   (for example the last commit before the first merge since the review), it shows that as a
   candidate and doesn't pick it on its own.
5. **The refusals name the route that reaches the state.** When `verify-resolutions` refuses with
   `scope-widened` or `new-chunk` and the prior review (or any review the gate still counts) has
   open BLOCKING findings, the refusal says:
   - that the recommended full mode covers the widened work but **does not record the blockers as
     resolved**, and whether its span will clear them at the gate (the same `coverage` predicate
     the gate uses, not a second copy);
   - the command from requirement 1 that does record them, with the candidate endpoint filled in
     when there is one.

   With no open blockers, the refusal reads exactly as it does today.
6. **The disposition writer points to the same route.** When `disposition --fixed` turns down a
   BLOCKING finding, and the finding's review is behind a widened interval that a plain
   `verify-resolutions` would refuse, the message names the command from requirement 1 instead of
   repeating "run verify-resolutions". When a plain verify would be accepted, the current message
   stays.
7. **The carried-blocker text stays true.** The `NOT DONE` / carried-blocker lines and the
   blocking arm's "clear only through `verify-resolutions`" sentence name the new route whenever
   that is the only one that works. One function owns the message and chooses which route to lead
   with (hook-surface rule: an exception appended to advice still leads with the advice).
8. **Methodology agrees.** `plugin/methodology/delegation.md` (fan-out and merge-back) and
   `building.md` (fixing blockers) say what to do in each order: verify the fix before merging
   delegates when possible, and use the requirement 1 route once merges have landed. The
   `test-efficiency` change record's workaround line is updated to point at the route.
9. **The record and #1060 agree.** If #1060 lands a "cleared by a spanning review" record, this
   route and that one both appear in the census as distinct ways of resolving a blocker, and
   neither reports a fix as verified by a pass that didn't run. This issue doesn't depend on #1060
   and doesn't block it.

## Acceptance criteria

- [ ] A fixture reproduces the field shape: a review with a BLOCKING finding, a fix commit, then
      merges that widen the branch past `_scope_widened` (and, in a second case, build a new plan
      chunk). Today plain `verify-resolutions` refuses on it (red first).
- [ ] On that fixture the requirement 1 route writes a `resolution` fact for the finding, with the
      graded tree being the fix commit's tree, and `render-dispositions` reports the finding as
      fixed.
- [ ] On the same fixture the PR / cumulative gate still reads the merged work as uncovered after
      the route runs (requirement 3).
- [ ] An endpoint that isn't an ancestor of HEAD, or that doesn't descend from the review, is
      refused with a reason that names the failed check.
- [ ] The `scope-widened` and `new-chunk` refusal texts name the route when blockers are open and
      don't change when none are. Both branches of the message are pinned by assertions.
- [ ] `disposition --fixed` on a BLOCKING finding behind a widened interval names the route.
- [ ] `delegation.md` and `building.md` describe both orders. A grep for "clear only through" /
      "clears only through" across `plugin/` turns up no sentence that has become false.

## Scope-out

- Changing the `_scope_widened` threshold or the `new-chunk` rule themselves.
- Letting a disposition clear a gate. A disposition still never gates.
- The spanning-review record (#1060).
- Delegates running their own Critic (#1342 owns that question).

## Open questions for the owner

1. **Route shape (the one real fork).** Which of these should requirement 1 be?
   - **(A)** `verify-resolutions --at <commit>`, which grades prior-review-tree → that commit's
     tree. It's the simplest model and the same as "run the verify before merging", done after the
     fact. **Recommended**: it reuses the pass's whole machinery and writes an ordinary fact.
   - **(B)** `verify-resolutions --fix-commits <range>`, which grades only the fix commits' own
     diff with the merges excluded. The diff is narrower, but the graded "tree" no longer appears
     in the branch's history, so coverage composition needs a new edge type.
   - **(C)** No new route: only improve the refusal (requirements 5–7) so it names "run `cumulative`
     at the boundary" as the one path. This meets the issue's alternative "Done when" but leaves
     the wait in place.
2. **Should the route be discoverable before the mistake?** Should the merge step (for example
   `/prawduct:pr` or a delegate-merge helper) warn when it is about to merge into a branch whose
   last review has open blockers with fixes not yet verified? Recommended: yes, as an advisory
   only, never blocking.
