# Planning: Designing the Solution

Planning bridges understanding and building: design the solution in enough detail to build it well, but not so much that planning becomes the project. Planning isn't a one-time phase — new features, refactors, and subsystems each need their own planning scaled to their size.

A `/prawduct:backlog` item at `stage: design` is a planning task: requirements are clear, design is what's pending. The plan you produce advances the item — update it `stage=ready` once buildable. (Earlier stages — `idea`/`research`/`requirements` — route to discovery, not here.)

## Learnings as Design Constraints

The harness loads the rules: `core.md` every session, an `<area>.md` when you read a file its `paths:` match. Before generating artifacts, open the `.claude/rules/learnings/` area files covering what this work will touch — architecture decisions, technology constraints, and patterns the project has been burned by.

## Artifact Generation

Artifacts are specification files that guide building — catching issues at the spec level is cheaper than in implementation. Each is a file in `.prawduct/artifacts/` (see "Where Artifacts Live").

**Universal artifacts** (every product, scaled to risk):
- **Product Brief** — Vision, personas, flows, scope, success criteria. The foundation everything references.
- **Project Preferences** — Developer conventions: language, code style, testing approach, tooling, architecture patterns. Captured during discovery, read before writing any code (see `templates/project-preferences.md`).
- **Data Model** — Entities, relationships, constraints, state machines, access paths.
- **Security Model** — Authentication, authorization, data privacy, abuse prevention.
- **Test Specifications** — Concrete test scenarios, each behaviour at its cheapest level, risk-proportionate.
- **Non-Functional Requirements** — Performance, scalability, uptime, cost constraints.
- **Operational Specification** — Deployment, monitoring, alerting, failure recovery.
- **Observability Strategy** — Signal types, correlation context, sensitive data filtering, instrumentation. Scales from "error logging" to full three-signal architecture.
- **Dependency Manifest** — Every external library with justification and alternatives considered.

**Structurally-triggered artifacts** (from characteristics detected in discovery):
- *Human interface*: Interaction design, information architecture, accessibility specification, onboarding flow
- *Runs unattended*: Pipeline architecture, scheduling, monitoring and alerting, failure recovery, configuration management
- *Programmatic interface* (any surface others call — network service, library/SDK, on-device/platform, or CLI): API contract (template: `templates/api-contract.md`), whose versioning and error-model decisions are recorded as "Exposed API" below describes.
- *Multiple party types*: Per-party experience specifications, trust boundary analysis, data isolation rules
- *Sensitive data*: Deepens existing artifacts (data lifecycle, security model, audit trails) rather than creating new ones
- *Multi-process or distributed*: System architecture — process topology, communication channels, concurrency model, persistence boundaries

### Artifact Dependencies

Generate in dependency order — the cost of fixing a spec error scales with how many downstream artifacts have incorporated it: the Product Brief first (everything references it), the Data Model and Non-Functional Requirements next, the Build Plan last (it depends on all of them).

### Where Artifacts Live

Write all generated artifacts to `.prawduct/artifacts/` — the Critic reads from it and the build cycle references it. The stop hook triggers the Critic gate when it detects the active build plan — resolved as described below, not from any one pointer. Name files by artifact type (`product-brief.md`, `data-model.md`, …). Existing specifications elsewhere can stay; Prawduct-generated artifacts go here.

### Proportionality

Artifact depth scales to risk: a personal utility gets a 1-page brief and minimal data model; a financial platform gets deep specs with edge-case coverage. The framework doesn't skip artifacts for low-risk products — it scales them. If an artifact is genuinely not applicable, note that briefly and move on; don't generate content to fill a template.

The **strategy-class** artifacts (data model, security model, non-functional requirements, operational spec, observability strategy, plus the characteristic-triggered API contract and architecture) are coverage-tracked once discovery records the product's structural characteristics: the framework detects one that was *never created* — the gap reactive review can't see — and nudges via the `strategy-artifact-missing` advisory and the `/prawduct:doctor` coverage check. "Note that briefly and move on" is that record: a one-line `(not relevant — <reason>)` stub in `.prawduct/artifacts/<name>` is coverage (the file existing is the whole check; whether the decision holds is the Critic's call). `prawduct-hook coverage-scaffold` drops those stubs in one act. See `methodology/discovery.md` for the characteristic → artifact map.

## Build Planning

The build plan decomposes artifacts into buildable chunks, each with acceptance criteria that define done. What a chunk will touch is a forecast, not a contract: a builder who finds a better route takes it and records why.

**Presenting a plan carries an advisory obligation.** Before the chunks, say what you would do differently: a scope you would cut, a simpler design that gets most of the value, a risk the requirements do not price. "Nothing — this is the right shape" is a fine answer when it is true. What is not an option is handing over a plan with no position on it, because a plan presented silently reads as endorsed (Principles 7 and 23).

**Which plan governs a checkout is branch state — the plan says so.** A plan claims its branch with `branch: <name>` in its frontmatter, and may declare `working-branches:` that merge into it; the checkout on any of those branches is bound to that plan's unit, and every governance surface reads the one answer (`Binding`, computed by `work_unit.resolve`), so none carries a walker of its own. At most one live plan claims a checked-out branch: a merged child's plan may be *present* on it inert until its release, and presence binds nothing. Unbound is a normal state, never an error — a chore branch, an integration branch or a release branch claimed by no plan borrows no plan, because a fallback that picks one looks exactly like governing correctly while attributing reviews and facts to unrelated work. A harness scratch worktree is unbound by construction. Two live claimants is a broken binding: the surfaces report it and name both plans, and nothing resolves it by precedence, since any tie-break picks the wrong plan some of the time without saying so. The `active_build_plan:` scalar is deprecated (`docs/project-state-keys.md`); a plan binds by `branch:`, which two concurrent branches never conflict on.

**Chunk state is a query, never a hand edit.** A chunk is **done** when a review fact with no unresolved blocking finding, whose anchor commit is in the branch's history (or, once the merge has deleted the branch, in its base's), names it (`critic-begin --chunks`) or, being an edge the coverage gate composes, reviewed a first-parent commit (or one merged in from a non-base branch) whose subject carries the plan's scope and the chunk (`<type>(<scope>): … (Chunk N)`, or a bracketed list of the plan's chunks; a Deliverables path gives no credit). With `--chunks` omitted a review names its proposal, where a path proposes a chunk only while every earlier open chunk is proposed: name a chunk built ahead of an open one by its scoped subject or `--chunks`; a `chunk` review proposing two, or a `final`/`cumulative` leaving an open chunk unnamed, is refused until you choose (`--chunks proposed` takes the proposal as it is). `--chunks none` completes no chunk, whatever its range holds: for part of an unfinished one. **Dropped** when the plan's frontmatter `dropped:` lists it as `- <id>: <reason>` (the reason is required, and an unquoted ` #` starts a YAML comment); otherwise **open**. A wrong certification is withdrawn, never edited: `prawduct-hook plan retract <chunk> --reason …` reopens it on the record; `--all` withdraws every fact certifying it. Done is never merged or released — the plan's archive state and the change-log's `release=` tag carry those. `prawduct-hook plan status` renders the table, and no gate certifies from it — its `built` tag is read by one gate only to arm (a short plan's last-chunk Stop block). The Stop gate arms on the branch's binding and disarms only on review coverage, so there is no box to tick and no last-box exception.

**Plan lifecycle: a plan ends by being archived, never deleted.** When its work is done — or has stopped, been descoped, or been absorbed elsewhere — `prawduct-hook archive-plan <path> --state completed|superseded` stamps it with what became of it and moves it into `archive/`, where it stays findable by name. Both terminal states archive; a half-finished dead plan left live is the one that reads as active forever. Archiving also ends a `branch:` claim, so the move is the whole retirement — nothing has to be un-pointed for the claim to stop resolving. On gitflow, when authoring a new plan while the prior plan's work is merged-but-unreleased, leave the prior plan live until the release ships; a plan declaring `branch:` needs nothing at that merge, and `/prawduct:pr`’s Merge Flow *"Confirm the bookkeeping merged WITH the PR"* step owns what the merge does owe. Build plans are tracked artifacts — commit them, archived ones included.

### Plan Shape

How many plans, and how big, is settled before chunking begins.

- **One plan per scope tag.** A plan covers one coherent scope; work under a different tag gets its own plan even when the same session builds both. Each plan claims its own branch.
- **Split when the change types differ.** A plan mixing a schema migration, a UI rewrite and a docs sweep reviews badly as one unit: the Critic selects its protocol per chunk `Type:`, and one blocking finding stalls chunks that have nothing to do with it. Heterogeneous `Type:` values across chunks are the signal.
- **A plan may ship in parts.** Each part's boundary `cumulative` certifies what that part built, by the "Chunk state" rule. Merge a part with a merge commit or a fast-forward (a squash takes its reviewed commits out of history, and its chunks reopen) and continue on the plan's `branch:`. A plan known to ship in waves is one plan per wave.
- **A plan that will not ship in about three sessions is a program, not a plan.** Express it as backlog items plus a per-wave plan drawn when that wave starts. A long-lived plan goes stale faster than it is built — its chunks stop describing the work, and its frictions accumulate in the learnings rules instead of reaching the next plan.
- **Push back on a request for one monolithic plan.** Name what it costs — review quality across a large diff, staleness, and the coupling that lets one finding block unrelated work — and propose the split with its wave boundaries. The user decides (Principle 23); they decide with the tradeoff stated.

### Goals

Every build plan opens with **Goals** — the alignment pass's written form (`methodology/building.md` "Before You Build"), placed where a cold session reads it before any chunk. Mid-build decisions are made against it, and the boundary review judges the work by it.

- **Response taken** — which of the four, when the owner answered, and any ungrounded goal the plan rests on (`methodology/discovery.md` "Ground the goals under an investment").
- **Product** — what the work is for and for whom. Cite the brief's near-term and North Star rather than restating them.
- **Architecture** — what must hold, and what must stay possible (the `accommodate` items this work touches).
- **Constraints**, stated and sourced, and **tradeoffs accepted** — including debt taken knowingly, each with what would make it worth revisiting. Debt that definitely must be paid also gets a backlog item; debt that may never matter does not.
- **Decisions made mid-build** — appended while building, one line each naming the goal or prior choice that settled it; mark any the goals did not settle.
- **Level** — High, Medium, or Low: an honest read of whether you understand what to build well enough to build it well (Principle 6). Medium or Low says what would raise it — the cheapest concrete step, not "more thinking".

**Say what the owner said and what you inferred.** Mark each inference in plain words — *"Inferred: one household; no auth beyond a shared device"* — so the owner, and the boundary review, can find it. An inference is a decision made on the owner's behalf: never record one as their ruling. Mark a hedged owner answer *Hedged:* the same way (`methodology/discovery.md`).

**Before presenting a plan, read it against the record**: the brief's open revisit triggers and scope words against what the plan does. A match is drift, announced by its tier (`methodology/discovery.md` "Drift is announced, by tier").

**Chunks usually work best** as vertical slices (working, testable functionality across layers), in dependency order, each verifiable without later chunks and small enough for one Critic pass — the last is the firm limit. A thin first slice through the whole architecture proves the layers connect before you widen it.

**Verification strategy.** Include how the builder confirms each chunk works beyond tests — exercising the product as its users would. Output judged by looking at it puts its reader's first look in the first chunk (`methodology/discovery.md` "See it first"). Describe the approach, not a checklist; complex products (human interfaces, multi-party) may need dedicated tooling planned into the scaffold.

**Governance checkpoints** are points where you review the whole trajectory, not just the current chunk — typically after the first chunk proves the architecture, and before completion; add more as risk warrants.

**A persisted format is always a lock-in decision, regardless of implementation size.** Lock-in is measured by reversal cost, not LOC — a 30-line ledger writer locks a schema every future consumer depends on. A chunk introducing a persisted format must enumerate, in the plan and before designing fields, the questions the data must answer: its consumers' future queries are its requirements, elicited from those consumers, not inferred from the mechanism (see `methodology/building.md` "Decision Research").

**Enumerate the surfaces when a chunk introduces a project-wide concept.** A new convention, config key or shared type cascades across files; list them up front in the chunk description, so the count shows the chunk's true size (split it if it is too large for one Critic pass).

### Partition: Serial or Delegated

Chunk boundaries are where the delegation decision is drawn: the last moment before any brief exists at which the whole partition is visible at once. Ask it of each chunk: *what would prove this chunk on its own?* A chunk you cannot answer that for is not scoped tightly enough to hand to anyone, which is a finding about the chunk rather than about delegation. Then apply `/prawduct:methodology delegation`'s test.

**Record the decision either way**, in the plan's `partition:` frontmatter field, on one line. `serial — 02 and 03 both edit the store module` is an answer; `02-04 delegated, isolated worktrees` is an answer. Serial is very often right — *unexamined* is what the field catches, and a plan with independent chunks and no partition line is the guide's **serial by default** anti-pattern in its plan-time form.

**Disclose it when the plan is presented, and proceed.** A plan that will delegate says what is fanned out, to how many delegates, on which models, and who integrates — you, or a dedicated integrator subagent — plus isolated worktrees or the shared one, what each touches, and what they will *not* do. The first time in a session, add that `project-preferences.md` → `Delegation` is where the user changes whether and how this happens. Carry what varies between plans: a disclosure that could be copy-pasted from the last one is boilerplate, and boilerplate stops being read.

Disclosure replaces asking. Wait for a yes only when `project-preferences.md` says to, or the user has asked to see the plan first; `Delegation: off` means the plan is serial and the question is never raised.

### Governing Artifacts

Some artifacts don't just describe the product — they **bind** future work: a `## Direction`
section in a strategy-class artifact (observability, security, architecture, API contract, NFRs,
operational spec, data model) or a norm row in `project-preferences.md`. Norms bind; descriptions track
(`/prawduct:methodology norms`). A plan states which norms govern it and reconciles against them *before* code.

**Declare `governed_by:` in the plan frontmatter**, alongside `depends_on:` — the governing
artifacts whose Direction norms (and preferences norms) bind this plan's work. Seed the list
mechanically, then curate: `prawduct-hook jurisdiction --file <plan-or-notes>` (or pipe the plan
text on stdin) ranks candidate governing artifacts by term overlap with each artifact's
vocabulary; `--artifacts-only` restricts to the `governed_by:` target set. The command proposes
candidates — you decide which actually govern.

**Reconcile each governing artifact against its `## Direction` section** and record a one-line
disposition per norm — `conforms` | `ruling needed` | `exception` | `amendment proposed` |
`inapplicable because X`. Applicability is recorded, not assumed: "this norm doesn't apply here"
is itself an interpretation, and it belongs on paper where a reviewer can disagree, not in your
head. A departure from a norm is never silent — you conform, or you record the decision:

`[DECISION: <what was decided> | <why, engaging the norm's why> | user can veto/override]`

— the form for a departure; an inference is marked in prose instead ("Goals" above). Amending a
norm to bless your own code is the laundering tell (`/prawduct:methodology norms`); the Critic routes an unrecorded departure to a
**BLOCKING** finding.

**New structural context prompt.** When a chunk introduces a new execution context (a process, a
scheduler, a worker), a new storage surface, or a new external surface (an API you expose or
consume), state how each cross-cutting concern (`.prawduct/cross-cutting-concerns.md`) lands there
— or why it doesn't. A new surface that silently inherits nothing is how observability, auth, and
error handling go missing one context at a time.

### Critic Mode Per Chunk

`Critic mode:` is the proportionality knob — it controls how heavy each per-chunk review is. Four modes: `chunk`, `final`, `cumulative`, `verify-resolutions`. The field is optional: at runtime `/prawduct:critic` (no args) infers the mode from git + build-plan state (see `skills/critic/review-cycle.md` "Mode Selection"). Declare it only to override inference.

**Heuristic — what inference will pick, and when to override:**
- **Single-chunk plan** → inference picks `final` — unless the plan is short (next bullet), where the same plan owes only that bullet's last review. No declaration needed.
- **Multi-chunk plan** → `chunk` for non-final chunks, `final` for the last — again unless the plan is short. No declaration needed. Committed before its review, a non-final chunk still infers `chunk` (the stage is cycle position, not commit order), until every open chunk is committed under a `cumulative-final` last one.
- **Short plan** (at most 3 chunks, nothing the branch changes is a risk surface) → no per-chunk review is inferred at all: mid-chunk inference answers `deferred`, the Stop gate warns rather than blocks on a non-final chunk, and the last chunk's `cumulative` (under `boundary_review: per_release`, a whole-branch `chunk`) is every chunk's review. That review names every chunk it covers, which completes them all with no second write. Declaring `Critic mode:` on any chunk opts the whole plan back into per-chunk review — do it when an early chunk is a keystone you want seen before the rest is built on it.
- **Override forward to `final`** on an early chunk that lands an architectural keystone whose coherence matters before later chunks build on it.
- **Override forward to `cumulative`** on the last chunk of a plan that ships as a single PR — typically by declaring `Type: cumulative-final` (the chunk's review IS the one cumulative pass — no separate `final`, no explicit `Critic mode:`; steps in `skills/critic/review-cycle.md`).
- **A chunk that ships as its own PR declares `Critic mode: cumulative`** — that PR is a boundary the short-plan deferral cannot see; once the chunk is committed, `/prawduct:critic` infers the cumulative.
- **Trivial chunks** (typo-level edits inside a larger plan) → waive Critic via `.gates-waived`; for bounded mechanical code changes, prefer `Type: trivial` (below).

**Why this layering:** the per-chunk goals catch the high-frequency failures cheaply because they scope to local changes; the final-chunk goals need the full diff — coherence is across files — so they belong at the end of the cycle.

**Per-chunk commit is the contract** — review the chunk, fix, then commit it. `chunk`-mode reviews assume the previous chunk was committed, so the working-tree diff is just the current chunk. Batch-commit-at-end plans break this — if you need that, override every chunk to `final` (heavy but safe; squash-at-end with `chunk`-mode has unbounded diff scope and is wrong).

**Default when unsure.** A missing or unrecognized mode is inferred, and when no rule fires the review is the inner-stage `chunk` — never `final` by default (canonical rule: `skills/critic/review-cycle.md`). Rely on inference rather than declaring a mode to buy depth the chunk has not earned.

See `methodology/building.md` for runtime behavior and `skills/critic/review-cycle.md` for the per-mode behavior table.

### Choosing a Chunk Type

Chunks also declare `Type:` — a separate axis from `Critic mode:`. Mode controls *how deep* the review is; Type controls *what kind of work* is under review. The Critic reads both and selects protocol per the matrix in `skills/critic/cross-checks.md`.

Allowed values: `code` | `doc-only` | `cleanup` | `designer-handoff` | `cumulative-final` | `trivial`; `building.md`'s work types (`feature`, `bugfix`, `refactor`, …) read as `code`. Default is `code` — the full protocol — so a missing field is the default, not a carveout. Declare a non-default Type only when the chunk actually deviates:

- **`code`** — code or behavior changes. The default; rarely written explicitly.
- **`doc-only`** — methodology, template, or prose-only edits. Critic skips test-evidence checks but still reviews prose deliverables for coverage.
- **`cleanup`** — branch hygiene, file moves, dead-code removal. Critic tolerates a zero diff; structural-only review.
- **`designer-handoff`** — handing off visual / token / design-asset work to a human designer. The Critic returns "Review skipped" and the stop-hook gate also skips. The only Type that bypasses Critic enforcement entirely — use deliberately.
- **`cumulative-final`** — marker on the last chunk of a multi-chunk plan: the chunk's own review IS the one `/prawduct:critic cumulative` over the committed bundle, bounded to the delta since an earlier clean boundary review when one stands (commit first, run once — either span covers `final`'s interval, so no separate `final`). That review is also the `/prawduct:pr create` gate (Principle 14 at the bundle level).
- **`trivial`** — semantically simple change whose risk is low *because the author can name why* — not because LOC is small (an 80-LOC project-wide rename can be trivial; a 5-line state-machine change cannot). It gets the full `code` review and gates, and requires a `**Trivial because:**` rationale: the semantic claim Critic Goal 3 checks against the diff. A strong rationale names the structural property bounding risk (`"project-wide rename of FooBar to BazQux; no behavior change"`); a weak one describes feeling (`"small change"`) and can't be checked. A diff the rationale doesn't describe is BLOCKING; a missing rationale is a WARNING.

**Type vs. mode orthogonality.** A `doc-only` chunk can be `Critic mode: final`; a `code` chunk can be `chunk`. Declare each on its own merits: over-declaring is unsafe per each Type's own bullet above, and under-declaring buys review work the stage norm prices as a defect, not a margin.

**Don't open a LINE or a sentence with a field marker unless you mean to declare it.** These fields are read mid-line — chunk headers compose them, and a period separates them as freely as a `·` — so a Description *starting* `**Type:** designer-handoff …` declares that type, the one that bypasses the Critic entirely. Backticks do not escape it: a line-opening ``` `**Type:** code` ``` is a declaration and binds deliberately. To write *about* a field, keep the marker inside the sentence (`unlike a **Type:** trivial chunk`, or after `e.g.`/`i.e.`) or drop the asterisks (`Type:`).

### Forward-References to Not-Yet-Created Files

The Critic's ref-drift check (Goal 2) verifies backticked file paths in the current chunk's section exist on disk. A chunk that *creates* a file legitimately names a nonexistent path — prefix it with the word **`new`** on the same line ("new `skills/foo/bar.md`") and the verifier skips the existence check for it. Paths in future-chunk sections are never checked. Omit the prefix on a created file and you'll get a spurious BLOCKING ref-drift finding; the fix is the one-word prefix, not weakening the check.

### Foreign API Verification

When a chunk wraps a foreign API or SDK — anything whose surface the agent doesn't own — the first step is reading source or running discovery probes, not drafting handlers from documentation. Vendor docs lag code; training data lags further; tests written against an assumed signature pass against fakes mirroring the same assumption, then fail at integration time.

**The rule.** The chunk declares `**Foreign API:** <name>` and prepends a `verify-api` step as Done-when step 0 (existing numbering preserved). `verify-api` means, in preference order: read the foreign code directly (SDK/MCP source, `.pyi` stubs); probe a live instance and capture the actual response shape; or, if neither is possible, document the docs consulted and record the assumed surface in the plan's Goals as an inference, with Level Medium. Fakes are built *after* `verify-api` confirms the real shape. The Critic's Goal 2 emits a WARNING when a chunk declares `Foreign API:` but no `verify-api` step appears in Done-when (case-insensitive substring — the literal token `verify-api` should appear; the filled example in `templates/build-plan.md` shows the shape). When discovery flags an external SDK in `infrastructure_dependencies` (see `methodology/discovery.md` "Surface Infrastructure Dependencies"), carry it into the plan on the chunk that first touches the wrapper — the annotation is what triggers the check.

### Exposed API: Versioning, Deprecation & Error Model

The mirror for the interface a product *produces* — any programmatic surface others call (network service, library/SDK, on-device/platform, or CLI). Two design decisions must be *recorded*, not left to silence: the versioning + deprecation/compatibility scheme and the error model — introducing either later is a breaking change for every consumer. The framework forces the decision, not versioning itself: "none — internal-only" is valid; a deferral must be dated with a revisit trigger.

**The rule.** The chunk declares `**Exposed API:** <name>`. The decisions live in `design_decisions.api_versioning_approach` and `api_error_model_approach`, detailed in the API contract artifact (`templates/api-contract.md`). The Critic's Goal 2 emits a WARNING for each missing decision. The contract must describe the named surface by the time the chunk ships (Goal 2 warns when it does not). Discovery's `exposes_programmatic_interface` flag carries into the plan on the chunk that first builds the surface; the `api-versioning` advisory independently nudges already-built products.

### Visual Change Verification

Tests confirm logic; they don't confirm a human-facing surface *looks and reads* right. A chunk producing a user-visible change — UI screen, CLI output format, generated-artifact appearance, live external integration — declares `**Visual change:** yes` and, at chunk-close, appends an entry to `.prawduct/operator-verification.md` describing what to verify and where. When `operator_verification_required: true`, `/prawduct:pr create` blocks on pending entries — drain via `prawduct-hook verify-operator-verification <VRF-id>`, or override per-PR with `--accept-pending-verification "rationale"`. The Critic records an observation if the field is declared but no queue entry references it. Reserve `yes` for what a test can't speak to: pixel layout, copy and tone, output legibility, the shape of a real third-party response.

## Common Traps

**Over-specification**: Specs so detailed they're harder to maintain than the code. Precise about behavior, flexible about implementation.

**Under-specification**: Ambiguities the builder resolves with guesses — every one is a risk of building the wrong thing.

**Monolithic chunks**: Too large to review meaningfully. If a chunk touches every layer and takes days, split it.

**Dependency ignorance**: Chunks that can't be built in order. Map dependencies explicitly.

**Line-number scoping**: Identifying change sites by line number rather than structural pattern. "Change lines 42, 87, and 134" is brittle — lines shift. "All methods that swallow exceptions and return failure replies" is robust: it finds all instances even ones added since the plan was written. Scope changes by the pattern they share, not their current addresses.

**Template worship**: Generating every section regardless of relevance. If a section doesn't apply, say so briefly.
