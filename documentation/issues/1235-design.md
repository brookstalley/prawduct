# Issue #1235: a repo with no test suite is never asked for a suite run (design)

`status: proposed · stage: design · area: critic, test-evidence · added: 2027-01-02 · source: scheduled
backlog-design pass · issue: https://github.com/brookstalley/prawduct/issues/1235`

**Proposed, not ratified.** Decisions D1 to D4 at the end are open. Line citations are against
`develop` at ea7429d7. Behaviour marked *observed* was run on that commit in throwaway repos.

## The short answer

- **The filed cause is not quite right.** A repo with no suite passes `verify-resolutions` until
  someone tries to record a run. The failed attempt leaves a stub in `.prawduct/.test-evidence.json`,
  and the gate reads that stub as "this repo has a suite, and its last run died".
- **Prawduct causes the attempt.** In a repo with no suite, `test-status` says "Run the suite and
  record it (`prawduct-hook test-evidence record`…)". Following that advice creates the block, and
  following it again cannot clear it.
- **Fix:** one function answers whether the repo has a suite. A failed attempt stops counting as
  proof of one when nothing else says there is one, and `test-status` stops asking for a run.
- **No declaration and no new fact.** Of the issue's three options, this takes none (§5).

## 1. What happens today

*Observed*, each in a new git repo with one commit on a feature branch:

| Case | `verify-resolutions` and the PR check |
|---|---|
| Nothing declared, no tests, never recorded | pass |
| The same, after a bare `test-evidence record`, pytest not installed (recorder exits 2) | **refuse** |
| The same, pytest installed (it exits 5, no tests collected; recorder exits 2) | **refuse** |
| Nothing declared, tests exist, `conftest.py` broken, after `record` | refuse (correct) |
| `test_command:` declared, its executable missing, after `record` | refuse (correct) |
| `test_command:` declared, never recorded | pass (see D3) |

The second row, dispatched through `critic-begin --mode verify-resolutions`, gives the reported
exit 7. Its remedy is to run the suite and record it; the only other way out it prints is `--force`.

How the code gets there:

1. `_stale_test_evidence` (`critic_consolidate.py:3624`) means to let a repo with no suite through.
   Its docstring says refusing would put the only command that clears a BLOCKING finding
   "permanently behind `--force`". Its test is whether the record file exists, or the store holds a
   whole run.
2. `record` writes a stub before it runs anything (`_void_test_evidence`, `prawduct-hook:4963`), so
   that a first run in progress is visible (#1178 R-8). If the run fails, the stub stays.
3. The file now exists, so step 1's exemption no longer applies. The PR check
   (`pr_gate._test_evidence`, `:515`) calls the same function and refuses too.

Deleting the stub clears both gates (*observed*), but nothing tells the user that.

## 2. Who decides: `gates.suite_standing`

One new function, `suite_standing(project_dir) -> SuiteStanding(state, why)`. The first match wins:

| State | When | Has a suite? |
|---|---|---|
| `declared` | `test_command`/`test_commands` is set, or is set in a form the recorder refuses (`resolve_declared` returns no commands or `None`) | yes |
| `recorded` | the clone's store holds a whole run (`suite_ledger.run_scope`), or this worktree's record is anything but a stub, unreadable included | yes |
| `running` | the record is a stub and its recorder is not known to be gone | yes, for now |
| `undeclared-tests` | any tracked or unignored file is a test path (`determinism_lint.is_test_path`), or the files cannot be listed | yes |
| `none` | none of the above | no |

- **A stub** is a record with `void` set and `void_counts_from` null, which is what
  `_void_test_evidence` writes when no run had landed. Put the test in one named helper. #1183 wants
  a single owner for record kinds, and this helper becomes that owner's first case.
- **Every doubt reads as "has a suite"**: an unreadable record, a malformed declaration, or a failed
  file listing keeps today's refusal (architecture norm "authority fails closed").
- **The order is cheapest first.** The files are listed only when nothing is declared or recorded,
  so a repo with a working suite never pays for it.
- **Not specific to Python.** `is_test_path` already classifies by each ecosystem's directory and
  file-name conventions, and no file is parsed.

**Known miss.** Tests that live inside source files, such as Rust's `#[cfg(test)]`, and tests under
unusual names are not seen. An undeclared repo like that, whose first run fails, would read `none`
(*observed* with a Rust file). That is the pass it already gets before its first attempt, and it ends once a
command is declared or a run lands. The `none` message names the remedy (§3).

## 3. What changes for each reader

| Reader | Change |
|---|---|
| `critic_consolidate._stale_test_evidence` | When the record is a stub and the standing is `none`, return `None`. The no-record arm is unchanged. Update the docstring: the evidence is a run, not a file. |
| `pr_gate._test_evidence` | None. It follows the function above. |
| `gates.test_status` | On `none`, print the new line below instead of `stale` or `stale (interrupted)`. |
| `gates.suite_remedy` | On `undeclared-tests` with a stub, lead with "declare `test_command:` in `.prawduct/project-state.yaml`", then the current remedy. An undeclared run uses the hook's own Python, which is a likely reason it failed. |
| `test-evidence record` | When an attempt fails and the standing is `none`, add one line: no suite was found, and nothing is owed. Keep exit 2. |
| Critic `SKILL.md` step 5, `review-protocol.md:46`, PR `SKILL.md` Step 1 | Name the new label: nothing is owed, so do not run or report a suite. |

The new line:

```
no-suite: nothing is declared, no run is recorded and no test file was found, so no suite run is
owed. When the repo has tests, declare `test_command:` in .prawduct/project-state.yaml.
```

Its exit code is D2.

**Left alone on purpose:**

- **`record` does not refuse up front.** An undeclared suite with unusual file names records fine
  today. Refusing before the run would break it; judging after a failure does not.
- **The stub is still written.** It is what makes a first run visible while it runs.
- **The release gate** (`release_readiness._suite_verdict`, `:767`) still refuses with
  `unproven-suite`. Publishing cannot be undone, and its question is whether anything has shown that
  the code passes. Without a suite the answer is no. See D4.
- **The base-advance transfer** (`suite_vouches_for_tree`) still denies without a run. The cost is
  one review, not a dead end.

**This does not excuse missing tests.** The Critic still rates "changed behavior with no test at
all" as BLOCKING (`goals-1-3.md`). Only the demand to run a suite that does not exist goes away.

## 4. Tests

Red first, through the real recorder rather than a hand-written record:

1. No suite, then a failed `record`: `_stale_test_evidence` returns `None`, `critic-begin` does not
   exit 7, and `check-pr-hygiene` does not refuse. All three fail on develop.
2. The same steps, each with one thing added, still refuse: a declared command, a test file, a whole
   run in the store from another worktree, a live recorder, an unreadable record.
3. A file listing that fails reads as `undeclared-tests`.
4. `test-status` prints `no-suite:` before and after the failed attempt, and never the words "run the
   suite".
5. A repo that leaves `none` by gaining a test file refuses on its old stub until a run lands.
6. A fully declared and recorded repo never lists its files.

Case 2 is what stops this relaxation from growing. A prototype of the rule in §2 gave the intended
answer for every row in §1 and for a live recorder.

## 5. Options not taken

| Option | Why not |
|---|---|
| Record an explicit "no suite" fact (issue option 1) | Somebody has to know to record it, and it goes wrong silently once tests arrive. |
| Declare it at onboarding (issue option 2) | It adds a question to every onboarding, leaves repos already onboarded stuck, and can outlive its truth. When to declare and when to detect is still open in #1293. Here a declaration that exists always wins, and detection only ever removes a demand nobody could meet. |
| Make the waiver the designed path (issue option 3) | It waives a whole gate over a run that cannot exist, and teaches new users to waive in their first week. |
| Delete the stub when the attempt fails | A killed run never reaches the cleanup, and the stub is correct in a repo that does have tests. |

## 6. Size

Small, one chunk: one function, four call sites, three short prose edits and the tests. No schema
change, no migration. Repos that are stuck now clear on upgrade, because the stub is reinterpreted
rather than rewritten.

## Decisions for the owner

- **D1. Detect instead of declare?** *Recommend yes*, with §2's order, accepting the known miss.
- **D2. What does `test-status` exit with on `no-suite`?** *Recommend 0.* Exit 0 already means "safe to
  skip the run", and the label keeps it apart from `current`. The risk is a script that reads 0 as
  "tests passed". Exit 1 avoids that, but leaves every caller to special-case the label.
- **D3. Should a declared command that has never been run block a PR?** Today it does not: the PR
  check reads "no record" as "no suite" even with `test_command:` set. `suite_standing` makes the fix
  small: refuse when the standing is `declared` and no run exists. *Recommend yes, as a separate item*,
  because it makes the gate stricter and this issue makes it looser.
- **D4. Should a repo with no suite be able to pass the release gate?** *Recommend no change here.* If
  such a repo needs to release, that should be its own ruling.
