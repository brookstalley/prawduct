---
artifact: build-plan
version: 2
scope: test-ledger
branch: feature/test-proportionality-wave2
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: test-proportionality-requirements
  - artifact: test-evidence-ledger-design
governed_by:
  - artifact: data-model
    dispositions:
      - "verdicts come from the append-only fact ledger → conforms, and extends its reach to test verdicts; the Direction Status line (a description) is updated in Chunk 04, the norm's statement untouched"
      - "derived views are never authoritative → inapplicable because .test-evidence.json stays each worktree's primary run record (Design Intent 1), not a view; the composer weighs it among the facts (Decisions made mid-build amend design L5)"
      - "facts are append-only → conforms: retention prunes sidecar files, never facts; a replay after pruning can only read staler (design L4 rule 6)"
      - "two stores, two lifetimes → conforms: sidecars and --command attempt markers are per clone, under the git common dir, never transported"
      - "a fact written by a newer schema is surfaced as a loud block → conforms: no newer schema is written; test-command-run is a new kind under schema 1, which an older reader keeps and never satisfies a gate from (design L7)"
      - "a governance document reaches a terminal state, never deleted → inapplicable because this plan adds no governance document beyond itself, which archives at release"
      - "every backlog issue conforms to the issue standard → inapplicable because no backlog write path changes"
      - "backlog_service_repo selects the authoritative backlog store → inapplicable because no backlog reader changes"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: an unreadable sidecar, an unmapped test file or an unknown kind reads stale; the slow-test line and retention are advice"
      - "local-first, no third-party dependencies → conforms: gzip, json and hashlib are stdlib"
      - "the plugin writes nothing into a governed repo but its state and the shared evidence store → conforms: sidecars sit beside the store under the git common dir"
      - "never specific to Python → conforms: ids come from JUnit, files from the report or a suffix-neutral path match (design L3); no id is parsed by language"
      - "every fact has one home → conforms: the schema's home is data-model.md's test-command-run entry (Chunk 04); the design doc is the decision record"
      - "an independent reviewer never mutates the session it reviews → conforms: the Critic manifest's slow-test line is read from the store; nothing is run"
      - "prawduct guides and reviews; it never implements → inapplicable because this changes the framework's own recorder and gates, not a governed product"
      - "goals and verification bind; prescribed method is advice → conforms: the declaration is unchanged; --command and --parallel are options, and a record without them behaves as today"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review rigor is stage-keyed → conforms: a fix round (inner) composes a narrow run; the PR (boundary) still needs every command green (design L6)"
      - "gate cost scales with the diff, not the repo → conforms: compose opens a sidecar only when an overlay exists or a fix round asks"
      - "state-file growth is advisory, never a block → conforms: the store's size probe reports the sidecar directory (Chunk 04)"
      - "review wall-clock is P0 → conforms: the Critic gets one line per slow test the diff touches, nothing otherwise"
      - "proportionality ratchets both ways → conforms: the slow-test line rides the existing test-economy yield token"
partition: serial — every chunk edits the recorder in plugin/bin/prawduct-hook or the readers in plugin/lib/gates.py, and Chunks 02-04 build on the composer Chunk 02 introduces
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: test evidence that composes (wave 2 of test proportionality)

## Goals

**Response taken:** Proceed, on the owner's ruling of 2026-12-02 (`.prawduct/owner-rulings.md`,
"test proportionality, wave 2 ledger design"): "Agreed on all." Requirements R5–R7 in
`.prawduct/artifacts/test-proportionality-requirements.md`; the design, with its consumers'
questions and decisions L1–L9, is `.prawduct/artifacts/test-evidence-ledger-design.md`. Backlog
#1289, absorbing #1096 and #1278.

**Product.** A governed repo stops buying whole-suite runs a gate demands for no reason it can name:
each declared command is recorded on its own and can be re-recorded alone (#1278); a rerun of a
few tests on the same tree adds to the full run instead of replacing it, with flaky tests caught
(#1096); a fix round passes on a narrow run that covers the fix, and the whole suite runs once,
at the PR. Measured by `tools/measure-test-runs.py`: stale-evidence refusals near zero and runs per
branch falling, on a repo that ran under it.

**Architecture.** One function, `suite_ledger.compose`, derives every suite verdict from the evidence
store; the gates render its answer. Per-command runs are a new fact kind, `test-command-run`, so an
older plugin ignores them rather than reading one command's run as the suite. Per-test results
live in content-addressed sidecar files beside the store. `.test-evidence.json` becomes a derived
view that keeps its shape and meaning for older readers. Must stay possible: wave 3's stages
(`stage:` on the same `test_commands` mapping) and overlap check (per-command id manifests on one
tree), and a later per-test `cached` column.

**Constraints.** The gates fail closed (design L4 rule 6, L6). This repo's hooks run the installed
plugin (`prawduct-live`), so recording runs with this checkout's recorder writes facts the live
plugin reads: legacy `test-run` facts are still written until Chunk 02 converts every reader, and
dev tests use temporary repos. Never specific to Python.

**Tradeoffs accepted.**
- F1, per-command path scope, is not built: any judgeable change stales every command, so
  re-recording one alone buys concurrency and same-tree reruns, not skipped suites. Wave 3 (#1290)
  decides it, after the declaration-versus-detection question the owner set aside (#1293) is answered.
- A fix with no changed test file is checked only for the failures it was fixing (design L6); the
  whole suite at the PR is what catches the rest.
- Sidecar results are kept 30 days or while newest per (command, branch). A longer trend needs a
  longer window; revisit if R11's signal (wave 3) wants one.

**Decisions made mid-build:**
- `test_commands`' mapping form (`{name, command}`, design L2) moves to wave 3, with `stage:`. It
  means extending a hand-rolled YAML reader with a parity-pinned mirror and a refuse-any-mapping
  contract, and an older plugin would refuse a repo using it; wave 2 needs no names, since currency
  keys on the command's text, which `command_id` hashes. Wave 3 needs the mapping for `stage:`, so
  the migration happens once. Settled by the goal "must stay possible: wave 3's stages"; not one the
  owner's ruling foresaw, so it is reported to them.
- Full records keep writing the legacy `test-run` fact beside the per-command facts (design L7 said
  it stops). Consolidate's inherited-failure waiver and saved flaky lines then need no conversion,
  older plugins keep working, and the composer reads it as a whole-suite run anyway; the cost is one
  small fact per record. Settled by "authority fails closed" and the skew constraint above.
- `.test-evidence.json` stays a whole-suite candidate for its own worktree rather than becoming a
  derived view (design L5): in-progress, void and the session clause keep their one home, and the
  record wins a same-second tie except for a command a fact of its own attempt (`attempt`) covers.
  No gate reads its counts alone any more: the composer weighs it among the facts. Not settled by
  the goals as written; reported to the owner.
- The same-tree flaky guard over narrow reruns moves to Chunk 03, beside the narrow per-command
  runs it composes; in-run retries are already judged by `flaky_policy` at record time, and a
  per-command fact carries that verdict in its counts.
- Chunk 03: `compose` does no IO; the gates hand it a per-test reader it calls only once an overlay
  applies (began no earlier than the base, met the target). Settled by "gate cost scales with the diff".
- Chunk 03: in overlays a skip carries no result and a retry-pass (`r`) is a pass; in a fix round
  neither reruns a failure (a pass on retry is not a fix). An unreadable green overlay is ignored,
  an unreadable red one denies its command; an unknown `flaky_policy` reads `block`.
- Chunk 03: a fix round also refuses, failing closed, while a record attempt is unfinished, when
  this worktree's newest record wrote no run the store holds, when a base is red on the current
  tree itself (the flaky guard's question), when the current tree's files cannot be listed, and
  for a narrow run begun before the newest base; a test file the fix deleted owes no rerun.
  Settled by "authority fails closed".
- Chunk 03: `--narrow` takes exactly one `--from-junit` and writes no `--command` attempt marker (a
  narrow run is never a command's newest whole word).
- A red narrow rerun that met the tree denies its command even when the base has no per-test rows
  (design L4 rule 6 kept a rowless base from taking ANY overlay, so a failure after a green worktree
  record left it current). Rule 6 now stops only a rerun's PASS. Settled by "a later failure always
  beats an earlier pass" (design L4 rule 2) and "authority fails closed"; found by the Chunk 03
  delegate, reported. (The record's early answer this bullet also patched is gone: see "One owner"
  below.)
- A narrow rerun's failure on a test outside its base's results denies the command, named; an
  outside pass is still only reported. Design L4 rule 3 ("an id outside the base's manifest is
  reported, not composed") read either way; this follows the architecture norm "authority fails
  closed", since a failure on the tree is a failure wherever the test was selected.
- Chunk 04: retention keeps the newest whole run and the newest narrow run of each (command,
  branch) apart, since a gate reads both, and keeps any file written within the 30 days whatever
  names it, since a run's files land before its fact; the window is `suite_ledger.RETENTION_DAYS`.
  Both keep more than L8 as written. Settled by "authority fails closed". But the newest of a
  (command, branch) is kept only while that branch exists (`git rev-parse --verify
  refs/heads/<branch>`, once per branch): a deleted branch's files fall to the window, since no
  reader asks about a branch that is gone, and otherwise they accumulated without bound. Less
  than L8 as written, for deleted branches only; amendment note under L8. Review
  rev-20261203T070937Z-97a6935d R-7; accepted by the owner 2026-12-03.
- Chunk 04: the whole-suite `test-run` fact names its record `attempt`, so
  `tools/measure-test-runs.py` counts a record (its suite fact and its command facts) as one run.
  Additive: no gate reads it.
- Chunk 04: the slow-test line (L9) rides the code-rendered `signals` line every reviewer is
  handed, not a protocol carrier, so a review with cheap tests pays nothing; `critic-reviewer.md`'s
  description of that line names the part (+10 tokens per dispatched review, declared in
  `tests/test_reviewer_payload_budget.py`). A slowest decile needs ten timed tests; the line names
  at most ten tests and counts the rest. Settled by "review wall-clock is P0".
- The slow-test line names every slow test in a test file the diff changes, not "each test the diff
  adds or changes" (design L9 as ruled). Knowing which test functions a diff touched needs a parser
  per language, which "never specific to Python" forbids; the file is the runner-neutral
  approximation, and every description now says "slow tests in changed test files", so a reviewer
  is not told an untouched test changed. Amendment note under L9. Review
  rev-20261203T070937Z-97a6935d R-5; accepted by the owner 2026-12-03.
- **One owner for every suite verdict** (review rev-20261203T070937Z-97a6935d, blocking R-1/R-4
  and its native pair #1-#2, the third round to find a red run that failed to deny because a
  verdict was derived beside `suite_ledger.compose`). The record's early answer is deleted, with
  the special cases bolted onto it (the narrow-rerun scan, the open-attempt decline, and
  `evidence.same_worktree`, which only it read). `tests_are_current` and `suite_vouches_for_tree`
  render one composition (`gates._suite_composition`) in which the record is a candidate among the
  store's runs. So: a red `record --command` run after a green record denies; a red narrow rerun
  from ANOTHER worktree on the same tree denies too (reversing the a4b6d11c carve-out, which the
  design's "newest run that met T decides" never had); a fact that met no tree is weighed on its
  commit and branch as "cannot tell"; the record steps aside for a command only where a fact of
  its attempt can speak (one naming a tree, or a tree-less one weighed there); with no base on the
  tree a failing narrow rerun still decides its command; and `session` is answered only when no
  command's deciding run is refused. A one-command repo's messages are unchanged where the record's
  own attempt decided. Settled by the Architecture goal "one function derives every suite verdict"
  and "authority fails closed". Residual: a refused run on a tree that neither the record nor the
  current tree is (an intermediate edit) decides nothing, so it no longer withholds `session`; the
  old narrow-rerun scan withheld it for a failing narrow rerun from this worktree only.
- A restamp is ordered by the run it reused: the record carries `run_timestamp` (that run's stamp,
  carried across restamps; absent on a record that ran, which falls back to `timestamp`) and that
  run's `attempt`. The composer and `fix_round_clearance` read it, so a narrow rerun that failed
  after the run still overlays it, and a fix round after a restamp still finds its base. A void
  drops it. Native review #3, #6.
- A fix round is per command: each declared command's failures must be rerun green by that
  command's own narrow runs, and narrow runs of commands no longer declared are ignored; changed
  test files are covered by the union of every declared command's narrow manifests. Review R-2,
  native #4, #7. A narrow rerun refused for more than its failures (`degraded`) composes no pass,
  and its failures still deny (native #5); the fix round already refused it whole.
- `retried_tests` is deleted from the `test-command-run` body: nothing read it, and the results
  file's `r` codes carry it (review R-6).

**Level:** Medium. The design is ruled and the readers are enumerated from the call sites, but the
reader conversion in Chunk 02 touches the gate code with the longest history of subtle freshness
bugs (#679, #848, #1178). What raises it: Chunk 02's per-chunk review, and running the converted
`test-status` against this repo's real store before the chunk commits.

## Build Chunks

### Chunk 01: one record per command, with per-test results

- **Description:** Design L2, L3 and the write half of L7. `command_id` is a short hash of the
  command as declared (the mapping form is wave 3's: Decisions made mid-build). `test-evidence record`
  appends one `test-command-run` fact per command it runs or ingests, each with
  its own tree bracket, `command_id`, `command`, `wall_seconds`, `tests_seconds` and a `tests` pointer
  to two gzipped, hash-verified sidecar files (manifest of ids and files, aligned results).
  `record --command <id>` records one alone; `--parallel` runs the declared commands concurrently.
  `_junit_case_id` moves to new `plugin/lib/suite_ledger.py`, the one namer of test ids. The legacy
  `test-run` fact and the aggregate record are still written, so no reader changes yet.
- **Deliverables:** new `plugin/lib/suite_ledger.py`; `plugin/lib/evidence.py` (the kind);
  `plugin/bin/prawduct-hook`; `plugin/docs/project-state-keys.md`; `.prawduct/artifacts/data-model.md`
  (the kind and its body); new `tests/test_suite_ledger.py`; new `.prawduct/changes/test-ledger.md`
- **Tests:** a two-command record writes two facts and four sidecars (two if the manifests match);
  a sidecar whose bytes do not match its hash reads as no data; `--command` records one and leaves
  the other's newest fact alone; a command keeps its id while its text is unchanged; `--parallel`
  runs and times each command; an older reader (`evidence.newest_suite_run`) does not see a
  `test-command-run` fact.
- **Done when:**
  1. The changed files' tests pass (inner loop)
  2. Committed, subject ending `(Chunk 01)`

### Chunk 02: one composer, and the gates read it

- **Description:** Design L4 and the read half of L7, as amended mid-build (Decisions made
  mid-build). `suite_ledger.compose` is the one rule: per declared command, the newest run that met
  the tree decides, a whole-suite run (the worktree's record, a `test-run` fact) answering for every
  command; the suite vouches when every command does. `gates._store_run_vouching` and
  `gates.branch_run_vouching` build candidates and ask it, so `tests_are_current`,
  `suite_vouches_for_tree`, the transfer and `release_readiness._suite_verdict` follow.
  `critic_consolidate._stale_test_evidence` counts a command run as evidence. A policy-blocked
  flake counts as failed in its command's fact. The record and its facts share an `attempt`.
- **Deliverables:** `plugin/lib/suite_ledger.py`; `plugin/lib/gates.py`; `plugin/lib/critic_consolidate.py`;
  `plugin/bin/prawduct-hook`; `.prawduct/artifacts/data-model.md`; `tests/test_suite_ledger.py`;
  `.prawduct/changes/test-ledger.md`
- **Tests:** the composition rules, one proof each at the composer (a newer command run supersedes
  an older red suite run for its command alone; a green suite run answers for every command; a run
  that did not meet the tree is passed over; cannot-tell denies red and proves nothing green; a
  record steps aside for its own attempt's command runs); one wiring proof per converted reader
  (re-recording the one red command makes `test-status` current; a branch vouches only when every
  command has a run; a fix round sees command-only evidence); a policy-blocked flake is a failure
  in its command's fact.
- **Done when:**
  1. The changed files' tests pass (inner loop), and `python3 plugin/bin/prawduct-hook test-status`
     gives the same verdict on this repo's real store as the installed plugin's
  2. Committed, subject ending `(Chunk 02)`

### Chunk 03: a fix round passes on a narrow run

- **Description:** Design L6, and the overlays and flaky guard of design L4 (moved here: Decisions
  made mid-build). `record --narrow --command <n>` records a narrow per-command run; the composer
  overlays narrow runs that met the tree on the base, latest result per test winning, ids outside
  the base's manifest reported not composed, and a same-tree pass after a base failure composed as
  flaky under `flaky_policy`. The verify-resolutions precondition asks the composer: a base green for
  every command on an earlier tree of this branch, and a narrow run on the current tree, begun after
  its last judgeable change, green, selecting every test the base failed and every test file the
  diff since the base changes. An unmapped changed test file refuses, as today. `narrow_clearance`
  and `narrow_shortfall` are deleted; the refusal names what the narrow run missed. `test-status`'s
  `narrow-cleared` line and the Critic skill's reading of it follow.
- **Deliverables:** `plugin/lib/suite_ledger.py`; `plugin/lib/gates.py`; `plugin/lib/critic_consolidate.py`;
  `plugin/bin/prawduct-hook`; `plugin/skills/critic/SKILL.md` and any carrier naming
  `narrow-cleared`; `plugin/methodology/building.md` where it describes the fix-round run; their
  tests; `.prawduct/changes/test-ledger.md`
- **Tests:** passes with a narrow run covering the failures and changed test files; refuses naming
  the missed test or file; refuses on an unmapped changed file; refuses with no green base on the
  branch; the PR gate still refuses on the same state (the whole suite owed once).
- **Done when:**
  1. The changed files' tests pass (inner loop)
  2. Committed, subject ending `(Chunk 03)`

### Chunk 04: retention, the observers, and the record

- **Description:** Design L8, L9 and the Q7/Q10 readers. Evidence maintenance prunes sidecars by the
  30-day / newest-per-(command, branch) rule; the store's size probe reports the directory.
  `cache_verdict_lint`, `stats` and `tools/measure-test-runs.py` read `test-command-run` as well as
  legacy `test-run` (the tool reports wall and summed time apart). The Critic manifest gains the
  slow-test line (slowest decile or over one second, for tests the diff adds or changes) as
  `test-economy:` evidence. `data-model.md`'s test-run entry gains the new kind and the sidecars,
  and its Direction Status line stops calling `.test-evidence.json` the primary record.
- **Deliverables:** `plugin/lib/suite_ledger.py`; `plugin/lib/evidence.py` or `evidence_size_probes.py`;
  `plugin/lib/cache_verdict_lint.py`; `plugin/lib/stats.py`; `tools/measure-test-runs.py`;
  `plugin/lib/critic_consolidate.py` (manifest); `plugin/skills/critic/` carriers that read it;
  `.prawduct/artifacts/data-model.md`; their tests; `.prawduct/changes/test-ledger.md`
- **Type:** cumulative-final
- **Done when:**
  1. The declared suite passes once, recorded (`prawduct-hook test-evidence record`) — the boundary run
  2. Committed, subject ending `(Chunk 04)`, then `/prawduct:critic cumulative` and blocking findings resolved
