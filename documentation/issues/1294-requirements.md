# Issue #1294 — critic: consolidate remedy promises verify of uncommitted fixes: Requirements

`status: draft · stage: requirements · area: critic · added: 2026-12-21 · source: scheduled
backlog session · issue: https://github.com/brookstalley/prawduct/issues/1294`

Related: #722 (closed: exit 3 hid excluded uncommitted work), #395 (closed: the working-tree
anchor left the PR gate `uncovered`; introduced the committed-HEAD anchor), #723 (the fix order's
one home, `gates.FIX_ORDER`), #731 (blast-radius check beside it), #1321 (a blocking fix that
cannot be verified after fan-out: same rule broken, different state).

## Problem

After a review with a BLOCKING finding, every close tells the builder the same order: make the
fixes in the working tree, run one `verify-resolutions` **over the uncommitted fixes**, then
commit. Whether a verify pass actually reads the working tree is decided later, by
`critic-begin`, from the state of the branch. In one of its two states it grades committed HEAD
and leaves the uncommitted fixes out. A builder who follows the printed order in that state spends
a full round and the blocker stays open.

Seen 2026-12-02 on `feature/test-proportionality-wave2`: a review with 1 BLOCKING, then a verify
pass that graded committed HEAD, printed "6 judgeable uncommitted file(s) are NOT in the reviewed
scope", and resolved nothing. Cost: about 2 minutes and about 68k reviewer tokens.

The remedy and the pass that judges it ask different questions. That breaks the gates rule *"a
message naming the caller's next step must ask the gate that will judge that step"*.

## Grounding facts

Checked against `develop` at `a3df74dc` (2026-12-21). Read from the code; nothing here was run.

- **The order has one home and no condition.** `gates.FIX_ORDER` is a constant string. Four
  carriers compose it: `gates.blocking_remedy_lines` (the PR gate and the Stop hook), and in
  `critic_consolidate` the `_BATCH_FIX_DIRECTIVE`, `_IF_YOU_FIX_SOME`, and the blocking arm of
  `next_action_line`. None of them reads branch state before printing it.
- **The anchor has two states.** In `critic_consolidate.begin_review`, a `verify-resolutions` pass
  grades the **working tree** unless `committed_differs` is true, and then it grades **committed
  HEAD** and lists the dirty judgeable files as excluded. `committed_differs` is
  `capture["head_tree"] != base_tree and not anchor_is_ahead`: the committed tree is not the tree
  the prior review saw, and HEAD has moved since that review dispatched.
- **The test is raw tree inequality.** It does not ask whether the commit that moved HEAD touched
  judgeable files. So any commit after the review flips the anchor, including one the close itself
  calls free of review: `_BATCH_FIX_DIRECTIVE` says everything under `.prawduct/` (change-log
  fragments and the like) can be written during and after a review. A builder who commits a
  fragment and then follows `FIX_ORDER` lands in the failing state. This is the likely field
  trigger; the field branch's exact commits were not reconstructed.
- **The pass already knows and says the opposite order.** When files are excluded, the dispatch
  prints `NOT REVIEWED: … Commit them, then run /prawduct:critic verify-resolutions again`
  (`plugin/bin/prawduct-hook`, from #722). That is correct for the state, and it contradicts
  `FIX_ORDER` word for word. The builder reads it only after the wasted round.
- **`FIX_ORDER`'s own comment gives the reason for its order**: committing first leaves a clean
  tree, and mid-plan mode inference then has nothing uncommitted to infer a verify pass from. The
  one exception it carries, `FIX_ORDER_AFTER_CUMULATIVE`, covers a fix committed after a
  `cumulative`. It does not cover a commit that lands *before* the fixes are verified.
- **Tests pin the current wording.** `tests/test_critic_consolidate.py` asserts "verify-resolutions
  over the uncommitted fixes" precedes the commit in two closes; `tests/test_cumulative_gate.py`
  and `tests/preferences/test_free_interval_prose.py` assert `FIX_ORDER` appears in each carrier.
  No test follows the printed order through a dispatch and checks the finding resolves.
- **The committed-HEAD anchor exists for a real reason** (#395): the PR gate composes to committed
  HEAD, and a working-tree anchor left it `uncovered` when a committed fix carried a stray dirty
  file along.

## Requirements

1. **Following the printed order resolves the finding.** In every branch state a builder can reach
   from a review's close without rewriting history, doing what the close says (fix, verify,
   commit, in whatever order it prints) ends with a `resolution` fact for each fixed BLOCKING
   finding, in one verify round.
2. **Remedy and anchor share one decision.** The text that says which tree the next verify pass
   will read, and the code that picks that tree, get their answer from one function. No carrier
   states an order on its own. If the anchor rule changes later, the message changes with it and
   no second edit is needed.
3. **A commit that costs no review does not change which fixes are verified.** After a review, a
   commit that touches nothing judgeable (a change-log fragment, a rendered disposition, anything
   the close calls free) must not cause a later verify pass to leave uncommitted judgeable fixes
   out of scope. The close may not both invite such a commit and be broken by it.
4. **Exclusion is known before the round is spent.** If a verify dispatch would grade a tree that
   leaves out judgeable uncommitted files while the anchored review has open BLOCKING findings,
   the builder learns this before any reviewer is dispatched, with the one step that fixes it.
   A round is not spent to deliver that sentence.
5. **The PR gate's guarantee from #395 holds.** After a successful verify pass and the commit the
   remedy names, the PR / cumulative gate reads covered. A stray dirty judgeable file must not
   leave it `uncovered` behind a pass that reported success, and must not be silently vouched for
   either.
6. **One order is printed per state, and the lead is the one that works.** Where two orders are
   possible, the close leads with the order that works in the state it can observe. An exception
   is not appended after advice that cannot work (hook-surface rule). The dispatch-time
   `NOT REVIEWED` text and the close never contradict each other for the same state.
7. **The close does not promise what it cannot know.** The close is printed before the builder
   acts, so a later commit can still change the state. Either the outcome no longer depends on
   that (requirement 3 removes the common case), or the close names the condition in its own
   sentence. A close that is true only if nothing is committed says so.
8. **Every description agrees.** `review-cycle.md` § Verify-resolutions anchoring and demotion,
   `building.md` "Resolve findings", `skills/critic/SKILL.md`, `skills/pr/SKILL.md`'s sequencing
   line, the `FIX_ORDER` and `FIX_ORDER_AFTER_CUMULATIVE` comments, and the change log describe the
   behaviour that ships. Superseded sentences are removed, not left beside the new ones.

## Acceptance criteria

- [ ] A fixture reproduces the field shape: a review with one BLOCKING finding, then a commit
      touching only non-judgeable files, then an uncommitted judgeable fix. On today's code a
      `verify-resolutions` dispatch excludes the fix and writes no resolution (red first).
- [ ] A test takes the close's printed remedy for that fixture, performs its steps in the printed
      order, and observes the finding resolved after one verify round (the issue's acceptance).
- [ ] The same test passes on the two states that work today: no commit since the review, and a
      review of a dirty tree later committed verbatim.
- [ ] After the remedy's last step on each fixture, `check-cumulative-critic` reads covered
      (requirement 5). The #395 fixture, a committed fix plus a stray dirty judgeable file, still
      ends covered or says which file is not.
- [ ] No dispatch that will exclude judgeable uncommitted files under open blockers reaches a
      reviewer without the builder having been told (requirement 4). Pinned by a test that counts
      dispatches.
- [ ] One function returns the anchor decision; a test fails if a carrier of the fix order is
      built without it (requirement 2). The existing wording pins are renegotiated to the state
      they describe and none is deleted without a replacement.
- [ ] A grep for "over the uncommitted fixes", "then land them", and "Commit them, then run"
      across `plugin/` finds no sentence that is false in a state it can be printed in.

## Scope-out

- A widened branch after fan-out (#1321) and stranded blockers (#1160).
- Changing what counts as judgeable, or the `scope-widened` and `new-chunk` refusals.
- Mode inference in general. Requirement 3 touches only how a verify pass picks its head tree.
- Any change to what a `cumulative` grades.

## Open questions for the owner

1. **Which side moves (the one real fork).**
   - **(A) Fix the anchor.** A verify pass moves to committed HEAD only when a commit since the
     prior review changed something judgeable. A free commit keeps the working-tree anchor, so
     `FIX_ORDER` stays true as written in the common case, and the close names the remaining case
     (a judgeable commit before the verify). **Recommended**: it keeps the cheap order (verify
     once, commit once) and removes the trap the close itself sets.
   - **(B) Fix the text.** The order becomes "commit the fixes, then verify" everywhere. It is
     true in both states, and it is the order the `NOT REVIEWED` text already prints. It gives up
     what `FIX_ORDER`'s comment protects: mid-plan inference picking a verify pass from uncommitted
     fixes, and the verified tree being the tree that gets committed.
   - **(C) Grade both.** With a committed delta and dirty judgeable files, the pass grades the
     working tree and records what the PR gate needs once the fixes are committed. Largest change;
     it reopens #395's question of what a fact for an uncommitted tree vouches for.
2. **Requirement 4's form.** Refuse the dispatch (a new exit code, which an agent treats as an
   instruction to commit and retry), or dispatch anyway after widening the scope per 1A/1C so the
   case does not arise? Recommended: with 1A, refuse only in the remaining judgeable-commit case,
   with "commit the fixes, then re-run" as the remedy.
3. **Does a judgeable commit between review and fix need a route at all?** It means unreviewed
   work was committed on top of a blocked review. Recommended: yes, a route, since a partial fix
   committed early is the ordinary way to get there.
