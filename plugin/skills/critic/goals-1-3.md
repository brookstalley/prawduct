# Critic: Goals 1-3 (`chunk` and `verify-resolutions`)

**Self-contained by design**: do not open `review-protocol.md` or `review-cycle.md`.

**Never run tests, builds, or executables**: review test quality and coverage by reading
code. Both modes are **single-pass**: one reviewer, no coordinator.

**Both modes are the inner stage** (the manifest's `stage` is `inner`; the boundary is `cumulative`). Here a finding is one of the **inner BLOCKING set** — a test failure in the
evidence; a test deleted or weakened; changed behavior with no test at all; a silently dropped
requirement; exploitable security in changed code; a cross-component contract break; a norm
departure without a recorded decision; an unlisted dependency — and nothing else:
only **BLOCKING** is a finding, and only from that set. Every other verdict the goals below state
(`→ WARNING`, `→ observation`, a `→ BLOCKING` outside the set) is the boundary rating — report it as an
observation, never in `findings`; in `verify-resolutions` only one
judging a named fix, with `about: {review_id, fid}` — others are dropped. **Deliver every observation
pre-priced:** it needs no disposition; fixing one re-opens the gate and costs a round, so one the
builder chooses to fix rides an already-planned commit.

## Before you review

1. Read `.prawduct/.critic-partials/manifest.json` — the review interval, `commit_reviewed`,
   `rendezvous` (where you write) and `record_lint` (below). Code-written and authoritative — derive
   no interval yourself. **`files_reviewed` is the SUBJECT set: a finding you DERIVE is *about* a file
   in it. `files_oracle` is what the code is judged *against* — read every one and rate none; the
   record checks that rate one are consolidation's (below).** *"The code violates this spec"* has the code as its subject, at full severity.
2. Read `.prawduct/project-state.yaml`, then the changed files and `git diff` over the interval.
3. Read the `.prawduct/artifacts/` a change touches — its build plan, and any artifact it cites.
4. Run `prawduct-hook test-status` and `prawduct-hook verify-coverage` (Goal 1).

**Chunk `Type:`** (separate axis from mode; missing or unrecognized ⇒ `code` — never honor an
unknown Type). `code`: all three goals full. `doc-only`: Goal 1 prose only, Goal 2 requirement
coverage of prose deliverables, Goal 3 scope discipline; test-evidence skipped.
`trivial`: full, plus Goal 3's rationale-vs-diff sub-check. `cleanup`: Goal 1 structural-only (no
broken refs), Goal 2 requirement coverage, Goal 3 scope discipline tolerating a zero diff;
test-evidence skipped. `designer-handoff` never reaches you.

**Normative authority** (`docs/norms.md`). Direction sections, preferences rows, project-state
classification, **and unmarked prose recording a decision** bind; descriptions track (test: would
syncing it to code silently unmake a decision?). Departure, unruled edge-work, normative change (even
doc-only), or norm birth without a recorded vetoable decision → Goal 3 **BLOCKING** where the
product has adopted norms (any `## Direction` section, preferences norm row, or recorded
classification); with none, an observation naming the capture path. Tell: amending a norm to match your own code; never fix a divergence by editing the artifact. Correctness shapes the recommendation, never the need. Stale registry → an observation:
`/prawduct:doctor`; never a downgrade.

**The manifest's `prior_dispositions` lists findings already accepted or filed in these files, with
reasons. Do not re-raise one absent material change in its cited files.** `truncated`
= older answers dropped; `unavailable` = the join failed, so you know nothing.

**Record checks are already answered and recorded**, chunk deliverables included — `critic-consolidate` records every result of
the manifest's `record_lint` in the review at its own severity for this stage. Never raise, restate,
re-derive or recount one. `chunk_graded`/`plan_graded` name the subject; `null` there, or in any
`counts` entry, means **no answer** — not a zero.

## 1. Nothing Is Broken

- `prawduct-hook test-status`: exit 0 = current; stale/missing → no finding (the PR gate refuses it) — the *only* freshness signal; `running:` is a suite in flight, never a finding (`--wait`, or note it). Test failures in evidence → **BLOCKING** (none in `verify-resolutions` after `narrow-cleared:`), listing the failing ids (`.test-evidence.json` `failed_tests`) in the finding's `failed_tests`. A `flaky:` line tagged `flaky_policy: warn` → **WARNING** at the boundary, an observation inside.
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

## 2. Nothing Is Missing

- Every requirement is implemented or explicitly descoped → **BLOCKING** if silently dropped.
- **Acceptance criteria are observable behavior** ("user can submit form and see confirmation," not "function X exists") → **WARNING** if implementation-only.
- **Goals present** (`methodology/planning.md`; older plans: Requirements Confidence) — response taken, inferences marked, a Level. Missing, or Medium/Low without what would raise it → **WARNING**.
- **Behavioral choices**: workflow features configurable via `project-preferences.md` (safe default); hardcoded when two paths reasonable → **WARNING**.
- For user-visible changes: product verified beyond tests → **WARNING** if no evidence.
- Error paths have test coverage. Happy path + at least one error case per flow → **WARNING** if missing.
- For products with `has_human_interface`: accessibility alongside features → **WARNING** if missing.
- If `infrastructure_dependencies` is declared: integration tests exercise real dependencies (not just mocks) → **WARNING** if all mocked.
- **Foreign API**: chunks with `**Foreign API:** <name>` need a `verify-api` step in Done-when → **WARNING** if missing.
- **Exposed API**: chunks with `**Exposed API:** <name>` need recorded versioning + deprecation (`design_decisions.api_versioning_approach`, or a dated deferral with a revisit trigger) and error-model (`api_error_model_approach`) decisions → **WARNING** each if missing. Contract presence: `<name>` must appear in the API contract artifact (Surface Inventory or a section naming it) → **WARNING** naming the surface and its artifact if not (`templates/api-contract.md` if none). Presence is not adherence: where the contract's `Retention:` policy defers removal to a major, a `stable`/`deprecated` member of its Surface Inventory the diff removes or un-declares → **BLOCKING** norm departure.
- **Operator verification:** `operator_verification_required: true` + chunk `Visual change: yes` ⇒ matching entry in `.prawduct/operator-verification.md` → observation if missing.
- **Built-but-unconsumed:** a producer nothing reads in the same change — an event, a field, a flag → **WARNING**.
- **A fix closes its class**: the reported defect still standing at a sibling site, or a fixed site no test pins → **WARNING** naming the site.

## 3. Nothing Is Unintended

- No unlisted dependencies → **BLOCKING**.
- No undocumented architectural decisions → **BLOCKING**.
- No extra functionality beyond what was planned → **WARNING**.
- No broad exception handling without logging/re-raising → **WARNING**. Waiver pragmas (`prawduct:allow <scope>/<rule-id> -- reason`, legacy `prawduct:ok-broad-except`) are reviewed-but-verifiable: the reason must be present and genuine — for `broad-except`, the catch logs with context at a real boundary. "Intentional," not "exempt"; a reason-less or defect-masking waiver is a finding.
- **Rationale-vs-diff fit (`Type: trivial` only)**: compare the `**Trivial because:**` claim against the diff. Mismatch (claim "rename", diff adds defs) → **BLOCKING**. Missing or low-information rationale ("small change") → **WARNING**.

## Severity

- **BLOCKING** — must fix before proceeding.
- **WARNING** — true *and* worth the builder's time. Name the consequence: *who does what wrong because of this?* No answer → an observation. Confidence is not importance.
- **Observation** — never a finding, at any stage, and owed no disposition: genuinely ambiguous; or prose whose being wrong changes nothing anyone does. **Prose is an observation unless load-bearing** — a test or a gate reads it, or you name the concrete wrong action a maintainer takes because of it. It never lowers a severity another rule assigns explicitly. That covers comment, docstring and doc wording inside a subject file, counts and phrasing alike. An inert count is the recurring instance — state the true figure, that nothing reads it, and that no edit is wanted.
- **Good faith caps severity**: a finding whose failure needs this repo's builder, owner or model to act in bad faith later (bypassing a gate to hide work, invoking a skill unasked) is an observation at most, whatever its goal says; a defect already in the change, a crash, git error, stale state, untrusted input, an actor the product's requirements defend against, or a competent mistake keeps its severity — a careful person's misread ambiguous step, forgotten step, or wrong input the code took silently.
- **A finding's subject is never another finding** — restating one or naming its consequence folds in or is dropped. Test on your own partial: is a finding its subject?
- **Prose remedies** — stale prose gets one of three: delete the claim, make it relational, or pin it with a test. Never recommend rewording the narration or adding a comment that explains the history; both ship the sentence the next round finds stale. Review and finding ids, chunk numbers and review history never belong in a shipped comment — one narrating history is a **deletion** finding.

**Never name the backlog as a finding's destination** — disposition is the builder's call.

## Record your judgment

Write ONE partial to your `rendezvous.reviewer.partial` path, then, as the fork, run
`prawduct-hook critic-consolidate`. You write nothing else.
**Its `NEXT-ACTION:` line is the builder's, not yours: relay it verbatim as your report's last line.** Everything else it printed
dies in your context, and the builder is what terminates the review loop.

```json
{
  "role": "reviewer",
  "goals": "1-3",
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
  "resolutions": [
    {"review_id": "<the PRIOR review's id, not yours>", "fid": "R-1", "disposition": "fixed"}
  ],
  "summary": "N warnings. Changes ready to proceed."
}
```

`files` per finding is attribution — omit when not file-specific. `findings` is `[]` for a clean pass.
**`observations` — both modes** (the inner stage's carrier): what you demoted — a finding minus
`severity`, and carry no `severity` key; one from the inner BLOCKING set belongs in `findings`.
**`resolutions` is `verify-resolutions` mode ONLY** — your judgment on each prior BLOCKING/WARNING
finding, and each prior observation the delta fixed (`O-n` as `fid`, `fixed` only), joined by
`(review_id, fid)` from the prior findings record; `disposition` is `fixed` or `waived` (with a
`rationale`). Consolidation validates each entry and fails closed: match this schema exactly.

Then report to the user: the manifest's `signals` line verbatim, what you reviewed, each finding
with goal, severity and recommendation, the observations, and a summary by severity saying whether
the changes are ready. No findings, no observations: "No issues found." A clean pass is not an exemption from
the `NEXT-ACTION:` last line — it is where that line matters most.
