# Issue #1290: declared test stages, the ladder detector and the cost signal (design)

Status: **proposed, for the owner**. Written 2026-12-24 against develop 94040ed5, from the code; nothing
here was run. The requirements are settled: R8–R11 of
`.prawduct/artifacts/test-proportionality-requirements.md`, under the owner's rulings of 2026-12-02
(`.prawduct/owner-rulings.md`, "test proportionality"). This is wave 3 of #1338; the ledger it reads
shipped with wave 2 (#1289, v3.12.0). Questions for the owner are in "Decisions for the owner", each
with a recommendation.

## The goal

A repo with slow suites can say which tests every PR owes and which wait for a release or a schedule.
Prawduct notices when that would help, says so once, and takes "keep it as it is" for an answer. A repo
that declares nothing sees no change, except possibly one advisory.

## What the code does today that shapes this

1. **A whole-suite run answers for every declared command.** `suite_ledger.compose` gives a candidate
   with `command: None` (the worktree's record, or a `test-run` fact) to every command. Once `record`
   runs only the boundary commands, that rule would let a boundary run vouch for a release suite that
   never ran. This is the one false green the feature could introduce, and D2 closes it.
2. **A whole record clears every attempt marker.** `suite_ledger.clear_attempts(project_dir)` with no
   commands removes all of this worktree's markers. A boundary record would erase the marker of a
   release run that died, and an older green would vouch again.
3. **An open attempt on any command blocks the fix round and the restamp**
   (`suite_ledger.unfinished_attempt`). A release run in flight would hold up a boundary fix round.
4. **The declaration is read in three places**: the recorder (its inline `_read_str_list_yaml_key`),
   `testament_evidence_probes.resolve_declared`, and `suite_ledger.declared_commands` through it. All
   refuse a mapping. `test_rerun_commands` pairs with the list by position.
5. **The release gate asks the PR gate's question.** `release_readiness._suite_verdict` calls
   `gates.tests_are_current`, which knows one set of commands.
6. **A skipped test is in the manifest.** The manifest lists the ids a report names, whatever happened to
   them. Overlap read from manifests alone would accuse two commands that each skip what the other runs.
7. **Which tests are uncacheable *by declaration* is not recorded.** The runner's `uncacheable`
   property leaves declared causes out (`plugin/docs/test-report-contract.md`), and the results file has
   no per-test cache column. R9's third input has no source yet.
8. **`tools/measure-test-runs.py` already computes most of R11**, but `tools/` does not ship with the
   plugin, so no governed repo can run it.

## Design

### D1. The declaration (R8)

An entry of `test_commands:` is a plain string, as today, or a two-key mapping:

```yaml
test_commands:
  - uv run pytest -m "not perf and not docker" --junit-xml={junit_xml} -q
  - command: uv run pytest -m docker --junit-xml={junit_xml} -q
    stage: release
  - command: uv run pytest -m "perf and not docker" --junit-xml={junit_xml} -q
    stage: scheduled
```

- A plain string is `boundary`. `test_command:` stays a string and is always `boundary`.
- A mapping has exactly `command` then `stage`; `stage` is `boundary`, `release` or `scheduled`. Any
  other key, order, value or a missing `stage` makes the **whole** declaration unparseable, and the
  recorder refuses it by name, as it does today. A misread stage could take a suite off every PR.
- A declaration with no `boundary` command is refused: the PR gate would have nothing to ask for.
- `test_rerun_commands` still pairs by position over the whole list.
- The `name:` key that ledger design L2 sketched is not added. Nothing asks for it: currency keys on the
  command's text, and `--command` already takes a position or an id.

**One reader.** `core.read_test_commands(text)` returns the status and an ordered tuple of
`(command, stage)`. `resolve_declared` calls it and carries the stages; the recorder calls
`resolve_declared` instead of its inline copy (it already imports `lib` on this path, and recording is
not the hot path the inline mirror exists for). `read_block_sequence` is untouched, so no other key
learns about mappings.

### D2. Who asks for which stage

`suite_ledger.declared_commands(project_dir, stage="boundary")` returns one stage's commands. The
default keeps every existing caller asking the question it asks today.

| Reader | Stage it asks for | Effect of a missing, stale or red run |
|---|---|---|
| PR gate, Stop gate, base-advance transfer, fix round, `test-status` exit code | `boundary` | as today |
| `check-releasability` | `boundary`, then `release` | refuses, naming the command (decision 2) |
| `test-status --stage release` | `release` | non-zero exit, for repos that release by other means |
| nothing | `scheduled` | none; shown by `test-status` and as a note by `check-releasability` |

**The rule that closes finding 1:** a candidate with `command: None` answers for `boundary` commands
only. A `release` or `scheduled` command is composed only from `test-command-run` facts and attempt
markers that name it. `gates._suite_composition` takes the stage and leaves `command: None` candidates
out for the other two; `compose` itself does not change. So a repo that moves a suite to `release` must
run it on its own once before its next release, even if an old whole-suite run is green.

Markers follow the same line: a whole record clears only the markers of the commands it ran, and
`unfinished_attempt` is asked about boundary commands (findings 2 and 3). An unreadable marker still
denies every command in every stage.

`test-status` prints one line for each `release` or `scheduled` command: its stage, its newest run's
result and age, or "never recorded". That line is what keeps a deferred suite from being forgotten.

### D3. Recording a stage

`test-evidence record` runs the boundary commands and writes what it writes today.
`record --stage release` (or `scheduled`) runs that stage's commands, or ingests one `--from-junit` per
command in declaration order. It writes one `test-command-run` fact and one attempt marker per command,
and never `.test-evidence.json` or a `test-run` fact, since both mean "the boundary suite" to every
reader. `--parallel` works within a stage. `--stage` and `--command` exclude each other;
`--command <n>` reaches a command in any stage.

Two additive fields join the `test-command-run` body, read by D6 and by no gate:

- `stage`: the stage the command had when it ran, so a trend survives a later restaging.
- `parallel`: true when the attempt ran its commands side by side, so elapsed time is the longest
  command and not the sum.

### D4. Overlap between stages (R8)

A test **overlaps** when two commands in different stages both *ran* it: its id is in both results files
with an outcome other than skip, and its file, where both runs know it, is the same.

R8 says "on one tree". Boundary and scheduled runs seldom share a tree, so read strictly the check would
nearly always answer "could not look". Proposed (decision 3): compare each command's newest whole run
under its current text. Count an id when the trees are equal, or when the test's file is byte-identical
in both trees. An id with no known file counts on equal trees only. A pair with a missing results file
is **unknown**, and is reported as unknown, never as clean.

`suite_ledger.stage_overlap(project_dir, facts)` owns this. It is an advisory, `overlapping-test-stages`,
one per pair of commands. Its evidence is the two command ids, never a count, so a dismissal holds until
either command changes. The summary gives the number of shared tests, their time per run, and the first
few ids that pass `flaky_test_probes.checked_id`.

Running one test under two environments (two language versions, two databases) shares ids on purpose.
The advisory says so, and dismissing it is the answer. Overlap inside a stage is not raised: commands in
one stage are where such matrices normally sit. `test-cost` (D6) prints both.

### D5. The ladder advisory (R9)

A new probe, `unstaged-costly-suite`, in `plugin/lib/test_stage_probes.py` with D4's. It fires when all
of these hold:

1. No declared command has a stage other than `boundary`.
2. The `Test stages` row in `project-preferences.md` is not `single` (below).
3. At least 3 whole boundary runs in the last 30 days, counted as D6 counts them.
4. **Costly:** the median run took 10 minutes of wall clock, **or** ran 60 minutes of test time. Test
   time leaves out what the cache served, where the runner says.
5. **A ladder would help:** the suite holds 5,000 tests, **or** its cost is concentrated: at most 10% of
   the tests hold at least 25% of the test time.

The second arm of 4 catches the owner's example. 50,000 tests averaging 0.1 s are 83 minutes of test
time, however many machines hide it from the wall clock. The second arm of 5 catches a small repo with a
few very slow suites, where the count alone says nothing. A report ingested from JUnit has no wall
clock, so only the test-time arm applies, and the summary names the measure it used.

**Candidates.** From the newest run's results file, tests are grouped by file, or by classname where the
file is unknown. The advisory names up to five groups with the most time per test, each with its count and
time. It says they are the most expensive tests and that whether they can wait is the owner's call,
because a costly test may guard the riskiest path.

**The uncacheable share is left out until a runner reports it** (finding 7). The report contract gains an
optional `cache.declared` property, one test id per value, and testament is asked for it. When present, the
advisory adds the share of time in those tests and lists them first. Reading `.testament.toml` instead
would put one runner's format inside a runner-neutral check.

**Ending it.** `Test stages: single` in `project-preferences.md`, read by `core.read_preference_row`,
ends the flag for good; the advisory quotes the row to write. Declaring any later stage ends it too. The
evidence is the fixed string `boundary-suite`, so ordinary growth never undoes a dismissal. Settings
`test_stage_wall_minutes` and `test_stage_test_minutes` in `project-state.yaml` move condition 4, read
fail-soft as `evidence_store_threshold_mb` is.

**The numbers are provisional.** The requirements want them settled against the measured corpus, and
those evidence stores are on the owner's machine. Chunk 3 is not done until they are checked there.
Known so far, from the requirements' table: prawduct's 2.4-minute median should stay silent on wall
clock; testament's 26-minute median should fire, but that figure may be summed test time, in which case
these defaults would miss it and the test-time arm has to come down.

**Cost to a session.** The probe reads the evidence facts, as the flaky-test probe does at session start
already, and opens one results file per command only when conditions 1 to 4 hold.

### D6. The cost signal (R11)

The summary in `tools/measure-test-runs.py` moves to `plugin/lib/test_cost.py`; the tool keeps its
command line and calls it, so the program's before/after table and the shipped signal cannot differ. New:
`prawduct-hook test-cost [--since DATE] [--json]`, for one repo:

- whole boundary runs per branch, for merged branches and for all. Merged means the run's `head` is an
  ancestor of the base branch, so a squash-merging repo shows few or none, and the output says so;
- boundary duration, median per week, wall clock and test time kept apart;
- the share served from cache, with the number of runs that reported one;
- stage overlap (D4): count, time per run, or unknown.

Attempts in later stages are counted apart by the `stage` field, never as boundary runs. Its readers
are the D5 probe, the janitor's offer (D7) and wave 4's table (#1291).

### D7. Doctor and the janitor (R10)

**Doctor**, one new recommendation, "Test regime"; it never grades the repo. It looks for:

- *A nested ladder*: agent instructions or test scripts in which one stage includes another ("Stage 4 is
  Stage 3 plus…"). Doctor quotes the lines and points to the janitor sweep. Those files are the
  product's, and doctor writes only `.prawduct/`.
- *A per-chunk whole-suite line in a live plan*: a Done-when that runs the declared suite or says "the
  whole suite passes" on a chunk that is not the plan's boundary. It proposes the chunk's inner-loop run
  and edits the plan on the owner's yes. A repo whose `Inner-loop verification` row asks for the whole
  suite at every chunk is left alone.
- *No inner-loop row*: check 18 already proposes one. The new check refers to it.

It reads prose, so it is a skill instruction and not a probe.

**The janitor's** `test-efficiency-brief.md` splits its signals in two. *Any runner*: duplicate tests,
tests to merge, tests to move down a level, tests to defer to a later stage, and flattening a nested
ladder into declared stages. *Testament only*: cacheability and the runner's report, as now. The sweep is
offered where the repo runs on testament, as today, or where `test-cost` shows a costly boundary suite
(D5, condition 4) or overlap. Its "never delete an assertion" line becomes R1's rule: a test may go when a
named surviving test makes every assertion it made. The before/after table comes from `test-cost`.

### D8. What the Critic sees

No new check. `test-economy` already covers a test that runs "more often than its subject needs". The
slow-test line (`suite_ledger.slow_tests_clause`) adds the stage to a test's entry when the repo declares
later stages, so the reviewer can say "defer it to release" and mean something declared. Other repos'
reviews do not change by a byte.

## Decisions for the owner

1. **Overlap is an advisory, not a refusal.** You ruled overlap between stages a defect. It wastes time but
   never makes a result wrong, and blocking a PR on it would add the kind of cost this program removes.
   *Recommended: advisory.*
2. **`check-releasability` refuses when a `release` command has no current green run.** R8 says the
   release process reads the stage; a refusal is what makes moving a suite off every PR safe.
   *Recommended: refuse. A `scheduled` command that is red or never ran is a printed note.*
3. **Overlap may compare runs from different trees** when the test's file is identical in both (D4).
   Strict "one tree" would leave the check mostly blind. *Recommended: allow it.*
4. **The ladder thresholds** (D5): 10 minutes of wall clock or 60 minutes of test time, with 5,000 tests or
   concentrated cost. *Recommended: accept as starting values, final after chunk 3's check.*
5. **Wave 3 ships without per-command path scope** (ledger design F1; #1345 asks for the same thing).
   #1293 must first settle when prawduct trusts a declaration, and it is still at research. The mapping
   can take a `paths` key later. *Recommended: ship without it.*

To confirm together: the `Test stages: single` row name, no `name:` key, `--stage` on `record` and
`test-status`, and the new `test-cost` command.

## Older plugins

- `record` under an older plugin refuses a declaration that holds a mapping, with its existing message.
- Its gates cannot parse the declaration, so they accept the whole-suite record, which is now the
  boundary run. On a PR that is the right answer.
- **At a release it is not:** an older plugin's `check-releasability` would pass without the release
  suite. Nothing in an older version can be made to refuse, so `project-state-keys.md` tells a repo to
  update the plugin wherever it releases before declaring a `release` stage.
- A repo that declares no mapping is unaffected in both directions.

## Norms reconciled

- *Authority fails closed; advice fails soft* → conforms: D1 refuses what it cannot parse and D2 never
  lets a boundary run answer for a later stage; D4–D7 are advice and report "unknown".
- *Goals and verification bind; prescribed method is advice* → conforms: no repo has to declare a stage.
- *Never specific to Python* → conforms: ids, files and times come from JUnit; no marker is parsed.
- *Every fact has one home* → conforms: one declaration reader, one cost summary; the inline copy and the
  tool's own summary go away.
- *Governance verdicts come from the append-only fact ledger* → conforms: `release` verdicts come from
  facts and markers only. No schema change; the new fields are additive.
- *Proportionality ratchets both ways* → the expected yield is stage adoption, or a recorded `single`, in
  repos the advisory reaches. Dismissals with neither, across the three wave 4 repos, are the reason to
  remove it.
- *Prawduct guides; it never implements* → conforms: the sweep is dispatched only on the owner's yes, and
  doctor edits only `.prawduct/`.

## Build outline

| Chunk | Content | The test that matters most |
|---|---|---|
| 1 | D1, D2: the reader, stage-scoped composition, markers, `test-status`, `check-releasability` | a green whole-suite record does **not** vouch for a `release` command, and `check-releasability` refuses |
| 2 | D3: `record --stage`, the two fact fields | a killed `--stage release` run still denies after a later green boundary record, and does not block a boundary fix round |
| 3 | D6, then D5 | a synthetic 50,000-test suite fires and a 14,000-test, 2.4-minute one does not; then `test-cost` on prawduct, testament and discodon, with the thresholds and what they gave recorded |
| 4 | D4 | two commands that each skip the other's tests do not overlap; a missing results file reads unknown |
| 5 | D7, D8, and the docs: `project-state-keys.md`, `data-model.md`, `api-contract.md`, the state and preferences templates, `test-report-contract.md` | the doctor and janitor texts name only commands that exist |

Chunk 1 changes gate inputs, so it gets its own Critic review. Chunks 1 and 2 ship in one release: a stage
that can be declared but not recorded would stop a repo from releasing.

## Not in scope

Path-scoped commands (decision 5), a second required suite (#1345), changes to testament beyond the one
request, and edits to any consumer repo (#1291).
