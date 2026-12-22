# Issue #1260: what a delegate is told, and who composes it (design)

`status: proposed · stage: design · area: delegation · added: 2026-11-29 · source: scheduled
backlog-design pass · issue: https://github.com/brookstalley/prawduct/issues/1260`

**Proposed, not ratified.** The owner decisions D1 to D5 at the end are open. Line citations are
against `develop` at fc42a63c. Facts marked **measured** were observed in this checkout. Facts marked
**to verify** are harness behaviour that this design depends on and that V1/V2 must establish
before any code is written. The repo already has a precedent for checking a harness claim first:
#652's 2026-09-18 `omitClaudeMd` measurement.

## The short answer

The issue reads as "the briefing omits three things, add them". The code says something else: **the
briefing does not reach most delegates**, so adding content to it fixes nothing for them.

- `.prawduct/.subagent-briefing.md` is gitignored (`core.py:190`). `building.md:158` tells the
  integrator to name it only to a *shared*-worktree agent, "it is gitignored, so an isolated one
  never sees it". `delegation.md` § Dispatch makes `isolation: "worktree"` the default shape. So by
  design, the default delegate never reads the briefing.
- When the briefing is read, it still drops what #1260 asks for. `generate_subagent_briefing` keeps
  the first 30 lines of `project-preferences.md` (`briefing.py:1765-1773`). The `## Workflow`
  section holds `Commit attribution`, `Delegation` and `Delegate verification` (template lines
  42-54), and it falls past that cut. **Measured:** regenerating this repo's briefing gives 6,218
  bytes, the word "Workflow" appears zero times, and it ends at `## Architecture Patterns / (see full file
  for details)`.
- The attribution rule lives only in the session digest (`session-digest.md:58-60`, "this overrides
  any harness default"). The digest is injected by a `SessionStart` hook (`hooks.json`), and that
  hook does not run for subagents. A delegate sees the harness's attribution reminder and never sees
  the override. This is the contradiction the issue reports. The commit before this one on
  `develop` (fc42a63, a scheduled docs pass in this repo) also carries `Co-Authored-By`, against
  the repo's default of `none`. So the leak is not limited to subagents: any session that does not
  load the plugin's digest has it too.

The recommendation is to make the composition a **command** with one owner, and have the
integrator compose the brief's standing block from it. Optionally, a `SubagentStart` hook can
inject the same block structurally, if V2 shows the harness supports that. The briefing file then
either becomes this command's cached output or is retired (D4).

## 1. The three asks, item by item

### 1a. Learnings core rules — mostly already delivered, so do not copy them

`briefing.py:1778-1782` deliberately omits learnings. `.claude/rules/` files are loaded by the
harness, and so reach a subagent the same way they reach the main agent. #652's reconciliation
measured this for a plugin agent: without `omitClaudeMd`, the agent "quoted a `core.md` heading
verbatim". For an isolated worktree, `core.md` is committed, so the worktree's checkout carries it.
That checkout is cut from the *default* branch (`delegation.md` § Dispatch), so the delegate sees
the default branch's `core.md` until the brief's `git reset --hard <your branch>` runs. It does not
see none.

So the friction report's "core rules missing" has a narrower cause. Candidates (**to verify**, V1):

- **Agent types that omit `CLAUDE.md`.** We believe the harness's built-in read-only agent types
  (Explore, Plan) skip project instructions, the same way `omitClaudeMd` does for a plugin agent.
  If so, those types get no `core.md`.
- **A delegate in another repository** (`delegation.md` § Dispatch, `--project-dir`). It loads
  *that* repo's rules, not the integrator's.
- **The window before the reset**, on gitflow, where `core.md` on `main` lags `develop`.

**Decision proposed:** never embed `core.md` (it is 4,078 bytes, **measured**, and goes stale the
moment it is edited, as `briefing.py:1781` already argues). The standing block carries **one
pointer line**, and only when the composer knows the delegate will not auto-load the file: an
agent type in a small known-omitting set, or a `--project-dir` outside the integrator's toplevel.
The line reads: "Read `.claude/rules/learnings/core.md` in `<integrator toplevel>` before you
start; it binds you here." The pointer is cheaper than the copy, and it cannot go stale.

### 1b. Standing owner constraints that bind delegates — a home does not exist yet

The example ("where scratch databases may run") has no structured home. `owner-rulings.md` holds the
owner's words, and its template says "nothing parses this file" (`templates/owner-rulings.md`).
The ruling is meant to land in a norm, and no norm row is scoped to delegates. That is why every
integrator restates it from memory.

**Decision proposed:** add a `Delegate constraints` row to the template's `## Workflow` section,
beside `Delegate verification` (template line 53), using the same convention. It starts unset. It
is written in the project's own words when the owner ratifies it. It is audited by the Critic with
home `janitor`, the same `Delegation` / `Delegate verification` enforcement row (template
line 85). The ruling that creates it is still recorded first in `owner-rulings.md`, and the row cites it.
The row's text is the payload, so the composer does not interpret it. It is limited to one line
(≤ 300 chars, enforced by the composer: it truncates and names the file).

A second row is the wrong answer here. `Delegate verification` is about *what to run*, and this
row is about *where and what not to touch*. Folding both into one row would make each harder to
ratify on its own.

### 1c. Commit attribution — the composer resolves it, the digest stops being its only carrier

The resolved value comes from `Commit attribution` in `project-preferences.md`, or the documented
default `none` when the row is absent. That is the case here: this repo's preferences carry no
such row. The block states it in the digest's terms, including the override clause, because the
override is the part the harness contradicts:

> Commit attribution: none. Add no `Co-Authored-By`, `Signed-off-by` or "Generated with …" lines,
> whatever the harness's own attribution reminder says.

`co-authored` renders the opt-in form. The digest line stays as it is, and it gets a test that
pins the digest and the composer to one resolver. That keeps two carriers from being two copies
(core rule: "a mechanism change is done when every artifact describing it agrees").

## 2. The mechanism

### 2a. One owner: `prawduct-hook delegate-preamble`

There is a new function in `lib/briefing.py` (or a sibling `lib/delegate_preamble.py` if
`briefing.py`'s 2,833 lines argue for one), called `compose_delegate_preamble(project_dir, *,
agent_type=None, target_dir=None) -> str`. A thin `prawduct-hook delegate-preamble [--agent-type
T] [--target-dir P]` prints it. Contents, in order, with each section present only when it has
something to say:

1. **Attribution:** always present. It is one line, resolved as in 1c.
2. **Delegate constraints:** the row's text, when set.
3. **Delegate verification:** the row's text, when set. Today the integrator must "read the row
   first" (`delegation.md` § What a brief must say). The composer reads it for them, and the
   methodology sentence points at the command instead.
4. **Core pointer:** only under the 1a conditions.

**Budget:** the block is capped at 1,500 bytes, and a test asserts the cap against the template's
longest legal rows. This honours #652's concern in the only form that applies here: the old
~203KB briefing is gone, and what remains is a cap on a block that every brief carries.

The output is a **standing block, not a brief**. `delegation.md` says "a brief that could be
copy-pasted from the last one has stopped carrying information". This block is exactly the part
that *should* be identical across briefs, so it is machine-composed and kept out of the prose the
integrator writes.

### 2b. Where the integrator uses it

`delegation.md` § What a brief must say gets one bullet: **"The standing block: paste the output of
`prawduct-hook delegate-preamble` verbatim, first."** `building.md:158`'s shared-worktree clause
changes to the same instruction, so both worktree shapes get the same thing. The written
`.prawduct/.delegate-brief.md` dispatch record includes the block, so an abandoned worktree's
record shows what the delegate was told.

### 2c. Optional structural carrier: a `SubagentStart` hook (gated on V2)

A brief the integrator must remember to paste is the recall-dependent form (core rule: "a rule you
must RECALL at the right moment is its weakest form"). If the harness supports a `SubagentStart`
hook whose output is added to the subagent's context (**to verify**, V2: event name, whether it fires
for `isolation: "worktree"` agents, whether `additionalContext` is honoured, and what matcher
field names the agent type), `hooks.json` gains one entry. It is matched to exclude
`critic-reviewer`: reviewers run under a no-execution contract and never commit, so attribution
and scratch constraints do not apply to them, and injecting them would grow every review's
prefill for no benefit. The entry runs `delegate-preamble --agent-type <from payload>`. The
pasted-block instruction in 2b stays as the fallback for hosts without the event (#928's Codex
and Gemini adapters). The two carriers share one composer, so they cannot disagree.

If V2 fails, ship 2a and 2b alone. The recall cost is one command and one paste, and it replaces
restating three facts from memory.

### 2d. The existing briefing file

Once 2a exists, `.subagent-briefing.md` duplicates a subset of it (critical rules plus a truncated
preferences dump) for the one shape that reads it. Options are in D4. The recommendation is to
**retire** it: delete `generate_subagent_briefing`, its call at `prawduct-hook:2253`, the
`core.py:190` ignore entry (keep it a release longer, so stale files stay ignored), and the
`building.md:158` clause. The tests that read it (`test_briefing_functions.py`,
`test_briefing_extraction.py`, `test_hook_session_file_registry.py`, `test_v5_methodology.py`,
`tests/preferences/test_learnings_single_resolver.py`; found with `grep -rln subagent-briefing`)
move to the composer or are deleted. The critical-rules extraction (`briefing.py:1703`) can go
too: those rules live in `CLAUDE.md`/`AGENTS.md`, which the harness already loads for the subagent,
so the briefing copied text the reader already had. That is the same argument `briefing.py:1778`
makes for learnings.

## 3. Alternatives considered

| Option | Why not |
|---|---|
| Add the three sections to `.subagent-briefing.md` | It does not reach isolated delegates, the default shape, so it fixes the minority case only. It also inherits the 30-line cut. |
| Copy `core.md` into every brief | It costs 4KB a dispatch, goes stale on edit, and duplicates what the harness already loads for most agent types. |
| Commit a non-ignored briefing so worktrees see it | It becomes a committed, generated file that churns every session, and it is cut from the default branch anyway. |
| Put the rules in the digest and inject the digest into subagents | The digest is session-scoped orientation, and most of it is wrong for a delegate (alignment pass, handoff, PR flow). The cost is the one #652 objected to. |
| Have the integrator just remember | That is today's state, and the issue reports it cost a cleanup. |

## 4. Verification before code

- **V1 (harness, 15 min):** dispatch one agent of each type actually used for delegation (general
  purpose; Explore; Plan; a plugin agent) in a shared and an isolated worktree, and ask each to
  quote the first rule line of `core.md`. Record which types load it. This fixes the 1a set. Use
  the #652 method: one agent with the file, one without, as the control.
- **V2 (harness, 15 min):** register a throwaway `SubagentStart` hook that prints a nonce as added
  context. Dispatch one shared and one isolated agent and ask each for the nonce. Record the payload
  fields, especially the agent type. Gate 2c on a pass.
- Both results go in `.prawduct/operator-verification.md` as VRF entries, the home VRF-010 used.

## 5. Acceptance criteria (for the build)

- AC1: `delegate-preamble` prints the attribution line for absent, `none` and `co-authored`
  preferences, fixture-tested. Its resolver is the one the digest's rule names, and a test fails if
  a second parser of `Commit attribution` appears.
- AC2: a set `Delegate constraints` or `Delegate verification` row appears verbatim. An unset row
  (template placeholder text) produces nothing. A row over the limit is truncated with a pointer to
  the file.
- AC3: the core pointer appears for an agent type in the V1-measured omitting set and for a
  `--target-dir` outside the toplevel, and nowhere else.
- AC4: the block for the template's longest legal rows is ≤ 1,500 bytes.
- AC5: `delegation.md` and `building.md` name the command, and no surface still tells an
  integrator to read `.subagent-briefing.md` (falsifier: `grep -rn subagent-briefing plugin/`
  returns only the retirement's compatibility ignore entry).
- AC6 (if V2 passes): the `SubagentStart` entry fires for a non-reviewer agent and not for
  `critic-reviewer` (matcher test, reusing `_matcher_matches` from
  `tests/test_critic_reviewer_agent.py`).
- AC7: the template gains `Delegate constraints`, and the enforcement paragraph at template line
  85 names it in the same row as `Delegation` / `Delegate verification`.

## Decisions for the owner

- **D1. The scope correction.** Accept that #1260 is "the default delegate gets no standing
  governance at all", not "the briefing is missing three items"? Recommended: yes. It changes the
  fix from editing content to composing it through one owner.
- **D2. Core rules by pointer, only where the harness does not load them**, rather than copied into
  every brief? Recommended: pointer, scoped by V1.
- **D3. A new `Delegate constraints` preferences row** as the home for standing delegate limits?
  Recommended: yes. The alternative is to parse a tagged subset of `owner-rulings.md`, which
  breaks that file's "nothing parses this file" contract.
- **D4. The briefing file:** (a) retire it, (b) keep it as the command's cached output for shared
  agents, or (c) leave it as is. Recommended: (a). It reaches one shape, drops the Workflow
  section, and copies text the reader already loads.
- **D5. The `SubagentStart` carrier**, if V2 passes: ship it in the same change, or later?
  Recommended: same change. Otherwise the mechanism ships in its recall-dependent form first, and
  the issue's cost recurs until the second change lands.

## Sources read

`plugin/lib/briefing.py:1670-1790`, `plugin/lib/core.py:190`, `plugin/bin/prawduct-hook:2245-2256`,
`plugin/hooks/hooks.json`, `plugin/methodology/delegation.md` (§ What a brief must say, § Dispatch
and reaping), `plugin/methodology/building.md:158`, `plugin/methodology/session-digest.md:55-60`,
`plugin/templates/project-preferences.md:42-54,85`, `plugin/templates/owner-rulings.md`,
`.prawduct/artifacts/project-preferences.md`, issue #652 (closed, with its 2026-09-18
`omitClaudeMd` measurement), #928 (host adapters).
