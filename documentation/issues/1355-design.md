# Issue #1355: review gates that stay passed (design)

`status: accepted 2026-12-15, amended the same night (evidence corrected, decisions 5 and 6 added, four
questions open) · stage: design · area: critic · added: 2026-12-15 · source: owner rulings 2026-12-15
(.prawduct/owner-rulings.md) · issue: https://github.com/brookstalley/prawduct/issues/1355`

## The goal

**Review that ends, and decisions that stay made.** The owner's words, 2026-12-15: "reduce endless code
review / critic cycles, ensure decisions are final". Three things follow from that, and the design is
judged against them:

1. **A body of work gets a bounded number of review rounds.** Each round after the first reads less than
   the one before it, and the loop ends by rule. It cannot depend on the builder choosing to stop, or on
   findings running out, because neither happens (points 3 and 5 below).
2. **A judgment made once is not made again.** A gate that passes stays passed, a file that was read is
   not re-read for the same question, and a recorded disposition is not re-raised. Only a surprise the
   design names reopens anything. The owner, the same day: "have gates that are final when they pass
   (barring huge surprises)."
3. **Judge in the order of what a fix costs.** "It makes no sense to loop on correctness only to reject
   architecture." Architecture and maintainability are settled before the correctness loop spends
   anything. Earlier the same day: keep the native review's benefits and reduce its tax.

What it must not cost is defects that ship unseen. The design says what it stops reading, counts what
that reading found in the past, and names how a miss would be caught later ("What it costs", "Measured
after it ships").

## What the evidence says

Counts are from the evidence stores of five governed repos (discodon, 3tears, testament, hearsay and
this one), each from its first cumulative that records a `span` through 2026-12-15, the #1130 blind
checks (issue comments, 2026-11-14 and 11-18), and one builder transcript (2026-12-14). Re-derive the
store counts with `.prawduct/research/review-gates-1355/derive.py`, which also states each population.
Two terms from it: a **fix-like** repeat is one where at least half the files it read had been read by
an earlier boundary review of the same work, and a **new-work** repeat is the rest. That split is the
script's heuristic, not a predicate the framework has yet.

| | first boundary reviews | with a shape BLOCKING | bounded repeats (fix-like / new work) | full-span repeats (fix-like / new work) |
|---|---|---|---|---|
| discodon | 121 | 4 | 14 / 3 | 16 / 0 |
| 3tears | 30 | 2 | 6 / 4 | 8 / 3 |
| testament | 224 | 6 | 9 / 6 | 46 / 1 |
| hearsay | 170 | 10 | 15 / 20 | 48 / 9 |
| prawduct | 70 | 4 | 4 / 1 | 12 / 3 |

1. **The native review is a correctness instrument.** In the 11-18 blind check it raised 80% of the
   non-minor verified correctness findings, and 253 the Critic missed. It raised 5 of the Critic's 32
   real BLOCKING findings, and 122 of its 147 design findings were minor. It raised 10% of the non-minor
   findings under Decisions and under Understood, so nothing stands behind the Critic on those goals.
2. **A repeat round of a fix finds as many shape findings as a first review, and almost none of them
   block.** Shape findings per run (Decisions, Understood and Design together): 1.56 on 615 first
   reviews, 1.61 on 178 fix-like repeats. BLOCKING among them: 26 first reviews had one (4.2%), and 1
   fix-like repeat did. Correctness stays productive on the same repeats: 38 of the 178 returned a
   correctness BLOCKING, because fixes break things.
3. **No round runs dry.** Findings per cumulative do not fall to nothing with repetition: round 2
   returns between 3.1 and 4.8 per run in every repo. The loop ends by rule or not at all.
4. **Shape is rarely BLOCKING at the boundary, and often a WARNING.** That is the 4.2% and the 1.56 per
   run above. Those warnings, fixed after correctness passed, are what restart the loop.
5. **Advice did not hold.** On 2026-12-14 one branch ran 7 cumulatives and 5 verify passes. After every
   blocker-free round the NEXT-ACTION said "accept these unless a fix is worth that ... ask [coverage]
   by running the gate, not by reviewing again." The builder fixed every warning and every native
   "important" finding, and wrote its own rule into the plan: "A code change after a review needs one
   more review covering it before the PR." It never recorded a disposition. One of its rounds returned
   no BLOCKING and no WARNING, and four more cumulatives followed it, so observations and native
   findings fed the loop as well as warnings did.
6. **A repeat is often not a fix.** 50 of the 228 repeats are new work, 29 of them in hearsay, where the
   median bounded one read 77 files. They behave like first reviews or worse: 4 of the 50 had a
   shape BLOCKING (8%) and 24 a correctness BLOCKING. Of the 34 bounded ones, 23 ran in a checkout bound
   to no plan, where the check that keeps new chunk work out of a verify pass has nothing to read.
7. **A moved base re-reads work that had passed.** 146 repeats ran at full span, 133 of them because the
   merge-base had moved. All 146 link to an earlier boundary review of the same commits, and 130 are
   fix-like. In four of the five repos between 45% and 67% of the files they read had been read before
   and had not changed since.
8. **Where the hours go.** By recorded duration, bounded repeats are 2% to 8% of a repo's review hours
   and full-span repeats 6% to 11%. Verify passes are 36% to 45%, and 9% to 20% of them return a
   BLOCKING. A verify pass takes about as long as a bounded repeat (medians of 7 and 8 minutes on
   discodon), so narrowing a round saves little; a round that does not happen saves all of it.

Point 5 decides the design's shape. Finality must be a property of what the next review *does*, not a
sentence the builder may skip. Point 6 decides what "the next review" may assume about its delta.

**What was corrected after acceptance.** The accepted text gave point 2 from "71 bounded repeat
cumulatives" on discodon, with shape findings rising up to sevenfold on them and 3 judgment BLOCKING
among them. That population was every cumulative whose `span` was not `full`: 17 bounded repeats and
54 facts written before the field existed. 51 of those were first reviews, and none of the 54
records an observation, so their finding counts do not compare with later ones. Two of the three BLOCKING were `dispatch-mismatch` reports (nothing was reviewed), and
the third sat on a first review. The conclusion held and its size did not: shape findings do not rise on
repeats, they stay level. Decisions 1 to 4 were ruled on the earlier figures.

## Constraints from earlier decisions

- **Never refuse a review so that coverage stays open.** #167's D3 refused a second verify and was
  reverted: the gate stayed `uncovered`, and the only route left was a full cumulative
  (`documentation/issues/167-interval-extension-design.md`). Finality must narrow a later review,
  never block it.
- **Size does not predict yield.** `review-cost-investigation-2026-09-19.md` §8.3: empty verify
  rounds spread evenly across delta-size bands. No gate here keys on line or file counts. Decision 5
  keys on whether a file was read, which is a different question from how many files there are.
- **A no-diff plan review does not exist.** Every mode is anchored to git (`review-cycle.md`), and
  the pre-code plan review is deferred (`documentation/work-model-spec.md`). Shape is judged on code.
  Decision 7 adds a plan review that asks questions and judges nothing; a build plan is a tracked
  file, so its commit gives that review a diff to anchor to.
- **The norm "Review rigor is stage-keyed"** (`nonfunctional-requirements.md`) says the boundary
  review runs everything and is never skipped. This design changes what "everything" means for a
  bundle's later fix deltas, so it needs the owner's amendment (decision 3, now ruled), not a quiet edit.

## The design: three gates, in order, each final for what it read

| Gate | Asks | Goals | Reviewers | Runs |
|---|---|---|---|---|
| **Shape** | Is this the right structure to build on and maintain? | 7 Design, 6 Understood, 5 Decisions | design + sustainability roles | once per file |
| **Correctness** | Does it work? | 1 Broken, 2 Missing, 3 Unintended | correctness role + native review | loops on fix deltas until no BLOCKING |
| **Record** | Do the records and descriptions agree with what shipped? | 4 Coherent, Records Pass, framework checks | one pass | once, last |

The order follows the cost of a fix. A shape fix can move anything, so it comes first and nothing
after it re-asks shape of what it read. A correctness fix is local, so it loops. A record fix is mostly
non-judgeable (a free edge), so it comes last and reopens nothing.

### What a fix delta is (decision 5)

A later round asks, of each judgeable file in its delta, one question: has a boundary review of this
bundle already read it?

- **Read before:** the file gets the correctness pass at BLOCKING-only rigor (today's
  verify-resolutions rule). Shape is not asked of it again.
- **Never read:** the file gets the full read once, shape included, at boundary rigor. A new module,
  work added after the first boundary review and a later chunk's new files all land here without a
  special case.

So a round is narrowed file by file, not as a whole, and "this delta is a fix" is never assumed
(point 6). Every piece of work gets exactly one shape read. The rule needs no plan, so it holds in a
checkout bound to none.

What the file-level rule cannot see is growth inside a file that was read: a fix that adds a large new
path to it is read for BLOCKING correctness only. The sampled re-read in open question 2 is what would
measure that.

### Shape: once per file, closed before correctness loops

- **When.** In the first boundary round, beside correctness's round 1 (decision 1), for chunked and
  unchunked work alike. A chunked plan gets its early look before any code, as a plan review
  (decision 7), and no mid-plan chunk review reads shape.
- **Closing it.** Every shape finding is dispositioned at this gate: fixed now, or accepted with a
  recorded reason. Nothing at this gate is "fix later": a shape WARNING fixed after correctness
  passed is the restart in point 4.
- **Final.** A passed shape gate is recorded on the fact, with the files it read. Later rounds never
  run the shape goals over those files.
- **The surprises that reopen it** for a file already read, and nothing else:
  1. A correctness finding saying the design cannot meet a requirement (a finding class
     `shape`, rated by the correctness reviewer and rare by construction).
  2. A delta that crosses a structural signal: a changed cross-component contract
     (`boundary-patterns.md`), a risk surface, or a new dependency (decision 4). Decision 4's fourth
     signal, a new module or package, is a never-read file and gets its read under decision 5.
  3. The owner reopens it.

  A reopened shape gate reviews only the delta that reopened it, and can return only BLOCKING
  (decision 9), so a reopen cannot restart the loop with warnings.

### Before the first chunk: a plan review (decision 7)

A chunked plan is read once before its first chunk is built, by one reviewer that sees the plan, what
governs it and the code it will change. Its output is questions for the owner: what the plan decides,
or will force its first chunk to decide, that no requirement, norm or ruling decided first. It raises
no findings for the builder, marks no file as read, and is never repeated. It replaces the accepted
text's shape read at the first structural chunk, which judged shape on a skeleton and was a mid-plan
review at boundary rigor (the defect the 2026-09-25 ruling under the stage-keyed norm names).

**What a replay says it would have caught** (2026-12-15; `replay_corpus.py`, `replay-briefs.md` and
`replay_tally.py` under `.prawduct/research/review-gates-1355/`, counts in
`replay-counts-2026-12-15.json`). Ten past plans, two drawn per repo from the 91 that had four or more
chunks and were committed before their code, were each exported as the repo stood at the plan's first
commit and read by a reviewer that saw nothing later. A judge then matched each question against what
the record shows surfaced during the build, counting a match only where answering the question would
have settled that item.

- The reviewers asked 61 questions, 3 to 8 a plan, and rated 24 of them blocking.
- **It would not have shortened the review loop.** The builds' reviews later raised 153 findings. The
  judges found 16 of them knowable from the plan, and the questions covered 11. Of the 38 BLOCKING
  among them, 4 were knowable from the plan and 3 were covered. The other 34 exist only in how the
  code was written.
- **It would have moved decisions ahead of the code.** The plans and the rulings file record 65
  decisions made mid-build that the judges found knowable from the plan, and the questions covered 24
  of them: 17 of 42 recorded in the plans, 7 of 23 put to the owner. One decision can appear in both
  places and as a finding, so these counts overstate distinct decisions.
- **About half the questions matched nothing.** 29 of the 61 matched a later item at least in part, 16
  in full; of the 24 rated blocking, 15. The other 32 are either noise or choices the builder made
  without recording them, and the record cannot say which.
- The spread is wide: one plan's five questions matched nothing, another's matched on six of seven.
- Limits: two of the ten exports already held code for the plan's first chunks, the matching is a
  model's under a strict rule (12 matches checked by hand held), and ten plans is a small sample.
- Cost per plan, for the five reviewers whose usage was read: 105k to 151k tokens and 3 to 4 minutes
  on Opus at high effort, then the owner's time for about six questions.

Read against this design's goals: the plan review serves goal 3 (judge in the order of what a fix
costs) and does little for goal 1 (fewer rounds). It was also run on this design's own first build
plan, where one of its seven questions changed the shape of the record before any code existed.

### Correctness: the loop, with the native review inside it

- **Round 1** covers the whole span. The correctness role and the native review run in parallel, the
  native at `high`.
- **The native's findings are rated, not passed through.** Each is deduped against the Critic's, then
  rated by the inner BLOCKING set: a concrete failure the change ships is BLOCKING, anything else is
  an observation (decision 2). That removes the unrated "important" list behind point 5's rounds.
- **Rounds 2+** cover only the delta, file by file as decision 5 says, with the native review at a
  level measured for small deltas.
- **Final** at the first round with no BLOCKING. A later judgeable fix (a record fix in a code file,
  say) gets one correctness delta pass, rated BLOCKING-only. A non-judgeable one is free.

### Record: once, at the end

It reads the whole bundle's records and descriptions once, after correctness passes. Its fixes are
mostly non-judgeable. A judgeable one gets a correctness delta pass, never shape.

### A moved base does not reopen a gate (decision 6)

Gate state follows the branch's own change to each file, not the tree. When the base advances, a file
whose branch-side change is the same as when it was read stays read and is not read again. A file the
branch changed since is a fix delta under decision 5, and a file never read gets its full read. This
extends per file what `gates.base_advance_transfer` already grants a whole diff, on the same condition:
a suite run has met the merged tree, because a moved base can break a file nobody edited and tests are
the instrument that sees it.

This narrowing was proposed once before and withdrawn. `review-loop-nontermination-diagnosis.md` (in
`.prawduct/artifacts/`, fix 7, "Making `cumulative` incremental") dropped it after a consumer report of
a full fourth-round cumulative finding a blocking defect, present since chunk 1, inside a span earlier
rounds had covered. What is different now is a count of how often that happens, under "What it costs".

### How finality becomes mechanical (point 5)

- Each boundary review's fact records the files it rated on every goal and the files it rated at
  BLOCKING-only rigor. Which reviews count is decided by the branch's history (decision 10).
- `critic-begin` reads the path from the merge-base and sorts the delta's files by decision 5. A
  requested `cumulative` then runs narrowed. It is never refused (the #167 constraint), and the
  manifest says why in the builder's words: "shape and correctness passed for these files at <tree>;
  they are read for BLOCKING correctness only. These files are new and get the full read.
  `cumulative full` re-reads everything and records why."
- A builder who re-reviews by habit now gets a pass that, for files already read, can only return
  BLOCKING. The loop's fuel, new warnings on the last fix, is gone without relying on recall. Whether
  that pass should also keep its observations to the record is open question 1.
- The PR gate's composition is unchanged. Gate state is read from the same facts.

## What it costs

- **Shape findings on files already read are not raised.** On the 178 fix-like repeats that is 1
  BLOCKING, and about 1.6 warnings a run that no longer reach the builder. Their 2 Coherent BLOCKING
  move to the record gate, which still reads the final bundle. Under `per_release`, the release batch
  review still reads the merged work.
- **New work is still read in full**, so the 4 shape BLOCKING on new-work repeats are kept by
  decision 5. They would have been lost under "anything after a passed gate is a fix".
- **Growth inside a read file is read for BLOCKING correctness only**, and its shape cost is not
  measured.
- **A second read of an unchanged file does sometimes find something, and decision 6 gives that up.**
  The 130 fix-like full-span repeats raised 32 correctness BLOCKING. 17 name a file changed since it
  was read and 8 a file never read, which decision 5 still reads; 5 are failing tests, which the suite
  condition still requires. 2 name only files that had been read and had not changed
  (`second_look.py`, which matches findings to files by name and so is approximate). With the 1 shape
  BLOCKING above, that is about 3 BLOCKING in 130 runs that would not have been raised.
- **The plan review is a new pass** on every chunked plan: 3 to 4 minutes, and up to five questions
  for the owner (decision 8). In the replay, uncapped, half the questions matched nothing later.
- **Decision 2's rating step adds a pass.** Its cost is measured against the rounds it removes.
- **What it saves is bounded.** Repeats are 9% to 19% of a repo's recorded review hours (point 8), and
  that is the ceiling. Verify passes, the largest line, are untouched.

## Decisions

Decisions 1 to 4 were ruled 2026-12-15 ("yes to all recommendations"), 5 and 6 the same night after the
evidence was re-derived, and 7 later that night (`.prawduct/owner-rulings.md`, entries "#1356 PR;
#1355's four design decisions", "#1355 design review" and "#1355: the plan review, its replay test,
the first build plan, the push"). Decisions 8 to 10 were ruled after the replay (entry "#1355: five
asks ruled, and how the build is run").

1. **Unchunked work, round 1: shape and correctness run in parallel.** Shape is BLOCKING in about 4%
   of first reviews (point 4), so correctness work wasted by a shape rejection is rare, and running
   shape strictly first would add a full review's wait to every boundary round. The builder closes
   shape before acting on any correctness finding, and correctness's round 2 reads whatever the shape
   fixes changed. Decision 7 replaces this decision's chunked-plan half, so the same holds for a
   chunked plan's first boundary round.
2. **The native's findings are rated by a small adjudicator at consolidation** that dedupes them
   against the Critic's and rates them by the inner BLOCKING set, calibrated by #1130's final blind
   comparison, which is still owed. Rejected: the correctness reviewer reading the native's list
   first (serial, about +5 min per round 1, and it may anchor on the list), and native findings as
   observations only. *Built 2026-12-23* (`build-plan-review-gates-native-rating.md`): the native
   review's own wrapper rates, and consolidation waits for its list, rather than an adjudicator at
   consolidation. Calibrated against #1130's verdicts (`.prawduct/research/native-review-rating/`),
   native BLOCKING gates at both stages, and every correctness round pairs on development builds
   (owner rulings 2026-12-23).
3. **"Review rigor is stage-keyed" is amended** so boundary rigor applies once per gate per bundle, and
   fix deltas after a gate passes are read at inner rigor. The owner's confirmation is the ruling
   above. The amendment lands with this build, recorded beneath the clause with this evidence, not
   as a quiet edit to the clause.
4. **Structural signals that reopen shape:** a new module or package, a changed contract in
   `boundary-patterns.md`, a declared risk surface, and a new dependency. Reopen yield is measured
   afterwards, as the norm on controls asks.
5. **A fix delta is defined per file**, by what the bundle's boundary reviews have already read. A file
   they read gets the BLOCKING-only pass; a file none of them read gets the full read, shape included,
   once. This replaces "anything after a passed gate is a fix" (owner: "Yes").
6. **A passed gate survives a base advance** (owner: "yes after the check"; the check is point 7).
   The check counted shape only. Correctness was counted afterwards and is under "What it costs".
7. **A chunked plan gets a plan review before its first chunk**, in place of a shape read of the first
   structural chunk (owner: "yes to the plan review"). One pass, questions for the owner, never
   repeated; the shape read that counts is the first boundary round's. The owner asked for the replay
   before it is built, and its result is above.
8. **The plan review is built, as its own backlog item** (#1358) outside this one, capped at five
   questions with the ones rated blocking first. In the replay those matched later items 15 times in
   24, against 14 in 37 for the rest.
9. **A reopened shape read returns only BLOCKING.** The trigger stays as decision 4 has it, a delta
   that touches a declared risk surface included. This repo declares its skills, its gates module and
   its hook entry point, so every fix to one of them reopens shape; returning only BLOCKING is what
   keeps that from feeding the loop.
10. **Reads are remembered by the branch's history, not by content.** A rebase forgets what was read
    and the next review reads everything, and a sibling branch's review never counts. It fails toward
    reading more. The whole-diff transfer in `gates.base_advance_transfer` still selects by content,
    so a rebase that changes nothing is still covered without a review.

## Open questions (not ruled)

1. **What a narrowed pass prints.** Point 5's builder went on after a round with nothing to fix. Should
   rounds 2+ record observations and non-blocking native items on the fact and print only BLOCKING?
2. **A standing measure of what narrowing misses.** No escape measure exists today beyond one study
   (#987), and post-merge fix commits cannot see maintainability decay. Proposed: on a sample of
   narrowed passes, run the full read blind, record it, show the builder only BLOCKING, and state the
   miss rate at which narrowing is reversed. `.prawduct/research/native-review-paired/compare.py`
   already does the blind judging.
3. **When shape counts as closed.** No BLOCKING, or every WARNING dispositioned? Point 5's builder
   recorded no disposition at all, so a gate that waits on dispositions may never pass for that builder,
   and "closes shape before acting on any correctness finding" in decision 1 is a sentence it can skip.
4. **The contract signal in decision 4** reads `boundary-patterns.md`, which in this repo says of its
   own gaps that the silence "should not be trusted". What reopens shape where the registry is unfilled?
   The first build plan reopens on risk surfaces and dependency manifests and reads no registry.

## Measured after it ships

Per branch, before and after, on the five repos above: review rounds, review minutes (Critic and
native), findings per repeat round, BLOCKING found by each gate, shape reopens and their yield, and
post-merge fix commits (escapes). Rollout: development builds first, as #1130 did.

## Out of scope

Changing the PR gate's composition. Ending
native pairing on released builds, where it never ran. Reducing verify passes, which point 8 shows are
the larger cost and which need their own look.
