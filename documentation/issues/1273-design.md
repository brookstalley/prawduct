# Issue #1273: ingest takes a declared command's narrow report at its word (design)

`status: proposed · stage: design · area: test-evidence · added: 2026-12-13 · source: scheduled
backlog-design pass · issue: https://github.com/brookstalley/prawduct/issues/1273`

**Proposed, not ratified.** The owner decisions D1 to D4 at the end are open. Line citations are
against `develop` at f4161520. The owner already chose the direction on 2026-12-01 (issue
comment): **the contract route**. The scope record carries the invocation, so ingest can match a
report to a declared `test_commands` entry and apply the run path's rule. A clearer refusal by
itself is not the fix. This document settles what that comment left open: the record format and
the matching rule.

## The short answer

- **Producer side:** add two optional fields to the scope record, `invocation` and `cwd`.
  `invocation` is `{"runner": "<name>", "args": [...]}`, meaning the runner's own name and the
  arguments it was handed. `cwd` is the absolute directory the runner was started in. The schema
  stays at `v: 1`, because the contract already says unknown keys are ignored
  (`test-report-contract.md:71`). An old reader therefore skips the new fields, and a new reader
  given an old record falls back to refusing, which is what it does today.
- **Reader side:** keep `read_scope_record` as it is. Add one function,
  `report_scope.declared_by(record_path, command, project_dir) -> Match`. It answers one
  question: was this report produced by exactly this declared command, run from the project
  root? It returns a value and never raises.
- **Ingest rule:** a `partial` report is accepted only when **every** declared command is
  accounted for (one report per command, `len(from_junits) == len(declared_commands)`) and the
  report **matches the command at its position**. That is the run path's guarantee: the run path
  ignores `partial` because it ran every declared command itself (`prawduct-hook:6573-6587`,
  then cleanup at `:6679-6682`). An ingest must cover the same set before it can claim the same
  exemption.
- **Any other partial report still refuses.** That covers no `invocation`, a mismatch, a missing
  sibling report, and a report given out of order. The refusal names which of these it was and
  what to do about it. The other refusal causes (malformed, schema, mismatch, unreadable) stay as
  they are.

## 1. The asymmetry, as the code has it

- **Ingest** (`prawduct-hook:6503-6527`): each `--from-junit` report has its scope record read
  by `read_scope_record`. A `partial` record refuses with `CAUSE_NARROWED`. The only exception
  is `--narrow` mode (`:6520`).
- **Declared run path** (`:6573-6584`, `:6619-6645`): the recorder substitutes a temporary path
  for `{junit_xml}` and runs each declared command with `cwd=project_dir`. It reads the scope
  record only for the undeclared pytest fallback (`command is None`, `:6634`). For declared
  commands, the cleanup deletes the record without reading it (`:6679-6682`). This is deliberate,
  per #848 R-1/R-6 and the contract at `test-report-contract.md:129-137`: "that declaration *is*
  the definition of the suite on the run path".
- **Pairing** (`:7098-7110`): when the number of reports equals the number of declared commands,
  ingest already pairs them by position for the suite ledger, and prints the pairing because
  "nothing in a report can confirm" it. This design adds that confirmation.

**This repo reproduces it.** `.prawduct/project-state.yaml:69-72` declares three commands. The
third is `uv run --extra dev python -m pytest tests/ -m "requires_history or
requires_local_cache" -n 0 --junit-xml={junit_xml} -q`. Run by hand, `tests/conftest.py` (this
repo's producer) classifies `-m` as `partial`, so an ingest of all three reports refuses. A bare
`record` runs the same three and records them.

## 2. Record format

```json
{
  "v": 1,
  "scope": "partial",
  "report": "/abs/repo/.prawduct/.test-report-history.xml",
  "why": "-m 'requires_history or requires_local_cache' narrowed the selection",
  "cwd": "/abs/repo",
  "invocation": {
    "runner": "pytest",
    "args": ["tests/", "-m", "requires_history or requires_local_cache", "-n", "0",
             "--junit-xml=.prawduct/.test-report-history.xml", "-q"]
  }
}
```

| Field | Required | Meaning | Who reads it |
|---|---|---|---|
| `cwd` | no, but needed with `invocation` | Absolute, resolved directory the runner was started in. | `declared_by`: relative args mean something only against this directory. The run path always starts in the project root. |
| `invocation.runner` | with `invocation` | The runner's own name as a launcher would spell it (`pytest`, `testament`). It is not a path. | `declared_by`, to find where the runner's arguments begin inside the declared command. |
| `invocation.args` | with `invocation` | The arguments the runner received, after its own name, in order, and **as typed**: not normalised, not resolved. pytest: `config.invocation_params.args`. | `declared_by`. |

**Why `runner` + `args` and not the whole argv.** The producer runs inside the runner, so it
cannot see a launcher such as `uv run` or `python -m`. Those are separate processes, or are gone
by the time the runner starts. Declared commands use launchers routinely (this repo's third
command uses both). What the producer can report reliably is the runner's own argument list, and
that list is also what decides the selection. The launcher prefix is left unconstrained (§3,
rule 3). Launcher flags such as `--extra dev` change the environment, not the selection. That
leaves a run-path parity gap only if a launcher flag can narrow a selection, and the run path
has that exposure too.

**What is deliberately absent.** The design records no environment variables (`PYTEST_ADDOPTS`)
and no ini-file `addopts`. The run path ignores both too: it runs the declared command under the
caller's environment and deletes the record unread. The goal is parity with the run path, not a
stricter rule. D3 asks whether to go further.

## 3. The matching rule (`declared_by`)

The inputs are the record (already validated by `read_scope_record`'s rules), one declared
command string, and the project root. The command is split with `shlex.split`, as the run path
splits it at `:6584`, giving tokens `D`. The record supplies `runner`, `args` (call them `A`) and
`cwd`.

1. **`cwd`** must resolve to the same path as `project_dir`. If it does not, the result is
   `NO_MATCH (cwd)`.
2. **Tail.** `D` must end with exactly `len(A)` tokens that match `A` one for one, where each
   pair matches if:
   - the tokens are equal as strings, or
   - the declared token contains `{junit_xml}`. It splits as `pre + {junit_xml} + post`, the
     record token starts with `pre` and ends with `post`, and the middle, resolved against
     `cwd`, is the record's `report`. This is the only token that may differ, and only in the
     way the run path itself varies it (`:6583`).
   A declared token that is not a placeholder matches only by string equality. There is no path
   resolution, so `tests/` and `./tests` do not match. False refusals are acceptable here
   because the remedy is a run, never a false green (D2).
3. **Runner boundary.** The token just before the tail must name the runner. Either its basename,
   with any `.exe`/`.cmd`/`.py` extension removed, equals `runner`, or the two tokens before the
   tail are `-m <runner>`. Without this rule, a declared
   `pytest tests/test_pr_gate.py tests/test_test_evidence_void.py` would "match" a record whose
   args were `["tests/test_test_evidence_void.py"]`, because a strict subset can be a tail. With
   it, the token before the tail is `tests/test_pr_gate.py`, which is not the runner, so there is
   no match.
4. Anything before the runner token (the launcher, its flags, the interpreter) is not compared.

A match proves the narrowing came from the declaration and from nothing the operator added. Any
extra argument at the command line (`-k foo`, a path) makes the tail longer than the declaration,
so rule 2 fails.

`Match` is a `NamedTuple(ok: bool, reason: str | None)`, following `ScopeVerdict`'s posture:
refusals are values, never exceptions (`report_scope.py:21-26`). The possible reasons are: no
`invocation` (older producer), malformed `invocation`, `cwd` differs, args differ (the first
differing token is named), and runner not found.

## 4. Ingest behaviour

In the `--from-junit` loop (`prawduct-hook:6503-6527`), a verdict with `cause ==
CAUSE_NARROWED`, outside `--narrow`, no longer refuses straight away. It refuses unless all of
the following hold:

- `declared_commands` is non-empty, and `len(from_junits) == len(declared_commands)`.
- `declared_by(record, declared_commands[i], project_dir).ok` holds for report `i`.

When accepted, ingest prints one `note:` line for each report taken at the declaration's word
(`note: <report> is narrow by declaration (command 3: …) — recorded as that command's run`).
The `why` it overrides is visible this way, not silently dropped. When every report matches,
the existing positional pairing note (`:7102-7110`) becomes a confirmation and can say so.

Refusal remedies go through `_scope_refusal_remedy` (`:4836`), which stays the one owner of the
wording. A new cause-specific branch is passed the `Match` reason:

| Case | Remedy wording (gist) |
|---|---|
| Record has no `invocation` | The producer predates the field. Update it per the contract, or run `prawduct-hook test-evidence record`. |
| Fewer reports than declared commands | A narrow declared report counts only beside every other declared command's report. Ingest all N in declaration order, or run the recorder. |
| Args or cwd differ | The run was narrower than (or different from) the command it pairs with. Name the first differing token, then: run the declared command as written, or run the recorder. |
| Matches a different position | The reports are out of order. Give them in `test_commands` order. |

The "matches a different position" check costs one extra `declared_by` call per command, and
only on the refusal path. It turns the most likely operator mistake into an exact remedy.

Nothing changes for `scope: full`, an absent record, or the other five causes.

## 5. Changes

| Surface | Change |
|---|---|
| `plugin/lib/report_scope.py` | Add `declared_by` and `Match`, plus a small tail/placeholder matcher. Update the module docstring's "six conditions" paragraph: a narrowed record can now be cleared by declaration, so the paragraph has to say so (hook-surface rule on docstring claims). |
| `plugin/bin/prawduct-hook` `cmd_test_evidence` | Ingest loop as in §4. The narrowed check moves after argument parsing so the declared-command count is known. It already is: `declared_commands` is resolved before `:6503`. |
| `_scope_refusal_remedy` | Add the branches in §4, chosen by `Match` reason. One function owns the message (hook-surface: "one function owns the message and picks which route leads"). |
| `plugin/docs/test-report-contract.md` | Add the fields to the table at `:64-71`. Add the narrowed-by-declaration row to the conditions table at `:107-116`. Rewrite `:129-137` so that both sites, run path and ingest, carry the "declaration is the definition" rule. Update the worked producer (`:160-265`) to write `cwd` and `invocation`. Add a "What this does not do" bullet for environment and ini narrowing (parity, D3). |
| `tests/conftest.py` (this repo's producer) | Write `cwd` (`config.invocation_params.dir`) and `invocation` (`runner: "pytest"`, `args: list(config.invocation_params.args)`). This is what lets this repo ingest its own three reports. |
| testament (external) | testament writes its own scope record (the issue's `why` names a manifest's other suites). It needs the same two fields before this repo's first command benefits. File this upstream once D1 is settled. Until then, that report is `full` or has no `invocation`, and `full` already proceeds. |
| `plugin/CHANGELOG.md` / change fragment | User-visible: ingest accepts a declared narrow command's report. Producers opt in by writing two fields. |

## 6. Verification

- **Unit (`declared_by`):** exact match. Placeholder as its own token (`--junit-xml {junit_xml}`).
  Placeholder embedded (`--junit-xml={junit_xml}`). Placeholder resolved relative to `cwd`.
  Launcher prefix ignored (`uv run --extra dev python -m pytest …`). One extra arg gives no match.
  Strict-subset tail gives no match (rule 3's falsifier). `cwd` elsewhere gives no match. No
  `invocation` gives no match. Malformed `invocation` (args not a list of strings) gives no match
  and does not raise.
- **Ingest (`cmd_test_evidence`):** three declared commands, the third narrow with a matching
  record: records, and prints the note. The same set with the third run plus `-k x`: refuses
  with the args-differ remedy. Two of three reports: refuses with the "every declared command"
  remedy. Reports swapped: refuses with the order remedy. `--narrow` behaviour unchanged.
- **Red-verify (core rule: a check never seen to fail proves nothing):** each ingest test runs
  first against today's code and must fail for the accepted case. The refusal cases must keep
  passing.
- **Real runner:** extend the contract's "drive the real runner once" test
  (`tests/test_test_report_scope.py`) to assert that `invocation.args` equals what was typed,
  for a plain and a narrowed run.
- **Dogfood:** run this repo's three declared commands by hand, then `record --from-junit ×3`.
  This passes once testament writes the fields; until then it passes when the first report is
  `full`.

## Open questions for the owner

- **D1. Field shape: `invocation: {runner, args}` (recommended) or a flat `argv`?** A flat argv
  is simpler to describe, but a producer cannot fill it truthfully once a launcher is involved
  (§2), and the matching rule would still need a runner boundary.
- **D2. String equality for non-placeholder args (recommended), or resolve path-like tokens?**
  Equality refuses `./tests` against `tests/`. That costs a rerun, never a false green, and it
  keeps the matcher free of any one ecosystem's idea of a path argument (hook-surface rule on
  platform-agnostic ingest).
- **D3. Parity or stricter?** The design matches the run path, which trusts the environment and
  ini `addopts`. Recording `PYTEST_ADDOPTS` and refusing when it is set would be stricter than
  the run path and would make the two disagree in the other direction. The recommendation is
  parity, with the gap written into "What this does not do".
- **D4. Require every declared command (recommended), or accept a lone matching narrow report?**
  Accepting one alone would let a single narrow command's report stand in for the suite, which
  the run path never does. The broader question, a per-command run ledger where a lone report
  counts as that command's run, is #1096/#1345's territory, not this issue's.

## Grounding

- Issue #1273 body, triage comment, and the 2026-12-01 owner decision.
- `plugin/lib/report_scope.py` (whole module), `plugin/docs/test-report-contract.md:52-137`,
  `:146-265`, `:340-380`.
- `plugin/bin/prawduct-hook`: `_scope_refusal_remedy` `:4836-4910`, ingest arity `:6203-6220`,
  ingest loop `:6497-6537`, run path `:6550-6682`, ledger pairing `:7090-7115`.
- `.prawduct/project-state.yaml:69-72` (this repo's declared commands), `tests/conftest.py:301-450`
  (this repo's producer).
- Related: #848 (origin of the run-path rule), #1096 (per-run ledger), #1345 (a second required
  suite has no home).
