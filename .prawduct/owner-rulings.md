# Owner Rulings

<!-- The owner's own words, each time they decided something about this product, committed with
     the work each ruling governs (methodology/building.md "When the Owner Rules").

     Why it exists: a ruling given in conversation is gone by the next session, and the harness's
     auto-memory is per account, so the next person, or the same person on another account,
     never sees it. This file is the one place a later session looks for what the owner said.

     What goes here: a decision, a correction, or a constraint or preference about the product,
     in the owner's words, with the date. Write it before replying to them, and cite it in the
     reply, so they can see it was taken down as they meant it. Your own inferences do not go
     here; they stay marked as inferred where you made them, until the owner confirms one.

     What does not: the decision's working-out. Each entry says where the decision landed (the
     plan's Goals, a norm in a `## Direction` section or `project-preferences.md`, a design
     artifact, a backlog item) and the governing text lives there. A ruling on the edge of a
     norm still goes in that norm's Rulings field as well; this entry keeps the words that
     settled it.

     A later ruling that reverses an earlier one is a new entry that says which one it replaces.
     Leave the earlier entry in place: what the owner once said, and when it changed, is the
     record.

     When work spans repos, keep the rulings in the repo that owns the decision, and have the
     other repo cite that file rather than copy it.

     Newest first. Plain prose; nothing parses this file. -->

**2026-12-28 (the Codex adapter's Phase 2 and Phase 3 designs, #1396 and #1397).**
"yes to all recommendations", answering thirteen asks put with a status report on Codex support: the maintainer's six on
#1396, his five on #1397, and two the agent added. Each ask carried one recommendation, and these are what was ruled.
On #1396 (Phase 2, the Critic gate under Codex):
(1) A missing Python 3.14 at a Codex Stop stays non-blocking, as on Claude, with SessionStart saying governance is off.
(2) A Codex reviewer gets no model override: the dispatcher passes the builder session's model, the review fact records it,
and there is no config key until cost shows a need.
(3) The paired native review is off under Codex, as a host capability in `host.py` and not a `codex` test inside consolidation.
(4) `onFailure: "block"` on the Codex Stop hook, after the stdout fix, with missing Python as the one named non-blocking case,
and only if the live run shows how a user gets out of a Stop that keeps failing.
(5) The area-learnings helper imports `lib/learnings_files.py`; `learnings-files --json` does not grow the globs.
(6) The reviewer runs in a read-only sandbox and the dispatcher writes its findings file.
On #1397 (Phase 3, install, trust and upgrade):
(7) The plugin id is `prawduct-codex@prawduct`.
(8) D-4's number is 6: a supported adapter that falls 6 stable Codex minors behind drops to experimental.
(9) The canonical `plugin/` is found through Codex's marketplace snapshot, with the version lock and doctor's cross-check.
(10) Doctor reads hook trust from Codex's experimental `app-server` `hooks/list` call, falling back to `not-verified`.
(11) A two-line "experimental" Codex pointer goes in the root `README.md`, and Codex's forked-session start is a follow-up.
The agent's two:
(12) Asked: "When Codex is newer than the tested version, halt the session, or warn and keep governing?" Ruled as recommended:
halt below the minimum or on an excluded version; above the tested version, warn at session start and keep the gates running
while the adapter is experimental. The basis stated: the design pins one Codex minor and halts on a mismatch, Codex shipped 8
minors in the 21 days to 2026-12-23, and the range widens only with a prawduct release. A supported adapter's rule stays on #928.
(13) Asked: "Do these five conditions go in the replies?" Ruled yes. Before any code, a live run shows a reviewer launched from
inside a builder session, under default sandbox settings, that starts, reaches the model and finishes a full-length review. The
design says who writes the reviewer's started marker. The core changes land as their own small PR ahead of the adapter PR, with
the Claude golden test. #1396's acceptance line reads "dispatched from inside the builder session". The maintainer says whether
the `PreToolUse` hook can deliver area learnings.
Landed: a reply on each item (#1396 comment 8156065738, #1397 comment 8156067411); both items' acceptance; #1397 at
`stage:ready`; D-4's number and a note beneath R-11 in `documentation/issues/928-requirements.md`; the forked-session
follow-up as #1407, assigned to the maintainer.
My reading, kept apart from the words: the parts of both designs that no ask covered go ahead as written, because the report
called the main choices right and he ruled on everything it raised. #1396 stays at `stage:design` until the live run is posted,
since ruling 13 puts that run ahead of any code. Whether the manifest keeps `max_version_exclusive` is the maintainer's choice.
One correction to the report: it said the design edits `plugin/` in five places, and the count is seven (the reply lists them).

**2026-12-25 (#1398: the store-location lookup stays in PR #1406).**
"Keep the change in 1406", answering one ask, put as a choice with a recommendation and paraphrased here: review finding R-1
of `rev-20261225T210556Z-421ad870` said the lookup that remembers where the store is ships on a goal the plan marked
inferred, scope the coordinator added and no owner decision covered. Keep it in PR #1406, or take it out? Recommended keep,
with its limit stated: if git starts refusing a repository partway through a command, the path is still returned, and the
next real git call meets the refusal.
Landed: as the accept recorded on that review finding, and in the Goals of
`.prawduct/artifacts/build-plan-evidence-read-cost.md`, where the line moves from inferred to ruled.
My reading, kept apart from the words: "the change" is the location lookup, the one thing in #1406 that was asked about.
The merge waited only on this answer, so I take it as releasing the merge too, under the standing ruling of 2026-12-24
that a PR into `develop` merges when its gates and CI are green.

**2026-12-25 (#1394: the migration-session limit, and what the learnings gate does when git cannot answer).**
"Yes to all", answering two asks, each put as a choice with a recommendation:
(1) "#1394: accept the migration-session cases as a stated limit, or have the migration logic reworked next?", recommended
accept, with the cases stated: in a session that folds an old `.prawduct/learnings.md` into the new layout while there is no
session record, the gate can call the move growth; two of the three cases behave the same on `develop`; a miss costs one
wrong block message or one session's growth uncharged; the rework would be its own change under #1402.
(2) "#1394: when git itself cannot answer the size query, should the learnings gate report the file as unchecked in a note (as
built), or block?", recommended the note, with the cost stated: rules can grow unchecked in a session where git is failing,
which includes the no-record case the owner's ruling of the same day would otherwise block.
Landed: (1) as the accept recorded on that review finding and in the Goals of
`.prawduct/artifacts/build-plan-untracked-learnings-base.md`; (2) as a ruling beneath "Authority fails closed" in
`.prawduct/artifacts/architecture.md` § Direction and in that plan's disposition of the norm.
My reading, kept apart from the words: "yes" to a choice between two options is taken as yes to the recommended one in
each, as the owner's "Yes to all" earlier that day was. So (1) is accept the limit, with the rework left on #1402 and not
scheduled, and (2) is the note.

**2026-12-25 (the four asks on #1394 and #1398; what a gate's block must give an agent).**
"Yes to all, making sure that the gates provide enough context for an agent to understand what to do, or to file issues if
prawduct is wrong", answering four asks:
(1) #1394: "Is the session-start record the right base for a file git doesn't track?", recommended yes. Ruled yes.
(2) #1394: "Should the gate block when there is no record?", recommended block, with the cost stated: a session with no
record and an ignored rules file over the default cap is blocked at Stop, even if it changed nothing, until a fresh session
or `/clear`, where the reporter had asked for that case to say so without blocking. Ruled yes, it blocks.
(3) #1398: "Build the archive of settled reviews now, or ship the parse-once fix and wait?", recommended wait, and revisit
when a store reaches 100 MB or one parse takes half a second. Ruled wait. The design's four further decisions were not asked.
(4) #1398: "Stop writing the record-check results onto each review fact?", recommended stop, with the loss stated: what that
check said at an old review can no longer be asked. Ruled stop.
Landed: (1) and (2) in the Goals of `.prawduct/artifacts/build-plan-untracked-learnings-base.md`, answering review finding
R-4; (3) on #1398 and in `documentation/issues/1398-design.md`; (4) as Chunk 02 of
`.prawduct/artifacts/build-plan-evidence-read-cost.md`. The condition landed as a norm in
`.prawduct/artifacts/observability-strategy.md` § Direction and in the learnings gate's block text.
My reading, kept apart from the words: the condition rides on all four but bears first on (2), a block an agent meets with
nothing changed. I read "the gates" as every gate that can block, not only the learnings gate, so the norm is written for
all of them and born in transition: the learnings gate's blocks are brought to it in this change, and the others have not
been checked against it.

**2026-12-25 (#1398, the evidence store's read cost, goes to a second delegate).**
"Please launch another opus/high subagent to triage and address the recent incoming issue for evidence store size". Landed
on #1398.
My reading, kept apart from the words: the issue is #1398, the only incoming report about the store's size. "Triage and
address" is taken in three parts, for one Opus-class delegate at high effort: check the report against the code and this
repo's own store; build what makes a gate read less without changing anything stored; and bring back a design, marked
proposed, for anything that changes what the store holds or where. The last part is not built without the owner, because
every gate in every governed repo reads that file and it travels between clones.

**2026-12-25 (#1394 is fixed now, by a delegate).**
"Please launch an opus/high subagent to fix 1394", said after the triage above staged #1394 `design` and named the two
decisions a fix needs. Landed on #1394 and in `.prawduct/artifacts/build-plan-untracked-learnings-base.md`.
My reading, kept apart from the words: this takes #1394 up now and sets who builds it, one Opus-class delegate at high
effort. It does not rule on either decision. The design the delegate was given is the agent's own, marked proposed in the
plan's Goals and put to the owner in the same reply: for a file git does not track, the base is what was recorded when the
session began, so growth and an `owner_approved:` raise are both judged against the session's start as they are for a
tracked file; with nothing recorded, the gate cannot be sure, so it still blocks a file over the default cap, as
`architecture.md`'s "authority fails closed" requires, and says what clears it. Neither rule the gate enforces is changed.

**2026-12-25 (a downstream bug report; the Codex adapter's next two phases).**
"1 yes triage" and "2 yes file", answering two asks put with a status report on Codex support.
(1) Asked: "Triage the downstream bug report?", the one the session briefing's `untriaged-upstream-reports` advisory counted.
Ruled yes. Landed on the report itself, #1394: confirmed by reading the gate on `develop`, staged `design`, and linked as
related to #1193, the same gate with a different cause.
(2) Asked: "File Codex Phase 2 and Phase 3 as backlog items now, or leave #928 as the only item?", recommended filing both,
assigned to the adapter's maintainer, and building neither here. The basis stated: the 2026-10-22 comment on #928 said both
would be filed once the Phase 1 spike was in, the spike merged on 2026-12-22, and the 2026-12-25 note on #928 told the
maintainer the adapter enforces nothing with no item for him to pick up. The cost stated: the owner's review time when the
pull requests arrive. Ruled yes. Landed as #1396 (Phase 2, the Critic gate under Codex) and #1397 (Phase 3, install, trust
and upgrade).
My reading, kept apart from the words: "yes file" takes the recommendation whole, the assignment and "building neither here"
included. It does not decide that the adapter becomes "supported", which stays on #928 under D-4.

**2026-12-25 (after the second audit: the pairing trial's shape, PR rows in two sibling repos, the note on #928, decision 7).**
"Yes to all", answering four asks put with the audit's result (`.prawduct/.audit-2026-12-24/AUDIT.md`, git-excluded).
(1) Asked: "Decide the pairing trial's shape now instead of on 2027-01-08?", with three shapes named: keep every round paired
until the checkpoint; pair only the first fix round after a boundary or chunk review; drop pairing on fix rounds. Recommended
the middle one at medium confidence. The basis stated: on 151 paired verify rounds the native review raised 202 blocking
findings to the Critic's 10; in simulation the middle shape keeps 58 of 72 blockers and removes 60 of 151 fix rounds; and the
simulation used the same data that suggested the shape.
(2) Asked: "Which of the eight repos still on `PR merge: wait_for_user` should merge on their own when gates and CI are green?",
recommending two of them now, because the owner's rulings in those two already grant it, and leaving the shared repo for the
owner and his colleague to agree. The ask ended "Say also whether PR creation should stop asking in the same repos".
(3) Asked: "May I post on #928, in your voice, that #1387 removed the only gate the Codex adapter ran?", recommended yes.
(4) Asked: "Withdraw decision 7 as a program?", recommended yes, naming what survives as one smaller question for later: delete
chunk state and accept the #1305 risk, or refuse only fix deltas with four or more unread product files.
My reading, kept apart from the words: (1) settles the trial's shape for `verify-resolutions` rounds only, ahead of #1372's
checkpoint. The first verify round after a `cumulative` or `chunk` review pairs the native review; later verify rounds in the
same run of fixes do not. `cumulative` and `chunk` rounds stay paired as the 2026-12-23 ruling set them, and #1372 still reads
their cost, and the one-reviewer question the 2026-12-24 v3.14.0 entry carried there, on or after 2027-01-08. The audit also
suggested that a native finding outside product source should never gate; that was not in the ask and is not decided.
(2) covers `PR merge` in the two repos the recommendation named. Their names are in the audit folder and the forward notes and
not here, because this file is public. Each row is that repo's to land through its own integration branch, citing this entry,
as the 2026-12-15 entry did for `boundary_review`. The other six rows are unchanged. PR creation was put as a second question
and "Yes to all" does not say which way, so it is not decided.
(3) is the decision the reply carries; the reply is posted directly and signed, as the owner chose on 2026-09-30.
(4) withdraws the 2026-12-23 audit's decision 7 as a program. The 2026-12-24 entry parked it "to re-ask with its design", and
this is that re-ask, answered: the design's own guard against #1305 would refuse about half of fix rounds, and the cut would
remove under 6% of consumer review rounds. #181 stays open for its four change-log deferrals only. The smaller question is not
decided and nothing is scheduled for it.
Lands in: the pairing predicate in `plugin/lib/critic_consolidate.py` on its own branch, with #1372 updated; each of the two
repos' `project-preferences.md` and rulings file; a comment on #928; a comment on #181.
Found the same day while landing (2), and recorded here so the answer is not read for more than it holds: one of the two
repos had already set `PR creation` and `PR merge` to automatic that day, on the owner's word in its own session, so nothing
lands there from this entry. In the other, the ruling my recommendation leaned on says in its own text that it does not change
the PR rows, and that repo's later grants were each for one piece of work. The reason I gave the owner for that repo was
wrong. Its row is not changed on this answer, and the question goes back to him with the facts corrected.

Asked again the same day, with those facts, as two numbered asks: (1) whether that second repo should open and merge its own PRs
when gates and CI are green, with a release still asked for each time, landed by that repo citing this entry; (2) what should be
said to the contributor's 2026-10-27 question on #928 about probing a later host, which is still unanswered there.
The owner's words: "1 yes  and it should update prawduct-live on merges to develop", then "2 no need for a reply".
My reading, kept apart from the words: (1) both of that repo's PR rows go to automatic, a release still asked for each time,
through its own integration branch with an entry in its own rulings file. The second half I read as about this repo, since
`prawduct-live` follows this repo's `develop` and no other repo's merges move it: a merge into `develop` here is finished when
the machine's plugin checkout is on the new tip, which is what this repo's `PR merge` row has said since 2026-12-24. Nothing new
is built on it. If he meant a new mechanism, or meant something of the other repo, that is not decided. (2) no reply to that
question is posted on #928.

**2026-12-24 (#1371, the test-scope checks' false blockers).** "Yea", to: "Do you accept this limit: the check may
miss a module that loads more code when a name is imported from it?" Accepted with it, as asked: any further miss of
this kind is the same known limit, and the branch merges into `develop` once one more review finds nothing else
blocking and CI is green. The reasons given: `test-scope-conftest` and `test-scope-autouse` protect test speed and
reuse, not correctness, so a miss costs reruns while the tests still pass; `determinism-scan` still lists the import; and
Python lets a module run any code when a name is taken from it, so no check that only reads source can rule it out.
It answers `rev-20261225T034347Z-5b52334e/R-1` (a deleted name, with a lazy `__getattr__` attached by a helper in another
file). The severities ruled on 2026-11-24 (#1243) stand. Lands in `plugin/docs/test-determinism.md`, the module's docstring
and the plan's Goals (`build-plan-test-scope-false-blockers.md`).

**2026-12-17 (the review-loop-gaps PR; the review of PR #1118 posted).** "1. yes 2. yes, and please
apologize (on my behalf) for being so slow getting to it, I didn't notice the PR", answering two asks:
(1) Push `fix/review-loop-gaps` and open its PR into `develop`, merging once its gates pass. Ruled yes.
(2) Post the review of PR #1118 (the Codex adapter) as a request for changes: the four that block a merge
(the pinned `building.md` hash, Stop blocking in repos that do not use prawduct, the hand-written
uncovered-gates list, the unguarded `_host()` in the error floor) and the two smaller ones
(`session_start.py`'s missing top-level handler, `doctor.py` always answering `not-verified`). Ruled yes,
with an apology from the owner to the contributor for the slow review, because the owner had not noticed
the PR. This answers the 2026-12-17 ask (3) below: the reading recorded there was that a review and a
recommendation were owed, not a decision to want the adapter, and the owner accepted the recommendation to
merge after those changes.

**2026-12-17 (release readiness: #1355's merge, three fixes for v3.14.0, PR #1118).** "yes to all recs",
answering three asks:
(1) Open the #1355 PR (`feat/1355-repeat-rounds`) into `develop`, merge it once its gates pass, and move
`prawduct-live` to it, knowing every governed repo on this machine picks it up at its next session.
Ruled yes. The recommendation it accepted also holds the v3.14.0 cut until repeat boundary reviews in at
least two sibling repos show no missed blocker.
(2) Fix for v3.14.0: the review round budget being off on a branch with no bound plan (count rounds per
branch there), the Critic gate demanding a review of a half-built chunk that dispatch refuses, and #1354.
Ruled yes.
(3) Whether prawduct wants the Codex adapter (PR #1118) at all. The recommendation was only to decide this
week, so this is not a decision on the adapter. Reading: review it and bring a recommendation; post
nothing on the PR until the owner answers.

**2026-12-15, after chunk 03 (#1355: the product governance anchor).** "yes fix governance
language", answering: the product governance anchor (`STATIC_ANCHOR` in
`plugin/lib/migrate_plugin.py`) still says the merge-boundary review "runs everything", which the
amended "Review rigor is stage-keyed" norm no longer says. Correct it in chunk 05, archiving the
current text in `anchor_archive.py`, accepting that every onboarded product sees its anchor as stale
until `/prawduct:doctor` refreshes it? Ruled yes. Lands in chunk 05 of
`.prawduct/artifacts/build-plan-review-gates-repeat-rounds.md` on `feat/1355-repeat-rounds`.

**2026-12-15, after chunk 02 (#1355: the norm amendment's wording).** "1 I read it, looks good",
answering: does the amendment written beneath "Review rigor is stage-keyed"
(`.prawduct/artifacts/nonfunctional-requirements.md`, the "Amended: 2026-12-15" line on
`feat/1355-repeat-rounds`, fa5fbedb) say what the owner ruled? Ruled yes. This lifts the plan's
hold on merging it (Governance Checkpoints, "After chunk 02").

**2026-12-15, after chunk 01 (#1355: the hold before chunk 02).** "yes the scratch is fine, let's
continue", answering: does reading chunk 01's recorded sort in a scratch clone of this repo (two real
cumulatives with a fix and a new file between them; the sort matched `git diff HEAD~1` exactly)
satisfy the build plan's Governance Checkpoint before chunk 02, or does the owner want it shown on one
of their own branches? Ruled the scratch reading suffices. This lifts the hold before chunk 02.

**2026-12-15, after the plan was rewritten (#1355: how a moved base carries files).** "1 yes that
makes sense", answering: is the chunk 03 mechanism acceptable? After a base merge, the review lists
unchanged files as carried and the coverage check accepts them, provided the suite has run on the
merged tree and no earlier blocker is open; a plugin older than the change asks for more review
instead of accepting them. Ruled yes. This lifts the hold the build plan placed before chunk 03.

**2026-12-15, after the replay (#1355: five asks ruled, and how the build is run).** "yes agreed on
all. Please get a build plan together for all chunks, and we'll /clear and use an opus agent to
build", answering five asks, each with a recommendation the ruling accepts:
(1) Build the plan review, given that the replay shows it settles decisions early and does not reduce
review rounds? Yes, as its own backlog item outside #1355, capped at five questions with the ones
rated blocking first.
(2) Is "this file was already read" remembered by the branch's history or by file content? By the
branch's history: a rebase forgets what was read and the next review reads everything, and another
branch's review never counts.
(3) What reopens the architecture read on a fix to a declared risk surface? The trigger stays as
decision 4 ruled it (a delta touching a declared risk surface), and a reopened read can return only
BLOCKING.
(4) Start chunk 01 (record what each review read, no review's behaviour changed)? Yes.
(5) Push `feat/1355-repeat-rounds`? Yes.
The owner's own instruction on how: the build plan covers all chunks, the session is cleared, and an
Opus agent builds.

**2026-12-15, late night (#1355: the plan review, its replay test, the first build plan, the push).**
Answering four asks:
(1) "yes to the plan review, using an opus/high subagent for the blind replay test since that's the most
common model/effort we use". The early gate for a chunked plan is a review of the plan before the first
chunk, replacing the chunk-01 code read; the shape read that counts stays at the first boundary. This
supersedes the chunked-plan half of decision 1 in the entry "#1356 PR; #1355's four design decisions"
below, and answers the question left open in the entry beneath this one.
(2) "Yep": run the replay test (past plans as first committed, reviewed blind, compared with what their
boundary reviews later raised) before the plan review is built. The reviewer is Opus at high effort.
(3) "yes": start the build plan for the repeat-round half now, apart from the chunked half: rated native
findings, the norm amendment, per-file fix deltas and the base-advance rule.
(4) "yes please push": push develop's rulings commits and the design branch.
Lands in `documentation/issues/1355-design.md` (docs/1355-review-gates), the build plan, and the replay's
record under `.prawduct/research/`.

**2026-12-15, night (#1355 design review: evidence, fix deltas, base advances).** Answering four asks
after the agent's review of the accepted design against five repos' evidence stores:
(1) "yes please do. Please also uplevel the intro of 1355 to cover the goal: reduce endless code
review / critic cycles, ensure decisions are final, etc." Correct the design's evidence (its point 2
and its cost section) with the re-derived figures before a build plan cites them, and open the item and
the design with the goal it serves.
(2) "Yes": a fix delta is defined per file, by what the bundle's boundary reviews have already read. A
file they read gets the BLOCKING-only pass; a file none of them read gets the full read, shape
included, once. This replaces "anything after a passed gate is a fix".
(3) The chunk-01 shape gate (final as accepted, or advisory with the whole-bundle shape read kept at the
first boundary): "let's discuss". Not ruled. Decision 1's chunked-plan half stands as accepted until it is.
(4) "yes after the check": a passed gate survives a base advance. The check was run the same night
(`.prawduct/research/review-gates-1355/derive.py`): 130 of 146 full-span repeats across the five repos
read mostly files an earlier boundary review of the same commits had read, so it joins the design's scope.
The owner also asked, without ruling: "IS this also the time to have a pre-chunk 1 review to ensure
requirements and arch are clear, rather than invented in chunk 1?" The agent's answer is in the design's
open questions; nothing is decided.
All of it lands in `documentation/issues/1355-design.md` (docs/1355-review-gates) and issue #1355.

**2026-12-15, after the #1356 PR opened (merge; git tidy; stage-line advisory).** Answering three asks:
(1) "yes": merge #1357, and confirm the agent's choice that a product with no test suite (no record,
no run in the store) owes no run at the PR. That choice now stands as ruled, in
`plugin/lib/pr_gate.py` and the `stale-evidence-pr-gate` fragment.
(2) "yes": tidy the one merged local branch the git-hygiene advisory named.
(3) "dismiss": the stage-line sample advisory for plugin 3.12. The model's own stage line stays a
self-report, and the Stop hook does not check it against what it observes.

**2026-12-15, last (#1356 PR; #1355's four design decisions).** "yes to all recommendations",
answering five asks:
(1) Open the #1356 PR (fix/1356-stale-evidence-pr-gate) into develop. Its description names the
agent's choice for the owner to confirm or veto: a product with no test suite owes no run at the PR.
(2) #1355 decision 1: in unchunked work's first boundary round, the shape and correctness gates run
side by side, and shape is closed before any correctness fix is made.
(3) #1355 decision 2: option (a), a small rating step at consolidation dedupes the native review's
findings against the Critic's and rates them on the inner BLOCKING set, calibrated by #1130's final
blind comparison (still owed).
(4) #1355 decision 3: amend the "Review rigor is stage-keyed" norm so boundary rigor applies once per
gate per bundle, and fix deltas after a gate passes are read at inner rigor. This entry is the owner's
confirmation that the amendment needs. The amendment lands with #1355's build, beside this evidence,
not as a quiet edit.
(5) #1355 decision 4: a passed shape gate reopens on a new module or package, a changed contract in
`boundary-patterns.md`, a declared risk surface, or a new dependency. Reopen yield is measured after.
All four land in `documentation/issues/1355-design.md` (docs/1355-review-gates), now accepted.

**2026-12-15, later (review lanes, stale evidence, #1354).** Answering three asks:
(1) Filing "correctness loops, judgment runs once" as a design-stage item and writing its design:
"yes, but make sure it considers arch and maintainability ... it makes no sense to loop on correctness
only to reject architecture. We need to really think about this, and have gates that are final when they
pass (barring huge surprises)." Reading: architecture and maintainability are judged before the
correctness loop spends anything, not after it. A gate that passes stays passed, and only a surprise the
design names explicitly reopens it. Replaces the agent's earlier ordering (all lanes together in round 1).
(2) "yes": stale or missing test evidence at a cumulative review becomes an observation, and the PR
hygiene check refuses stale evidence. Red evidence stays BLOCKING.
(3) "yes": triage upstream report #1354.

**2026-12-15 (discodon's review/test loop on 3.12.1-dev).** Answering three asks:
(2) "yes definitely": discodon opts into `boundary_review: per_release` (#1223), so a fix tail after a
blocker-free review defers to its release check. The setting is discodon's to land, through its
integration branch (a branch may add it only to be judged by it after merge). The discodon session
carries it, with this entry cited in discodon's own rulings file.
(3) "yes check": check whether the PR flow already refuses stale test evidence before stale evidence
at a cumulative review stops being a WARNING. Not yet a ruling on the severity.
(1) Ending the #1130 native-review pairing: not ruled. The owner's words: "it has found legitimate,
important things, right? Is there something more creative we can do, like pair it with
critic/correctness, loop those two until some satisfaction, then do the other critics? ... Really
think about how we might be able to keep the benefits but reduce the tax". A design answer is owed.

**2026-12-09 (landing #1349 and the test-cache sweep).** "Yes to all", answering five asks:
(1) Open the #1349 PR (fix/1349-reap-interrupted-removal) into develop.
(2) Merge #1351 (the test-cache sweep) once its CI is green, after #1349 merges, because #1351 cites a
ruling only #1349 carries; then close #1340. Reading: #1349 is merged too, first.
(3) Report testament's near-zero cache serving on a rerun right after a run to testament.
(4) File splitting the 13.5k-line `bin/prawduct-hook` as a backlog item at the design stage.
(5) Discard the sweep's leftover delegate worktree (`agent-aa01ce1a1fd808d4b`), after checking its edits.

**2026-12-09 (#1350, what the stage-line check does on a mismatch).** "c -- we will debut this but must not
block or slow down development at all", answering: when the stated stage and what the Stop hook observed
disagree, should the hook (A) block once on building or testing it saw that the line omitted, (B) block once
on any observed stage the line omitted, or (C) never block, recording both the stated and the observed stages
for readers such as Draupnir to use instead of the turn text? Ruled C. Reading: the check never blocks a turn
and adds no step or wait a developer notices. It is a record the Stop hook writes beside the work it already
does, and a reader takes the stage from that record. This settles item (3) of the entry below. Lands in #1350.

**2026-12-09 (#1349's removal budget, the test-cache sweep, and checking the stage line).** "yes to all
recommendations", answering three asks:
(1) #1349: the worktree removal that `git-tidy --reap` and `--apply` share runs with no time limit, rather
than a longer one. The clean and integration proofs before it stay time-limited. A timed-out or
interrupted removal says the worktree may be partly deleted, and a re-run finishes a removal whose only
changes are deletions of tracked files at a HEAD already proven integrated. Lands in #1349.
  Correction the same day, during review (agent's, not the owner's): deletions alone cannot tell an
  interrupted removal from a delegate that deleted files and never committed, and forcing the second
  discards its work. So a re-run finishes only a tree whose removal marked itself before deleting
  (a marker in the worktree's administrative directory, recording the commit and its proof). Missing
  files with no marker are kept, and the output names both readings. This departs from the ruling's
  words, so it went back to the owner.
  **Ruled (owner, 2026-12-09): "Yes to your recommendations"**, answering: should a re-run of `--reap`
  finish a half-deleted worktree that carries no removal marker? Ruled no: marker only. An unmarked tree
  missing only tracked files is kept, and the output names committing the deletions, restoring them, and
  `git worktree remove --force` for a tree an older version left half-deleted. The same answer settles
  #1350's open question: the next Draupnir session asks aidc how it will carry a per-turn record, and
  prawduct's side of option C waits on that answer.
(2) The twenty causes the `testament-cache` advisory lists go through the janitor's test check as one
sweep, each fixed or declared expected, with a before-and-after measurement. This carries out the
2026-12-07 ruling (4) now that v3.12.0 has shipped.
(3) The stage line: the self-report alone is not reliable enough (the 3.12 sample: 30 of 100 compared
turns had a stage the Stop hook saw and the turn did not state). The Stop hook checks the stated stage
against what it observes. This meets the condition the 2026-12-04 ruling (1) set for adding a check. What
the check does on a mismatch (block, warn, or correct the record) is not yet decided and goes back to the
owner with the design.

**2026-12-07 (who runs CI on the ranch).** "yes, those pushes should run ci on ranch": branch pushes from
collaborators with write access to prawduct run CI on the ranch, as the owner's own do. The trust boundary is
unchanged: their pushes already reached the testament pool through GitHub Actions. Also "yes fix the pin test":
the.ranch's failing Pin test, which predates the ranch CI work, is fixed in its own PR in `the.ranch`.

**2026-12-07 (prawduct CI on the ranch, the design).** "yes", answering whether to build prawduct's CI on the
ranch as proposed:
- One ranch check: a pod with a full clone sends the suite to testament's pool and runs the local-only tests
  (`requires_history`, `requires_local_cache`) beside it, plus the collector's node tests.
- GitHub Actions is kept only for fork pull requests, which the ranch's sensor drops by design.
- Its own testament client key, `ci-prawduct`, in its own Secret.
- A nightly census like `heresay-census`, so the tier-2 grant always has a recent census.
A delegate builds it as a PR in `the.ranch` and a PR in prawduct. The owner merges both, and creates the key and its
Secret.

**2026-12-07 (#1323's asks, and CI on the ranch).** Answering five asks:
1. "yes": flakes seen only on CI's pool reach the advisory without a new egress site. Testament writes a
   local flake snapshot after each run, as it does for cacheability, and prawduct reads it offline (#1322).
   This is filed on testament's tracker.
2. "wait why two ci jobs?": a question, not a ruling. Answered in the session.
3. "yes": CI's public summary names no runner for a flake.
4. "yes": `project-preferences.md`'s CI row is updated in #1323 to name the new jobs.
5. "yes": #1323 merges once the row is updated.
Plus: "but for ci, we can run it on the ranch rather than githib, following the patterns in ../discodon and
../ranch.station". Reading: prawduct's CI moves to the ranch's Argo Workflows, as station's and scriob's did
(the.ranch `apps/ci`). Its design comes back to the owner before it is built: prawduct is public, so fork pull
requests must not reach the cluster.

**2026-12-07 (flakes and tier 2).** Answering two asks:
1. "backlog issue per test": a flaky test that no branch touched gets its own backlog item, one per test id,
   filed through `/prawduct:backlog`. The alternatives were a session-start advisory listing the flakes (which
   was recommended), or `flaky_policy: block`. Reading: a newly seen flake is filed once, not again on each
   flip, and its item closes when the flake is fixed. Tests that already flip are filed now.
2. "Yes lower target and turn on": prawduct's testament tier-2 gate target for suite `default` drops from the
   1,000,000 default to 200,000 (`testament cache target`), and tier 2 serves it (`cache serve2 --on`). The
   evidence: 203,644 results that could have come from cache, 0 contradicted. Turn it off at the first
   contradiction `testament cache disagreements` shows.

**2026-12-07 (test-efficiency sweep outcome, PR #1314).** Answering six asks:
1. "yes that's better": filesystem ages read the plugin's one clock (`lib.clock`), as #1314 builds. That
   closes the "left on the real clock" list in `tests/test_clock.py`. It is what the 2026-11-23 ruling (2)
   asked for: one seam for production time reads.
2. "yes merge": #1314 is merged into `develop` once CI is green.
3. "Yes file": the sweep's six prawduct findings are filed as backlog items. Testament's findings are not
   filed here.
4. "yes": CI's pytest job runs beside the pool instead of after it.
5. "flakes are a problem -- suggest using retry, which will mark flakes, then solving flakes versus
   repeat-fails differently (but solve both)". Reading: turn on testament's retry (`[retry] failed = 1` /
   `--retry-failed`), so a failure that passes on its retry is reported `flaky` and does not hold the run red.
   A failure that fails again stays red and is fixed as a defect. A test marked flaky is also fixed, through
   its own path (history, runner, load), not left to retry. This changes the old rule that a failed test is
   never rerun, but only for the single retry testament reports as a flake. The flake still gets fixed.
6. "Yes please enable, you can do it": turn on testament's tier-2 serving (`cache serve2 --on`) for prawduct.
   Tried 2026-12-07: refused `gate_not_met`, 203,644 of 1,000,000 results that could have come from cache, 0
   contradicted. Turning it on means lowering the gate's target. That goes back to the owner.

**2026-12-07 (test-efficiency sweep).** "yes but in a new session after /clear" — answering whether to start
the janitor's test-efficiency sweep (`janitor/test-efficiency-brief.md`) on the testament cacheability
causes, mostly tests that run the hook as a subprocess. Start it in the next session, after a `/clear`,
not in this one. The 2026-12-07 deferral below ("after v3.12.0 ships") is met.

**2026-12-07 (landing, release and the stage-line sample).** "Yes to all recommendations", answering four asks:
(1) Open a PR for `feat/stage-line-1309` (#1309) into `develop` through `/prawduct:pr` and merge it.
(2) The stage line's reliability sample stays at 100 compared turns (`stage_line.SAMPLE_SIZE`, record cap 300);
this settles the open condition on the review finding R-9 of 2026-12-04.
(3) Resolve PR #1274's (`fix/1272-change-record-scope`) conflicts with `develop` and merge it; once it and the stage
line have landed, cut v3.12.0 (a minor release) from `develop`.
(4) The twenty causes the `testament-cache` advisory lists wait until after v3.12.0 ships, then go through the
janitor's test check.

**2026-12-04 (#1309, the stage line's shape and measuring reliability).** "yes to all recommendations", answering
two asks:
(1) The stage is a visible `Stage: <stages>` line. It counts only as the unquoted non-blank line directly above the
close, which the existing close reader locates, with a blank line between the two. It is not a hidden HTML comment.
(2) The Stop hook compares the stated stage with what it can observe this turn, and blocks nothing. After enough
turns it reports how often the two disagreed. That report is the evidence for deciding later whether a check is
needed, per the ruling below.

**2026-12-04 (#1309, the build-cycle stage for Draupnir, answers).** "1. no let's start with model and only
check if that isn't reliable 2. yes 3. I think it needs to be well structured. probably a separate line, but it has
to be something that won't be mistakenly used from history, quoted, etc. This needs thought. 4. Yes file". These
answer four asks:
(1) The model writes the stage itself. No Stop-hook check blocks on it. A check comes only if the
self-report proves unreliable.
(2) A committed per-repo switch, a `project-preferences.md` row, turns the stage on. It replaces the
per-user environment variable.
(3) The stage must be well structured, probably on a separate line. It must not be mistakenly read
from history or from quoted text. Its exact shape is still open and goes back to the owner.
(4) File Draupnir's PW1 (a closing-line reader other programs can use) and PW3 (a stated grammar
version) as their own backlog items.
Earlier the same day the owner said to prioritize #1309 because Draupnir needs it. They said to
understand the need rather than follow the requirement blindly, that structured data or a file may
be better, and to refine and plan with the Draupnir session. Lands in
`documentation/issues/1309-requirements.md` and in #1309.

**2026-12-03 (lapsed stopgaps and the #987 re-run).** "Yes to your recommendations" — answering two
asks:
1. #987: run the full escape re-run now, including the multi-agent fix-or-evolution classification
   on the batch's rework edges. Lands in `.prawduct/artifacts/governance-roi-study-2026-10.md`
   (a dated re-run section) and on #984 and #989.
2. The four in-transition norms whose 2026-09-01 Stopgaps lapsed on 2026-12-01 (LNG-5W8R: no
   Python-specific framework code, guides never implement a linter's rules, proportionality ratchets
   both ways; GOV-2R8K: every fact has one home) are renewed to 2027-03-01 with fresh reasons, and
   the proportionality norm's stale premise ("the yield query does not exist yet") is corrected.
   Alongside: the one live harm, `test-reference-verify` reading only Python so `verify-coverage`
   passes vacuously on a non-Python product, is pulled forward as its own piece of work now; and
   the GOV-2R8K requirements doc is restored from tag `archive/docs/one-home-per-fact` onto develop
   (executing the owner's 2026-09-22 decision that was never carried out). Lands in
   `.prawduct/artifacts/architecture.md` and `nonfunctional-requirements.md` § Direction (the
   Stopgap lines), on #164 and #342, and in the fix's own plan.

**2026-12-03 (asks: the recommendation visible).** "Let's take one more pass -- this looks great except your
recommendation is buried in a long paragraph. Can we get it formatted more clearly? Again, judgment not
templates. [...] How can we make the action, recommendation, and explanation more clear and easier for human eyes
to parse, without falling back to a templated action/recommendation/explanation boilerplate? It needs to both be
short visually clear and support more nuanced recommendations. Tough problem! But important". Read as: in a
`**Needs you:**` block the decision, the recommendation and its reasons must each be findable at a glance, by
layout rather than by labels, and the layout must hold a recommendation more nuanced than yes/no. Proposed the same day: each ask
a numbered item whose first line is the decision in bold, with the recommendation leading an indented
paragraph under it and the reason after it, collapsing to one line when the answer is obvious. The owner: "Looks
good, but let's lead with "recommend" because otherwise it looks like you're answering yourself and users will
be confused." Read as: that shape, with the recommendation's line opening on "Recommend" ("Recommend yes, but at
1 MB", "Recommend not yet"), so it reads as advice and not as the answer given. Landed in: the asks paragraph and
example of `plugin/methodology/session-hygiene.md`, the digest's closing section, `build-plan-question-framing.md`
Chunk 03.

**2026-12-03 (question framing, judgment not labels).** "Let's refine the framing a bit more. The [framed] as
product, say business or technical thing isn't great. Like saying "business" here can't add much value. We need
this to be more than rote, it needs to have value, and rely on judgment for how to frame the primary response and
what other frames to offer, and it needs to just use the frames, not label them." Their worked example of a better
ask: "Move the plugin copy your other repos run up to the new develop? My recommendation: yes, so you experience
the changes we've made in how consumers record and judges their tests, and how the assistant asks you things.
It's a quick step and easy to undo by moving it back. I'd update and push prawduct-live and new sessions in repos
that use it would get the changes." and "(I don't [think] there's even a business frame here, other that
dogfooding which is implicit)". Read as: the agent frames each question by judgment and uses the frames without
naming them; no labelling line and no rote offer of the other framings; another angle is brought in only where
it adds something to the decision, in plain words (in the example, a sentence saying concretely what the agent
will do); a frame with nothing to add is left out. Supersedes the "ALWAYS acknowledge the framing and offer the
user more business level or more technical level descriptions" of the 2026-12-02 "question framing" entry and
the one-line form confirmed by answer 5 of the 2026-12-02 "delegate's forks" entry; the per-domain read of
expertise, register matching and the skills' copies stand. Landed in: `plugin/docs/principles.md` "Framing a
question", the clause in the digest and the four skills, `build-plan-question-framing.md` Chunk 02.

**2026-12-03 (question framing, the skills' copies).** "Yes keep it" — answering whether the four skills that
question the owner (report-bug, doctor, onboard, backlog's migration scrub) carry the framing rule's one-sentence
clause beside their pointer, or only the pointer the 2026-12-02 answer (2) named. Read as: each keeps the clause
word for word with its pointer, because onboard runs before any digest is loaded and the backlog skill runs
forked, where the pointer cannot be followed; one test pins every copy. Extends answer (2) of the 2026-12-02
"delegate's forks" entry, which named pointers only. Landed in: `build-plan-question-framing.md`'s
"every fact has one home" disposition.

**2026-12-03 (question framing, where the read is kept, and its PR).** "Yes agreed on all", answering four
asks, two of which govern this branch: (1) a durable read of the owner's expertise is kept in the assistant's
memory of the person, never in a repo's files, with `user_expertise` only the starting guess; (2) open the
question-framing PR into `develop`. Read as: the one line the design marked *Inferred:* is now ruled, and the
marks come off. Asks (3) and (4) govern `feature/test-proportionality-wave2` and are recorded there. Landed in:
`plugin/docs/principles.md` "Framing a question" (its last sentence states it as the rule), `question-framing-design.md` "Where a durable read is kept", `build-plan-question-framing.md`, the change record.

**2026-12-03 (wave 2 departures and its PR).** "Yes agreed on all", answering four asks, two of which govern
this branch: (3) open the wave 2 PR into `develop`, after one more whole-suite record at its final commit; (4)
accept two departures from the ruled ledger design: the slow-test line names slow tests per changed test file,
not per changed test (L9), and a deleted branch's per-test result files fall to the 30-day window instead of
its newest being kept (L8). Read as: both amendment notes under L8 and L9 in `test-evidence-ledger-design.md`
stand as ruled, and the plan's "reported to the owner" on those two decisions becomes "accepted". Asks (1) and
(2) govern `feature/question-framing` and are recorded there. Landed in:
`build-plan-test-ledger.md` "Decisions made mid-build", the design's L8 and L9 notes.

**2026-12-02 (question framing, the delegate's forks).** Answering five asks on `question-framing-design.md`:
(1) "No, context is important. A simple "proceed: yes/no" doesn't need the same level of framing. I'm trying to
capture register matching where a question needs to be framed in terms that the user can undertand." (2) "Yes
agreed." (3) "Yes, acceptable, but it shouldn't be huge. Accept 21 tokens, try to save elsewhere." (4) "Yes keep
as starting pount, and make it more dynamic and learnign. If the user us constantly asking implicstions of a large
tcp window size, not a networking expert. If they are asking what size buttons to use, not a UI expert, etc." (5)
"Yes confirmed". Read as: (1) the rule is register matching — a question is framed in terms the owner can
understand, and the obligation scales with how much understanding the question needs; a bare proceed yes/no
needs none, so the design's enumerated carve-out is replaced by that criterion rather than kept as a list; (2)
the skills that question the owner from their own context (report-bug, doctor, onboard, backlog migration-scrub)
carry a pointer to the rule; (3) the +21-token digest raise is accepted, and should be offset by savings
elsewhere; (4) `user_expertise` in `project-state.yaml` stays as a starting point, and the read of the owner's
expertise is per domain and learned from what they ask: a person repeatedly asking what something in a domain
implies is not expert in that domain; (5) the rest of the design stands. Supersedes the cosmetic reading of
"ALWAYS" in the 2026-12-02 "question framing" entry below. Landed in: `feature/question-framing`.

**2026-12-02 (delegate model, one-time).** "Yes this is a one time ask specifically for fable; the repo
guidance stands for subagents being opus or sonnet" — clarifying the question-framing entry below: its Fable
subagent is a one-time exception for that dispatch. `delegation.md`'s rule that delegates run on Opus- or
Sonnet-class models stands, unchanged, for every other dispatch. Landed in: this entry only.

**2026-12-02 (question framing).** "Please launch a subagent to investigate and update prawduct so questions
can be posed to users as product questions, business questions, or technical questions. Prawduct should take
best guess at the user's expertise and frame accordingly, but ALWAYS acknowledge the framing and offer the user
more business level or more technical level descriptions. Use a fable/medium subagent to figure out how to make
this work within the prawduct context". Read as: a requirement on how prawduct poses questions to owners (three
framings, a best guess at expertise, the framing always named with an offer of the other levels), with its
placement in prawduct left to a delegate's proposal, which the owner ratifies at integration. The model and
effort are the owner's choice, overriding `delegation.md`'s Opus- or Sonnet-class default. Landed in: the
delegate's branch `feature/question-framing` (requirements marked proposed until ratified).

**2026-12-02 (test proportionality, wave 2 ledger design).** "Agreed on all. I think we need to figure out a
principled decision between client declaration and passive detection, not today" — answering three asks on
`.prawduct/artifacts/test-evidence-ledger-design.md`: (1) F1, per-command path scope, is deferred to wave 3
(#1290); (2) F2: verify-resolutions passes on a green narrow run on the current tree that includes the
failures it was fixing and every test file the fix changed, with the whole suite owed once at the PR (L6);
(3) L1–L5 and L7–L9 stand as written, including the 30-day sidecar window and the Critic's slow-test line.
L6's and L9's "Inferred" marks are now the owner's ruling. Added by the owner: when prawduct should rely on
what a repo declares versus what it detects passively is a question for its own principled decision, not
settled here; filed to the backlog. Landed in: the design's status and section 5.

**2026-12-02 (consumer-repo names in public prawduct artifacts).** "Yeah leave as is, none are secret" —
answering whether to generalise the consumer-repo names and test-regime descriptions in
`.prawduct/artifacts/test-proportionality-requirements.md` (public repo). They stay as written; the
owner's repo names are not secret.

**2026-12-02 (test proportionality, wave 1).** "yes to your recommendations, and update prawduct-live and its
version" — answering two asks: (1) R4 stands as built: a session runs no suite at start; a narrow run that
fails is rerun on the merge-base to learn whether it predates the work (the plan's "Inferred" mark on R4 is
now the owner's ruling); (2) push `feature/test-proportionality` and open its PR into `develop`. Added by
the owner: advance `prawduct-live` to it and move its version. Read as: merge the PR (prawduct-live follows
`develop`), with develop's dev version moving to `3.11.1-dev.1`: every repo's plugin cache keys on the
version, and the conservative-versioning norm (`operational-spec.md`) keeps a dev version at the next
patch unless the owner records a minor. A first reading of `3.12.0-dev` was the agent's, not the owner's,
and was withdrawn before merge.

**2026-12-02 (test proportionality).** The owner's complaint, verbatim: "pretty much all projects I built
with prawduct spend far too much time testing -- running huge test suites after small changes, setting up
staged test regimed for unit, module, integration, and pre-release, whre there's tons of overlap so the same
tests get run four times in a row, not using testament's caching capabiltiies, etc. [...] Today the critic
often suggests new tests, but it never suggests removing duplicative tests, deferring a test to a later
testing stage, combining similar tests, etc. How can we fix this once and for all, for all prawduct
consumers, for existing repos and for new ones?" Named examples: "../discodon is a good example of this
problem, but so is ../testament and even prawduct itself". Answering three asks:
1. Critic blocking on test cost — "Yes, that's a good balance": a duplicate, wrong-level or wrong-stage test,
   or a new suite-wide cost, is a WARNING at the boundary review (remedy: delete, merge or defer) and an
   observation inside a chunk review.
2. Declared, non-overlapping stages — "Yes, but we should not require a ladder. Small projects don't work
   that way. Detecting when a ladder is appropriate should be our job, but not enforcing it. If a 500k LOC
   project has 50k tests and no ladder, that's a flag we should fix. If the owner says they want it that
   way, so be it. If there is a latter, that no-overlap is good." Reading: the framework ships the stage
   mechanism and a detector that flags a large suite with no ladder; the owner's "keep it as it is" ends
   the flag; where stages are declared, overlap between them is a defect.
3. Rerun economics (#1096 ledger composition, #1278 per-command records) — "Yes we should do that as part of
   this work".
Landed in: `.prawduct/artifacts/test-proportionality-requirements.md` and the program's backlog items.

**2026-12-02.** "yes PR and merge, get to prawduct-live" — PR `fix/1285-suite-cache-verdict` into
`develop`, merge it, and advance `prawduct-live` to the merge.

**2026-12-02.** Relayed by the testament session at the owner's request, and filed by the owner as
brookstalley/prawduct#1285 (`source: owner`): testament keeps its **suite-level** cache-verdict shape
(`cache.judged`, `uncacheable` as `ID KIND SITE SCOPE`, `cache.unjudged`, `%XX`-encoded tokens, all in
each `<testsuite>`'s `<properties>`, because xunit2 forbids `<properties>` in a `<testcase>`), and
prawduct's report contract and reader move to it. Not the owner's words to this session; the issue is
the record. Lands in `.prawduct/artifacts/build-plan-suite-cache-verdict.md`.

**2026-12-02.** "yes to all" — answering two asks on wave B: PR `feature/test-caching-wave-b` into
`develop`, merge it, and advance `prawduct-live`; and accept R11's descope (a cause both the static
detector and the runner report appears as two findings, because the two name a site differently and
matching them would need a language parser). Lands in `.prawduct/artifacts/build-plan-test-caching-wave-b.md`
(the R11 [DECISION] is now the owner's).

**2026-12-02.** "yes to all recommendations" — answering three asks on wave B: the build plan
(`.prawduct/artifacts/build-plan-test-caching-wave-b.md`) is approved and Chunk 01 starts now; until
brookstalley/testament#1174 lands, Chunks 02 and 03 are built against fixture reports and the
stdout-capture stopgap is not built; R15's first measurement is prawduct itself and one Python product
already on the pool, each after the janitor's sweep brings it to zero undeclared causes.

**2026-12-02.** "yes to all" — answering two asks on #1277: PR `fix/1277-narrow-verify` into `develop`, merge
it, and advance `prawduct-live`; and accept the design change from the triage comment — the builder runs the
fixed tests with their own runner and `test-evidence record --narrow --from-junit <report>` ingests the report,
rather than the recorder running a selection, because saved failing ids carry no suite. Lands in
`.prawduct/artifacts/build-plan-narrow-verify.md` (its "Inferred" mark on that decision is now the owner's).

**2026-12-02.** "yes to all recommendations" — answering four asks: advance `prawduct-live` to the new
`develop`; merge PR #1280 (`fix/scope-temp-cacheable`); build #1277's fix as proposed in its triage comment
(https://github.com/brookstalley/prawduct/issues/1277#issuecomment-7351135061) before wave B; and start
wave B after #1277. #1280 merged at d984625c, `prawduct-live` advanced to it, #1277 lands in
`.prawduct/artifacts/build-plan-narrow-verify.md`.

**2026-12-02.** "yes PR and merge and confirm" — answering whether to open a PR for wave A
(`feature/test-caching` into `develop`) and whether to confirm R16 as narrowed (a testing-document
section offered only when the `Test caching` switch is turned on). Wave A is PR'd and merged; R16 is
confirmed, replacing the earlier "maybe" hedge. Lands in
`documentation/issues/1244-1276-test-caching-requirements.md` (R16).

**2026-12-02.** On #1244, as an issue comment
(https://github.com/brookstalley/prawduct/issues/1244#issuecomment-7347502336): "a cause this check
finds that the diff introduced and nobody declared **blocks at the merge boundary**, and is an
observation at mid-build reviews. Tolerance is zero, with no baseline or ratchet." The same comment
says to read each test's own `cache` note rather than testament's capped `report.cache.top`. Lands in
`documentation/issues/1244-1276-test-caching-requirements.md` (R8, R9).

**2026-12-02.** "yes to all recommendations. For 4, maybe also a default for the testing.md strategy
document?" — answering five questions:
1. The architecture norm "a language with no populated rules is reported as *unchecked*, never
   silently passed" is amended: such a language is never claimed as passed (the review record answers
   no count for it, and the janitor's `determinism-scan` lists its files), but a review does not
   repeat it as an unchecked line. Landed in `.prawduct/artifacts/architecture.md` § Direction, then
   wave A's Chunk 02.
2. Per-test uncacheable causes reach the recorder as an optional per-testcase property in the JUnit
   report, which testament is asked to write (filed on testament's tracker). Capturing
   `testament run --json` stdout is only a stopgap, if that does not land soon.
3. When the merge check has no cache data (no run, or a run that fell back to the local machine),
   it is an observation saying the check did not run, never a pass and never a blocker; the PR body
   says so.
4. The authoring reminder is one session-briefing line shown only when the `Test caching` switch is
   on, and nothing is added to the session digest. *Hedged ("maybe"):* also a default for a product's
   testing strategy document (the `docs/testing.md` that several products keep), carrying the
   cacheable-tests step when the switch is on.
5. `fix/scope-temp-cacheable` gets a PR into `develop`.
Items 2-4 land in `documentation/issues/1244-1276-test-caching-requirements.md`.

**2026-12-02.** "Yes to all. Let's also make janitor more discoverable when a project uses testament
and gets those advisories" — answering four recommendations on bringing test caching to products
without adding noise or work for projects that don't use testament or don't care about caching:
1. #1244 (the boundary's measured check) and #1276 (the authoring-time cacheable-tests step) are
   built as one piece of work behind one `project-preferences.md` setting, off by default. It is
   turned on only once the project's suites have no undeclared uncacheable causes, so onboard and
   doctor never turn it on with causes outstanding (this departs from #1276's "onboard turns it on
   where `.testament.toml` exists"). Because an opted-in project starts at zero, every undeclared
   cause at review time is one the work introduced: the check needs no base cause list, and #1096
   is no longer its gate. This replaces item 1 of the 2026-11-24 #1243 entry below ("gated on
   #1096's ledger"). The severity is the owner's ruling on #1244 of the same day: blocking at the
   merge boundary, an observation at mid-build reviews.
2. The determinism detector stops reporting "unchecked" for test files in languages it has no
   rules for.
3. The test-efficiency brief (posted on #1244) ships as a template the janitor offers only where
   testament is in use, not as a new skill.
4. The leftover agent worktrees are removed, and `claude/youthful-galileo-cecmrn` is deleted once
   its #1244 requirements draft is rewritten on `develop`.
Plus: the janitor is made discoverable from the testament advisories.
Lands in the requirements for this work, `documentation/issues/1244-1276-test-caching-requirements.md`.

**2026-11-24.** "Yes, and get to prawduct-live as well" — answering whether to open a PR for
`feature/test-determinism` (#1243). The PR into `develop` is opened through `/prawduct:pr` and merged,
and `../prawduct-live` is advanced to the new `origin/develop` (the dogfood track, as on 2026-11-22).

**2026-11-24.** "Any first-party import (Recommended)" — answering the boundary review's question on
#1243 (rev-20261124T234435Z-e6b3faf9, R-11). The ruling's "an autouse fixture … that imports
everything" reads as: an autouse fixture in a `conftest.py` that imports any first-party module
blocks at the merge boundary. That is the same cost as a root conftest's single module-level import,
and "everything" cannot be checked statically for a fixture. The rule is restricted to `conftest.py`,
because an autouse fixture in a test module reaches only that module. Landed in
`plugin/lib/determinism_lint.py` and `plugin/docs/test-determinism.md`.

**2026-11-24.** "Janitor only (Recommended)" — answering where the scan of a product's existing
test-determinism sites lives. `/prawduct:janitor`'s Test Fitness theme runs
`prawduct-hook determinism-scan`, and doctor and onboard do not, per `docs/doctor-vs-janitor.md`'s
placement rule (the product's own test craft is the janitor's). This replaces the "onboard/doctor"
part of the earlier 2026-11-24 #1243 entry below, item 3. Landed in
`.prawduct/artifacts/build-plan-test-determinism.md` (Decisions made mid-build).

**2026-11-24.** "Remember that prawduct does not require testament, but I think these are all
best practices anyway right?" — a constraint on #1243 and its follow-up #1244. No part of the test
determinism work may depend on testament. The patterns are defined tool-agnostically
(`plugin/docs/test-determinism.md`), the detector reads only source and git
(`plugin/lib/determinism_lint.py`), and #1244's measured check runs only when the project's runner
reports per-test causes, doing nothing otherwise. Agreed in reply: each pattern is general
practice. The clock, randomness, in-tree-state and write patterns cost correctness on any runner.
The import-scope patterns cost collection time and isolation on any runner, and reuse on any
incremental runner (pytest-testmon, Bazel/Pants, Jest's changed-files mode, testament).

**2026-11-24.** "Agreed on all counts" (said in the testament session and relayed here by it), then
"Agreed to all recommendations" here — the design of #1243 (test determinism and dependency-scope
patterns P1–P8):
1. The measured check (test-evidence keeps the runner's per-test determinism causes so the Critic
   can flag a cause site a diff introduced) is a follow-up, gated on #1096's ledger.
2. A newly introduced P1 (a root conftest's module-level import of the app or its core modules) or
   P2 (an autouse fixture or package `__init__` that imports everything) is BLOCKING at the
   merge-boundary review.
3. That verdict comes from a mechanical base-vs-head detector, not the reviewer's reading, and is
   waivable with `prawduct:allow prawduct/test-scope -- reason`; the detector also feeds
   onboard/doctor and the janitor sweep.
4. P1–P8 and their remedies live in one doc, `plugin/docs/test-determinism.md`, which
   `building.md` points to in one sentence and the discipline table registers as a row.
5. The issue's "measured improvement on two products" acceptance item moves to the follow-up as
   its success measure, since a merge cannot verify it.
These land in #1243's build plan and the follow-up backlog item.

**2026-11-22.** "1. yes keep running 2. yes agred 3. yes please do fix" — answering three asks
from the post-v3.9.0 orientation:
1. The #1130 paired experiment runs to its stop condition (four weeks, about 2026-12-10), even
   though the 60-boundary-pair sample is already met (104). Before the final blind check,
   #1170 (consolidation duplicates inflate Critic-only counts) is fixed and native-review token
   cost is measured (`compare.py --transcripts`). No fourth interim check. Lands on #1130.
2. The next build is #1141 + #1198 (shared design `documentation/issues/1141-1198-design.md`),
   then #1207.
3. The delegation brief's verification ceiling names the whole-tree guard class, as the
   scratch-subdirectory item does for scratch. Lands in `plugin/methodology/delegation.md`.

**2026-11-22.** "yes update prawduct live" — `../prawduct-live` is advanced to `origin/develop` after
the v3.9.0 release (the dogfood track, `documentation/release-process.md` § Dogfooding the develop
track), so this machine's sessions run the released plugin plus the 3.9.1-dev reopen.

**2026-11-22.** "1. agree confirm 2. yes agreed" — answering the two open asks on the #1141/#1198
design:
1. The plan-order rule binds only chunks proposed because the diff touched their paths. `--chunks`,
   a scoped `(Chunk N)` commit subject and span credit still certify out of order, so data-model D1
   and its #1199 departure stand unamended. Lands in `documentation/issues/1141-1198-design.md`.
2. The `chunk`-mode refusal (a proposal still naming two chunks) exits 8, a new code. Lands in
   `documentation/issues/1141-1198-design.md`.

**2026-11-22.** "1. yes 3.9.0 2. agreed 3. agred 4. agreed" — answering four asks together (asks 5
and 6, on the #1141/#1198 design, were not answered and stay open):
1. The release is v3.9.0, a minor, replacing the v3.8.2 named in the ruling below: it ships
   `release-fragments-only` and `retire-chunk-status-shims`, which break what consumers run. Lands in
   `.prawduct/artifacts/release-plan-v3.9.0.md` (Version).
2. No rework item for the alignment pass yet, despite the asked-first fall in the #981 re-run (14.5% →
   3.2%): hand-read corrections also fell, and the counts wait on #1211.
3. #1207 Q2: budget-sweep ACCEPTs (`auto_accept`) travel to other clones like any other ACCEPT. Lands
   in `documentation/issues/1207-design.md`.
4. #1207: dispositions on already-merged branches are not swept; the backfill covers in-flight
   branches through `reconcile`. Lands in `documentation/issues/1207-design.md`.

**2026-11-22.** "yes to all" — answering six asks together:
1. Cut v3.8.2 now: write the release plan classifying the 55 release-pending scopes and the
   headline. Lands in `.prawduct/artifacts/release-plan-v3.8.2.md` and `.prawduct/release-headline.md`.
2. #981 is run now rather than renewed or lapsed. Lands in
   `.prawduct/artifacts/requirements-alignment-discovery.md` § Yield re-run 2026-11.
3. #1198 Q1: shipping one plan in two PRs is a supported shape. `planning.md` says so, and keeps the
   advice to split a plan known in advance to ship in waves.
4. #1198 Q2–Q3: the plan-order rule (option (b): no chunk is certified while an earlier chunk is open),
   and #1141 and #1198 stay two backlog items with one shared design document.
5. #1207: disposition facts (accept, file, fixed) travel between clones like resolutions, and
   dispositions recorded before the change are sent too (Q1 backfill: send them).
6. #855 is reworked as an advisory, not a blocking Stop gate, to fit the 2026-09-19 tax ruling.

**2026-11-18.** "yes let's run now, 12-10 is too long to wait. yes to triage"
In reply to two asks: (1) whether to blind-verify the Critic-vs-native comparison now, at 68 paired
reviews (54 boundary pairs), or wait for #1130's stop at about 2026-12-10. It settles: verify now.
This reverses the agent's recommendation to wait, and does not move the stop condition. (2) whether
to triage the one untriaged downstream bug report now. Yes. The result lands as a comment on #1130,
and the triage on the backlog.

**2026-11-14.** "Yes to both of your recommendations."
In reply to two asks after `feature/ci-testament` merged (PR #1172). It settles: (1) the norm row
in `project-preferences.md` that the testament key is held by a CI job that runs no test and
reaches no fork's code, which the agent originated on 2026-11-11, is confirmed by the owner;
(2) CI does not pass `--fresh --no-cache` for now, and it is revisited if a cached pass ever hides
a real failure. Landed in that row's provenance and in `build-plan-ci-testament.md` Chunk 03.

**2026-11-14.** "Step one, but we also do need to move CI onto Testament so that we will take some work to update I suppose"
In reply to the advice after the interim comparison: ship `feature/native-review-inner` first, then
revive `feature/ci-testament` instead of parking it. Landed as PR #1171 and this branch's sync onto
develop.

**2026-11-14.** "Yes, let's do it"
In reply to running the blind verification of the Critic-vs-native comparison at 12 paired reviews.
It overrides the 2026-11-13 ruling's wait for about twenty. The interim result is posted on #1130 as
a baseline, not a decision.

**2026-11-13.** "1. yes file and build, and let's wait on 2"
In reply to two asks after the early Critic-vs-native comparison. It settles: file three follow-ups
to #1130 (#1164, a severity breakdown in `compare.py`; #1166, pairing a sample of `chunk` and
`verify-resolutions` reviews; #1165, the native review's re-raise rate) and build them. #1166
replaces #1130's scope-out of `chunk` and `verify-resolutions` reviews for the pairing; the
2026-11-10 ruling ("BOTH each time") still governs the boundary review. The blind verification of
the comparison waits for more paired reviews (about twenty). Landed in
`.prawduct/artifacts/build-plan-native-review-inner.md` Goals.

**2026-11-12.** "and then 1161"
Sent as #1130's PR was being opened: once that merge and the `../prawduct-live` advance are done,
build #1161 (harden the native text parse before the first monthly comparison). Landed on
`fix/native-review-parse`.

**2026-11-12.** "1. yes PR and mege and push to prawduct-live"
In reply to two asks at the end of #1130's build: open the PR and merge `feature/native-review-paired`
to develop, then advance `../prawduct-live` to it — which turns the paired native review on in every
repo that runs the development build. Landed as the merge and the live checkout's advance; #1130
stays open until its stop condition.

**2026-11-12.** "yes to high, and yes to changes, and yes build"
In reply to three asks on #1130's plan. It settles: every paired native review runs at `high`;
each native run is recorded as a per-clone ledger event rather than an evidence-store fact, and its
text is kept in `.prawduct/.native-reviews/` rather than beside the partials (both departures from
#1130's wording); and the build proceeds. Landed in
`.prawduct/artifacts/build-plan-native-review-paired.md` Goals.

**2026-11-11.** "let's get ci using testament", with a client key for the pool supplied as
"(github secret)" and the coordinator's address as "(variable I think, not secret)". The previous
session's handoff quotes the owner on the same question: "We should be. I can get a key if
needed". Landed in `.prawduct/artifacts/build-plan-ci-testament.md` (Goals), which marks as
inferred everything these words do not settle: that an unreachable pool falls back to the job
rather than failing it, that a refused key fails the job, and that a third setting (the console's
address) is needed beside the two supplied.

**2026-11-11.** "yes please do PR and merge and advance, anc close 669"
In reply to three numbered decisions at the hand-over of #1129. It settles two: the branch
`feature/pr-reviewer-fold` is opened as a PR to `develop`, merged, #1129 closed, and
`../prawduct-live` advanced to the result; and #669 is closed as overtaken, the backlog walk it
set out to repair and the `affecting` query that served it both being gone. It says nothing on the
third, the list of PR-review judgment checks that were dropped rather than moved to the Critic;
that list stays marked as inferred in `build-plan-pr-reviewer-fold.md`. Landed in that plan, on
#669 and on #1143 (the item-level `affected` field has no reader left).

**2026-11-11.** "yes to recs"
In reply to one decision put to the owner after #1129's boundary review, with two options and a
recommendation. The review found that removing `learnings-files --for-diff` (ruled 2026-11-10,
entry below) conflicts with the owner's ruling D-7 on #928, which names that flag as how a host
with no on-read rule loading gets its area learnings; the removal had been put to the owner as
having "no shipped reader" without #928 in view. The recommended option, now ruled: the flag stays
removed, and #928 and its requirements document record that D-7's named mechanism is gone and that
the adapter's design stage supplies the explicit read. The option not taken was restoring the flag
in #1129's branch. The same message recommended starting framework sessions with `claude
--plugin-dir <this checkout>/plugin`; that is advice about how sessions are started and lands
nowhere in the repo. Landed beneath D-7 in `documentation/issues/928-requirements.md`, on #928, and
in `build-plan-pr-reviewer-fold.md`.

**2026-11-11.** "yes to both of your recommendations"
In reply to two numbered questions put to the owner while #1129 was building, each with a
recommendation. It settles both as recommended. First: a small credential-shape check on a PR's
added lines stays at the PR gate, reusing the denylist the plugin already keeps for its own
output, as a bounded exception to `architecture.md` § Direction ("prawduct never re-implements
what a product's own tooling already does"); no debug-code check is built, that being a linter's
rule. Second: the retired commands (`pr-review-dispatch`, `pr-review-payload`, `ledger-append
--event review.pr`, `learnings-files --for-diff`, and the cache queries `affecting` and
`created-since`) are removed outright in this release rather than kept callable and inert until a
major, with the dispatcher naming each retired command and what replaced it; put to the owner with
its cost, that a session whose plugin loaded before the update cannot open a PR until it restarts.
Landed in `build-plan-pr-reviewer-fold.md` (Goals and `governed_by:`), in the Rulings of the
architecture norm, and in `api-contract.md` § Deprecation & Compatibility.

**2026-11-11.** "my one concern with 1129 is making sure it honors repo standards like PR templates -- or, if the boundary agent doesn't do that, SOMETHING does it"
Said while #1129 (the PR reviewer folded into the boundary Critic) was being planned. It sets a
constraint on that work: when `/prawduct:pr` opens a PR with no reviewer agent, the repo's own
standards for a PR, its PR template named first, are still honoured by some step of the flow.
Checked the same day: nothing in the plugin read a PR template before this, neither the reviewer's
protocol nor the step that drafts the description, so this is a requirement the fold adds, not one
it has to preserve. It brings the PR description into #1129, which the issue had scoped out.
Landed in `build-plan-pr-reviewer-fold.md` (Goals, and the chunk that adds the PR gate's checks).

**2026-11-11.** "1. Yes PR and merge to develop, update prawduct-live. I meant 1136 first, which I think you got. yes I think that session rule is good. Agree with your take on review-stats vs stats. ok as built for #4"
In reply to four numbered asks at the end of the #1136 build. It settles: #1136 is opened as a PR,
merged to `develop`, and `../prawduct-live` is advanced to the result; "1138 first" meant #1136
first (the entry below records the doubt, now closed); a session model not recognisably Haiku,
Sonnet or Opus, and a dispatcher that does not say what it runs on, get Opus-class reviewers; the
count of reviews above the ceiling lives in `review-stats` and `stats` is unchanged; a single-pass
boundary review is capped by the same hand-off, and dispatch-time instructions reach a handed-off
reviewer through the manifest. Landed in `build-plan-reviewer-model-cap.md`, whose four inferences
it confirms.

**2026-11-11.** "Hand off to Opus (Recommended)"
Chosen from three options put to the owner on how chunk and verify reviews, which run inside the
forked `/prawduct:critic` on the session's model, are capped on a session above Opus-class. The
option as put: the fork only routes, and dispatches one Opus-class reviewer instead of reviewing
inline; sessions at or below Opus-class are unchanged. The two not chosen were pinning the skill to
Opus on every session, and leaving the fork uncapped for now. Landed in
`build-plan-reviewer-model-cap.md` (#1136).

**2026-11-11.** "Sonnet for both (Recommended)"
Chosen from three options on what the forked `/prawduct:backlog` and `/prawduct:advisory` run on,
given that a skill can name only a fixed model. Both name Sonnet-class on every session. Put to
the owner with its cost: on an Opus-class session they drop a tier, backlog triage included.
Landed in `build-plan-reviewer-model-cap.md` (#1136).

**2026-11-11.** "yes let's do 1138 first, so we don't have a few runs in a different cnfig"
In reply to whether #1136 should land before `../prawduct-live` is advanced, where the session
had recommended advancing it first. The words name 1138, a PR that had already merged. Unconfirmed
which was meant. The session read it as "#1136 first" and built #1136 on that reading without
advancing the installed plugin. The installed checkout was then advanced to `fe0fee97` (`develop`
without #1136) at 08:35 on 2026-11-11 by someone other than that session, which fits the other
reading: yes, advance it first. Put back to the owner on 2026-11-11, who confirmed the first
reading (the entry above); who advanced the checkout that morning is not known.

**2026-11-10.** "yes please open and  merge PR's.  and also  yes to your recommendations"
In reply to six numbered decisions put to the owner at the end of the first build wave. It
settles: the one-line close keeps its existing labels; this file keeps the name
`.prawduct/owner-rulings.md`; the mid-build decisions list is dropped from the review and no
reader is built for it; `learnings-files --for-diff` and the backlog cache queries `affecting`
and `created-since` are removed with #1129; the next items run in the order #1136, #1129, #1130.
Landed in the build plans for `audit-guidance` and `critic-trim`, and on #1129.

**2026-11-10.** "Yes cap at opus. In fact we need to be very careful to not accidentally spam fable subagents anywhere, given the cost. Sometimes it makes sense, but most fable orchestrators should use opus and sonnet for most delegation"
Landed in `plugin/methodology/delegation.md` ("Always name the model at dispatch") for delegates,
and as #1136 for reviewers and forked skills, where it amends the norm "reviewers run on the
session model".

**2026-11-10.** "Yes clear-reason to stop blocking"
Landed in the Stop hook (`clear-reason` records a `stop-observed:` fact) and in
`nonfunctional-requirements.md` § Direction. Closes the decision #1044 asked for.

**2026-11-10.** "Yes every consumer that takes ../prawduct-live as its prawduct version"
On where the paired native-review run happens: every governed repo running the development build
of the plugin. Landed on #1130.

**2026-11-10.** "actually, maybe not A/B -- maybe BOTH each time for the develop repo at ../prawduct-live, and record all results and then compare"
Replaces the same day's "how about we A/B test it in our next develop version? Can we do 50/50 and
compare results (quality, performance) between current critic and native?". Landed on #1130 as a
paired run.

**2026-11-10.** "Cut to one line. And as long as we're touching this, another major pet peeve: when the agent wraps up and says "your turn: answer the avove questions" and the questions are like 500 lines above. This may need its own item and research but we need to get much sharper about what's needed from the user and surfacing it where the user will actually see it"
Landed in `plugin/methodology/session-hygiene.md` and the session digest's closing section (#1131),
with the research half on #1132.

**2026-11-10.** "yes fold PR reviewer in"
Reverses the 2026-07 decision to keep both reviewers. Landed on #1129.

**2026-11-10.** "Yes delete those"
On deleting the Critic's model-relayed checks and notes-as-findings. Landed in #1128.

**2026-11-10.** "Yes to delegation draft"
The draft is quoted in #1133 and opens `plugin/methodology/delegation.md`.

**2026-11-10.** "Yes to your recommendation"
On delegation telemetry: a monthly transcript script first, a hook-recorded fact only if two runs
show the numbers are used. Landed on #1134.

**2026-11-10.** "Yes adopt"
On the four requirements changes (see it first, a ruling is written before the reply, mark what
the agent originated, a third fix stops for a definition). Landed in #1135.

**2026-11-11.** "yes build the three part fix and triage the reports"
On whether a Critic review should catch a read that costs more than it returns (a lookup that
scans for want of an index, a fetch of whole records where a few values are used). The three
parts — an Access Paths section in the data-model template, one Goal 7 line in the Critic
protocol rated WARNING at most, and a corrected Performance row in the concerns registry — are
recorded in `.prawduct/changes/read-cost-review.md`. The two upstream reports were staged the
same day, on #1137 and #1141.

**2026-11-11.** "Yes to all of your recommendations"
On four recommendations made after an ad hoc test of the read-cost check: run more blind reviewer
replicates before merging, to see whether the new check draws attention from other defects; leave
a per-item query rated by the rule as written rather than warned on regardless of the store; open
the pull request for `feature/read-cost-review` once the replicates are in; and fix #1137 on its
own branch. The replicate result is recorded in `.prawduct/changes/read-cost-review.md`.

**2026-11-11.** "Yeah try the shorten approach. If that fails, perhaps a preamble somewhere that code may have multiple defects, don't assume the first round is the only one."
On the read-cost check after the blind test found the new protocol missing a blocking defect the
old one caught: shorten the Critic line and re-test on the same fixture first; if that does not
recover the catch, try a preamble telling the reviewer a file can hold more than one defect. The
outcome of each is recorded in `.prawduct/changes/read-cost-review.md`.

**2026-11-11.** "I like the pseudo defect check, but I wonder if we should actually set it up in a separate repo that pulls from either the develop branch or a dedicated test branch, with that repo having a realistic app, but with the seeded defects."
**2026-11-11.** "Yes agreed on all counts, including expense tracking domain"
On how review-protocol changes get tested for what they do to reviewer behaviour: a seeded-defect
check in a separate private repo holding a realistic expense-tracking app, run as a paired
comparison of two refs, with the answer key kept out of anything a reviewer or a protocol author
reads; a backlog item at requirements stage first, and requirements before any build. The same
reply approved one more batch of six runs on the existing fixture and a pull request for the
#1137 fix. The shape is carried by the backlog item filed the same day.

**2026-11-11.** "Yes to both opens, the database efficiency catches are more important than the missed finding"
On the read-cost check after a blind test showed it catching every planted read-cost mistake
while a defect the old protocol usually caught went unraised: the check ships, and the trade is
accepted. Pull requests are opened for both branches, `feature/read-cost-review` and the #1137
fix. Recorded in `.prawduct/changes/read-cost-review.md`.

**2026-11-11.** "yes merge then we'll clear and do requirements"
On pull requests #1146 (the #1137 fix) and #1148 (the read-cost check): both merge to `develop`.
The requirements for the seeded-defect check (#1147) are the next session's work.

**2026-11-11.** "Yes please for 937, 890, 961, 900, 1000, 682, and 1098 using subagents, opus or sonnet, each with appropriate effort level and following our delegation protocol"
On next priorities for consumer QOL and performance, the owner chose seven backlog items, built by
Opus- or Sonnet-class delegates under the delegation protocol, and set aside the seeded-defect test
repo until 3tears-evals is ready. The work is three plans: `build-plan-gate-clarity.md` (#937,
#1000, #1098, #682), `build-plan-review-round-cost.md` (#961, #900) and
`build-plan-bounded-cumulative.md` (#890).

**2026-11-11.** "1. yes, follow your recommendation 2. Yes 3. yes 4. Yes please."
Four answers to four questions asked together:
1. #890 Decision 2 is re-ruled. The bounded cumulative is built without the vanished-token sweep. The
   test-evidence relays grade the full merge-base → HEAD span, as record-lint already does under
   Decision 3, and Chunk 04 measures the real blocking loss against the design's falsifier. This
   replaces the 2026-09-22 "rated sweep" answer after Chunk 01 measured the sweep catching none of the
   nine stale-prose losses through a token the finding names, and the same-base loss at about 6%. The
   amended decision lands in `build-plan-bounded-cumulative.md` and the design's Decisions.
2. #1098: the Stop gate's relax-only third arm stands. That is the [DECISION] in
   `build-plan-gate-clarity.md`, with the four narrowings recorded there.
3. #682: `changes_unjudged` narrows to symbol-less Python files and deleted files. Non-Python paths
   move to `changes_out_of_remit`, and `changes_unchecked` stays as a deprecated alias until a major
   release. This is a bounded exception to api-contract's additive-first norm, on the #303 precedent:
   every reader ships with the plugin.
4. Pull requests are opened for `feature/gate-clarity` and `feature/review-round-cost`.

**2026-11-11.** "So the new dev version is improvef in most ways, but this is really hard for a human to parse: [a turn that listed its one ask, then closed `YOUR TURN · DO NOT CLEAR — … The one ask above is for you.`] ... if there ares asks for the user, it's confusing to say "don't clear, waiting on you, look above". Let's try to tune things so any actions required of the user are the last thing shown, and prominent."
The close changes order: the one status line comes first, and any asks follow it as the turn's last
block, under a fixed prominent header, so nothing points "above". The Stop hook's reading of the
close learns that trailing block. Lands in `methodology/session-hygiene.md`, the session digest and
`lib/standing_block.py` on `feature/asks-last`.

**2026-11-11.** "1. Yes 2. Yes" — answering (1) whether a turn interrupted by a Stop block repeats its
`**Needs you:**` block, so the asks stay last, and (2) whether to keep the `close-pointer` record of a
close whose reason points "above"/"below". Both were built on `feature/asks-last` as the coordinator's
inference from the ruling above; this confirms them. Lands in `STOP_BLOCK_ANSWER`,
`methodology/session-hygiene.md` and `lib/standing_block.py`.

**2026-11-11.** "3. Confirmed" — answering whether #890's falsifier may be restated against the same-base
old-only blocking rate (about 7 in 114 on the 2026-11-11 dated reading, re-derived by
`tools/measure-repeat-cumulative-yield.py`) instead of the design's all-rows ~1%. Lands in
`build-plan-bounded-cumulative.md` § Goals (Falsifier) and the design's "Falsifies the lever".

**2026-11-11.** "4. Yes PR and merge both and update prawduct-live"
`feature/bounded-cumulative` and `feature/asks-last` are opened as PRs into `develop` and merged, and the
`prawduct-live` worktree (the lumens profile's plugin source) is advanced to the merged `develop`.

**2026-11-12.** "yes to all of your recommendations" — answering four asks together:
1. PR #1151 (`feature/gate-clarity`) syncs with `develop` and merges first, then #1152
   (`feature/review-round-cost`) syncs with the result and merges. `../prawduct-live` is advanced once,
   after both.
2. Where #1152's protocol text no longer fits the reviewer payload ceilings that #890 set, its wording
   is trimmed rather than the ceilings raised; a trim that would lose meaning comes back to the owner.
3. PR #1118 (Codex Phase 1 spike) stays out of this batch.
4. The merged local branch `worktree-agent-a76c0614686964c8c` is removed (done by `git-tidy --apply`).

**2026-11-12.** "1. Yes" — answering whether, when `feature/review-round-cost` (#1152) syncs with `develop`, the
reviewer payload ceilings may rise to the merged readings rather than #1152's partial-validation and refusal-remedy
wording being cut to fit `develop`'s ceilings. They rise: each merged reading is `develop`'s plus the raises #1152
already declared and had reviewed (within one token of rounding), and the merge adds no new text. This narrows the
same day's ruling that a trim, not a raise, pays for fitting #1152 under the ceilings — that ask assumed the ceilings
were fixed limits, when each is one over its last reading. Lands in `tests/test_reviewer_payload_budget.py` and
`tests/test_v5_methodology.py`.

**2026-11-18.** "yes to to all of your recommendations" — answering three triage asks together:
1. #1187 (git-tidy reap with submodules), #1189 (testament probe wrapper scripts) and #1192 (gitignore
   probe evidence changed without a PROBE_VERSION bump) are fixed together on one branch off `develop`;
   #1188 (strict decoding in the shared git runner) follows on its own branch.
2. #1190: the SAFE TO CLEAR / DO NOT CLEAR label keys on what a `/clear` would actually lose (output
   that lives only in the conversation), not on whether anything is in flight. This is conditional on
   first establishing whether `/clear` terminates background subagents in Claude Code. Lands in
   `methodology/session-hygiene.md` and the digest's closing-the-turn rule.
3. The twelve stale August `ready` items come back to the owner as a keep/drop list. #270 (opt-in
   output style) is dropped; #686 (retire three principles) and #641 (stale assertions after a
   mechanism is deleted) are decided separately, as design calls.

**2026-11-18.** "background agents do survive clear, but it can be confusing of the handoff notes don't
carry what they were working on and why ("Task 23 complete!" is not super useful)." This narrows the
same day's #1190 ruling. A clear stops no background agent, and its completion still arrives, but into
a session that has lost its context. So what makes an in-flight delegate `SAFE TO CLEAR` is forward
notes that carry what it was working on and why, beside where its result lands and what integration it
owes. Lands in `methodology/session-hygiene.md` (the clear verdict's delegate paragraph).

**2026-11-18.** "yes to all of your recommendations" — answering four asks together:
1. The #1187 departure from #1041 R2 is confirmed: git-tidy passes `--force` only to remove a worktree
   that holds submodules, and only after the submodule proof (each submodule clean, and nothing any of
   its refs reaches missing from its remote-tracking branches). Lands in
   `documentation/issues/1041-requirements.md` R2.
2. `fix/triage-batch-2026-11-18` goes to `develop` as a PR and is merged.
3. #323 (handoff net misses an appended file) and #598 (a new review does not retire the prior findings
   report) are dropped.
4. #686 (retire three principles) is scheduled after #1188. #641 (stale assertions after a mechanism is
   deleted) is closed, pointing at the `Retires:` check (`retired-claim-survives`).

**2026-11-18.** "Yes to your recs and merge and push" — answering two asks together:
1. The #1199 departure from the #1082 ruling is confirmed. A clean edge review's span also credits
   the first-parent commits on the merged-in side of a non-base merge in its interval, when the
   subject carries the plan's scope and the chunk. A base merge still carries nothing. Lands in
   `.prawduct/artifacts/data-model.md` D1 (the departure line) and `plan_status._Spans`.
2. PR #1206 (`integration/backlog-roi-2026-11-18` → `develop`, the backlog ROI batch) is merged.

**2026-11-19.** "Yes merge" — PR #1209 (`integration/backlog-roi-wave2-2026-11-18` → `develop`, backlog ROI wave 2) is merged.

**2026-11-23.** "Yes backlog, and yes pr and merge" — answering two asks:
1. "verify-resolutions facts record the id of the review they verify" is filed as a backlog item, separate from `fix/stop-final-nudge`.
2. PR `fix/stop-final-nudge` → `develop` is created and merged once its gates pass, and `../prawduct-live` is advanced to the new `origin/develop`.

**2026-11-23.** "Yes it's fine to push" — the testament-cache-areas review notes (rev-20261123T164037Z-5f10b40c, rev-20261123T175253Z-0e03ed11) go to the public remote through `evidence sync`, even though they quote small internals of the private testament repo (a module and function name, one CLI line).

**2026-11-23.** "Yes please do. Also see why we got stop hook noise there" — PR `chore/testament-cache-areas` → `develop` (#1215, #1216) is created and merged once its gates pass. The Stop hook's output at that turn's close is investigated.

**2026-11-23.** "Yes agreed and update 1218 with these learnings" — on whether tests need a real wall clock:
1. `chore/testament-cache-areas` keeps the real-clock dates and `uncacheable` marks for tests that compare commits with a real-clock session stamp, as a stopgap. It makes those tests correct, though not cacheable.
2. #1218's clock item becomes "one test clock shared by git and production code": production time reads go through one seam, which tests set to the same instant as `GIT_*_DATE`. That change removes the stopgap's marks. Lands on #1218.

**2026-11-23.** "Yes pr and merge and push to prawduct-live" — PR `fix/dispositions-travel` → `develop` (#1207) is created and merged once its gates pass, and `../prawduct-live` is then advanced to the new `origin/develop` (the dogfood track, `documentation/release-process.md` § Dogfooding the develop track).

**2026-11-23.** "Yes to both git and areas, it will help understand where time is going. Subagents are fine for implementing" — answering whether to act on testament's two pieces of run advice:
1. The test suite's git subprocesses are made cacheable: an autouse fixture isolates git config and fixes git dates for the children tests spawn (testament advice `cache`, first site `gitstate.git_common_dir`).
2. The suite declares areas in `.testament.toml`, so runs report and time by area.
Both are filed as backlog items and built by delegates on their own branch off `develop`, separate from `fix/dispositions-travel`.

**2026-11-23.** "Yes to all of your recommendations" — answering four asks together:
1. The `chunk-plan-order` boundary `cumulative` is bought past the exhausted round budget with `--force`, as a
   one-off round. Six `chunk` reviews (Chunks 01 to 06) had spent the budget before Chunk 07 was reviewed. The
   refusal's census goes into the PR body.
2. R-9(a), left open in `archive/build-plan-review-loop-termination.md` ("chunk-mode reviews spend budget, so a
   6+-chunk plan exhausts on cadence alone"), is answered. The budget stops counting the first `chunk` review of
   each chunk and the first boundary review (`final`/`cumulative`) of a scope. It keeps 6 as the cap on every full
   round after those. The fix goes on its own branch off `develop`. Lands in `critic_consolidate._round_budget_verdict`,
   `plugin/docs/project-state-keys.md` (`review_round_budget`) and `plugin/skills/critic/review-cycle.md`.
   **2026-11-23, transcription corrected:** the ask the owner approved said "not counting the first review of
   each chunk or the first branch-wide review", with no mode. The entry above narrowed it to `chunk` reviews,
   and `fix/round-budget-cadence`'s boundary review (R-2 of rev-20261123T135555Z-05b709ab) found that a mid-plan
   `final` was then charged. The implementation follows the approved words: a chunk's first full review in any
   mode, and the first whole-plan review that names no new chunk.
   **2026-11-23, later:** the boundary half changed after that review's round 4
   (rev-20261123T142904Z-0bd6c78e). "The first branch-wide review" is the scope's first `cumulative`, the first
   review in the boundary stage, whatever it names. The no-new-chunk test gave the slot to a chunk's second
   `final` and denied it to a `cumulative-final` chunk's boundary review.
3. `develop`'s two unpushed commits (a04758d4, 792d8c06, the delegate-ceiling whole-tree guards) ship as a PR after
   `fix/chunk-plan-order`'s.
   **2026-11-23, later:** "That's fine one PR works." `fix/chunk-plan-order` was cut after those two commits
   landed on `develop`, so they are in its history and ship in its PR, which the body names. There is no separate
   PR. Raised by R-5 of rev-20261123T132423Z-278552aa.
4. The two inferred design calls in `build-plan-chunk-plan-order.md` Goals are confirmed as written: D8's exclusion
   rule as revised in Chunk 07 (only the code's own naming of a done chunk is questioned), and D3's refusal
   recorded as one `guard-refusal` fact through `evidence.append_guard_refusal` (the #596 one-sink ruling).

**2026-11-23.** "Merge when ready" — PR #1212 (`fix/chunk-plan-order` → `develop`) and the `fix/round-budget-cadence`
PR are each merged once their gates pass.

**2026-11-23.** "yes pr and merge, and yes to 1220 call. Yes file remaining, and yes report to testament" — answering four asks:
1. PRs `chore/testament-cache-blockers` (#1218) and `fix/verify-links-review-id` (#1220) → `develop` are created and merged once their gates pass, #1218 first; #1220 takes develop and re-runs its suite before its PR.
2. #1220's link rule is confirmed: an anchored verify-resolutions pass links to its recorded anchor alone. The accepted cost is that, in one worktree, a pass anchored to a `chunk` re-review of an already cumulative-reviewed tree does not credit that cumulative. Lands in `coverage_algebra.linked_reviews` and `critic_mode.review_chain`'s docstring.
3. #1218's remaining cacheability blockers are filed as one backlog item.
4. Testament's reading of an absolute `git log --since=<stamp>` / `HEAD@{@<epoch>}` as a clock read is reported to the testament repo.

**2026-11-23.** "Yes to all": the six decisions in `documentation/issues/1222-1223-design.md` are accepted as
recommended there:
1. A blocker-free fix tail may reach the integration branch before a review reads it, as a deferral to the
   release review only, and only together with the release check. No file-level coverage grant.
2. The NFR "Review rigor is stage-keyed … the boundary runs everything and is never skipped" is to be amended
   so the boundary may run per release batch for eligible work, as a per-repo opt-in.
3. Eligibility is derived (no risk surface touched, judgeable files at or under a bound, the plan
   short-plan-eligible), never declared. No `Review lane:` field.
4. The opt-in is one repo-level key, `boundary_review: per_pr | per_release`, defaulting to `per_pr`. This repo
   stays `per_pr`.
5. The release check is one `check-boundary-coverage` op, called by `check-releasability` and the PR skill's
   release guard. It ships advisory first, to count uncovered merges.
6. A free interval after a review whose only open findings are warnings is refused as needing no round:
   `pending_actionable` counts blocking findings only. This is its own small change.
The same message also answered the #987 ask; #987's re-run is not due until its `revisit: 2026-12-01`.

**2026-11-24.** "Yes agreed" — the "covered" definition wave 1 of #1223 shipped (`check-boundary-coverage`,
PR #1233) is accepted as written, and wave 2 (#1232) gates on it. A merge is covered at its PR when a
boundary-stage review read the branch from where it left the integration branch, and only
`verify-resolutions` passes (and free edges) composed what followed. The composition over all facts must also
read `covered`. This settles the three inferences in `build-plan-boundary-coverage-check.md` Goals:
1. The release unit is the pending fragment set. Each fragment is joined to the first-parent commit that added
   `.prawduct/changes/<scope>.md`, not to the merges since a tag.
2. A verify-resolutions pass is trusted to carry only fixes, so a verify-only tail after the boundary review
   keeps the merge covered. A tail containing a new chunk review does not.
3. A blocker-free boundary review counts as `batch-covered` when its base and head trees bracket the merge
   on the integration branch's first-parent line.
This also settles the correction to design doc §3 that was marked "pending the owner's ruling".

**2026-11-24.** "Yes, agreed. PR and merge." — the credential check's placeholder exemption set is accepted
as the plan states it (`build-plan-credential-placeholders.md` Goals), residual risk included. A url-embedded
password needs no waiver when it is three characters or fewer, equal to its user, a placeholder word, a
template or variable whose content is a single-case name, or a mask. A real secret of one of those forms
passes `check-pr-hygiene`; a mixed-case secret in a wrapper, or one holding an unencoded `@`, still refuses.
The same message asked for both of the session's branches (`fix/yaml-inline-comment`,
`fix/credential-placeholders`) to be opened as PRs and merged.

**2026-11-24.** "Yep, let's PR and merge. And let's take care of the static documents. I agree with your
interpretation about making it light rather than skipped." Answering the triage of #1239 (a branch of
static documents pays the full code path):
1. A repo-declared set of static-document paths gets a **lighter** review at the PR boundary (one
   independent reviewer, no paired native review), **not** the doc-only route that skips review. The
   review on the reporting branch found real defects in such content, and the standing ruling in
   `coverage_algebra.is_judgeable_path` is to make review cheap, not skippable.
2. `fix/report-bug-triage-sync` is to be opened as a PR and merged.
The #1239 work lands in that item's build plan.

**2026-11-24.** "Yes on both, pr, merge, and get to develop and ../prawduct-live" — answering the two
asks on PR #1241 (#1239, static content):
1. PR #1241 is merged.
2. The plan's reading of the 2026-11-24 "light rather than skipped" ruling is confirmed: the paired
   native review stays out of scope, because it runs only on development builds and so is no
   consumer cost (`.prawduct/artifacts/build-plan-static-content.md` Goals).
The same message asked for this checkout to return to `develop` and for `../prawduct-live` to be
advanced to `origin/develop` (the dogfood track, as on 2026-11-22).

**2026-11-24.** "Yes to your recommendations" — PR #1242 (`fix/live-review-writes`) is merged, this
checkout returns to `develop`, and `../prawduct-live` is advanced to the new `origin/develop`.

**2026-11-25.** "let's get 1246 and 1238 in this release, both are important" — answering the release
readiness report: #1246 (the install tripwire misses a disabled plugin) and #1238 (handoff notes survive
only one session boundary) are fixed before the next release is cut, not deferred to a later one. The
designs for each land in their build plans (`build-plan-tripwire-disabled.md`,
`build-plan-handoff-notes-persist.md`).

**2026-11-25.** "yes to all of your recommendations" — answering the three asks after #1238's PR and
#1246's review:
1. PR #1248 (#1238, handoff notes persist) is merged. The release-plan go-ahead given in the same
   message covers merging #1246's PR once its gates pass, since the release needs it.
2. The two #1238 decisions made on the owner's behalf are confirmed
   (`build-plan-handoff-notes-persist.md` Goals): an empty notes file does not end inherited notes,
   and inherited notes have no expiry, showing the count of boundaries carried instead.
3. The next release is **v3.10.0**, a minor, because test-determinism adds a boundary-blocking
   class a consumer's PR can meet. All release-pending scopes ship; the cut follows
   `.prawduct/runbooks/cut-and-publish-a-plugin-release.md`.

**2026-11-25.** "when done also be sure ../prawduct-live is on this release" — after the v3.10.0 cut,
`../prawduct-live` (the machine plugin every governed repo here runs) is moved onto the `v3.10.0`
tag, detached, rather than onto `develop`.

**2026-11-25.** "yes to all of your recommendations" — answering four asks on the #1247 cluster:
1. #1232 is built in two steps. Chunks 01-02 of `build-plan-boundary-review-per-release.md` first; then
   `prawduct-hook check-boundary-coverage --json` runs in `~/source/discodon` (the repo #1222/#1223's figures
   came from; the run writes only its tree-key memo there), and its per-merge counts decide go/no-go on
   Chunks 03-06.
2. The NFR amendment text in that plan's Goals (decision 1) is confirmed as written: recorded beneath the
   stage-keyed clause in `nonfunctional-requirements.md`, the clause keeping its ratified words. A
   `boundary_review: per_release` repo runs the boundary review for derived-eligible work once per release
   batch; it is moved, not skipped; a blocker-free fix tail may merge as a deferral to the release check,
   never as coverage.
3. That plan's decisions 2-5 as recommended: the release anchor is whichever sits nearer the base's tip of
   (A) the newest first-parent commit adding a `.prawduct/releases/` file and (B) the oldest first-parent
   commit containing the newest version tag reachable from the base; a single-parent base commit whose
   judgeable changes are all declared `release_version_files:` reads `release-bookkeeping`, counted covered;
   the eligibility bound is 10 judgeable files, a constant beside `SHORT_PLAN_MAX_CHUNKS`, not a key; the
   fix-tail deferral applies to any PR in a per_release repo whose tail meets `diagnose_fix_churn`'s
   conditions and touches no risk surface.
4. #1247's six decisions in `documentation/issues/1247-design.md` as recommended: a per-repo
   `chunk_review: per_chunk | per_plan` key, default `per_chunk`; `per_plan` keeps the risk-surface
   condition; under `per_plan` a chunk declaring `Critic mode:` is a keystone that alone owes its review;
   `per_release` eligibility stays fixed at three chunks independent of `chunk_review`; #1247's ask 3 gets no
   new mechanism (test-impact reuse is #1096/#1088; #367 stands). #1247 stays open at stage design (effort
   M, impact S), built after #1232's Chunk 04.

**2026-11-26.** "Yes to all recommendations" — answering four asks:
1. #1232 Chunks 03-06 of `build-plan-boundary-review-per-release.md` are built (go). The pay test ran read-only on
   `~/source/discodon`'s ledger and git history (2026-10-23 on: 67 releases, 281 PR merges into develop, 110
   `cumulative` rounds / 17.0 h, 154 `verify-resolutions` / 11.3 h; re-derive with
   `documentation/issues/1247-measure/measure.py` and `git for-each-ref refs/tags`), not by running the op there.
2. Decision 2's tag candidate (B) of that plan changes: the anchor's tag candidate is the oldest first-parent commit of
   the base containing the merge-base of the base and the newest version tag, so a release tagged on a merge commit the
   base never sees (discodon: `v2.22.0` on `main`) anchors on the develop commit it released. Where the tag is reachable
   from the base, the answer is unchanged. Candidate (A) and "the nearer to the tip wins" stand.
3. PR #1251 (`fix/ci-pr-dedupe` → `develop`) is merged.
4. #1250: a merge the PR gate passed by base-advance transfer counts as covered at the release, as its own class
   `pr-transferred`. This extends the 2026-11-24 "covered" definition, whose text stands: the transfer requires the
   branch's diff byte-identical to the reviewed span, a base advance touching none of its files, and a suite run that met
   the merged tree, and the release op reads the PR gate's recorded grant before re-deciding.

**2026-11-26, later.** "yes agreed with your recs, let's do it" — answering two asks:
1. A release batch review (`span: release`, #1232) is never charged to `review_round_budget` and takes no scope's
   boundary slot (`critic_consolidate._cadence_round_ids`). This widens the 2026-11-23 ruling's item 2, whose
   not-counted set was a chunk's first full review and a scope's first boundary review. Why: it is the release's own
   step, not a round on any scope; charging it would leave `--force` the only route past a held `per_release`
   release, and a re-run is owed only when new merges land (fixes clear through `verify-resolutions`). Recorded as
   M2 in `build-plan-boundary-review-per-release.md`; key doc `review_round_budget` updated.
2. PR #1252 (#1250, `fix/boundary-coverage-transfer` → `develop`) is merged, ahead of #1232's PR, so #1232's PR does
   not carry it.

**2026-11-26 (doctor/janitor).** "can you figure out why agents say they cant run doctor and/or janitor and need the
human to do it, and fix so agents can run both?" — an agent may invoke both skills, not only a human typing the
command. Janitor's `disable-model-invocation: true` (85753fda) is lifted by removing the grants that made it
necessary (an interpreter pre-approved for a model-invoked skill reaches every op an allow-list withholds), not by
exempting it; doctor runs the repairs it offers on the owner's yes instead of handing the command to the owner.
Owner judgments (norm ratification, which plans are done, delegation policy) stay the owner's.

**2026-11-26 (round-4 review asks).** "yes to your recommendations" — answering two asks:
1. #1232 R-4 (rev at f2512df9): a release entry whose changes are all back to the release span's starting content
   (merged, then fully reverted before the release) is credited covered under its own named class, not owed a
   review. Why: nothing of it ships, so nothing is left unread — the batch rule's own condition 2 reasoning (a file
   back at the interval's base content needs no reading), applied to the whole entry. Recorded beneath the
   2026-11-25 amendment ("the boundary review is moved, not skipped"), whose words stand: what is moved is the
   review of what ships. The alternative (dispatching an empty-subject release review) was declined as a full
   boundary review that reads nothing.
2. The critic-reviewer agent's `git -C * <verb> *` grants, which also admit `git -C <dir> -c alias.x='!cmd' x`, stay
   as a recorded reach exemption (later moot: the reach rails retired with "what was over-built" below; `_REACH_EXEMPT` in `tests/test_backlog_skill_metadata.py`, branch
   `fix/agent-runnable-doctor-janitor`): the agent is dispatched only by the Critic under a no-execution contract,
   and narrowing it means redesigning the `git -C <dir>` form its own tests require.

**2026-11-26 (design stance).** "trying to close an open set makes no sense. Don't do that. We have to assume good faith
by humans and competence by models." Defenses whose premise is a human acting in bad faith (bypassing a gate to hide
work, rewriting a version file into a command) or a model ignoring its instructions (self-invoking a skill to reach an
op it was not asked to run) are not built, and an enumerated list is never extended toward completeness of an open set
(every spelling a prefix grant can reach). `allowed-tools` exists to cut prompts for a competent model; it is not a
security boundary. What stays: guards against accidents and real failure modes (crashes, git errors, stale state),
and a confirmation before an irreversible, outward-facing act the person asked for.

**2026-11-26 (what was over-built).** "Yes to all recommendations" — applying the design-stance ruling above:
1. The grant-reach rails retire (the must-prompt probe set, its witnesses, exemption tables and controls, and the
   semantic irreversible-op rail of 85753fda). Kept: `test_every_instructed_command_is_granted` (a skill can run what
   it instructs) and one literal check that no skill grants `backlog import|merge|file-upstream` by name.
2. The grant narrowings that only added prompts are reverted: janitor's `python3 *`, `npm *`, `git *`; pr's `git *`;
   runbook's `find *`; onboard's `git -C` grants. Janitor stays model-invocable and doctor runs its repairs on the
   owner's yes.
3. #1232's merged-branch-blocker route retires (W2's entry trees in the batch rule, M12's owed blockers in the verify
   roll-call, f2512df9, R-2, native 2), as do the version-shape checks on declared version files (bare and json/toml).
   A release batch review settles its own findings only. This narrows the 2026-11-25 NFR amendment's "BLOCKING
   findings clear only through `verify-resolutions`, at either point": the PR point stands; the release no longer
   re-checks a merge the owner made over a blocker.
4. The Critic's review protocol gains a severity rule: a finding whose failure needs a human acting in bad faith or a
   model ignoring its instructions is an observation at most, never a warning. Its own change, off `develop`.

**2026-11-26 (test cacheability).** "yes to all" — answering three asks:
1. `plugin/docs/test-determinism.md` gains the patterns this repo's own cache work (#1226) proved and never shipped:
   tests that run the product's own CLI as a subprocess (run it in-process), tool children that read ambient state
   (one helper that isolates and dates them), production code reading the clock or randomness directly (one
   replaceable owner), and declaring a test uncacheable on purpose. The testament cacheability advisory names each
   cause's remedy pattern. One change off `develop`; no new mechanical detectors (the design-stance ruling).
2. This repo fixes its own two largest remaining blockers (evidence-id randomness; the subprocess hook runner) and
   measures the gain, as a separate change.
3. An issue on testament proposes a `testament guide cacheable` page, its exact text shown to the owner before it
   is posted.
   **2026-11-26, later:** "yes post" — filed as brookstalley/testament#1013.

**2026-11-26 (later).** "yes PR and merge" — PR #1255 (`fix/critic-good-faith-severity` → `develop`, the Critic's good-faith
severity cap) is merged.

**2026-11-26 (later).** "yes to all recs" — PR #1254 (`fix/agent-runnable-doctor-janitor` → `develop`, agents can run doctor
and janitor; grant-reach rails retired) is merged.

**2026-11-26 (afternoon).** "Yes to all recommendations", answering two asks on PR #1258 (#1232):
1. Merge PR #1258 (`feature/boundary-review-per-release` → `develop`).
2. Keep every inferred design call in the build plan (M10–M21), M15's second clause included. That clause
   relaxes the release gate: an entry whose read diff brought no judgeable file onto the base is `reverted`
   and covered without a review, because nothing of it ships. It is owner-confirmed now, no longer only the
   builder's call.

**2026-11-26 (late afternoon).** "Yep merge and keep all three and delete merged and dismiss oversized advisory":
1. Merge PR #1259 (`fix/fork-project-dir` → `develop`, #1253).
2. Keep its three named decisions: `--project-dir` goes after the subcommand; a subdirectory is refused rather
   than walked up to its toplevel; every `--project-dir` refusal exits 1, not 2.
3. Delete the merged local branches `git-tidy` lists, and dismiss the oversized-build-plan advisory: the plan is
   archived at the next release, which is when its size stops being paid.

**2026-11-26 (evening).** "Yes to your recommendations", answering two asks:
1. Finish the two unfinished branches (`docs/test-cacheability-patterns`, then `chore/testament-cache-dogfood`):
   sync develop, run the suite, run the cumulative Critic, open a PR for each. Then #1257, then #1261 and #1260.
2. Reap this repo's stale agent worktrees, keeping the one that held the dogfood branch until it lands.

**2026-11-26 (evening, later).** "Yes yes merge": PR #1264 (`docs/test-cacheability-patterns` → `develop`, the
three determinism patterns and the uncacheable-tests advisory) is merged.

**2026-11-26 (evening, later still).** "Yes to your recommendation": PR #1265 (`chore/testament-cache-dogfood` →
`develop`, one owner for id randomness and the hook's mock-git tests in-process) is merged.

**2026-11-26 (night).** "Yes pr merge and record", answering two asks on PR #1267 (#1257):
1. Merge PR #1267 (`fix/git-quotepath` → `develop`).
2. Keep the build plan's three design decisions, owner-confirmed now, no longer only the builder's call:
   git's quoting is decoded by one function in `lib/gitstate.py` rather than every read moving to `-z`;
   `gitstate.worktree_records` is left raw, because git prints worktree paths unquoted; and there is no
   single `gitstate` read function, because the lint holds every name read to the decoder.

**2026-11-29.** "yes to all recommendations", answering four asks after a fleet orientation:
1. Triage the upstream report #1266 (git-tidy advisory counts vs an empty dry run) now.
2. File the close-line clear-verdict observer's blind spot as a bug and fix it: it scores a `YOUR TURN · DO NOT
   CLEAR` close as a slip when a review or suite is running in the background, which the check cannot see. Fix it
   before #1044's keep/narrow/retire decision reads that data.
   **Withdrawn the same session, before any build: the ask's premise was the agent's error.** The check counts
   harness background work as at risk only while the forward notes are empty, by design, per the 2026-11-18
   ruling that background agents survive a clear. So the sampled closes it flagged contradict that ruling; the
   check is not blind. Nothing was filed or built. The question goes back to the owner reframed.
3. Reorder the queue: cut v3.11.0, then #1170 and the native-review token-cost measurement (before #1130's stop
   around 2026-12-10), then #1261 with #1268, then #1260. This replaces the 2026-11-26 evening order's #1261 → #1260.
4. The testament-cache causes (#1225): fix the top three later, after the items above; none declared expected.

**2026-11-29 (close line).** "Agreed with recommendation. If the handoff notes are sufficient to pick up the
background work when it lands, the agent should say so" — answering how to handle `YOUR TURN` / `COMPLETE` +
`DO NOT CLEAR` closes over background work the forward notes already carry (150 clear-verdict firings across
the fleet in four days, against the 2026-11-18 ruling): show the agent a one-line reminder when the check
fires, without blocking. When the notes are enough to pick the work up once it lands, the close says so and
reads `SAFE TO CLEAR`. Lands in the Stop hook's clear-verdict path and `methodology/session-hygiene.md`.

**2026-11-29 (close line, delivery).** "B sems risky if it goes stale" — on how the 2026-11-29 close-line ruling
reaches the agent. The prompt-time reminder (option B: a marker the Stop hook leaves, read by a new
UserPromptSubmit hook on the next prompt) is not built: carried state can outlive the close it describes.
Landed as option A, the subset of B that carries no state (inferred by the agent, then confirmed by the
owner the same day, below): the owner's sentence goes in the session digest's
closing rule and `methodology/session-hygiene.md`, and a firing clear-verdict check adds a one-line Stop
advisory, shown to the user (and in the block reason when another gate blocks). The fleet's clear-verdict rate after the release is the falsifier; a delivery channel is revisited only
if it does not drop.

**2026-11-29 (close line, merge).** "yes PR and merge, and update prawduct-live. yes confirmed on A" — answering
two asks: open `fix/clear-verdict-reminder` into `develop` as a PR and merge it, then advance prawduct-live to
the merged `develop`; and option A (the digest's persist clause plus a Stop advisory, no prompt-time hook) is
the owner's choice, no longer only the agent's inference.

**2026-11-29 (#1170).** "yes to all recommendations" — answering three asks on #1170's design
(`documentation/issues/1170-design.md`):
1. Q1: advisory grouping, not a lossless merge. Every finding keeps its own `fid` and its own resolution; the
   builder is told which ids are one defect (`next_action`, `same_defect_as`).
2. Q3: `stats.py` adds a `distinct` count beside the per-`fid` counts, which keep their meaning, so #1130's
   series stays readable.
3. D2: the recommendation route admits overlapping (not only identical) file sets, its bar set by replaying the
   recorded reviews to #166's standard (lowest bar at which every checked pair is a real duplicate). If no bar
   admits R-5 cleanly, the standard holds: the regression anchor is `[[R-1, R-6], [R-2, R-4]]` and R-5 is
   recorded as a known miss.
Lands in the design document and #1170's build.

**2026-11-29 (#1170, merge).** "yes PR and merge" — open `fix/1170-duplicate-groups` into `develop` and
merge it, then close #1170 and advance prawduct-live to the merged `develop`.

**2026-11-29 (#1225).** "yes let's fix all of them" — the twenty causes the `testament-cache` advisory listed (decide cause by cause: fix, not declare) are all fixed, except `tests/test_unloaded_tripwire.py:_run_hook`, whose subject is the shell command itself and is declared uncacheable in `.testament.toml`. Branch `fix/1225-testament-cache`; #1225 stays open (its items 4 and 5, and testament's next twenty causes).

**2026-11-29 (#1225, merge).** "yes PR and merge and keep 1225 open" — open `fix/1225-testament-cache` into `develop` and merge it; #1225 stays open (items 4 and 5, and testament's next twenty causes). The `evidence.commits_since` replacement of `git log --since` stands.

**2026-11-30.** "let's focus on 1272, 1261, and 1268" — asked where #1272 goes in the queue and whether the
testament-cache advisory's twenty stay under #1225: these three are the current work, ahead of the native-review
token-cost measurement that the 2026-11-29 order put first. Nothing was said on the twenty; they stay as they were.

**2026-11-30 (#1261, #1268).** "1 yes agree but can we give the agent info somewhere to make it less likely to need
the second dispatch? 2 yes" — answering two asks (numbered as first put; a PR ask for #1272 was added later and is
NOT answered by this):
1. #1261: a `final` or `cumulative` dispatch that leaves open chunks unnamed stops and asks for `--chunks`; the
   subject parser reads `(Chunk E2)`, `(Chunk 01, Chunk 02)` and `(Chunk 05, part 2)`; the archive stamp says no
   review names the chunks rather than that they are not done. Added by the owner: the agent is told beforehand,
   so the second dispatch is seldom needed. The 2026-10-27 ruling (#1082: no path credit) stands.
2. #1268: inference answers `cumulative` whenever every open chunk is built, the tree is clean and the last chunk is
   `cumulative-final`, also when the plan is not short or touches a risk surface. Changes the issue's acceptance.

**2026-12-01 (#1273, #1272, testament-cache).** "yes to all recommendations" — answering three asks:
1. #1273: the scope record carries the invocation's argv, so `test-evidence record --from-junit` can match a report to
   a declared `test_commands` entry and take it at its word as the run path does; not only a better refusal. The
   change lands in `docs/test-report-contract.md` and #1273's design.
2. #1272: open `fix/1272-change-record-scope` into `develop` as a pull request.
3. testament-cache: the twenty causes wait for a later session, starting with the first subprocess cause; nothing is
   declared expected. They stay under #1225.

**2026-12-01 (#1261, part form).** "1 agreed, no" — `(Chunk 05, part 2)` in a commit subject names no chunk,
amending item 1 of the 2026-11-30 ruling, which listed it among the forms the parser reads. A part says the chunk is
not finished, and crediting it would let a review of one part certify the whole chunk; the builder names the chunk
on the commit that completes it. The other forms that ruling lists stand as built.

**2026-12-01 (testament tier-2 cache).** "yes to both" — (1) fix now, on its own branch: the scope record's
temp file (`tests/conftest.py`'s `write_scope_record`) and the consumer example in
`plugin/docs/test-report-contract.md` take the ignored temp suffix (`.prawduct.tmp`), because a temp name git does not
ignore makes testament key no test in that pytest process (tier 2: 0 of ~2.69M prawduct results). (2) advance
`~/source/prawduct-live` to develop at 414d56ec.

**2026-12-03 (parallelize cheap-to-redo work).** "we're seeing an issue where agents over-serialize operations, so a
big test + critic round will take 30-60 minutes, and only then will the agent prepare release notes and do other
housekeeping. As a principle, we should encourage agents to parallelize whenever it's going to be efficient and the
cost of a failure/rework in one of the parallel threads is not that big of a deal." — a principle to land in
`plugin/docs/principles.md`; its placement (new numbered principle or an amendment) and the mechanism changes that
make it hold are proposed to the owner in the same session and recorded here when answered.

**2026-12-03 (parallelize cheap-to-redo work, answers).** "1. yes principle. While at it, scour for any that are
obsolete or can be combined. I think this principle is something like "maximize parallelism when cost is low" or
someting. 2. a and b, the risk is acceptable 3. Yes" — (1) a new numbered principle, working name "maximize
parallelism when cost is low", plus an audit of the roster for principles that are obsolete or can be combined
(proposed to the owner, not retired unilaterally). (2) Option (b): a review's tree-drift check no longer refuses
drift confined to non-judgeable paths — every non-code record, build plans included; the owner accepts the risk
that a builder edits an oracle (plan, spec) mid-review. Judgeable drift still needs `--tree-changed-by-builder`.
(3) Build it on a feature branch off develop.

**2026-12-03 (principles roster, #1306).** "1. Yes 2. Yes separate, that third rework one has been very valuable
3. Yes 4. Be careful. Lots of documentation is for future state. Docs need to be clear about the difference but we
can't ban planning. 5. Agreed" — answering five asks: (1) retire #17 Automatic Reflection into #18 Close the Learning
Loop; (2) keep #25 Third Rework Is a Deletion Signal and #26 Graceful Cession separate — #25 has been very valuable;
(3) retire #3 Living Documentation into #13 Coherent Artifacts; (4) #3's "describes what IS, not what SHOULD BE" is
not to become a ban on future-state documentation: the absorbing text says documentation may describe future state
(plans, specs, norms) and must make clear which is current and which is target; (5) the drift check keeps
`.claude/settings.json` and `.prawduct/project-state.yaml` behind `--tree-changed-by-builder` (parallelize-cheap-work).
Items 1, 3 and 4 land on their own branch for #1306.

**2026-12-03 (land both branches).** "When done pleas push everything to main" then "Hang on I meant develop, not
main" — when the work is done, land `feat/parallelize-cheap-work` and then `feat/principles-roster-1306` into
`develop` through `/prawduct:pr` (merge commits); nothing goes to `main`.

**2026-12-08 (#1327, external-tracker backlog).** "1. Yes this came from a product that already uses jira, so
right now we're creating mixed tickets. 2. Yes I love the external approach 3. yes triage and reply with a
comment" — (1) near-term work: a governed product already tracks its work in Jira, and the Issues backend is
producing tickets on both trackers. (2) The approach: first one owner decides the backlog backend
(`markdown | issues | external`) and every reader of `backlog_service_repo` routes through it; then a tracker-generic
`external` backend (tracker name, key pattern, owed transition) that switches the GitHub readers off, rather than a
Jira-named mode. Option B (agent-as-transport) is dropped; option C (a hook-side Jira backend) is a separate item,
designed only when a product needs the hooks to run without an agent. (3) Triage #1327 and reply on it.

**2026-12-08 (#1327, revised: one selector, the agent as transport, three waves).** "1. yes 2. for now,
B. all real users have MCP configured. 3. Yes approved" — answering three asks after the owner asked
whether two settings should jointly pick one of three backends, and whether the plan was the best way
to make an external tracker easy and native (labels, priorities, assignment, parent/child, epics vs
tasks). (1) `backlog_backend` is the one setting that picks the backend (`markdown | issues |
external`, later `jira`); `backlog_service_repo` is the Issues backend's repo, not a selector, and
`backlog_service_repo: external` is not adopted. With `backlog_backend` unset, the backend is inferred
from today's keys exactly as now. (2) Transport for now is the agent's MCP connector: prawduct's code
owns the meaning and the per-product mapping onto the tracker's native fields and renders each call;
the agent carries it through the connector. This revises the earlier ruling's "option B dropped": the
encode-in-code half of B is adopted; a record/digest step presented as verification is not. A
credential path (acli or token) for the hook side is not pursued now. (3) Three waves, one plan each:
wave 1 is the selector plus the generic `external` mode (stops the mixed tickets); wave 2 is a `jira`
backend with a declared mapping, rendered for the connector (#1328, moved to research); wave 3, the
hook-side readers restored, waits on a credential path, which (2) defers.

**2026-12-08 (#1327 wave 1, inferred choices confirmed; PR approved).** "yes to all
recommendations" — answering two asks at the end of the build. (1) Open the PR to `develop`.
(2) The plan's inferred choices stand as built: the external backend is configured by two flat
keys (`backlog_external_tracker`, `backlog_external_item_url`); wave 1 has no status map, so the
agent picks the tracker's done transition at merge; under `external` the backlog adapter refuses
every op but `file-upstream`, reads of the old GitHub cache included. The owner also had before
them, as a decision already made, that an unknown `backlog_backend` value reads as `external` and
raises `backlog-backend-declaration` at `warn`, replacing #197 TM1's "the migration nudge keeps
firing for a typo" with "a typo is never silent"; and that wave 2 (#1328) adds Jira as settings
under `external`, not a fourth selector answer.

**2026-12-08 (#1328 wave 2, research: no per-repo design, say what we need).** "for 1 we can't
require that -- there will be many. it uses MCP so we should focus on telling what we need, not
designing for one repo. I think it's the official one." — answering two asks: the prompting product's
Jira conventions, and which connector it uses. (1) Wave 2 is not designed around any one product's
Jira conventions; many products will use it. Issue types, priority scheme, components vs labels,
story-points field, workflow and link types are each product's own, so prawduct states what it needs
expressed and each product's mapping supplies (or the agent discovers through its connector) how
that lands on its site. (2) Because the transport is the agent's MCP connector, prawduct renders the
outcome it needs, not one server's tool arguments; the agent carries it with whatever its connector
offers. The official Atlassian Rovo MCP server is the likely connector, and is the one to name and
check against, without making its argument names a contract.

**2026-12-08 (#1328 wave 2: prawduct enables, the product's agent defines; no hidden blocks).**
"1. going way back, we have a principle that prawduct enables, but does not specify. I think it's
sufficient to encourage the agent using prawduct to create these definitinos based on how their repo
and issue tracking works. Questions are good, but not so specific that they're aimed at Jira
specifically. Its tricky but it's a good abstraction. 2. yes ordinary sections, no hidden blocks." —
answering two asks: whether each product's tracker mapping is discovered once and stored or made
per call, and where fields with no tracker home go. (1) prawduct does not ship or render a Jira
mapping. It states what it needs an item to carry and asks tracker-agnostic questions; the agent in
each product writes that product's definitions from how its repo and tracker work, and follows them.
This applies the 2026-08-26 ruling ("We provide absolute business requirements, consuming repos
decide the best way to implement for their project", `architecture.md` § Direction, *guides and
reviews; never implements*) to the backlog, and revises the 2026-12-08 revised ruling's "prawduct's
code owns ... the per-product mapping onto the tracker's native fields and renders each call": the
meaning stays prawduct's; the mapping is the product's. Jira is the motivating case, not the scope.
(2) Fields a tracker has no home for go into ordinary description sections; no hidden machine block
or entity property.

**2026-12-08 (#1328 wave 2: the questions approved).** "I love it, yes" — answering two asks: whether
the eleven tracker-agnostic questions in `.prawduct/artifacts/tracker-definitions-discovery.md` are
the right level, and whether to have a presence-only completeness check on a product's definitions
file (offered as mine, recommended against). (1) The questions stand as written. (2) Inferred, not
ruled: the "yes" is read as assent to the recommendations, so there is no completeness check; the
plan carries this as an inference open to veto. (Settled by the owner below, "inferred choices
confirmed".)

**2026-12-08 (#1328 wave 2, inferred choices confirmed).** "yes to all" — answering one ask at the
end of the build (Critic warning R-5 on rev-20261208T200527Z-15a6491f). The plan's three inferred
choices stand as built: the product's tracker definitions live at the fixed path
`.prawduct/backlog-tracker.md` (no project-state key); there is no completeness check on that file;
the `backlog-tracker-definitions` advisory is `info`, for owner and agent both (the agent drafts,
the owner confirms). This also settles the earlier "I love it, yes"
that the plan had read as assent to "no completeness check".

**2026-12-09 (#1304, #895: what "the branch's own diff" means across a base merge).** "Yes agreed" —
answering one ask: whether the base-advance transfer may grant when the prior reviewed span changed
MORE judgeable files than the required span. Ruled: yes, on one condition. Condition 1 becomes
`required ⊆ judgeable(prior span)`, and every surplus file (in the prior span, not in the required
one) must be byte-identical between the prior span's head and the CURRENT base: the surplus is the
base arriving through a merge, not branch work. Every comparison stays git's exact bytes, so
COV-3M8Q (2026-07-29) stands. This adopts #895's design (`documentation/issues/895-design.md`, a
model-written draft never ruled before), closes #895 in the same change, and fixes #1304, where base
merges sit inside the covered reviews' intervals. Sequencing, same day: "Let's get chunk 03 first,
then push" — Chunk 03 is built on `fix/cumulative-critic-1305` before the branch is pushed.

**2026-12-09 (test cacheability: which causes to fix).** "Yes to those three", answering the
recommendation to fix testament's top three uncacheable-test causes: the recorder's in-progress stamp
on the real clock (#1315), subprocess children escaping `tests/_hook_inproc.py` together with
#1320 and #1317, and `evidence._seed_temp_index` reading the checkout's `.git/index`. Those three free
344 of 467 uncacheable items (the snapshot of the full run at e461e9b4). My reading: the sweep stops
there. The smaller subprocess sites, the research `compare.py` clock and entropy, and the tail of
causes blocking 1–3 tests each are left for later, not dropped. #1318 and #1322 are outside this
pass.

**2026-12-09 (#1341: where a run's cache-served share comes from).** "Definitely A. Please message
@testament to ask", answering: should prawduct's recorder learn the share of a run served from
testament's cache (A) from properties testament adds to its JUnit report, beside `cache.judged` and
`uncacheable`, or (B) by also reading testament's `--json` envelope (`report.cache.served`, `.ran`)?
Ruled A. My reading: the count is testament's to publish in the report every reader already parses,
and the recorder gains no testament-only path. prawduct's side waits on a testament release that
writes it, and the request goes to the testament session.

**2026-12-09 (#1341: what the recorded line shows; testament on this machine).** "Yes to both recs",
answering two asks. (1) The recorded line shows the share a run served from testament's cache AND
the test time the cache saved (`time.served`), e.g. `(83% from cache, saved 61 s of test time)`;
neither is shown when any leaf suite lacks `cache.judged`, never 0%. (2) Upgrade this machine's
testament client from 0.102.0 to 0.103.0, the release that writes the JUnit cache properties.

**2026-12-09 (#1341: a partial share, and the `Test caching` switch).** Two answers, each choosing the
recommended option. (1) "Labelled share": when only some of a record's declared commands' reports
carry the runner's cache counts, the recorded line shows the share over the tests the runner judged
and says so ("92% of the 14,922 tests the runner judged came from cache, saved 645 s of test time").
This scopes the same day's "neither is shown when any leaf suite lacks `cache.judged`": that rule
applies per command's report. A report with an unjudged suite contributes nothing, and with no
report judged, nothing is shown. (2) "Show regardless": the share prints whether or not the `Test
caching` row is on. This is a carve-out from the 2026-12-02 "Off is silent" ruling, which keeps
governing the uncacheable-cause verdict, the briefing line and the merge check. The share reports what
the run did, blocks nothing, and a product off testament never produces the data.

**2026-12-09 (a dev build's version names its commit).** "yes to your recs, let's do it", answering:
should a plugin running from a git checkout report its commit beside the version, as semver build
metadata (`3.12.1-dev+d5cc86af`), in `prawduct-hook version`, the upstream bug report's `Found in`
and the session banner? Ruled yes, built now as a small branch rather than filed. My reading of the
recommendation it accepted: the commit is derived from git when the version is read, never written
into `plugin.json`; a plugin that is not a git checkout (a marketplace install) reports the bare
manifest version; build metadata after `+` takes no part in version comparison, so update checks are
unchanged.
  Correction the same hour, before any code (agent's, not the owner's): the recommendation's premise
  was two-thirds wrong. The bug report's `Found in` already names the build on a dev build
  (`prawduct v3.12.1-dev (plugin, build <sha>)`, #1141-R11) and the banner already shows the checkout
  and commit. The one remaining surface, `prawduct-hook version`, is one of the two subcommands in the
  api-contract's `stable` tier (ruling 2026-08-02: it "prints the bare plugin semver", and its output
  is never repurposed), so changing its output departs from a norm. Put back to the owner.
  **Ruled (owner, 2026-12-09): "c, that's good enough"**: drop it. `prawduct-hook version` keeps its
  bare stable-tier output and gains no `--build`. The bug report's `Found in` and the banner already
  carry the build; the migration scrub's recorded version stays bare.

**2026-12-09 (make per-command test evidence findable; #1345).** "yes to all of your
recommendations", answering: should three changes land now, on a branch with a Critic review —
(1) `building.md`'s Verify line says a second always-required suite is a second `test_commands`
entry recorded alone with `record --command`, and that a path-conditional suite is not yet supported
(#1345); (2) `project-state-keys.md` frames `test_commands` as several suites, not only several
environments, with the caveat that the PR gate requires every declared command; (3) a Critic
reviewer that finds no evidence for a suite the project's instructions require says "no recorded
evidence", not "was not run", and names the remedy (declare it, record it with `--command`).
Ruled yes, built now. A session-start heuristic for undeclared suites was recommended against and
is not built. #1345's design question (a suite required only when some paths change) stays open.

**2026-12-21 (a session start must not make the user wait).** "prawduct should never delay a session by 7
minutes... what gives?", on a consuming repo's session start that ran until the host's 10-minute limit
killed it. The cause (a git call or more for every merge in a plan's review interval) is fixed on
`fix/session-start-merge-walk`. My reading, not yet the owner's words: session-start cost must not grow
with the length of a repo's history; no time budget for the hook as a whole has been ruled on.

**2026-12-21 (v3.13.1, a patch for the slow session start).** "yes to all, and see if we have other issues that
we should get into the same patch", answering three asks. (1) Ship v3.13.1 to all users as v3.13.0 plus this
fix, without waiting for the held v3.14.0; the yes covers the PR into `develop` and moving `prawduct-live`.
(2) A review stops counting commits from before it began: a separate change after the patch, once the chunks
whose state it would change are measured. (3) Delete a leftover `index.lock` in one consuming checkout, done
after checking nothing held it. On the "other issues": #1360 (a killed `git status` leaves that lock) joins the
patch, agent's pick. Left out: #1363 and #1364 need the native review pairing, which only development builds
run; #1362 has a workaround and changes a certifying rule.

**2026-12-21 (after v3.13.1: triage, state-file comments, leftover locks).** "Yes to all", answering three asks:
(1) triage #1362, #1363 and #1364 onto the backlog; (2) shrink `.prawduct/project-state.yaml` by removing only the
explanatory comments copied from the template, keeping every recorded decision; (3) delete three empty `index.lock`
files in one consuming repo's agent worktrees, after checking nothing used them. My reading: it is also the "go" for
measuring the already approved change, a review that stops counting commits from before it began.

**2026-12-21 (the review-commit change's PR, and the pointer history).** "Yes to all", answering two asks: (1) open
and merge the PR for `fix/review-counts-from-its-base` into `develop` once its review is clean; (2) cut the dated
notes above `active_build_plan` in `.prawduct/project-state.yaml`, which git keeps.

**2026-12-22 (today's merges, the live checkout, cleanup, next work).** "yes confirmed, yes to 1363", answering three
asks: (1) confirm three decisions taken earlier on 2026-12-22 and not recorded that day: landing PR #1118 (the
experimental Codex adapter) into `develop`, merging PR #1367 (#1362, #1364) into `develop`, and moving
`prawduct-live` to `9654fe26`; (2) remove the finished worktrees `prawduct-wt-loop-gaps` and `prawduct-wt-merge-walk`,
both clean and at commits `develop` reaches; (3) take up #1363 (an inner pass's native findings go unsurfaced once
no boundary review follows), starting at its `design` stage. My reading: "yes confirmed" answers (1) and (2).

**2026-12-22 (#1363 folded into #1355; #1130's final comparison next).** "Yes to all recommendations", answering one
ask: (a) #1363 (an inner pass's native list goes unseen once no boundary review follows) is not built on its own:
#1355's accepted design, decision 2, rates the native review's findings inside the correctness loop in every round,
fix deltas included, which leaves no unread list. #1363 is noted as covered by it. The next work is #1130's final
blind comparison, which calibrates #1355's adjudicator and closes #1130's decision. Rejected: (b) a stopgap that
shows a post-boundary inner list in `NEXT-ACTION` and notes it at the PR gate.

**2026-12-22 (#1130's final comparison: how much to verify).** "Yes a", answering one ask: verify a stratified
sample of about 1,000 of the 6,524 new blind items (by stage, item type and source), plus the 915 carried from
2026-11-18, with about 11 Opus verifiers in parallel; the totals are weighted back to the whole sheet. Rejected: (b)
all 6,524 with about 70 verifiers; (c) about 600 with about 7.

**2026-12-23 (#1130's decision: what the Critic cedes to the native review).** "Agree cede no goal", answering one
ask after the final blind comparison (658 comparable paired reviews, 5.7 weeks; 1,906 verified items weighted to the
sheet's 7,439): the Critic cedes no goal outright. On "Nothing Is Broken" the native review raised 84% of the non-minor
verified-real findings, but the Critic's 87 real blocking findings there were raised by the native review only 19
times, so no goal meets step 6's rule on blocking yield. The native review becomes a correctness instrument beside
the Critic, as #1355's accepted design (decision 2) already says; pairing stays on development builds until that
lands, so the reviewed trees stay pinned. My reading: the ruling also lets me post the table and the decision on
#1130, which step 7 of its design asks for.

**2026-12-23 (#1130's branch, next work, verifier worktrees).** "Yes to all", answering three asks: (1) open the PR
for `research/1130-final-comparison` into `develop` and merge it once its gates pass, which closes #1130; (2) take up
#1355 (staged review gates) next, which closes #1363 and unblocks the held v3.14.0; (3) remove the leftover verifier
worktrees under `.claude/worktrees/` after checking each is clean.

**2026-12-23 (#1355 decision 2: how the native review's findings are rated).** Answering three asks:
(1) "Yes waiting seems faster overall": consolidation waits for the paired native review, with a limit (about 5
minutes was proposed); a native run still out at the limit closes the round without it, and the round's result
says its list was not read. Rejected: rating on arrival, which can turn a passed round blocking minutes later.
(2) "Yes": a native finding the adjudicator rates BLOCKING gates like a Critic BLOCKING finding, on development
builds (the only ones that pair), switched on only after the adjudicator is calibrated against #1130's verified
sample. (3) "Let's try it and see how heavy it is": every correctness round pairs a native review on development
builds, in place of the one-in-six inner sample, with its cost recorded per round so it can be weighed later. My
reading of (3): a trial, open to reversal on the measured cost.

**2026-12-23 (#1355 design open question 1, for native findings).** "Yes to that rec", answering one ask from
the plan review of `build-plan-review-gates-native-rating.md`: with every correctness round paired, an inner
round (`chunk`, `verify-resolutions`) shows the builder only the native items rated BLOCKING; the rest are
recorded on the fact and not printed. A boundary round shows the full rated native list. My reading: this
answers open question 1 for native items only; the Critic's own observations in narrowed passes stay as they
are.

**2026-12-23 (#1355 chunk 03: may native BLOCKING gate?).** "Yes to both recs", answering two asks after the
calibration (`.prawduct/research/native-review-rating/README.md`): (1) a native item the wrapper rates BLOCKING
gates like a Critic BLOCKING finding, at both stages (inner `chunk`/`verify-resolutions` and boundary), on
development builds. The ask's numbers: rated-BLOCKING precision 81% [69–89] (inner 78% [62–88], boundary 88%
[66–97]) against the Critic's reviewer-raised BLOCKING 65% [41–83] on the same verdicts. Rejected: gating
boundary rounds only. (2) Check whether today's record-lint still raises the false `chunk-ref-missing`
BLOCKING findings the verdicts found (0 of 20 record-lint BLOCKING real), and fix it on its own branch if so.

**2026-12-23 (#1355 chunk 04 review R-2: what a native item may block on at the inner stage).** "Yes to the
rec", answering one ask: at inner rounds (`chunk`, `verify-resolutions`) a native item the wrapper rates
BLOCKING keeps the calibrated rule, a concrete failure the change ships on an input the rater can name (a
wrong result, a crash, lost or corrupted data, a broken contract), or one of the inner BLOCKING set; it is not
narrowed to the norm's exact inner set. Recorded as a ruling beneath the stage-keyed-rigor norm in
`nonfunctional-requirements.md`, whose statement keeps its words. The ask's evidence: that rule's inner
rated-BLOCKING precision was 78% [62–88] in the calibration. Rejected: restricting native inner ratings to the
exact set, which was not measured. My reading: it stands with the every-round pairing trial and is weighed at
that trial's checkpoint (#1372).

**2026-12-23 (testament cacheability: sweep every cause in one pass).** Asked: "Testament can't cache some
tests in the `default` suite. Should I sweep all 20 causes in one pass, or will you decide cause by cause
whether to fix each or mark it expected? The top cause, tests that start a subprocess, would free 14 tests on
its own. I recommend the sweep: it measures before and after, and it starts only when you say yes." The
owner: "Yes to sweep". No earlier complaint about test cost was made in that session. My reading, kept apart
from the words: one branch (`chore/test-efficiency`) fixes or declines every cause `testament cacheability`
lists for `default`, with a before/after measurement of one run each, without weakening any test; a test whose
subject is a real process boundary keeps one real child and is declined with a reason rather than faked. I
read "sweep" as also covering what keeps cacheable tests from being reused (closure breadth), since the same
measurement reports it; proportionality fixes to prawduct's own gates are written up as findings, not built.
Landed in the plan and change record of scope `test-cache-closure` (branch `chore/test-efficiency`).

**2026-12-23 (test-cache-closure follow-ups, after PR #1376's report).** Four asks, answered "1. Yes 2. yes
3. yes 4. please merge it". (1) Asked: confirm removing the 51 names `plugin/lib/__init__.py` re-exported, and
the new import-free `lib/collector_endpoint.py` the root conftest's live-collector guard reads. The owner: yes.
(2) Asked: close #1318 once #1376 merges, by hand, since `develop` is not the default branch. The owner: yes.
(3) Asked: should the marker-selected local test command list the files that hold the markers (56 s to seconds),
accepting that a marked test added in a new file is skipped by the local record until listed, while CI's
`pytest-local` still runs it; landing after #1325, which owns the suite configuration. The owner: yes. (4) The
owner: "please merge it" (PR #1376). My reading of (3): this settles #1378's design fork in favour of an explicit
file list, sequenced after #1325; a derived list remains open as a later improvement, not this ruling.

**2026-12-24 (after the 2026-12-23 audit: next program, standing PR authorisation, branch tidy).** Three asks,
answered "Yes to all". (1) Asked: "Is the next program 'release v3.14.0 as it stands, then the audit's deletions
1–6, with #1371 dropped from the queue'?", recommended yes, with the alternatives named as deletions first with
the release after, or the old order (#1371, then release) with the audit shelved. The ask said dropping #1371
departs from the 2026-12-23 ruling to fix it on its own branch, because the audit's decision 5 removes those
findings from review. (2) Asked: "Do you give a standing authorisation for this repo: I open PRs into `develop`
and merge them when gates and CI are green, without asking each time?", with the stated limit that releases,
anything touching `main`, spend and other repos would still ask. (3) Asked: "May I remove the merged local branch
`worktree-agent-a49a6b5f281c796d5`?", which points at the v3.13.1 release commit that `origin/main` carries.
My reading, kept apart from the words: (1) sets the order and adopts the audit's deletions 1–6
(`.prawduct/.audit-2026-12-23/AUDIT.md`, "Do now") as the program after the release, run as #181 (deletions
only); it does not decide the structural cut (decision 7) or the question of running it on one long-lived branch
with per-PR gates waived, which I parked to re-ask with its design. #1371 is held, not closed: it closes or
returns when decision 5 lands or is refused. (2) covers PRs into `develop` in this repo only; under its own
limit, promoting v3.14.0 to `main` and tagging it is still asked for at the point of promotion.

**2026-12-24 (v3.14.0: the 2026-12-17 hold, and running the release through).** "Yes to all , and make sure
prawduct-live is also updated", answering two asks put with the hold check's result (29 narrowed `cumulative`
rounds in five sibling repos, 202 candidates, none confirmed as a blocker missed because the round read less).
(1) Asked: "Is the 2026-12-17 hold met, so v3.14.0 may be cut?", recommended yes, with the alternatives named as
keeping the hold until the native-pairing checkpoint on 2027-01-08 (#1372), or first making blocker-only files
count toward the reviewer count. The ask stated two findings: a file read for BLOCKING only does not count toward
the roster, so 14 of the 29 rounds ran with one reviewer, and one of those did not raise a real blocker that the
paired native review caught, which released builds do not run; and one defect of arguable severity that is a miss
caused by the reduced read if rated BLOCKING. (2) Asked: "If yes, may the release run through to `main` with the
headline above, or should I stop once `develop` is prepared and ask again?", recommended running through, on the
stated conditions that `main` is pushed only if the suite is green on the prepared tree and `main` matches
`develop` exactly, stopping to ask on anything else. The owner's own addition: `prawduct-live` is updated too.
My reading, kept apart from the words: (1) lifts the 2026-12-17 hold; the one-reviewer finding is carried to
#1372's checkpoint and changes nothing in this release. (2) is the promotion ask my 2026-12-24 reading above said
was still owed, answered for this release only. `prawduct-live` moves to `origin/develop` once develop is reopened
after the cut, which every governed repo on this machine picks up at its next session.
The release plan is `.prawduct/artifacts/release-plan-v3.14.0.md`.

**2026-12-24 (prawduct-live follows every merge into develop).** "Please be sure that PRs merged into develop also
always update prawduct-live". My reading, kept apart from the words: a standing rule for this repo, so it no longer
needs saying per PR: each merge into `develop` ends by moving `prawduct-live` to the new `origin/develop` and
checking that it got there. Before this it was asked for merge by merge, and otherwise arrived with a sync that runs
at session start and every 15 minutes. It lands in the `PR merge` row of `.prawduct/artifacts/project-preferences.md`,
which `/prawduct:pr` reads before it merges.

**2026-12-24 (this repo's tests may run on rented cloud machines).** "Please add fly = true to these suites in
.testament.toml: [suites]. It lets the pool run them on rented cloud machines (Fly and Azure) when the queue is
long. Your code and test data will run on those providers' machines, so leave out any suite where that isn't OK. Each
suite reruns once without its cache after the change. Skip suites marked exclusive, and any that need Chrome, a Mac
or host access." My reading, kept apart from the words: consent for the one suite this repo declares, `default`,
which meets every condition and whose published code is public. A run also sends the checkout's uncommitted and
untracked files, except ignored ones, so unpublished work can reach those machines; the words cover it ("your code
and test data"). A suite added later that reads a secret or private data is
not covered and leaves `fly` out.

**2026-12-24 (the ranch CI's missed pushes).** "1 yes", answering: may I look into why the ranch CI misses some
pushes? The ask said its configuration is in another repo, that I would start read-only, and that I would bring any
fix before making it; the owner also pointed at a cluster credential to use. So this covers reading the ranch's CI
configuration, cluster state and logs. A change to the cluster or to that repo is a separate yes. #1325 stays
unmerged until the cause is fixed and the ranch has tested one real merge result, as the ask recommended.

**2026-12-24 (the wider learnings cut, the ranch CI fixes, the four cleanup jobs, the size advisory).** Four asks, answered
"1 yes that's fantastic", "2 yes please do", "3 yes no change", "4 yes dismiss". (1) Asked: "May I merge #1389, even
though it goes further than the 'delete unquoted files' you approved?", with its size stated: 254 rules to 50, 77 of the
deleted ones quoted by a review at least once, and 65 of those with no check replacing them. (2) Asked: "May I open a pull
request in the ranch repo with two one-line CI fixes?", the event size limit raised to 2 MB and a nightly run that accepts this
repo's empty suite name, with the owner or that repo's owner merging it. (3) Asked: "Should the four small cleanup jobs
keep asking before they run?" (branch tidying, `.gitignore` repair, change-log archiving, filing flaky tests).
(4) Asked: "May I dismiss the size warning on `project-state.yaml`?", 51 KB against a 40 KB threshold.
My reading, kept apart from the words: (1) approves decision 4 of the audit's deletions as #1389 has it. (2) covers opening
that one pull request, not merging it and not touching the cluster. (3) leaves the four advisories as #1390 shipped them, so
decision 6 is finished. (4) records that the file's size is accepted; its threshold is unchanged. The same message listed
decision 5's judgement calls for a veto and none came: that is silence, not approval (three were answered later, below).

**2026-12-24 (decision 5's three inferred calls).** "1 yes to all", answering "Are you OK with these three calls I made in
decision 5?", which the review of that branch asked for and I recommended. (a) The third reviewer's questions go from every
review, not only the large ones: why a dependency was chosen, whether a change's consumers were checked, and missing error
handling or logging. The ask said an unlisted dependency still blocks. (b) The retired-phrase check and the `Retires:` field
it reads are removed, with the cost stated: #641 was closed in November because that check existed, and nothing automatic now
catches an old phrase left behind after a rule changes. (c) One of the third reviewer's checks stays and still blocks: a new
capability with no way to detect its failure.
My reading, kept apart from the words: the three calls the plan marked inferred are the owner's now, and #641 stays closed on
this ruling rather than on the check.
