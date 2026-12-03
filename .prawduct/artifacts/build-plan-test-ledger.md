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
      - "derived views are never authoritative → conforms: ends today's departure, in which gates read .test-evidence.json's counts (design L5)"
      - "facts are append-only → conforms: retention prunes sidecar files, never facts; a replay after pruning can only read staler (design L4 rule 6)"
      - "two stores, two lifetimes → conforms: sidecars are per clone and never transported"
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: an unreadable sidecar, an unmapped test file or an unknown kind reads stale; the slow-test line and retention are advice"
      - "local-first, no third-party dependencies → conforms: gzip, json and hashlib are stdlib"
      - "the plugin writes nothing into a governed repo but its state and the shared evidence store → conforms: sidecars sit beside the store under the git common dir"
      - "never specific to Python → conforms: ids come from JUnit, files from the report or a suffix-neutral path match (design L3); no id is parsed by language"
      - "every fact has one home → conforms: the schema's home is data-model.md's test-command-run entry (Chunk 04); the design doc is the decision record"
      - "an independent reviewer never mutates the session it reviews → conforms: the Critic manifest's slow-test line is read from the store; nothing is run"
      - "goals and verification bind; prescribed method is advice → conforms: the declaration is unchanged; --command and --parallel are options, and a record without them behaves as today"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review rigor is stage-keyed → conforms: a fix round (inner) composes a narrow run; the PR (boundary) still needs every command green (design L6)"
      - "gate cost scales with the diff, not the repo → conforms: compose opens a sidecar only when an overlay exists or a fix round asks"
      - "state-file growth is advisory, never a block → conforms: the store's size probe reports the sidecar directory (Chunk 04)"
      - "review wall-clock is P0 → conforms: the Critic gets one line per slow test the diff touches, nothing otherwise"
      - "proportionality ratchets both ways → conforms: the slow-test line rides the existing test-economy yield token"
partition: serial — every chunk edits the recorder in plugin/bin/prawduct-hook or the readers in plugin/lib/gates.py, and Chunks 02-04 build on the composer Chunk 02 introduces
---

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

**Architecture.** One function, `test_ledger.compose`, derives every suite verdict from the evidence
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
  `_junit_case_id` moves to new `plugin/lib/test_ledger.py`, the one namer of test ids. The legacy
  `test-run` fact and the aggregate record are still written, so no reader changes yet.
- **Deliverables:** new `plugin/lib/test_ledger.py`; `plugin/lib/evidence.py` (the kind);
  `plugin/bin/prawduct-hook`; `plugin/docs/project-state-keys.md`; `.prawduct/artifacts/data-model.md`
  (the kind and its body); new `tests/test_test_ledger.py`; new `.prawduct/changes/test-ledger.md`
- **Tests:** a two-command record writes two facts and four sidecars (two if the manifests match);
  a sidecar whose bytes do not match its hash reads as no data; `--command` records one and leaves
  the other's newest fact alone; a command keeps its id while its text is unchanged; `--parallel`
  runs and times each command; an older reader (`evidence.newest_suite_run`) does not see a
  `test-command-run` fact.
- **Done when:**
  1. The changed files' tests pass (inner loop)
  2. Committed, subject ending `(Chunk 01)`

### Chunk 02: one composer, and the gates read it

- **Description:** Design L4, L5 and the read half of L7. `test_ledger.compose(project_dir, tree)`
  answers per command and for the suite: base (newest whole-command run that met the tree, legacy
  `test-run` facts read as summary-only bases for every command), overlay (later narrow runs on the
  same tree, latest result wins), the flaky guard judged by `flaky_policy`, no tests added by an
  overlay, and the session-fresh clause per command. Readers converted to it: `tests_are_current`,
  `_store_run_vouching` (deleted into the composer), `suite_vouches_for_tree`,
  `branch_run_vouching`, `release_readiness._suite_verdict`, `suite_remedy` and
  `record_in_progress` (per-command stamps), `critic_consolidate._stale_test_evidence`,
  `evidence.newest_suite_run` and `inherited_failures`, `saved_flaky_lines`. `.test-evidence.json`
  becomes the derived view, written under a file lock. The recorder stops writing `test-run`.
- **Deliverables:** `plugin/lib/test_ledger.py`; `plugin/lib/gates.py`; `plugin/lib/evidence.py`;
  `plugin/lib/release_readiness.py`; `plugin/lib/critic_consolidate.py`; `plugin/lib/record_progress.py`;
  `plugin/bin/prawduct-hook`; their tests; `.prawduct/changes/test-ledger.md`
- **Tests:** the composition rules, one proof each at the composer (base meets / does not meet; an
  overlay's later failure wins; same-tree pass after fail is flaky under each `flaky_policy`; an
  overlay id outside the manifest is reported, not composed; a missing sidecar composes as a whole
  and takes no overlay); one wiring proof per converted reader that it renders the composer's
  answer; the derived view of a two-command repo is green only when both are.
- **Done when:**
  1. The changed files' tests pass (inner loop), and `python3 plugin/bin/prawduct-hook test-status`
     gives the same verdict on this repo's real store as the installed plugin's
  2. Committed, subject ending `(Chunk 02)`

### Chunk 03: a fix round passes on a narrow run

- **Description:** Design L6. The verify-resolutions precondition asks the composer: a base green for
  every command on an earlier tree of this branch, and a narrow run on the current tree, begun after
  its last judgeable change, green, selecting every test the base failed and every test file the
  diff since the base changes. An unmapped changed test file refuses, as today. `narrow_clearance`
  and `narrow_shortfall` are deleted; the refusal names what the narrow run missed. `test-status`'s
  `narrow-cleared` line and the Critic skill's reading of it follow.
- **Deliverables:** `plugin/lib/test_ledger.py`; `plugin/lib/gates.py`; `plugin/lib/critic_consolidate.py`;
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
- **Deliverables:** `plugin/lib/test_ledger.py`; `plugin/lib/evidence.py` or `evidence_size_probes.py`;
  `plugin/lib/cache_verdict_lint.py`; `plugin/lib/stats.py`; `tools/measure-test-runs.py`;
  `plugin/lib/critic_consolidate.py` (manifest); `plugin/skills/critic/` carriers that read it;
  `.prawduct/artifacts/data-model.md`; their tests; `.prawduct/changes/test-ledger.md`
- **Type:** cumulative-final
- **Done when:**
  1. The declared suite passes once, recorded (`prawduct-hook test-evidence record`) — the boundary run
  2. Committed, subject ending `(Chunk 04)`, then `/prawduct:critic cumulative` and blocking findings resolved
