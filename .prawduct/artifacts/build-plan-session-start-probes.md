---
artifact: build-plan
version: 2
scope: session-start-probes
branch: chore/session-start-probes
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: observability-strategy
governed_by:
  - artifact: observability-strategy
    dispositions:
      - "terminal signals use a stable severity-prefix vocabulary and a channel split → conforms: the lines removed were briefing stdout; the one added is too"
      - "the governance ledger has a single writer → inapplicable, because no ledger write changes"
      - "text emitted into a governed product names no internal identifier → conforms: the one new line names none"
      - "everything active is relayed (amended 2026-08-03) → conforms: the probes are deleted at the source; no active advisory is hidden from the relay"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → inapplicable, because no review changes"
      - "review rigor is stage-keyed → inapplicable, because no review changes"
      - "proportionality ratchets both ways → conforms: this removes controls whose cost is paid at every session start"
      - "state-file size threshold is advisory → inapplicable, because no size check changes"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: every item removed is advice; no gate changes"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no reviewer changes"
      - "local-first: governance coordination uses no network → conforms: no network call is added"
      - "the plugin writes nothing into a governed repo except its own state → conforms: no write is added"
      - "Prawduct must never be specific to Python → inapplicable, because no check reads product code"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here writes product code"
      - "goals and verification bind; prescribed method is advice → conforms: the kept advisories follow the goal, not the first draft's list"
      - "every fact has one home → conforms: each removed report still has one command that answers it"
partition: serial — one chunk; the sibling deletion (session reflection) runs beside it on its own branch, built by one delegate
---

# Build plan: session start stops paying for whole-repo sweeps

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-24 in `.prawduct/owner-rulings.md`
(the audit's deletions 1–6 are the program after v3.14.0, run as #181: deletions only). This plan is
decision 1.

**Why:** a session start must not make the user wait (owner, 2026-12-21). Across consuming repos the
median start was 12.8 s and the slowest tenth took over 66 s (2026-11-23 to 12-23). Most of that is
work that grows with the clone: every live plan's chunk state, every branch and every worktree.

**Success:** none of that work runs at session start, and each thing it reported still has a place that
reports it on demand.

**What goes, and what still covers it:**

| Removed from session start | Still covered by |
|---|---|
| The staleness scan's two build-plan checks, which derive chunk state for every plan that claims a branch | `prawduct-hook plan status`; `plan check-claims` for a plan whose branch does not exist; `/prawduct:pr` archives a merged plan |
| The tidy advisory (`tidy-available`) | `/prawduct:pr` cleans up the branch it merged; `/prawduct:janitor` runs `git-tidy` over the rest |
| The flaky-test advisory (`unfiled-flaky-tests`) | `/prawduct:pr` files each flake the branch did not touch; the handoff lists the saved run's flakes |
| The sibling-worktree count line | `prawduct-hook worktrees` |

**Stays, on purpose:**
- **The `stranded-branch` advisory.** The owner asked for it (#843: "a visible, dismissible signal"), it
  costs 0.1–0.2 s, and it names work that exists on one machine only. The audit's evidence lists it among
  the ones to keep; its phrase "stranded-work probes" means the worktree scan it timed.
- **The `finished-branch-unlanded` advisory.** The owner's #843 again, the audit's evidence names it
  among the ones to keep, and it cost 0.02–0.32 s on the repos measured. It reads chunk state only for a
  plan claiming a pushed, unmerged branch that still exists here and has sat a day. (The first draft removed it.)
- **Chunk state for the one plan bound to the checkout** (the briefing's `Resume:` line, the handoff's
  table). 0.1–0.6 s a read, and it does not grow with the number of plans. The
  audit's evidence limits this cut to deriving state for every live plan.

**Constraints:** deletions only, no new backlog items (#181). The owner's 2026-12-07 ruling stands: a
flaky test no branch touched gets one backlog item.

**Tradeoff accepted:** a flake seen on a run that never reaches a pull request or a handoff is not filed,
and one whose test file is unknown stays the branch's to explain, as the flake policy already says.
Merged branches nobody merged through `/prawduct:pr` wait for a janitor run.

**Level:** High.

## Verification Strategy

Time the same read-only profile before and after on the repos the audit profiled. The declared suite
runs once, at the boundary.

## Build Chunks

### Chunk 01: the sweeps leave session start

- **Description:** delete the probes, the two staleness checks and the worktree count line, with the
  helpers, fields and prose only they used.
- **Depends on:** none
- **Deliverables:** `plugin/lib/briefing.py`, `plugin/lib/probe_families.py`;
  `flaky_test_probes.py` and `git_hygiene_probes.py` deleted; the whole-suite fact's `flaky` field, whose one reader
  was the flaky advisory; the skills, template row and docs that describe them
- **Tests:** the deleted modules' tests go with them; live plans whose branches are gone have no chunk
  state derived at session start; a retired advisory left active in a clone's store resolves itself
- **Acceptance criteria:** the success line above; plugin Python shrinks; the profile's total falls on
  every repo measured
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(session-start-probes): … (Chunk 01)`, then `/prawduct:critic cumulative` run and
     blocking findings resolved
