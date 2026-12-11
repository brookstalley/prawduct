# Issue #1342 — Janitor brief has its delegate run the Critic and the PR: Requirements

`status: draft · stage: requirements · area: methodology · kind: bug · added: 2026-12-11 · source:
scheduled backlog session · issue: https://github.com/brookstalley/prawduct/issues/1342`

Related: #1314 / `.prawduct/changes/test-efficiency.md` (the sweep that hit this), #1321 (a
blocking fix on a fanned-out branch waits for the boundary review; same sweep), owner ruling
2026-12-07 "test-efficiency sweep" in `.prawduct/owner-rulings.md`.

## Problem

Two plugin guides give opposite answers about who governs the janitor's test-efficiency sweep.

| Surface | What it says |
|---|---|
| `plugin/skills/janitor/SKILL.md` Step 4 | On the owner's yes, "fill in and dispatch" the brief; "the lead agent's branch owns" those findings. |
| `plugin/skills/janitor/test-efficiency-brief.md` preamble | Dispatch it "as written, with `isolation: "worktree"`". |
| `test-efficiency-brief.md` § How to work → Governance | The lead follows governance itself: "a build plan with chunks, a change record, a review after each medium chunk, a cumulative review at the end, then a PR into the integration branch". |
| `test-efficiency-brief.md` § Report back | The lead returns "the PR number". |
| `plugin/methodology/delegation.md` § Who does what | "A delegate … builds; it does not govern. A harness scratch worktree is unbound, and the governance commands (`critic-begin`, dispositions, advisories, plan and state writes) refuse there." |
| `delegation.md` § anti-patterns | "**The delegate that governs.** *Tell:* a brief tells a delegate to run the Critic or update project state." |
| `plugin/methodology/building.md` § Delegating Work → Who integrates | "Critic, reflection, state and the done decision stay with you. A scratch worktree is unbound; it builds, you govern." |

The brief is the "delegate that governs" anti-pattern. It also cannot work as written: dispatched
with `isolation: "worktree"`, the lead sits in an unbound scratch worktree where the commands it is
told to run refuse. The brief also tells the lead to work "on branch chore/test-efficiency", but
delegation.md says "a build delegate does not switch branches". On 2026-12-09 the coordinator
integrating the sweep had to override the brief by hand.

What happened in practice is a third shape. The owner asked for the sweep "in a new session after
/clear" (ruling 2026-12-07). The sweep then ran as a top-level session that governed itself, with
its own delegates (`.prawduct/changes/test-efficiency.md` speaks of a "coordinator"). Neither guide
names that shape.

## Who is affected

- **The janitor's session** that offers and dispatches the sweep. Today it hands off governance it
  should keep.
- **The lead agent**, which gets instructions it cannot carry out from its worktree.
- **The owner**, who gets a report naming a PR that the lead could not open under its own
  governance.

## Scope

**In:** one answer, shared by `janitor/SKILL.md` Step 4, `janitor/test-efficiency-brief.md` and
`methodology/delegation.md`, on who writes the plan and change record, who runs the Critic, who
opens the PR, and where the sweep runs. Also a mechanical guard so a brief under `plugin/` cannot
drift back.

**Out:** the sweep's technical content (signals, measuring, tests as contracts); #1321's
verify-resolutions refusal after fan-out; any change to what governance commands refuse in a
scratch worktree.

## The decision (owner fork)

The fix has to pick one of three shapes, and then make every surface agree with it. These are the
options:

| Option | Shape | Cost |
|---|---|---|
| **A. Session prompt** (recommended) | The brief is a prompt for a **new top-level session** on the product, not a subagent dispatch. That session is the coordinator: it governs (plan, change record, Critic, PR) and may fan out build delegates under delegation.md. The janitor writes the filled brief to a file and tells the owner how to start it. It does not dispatch. | The owner has to start one more session. This is what the owner already asked for on 2026-12-07 and what actually ran. |
| B. Builder delegate | The janitor's session stays coordinator. The brief becomes a builder brief: the lead builds and integrates on its branch and reports the head; the janitor's session writes the plan and change record, runs the Critic and opens the PR. | Holds the janitor's session (and its context) open for a multi-chunk sweep. The lead can't fan out, because an integrator does not govern either. |
| C. Named exception | delegation.md gains an exception: a lead dispatched for a self-contained sweep may govern. | Contradicts "it builds; it does not govern" and the scratch-worktree refusal, which would have to change too. Widest blast radius. |

**Recommendation: A.** It is the only option that matches what the owner ruled and what worked.
It needs no exception in delegation.md, and the lead keeps the ability to parallelise. B is the
fallback if the owner wants the sweep to stay inside one session.

## Requirements

Written for option A. Under B or C, R2–R4 are restated for that shape, and R1, R5 and R6 hold
unchanged.

- **R1 — One answer.** `janitor/SKILL.md` Step 4, `test-efficiency-brief.md` and `delegation.md`
  name the same party for each of: the build plan, the change record, the Critic (per-chunk and
  cumulative), project-state writes, and the PR. Not one sentence on any of the three contradicts
  another.
- **R2 — Where the sweep runs.** The janitor fills in the placeholders and writes the brief to a
  named file in the product (for example `.prawduct/.test-efficiency-brief.md`, gitignored or
  deleted after use, a decision for design). It tells the owner, in one line, to start a new
  session on the product and give it that file. Step 4 no longer says "dispatch", and the brief's
  preamble no longer says `isolation: "worktree"`.
- **R3 — The lead governs as a coordinator.** The brief's Governance bullet stays as it is, since
  in a top-level session it is correct. The Parallelism bullet points at delegation.md for its
  own delegates, so that they build and do not govern.
- **R4 — Branch and reset rules fit a session.** The brief's opening paragraph ("your own
  worktree … reset your branch onto the latest <integration branch>") is rewritten for a session
  that starts in the product checkout or a worktree the owner chose. It still keeps the PR off
  unrelated commits.
- **R5 — Findings ownership survives the handoff.** Step 4 still keeps the sweep's findings out of
  Step 5's plan. Because the sweep now starts later (or never), the janitor files or tags those
  findings so they are not lost if the owner never starts the session (core rule: file the backlog
  item the moment you decide it should exist).
- **R6 — Mechanised guard.** A test fails when any brief or brief template under `plugin/` that is
  dispatched as a subagent tells its reader to run `/prawduct:critic`, open a PR or write project
  state. This is the "delegate that governs" tell, checked mechanically, because it was written
  once already and passed review. It must be red-verified against the current brief before the
  fix lands.

## Acceptance

- [ ] The owner has chosen A, B or C (recorded in `.prawduct/owner-rulings.md`).
- [ ] A search for "dispatch", "isolation", "Critic", "review", "PR" and "governance" across the
      three files reads as one answer (R1).
- [ ] The R6 test is red on the brief at `2945f700` and green after the fix.
- [ ] A dry run of janitor Step 4 on a testament product produces either a session prompt file
      and a start instruction (A), or a builder brief whose report carries a head, not a PR
      number (B).

## Open questions for design

1. Where does the filled brief live, and is it committed? A gitignored file is lost with the
   checkout, and a committed one is a governance record nobody reads twice.
2. Does the R6 guard key on a marker in the brief (for example a front-matter `dispatch: subagent`)
   or on its location? Location is the weaker bound (core rule: "the boundary is a path, the
   rationale a verb").
3. Do other janitor or skill briefs have the same shape? Before design is written, enumerate them
   with a query (`grep -rln "isolation" plugin/skills`), not from memory.
