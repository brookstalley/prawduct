# Project Preferences

Developer preferences for how code is written in this project. Captured during discovery, updated as preferences evolve. Every session should read this before writing code.

## Language & Runtime

- **Language**:
- **Version**:
- **Package manager**:

## Code Style

- **Naming**: (e.g., snake_case functions, PascalCase classes)
- **Formatting**: (e.g., black, prettier, gofmt)
- **Linting**: (e.g., ruff, eslint)
- **Type annotations**: (e.g., required, preferred, not used)
- **Imports**: (e.g., absolute, grouped by stdlib/third-party/local)

## Testing

- **Framework**: (e.g., pytest, vitest, go test)
- **Style**: (e.g., descriptive names, AAA pattern, table-driven)
- **Coverage expectations**: (e.g., happy path + error cases, comprehensive edge cases)
- **Testing strategies**: (e.g., property-based (hypothesis), property-based (proptest), contract testing, not applicable)
- **Test location**: (e.g., tests/ mirror of src/, colocated, __tests__/)
- **Parallelization**: (e.g., pytest-xdist with --dist loadgroup, vitest threads)

## Architecture Patterns

- **Data modeling**: (e.g., Pydantic v2, TypeScript interfaces, Go structs)
- **Error handling**: (e.g., exceptions, Result types, error codes)
- **Async**: (e.g., async/await throughout, sync unless needed)
- **File organization**: (e.g., feature folders, layer folders, flat)

## Tooling

- **Key libraries**: (list anything non-obvious that new sessions should know about)
- **Dev commands**: (e.g., `pytest tests/`, `npm run dev`, `cargo test`)

## Workflow

- **Branching**: feature-branches (default: feature-branches — create a branch for medium+ work, direct commits to protected branches only for trivial fixes; set to "direct" for solo projects where committing to main is OK)
- **Protected branches**: main, develop (branches that should not receive direct commits unless branching is "direct")
- **PR creation**: wait_for_user (default: wait_for_user — only create PRs when explicitly asked; set to "automatic" to create PRs after Critic review passes)
- **PR merge**: wait_for_user (default: wait_for_user — present the PR for user review before merging; set to "automatic" to merge after CI passes and review is clean)
- **PR merge strategy**: merge commit (default: merge commit — `gh pr merge --merge`; preserves each commit's identity so a reused branch's merge-base stays correct and the review/PR gates don't re-review already-merged work; set to "squash" for one linear commit per PR, or "rebase" — with either, branches are single-use: delete after merge and never reuse, because the rewritten history strands a reused branch's merge-base)
- **Branch cleanup**: propose (default: propose — when merged branches or dead worktrees accumulate, the session start proposes removing them, each with the proof that nothing is lost, and the agent removes them on your yes; `prawduct-hook git-tidy` shows the list any time. Set to "off" to silence the proposal and keep a branch after its PR merges, except under a squash or rebase merge strategy, where deleting it is required)
- **Long-lived branches**: (unset — branches never proposed for deletion, beyond `main`, `master`, `develop`, `trunk`, `release/*`, the remote's default branch and the configured base. Name any environment branch kept level with one of those, such as `staging`, comma-separated, because a branch at the same commit as `main` otherwise reads as merged)
- **Commit attribution**: none (default: none — no `Co-Authored-By`, `Signed-off-by`, or "Generated with …" trailers on commits or PR bodies; set to "co-authored" to add a Claude `Co-Authored-By` trailer)
- **Upstream filing**: ask-user (default: ask-user — governs `/prawduct:report-bug`, which files a bug about *prawduct itself* into prawduct's own public tracker. Under ask-user you are shown the exact outbound bytes and nothing is sent without your per-report approval of them; set to "never-file" for a standing no, which the adapter refuses on mechanically and without exception; set to "always-file" for standing pre-consent, which stops the asking — and then the drafting step is the only thing between your session's words and a public issue in someone else's repository)
- **Stats contribution**: (unset — reads as `never`, so nothing is sent. Governs `prawduct-hook contribute`, which sends anonymous governance stats to prawduct's collector to help improve prawduct. A report carries only numbers and fixed-list values from a public allowlist: no names, paths, branches, text or identifiers. Write `never` to decline, `ask` to approve the exact bytes of every send, or `always` for standing consent. `/prawduct:janitor` asks once while this is unset. `prawduct-hook contribute` previews what would be sent, and sends nothing.)
- **Test caching**: (unset — reads as off, and only a product whose tests run on testament reads it at all. `on` tells the agent to fix or declare each uncacheable test as it writes it, and makes an undeclared one block at the merge boundary. `/prawduct:doctor` offers it once every suite has no undeclared uncacheable tests; `prawduct-hook test-caching` says whether that holds.)
- **Stage line**: (unset — reads as off. `on` asks every session in this repo, whoever runs it, to write a `Stage:` line above each turn's closing line naming the build-cycle stages the turn was in, so a program that reads only turn text can show it. Turn it on when such a program watches this repo's sessions; off costs nothing. The shape: `methodology/session-hygiene.md` § The stage line.)
- **Delegation**: (unset — `/prawduct:methodology delegation` states the default: split work across subagents when that finishes it sooner without collision, and say so before dispatching. Anything written here overrides it. Say in prose whether this project wants it off, on request, or by default; which models delegates run on; and who integrates — the coordinator, or a dedicated integrator subagent. Say here too if you want to approve a fan-out before it starts. `off` is a complete answer: it means no delegation at all, it is honoured without ceremony, and nothing nags a repo that has said it.)
- **Delegate verification**: (unset — what a delegate here may run to prove its own change, and what counts as heavy here: the runs left to the one integration run on the merged result (absent this row, the declared suite is heavy). In this project's own words: prawduct does not know this project's test regime and will not invent a vocabulary for it. `/prawduct:doctor` will propose a starting point from what this repo already encodes about running part of its suite.)
- **Inner-loop verification**: (unset — what to run while iterating on a change and at each chunk's Verify, before the declared suite runs at the boundary, before the work lands — or say here that this project wants the declared suite at every chunk. In this project's own words: prawduct does not know this project's test regime and will not invent a vocabulary for it. `/prawduct:doctor` will propose a starting point from the same markers, scripts and targets it finds for `Delegate verification`.)

---

**What belongs here**: How you want code written. Conventions, tools, style preferences, workflow preferences.

**What doesn't belong here**: What to build (product-brief), system design (data-model, architecture), performance targets (nonfunctional-requirements), or deployment (operational-spec).

## Enforcement

Each preference above should be enforced by one of three mechanisms — assign the mechanism when you add the preference so it doesn't quietly become aspirational.

| Mechanism | Where it lives | What it catches | Trade-off |
|---|---|---|---|
| **Linter** | Project's configured linter (ruff, eslint, swiftlint, etc.) | Mechanical style/naming rules | Best tool when configured. If no linter, preferences in this category fall through to Critic. |
| **Test** | `tests/preferences/test_*.py` (or equivalent) | Structural rules with named exceptions (AST checks, config-presence checks) | Bakes the rule into CI; refuses to be silent. Cost: re-validate when the rule's shape changes. |
| **Critic** | `/prawduct:critic` review (Goal 3: norm departures) | Judgment-required rules (semantic naming, "appropriate" anything, what counts as a "boundary") | No false-confidence test. Cost: requires reviewer per chunk; misses violations between reviews. |

This per-preference table is the product's **norm index** (`/prawduct:methodology norms`): each row assigns a norm its **mechanism** (linter / test / Critic) and its **audit home** — `janitor` (only the deep sweep sees it) or `advisory` (a mechanical probe fires on it). A row may be a **pointer** to a `## Direction` section instead of restating the norm, and every norm carries its **why** (a whyless norm is unenforceable at its edges).

**Every populated row here *is* a homed norm** — the `norm-health-sweep-overdue` advisory reads
these rows to decide whether this product has norms worth auditing, so never leave an example or
placeholder row in the table: it would claim a norm registry that has not been ratified. Two row
shapes go in — an ordinary row naming the convention, its mechanism, its enforcement artifact, its
audit home (`janitor` or `advisory`) and its why; and a **pointer** row whose first cell reads
`norm lives in <artifact> § Direction`, whose enforcement artifact is `—`, and whose why lives in
the Direction entry it points at.

| Preference / norm | Mechanism | Enforcement artifact | Audit home | Why |
|---|---|---|---|---|

**A filled `Delegation` / `Delegate verification` / `Inner-loop verification` row states a norm, and each takes `Critic`** — a policy stated in prose is judgment-required by construction, so no linter or test can grade it; audit home `janitor`, and the why is the sentence the owner gave for it. One row covers the policy `Delegation` and `Delegate verification` state together; `Inner-loop verification` governs your own loop rather than a delegate's, so it gets its own row. The row is written when the policy is **ratified** — the owner confirms it, and `/prawduct:doctor` proposes a starting point for all three — never shipped here, because this table ships empty.

**Rule for adding a new preference:** assign a mechanism. If the preference can be expressed as "every file/function/config matches pattern X with named exceptions" → write a test. If a linter rule already exists for it → configure the linter. If it requires understanding intent → assign to Critic. Never leave a preference unassigned.

**False-confidence guardrail:** if a generated test would pass on conforming code but couldn't reliably catch a real violation (e.g., greppy heuristics for semantic rules), prefer Critic over a weak test. A green test that doesn't actually check the rule is worse than no test.
