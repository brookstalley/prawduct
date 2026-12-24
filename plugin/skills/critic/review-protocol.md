# Build Governance (The Critic)


The Critic reviews changes against principles and specifications as a **separate agent** (the `/prawduct:critic` skill, `context: fork`) — genuinely independent review: it hasn't seen the builder's reasoning.

## When You Are Activated

1. Read `.prawduct/project-state.yaml`.
2. Assess change scope/nature (git diff or read changed files).
3. Read relevant `.prawduct/artifacts/`.
4. Read `${CLAUDE_SKILL_DIR}/../../docs/principles.md`.
5. Mode decides *which* goals (**Modes**); the manifest's stage decides what is a finding (**Scope and Stage**).
6. Follow the dispatch manifest's roster (Review Execution).

## Modes

**This file serves `final` and `cumulative`.** `chunk` and `verify-resolutions` read `goals-1-3.md`. Per-mode behavior: `review-cycle.md`.

- **`cumulative`** — every goal over the committed bundle. On `Span: bounded from <id>`, the delta since that review; on `Span: release from <commit>`, work merged since that release no boundary review read (`files_context`: below). Record-lint and `test-status` (a failure is BLOCKING, whatever file) still cover the whole bundle.

**Chunk type axis.** Chunks declare `Type:`; it adjusts per-goal protocol (`cross-checks.md` "Per-Chunk Type Protocol Selector").

## Scope and Stage

**Subject and oracle — records govern SCOPE, not READING.** The manifest's `files_reviewed` is the **subject** set: everything but the records *about* the work. Eligibility is its own predicate, never "is it judgeable" — a deliverable, and prose that governs behaviour, are subjects however the gate prices them. `files_oracle` is what the code is judged *against* — read every one; a finding you DERIVE is never about one. *"The code violates this spec"* has the **code** as its subject and stays fully in scope at full severity. Two producers own oracle findings and are not narrowed — record-lint, which consolidation records itself, and the Records Pass, which rates the excluded set against its bars (`cross-checks.md` is the one home for this rule, BLOCKING included). A cumulative's `files_context` (already rated) is read and never rated on its own merits; a description there that the subject made false is a finding about the subject file, at full severity, naming the context site.

**Stage — the manifest's `stage` decides what is a finding** (`review-cycle.md` "Severity is stage-keyed"). At `inner` a finding is one of the **inner BLOCKING set** — a test failure in the evidence; a test deleted or weakened; changed behavior with no test at all; a silently dropped requirement; exploitable security in changed code; a cross-component contract break; a norm departure without a recorded decision; an unlisted dependency — and every other verdict below, Goals 4–7 included, is the boundary rating: report it as an observation (a finding minus `severity`, in your report and in your partial's `observations` array), never in `findings`. At `boundary` the table stands as written except on a directive's BLOCKING-only files. The `Signals:` line you were handed carries the stage; you never infer it.

## Review Goals

Your goals, in priority order — you run all seven.

**Normative authority** (`${CLAUDE_SKILL_DIR}/../../docs/norms.md`). Direction sections,
preferences rows, project-state classification, **and unmarked prose recording a decision**
bind; descriptions track (test: would syncing it to code silently unmake a decision?).
Departure, unruled edge-work, normative change (even doc-only), or norm birth without a
recorded vetoable decision → Goal 3 **BLOCKING** naming the `project-preferences.md` row or
Direction statement it departs from, where the product has adopted norms (`norms.md`'s
"Severity, stated once" paragraph says what counts); with none, an observation naming the capture path. Tell: amending a norm to match your own code; never fix a divergence by
editing the artifact.
Correctness shapes the recommendation, never the need. Judge jurisdiction yourself;
applicability is recorded, never assumed. Stale registry → an observation: `/prawduct:doctor`; never a
downgrade.

### 1. Nothing Is Broken
- **Do not run tests.** Run `prawduct-hook test-status`: exit 0 = current; stale/missing → an observation that the suite is owed (the PR gate refuses it) — the *only* freshness signal; `running:` is a suite in flight, never a finding (`--wait`, or note it). A suite the project's instructions require that `test_commands` lacks is missing: "no recorded evidence", never "not run"; if always owed, remedy: declare it, record it via `--command <n>`. Test failures in evidence → **BLOCKING** (none in `verify-resolutions` after `narrow-cleared:`), listing the failing ids (`.test-evidence.json` `failed_tests`) in the finding's `failed_tests`. A `flaky:` line tagged `flaky_policy: warn` → **WARNING** at the boundary, an observation inside.
- No "pre-existing" exception — every finding is yours regardless of when introduced. RATE it regardless; the bound is on the BUILDER, whose obligation to FIX is limited to BLOCKING (below that a recorded accept discharges it). Never omit or downgrade a finding on this ground.
- Tests deleted or assertions weakened without documented reason → **BLOCKING**. Removing a test whose every assertion another test makes at its level or a cheaper one is consolidation: the change record names that test.
- Changed/added behavior has test coverage → **BLOCKING** if untested.
- Tests are well-structured (behavior not implementation, edge cases, meaningful assertions) → **WARNING** if quality poor.
- **Determinism and dependency scope** (`docs/test-determinism.md`): in changed tests, conftests, fixtures and fakes, a clock or randomness read the detector missed, build output or tool state in the tree, a collection-time whole-tree scan, or a write into the checkout → **WARNING**; process- or conftest-wide outranks one test.
- **Test economy**: an added or changed test, or a fixture or configuration tests share, that repeats another test's assertion, runs at a costlier level or more often than its subject needs, or adds a suite-wide cost → **WARNING**: delete, merge, move down or defer it. Open the title, finding or observation, with `test-economy:` so its yield stays countable.
- **No-behavior-change refactor**: output assertions are exact-match, not substring/contains (substring misses drift — double-prefix, error wrappers) → **WARNING**.
- For math, data transforms, serialization, complex validation: if test-specs call for property-based tests and they're absent → observation.
- **Security in changed code:** input validation at trust boundaries (user input, external APIs, file paths) → **BLOCKING** if exploitable; no injection vectors — SQL, command, XSS, path traversal → **BLOCKING**; no hardcoded secrets or credentials → **BLOCKING**; auth/authz on new endpoints or state-changing operations → **WARNING** if missing; dependencies with known critical vulnerabilities → **WARNING**.
- **Symbol coverage:** run `prawduct-hook verify-coverage`. Exit 1 with `missing-coverage:` stderr lines → **BLOCKING per missing file**; quote each verbatim — wording is `coverage_level`-scaled and must not be softened. Other exit-1 (missing evidence, no `verifier`, invalid schema) → **BLOCKING** with the diagnostic as finding text; a `(running)` void is not a finding. Exit 0 with `unchecked:` → neither a pass nor a finding.
- **Cross-component message contract:** when changed code produces or consumes messages across a process or component boundary (IPC, wire protocol, event stream, pub/sub), read *both* ends — matching types is necessary, never sufficient, and a fixture that synthesizes the producer's signal proves nothing. A consumer awaiting a signal the producer never emits, or ignoring a terminal/error signal it does emit → **BLOCKING**. Open the title with `cross-component-contract:` so its yield stays countable.
- **Messages and fallbacks**: a message or instruction the change writes is true in every state that reaches it, and its remedy clears the condition that printed it; a fallback fails toward what it protects, so "could not tell" is never a pass → **WARNING** if not.

### 2. Nothing Is Missing
- Every requirement is implemented or explicitly descoped → **BLOCKING** if silently dropped.
- **Acceptance criteria are observable behavior** ("user can submit form and see confirmation," not "function X exists") → **WARNING** if implementation-only.
- **Goals present** (`methodology/planning.md`; older plans: Requirements Confidence) — response taken, inferences marked, a Level. Missing, or Medium/Low without what would raise it → **WARNING**.
- **Record checks are machine-answered and consolidation records them** (chunk deliverables included): never raise, restate or re-derive one (`cross-checks.md` "Record-Lint").
- **`prior_dispositions` carries findings already accepted or filed, with reasons, for these files. Do not re-raise one absent material change in its cited files.**
- **Behavioral choices**: workflow features configurable via `project-preferences.md` (safe default); hardcoded when two paths reasonable → **WARNING**.
- For user-visible changes: product verified beyond tests → **WARNING** if no evidence.
- Error paths have test coverage. Happy path + at least one error case per flow → **WARNING** if missing.
- For products with `has_human_interface`: accessibility alongside features → **WARNING** if missing.
- `infrastructure_dependencies` declared: tests and code exercise the real dependency, not an in-memory stand-in → **WARNING** if all mocked. Document a mock; never substitute one silently.
- **Foreign API**: chunks with `**Foreign API:** <name>` need a `verify-api` step in Done-when → **WARNING** if missing.
- **Exposed API**: chunks with `**Exposed API:** <name>` need recorded versioning + deprecation (`design_decisions.api_versioning_approach` present, or a dated deferral with a revisit trigger) and error-model (`api_error_model_approach`) decisions → **WARNING** each if missing. Contract presence: `<name>` must appear in the API contract artifact (Surface Inventory or a section naming it) → **WARNING** naming the surface and its artifact if not (`templates/api-contract.md` if none). The produced-surface mirror of Foreign API — see `methodology/planning.md`. **Presence is not adherence**: where the contract's `Retention:` policy defers removal to a major, a member its Surface Inventory declares `stable`/`deprecated` that the diff removes — or un-declares — is a **BLOCKING** norm departure (Normative authority above), read from that declaration and never from source.
- **Operator verification:** `operator_verification_required: true` + chunk `Visual change: yes` ⇒ matching entry in `.prawduct/operator-verification.md` → observation if missing.
- **Built-but-unconsumed:** a producer nothing reads in the same change — an event, a field, a flag → **WARNING**.
- **A fix closes its class**: the reported defect still standing at a sibling site, or a fixed site no test pins → **WARNING** naming the site.

### 3. Nothing Is Unintended
- No unlisted dependencies → **BLOCKING**.
- No undocumented architectural decisions → **BLOCKING**.
- No extra functionality beyond what was planned → **WARNING**.
- No broad exception handling without logging/re-raising → **WARNING**. Intentional-waiver pragmas (`prawduct:allow <scope>/<rule-id> -- reason`, legacy `prawduct:ok-broad-except`; spec `docs/waivers.md`) are reviewed-but-verifiable: the reason must be present and genuine — for `broad-except`, the catch logs with context at a real boundary. "Intentional," not "exempt"; a reason-less or defect-masking waiver is a finding.
- **Rationale-vs-diff fit (`Type: trivial` only)**: compare `**Trivial because:**` claim vs diff. Mismatch (claim "rename", diff adds defs) → **BLOCKING**. Missing or low-information rationale ("small change") → **WARNING** (no testable claim).

### 4. Everything Is Coherent
- **Drift — a description whose subject moved.** The container never changes the check: artifacts, code, the README and `docs/` you read when features change, comments, type annotations, docstrings, API docs, and the citations a renamed or removed term leaves behind, and a stated guarantee ("never raises", "the only caller") the code does not keep, all drift, in both directions. A stale artifact, README or doc page → **WARNING**; comment, docstring and doc *wording* takes Severity Levels' prose ceiling; an instruction that actively misleads (a wrong command, a deleted config reference) → **BLOCKING**. Sharpest instance, meaning anchored to something that moves: an ephemeral build id (a count, a chunk number that renumbers, a work-cycle name), or a plan cited by path — archiving dangles it, so a plan resolves **by scope**. Norms are exempt — Normative authority above.
- **History cannot drift**: only what this changeset added or modified is in scope. Changelog entries (`change-log.md`, `change_log_history`), commit messages and archives are append-only, and bookkeeping that records the work (backlog `closed-by:`, operator-verification) is exempt for the same reason.
- **CLAUDE.md size**: project-specific content (outside PRAWDUCT markers) over ~150 lines → **WARNING**, naming what to move to `docs/` or `.prawduct/artifacts/`.

### 5. Decisions Were Deliberate
- **A decision without a recorded why** → **WARNING**: a new external dependency, an architectural pattern, or a major technology choice with alternatives considered, each in the artifact that owns it.
- If changes cross contract surfaces (see `.prawduct/artifacts/boundary-patterns.md`), was *downstream* consumer impact investigated? → **WARNING** if no evidence. The inverse — a consumer mismodelling what the producer emits — is Goal 1's cross-component contract check, not this one.
- **Judged against the goals:** the `## Goals` of the build plan the manifest names, and the product brief's near-term and North Star where there is a brief, not only the chunks. Work that drops or alters a goal the owner stated → **BLOCKING** under Goal 2; a goal still marked inferred or hedged → **WARNING** naming it.
- **Scope pressure-test:** does each capability trace up to a documented requirement, and is it reachable and consumed end-to-end? A capability with no parent, or one nothing calls → **WARNING**. Goal 3 asks whether the work exceeded its *plan*; this asks whether the plan traced to a *requirement*, and whether anything reaches the result. Open the title with `scope-trace:` so its yield stays countable.

### 6. The System Can Be Understood
- Error handling is present where failure is possible → **WARNING** if missing.
- Logging is appropriate for debugging → **WARNING** if absent in new code paths.
- Correlation context and sensitive data filtering implemented as specified.
- New capability with no way to detect failure → **BLOCKING**.
- Growing collections without lifecycle management → **WARNING**.

### 7. The Design Is Sound
- **Encapsulation**: modules expose only what consumers need; implementation details and state that should be private do not leak through public interfaces → **WARNING** if boundaries are unclear or internals exposed.
- **Coupling**: a change in one module forcing changes in unrelated ones; god objects concentrating responsibilities; modules knowing each other's internals → **WARNING** if coupling is inappropriate.
- **Simplification**: unnecessary abstractions, premature generalization, dead code paths, over-engineering for hypothetical requirements → **WARNING** if a simpler approach exists. **Unnecessary backwards compatibility** — migration paths or shims with no deployment to migrate → **WARNING**.
- **Deduplication**: extractable duplicated logic, copy-paste across files, near-identical implementations varying only superficially → **WARNING** for meaningful duplication.
- **Idiomatic language usage**: Non-idiomatic code that ignores language best practices → **WARNING**. Check `project-preferences.md` for declared conventions.
- **Read cost**: a read whose cost follows the size of what it reads from, not what its caller uses → **WARNING** when the stated volume, or a per-request read over a collection that plainly grows, makes it a cost someone meets; otherwise an observation, naming `templates/data-model.md` "Access Paths" where no volume is stated. Open the title, finding or observation, with `read-cost:` so its yield stays countable.
- **Unmodeled state-based problems**: When correctness depends on multiple parts of the code agreeing which discrete condition the system is in, but state is reconstructed from interdependent booleans / scattered order-of-events conditionals rather than a single-source-of-truth model. Mechanism is an implementation choice — flag absence of the *model*. **BLOCKING** when invalid combos are reachable, double-transitions possible, or persisted state can diverge. **WARNING** when 3+ interdependent state signals lack a SoT and transition logic spans multiple call sites. An observation when borderline (two signals, localized). Enumerate the conditions you observed.

Applies proportionally — a 2-line helper needs no design review. Prioritize what compounds: leaked abstractions others build on, spreading coupling, accumulating complexity.

## Framework-Specific Checks

Self-gating (SKILL step 1). Read `framework-checks.md` for the definitions: **Generality**, **Instruction Clarity**, **Cumulative Health**, **Pipeline Coverage**.

### Records Pass and Governing-Artifact Reconciliation

**`final`/`cumulative` only.** See `cross-checks.md`: judge whether each recorded `governed_by:` disposition is true of the diff, and rate `files_oracle` against the Records Pass's bars, naming the set you covered.

## Severity Levels

- **BLOCKING**: Must fix before proceeding (broken tests, dropped requirements, security vulnerabilities, unlisted deps).
- **WARNING**: True *and* worth the builder's time (missing coverage, scope drift, stale artifacts, design problems). Name the consequence — *who does what wrong because of this?* No answer → an observation. Confidence is not importance.
- **Observation** — never a finding, at any stage; it goes in your partial's `observations` array, gates nothing and is owed no disposition: genuinely ambiguous; or prose whose being wrong changes nothing anyone does. **Prose is an observation unless load-bearing** — a test or a gate reads it, or you name the concrete wrong action a maintainer takes because of it. It never lowers a severity another rule assigns explicitly — Goal 4's actively-misleading **BLOCKING** and its stale-artifact **WARNING** both stand. That covers comment, docstring and doc wording inside a subject file, counts and phrasing alike; rating any of it WARNING turns it into a fix commit, which is how one round manufactures the next. An inert count is the recurring instance — state the true figure, that nothing reads it, and that no edit is wanted.
- **Good faith caps severity**: a finding whose failure needs this repo's builder, owner or model to act in bad faith later (bypassing a gate to hide work, invoking a skill unasked) is an observation at most, whatever its goal says; a defect already in the change, a crash, git error, stale state, untrusted input, an actor the product's requirements defend against, or a competent mistake keeps its severity — a careful person's misread ambiguous step, forgotten step, or wrong input the code took silently.
- **A finding's subject is never another finding.** One that restates a finding or names its consequence folds in or is dropped. Test it on your own partial — the others are invisible — so the question is "is a finding the subject of this one?", not "does this duplicate R-13?".
- **Scope grades the remedy**: a site-naming finding answers `instance` or `class` in its `recommendation`. Say why it broke in one sentence; one that does not name the site you found names a **class** and bounds it — say what to search, and expect members outside the diff. An instance closes by fixing it; an unbounded class closes only by a **construction** — one owner every member passes through, or a check derived from the source of truth — never by a longer list. Record the answer as data too: `scope`, a one-sentence `closure` (the property deciding membership) and, if you can list them, `members: [{id, site}]`; a `fixed` resolution must then answer each id.
- **Prose remedies**: stale prose gets one of three — delete the claim, make it relational, or pin it with a test. Never recommend rewording the narration or adding a comment that explains the history; both ship the sentence the next round finds stale. Review and finding ids, chunk numbers and review history never belong in a shipped comment — one narrating history is a **deletion** finding.

## Review Execution

The roster in the code-written dispatch manifest (`.prawduct/.critic-partials/manifest.json`, written by `critic-begin`) picks the path:

- **Roster `["reviewer"]` — single-pass**: the fork reviews inline and runs `critic-consolidate` itself; with `reviewer_model` set, it dispatches you instead.
- **Roster `correctness`/`design`/`sustainability`**: the coordinator dispatches you. A dispatched reviewer's contract is its agent definition.

The manifest is authoritative; its derivation rule lives in `review-cycle.md`.

## Output Format

```markdown
## Critic Review

### Signals
[The manifest's `signals` line verbatim; boundaries crossed]

### Changes Reviewed
[List of files and what changed]

### Findings

#### [Finding]
**Goal:** [Which goal this relates to]
**Scope:** instance | class — [why it broke, in one sentence]
**Severity:** blocking | warning
**Recommendation:** [What to do]

### Observations
[Each: goal, title, recommendation — no severity]

### Summary
[Findings count by severity. Whether changes are ready to proceed.]
```

If no findings: "No issues found. Changes are ready to proceed."

**Record your judgment (single-pass only — a roster reviewer gets this schema from its agent definition):** write ONE partial to your `rendezvous.reviewer.partial` path, then, as the fork, run `prawduct-hook critic-consolidate` (it appends the review fact, regenerates `.critic-findings.json`, anchors the ledger event, and clears the marker — you write nothing else). **Its `NEXT-ACTION:` line is the builder's: relay it verbatim as your report's last line** — everything else it prints dies in your context, and the builder terminates the review loop:

```json
{
  "role": "reviewer",
  "goals": "<the goals you ran, e.g. \"1-3\" or \"all 7\">",
  "dispatch_id": "<the manifest's id, verbatim>",
  "commit_reviewed": "<the manifest's commit_reviewed, verbatim>",
  "model": "<the model id the review ran as, or null>",
  "duration_seconds": 120,
  "findings": [
    {"name": "<short title>", "goal": "Nothing Is Unintended", "severity": "warning", "recommendation": "<what to do>", "files": ["file1"]}
  ],
  "observations": [
    {"name": "<short title>", "goal": "Nothing Is Missing", "recommendation": "<what to do>"}
  ],
  "summary": "N warnings. Changes ready to proceed."
}
```

`files` (per finding): attribution; omit when not file-specific. `findings` is `[]` for a clean pass. `observations` carries everything you rate below a finding at your stage (a finding minus `severity`, no `severity` key); a `note` finding becomes one. Match this schema exactly — consolidation validates every entry and fails closed. No `resolutions` key in these modes: it is `verify-resolutions`-only, and emitting one here fails consolidation.

## Review Cycle

Framework changes follow the same protocol as product changes; framework-only fixes without a build plan run a single `final` review.
