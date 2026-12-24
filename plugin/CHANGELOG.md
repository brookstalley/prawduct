# Prawduct Changelog

Consumer-facing release notes for the Prawduct governance plugin. The
version-delta banner (a SessionStart hook) shows the headline for each version a
repo crosses since it was last opened — so an auto-update is always visible,
never silent. This file ships **inside the plugin**: it never lands in a
consuming repo's tree, so it creates zero commit/merge noise downstream.

The full internal development log (with blast-radius and rationale) lives in the
Prawduct repo's `.prawduct/change-log.md`; this file is the public digest. The
release process keeps the two in sync (one headline per shipped release).

## v3.14.0

**A repeat boundary review now reads less: after a branch's first `/prawduct:critic cumulative`, a later one reads new files in full, changed files for BLOCKING findings only, and unchanged files not at all, including after a base merge; `/prawduct:critic cumulative full` still reads everything.** Also in this release: a branch with no build plan is held to `review_round_budget`, `/prawduct:critic --chunks none` reviews part of an unfinished chunk, a fix round is no longer refused because the build plan was edited too, a review no longer counts commits it began from, `backlog link` explains a refused link to a pull request, and development builds rate the paired native review's findings and block on the ones rated BLOCKING.

**`link-pr-endpoint`**: `prawduct-hook backlog link` now explains a refused `blocks`/`blocked-by`/`parent`/`child` link
whose end is a pull request, and points to `--edge related`. `unlink` is unchanged.

**`review-gates-native-rating`**: Nothing changes on a released build: only development builds pair a native review. On a development
build:

- Every correctness review starts the host's native review beside the Critic.
- The round can wait up to five more minutes for the native rated list.
- A native finding rated BLOCKING blocks the review like a Critic BLOCKING. Clear it the same way:
  fix it, then `/prawduct:critic verify-resolutions`.
- To opt a repo out, set `native_review_pairing: false` in `project-state.yaml`.

**`critic-dispatch-false-refusals`**: Nothing to do. A fix round is no longer refused because the build plan was edited too. In a clone where git does not
yet ignore `.claude/worktrees/`, the first review adds that rule to `.git/info/exclude`.
`git-tidy` keeps a worktree that has another worktree inside it until the inner one is removed.

**`review-counts-from-its-base`**: In rare histories a chunk shown as `done` may read `open`: its only work was already in the commit its review began
from, so that review never read it. Review the chunk to certify it.

**`review-loop-gaps`**: A branch with no build plan is now held to `review_round_budget` (6 by default): past it, `critic-begin`
exits 4 and accepts the open non-blocking findings, as it already did for planned work. Set the key higher, or to
`null`, if a repo works without plans on purpose. To review part of an unfinished chunk, pass
`/prawduct:critic --chunks none`; the work is covered and the chunk stays open. The flaky-test advisory now
shows the exact title to file each test under.

**`review-gates-repeat-rounds`**: After a branch's first boundary review, `/prawduct:critic cumulative` reads less: new files in full,
changed files for BLOCKING findings only, and unchanged files not at all, including after a base
merge. `/prawduct:critic cumulative full` still reads everything. Each live branch gets one full read
after upgrading, because reviews recorded before it carry no record of what they read. A plugin older
than this one reading a store this one wrote does not count carried files toward coverage, so it asks
for more review rather than less. `/prawduct:doctor` reports the governance anchor as stale until you
accept its repair, which replaces the sentence saying the merge-boundary review "runs everything".

**`codex-phase1-spike-1038`**: Adds a Codex SessionStart briefing with core learnings, a reflection-only Stop
gate, the `methodology building` skill, and observed-only doctor diagnostics.
The adapter is not part of the installed plugin: it lives in `adapters/codex/` of
the prawduct repository and is set up from a source checkout, per its README.
Claude Code sessions are unchanged.
This is an experimental Phase 1 spike, not supported Codex parity. A canonical
Prawduct plugin root and explicit host hook setup are required; observed receipts
do not prove current hook trust. Stop covers reflection only and names every other
gate as uncovered. No Gemini/Antigravity or Phase 2/3 support is included.

## v3.13.1

**A session start no longer slows with every merge in a repo's history.** In a repo with many merges, the session-start hook could run for minutes, or until the host stopped it and the session began without its briefing. A slow `git status` that a hook gives up on also no longer leaves a repo locked against commits.

**`hook-reads-take-no-lock`**: A lock left by an earlier version is not removed for you. If commits fail with that message and no git process is
running, delete the empty `index.lock` it names.

**`session-start-merge-walk`**: Nothing to do. `plan status`, `/clear`, the Stop gate and the PR gate share the evaluation, so each is faster
in a repo that works by merging.

## v3.13.0

**Your backlog can now live in Jira or another tracker: set `backlog_backend: external`, run `/prawduct:backlog define` to write how the tracker carries prawduct's items, and every backlog act works the tracker through its connector instead of GitHub Issues or `backlog.md`.** Also in this release: `/prawduct:pr` refuses to open a PR on stale test evidence, a fix round that starts a new chunk is refused at dispatch so new work cannot skip its review, a test that passes only on retry gets a backlog item of its own, a recorded run says how much testament's cache served, `git-tidy` no longer kills a worktree removal partway on a slow disk, and plan citations by name stop raising false record-lint findings.

**`stale-evidence-pr-gate`**: `/prawduct:pr` now refuses to open a PR when `prawduct-hook test-status` says the suite evidence is
stale, unless the branch is doc-only or the product has no suite. Record a run (`prawduct-hook test-evidence record`)
and re-run the check; recording moves no tree, so no review round follows. Reviews no longer report
stale evidence as a warning.

**`cache-served-share`**: A product whose tests run on testament 0.103.0 or later sees its recorded line say what share of the
run the cache served and how much test time that saved. Nothing changes for other runners.

**`per-command-evidence-findable`**: If your project requires more than one test suite, list each one under `test_commands:` in
`.prawduct/project-state.yaml` (your existing suite included) and record a suite alone with
`prawduct-hook test-evidence record --command <n>`. Every declared suite is then required at every PR;
a suite needed only when certain paths change cannot be declared that way yet.

**`reap-interrupted-removal`**: A `git-tidy` worktree removal no longer times out on a slow filesystem, and if one stops partway,
`prawduct-hook git-tidy --reap <worktree>` finishes it. Don't commit the deletions. A worktree an
older version left half-deleted is not finished automatically, because it carries no marker: the
reap output names `git worktree remove --force <worktree>` for it.

**`cumulative-critic-gaps`**: A fix round whose commits start a new chunk (a `(Chunk N)` subject for a chunk no full review has
named or read) is refused at dispatch with exit 2. Re-dispatch in the mode the refusal names, with
its `--chunks`, as you would after a widened scope. Fix commits that name the chunk being repaired
are unaffected.

A branch that merges its base during a fix round, cleanly, passes the PR gate with no new review
once a suite run has met the merged tree.

**`external-backlog`**: Nothing changes for a product that does not set `backlog_backend: external`. To keep a product's
backlog in Jira or another tracker, set `backlog_backend: external` and `backlog_external_tracker:
Jira` in `.prawduct/project-state.yaml`, and optionally `backlog_external_item_url:
https://<site>.atlassian.net/browse/{key}`. Work the tracker through its connector; a change's
`closes:` then carries the tracker's keys.

**`record-lint-refs`**: Plans may cite code as `path/file.ext:name`, and `governed_by:` entries may name a governing
document by its path (`- artifact: docs/example.md`); neither raises a false finding any more.

**`tracker-definitions`**: A product with `backlog_backend: external` should run `/prawduct:backlog define` and commit the
definitions it drafts. Nothing changes for products on the markdown or GitHub Issues backlog.

**`ci-retry`**: A test that passes only on a retry now raises a session-start advisory until it has a backlog item
of its own: say go and one item per flaky test is filed, titled `Flaky test: <id>`.

## v3.12.0

**Tests now earn their cost: your agent proves each behaviour once at the cheapest level that can observe it, runs only what a change can break while it works, and runs your declared suite once, at the boundary, not at session start — and when it needs you, each question is posed in terms you can judge from, its decision in bold with the recommendation beside it.** Also in this release: products on testament can turn on test caching through `/prawduct:doctor`, each declared test command is recorded and judged on its own, agents write the change record and PR description while the suite and the Critic run, a fixed failing test no longer forces a whole-suite rerun before its follow-up review, one defect filed by several reviewers reads as one, the principles roster folds two overlapping principles, and a repo can opt in to a `Stage:` line above each close for programs that read turn text.

**`stage-line`**: New, and off unless you turn it on: the `Stage line` row in `project-preferences.md`. Set it to
`on` when a program that reads your sessions' turn text (Draupnir, for one) should show which
build-cycle stage each session is in. Sessions in that repo then write a one-line `Stage:` above
their closing line, and the Stop hook measures how often it matches what it observes, blocking
nothing; after 100 compared turns an advisory reports the result. Repos that leave it unset see no change.

**`parallelize-cheap-work`**: Agents now write the change record, PR description and release notes while the suite and the
Critic run instead of after, and a review no longer refuses to record because those files moved
under it — a code, test, config or governance-prose change, `.claude/settings.json` and
`project-state.yaml` still need the builder's attestation. New Principle 27, Parallelize When Rework Is Cheap.

**`principles-roster`**: The principles roster is two shorter: Living Documentation folds into Coherent Artifacts and
Automatic Reflection into Close the Learning Loop. Documentation may describe future state — a
plan, a spec, a norm — as long as it is clear which parts are current and which are target.

**`question-framing-judgment`**: Your agent no longer ends questions with "Framed as … say business or technical". It picks the
terms you can judge from and adds a sentence from another angle only when that helps you decide.
When a turn ends needing you, each ask's decision is in bold and the agent's recommendation, when
it has one, starts with "Recommend".

**`verify-coverage-judged-none`**: In a product whose changes are in a language prawduct's floor verifier does not read, `prawduct-hook verify-coverage` now ends with an `unchecked:` line instead of `ok: 0 … covered`, and so does a config-only change the floor verifier did not read. Its exit code is unchanged (0), so nothing that keys on the exit status moves. A language-native coverage tool that writes `coverage_level: executed` evidence is still the way to get a real verdict.

**`narrow-verify`**: When a review's only blocker is a test you fixed, you no longer need to rerun the whole suite before
`/prawduct:critic verify-resolutions`. Run the fixed tests through your runner with a JUnit report
(for example `testament run --junit-xml r.xml -- tests/test_x.py`), then run
`prawduct-hook test-evidence record --narrow --from-junit r.xml`. The whole suite still runs once
before the PR.

**`question-framing`**: When your agent asks you something that takes understanding to answer, it now puts the question
in product, business or technical terms, whichever it judges you can best decide from, without
labelling them. Where another angle matters to your decision, such as what it costs or exactly what
the agent will do, it adds a plain sentence; where none does, it adds nothing. Ask for it in other
terms at any time; the options and the recommendation do not change. When a turn ends needing you,
each ask leads with the decision in bold and puts the agent's recommendation, opening on
"Recommend", right under it. It reads your expertise per subject from what you ask and adjusts
as you go. A plain "proceed: yes/no" stays plain.

**`suite-cache-verdict`**: If your product has `Test caching` on, use testament v0.86.0 or later: its reports carry the
cache verdict in the shape prawduct now reads. An earlier testament writes none, so the merge check
reports "not checked" and never blocks.

**`test-caching-wave-a`**: If your product runs its tests on testament and the session briefing shows the `uncacheable-tests`
advisory, ask for the janitor's test sweep (`/prawduct:janitor scope=tests`). It works through
the causes in one branch and reports before-and-after figures. Products not on testament see no
change, except that reviews of test files in languages other than Python no longer carry an
"unchecked" line.

**`test-caching-wave-b`**: If your tests run on testament, run `/prawduct:doctor`. Once every suite has no undeclared
uncacheable tests, it offers the `Test caching` switch. If some remain, `/prawduct:janitor
scope=tests` works them through first. Products not on testament see no change.

**`test-ledger`**: If you declare more than one test command, each is now recorded on its own as well as together,
and the gates judge each command by its own newest run. When one command fails, fix it and
re-record that command alone (`test-evidence record --command 2`); if nothing else changed, your
evidence is current again without re-running the rest. `test-evidence record --parallel` runs
all your commands at once, which suits suites on a remote test pool. A repo with one command
behaves as before, except that a red run recorded after your saved record on the same tree, from
any worktree of the clone, now makes the suite stale.

After a review's fix, rerun through your runner the tests your last whole run failed plus every
test file you changed, with a JUnit report, and ingest it with `test-evidence record --narrow
--from-junit <report>` (add `--command <n>` if you declare several commands). The follow-up
`/prawduct:critic verify-resolutions` then dispatches without a whole-suite run; if something is
missing, its refusal says which test or file. The whole suite still runs once before the PR.

Per-test result files are kept 30 days, or while they are a command's newest run on a branch that
still exists, and the recorder prunes the rest itself. A review may now name the slow tests in the
test files you changed, as your recorded runs timed them; it is evidence for the reviewer, and
nothing is blocked by it.

**`test-proportionality`**: Your agent now proves each behaviour once, at the cheapest level that can observe it, runs only
what a change can break while it works, and runs your declared suite once, at the boundary. It no
longer runs the whole suite at session start. Removing a test that another test fully covers,
at the same or a cheaper level, is allowed and recorded as consolidation, naming that test. The Critic's
boundary review now warns about a test that repeats another, runs at a costlier level than it
needs, or adds a cost to every run, and recommends deleting, merging, moving or deferring it.

**`scope-temp-cacheable`**: If you copied the worked pytest producer from `docs/test-report-contract.md`, change its `mkstemp` call to
`tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".prawduct.tmp")`. The default name
is an untracked file in `.prawduct/` that git does not ignore, written before any test runs, and a result cache
that watches the tree (testament) then caches none of your tests across commits. The managed ignore covers the
conventional report path under `.prawduct/`; a report kept elsewhere needs its own ignore line for `*.prawduct.tmp`.
Also unlink the temp file in the `except OSError` branch: its name is now ignored, so a failed write's leftover
would otherwise pile up unseen.

**`change-record-scope`**: On a trunk repo that cuts change fragments, the items a merge closes now come from the release just
cut, even when an earlier release used the same scope name. `prawduct-hook change-record <scope>
--release vX.Y.Z` names one release's record.

**`chunks-named-at-boundary`**: Before a `final` or `cumulative` review, the Critic now asks which chunks it completes when neither the
commit subjects nor `--chunks` say. Commit each chunk as `<type>(<scope>): … (Chunk <id>)` and it has
nothing to ask. A plan whose chunks are all committed, with a `cumulative-final` last chunk, gets its one
boundary review instead of a `chunk` review first. An archived plan's `unbuilt_at_archive` now says which chunks no review certifies.

**`clear-verdict-reminder`**: When a turn hands the session to you but says `DO NOT CLEAR`, and nothing prawduct can see would be
lost, you now see one line under it: a clear is safe if `.prawduct/.handoff-notes.md` carries the
work. Agents are told to close `SAFE TO CLEAR` in that case themselves.

**`duplicate-groups`**: When two or three Critic reviewers report the same defect, the review's NEXT-ACTION now says which
findings are probably one defect, and the findings file links them, so you handle it once. Each finding still
needs its own resolution or disposition.

## v3.11.0

**A forked skill now acts on the repo its caller names with `--project-dir`, so a Critic review started from a worktree reviews that worktree's tree and every run's first line names the tree it read — and a repo can opt into one boundary review per release instead of per PR with `boundary_review: per_release` in `.prawduct/project-state.yaml`.** Also in this release: file names holding a non-ASCII character, a quote or a backslash are no longer missed by the review, coverage, doc-only and change-record checks; the Critic rates a failure that needs someone to act in bad faith later as an observation, not a warning; an agent can run `/prawduct:janitor` itself, and `/prawduct:doctor` runs a repair once you say yes; and if your repo uses testament, the uncacheable-tests advisory now fires and names each cause's remedy.

**`critic-good-faith-severity`**: Critic reviews no longer rate as warnings or blocking findings a failure that needs the repo's own
builder, owner or model to act in bad faith later; those come back as observations. Defects already
in the change, crashes, git errors, stale state, untrusted input, the product's own threat model and
honest mistakes are rated as before.

**`fork-project-dir`**: A subagent working in a repository other than the one the session started in can now pass
`--project-dir <that repo's toplevel>` to `/prawduct:critic`, `/prawduct:backlog` or
`/prawduct:advisory`, and the skill acts on that repo. Every critic run's first line now names the
tree it reviewed.

**`git-quotepath`**: A file whose name holds a non-ASCII character, a quote or a backslash is now seen by the review,
coverage, doc-only and change-record checks under its real name. A doc-only branch with such a
doc now reads as doc-only.

**`test-cacheability-patterns`**: If your repo runs its tests through testament, the uncacheable-tests advisory now actually
appears at session start. It never fired before, because it read a snapshot shape testament never
wrote. For each cause it gives the remedy pattern in prawduct's `docs/test-determinism.md`. That
page now has three more patterns (P9 to P11: run your own CLI in-process in the heavy tests, start
tool children through one isolating and dating helper, give the clock and randomness one
replaceable owner) and a section on declaring a test uncacheable on purpose.

The advisory reads only a snapshot of a clean run of a commit on your branch. After a run with
uncommitted changes, it skips that suite until the suite runs on a clean commit, and it says so at
session start. A clean run of an older commit on your branch still counts, and it reports the causes
as they were at that commit, not as they are at HEAD.

Two limits remain. A suite left stale (only ever run narrowed, or last run on a dirty tree or
another branch) keeps the advisory at "could not look" until you run that suite cleanly, and the
session-start note names the suite to run. In a repo whose git filters change file bytes
(autocrlf or eol, LFS, ident), a run's tree may never match a commit's, so the advisory reads
"could not look" and never fires, rather than giving wrong advice.

**`agent-runnable-doctor-janitor`**: An agent can now invoke `/prawduct:janitor` itself. `/prawduct:doctor` asks before a repair and
then runs it on your yes, instead of asking you to run it. Nothing new prompts.

**`boundary-coverage-transfer`**: `check-boundary-coverage` and the `boundary coverage:` line in `check-releasability` can now name
`pr-transferred`: a merge whose branch synced its base after review and that the PR gate passed by
its base-advance transfer. It counts as covered. `--json` `counts` has a new `pr-transferred` key.
The answer reads evidence from the clone the release runs in: a merge whose PR gate ran in another
clone can still read `uncovered`, with a reason saying so.

**`boundary-review-per-release`**: A new opt-in key, `boundary_review:` in `.prawduct/project-state.yaml` (see
`/prawduct:methodology project-state`). Nothing changes for a repo that does not set it. Set to
`per_release` on your integration branch, an eligible branch's PR is covered by its inner review,
a blocker-free fix tail may merge unreviewed (`check-cumulative-critic` exit 0, `satisfied (fix tail
deferred to the release)`), and `check-releasability` then refuses the release
(`boundary-uncovered:`) until a release batch review on the integration branch has read that work:
`/prawduct:critic cumulative` on its own checkout at its tip with a clean tree, where `critic-begin
--mode cumulative` derives the release span (`--span release` is the explicit form).
It also refuses (`boundary-unevaluable:`) when it cannot answer, including when the repo has no
release anchor yet: opt in after your first tagged or cut release. Read the key's entry in
`project-state-keys.md` before opting in; it lists what can still hold a correct release and how
to clear each.

`check-boundary-coverage` (and the count line `check-releasability` prints) now also lists every
judgeable commit since your last release, including work committed on the integration branch
without a change fragment, so expect more entries and a count line that names the release anchor.
`--json` adds `anchor`, `no_anchor_reason`, each entry's `source` (`fragment`, `walk` or
`both`; `walk-failed` when git could not list the commits since the anchor), and two new covered
classes: `release-bookkeeping`, for a commit that changes only the files `release_version_files:`
declared at your last release, and `reverted`, for owed work your integration branch has since
put back as it was (`counts` gains both keys). A merge whose fix tail the PR gate deferred reads `tail-deferred`,
not covered. Under `per_pr` neither command's exit code changes, unless a fix tail was deferred
while `per_release` was in force: both then refuse until the release batch review reads it.
`check-boundary-coverage --gate` is the blocking reading, exit 0 there otherwise unless the check
could not evaluate (3, as the bare op).

`/prawduct:critic cumulative`, run on your integration branch's own checkout at its tip, reviews
everything since your last release that no boundary review read, and `check-boundary-coverage` then reads that
work `batch-covered`. You do not need it while `boundary_review` is `per_pr`. A squash merge whose
PR review read exactly what it landed now reads `batch-covered` instead of `direct`.

## v3.10.0

**The boundary review now blocks a change that widens every test's import closure (a first-party import added to a root `conftest.py`, an autouse fixture that imports first-party code, or a package `__init__.py` that imports every submodule); waive a deliberate one with `prawduct:allow prawduct/test-scope -- reason`, and `prawduct-hook determinism-scan` lists the sites you already have — and run `prawduct-hook install-tripwire --apply` once, because the unloaded-plugin tripwire now also speaks when `enabledPlugins` switches prawduct off.** Also in this release: forward notes in `.prawduct/.handoff-notes.md` survive a session that ends without writing any; a repo can declare static-document paths that skip the suite re-run and the three-reviewer escalation; placeholder DSNs no longer need a credential waiver, and a cumulative review meets the credential check before it runs; `backlog pick` flags an item whose number the base branch's history already names; dispositions travel between clones; and fixes across chunk certification, review-chain bounds, the round budget and verify-resolutions.

**`handoff-notes-persist`**: Notes in `.prawduct/.handoff-notes.md` now stay in the handoff, marked inherited, until a session writes its own, so a session that ends without writing them no longer loses them. To end notes deliberately, write "nothing beyond the plan".

**`tripwire-disabled`**: The tripwire hook's text changed, so `/prawduct:doctor` reports it `stale` until you run `prawduct-hook install-tripwire --apply`, which replaces only that hook. After that, a session in a repo where `enabledPlugins` sets prawduct to `false` says so at session start, naming the file, instead of running ungoverned in silence.

**`credential-placeholders`**: Placeholder DSNs in docs and tests no longer need a `prawduct/credential-shape` waiver. If a branch adds
a line the PR's credential check would refuse, `/prawduct:critic cumulative` now stops before the review
with exit 9 and the lines to answer: waive a fixture or documented example, or rotate and remove a real
credential, commit, and run the review again.

**`live-review-writes`**: While a Critic review is running, write only `.prawduct/.session-reflected` and
`.prawduct/.handoff-notes.md`. Anything else, `.prawduct/` included, means passing
`--tree-changed-by-builder` when the review is consolidated. The flag is also what consolidation
asks for when it cannot verify the tree at all, whatever was written.

**`static-content`**: To stop a static-document branch paying for a suite run and a three-reviewer boundary review, list the directories that hold such files
under `static_content_prefixes:` in `.prawduct/project-state.yaml` (a block sequence of path
prefixes; see `/prawduct:methodology project-state`). Do not list a path your tests read as data.
Put that one under `suite_coupled_prefixes:`, which wins any overlap. The declaration takes effect
once it is on the integration branch: the branch that adds it pays the full path itself. Nothing
changes for a repo that declares nothing.

**`test-determinism`**: A boundary review now blocks a change that adds a first-party module-level import to a root
`conftest.py`, an autouse fixture that imports first-party code, or a package `__init__.py` that
imports every submodule. A deliberate case is waived on its line with
`prawduct:allow prawduct/test-scope -- reason`. Existing sites don't block;
`prawduct-hook determinism-scan` lists them.

**`yaml-inline-comment`**: A product whose `product_identity.name` line carries a trailing comment gets its proper label from
now on. Ledger events already written keep the label they were written with.
These readers now follow YAML's comment rule, like the rest of prawduct's readers: an unquoted ` #` starts
a comment. A `work_in_progress` description such as `description: fix #745 parsing` now reads as `fix`;
quote a value that contains ` #` (`description: "fix #745 parsing"`).

**`boundary-coverage-check`**: Nothing changes in how you review or release. `check-releasability` prints a `boundary coverage:` line
and a `NOTE:` for each pending merge no boundary review covered, and its exit code does not move. When
`/prawduct:pr` stops at a release branch, it now runs `prawduct-hook check-boundary-coverage` and relays
what it found before handing back to your release process.

**`dispositions-travel`**: After `evidence sync`, another clone's census, briefing and reviewer prior-dispositions block show
answers recorded elsewhere. No gate reads a disposition, so nothing that travels lifts a gate.

**`free-interval-warnings`**: After a review whose only open findings are warnings, or whose blockers the gate no longer counts, a fix
confined to `.prawduct/` or non-governance prose now gets exit 3 (no review needed) from
`/prawduct:critic verify-resolutions` instead of a review round. The exit-3 output lists the open
warnings; record each fix with `prawduct-hook disposition <review-id> <fid> --fixed <path>[,<path>...]`,
or accept it with `--accept "<reason>"`.

**`pick-log-names-item`**: `/prawduct:backlog pick` may now show a `history:` line under a candidate. Read it before
building: some of the item may already be on your base branch. If your backlog lives in a repo
other than the code's `origin`, you will not see it.

**`recorder-temp-session-file`**: The managed `.gitignore` section gains `.prawduct/**/*.prawduct.tmp`. A product that lists session files
one by one sees the gitignore-contract-drift advisory count one more missing entry until the owner says
go to reconcile it. A product with a wholesale `.prawduct/` rule sees nothing. A leftover temp file from
an older version keeps its old `.tmp` name, which stays visible to git; it is safe to delete.

**`review-chain-merge-base`**: A branch cut right after another branch merged no longer inherits that branch's `cumulative`.
Its own boundary review is now asked for, and a verify pass no longer names the merged branch's
chunks. A branch's own boundary review still counts after its work lands, by a push on trunk or
a merge commit, so the Stop gate does not ask for a second one.

**`round-budget-cadence`**: A build plan's planned reviews no longer spend the review round budget. That means each chunk's
first review, in any mode, and the plan's first `cumulative`. A plan with more chunks than
`review_round_budget` now reaches its boundary review without `--force`, and a planned review still
runs after loops have used up the budget. Repeated reviews of the same work, including a second
`cumulative`, are counted as before.

**`scan-and-staging-classes`**: No action needed. A crash while the findings cache was being rewritten no longer leaves an untracked
`.prawduct/.critic-findings.json.derived`; the staging file is ignored now. If an old one is already in
your tree, delete it.

**`stop-final-nudge`**: Closing a `cumulative` or `final` that raised findings with a clean `/prawduct:critic
verify-resolutions` no longer prints a NOTE asking for `/prawduct:critic final`. If you got that
NOTE after such a close, you did not owe the review. The NOTE still appears when the last review
before your verify pass was a `chunk`.

**`testament-cache-blockers`**: The scratch repository the `.gitignore` check creates used to run its git with every `GIT_*`
variable dropped. It now drops only the ones that name a repository (`GIT_DIR`, `GIT_WORK_TREE`,
`GIT_INDEX_FILE` and the like), so your identity and any git config you give in the environment
(`GIT_CONFIG_*`) apply to it, as they do to your own git.

**`verify-links-review-id`**: Your verify-resolutions passes now record which review they verify. If another worktree of your
clone reviewed the same tree, the Stop hook's "run /prawduct:critic final" NOTE now judges the
review your pass actually verified. If that review is not in your clone's store, the NOTE names
it and gives both repairs: `prawduct-hook evidence sync` if another clone recorded it, else
`/prawduct:critic final`. A fix is no longer told it can ride the next review while the PR
gate still counts an open blocker. Facts recorded before this release behave as before.

**`chunk-plan-order`**: A review no longer certifies a later chunk just because its diff touched that chunk's files while
an earlier chunk is still open. Earlier certifications are not rewritten: `plan status` flags any
done chunk with an open chunk before it, and `plan retract <chunk> --all` reopens one that was
never built. `critic-begin` prints a note when it holds a chunk back. To credit
a chunk you built ahead of an earlier one, give its commits a scoped subject
(`<type>(<scope>): … (Chunk N)`) or pass `--chunks N`. A `chunk` review whose diff proposes two
chunks now stops with exit 8 and asks you to name the one you built with `--chunks`.
`plan status` now says how each done chunk became done, and flags one with an open chunk before it.
`plan retract <chunk> --all --reason …` withdraws every certification of a chunk at once.

**`delegate-ceiling-whole-tree-guards`**: When you delegate, a subagent's verification ceiling is its narrow run (your `Delegate
verification` row, or the narrowest run covering its change) plus your repo's tests that read
files outside any one change, such as link checks, size budgets, goldens and schema validators,
named as a class. A narrow test run never reads the files those tests check.

## v3.9.0

**Prawduct now reads change fragments only: a PR or a release refuses a `.prawduct/change-log.md` that still holds an unreleased entry, so move it onto fragments before your next PR (`/prawduct:doctor` offers the move) — and `critic-begin --chunk` is gone; use `--chunks`.** Also in this release: `/prawduct:pr` runs no separate PR reviewer, because the Critic is the PR boundary's one review; a repeat cumulative review covers only what changed since the branch's last boundary review; reviewers never run above Opus-class by accident; a turn that needs you ends with its asks under **Needs you**; the principles are grouped by how they fire; and fixes across the Stop gate, test evidence, verify-resolutions and the backlog cache.

**`delegate-scratch-and-revisit-wording`**: When you delegate to parallel subagents, give each one its own scratch subdirectory in its brief.
The `revisit-due` advisory now says a past `revisit:` date may be work scheduled for that date
rather than an expired exception. Its id is unchanged, so a dismissal still holds.

**`none-reason-wraps`**: A `none:` consumer note in a change fragment may now wrap onto more than one line; the release cut
still reads it as none and publishes nothing for it. A `none:` note followed by a blank line and
more text is refused as `none-with-note`: write the note for consumers, or keep only the reason.

**`branch-review-set`**: A bare `render-dispositions` now lists every review on the branch, not just the newest one, so a
change-log entry or PR body pasted from it can grow. Pass `--review <id>` to get the old
single-review table. A `--json` consumer sees `schema_version: 3`, which has three new summary keys
and no removed ones.

**`chunk-credit-merged-verified`**: `plan status` may now show as done a chunk it showed as open: one verified by a
`verify-resolutions` pass and then committed, or one built by a delegate and merged into the plan's
branch with a merge commit. No action needed.

**`class-finding-members`**: A finding whose reviewer listed `members` now needs every member answered before a `fixed`
resolution is recorded. Until then, consolidate's `NEXT-ACTION` names the unanswered ids. Findings
without members, and every existing record, behave as before.

**`clear-verdict-delegates`**: Agents in governed repos may now close `SAFE TO CLEAR` while delegates are still running, provided
`.prawduct/.handoff-notes.md` says what each one is doing and why, where its result lands and what
integration it owes. A live Critic review still keeps the session open.

**`closes-cache-miss`**: A clone whose backlog cache holds watermarks for more than one repo rebuilds its cache on the next
sync, once. No action needed.

An id spelled with different case (`Owner/Repo#N`) is this repo's item: GitHub owner and repo names are
case-insensitive, so the scope comparison is too.

**`exit1-covering-mode`**: A `verify-resolutions` that cannot use its anchor now prints `Re-dispatch as `<mode>`` in its exit-1
reason. Re-dispatch in that mode. Exit codes do not change.

**`git-tidy-submodule-worktrees`**: `prawduct-hook git-tidy --reap <worktree>` now removes a merged, clean delegate worktree that
contains submodules, instead of failing with git's "working trees containing submodules cannot be
moved or removed". When a submodule holds commits none of its remote-tracking branches reach, it
keeps the worktree and says to push or drop them, or, if they are already published (a release tag),
to remove the worktree by hand with the command it prints.

**`ledger-outcomes`**: `.prawduct/.governance-ledger.jsonl` is review telemetry for this worktree. It is not your audit
trail, and it never records whether a finding was fixed, accepted or filed. To see a finding's
outcome, run `prawduct-hook render-dispositions` (`--review <id>` or `--scope <scope>`). Fixes
verified by `verify-resolutions` reach your other clones with the reviews when `/prawduct:pr`
pushes. ACCEPT and FILE dispositions stay in the clone that recorded them.

**`post-fix-rule-one-home`**: The `uncovered` and `blocking` messages from `check-cumulative-critic` and the Stop hook word the
post-fix step differently. They no longer try to predict which tree a `verify-resolutions` pass
graded. They tell you to commit the tree the pass graded exactly as it was, or, if the pass listed
files it left out, to commit those files and verify the new changes. No exit code or verdict changes.

The last code carrier, `begin_review`'s working-tree-anchor note for `verify-resolutions`, now prints
`gates.POST_FIX_COVERAGE` too, so all three CLI surfaces print the one sentence.

**`pushed-branch-never-prd`**: A new advisory may appear for a finished branch that was pushed but never merged. Run
`prawduct-hook worktrees --prs` to see whether it ever had a pull request. Then land it, or dismiss
the advisory with the reason.

**`retire-three-principles`**: Citations of `(#12)`, `(#19)` or `(#20)` in your learnings or specs still resolve: the slots point
at the principles that absorbed them. The always-injected digest is about 11 tokens smaller.

**`round-tally-at-next-action`**: After a branch's second Critic round, the review's next action ends with "This branch has recorded
N review rounds since the merge-base …; name what round N+1 will do differently before you spend
it." The count includes the review just recorded, so it matches what the coverage gate prints.

**`stop-span-bash-authorship`**: If you run two Claude Code sessions in the same checkout, a file a session wrote through Bash,
a delegate subagent or a background command now counts as its own work when you commit it from
a terminal, as long as that write came before the commit. Before, that commit was left out, and
the reflection and Critic Stop gates did not ask about it. A commit left out as the other session's is now also recorded, once, as an
`other-session-commit` observation that `prawduct-hook stats` counts.

**`subprocess-utf8-decoding`**: A branch whose diff carries non-UTF-8 content is now checked by `check-pr-hygiene`, so
`/prawduct:pr create` no longer stops on it, and a credential elsewhere on that branch is now
reported. In a repo with `core.quotePath=false`, a changed file whose name is not UTF-8 no longer
stops session start or the handoff; the handoff lists it with the byte escaped. Any other command
that hit such content (a review's diff, a file shown from HEAD) now reads it instead of reporting
the read as failed.

**`testament-evidence-wrapper-scripts`**: A repo with `.testament.toml` whose declared suite command is an in-repo script that runs
`testament run` no longer sees the `declared-command-skips-testament` advisory. Where the advisory
still fires, its wording is hedged and warns that replacing a wrapper drops its other checks. The
advisory id does not change.

**`coherence-pass`**: `contract-ignored-by-rule` is now a warning and its advisory id changes, so a dismissal of the old
advisory no longer applies; it re-surfaces once. A script that parsed the old `test-status` or
exit-7 text should expect the remedy once, after the finding. A review manifest no longer carries
`chunk` or `native_review.text_path`; read `chunks`.

**`backlog-service`**: `backlog get` of a deleted issue now exits 3 (`not_found`) instead of 6, and clears it from the
local cache. `link`/`unlink --edge related` now write both items; a half-written link shows
`details.partial` in the error and is finished by repeating the command. Reads of an open item
with no stage, or one whose `prawduct:` block was removed, carry a new warning. Run `backlog
unlink`/`link` again on old one-sided `related` pairs to complete them.

**`branch-review-one-owner`**: After you switch branches, the session handoff's Critic findings are the checked-out branch's own
review. When the findings cache still holds another branch's review, the handoff names both.
`/prawduct:critic` may now answer `deferred` for a fix after a review that a merged delegate branch
recorded. It no longer defers on a review recorded under a reused branch name on another lineage,
or on one the branch lost to a rebase. In those cases it asks for the review.

**`gate-flags-fail-closed`**: If `check-operator-verification` or `verify-coverage` starts failing with "cannot read
.prawduct/project-state.yaml", fix that file's permissions or encoding (it must be UTF-8). The gate
was not being enforced before; now it says so.

**`gate-span-and-coverage-slips`**: If you run two Claude Code sessions in the same checkout, a session that changed nothing is no
longer asked for a reflection just because the other session committed. A session whose commit
touches a file it wrote is still asked, including when you commit that work yourself from a
terminal or with `!git commit`. A file it wrote is one its edit tools (Edit, Write, MultiEdit,
NotebookEdit) named, or one last written before the commit while it had a tool call or `!` command running: through
Bash, a delegate subagent or a background command. A file last written by someone else while
this session ran nothing is not its own. A commit left out this way is named on one line in the
Stop hook's output and recorded once as an `other-session-commit` observation that
`prawduct-hook stats` counts.
`update_gitignore` adds `.prawduct/.session-activity.json` to your `.gitignore` at the next
session start.

**`gitignore-contract-semantics`**: If your `.gitignore` has a rule like `.prawduct/` or `.claude/`, you will now be told that it hides
files prawduct needs committed, with the lines to use instead. Nothing edits that rule for you.
Session entries that such a rule already covers are no longer reported missing or appended again.

**`operator-verification`**: If your queue uses `## [VRF-NNN] title` headings it now works with no edits. If an unreadable queue was
ever reported as "empty", you will now see the real reason.

**`pre-dispatch-notice-one-owner`**: Inside an agent worktree, the snapshot notice now appears in the SessionStart context instead of on
Stop's stderr. Nothing else changes.

**`release-fragments-only`**: Move your change record onto fragments before your next PR. If `.prawduct/change-log.md`
still holds an entry that has not shipped, `check-releasability`, `cut-change-log` and the PR gate
(`check-change-log-entry`) now refuse with a `legacy-pending-entry:` line for each one, naming
`/prawduct:doctor`, and the PR gate no longer accepts a new change-log entry as a branch's record. Run it (check #22),
review the dry run, and apply: each unreleased entry becomes its own file in
`.prawduct/changes/`, and released history stays where it is. The session briefing's
`change-log-fragments-available` advisory now shows at `warn` until you do.

**`retire-chunk-status-shims`**: Replace `critic-begin --chunk 02` with `critic-begin --chunks 02` in any script or habit. A reader
of review facts should read `chunks` (falling back to `chunk` for facts written before v3.8.0).

**`test-evidence-no-stale-green`**: While `test-evidence record` is running, `test-status` prints **running** with the elapsed time and
an estimate from the last run, a worktree's first run included. Wait for it with
`prawduct-hook test-status --wait`, which exits 75 if its timeout passes first, rather than starting
a second run. If a `test-evidence record` refuses or is interrupted, `test-status` now reads
**stale (interrupted)** and names the attempt. It no longer shows the previous green, and a refused
first attempt no longer reads as no evidence. A run on another machine reads as interrupted once it
is three times the last run's duration old (at least 30 minutes). Run the suite through the
recorder, or ingest a whole-suite report, to get back to current. Ingesting a report of a run that
started before your latest edit still records it, but only as current for this session: a later
session or another worktree will run the suite again rather than trust it for a tree it never ran
against.

**`verify-coverage-stub-remedy`**: `prawduct-hook verify-coverage` on a repo with `coverage_required: true` still exits 1 while a
record attempt is in progress or after it was interrupted; the message now tells you to wait
(`prawduct-hook test-status --wait`) or to run the suite and record it, instead of asking for F4a
coverage fields.

**`verify-resolutions-lineage`**: After you switch branches, `/prawduct:critic verify-resolutions` now anchors on the checked-out
branch's own newest review, not the review the findings cache last named. A bare
`/prawduct:critic` also suggests verify-resolutions there when you are fixing that review's
findings. It also refuses up front
(exit 7) when your saved test evidence is stale or failing. Run your test suite, then run
verify-resolutions again. A repo with no test evidence at all is not affected.

**`testament-evidence-wiring`**: A repo with `.testament.toml` and a declared command that doesn't run testament sees one new
dismissable advisory. In every repo, the `--from-counts` refusal's wording changes; what it refuses
does not.

**`native-review-paired`**: On a development build of the plugin, each boundary (`cumulative`) Critic review also starts the
host's native `/code-review` at `high` over the same range, beside the Critic and never blocking it.
Its findings are listed in the review's `NEXT-ACTION`, and `prawduct-hook native-review show` prints
them. Set `native_review_pairing: false` in `.prawduct/project-state.yaml` to opt a repo out. Released
builds do nothing new. Every build's `.gitignore` contract gains `.prawduct/.native-reviews/`, so the
gitignore advisory asks once for `prawduct-hook update-gitignore`.

**`asks-last`**: When a turn needs you to decide, approve or supply something, those asks are now the last thing
in the turn. They appear under a **Needs you:** header after the one-line status close, not above
it, and they are repeated after the agent answers a Stop-hook block. The close keeps its labels,
and a turn with nothing for you still ends on the close. `prawduct-hook stats` gains a
`close-pointer` row under *observed only*, counting closes whose reason pointed "above" or
"below" instead of saying what the asks were.

**`bounded-cumulative`**: A repeat `/prawduct:critic cumulative` on a long-lived branch now reviews only what changed since
the branch's last clean boundary review, and says so when it dispatches (`Span: bounded from
<id>`). The PR gate is unchanged. Before a risky merge, `/prawduct:critic cumulative full` reviews
the whole branch again; a product that wants that every time can require it in its own process.

**`gate-clarity`**:

- **The Stop hook is faster on repos with a long review history.** The base-advance diagnosis no
  longer grows with the number of past reviews.
- **An `uncovered` verdict says why.** Both `check-cumulative-critic` and the Stop gate now print a
  `CAUSE:` line naming whether the base advanced, the branch's head changed, or uncommitted files
  are in the way. When uncommitted suite-coupled files are the cause, follow the remedy's
  `git stash push` route instead of running another review.
- **Syncing or switching branches no longer drags imported files into the Stop gate's demand.**
  The Stop gate judges the files this session wrote and names the ones it excused. The PR gate
  still requires review of the whole branch.
- **Readers of the test-evidence record should also read `changes_out_of_remit`.** Non-Python
  changed files now land there instead of in `changes_unjudged`. `changes_unchecked` still carries
  the same list under its old name, until a major release.

**`import-status-remove-block`**: `prawduct-hook plan import-status <plan> --apply --remove-block` no longer deletes chunk
definitions kept as `###` subsections under `## Status`. It now stops with
`refused: status-block-undelimited`, names the line of the first heading inside the section, and
writes nothing. To remove the block, add a `## ` heading between the checkbox list and the
subsections (for example `## Build Chunks`) and run it again, or delete the list by hand. If an
earlier run of this command already removed chunk definitions from a plan, they are in that
plan's git history.

**`pr-reviewer-fold`**: `/prawduct:pr` no longer runs a PR reviewer. A PR opens when Critic reviews cover the branch, and
two commands run in the flow: `check-pr-hygiene`, which stops the PR on a credential-shaped line
the branch adds (a fixture or documented example takes a `prawduct:allow prawduct/credential-shape
-- reason` comment) and warns when the change record closes an item the backlog does not know; and
`check-pr-body`, which holds the PR description to your repo's PR template when it has one. The
Stop hook no longer asks for PR-review evidence, and no longer calls `gh` at the end of a turn.
Files left in `.prawduct/.pr-reviews/` are unused and safe to delete. The managed ignore list
gains one entry, `.prawduct/.pr-body.md`: `prawduct-hook update-gitignore` adds it, and the
ignore-drift advisory names it until then. A session that was already
open when the plugin updated must be restarted before it can open a PR: its loaded skill text
calls commands that were removed, and they say so. `learnings-files --for-diff` and the cache
queries `affecting` and `created-since` are gone.

**`read-cost-review`**: `final` and `cumulative` Critic reviews now look at what a changed read costs: a lookup that walks
a growing collection for want of a key, index or bound, whole records or heavy fields fetched
where a few values are used, one read per item where one would serve. Such a verdict's title opens
`read-cost:`. It is a warning at most, where your data model or non-functional requirements state
a volume that makes the cost real, or the read runs on every request over a collection that
plainly grows, and it never blocks. If your data model states no volume for a store that grows,
expect an observation pointing you to the data-model template's new Access Paths section:
expected volume, how each frequent read finds its records, and which fields are heavy. Adding that
section is optional and nothing checks for it.

One known cost. In a blind test, reviewers carrying this check raised every planted read-cost
mistake and stopped raising a different real defect, a broken run command in a script the check
judged clean, which reviewers without the check usually caught. A file this check passes has not
been cleared of anything else.

**`review-round-cost`**:

- **A failing reviewer partial no longer costs the whole round.** When `critic-consolidate`
  refuses one, its message names the role and gives the remedy: re-dispatch that one reviewer.
  Follow it; do not start a new review, which is refused while the other partials are on disk.
- **Reviewers check their own partial.** They now run `prawduct-hook validate-partial` before
  returning, so a malformed partial is usually caught before consolidation. It reads the review
  from the partial's own path and exits 3 when nothing can check the file (the review already
  consolidated, or the file is keyed to another review); a reviewer stops there rather than
  rewriting a sound partial.
- **Telemetry readers:** `review-stats --json` is schema 12 and `stats --json` schema 4. Both gained
  the `waived_inherited` outcome, which neither acted-on count includes.
- **Getting an inherited failure waived without a round.** If your branch's base already fails a
  test, record the suite once in a clean checkout of the merge-base, for example
  `git worktree add --detach <dir> $(git merge-base HEAD <base>)` and then
  `prawduct-hook test-evidence record` there. The evidence store is shared by the clone, so the
  branch's next review, in any mode, waives a BLOCKING finding for that same failure itself, as
  long as your own tree's recorded run fails nothing new that no other finding names. The finding
  still shows on the record, marked waived and citing the base run. When a waiver does not fire,
  the finding's `not_waived` in `.critic-findings.json` says why. Record the base run before the
  review: a run recorded after it serves only later reviews, and a finding already raised clears
  through `verify-resolutions`. A repo whose base resolves to the `HEAD~1` fallback
  gets no waiver; set `base_branch:` in `.prawduct/project-state.yaml`.

**`reviewer-model-cap`**: On a session running a model stronger than Opus-class, Critic and PR reviews now run on
Opus-class instead of on the session's model, and `/prawduct:backlog` and `/prawduct:advisory`
run on Sonnet-class on every session. On a capped session every single-pass review, whatever its
mode, is handed by the Critic to one background reviewer, so `/prawduct:critic` returns before the
review lands: run `prawduct-hook critic-consolidate` before reading the findings, as after a
three-reviewer review. Sessions on Opus-class or below review exactly as before. `prawduct-hook review-stats`
gains a count of reviews that ran above the ceiling.

**`audit-guidance`**: Sessions close with one line instead of three paragraphs, and a turn that needs you ends with its
questions restated above that line. A close that cites the message itself as its record is no
longer sent back by the Stop hook; it is counted under "observed only" in `prawduct-hook stats`.
Agents delegate by default when it shortens the work, tell you how many agents and which models,
and keep the full test suite off delegates; `Delegation: off` in `project-preferences.md` turns
this off, and a `Delegation approval` row, if you have one, is no longer read. Agents now write
your rulings to `.prawduct/owner-rulings.md`; commit that file.

**`critic-trim`**: Critic reviews get shorter. A reviewer no longer files backlog-reconciliation, learnings
cross-check or "priors" notes, or a note listing the plan's mid-build decisions, and nothing is
rated NOTE: what used to be a note arrives as an observation, which gates nothing and needs no
disposition, so the closing line no longer asks you to answer observations. Record-lint results
(a missing declared deliverable, a learnings file over budget, a `governed_by:` gap) now appear
in the review as findings or observations recorded by consolidation itself, at the severity the
lint assigns; a review whose plan has no gradable chunk section records a blocking finding for
the deliverable check that could not run. A record-lint warning you accepted or filed is not
raised again until the result changes. Reviews recorded before this change keep their notes.

## v3.8.1

**If your product still records changes in `.prawduct/change-log.md`, move it onto change fragments now — the session briefing offers the move, and the next release is planned to accept fragments only.** Also in this release: a dated `revisit:` on a GitHub Issues backlog item now raises an advisory when it passes, and the Stop hook no longer sends back a turn that closes `YOUR TURN` or `COMPLETE` with `DO NOT CLEAR` — it records it instead.

**`retire-clear-verdict`**: A turn that ends `YOUR TURN` or `COMPLETE` with `DO NOT CLEAR` is no longer sent back by the Stop
hook. Each one is still counted, and `prawduct-hook stats` lists them under "observed only".
`stats --json` is now schema 3. An older plugin sharing the clone counts these firings as guard
refusals.

**`revisit-due-issues`**: If your backlog is on GitHub Issues, a dated `revisit:` on an open item now raises an advisory
in the session briefing once the date passes. Renew it with a fresh date, act on it, or close the
item. Items that already carry a past date will raise one advisory at your next session start.
Because the check now reads the backlog cache at every session start, a clone whose cache has
never been synced now sees the `backlog-cache-unreadable` advisory even with no norm citations;
`prawduct-hook backlog sync --repo <owner/repo>` clears it. Its wording changed, so an
earlier dismissal of it does not carry over.

**`change-log-fragments-advisory`**: If your product still records changes in `.prawduct/change-log.md`, the session briefing now says
so and offers to move it onto per-change files under `.prawduct/changes/`, so branches stop
editing one shared file (which conflicts at merge, or with `merge=union` can bring archived entries
back). You see a dry run first, nothing is written until you approve it,
and the move is one commit you can revert.

## v3.8.0

**Prawduct now needs Python 3.14 on every machine that opens a governed repo — install it before upgrading, or governance switches off for the session.** Also in this release: a build plan's chunks now show their state, derived from review facts, and a boundary review certifies only the chunks actually built; review evidence travels with the branch as git notes, so a second clone sees the reviews another clone ran; products can declare their own changelog, which the release cut writes from each change's consumer note; and fixes to the Stop and clear gates, flaky-test reruns, and plugin-skew notices.

**`changelog-list-notes`**:

- With `consumer_digest: layout: paragraphs`, a consumer note that starts with a list item now
  renders as a list under its label, instead of putting the first item on the label line as text.

**`clear-gate-telemetry`**:

- `YOUR TURN` + `DO NOT CLEAR` is no longer refused while a background task or a live Critic review
  is running. Name the work in the copy. With nothing running, the pair is still refused.
- `prawduct-hook stats` may report fewer `clear-reason` catches than before. Firings from sessions
  that changed nothing, and firings recorded before this release, are now unclassified.

**`block-append`**:

- When the Stop hook blocks a turn, its message now says to add only what the blocking items ask
  for, without repeating the answer. Write a closing block again only when the one above would
  now be wrong: an item faults it, or you must close `RUNNING` / `DO NOT CLEAR`.

**`crlf-preserve`**: In a repo whose `.prawduct/` files use CRLF line endings, `archive-change-log`, `cut-change-log`
and `migrate-change-log` now keep CRLF in the files they rewrite. On macOS and Linux they used
to convert those files to LF, so the diff showed every line as changed.

**`second-clone-evidence`**:

- In a second clone of your repo, a review that ran in another clone now counts the way it does
  there. Inference no longer asks for a `cumulative` the PR gate already considers covered, and
  `/prawduct:critic verify-resolutions` works on fixes to it. Run `prawduct-hook evidence sync`
  (or start a session) to pull the other clone's reviews in.
- `evidence status`'s no-note count now says it covers only this branch's commits.

**`briefing-banner`**: After a version rollback, the session banner now says `↓ Prawduct downgraded` instead of
announcing an update. A build plan that merged and is waiting for its
release no longer gets the "not a branch in this repo … Fix the frontmatter" line in the session
briefing. A plan that is not in the base branch's tree (committed only on an unmerged branch,
or not committed yet) and whose `branch:` names a branch that does not exist still gets it. `plan status` and `plan check-claims` now report that plan as
`unknown` rather than merged-unreleased.

**`build-stamp`**: Every evidence fact now records which plugin build wrote it when the plugin runs
from a git checkout (a dev or beta build), as `actor.build`. A marketplace install records none.
To compare builds of the same version, run `prawduct-hook stats --by-build`. The build sha now
travels with those facts wherever `evidence sync` pushes them, which is your product's own remote,
as the branch name already does. Contribution reports to prawduct are unchanged: they still carry
only the major.minor version.

**`chunk-state-table`**: A chunk now reads done in `prawduct-hook plan status` when a clean review's interval holds one of
your branch's commits whose subject carries the plan's scope and the chunk, `<type>(<scope>): …
(Chunk N)`, even if the review did not name it with `--chunks`. Before, such chunks stayed open,
`plan-backfill` refused the plan at release, and `archive-plan` stamped built work as unbuilt. If
your commit subjects do not name chunks that way, keep passing `--chunks`: touching a chunk's
Deliverables files does not count. A chunk reviewed over uncommitted work also stays done after its
branch is merged with a merge commit and deleted. Two merges still leave chunks open once the branch
is deleted, whether or not a review named them: a squash merge (the reviewed commits are on no
ref), and a fast-forward of a chunk whose only review was over uncommitted work (its anchor cannot
be told from the fork point). Nothing here closes them yet; merge with a merge commit, or keep the
branch until the release.

A `governed_by:` entry written as a bare path now reports a `governed-by-gap` warning when its
artifact has `## Direction` norms, the next time a review changes the plan. Write it as
`- artifact: <name>` with a `dispositions:` line per norm.

**`python-floor`**:

- **Every machine that opens a governed repo needs Python 3.14 or newer**, including repos that are
  not Python projects, because prawduct's hooks are Python. Install one so `python3.14` runs from the
  repo: `brew install python@3.14` or `uv python install 3.14`. Under pyenv, `pyenv install 3.14`
  is not enough where a `.python-version` pins an older version; also make 3.14 selectable there,
  e.g. `pyenv local <current> 3.14`. The error names any `python3.14` it found that would not run.
- Nothing else changes where `python3` already resolves to 3.14. Where it resolves lower, hooks
  re-run themselves under the 3.14 they find, at the cost of a probe and a re-exec per hook call.
  To avoid that, make `python3` resolve to 3.14 in the repo (for example a pyenv
  `.python-version`). `/prawduct:doctor` shows which case you are in.
- With no qualifying interpreter, the session opens with "PRAWDUCT GOVERNANCE IS OFF THIS
  SESSION", and no gate, review or briefing runs until one is installed and Claude Code restarts.
- If you record tests without a declared `test_command`, the pytest fallback still runs your
  invoked `python3`. Declaring `test_command` remains the robust choice.

**`session-authored-span`**:

- A session that only syncs (`git pull`, merging the base branch in, switching branches) is no
  longer blocked for a reflection or a Critic review of history older than the session. Code the
  session commits or leaves uncommitted fires the gates as before.
- Commits made by anyone after the session started still count when a pull, merge or checkout
  brings them in, including another session's in a shared checkout: the rule is by age, so a
  delegate's merged-back work is never lost.

**`stop-deferral-quiet`**:

- The `WARNING (deferred-boundary-review)` notice no longer appears in your transcript on
  turns that end normally. Nothing about when reviews are owed has changed: the boundary review
  is still required, and its gate blocks as before.

**`unloaded-tripwire`**: Run `/prawduct:doctor` once in each governed repo. It adds a SessionStart hook to the repo's
`.claude/settings.json` (commit it) that prints a warning when a session starts in a Claude Code
profile where prawduct is not installed, and stays silent otherwise. New repos get it from
`/prawduct:onboard`. Doctor also offers the updated governance anchor, which tells agents that a
missing Prawduct session banner means governance is off. On Windows without Git Bash the hook does
not run, and nothing warns.

To opt out, delete the one `hooks.SessionStart` group in `.claude/settings.json` whose command
starts with `: prawduct-unloaded-tripwire`. Then dismiss the `tripwire-missing` advisory with
`/prawduct:advisory dismiss`. A dismissal stays put through later syncs, but it is recorded per
clone, so each clone dismisses it once. Re-running `/prawduct:onboard` or `/prawduct:migrate` on
an onboarded repo does not add the hook back: both do nothing once `distribution: plugin` is
recorded. `/prawduct:doctor` Check #1 still reports the hook as missing and offers
`install-tripwire --apply`. Decline that offer, or it writes the hook again.

**`unmigrated-file-sync`**:

- A repo still on the pre-2.0 file-sync install now sees an advisory recommending
  `/prawduct:migrate` at session start. It is urgent while the legacy sync hook can still run at
  session start. Once migrated, the advisory stops firing.

**`chunk-proposal-silence`**: A `final` or `cumulative` Critic review that certifies no chunk while your plan still has open
ones now says so at the end of its `NEXT-ACTION:` line, naming the chunks and the `--chunks` flag
to pass. Before this, such a review left the chunks open without a word, and they were archived
as unbuilt at release. Commit subjects now name a chunk in any case, including
`<scope> chunk 01: …`. When a chunk's Deliverables are all bare file names (`page.js` rather than
`src/page.js`), the dispatch says only a commit subject can find it: write Deliverables paths
from the repo root.

**`consumer-digest`**: **Release notes now reach your own changelog.** Declare `consumer_digest:` with your changelog's
`path` in `.prawduct/project-state.yaml`. From then on, `cut-change-log --apply` writes each
release's fragment notes into it as a new section above your newest release, and keeps a copy in
`.prawduct/releases/<version>.md`. No other byte of the file changes, line endings included. The
cut never renames a heading, so a tool that dates or tags releases can run after it.
- Layouts: `paragraphs`, `bullets` or `by-type` (Keep a Changelog subsections), with a heading
  and an entry template of your choice.
- An optional headline goes in `.prawduct/release-headline.md`. Set `headline: required` to have
  the cut insist on one.
- The dry run prints the exact section, which you can paste into a release PR as its notes.
- Without the key nothing changes, except that the cut now says how to turn it on.
- Full reference: `/prawduct:methodology project-state`, under `consumer_digest`.

**`final-review-chunks`**: `/prawduct:critic` in `final` or `cumulative` mode partway through a plan (for example, an early
keystone chunk declaring `Critic mode: final`) now certifies only the chunks that were built, not
every chunk still open. If an earlier review marked unbuilt chunks done, `prawduct-hook plan status`
shows which fact certified each chunk. `prawduct-hook plan retract <chunk> --reason "<why>"`
reopens a chunk on the record.

**`flaky-rerun`**: When one test fails under load, `prawduct-hook test-evidence record --rerun-failed` retries only
the failures instead of the whole suite. A test that passes on retry is recorded as a flake, not
hidden in the green. With a declared `test_command:`, add a `test_rerun_command:` that takes
`{junit_xml}` and `{pytest_node_ids}` (`test_rerun_commands:`, one per entry, for
`test_commands:`). Flakes are judged against your branch's diff: under the default
`flaky_policy: warn`, a flake in a test the branch changed draws a Critic warning, and
`flaky_policy: block` keeps it failing. Reports that mark a runner's own retries
(`<flakyFailure>`, Maven Surefire's convention) are read the same way. `test-status`, the
session handoff and the PR body now list flakes.

**`host-seam`**: Nothing changes in a Claude Code session: the hooks print the same bytes and exit with the same
codes. One edge case moves: if `CLAUDE_CONFIG_DIR` holds a literal `~`, the banner now expands it,
as the rest of prawduct already did. Host adapters set the new `PRAWDUCT_HOST` variable in their
hook registration. Leave it unset under Claude Code, because an unrecognised value makes the Stop
hook block until it is fixed.

If your plugin is a git checkout you advance in place, update it while no session is ending a
turn. A Stop that runs while the files are mid-swap, an old `prawduct-hook` with the new `lib/`
or the reverse, can lose that turn's Stop deferrals and one clear-verdict block. A marketplace
install swaps the whole tree at once and is not affected.

**`scope-record-no-clock`**: The worked pytest producer in `docs/test-report-contract.md` no longer writes the optional `at`
field, and the contract now says why. A clock read in `pytest_configure` happens outside any test,
so a result cache that refuses to reuse clock-reading tests charges it to every test in the run. If
you copied the producer, you can drop `at` from yours too: the JUnit report's own `timestamp` says
when the run happened. Records that still carry `at` read exactly as before.

**`stub-not-built`**: Right after `prawduct-hook plan new`, `plan status` no longer shows the change-record chunk as
`built`, and a first `/prawduct:critic` review no longer proposes it. That chunk now reads as built
once its fragment's narrative or consumer note is written and committed. A `final` or `cumulative`
review now proposes a chunk from a commit subject only when that subject carries the plan's scope,
for example `feat(<scope>): Chunk 02 — …`. When it leaves one out, `critic-begin` prints a
`PRAWDUCT NOTE` naming it, and `--chunks` declares it.

**`testament-cacheability-advisory`**: If your tests run through testament, the session briefing can now tell you which causes keep
your test results from being cached, and how many tests each one alone is blocking. For each
cause you either fix it, or declare it expected in testament's configuration so it stops being
reported. Dismissing the advisory hides it until the set of causes changes. Nothing changes for
repos that don't use testament, or until a testament release writes the snapshot this reads.

**`branch-claimed-plan-no-fallback`**:

- A build plan whose frontmatter declares `branch: X` is no longer the active plan on any other
  branch, even when `active_build_plan` names it or it lives at `artifacts/build-plan.md`. A plan
  declaring no `branch:` resolves exactly as before.
- After a branch-declaring plan merges on gitflow there is no pointer step: the plan stays live
  and inactive until the release archives it.

**`chunk-status`**:

- `prawduct-hook critic-begin --chunks 01,03` names the chunks a review certifies (comma list,
  repeatable; omitted, the review certifies exactly the code-derived proposal); `--chunk` stays as
  a one-element alias for one release. The review fact carries `chunks`, `chunks_proposed` and
  `chunk` (= `chunks[0]`, one release, for old readers). An id the plan does not declare is refused
  (`unknown-chunk`, exit 1); an id outside the proposal is recorded with a `WARNING:` note.
- New fact kind `chunk-imported` (observational for coverage; authoritative for chunk completion).
  New subcommands: `plan status [<path>] [--json]`; `plan import-status <path> [--apply]
  [--remove-block]` (MG2 — the block is removed only on request, because the imported facts reach
  another clone only through the notes transport that ships in this same release (`evidence sync`;
  see the evidence-transport entry); refusal codes in `api-contract.md`); `plan check-claims [--json]`
  (outcomes `exists` / `release-pending` / `missing`; a merged plan retained for release is
  release-pending, not a defect).
- Build-plan frontmatter gains `dropped:` — a block sequence of `- <id>: <reason>`; a reasonless or
  unparseable entry leaves the chunk open with the cause in `plan status`'s `reason` column.
- The Stop hook no longer reads `project-state.yaml` `build_plan.chunks[].status` (ST7) or counts
  boxes; it arms when the checkout is bound to a live plan or the binding is broken. On a short
  plan, commits whose subject names `Chunk <id>` (or touch the chunk's deliverables) are what make
  it the last chunk; a git-derived signal can arm the gate, never disarm it.
- `test-evidence record` from a scratch worktree now appends a `test-run` fact with
  `narrowed: true` and `ceiling` to the shared store and writes no per-worktree JSON; a narrowed
  fact never vouches for the suite. `test-status` lists those runs by tree after its verdict line.
- The `unticked-committed-chunk` briefing token is retired; its successor is `built-not-done`
  ("built, not done — run the Critic"), printed at `/clear` and by `handoff preview` for the
  bound plan's chunks that are committed but not yet certified.
- Template: `## Status` leaves `templates/build-plan.md`; a minted plan carries none. Prose: the
  rule lives once in `methodology/planning.md`; the digest, the template and the skills reference
  it. `work_unit.live_declarations` is public (`_live_declarations` aliased one release).
- Briefing and handoff: a finished bound plan stays visible as active work with `Resume: finished`
  (it no longer falls back to project-state WIP); `**Current chunk**` names the first open chunk.
  The staleness scan's "project-state.yaml has a completed build plan" check is retired with the
  key it read.
- `lifecycle-repair`'s `plans_to_review` now names chunks committed on the plan's branch that no
  review has certified (`Chunk <id>`), and names a plan whose built state git could not report with
  the cause (`unavailable`) instead of listing nothing; an open chunk with nothing built is no
  longer reported.
- `record-lint` grades every chunk the review names: `chunks_graded` (list) joins `chunk_graded`,
  which is the single id or null when several.
- `plan_archive.unbuilt_at_archive(plan_path, *, repo_dir, facts=None)` replaces the content-taking
  form; `unbuilt_at_archive:` is stamped from the open chunks. `plan status --json` carries
  `built_unavailable` (null when git answered).

**`evidence-transport`**:

- Three new commands. `prawduct-hook evidence ingest [--all]` reads the ref into the store
  (session start runs it bounded to the branch). `evidence sync [--no-push]` fetches, merges,
  ingests and pushes the ref; `/prawduct:pr create|update` runs it after the branch push, and a
  failure there is reported without blocking the PR — `evidence status` then shows
  `N note commit(s) not yet pushed` (or, when no push from this clone has ever landed,
  `N note commit(s) never pushed from this clone`) until a sync succeeds. `evidence configure --apply` adds the
  notes fetch refspec (a pattern, `+refs/notes/prawduct*:refs/notes/<remote>/prawduct*`, so a
  plain `git fetch` keeps working while the remote has no notes yet) and `notes.rewriteRef` to the
  clone's `.git/config`, so a plain `git fetch` brings
  the remote's notes into a tracking ref that the next session start or `evidence ingest` reads, and an amend or rebase keeps them; `/prawduct:doctor` offers it and
  `/prawduct:onboard` runs it. Exit codes are in `api-contract.md`.
- Facts fetched from the remote feed this clone's coverage gates exactly as locally written ones do;
  the trust decision and its limits are recorded in `security-model.md` beneath the egress site.
- Exit codes: `evidence list` with a bad flag and an unknown `evidence` op now exit 2 (usage), not 1
  — every `evidence` op shares one router and one convention (0 ok / 1 failure / 2 usage); a script
  that branched on 1 for those two cases needs the change. Recorded as a departure from
  additive-first in `api-contract.md`.
- To undo transport in a clone: `git config --unset-all remote.<remote>.fetch '^\\+refs/notes/prawduct'`,
  `git config --unset notes.rewriteRef`, `git update-ref -d refs/notes/prawduct` (and the tracking
  ref `refs/notes/<remote>/prawduct`); on the remote, `git push <remote> --delete refs/notes/prawduct`
  — the ref carries findings text and file paths, so deleting it there is the only way to retract them.
- `stats` and `contribute` count ingested reviews beside native ones, so two contributing clones
  double-count at the collector — a known defect, #1058, not intended behaviour.
- A shallow or single-branch clone (CI's default checkout) has no merge base, so a bounded ingest
  reads nothing and session start says nothing: run `evidence ingest --all` there, or fetch the base
  branch first.
- A fresh clone has an empty store: it shows a branch's coverage after one `evidence sync` run, or after
  `evidence configure --apply` plus a `git fetch` and a session start, with
  that branch checked out.
- Reviews of uncommitted trees count only in the clone that holds the tree; the boundary
  `cumulative` is committed, so the PR gate's verdict is identical in every clone.
- `stats` and `contribute` read the store, so reviews ingested from another clone count there too.
- `plan status` prints a `lifecycle:` line and `--json` gains `lifecycle`; `--probe-pr` asks GitHub
  for a merged PR when git alone cannot tell (never run by a hook).
- `plan check-claims` now judges a claim by the plan's observed lifecycle, so a `working-branches:`
  entry missing while the integration branch is still in progress reads `missing` (exit 1) where
  it was `release-pending`, which can flip a consumer's `/prawduct:doctor` check #24 line.

**`merged-plan-chunk-state`**:

- A build plan whose branch the merge deleted now reads its chunks as done from the base's
  history. The session-start staleness line "has chunks left and declares `branch: X`, which is
  not a branch in this repo" stops firing for such a plan once its chunks are certified; it
  still fires for a merged plan with a chunk no review certified, which `lifecycle-repair`
  names.
- `plan status` reason text for an unplaceable commit changes shape when the branch is gone:
  "its commit is not on `develop` (`feature/x` is on no local or remote branch, so the base it
  merged into is asked)".

**`plan-archive-scope-name`**:

- `prawduct-hook archive-plan` (and `plan-backfill`, which archives through it) now writes
  `archive/<name>-<scope>.md` for a plan whose filename does not carry its scope, for example
  `build-plan.md` with scope `demo` becomes `archive/build-plan-demo.md`. Plans already named
  `build-plan-<scope>.md` archive under their own name, as before.

**`review-stats-dispositions`**:

- `prawduct-hook review-stats --json` is `schema_version` 9. It adds a top-level
  `dispositions` header and a `dispositions` block on every stat block (`joined_reviews`,
  `unjoined_reviews`, `by_outcome`, `answered`, `acted_on_rate`). No key was removed, and
  `actionable_rate` keeps its meaning.
- The human line leads its yield figures with `acted on N% of M answered blocking/warning
  findings, U undispositioned (J of R reviews joined)`, and the old `actionable` figure now
  reads `severity-actionable`.

**`refusal-reasons`**:

- `prawduct-hook stats` prints a `stop reasons` line per clear gate, and `--json` is
  `schema_version` 2. It adds `stop_blocks.by_gate_reason`, `stop_blocks.verdicts` and
  `guard_refusals.by_guard_reason`. No key was removed.

**`untracked-verbatim-commit`**:

- `critic-begin` can print a `PRAWDUCT NOTE` naming untracked files in the reviewed tree. If they
  belong in the commit, commit with `git add -A`. If not, exclude them and re-dispatch before the
  review runs.

**`work-unit-binding`**:

- The `active_build_plan` pointer and the `artifacts/build-plan.md` default path are deprecated.
  They are served only in a legacy window, for a repo in which no live plan declares `branch:`, and
  only for a plan that itself declares none. The `plan-unbound-legacy` advisory fires there and names
  the migration: `prawduct-hook plan bind <path> --branch <name>`.
- The window closes no earlier than two minor releases later, and only after
  `plan-unbound-legacy` has fired on no known consumer for a release.
- A detached HEAD now binds nothing: a checkout that resolved a plan by branch name or pointer
  before resolves to none, and gates keyed to the plan do not arm there.
- `closed-by` is validated: a branch name or an unknown `scope:` value is refused where it is written.
- A fragment whose scope near-misses a plan's is refused where it is read.
- Base-branch resolution for the gates, `check-cumulative-critic` and the PR payload consults the
  bound plan's `base:` first (then the repo's `base_branch:`, then the remote default): a stacked
  branch whose plan declares `base: feature/A` reviews against `feature/A`, not the integration
  branch. A plan declaring no `base:` resolves exactly as before.
- `verify-chunk-refs` with a chunk named but no plan bound, or a broken binding, exits 1
  `cannot-verify` instead of a false 0; with no chunk named on an unbound checkout it prints `ok`
  with the reason.
- `critic-begin` records `scope_chosen_by` as one of `binding`, `legacy-pointer`, `legacy-default`,
  `explicit-args` or `none`; `branch-name` and `not-resolved` are no longer written, and history
  that carries them still reads. A consumer filtering on `binding` alone misses every
  legacy-window and every unbound review.
- `prawduct-hook plan resolve --json` carries `case` and `base` beside the Binding's other keys. The
  `core.resolve_build_plan_path` and `buildplan_refs.resolve_branch_plan` shims are removed, not
  kept for a release.

## v3.7.2

**Products can now record each change as its own file, so parallel branches stop colliding over `change-log.md`; `/prawduct:doctor` offers the move.** Also in this release: a `tidy-available` advisory and `git-tidy` clean up merged branches and dead worktrees only on proof nothing is lost, the alignment pass judges whether the goals under the work are grounded, record-lint reports surviving copies of a retired claim, and a 57-item backlog burndown that retires the `Type: trivial` Stop gate.

**`network-git-budget`**:

- `git-tidy`'s fetch, `ls-remote`, `push --delete` and `gh` calls now wait up to 60 seconds,
  instead of 15, before counting as failed. Set `PRAWDUCT_GIT_TIMEOUT` above 60 to allow longer.
  Setting it below 60 now shortens only local git calls.

**`git-hygiene`**:

- A repo with merged branches or dead worktrees sees one new advisory at session start,
  `tidy-available`. It changes nothing until the owner approves the dry run. Dismissing it holds
  until the set of removals changes. To turn it off, set `Branch cleanup: off` in
  `project-preferences.md`.
- `/prawduct:pr` merge now deletes the merged branch and its remote copy itself, and it works
  from a linked worktree. A local branch holding commits the merge did not take is kept and named.
- An environment branch kept level with `main`, such as `staging`, reads as merged. List it in a
  `Long-lived branches` row, and the dry run's note says so when it sees one.
- The online dry run fetches with `--prune` and calls `gh pr list` against the product's own
  repo. Without `gh`, remote deletions are listed as unchecked and not performed.

**`retired-claim-survives`**:

- A new record-lint check, `retired-claim-survives`, reads `Retires:` phrases (`docs/norms.md`
  § Anatomy). A repo that declares none sees only a new zero in the review fact's `record_lint`
  counts. A repo whose norms already carry a `Retires:` line with quoted phrases gets a WARNING
  for each surviving copy at its next boundary review. Rewrite each one, or waive a quotation
  with `prawduct:allow prawduct/retired-claim-survives -- <reason>`.
- When `backlog_service_repo` is set, the check also reads every open issue from the local cache.
  A cache that was never synced, or cannot be read, reports `retired-claim-survives unchecked`
  until `prawduct-hook backlog sync` runs.

**`backlog-burndown`**:

- The `Type: trivial` Stop gate is retired. `trivial` remains a chunk type the Critic reviews: a
  rationale the diff contradicts blocks, and a missing one is a warning.
- `stamp-merged` and `regen-views` are removed. Both had been inert no-ops and were never
  registered in a shipped `hooks.json`, so nothing that ran them did anything. That is why this
  removal ships outside a major release.
- Backlog writes by id (`comment`, `update`, `status`, `link`/`unlink`) refuse a target that is not
  this repo's own tracker (`foreign-target`), as `file` already did.
- New advisories: a missing handoff note under an active plan (at Stop), an oversized evidence
  store, and a deferred backlog archive. A Stop that blocks now also prints the non-blocking
  advisories.
- The session Critic gate now sees work the session already committed, not only uncommitted work.
- A release plan's `withheld` row may name an Issues blocker (`#N` or `owner/repo#N`).
- A short plan's Stop gate credits a review to a chunk only when the review was dispatched for
  that chunk, so a Stop can now ask for a chunk review it used to waive.
- A short `repo#N` stored in an issue body (such as `superseded_by`) no longer resolves; stored refs
  must be fully qualified (`owner/repo#N`).
- `import` refuses the whole set before writing when any facet label is over 50 characters, and
  names each offender.
- Product-code detection works by exclusion, so repos in languages that were not listed before
  (C#, PHP, TSX and others) now get the product-code nudges.
- The Critic warns when a chunk declares an Exposed API the contract artifact does not describe.
- `test-evidence record` warns, naming untracked files a review cannot cover.
- "Green is evidence" now also fires on new code that no test mentions.
- A quoted `#` in a `test_command` or other block value no longer cuts the value short.

**`goal-grounding`**: Plans now say in their Goals response line whether any goal they rest on is ungrounded, and a
product goal you answer with a hedge ("maybe others later") is kept as an open question with a
revisit trigger instead of being settled for you. Expect an occasional one-sentence flag before a
plan when much rests on an audience or ownership question nobody has answered, naming what it
costs to leave open (you can still defer it), and a one-line
note when work moves the product away from what its brief says (more users, public exposure).

**`change-log-fragments-wave-2`**: Products can now record each change as its own file in `.prawduct/changes/` instead of editing the shared `change-log.md`, so two branches no longer conflict over the change record. New products start that way. For an existing product, `/prawduct:doctor` offers the move and makes it with your approval, as one revertible commit. Entries with no type need one `--default-type` you choose, and the dry run shows every guess first. An entry that recorded several changes under one header becomes one change each, and the dry run names any that the old log never showed as pending. On a trunk-based product that tracks versions, each PR cuts its own change record into the archive as it ships. Once a product records fragments and has nothing pending in the old log, prawduct now advises *removing* the `.prawduct/change-log.md merge=union` line it used to ask you to add, because union merges can bring archived entries back. The migration refuses until `.claude/settings.json` pins prawduct v3.7.2 or later, since older readers do not see fragments. In a product that gitignores `.prawduct/`, the PR's change-record check reads the fragment from disk and asks you to confirm it by hand.

**`payload-fragment-closes`**: In products that record changes as fragments, the PR reviewer now checks that every item a fragment's `closes:` list names is really closed.

**`change-log-fragments`**: Prawduct records its own changes as one file per scope in `.prawduct/changes/` and ships them with a
new release command, `cut-change-log`. Every reader still accepts the single-file
`.prawduct/change-log.md`, so nothing changes in your repo until you choose to move it onto fragments
(see the change-log-fragments-wave-2 note).

## v3.7.1

**Before building, the agent now aligns with you on goals — all its questions in one batch, up front — and the boundary review judges the work against them.** Also in this release: opt-in anonymous stats, the governance anchor moves to `AGENTS.md`, a new `clear-reason` Stop gate, and field fixes to `backlog file`, inline norm fields and test-evidence counting.

**`requirements-alignment-w2`**: **the boundary review judges the work against its goals.** The
Critic's boundary review reads the plan's Goals and the brief's near-term goal and North Star, not
only the chunks. Work that drops or changes a goal you stated is BLOCKING, and a goal still marked
as the agent's inference is a WARNING naming it. Decisions the agent made mid-build reach you in
one note, and from there in the PR description. The product brief is rewritten in place when it
changes, rather than appended to, and an inference keeps its mark until you confirm it.

**`critic-tree-unchanged`**: **a Critic review whose working tree changed while it ran is
refused at consolidation.** `critic-begin` records the tree, and `critic-consolidate` names any
paths that changed outside prawduct's own session files. Since you may legitimately keep working
while a review runs, the main session can accept the review with
`--tree-changed-by-builder "<reason>"`. That attestation is recorded on the review and shown to the
PR reviewer. The hooks never pass it, so a session that edits after an unconsolidated review is
blocked at Stop until it attests.

**`empty-verify-rounds`**: **fewer verify rounds with nothing to verify.** A review that a later
boundary review will cover is no longer bought twice: chunk inference answers `deferred` on an
uncommitted cumulative-final last chunk. A verify pass can now confirm an observation fix by its
`O-n` id. Observations in a verify pass must name the prior finding they judge, so the pass no
longer starts a fix → verify → new-observation loop.

**`delegate-isolation-dispatch`**: **ad-hoc delegates run in a harness-isolated worktree.**
`methodology/delegation.md` now dispatches them in the background with `isolation: "worktree"`
instead of pointing an agent at a worktree path. The old way did not hold, because shell `cd`
does not persist between calls, so the delegate's commits and reviews landed in your checkout.

**`consolidate-trigger`**: **`review-stats` shows which path consolidated each Critic review**
(`consolidated_by`: `subagent-stop`, `explicit` or `session-end-backstop`; report schema 7 → 8). A
dead SubagentStop hook now shows up as `subagent-stop 0` in a routine report.

**`telemetry-aggregate`**: **`prawduct-hook aggregate-stats` pools stats across the products you
name**, plus contributed reports from bundle files or the public collector (`--collector`).
Results are per plugin version and never pooled across versions. Every contributed line is
re-checked against the allowlist.

**`field-bugs-2026-10`**: **three fixes from the field.**
- A product that ships its own Claude Code plugin at `plugin/` can record reviews again. It was
  mistaken for a prawduct checkout (#959).
- `archive-plan` and `plan-backfill --apply` archive a plan whose frontmatter says
  `lifecycle: active` (#809).
- `prawduct-hook stale-plugin-caches` lists prawduct cache versions no install uses, with sizes
  and a delete command for each, and deletes nothing itself. `/prawduct:doctor` relays it as a
  recommendation (#321).

**`transfer-pruned-trees`**: **a garbage-collected review tree no longer makes the base-advance
transfer "could not run".** Candidates git no longer holds are dropped before any diff (#956).

**`norm-inline-why`**: **a norm field written inline after the bold statement counts as a
field** (#1011): for example, `- **Statement.** Detail. *Why:* reason.` Ratified norms written
that way no longer read as missing, and `norm-registry-unratified` stops saying no norms exist. A
roadmap bullet saying `Status: blocked` stays a roadmap item.


**`backlog-file-path`**: **`backlog file` writes only to this repo's own tracker.** A `--repo`
naming any other repo is refused (`foreign-target`) before anything is sent, attended or not, so an
agent can no longer file an issue under your GitHub name into someone else's project. Reporting a
bug in prawduct itself stays `file-upstream`, which shows you the exact bytes first. Three smaller
fixes on the same path: a `--source`, `--area` or other facet value too long to become a GitHub
label (50 characters) is refused up front, naming the flag, instead of failing as a bare 422, and
`update` now refuses it before writing anything rather than after the title change lands; a label
that already exists under different capitalization (`source:Review`) is reused instead of
failing the write, and `reconcile-labels` no longer reports it as a foreign label; and a successful `file` now prints `filed <id>: <url>` first, with each lint
line marked advisory, so it no longer reads as a refusal that tempts a duplicate re-run.

**`upstream-intake-enumeration`**: **triaging upstream bug reports now says how to list them.**
The receiving-side steps in `/prawduct:report-bug` name `cache-query unstaged` as the list behind
the `untriaged-upstream-reports` advisory, and warn that `backlog list --untriaged` cannot show a
filed report (every report carries a provenance block, which puts it in scope).

**`post-discovery-friction`**: **a fresh `project-state.yaml` no longer starts near the
size ceiling.** The template carried about 20 KB of comments explaining optional keys, so one
discovery tripped the oversized-state advisory. That reference now lives in the plugin
(`/prawduct:methodology project-state`), and the template keeps a one-line hint per key. In
repos already onboarded, the advisory now says those copied comment blocks can go; nothing is
rewritten for you. The first session after an onboarding discovery also opens better: onboarding
leaves a forward note saying planning is next, and the briefing says plainly when a handoff has
no forward note instead of offering it as context. The methodology skill now states that the
bare `methodology/`, `templates/` and `docs/` paths in its guides are relative to the plugin
root.

**`agents-md-anchor`**: **the governance anchor moves to `AGENTS.md`, and `CLAUDE.md` imports
it.** `AGENTS.md` is the file every agent host reads, so a second host (Codex, #928) gets the same
anchor. A new onboard writes the anchor to `AGENTS.md` (appended if the file exists) and a
`CLAUDE.md` that is exactly `@AGENTS.md`; an existing `CLAUDE.md` keeps its own text, with the
import in the old anchor's place. Already-onboarded repos: `/prawduct:doctor` Health Check #4
now reports `legacy-layout`, and `prawduct-hook reanchor --apply` moves the anchor after showing
each file's exact bytes. Nothing is rewritten without `--apply`. Root `AGENTS.md` is now
governance-protected like root `CLAUDE.md`. **Rolling back** to an earlier release: don't apply that
release's anchor repair. It reads only `CLAUDE.md`, reports the anchor absent, and would add a
second, older copy, while the `AGENTS.md` anchor keeps loading through the import.

**`self-citing-clear`**: **a new Stop gate, `clear-reason`, refuses a `SAFE TO CLEAR` whose reason
is the message itself**, such as "the questions are in this message". A clear deletes the message,
so write the findings to `.prawduct/.handoff-notes.md` and give that as the reason, or name the
commit, file or issue that holds them. A reason like "nothing changed in this turn" is unaffected.

**`requirements-alignment`**: **before building, the agent aligns with you on goals, all at
once and up front.** For any substantive request it takes one of four responses and says which:
proceed; proceed citing a backlog item or spec; ask its questions in one batch; or hold up when it
cannot yet form a reading worth correcting. Once the build starts it decides on its own, durable
choice first, and stops only for high stakes. Build plans now open with **Goals**, which replaces
Requirements Confidence. The owner's words are kept separate from the agent's inferences, written
as plain prose rather than `[ASSUMPTION]` tags; older plans are still accepted. The product brief
states a near-term goal and a North Star, and discovery asks which qualities of an example you give
matter. Principles 6 and 20 and the session digest now carry the same guidance.

**`telemetry-stats`**: **`prawduct-hook stats` shows what governance cost and caught, per plugin
version.** It reads this clone's evidence store and reports:
- **cost:** review rounds per piece of work, measured review time (a reviewer's self-estimate is
  never added to it), verify rounds that found nothing and confirmed nothing, re-reviews of
  unchanged code, Stop-hook blocks per session and by gate, and guard refusals;
- **benefit:** findings by severity and what became of them (fixed, filed, accepted, waived),
  blocking findings fixed by goal, and red recorded suite runs.

The Stop hook now records each block, and each session start is recorded too, so block rates are
available from now on. `/prawduct:janitor` reads the report. Nothing leaves your machine unless
you opt in to contribution (below).

**`telemetry-contribution`**: **you can contribute anonymous stats to help improve prawduct, and
it is off unless you opt in.** A new `Stats contribution` row in `project-preferences.md` reads
`never` by default; `/prawduct:janitor` asks once whether you want `ask` (you approve the exact
bytes of every send) or `always`. `prawduct-hook contribute` shows exactly what would be sent:
weekly, coarsened numbers from a public allowlist, with no names, paths, branches, text or
identifiers. Reports go to prawduct's own collector, whose daily bundles are public. `prawduct-hook stats` now
counts base-advance transfer grants apart from guard refusals, because a grant saves a review.

**Fix:** a `test_command` or `test_commands` entry ending in a quoted argument (for example
`node --test 'dir/*.mjs'`) is read intact. It used to lose its final quote and crash
`prawduct-hook test-evidence record`. A command that cannot be split is now refused before any suite
runs.

**`learnings-migrate-punctuation-930`** (#930): **`learnings-migrate` no longer rewrites lines
it had no reason to touch.** After removing a pointer it tidied every line in the file: it deleted
the space before punctuation (fusing commands in code blocks) and stripped trailing spaces
(dropping Markdown hard breaks). Only the lines a removal changed are tidied now. A metadata comment
in the middle of a line no longer joins two rules, and the last line of a section keeps its
trailing spaces.

**`junit-unreached-963-strip-code-966`** (#963, #966): **a JUnit report's tests are counted
wherever they sit.** `test-evidence record` used to skip any `<testcase>` or suite under a wrapper
other than the root, such as a `<testsuites>` nested inside the root by a merged CI report, so a
failure there recorded a passing run. It now reads through any wrapper. A suite with no tests
that sits inside a suite that has them (one that died before emitting any) now counts too; v3.2.3
left that case at zero. Separately,
`learnings-migrate` no longer removes the space before punctuation inside a code span that shares a
line with a removed pointer.

**`field-bugs-790-813-765-915`** (#790, #813, #765, #915): **four fixes from the field.** A `#` inside a quoted top-level
`project-state.yaml` value (`key: "…"`) is kept rather than read as the start of a comment, so an
answer that cites an issue like `"ratified (#774)"` reads back whole; list items and nested values
are not covered yet. The api-versioning advisory now counts a decision recorded under
`design_decisions.api_versioning_approach`, as `/prawduct:doctor` already did, instead of nagging
until you also set the top-level `api_versioning_decided`. The change-log tag examples use the
build-plan template's work-named `scope=` instead of a version, matching how plans are named.
`/prawduct:migrate` checks that the plugin will load for the repo before it removes the framework
files, and says so when it will not.

## v3.7.0

**Prawduct's prompts are rewritten for Opus 5.5, every learnings rule is one line under a `core.md` cap only you can raise, and a chunk you committed before its review gets a chunk review instead of a full bundle review.** Thirty-four scopes since v3.6.1, counting release housekeeping. Three changes you will notice in an ordinary session. First, the session digest, gate output, review prompts, methodology guides and skills are shorter and plainer, and they tell the model to take the next step rather than announce it; each `final` or `cumulative` Critic reviewer loads about 7,800 fewer tokens. Second, a learnings rule is one line of at most 250 characters, and a corpus over the new limits does not break: it stops growing until you compact it with `prawduct-hook learnings-compact`. Third, a mid-plan `/prawduct:critic` reviews only what has not been reviewed yet, and the reflection and Critic gates wait while a turn closes `RUNNING` and `DO NOT CLEAR`. SessionStart and Stop also stop slowing down as a repo's review history grows. Three gates are new in this release: `learnings-rule-too-long`, `learnings-rule-body` and `clear-verdict`.

**`opus-55-w1-always-on`**: **the always-loaded guidance is retuned for Opus 5.5.** The session
digest now tells the model to take the next step when it can, instead of ending a turn to announce
it, offer to continue, or list decisions it could make itself. Its closing-the-turn rules and four
other bullets are shorter and plainer. A mid-chunk tangent lists delegation last, for when a
parallel track shortens wall clock without colliding with your files. The stance bar "verify your
own work before done" is now "show evidence for done". Newly scaffolded
`.claude/rules/learnings/core.md` files open with "apply a rule where it bears; cite it where it
changed what you did". Existing repos keep their current header, and it still lints clean.

**`opus-55-w2-hook-gate-text`**: **gate and review output is shorter and plainer.** The
NEXT-ACTION line after a review states the decision, the command and the cost, without capitals
or re-argued rules. When the Stop hook blocks, the waiver recipe appears once, after the list of
blockers. It writes one `.gates-waived` object holding the blocking gates' keys plus any waivers
already in the file; drop the key of any gate you can satisfy. Previously each blocker printed its
own `echo … >` line, and running two kept only the last. The session briefing's advisory relay
now says to carry on with what you asked after relaying.

**`opus-55-w3-review-machinery`**: **the Critic and PR reviewer prompts are retuned for Opus 5.5.**
The PR reviewer now reports every release-readiness defect at its severity. It no longer
withholds one because acting on it would cost a review round. Accepting stays the default, and it
costs nothing. The Critic reviewer no longer gets depth coaching by work size, or a warning
against inventing findings. Reviewers no longer read copies of rules their protocol already
states, issue numbers and dates, or harness-version notes. Critic review routes load
570 to 1,330 fewer tokens, depending on the route. The builder's `/prawduct:pr` skill is about 1,400 words shorter, with a
plainer register. The Critic now applies a norm departure as BLOCKING wherever a product has
*adopted* norms, as `norms.md` § Severity defines them. It used to say "ratified".

**`opus-55-w3b-review-cycle-split`**: **each `final`/`cumulative` Critic reviewer loads about 7,800 fewer tokens** (`chunk` and `verify-resolutions` reviews are unchanged). The
reviewer-facing half of `review-cycle.md` (the chunk-type selector and the final-mode cross-checks)
is now `skills/critic/cross-checks.md`. The builder's lifecycle stays in `review-cycle.md`, which
reviewers no longer load. The coordinator's dispatch steps are now `skills/critic/coordinator.md`,
which only the coordinator reads. No review instruction changed wording.

**`opus-55-w4-methodology-templates`**: **the methodology guides and artifact templates are
retuned for Opus 5.5.** The guides no longer license ending a turn with work in hand: a chunk
boundary ends the turn only when the plan is done, the next chunk needs you, or the cycle has
reached what one review covers. The builder is no longer told to scrub its own diff while the
Critic runs, or to redo a delegate's sweep; a delegate's brief asks instead for the output that
shows the work complete. Delegation is no longer the default for tangents. Chunk shape, file-list
deliverables and phase choreography are advice rather than rules.

**`opus-55-w5-operational-skills`**: **the operational skills are retuned for Opus 5.5**
(backlog, doctor, janitor, migrate, onboard, runbook and the smaller skills). They lose incident
stories, version pins and second copies of facts that have a home elsewhere. Every command, gate
and ordering stays. `/prawduct:backlog pick` ranks by value per effort and flags unassessed items;
it no longer prints a numeric score. The janitor's neglected-hygiene check (Backlog Health check 5)
now runs on the Issues backend too, over `in-progress` items whose working branch appears merged.
The runbook skill and template drop an overstated evidence claim and a dated hallucination rate.

**`opus-55-w6-reference-docs`**: **the reference docs are retuned for Opus 5.5**
(`runbook-authoring.md`, `norms.md`, `waivers.md`, `test-report-contract.md`,
`governance-telemetry.md` and `discipline.md`). The runbook guide no longer overstates the evidence
for short procedures, and states its rejection criteria as the bar a finished runbook meets
rather than as passes to re-run over your draft. Dated model statistics and research history give
way to the rules they supported. `norms.md`'s enforcement table now points at § Severity, where
BLOCKING is scoped to *adopted* norms, instead of restating it as "ratified". `waivers.md` says
plainly that there is no region form. A whole-cycle coherence pass corrected seams between the
waves: the chunk-boundary review rule now allows for a short plan's single boundary review, and
stale pointers and restated facts in the Critic, backlog, doctor and janitor text agree with their
homes. The methodology index no longer asks for a validation pass between artifact phases, and three
Critic reviewer directives lose their capitals. No gate or parsed table changed.

**`short-plan-tick`**: **a short plan reaches its boundary review without an override.** On a plan
of at most 3 chunks that touches no risk surface, tick each earlier chunk's box when you commit it:
its review is the boundary `cumulative`. Only the last box waits for that review. Previously the
rules said to tick only after review. That left every box unticked, and `/prawduct:critic` kept
answering `deferred`.

**`stranded-work`** (#843, local-only arm) — **work stranded on a local branch now says its own
name.** A reviewed fix could sit on a branch nobody had pushed, and the next session had no way to
know it existed. Each local branch that no worktree has checked out and that holds commits no
remote has now raises a `stranded-branch` advisory at session start, naming the branch. Like other
advisories it is dismissible with a reason, and it resolves itself once you push, merge or delete
the branch. Sibling **worktrees** get one briefing line of counts: how many have had no agent
activity for 7+ days (and how many of those hold uncommitted changes), and how many have an agent
active in the last 30 minutes. That line names no path or branch, so an agent is never pointed into
another session's work. `prawduct-hook worktrees` (or `--json`) lists everything, with the signal
behind each worktree's state. Activity is the newest of: Claude Code transcripts in every config
directory (`~/.claude`, `~/.claude-*`, `$CLAUDE_CONFIG_DIR`, so several accounts are all seen), the
worktree's git history, a governed session starting there, and its newest uncommitted edit. It is
inferred from timestamps, so a session paused over a weekend reads as idle. In a repo that squash-
or rebase-merges, a merged branch you never deleted locally will fire once; dismiss it or delete
the branch. The suggested commands in this advisory, the unintegrated-delegate advisory and the
unpushed-release-prep advisory now quote branch names and paths, which git allows to contain `$(`
and `;`.

**`four-part-release-versions`** (#901) — **`release=` accepts four-part versions.** A product
whose tags have four numeric parts can now stamp them (`release=v1.2.3.4`, with or without a
`-suffix`). Before this, every such tag was refused as "not a version", which blocked both
`archive-change-log` and `check-releasability`. Placeholders such as `release=unreleased`, and
two- or five-part values, are still refused. The refusal now tells you what to do in each case:
if the entry shipped, correct the value; if it has not, delete the tag.

**`record-lint-945-939`** (#945, #939) — **fewer false blockers from the deliverable check, and
retired change-log keys stop at the PR.** A plan that names an absolute path (`/usr/local/bin/x`),
a home path (`~/runs`) or your repo's own `owner/repo` no longer draws a BLOCKING
`chunk-ref-missing`. The slug is excused only when git lists it as one of your remotes, so
`docs/api` and other repos' names are still checked. Separately, when your change-log is
committed, `check-change-log-entry` now refuses a tag line that the branch adds or edits if it
still carries the retired `chunks=` or `status=` key. Delete the key and re-run. Old entries are never flagged unless you
edit them.

**`update-body-lint`** (#898) — **backlog `update` now checks the body it writes.** On the
Issues backend, `add` reported issue-standard body findings (the word budget, missing sections)
and `update` never did, so an edit could push a body far past the standard and come back looking
clean. `update --body` now returns the same findings in `lint`, as warnings that never block, and
returns `lint: []` when the new body conforms. An `update` that doesn't touch the body still
reports nothing about it.

**`dead-why-reaffirmed`** (#818) — **a norm you have re-affirmed stops coming back.** The
`dead-why` advisory flagged any norm whose `Why:` cited a finished backlog item, and asked again
every session even after you had kept the norm. Record the answer in the Direction entry as
`Re-affirmed: <date> (owner) — <id>: <why it still holds>` and that citation is no longer asked
about. The answer covers only the ids it names in that entry. It does not answer an in-transition
`Status:` line whose tracking item finished: settle that status or point it at the remaining work,
which is what the advisory now tells you for that case.

**`test-evidence-root-testcases`** (#912, #913) — **a failing top-level node:test case is no
longer recorded as passing.** node:test writes a `test()` outside any `describe()` as a
`<testcase>` directly under `<testsuites>`, and `test-evidence record` never counted those. A
failing one recorded `failed: 0`, and `--from-junit` exited 0, so the Stop gate, the Critic and
`/prawduct:pr` saw green. They are counted now, and a report whose tests are all top-level records
instead of being refused. **One new refusal to expect:** when a declared test command exits
nonzero but its own report shows no failing test, `record` refuses (exit 2) and writes nothing,
because the report doesn't account for the failure. That includes a pytest run that collected
nothing. If your command fails for a reason outside the tests, such as a coverage threshold, fix
that, or run the command yourself and ingest a complete report with `--from-junit`.

**`test-evidence-pre-run-tree`** — **evidence only vouches for a tree the run held still on.** A
file edited while `test-evidence record` was running the suite used to be stamped into the
record, so a later session, or another worktree, could treat the edit as tested. Now the record
carries no tree when the working tree changed during the run. It still counts for the current
session, and a later session re-runs. Run `record` again once edits stop if you want a later
session to reuse it.

**`clear-verdict-coherence`** — **a turn that hands you the next move no longer tells you not to
clear.** Agents were closing turns with `YOUR TURN` (decide something) and `DO NOT CLEAR` together.
You might not read that turn for hours or days, and the two lines contradicted each other: one said
it was your move, the other said the agent was still working. prawduct's own rules produced the
pair. The precedence rule sent any needed decision to `YOUR TURN` even with a review running, and a
live review is `DO NOT CLEAR`. The Stop hook also let a `DO NOT CLEAR` turn skip the reflection and
Critic gates, so the label worked as a way past them. Now only `RUNNING` may say `DO NOT CLEAR`.
`YOUR TURN` and `COMPLETE` are always `SAFE TO CLEAR`: whatever exists only in the conversation
(findings, the decision needed, where the agent stopped) goes into the handoff notes first. When a
review is running and a decision is also needed, the turn says `RUNNING`, with the question in its
copy. A new Stop gate, `clear-verdict`, refuses `YOUR TURN` or `COMPLETE` paired with
`DO NOT CLEAR` and tells the agent to rewrite the close. The reflection and Critic gates now wait
only on a `RUNNING` + `DO NOT CLEAR` turn. A turn that hands you a question faces them like any
other session end, so the agent reflects before asking.

**`onboard-ux`** — **`/prawduct:onboard` recommends a GitHub Issues backlog, and it ends in
product discovery instead of a checklist.** Onboarding used to call the markdown backlog the default
and offer Issues only if you asked. That steered new products onto the backend the framework then
nudges you to migrate off, and the only cheap moment to choose Issues is the scaffold itself. It now
recommends Issues, asks which repo holds the backlog, and states what each choice costs before you
pick: on Issues, a public repo means a public backlog. Markdown stays the right call when the product
has no GitHub home, and onboarding points you at `decline-migration` so you aren't nagged to migrate.
Onboarding offers to commit the scaffold (only its own files). When you onboard from inside the
product's own session, it then goes straight into discovery: it reads your README, docs and code, gives its take on what the
product is for, and confirms it with you. Onboarding from another repo ends on one step: open the
product and start discovery. The closing report is a few lines, with only what you must act on.

**`drop-risk-surface-ask`** — **prawduct stops asking where a missed defect would cost you
most.** Discovery asked it, a session advisory (`risk-surfaces-undeclared`) repeated it, and
`/prawduct:doctor` graded a repo "degraded" until you answered. All three are gone.
`coverage-status` now prints a risk-surfaces line only when it cannot read the key; its `--json`
keeps the same keys and status values, but `fix` is now set only for an unreadable key. Answering mostly bought more review: a small
change to a listed path got three reviewers instead of one, and a short plan touching one owed
per-chunk reviews. Without it, review still deepens on prawduct's built-in paths, on the contract
paths in `boundary-patterns.md`, and at 12 or more changed files, and the review before a PR still
runs everything. The `risk_surfaces:` key still works if you want it; nothing asks for it. Note
that a declared list *replaces* the built-in and contract paths rather than adding to them — the
project-state template now says so. Doctor still flags a `risk_surfaces:` value it cannot read,
since that sends every review to three reviewers. An advisory you already had clears on your next
session.

**`review-friction`** — **a chunk you committed before its review gets a chunk review, not a
full bundle review, and a turn that is still working no longer trips the end-of-session gates.**

In the middle of a plan (two or more of your branch's own chunks unticked), `/prawduct:critic`
with no arguments now answers a `chunk` review over whatever has not been reviewed yet, whether or
not you committed first. It used to escalate a committed chunk to a `cumulative`: the boundary
review, at boundary rigor, over everything the branch had committed. Across seven governed repos,
33 of those ran mid-plan in five days, averaging about eleven findings each, and each one fed verify
rounds after it. With nothing reviewed yet and nothing reviewable uncommitted (a plan tick or
change-log line doesn't count), the chunk review starts at the merge-base. Naming `chunk` or
`final` yourself mid-plan keeps that mode instead of switching to `cumulative`, and when the last
review already covers everything it answers "no review needed". When nothing is unreviewed, the answer is `deferred`. At the PR point (the last chunk
committed, or the plan complete) nothing changes: that is still `cumulative`. The chunk-close order
now reads the same everywhere: review the chunk, fix, then commit.

The Stop hook now reads your turn's closing verdict. When the last message says `RUNNING` and
closes on `DO NOT CLEAR`, the reflection and Critic gates wait for the next turn that does not,
instead of blocking a turn that is still working (see `clear-verdict-coherence` above). Every
other gate still blocks. `SAFE TO CLEAR`, `COMPLETE`, no verdict, or both verdicts block
exactly as before, so the gate now checks your own claim that the work is done. This needs the
`last_assistant_message` field in Claude Code's Stop payload (present in 2.1.282); without it,
nothing changes.

Review times you see are now clocked where a clock exists. `review-stats` leads with the measured
dispatch-to-findings time and labels reviewers' own estimates as estimates. It used to headline the
estimates, which ran 2–5× high in most repos. The branch round tally on the uncovered gate reports
clocked minutes first and estimated minutes separately, and never adds the two together. New reviews
record their dispatch time in the shared evidence store, so a round reviewed in any worktree of the
clone is timed. Older reviews stay estimates.

**`learnings-one-line`** — **every learnings rule is one line, and `core.md` has a cap only you
can raise.** Your `.claude/rules/learnings/` files load into sessions (`core.md` into every one), and
they grow. From this release:
- Each rule is one line of at most 250 characters with no body, and `core.md` is capped at 12KB.
- An agent can no longer raise that cap: `learnings_budgets.core.md` counts only with an
  `owner_approved: YYYY-MM-DD` date. Area files keep raise-with-reason.
- **If your corpus is over those limits, nothing breaks.** The session briefing says `OVER LIMIT`,
  and the corpus is frozen until you compact it: no file over its budget may grow, and every rule
  a session adds must already be one line.
- `prawduct-hook learnings-compact --plan` starts the conversion. The agent records a decision for
  each rule, you approve any drops, and `--apply` writes it as one commit you can revert.
- A rewritten rule keeps its citation history.
- The agent-written `learnings-budget` waiver no longer suppresses the gate.
- A PR review reports any rise in `core.md`'s cap and asks for your approval to be quoted in the
  PR description.
- **Rulings now live with the norm they rule on.** `docs/norms.md` used to home a ruling in your
  learnings rules, linked from the norm. It now lives in the norm's own `Rulings:` field, named and
  stated in full. When compaction reaches a ruling in your `core.md`, it moves it there
  (`moved-to`, verified at the destination) rather than squeezing it into one line.

**`sibling-hook-perf`**: **SessionStart and Stop no longer slow down as a repo ages.** Every
hook re-listed each tree in the review-evidence store with one `git ls-tree`, so latency grew with
the store: about 4 s of a 6 s Stop at 231 trees, and a p90 of about a minute at 1,700. Each tree is now
keyed once per clone and remembered in `.git/prawduct/tree-keys.json`. The first hook after an
upgrade pays the old cost once; later ones don't. SessionStart's API-versioning scan walks the
tree once instead of four times. Four governance fixes ride along. The clear-verdict guidance says
that a server or recorder you started survives a `/clear`. Ledger and review-stats label a repo
by its product name or git remote instead of the directory, so devcontainers stop logging
`venv`. A chunk's `Type: bugfix` (or `feature`, `refactor`, …) reads as `code`. The compliance
canary's "code changed but no tests" check is removed; test adequacy is the Critic's to judge.

## v3.6.1

**Your full test suite now runs when work lands, not after every chunk; a passing run still counts after you switch branches; and fixing a warning after a clean review now waits for your next review instead of needing a round of its own.** Twenty-six scopes since v3.6.0, counting release housekeeping. Three changes you will notice in an ordinary session. First, a chunk's Verify step now runs only your inner-loop checks, and your repo's declared suite runs at the boundary, before work lands on your integration branch. Second, each suite run is recorded against the exact code it tested, so switching back to a branch that already passed runs nothing again. Third, when you fix a warning after a clean review and your plan still has chunks left, the fix is covered by the next chunk's review instead of a `verify-resolutions` round. And `cost-of-commit` answers `free` when a review already covers what you are about to commit. Blocking findings still need `verify-resolutions`.

**`suite-at-boundary`** — **the declared test suite now runs at the boundary, not at every
chunk.** This changes a default your repo inherits. A chunk's Verify step runs your
`Inner-loop verification` row (or, if it is unset, the tests for the files the chunk touched), and
the declared suite runs at the boundary: before the work lands on your integration branch, which is
the `cumulative` review and the PR where you have them. Chunk-stage Critic reviews no longer report
a not-yet-run suite as stale evidence or recommend running it; a `final` review notes that the suite
is still owed, `cumulative` still reports it as a warning, and failing tests still block at every
stage. To keep a full run at every chunk, say so in your `project-preferences.md`
`Inner-loop verification` row. If that row still holds the shipped placeholder text, which says the
suite runs at Verify, that is the old default's wording, not a request for per-chunk runs;
`/prawduct:doctor` drafts the row against the new default.

**`failing-test-ids`** — `test-status` names the failing tests. `test-evidence record` used to keep
only the failure count, so finding out which tests failed meant running the suite again. It now
keeps the failing test ids from the junit report it parses (up to 100). `test-status`, the
`recorded:` line and the PR review payload name the first ten and count the rest.

**`per-tree-test-evidence`** — switching branches no longer throws away a green test run. Every
recorded run of the suite is now also kept in the clone's shared evidence store, keyed by the tree it
ran against. When this worktree's own record does not cover the current tree (you switched branch,
or opened a second worktree), `test-status` and the PR and Stop gates look there for a run that met
it: the newest run for this exact tree, this commit or this branch, judged by the same tree
comparison as before. Switching back to a branch whose tree already passed re-runs nothing. A newer
failing run still wins, a restamp or hand-typed counts never vouch, and a store written by a newer
plugin is refused. `evidence list --kind test-run` shows the runs. The coverage gates' cached
verdicts also survive recording a run, so the gate after a suite run no longer starts cold.

**`learnings-migrate-local`** — `prawduct-hook learnings-migrate --local` migrates a repo that
keeps its learnings out of git on purpose. Previously the migration refused there, because its undo
is a commit, and the Stop hook's `learnings-unmigrated` gate then blocked every session that changed
code. With `--local`, the migration first copies every file it will delete into a backup inside the
git directory, where nothing can commit it, and verifies each copy. To undo, delete the rules files
it wrote, then copy the backup back. The checks that guard against losing rules still apply. The
session briefing's note about a gitignored `.claude/rules/` now states that the rules exist only in
this checkout, rather than telling the agent to unignore them.

**`reviewer-prompt-file-list`** — on a three-reviewer Critic review, the reviewers now start
sooner on large diffs. The Critic used to paste the full subject and oracle file lists into each
reviewer's prompt, and because it writes the three prompts one after another, the last reviewer's
start was delayed in proportion to the file count. The prompt now names the dispatch manifest,
which each reviewer already reads. A reviewer that cannot read the manifest, or finds it belongs
to another review or has no subject files, stops with a `dispatch-mismatch` finding rather than
reviewing nothing.

**`measured-round-price`** — the "one more round costs about N min" line in a review's NEXT-ACTION
and in `prawduct-hook cost-of-commit` now comes from the review clock once your repo has at least
five clocked `verify-resolutions` rounds. Before this it was the median of the durations the
reviewing models report for themselves, which run high — worst on short reviews, where they can
read several times the real cost. Until a repo has enough clocked rounds, the old estimate is still
quoted and
the line now says it is one.

**`pr-review-clock`** — a PR review whose findings you fix before the ledger append keeps its
measured duration. The dispatch mark is now checked against the tree the reviewer read, and the
interval ends when the reviewer writes its evidence. Before this, only PR reviews that found nothing
were measured.

**`review-interval-extension`** — fixing a warning after a clean review of the current chunk no
longer costs a `verify-resolutions` round while your plan has chunks left. Commit the reviewed tree,
then the fix. The next chunk's review starts from the last reviewed state, so it covers the fix too,
and `/prawduct:critic`, the Stop hook, the review's NEXT-ACTION and `cost-of-commit` all say so
rather than asking for the round. Blocking findings still need `verify-resolutions`, and a chunk
nobody reviewed is never deferred.

**`unresolved-scope-diagnosis`** — when a Critic review resolves no build-plan scope,
`critic-begin` now prints a note saying why and which plan edit fixes it — most often a `branch:`
line written below the plan's frontmatter, where nothing reads it. A review without a scope is
invisible to the round budget. A finished plan also keeps matching its branch name for its own
final review, as long as that branch edited the plan. A branch that touched no plan gets no note, so
plan-less chores and fixes are not told to add a `branch:` line.

**`866-cost-of-commit-covered`** — `prawduct-hook cost-of-commit` no longer says a tree a Critic
review already covers "costs a round". With no path arguments it now checks review coverage the way
the gates do, and answers `free`, naming the review, when committing the working tree verbatim would
leave no gap. Explicit path lists are priced by path, as before.

**`863-payload-backlog-scan`** — the PR reviewer's backlog check no longer reports a false clean
on a branch no plan claims. The PR review payload finds the backlog ids a branch cites so the reviewer can check each claimed
closure. On a docs or fix branch with no build plan, it could not pair the change-log entry, scanned
nothing, and reported *"no backlog ids cited … this is an answer, not a failure"*. It now pairs the
entry the branch adds, and an input it could not scan degrades the section instead of passing as
empty — so the reviewer is told to check that input by hand rather than told there is nothing to check.

**`pin-status-tick-meaning`** — a build plan's `## Status` tick now has one documented meaning:
the chunk is **built, committed and reviewed on the branch** — never merged, never released. It had
three working meanings across the methodology, and readers that assumed different ones disagreed.
`planning.md` carries the definition and the build-plan template's Status comment names the same
one. Merged and released stay where they were: the plan is live until archived, and the change-log's
`release=` tag says what shipped.

**`review-budget-trunk-shape`** — the review round budget now fires on a trunk-based repo, where it
had never fired at all. It counted rounds strictly after the merge-base on HEAD's lineage; on trunk
every push makes the merge-base HEAD, so that set is empty and `spent` was 0 on round twenty. The
count is now bounded by the worktree whenever the commit span is empty, so the ceiling reaches
`chunk` and `final` dispatches there — an exit 4 that was unreachable on that repo shape becomes
reachable, with `--force` as the escape hatch. It does not reach `cumulative` on trunk, which
`critic-begin` refuses earlier as an empty diff.

**Two consequences to know, both wider than trunk repos.** A branch cut and not yet committed to
also has an empty span, so a branch RESUMING a scope inherits that scope's rounds from this
worktree — the budget's declared unit is the scope, so that is consistent, but it is a behaviour
change on branch-based repos too. And nothing resets the worktree-bounded count, so reusing a scope
name for a second body of work inherits the first's rounds and can refuse its very first dispatch.
Give each body of work its own scope name, or raise the budget — the `project-state.yaml`
template comment that ships with the plugin says so, as does prawduct's own `api-contract.md`.
The verdict and the guard-refusal fact now carry `bound` (`lineage` | `worktree`), which
`prawduct-hook evidence list` renders as a `bound=` column,
because the two bounds count different sets. The `uncovered:` gate block no longer claims *the next
round is this branch's first* when the span is empty and it cannot know. Rider: `plan-backfill
--apply` now names the staging remedy for the archive it wrote, with repo-root-anchored paths.

**`review-scrub-seams`** — three review-gate seams that answered wrongly on a degraded input.
The Stop gate's base-advance transfer now grants only on a positive `match`, as the PR gate
always did; an unrecognized transfer status now denies at both gates instead of reaching the
Stop gate's grant path and crashing on fields only a `match` carries. `verify-resolutions` no
longer reports an unreadable or newer-schema evidence store as *prior review fact not found*:
`critic-begin` now exits **6** with the real reason, and `/prawduct:critic` stops there instead of
demoting to another round — no review repairs a store or updates a plugin. And a non-UTF-8 evidence store or `VERSION` file now degrades
to the documented error answer instead of raising.

**`standing-block-closing-section`** — the session digest's rule for closing a turn with the
standing block is now the digest's last section, `## Closing the turn`, instead of a bullet partway
up "The hardest rules" with four sections after it — the attempted fix for sessions that had
stopped closing with the standing block, where delivery and the digest's size limit were ruled
out and placement was the surviving explanation. The wording is unchanged apart from two phrases
that restated their neighbours, and the digest is two tokens smaller.

**`coverage-honesty`** — two gaps where a review or a scan reported more certainty than it had.
The instance-or-class rule for findings now reaches `chunk` and `verify-resolutions` reviewers,
handed to them at dispatch because their instruction file has no room for it — a correction:
v3.4.0 said `verify-resolutions` already had it, and only the *grading* half did; the *labelling*
half reached `final` and `cumulative` alone. The rule also gains `none`, for a mandated
cross-check that bounds no defect. And a build plan with no `scope:` in its frontmatter stops
being invisible: `plan-backfill`, `lifecycle-repair` (and `/prawduct:doctor`'s check that runs it),
and Critic dispatch each name such plans as unevaluated, and the release-readiness warning counts
them, instead of reporting a figure that silently left them out — including plans recognized only by a `## Status`
roster or chunk headings, not just by a `build-plan` filename. `lifecycle-repair --apply` now also
removes the retired derived-Status note from such a plan rather than reporting it and leaving it.

**`far-behind-branch-guidance`** — `/prawduct:pr` Step 1 now covers landing a branch that is far
behind its base: decide what already landed by tree content rather than ancestry, then audit what
the sync REMOVED *and* ADDED relative to the base — keeping both sides of a hunk can drop the base's
revision, and a `merge=union` record silently resurrects entries the base archived, which show up
as additions. Content the base moved goes to its new home; content it retired is not re-added; and
the branch's own claims about the base are re-checked, since they were true only at its last sync.

**`pr-reviewer-path-scoped-rules`** — our documentation said the PR reviewer sees none of your learnings. That was wrong. `omitClaudeMd` keeps your always-loaded rules out of the reviewer's context. But a learnings area file with `paths:` frontmatter still reaches the reviewer when it reads a file that matches, and Claude Code has no per-agent setting to stop that. `/prawduct:pr`, the reviewer agent and its protocol now say so, and they tell the reviewer that such a file is not review criteria.

**`release-v3.6.0`** — the v3.6.0 cut itself: `main` promoted, the tag and GitHub Release
published in one call, and `develop` reopened here. Nothing in this scope changes plugin
behaviour; it is the release's own record, and it carries the runbook fix that stops Phase 1
step 6 reporting a false unticked-box on the plan whose own acceptance is the release being cut.

## v3.6.0

**Your learnings corpus moves into the harness, review rigor becomes stage-keyed, and a finding you decide not to fix can now be recorded instead.** Seventeen scopes since v3.5.0, and the three you will feel in an ordinary session each change what a review costs you: your rules leave `.prawduct/learnings.md` for `.claude/rules/learnings/` where the harness loads them, reviews split into an inner stage that blocks only on ships-broken and a boundary stage that runs everything and is never inferred away, and a non-blocking finding gains a recorded accept — so declining a fix leaves a reason on the record instead of costing a round or losing the reasoning.

**Your test runner can make every run recordable — `test-report-scope`.** Two properties, stated in
`building.md` § Test Discipline and specified in `docs/test-report-contract.md`: put the
machine-readable report path in your runner's default-arguments file so a report is a side effect
of every run (nothing typed, nothing to forget), and have its pre/post-run hook write a small JSON
record beside that report saying whether the invocation was narrowed. The payoff is that a suite
you ran by hand is ingested with `prawduct-hook test-evidence record --from-junit <report>` instead
of run a second time; the record is what stops a `-k`-scoped report being ingested as the whole
suite's evidence. Prawduct installs none of this — the contract names the two surfaces every
ecosystem has (pytest, .NET, Go, Jest, CTest) and reads what your runner writes.

**Nothing changes for a repo that does not wire it.** `--from-junit` behaves exactly as before when
no scope record sits beside the report. If one does, a narrowed, truncated, malformed or
schema-ahead record refuses the ingest (exit 2) and writes nothing, so a green record is never
overwritten by a partial one. Two conventional paths — `.prawduct/.test-report.xml` and its
`.scope.json` — join the managed `.gitignore` section, so `/prawduct:doctor` will offer to add them;
both are cleared at the session boundary with the rest of the session files.

**Review rigor is now stage-keyed, and this one reverses two promises v3.2.2 made you.** Reviews
run at two stages. The **inner** stage — a chunk review, a `final`, a `verify-resolutions` — blocks
only on the ships-broken set and reports everything else as an observation. The **boundary** — a
`cumulative`, and the PR review — runs the full table and is never inferred away. When the mode is
unclear the default is now the *cheaper* inner review, where it used to be the more thorough one.

Two v3.2.2 statements no longer hold, and they are quoted here rather than quietly dropped:
*"no repo is reviewed less than before"* and *"beneath them the old 5-file rule stands untouched"*.
The 5-file coordinator fallback is **retired**: a repo that has declared no `risk_surfaces:` now runs
the same two escalators as a declared one — a matched surface at any size, or 12+ judgeable files —
and what declaring buys you is the paths it names, not a lower threshold. Some changes that drew
three reviewers will now draw one. That is a deliberate trade of a bounded miss-rate increase for
review wall-clock, made on the record, and the boundary review is what still runs everything.

Measured before it was retired, across six undeclared repos over 2026-08-01 → 09-17: the fallback
alone sent 87 reviews to three reviewers, and those carried 0.55 blocking findings per review against
0.78 for the 18 single-pass reviews beside them — no per-review yield advantage for the third
reviewer. How many of those 48 findings one reviewer would have missed is **not** measurable from the
record, so the retirement rests on the recorded decision, not on a zero.

**A short plan now owes one boundary review, not one per chunk.** A plan of at most three chunks
that declares no `Critic mode:` and touches no risk-surface path defers its per-chunk reviews to the
boundary. Every condition fails closed — an unreadable plan, an unresolvable base, a detached HEAD
all leave per-chunk review standing — and `check-cumulative-critic` is unchanged.

**A product is asked once where its risk lives.** If your repo has product code and state but no
`risk_surfaces:` key, one advisory asks where a missed defect would cost you most. Any declared
value silences it, `[]` included.

**`/prawduct:pr` Step 1 names the command that records a suite run, not just the one that dates
it.** It used to say "write fresh evidence" and name nothing, so the natural reading was to run your
suite by hand and record it afterwards — which costs a second full run wherever `test_command:` is
declared, because hand-typed counts are refused there and a hand-run emits no JUnit report to ingest
instead. `prawduct-hook test-evidence record` does both in one step: your declared `test_command` if
you have one, a pytest fallback if you do not. **If your product is not Python, declare
`test_command:`** (the template ships it commented out) or ingest an existing run with
`--from-junit` / `--from-counts`.

**Your learnings corpus moves, and this release deletes the old files.** Rules leave
`.prawduct/learnings.md` and become ordinary `.claude/rules/` files the harness loads by path match:
`core.md` is in context from launch, and each `<area>.md` declares `paths:` globs so its rules arrive
when you read a file they match. **Run `prawduct-hook learnings-migrate` — it is one-way, and
`--apply` DELETES `.prawduct/learnings.md`, `learnings-detail.md` and `learnings-history.md` once it
has written the replacements. Your archive is git history; there is no copy beside them.** The
command refuses rather than guesses: it will not delete a legacy file git cannot give back (ignored,
never committed, or carrying uncommitted changes), will not write into a gitignored destination, and
proves the move lossless before it unlinks anything. `--propose-map` and a dry run come first, so you
see the mapping before any of that happens. Until you migrate, the new **`learnings-unmigrated`**
Stop gate reports the repo is still on the legacy corpus.

**The reflection guide is about the learning loop again, and the standing block has its own
guide.** `methodology/reflection.md` halves: its Step 4 is now a routing decision with four
destinations — an episode to `.session-reflected`, a product rule to `.claude/rules/learnings/`
(with the instance that earned it inline), framework friction upstream through
`/prawduct:report-bug`, and portable discipline written nowhere because the framework already
carries it — plus the budget's payment rule in two sentences. The standing block, the clear
verdict and the forward notes moved whole to `methodology/session-hygiene.md`, reachable as
`/prawduct:methodology session-hygiene`. The session digest gains one default: the harness's
auto-memory holds no project state or product rules; the repo's own files are authoritative.

**Ten portable rules the fleet kept re-learning now live where rules fire.** `docs/discipline.md`
records each one's delivery — seven already had a home, two become Critic Goal 2 bullets (a
removal is repo-wide; built-but-unconsumed is not delivered), one extends the test-evidence
directive (a mutation you did not watch go red applied nothing), one lands in the post-fix step (a
reported cause is a hypothesis until reproduced). A test pins every row against its surface.

**The reflection gate fires on the session that wrote code, plan or no plan, and asks for two
lines.** It used to fire only with an active build plan and only while the working tree was dirty,
so a session that committed its work with no plan was never asked to reflect — and a fifty-character
note satisfied it. It now reads the session's work span (the tree at session start against the
working tree, committed work included) and grades the reflection's shape: what you expected versus
what actually happened, and the root cause or "no defect". The blocker names the two lines. A
session whose only changes arrived by merge or pull pays those two lines once; a doc-only or
metadata-only session pays nothing; a repo without the session marker behaves exactly as before.
The session-start advisory reads the same span and shape, so it cannot go quiet about a session the
gate would block.

**The learnings lifecycle verbs are deprecated and inert.** `audit-learnings`,
`learnings-obligation` and `check-learnings-pairing` graded a `.prawduct/learnings.md` that the
harness-loaded layout replaced. Each still runs — exit 0, one `WARNING:` on stderr naming the
replacement, nothing written — so a doctor skill on an older pin or a copied runbook does not break;
removal waits for a major. `check-learnings-pairing`'s former exit codes (1 a duplicate active
heading, 3 an unreadable pair) are RETIRED, so a script still branching on them takes the clean arm
forever. The `/prawduct:learnings` lookup skill is gone: the harness loads
`.claude/rules/learnings/core.md` every session and an area file when you read a file its `paths:`
match, so there is nothing to look up. Doctor's learnings checks, the `sentinel_command` key and the
record-lint `learnings-entry-shape` check go with them.

**`reflections.md` is no longer written.** The per-clone archive of session reflections had no
reader; `.session-reflected` is cleared at each `/clear` and the generated handoff is the one carrier
of the previous session's reflection. Existing `reflections.md` files are untouched.

**The learning loop measures itself.** Two governance-ledger events: `learning.written` when a rule
appears in a rules file this session (one per rule, keyed by its heading's hash, recorded at Stop,
and counted whether or not you have committed it yet),
and `learning.fired` when a Critic finding quotes a rule's opening words (recorded at
`critic-consolidate`, joined to the review). Both are written by the plugin, never by hand.
`review-stats` reports them: a `learning` block counting writes, citations and the distinct
rules behind each, closing with the number the corpus cannot ask itself — how many written
rules no review has ever cited. Its `--json` `schema_version` moves to 4 (2 for the block, 3 for `units_uncited`, the set of written rules no review cited, 4 for the verify-pass `observations` counts).

**The change log stays bounded.** Once `.prawduct/change-log.md` passes its size threshold, `/prawduct:pr`
moves shipped history verbatim into `.prawduct/change-log-archive/YYYY-MM.md` (release-pending entries
stay live), and the size nudge hands the agent that command instead of advice nobody could act on.
**Downgrade caution:** an older plugin reads only the live log, so after your repo has archived, do not
roll back past this release — or copy the archived entries back into `change-log.md` first.

**Critic reviews are now timed, not estimated.** Every review round records a `duration_seconds`,
and until now the Critic's was written by the reviewing model from recollection — across the first
1,026 recorded rounds it took 63 distinct values, 23% of them exactly `300`. The Critic now carries
the same code-read stopwatch the PR reviewer has had, on its own marker slot so the two boundary
reviews can run concurrently without either deleting the other's measurement. Nothing you do
changes; `prawduct-hook review-stats` reports the measured and self-reported populations separately,
so a figure derived from your ledger says which it is. A refused dispatch starts no clock, and every
degraded path falls back to the reviewer's own estimate rather than attesting an interval nobody
spent.

**A review finding you decide not to fix can now be recorded instead.** `verify-resolutions` demotes
every non-BLOCKING finding to an *observation*, and observations used to live only in the reviewer's
prose — so the only two ways to discharge one were to fix it, which moves the tree and buys another
review round, or to say nothing, which loses the reasoning. There is now a third:
`prawduct-hook disposition <review-id> O-1 --accept "<reason>"`, with the ids handed to you in
`.critic-findings.json`. **No gate's verdict changes** — observations sit beside `findings`, never
inside it, so nothing counts them, nothing composes on them, and an accepted observation leaves a
blocking finding blocking. The array is refused outside `verify-resolutions`, so a `final` reviewer
cannot file warnings where nothing counts them.

**A clean verify pass no longer reads as branch clearance.** `0 blocking, 0 other findings — THE
REVIEW IS OVER` was true about the pass's own delta and silent about the branch, and the difference
between the two was a parenthetical telling you to go ask a gate. It now says which one it covered.
The clean close also states what fixing costs, how to price a batch before committing it, and that a
fix can ride the next chunk's commit instead of buying a round of its own.

**The close prices the fix/accept decision instead of asking you to.** "Is this worth fixing?" is
unanswerable with a remedy already in hand — it always reads yes. The question is now mechanical:
*am I already making a judgeable commit?* Both inputs were already computed and neither reached
you. The zero-blocking closes that carry a fix decision now lead with the verdict and its
recommendation; the blocking arm deliberately does not, because a cost figure there would read as a
reason to weigh not fixing a blocker.

**Two rules that caused over-fixing now carry a severity bound, everywhere they are stated.** "There
is no pre-existing exception" and "deep context on a small problem is a FIX signal" are correct
about blockers and actively harmful about notes. Both now say the obligation to FIX is bounded to
BLOCKING, and that below it a recorded accept is the complete discharge — not the lesser half of the
sentence. The bound reaches all ten carriers, the always-injected digest and the `CLAUDE.md` anchor
every governed repo carries included, because a rule stated with its bound in one file and without
it in another is the drift this closes.

**When a written rule has no enforcer, a reviewer files one finding, not one per instance.** The
finding names the rule and what would mechanize it, at the severity an instance would have carried,
opening with `rule-unenforced:`. Substitution, never suppression — the report still happens and
still carries its weight; it names the cause that can end the class rather than one member of it. A
class re-filed per instance buys a round every branch, forever.

**A `final` or `cumulative` reviewer now receives every learnings area file its review interval
touches.** It previously computed that list from what the *session* changed, which for a cumulative
over already-committed work is empty — so a clean tree handed the reviewer `core.md` alone, at exit
0, indistinguishable from "no area file applies". The interval now comes from the dispatch manifest,
the artifact that already records what a review spans.

**`test-status` says which of its two disjuncts bought the exit 0.** Either is sufficient — the
evidence was written during this session, or your judgeable working tree is byte-identical to the
one the recorded run met — and they are different evidence. The first returns before the tree is
read at all, so within one session `test-status` exits 0 however far HEAD has advanced. That is
correct under the trust-the-cycle model and is not what three governing surfaces were telling their
readers; the `/prawduct:pr` payload now carries the clause, so a reviewer told to check which
evidence a bundle rests on can actually answer it.

**The PR review is one payload call and a measured interval.** It was ~115k tokens assembled over
13–18 sequential tool round-trips, against a wall-clock target that had never been measured —
`duration_seconds` was the reviewing model's estimate of its own runtime, 122 times running. Both
boundary reviewers now carry a code-read stopwatch on their own marker slot, so the two can run
concurrently without either deleting the other's measurement.

**`review-stats` can window by date and report whether a finding ships a remedy.** `--since` /
`--until` are inclusive, and a bound shorter than a full timestamp names a period — `2026-09` is the
whole of September, not the instant before it. The remedy dimension counts three outcomes, not two:
present, blank, and *absent*, because the PR reviewer's findings carry no remedy key at all and
folding that into "wrote no remedy" reports a role at 0% on a claim its schema cannot support. What
it says about this corpus: every one of 1,141 Critic notes carries a remedy, at a median of 122
words — the severity label says *not worth your time* and the payload says otherwise. `--json`
`schema_version` 6 → 7, additive.

## v3.5.0

**Prawduct can now file a bug about itself, the review loop has a stopping rule, and a dozen governance surfaces stop reporting success on a check they never ran.** Thirty-two scopes since v3.4.0, and the three headline changes each move something you will feel in an ordinary session: a new outbound surface, a review that ends, and gates that say "I could not tell" where they used to say "fine".

**`/prawduct:report-bug` files a real issue upstream, and shows you every byte first.** Hit a defect
in prawduct itself and the skill now recomposes the report in prawduct's terms, previews the exact
outbound payload with its digest, and files an issue on prawduct's public tracker **only** on your
approval of those bytes. It replaces a machine-local drop-box that wrote a file one developer could
see. Five independent checks each refuse and file nothing — filing disabled, target not pinned,
self-file, approval mismatch, auth — and identity **fails closed**: an origin the adapter cannot
resolve is a refusal, not a pass. **You control it with one row** in `project-preferences.md`:
`Upstream filing` is `ask-user` by default, which is also what its absence means; `always-file` is
standing consent; `never-file` is a hard mechanical guarantee that nothing leaves. The report never
lands in your own backlog as a fallback, because an upstream bug parked in a product's backlog
reaches nobody who could fix it. The old drop-box is retired with it — `prawduct-hook bug-inbox` is
now inert, warning on stderr and exiting 0, with removal deferred to a major.

**The review loop gets a declared stop.** Findings per review round *rise* rather than converge —
measured at 13.5, 15.4, 15.5, 18.4 across 728 review facts in one store, 99% of them new rather than
re-raised — so every "one more round" reads locally reasonable and chains of twenty-plus rounds are
what you get. `review_round_budget` is six full rounds per build-plan **scope**, on by default in
every governed repo, `null` to disable. Six rather than four because it sits above every chain in
that store which ever produced a late blocking finding.

**A review now rates only the files a finding can be about — and still reads everything else.**
Non-judgeable files were 39% of every file-slot handed to a reviewer and 36% of every finding
returned. `critic-begin` splits the interval: `files_reviewed` is the **subject** set, and what it
sheds rides as `files_oracle`, delivered to every reviewer to read and rate by none — so your specs,
plans and preferences are still the authority the code is judged *against*, they just stop
generating findings that cost a round to clear. Every finding also carries a **`fix_cost`**, because
the disposition menu is priced backwards from the intuition: accepting is always free, fixing is
free on a non-judgeable surface and buys a whole review round on a judgeable one. Of 3,826 findings
measured in that store, 1,372 cited only non-judgeable files and were free to fix all along, and
nothing at the decision point said so.

**A merge can no longer drop a commit you pushed late.** `/prawduct:pr` now runs a new gate,
`check-branch-pushed`, after the push in the Create flow and before the merge in the Merge Flow.
It compares your branch's tip against the ref the merge will actually take, and blocks when they
differ — naming the shape (commits not pushed, the remote ahead of you, the two diverged, no
upstream configured) and the remedy that fits it. The failure it closes was silent by
construction: every other signal is computed from a ref that agrees with itself, so a commit made
after the last push — often the change-log entry a review just asked for — was absent from the
merge with CI green, the review gate satisfied and the PR merging cleanly. **What this means for
you:** a merge may now stop with a named reason where it previously proceeded. Push (or integrate
and push), re-run, and continue. The gate reads only your clone's refs, so it never makes a
network call; the PR-head comparison beside it covers the case where the remote moved without
your knowing.

**A stalled norm no longer expires in silence.** A `Stopgap:` field on an in-transition norm —
the bounded exception that says "this half-finished state is deliberate until <date>" — was
being written into governing artifacts but could not be read by the probe that watches them.
Five live exceptions were sitting behind a clock nothing would ever fire. The probe now parses
the field, stays quiet while the bound holds, and raises the transition once it lapses, naming
each artifact and tracking item. The companion tripwire that was meant to catch this had been
passing vacuously — it resolved none of this repo's norm citations and reported success — and
now fails, or skips with a stated reason, instead of passing on an empty evaluation.

**Coverage verdicts stop passing on a zero-length interval.** A blocking finding recorded where
the base tree equals the target tree gated nothing, so a review could be composed *through* the
node carrying it. The verdict now sweeps every review fact standing on the found path — self-loops
included — before returning `covered`.

**`resolve-base` asks the remote before guessing `main`.** An unset `base_branch:` fell back to a
candidate list headed by `main`, so a gitflow repo that never recorded the knob had its feature
branches scoped against the wrong base. It now consults `origin/HEAD` and prefers it when the
remote names a non-main-family branch; onboarding and migration record the knob when the remote
earns it. A repo whose remote default is `main` but which integrates on `develop` still sets it
by hand — nothing can infer that.

**Your learnings file has a route out.** The detail file was an unbounded sink with nothing ever
leaving it; retired and superseded entries now move to a third file that the lookup skill reads
only on a miss, so the working set stays small. Nothing is deleted. The index/detail pairing
convention is now stated truthfully (a detail heading is a *prefix* of its index entry) and
graded, which found four forwarding pointers resolving nowhere.

**The advisory line now separates what you decide from what the agent runs.** Advisories carry an
`owner_action` distinct from the runnable `recommended_action`, and the briefing orders them by
triage sequence rather than severity alone — so a nudge that needs your ruling reads differently
from one the agent can discharge itself. The oversized-state note also stops prescribing cuts it
never inspected: each bullet is now gated on the content class actually being present in the file
it names.

**Smaller edges:** the session briefing's handoff pointer says when a note predates your session
rather than only how old it is; `list` reports truncation in human output, not only in JSON; a
doctor health check previews its `.gitignore` reconciliation instead of writing during a
read-only check; and a `prawduct-hook` grant written with a spaced star no longer silently fails
to cover the bare call the skill actually makes.

**Your release now refuses to proceed on a suite nothing has said passes.**
`check-releasability` — the Phase 0 gate — reads your saved test evidence and stops with
`unproven-suite:` when there is none, when the saved run reports failures, when it predates the
session and can no longer be matched to the tree, or when it reported itself degraded. Run the
suite and record it, then re-run. It asks the same question `test-status` asks, so a repo cannot
be green for the builder and stale for the release; and it is a check on the tree you have *now*,
not on the tree you will tag. This exists because a prawduct release once shipped on a red suite:
nothing on the release path read a test result, so the redness was visible only to whoever
happened to run the tests.

**A release-pending change-log entry with no `scope=` now stops the release instead of
disappearing.** Such an entry belongs to no scope, so it reaches no row of a release
classification table and can be neither shipped nor withheld — the gate was certifying releases
over work it had never enumerated. It now refuses with `unclassifiable-pending-entry:` and names
every offending entry with its line number, so the fix is one `scope=` per entry. **If you carry
tagged, release-pending entries that never got a `scope=`, your next release will newly refuse**;
an entry with no tag line at all is untouched, because the gate has never claimed authority over
untagged history. That is the intended cost, and naming each entry is how it stays a minute's work
rather than a hunt. The gate also now says what it looked at on every run — entries scanned, how
many are release-pending, the scopes they enumerate — so a verdict can be audited against its own
denominator.

**Delegation has a guide, a default, and a place to record what your project decided.**
`/prawduct:methodology delegation` opens it: when to delegate and when to stay serial, what
a delegate verifies (what proves its own change, and nothing beyond it) while you keep integration
and all governance, and the anti-patterns each with the tell that fires at the moment of the error.
The partition question now arrives where you already stop — when chunk boundaries are drawn, and at
a chunk close — and the answer is recorded in the plan either way, because "serial, because X" is an
answer and silence is not.

**Your project can state its own delegation policy**, in its own words, in
`project-preferences.md`: how much to fan out, what a delegate may run to prove its own change, and
whether delegating is pre-approved. `off` is a complete answer and is honoured without ceremony.
`/prawduct:doctor` proposes a starting point from what your repo already encodes — quoting your
names, citing the file each came from, and proposing nothing where it finds nothing. It never grades
you on this.

**A learnings sentinel is graded by your project's own test runner, or not graded at all.**
Prawduct used to run every `sentinel=` learning under `python -m pytest`. In a project that does not
use pytest that reported **failing** — against tests that were green — and the audit then argued to
retire rules that were still enforced. There is now no default: declare `sentinel_command:` in
`.prawduct/project-state.yaml` with a `{sentinel}` placeholder for the file to grade
(`sentinel_command: npx vitest run {sentinel}`). **If you have `sentinel=` learnings and do not
declare it, those sentinels report `ungraded` from this version on** — a verdict nobody took retires
nothing, where the old default retired rules on a verdict it invented. `/prawduct:doctor` names the
key when it sees the gap.

**A verification record can say it was degraded.** A contended run can exit 0 having silently
dropped part of your suite, and nothing in the counts separates that from a clean pass.
`test-evidence record --degraded "<what did not report>"` says so, and the gates read it as stale
rather than as a pass.

**A build plan can declare the branch it governs.** Add `branch: <name>` to a build plan's
frontmatter and every governance surface resolves that plan while that branch is checked out, ahead
of `active_build_plan`. Two concurrent branches stop fighting over one line in `project-state.yaml`,
and archiving the plan (or deleting the merged branch) ends the claim with nothing to un-point.

**Several plans may declare one branch** — a release branch carrying two workstreams is ordinary.
Governance picks the sole claimant, else the one with chunks left, else the plan `active_build_plan`
names, else path order; the session briefing tells you which it chose, why, and what else claimed
the branch. The scalar keeps a job: it is how you break that tie. **Nothing migrates and nothing is
required** — a plan that declares no `branch:` resolves exactly as it did before, and a `branch:`
field written as documentation simply becomes meaningful, inert wherever its value is not a real
branch name.

**One new advisory, and how to make it stop.** Every branch writes its change-log entry at the top
of the same file, so merging an advanced base conflicts there every time while the two sides never
actually disagree. A session-start advisory now recommends one line:

```
.prawduct/change-log.md merge=union
```

It recommends and never writes — `.gitattributes` is your committed configuration, not the
plugin's. Add the line and commit it; the advisory resolves itself on the next sync. Declining is a
legitimate answer and `/prawduct:doctor` will not grade your repo degraded for it. The trade is
stated because it is real: union never conflicts, so a genuine two-sided edit to one entry's tag
line survives as both versions. A twice-landed entry is *not* duplicated. Entry parsing now counts
tag lines that end up past an entry's prose — where a union merge puts the second version — and
warns that nothing reads them, so a merged-away `release=` cannot disappear quietly.

**A clone without the plugin is told so, instead of being told a gate is watching.** A repo governed
by prawduct, cloned onto a machine where the plugin was never installed, ran completely ungoverned
and said nothing about it: the committed install reference registers the marketplace and installs
nothing, so the session loads zero hooks, zero skills, and prints zero bytes. `CLAUDE.md` loads
either way, and its anchor block was telling that session enforcement was structural and a Stop hook
would block it — silence would have been better. The anchor now opens with the check and names
`claude plugin install prawduct@prawduct`, and `/prawduct:onboard` no longer reports success until
`check-plugin-active` says the plugin will actually load in the repo it just set up, or says it
could not tell.

**A build plan's `Critic mode:` binds in the forms authors actually write.** The plan-level override
was read line-anchored and unbackticked, so `**Type:** doc-only · **Critic mode:** final` and a
backticked value were both invisible to it — and a non-match raised nothing, so a plan-mandated
`final` ran as an inferred `chunk` with a rationale that never mentioned the plan. That is a
shallower review that looks like a normal one, and it applied to every build plan in every governed
product. The read is now unanchored and scans the whole chunk section.

**Two PR-flow gates stop describing work they did not do.** `/prawduct:pr` Step 2 promised
unconditionally that running the resolution pass on a dirty tree saves a round; the pass may instead
anchor on committed HEAD, refuse, and name your uncommitted judgeable files — so the step now states
both outcomes and the order each one wants. And the freshness gate stopped calling instruction prose
untestable: it answered *"a change here cannot change what the suite says"* for every non-protected
`.md`, which is false wherever your tests sweep prose — two documents reached `develop` red behind
it, and the next branch to sync inherited it. Declare your own roots with `suite_coupled_prefixes:`
in `project-state.yaml`.

**`check-change-log-entry` reads the log instead of the diff.** A repo that gitignores `.prawduct/`
wholesale never tracks its change log, so the path could not appear in any diff, so the probe
returned `no-entry` whatever the file contained — and told the author to add an entry they had
already written. Following that advice could not clear the gate, so no branch in such a repo could
pass `/prawduct:pr` Create Step 1c at all. Reported from a consuming product.

**Closing a backlog item on the Issues backend is not atomic with your merge, and the skill now says
so.** `Closes #N` fires only for PRs merged into the repository's *default* branch, so on a gitflow
repo based on `develop` the keyword links the issue and closes nothing — while reading exactly like
bookkeeping that worked. The step now names the difference, and the timing rule says how a caller
outside `/prawduct:pr` establishes that the merge happened: ask the forge (`gh pr view`), not
`git merge-base` against a ref fetched before the merge landed.

**A PR-review evidence file records which commit the reviewer read.** `commit_reviewed` is captured
by the reviewer at the moment it resolves its diff — the only actor that knows — rather than
reconstructed by the caller from a timestamp and a commit count. That reconstruction is right
exactly until a commit lands *during* the review, which is the one case the substantive-delta test
exists to catch.

**A dispatch refusal names the tree it graded.** `verify-resolutions` exiting 3 said `no judgeable
file in <a>..<b>` and nothing else — a statement about the *interval* that every operator read as a
statement about the *repo*, costing two dispatches for one review. The predicate is unchanged; the
refusal now reports the `anchor` tree it graded and the judgeable uncommitted files (`excluded_wip`)
that tree does not contain.

**A wedged dispatch manifest says which kind of wedged it is.** Meeting a manifest written by an
older prawduct, the refusal said *"no readable dispatch manifest … nothing here is worth keeping"* —
every clause of which is false for the case that produces it, while the mechanism one function over
was carefully archiving those same partials and naming `critic-restore` as it went.

**Six ways a check said "fine" without having looked.** The version-delta headline rendered with a
stray `**` mid-sentence, and had since at least v3.3.2, on the single most-read line prawduct emits.
A duplicate learnings heading silently lost an entry on retirement — it now refuses and names both
line numbers rather than de-duplicating, in the one file whose stated invariant is *never delete an
entry here*. The verdict cache keyed on the plugin version alone, so two different states of a git
checkout produced the same key by construction; it now folds in the plugin tree SHA plus a
fingerprint of any uncommitted edits under it. A `verify-resolutions` pass could print THE REVIEW IS
OVER while a blocker it had discharged "by reference" carried no resolution fact. An
operator-verification queue holding 32 entries in an unrecognised shape reported `pending: 0` and
blocked `/pr create` on nothing. And onboarding now proves the plugin will load rather than assuming
it.

**A nested checkout is not a misplaced test.** `git worktree add ./devchk` inside your clone turned
the test-location preference red for every session in it, and the only route to green was deleting
another session's worktree — which is exactly what a session must not do. The predicate is now *does
this directory carry its own `.git`* (a file for a linked worktree, a directory for a clone or
submodule), rather than a list of directory names that closes one instance and leaves the class
open.

**`verify-operator-verification` stops reporting success it did not achieve.** It printed
`Marked <ID> verified`, appended a `**Verified:**` footer, changed no status, and exited 0 — so the
gate went on counting the entry pending, `/pr create` stayed blocked, and each re-run appended one
more footer. Reported by two downstream products a day apart. `mark_accepted` carried the identical
discarded return value and is fixed with it.

**A `closed-by:` handle must name the work, not its slot in a plan.** `closed-by: Chunk 04` names no
plan and means nothing a year out; `closed-by: eval-system-rebuild` still says what shipped the
item. The bare chunk id is non-conforming from this version on, across all four surfaces that
carried it. **Nothing rewrites your existing handles and no gate rejects them** — they are stale
references that will not resolve, and the repair is to re-point each at the work the next time its
item is touched.

**A participle behind a determiner stops reading as a closing keyword.** "adjacent to the closed
#422" is an adjective describing an issue's state, and the guard read it as an instruction to GitHub
— reddening the suite on ordinary English and demanding a default-branch qualification a
requirements document has no reason to carry. Only `closed`, `fixed` and `resolved` can read that
way, so the exclusion is scoped to those three behind an explicit and open determiner list.
`Closes` is not a participle, so no determiner in front of it excuses it.

**Eleven instruction surfaces stop misdescribing the runtime** — skill frontmatter, skill prose,
adapter docs, a process doc, a contract artifact, test comments. Each defect is individually trivial
and the class is not, because an agent reads every one of these as licence to act, so a wrong
instruction is obeyed rather than noticed. The largest was a bound with no referent: `adapter-mode`
told the model *"the adapter exposes exactly the ops in the usage table"* when no reachable usage
table existed and `--help` exited 2 as an unknown flag. `--help` now prints usage on stdout at exit
0 for every op.

**Smaller edges, second batch:** a backlog id written the way you read it off a GitHub URL — `322`
or `#322` — now resolves, where the bare number fell through every spelling and `#322` reported a
malformed repo the input did not contain; and the intake nudge that counts untriaged upstream
reports now knows the difference between *none* and *unknown*.

**Known gap, stated: the `develop` track is undogfooded.** The `ref: develop` install recipe that
ships with the branch-claiming feature has never had a session run on it — the recipe could not be
exercised until it merged. It is documented and unverified, and this release says so rather than
implying otherwise; the build plan carrying it keeps its last chunk deliberately unticked until
somebody runs that session.

## v3.4.0

**Less waiting on the gates, fewer rounds in review.** Gate checks stop timing out, syncing your base no longer buys a re-review, and a finding tells you whether the defect is only where it pointed.

- **Gate checks stop timing out**, because the coverage verdict is memoized instead of rescanning every tree in the evidence store (20 s → 0.35 s). *This is the check for whether a review is needed — not the review, which costs what it always did.*
- **Syncing your base no longer buys a re-review**, because coverage transfers when the branch's judgeable files are byte-identical across the two spans.
- **One fix round instead of two**, because a finding now says whether the defect is only where it pointed or everywhere that pattern appears.

### The gate check got 57× faster — the review itself is unchanged

**Asking whether a review was needed cost 29–120 s per call** in a live consumer session — nine calls in one session, two of them killed by the 2-minute Bash ceiling, and the agent resorted to `timeout 200`. It is now 0.35 s.

Profiled before anything was built: reading the evidence store is 0.06 s and merge-base resolution 0.07 s, while composing the coverage verdict was **17.4 s cold** — the free-edge search keys every tree the store mentions, one `git ls-tree` each (701 trees on this repo, and an append-only store only grows). Every session on the old build paid more of that than the last.

`verdict_cache.VerdictCache` memoizes the composed verdict, keyed on a content hash of every input it is a function of: both endpoint trees and a SHA-256 of the whole evidence store. The three call sites needing a composed verdict — the span itself, the fix-churn diagnosis, the base-advance transfer — share one cache, bounded at 64 entries, living beside the evidence store in the per-clone `.git/prawduct/` area. Miss, unreadable cache, corrupt entry, foreign schema or unreadable store all recompute.

**A cached verdict cannot be a false PASS.** Git objects are immutable and content-addressed, so they are not in the key and do not need to be; a missing object makes the tree key `None`, which denies a free edge and can never manufacture one. Git-side degradation moves the verdict only toward denial. The residual, stated rather than implied: an `uncovered` computed while an object was transiently unreadable is replayed until the store's next append.

### Syncing your base no longer buys a re-review

**A base advance moved the PR span's start node, so a branch whose own diff had not moved a byte read `uncovered` and bought a full re-review.** Measured in the busiest consumer repo (which merges its base ~20×/day): two of three cumulative rounds on one branch existed only for this reason, and the round after a sync re-raised six of the previous round's findings verbatim — roughly half of a 6-fix branch's review time was base tax.

Both gates — the PR gate and the session-end Stop gate — now attempt a computed **transfer** before reporting `uncovered`. A covered span transfers to the required one when the two spans' judgeable changed-file sets are identical, every one of those files is byte-identical on both ends, and a saved suite run has met the resulting tree. Computed, never stored. Any condition that cannot be verified denies the transfer and today's remedy stands.

The soundness boundary is **byte equality across contexts**, not content equivalence within one: any edit at all to a branch file, comments included, denies it. Candidates are selected by content rather than commit ancestry, which is what makes the rebase case work — rebasing rewrites the commits a branch's facts anchor to while leaving the trees they vouch for identical. A transfer denied *only* by stale test evidence says so, naming a suite run rather than a review round. Granted transfers append a `guard-refusal` fact under guard `base-advance-transfer`, so the rounds this saves are auditable rather than asserted (`prawduct-hook evidence list --kind guard-refusal`).

### Also on cost

**The change log recommends its own merge driver.** On both forced base syncs measured on a consumer repo, 100% of the merge conflicts were prawduct's own record files. **The plan declares its own branch**, so two concurrent branches no longer fight over one product-level `active_build_plan:` scalar. And review prose is priced honestly: comment and doc wording was 42% of finding volume, and the ceiling that produced it is fixed.

**Known gap, stated rather than discovered later:** the verdict cache keys on the version **string**, which is fixed across a development cycle — so it separates a prerelease build from a release, not one `develop` push from the next. Irrelevant to `main`-pinned installs, which is the documented install reference.

**A Critic finding now says whether it found an instance or a class — and fixing the sites it named is no longer a resolution.** The most expensive review failure is the cheap-looking one: a finding names two files, you fix those two, and the same defect is still in four more. It costs a full extra round every time, and the reviewer usually knew.

### The tell is mechanical, not a judgement call

Say why it broke in one sentence. **If that sentence does not name the site you found, it is a class** — and the sentence itself tells you what to search for. *"The `"--flag" in argv` idiom reads an unknown token as absent"* names an idiom, not a command, so every command using that idiom is a member, and most of them are outside the diff you are looking at.

Findings now carry a `**Scope:** instance | class` line, so what reaches you is a bounded class instead of a list of addresses.

### An enumeration is not a fix

The other half, and the one with teeth: an **instance** closes by fixing it, but an **unbounded class** closes only by a *construction* — one owner every member passes through, or a check derived from the source of truth. A longer list of names is not a resolution, because the next member to be written is not on it.

At `verify-resolutions`, a reviewer grading your fix is now told to re-run the finding's own reason as a search before writing `fixed`. A class finding closed at the sites it happened to name stays blocking.

### Why this ships as review prose

Every one of the Critic's seven goals is already prose, and the observed defect was that *this* prose was absent — not that prose does not work. The escalation trigger is written down rather than left to judgement: if a review after this produces a site-naming finding that does not answer instance-or-class, the answer becomes machine-checkable.

**Known gap, stated rather than discovered later:** `chunk`-mode reviews do not carry the rule yet — their instruction payload is at its size ceiling. `final`, `cumulative` and `verify-resolutions` all have it, and a `chunk`-mode finding meets the rule one round later when its fix is graded.

### Also in this release

**The Critic's escape hatch stops telling you to delete the review it is blocking on.** When a
review cannot finish and the session-end gate keeps firing, the block prints a way out. It used to
print `rm -rf .prawduct/.critic-partials` — and the states that reach it are the ones holding
reviewer output. In the worst of them every reviewer has already reported and the review
is one deterministic step from being recorded, which is the step the gate itself would have run. The
hatch now names `prawduct-hook critic-discard`, which reaches the same place and **archives** rather
than deletes, printing the `critic-restore <id>` that brings the review back as itself. This
release is the one that taught the marker to protect a finished-but-unrecorded review, so shipping
the guard and the contradicting recipe together would have been worse than shipping neither.

In the same pass, `critic-discard` stopped reporting a clean no-op on the one path where it does
destroy something: if archiving fails part-way it falls back to deleting, and it used to say
"nothing to discard" — that now says the partials were deleted and there is nothing to restore. It
also tells you the restore window, because an undo with an unstated expiry is one you find out about
too late.

**The learnings corpus stopped burying its own general rule.** Seventeen rules across three families became three sharp ones — the fix has relatives, your search under-reports, and bound a class by its property rather than its container. All seventeen were saying versions of the same thing in different vocabularies, and none of them fired.

**Two crashes and a silent failure, all found by the rule above.** A plan numbering a sub-chunk (`Chunk 0.1`) tracebacked instead of returning a diagnostic — leading-zero trimming read the id as one token. And the session-end report of an unparseable plan heading was wired to a prose substring, so rewording the message would have silently switched off the only surface that tells you which line to fix.

**The turn-closing block now answers whose move it is.** `NEXT` and `CLEAR` named a *topic*, so the coloured token your eye landed on told you which question was being answered rather than what the answer was — and you still had to read the sentence, which is the cost the colour was spent to avoid. The second line is now one of `RUNNING`, `YOUR TURN` or `COMPLETE`, chosen on a single axis: **what produces the next turn.** A machine event will, so you can walk away; only a human utterance will, so the session is inert until you speak; or nothing needs to. Two rules make this more than a rename. *Precedence:* a turn that needs you is `YOUR TURN` even when work is also in flight, with the copy naming what runs. *No prediction:* a turn where something runs and a decision may be needed **once it lands** is `RUNNING`, because the job may return an answer that needs no decision — this line reports what **is**, never what might be.

There is no `BLOCKED` label. Obstruction is a *reason*, and this block's own rule is that the label is the verdict and the copy is the reason; it now rides as one of three shades of `YOUR TURN` — *just go*, *decide*, *unblock* — which the copy distinguishes by leading with the ask and its cost. The third line is still `SAFE TO CLEAR` or `DO NOT CLEAR`, with the reason as the copy, and it gains one rule: **a turn whose product is findings is not safe to clear until those findings are on disk.** A verdict citing the message the reader is currently looking at is the defect said out loud. `STATE` gives up its "done / blocked / waiting" vocabulary and carries only evidence (what changed, committed or not, suite green or not), both to stop the block stuttering and because splitting evidence from claim is what keeps `COMPLETE` earned rather than asserted.

**One session digest now serves every repo.** The slim variant is retired: `session-digest-slim.md` is gone, and with it the repo-shape classifier that chose between the two. Every repo — framework or product — is injected with the same digest, and where a repo's own `CLAUDE.md` overlapped it, that `CLAUDE.md` was trimmed instead. One carrier per fact, one shipped digest, and a token budget that can see a **new** injected file where the old per-file ceilings could not.

### Four defects an external fleet report found, and the shape they share

A survey of ~840 reflection and learning entries across ten governed repos (issue #661) returned four still-live defects. **Three are the same defect in different clothes: a check that could not run reads as a check that passed.**

**A repo where prawduct was never set up now says so — loudly.** Enabling the plugin starts the hooks, and the hooks fill `.prawduct/` with runtime state, so a never-onboarded repo shows a version banner, a populated directory and firing advisories — and reads as installed. A live repo sat that way for weeks while three advisories fired and not one of them contained the word "onboard": prawduct reported three consequences and never the cause. There is now an **urgent** `PRAWDUCT IS NOT SET UP` advisory that fires only when *every* install marker is absent, so a repo that merely drifted still gets told to repair rather than reinstall.

**`prawduct-hook` no longer ignores an argument it cannot read.** `update-gitignore` took no argv at all, so `--dry-run` was not rejected — there was no parsing, and the reconcile ran. Typing `--help` mutated your `.gitignore`. The guard is at the dispatch site rather than per command, because a per-command fix misses whichever command nobody thought of, and the test derives the command set from the dispatch chain's own source rather than a hand-kept list. `update-gitignore` also gained the real `--dry-run` its siblings taught you to expect. Five commands deliberately still accept free arguments, and `api-contract.md` names them and the nine not yet audited — rather than absorbing them into a confident allowlist.

**A build plan with an unparseable chunk heading was answering with another chunk's contents.** `Chunk 1.2` and checkbox-prefixed headings did not match, and an unmatched heading also fails to *close* the section before it — so a lookup returned 10 body lines instead of 3, verified a different chunk's files, and passed. A silent wrong answer outranks a silent empty one. The signal now scans the whole plan and names the offending line numbers.

**Archived reflections carry provenance.** Each block is stamped with the plugin version and date that produced it, so the corpus can be grouped by release.


## v3.3.4

**An archived plan now says whether it actually finished.** `archive-plan` stamps `unbuilt_at_archive:` into the frontmatter, naming the chunks that stopped it — so filing a plan away no longer erases the difference between work that completed and work that was abandoned mid-chunk.

### The archive was losing the one fact you go there for

The unticked boxes do survive the move — deliberately, they *are* the record of how the work ended. But nothing reads an archived plan's `## Status` roster again, so the fact was preserved somewhere no reader looks. Two archived plans, one clean and one abandoned at chunk 3, presented identically.

**Absence means clean, not unknown.** That is what keeps this additive rather than a format break: a reader that has never heard of the key sees exactly what it saw before the key existed, and the safe direction is the default one.

The field is *derived* from the plan's own Status, not passed in by the caller. A parameter would let a caller assert a plan finished clean while its own boxes said otherwise.

**The middle case is the one that matters.** A plan whose Status roster is missing or unparseable used to produce the same silence as a fully-ticked one. It is now stamped with a sentence saying so — filing an unreadable plan away as clean is exactly the silent-completion this key exists to end.

`--dry-run` previews the stamp before it is written.

This touches **only the explicit `archive-plan` route**. The automatic `plan-backfill` sweep is unaffected and cannot produce the field: since v3.3.1 it refuses incomplete plans outright, so its input is always clean.

### Norm suggestions stop matching against non-words

`prawduct-hook jurisdiction` — the heuristic that suggests which norms govern a piece of work — reduced only `'s` and `n't`, so every other contraction survived whole (`you'd`, `i'll`, `they've`), and the bare-plural rule stripped one `s` off words whose plural is `-es`, minting `enriche`, `matche`, `boxe`.

It normalizes **both** sides — your text and the artifact vocabulary — so a minted token could not match anything: the artifact said `enrich`, the text said `enriche`, and the suggestion ranked worse with nothing to signal it. Three rules now, in order: clitics, the `-es` allomorph after a sibilant, then the bare plural. `series` and `species` are returned whole.

The `-es` membership is measured rather than reasoned — `match`+`es` and `cache`+`s` are the same four letters, so no lexical test separates them. Counted over every `.md` in this repo, the `-es` reading is right after `ch`, `sh`, `ss` and `x` in every occurrence but one. Re-normalizing the full 3,543-word frequency floor under both versions changes 12 words, and all 12 go from a minted non-word to the real base.

Ranking only. No gate changes its verdict, and nothing you have written needs revisiting.

### Also in this release, outside the plugin

Three scopes ship in the prawduct repo itself and reach no consumer surface: the release runbook's install-verification checks now compare `plugin/` **subtree** shas rather than commit identity (the old form could never pass, on any release, for any correct install), a governance ruling that the harness-only-removal exception requires an inert-retention window before a subcommand is deleted, and this repo's own CLAUDE.md trimmed back under the length it teaches.

## v3.3.3

**The `SessionStart:clear hook error` v3.3.2 introduced is fixed. If your sessions started printing a usage dump at startup and once per prompt, update and it stops.**

### What you were seeing

```
SessionStart:clear hook error
Failed with non-blocking status code: Usage: prawduct-hook {clear …
```

v3.3.2 removed two hooks — `build-index` and `user-prompt-submit` — and deleted the subcommands behind them in the same commit. Within one plugin install that is consistent. Across installs it is not: **Claude Code pins a plugin version per project and updates those pins lazily**, then resolves the binary independently of the registration. So for one update cycle your repo ran the *old* hook registrations against the *new* binary, which no longer had those commands.

`build-index` runs at session start; `user-prompt-submit` ran on every prompt. Hence one error at startup and one per turn.

**Nothing was actually broken.** Both hooks were deliberately retired in v3.3.2 and have no work left to do — the error was the only symptom, and no governance check was skipped because of it. Both subcommands are restored as silent no-ops so a stale registration exits cleanly, and they stay unregistered in `hooks.json`.

### If you are still on v3.3.2 or earlier

Update the plugin (`/plugin` → update prawduct) and the errors stop at your next session. There is nothing to clean up and no state to repair.

### Also

`regen-views` and `stamp-merged` — the two other inert commands — were refused with exit 1 inside worktree-isolated subagents, because the disposable-worktree guard treated them as state writes. All four inert commands are now correctly classified read-only, so an isolated agent no longer sees a spurious refusal.

## v3.3.2

**Two advisories that reported things that were not true — and the pre-turn "undocumented requirement" nudge is gone.**

### A blockquoted `Why:` is still a `Why:`

If your norms write their rationale as `> **Why:** …`, prawduct could not see them. Every field matcher anchored at the start of the line, and a blockquote marker is not whitespace — so a product with five ratified `## Direction` sections was told, for a week and across several syncs, that *"no `## Direction` section is ratified in any artifact."*

Fixed at the one point all four matchers read through, so entry detection and the line-joining are fixed together. That second half mattered more than it sounds: a wrapped blockquoted `Why:` used to fold its `>` into the middle of the sentence, which is the text the decay scans (`dead-why`, `stalled-transition`) actually read.

**If you were affected, the advisory clears itself** at your next session — nothing to dismiss, nothing to re-ratify.

### The work-model term tripwire is deleted

The pre-turn nudge that named "terms not found in any governing artifact" is removed, along with its `UserPromptSubmit` and `build-index` hooks and the vocabulary index they maintained. **You will notice two things: one fewer hook at session start, and no more prompt-time nudge.**

It was deleted rather than tuned because it had stopped carrying signal — it reported ordinary contractions (`you'd`, `i'll`) and mis-stemmed non-words (`enriches` → `enriche`) as undocumented domain vocabulary, which is how a tripwire teaches its reader to skim past it.

**The enforcement did not lapse; it moved.** Both the Critic and PR review protocols now carry a `scope-trace:` question — does this capability trace to a documented requirement, and is it reachable end-to-end — which asks the same thing where it can actually be answered against the work rather than against a prompt.

`prawduct-hook jurisdiction` is unaffected and keeps working. Leftover `.prawduct/.work-model-index.json` files are harmless; their ignore entries deliberately stay so they remain invisible rather than resurfacing as untracked noise.

### One norm gained a clause

`architecture.md` § Direction's *every fact has one home* now says a fact is the **whole predicate**, not a token inside it: sharing a constant shares syntax, while sharing the constant *and* the reader that feeds it shares the definition.

This does forbid something it previously permitted, so it is worth a moment if you follow that norm. Nothing mechanical enforces it — the row is Critic-judgment-only — so no gate changes behaviour on upgrade; what changes is what a reviewer asks. It was added because prawduct followed its own norm correctly, sharing one imported constant between two modules, and still got two different answers, because only one of them normalized its input first.

## v3.3.1

**The plan sweep stops recording unbuilt chunks as shipped.** `plan-backfill` now declines a plan whose own progress boxes do not say it finished — and tells you which chunk stopped it.

### What was wrong

The sweep chose plans by one test: does this plan's `scope=` carry a `release=` tag in the change log. That answers *did the scope ship*, and it was read as *did the plan finish*. Those are the same thing right up until a scope ships partially — and then the sweep files a plan away as `lifecycle: completed`, stamped with a release that did not carry all of it, while chunks of it are still live work.

That is not hypothetical. A product on v3.3.0 had `scope=tour` released, two of its seven chunks unbuilt, and the sweep proposed archiving the plan at three consecutive release cuts. The first two were declined by hand, with the reason written down both times. The third went through.

### What changed

Three outcomes now, where there were two:

- every box ticked → archived, as before;
- **some boxes unticked → declined, naming the chunks** — the operator can see what the tool could not decide;
- **no readable `## Status` roster → declined.** A plan with no roster reads as "nothing unticked", exactly like a finished one. Absence is not completion, and two such plans were live in the affected repo.

**`archive-plan <path>` is unchanged and asks no completeness question.** That is deliberate, and it is what keeps this from stranding anything: when *you* archive a plan you are asserting it is done, and a plan whose work stopped rather than shipped was always meant to end as `--state superseded --superseded-by "…"`, which only a person can give a reason for. So a plan the sweep declines is one command from its correct end of life.

### If you are mid-release when you update

You may see a shorter list of plans to archive than v3.3.0 showed you, with the rest under the refusals heading and a reason each. That is the change working. Read the reason: tick the chunks if they shipped, or archive the plan explicitly if the work stopped. Nothing needs migrating, and rolling back only restores the more permissive behaviour.

## v3.3.0

**The backlog service is live.** The readers that went dark at the Issues cutover can see your backlog again — and a build plan's progress checkboxes now mean exactly what they say.

### The backlog goes back on line

v3.2.0 shipped the backlog service *dormant*: the cutover moved the live backlog to GitHub Issues, and every governance surface that used to read `backlog.md` had to be switched off and announce itself as dormant rather than answer from frozen markdown. This release turns them back on, against a local cache rather than a network round-trip.

The Critic's backlog reconciliation walk and its four hygiene checks, the PR reviewer's R-1 and R-2, and the janitor's Backlog Health block each lose their "the live backlog is frozen markdown, so skip and announce it" branch and gain a cache-backed query. The advisory that announced the dormancy **retires by itself** — a probe that stops producing a candidate resolves its own advisory, so nothing had to be removed by hand.

**One capability is new rather than restored:** the changed-file intersection. Ask what backlog items touch the files this branch actually changed, and you get an answer that previously required reading every item's text. Against a real 453-item backlog it returns the tracking item and nothing else, naming the `affected:` entries that matched.

The cache syncs incrementally and queries offline — a re-sync against a 451-item backlog costs about a second and touches the network only to ask what changed. Two checks stay dark and now say so where you meet them instead of in a session-start nag: the neglected-hygiene sweep (the `promoted` status has no Issues equivalent to query for) and norm-exception expiry (it waits on a write path). Two others are **scoped to the markdown backend** rather than retired, because deleting them would have taken a live control from every markdown-backend product to suit a cut-over one.

**Your own writes are visible to your next read.** Every backlog write path now updates the cache, so filing or updating an item and then querying it in the same session returns what you just wrote rather than a pre-write snapshot. The gap that mattered was never provider-side drift — it was the second between an agent's write and its own next command.

### Checkboxes that mean what they say

A build plan's progress checkboxes now mean exactly what they say — `views_enabled` and `regen-views` are retired, and finished plans get an archive instead of sitting in `artifacts/` forever.

Until now a plan's `## Status` block could be one of two different things depending on a setting most repos never knew they had. With `views_enabled` on, the boxes were a *generated view* that only flipped at release, so ticking one by hand did nothing and an in-flight chunk always read as unfinished; with it off, the boxes were the plan's own content. Two meanings, one appearance, and nothing on the page telling you which you were looking at. The setting is gone and only the second meaning remains: **tick a box when its chunk is done, and nothing will overwrite it.** The session gates read those boxes, so this is the reading that was already load-bearing.

`regen-views` and `stamp-merged` still exist and still exit 0 — they print a notice and do nothing, and their removal waits for a major version, so a script or release checklist that calls them will not break mid-run. Release notes live in the change log, which is where they were derived from all along.

Two `/prawduct:doctor` repairs land with it, both preview-first and both taking a single confirmation for the whole job rather than prompting per file. `prawduct-hook lifecycle-repair` removes the dead setting and its generated block, labels a derived `release-notes.md` as the history it is, and deletes the per-plan notes that told readers not to hand-edit checkboxes — that last one is the only piece that still changed behaviour, because a reader who believes it leaves finished work unmarked. `prawduct-hook plan-backfill` moves plans that already shipped into an `archive/` beside them, deciding "shipped" mechanically from the release recorded in your change log. A product that does not tag releases has nothing moved: the set is proposed and you confirm it.

Archiving deliberately does **not** require or correct checkboxes. A plan whose work was descoped can never satisfy "all boxes ticked", and those are exactly the plans that pile up reading as active — so an archived plan may carry unticked boxes, and that is preserved as a fact about how the work ended.

## v3.2.7

An excellent issue title stopped being a suggestion — and a bad row can no longer end a migration.

The issue standard's four §1 title rules were implemented and enforced nowhere: `file` audited
*after* creating the issue, `update` never checked a title at all, and the importer never called
them. That is how a 396-item migration reached GitHub carrying parsed titles up to 2319 characters
against a 72-character budget — only the handful breaching GitHub's own 256 cap ever announced
themselves. All three write paths refuse now. The importer validates the **whole corpus before its
first write**, so a non-conforming source fails in the first second with every offending title
named and nothing created, and the scrub pre-pass is where you fix them.

On `update` the refusal deliberately gates only a title you are **writing**. Changing an unrelated
field on an item whose stored title predates the rule still succeeds, with an advisory line saying
the title was left alone. The narrow scope is the point: an agent, not a human, sits at that write,
so a broader gate would not have blocked those items — it would have made an agent quietly retitle
them while archiving them, which is retro-conformance by the back door.

The importer also stopped treating one rejected row as fatal. A per-item validation failure is
recorded and the run continues; a revoked token or a deleted repo still cuts cleanly, because those
describe the run rather than the item. Five consecutive rejections stop it, since consecutive means
the corpus.

Shipping the length rule alone would have made backlogs *worse* — a scrub rewriting titles one at a
time cannot see that three issues are one defect, and a tighter symptom title entrenches the split.
So the dedup sweep and the migration scrub now ask the altitude question: **would a single change
close all of these?**

Also in this release: the Critic asks the coverage gate before spending a review round, and records
every refusal so the guard can eventually be judged on evidence; a reviewer's partial findings are
bound to the review that dispatched it, so a concurrent dispatch cannot mix them; and the backlog
importer gained a real title boundary, ending the run-on titles at their source.

## v3.2.6

A second Critic dispatch can no longer destroy the review already running — and every state it
refuses now names a command that clears it.

`critic-begin` used to archive an in-flight review's partials and overwrite its manifest with no
check that a review was running. Dispatching over one erased completed findings, and left the
displaced reviewers writing into the new review's directory — where their partials consolidated as
a review that never read those files. Seen three times in the wild; the worst case lost a
three-reviewer review carrying two blocking findings. It refuses now, on a live review marker or on
a complete set of reviewer reports at any age, and `prawduct-hook critic-discard` is the
archive-first way out of the one state nothing else could clear. An orphaned leftover from a review
that genuinely died is still swept, exactly as before.

Not a v3.2.5 regression despite arriving right after it — the gap was present in 3.2.3, 3.2.4 and
3.2.5 alike.

## v3.2.5

**A review round now has a price you can see before the commit that buys it — and a write that would have vanished with a disposable subagent worktree is refused instead of silently lost.**

**v3.2.4 shipped the fix for the over-running review loop, and a consuming repo on v3.2.4 read those carriers and ran six rounds anyway.** That is the datum this release answers, and the answer is not more prose. **`prawduct-hook cost-of-commit`** is the first mechanism that says whether a commit buys a Critic round *before* you make it, rather than diagnosing it afterwards — and it asks `coverage_algebra.is_judgeable_path`, the same predicate the gate charges on, so the two cannot disagree. It prints and advises; it gates nothing, and no caller is required to consult it.

**The price is derived, never quoted.** `telemetry.round_price` reads your own ledger at call time with a sample floor, so the figure is yours rather than a number someone typed into a document — and it states that `duration_seconds` is a reviewer self-estimate, so it is not defended as measured. The `uncovered:` gate message now leads with **which round this is** (`coverage.count_branch_rounds`), so round five stops reading like round one; rounds are attributed by commit lineage, which undercounts at the merge-base by documented choice. And the fix/accept/file trio gains the option it never named: **the ride-along** — carrying a small fix into the next chunk's commit costs nothing extra. There is also a new leg at the **PR-review** layer, which previously carried no such carrier at all: the reviewer is now told, above every finding-producing section, that its own non-blocking findings cost the builder a delta round.

**This scope's own review caught it committing its own failure mode, three ways.** `cost-of-commit` priced a *directory* argument `free` when git could not be read — a builder holding an `index.lock` was told the commit was free — so the "unknown, never free" asymmetry three docstrings claimed was true of the path form only; both forms now degrade to `unknown` and carry the reason. The no-hardcoded-duration guard matched *line shapes*, so it saw `print(...)` and nothing else, and let through exactly the `return`-statement shapes the new code uses; it walks the AST now. Two seconds-to-minutes renderers shipped in one bundle and only one handled the sub-minute case, so the surface that literally states the price could say "about 0 min". And the protocol edited in the last chunk still charged a non-blocking fix "a full Critic round", contradicting the three other carriers that quote the delta pass — a reviewer who believes each NOTE costs a cumulative files *fewer* findings than it should.

**If you follow prawduct's own advice to run parallel chunks in isolated worktrees, your governance writes may have been silently discarded.** `methodology/building.md` recommends `isolation: "worktree"`, which puts a subagent in a worktree forked from HEAD **of which only the code commit is merged back**. prawduct had no representation of that: `resolve_project_dir` followed the session in and governed the worktree as an ordinary peer checkout, so an agent obeying prawduct's own rule — *file it via `/prawduct:backlog`* — produced a write that died at the merge and was told it had succeeded. Reported from a product repo (#594). `gitstate.is_ephemeral_worktree` is the missing predicate, a pre-dispatch guard refuses the write rather than losing it, evidence facts now carry visible worktree provenance, and the delegation guidance states the snapshot and the shared index.

**Relatedly: `.critic-findings.json` survived every dispatch carrying nothing that marked it stale**, and the fix initially reached the direct reader but not the one it was written for. The session briefing's summariser reads the same file and rebuilds the section field by field, so it dropped all three supersession keys and presented a superseded review's counts and next action as current — to the cross-session builder, who by that code's own comment is *definitionally the one who lost the reviewer's report*, and so exactly the reader who cannot check a review id they never saw. The notice now leads the section, ahead of the summary it qualifies. A new **Backlog filing** norm ships alongside: a strong bias to fix rather than file, with a new backlog item justified only when a finding is both orthogonal to the current work and medium or larger.

**Also:** the release-verification workflow added in v3.2.4 could not run until a promotion carried it to the default branch, so its acceptance could only be met by shipping it. It has now run three ways, and that residual is discharged. Repo-local to prawduct; nothing consumer-facing depends on it.

**No gate semantics change for consuming repos, no persisted state formats change, and no migration is required.** The one behaviour that can turn a previously-succeeding call into a failure is the ephemeral-worktree refusal — and on exactly that path the prior behaviour was silent data loss, so a refusal costs a write that would have been lost anyway.

## v3.2.4

**The Critic review loop now tells you when it is over — and the governance checks that had gone silently dark now say so instead.** A consuming repo running v3.2.3 spent **ten Critic rounds on one branch**, rounds five onward fixing warnings that gated nothing. v3.2.3 already said the right thing about when a review ends — in `building.md` and `review-cycle.md`, both of which that session never opened, because the branch had no build plan and so the builder never entered the cycle that would have made it read either. Every carrier was a **pull** carrier; the one runtime carrier appeared in seven reviewer contexts and zero builder contexts. Three carriers now **push** instead. `.critic-findings.json` gains a code-computed `next_action` in the file the builder opens by contract — *zero blocking: the review is over, these gate nothing, here is the `disposition --accept` command with this review's id already in it*. `critic-consolidate` prints the same line as `NEXT-ACTION:`, and both protocol files order the reviewer to relay it verbatim as the last line of their report — which is what closes the single-pass hole, since the reviewer is the one running the command and otherwise its output reaches nobody. And the cumulative gate now **diagnoses fix churn**: when everything that changed since the last review sits in files that review's own findings named, and it left nothing blocking, the gate says so and names `disposition` rather than offering a generic "review again". The discriminator is always what moved the tree, never a round counter — a post-merge round that a counter would call waste is not waste, because the merge brought unreviewed lines in.

**Two narrower supply-side fixes ship with it.** `verify-resolutions` exists to answer one question — were the named findings resolved? — and it was also walking the fix delta at full severity, handing back WARNING/NOTE findings that are definitionally round N+2's inventory. New findings in that mode are now **BLOCKING-only**; anything lesser is reported as an OBSERVATION in prose, where it informs without becoming work. Five classes stay blocking regardless (a weakened or deleted test, a dropped requirement, changed behavior with no test, security in changed code, fix-by-fudging) — and the directive now says which of those it is *citing* and which it is *escalating*, because the change's own review proved the original "these are already BLOCKING-rated" claim false for two of the five. A safety argument resting on a false claim is not a safety argument. Separately, a finding whose only subject is an inert count is capped at NOTE, and `numeric counts` was removed from the Goal 1 target list — leaving it there made the count finding an *instruction* rather than an accident.

**If you write `**Why:**` instead of `Why:`, four norm signals have been silently dark in your repo.** All five emphasis forms of `Why` / `Status` / `Rulings` / `Retroactivity` now count. The same pass settled what a `## Direction` norm entry *is*, mechanically: **field-bearing**, not Why-bearing. A failing test forced that correction and the fixture was not edited to accommodate the code — a Why-only definition makes doctor Health Check #10 vacuous by construction, since the whyless entries it exists to flag would stop being entries at all.

**A `## Direction` heading is not a norm registry, and its absence is not health.** Field-reported from an unrelated product's onboarding, where the session walked into both halves in sequence — the second while fixing the first. A heading with nothing under it certified as a ratified registry, so a repo whose only `## Direction` section was a prioritised list of undone work would have had doctor check #10 reporting findings against that roadmap indefinitely. And the *absence* of a heading permanently silenced the norm-health sweep for any product that homes its norms in the preferences Enforcement table — a legitimate homing that got no reminder at all, ever, with no signal that it was missing.

**The fix above reaches new onboards only, so this release also ships the repair for everyone else.** `init_product` copies a template only into a destination that does not exist, so **every already-onboarded repo** still carries the two illustrative rows the norm-index template used to ship with — still reads as having a ratified norm registry, and is still nudged about a sweep it owes nothing to. `prawduct-hook norm-index-scaffold` detects them and doctor **Health Check #14** offers to remove them: reported, never applied unasked. Detection is exact-match against the rows prawduct actually shipped rather than a guess at what a placeholder looks like, so a scaffold row you have since edited is yours and is left alone.

**A `verify-resolutions` review could persist its resolutions against a tree in which none of the fixes exist.** "Has a commit landed since the prior review?" was answered by tree inequality alone — and that question has two answers that look identical and mean opposite things. The second (the prior review vouched for a **dirty** tree, and nothing has been committed since) is not an edge case: it is the ordinary shape of a `chunk`-mode review, measured at **136 of 402 review facts in one clone's store, roughly a third**. Read as a committed delta the interval inverts: `files_changed` describes the chunk being deleted rather than its content, record-lint grades pre-fix content and reports findings already discharged on disk, and — the load-bearing one — the resolution facts, which lift BLOCKING findings, land against the tree from before the fixes. Unsound, not merely noisy. The repair changes behaviour **only** when the working tree is dirty, and adds, removes and retypes no fact-schema field.

**Two runtime assumptions that held only on the machine they were written on.** `atomic_write_text` wrote at the *locale* encoding while every reader opens utf-8 — latent because the early callers write ASCII JSON, and `.session-handoff.md` is not one of those and routinely carries em-dashes; on a non-UTF-8 locale the round trip was lossy and non-ASCII raised at the write. And `audit-learnings`' sentinel runner spawned a bare `python3`, which under any virtualenv is a different interpreter from the one running the audit — so every sentinel reported failing. That one is worse than a noisy diagnostic: the audit decides which learnings are *structurally enforced*, so a false-failing sentinel argues for retiring a rule that is in fact still enforced.

**If you keep a prawduct checkout alongside the installed plugin, your reviews may not have been recorded.** Inside a framework checkout, a bare `prawduct-hook` on `$PATH` resolves to whatever plugin the environment installed — in the observed instance, a sibling worktree's checkout. `critic-begin` ran that foreign binary and wrote **no** kernel-v3 manifest: no error, no manifest, and the `SubagentStop` consolidation no-opped the same way, leaving reviews unpersisted. A governance write that reports nothing while doing nothing. The guard keys on **binary identity**, not version equality — deliberately, because a checkout is routinely ahead of its own manifest between releases, so a version comparison would have passed the very skew it was written to catch. Posture follows what the command produces: an agent-invoked governance write refuses and names the binary to run; a harness-invoked hook takes a loud stderr note and proceeds, because a refusal a hook cannot act on would break SessionStart in every framework checkout. **This release is when that fix goes live** — a guard shipped inside the binary cannot protect an invocation of a binary that predates it.

**New: `prawduct-hook check-released vX.Y.Z` verifies a release from the outside.** Every version file present in the tag's tree agrees with it — read at the tag's own tree, never your checkout — the tag is contained in `origin/main`, and a GitHub Release exists. Run it against any release before this one and it fails, because a pushed tag lands on `/tags` and prawduct's Releases page stayed empty for every one of them. That is the defect reported as "no tag on GitHub", and nothing in the release process could see it: every check was a git command run by the person doing the release, so nothing ever asked what a *consumer* receives. **Three outcomes, not two** — exit 0 verified, 1 a check failed, **3 nothing failed but a check could not run** (no `gh`, no `origin/main`). Folding 3 into *passed* is how it first shipped in review, and it would have gone green over an empty Releases page. The command is operator-invoked and gates nothing.

**Your product declares which files carry its version.** `check-released` initially applied prawduct's own layout to every governed product, so a product using setuptools-scm, or carrying a tooling-only `pyproject.toml`, was graded against a layout it never claimed and told `not-released`. Set `release_version_files:` in `.prawduct/project-state.yaml` — path, format, and the **key path** where the version lives. **The posture splits on provenance:** a *declared* file that is absent, or present without its declared key, is a real defect and reaches `failed` — you said you ship that file. Undeclared, the built-in list is a **guess**, so it may only reach `ok` or `unverifiable`, never `failed`; a disagreement found through the guess is still reported in full, with the one edit that would make it a failure named. The declaration is read from the tag's tree, so reorganising your layout cannot retroactively fail an old release, and a release cut before the key existed grades through the fallback. Two further false reds closed: `git rev-parse` exits 128 for both "no such tag" and "not a git repository", and every non-zero was read as the first — so the check produced a confident `not-released` about a release it had never assessed, from a directory that could not have looked at one. TOML reading now delegates to stdlib `tomllib`, which costs an honest `unverifiable` on Python 3.10 and **deletes** the hand-rolled parser rather than teaching it about tables.

**Also:** prawduct had no `.github/` of any kind, so every release it ever cut shipped on a suite that ran when a human chose to run it. There is now CI on every push and pull request across a 3.10-and-3.14 matrix — the declared floor and current — plus a tag-triggered job that runs `check-released`. The first CI run was red on three latent defects that no local run could have shown, none of them in the feature. **CI verifies a release; it never publishes one** — an owner ruling, pinned by a guard test, because publishing notifies watchers, is not cleanly retractable, and a tag-push trigger has no human present when it fires. No gate semantics change for consuming repos, no persisted state formats change, and no migration is required.

## v3.2.3

**Learnings now fire where the mistake gets made rather than waiting in a file to be read — and every turn ends by telling you where things stand.** A corpus of 159 learnings was not changing behaviour, and the diagnosis was *delivery*, not authoring: the rule that would have caught four false claims in a consuming repo was already there, already general, already well-worded. A rule read at session start competes with the whole rest of the context by the time the claim gets written. So two rules moved out of storage and into the code path that runs at the moment they apply — *green is evidence only about what could have made it red* now prints at `test-evidence record` when the record shows judged code changed, and *a resolution is a claim about the tree* prints at `critic-begin --mode verify-resolutions`. **A limitation that was real when this was drafted and is closed in the same release:** the first directive was gated on Python-symbol matching, so it did not fire in a Swift, Go, Rust, C# or TypeScript product. It now triggers on any changed file that needs review coverage — see *"One of the two learnings this release moved into the code path was firing only in Python products"* below.

**`audit-learnings` gained `superseded-by=`.** Retiring a rule because a broader one replaced it is what every consolidation is, and it was previously an unauditable hand-edit — which is a large part of how a corpus reaches 159 rules with near-duplicate families in it, since adding is cheap and merging is not. The retired entry's historical copy names its replacement, so a reader who remembers the old rule finds a forwarding address rather than a hole. It fails closed on every ambiguity: unresolvable, ambiguous, self-referential and empty pointers all error rather than retire. Prawduct's own corpus went **159 → 149** using it, with every retired rule's distinguishing instance preserved in its successor.

**Agents now close a turn with a fixed three-part block — `STATE`, `NEXT`, `CLEAR`.** Both reports behind this came from consuming repos, and neither was about a gate being wrong. A correct "safe to `/clear`" sentence sitting in the middle of a long closing summary is a signal not sent, because someone returning to a wall of text reads the bottom and nothing else. The larger half: after a 30–120 minute build your question is not *may I clear?* — it is *did it work, what happens next, and am I the blocker?* You should notice this at the end of every work cycle.

**Two new `## Direction` norms.** *Goals and verification bind; prescribed method is advice* — where a governing artifact prescribes **how**, that is the author's guess made before the code was read, and a builder who finds a better route takes it and records why (verification structure is carved out and still binds). *Every fact has one home; every other mention is a reference to it* — reframing the review question from "do these agree?" to "why are there two?".

**If you are about to migrate a backlog to GitHub Issues, read this one.** Prawduct migrated its own — **371 items, 0 stranded, 0 collisions** — which is the first time the path ran at real scale, and it surfaced a defect in the instructions rather than the code: the scrub runbook told you to apply post-import dispositions **before** running `verify-migration`, and that ordering turns owner-approved merges into a false failure, because the gate compares each item against its *source* status. Step ordering is corrected. The service remains **opt-in** — your backlog does not migrate on upgrade, and nothing changes until you run the migration yourself. The completeness gate also now catches an item that arrived at the wrong status, which it previously could not see.

**Prawduct now tells *you* when it updated itself — and surfaces advisories that need a decision.** Everything prawduct said about itself, it said to stdout, which this project's own norm defines as the *agent's* channel; the version banner then marked itself shown, so it never rendered again. An auto-updating install announced each release exactly once, to nobody who could act on it. There is now a relay directive at each emission site: the version-delta block asks the agent to tell you what changed, and the advisory block does the same for anything at `warn` or `urgent`. Both fire only when there is news — `info` advisories are deliberately excluded, because a channel that nags every session is one you learn to skip, and that would cost the `warn` case the attention it exists for.

**`test-evidence record` counts test cases instead of trusting a reporter's `tests=` attribute** (thanks to **@Jason-Vaughan** for the report and the fix). That attribute means different things to different runners — all descendants under Ant-style conventions, direct children under `node:test` — so no way of summing it is right for both, and a suite with nested describes could record 6 real tests as 2, with the error growing as nesting deepened. Counting leaf `<testcase>` elements is correct under both with no reporter detection. Top-level suites that report only attributes and no cases still fall back to those attributes, decided **per suite** rather than once per run, so a summary-only environment ingested alongside a normal one keeps its failures rather than silently contributing zero. (A summary-only suite *nested inside* a leaf-bearing one is a known exception and still contributes zero.)

**If the Critic looked dead to you, it probably wasn't.** "The Critic died" reports traced to three compounding false signals rather than a dead review. The liveness marker carried a `pid` belonging to the short-lived dispatch process, dead within milliseconds of every *healthy* review; no reviewer wrote anything observable until it finished, so "zero partials" eight minutes in read as "nobody started"; and a re-dispatch overwrote the first review's manifest, erasing the evidence that it had ever run. One fix per signal: the `pid` field is gone, each reviewer writes a marker when it starts, and a re-dispatch archives rather than clobbers. If you have been re-dispatching reviews that were still running, this is why — and it was costing you double.

**The Critic now blocks on cross-component message contracts.** In chunk mode, Goal 1 covers whether the signal one component sends is the signal another awaits. The filing case was a two-process app whose consumer waited on a terminal message the producer's success path never sent: types matched, and unit and IPC tests were green because the fixtures synthesized the very signal the real producer omitted, so in production the flow hung forever. It was caught only because someone hand-wrote a pointed reviewer prompt — making detection depend on the prompt rather than the protocol. Two smaller Critic fixes ship with it: `discovery.md` now asks where your risk surfaces are (declaring nothing silently kept you at the floor and never told you it could be otherwise), and a BLOCKING finding that is *superseded* rather than resolved no longer strands its own advice.

**Migrating a backlog now verifies before it disposes of anything.** `verify-migration` compared each migrated item against the *source markdown*, so an owner-approved fold of a duplicate registered as a failed migration — and the scrub runbook told you to apply those dispositions first. Both were defects prawduct found by running its own cutover and had fixed only for itself while the fleet still shipped them. Alongside: `regen-views` always writes now, so one bad scope no longer freezes every view; a review records which plan it is of and which tree it read; and an issue with no prawduct provenance is no longer dropped from `counts` entirely, which had made the items least likely to be looked at the only ones the tooling could not see.

**A drifted install reference now surfaces itself at session start.** A repo can commit an install reference pinned to a fixed release ref, or with `autoUpdate: false`, or with `enabledPlugins` switched off entirely — and nothing said so. `/prawduct:doctor` asserts the contract, but you have to run it, and nobody health-checks a repo that appears to be working. An advisory now fires on the drift and clears itself when the committed file is fixed. **What the drift costs is narrower than it sounds:** the committed reference and your machine's `known_marketplaces.json` are decoupled, so a repo pinned at an old ref still runs the current plugin on a machine that is already configured. The drift is inert for you and strands the *next clone* — which is exactly why nobody notices it.

**If your repo was onboarded before this release, `/prawduct:learnings` has been pointing you at something you never received.** The skill points at a descent-obligation marker in your own `learnings.md` rather than restating it — one fact, one home. But only `init-product` ever wrote that marker, and only into a `learnings.md` that did not exist yet, so **every already-onboarded repo lacks it** and nothing backfilled it: not onboarding, not migrating, not a re-run. The defect was closed for the empty set and open for the real one, and it survived because this framework's own repo has the marker — its state stood in for the propagated contract until someone looked elsewhere. `/prawduct:doctor` now detects it as **Health Check #13** and offers the repair, printing the exact block at the exact line and writing only on your yes. A marker that is present but appended to the *end* of the file is reported as **misplaced rather than moved for you** — inserting a block the framework already ships to new products is bounded and reviewable; relocating a line you wrote is not. **Alongside, two smaller surfaces stopped answering confidently for a state you were not in:** `/prawduct:doctor`'s coverage report graded a freshly-onboarded repo as *degraded* while the nudge it claims to mirror correctly stayed silent — it was re-deriving a layer instead of asking the probe, and a repo with no source and no `docs/` is owed nothing yet. It now calls the probe, and both output modes distinguish "nothing is owed yet" from "everything is satisfied," which had previously printed as the same clean bill (`--json` gains an additive `discovery_expected` key). And a link in shipped documentation resolved to a path that exists in no consumer's plugin cache; a new check now verifies that intra-repo path references actually resolve, keyed on the *forms* that mean "go read this" — tool grants, command position, markdown links — rather than on anything that merely looks like a path, so prose discussing a filename is not a false positive.

**One of the two learnings this release moved into the code path was firing only in Python products.** *Green is evidence only about what could have made it red* triggered off a signal that a helper populates by grepping **Python** symbols, so in a Swift, Go, Rust, C# or TypeScript product that signal is empty on every run and the directive was **silently dark** — which is the one failure a directive cannot report about itself, and a direct violation of this framework's own standing rule that it must never be specific to Python. It now also triggers on any changed file that needs review coverage, reusing the single predicate the review machinery already uses to answer that question. That choice matters more than it looks: matching a list of source extensions would have reproduced the same defect one language at a time, whereas the predicate classifies by *exclusion* — framework metadata and unprotected prose are out, everything else is in — so a language nobody has heard of fires the directive rather than going dark. The widening is a strict addition to the old trigger, not a replacement, so nothing that fired before stops firing.

## v3.2.2

**Review depth is now a risk question rather than a file count — and no repo is reviewed less than before.** The Critic's coordinator (three parallel reviewers) used to fire at 5+ changed files. It now fires when a change touches a **risk surface**, or changes 12+ *judgeable* files. If you have declared nothing, nothing gets cheaper: prawduct's own defaults still escalate, and beneath them the old 5-file rule stands untouched. **What can change without you asking is depth going UP** — a two-file change touching your `skills/`, a `*hook*` script, or a contract path you listed in `boundary-patterns.md` now draws three reviewers instead of one. Declaring `risk_surfaces:` in `project-state.yaml` is how you tell prawduct where your own risk lives; the template shows the shape. This replaced a rule that counted files without asking what they were — measured against 82 recorded reviews, keying on file count alone would have sent 54% of historical blocking findings to a single reviewer, because record-heavy changes are usually *governance* changes and that is where the blockers are.

**Fast reviews got much cheaper.** A `chunk` or `verify-resolutions` review runs three goals but was loading the full seven-goal protocol to do it — **~10,500 tokens down to ~1,875, an 83% cut**. These are the reviews you run between chunks, so this is the wall-clock you feel most.

**Record bookkeeping is now machine-answered at dispatch instead of costing a review round.** Chunk-deliverable existence, `governed_by:` gaps against a cited artifact's norms, suite-total test claims in prose, and `learnings.md` entry shape are all checked in code and handed to the reviewer as answers. Two further checks were built, measured at zero true positives, and deleted rather than kept.

**Also:** the FILE disposition bar is tighter (filing a finding now requires the work to be genuinely large *and* not absorbable into current work — deep context on a small problem is a FIX signal); two architectural norms now bind (prawduct guides and reviews but never implements, and is written in Python without being specific to Python — gates dispatch per file, and a language with no rules reports `unchecked` rather than silently passing); and one gate relaxation was built, tested, and reverted as unsound.

## v3.2.1
**Your Critic reviews may have been running three times slower than they needed to, and the review-cost numbers they feed could double-count.** Two fixes to the review data plane, both reaching every installed repo. **Coordinator reviews now fan out.** A `final`/`cumulative` review at 5+ changed files dispatches three reviewers, and nothing in the framework ever said to launch them together — the parallelism rode an ambient harness default that varies between sessions, so some sessions paid for three reviewers and got the wall-clock of three *sequential* reviewers. It is now specified in both dispatch surfaces and pinned by a test, so it cannot silently revert. **One review can no longer anchor two ledger events.** `review-stats` counts governance-ledger lines to report review cost and yield; the anchor had no idempotency key, so a re-materialized dispatch or a crash between the fact append and cleanup could log the same review twice and inflate exactly the numbers you would use to decide whether review is proportionate. A probe now closes that replay path — honest limit: a genuinely concurrent overlap is narrowed, not eliminated, because there is no lock yet, and that residual is tracked rather than papered over. **Also new, and inert unless you use it:** `prawduct-hook disposition` records a finding's ACCEPT/FILE answer as a fact and `render-dispositions` derives the census for a change-log entry or PR body — so the count of what a review decided stops being hand-written prose that drifts, and it reports how many findings are still undispositioned. No gate semantics change, no state format changes, and no migration is required: the new fact kind is additive and older readers coexist with it.

## v3.2.0
**The GitHub-Issues backlog service ships — dormant — and skill-only sessions stop silently skipping the reviewers.** Three releases in a row said the backlog service was "deliberately not in this release"; it is here now, and it changes nothing until you ask it to. **The backlog service** lands as `plugin/lib/backlog/` with `/prawduct:backlog` repointed onto a GitHub-Issues adapter, but routing is opt-in per repo on a single `backlog_service_repo` key in `.prawduct/project-state.yaml`. Unset — the default, and what `init-product` writes for new products — means the markdown backend, byte-for-byte the behaviour you have now; the migration advisory does not fire on upgrade. **If you do nothing, you see no backlog change.** The cutover path itself is deliberately still held: its blockers are open, prawduct has not migrated its own backlog, and the honest state is "the subsystem is present and inert" rather than "the migration is proven." Everything the service touches was taught to *state* dormancy rather than be quietly wrong about it — the PR path stops resolving `closes:` against a frozen markdown file, the janitor's Backlog Health reports which backend it actually read, and the backlog checks say when they cannot know. **The defect worth upgrading for is separate: skill-only sessions have been skipping the reviewers since the plugin relocation.** A session whose work ran entirely through skills could reach session end without the review gates engaging — a documented safety net that had quietly stopped being load-bearing. Alongside it, `verify-chunk-refs` was verifying **one** file reference for an entire release and reporting `ok`, which is worse than reporting nothing. **Review machinery** — the composed-coverage gate was probing an equivalence relation one pair at a time (quadratic in changed files; now it isn't), the review loop had **no exit condition** and relied on the builder to supply one, and the Critic's "file the rest" disposition was a backlog pump the framework was running on itself: findings are now *dispositioned* — fixed, accepted with a reason, or filed — rather than filed by default. **Release governance (mostly ours, one consumer note).** The release runbook could publish work that was not fit to ship: its only precondition asked *"is anything unreleased?"*, never *"is everything fit to ship?"*, and on v3.1.2 those diverged — following it literally would have published a subsystem with all four of its go-live blockers open. There is now a Phase 0 releasability gate (`check-releasability`) that enumerates every release-pending scope and fails closed, a second runbook for the pruned-promotion shape that prawduct has now used twice, and an amended promotion norm: `main`'s tree is a *fully classified* snapshot of `develop` — every scope shipped or withheld behind a named blocker — with content-identity as the expected outcome of a whole-develop promotion rather than the invariant. **Consumer note, stated rather than buried:** `check-releasability` is prawduct-release-specific and ships in every product's CLI, where it has nothing to do; it is inert unless invoked. Finally, `.prawduct/.handoff-notes.md` is now *prepared and reconciled* rather than proposed and stacked, so forward context stops growing a new layer every session. No gate semantics or state formats change for consuming repos, and no migration is required. Both release runbooks ship with `last_verified: null` — this release wrote the pruned procedure and, being a whole-develop promotion, did not execute it.

## v3.1.2
**`claude --resume` no longer destroys the session evidence it resumes, and the Critic's per-reviewer consolidation trigger fires for the first time since it shipped.** Two things that had been quietly wrong for every consumer. **Session boundaries** — `clear --session-start` was registered on `startup|resume|clear`, so resuming a session ran a full *boundary* reset on a session that had not ended: it folded your model-authored handoff notes into a handoff, archived the reflection ledger away mid-session, and re-captured all three session anchors, which silently narrowed the session Critic gate's jurisdiction to post-resume work only. `fork` (`--fork-session`, `/fork`, `/branch`) had been getting no hook at all — and because it allocates a new session id while the parent is often still running, it is the source where a boundary reset would destroy a **live** session's evidence rather than a finished one's. Orientation and boundary are now separate acts, split by matcher: `startup|clear` runs the boundary, `resume|compact|fork` runs orientation only. Verified end-to-end against the real CLI, and the guard is a partition property over a pinned roster of all five documented sources rather than a spot-check — a spot-check on `compact` is exactly what let `fork` go unnoticed. The handoff also gains a **forward channel**: `.prawduct/.handoff-notes.md` is yours to write and is never machine-overwritten, where the generated `.session-handoff.md` previously clobbered model-authored context unconditionally — preserved only when the machine had nothing to say, i.e. exactly when it mattered least. An undelivered note is announced to the next agent instead of vanishing. **Consumer-visible tradeoff (deliberate):** a `.gates-waived` waiver now survives an unbounded number of continuations and clears only at a boundary — correct, since a waiver is session-scoped and the session continues, but longer-lived than before. **The Critic's `SubagentStop` trigger had never fired** — not in any repo, on any release that shipped it. Its matcher was the bare `critic-reviewer`; for `SubagentStop` a matcher of only letters, digits, `_`, `-`, spaces, `,` and `|` is a literal (one exact string, or a `|`/`,`-separated list of exact strings), while the runtime `agent_type` of a plugin subagent is the plugin-scoped `prawduct:critic-reviewer` — so the two could never compare equal. No reviews were lost, because the session-end backstop still blocked on the lingering marker; what you actually got was a documented safety step turned load-bearing. CLAUDE.md describes running `critic-consolidate` before reading `.critic-findings.json` as "an idempotent no-op when the trigger already landed it" — it never landed it, so anyone who skipped that step read the **previous** review's findings. Fixed to `(^|:)critic-reviewer$` and pinned by a test that encodes the documented matcher rule, so a future simplification back to the bare name breaks loudly. Rounding it out: the build-plan "which chunk is current" question now has one answer instead of three, the handoff stops reporting a finished plan as active, and the methodology guides name the handoff's forward channel rather than only the file the agent must not write. No gate semantics or state formats change. The GitHub-Issues backlog service is still deliberately **not** in this release — its migration path remains unproven end-to-end and ships when it is.

## v3.1.1
**The plugin stopped shipping prawduct's own internal state to your repo.** `marketplace.json` declared `"source": "./"`, so the entire prawduct repository became the distributed plugin — its backlog, learnings, change-log, every build and release plan, its test suite and internal requirements docs, roughly 4.9 MB of *another product's* documentation sitting in your plugin cache, in a directory skills legitimately tell a model to read. Nothing was secret, but a broad glob under `${CLAUDE_PLUGIN_ROOT}` in your repo could return prawduct's open backlog items as though they were yours, and confidently wrong context is the failure this framework exists to prevent. The plugin now installs from a curated root: **109 files, 1.7 MB**, containing only what you actually run. Verified by real install rather than assertion, and pinned by a test that asserts the boundary in both directions. One caveat if you are upgrading rather than installing fresh: plugin caches are version-keyed, so every prior version directory stays on disk alongside the new one and still holds the old contents. What loads is clean; the stale copies are inert. They accumulate per config directory, so if you run more than one Claude Code profile check each — `du -sh ~/.claude*/plugins/cache/prawduct/` — and delete the version directories below `3.1.1`. Two sampled machines measured ~90 MB each — one across four profiles, one across two — so treat it as per-profile-per-machine accumulation rather than a fixed amount. `claude plugin prune` does not remove them. One new capability and a batch of review-machinery fixes round it out. **`/prawduct:runbook`** — the framework pointed at runbooks in three templates (operational spec, observability strategy, failure-recovery spec) and never said how to write one; it now ships `docs/runbook-authoring.md` (rules plus the evidence behind them), `templates/runbook.md`, and a skill that surveys, authors, and reviews. The guide was validated by *use*, not by reading: fresh agents authored real runbooks from it and their output — not an analytic audit — decided its final shape. Deriving prawduct's own release runbook from it immediately found two version files the release process had never named, one of them three releases stale. **Review machinery** — `critic-consolidate`'s incomplete no-op now reports whether reviewers are in flight or dead instead of a bare `0/3 partials`, which was being read as "the fork died" and answered with a duplicate roster at double cost; a waiting session is told to stay audible rather than idle its prompt cache into expiry; `verify-chunk-refs` stops raising false `missing-ref` on `path:line` citations and chunk-local `new` declarations, and its `cannot-verify:` exit is now BLOCKING rather than silent; the cumulative-critic gate explains a stale `origin/<base>` instead of failing opaquely. **Four defects filed upstream by a governed product** are fixed — `critic-consolidate` fail-closing on a file-less finding, `verify-chunk-refs` mis-parsing `## Chunk N (ID)` headings, `verify-resolutions` mis-anchoring so the cumulative gate stayed `uncovered`, and `critic-begin` blind to a wrong worktree. Plus the **SessionStart banner names which plugin code is actually loaded** (local checkout vs marketplace copy), and the Stop hook names the tree its gates actually evaluated. No gate semantics or state formats change. The GitHub-Issues backlog service is deliberately **not** in this release — it remains unproven end-to-end and ships when it is.

## v3.1.0
Two features and a posture release. **Structural coverage** — the framework can now see what was *never created*: a three-layer advisory chain keys off what a product *is* (its recorded structural characteristics) to expect what it should therefore *have* (seven strategy-class artifacts), staged one nudge at a time, dismissible, never blocking. Minimal-documentation products satisfy the whole chain in three cheap steps (record characteristics; `coverage-scaffold --apply`, where a one-line "(not relevant — reason)" stub IS coverage; a doctor-confirmed "none to ratify") — prawduct is opinionated that absence be a recorded decision, not that documentation be voluminous. **Norm lifecycle** — norms bind, descriptions track: `## Direction` statements in governing artifacts now carry normative authority with an owner-ratification flow (surfaced by exception, never a flat wall), Critic/PR enforcement scoped to adoption (a norm-less repo gets NOTEs, never blocks), and time-domain health sweeps. **Merge commits are now the default everywhere** — `gh pr merge --merge` in the PR skill *and* an ambient standing rule (CLAUDE.md, both session digests): never squash/rebase-merge unless `project-preferences.md` says so or you ask; a failing `--merge` is surfaced, never silently downgraded; squash-configured branches are single-use (squash strands a reused branch's merge-base, causing re-review of already-merged work — the bias itself is a model prior at unguided decision points, which is why the counter is ambient). **Test evidence meets real environments** — `test-evidence record`'s interpreter fallback can no longer persist a wrong-environment false-red (refused loudly with migration guidance), is deprecated-by-nudge, and the new `test_commands:` list lets a polyglot product (iOS+Android game; SQL+Python+React app) declare one environment-aware invocation per suite with counts aggregated into one record — misparses refuse loudly, never partial; `--from-junit` is repeatable to match. Plus **Principle 24 — Retrieval Over Generation** (before a consequential decision, do the cheapest check that could change it — read the mechanism before tuning it, search practice before working around a behavior), the seventh strategy-class authoring template (`architecture.md`), and prawduct's own 20-norm ratified registry.

## v3.0.5
The SessionStart briefing no longer **enumerates sibling worktrees**. When a repo had multiple git worktrees, the briefing listed each sibling as `- <branch> @ <path>` — which read as a menu of adoptable work and could lure a session into working in a worktree it did not launch in, colliding with that worktree's own session. The enumeration is removed; the briefing now orients the agent to its own worktree only ("work and gates are scoped to THIS worktree only; other worktrees belong to their own sessions; do not read or modify them"). Worktrees remain discoverable on demand via `git worktree list`, and gate scoping is unchanged. A single-worktree repo sees no difference.

## v3.0.4
Durable artifacts now stay self-contained — an **ephemeral-reference firewall** keeps build-cycle scaffolding out of durable product artifacts. Chunk labels ("chunk 03"), build-plan names, and work-cycle names are the most ephemeral things in the system — deleted at merge/release or swept by the janitor, and not even unique (every project mints a "chunk 03") — so a code comment or long-lived spec that references one becomes a dangling pointer the moment the plan is gone. The rule is installed across the standard carrier surfaces: a Principle 13 (Coherent Artifacts) clause, a builder rule in the building guide, the always-injected session digest (so it reaches migrated repos), and a **Critic Goal 4 check** (a *product* durable artifact — a comment, docstring, or long-lived spec — anchoring its meaning on an ephemeral build id → WARNING). The load-bearing distinction is **product-artifact vs build-cycle bookkeeping**, not durable-vs-ephemeral files: change-log `chunks=`, backlog `closed-by:`, and operator-verification legitimately cite chunks because there the identifier *is* the record of the work. No gate semantics or state formats change for consuming repos — this adds one review check plus authoring guidance; a deterministic grep tripwire was deliberately deferred (case-law-first).

## v3.0.3
Test-evidence freshness is now **tree-validated**, not just session-scoped. `tests_are_current` previously keyed only on WHEN a run happened (the session timestamp), so a restart with no code change, a `.prawduct/*.yaml` governance-metadata edit, or a doc-only edit all re-staled evidence and forced a full-suite re-run — v3 had tree-anchored REVIEW evidence but left TEST evidence on the timestamp model. Now an **additive** tree-validity clause makes `test-status` read *current* iff the run is session-fresh **OR** the judgeable-scoped working tree is byte-identical to the tree the recorded run ran against (`evidence_tree`, captured at `record`; skipped for the `--from-counts` hand-count on-ramp, which carries no tree). It is a pure disjunction that only ever relaxes stale→current — structurally incapable of the false-STALE class that retired the earlier content-hash fingerprint and `git_sha` — and it classifies paths (`is_judgeable_path`), never file contents. Net effect: a restart, a governance-metadata edit, or a doc-only change no longer forces a redundant re-run, while any judgeable-path change still stales evidence and demands a fresh run. **Consumer-visible tradeoff (owner-accepted):** freshness now tracks the tree, not the clock, so an unchanged-tree session no longer *incidentally* re-runs the suite as an environment-drift/flake safety net — a dependency or toolchain change under an otherwise-unchanged tree won't trigger a re-run on its own. Zero-touch upgrade: `evidence_tree` is optional, pre-clause and hand-counted records fall back to the session-fresh clause, and a downgrade ignores the field — so both ship and unship are safe.

## v3.0.2
A declared `test_command:` no longer forces a full-suite re-run just to stamp test evidence. The cheap ingest on-ramps now compose with a declared command: `--from-junit` ingests the JUnit report the declared command already emitted (the command must emit JUnit, so the report is honest machine-backed evidence), and `--no-rerun`/`--restamp` refresh the timestamp and coverage half without a run. Only `--from-counts` stays rejected alongside a declared command — hand-typed counts are the one on-ramp with no artifact and reopen the scoped-subset trap the knob closes, so its error now redirects you to `--from-junit`. The run-path checks (the `{junit_xml}` placeholder, no extra pytest args) apply only when the suite is actually run. Surfaced by a v3.x product session re-running a 17,777-test suite twice per stamp.

## v3.0.1
Reviewers now run on the **session model** — reviewer-model tiering is removed. Model choice previously lived in skill prose that mapped a diff's risk "tier" to a model (the Critic coordinator pinned `opus`; both the Critic and PR reviewers escalated to Fable on the `escalate` tier), and because `escalate` fires for nearly any declared risk surface, reviews escalated to Fable constantly. That intelligent switching is gone: the Critic and PR reviewers inherit whatever model the session is on (opus reviews as opus, fable as fable), with no `model:` override. The `classify-diff-risk` command, the Critic `--tier` telemetry, and `review-stats` model-family aggregation are retained (inert) so the mechanism can be restored later; nothing in gate semantics or state formats changes for consuming repos.

## v3.0.0
Review evidence becomes a composable fact store — a breaking rewrite of the review data plane that is nonetheless a **zero-touch upgrade for consuming repos** (no migration commit, no repo diff, no manual step). Since v2, review results lived in single-slot, per-worktree files judged by a mode label and modification time; that model forced a chunk-reviewed branch into a redundant cumulative re-review (CRT-J4PM), wedged the gate when two predicates drew the metadata boundary differently and left no exit (CRT-5D8Q), let a perfectly good review go "stale" at every session boundary, and left worktrees blind to each other's evidence — and because models hand-wrote the protocol files, one malformed write could silently lose an entire review. Now review results are **append-only facts** in a store shared by every worktree of the clone (`<git-common-dir>/prawduct/evidence.jsonl`, tree-keyed), and the Critic, PR, and Stop gates **answer by composing those facts over a range of git trees** (the PR gate spans merge-base tree → HEAD tree; the Stop gate spans session-base tree → working tree) — no mode labels, no modification times, no `extends_cumulative` chain bookkeeping. The review lifecycle is **code-written end to end**: `critic-begin` writes the dispatch manifest and `critic-consolidate` appends the fact and regenerates `.critic-findings.json` as a derived view no gate reads — the model contributes only its judgment partials, so no hand-written file sits in the write path. The major-version bump reflects the internal data-plane break (gate attribution `since: 3.0.0`), but the **upgrade is zero-touch**: the store initializes lazily so no consumer needs a migration commit, v2-era single-slot state files are ignored with a block-toward-a-fresh-review remedy, and a schema-ahead fact fails both gates closed with an explicit update remedy. On the first session against v3.0.0 a repo simply takes a fresh review under the new data plane; nothing else changes. Also in 3.0: a new **`.gitignore` contract-drift advisory** nudges reconciliation at session start when a repo's `.gitignore` drifts from the framework's session-file contract (a prawduct upgrade that extended the contract, a fresh clone, or a hand-edit), self-resolving the moment the committed `.gitignore` is reconciled — the same observable-state pattern as the upstream-bug probe.

## v2.3.3
A Critic reviewer partial reporting `"files": []` on a finding no longer aborts the whole consolidation. `critic-consolidate` fail-closed on the empty-list encoding of "no files" while accepting the omitted-key form — a semantically-null distinction that could discard an entire completed review (the exact silently-lost-review class the module exists to prevent, reported by a consuming repo). The validator now tolerates the encoding variant and normalization collapses it; fail-closed remains for genuine ambiguity (missing judgment fields, commit mismatches, staleness). No changes to gate semantics or state formats for consuming repos.

## v2.3.2
No more bookkeeping-only PRs on protected branches. Every framework step that required a **post-merge commit on the integration branch** is retired: the merge flow's `stamp-merged` chore commit is gone (a statusless *tagged* change-log entry is now first-class release-pending state — its presence on the integration branch IS the proof of merge; `status=merged` in existing logs stays accepted indefinitely as a legacy synonym), and `/prawduct:pr`'s create flow gains **Step 1d — "the PR carries its own bookkeeping"**: backlog archives, the change-log status, derived views, and (trunk repos) `status=shipped` + build-plan retirement all ride in the feature branch, atomic with the merge. Post-merge steps now commit nothing; missed bookkeeping folds into the next PR — never a housekeeping-only PR, never a direct push to a protected base. `prawduct-hook stamp-merged` still works but announces its deprecation (hard removal is deferred to a future major). The change-log template's status guidance was corrected (it recommended values `regen-views` rejects as fatal and instructed post-merge stamping). Release integrity is unchanged: the change-log entry probe, the "flip every unreleased entry" release rule, and fail-closed regen validation all remain, and batched releases now enumerate statusless scopes directly. If your repo's agent memory or learnings tell it to "run stamp-merged after merging" or "open a follow-up PR to flip statuses," that guidance is obsolete — statuses converge at release (gitflow) or ride in the closing PR (trunk).

## v2.3.1
Coordinator Critic reviews can no longer be silently lost. Claude Code v2.1.198 (2026-07-01) made `Agent` subagents background-by-default, which structurally broke the Critic's `final` (medium/large) and `cumulative` coordinator: the forked skill dispatched its three reviewers and **never resumed** to write `.critic-findings.json`, append the ledger anchor, or clear `.critic-active` — the review ran, was lost, and surfaced later only as a `check-cumulative-critic` deadlock (CRT-9K7T, reproducibly hit by consuming repos). The redesign decouples model judgment from persistence: reviewers are now a dedicated **`critic-reviewer` agent type** (restricted tools make no-test-execution structural) that each write a per-role findings **partial**; a deterministic, idempotent, fail-closed **`prawduct-hook critic-consolidate`** merges them into the canonical findings + ledger anchor — **no model in the write path** — triggered per-reviewer by a new `SubagentStop` hook and floored by a session-end backstop that self-heals from complete partials or blocks naming the missing reviewer. Reviewer responsibilities are wired per role (sustainability owns the Learnings/Backlog cross-checks, design the framework checks), `critic-begin` resets stale partials so an aborted review can't contaminate the next one, and builders should run `critic-consolidate` (idempotent no-op) before reading findings after a coordinator review. The findings/ledger schema is unchanged — downstream gates and consuming repos need no migration. Single-pass modes (`chunk`, `verify-resolutions`, small `final`) are unaffected.
A leaner methodology and a consolidated guide surface. **Heads-up — the four delegator skills `/prawduct:building`, `/prawduct:discovery`, `/prawduct:planning`, and `/prawduct:reflection` are removed.** Each was a thin wrapper that only pointed at its methodology guide; they now route through one reader — **`/prawduct:methodology <topic>`** (e.g. `/prawduct:methodology building`). The always-injected session digest already directs you there, so the change is mostly invisible in practice; typing an old command from habit returns "skill not found" — use the `/prawduct:methodology` form instead. Alongside the fold, the governance cycle's prose was reconciled (five self-contradictions now read one way at every site), single-sourced (the mode×type review matrix and the fallback rule each live in exactly one place), and compressed **−30.3%** with **no rule, gate semantic, or checkable bar dropped**; the build-plan template is now a filled example rather than 200 placeholders, and the agent stance is rewritten advisor-first (the expert take — risks, the stronger/simpler alternative, a recommendation — leads; compliance second). Two supporting fixes ride along: **`regen-views` tag validation is now fail-loud** — a mistyped `status=`, a `chunks=` ID missing from its plan roster, a duplicate scope, or a conflicting tag line aborts the regen (exit 2, nothing written) instead of silently skipping, and a new **`regen-views --check`** release pre-flight validates without writing; and the **undocumented-requirement tripwire no longer misfires on maintenance work** (refactor/rename/rework/remove/replace/redesign no longer read as requirement carriers, and the vocabulary corpus now scans doc subdirectories recursively). No changes to gate semantics or state formats for consuming repos — only the guide-command surface moved.

## v2.2.3
Test evidence records in one suite run, on any toolchain. An upstream consumer report said the suite runs twice per chunk; investigation showed the double-run was a retired record-after-commit habit, not gate-forced — freshness is session-scoped and the coverage half is commit-invariant. The recorder now offers **`--from-counts passed=N failed=M skipped=K`** (a language-/runner-agnostic on-ramp for toolchains that can't emit JUnit XML), **`--no-rerun`/`--restamp`** (refresh the timestamp and coverage half against the current tree with no suite run), and an advisory when the diff base falls back to the moving `HEAD~1` (the one path where a no-op commit shifts the changed-file set — set `base_branch:` to avoid it). `methodology/building.md` now prescribes recording once, at Verify — not after committing (a commit doesn't stale session-scoped evidence). No breaking changes for consuming repos.

## v2.2.2
Two fix-ups to noise and gate behavior. (1) **The work-model vocabulary index is now gitignored in product repos.** The work-model "undocumented requirement" tripwire regenerates a derived index (`.prawduct/.work-model-index.json`) on every session in every governed repo, but its ignore line had been added only to the framework repo's own `.gitignore` — never to the contract that propagates to onboarded products — so consuming repos carried it as permanent untracked noise. The entry now lives in both propagation contracts (`GITIGNORE_ENTRIES` and its hook mirror); existing products self-heal on next session (`update_gitignore` adds the line, and an already-committed copy is `git rm --cached`'d). (2) **The Stop hook now defers session-end gates while harness-tracked background work is in flight.** A coordinating agent that launches a background `Workflow`/`Task` and yields used to trip the Critic/reflection gate on every turn (`files changed, no Critic yet`) even though the diff wasn't final and the session couldn't end; the Stop hook now reads the harness `background_tasks` array and defers (never skips) those blockers until the work lands, re-arming automatically. No breaking changes for consuming repos.

## v2.2.1
`regen-views` no longer aborts at a clean release boundary. When a repo's change-log carries shipped entries but no build plan resolves (`active_build_plan: null` or unset), `prawduct-hook regen-views` used to raise `FileNotFoundError: .prawduct/null` and exit *before* regenerating the plan-independent `release-notes.md` and `scope_rollups` — blocking the release process (and mis-firing the SessionStart briefing guard). Two fixes (VWS-7N3K): the column-0 pointer reader now normalizes the YAML `null` / `~` / empty literal to "unset" (so it resolves to the default plan, not the phantom `.prawduct/null`), and the status regenerator treats "no active plan" as a legitimate no-op instead of raising — while still failing loud for an *explicitly-pinned* plan that resolves to a missing file. No breaking changes for consuming repos.

## v2.2.0
Two governance features. (1) **API design (produced) is now a first-class cross-cutting concern.** When a product exposes a programmatic surface — a network service, a library/SDK, an on-device interface, or a CLI (not just HTTP/REST) — its versioning, deprecation, and error-model decisions are surfaced in discovery, captured as decision records (`design_decisions.api_versioning_approach` + `api_error_model_approach`), guided in planning/building, and gated by the Critic: a chunk declaring `**Exposed API:** <name>` needs a recorded versioning + error-model decision (or a dated deferral) or the Critic WARNs. Retroactive detection arrives via a new `api-versioning` post-sync advisory probe, a `/prawduct:doctor` health check (#9), and a `/prawduct:janitor` "API Design & Versioning Hygiene" theme; a new transport-neutral `api-contract.md` template documents the contract. The stance is **force the decision, don't mandate the answer** — "none — internal-only" is a valid recorded decision, and a deferral must be dated with a revisit trigger. (2) **The `/prawduct:doctor` vs `/prawduct:janitor` boundary is now documented** (`docs/doctor-vs-janitor.md`): doctor checks whether prawduct governance/install is correctly set up (it reports and guides); janitor maintains the product's own codebase craft (it surveys and fixes). A placement rule says which skill a new concern belongs to — and the one genuinely-shared concern (API versioning) and the previously-unlinked gitignore split are now cross-referenced in both skills. No breaking changes for consuming repos.

## v2.1.8
A batch release — worktree support, hot-path speedups, hook/test-evidence robustness, and three review-governance refinements. (1) **Governance composes with git worktrees.** New `resolve_project_dir` makes the hooks follow the session into its worktree (`git rev-parse --show-toplevel`, preferred over the `CLAUDE_PROJECT_DIR` launch-dir pin **only** when cwd is a worktree of the same repo — shared `--git-common-dir` guard, fails open on any git error), so worktree-written reflection / Critic / cumulative records are no longer invisible to the Stop and cumulative-Critic gates — worktree work cycles run on-protocol instead of falling back to review-in-primary / raw `gh`. (2) **Faster session start/stop.** The `clear`/`stop` hot paths batch their git subprocess fan-out — `_untrack_session_files` collapses 15+N calls into two, the status-family probes share one `git status --porcelain` capture, and `_has_product_code` prunes `node_modules`/`.git` at the directory level — dropping `clear` from 25 to 11 git subprocesses (matters most on large monorepos). (3) **Test-evidence `record` is more honest.** The misleading dead-read `git_sha` is retired, `record --from-junit` ingests an existing JUnit run instead of re-running the suite, and zero test discovery now fails loud instead of writing empty coverage halves silently. (4) **Hook-CLI robustness bundle** — flag-only subcommands reject unknown args (exit 2) instead of swallowing them, a non-executable `test_command` exits cleanly instead of tracebacking, `stamp-merged` tolerates an `origin/`-prefixed base branch, two more state writes go atomic, and `verify-chunk-refs` stops crying wolf on template/URL tokens and intentionally-gitignored managed paths. (5) **Review-governance refinements:** the PR reviewer's Learnings/Backlog cross-checks are scoped to the consumed Critic record (no duplicate scanning across two agents), `review-stats` folds model-id aliases to one family per model so the model dimension isn't fragmented, and the Critic review-protocol token ceiling is relieved 3120 → 3350. No breaking changes for consuming repos.

## v2.1.7
Backlog `closed-by:` provenance is now consistent across the skill contract and the item template. The field records what shipped an item, but its guidance had drifted: v2.1.6's "archive the item in its closing PR" rule told builders to use `closed-by=<scope>`, yet the field's own definition still read `<chunk-id|tag>` and never said what to use for **non-chunk** work — so a standalone refactor/chore committed directly fell through to a bare commit SHA, which a commit can't contain and a `git commit --amend` rewrites into a dangling ref, forcing an extra "fix closed-by" follow-up commit (the exact churn v2.1.6 set out to remove). All four contract sites — the when-to-mark-shipped rule, the item-shape definition, the `update` step, and the template legend — now state one rule: `closed-by` is a handle that exists *before* the commit recording it (a chunk id, the branch/feature **scope** name, or a release tag), never a bare commit SHA or a PR number that isn't assigned until the PR opens; for non-chunk work, use the branch/scope name. The `update` step now warns on a bare SHA and substitutes the scope name. Doc-only — `closed-by` is human-readable provenance (nothing parses it), so no behavior change for consuming repos beyond clearer, drift-free guidance.

## v2.1.6
Upstream bug-reporting channel plus on-branch backlog archiving — two shipped features. (1) **A formal upstream bug-reporting channel.** `/prawduct:report-bug` writes a structured report to the product's bug inbox, an inbox resolver routes it, and a receiving advisory nudges triage of incoming reports — so a governed product can file a bug against prawduct itself without leaving its session. (2) **A closed backlog item is archived in its closing PR**, not as a separate after-merge edit, so the backlog status flip and the merge land as one atomic change instead of drifting apart.

## v2.1.5
Reviewer-model dispatch now survives a model being withdrawn. The Critic and PR reviewer previously pinned specific model aliases (`fable` for escalated/governance-critical reviews, `opus` otherwise) as literal values in their dispatch prose — so when a model is temporarily pulled from the harness (as Fable was), an escalate-tier review would break, or worse, silently fall through to whatever model the session happens to be running (the wrong tier — a withdrawn `model:` override resolves to the inherited/session model rather than erroring). All three dispatch surfaces now express **ordered tier chains** with an explicit fallback rule: dispatch on the first model the harness lists as valid, and if the preferred tier is withdrawn/unrecognized or errors on dispatch, fall back to the next (`escalate`: fable→opus; `standard`: opus→sonnet). Prose-only — no behavior change for consuming repos beyond more resilient review dispatch when the model lineup changes.

## v2.1.4
Internal consolidation — `lib/critic_mode.py` no longer carries mirror implementations of the runtime's shared helpers. Its five duplicates (metadata-path allowlist, `_git_head_sha`, `_current_chunk_id_from_status`, `_chunk_ids_in_status_order`, `_count_build_plan_chunks`) and an inline porcelain parse are deleted in favor of the canonical copies in `lib/gitstate` and `lib/buildplan_refs`, and `lib/gates.py` drops its duplicate chunk counter. `lib/buildplan_refs` gains the one canonical build-plan Status-section walker and chunk-section walker; every reader folds onto them, with new "consolidation pin" tests guaranteeing the duplicates can't quietly come back. One latent divergence fixed on the way: a malformed-encoding build plan crashed mode inference's copy of the chunk counter while the stop-hook gate's copy returned (0, 0) — both now uniformly treat it as "no plan." No behavior or interface changes for consuming repos.

## v2.1.3
Gate hardening — three independent fixes from the 2026-06-09/10 framework audits. (1) **The session Critic-freshness gate is now one shared function.** The mtime-vs-session-start freshness check had been duplicated between the stop hook and the session-start advisory, and the copies had diverged: the advisory was missing the verify-resolutions scope check, so it could report a stale, scope-exceeded record as satisfying. Both consumers now delegate to `gates.critic_findings_satisfy_session_gate`; the advisory gains the scope check, an empty `.session-start` marker now fails closed, and parity tests guard against re-divergence. (2) **`.prawduct` state writes are atomic.** A shared `atomic_write_text` (tmp sibling + `os.replace`) closes the torn-write window on `.session-start`, `.session-git-baseline`, `.session-handoff.md`, and `.advisories.json` for concurrent sessions; `prawduct-hook clear` now survives a read-only `.prawduct` (best-effort with consequence-naming notes instead of a traceback). (3) **`/prawduct:critic <mode>` honors an explicit mode argument.** The skill forwarded nothing because it self-parsed `$ARGUMENTS`, which the harness never substitutes for Skill-tool-invoked fork skills (claude-code#34164); it now forwards invocation args verbatim to `prawduct-hook infer-critic-mode`, which owns the full precedence (explicit > plan-override > inference).

## v2.1.2
Three fixes from the 2026-06-10 whole-framework audit — two gate-soundness holes and the biggest context-economy cost. (1) **The PR gate's ledger fallback now requires same-session freshness.** The fallback (which rescues a cumulative review after a later chunk review overwrites the findings file) accepted the newest qualifying ledger event with no recency bound, so a days-old cumulative from prior work could vouch for a new bundle whenever only `.md` changed since. It now requires the event's `ts >= .session-start` and fails closed — re-run `/prawduct:critic cumulative` this session if the gate tells you the only candidate predates it. (2) **A mis-set `active_build_plan` pointer can no longer silently blind governance.** The natural repo-relative spelling (`.prawduct/artifacts/…`) now resolves correctly in both resolvers, a pointer to a genuinely missing file gets a loud session-briefing warning naming the consequence (Critic gate, mode inference, and chunk-ref checks see no active plan), and the field is finally documented in the project-state template. (3) **`learnings.md` lookups got ~60% cheaper.** The framework's own learnings file had grown to ~80KB of narrative; entries are compacted back to their When-X-do-Y-because-Z rules (narrative preserved verbatim in `learnings-detail.md` under the same heading), and the session briefing now nudges any repo whose learnings.md exceeds 40KB. Bonus fix found on the way: the briefing's "Learnings (N rules)" line counted only bullet-format rules and silently showed nothing on entry-format files — it now counts `## ` entries.

## v2.1.1
The change-log lifecycle stops dropping work silently. Three failures observed across recent releases are closed: (1) **the statusless→merged stamp is now mechanical** — new `prawduct-hook stamp-merged` runs in the `/prawduct:pr` merge flow (convergent and idempotent, refuses to run anywhere but the integration branch), so entries no longer reach release-prep statusless and get skipped by a literal reading of the release checklist (v2.0.14 shipped 8 of 10 entries that way); the release checklist itself now says flip **every unreleased entry, statusless OR merged**. (2) **A code-changing branch can no longer merge without a change-log entry** — `prawduct-hook check-change-log-entry` gates `/prawduct:pr create`: any non-`.md` diff must ADD an entry header (doc-only branches exempt; fails closed on un-evaluable git state). (3) **Multiple tag lines per entry are unioned, not half-parsed** — `parse_change_log` previously honored only the first `<!-- prawduct: ... -->` line and silently dropped the rest (a `chunks=` tag nearly shipped unflipped at v2.1.0); now chunks union across lines and `regen-views` warns so you merge them. Plus: scope→plan validation now also covers statusless entries, catching a bad `scope=` before release instead of at it.

## v2.1.0
A review-governance release: reviews get **cheaper, risk-proportional, and observable** — plus hot-path session fixes. (1) **The re-review treadmill is gone (CRT-4J8W).** Fixing anything after a cumulative review used to re-stale the PR gate and cost a FULL bundle re-review (~4-10 min); now the gate accepts a **cumulative + verify-resolutions chain** — fix, commit, run `/prawduct:critic verify-resolutions`, and a 1-2 minute delta review extends the cumulative's vouching to HEAD (fail-closed on any scope gap). (2) **One full review per plan, not two:** a `Type: cumulative-final` last chunk lets the PR-gating cumulative BE the final review, and the **PR reviewer now consumes-and-audits the Critic record** (≥2 adversarial spot-checks) instead of re-deriving code soundness over the same diff. (3) **Reviews scale to risk:** reviewers default to opus (~4x faster per a captured A/B/C experiment), and `classify-diff-risk` escalates the model when the diff touches declared risk surfaces (gates, hooks, skills). (4) **Review work is now measurable:** an append-only governance ledger records every Critic/PR review (mode, model, duration, findings yield) and `prawduct-hook review-stats` aggregates cost/yield — proportionality tuning is evidence-driven now. (5) **Gate soundness for products:** the coverage gate only blocks on files it can actually judge (`changes_unjudged`), `test-evidence record` honors a declared `test_command:`/`tests_dirs:` (uv venvs, monorepos — no more wrapper scripts), build plans are tracked artifacts (the gitignore default + session untracking that broke multi-clone repos is retired and self-heals via `doctor`), and gate error messages teach the correct sequencing instead of leaving you to trial-and-error. (6) **Session hot-path fixes:** the version banner reads the real version again (a path-depth bug had it silently reporting "dev"), turn-end no longer runs a `gh pr list` network call on no-change sessions, git-quoted paths with spaces no longer break doc-only classification, and the work-model probe stops false-firing on acknowledgments/questions (common-English frequency floor + firing threshold). (7) **Less duplicated always-on context in the framework repo itself:** a slim session digest (~40% of full) when the governed repo is prawduct; product repos keep the full digest verbatim.

## v2.0.17
Two governance fixes that close review-gate holes. (1) **Your backlog now actually gets nudged to migrate.** After adopting a new prawduct version with an unstructured (legacy-format) backlog, you were supposed to see a session-start advisory pointing you to `/prawduct:backlog migrate` — but the probe that raises it (`legacy-backlog-format`) was never registered in the plugin runtime. It was the single production probe back in v1.7.0, got deleted with the file-sync engine, and the v0.3 backlog rework rebuilt only the *other* three probes, silently leaving the primary one out. It's restored: a backlog with more than five items none carrying a `[PFX-XXXX]` id now surfaces the migrate nudge, which clears itself once `backlog_format_version: 2` is recorded (what `/prawduct:backlog migrate` writes on completion). (2) **The PR-boundary "trivial" fast-path is retired.** `/prawduct:pr` had a fast-path that, based on the *fileset alone* (a change touching only existing files), would skip **both** the cumulative-Critic gate and the independent PR reviewer — so a substantial multi-chunk feature that only modified existing files could sail through with no review. Fileset-eligibility is a *necessary* but not *sufficient* signal of triviality, so the fast-path is gone; code PRs always get the full review now. The sound **doc-only** fast-path (an all-`.md` diff) and the per-chunk `Type: trivial` enforcement are unchanged.

## v2.0.16
Two follow-up fixes to the v2.0.15 backlog rework and the Critic. (1) **`/backlog migrate` now refreshes the schema legend, not just your items.** Adopting a new backlog field (v2.0.15's `stage:`/`refs:`/`accepted-by:`) backfilled your *items* but left the `backlog.md` header legend — authored once at onboarding — documenting the *old* schema, so a reader hit `stage: ready` with no key explaining it. `migrate` (and the triage method) now reconcile the legend to the current field set: **additive and non-destructive** (it fills in missing field docs and never touches a local extension like a `kind:` facet), idempotent, and it runs even when there are no legacy items. The optional-fields list in the skill that had omitted `stage:`/`refs:` is fixed too. (2) **The Critic picks the right mode on a feature branch again (CRT-7B4M).** On a `views_enabled` branch the build-plan Status checkboxes are a derived view that only flips at release, so they read all-unchecked during development — and `infer-critic-mode` was reading the *current* chunk from them, so it ran Chunk 01's mode on every chunk and could never detect the last chunk. It now derives chunk progress from git (the `Chunk <n>` commit subjects on the branch) when the checkboxes are an unflipped derived view, and degrades to the old behavior whenever the git signal doesn't apply — never worse than before.

## v2.0.15
The backlog gets a major rework — it now pulls its weight in multi-agent and lifecycle-aware workflows instead of sitting beside the work cycle. Five changes you'll feel: (1) **`accepted-by`** — a soft claim so a second agent or teammate doesn't pick up an item you're already on (`/prawduct:backlog pick`/`list` skip claimed items; it doesn't expire and isn't a hard lock — git is eventually-consistent — but it makes double-picks visible). (2) **`stage:`** — items now carry a lifecycle stage (`idea → research → requirements → design → ready`), and `pick` *routes* an early-stage or unstaged item to discovery/planning rather than letting you write code against an undocumented requirement (the Principle 6 hole the work-model feature started closing). (3) **Archive discipline** — "done" means the item moves to `## Archive`, never a strikethrough left inline (which silently cost context tokens every session); `/backlog migrate` now sweeps up existing strikeouts, and the janitor's new **Backlog Health** step surfaces stale/duplicate/unstaged items and proposes an archive split past ~200 entries. (4) **Stale-completion detection** — the Critic (C-B1–C-B4) and the PR reviewer (R-1/R-2) now flag backlog items your work appears to have resolved but left open, and dangling references — without ever inferring status (you still make the call). (5) **`/backlog import`** brings an existing `TODO.md`/`BACKLOG.md` into structured form, and three advisory probes nudge when an external backlog exists, the old section schema lingers, or a large backlog hasn't been groomed in 90 days. Under the hood: a real `lib/backlog.py` parser substrate (the count in your session briefing now derives from it), a `refs:` field linking items to their requirement/design docs, and `/backlog dedup`. Adopting is opt-in and additive — existing backlogs keep working untouched; run `/prawduct:backlog migrate` and the triage steps to bring one up to the new standard.

## v2.0.14
The independent Critic can no longer clobber the session it reviews. The Critic runs as a forked agent *directed* not to run executables, but the coordinator subagents it dispatches inherit the session's normal tool access — and in one incident a review subagent ran `prawduct-hook clear`, which is destructive: it archived the builder's in-progress reflection, reset the git baseline, and made fresh test evidence read "stale." Prawduct now enforces the real invariant — *an independent reviewer must never mutate the session it reviews* — at the mutation site: while a review is active (bracketed by new `critic-begin`/`critic-end` markers), a bare `prawduct-hook clear` refuses with an actionable override. The guard self-heals three ways (a 30-minute TTL, the next session-start sweep, and an explicit override) and fails *open* if the lib can't load, so it can never permanently block a session. Under the hood, this release also lands a large internal refactor (STH-9V4K): the monolithic governance hook was split into focused `lib/` modules — no change to how repos are governed, but a more maintainable, testable runtime. Two smaller fixes round it out: `/prawduct:pr` now redirects a `develop`→`main` release promotion to the documented release process instead of running feature-PR gates, and the build-plan chunk-reference check no longer trips on glob patterns written as prose.

## v2.0.13
Prawduct now catches *undocumented requirements* before they turn into code. Until now the framework guarded against requirement **loss** — it wouldn't let you silently drop one — but not requirement **absence**: you could describe a brand-new concept or domain model in a prompt and flow it straight into code with no requirement ever written down. A new deterministic check runs as you submit each prompt: it builds a lightweight vocabulary index from your governing artifacts (headings, bold terms, and an optional `vocabulary:` frontmatter list) and, when a prompt introduces salient terms no artifact covers, injects a quiet pre-turn nudge to locate or write the parent requirement first. It's fail-soft and only active in onboarded repos (gated on `.prawduct/`), and Principle 6 now states the rule both ways — never silently *drop* a requirement, and never silently *invent* one.

## v2.0.12
Turn Prawduct off in a repo with one command. Since the plugin installs for your whole machine, its commands and hooks load in every repo you open. The new **`/prawduct:repo-disable`** writes a per-repo `enabledPlugins` override that disables Prawduct here — `/prawduct:*` commands, hooks, and banner — either `committed` (`.claude/settings.json`, for everyone who clones the repo) or `local` (`.claude/settings.local.json`, auto-gitignored, just you). It preserves all your other settings and refuses to touch a malformed settings file. It takes effect after `/reload-plugins` or a restart. There's intentionally no re-enable command — once disabled, the plugin's own commands no longer load — so you re-enable by editing the file's `enabledPlugins` back to `"prawduct@prawduct": true` (the skill spells out the exact steps), or via Claude Code's native `/plugin` menu.

## v2.0.11
Prawduct now stays quiet in repos it doesn't govern. Because the plugin installs at the **user** level, its session hooks fire in *every* repo you open — and two of them used to speak up even in repos that never onboarded: the always-on guidance digest was injected everywhere, and a repo with source code but no `.prawduct/` got a `CRITICAL: create project-preferences.md` notice at session start. Both now gate on the same `.prawduct/` marker the version banner and the session-end gate already used, so an un-onboarded repo sees nothing from Prawduct's governance hooks. The one-line version banner (`═══ Prawduct vX ═══`) is intentionally kept as the always-on update-visibility signal, and the `/prawduct:*` commands stay available everywhere (they do nothing until you invoke them). To disable Prawduct entirely in a specific repo — commands included — set `"enabledPlugins": {"prawduct@prawduct": false}` in that repo's `.claude/settings.json` (or `.claude/settings.local.json` for just yourself). Onboard a repo and the hooks light up automatically.

## v2.0.10
Prawduct now notices when you skipped discovery. A repo you onboard with `/prawduct:onboard` and then work on **docs-first** — writing requirements/architecture before a discovery session — used to accumulate rich product docs while `project-state.yaml` stayed empty, and the framework said nothing (its only nudge was gated on source code existing). Now the session briefing emits a **DISCOVERY NOT CAPTURED** nudge when the state is still template-default but the repo shows real product work (code, or markdown under `docs/`/`documentation/`), routing you to `/prawduct:discovery` — which gains a documented **reconciliation mode** that reads your existing docs/code and backfills `project-state.yaml` rather than re-interviewing you. Onboarding and `/prawduct:doctor` both point at it. A freshly-onboarded empty repo stays quiet. If your repo already captured discovery, you'll notice nothing.

## v2.0.9
Governance-tooling fix (CRT-7M2D): the `/prawduct:pr` cumulative-Critic gate now judges its review record by **commit-coverage** rather than timestamp recency — it passes when the recorded review covers HEAD (or only docs changed since), and fails when real code changed since the review. This closes a correctness hole (a stale record could pass) and removes a workflow snag where every small post-review fix forced a full ~4-10 min review re-run. No change to how product builds are governed. Internal — most plugin users won't notice beyond smoother PRs.

## v2.0.8
Onboarding gets its own command. Setting Prawduct up in a repo is now **`/prawduct:onboard`** (new or existing repo — same command), instead of the mis-named `/prawduct:doctor`, which connoted health-check, not setup. `/prawduct:doctor` keeps its real job: health-check, repair, enable-gate, verify, and audit-learnings on an already-onboarded repo. The README quick start is trimmed to two steps — install the plugin once at the user level, then onboard any repo. No behavioral change to governance; existing repos are unaffected.

## v2.0.7
Sharper product-management methodology — and the first release in a while that consuming repos will *feel* in how the agent works, not just internals. Two additions reach every governed session through the digest. (1) **Proportional requirements rigor:** before building, the agent calibrates how hard to pin down requirements — and whether to research rather than rely on intrinsic knowledge — by *stakes × knowledge-confidence × volatility* (fast-moving or post-training-cutoff facts get verified, not recalled), and records answers it inferred rather than confirmed as vetoable `[ASSUMPTION: …]` instead of guessing silently. (2) An explicit **agent stance** (`/prawduct:methodology stance`): verify don't guess, stress-test before agreeing, offer the simpler alternative, frame decisions with concrete tradeoffs + a recommendation, plain language, research fast-moving designs, verify your own work before "done," scope discipline, and label confidence. Full model in `methodology/discovery.md` "Calibrate Rigor" and `methodology/agent-stance.md`. Plugin-governed repos pick this up automatically on next session.

## v2.0.6
Internal release/build-tooling fixes (REL-4T8N + three adjacent items). `regen-views` now regenerates **every** release-pending build plan in one pass — it enumerates each change-log `scope=` and resolves it to its plan file via frontmatter, so a batched multi-scope release no longer needs the `active_build_plan` pointer aimed at each plan in turn (it also no longer hard-fails when no single plan resolves). The derived `release-notes.md` renders each distinct scope of a batched release as its own sub-section instead of mis-aggregating them under one. `verify-chunk-refs` stops false-positiving on `` `path::symbol` `` references (it checks the path only). The `/prawduct:pr` merge flow now keeps the build plan when a feature→`develop` merge lands ahead of a batched `develop→main` release (deleting it only when the merge *is* the release). And the structural test suite ignores leftover `.claude/worktrees/` workflow checkouts. Plugin-governed repos: no behavioral change.

## v2.0.5
Internal quality + governance hardening, batched from four development scopes (roi-batch, roi-batch-2, evidence-deferral, cleanup-batch). Most visible to plugin users: a new `prawduct-hook test-evidence record` command that runs the suite and writes the `.test-evidence.json` the freshness gate reads (closing a reader-without-a-writer gap); the Stop gate now treats in-flight background work as "wait, don't waive" so it never silently skips the Critic; and the Critic flags substring assertions on "no behavior change" refactors. The rest is silent-degradation guards (regen-views exit codes, advisory-corruption surfacing), parser/gate hardening, behavior-preserving refactors, and added test coverage. Plugin-governed repos: no behavioral change beyond the new gate guidance.

## v2.0.4
New `prawduct:allow <scope>/<rule-id> -- reason` intentional-waiver pragma — one durable, language-agnostic way to mark a reviewed, intentional violation of a named principle (generalizing `prawduct:ok-broad-except`, which still works); `project/*`-scoped waivers stay opaque to the framework so plugin updates never break them. Also closes a governance-gate hole (the trivial/doc-only file-set bound now protects `skills/`, not the removed `agents/`) and clears 2.0 doc/coherence staleness. Plugin-governed repos: no behavioral change.

## v2.0.3
The v1 file-sync engine is fully retired. Governance now ships entirely from the plugin — no frozen sibling service, no committed framework templates, no sync machinery. Plugin-governed repos are unaffected (the engine they don't use is gone); any remaining v1 file-sync repo migrates onto the plugin with `/prawduct:migrate`.

## v2.0.2
Advisory probes run again in the plugin runtime. The `legacy-backlog-format` nudge (and every other post-sync advisory) was silently dead in v2 plugin repos — probe evaluation had been coupled to the removed file-sync `sync` step — so session-start never surfaced the prompt to run `/prawduct:backlog migrate`. The plugin SessionStart now evaluates the probe roster directly (local, fail-soft). Also: the file-sync→plugin **migration guide** now leads with the two-step action and the real install commands instead of burying them under background.

## v2.0.1
Default to **no commit/PR attribution trailers** (`Co-Authored-By`, `Signed-off-by`, "Generated with …"). Opt in per repo via `project-preferences.md` (`Commit attribution: none → co-authored`). The default is carried by the always-injected session digest, so it reaches every governed repo — including migrated ones whose only governance surface is the thin anchor.

## v2.0.0
Plugin distribution: Prawduct ships as a Claude Code plugin instead of files synced into each repo. Consuming repos commit **zero** framework files and get always-latest governance via marketplace auto-update — no stash/pop/merge papercuts. Mutable state stays in each repo's `.prawduct/`. Existing v1 file-sync repos keep working and migrate when ready (`/prawduct:migrate`).

## v1.8.1
Bugfix: phantom "rebase in progress" from a stale `.git/REBASE_HEAD` marker.

## v1.8.0
Governance-tax reduction: pure benefit, almost no tax.

## v1.7.0
Backlog system (lean core): a structured `/backlog` skill plus the first production advisory probe.

## v1.6.0
Post-sync advisory infrastructure plus a configurable build-plan path.

## v1.5.2
Stop-hook waiver discoverability — gates name their escape hatch.

## v1.5.1
Backlog follow-ups.

## v1.5.0
Critic proportionality — review depth scales to the work.

## v1.4.0
`/pr` doc-only fast-path — documentation PRs skip the heavy gates.

## v1.3.17
Proportional Critic, the cumulative-Critic gate, and foreign-API verification.

## v1.3.16
The Janitor skill becomes model-invocable.
