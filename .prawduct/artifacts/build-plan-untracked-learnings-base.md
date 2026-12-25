---
artifact: build-plan
version: 2
scope: untracked-learnings-base
branch: fix/untracked-learnings-base
base: develop
working-branches: []
last_validated: 2026-12-25
depends_on:
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: with no session-start record the gate cannot be sure, so a file over the default cap still blocks and a deleted record clears nothing; the write at session start is on the advice side and fails soft with a note. One case is a ruling, not conformance (owner, 2026-12-25, recorded beneath the norm as [[learnings-gate-unchecked-when-git-cannot-answer]]): when git itself cannot answer the size query, this gate reports the file as `unchecked` in a note and does not block, where the base blocked it as grown from 0B; with no record that includes an ignored file the no-record ruling would otherwise block"
      - "Prawduct must never be specific to Python → inapplicable, because the gate reads rules files and project state, never product code"
      - "every fact has one home → conforms: `budget_in_force` stays the one home for the ceiling in force, and the Stop gate and `learnings-compact` both ask it"
      - "the plugin writes nothing into a governed repo except its own state; local-first → conforms: the record is prawduct's own gitignored session state under `.prawduct/`, written atomically, and no network call is added"
      - "an independent reviewer never mutates the session it reviews; Prawduct never implements; method is advice → inapplicable, because none of those surfaces change"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint → inapplicable, because no review path changes"
      - "proportionality ratchets both ways → conforms: no control is added; an existing gate's comparison gains the witness it lacked for files git does not track, and what it buys is the false block it removes"
      - "state-file growth is an advisory → conforms under that norm's owner exception of 2026-09-24: the learnings gate still blocks, and `core.md`'s cap still moves only with an `owner_approved` date"
      - "review rigor is stage-keyed → inapplicable, because no review's severity or scope changes"
  - artifact: observability-strategy
    dispositions:
      - "text emitted into a governed product names no prawduct-internal identifier → conforms: the new messages give the reason in plain words and name no requirement, chunk or backlog id"
      - "a gate's block gives an agent what it needs to act on it or to report the gate as wrong → conforms: Chunk 02 gives every Stop block the reporting line from the one function that composes it, and each text this gate blocks with says what it saw and what satisfies it; the blocks outside this plan are that norm's tracked migration"
      - "severity prefixes and channel split; single ledger writer → conforms: a failed write is a `NOTE:` on stderr, SessionStart's stdout does not change, and the ledger is not touched"
partition: 01, 02 delegated — one Opus-class delegate at high effort in an isolated worktree; the coordinator integrates on this branch
---

# Build plan: the learnings budget gate has a base for files git does not track

## Goals

**Response taken:** Proceed, citing #1394 and the owner's instruction of 2026-12-25 in `.prawduct/owner-rulings.md`
("Please launch an opus/high subagent to fix 1394"). The owner said to fix it and who builds it. At dispatch the owner had
not ruled on the design; on 2026-12-25 they confirmed its two open choices (the ANSWERED note below).

**Why:** the `learnings-over-budget` Stop gate reads both sides of its comparison from git's base tree. A rules file git
does not track has no entry there, so it always reads as grown from nothing. A `project-state.yaml` git does not track has
none either, so an `owner_approved:` raise never counts and the 12 KB default always governs. A repo that gitignores both,
which a public repo with private learnings does on purpose, is blocked every session once `core.md` passes 12 KB, with
nothing edited, and the remedy the gate names cannot work. `learnings-compact` asks the same question the same way.

**Success:** in a repo that gitignores `.claude/rules/` and `.prawduct/project-state.yaml`, a session that begins on the
fixed plugin is not charged for a rules file it did not grow, and a raise that was present when the session began counts.
The cap is still enforced there: growth during the session past the budget blocks, and a raise written during the session
does not count until the next one. A repo that tracks both files behaves as before.

**What stays:** both rules the gate enforces. Growth is charged against the session's start. A raise counts only once it
predates the session, so an agent cannot raise the cap in the session that needs it. No cap's value changes.

**Constraints:**
- `.session-base-tree` keeps its content and meaning; several gates read it as a bare tree id.
- Session start stays fast and never breaks (`nonfunctional-requirements.md`): no git call per rules file, no heavy import
  on the boundary path, a failed write is a note, and SessionStart's stdout is byte-identical.
- One home for the ceiling in force, so the Stop gate and `learnings-compact` cannot disagree.

**The record is a persisted format, so its questions are listed before its fields.** It must answer three: what size was
this rules file when the session began; which budgets did project state declare then; and was a record taken at all. Its
readers are the Stop gate and `learnings-compact`, both through `record_lint`. It is session state: rewritten at every
session boundary, kept across a continuation, read by no later session and no other version. A record this code cannot
read counts as no record.

**Inferred (the coordinator's design. The first two were proposed, then confirmed by the owner on 2026-12-25; the third is
the coordinator's alone):**
- For a file git does not track, the base is what was recorded when the session began. Chosen over two simpler fixes. One
  lets today's declaration govern whenever the state file is untracked, which lets an agent raise the cap in the session
  that needs it. The other reports an untracked rules file as unchecked, which leaves the cap unenforced in those repos;
  a note nobody read is how `core.md` regrew before the gate measured against HEAD.
- With no record (a session that began before this fix, a failed write, a deleted record) the verdict is today's: a file
  over the default cap blocks. #1394 asked for this case to say so without blocking. The architecture norm says a gate
  that cannot be sure prefers to block, and a record whose absence clears the gate could be deleted to clear it. What
  changes there is the message: it says what is unknown and what clears it (the next session start, or bringing the file
  under the cap), and does not offer a raise that cannot count.
- #1193 (growth that arrived through a pull) is not fixed here: same gate, different cause.

**Decisions made mid-build:**
- The record is a new session file, `.prawduct/.session-learnings-base.json`, because no existing one can carry it without
  changing what its readers get. It holds each rules file's path and size and the declared budgets without their `reason`
  text. An already-onboarded repo sees it as untracked, with the usual `.gitignore` drift advisory, until
  `prawduct-hook update-gitignore` adds the line. Settled by the constraint on `.session-base-tree` and by how every earlier
  session file was added.
- A rules file that is untracked but not ignored is also measured from its recorded size, so one left uncommitted across a
  session boundary is charged from that size and not from 0. Settled by "growth is charged against the session's start".
- Inferred, the goals did not settle it: with a record present, a rules file git does not track that differs from the record
  makes the Stop gate run, so a session that grows only an ignored rules file is charged. Without this the fix would let
  such a session exit clean and the next start record the grown size as its base. With no record no trigger is added: a
  session that changed nothing is not newly blocked because of an upgrade or a lost file. The record is a local file, so a
  session that would delete it could as easily rewrite it; that is out of this gate's reach, as it is for the base-tree marker.
  SUPERSEDED 2026-12-25 by the cumulative review (R-1): the no-record half departed from "authority fails closed" while the
  disposition above said `conforms`. A session with no usable record could grow an ignored rules file, exit clean, and have
  the next start record the grown size. Now: with no usable record, a rules file git does not track that is over its default
  ceiling makes the gate run, and the gate blocks. A no-record repo whose rules are under their ceilings stays silent.
- SessionStart's goldens change by one number, the count of session entries a repo with no `.gitignore` is missing. Every
  earlier session file moved that count the same way.

**Decisions made at the review (2026-12-25, `rev-20261225T151749Z-7dcb378c`):**
- The record carries digests, never the name or path of a file the repo ignores (R-8): an already-onboarded repo has no
  ignore line for the record yet, so a commit of everything would publish those names. Settled by the same reason those
  repos ignore the files.
- The record also holds the legacy corpus file's size (R-5, R-7), so a local migration is not charged as growth from nothing,
  and the unit hashes of each untracked rules file (R-3, R-6), so `learning.written` counts the rules a session added and
  not the whole corpus. The second closes #1399.
- Every remedy says a fresh session or `/clear` (R-2): a resume keeps the old record.
- Inferred while fixing R-7: a local migration's own layout bytes (the header, blank lines, heading markers and the
  unsorted banner it writes) are left out of the corpus total where the legacy file's size came from the record. Without
  that every real migration "grew" by a few hundred bytes and blocked. It errs toward not charging: a little real growth in
  that one session can pass. A tracked repo's migration has the same false block on `develop` and keeps it here, because
  this plan does not move tracked behaviour; it is filed on its own.
- A migration that maps rules into an area file over its budget blocks in an ignored repo as it does in a tracked one. Before
  the new trigger an ignored repo's migration-only session was not checked at all. Settled by "the cap is still enforced
  there".
- Not settled by the goals, put to the owner (R-4): that the session-start record is the base at all, and that the no-record
  case blocks where #1394 asked for it not to.
  ANSWERED by the owner on 2026-12-25 (`.prawduct/owner-rulings.md`): yes to both, "making sure that the gates provide enough
  context for an agent to understand what to do, or to file issues if prawduct is wrong". The condition is Chunk 02, and it is
  now a norm in `observability-strategy.md` § Direction.

**Decisions made at the verify round (2026-12-25, `rev-20261225T154858Z-e1944ae6`):** the round recorded clean, and the paired
native review's list landed after it closed, so its three blocking items gate nothing on the record. Each was reproduced by
running and each is a regression from the review fixes, so they are fixed before the PR all the same.
- A rules file git does not track and does not ignore, with no usable record, takes the same "cannot tell whether it grew"
  block as an ignored one. SUPERSEDES the mid-build line that such a file with no record is charged from 0: once a missing
  record can trigger the gate, "grown from 0B" is a false claim about a file nobody edited. With a usable record nothing
  changes: a file in neither the tree nor the record was created this session and is charged from 0.
- `learning.written` logs nothing for a file that neither the base tree nor the record can answer for, ignored or not, and
  nothing when the ignore query itself fails. An event the emitter cannot stand behind is not written.
- A local migration compares like with like. The first fix subtracted the migration's layout bytes and was wrong in both
  directions: one byte over for a corpus with no final newline, and up to a few KB of real growth uncharged in a
  heading-heavy one. That replaces the "errs toward not charging" line above where the two disagree.

**Level:** Medium. The delegate's report on where the record lives, and on what an already-onboarded repo sees when the
plugin starts writing it, is what would raise it.

## Verification Strategy

Regression tests in a fixture repo that gitignores its rules and its project state, shown red against the unfixed code
first: the unedited over-cap file with a raise present at session start, growth during the session, a raise written during
the session, no record, a deleted record, a rules file created during the session, and the ceiling `learnings-compact`
computes. This repo tracks its own rules, so a run against it shows only that tracked behaviour did not move. The
delegate runs narrow selections and the whole-tree guards; the declared suite runs once on this branch, at the boundary.

## Build Chunks

### Chunk 01: a session-start record stands in for the base of a file git does not track

- **Description:** the session boundary records, for the learnings gate, the size of each rules file and the declared
  budgets that the base tree cannot supply; `_check_learnings_budget` and the ceiling in force read that record where the
  tree has no entry; with no record the finding stands and its message says what clears it.
- **Depends on:** none
- **Deliverables:** `plugin/lib/record_lint.py`; `plugin/lib/learnings_compact.py`; the session-boundary write in
  `plugin/bin/prawduct-hook`; the session-file lists and ignore entries if the record is a new file; the prose that
  restates the rule (`plugin/docs/project-state-keys.md` and wherever a whole-repo grep finds it);
  `.prawduct/changes/untracked-learnings-base.md`
- **Tests:** the cases in the verification strategy; existing tracked-repo tests unchanged
- **Acceptance criteria:** the success line above, and the no-record case as inferred
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once on this branch and is recorded (the boundary run)
  2. Committed as `fix(untracked-learnings-base): … (Chunk 01)`, then `/prawduct:critic cumulative` run and blocking
     findings resolved

### Chunk 02: every Stop block says how to report a gate as wrong

- **Description:** the owner's condition on the two design answers. The one function that composes a Stop block adds a
  short paragraph, whichever gate blocked: if a gate is wrong, tell the user what you saw and report it; reporting does not
  lift the block. Each text the learnings gate can block with is checked for what the gate saw and what satisfies it, and
  fixed where it falls short.
- **Depends on:** 01
- **Deliverables:** `plugin/bin/prawduct-hook` (the Stop block's composer); the learnings gate's texts in
  `plugin/lib/record_lint.py` and `plugin/lib/learnings_compact.py` where one falls short; their tests;
  `.prawduct/changes/untracked-learnings-base.md`
- **Tests:** a blocking Stop for a gate that can be waived and for one that cannot each carry the paragraph once
- **Acceptance criteria:** the paragraph is in every Stop block and reads as no permission to ignore one; the delegate's
  report shows each of this gate's block texts as a real Stop prints it
- **Done when:**
  1. Acceptance criteria met; the declared suite runs once more on the final tree and is recorded
  2. Committed as `feat(untracked-learnings-base): … (Chunk 02)`, then one `/prawduct:critic verify-resolutions` that waits
     for the native review's list before it consolidates

**Decisions made at the Chunk 02 review (2026-12-25, `rev-20261225T164530Z-ae4be0db`, 0 findings, 16 observations):** it ran as
`final --chunks 02`, and the PR gate reads satisfied. Fixed before the PR all the same, as one commit:
- A file's start is one of four states (held by the base tree, held by the record, new this session, unknown), answered by
  one function that the trigger, the block text and the telemetry all ask (O-15, O-12). Three review rounds each found
  another combination of the separate flags that read wrong; this is the model those flags were approximating. With no
  usable record, a file the base tree lacks is unknown whatever the index says now, tracked files included: that moves one
  message for a tracked repo in a session with no record, from "grown from 0B" to "cannot tell". It still blocks.
- An undecodable rules file after a local migration is charged its full size, as before this branch (O-3, O-11).
- The no-record block says the fresh session or `/clear` is the user's to do, and that git holds no copy of the file
  before it offers cutting rules (O-7). The over-budget heading and closing say only what is true of an area file (O-13,
  O-10).
- Accepted as they are: the record's path digests are unsalted (O-9), and `untracked` lives in `learnings_files` (O-16).
- Accepted as a stated limit, not fixed (O-2): with no record the trigger compares with the default ceiling, not a lower
  declared one. Seeing the declaration would cost one more read of project state on every quiet Stop of a no-record
  session. The limit is stated in `plugin/docs/project-state-keys.md`.
- "Every Stop block" means every block a gate raises. The block a crashed Stop prints under the experimental Codex host does
  not carry the paragraph, because `/prawduct:report-bug` does not exist there; it is listed under the norm as unchecked.
- If a fourth round raises the start-state class again, it goes to the owner as a limit, not to another patch.

**Decisions made at the fourth round (2026-12-25, `rev-20261225T171324Z-be21dae3`, 1 blocking, 3 observations):**
- R-1 (blocking, from the paired native review) is fixed: a git failure is not a start state. When the tree's size query
  fails, the files it was answerable for are reported as `unchecked` with the error, as on `develop`, and are never given
  the no-record block. Settled by what the base already did. This restores behaviour; it adds no state.
  CORRECTED 2026-12-25 by the fifth round (`rev-20261225T173242Z-12e39635`, O-1): "as on `develop`" and "restores behaviour"
  are true only of a base tree that does not resolve at all. Once the tree resolves, `develop` reads a failed or timed-out
  query for one file as "absent, 0 bytes" and blocks an over-cap file as "grown from 0B". So this fix MOVES that case from
  a block with a false message to a note, and it is the coordinator's choice, not the base's: the block could not be
  cleared by its own remedy, this gate has no waiver, and the gate's two existing unchecked arms already say "unchecked is
  not a pass, and it is never silent". It narrows the owner's no-record ruling in one case (no record and git failing), so
  it is put to the owner and the merge waits for the answer.
- O-1 raised the start-state class again, so the stop rule above applies: it goes to the owner as a limit and the
  migration arm is not patched here. The limit: in a session that folds a legacy corpus into the new layout, the size gate
  treats a `core.md` whose start is unknown as new. The reachable member needs a repo holding both layouts, a session
  with no record, and the legacy file folded in by hand in that session; the gate then calls the move growth. That member
  and the area-file one are the same on `develop`. The third is new here and needs a failed `stat` at the boundary. Put to
  the owner on 2026-12-25; tracked on #1402 with the tracked-migration false block, which is the same arm.

**Decisions made at the fifth round (2026-12-25, `rev-20261225T173242Z-12e39635`, 0 findings, 3 observations):** R-1 recorded
fixed; the PR gate reads satisfied.
- O-1: the reason given for R-1's fix was wrong; corrected above, and the choice goes to the owner.
- O-2 joins the owner's limit, unpatched: a tracked rules file deleted but uncommitted at session start, then restored, is
  in neither list of the record, so if the size query also fails it is called new. The same on `develop`.
- O-3 accepted: the size query can raise on a blob whose object is missing, which needs a damaged object store; Stop then
  says the budget check could not run and blocks nobody.

**Answered by the owner on 2026-12-25 (`.prawduct/owner-rulings.md`), "Yes to all" to both asks:**
- The migration-session cases stand as a stated limit. Their rework is not scheduled; it is described on #1402.
- When git itself cannot answer, the gate reports the file as unchecked in a note, as built. Recorded as a ruling beneath
  "Authority fails closed" in `architecture.md`, scoped to this gate.
