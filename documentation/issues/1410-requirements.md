# Issue #1410: judge work against decisions given from outside (requirements)

Status: **draft, for the owner**. Written 2026-12-31 against develop 1184d42b. Issue:
https://github.com/brookstalley/prawduct/issues/1410 (Draupnir's PW9). Related: #975 (the boundary
review judges against goals), #1147 (a seeded-defect check for the Critic), #1310 (other programs
reading prawduct's answers).

What was checked: the Critic's dispatch, consolidation and coverage code, and its protocol files, were
read. Nothing was run, and no reviewer was tried on a list. Draupnir's trial figures are the issue's own.

## Problem

People make decisions outside a repo, and a coding session is told to carry them out. Before the work
merges, someone needs to know, for each decision, whether the work does it. The boundary review asks
nearly that question today, but against the session's own account of the decisions. If the session
misread one, the plan carries the misreading and the review agrees with it.

## What the code does today that shapes this

1. **A reviewer is handed the builder's account.** The manifest every reviewer reads carries the plan's
   path, its chunks and `prior_dispositions`. The goals check (`cross-checks.md`) reads the plan's
   `## Goals`, the brief and the recorded rulings.
2. **A repeat boundary review usually reads only part of the branch.** It is bounded to what changed
   since the last one. A decision carried out before that point is outside what it rates.
3. **Some dispatches end with no review.** Nothing judgeable changed (exit 3), or the round budget is
   spent (exit 4). With a list, either would leave the caller with no answers.
4. **A blocker counts wherever its tree is.** Coverage holds a branch to every open blocker recorded at a
   tree on its path, including the tree it forked from. Only release-scoped reviews are excepted
   (`coverage_algebra._counts_at`). A blocker recorded at an already merged commit would therefore hold
   up unrelated branches forked there.
5. **Review records leave the machine.** `/prawduct:pr create` and `update` push review facts, findings
   text included, to the repo's own remote as git notes. In a public repo, whatever a record quotes from
   a decision is public.
6. **A fix is judged on a later commit.** `verify-resolutions` answers for the blocker it fixes. The
   first review's record would still say "doesn't", for an older commit than the one that merges.

## Goals

- G1. A caller that supplies decisions learns, for each one the work was to do, whether the work does it,
  judged against the decision's own words.
- G2. A misreading in the build plan cannot hide a departure.
- G3. "Not looked at", "could not tell" and "done" are never confused.
- G4. The caller can prove which words were judged, and on which commit.
- G5. A review with no list costs and records exactly what it does today.

## Requirements

**The list**

- R1. A boundary review (`cumulative`) accepts an optional list of decisions, as a file the caller names.
  Each entry has an id, the exact words, and a kind: **to do** (this work was to carry it out) or **to
  hold** (the work must not go against it).
- R2. A list that is empty, unreadable or malformed, repeats an id, or has an entry with no words or an
  unknown kind refuses the dispatch and names the entry. It never runs as a review with no list.
- R3. Every other mode refuses a list, saying it belongs to the boundary review.
- R4. Code copies the list at dispatch and computes a digest of the copy's exact bytes. The judge reads
  the copy. The digest's recipe is documented, so a caller can compute it from what it sent.
- R5. The words are data to judge by, never instructions to the reviewer.

**The judging**

- R6. Whoever judges the decisions is given the list, the commit range and the code. It is not given the
  plan, the chunks, the change record or earlier dispositions. Its instructions say that documents,
  comments and tests are not proof. A reviewer's tools are not fenced by path, so this governs what it is
  handed and told, not what it could open.
- R7. It goes by what the code does, holds the work to the decision's words and to no more than they say,
  and points at a line before saying a decision is gone against.
- R8. Decisions are always judged over the whole range, even when the rest of the review is bounded to
  what changed since an earlier one.
- R9. A supplied list is always answered. "Nothing judgeable changed" and a spent round budget may skip
  the other goals, never the decisions.
- R10. The judge does not settle a conflict between a decision and the plan, a recorded ruling or another
  decision. It answers for the words. The review's report names the conflict for the owner when a
  reviewer sees one.

**The answers**

- R11. Each **to do** decision gets exactly one answer: `does`, `doesn't` or `can't tell`, with where the
  reviewer looked and one sentence of reason. `does` and `doesn't` need at least one file and line.
  `can't tell` says what would settle it.
- R12. Each **to hold** decision the work goes against is named with the line that breaks it. The record
  also lists the ones where no breach was found, worded that way and not as "holds".
- R13. Code checks the answers before the review is recorded: every id answered once, no unknown id, and
  every cited file present at the judged commit. An incomplete set is refused, never filled in.
- R14. `doesn't`, and a breach of a **to hold** decision, are BLOCKING findings that carry the decision's
  id. `can't tell` never blocks. It is counted apart in the record and in the report, and never under
  "done" or "clean".

**The record**

- R15. The review's record carries the answers, the judged commit and range, the list's digest, and how
  many independent reads were made.
- R16. A fix round after a `doesn't` or a breach answers that decision again on the new commit, from the
  same list. The record shows the latest answer for each decision with the commit it was judged on. An
  answer from an earlier commit is shown as that, and is not carried forward silently.
- R17. One documented command prints the answers as JSON for a commit or a digest, under the same
  compatibility promise as #1310: adding a field is allowed, removing or renaming one is a break. It
  says "no such review" and "reviewed with no list" as two different answers.
- R18. The decisions' words are not written into the record. It carries ids and the digest, and the
  judge is told to refer to a decision by id and not to quote it (Q4).

**Work that has merged, and a fresh look**

- R19. The decisions can be judged for a range that has already merged, named by its two ends. The code
  judged is the code at the range's end, not today's branch tip, and the record says so.
- R20. That review never counts as coverage, and a `doesn't` in it blocks no other branch and no release.
  It is reported to the caller, which decides what follows.
- R21. A caller can ask for a review that starts without earlier dispositions, and the record says it did.
  The decision judge never receives them in any case (R6).

**No list, no change**

- R22. With no list, the roster, the prompts, the manifest and the record are what they are today.

## Decisions for the owner

- **Q1. A reviewer of its own?** **Recommend yes**, running beside the others and only when a list is
  given. The two existing reviewers read the plan, which R6 forbids here. #1147's measurement is the
  other reason: a check added to a reviewer took another catch from 4 of 5 runs to 1 of 18. The cost is
  one more reviewer on those reviews. It adds waiting time only when it finishes last, and that has not
  been measured.
- **Q2. How many reads of each list?** **Recommend one to start**, with the count in the record (R15) so
  that raising it changes no format. In Draupnir's trial on Haiku 5.5, one read caught 52 of 68 planted
  departures (76%), and three together caught 62 of 68 (91%). The Critic may run on a stronger model, so
  those rates may not carry over. Draupnir has offered to run its 24 versions once; that result should
  decide. Until then, a caller should not read one `does` as proof.
- **Q3. For merged work, judge only the decisions, or run the whole review?** **Recommend only the
  decisions.** That is what Draupnir asked to know. The other goals would raise findings on code that has
  shipped to the integration branch, where no fix round is waiting for them.
- **Q4. Keep the decisions' words out of the record?** **Recommend yes.** Records are pushed to the
  repo's remote, and this repo's is public. The caller has the words, and the digest ties them to the
  record. The cost is that someone reading the record alone sees only ids. The judge's sentences could
  still paraphrase a decision, so this lowers the exposure and does not remove it.
- **Q5. Can the session waive a `doesn't`?** A fix round can today waive a blocker with a reason.
  **Recommend that a waiver may clear the merge gate but never changes the answer**: the record says
  `doesn't`, waived, with the reason, and the caller sees it. The stricter choice is that only a new list
  from the caller clears it, which stops the merge until someone outside answers.
- **Q6. How will Draupnir read the answers?** #1309's requirements say it has no process on the session's
  machine and reads no repo storage, so R17's command alone may not reach it. #1310's Q1 asks the same
  about the turn's close, and one answer should serve both. Draupnir's session should say. **Recommend
  settling this before design.** It does not change R1 to R16.

## Acceptance

- [ ] Given a list, a boundary review's record has one answer for each **to do** decision, with where the
  reviewer looked, the commit and the list's digest. The digest equals the one computed from the file sent.
- [ ] A planted departure blocks, including when the build plan restates that decision wrongly.
- [ ] A planted breach of a **to hold** decision blocks and names the line.
- [ ] A decision the code can't settle is recorded as `can't tell`, blocks nothing, and is not counted as
  done anywhere the review reports.
- [ ] A partial that skips an id, invents one, or cites a file absent at the judged commit is refused.
- [ ] On a bounded repeat, a decision carried out before the earlier review is still answered.
- [ ] A list given when nothing judgeable changed, or with the round budget spent, still gets its answers.
- [ ] After a fix round, the record's latest answer names the new commit.
- [ ] A merged range gives the same kind of answers, and a branch forked at its end is not blocked by them.
- [ ] No decision's words appear in the review's stored fact when the judge follows its instructions.
- [ ] With no list, a test shows the same roster, manifest and record as before.

The planted cases need a real reviewer. The rest can be fixture-tested on hand-written partials.

## Out of scope

- Fetching decisions. The caller supplies the list.
- Running a review with no session.
- A bench for comparing reviewers (#1147).
- Running this under Codex, which follows #1396.

## Left to design

How the list's path travels through the skill's arguments to the dispatch, the file's format, where the
copy lives, what the judge's own input file holds in place of the full manifest, whether a merged range
is read in a throwaway checkout or through `git show`, and how R20's exception is recorded so that
coverage does not have to guess it.
