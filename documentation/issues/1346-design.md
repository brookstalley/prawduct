# Issue #1346: measure before the boundary review, not after it (design)

Status: **proposed, for the owner**. Written 2026-12-28 against develop b7985f77, from the code and this
repo's shared review evidence. Nothing here was built or run. Three decisions are for the owner, each
with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1346. Related: #1293 (declaring or detecting).

## The goal

When a plan's success depends on a number, the number is known before the boundary review is paid for. And
when the number moved, the record shows that the change moved it.

## What happens today

1. **The order is already half stated.** Every chunk in `templates/build-plan.md` puts "Acceptance criteria
   met" before `/prawduct:critic`. A plan that lists its target as acceptance and follows its steps in
   order measures first.
2. **Nothing notices when that did not happen.** No plan field says "this chunk owes a measurement", so an
   agent can call the criteria met on green tests. A target written only in `## Goals` is not in any
   chunk's steps at all.
3. **The Critic is the first to notice, and by then the review is spent.** No review goal asks about a
   measured target either; reviewers raise it from the general rule on dropped requirements. Raising that
   finding to BLOCKING, which the issue offers as an alternative, would not save the round, because it is
   that round's own finding.
4. **Nothing asks for a control.** `building.md` has one line, "Optimization: Baseline measurement before
   changes, performance regression testing". `methodology/planning.md` says nothing on the subject.

**This repo has hit both gaps.** The evidence shared in `refs/notes/prawduct` (read 2026-12-28) holds 167
`cumulative` reviews. Searching finding titles for "measur" and for success criteria turned up:

| Review | What it found |
|---|---|
| `rev-20261126T202233Z-8ce7201b`, cumulative, R-2 | the owner asked for a measured gain; none was recorded or deferred. A verify round followed |
| `rev-20261126T203629Z-289b7f45`, that verify round, O-2 | the gain now recorded was partly another branch's, because the "after" tree had been synced with develop |
| `rev-20261112T014213Z-de8a3d4d`, cumulative, O-2 | the acceptance asked for one timing and the record held a different one |

Reading titles only makes this a lower bound. It is still rare: about two boundary reviews in 167. No review
in that set was wasted on a design that its measurement then rejected; that case is the reporter's.

## Design

### D1. Two chunk fields

A chunk whose success depends on a number declares the target. The result goes beside it once taken:

```markdown
- **Measured target:** warm Stop on this repo, median under 1.5 s (now 2.6 s)
- **Measured:** met — 2.6 s → 1.4 s, 10 runs each; control 2.5 s; base 1a2b3c4d, change 5e6f7a8b; `<command>`
```

- `Measured target:` is free text: what is measured, where, and the threshold. "Faster" is a valid target if
  it says than what. Absent, blank or `none` means the chunk owes no measurement.
- `Measured:` opens with one of four words:

| Word | Meaning | Boundary review |
|---|---|---|
| `met` | the target was reached | goes ahead |
| `kept` | the target was missed and the change is worth having anyway, with the reason | goes ahead |
| `deferred` | it can only be measured later (in production, on hardware not at hand), with the reason and what will take it | goes ahead, with a note |
| `missed` | the target was missed and nothing is decided | refused (D2) |

- `kept` changes what success means. If the owner set the target, it cites the owner's answer. If the target
  was the agent's own inference, the reason is enough and the review shows it to the owner.
- The target goes on the chunk whose completion makes it measurable, normally the last. That way a review of
  an earlier chunk is never held up.
- The fields apply to any type of work. A feature with a latency budget has the same problem.

The plan is the right home: it is committed, the reviewer already reads it, and editing it does not reopen
review coverage. No new file or fact kind is needed.

### D2. `critic-begin` refuses until the result is there

`critic-begin` already refuses a round it can tell is premature: exit 7 for stale test evidence, exit 9 for
credential-shaped lines. This is one more of the same kind.

- **When.** The dispatch would certify a chunk that declares a `Measured target:`, and that chunk's
  `Measured:` is absent, `missed`, or opens with some other word.
- **Which modes.** `chunk`, `final` and `cumulative`. In a short plan and in the per-release lane, one
  review stands for every chunk, so keying on the chunks named is simpler and safer than keying on the mode.
  Never `verify-resolutions`, and never a `--span release` batch review.
- **What it prints.** The chunk, its target line as written, what is missing, and the four words. For
  `missed`: replace the design, or record `kept` with its reason.
- **What it writes.** One `guard-refusal` fact, `critic-dispatch-unmeasured`, with the mode, scope and chunk
  ids. It does not copy the target text into evidence, which can be shared. No manifest and no marker.
- **Exit code 10**, the next unused. Exit 1 tells the skill to report and stop; here the remedy is to
  measure, commit the line and run the same mode again.
- **`--force`** dispatches anyway, with a note, as it does for exit 9.
- **When the plan cannot be read, or none resolves**, it dispatches as today. This check saves a round and
  protects nothing, so it must never be what stops a review.

It sits beside the exit 8 refusals in `begin_review`, the first point where the chunks are known. It reads
through `buildplan_refs`' section reader and field readers, which already keep a sentence *about* a field
from counting as one. It checks that a result was stated, never that the number is true.

### D3. What a sound measurement is

One subsection in `methodology/planning.md`, "Measured Targets", beside "Foreign API Verification", which has
the same shape (a declared field, plus a step in Done-when):

1. **Take the baseline before changing anything**, at a named commit, with the command written down.
2. **Take a control.** Measure the baseline a second time, unchanged, alongside the change. The gap between
   the two baselines is the noise, and a gain no bigger than that is not a gain.
3. **Change one thing.** If the changed tree also differs in something incidental (a merge from the base
   branch, a records file), the control is the baseline plus only those differences.
4. **Measure committed trees**, in a separate worktree if need be, so that both can be measured again.
5. **Write the `Measured:` line, commit, then review.** Done-when gains a `measure` step before the critic step.

`building.md`'s Optimization line becomes a pointer: declare the target, measure against a control, and do it
before the boundary review.

### D4. What the reviewer checks

One Goal 2 line, in both `goals-1-3.md` and `review-protocol.md`:

> **Measured target**: Goals or acceptance name a measured target no chunk declares, or a `Measured:` line
> lacks its figures or a control → **WARNING**.

This catches the plan that never declared its target. The round is still spent in that case, as it is today.
An inner review reports it as an observation, under the existing stage rule. The reviewer also judges whether
the code changed after the measured commit in a way that puts the number in doubt. That is a judgment and
not a refusal, because otherwise every fix after a review would owe a new measurement.

## What was considered and not chosen

- **Prose only** (D3 and D4 without D2). Smaller, and enough when the agent follows its steps. It leaves the
  one costly case to memory, and the reported plan was already written under a "baseline before changes" rule.
  See decision 1.
- **A BLOCKING finding for an unmeasured target.** It arrives after the cost it is meant to prevent.
- **Detecting targets from the plan's prose, or from `type: perf` in its change record.** Prose matching would
  refuse plans that merely mention a number. As for the type, both `perf` records now on develop come from
  plans with no numeric threshold, so it would fire on plans that owe nothing.
- **A command that runs the measurement.** What to measure and how is the product's business.

## Decisions for the owner

1. **Build the refusal (D2), or only the guidance and the reviewer's line?** *Recommended: build it.* It costs
   nothing to a plan that declares no target, and it is the only part that acts before the money is spent. The
   case against is how rare this is: about two in 167 reviews here. If you would rather not add a control for
   that, D1, D3 and D4 stand on their own, and D2 can follow if the warning keeps appearing.
2. **May the agent record `kept` by itself when the missed target was its own inference?** *Recommended: yes*,
   with the reason, for the review to show you. A target you set always comes back to you.
3. **Does this cover every type of work, or only optimization?** *Recommended: every type.* The field is what
   triggers it, so other work is unaffected unless it declares a target.

## Norms reconciled

- *Review wall-clock is a P0 constraint* → conforms: this removes a wasted boundary round. The reviewer's
  payload grows by one line in each of two files.
- *Proportionality ratchets both ways* → expected yield: refusals followed by a `Measured:` line, and above all
  those followed by a changed design. `prawduct-hook stats` already counts refusals per guard. If two quarters
  pass with none, or if most are answered with `--force`, remove D2.
- *Goals and verification bind; prescribed method is advice* → conforms: the target binds because the plan
  declared it. How to measure (D3) is guidance.
- *Authority fails closed; advice fails soft* → conforms: this check vouches for nothing, so it fails toward
  dispatching.
- *Never specific to Python* → conforms: it reads a plan field and no product code.
- *#1293, declaring or detecting, unsettled* → a missing declaration here fails toward today's behaviour and
  never toward a false green, so this need not wait for that rule.

## Older plugins

An older plugin ignores both fields and dispatches as it does today. Existing plans declare neither, so
nothing changes for them. There is no migration.

## Build outline

One chunk, about the size of the exit 9 change.

| Part | Where |
|---|---|
| Field readers | `plugin/lib/buildplan_refs.py` |
| Refusal and its exit code | `plugin/lib/critic_consolidate.py` (`begin_review`), `plugin/bin/prawduct-hook` (`cmd_critic_begin`) |
| Exit 10 row | `plugin/skills/critic/SKILL.md`, `.prawduct/artifacts/api-contract.md` (Error Model) |
| Guidance | `plugin/methodology/planning.md`, `plugin/methodology/building.md`, `plugin/templates/build-plan.md` |
| Reviewer's line | `plugin/skills/critic/goals-1-3.md`, `plugin/skills/critic/review-protocol.md`, with their token readings declared |

The tests that matter most:

- a declared target with no result refuses `cumulative`, and writes no manifest and no marker;
- `missed` and an unknown word refuse; `met`, `kept` and `deferred` dispatch;
- a target on chunk 03 does not refuse a review that names only chunk 01;
- `verify-resolutions` and a release batch review are never refused by it;
- a plan that declares nothing, a plan that cannot be read, and a sentence that only mentions the field all
  dispatch exactly as before;
- `--force` dispatches and says what it passed over.

## Not in scope

Checking the numbers, storing measurements as facts, re-measuring after a fix round, and adding fields to
existing plans.
