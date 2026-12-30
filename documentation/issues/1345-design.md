# Issue #1345: a suite required only when some paths change (design)

Status: **proposed, for the owner**. Written 2026-12-30 against develop 48f7e524. No plugin code has
changed. Four decisions are for the owner, each with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1345. Related: #1290 (declared stages, whose
declaration form this extends), #1293 (declare or detect), #1278 (one record per declared command).

## The goal

A repo can say "this suite is required when these paths change". A PR that changes them cannot open until
that suite has passed on its tree. A PR that does not change them pays nothing. The Critic and
`/prawduct:pr` read the answer from evidence, not from the conversation.

## What is there today

A repo can declare several `test_commands`, and each is recorded on its own (`record --command <n>`). Every
declared command is owed on every PR. So a suite that only some PRs need is either declared, and run every
time, or left out, and invisible. On 2026-12-09 the owner had the docs and the reviewer's wording say so;
the declaration itself was left to this design.

Two questions are easy to confuse:

| Question | Example | Here? |
|---|---|---|
| **Required**: does this branch need the suite at all? | A UI-only PR does not need the infrastructure suite | Yes |
| **Still current**: is a green run still good after a later edit elsewhere? | The infrastructure suite passed, then a UI file changed | No (decision 2) |

The second is ledger design F1, deferred until #1293 settles when prawduct trusts a declaration.

## Four ways a required suite could be missed

Adding the declaration and filtering the list of owed commands would leave these open. All four come from
reading the gates; the first was also run against `suite_ledger.compose`, and the paths in the third
against `affects_test_outcome`.

1. **A whole-suite run answers for every command.** Its fact names no command, so `compose` lets it vouch
   for all of them. Once `record` skips a suite that is not required, its record would still vouch for
   that suite.
2. **"Recorded this session" is enough.** `tests_are_current` accepts a green record from this session even
   when some declared command has no run at all. The PR gate reads that answer.
3. **Some paths do not make a run stale.** Most Markdown, such as `infra/README.md` or
   `docs/site/index.md`, is treated as unable to change a test result. If such a path is what requires the
   suite, a run from before the edit still reads as current.
4. **The PR gate stops early in two cases.** A doc-only branch owes no run. And when the saved run is red on
   this tree, the gate gives that warning *instead of* its refusal, which would hide a missing suite.

## Design

### D1. The declaration

A `test_commands:` entry may be the mapping #1290 proposes, with one more optional key:

```yaml
test_commands:
  - uv run pytest --junit-xml={junit_xml} -q
  - command: ./scripts/infra-suite.sh {junit_xml}
    when_changed: infra/ migrations/ docker-compose.yml
```

- The value is one line of repo-relative path prefixes, split as a shell would split it, so a prefix with a
  space can be quoted. They are prefixes, not globs, as in `suite_coupled_prefixes`; the trailing slash is
  the author's to write.
- An entry without the key is always required, as today.
- An empty value, an absolute path, a `..` segment or a glob character makes the **whole** declaration
  unparseable, and `record` refuses it by name. A misread prefix could drop a suite without a word.
- At least one command must be unconditional. Otherwise most PRs would have nothing to ask for.
- `when_changed` cannot be combined with `stage: release` or `stage: scheduled`. Those are not PR questions.
- `test_rerun_commands` still pairs by position over the whole list.

One reader serves everyone: #1290's `core.read_test_commands`, extended by this key. If this is built first,
it brings that reader and the `command` key, and #1290 adds `stage`.

### D2. When a suite is required

`suite_ledger.required_commands(project_dir, base_tree, target_tree)` is the one owner. A conditional command
is required when any path that differs between the two trees starts with one of its prefixes. Deleted files
count, and a rename counts at both its old and new path. The function returns each command with its reason,
such as "required: `infra/main.tf` changed" or "not required: nothing under `infra/` or `migrations/`
changed since develop".

- **The base** is the merge-base with the integration branch (`coverage.integration_base`). A caller
  asking about an already merged branch passes that branch's own span, never the checkout's.
- **The target** is the tree the calling gate vouches for: `HEAD` for some, the working tree for others.
- **If it cannot tell, the suite is required.** That covers no base, a failed diff and an unreadable tree.

**A branch cannot excuse itself.** The rule is the one `static_content_prefixes` already follows: a
declaration lightens work only once it is on the integration branch.

| The branch… | On that branch |
|---|---|
| adds a new conditional suite | its own prefixes decide. Nothing was required before, so nothing gets lighter |
| widens the prefixes | the wider set decides |
| narrows the prefixes | the merge-base's prefixes count as well |
| makes an unconditional command conditional | it is still required |

Commands are matched between the two declarations by `command_id`, the hash of their text. So a branch that
edits a command's text *and* makes it conditional escapes the last two rows. When the merge-base declares a
command the branch no longer does, and the branch adds a conditional one, `test-status` says so in one line
for the reviewer. Deleting a command outright is possible today and is unchanged.

### D3. What counts as a passing run

For each required conditional command:

- **Only a run of that command counts**: a `test-command-run` fact or an attempt marker naming it. A
  whole-suite fact or the saved record never answers for it (gap 1). #1290's D2 has the same rule for later
  stages, so the two share one filter in `gates._suite_composition`.
- **Its own prefixes always make its runs stale**, on top of the paths that already do (gap 3). They are
  added to the coupled set for that command alone; other commands' runs are unaffected.
- **"Recorded this session" is not enough** (gap 2). If a required conditional command has no run that met
  the tree, `tests_are_current` answers stale and names it.

`compose` does not change. The gate calls it once for the unconditional commands and once for each
conditional one, with that command's candidates and tree comparison.

A conditional command that is **not** required is left out of the verdict, except when it has a red run on
this very tree (decision 3).

### D4. Who asks

| Reader | Behaviour |
|---|---|
| PR gate (`check-pr-hygiene`) | Refuses, naming the suite, the path that required it and the command to run. The question comes before the doc-only exit, and a red saved run no longer hides it (gap 4) |
| `test-status` | Exits 1 when a required suite has no current run. Always prints one line per conditional command: required or not, why, and its newest run |
| Base-advance transfer, carried files | Same rule, through `suite_vouches_for_tree` |
| `verify-resolutions` dispatch | A missing conditional suite does **not** refuse a fix round; a red one does. The suite is owed once, at the PR |
| Stop hook | No new block |
| `check-releasability` | Decision 4 |

The fix-round row needs care in the build. `_stale_test_evidence` serves both the PR gate and the dispatch,
so it takes a parameter saying which of them is asking.

**The Critic** needs no new check. Goal 1 already treats `test-status` as the only freshness signal, and a
missing suite at review time is an observation, since the PR gate refuses it. Its sentence about undeclared
suites changes: the remedy for a suite owed only on some paths becomes `when_changed:`.

### D5. Recording

- `record` runs the unconditional commands and any conditional ones the working tree requires. It prints
  which it skipped and why.
- `record --command <n>` runs or ingests any command, required or not. This is the route for a suite that
  runs on other infrastructure: run it there, bring back its JUnit report, and ingest it.
- `--from-junit` without `--command` pairs reports with the commands `record` would have run, in declaration
  order. It already prints that pairing. A count mismatch is refused and the expected list printed, because
  pairing by position is now easier to get wrong.
- No stored format changes. `test-command-run` already holds the command, tree, counts and per-test results.
  Whether a suite was required is worked out again each time, never stored, because it depends on the base.

## Decisions for the owner

1. **Declare it as a mapping key, `when_changed:`.** The alternative is a separate list paired by position,
   as `test_rerun_commands` is. That needs no new reader, but pairing prefixes to commands by position is
   easy to get wrong, and #1290 needs the mapping anyway. *Recommended: the mapping key.*
2. **A later edit elsewhere still makes the run stale.** A fix to a UI file after the infrastructure suite
   passed means running it again before the PR. The alternative trusts the prefixes to mean "nothing else
   can affect this suite", and a prefix list that is slightly wrong would then pass a broken branch.
   *Recommended: keep it strict here and let #1293 decide. The cost is reruns of a slow suite after
   boundary fixes; running it last avoids most of them.*
3. **A red run on this tree blocks even when the suite was not required.** It can only exist because someone
   recorded that suite on this tree, and it suggests the prefixes are too narrow. The cost is that a
   voluntary run can block a PR. *Recommended: block.*
4. **At a release, conditional suites are a printed note.** `check-releasability` usually runs on the
   integration branch, where the diff against itself is empty, so nothing would be required. Each suite did
   run on every PR that needed it, but two merged PRs may never have been tested together. The note would
   list the suites whose paths changed since the last release (`boundary_coverage.release_anchor`) and each
   one's newest run. A repo that wants a refusal can declare the same suite at `stage: release` once #1290
   ships. *Recommended: note only.*

## Why a declaration, with #1293 still open

#1293 asks when prawduct should trust a declaration over detection. This design does not need that answer.
The suite in question is invisible today, so declaring it can only add a requirement, and D2 stops a branch
from using the key to remove one. Decision 2 is the part that would need #1293, and it is left out.

Nothing is detected either. Prawduct will not guess that a repo has an undeclared suite; the owner ruled
that heuristic out on 2026-12-09.

## Older plugins

An older plugin cannot read a mapping. Its `record` refuses, with its existing message. Its gates fall back
to the whole-suite record and ask for no conditional suite, which is what happens today. So
`project-state-keys.md` tells a repo to update the plugin everywhere it is used before declaring one.
A repo that declares no mapping sees no change.

## Norms reconciled

- *Authority fails closed; advice fails soft* → conforms: an unreadable base, diff or declaration means
  required or refused, never skipped.
- *A governance change cannot supply its own authority* → conforms, with the reworded-command case disclosed.
- *Governance verdicts come from the append-only fact ledger* → conforms: only facts and attempt markers
  answer for a conditional command.
- *Every fact has one home* → conforms: one reader for the declaration, one function for "required".
- *Never specific to Python* → conforms: prefixes and JUnit only.
- *Review rigor is stage-keyed* → conforms: the suite is owed at the PR, not on inner rounds.
- *Proportionality ratchets both ways* → a repo that declares nothing pays nothing. One that does pays one
  more tree diff per verdict, plus the suite when it is required.

## Build outline

| Chunk | Content | The test that matters most |
|---|---|---|
| 1 | D1's reader and D2 | a branch that makes an unconditional command conditional still owes it; no resolvable base means required |
| 2 | D3, D4 | one test for each of the four gaps, each seen failing first against a build that only filters the command list |
| 3 | D5 and the docs: `project-state-keys.md`, the state template, `building.md`, `review-protocol.md`, `skills/pr/SKILL.md`, `api-contract.md` | `record` on a branch outside the prefixes runs one command, and its record does not vouch for the other once a matching path changes |

Chunks 1 to 3 ship in one release, because a suite that can be required but not recorded would stop PRs.
Chunk 2 changes gate inputs, so it gets its own Critic review. `tests/test_per_command_evidence_findable.py`
pins the three sentences that say this is not supported yet; chunk 3 changes them together.

If #1290 is approved too, build its chunk 1 first or fold it into this one. Both change the same reader and
the same candidate filter.

## Not in scope

Keeping a run current across unrelated edits (F1), stages (#1290), detecting undeclared suites, starting a
suite on remote infrastructure, and edits to any consumer repo.

## After the owner answers

Record the ruling in `.prawduct/owner-rulings.md`, revise this document where an answer differs, and move
#1345 to `stage:ready`.
