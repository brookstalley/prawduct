---
artifact: build-plan
version: 2
scope: learnings-cut
branch: chore/learnings-cut
base: develop
working-branches: []
last_validated: 2026-12-24
depends_on:
  - artifact: nonfunctional-requirements
governed_by:
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → conforms: a goal bullet and a clause are added to the review's text, a declared raise of about 70 to 100 tokens per review"
      - "review rigor is stage-keyed → inapplicable, because no stage or severity rule changes"
      - "proportionality ratchets both ways → conforms: checks on a rule's shape go; the size every session pays for stays capped. The one check added expects to find a message or fallback false in some state, and titles its findings `message-fallback:` so its yield can be counted"
      - "state-file size threshold is advisory → amendment recorded: the 2026-09-24 exception blocked on size and on the one-line format; the owner's 2026-12-24 ruling removes the format half, and size with its owner-only raise stays"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: a rule's shape is advice, so it stops blocking; the cap is authority and still blocks"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no reviewer's access changes"
      - "local-first: governance coordination uses no network → conforms: no network call is added"
      - "the plugin writes nothing into a governed repo except its own state → conforms: no write is added"
      - "Prawduct must never be specific to Python → conforms: the goal sentences name no language"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here writes product code"
      - "goals and verification bind; prescribed method is advice → conforms: a rule's format is method"
      - "every fact has one home → conforms: a generic rule leaves the rule files for the Critic goal that uses it"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning; persisted data is schema-versioned → conforms: recorded gate facts that name a removed check still list and count"
      - "exit codes are the contract; message severity is a stable prefix vocabulary → conforms: Stop keeps its codes and has two causes fewer to block"
      - "additive-first evolution → conforms: no command, flag or key is renamed"
partition: serial — two chunks, one builder; no file is shared with the decision being reviewed beside it except the digest budgets
---

# Build plan: learnings keep the product's facts

## Goals

**Response taken:** Proceed, citing the owner's ruling of 2026-12-24 in `.prawduct/owner-rulings.md`
(the audit's deletions 1–6, run as #181: deletions only). This plan is decision 4.

**Why:** generic rules do not stop the builder from repeating their defect; they help the reviewer name
it. Of 254 rules in this repo, 93 were ever quoted and 26 in the last 30 days. One area file loads on
every read of `.prawduct/`, 575 times in 30 days. Sessions are also blocked over how a rule is written.

**Success:**
- This repo's rule files hold facts about this repo and its governance; the generic rules reviewers
  quote most are in the Critic's goals.
- `authoring.md` no longer loads on `.prawduct/**`.
- No Stop or review blocks on a rule's length or on a body under it.

**What stays:** the size cap on every rules file, `core.md`'s owner-only raise, the reason a raised budget
owes, the area layout, and the rule-writing guidance. A rule's one-line shape stays as advice.

**Constraints:** deletions only, no new backlog items. The generic rules move into the goals **before** they
are deleted (the red team's guard). A rule that states a parser's accepted form, a tool's quirk or this
repo's governance is a fact and stays, quoted or not.

**Tradeoff accepted:** of 16 rule citations found to change behaviour, 4 were generic. Those are lost to the
builder and kept for the reviewer.

**Inferred, and wider than the ruling's words:** which rules count as generic. The ruling deletes unquoted
files; this also deletes 77 rules a review had quoted, 12 of them carried by a review check or a guide. The
pull request marks each one, and the merge waits for the owner's answer.

**Level:** High.

## Verification Strategy

`tests/test_discipline_table.py` reads each moved rule's anchor in the goal that carries it. A Stop on a
session that wrote a 300-character rule is run for real on both versions: `develop` blocks, this branch
does not, and both still block on a file over its cap that grew. The declared suite runs once, at the
boundary.

## Build Chunks

### Chunk 01: the format checks go

- **Description:** a rule over 250 characters, or with a body under it, no longer blocks a Stop or a review.
- **Depends on:** none
- **Deliverables:** `plugin/bin/prawduct-hook`, `plugin/lib/record_lint.py`, `plugin/hooks/gates.json`; the
  norm's Rulings in `.prawduct/artifacts/nonfunctional-requirements.md`; the guides that say a gate enforces it
- **Tests:** a long rule and a bodied rule do not block; an over-cap file that grew still does; compaction
  still rewrites to one line
- **Acceptance criteria:** plugin Python shrinks; no guide says the format is enforced
- **Done when:**
  1. Acceptance criteria met and committed as `chore(learnings-cut): … (Chunk 01)`

### Chunk 02: generic rules move to the reviewer or go

- **Description:** add the most-quoted generic rules to the Critic goals and the discipline table, then delete
  them, the unquoted generic rules and the `.prawduct/**` glob from this repo's rule files.
- **Depends on:** Chunk 01
- **Deliverables:** `plugin/skills/critic/goals-1-3.md`, `plugin/skills/critic/review-protocol.md`,
  `plugin/docs/discipline.md`, `.claude/rules/learnings/`
- **Tests:** each new discipline row's anchor is in its goal; the payload budgets hold
- **Acceptance criteria:** the rule files are at most half their current 59 KB; every deleted rule is named in
  the pull request
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once and is recorded (the boundary run)
  2. Committed as `chore(learnings-cut): … (Chunk 02)`, then `/prawduct:critic cumulative` run and blocking
     findings resolved
