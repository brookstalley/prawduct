---
artifact: build-plan
version: 2
scope: external-backlog
branch: feat/external-backlog-1327
base: develop
working-branches: []
last_validated: 2026-12-08
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable, because nothing here touches review or its session state"
      - "authority fails closed; advice fails soft → conforms: the adapter CLI refuses (closed); an incomplete declaration is an advisory (soft); release blockers and closes: keys are unverifiable or owed, never closed"
      - "local-first, no network, no daemon → conforms: the external mode adds no network surface and removes reads of one"
      - "the plugin writes nothing into a governed repo but its own state → conforms: only project-state keys the owner sets"
      - "never specific to Python → inapplicable, because nothing dispatches by file language"
      - "prawduct guides and reviews; it never implements → inapplicable, because no product code is written"
      - "goals and verification bind; prescribed method is advice → conforms: each chunk's Done when binds; its file list is a forecast"
      - "every fact has one home → conforms: lib/backlog_selector.py is the one home of which backend is live"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning → conforms: no subcommand gains a version"
      - "exit codes are the contract → conforms: the refusal is exit 2 with a new stable error code, external-backend"
      - "additive-first evolution → conforms: a new code and a new project-state value; no flag, exit code or --json key repurposed"
  - artifact: data-model
    dispositions:
      - "governance verdicts come from the append-only fact ledger → inapplicable, because no Critic verdict path changes"
      - "facts are immutable and append-only → inapplicable, because no fact is written"
      - "derived views are never authoritative → conforms: the briefing reads no count for an external backlog"
      - "a governance document is archived, never deleted → inapplicable, because no document is retired"
      - "every issue written to the backlog store conforms to the title rules → inapplicable, because the external mode writes no issue"
      - "a fact from a newer schema is a loud block → inapplicable, because no schema changes"
      - "two stores, two lifetimes → conforms: the declaration is a committed answer in project-state.yaml"
      - "backlog_service_repo selects the authoritative store → ruling: owner ruling 2026-12-08 makes backlog_backend the selector; recorded beneath the norm, wording unchanged"
partition: "serial — chunk 1 rewrites every reader of the backend keys that chunks 2 and 3 then change"
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: one backlog-backend selector, and an external-tracker mode (#1327, wave 1)

## Goals

**Response taken:** proceed citing the owner rulings of 2026-12-08 on #1327 in
`.prawduct/owner-rulings.md` (the second, revised one governs). A governed product tracks its work in
Jira, and today its agents file into both Jira and GitHub Issues. This plan is wave 1 of three:

1. **This plan.** `backlog_backend` becomes the one setting that picks the backend, and its
   `external` value switches prawduct's GitHub backlog reads and writes off for a product whose
   backlog lives elsewhere. It stops the mixed tickets.
2. **#1328.** A `jira` backend: prawduct's code owns the item's meaning and a per-product mapping
   onto Jira's native fields (issue type, priority, component, parent, links, workflow, assignee) and
   renders each call; the agent carries it through its MCP connector.
3. **Hook-side readers restored** (counts, advisories, the `closes:` check, the close at merge). Waits
   on a credential path the owner deferred; not filed as a plan.

**Product.** Owner's goals: no impact on existing prawduct users; for a product on another tracker,
easy and native-feeling. Wave 1 delivers the first goal and the floor of the second: one source of
truth, a briefing that says where the backlog lives instead of reporting zero, and agents pointed at
the tracker's connector. Native feel is wave 2. Until then `pick`'s stage routing, Critic and
chunk-close filing, dedup and the close at merge are the agent's to do through the connector.

**Architecture.**
- One owner answers "which backlog backend is live". Every reader asks it; nothing else reads
  `backlog_service_repo` or `backlog_backend` to decide. A test fails on a new direct read.
- `backlog_backend` is the selector: `markdown | issues | external` (wave 2 adds `jira`).
  `backlog_service_repo` is the Issues backend's repo, read only once the owner has answered
  `issues`. Not adopted: `backlog_service_repo: external` (a magic word in a field ten readers use as
  `owner/repo`).
- With `backlog_backend` unset the owner infers the backend from today's keys exactly as now:
  `backlog_service_repo` set → `issues`, otherwise `markdown`. `backlog_backend: markdown` keeps its
  #197 meaning (it resolves `backlog-service-migration-required` and nothing else), and #197's
  precedence for the one contradictory pair already possible, `markdown` with a repo set, stands:
  that pair answers `issues`. (Planned: doctor names the stale declaration. Not built: chunk 2's
  decision below leaves the pair unflagged, since flagging it changes what existing products see.)
- Must stay possible: wave 2's `jira` backend plugs in as a fourth answer, with its own
  configuration, without re-routing the readers.
  (Revised by the cumulative-review fixes, 2026-12-08: the selector's answer is now always one of
  three, and any value but `markdown`/`issues` reads as `external`. So wave 2 keeps readers
  unrouted by staying under `external` — a tracker kind and mapping as settings of the external
  backend, which every reader already handles — rather than as a fourth answer, which would need
  every `== EXTERNAL` reader revisited. #1328 should start from this.)

**Constraints.**
- No network from session start (local-first); the external mode adds no egress at all.
- A product with no `backlog_backend`, or with `backlog_backend: markdown`, behaves byte-identically
  to today (#197's roster test stays green; chunk 1 is a refactor).

**Inferred (mine, offered for the owner's veto 2026-12-08; confirmed by the owner 2026-12-08,
`.prawduct/owner-rulings.md`):**
- **Configuration of `external` is two flat scalars**, parameters of that backend rather than
  selectors, read through the selector like the other keys:
  `backlog_external_tracker` (required, the name shown to people and agents, e.g. `Jira`) and
  `backlog_external_item_url` (optional, a URL template with `{key}`, for links). No key pattern:
  `ids.is_pfx` already accepts `ABC-123`, so the change-fragment grammar needs no change.
- **`external` with `backlog_service_repo` still set answers `external`**; the repo is history.
  (Planned: doctor says it is unused. Not built, for the same reason as the stale `markdown` pair.) The selector is explicit, so no precedence rule is involved.
- **No status map in wave 1.** The Merge Flow tells the agent to move each owed key to its done
  state through the connector; the map belongs to wave 2's mapping.
- **The adapter CLI refuses every backlog op** while `external` is declared, with a stable code
  naming the tracker. Reads of the old GitHub cache are refused too: answering from a tracker that is
  no longer live is the defect #1327 reports.

**Tradeoffs accepted.** A `closes:` key in external mode is accepted unverified: the PR gate stays
offline and cannot ask Jira. It reports each key as owed at merge, so nothing reads as reconciled
that is not.

**Norms:** each governing norm's disposition is in the frontmatter (`governed_by:`); the reasoning for the ones this plan bears on:
- architecture, *authority fails closed; advice fails soft*: conforms. The adapter CLI refuses
  (closed); a missing tracker name is an advisory (soft); the PR gate reports an external key as
  owed, never as reconciled.
- architecture, *local-first*: conforms. The external mode adds no network surface and removes
  reads of one.
- architecture, *writes nothing but its own state and reconciled files*: conforms; only
  `project-state.yaml` keys the owner sets.
- architecture, *Python but never specific to Python* and *guides, never implements*:
  inapplicable because nothing here dispatches by file language or writes product code.
- api-contract, *exit codes are the contract* and *additive-first*: conforms. The adapter's refusal
  reuses its existing refusal exit code with a new stable error code; no flag, exit code or `--json`
  key is repurposed.
- data-model, *two stores, two lifetimes*: conforms; the declaration is a committed answer in
  `project-state.yaml`. The backlog title norm is inapplicable: nothing here writes an issue.

**Decisions made mid-build:**
- Chunk 1: `post_cutover` is deleted rather than kept as a wrapper; retire-shaped readers ask
  `backlog_selector.markdown_is_live`, choose-shaped readers ask `backend` / `issues_repo`. The
  ownership guard counts the selector's exported key names too, not only the literal keys.
- Chunk 2: a declaration that cannot be honoured (`external` with no tracker, `issues` with no repo,
  an unknown value) is reported by one advisory, `backlog-backend-declaration` (owner-only, `info`;
  `warn` for an unknown value since the cumulative review — see the fix-round decision below),
  instead of a doctor check: the advisory reaches every session, and the selector owns the rule.
  The stale `markdown`-beside-a-repo pair stays unflagged, because flagging it would change what
  existing products see (the owner's no-impact goal). The selector still answers `external` when
  no tracker is named: a product that said its backlog is elsewhere must not get GitHub writes
  because a name is missing.
- Chunk 2: `prawduct-hook backlog file-upstream` still runs under `external`; it files to
  prawduct's own tracker, not the product's backlog.
- Chunk 2: onboarding needs no change. What "offers the Issues cutover" is the migration advisory,
  which retires once the markdown file is not live; `init-product --backlog-repo` on an external
  product records a repo the selector then ignores. The hook's ephemeral-worktree guard answers
  "not service-backed" under `external`, so it takes its refusing branch, and the CLI refuses those
  ops in any case.
- Chunk 2: the retired-claims check reports itself unchecked on the backlog under `external` (the
  tracker's items cannot be searched), the same form it uses for an unreadable Issues cache.
- Chunk 3: a tracker key is the markdown `PFX` shape (`ABC-123`), which `closes:` already accepts,
  so external needs no new id grammar; the `bad-closes` message changes only when the repo's
  backend is external, read from `validate_fragment`'s `root`. Three sentences keying the Issues
  backend on `backlog_service_repo` alone (pr, backlog, janitor skills) were false under a
  leftover repo since chunk 2 and are corrected here rather than in chunk 4.
- Chunk 4: the two external keys go into `templates/project-state.yaml` bare, as every documented
  key must (`test_project_state_keys_reference`); their meaning is `project-state-keys.md`'s. The
  scaffolded file's 12,100-byte ceiling is paid in place: the backlog header no longer says which
  skill writes the keys, which the key reference owns and which was false for the external ones.
  The session digest's backlog line
  says "routes by backend" at the original token cost; the external case is the backlog skill's.
  GV8 (norm signals survive cutover) is recorded as not met under external, beneath the
  requirement, until wave 3 gives the hook a reader for the tracker.
- Cumulative-review fixes: the selector's file readers parse through `core.parse_top_level_scalars`,
  the parse `load_project_state` now calls, so both doors agree on a repeated key and on `none`
  (R-1). The declared value is case-folded, and a value the plugin does not know reads as
  `external` (R-6): with a leftover repo, falling back to Issues would be the mixed-tickets path.
  That retires #197's migration nudge for a typo, so TM1's "a typo is never silent" is kept by the
  declaration advisory rising to `warn` for an unknown value; its test was renegotiated in the
  open. The ephemeral-worktree guard admits backlog ops under `external`, as it did with a leftover
  repo before this branch: the adapter refuses all but `file-upstream`, which cannot strand.
  The GV8 gap is tracked by #1329 (wave 3).

**Level:** Medium-high. The consumer sweep below was done by grep on 2026-12-08; chunk 1 re-derives
it by query, and the per-reader dispositions in chunk 2 are where a missed reader would hide. What
would raise it: chunk 1's guard test going red on a planted direct read.

## Readers of the backend keys

Re-derive with: `grep -rn "backlog_service_repo\|backlog_backend\|post_cutover(" plugin --include=*.py`
and `grep -rln "backlog_service_repo" plugin --include=*.md`. At planning time the Python readers
were `backlog_probes.py` (`post_cutover` and its in-module callers), `briefing.py`, `pr_gate.py`,
`release_readiness.py`, `norm_probes.py`, `upstream_probes.py`, `flaky_test_probes.py`,
`retired_claims.py`, `init_product.py`, the adapter under `lib/backlog/` (`cache.py`, `query.py`,
`sync.py`, `upstream.py`, `migrate.py`, `encode.py`) and `plugin/bin/prawduct-hook`
(`_backlog_is_service_backed`).

## Build Chunks

### Chunk 1: one owner for "which backlog backend is live"

- **Type:** refactor
- **Deliverables:**
  - One function (home chosen while building; `backlog_probes.py` holds `post_cutover` today)
    returning `markdown | issues | external` from project state, plus a cheap form for callers
    that read single scalars off the hot path (the briefing, `prawduct-hook`).
  - Every reader listed above asks it. `post_cutover` either becomes a thin wrapper or goes; its
    two documented shapes (retire vs choose a backend) carry over to the new owner's docstring.
  - A guard test: no module but the owner reads `backlog_service_repo` or `backlog_backend` to
    choose a backend. Reads that use the value as a repo name (the `--repo` scope) after the owner
    has answered `issues` are allowed, through one accessor.
- **Done when:** the suite is green with no behaviour change; the guard test goes red on a planted
  direct read and green when it is removed; `/prawduct:critic`.

### Chunk 2: the external backend, hook side

- **Deliverables:**
  - The owner answers `external` for `backlog_backend: external`, and `issues` for an explicit
    `backlog_backend: issues` (an advisory when no `backlog_service_repo` names the repo). A missing
    `backlog_external_tracker` is an advisory naming the key, not a crash.
  - The adapter CLI (`prawduct-hook backlog …`) refuses every op with a stable code naming the
    tracker and telling the agent to use the tracker's connector.
  - The briefing's backlog line says the backlog lives in `<tracker>` and shows no count.
  - Each probe and reader gets a recorded disposition in its docstring and a test: the markdown
    probes retire (the file is not live); the Issues readers (`revisit-due`, `dead-why`,
    `stalled-transition`, release-readiness blockers, retired claims, the flaky-test "filed?"
    check, upstream reports) retire or say plainly that they cannot see the external tracker.
    None reads the GitHub cache.
  - `init_product` / doctor: onboarding does not offer the Issues cutover to a product that has
    declared `external`.
- **Done when:** a fixture product with `backlog_service_repo` set and `backlog_backend: external`
  produces no GitHub read, no count and no Issues advisory at session start (asserted, and the
  assertion seen to fail with `external` removed); `/prawduct:critic`.

### Chunk 3: `closes:` and the close at merge

- **Deliverables:**
  - `pr_gate`'s closure check routes `external` to a third branch: a `PFX`-shaped key is reported
    owed at merge, by name and link when `backlog_external_item_url` is set; an `owner/repo#N` id is
    a finding, because it names the tracker that is no longer live.
  - `change_fragments`' `bad-closes` message names the external key form when the backend is
    `external`.
  - `/prawduct:pr`'s Merge Flow gains the external case: for each owed key, move it to its done
    state through the tracker's connector, or tell the owner which keys are owed when no connector
    is available.
- **Done when:** gate tests cover the three outcomes; `/prawduct:critic`.

### Chunk 4: the skill and the docs

- **Type:** cumulative-final
- **Deliverables:**
  - `plugin/skills/backlog/SKILL.md` routes on the selector, three ways. The external route is short: the backlog lives in `<tracker>`, file and update there through
    its connector, a new requirement still goes to discovery before code, and `closes:` keys are
    closed at merge. No field-mapping conventions page: the mapping is wave 2's, in code.
  - `plugin/methodology/session-digest.md`'s backlog line ("routes on `backlog_service_repo`")
    names the backend instead (the digest's 10,000-character wall applies).
  - `plugin/docs/project-state-keys.md` and `plugin/templates/project-state.yaml`: `backlog_backend`
    as the selector, its values, the inference when unset, and the two `external` scalars; the
    `backlog-backend-declaration` advisory where the backlog advisories are listed;
    `plugin/skills/pr/SKILL.md`, `report-bug`, `doctor` and `janitor` where they route on
    `backlog_service_repo`.
  - Change fragment with `closes:` for #1327.
- **Done when:** a search for the claim ("routes on `backlog_service_repo`", "two backends") across
  prose, tests and templates finds no stale sentence; `/prawduct:critic cumulative`.
