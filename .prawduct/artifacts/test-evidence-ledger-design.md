---
artifact: design
scope: test-proportionality
drawn: 2026-12-02
status: ruled 2026-12-02 (`.prawduct/owner-rulings.md`, "wave 2 ledger design") — wave 2 (#1289) builds to it
refs: .prawduct/artifacts/test-proportionality-requirements.md (R5–R7, and R2/R8/R9/R11 as consumers)
---

# Test evidence ledger: one record per command, composed per tree

Wave 2 of test proportionality (#1289, absorbing #1096 and #1278). A persisted format is a lock-in
(`methodology/planning.md`), so the consumers' questions come first and every field below is
traced to one. The precedent is `kernel-v3-evidence-design.md`, whose store this extends.

## 1. What exists

Two surfaces hold test evidence today:

- **`.prawduct/.test-evidence.json`**, one per worktree, one aggregate record over every declared
  command: counts, `failed_tests` (capped at 100), `evidence_tree`, `timestamp`, `degraded`,
  `void`, the in-progress stamp, `flaky` entries and the F4a coverage half. A branch switch or a
  re-record replaces it.
- **`test-run` facts** in the clone's evidence store (`<git-common-dir>/prawduct/evidence.jsonl`,
  append-only, never transported between clones): one per recorded run, carrying the tree, head,
  counts, duration, source, capped failing ids, and for a narrow run `narrowed`, `ceiling`,
  `cleared` and `ran_at`. Measured 2026-12-02 by reading the store: prawduct's held 527, and its
  newest whole-suite run carried 14,440 tests.

Neither knows which declared command a result came from, nor which tests passed. So a run can only
vouch as a whole, a narrow run can only clear named failures (#1277), and two commands cannot be
recorded apart (#1278).

## 2. Consumers' questions (the schema's requirements)

Elicited from the call sites (grep of `plugin/lib`, `plugin/bin`, `tools`, 2026-12-02) and from
the requirements that will read the ledger. "Today" names the reader that asks it now.

| # | Consumer | Question the data must answer | Today |
|---|---|---|---|
| Q1 | PR gate, `test-status`, release readiness | Is every declared command green on the tree being shipped? Which ones are not, and why? | `gates.tests_are_current`, `release_readiness._suite_verdict` |
| Q2 | Base-advance transfer (PR gate, Stop gate, release coverage) | Did a green run of the suite meet tree T, or commits of branch B? | `suite_vouches_for_tree`, `branch_run_vouching`, `_store_run_vouching` |
| Q3 | verify-resolutions precondition (R7) | After a fix, does a run on the current tree cover what the fix touched, and pass, given the suite was whole and green earlier on this branch? | `narrow_clearance` (failing tests only, #1277), `_stale_test_evidence` |
| Q4 | Consolidate's inherited-failure waiver | Which of these failing ids did the base tree already fail? Does the reviewed tree's run account for every failure? | `evidence.inherited_failures`, `run_failed_tests` |
| Q5 | Flaky guard (#1096, #1087) | Which tests failed in a full run and passed on a rerun of the same tree, with their history? | `saved_flaky_lines` (runner retries only) |
| Q6 | Remedy and in-progress (#1178) | Is a record attempt running now, or was one interrupted, per command? | `suite_remedy`, `record_in_progress` |
| Q7 | Testament cache advisory | Which run on tree T carries the runner's cache verdict? | `cache_verdict_lint.judged_run` |
| Q8 | Stage overlap (R8, wave 3) | On one tree, which test ids does each command select, and which are selected by two? | none |
| Q9 | Ladder advisory (R9, wave 3) | How long does a boundary run take (wall and summed), how many tests, and what share of the time is in tests that cannot be cached? | none |
| Q10 | Test-cost signal (R11), `tools/measure-test-runs.py`, `stats` | Runs per merged branch, per command; duration trend; share served from cache; refusals that bought a run. | `measure-test-runs.py`, `stats` (counts only) |
| Q11 | Critic economy check (R2) | For the tests a diff adds or changes, what does each cost per run, against the suite's distribution? | none (R2 reads code alone) |
| Q12 | Human debugging, `evidence list`, `test-status` | Which runs exist near this tree, of which command, from which worktree and plugin, and what did each find? | `evidence list`, `test-status`'s delegate listing |

Non-requirements, deliberately: per-test history beyond the retention window (Q5 needs recent
history, Q10 needs aggregates, which the facts keep); per-test results moving between clones (a run
describes the machine that ran it, the reason `test-run` is not transported today); stdout or
failure text (the runner's report keeps it; the ledger records outcomes).

## 3. Decisions

### L1. The ledger is the evidence store, extended — not a new store

Every run, whole or narrow, is already appended there as a `test-run` fact; appends are atomic
lines, shared by every worktree, schema-checked, and readers already fail closed on what they
cannot read. A second store would duplicate that error posture. *Serves all of Q1–Q12.*

### L2. One fact per command run (R5)

`test-evidence record` appends one fact per declared command it ran or ingested, each with its own
tree bracket (#848's check that the tree did not move during the run), so commands can run
concurrently and one can be recorded alone (`record --command <id>`). New fact fields:

- `command_id` — the command's identity, for history and trends (Q10, Q8). The declared entry's
  `name:` when it has one; otherwise the first 12 hex of the SHA-256 of the command as declared;
  `default` for the interpreter fallback with nothing declared.
- `command` — the command text the run executed. A record is current for a command only while
  this equals the declared text: a changed command is a changed selection (Q1).
- `wall_seconds` — measured by the recorder around a run it executed; absent on an ingest.
  `tests_seconds` — the sum of per-test durations. Together they resolve the caveat in
  `measure-test-runs.py` that a pool's JUnit time is summed, not wall (Q9, Q10).

`test_commands:` entries may be a mapping `{name, command}` as well as a string. *Inferred:* wave 3's
`stage:` joins the same mapping, which is why the mapping form arrives now rather than a second
migration later. **Moved to wave 3, 2026-12-02** (`build-plan-test-ledger.md`, decisions made
mid-build): wave 2 needs no names, and the mapping arriving with `stage:` is still one migration.

### L3. Per-test results live in content-addressed sidecar files

The store is read whole by every gate (prawduct's was 18.5 MB on 2026-12-02). Estimated that day
by serialising the 11,254 `def test_` names under `tests/` (parametrisation brings a run to 14k):
per-test rows inline cost ~1 MB raw per run, ~200 KB gzipped, so a month of runs would grow the
store tenfold.
So the fact carries a pointer and the rows live beside the store, under
`<git-common-dir>/prawduct/test-runs/`:

- **manifest** `<sha256>.json.gz` — `{"v": 1, "ids": [...], "files": [...]}`, the sorted test ids
  the run selected and each one's repo-relative file where known. Content-addressed, so runs that
  selected the same tests share one (same estimate: 170 KB gzipped for 11k ids).
- **results** `<sha256>.json.gz` — `{"v": 1, "manifest": "<sha256>", "columns": [...], ...}`,
  per-test values aligned to the manifest: `outcome` (`p` pass, `f` fail, `e` error, `s` skip, `r`
  passed on the runner's own retry), `seconds`. 17 KB gzipped for 11k tests. `columns` names what is
  present, so a later column (a per-test `cached` flag a runner may one day report) is additive and
  an old reader skips it.
- The fact gains `tests: {"manifest": sha, "results": sha, "count": N}`. A reader verifies the
  hash of what it opens; a missing or mismatched file is **no per-test data**, never an empty run.

Test ids are named by the one function that names `failed_tests` today (`_junit_case_id`), so a failing id and a
ledger id cannot disagree. `files` comes from the report's `file` attribute, else from the one
tracked file whose path without its suffix ends with the case's classname read as a path; anything
else stays null. No id is parsed by language (architecture norm "never specific to Python"), and a
null file is unknown, which L6 treats as unchecked. *Serves Q3, Q4, Q5, Q8, Q9, Q11.*

### L4. Composition: one owner answers "what is the suite state on tree T"

A new function, `suite_ledger.compose(project_dir, target_tree)`, is the only place a suite verdict
is derived; every reader in Q1–Q4 and Q6 asks it and renders its answer. Today's readers each walk
the record and the store in their own order (record first, then three store candidates, then
narrow clearance), which is where #1178's double-remedy and #1277's separate reader came from.

Per declared command, on target tree T:

1. **Base**: the newest whole-command fact for this command whose `command` matches the declared
   text and whose tree *met* T (`gates._tree_met`, the judgeable-path comparison every gate trusts
   today). None → the command is **not current** on T.
2. **Overlay**: narrow facts naming this command, begun after the base, that met T. Per test, the
   latest result wins, so a later failure always beats an earlier pass.
3. A narrow run cannot add tests: an id outside the base's manifest is reported, not composed.
4. **Flaky guard**: a test that failed in the base and passed in an overlay **on the same tree** is
   `flaky`, not green, with its history, and judged by `flaky_policy` (#1087). Same tree means
   nothing judgeable changed, so the pass cannot be a fix. On a different tree a pass after a fail
   is a fix, and is rule 5's question.
5. **A tree change needs a new base**, except where Q3 (verify-resolutions) asks: see L6.
6. A base whose results file is gone composes as a whole (its counts and capped failing ids, as
   today) and accepts no overlay. Composition can therefore only ever lose detail toward today's
   behaviour, never invent a pass.

The command is **green** when every base id composes to pass, skip or a flaky accepted by policy;
**red** when any composes to fail; **not current** with a reason otherwise. The suite is green on T
when every declared command is. On one tree an overlay can only make a command worse or flaky, never
better: relax-only toward stale, the direction the gates require.

`compose` opens a sidecar file only when an overlay exists or L6 asks; a gate with nothing to
overlay reads fact bodies alone, so its cost stays with the store, not the suite's size (NFR "Gate
cost scales with the diff, not the repo").

The session-fresh clause (`tests_are_current` clause 1, "recorded this session, not tree-vouched")
survives as the weaker answer per command, from the facts this worktree appended since its session
start, and keeps its label.

### L5. The per-worktree record becomes a derived view

As kernel v3 D7 did for the review files: `.test-evidence.json` stops being an authority. It keeps
what is genuinely per-worktree — each command's in-progress stamp (Q6), the void after a refused
attempt (#679), the F4a coverage half — and a summary rendered from `compose` for readers that only
display. Writes take a file lock, because concurrent `record --command` processes share it. No gate
reads its counts.

### L6. A fix round composes against the branch's last green base (R7)

`verify-resolutions` passes its precondition when, on the current tree T1:

- a base green for every command exists on an earlier tree T0 of this branch (the suite was whole
  and green once — or red only on tests the findings name), and
- a narrow run that met T1, begun after T1's last judgeable change, is green, and
- its selection includes every test id the T0 run failed, and every test file the diff T0→T1
  changes. A changed test file the manifests cannot map to any id is unchecked, and the precondition
  then refuses as today: it is an authority, so it fails closed. *Inferred:* the fix's tests are the test files it changes plus the failures it was
  fixing; a code-only fix with no changed test file needs a narrow run naming at least the failures
  and is otherwise unchecked, because which tests exercise a source line is not knowable from the
  ledger.

The PR gate never reads this: it asks Q1, so the whole suite runs once, at the boundary. This
generalises `narrow_clearance` and replaces it.

### L7. Older plugins must not read a per-command run as a whole-suite run

A fact for one of two commands, read by today's `evidence.newest_suite_run`, would vouch for the
suite. So a per-command run is a **new kind, `test-command-run`**. An older plugin keeps a kind it
does not know and lets it coexist, never satisfy a gate (`evidence.KNOWN_KINDS`' comment); it sees no
new run and reads stale, and every other gate it runs keeps working. A schema bump was the
alternative, rejected: `gates._store_precheck` blocks every gate on a fact it cannot read, Critic
coverage included — right for a review fact, too wide for a test run, and it would lock this repo's
gates whenever a build of this branch records a run while the hooks run the installed plugin.

The derived `.test-evidence.json` (L5) keeps today's record shape and its meaning: the aggregate,
green only when every command composes green on one tree. An older reader of it therefore still
answers correctly. The composer reads legacy `test-run` facts as summary-only whole-suite bases for
every command, so an upgrade buys no run; `test-run` is written no more.

### L8. Retention

Facts are kept as the store keeps them. Sidecar files are pruned by `evidence` maintenance: a
results file is kept while its fact is among the newest per (command, branch) or younger than 30
days; a manifest while any kept results file names it. Measured footprint at prawduct's rate (271
runs a month): about 5 MB of results plus a manifest per distinct test set. *Inferred:* the 30-day
window, chosen as R11's trend window; settable later if a repo needs it. The store's size probe
reports the directory beside the store.

**Amended mid-build, 2026-12-03** (`build-plan-test-ledger.md`, decisions made mid-build; review
rev-20261203T070937Z-97a6935d R-7; accepted by the owner 2026-12-03, `owner-rulings.md`): "newest per (command, branch)" keeps a file only while that
branch still exists; a deleted branch's files fall to the 30-day window, since no reader asks
about a branch that is gone.

### L9. What the Critic gets (R2's open question)

Q11 is answerable once L3 lands. Recommendation: the Critic manifest gains one line per test the
diff adds or changes whose newest recorded duration is in the suite's slowest decile or over one
second, as `test-economy:` evidence; nothing otherwise, so a review whose tests are cheap pays no
tokens. *Inferred:* the decile and the one-second floor.

**Amended mid-build, 2026-12-03** (`build-plan-test-ledger.md`, decisions made mid-build; review
rev-20261203T070937Z-97a6935d R-5; accepted by the owner 2026-12-03, `owner-rulings.md`): the line names the slow tests in the test files the diff
changes, not the tests it adds or changes. Which test functions a diff touched needs a parser per
language, which "never specific to Python" forbids; the file is the runner-neutral approximation,
and the line's words say "slow tests in changed test files".

## 4. Norms reconciled

Seeded with `prawduct-hook jurisdiction --artifacts-only` on this file; the governing artifacts are
`data-model.md`, `architecture.md` and `nonfunctional-requirements.md`.

- *data-model: verdicts come from the append-only fact ledger* → conforms, and extends its reach:
  the Status line records `.test-evidence.json` as each run's primary record, which L4–L5 change. The
  Status line is a description and is updated when this ships; the norm's statement is untouched.
- *data-model: derived views are never authoritative* → conforms; today's gates read the record's
  counts, a standing departure L5 ends.
- *data-model: facts are append-only* → conforms: L8 prunes sidecar files, never facts. A verdict
  replayed after pruning can differ only toward stale (L4 rule 6), never toward green.
- *data-model: two stores, two lifetimes* → conforms: sidecars are per clone and never transported.
- *architecture: authority fails closed* → conforms (L4 rule 6, L6's unchecked file); L7 keeps an older
  plugin's test readers closed without closing its other gates.
- *architecture: the plugin writes nothing into a repo but its state and the shared evidence store*
  → conforms, reading the sidecar directory beside the store as part of it; it is under the git
  common dir, never in the working tree.
- *architecture: local-first, no third-party dependencies* → conforms (gzip and json are stdlib).
- *architecture: never specific to Python* → conforms (L3's file rule); the stalled LNG-5W8R
  transition is not touched.
- *architecture: every fact has one home* → the schema's home is `data-model.md`'s test-run entry
  once built; this file is then the decision record.
- *NFR: state-file growth is surfaced as advice, never a block* → conforms (L8).
- *NFR: review rigor is stage-keyed* → L6 applies it: verify-resolutions is an inner stage, the PR
  the boundary.
- *NFR: proportionality ratchets both ways* → L9's line rides the existing `test-economy:` yield.

## 5. Forks for the owner

- **F1. Per-command path scope.** As designed, any judgeable change makes every command stale, so
  "re-record one alone" buys concurrency and same-tree reruns, not skipped suites. The lever that
  would let a change to `web/` leave the backend suite current is a declared `paths:` per command
  — a new requirement, not in R5. A wrong scope is a false green, so it would be owner-declared and
  shown in `test-status`. Recommendation: **defer to wave 3**, where stages already make commands a
  declared mapping, and file it there; wave 2 lands the mapping form it will extend.
- **F2. What a fix round must rerun (L6).** Recommendation: **accept L6's rule** — the failures it
  was fixing plus the changed test files, on the current tree, green; the whole suite owed once at
  the PR. The stricter alternative (any judgeable change needs a whole run before verify) is
  today's behaviour and the 5 / 43 / 20 refusals the requirements measured.

Bulk-confirm: L1–L5 and L7–L9 as written, including the 30-day window and the Critic duration line.

**Amended mid-build, 2026-12-02** (`build-plan-test-ledger.md`, decisions made mid-build, each
reported to the owner): full records keep writing `test-run` beside the per-command facts (L7);
`.test-evidence.json` stays a whole-suite candidate for its worktree, linked to its own facts by an
`attempt` id, rather than a derived view (L5); the overlay flaky guard lands with the narrow
per-command runs (L4 rules 2-4, with L6).

**Ruled 2026-12-02:** F1 deferred to wave 3 (#1290); F2 as recommended; the rest as written. The
owner also set aside a broader question this design meets twice (F1's declared scope, L6's
detected coverage): when prawduct should rely on what a repo declares versus what it detects
passively. It is filed for its own decision, and nothing here settles it.

## 6. What this deletes

- `gates.narrow_clearance` and `narrow_shortfall` — L6 generalises them.
- The record-then-store ordering in `tests_are_current` and `_store_run_vouching`'s three-candidate
  walk — L4's composer replaces both.
- `evidence.newest_suite_run` as a reader of its own — it becomes a call to the composer.
- The 100-id cap on failing ids, for runs with a results file.

## 7. Out of scope

- Stages, overlap detection and the ladder advisory (wave 3); this design only makes them
  answerable.
- A per-test `cached` flag: testament's JUnit carries a suite-level cache verdict
  (`caching_switch.cache_verdict`) and no per-test one. A request goes to testament when wave 3
  needs it; the column slot exists.
- Transporting test runs between clones.
