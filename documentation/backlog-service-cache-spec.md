# Backlog Service — Read-Through Cache (W1): Requirements & Spec

`status: draft v1 (2026-08-07) — owner design session. Combines requirements (the consumer
query inventory, §2) and specification (§3–§8) in one document deliberately: the consumers are
enumerable and small, so splitting them across two files would put the requirement and the
schema it constrains in different places. · source: owner design session · stage: requirements`

**Parent:** `documentation/backlog-service-prd.md`, `documentation/backlog-service-data-model.md`
(entities, IDs, `set-status`), `documentation/backlog-service-api-contract.md` (operation surface,
error vocabulary). This document specifies the **W1 read-through cache** those imply, and the
provider-neutral domain model it materializes. It references their entities rather than restating
them.

**Governing norms** — `.prawduct/artifacts/architecture.md` § Direction (*local-first*; *never
re-implements*; *never specific to Python*; *authority fails closed, advice fails soft*; *every
fact has one home*), `.prawduct/artifacts/data-model.md` § Direction (*derived views are
disposable and never authoritative*), `.prawduct/artifacts/nonfunctional-requirements.md`
§ Direction (*proportionality ratchets both ways*).

---

## 1. Why this exists

Seven backlog readers went dormant at the GitHub Issues cutover. Each announces its own
dormancy rather than reporting silently — that was shipped deliberately, and it is the correct
interim state, not a defect. The owner decision of 2026-07-19 was that every dormant reader is
served by **one persisted format** rather than each minting a bespoke projection and migrating
off it later. This document specifies that format.

The enumeration and count of dormant readers had one home while they were dormant —
`DORMANT_CHECKS` in `plugin/lib/backlog_probes.py`, which shrank as each reader landed. **Both it
and the advisory it fed are gone**, removed with the last restoration (W1 Chunk 06): a list with no
members is not a shorter list, and each restored reader now reports an unreadable store at the point
of use. §2 below remains the record of which consumers this work restored, which one still waits
(#529), and which stood down. Note that §2.1's "janitor checks 6 and 7 are retired, not restored"
was **narrowed in the build**: they are scoped to the markdown backend, where their subject still
exists, rather than removed — the retirement argument holds only once Issues is system of record.

## 2. Requirements — what the consumers actually query

*A persisted format's requirements are its consumers' future queries, elicited from those
consumers rather than inferred from the mechanism.* The seven are enumerated with file pins, so
this inventory is exhaustive rather than sampled.

| # | Consumer | Query it needs |
|---|---|---|
| 1 | ~~Critic backlog reconciliation walk~~ — retired 2026-11-10 with the Critic's backlog walk (#1128) — no shipped reader | all **open** items with id, title, body |
| 2 | ~~C-B1 missing metadata~~ — retired 2026-11-10 with the Critic's backlog walk (#1128) — no shipped reader | items **created since** a ref/timestamp |
| 3 | ~~C-B2 dedup evidence~~ — retired 2026-11-10 with the Critic's backlog walk (#1128) — no shipped reader | **count and ids by `area`** |
| 4 | ~~C-B3 missing hygiene step~~ — retired 2026-11-10 with the Critic's backlog walk (#1128) — no shipped reader | **open items by `area`**, joined to the changed-file set |
| 5 | ~~C-B4 dangling id~~ — retired 2026-11-10 with the Critic's backlog walk (#1128) — no shipped reader | **does this id resolve** — including through aliases, including dead items |
| 6 | ~~PR R-1 resolved items~~ — retired 2026-11-10 with the PR reviewer (#1129) — no shipped reader | same as #1 |
| 7 | `check-pr-hygiene`: closes/status disagreement | **status by id**, alias-resolving |
| 8 | Janitor: group by area | items grouped by `area` |
| 9 | Janitor: dedup candidates | **text search within an area** (the FTS requirement) |
| 10 | Janitor: stale items | open items not updated in >90d — from provider `updated_at` (§2.1) |
| 11 | Janitor: unstaged items | open items with no `stage` |
| 12 | Janitor: neglected hygiene | items in the `promoted` state whose owning chunk shipped |
| 13 | `revisit-due` probe | open items' block `revisit:` field (restored 2026-11-10 — see §2.1) |
| 14 | Janitor: dead whys (a session-start probe until 2026-12-24) | **id → is-dead**, alias-resolving |
| 15 | Janitor: stalled transitions (a session-start probe until 2026-12-24) | id → **live? + date floor**, from provider `updated_at` |

**The union is small.** Open-item listing with text; grouping and counting by `area`; id
resolution through aliases including dead items; text search scoped to an area; and two date
predicates. That is the whole schema surface. The cache does not need to
be elaborate, and it should not become so.

### 2.1 What the consumer pass found — restoring the cache is not sufficient

Three consumers are blocked on defects the cache does not touch, and two should not be restored
at all. **This is the load-bearing output of the requirements pass.**

**Design rule that resolves most of this: observable beats stored.** Where a signal can be
derived from something the provider or git already maintains, do not store a field for it — a
stored field can be forgotten, can lie, and needs a write path. This is the same reasoning that
chose `working-branch` over a stored claim timestamp (§3).

- **Consumer 10 (stale items) drops its stored dependency.** It reads `reviewed`/`added` today;
  the provider's `updated_at` is always present, free, and cannot be forgotten. Use it. The
  semantics differ slightly — `updated_at` moves on any edit, `reviewed` meant deliberate
  re-confirmation — and for a staleness *nag* the derived signal is the better of the two.
- **Consumer 15 (stalled transitions) likewise** takes its date floor from `updated_at` rather
  than stored metadata dates.
- **Ruling 2026-11-10 (owner): consumer 13 (`revisit-due`) is restored.** The retirement below
  rested on the Issues backend having no write path for `revisit:`; #564 shipped one
  (`backlog update --revisit`), after which open issues carried dated clocks nothing fired —
  #987's committed re-run date among them. The probe reads the field from each open item's block
  via `open_items`; it does not need, and does not use, a date query. The original reasoning is
  kept below as the record of why it was dark.
- *(Superseded 2026-11-10)* **Consumer 13 (`revisit-due`) is retired, not restored.** A query cannot substitute for it —
  `revisit:` encodes *"this exception was granted until date X"*, which is intent, not state, and
  two exceptions granted the same day with different clocks are indistinguishable to any
  age-based query. It is retired for a different reason: **exception clocks have already migrated
  to prose in the governing artifact**, walked by the janitor's Norm Health sweep.
  `nonfunctional-requirements.md`'s own live exception records the decision — *"That trigger is
  prose here and on the item, not a `revisit:` field, because the Issues backend has no write
  path for one"* — and notes `probe_revisit_due` "fires on dated values and is dark post-cutover
  regardless." It is a markdown-era vestige.
- **#529 (`promoted` has no Issues-backend equivalent) blocks consumer 12.** The status value
  the check keys on does not exist on this backend. This one is a real prerequisite.
- **Janitor checks 6 and 7 are retired, not restored.** Counting unstructured legacy items and
  proposing an `## Archive` split are meaningless once Issues is system of record — the
  janitor's own prose already says so. Restoring them would ship advice a reader could act on to
  no effect. Under the proportionality norm, removal is the default for a control with no
  remaining yield.

**Net: W1 restores twelve of the enumerated consumers; one (12) waits on #529; three (13, and
janitor 6/7) are retired.** Any plan claiming to "restore the dormant checks" without this split
is overstating.

**The write-path gap is no longer a W1 prerequisite.** An earlier revision of this document made
#550 (`refs`/`reviewed`/`revisit`/`closed-by` unwritable; see also #564 for `revisit`
specifically — the two may be duplicates and are worth a dedup pass) a hard blocker on the
strength of consumers 10, 13 and 15. Applying *observable beats stored* removes all three. #550 **landed 2026-09-01** (salvaged from
`archive/fix-backlog-block-field-writes` in the burndown), together with #564, so the block
fields are writable and the two are no longer a dedup question — both shipped. The **new
`affected` field (§3) has the same write path available to it**; nothing that exists today
waits on this.

## 3. Domain model — vocabulary

The cache schema is stated in **prawduct's** vocabulary, not the provider's. This is what lets
the ten restored consumers bind to prawduct semantics and never learn what GitHub is.

**Carried unchanged** from the existing model: `stage` (idea/research/requirements/design/ready),
`status` (submitted/open/in-progress/shipped/dropped), `kind`, `area`, `effort`, `impact`,
`source`, `added`, `reviewed`, `revisit`, `closed-by`, `related`, and the link edges.

**Decided this session:**

- **`impact` only — no `severity`.** `impact` subsumes it and additionally expresses the benefit
  of a new feature, which `severity` cannot. One axis.
- **No `size`** — duplicate of `effort`.
- **`kind` already carries** bug/feature/docs as an open soft enum. No new field.
- **`refs` splits into two fields.** Today `refs` is free text mixing governance artifacts with
  code paths and prose annotations, so it can never be matched against a changed-file set.
  - `refs` — governance artifacts: what governs this item, why it exists.
  - **`affected`** *(new)* — a structured path list, no prose. Annotations belong in the body.
    Consumers: 1 and 4.
- **`tags` added alongside `area`.** Not redundant: `area` is exactly-one and wired to the title
  by `normalize_title(title, area)`, the §1 prefix enforced since v3.2.7 — it is taxonomy, and
  it is what makes a list scannable. `tags` is folksonomy: open, multi-valued, per-team, and the
  place ad-hoc metadata belongs. Maps natively to labels on every candidate provider.
  - **Binding rule: nothing ever gates on `tags`.** No check, gate, or verdict may read them.
    That is what makes synonym drift (`perf`/`performance`/`speed`) harmless rather than
    corrosive, and it must be stated before someone builds a check on them.
- **`working-branch`** *(new)* — replaces the "claimed-by" concept. If populated, someone is
  working the item.
  - Chosen because **staleness becomes observable rather than stored**: the branch's last commit
    is the activity signal, so no claim timestamp and no expiry policy are needed. A merge makes
    the marker inert rather than clearing it — the item leaves ready-work on its status — which is
    what gives record-keeping at merge and close for free.
  - Provider-neutral by substrate — branches are git, which every backend shares, and
    `architecture.md`'s local-first norm already names the git object database as coordination
    substrate.
  - **Must mean a pushed ref.** An unpublished branch is an invisible claim, which fails at the
    only job the field has.
  - **Must name the repo.** `backlog_service_repo` can differ from the code repo.
  - Many items per branch is normal and expected (#612 and #614 shared one).

## 4. Identity and aliases

**No synthetic prawduct-native id is minted.** An earlier draft proposed one; it buys nothing an
alias chain does not. On a provider migration the new record carries the old id as an alias and
every historical citation — `(#614)` in a commit message, `#249` in the change-log — keeps
resolving.

Three rules:

1. **One id per item** — whatever the provider assigned at creation.
2. **An alias set that accumulates and never drops an entry.**
3. **All resolution goes through the alias table. Nothing parses an id string as live provider
   coordinates.**

Rule 3 is the actual defect found. `#618`'s block stores `related: [brookstalley/prawduct#249,
…]`. Parsed as owner/repo/number at read time, a migration must rewrite every edge and a missed
rewrite breaks the graph silently. Resolved through aliases, those strings keep working
untouched. Consumers 5, 7 and 14 all depend on this.

**Provider tagging is asymmetric:**
- **Live ref: untagged.** It inherits the product's configured backend; per-item tagging is
  redundant while one backend is configured at a time.
- **Aliases: tagged** (`github:brookstalley/prawduct#249`). After a migration a foreign-era id
  sits beside a live one, and `owner/repo#number` is **not** GitHub-unique — GitLab uses
  `group/project#123` and Gitea is GitHub-shaped by design. Those are precisely the self-hosted
  options motivating provider neutrality. Tagging aliases is what stops resolution degrading
  into shape-parsing, which rule 3 forbids.

The machinery already exists — `id_aliases`, the `id:PFX` alias label, and the label↔block
self-heal in `lib/backlog/core.py` — built for the markdown→Issues cutover. It needs pointing at
provider ids rather than legacy PFX ids.

**As built (W1 Chunk 04): the alias *table* is the cache's `item_alias`, and labels stay PFX-only.**
The asymmetry is deliberate rather than a partial job. A label is the *live* path's index — what
lets `core.resolve_ref` find an item by alias with one search against the provider — and a
hand-minted `PFX` has no other coordinates, so without a label it is unfindable. A **provider**
alias does have coordinates: it is a real `owner/repo#number` that `item_alias` resolves without
asking the provider anything. Minting labels for it would add a write path, a self-heal obligation
and a 50-character label budget to buy a second index over a set that is already indexed. So the
grammar for both spellings lives in `lib/backlog/ids.py` (`provider_alias`, `parse_provider_alias`,
`is_alias_token`) and the resolution — live id, then alias, then redirect, in a documented order
that is reported rather than guessed — lives in `lib/backlog/cachequery.py`. Rule 3 holds where it
matters: a stored citation resolves through the table, never by being parsed as live coordinates.

## 5. Cache semantics

- **A cache, never truth.** `data-model.md` § Direction: *derived views are disposable and never
  authoritative — no gate reads a view to reach a verdict.* Today's counts file already states
  the same: *a degenerate cache, subordinate to GitHub and never treated as truth.*
- **Therefore: W1 may never back a blocking verdict.** Satisfiable today — every one of the
  enumerated consumers is NOTE, WARNING or advisory level. Anything that later wants to *block*
  on backlog state must read the provider live. Without this rule W1 quietly converts a ratified
  norm into a violation.
- **Location: `<git-common-dir>/prawduct/`**, beside the evidence store and the counts snapshot.
  Never committed — so the merge-conflict problem that plagued `backlog.md` cannot recur; shared
  by every worktree of a clone; no `.gitignore` contract to get wrong; isolated between repos by
  construction. (Note `snapshot.py`'s docstring contemplates W1 as a *working-tree* SQLite file;
  this specification places it in `git-common-dir` instead, which also disposes of the
  content-borne-secret concern that motivated the remark.)
- **Zero cache-only fields.** Every domain field has a backend representation: `tags` → labels,
  facets → labels, structured fields → the body block, `status` → state/state_reason, `area` →
  the title prefix. `affected` and `working-branch` live in the body block.
- **The invariant: drop the cache, rebuild from the backend, compare.** Any difference is a
  cache-only field, which is data loss on rebuild.
- **That same test is the provider-adequacy test.** If the cache rebuilds completely from a given
  backend, that backend's mapping is complete. One invariant proves both properties; no separate
  portability suite is needed.
  - **Its reach is exactly the columns the cache holds, and W1 gave up one on purpose.** `tags` has
    no cache column (Chunk 04 — no consumer query reads it, so the no-dead-fields rule took it), so
    a backend unable to represent tags would pass the invariant. That is the accepted cost of not
    carrying a dead field, and it is small on this particular field: `tags` → labels is the mapping
    every candidate provider satisfies most trivially, and the live `--tag` filter exercises it end
    to end. The zero-cache-only-fields half above is untouched — a field the cache does not store
    cannot become a cache-only one.

## 6. Sync

- **Server-side `updated_at` watermark.** Fetch only items updated since the watermark and
  upsert. GitHub's REST issues endpoint takes `since`; JQL has the equivalent.
  **GitHub's `since` semantics, verified live against the backing repo (2026-08-07), not
  recalled** — the four answers this design rests on:
  1. **`since` filters on `updated_at`, not `created_at`.** In a probe window, 9 of 32 returned
     items had been *created* before the window and none had `updated_at` before it.
  2. **It is inclusive** (`updated_at >= since`): `since` set to an item's exact `updated_at`
     returns that item; one second later does not. So a re-issued query always re-reads the
     boundary item — the overlap margin below is belt-and-braces, not the only guard.
  3. **`since` and `state` are independent AND filters.** Same window: 24 open + 8 closed = 32
     with `state=all`. **A close is therefore only visible with `state=all`** — the sync query
     must not use the `state=open` default, or the bullet below is false and closed items keep
     a stale open row forever. This is the single most load-bearing fact in this section.
  4. **The list endpoint supports `ETag`/`If-None-Match`, and a 304 costs zero rate-limit
     points.** Measured from each response's own `X-RateLimit-Used` header, **with a positive
     control**: three unconditional 200s stepped it 134 → 135 → 136, and three conditional
     requests then held it at 136. Read the header, not the `rate_limit` endpoint — polling
     that reported `used: 0` for *both* arms of this experiment, which looks like a confirming
     result and is actually a dead instrument. The validator is **query-specific** —
     `(state, since, per_page, page)` each change it.
- **Timestamps come from server values, never the local clock.** Overlap the watermark window by
  a margin and make upserts idempotent, so an item updated at the boundary is re-read rather than
  missed.
- **The watermark lives with the cache**, uncommitted. Its absence means full sync, which makes
  rebuild the safe default rather than a special case.
- **Two different validators, and conflating them is a defect.** The list ETag above validates
  *the query*; `item.etag` (Data Model §6) validates *one item's endpoint*, and they are not
  interchangeable — verified live: a list ETag replayed against `GET /issues/{n}` returns 200,
  while that item's own ETag returns 304, and the list response body carries no per-item
  validator (only `node_id`, excluded as a dead read). **Sync therefore cannot populate
  `item.etag` from a list fetch and must not try.** Sync's validator belongs with the cursor,
  which is the thing whose identity the query has; `item.etag` is written by the decision-path
  read that actually issues a single-item request, and stays NULL until one does.
- **The no-op sync is free, and that is what the cursor-scoped ETag buys.** When a sync returns
  nothing new the cursor does not advance, so the next sync re-issues a *byte-identical* query,
  matches the stored validator, and gets a 304 at zero rate cost. Once items do come back the
  cursor advances, the query changes, and the next request is an unconditional 200 — the 304
  path is the steady state, not the general case.
- **No scheduled deletion sweep.** `since` catches closes — *given `state=all` above* — and
  closed ≠ deleted; only hard deletion and transfer-out are invisible, and both are rare. Owner
  decision — accepted risk.
- **Evict-on-410 is the one deletion signal, and it is not a sweep.** A `get` of a hard-deleted
  issue gets **410 Gone** from GitHub; the transport maps it to a terminal, non-retryable
  `not_found` (`details.http_status == 410`) and `get` evicts that one cached row. It reads
  nothing it was not already asked to read, so the no-sweep decision stands: a ghost nobody
  `get`s stays until a rebuild. A plain 404 is reported but never evicts — it also means "no
  access", which is not proof of deletion. An eviction that cannot run (store unreadable) is a
  warning on the `not_found` envelope, never a changed verdict.
- **A full-scan rebuild path still exists** for first build, schema change, and lost or corrupt
  cache. It is a rebuild path, not a deletion sweep.
- **W1 discharges #230.** `pick`'s ~12.4s full scan at ~6× the NFR floor is explicitly W1-gated;
  incremental sync is its fix. Rate accounting lands on #331 (the REST-point meter under-counts
  paged reads).

### 6.1 Local writes — the adapter mirrors its own mutations

Everything above reasons about **provider-side** drift: someone else edited an issue, and the
watermark finds it. The adapter's own writes are a second staleness source and a sharper one,
because the interval between the write and the read is a single agent's next command. **A
successful local write mirrors itself into the store.**

**This restates a property the parent corpus already asserted rather than adding one.** Data Model
§1 defines the cache as projecting "the same fields for the queries GitHub can't serve
*read-your-writes*", and NFR §4 prices lexical/fulltext `search` at zero GitHub cost on the same
stated grounds — "cache-served (read-your-writes; Data Model §6)". Read-your-writes is therefore
load-bearing in two parents, and W1 shipped with **no write-path coupling at all**: the store was
written by the `sync` op and the session-start warm, and by nothing else. #627 is that gap — the
whole session between a write and the next sync was a window in which the store answered questions
about a state the adapter itself had already changed.

The dangerous shape is not a slow answer, it is a **confident wrong one**: `cache-query resolve`
on an id filed ten seconds ago reports *no such item*, which the C-B4 dangling-id check reads as a
citation to nothing. Visible age does not save this — the store is honestly seconds old and still
wrong about the item the caller just created.

- **It costs no additional request.** `file_item` holds the `create_issue` response; `set_status`
  and `update_item` each close with `transport.get_issue(...)` before decoding. The authoritative
  post-write issue is already in hand at the moment the mirror needs it. An op that does *not*
  hold one does not go and fetch it (see the eligible set below).
- **Absorbed rows go through the same decode as a rebuild.** One issue is decoded by the same
  function a full fetch uses, so a mirrored row is what a rebuild would have written. This is what
  keeps the rebuild-equivalence invariant true rather than approximately true; a bespoke
  "just patch the status column" path would break it silently on every other column.
- **A mirror never advances the watermark, the validator, or the coverage stamp.** Coverage is a
  claim about the whole scope; one absorbed row is evidence about one item and about nothing else.
  A store that stamped fresh coverage after a single-item write would report an age it has not
  earned — and a store that *lies* about freshness is worse than one that is visibly stale, because
  the visible age is the only signal a consumer has.
- **A mirror never creates a store.** Absent store means absent, and the `unavailable` envelope
  (exit 6, "run sync") is the right answer. A store conjured by a write would hold exactly one item
  and answer `open-items` with it — an authoritative-looking answer that is wrong by 452 items,
  which is strictly worse than the gap it replaced.
- **A failed mirror warns; it never fails the write.** The remote mutation has already succeeded.
  A locked or corrupt store is a degraded local mirror, not a failed command, and reporting it as
  one would tell the caller to retry a write that already landed.
- **No store at all is silent, and that is a different case from a broken one.** A repo that has
  never synced has no mirror to degrade, and the condition is already reported — loudly, with the
  command that fixes it — at every read, which is where it matters. Warning again on every write
  would restate a known condition on a path where nothing is wrong and nothing is lost: the next
  sync picks the item up by watermark regardless. So an absent store, and an item outside the
  store's scope, both pass without comment; an *unreadable* one warns, because a store that answers
  reads and refuses writes is genuinely surprising.

**Eligible ops, by whether they change cached state** — the point of enumerating is that most of
the write surface does not:

| Op | Mirrors | Why |
|---|---|---|
| `file` | yes | creates the row |
| `status` | yes | `status`; also carries `merge`, which closes its source through `set_status` |
| `update` | yes | every writable column plus the derived alias index |
| `link`/`unlink` | `related` only | native `blocks`/`parent` edges are not cached at all; `related` is a body write |
| `import` | via sync | a bulk create with no single issue in hand — an incremental sync after the run, when a store exists |
| `reconcile-labels` | no | the alias index derives from the block body, not from the `id:PFX` labels this restores |
| `provision` | no | repo label definitions, not items |
| `comment` | no | the `comment` table was removed at schema v7 |

**A write outside the store's scope is not mirrored, and the store is what decides.** An id
carries its own `owner/repo` and `--repo` supplies only a default, so any single-id write can
target an item in a repo this store does not hold. The store holds exactly the repo named in
`backlog_service_repo` (§7, and the F4 disposition below rests on it), so mirroring a foreign item
would put a row in it that no rebuild would reproduce — breaking rebuild-equivalence and
un-vacuating the cross-boundary read F4 calls answered.

The check is made **against the scope the store actually holds** (its `cursor` row), not against
the invoking command's `--repo`. The two are usually the same and the difference is the whole
point: `--repo` names what this *command* is operating on, so a command run wholly against another
backlog would compare a foreign item to a foreign default, agree with itself, and write the row.
Asking the store means a caller cannot get this wrong by passing the wrong thing. A mismatch skips
silently — it is a correct write to an item this cache was never meant to hold, not a degraded
one, so it is not a warning either.

**The non-mirroring ops still drift one column, and it is the right trade.** `comment`,
`reconcile-labels` and a native-edge `link` all move the issue's provider `updated_at` without
changing anything the store projects, so the cached `updated_at` goes stale by that write. Two
consumers read it — stale-items (>90d) and the stalled-transition date floor — and both are
staleness *nags* whose whole point is coarse age. Mirroring for a column no other query reads would
spend the write path's simplicity on making a nag marginally less nagging; the next sync corrects it
for free. Named here rather than left to be rediscovered as a bug.

**What this does not cover, deliberately.** Foreign writes — the GitHub UI, another client, an
agent on a different clone — are still served by the watermark sync and disclosed by visible age;
nothing here changes that, and nothing here should, because the adapter cannot observe them at
write time. Backend races stay deferred under §7.

**No new security surface (Security Model F4/F5).** A mirrored issue is one this identity just
wrote and read back, into the same one-repo store F4's disposition already calls vacuous — the
fetching identity and the writing identity are the same actor in the same command, so nothing
here widens the fetch-time access boundary. The store's F5 classification (as sensitive as the
bodies it holds, uncommittable by location inside `<git-common-dir>`) is unchanged: a mirror
writes the same body a sync would have written moments later.

`[DECISION: mirror on write, rather than revalidate on every cache read | making `cache-query`
revalidate the way `pick` does would also catch foreign writes, but it costs a request per read in
a janitor sweep that issues several, and it would put a network dependency inside the one module
whose stated property is that it never touches the network. Our own writes are the dominant source
and the only one fixable for free | user can veto/override]`

## 7. Concurrency — local, and a first-class requirement

**Multiple agents across multiple worktrees of one repo is the normal case here, and collision is
likely rather than theoretical** (owner, 2026-08-07). The shared-cache location makes this a
design requirement, not an edge case.

- **WAL mode and a busy timeout are configuration, not race-solving.** Without them concurrent
  access produces lock errors and corruption, not a rare interleaving. Configure deliberately.
- **Shared, never copied.** `<git-common-dir>` is shared across worktrees by construction, so
  there is nothing to distribute. Copying per-worktree would give each agent an unclaimed view of
  the queue and *break `working-branch`* — the exact collision the field prevents — plus N
  watermarks, N syncs, N× API cost, and drift. (The `.env` analogy does not carry: `.env` is a
  working-tree file; this is deliberately outside the working tree.)
- **Claim visibility is the payoff.** Sharing is what makes multi-agent claiming work at all.

**Deferred, deliberately:** races *against the backend* — two clients racing a claim or an
update. `[DECISION: note backend races, do not solve them | no observed occurrence, and a control
with no named expected yield is the ratchet the proportionality norm exists to stop | revisit
trigger: an observed collision | user can veto/override]`

## 8. Provider neutrality — scope

`[DECISION: design so as not to preclude a second provider | the backlog's tight coupling to
GitHub is acceptable today but should not become structural, and the cache is the one place the
seam is free — after it, seven readers would bind to a provider-shaped schema | user can
veto/override]`

**This decision is "avoid precluding" — explicitly NOT:**
- not "implement multiple providers today" — no second adapter is in scope;
- not "keep `backlog.md` around forever" — the markdown backend's retirement is unaffected.

**It reverses a recorded position.** `lib/backlog/migrate.py` states that re-import into a
non-GitHub backend is *"out of scope"* and that the export is *"a backup/inspection dump, not a
queried lock-in schema."* That statement is superseded for the cache schema specifically; the
export format's scope is untouched.

**Where the seam is and is not.** `lib/backlog/transport.py` is already "the sole egress to
GitHub" with a `Transport` interface, but it abstracts *how* you talk (subprocess vs HTTP), not
*what about* — its vocabulary is `get_issue(owner, repo, number)`. The domain seam is one level
up, at the cache. Honest limit: `encode.py`, `issuefmt.py` and `ids.py` carry GitHub-shaped
assumptions that a second provider would still have to face. The free part is the cache schema's
vocabulary — which happens to be the part with ten consumers attached.

## 9. Dependencies and open questions

**Prerequisites** (§2.1): **#529** blocks consumer 12 and is the only hard dependency. **#550**
is *not* a prerequisite — *observable beats stored* removed all three consumers that appeared to
need it — but the new `affected` field needs a write path from the same family, so it is a
dependency of §3 rather than of the restoration work.

**Open:**
- Whether #550 and #564 are duplicates (both describe a missing `revisit` write path). Worth a
  dedup pass before either is worked.
- Whether `pick` writes the intended branch name or claiming happens at branch creation
  (recommendation: the latter; `pick` stays advisory, which leaves the pick-window race
  unsolved but visible as two branches on one item).
- Whether janitor checks 6 and 7 are retired by this work or by a separate proportionality sweep.
- The exact `since` semantics on **non-GitHub** providers — a design-time verification, not a
  recall. GitHub's are now closed: verified live 2026-08-07 and written into §6, including the
  `state=all` requirement that the no-deletion-sweep decision turns out to rest on.
