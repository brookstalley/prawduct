---
artifact: build-plan
version: 2
scope: external-backlog
branch: feat/external-backlog-1327
base: develop
working-branches: []
last_validated: 2026-12-08
governed_by:
  - .prawduct/artifacts/architecture.md
  - .prawduct/artifacts/api-contract.md
  - .prawduct/artifacts/data-model.md
partition: "serial — chunk 1 rewrites every reader of the backend keys that chunks 2 and 3 then change"
---

# Build plan: an external-tracker backlog backend (#1327)

## Goals

**Response taken:** proceed citing the owner ruling of 2026-12-08 (#1327) in
`.prawduct/owner-rulings.md`. A governed product tracks its work in Jira, and today its agents file
into both Jira and GitHub Issues. The owner chose a tracker-generic `external` backend over a
Jira-named one, dropped the agent-as-transport option, and split the hook-side Jira backend into its
own item.

**Product.** A product whose backlog lives in a tracker prawduct cannot reach from its hooks gets
one source of truth: prawduct stops reading and writing GitHub for it, says where the backlog lives
instead of reporting zero, and points agents at the tracker's own connector. What is lost, stated
rather than hidden: `pick`'s stage routing, the Critic and chunk-close sweep filing, add-time
dedup and the close at merge become things the agent does through the connector by documented
convention, not things prawduct code does.

**Architecture.**
- One owner answers "which backlog backend is live": `markdown`, `issues` or `external`. Every
  reader asks it; nothing else reads `backlog_service_repo` or `backlog_backend` to decide. A test
  fails on a new direct read.
- The existing `backlog_backend` key gains its second value. `markdown` keeps its meaning from #197
  (it resolves `backlog-service-migration-required` and nothing else).
- Must stay possible: a hook-side backend for an external tracker (the item split from #1327) plugs
  in behind the same owner as a fourth answer or a refinement of `external`, without re-routing the
  readers a second time.

**Constraints.**
- No network from session start (local-first); the external mode adds no egress at all.
- `backlog_backend: markdown` behaves byte-identically to today (#197's roster test stays green).
- A product with no `backlog_backend` behaves byte-identically to today: chunk 1 is a refactor.

**Inferred (mine, for the owner's veto):**
- **`external` wins over `backlog_service_repo`.** The product that prompted this cut over to Issues
  first, so its `backlog_service_repo` is still set, and the later act is the move to the external
  tracker. #197's precedence (a cutover beats a stale `markdown`) is the same rule: the later
  declaration wins. `backlog_service_repo` stays in the file as history and no backlog path reads
  it while `external` is declared.
- **Configuration is two flat scalars**, matching how the briefing's hot path reads state
  (`read_str_yaml_key`): `backlog_external_tracker` (required, the name shown to people and agents,
  e.g. `Jira`) and `backlog_external_item_url` (optional, a URL template with `{key}`, used to print
  links). No key pattern: `ids.is_pfx` already accepts `ABC-123`, so the change-fragment grammar
  needs no change.
- **No status map.** The close at merge is a step the Merge Flow tells the agent to take through the
  connector ("move ABC-123 to its done state"), so prawduct needs no map until the hook-side backend
  exists to use one.
- **The adapter CLI refuses every backlog op** while `external` is declared, with a stable code
  naming the tracker. Reads of the old GitHub cache are refused too: answering from a tracker that is
  no longer live is the defect #1327 reports.

**Tradeoffs accepted.** A `closes:` key in external mode is accepted unverified: the PR gate stays
offline and cannot ask Jira. It reports each key as owed at merge, so nothing reads as reconciled
that is not.

**Norms (governed_by), one disposition each:**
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

**Decisions made mid-build:** (none yet)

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
  - The owner answers `external` for `backlog_backend: external`, ahead of `backlog_service_repo`.
    A missing `backlog_external_tracker` is an advisory naming the key, not a crash.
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

### Chunk 4: the skill, the conventions, and the docs

- **Type:** cumulative-final
- **Deliverables:**
  - `plugin/skills/backlog/SKILL.md` routes three ways. The `external` route tells the agent the
    backlog lives in `<tracker>`, to use its connector, and to carry prawduct's taxonomy as the
    conventions page says.
  - new `plugin/skills/backlog/external-tracker.md`: how prawduct's fields ride in a tracker it
    does not own: `stage:`/`area:`/`effort:`/`impact:` as labels, `kind:` as issue type, `related`/
    `blocks`/`parent` as link types (with the direction to check for blocks), `closes:` keys at merge,
    and that a new requirement still goes to discovery before code.
  - `plugin/methodology/session-digest.md`'s backlog line ("routes on `backlog_service_repo`")
    names the backend instead (the digest's 10,000-character wall applies).
  - `plugin/docs/project-state-keys.md` and `plugin/templates/project-state.yaml`: `external`, the
    two new scalars and the precedence; `plugin/skills/pr/SKILL.md`, `report-bug`, `doctor` and
    `janitor` where they route on `backlog_service_repo`.
  - Change fragment with `closes:` for #1327.
- **Done when:** a search for the claim ("routes on `backlog_service_repo`", "two backends") across
  prose, tests and templates finds no stale sentence; `/prawduct:critic cumulative`.
