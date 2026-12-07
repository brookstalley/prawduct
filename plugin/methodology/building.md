# Building: Turning Plans Into Working Software

How deep the governance goes is determined by the work's size and type.

## Sessions and Work Cycles

A **session** is one Claude Code invocation. Only `startup` and `/clear` begin one; `resume`, `compact` and `fork` are continuations — the transcript survives, so they brief but reset nothing. The git baseline, reflection gate, and Critic gate all scope to the session.

A **work cycle** is one unit of work with its own governance: understand → plan → build → verify → Critic → reflect.

**Context compaction** passes no governance checkpoint, so anything that must survive — plans, decisions, rationale, chunk definitions — must be written to a file first.

**`/clear` between work cycles is recommended** (not required): it resets session-scoped state, so the next cycle's canary sees only its own changes, in fresh context.

**Working in a git worktree.** Run the work cycle (including `/prawduct:critic` and `/prawduct:pr`) *from the worktree*, where the gates resolve `.prawduct/` state to it. One edge: entering a worktree *mid*-cycle leaves the SessionStart markers in the primary checkout (gate readers fail safe) — launch, or `/clear`, in the worktree.

The stop hook is a final safety net: a shaped reflection if judgeable code changed, Critic if it was built against a plan, advisory **compliance canary** checks run. Per-work-cycle governance is the methodology's responsibility, not the hook's.

## Work-Scaled Governance

There are no phases. The depth of governance scales with two dimensions:

**Size** (determines governance depth):
- **Trivial** (typo, config change): Build + verify.
- **Small** (bug fix, minor feature): Understand context + build + verify + update affected artifacts.
- **Medium** (new feature, significant refactor): Requirements + build plan + build + Critic review + artifact updates.
- **Large** (new subsystem, architectural change): Full discovery + planning + chunked build + Critic per chunk.

**Type** (determines governance emphasis):
- **Feature**: Spec compliance, test coverage, artifact freshness.
- **Bugfix**: Root cause analysis, regression test, learning capture.
- **Refactor**: Behavior preservation (tests don't change), architecture coherence.
- **Optimization**: Baseline measurement before changes, performance regression testing.
- **Debt paydown**: Scope discipline, architecture freshness.
- **Emergency hotfix**: Minimal path — fix + test + verify. Artifacts can follow.

Classification heuristic: file count is a proxy for risk. 1-2 files = trivial/small; 3-4 files = small; 5+ files = medium; new directory structure or API surface = large. Whatever the count, a change that crosses a contract surface, adds a dependency, or touches state outliving the process is at least medium.

## Before You Build: The Alignment Pass

Before non-trivial work, judge how clear and grounded the goals are (request, brief, backlog, `.prawduct/owner-rulings.md`) against how much work and risk lie ahead, take one of four responses, and **say which in a line** — that acknowledgement is how the owner catches a misreading before it is built:

- **Proceed** — clear by nature, however large: a bug with a repro defines its own success. Restate the target and go.
- **Proceed, citing it** — a backlog item or spec already says what this is for, what success is, and what is out of scope. Restate its goals, name what it leaves open and what you inferred there, and go.
- **Ask, in one batch** — a high-level goal or key architecture choice is missing. Lead with your own reading, so the owner corrects rather than authors.
- **Hold up** — a lot of work, and you can't yet form a reading of the goals worth correcting: offer to discuss, or to use best judgment. Best judgment is a legitimate answer; proceed with your inferences written down for the boundary review to show the owner.

**Judge the goals under the work, not only the request** (`methodology/discovery.md` "Ground the goals under an investment"), and ask now: intent is the owner's to confirm, better now than mid-build. The written form scales with the response — a sentence to proceed, the plan's `## Goals` (`methodology/planning.md`) to ask or hold up; Plan Mode is a native vehicle (Principles 6 and 7). **Work you proposed names the owner goal it serves** — the owner's yes to your proposal grounds nothing, so judge that goal, not the approval. **Re-check the plan's inferences as code reveals new facts** — one never revisited is a decision taken on the owner's behalf that nobody confirmed.

### Deciding Mid-Build

Don't stop a build for the questions it raises — the goals exist so you can answer them. Decide in order: **do it right**; **match the product's other choices** — product, architecture, technology, and the backlog, the best record of where it is going (search it); **stop and ask only when stakes are high** — irreversible, real money, large tech debt, work out of proportion to the benefit, or drift at fork tier (`methodology/discovery.md`). Prefer the durable choice to the merely reversible one. Record each in a line in the plan's Goals (`methodology/planning.md` "Goals").

### When the Owner Rules

When the owner decides, corrects you, or states a constraint or preference later work must honour (not a one-off tweak), write their words, dated, to `.prawduct/owner-rulings.md` (`templates/owner-rulings.md`) before replying, and cite the entry: later sessions and people read that file, not this chat or your auto-memory. An entry points to where the decision landed rather than restating it.

### A Requirement Surfaced Mid-Build

Requirements also arrive mid-build, most often designed fluently in chat and flowed into code with no artifact between. **Triggered, not always-on:** when a tripwire fires — a noun the artifacts don't contain, design you can't trace to a parent one rung up, a taxonomy invented in chat, the same thing revised 2-3×, or an "are we sure / is this solved" signal — *stop, name it, write or locate the parent requirement, then resume* — one you write is an inference, flagged for the boundary. Two more fire it: an owner statement that changes behaviour ("it also has to…"), and a defect whose root cause is a missing requirement. **A third fix on one surface means a definition is missing** (the term, the rule, who owns the value): write it before the next fix. An acceptance loop that keeps returning new residuals converges the same way: ratify one checklist with the owner; anything outside it is a new requirement they take or defer, not a defect holding acceptance open.

**Capture a late requirement before its code, in one line**, under `## Late requirements` in the governing requirements artifact `prawduct-hook jurisdiction` ranks first (else the active build plan): `- **LR-<n>** (<YYYY-MM-DD> · why: <operating|new-consumer|owner-change|constraint> · surfaced: <chunk id or short sha>) — <one sentence>.` Ids are unique per product; a contradicted record gains `SUPERSEDED <date>: <reason>`, never an edit. **Then walk its impact:** under it, list each candidate site as `change` or `checked, unaffected`, from `prawduct-hook jurisdiction`, plan chunks whose refs or acceptance name the area, open backlog items citing it (`/prawduct:backlog` find) and `git grep` for its nouns — the receiving artifact included. The walk misses a paraphrased restatement; say so under the record.

### A Norm Surfaced Mid-Build

The requirement tripwire has a sibling: "we should always X" is **norm birth** — stop and capture
before code proceeds (a `project-preferences.md` row or a `## Direction` entry: statement + why +
retroactivity). Departing from a norm that already governs your change is a recorded `[DECISION: …]`
— never a norm edited to bless your own code (`/prawduct:methodology norms`;
`methodology/planning.md` "Governing Artifacts").

## The Build Cycle

**Establish a clean baseline.** Before the first work cycle of a session:

- *Tests*: `test-status` current is the baseline (exit 0; on `running:`, wait). Else run nothing yet: a narrow run that fails, unless written to fail first, is rerun on the merge-base to learn whether it predates you. A delegate inherits the main agent's baseline.
- *A failing run*: establish whether your work caused it before fixing it. If it predates your work, record it (`test-evidence record --degraded`) — and once more in a clean checkout of the merge-base (a detached worktree; the store is clone-shared), which lets consolidation waive its BLOCKING finding — and name it in the handoff rather than folding a fix into your diff; if your work caused it, fix it first.
- *Git state*: Commit or stash unrelated work. Medium+ work gets a feature branch (`feature/...`, `fix/...`) unless `project-preferences.md` allows direct commits.
- *Canary findings*: Address or explicitly acknowledge each compliance finding in the session briefing.

There is no "pre-existing" exception: every session starts clean. Recording a predated failure is its disposition, not an exemption. The obligation to FIX is bounded to BLOCKING — below it, a recorded accept discharges it in full.

**Read the spec.** Read the chunk's entry in `.prawduct/artifacts/build-plan.md` and any referenced artifacts — what this chunk delivers, its acceptance criteria, its dependencies. Validate that referenced files and components still exist — plans go stale. Open the `.claude/rules/learnings/` area files covering this chunk.

**Persist plans immediately.** When scope evolves — new chunks, discovered gaps — update `build-plan.md` at once, and commit it before you delegate ("Delegating Work to Subagents").

**Write tests.** Tests come first or alongside implementation, not after. If you can't write the test, you don't understand the requirement well enough to implement it.

Test each behaviour once, at the cheapest level that observes it (Test Discipline).

**Implement.** Write the code that makes the tests pass, following `project-preferences.md` conventions. Prefer simplicity — the minimum abstraction the current chunk needs. Add observability alongside features, not after.

**A verification ceiling.** While building, run the narrowest thing that proves the change: the project's `Inner-loop verification` row where it has one, else the tests for the files you touched. A delegate runs the one its brief names. The declared suite runs at the boundary, before the work lands (the `cumulative` review and PR, where there are ones), unless that row asks for it per chunk. A cost bound, not a rigor discount, and what it prevents fails *silently*: a partial or contended run reports a green that skipped a part nobody can name.

**Update artifacts as you go.** When implementation changes something an artifact describes — API surface, data model, architecture — update that artifact as part of implementation, not at the end. Artifact drift is the #1 recurring quality issue at scale.

**CLAUDE.md is instructions, not documentation** — dev commands, test workflows, conventions. Architecture descriptions and component inventories belong in `docs/` or `.prawduct/artifacts/`. Target: project-specific content under ~150 lines (the Critic warns above it).

**Comments and durable specs are self-contained — explain *why*, never ride meaning on an id that changes under you, and never narrate history.** Review and finding ids never ship — history's one home is commits and the change-log, so a comment recounting it (`// Critic caught Y`) is a deletion, not a rewrite. Carry the present-tense reason instead: not `// per chunk 03` but `// OpenFoodFacts rate-limits burst lookups`.

**Same decay: a count nothing reads is not worth writing.** Ask what gets decided differently if it is wrong by two; if nothing, omit it, make it relational ("the table's rows"), or cite the command that regenerates it. Numbers something *relies* on stay exact. Suite totals are the common case: the evidence store holds pass/fail per tree, so say "suite green" and cite `test-status`; never copy a total into a record or add a field for one.

**Verify.** Two layers:

- *Code:* A chunk runs the ceiling above; record the declared suite once, at the boundary run — not after committing (a commit doesn't stale session-scoped evidence). Record via `prawduct-hook test-evidence record`, or ingest an existing run — `--from-junit` (any full-suite JUnit report), `--from-counts` (only with no declared command), `--no-rerun` (restamp). A flaky failure: `--rerun-failed` retries only the failures. Non-default suites: `test_command:`/`test_commands:`/`tests_dirs:`.
- *Product:* Launch it, call it, inspect output. If infrastructure dependencies are declared, verify against real instances — mocks are not verification.

Scale to chunk significance. When you can't verify, say so (Principle 5).

**Gate waivers.** When a gate is genuinely N/A, write `.prawduct/.gates-waived` as `{"critic": "reason", "reflection": "..."}`. String reasons required. Auto-cleared at `/clear` or startup. Doc-only edits are skipped automatically.

**In-flight background work auto-defers — don't waive.** When the gate would block only because harness-tracked background work (`Workflow`/`Task`) is still producing the diff, the Stop hook defers and re-arms when it lands. An *untrackable* wait (CI, a remote queue) blocks unless the turn, still working, closes on `DO NOT CLEAR`, which defers reflection and Critic only (`session-hygiene.md`).

**Critic review.** Commit each chunk as `<type>(<scope>): … (Chunk <id>)`, or pass the review `--chunks 01,02`: a `final`/`cumulative` with neither stops to ask. Run `/prawduct:critic` (no args) — the SKILL infers mode from git + build-plan state (`prawduct-hook infer-critic-mode`). A chunk's `Critic mode:` in the plan, or an explicit mode (e.g. `/prawduct:critic cumulative`), overrides it; report override cases so inference can improve. Its fact is what completes the chunks it covers (`methodology/planning.md` "Chunk state"). A short plan owes fewer runs than one per chunk — `review-cycle.md`'s "When Review Is Required" row states which and when.

**Resolve findings.** Consolidate before reading `.critic-findings.json` where the digest says to; inline reviews consolidate themselves. **Disposition every finding in one pass while a blocker remains:** batch the fixes and land them in the order the review's close and the gate's remedy print (`gates.FIX_ORDER`; why: `review-cycle.md` § Verify-resolutions anchoring and demotion). Fix-commit-verify per finding multiplies rounds. A likely-duplicate group (`same_defect_as`, named in NEXT-ACTION) is probably one defect: handle each group once (one fix or one decision); every id still gets its own resolution or disposition. Once zero blocking remain the review is over — then fix, accept, or file; mid-plan, NEXT-ACTION says when a fix rides the next review. Accept (won't-fix, reasoned) is the default. Record it as a fact (`prawduct-hook disposition`), then `render-dispositions` into the entry — never hand-count. Re-run the gate, don't infer a round from stale output. Document disagreements with rationale.

**Reflect — now, not at session end.** Append to `.prawduct/.session-reflected`: what you expected vs. what actually happened, and the root cause or "no defect" — the two lines the gate grades — then what the chunk delivered, what the Critic caught, what surprised you. A paragraph is enough. Add a rule under `.claude/rules/learnings/` only if this cycle produced one.

**Operator verification.** Visual / live-integration chunks: enqueue in `.prawduct/operator-verification.md` and mark `Visual change: yes` — it re-checks a form the owner has seen, never a first look (`methodology/discovery.md` "See it first"). `/prawduct:pr create` blocks on pending entries when `operator_verification_required: true`.

## Session Scope Discipline

**Size a work cycle by the diff its review must cover, not by a chunk count.** Critic quality degrades across a large diff, and the constraint is the reviewer's *attention* rather than its window. The roster rule names the unit: a risk surface, or 12+ non-static judgeable files. A multi-chunk plan spans sessions: the reviews it owes accumulate, and the final/cumulative lands with the last chunk.

**Complete required governance at chunk boundaries, then signal — never *ask* whether to prepare a handoff; prepare it and say so.** At a chunk boundary, or when the user switches tasks, complete in order:

1. **Critic** (if medium+ and not run yet) on the uncommitted chunk — resolve blocking findings. 2. **Commit** (tests passing). 3. **Persist** pending decisions/plans to artifact files. 4. **Backlog** — file/close affected items via `/prawduct:backlog`. 5. **Reflection** — confirm `.prawduct/.session-reflected` has an entry for this chunk; add a synthesis only if a cross-cutting pattern emerged. 6. **Handoff notes** — read `.prawduct/.handoff-notes.md` before rewriting it, then reconcile to what the *next* session needs: where you stopped, what you'd do next, what would bite them. Never blind-append; the Stop hook flags a missing one.

**A chunk boundary ends the turn only when the plan is done, the next chunk needs the user, or the work cycle has reached what one review can cover** (§ above); otherwise carry on to the next chunk after steps 1-6. When the turn does end, close it with the closing line. Say `SAFE TO CLEAR` only when steps 1-6 above are done and nothing is outstanding, in flight included — that binding is what this file owes the line. A decision awaiting the user is not outstanding once step 6 records it. Its shape, trigger and failure modes are `methodology/session-hygiene.md`, and the session digest injects them into every session.

The `/clear` hook regenerates `.prawduct/.session-handoff.md` — never hand-edit it — from your notes (first), `prawduct-hook plan status`, reflection, Critic findings and changed files. `prawduct-hook handoff preview` shows what the next session would get.

## Investigated Changes

Two categories of action require investigation before commitment:

### Boundary Investigation (when changes cross contract surfaces)

Contract surfaces — API endpoints, DB schemas, IPC, frontend/backend type contracts, config interfaces — are where components interact; see `.prawduct/artifacts/boundary-patterns.md` for this project's documented ones.

When you modify a producer with known consumers, grep for those consumers across layers, update them, add integration tests for the crossing, and record what you checked and found — the Critic verifies the investigation occurred.

**Both directions.** The above asks *did my change break downstream consumers?* When you write or change a consumer, ask the mirror: read the producer's actual emitted signal sequence — every event, terminal marker and error path, and in what order — not just the type or shape both sides agree on. A consumer that type-checks and still awaits a signal the producer never sends, or drops a terminal/error one it does, is a Critic Goal 1 BLOCKING finding.

### Decision Research (when choices constrain future options)

A decision is "major" when it has: **lock-in** (hard to reverse — a persisted format is always lock-in, measured by reversal cost not LOC; enumerate the data's future consumer queries before designing fields), **pervasiveness** (many files), **structural impact** (shapes architecture), **external dependency** (long-term library/service reliance), or **volatility** (correctness rests on fast-moving / post-cutoff data — web-research it, don't recall; see `methodology/discovery.md` "Calibrate Rigor").

Research scales to impact: medium (pervasive pattern, non-core dep) → quick in-context research; high (lock-in, structural, core dep) → a research subagent returns a concise recommendation on patterns and library health. Presentation scales to engagement: low → decide and state briefly; medium (default) → recommend and invite feedback; high → options with trade-offs for the user to choose. Record major decisions in the most affected artifact: what, alternatives, rationale, trade-offs.

**The cheap-check gate** (Principle 24 — Retrieval Over Generation). Before any expensive or hard-to-reverse step — experiment spend, a deploy, a tuning campaign — ask: *what is the cheapest verification that could change this decision, and did I do it?* A free read or short search comes first. Tells you're generating, not retrieving: a confidence word with no citation; tuning a mechanism you haven't read; contradicting an artifact in hand; revising the same decision with no new fact (full detectors: `docs/principles.md` #24).

## Delegating Work to Subagents

**When the user asks you to work in a subagent, do it** (Principle 23). Otherwise delegation is the default when it finishes the work sooner without collision — a plan's chunks or a mid-cycle tangent — recorded as the plan's `partition:` and re-checked at each chunk close. `/prawduct:methodology delegation` holds the default and what holds however you arrange it; read it before fanning out. This section is the mechanics.

**How:** give it the chunk spec and referenced artifacts, the project directory path, the instruction "Read the build cycle via `/prawduct:methodology building`", a verification ceiling (the `Delegate verification` row or narrowest run covering its change, either way plus the whole-tree guards; never the heavy run), and who integrates. Name its model, since an unnamed one inherits yours, and set its effort. Add "then `.prawduct/.subagent-briefing.md`" only for a *shared*-worktree agent — it is gitignored, so an isolated one never sees it.

**Parallel chunks:** launch independent chunks as separate subagents. **Worktree-isolated (`isolation: "worktree"`) subagents read HEAD** — uncommitted artifacts are invisible; commit first or inline it in the prompt, say the prompt outranks any file. **Shared-worktree subagents share your git *index*** — `git rm` stages into *yours*, and `git add <paths>` does not scope a later `git commit`; use `git commit -- <paths>`. Prefer isolation for independent chunks. The canary may fire O(agents × edits) — expected.

**Who integrates:** you, or an integrator subagent holding the one integration branch, where delegate branches merge and the heavy run happens; Critic, reflection, state and the done decision stay with you. A scratch worktree is unbound; it builds, you govern.

**A delegate's "Done" on a removal or a sweep arrives with its evidence**: ask for the falsifying output in the brief (the grep for the removed symbol returning nothing, the recount against the source you named), read it when the report lands, and don't repeat the sweep.

## Working With Specs

Specs are guides, not scripture. **If the spec is wrong**, flag it, propose the fix, update the spec to match reality. **If the spec is ambiguous**, pick the most likely interpretation, implement it, note the ambiguity. **If the spec is incomplete**, surface it — reasonable choices for minor gaps, escalate significant ones.

## Test Discipline

Tests are the most important artifact you produce: contracts that define correct behavior and protect against regression.

**Tests are behavioral.** Test what the code does, not how it does it.

**Tests are independent.** No shared mutable state, no ordering dependency. A test's result depends only on what it exercises and is the same on any machine, any run: `docs/test-determinism.md` names the patterns that break it.

**Tests never weaken** (Principle 1 — a bright line). Removing a test whose every assertion another test makes at its level or a cheaper one is consolidation: the change record names that test.

**Test coverage is proportionate, and tests earn their cost.** Every product needs at least: happy path, error handling for likely failures, and edge cases for anything involving money, data, or safety. Prove each behaviour once, at the cheapest level that observes it — unit for logic, integration for a crossing, end-to-end for a core flow's wiring. A duplicate, an over-levelled test or a suite-wide fixture costs every run and covers nothing: delete, merge, move it down, or defer it to a later stage. Size each run to what the change can break; declared stages never overlap.

**A flake is work; a repeat failure is a defect.** A test that passes only on a retry is flaky: the run stays green, and the test gets a backlog item of its own (the `unfiled-flaky-tests` advisory asks until it has one), fixed through its cause, never retried away. A test that fails on every attempt is red, and fixed before the work lands.

**Multi-hop behavior needs multi-hop tests.** When tested behavior depends on a subsequent invocation (accumulators, coordinators, cursors, stateful retries), exercise at least one step beyond the immediate post-state.

**Green is evidence only about what could have made it red.** Writing each guard test, name the input that must trip it and confirm the fixture reaches that path. Three pass forever: a fixture that cannot trigger the guard, an assertion blind to ordering, a branch on a file that exists only here.

**Test strategies match the domain.** When test-specifications call for property-based tests, use the project's configured PBT library. Don't add them speculatively.

**Idiomatic tooling, honest coverage.** Use language-native incremental runners to skip re-runs when nothing changed. `bin/test-reference-verify`'s symbol-grep is a floor that can't prove execution; real coverage is a language-native tool emitting `coverage_level: executed` (`docs/project-state-keys.md` `coverage_required`).

**Every run leaves a machine-readable report, and says what it covered.** The report path belongs in the runner's default-arguments file (pytest `addopts`, a `.runsettings`, Jest `reporters`) rather than in the command someone types, so the last run is never unrecordable and one made outside the recorder is ingested instead of repeated. The schema and the per-ecosystem wiring: `docs/test-report-contract.md`.

## The Critic

The Critic reasons from signals through seven prioritized goals, from Nothing Is Broken to The Design Is Sound (definitions: `skills/critic/review-protocol.md`).

The roster rule is in `skills/critic/review-cycle.md`.

### The evidence model

Every consolidated review appends a fact to a store shared by all worktrees of the clone (`<git-common-dir>/prawduct/evidence.jsonl`), whose review facts `/prawduct:pr` carries to other clones. Facts record *trees*, so nothing expires by time or session and the gates answer by composing them — a pre-commit review vouches for the verbatim commit, and a rebase/amend opens a gap. `.critic-findings.json` is a derived view of the newest fact that no gate reads. Full model: `skills/critic/review-cycle.md`.

### Modes

Four modes: `chunk`, `final`, `cumulative`, `verify-resolutions`. What each covers — and the default when no rule fires — is `skills/critic/review-cycle.md`, not restated here. Two facts are worth having before you open it: `cumulative` feeds `/prawduct:pr create`'s gate, and only `verify-resolutions` resolves an earlier review's findings.

**The Critic takes minutes, not seconds** (per-mode targets: `review-cycle.md`). Don't poll. While it runs, edit no judgeable file: it voids the snapshotted review and the suite evidence together, though `test-status` still exits 0. Records are free: write change log, PR body, release notes while it runs, not after (Principle 27). If it fails, tell the user and follow the remedy the refusal prints, not a fresh review — never write `.critic-findings.json` yourself.

**The test gate and a review may run together.** Start `test-evidence record`, then dispatch: consolidation exempts the recorder's writes; a reviewer reads its run as `running:`, never a finding. Record first if the suite writes a judgeable file git does not ignore, or consolidation refuses; an edit the suite reads (`affects_test_outcome`) waits, or the run vouches no tree; `verify-resolutions` refuses mid-run: dispatch it after. Both reconcile at `/prawduct:pr` Steps 1-2, not in the review.

**Warnings gate nothing, and an observation is owed no disposition.** Every fix commit extends HEAD, which is how a passing review buys another round. Think before dismissing one anyway: the Critic catches blind spots the builder can't see.

## Creating Pull Requests

**Default: wait for the user to ask** — unless `project-preferences.md` sets `PR creation: automatic`.

`/prawduct:pr` handles the full lifecycle and dispatches no reviewer: the cumulative Critic is the PR boundary's one review. After merge, `/prawduct:pr` cleans up the build plan.

**Cumulative-Critic gate.** `/prawduct:pr create` blocks unless composed coverage spans merge-base → HEAD with zero unresolved blocking findings, then checks the branch and the PR description by code (`check-pr-hygiene`, `check-pr-body`); the skill owns the mechanics.

## Exception Handling

A broad catch is legitimate at system boundaries, event loops and top-level supervisors — mark it with `prawduct:allow prawduct/broad-except -- reason` in a comment on the `except`/`catch` line *itself*. The canary skips waived lines; the Critic verifies each is legitimate — "reviewed and intentional," not "exempt."

## Common Traps

**Test-last**: Tests written to pass against existing implementation document behavior, including bugs.

**Uninvestigated decisions**: a major choice made without the research above.

**Tuning a mechanism you haven't read**: read it first (Principle 24).

**Boundary blindness**: Modifying a contract surface without checking consumers (Boundary Investigation above).

**Unnecessary backwards compatibility**: Adding migration paths or fallbacks when there's no existing deployment to migrate. Backwards compatibility is a requirement to be elicited, not an assumption.

**Skipping `final` mode**: `chunk` mode covers Goals 1-3 only. The last chunk's review is `final` — or on a `cumulative-final` plan, the single `cumulative`. The stop hook WARNs otherwise. On a short plan that one boundary run is every chunk's review — `review-cycle.md`'s "When Review Is Required" row.
