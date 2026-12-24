# Issue #1298 — A follow-up to unreleased work has no change-record route: Requirements

`status: draft · stage: requirements · area: check-change-log-entry · kind: bug · added: 2026-12-22
· source: scheduled backlog session · issue: https://github.com/brookstalley/prawduct/issues/1298`

Related: the fragment format (`plugin/lib/change_fragments.py`, `plugin/templates/change-fragment.md`),
PR Step 1c (`plugin/skills/pr/SKILL.md`), the release's plan-coverage warning
(`plugin/lib/release_readiness.py` `_plan_coverage_warnings`), #1125 (fragments became the only
record a release reads).

## Problem

A change record is one file per scope, `.prawduct/changes/<scope>.md`. Every file there is
release-pending until the release cut archives it.

Suppose a branch continues work whose fragment is still pending: a later chunk of the same plan
that changes behaviour the earlier chunk shipped to trunk but not yet to a release. The honest
record is the existing fragment, edited. Otherwise the release notes describe behaviour the
follow-up retired. The PR gate refuses that edit:

- `_fragment_entry_verdict` (`plugin/lib/coverage.py`) passes a branch only if it **adds** a
  fragment (`branch_change_record` reads `--diff-filter=A`). An edit-only branch gets
  `fragment-edited-not-added`, and the remedy is "Add `.prawduct/changes/<scope>.md` for it."
- Following that remedy means minting a second scope. No plan declares it, because the plan's
  chunks carry the original scope. At the release, `_plan_coverage_warnings` then reports
  `release-pending scope=… has no build-plan file` for work that has a plan.

So the gate's only remedy leads to a release warning, and the record ends up split in two.

### Seen

On 2026-12-03, `feature/question-framing-judgment` built Chunks 02–03 of
`build-plan-question-framing.md` (scope `question-framing`). The workaround fragment
`question-framing-judgment.md` shipped in v3.12.0 as its own entry
(`.prawduct/change-log-archive/2026-12.md`; its body says it "refines the unreleased
`question-framing` record"). It also needed its own row in the release plan's classification
table (`release-plan-v3.12.0.md`). The release notes describe one unit of work twice.

### What exists today and doesn't cover this

- `reopens: <scope>` is an optional fragment key. The template describes it for reopening an
  **already-released** scope from a new scope (`<scope>-reopen-1`). `record_lint` accepts a pending
  fragment's scope as a target too. But reopens still needs a new scope with no plan, so it hits
  the same plan-coverage warning. It also signals the wrong thing: a reopen of released work, not
  a refinement before release.
- `scope_problems` refuses a fragment scope that misspells a plan's scope. A follow-up scope like
  `question-framing-judgment` passes that check, but only because it is a different identity, which
  is the split this issue is about.

## Users and situations

| Who | Situation | Needs |
|---|---|---|
| Builder agent at PR Step 1c | Branch bound to plan P (scope S); `S.md` is pending on the base; the branch changes what `S.md` describes | Edit `S.md` and pass the gate |
| Builder agent, same plan, parallel branches | Two branches both refine `S.md` | A conflict on the same file that is visible, not silent |
| Builder agent, no plan bound | Small follow-up fix to pending scope S, no plan binding | A route (see Q1) |
| Release operator | Cutting a release that contains S | One entry for S; no plan-coverage warning invented by the gate's remedy |
| Reviewer (Critic) | Reviewing the refining branch | The edited fragment is in the diff and is checked like any record |

## Requirements

**R1 — Refining your own plan's pending fragment passes.** `check-change-log-entry` exits 0 with
a distinct verdict (working name `fragment-refined`) when all of these hold:
1. the branch adds no fragment;
2. every fragment it modifies (not adds, not deletes) has the scope of the plan the checkout is
   bound to (`work_unit.resolve` → `bound`, the plan's frontmatter `scope:`);
3. that fragment exists at the merge-base, meaning it was pending on the base and is not this
   branch's own invention;
4. the committed (HEAD) version validates, as every changed fragment already must.

The verdict line names the fragment and the plan, e.g. `fragment-refined: .prawduct/changes/S.md
(pending on <base>) refined by plan <plan path>`.

**R2 — Editing another scope's record still refuses.** The original intent stays: editing a
record you don't own doesn't vouch for your work. A modified fragment whose scope is not the bound
plan's scope still gets `fragment-edited-not-added`. This includes a branch that refines `S.md`
correctly and also edits `T.md`. Each refused path is named.

**R3 — The refusal names the route that would pass.** When `fragment-edited-not-added` fires:
- If the checkout is bound to a plan whose scope matches no edited fragment, say so. Name the
  bound plan's scope and the edited fragments' scopes, so a wrong binding is visible.
- If the checkout is unbound or broken, say that refining a pending fragment needs the branch bound
  to that scope's plan, and keep "add `<scope>.md`" as the other route.

The message is derived from the state, with a branch for each case and a test pinning each branch
(hook-surface: "derive a two-state message from the state").

**R4 — No new release-time artifacts.** A release that contains a refined scope sees one fragment
and one scope. No extra classification row, and no plan-coverage warning. This follows from R1
(no new scope is minted). It is stated so a test can pin it end to end: refine, then
`check-releasability`, then no `has no build-plan file` line for S.

**R5 — Already-released scopes are unchanged.** If `S.md` is not pending (already cut into the
archive), R1 doesn't apply: condition 3 fails because the file isn't at the merge-base. The
existing `reopens:` route stays the answer. The refusal names it when the edited path doesn't exist
at the merge-base but S appears in the archive.

**R6 — Trunk cut path.** On a trunk branch that refines `S.md` and then cuts it at Step 1d, the
cut entry is still found as this branch's record (`_cut_record_verdict`). The archive text differs
from the base's, so `branch_change_record` should already count it. A test must show this, not
assume it.

**R7 — Every description agrees.** The same change updates every surface that describes the
fragment rule (core: "a mechanism change is done when every artifact describing it agrees"):
- `plugin/skills/pr/SKILL.md` Step 1c: the `fragment-edited-not-added` bullet, plus the new
  verdict;
- `plugin/templates/change-fragment.md`: "Two branches never edit the same file" becomes true
  only across plans, so qualify it;
- `change_fragments.py` module docstring;
- the `check_change_log_entry` docstring's verdict list;
- the change-log template / methodology text that says how to record a follow-up (find it by
  query: grep for `fragment-edited-not-added`, `edits another scope`, `never edit the same file`).

**R8 — Verification.** Tests in `tests/test_change_log_entry_gate.py` cover the following, each
red-verified against today's code where it changes behaviour:
- R1 passes (bound plan S, pending `S.md` edited);
- R2 refuses (bound S, `T.md` edited; and bound S, `S.md` + `T.md` edited);
- unbound refuses with the R3 unbound message;
- a fragment added on this branch and then edited still reads `fragment-present`;
- R5 (released scope, path absent at merge-base);
- R6 (trunk cut after refinement);
- the R4 release check.

## Non-goals

- Changing the fragment schema. Option 2 in the issue (`refines: <scope>`) is not required. See Q2.
- Letting a branch edit pending fragments of other plans, for any reason. That needs an owner
  ruling of its own.
- Merging two fragments that already exist into one at release time.
- Changing the legacy single-file change log path (`entry-edited-not-added`). Repos still on it are
  routed to `/prawduct:doctor`.

## Options the design must choose between (recommendation first)

1. **Accept by plan binding (the issue's first fix).** It needs no stored field: the binding and
   the file's presence at the merge-base are both observable (hook-surface: "observable beats
   stored"). It doesn't cover a refining branch with no plan binding (Q1).
2. **`refines: <scope>` key.** The fragment declares its parent, and the release pairs the two:
   plan coverage resolves through the parent, and the two entries are archived adjacent or
   merged. This covers unbound follow-ups but keeps two files and two entries, so it doesn't fix
   the duplicated release notes. It also adds a stored field that can go stale, plus a pairing
   step in the release cut, and every reader of `scope` would need checking for the new meaning.

The recommendation is option 1, unless the owner rules Q1 needs covering.

## Open questions for the owner

- **Q1. Unbound refinements.** Should a branch with no plan binding be able to refine a pending
  fragment? Example: a one-commit fix to something a plan just landed on trunk. If yes, what
  authorises it: the branch name, a `--refines S` flag the PR skill passes, or the scope's plan
  being archived (finished)? If no, the R3 message tells the builder to bind the plan first.
- **Q2.** Is it acceptable that `reopens:` keeps working for a pending target, which `record_lint`
  allows today, even though R1 now gives the better route? Should the template say pending scopes
  use R1 and released scopes use `reopens:`?
- **Q3. Parallel branches on one plan.** Two branches refining `S.md` at once will conflict on
  that file at merge. Fragments were introduced so this doesn't happen. Is a textual conflict on
  same-plan parallel work acceptable, given it is visible and the second branch has to reconcile
  the record anyway? Or should R1 require the plan to be the only open branch on S? The recommended
  answer is that the conflict is acceptable, since it is the honest signal.

## Done when

- The issue's acceptance holds: the follow-up shape from 2026-12-03 passes PR Step 1c with one
  fragment, and the release reports no plan-coverage warning for it.
- R1–R8 are met, and the Critic has reviewed the change.
