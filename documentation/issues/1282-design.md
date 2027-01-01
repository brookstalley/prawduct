# Issue #1282: a release plan can be started, and checked, before the slow gate (design)

Status: **proposed, for the owner**. Written 2027-01-01 against develop 4d1017df, from the code. Nothing here
was built. Claims marked *(run)* were checked by calling the function. The figures about the governed repo
(6 of 16 plans, 12 to 26 minutes a re-run) are the reporter's and were not re-measured. Three decisions are
for the owner, each with a recommendation.

Issue: https://github.com/brookstalley/prawduct/issues/1282. Related: #1293 (declaring or detecting).

## The goal

A maintainer starts a release plan from something better than last release's copy. If the repo requires a
section, its absence is reported in seconds, by prawduct, before the release suite is paid for.

## What happens today

1. **The plan is required and nothing helps to write it.** `check-releasability` refuses `no-release-plan` and
   lists the pending scopes, but names no template and no command. `plugin/templates/` has none.
2. **A repo cannot tell prawduct about its own sections.** Only `## Release classification` is read. A repo that
   wants a rollback section has to enforce it in its own test suite.
3. **That puts the check in the slowest place, and can make the evidence wrong.** A test that reads the plan is
   reached with the rest of the suite. And because `.prawduct/` paths do not count as able to change a test
   result, editing the plan leaves the last run reading `current`, unless the repo lists the path under
   `suite_coupled_prefixes`.
4. **The early check already exists.** `check-releasability` prints its suite verdict and carries on to read the
   plan, so a missing section reported there appears whether or not the suite has run.
5. **`cut-change-log --scope` never reads the plan.** The issue says both commands require it. The cut does so
   only when no scope is named.

## Design

### D1. `release_plan_sections`, a project-state key

```yaml
release_plan_sections:
  - Rollback
  - "Data: migrations"
```

- **A flat list, not `release_plan.required_sections`** as the issue sketches. `core.read_block_sequence`
  already reads this shape, quoting and comments included *(run)*. Nothing reads a list nested in a mapping.
- **Absent or `[]` requires nothing.** Every existing repo behaves as it does now.
- **A list that cannot be read whole refuses** (`release-plan-sections-invalid`). Dropping one entry quietly would
  pass a plan that lacks it.
- `Release classification` is always required and need not be listed.

### D2. What counts as having the section

A level-two heading whose text equals the declared name, ignoring case and surrounding spaces, **with something
written under it**. The section runs to the next level-one or level-two heading, so its own subsections belong
to it. At least one line must remain once blank lines, HTML comments and sub-headings are set aside. Headings
inside a code fence are not headings.

Requiring content matters because of D4: if a heading were enough, a command that writes the headings would
satisfy the check by itself. `None: no schema change` is a valid answer. Prawduct does not judge the prose.

### D3. Where it is enforced

One function returns the gaps; the callers below print them.

| Caller | On a gap |
|---|---|
| `check-releasability` | one more line in its existing problem list, naming every missing and every empty section. Exit 1, as for an unclassified scope |
| `cut-change-log`, a first cut | `refused: release-plan-incomplete`, nothing written |
| `cut-change-log`, re-run of a release already cut | not checked. That run only finishes removals, and a section added to the key later must not strand it |
| `release-plan` (D4) | listed, exit 1 |

With nothing release-pending, `check-releasability` returns before it reads any plan. That stays: there is no
release to hold up.

Nothing else checks it: not the Stop hook, the PR gate, session start or a Critic review. On 2026-12-24 the owner
removed the review-time checks on governance records, and the rule left in `record_lint.py` is that a record's form
is refused once, by the gate that owns it. For a release plan, that is the release gate.

### D4. `prawduct-hook release-plan --release vX.Y.Z [--apply]`

One command, safe to repeat:

- **No plan for that version:** prints the plan it would write; `--apply` writes
  `.prawduct/artifacts/release-plan-vX.Y.Z.md`. It holds the version, a line for why now, the classification table
  with one row per pending scope, and each declared section with an HTML comment saying it must be filled in.
- **A plan exists:** never edits it. Reports the missing and empty sections, rows that do not parse, and pending
  scopes with no row. Exit 0 if there are none, else 1. It does not ask about the suite, blockers or boundary
  reviews, and its output says so, so a 0 is not mistaken for "releasable".

**The disposition cells are left blank.** Whether a scope ships is the maintainer's decision, and a pre-filled
`ships` would make it for them. A blank cell already fails closed: the parser reports
`unrecognised disposition ''` *(run)*. So a plan fresh from the command passes nothing until someone fills it in.

`--release` is required, with no fallback to `plugin/VERSION`, which on develop names a version that will never
ship. The `no-release-plan` message gains this command as its remedy.

The text comes from a new `plugin/templates/release-plan.md`, kept to what every plan needs. This repo's 31 plans
show how little that is: 29 have the classification table, and the next most common heading appears in 11.

### D5. Two faults in the plan reader, fixed with it

Both are in `release_readiness.py`, and D2 and D4 depend on the code they are in.

1. **The wrong version's plan can be found.** The lookup is `release-plan-<version>*.md`, so asking for `v3.1.1`
   when only `release-plan-v3.1.10.md` exists returns the v3.1.10 plan *(run)*. D4 would then refuse to create the
   plan. After the version, only `.md` or `-` may follow. `release-plan-v3.1.2-pruned.md` still matches.
2. **A table inside a code fence is read as the real one** *(run)*. An example above the real table wins. The new
   section reader skips fences, and the classification table is found through it.

### D6. Documentation

- `plugin/docs/project-state-keys.md` gains the new key. Under it: run `release-plan` when the plan is written, not
  at the last gate, and **delete the repo's own test for these sections**, since the gate now asks.
- Its `suite_coupled_prefixes` section gains one sentence: if a test still reads release plans, declare
  `.prawduct/artifacts/release-plan`. The mechanism needs no change.
- `plugin/templates/project-state.yaml` gains the key, commented out.
- The release runbook creates its plan with the command, at the step that expects `no-release-plan`.

## What was considered and not chosen

- **Treating every release plan as able to change test results.** It would charge each repo a suite run for each
  plan edit, to protect the few whose tests read plans. Those can already say so, and D1 removes the usual reason.
- **Only documentation and a template.** Copying last release's plan would still be easier, and nothing would notice
  a dropped section.
- **Inferring the required sections from earlier plans.** In this repo that would require headings such as
  `What ships`, which most plans rightly omit. It also touches the unsettled question in #1293.
- **A template the repo can replace.** The declared names carry what prawduct can check. Add it if someone asks.

## Decisions for the owner

1. **Should a missing declared section refuse the release, or only warn?** *Recommended: refuse.* The repo asked for
   the section by declaring it, the fix is a paragraph, and a published release cannot be recalled. Warning would
   leave such repos keeping their slow test.
2. **Should `cut-change-log --scope` be held to the declared sections too?** *Recommended: yes*, for a repo that
   declares any; the plan must then exist. Otherwise an agent refused by the gate can name the scopes and carry on.
   The cost is that such a repo can no longer cut without a plan. Repos that declare nothing see no change.
3. **Build the command (D4), or only the template and the key?** *Recommended: build it.* A template inside the plugin
   is easy never to find, and the command is what fills in the scopes. If you want less surface, D1 to D3 and D5
   stand alone, and the `no-release-plan` message can name the template's path. What is lost is a check that runs
   without the rest of the release gate.

## Norms reconciled

- *Authority fails closed; advice fails soft* → conforms: this is part of a release refusal, so an unreadable
  declaration refuses.
- *Goals and verification bind; prescribed method is advice* → conforms: prawduct prescribes no section beyond the one
  it already reads. The repo's own declaration is what binds.
- *Proportionality ratchets both ways* → the expected yield is a declared section reported missing and then written. If
  after two quarters no governed repo declares the key, remove it and keep the template and D5.
- *A record's form is refused once, by the gate that owns it* (2026-12-24) → conforms, as D3 says.
- *#1293, declaring or detecting, unsettled* → a missing declaration leaves today's behaviour, and prawduct claims
  nothing about sections nobody declared, so this need not wait.

## Older plugins

An older plugin ignores the key and checks nothing, as today. No stored format changes. A repo should keep its own
test until every machine that cuts its releases has the new version.

## Build outline

Two chunks.

| Chunk | Parts | Where |
|---|---|---|
| 1 | Key reader, section reader, both reader fixes, the two refusals | `plugin/lib/release_readiness.py`, `plugin/lib/change_cut.py` |
| 1 | Key documented; new refusal codes | `plugin/docs/project-state-keys.md`, `plugin/templates/project-state.yaml`, `.prawduct/artifacts/api-contract.md` |
| 2 | Template and command | `plugin/templates/release-plan.md`, `plugin/bin/prawduct-hook`, `plugin/lib/release_readiness.py` |
| 2 | Remedy text, runbook step | `plugin/lib/release_readiness.py`, `.prawduct/runbooks/cut-and-publish-a-plugin-release.md` |

The tests that matter most:

- a repo that declares nothing gets the same output and exit codes from both commands as before;
- a declared section that is absent, empty, holds only a comment, or appears only inside a fence refuses; one line of
  prose passes;
- an unreadable declaration refuses both commands;
- the gap is reported when the suite evidence is stale, in the same run as the suite refusal;
- a plan written by `--apply` and left untouched fails the gate, on its dispositions and on its sections;
- `release-plan --apply` over an existing plan leaves its bytes alone;
- re-running a finished cut succeeds after a new section is declared;
- `v3.1.1` does not find the `v3.1.10` plan, and still finds `v3.1.1-hotfix`.

## Not in scope

Judging what a section says, checking past plans, adding sections to an existing plan, and declaring any section for
this repo: no heading beyond the table is common enough in its plans to require.
