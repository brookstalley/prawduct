---
artifact: data-model
version: 1
depends_on:
  - artifact: product-brief   # prawduct has no product-brief.md; the purpose lives in documentation/purpose.md
last_validated: null
---

# Data Model

<!-- Prawduct persists development-process metadata only — no product data, no end-user data,
     no PII. The "entities" here are the governance stores the framework reads and writes across
     a session's lifecycle. This model describes what those stores are FOR and the invariants they
     must hold, not an exhaustive field dump (the code is the field-level source of truth). Where
     the intended design and the current code differ, the text says so. -->

## Design Intent

The data model exists to make one thing true: **governance verdicts are computed from an
append-only ledger of facts, never from mutable model-written state.** Five invariants carry that
intent. They are what we are building toward; a few are already fully realized, and the notes call
out where reality still lags.

1. **One source of truth: the evidence store.** Every gate verdict (Critic coverage, resolution
   status) is derived from facts in `evidence.jsonl`. Nothing else is trusted for a verdict.
   *Realized* for the Critic data plane (kernel v3). Test runs are indexed on the store as `test-run`
   facts while `.test-evidence.json` stays each run's primary record. The PR gate's verdict is
   composed Critic coverage over the same store; a `promotion` fact kind is reserved (intended).

2. **Facts are immutable and append-only.** A fact is never edited or deleted in place. State
   changes are expressed as *new* facts (a resolution fact supersedes a finding; it does not mutate
   it). This is what lets any worktree reconstruct the same verdict from the same log.

3. **Derived views are disposable and never authoritative.** `.critic-findings.json` and similar
   caches are regenerated from facts by code and may be deleted at any time without loss. No gate
   reads a derived view to reach a verdict — it reads facts. A view exists for human/agent reading
   speed, not for correctness.

4. **No model in the write path of a fact.** Facts are written by deterministic code
   (`critic-begin` writes the dispatch manifest; `critic-consolidate` writes the review/resolution
   facts). Model judgment enters only as *content inside* a reviewer's partial, which code then
   validates against the manifest before it becomes a fact. The boundary between "what a reviewer
   claimed" and "what the ledger attests" is code.

5. **Two stores, two lifetimes, deliberately split.** Shared, committed *answers* (what a team
   decided — `project-state.yaml`) are distinct from per-clone, gitignored *nags and caches*
   (`.advisories.json`, the evidence store, session state). A teammate's committed decision resolves
   an advisory for everyone; local nag state never pollutes the shared record. The evidence store
   stays per clone, but its review, resolution, disposition and chunk-imported facts are shared *answers* too:
   they travel as notes on `refs/notes/prawduct` (Evidence Store, below), never as a committed file.

## Direction

<!-- Ratified norms (2026-07-17). The descriptive Design Intent above motivates these; the entries
     below are their binding form. See docs/norms.md. -->

- **Governance verdicts on the Critic data plane are computed from the append-only fact ledger, never from mutable model-written state — no model sits in a fact's write path.** Facts are written by deterministic code; a reviewer's judgment enters only as validated content inside a partial that code checks against a code-written manifest before it becomes a fact.
  Why: the governed party must never be able to certify itself — deriving every verdict from code-written facts is what keeps model judgment out of the authority path and lets any worktree reconstruct the same verdict from the same log.
  Status: steady-state — scoped to the Critic data plane (kernel v3). Test verdicts are composed per declared command from `test-run` and `test-command-run` facts by `suite_ledger.compose` (#653, owner decision 2026-09-23; #1289, owner ruling 2026-12-02): the test-evidence freshness gate and the branch-run check ask it, and the worktree's `.test-evidence.json` is weighed among them as a whole-suite run. The inherited-baseline waiver (`evidence.newest_suite_run`, on the base tree and the reviewed one) reads the suite's `test-run` facts, and `evidence list` only displays them; PR-review evidence still lives in its own file. Extending the store to subsume the rest (reserved kinds `pr-review`/`promotion`) is design direction, not yet a ratified norm.
  Amended: 2026-11-10, owner ruling (`.prawduct/owner-rulings.md`): "yes fold PR reviewer in". `/prawduct:pr` dispatches no reviewer and nothing writes PR-review evidence, so the Status line's "PR-review evidence still lives in its own file" and the reserved `pr-review` kind describe nothing; `promotion` is the one reserved kind. The PR gate's verdict is composed Critic coverage over this store, so the PR boundary is inside this norm's scope rather than beside it. The Status line keeps its words.
- **Facts are immutable and append-only; a state change is expressed as a new fact, never an edit or delete in place.**
  Why: append-only history is what lets any checkout replay the same verdict from the same log — an in-place edit or delete would make the ledger unreproducible and a verdict unauditable.
  Status: steady-state.
- **Derived views are disposable and never authoritative — no gate reads a view to reach a verdict.**
  Why: a view (`.critic-findings.json` and kin) exists for human/agent read-speed and may be regenerated or deleted at will; letting a gate trust one would smuggle mutable, model-adjacent state back into the authority path.
  Status: steady-state.
  Rulings: none live. **[[regen-views-is-advice]] retired 2026-08-08 — subject removed, recorded here rather than deleted (GD4).** It extended this norm from who may **read** a view to what posture a view *writer* holds, for the one writer that existed. `regen-views` and the three views it wrote are gone; the build-plan `## Status` block that was the contested one is no longer state of any kind (Ruled 2026-10-24, below): chunk state is computed from facts, and `prawduct-hook plan status` is its view, which no gate reads. **This norm is strengthened rather than weakened by the retirement** — it now has no subsystem in which a governance-relevant derived view exists to be trusted. Its live subject is `.critic-findings.json` and kin, and the read-side rule below is unchanged. The writer-posture question returns only if a view writer does, and the sentence that answers it now sits on `architecture.md`'s side of the old collision.
  Ruled 2026-10-24 (owner, ruling D1 — `documentation/issues/1050-design.md` "Rulings recorded"; `documentation/issues/1050-requirements.md` DV3): **the `## Status` block is no longer hand-authored authoritative state; the governance event's review fact is the carrier.** A chunk is done when a `review` fact names it with no unresolved blocking finding and its anchor commit is in the branch's history, computed by `plan_status.chunk_states`; a chunk the plan will not build is declared in its frontmatter `dropped:` with a reason. DV3's why is preserved verbatim, and it is why the carrier is a governance event and not a commit: *"a chunk's last commit lands before its Critic pass and its reflection."* A commit marks the end of coding, not governance, so nothing here reads a commit as completion. What changes is only that a hand edit is no longer the carrier — the tick's roles (arming the gate, picking the current chunk, feeding advisory readers) were never a verdict. A live plan's ticked boxes are carried as `chunk-imported` facts (in memory until `doctor`'s import writes them), so no plan is reinterpreted. Extended 2026-10-27 by the owner's ruling on #1082 (https://github.com/brookstalley/prawduct/issues/1082#issuecomment-6456663316): a chunk is also done when a clean review fact that is a coverage edge has, in its own interval and on the branch's first-parent history, a commit whose subject carries the plan's scope and the chunk (`<type>(<scope>): … (Chunk N)`), though the fact does not name it. Touching a Deliverables path gives no such credit; a chunk whose commit does not name it still needs a review that names it. `methodology/planning.md` "Chunk state" states the rule.
  Departure, 2026-11-18 (#1199, builder-drafted; **confirmed by the owner the same day**, `.prawduct/owner-rulings.md`; the ruled wording above is left as ruled): `[DECISION: a merge in a clean edge review's interval also offers, for span credit, the first-parent commits of its merged-in side, unless that side's tip is on the plan base's first-parent history | a delegate's `(Chunk N)` commit merged `--no-ff` into the plan branch is that branch's own work, but sits on the merge's second parent, so the first-parent letter left the chunk open after a clean review (#1199). The ruling's reason — base merges and Deliverables paths certified work that was not the commit's — still holds: a base merge carries nothing (row C15) and credit is still subject-scoped to this plan's scope and chunk | user can veto/override]` Code: `plan_status._Spans`. Also from this change (#1191, inside the ruled letter): a verify-resolutions fact with no base commit takes its base from the review chain it extends, and every review on that line must itself be a clean edge.
  Narrowed, 2026-12-21 (owner ruling, `.prawduct/owner-rulings.md`): a merged-in side offers no commit the review's own `base_commit` already reaches, because the review began from that commit and read none of it. A side that forked earlier but was merged inside the interval still counts.
- **A governance document reaches a terminal state; it is never deleted. Archival records what became of it and moves it out of the live directory — and a live document always outranks an archived namesake.** Three rules, one norm, because they are only correct together: (1) a build plan ends in one of exactly two terminal states — *completed* (shipped) or *superseded* (stopped, descoped, absorbed elsewhere) — stamped into its own frontmatter AND moved under `archive/`; (2) every reader that scans `artifacts/` treats `archive/` as history, never as a live assertion, and prunes it at directory level rather than walking and filtering; (3) a reader resolving a document by *name or scope* searches live first, then archive, and a live file wins.
  Why: the framework had assigned these documents the wrong lifetime, and both halves of the mistake cost real work. Deleting a completed plan stranded the requirements, hazards and findings that lived only in it — every reference into it dangled *by design*, and an authoring discipline (the ephemeral-ref firewall) existed solely to cope. Keeping every plan forever in the live directory is the mirror failure: `artifacts/` stops answering "what is in flight" and becomes a pile that has to be read to be sorted, and the scan that walks it runs at every session start and every session end. Two terminal states rather than one is load-bearing: a plan whose work stopped can never be finished, so a lifecycle with only *completed* leaves exactly those plans sitting live and reading as active — which is the confusion the norm exists to remove, and it is the common case, not a corner.
  Scope: documents under `.prawduct/artifacts/`. It does NOT reach the append-only evidence store, which is governed by the immutability norm above — archival moves a *document*, it never rewrites a fact.
  Status: steady-state as of v3.2.8. Mechanism: `plan_archive.archive_plan` (stamp-then-move, refusing rather than half-completing), `plan_index.iter_scoped_plan_candidates` (directory-level prune, live-walked-first when the archive is included), `plan_index.unscoped_candidates` (the same prune on the cold path that publishes the plans that walk omits), `release_readiness._find_release_plan` (live, then archive).
  Retroactivity: **migrate**, not contain — and this is the departure from the backlog-title norm above, so the reason is recorded rather than assumed. Accumulated live plans reading as active IS the confusion, so a rule that only bound new plans would leave every existing repo in the state the norm exists to fix. `plan-backfill` performs the sweep mechanically off the change log's `release=` tags; **checkbox state is explicitly not a precondition and is not corrected on the way in**, which is what keeps the migration free of the judgment that would otherwise put a model in the write path of state the Stop hook's gates read.
  Ruled 2026-08-08 (owner, requirements v0.4): backfilling existing shipped plans is required for this repo and for consumers, not deferred to "from now on".
  Ruled 2026-08-11 (owner, in-session, v3.3.1 / #634), amending the Retroactivity clause above: **checkbox state IS a precondition of the mechanical sweep. It remains no precondition at all of an explicit `archive-plan <path>`.** (Carrier amended 2026-10-24, below.) The sentence it amends said "explicitly not a precondition" without qualification, and read against the sweep that is now false; the half about not correcting boxes on the way in is untouched and still holds on both routes. Engaging the stated why, which is what makes this an amendment rather than a reversal: the concern was **keeping a model out of the write path** of state the Stop hook's gates read, and that is preserved exactly — the new precondition is a deterministic count of unticked `## Status` items (`buildplan_refs.incompleteness_reason`), with no model anywhere in it. What the sweep now does with a plan it cannot evidence as finished is *decline and name the chunk*, which moves the judgment to a human and OUT of the write path rather than into it. The norm's own two-terminal-state reasoning supplies the escape hatch and is why this does not resurrect the failure that reasoning names: a plan that can never satisfy "all boxes ticked" was never meant to be archived *completed*, it was meant to be archived **superseded**, which only a human can name a reason for — so a plan the sweep declines is one command from its correct terminal state, not stranded live forever. Occasioned by a consumer repo (hallucinote) archiving a plan as `completed`/`released_in: v1.8.0` with two chunks unbuilt and still live: selection by change-log `release=` answers "did the scope ship", never "did the plan finish", and those come apart whenever a scope ships partially. That product had declined the identical proposal at two consecutive cuts and recorded the decline both times before the third went through — the cost of a judgement the tooling re-asks every release.
  Ruled 2026-10-24 (owner, ruling D1 — `documentation/issues/1050-design.md` "Rulings recorded"), amending the carrier of the 2026-08-11 ruling and not its substance: **the sweep's precondition is `plan_status.is_finished` — every chunk done or dropped — in place of the count of unticked boxes. An explicit `archive-plan <path>` still has no such precondition.** Still deterministic, still no model in the path; what the sweep declines is still one `--state superseded` from its terminal state. `unbuilt_at_archive` is stamped from the same answer.
- **Every issue written to the backlog store conforms to the issue standard's §1 title rules — on every write path, `file` / `update` / `import` / `file-upstream` alike. Where a source title does not conform, the agent rewrites it; a non-conforming title is not written.**
  Why: the title is the handle every later reader triages by, and a non-conforming one fails silently — it reads badly forever and nothing complains. The failure is proven at scale: a 396-item migration reached GitHub with parsed titles up to 2319 characters against a 72-character budget, and only the handful breaching GitHub's own 256 cap announced themselves. Enforcing at the write path is what makes the standard binding rather than aspirational, and the standard (`documentation/backlog-service-issue-standard.md` §1) stays the one home for the rules themselves — this norm binds *that* they are enforced, never restates them.
  Scope: the backlog adapter's write paths. NOT the markdown backend's hand-authored bullets, which are the *source* a migration scrub rewrites.
  Status: **steady-state** as of #614. Every write path refuses a non-conforming title: `file` and `update` through `core._title_refusal`, `import` through `migrate.preflight_titles`, which validates the whole corpus before its first write, and `file-upstream`'s send arm through `upstream.send`. The interim hand-conformance rule is retired — conformance now rests on a refusal rather than on the agent having read the standard.
  Retroactivity: **contain** — existing corpora are NOT migrated to conformance by this norm, and the containment boundary is the write path (everything written from here conforms; what is already stored does not change). Ref **#614**, whose scrub half is where retro-conformance would happen if it ever does. The reason it is contain rather than migrate is the standard's §1 altitude rule: a scrub rewriting titles item-by-item cannot see that three issues are one defect, so a bulk retro-conformance pass run before the dedup sweep's shared-root-cause question exists would entrench an over-split backlog — worse than the run-on titles it fixes.
  Mechanism: `issuefmt.lint_title` (`title-too-long` / `-too-short` / `-placeholder` / `-non-atomic`), blocking on every write path. Body lints stay WARN-only by the same ruling — a body budget blocking an edit to an unrelated field is the confirmation-fatigue shape `security-model.md`'s approval norm rejects.
  Ruled 2026-08-06 (owner): *"They must be EXCELLENT issue titles, always, whether migrated or created new or modified."* Superseded the standard's prior "WARN only, never blocks" posture, amended in §4 of that document.
  Ruled 2026-08-06 (owner), scope of the `update` path: **the refusal gates the title BEING WRITTEN, not the issue's resulting title.** `update <id> title=…` is refused when the new value fails §1; `update <id> status=shipped` on an issue whose *stored* title fails §1 **succeeds**, emitting a named non-blocking lint finding that says the title was not changed. Why, engaging this norm's own `Retroactivity: contain`: an **agent**, not a human, sits at this write — nothing automated calls `file`/`update` — so gating every field on the stored title would not block the ~11% of live issues predating the rule (20 of 180 measured 2026-08-06), it would make an agent silently **retitle** them to get past the gate, one at a time, as a side effect of archiving them, with none of the aggregate owner approval the import scrub preserves. That is retro-conformance by the back door, which this norm's Retroactivity line forbids, and §1's altitude rule says item-by-item rewriting is precisely how an over-split backlog gets entrenched.
  Ruled 2026-09-07, `file-upstream` is the fourth write path and is bound: the send arm refuses a non-conforming title before filing; the preview arm reports the same findings advisorily, because nothing is written there and an advisory finding is exactly what lets an author fix a title *before* approving it. Engaging this norm's why — the title is the handle every later reader triages by — the why binds *harder* here than in-repo: a non-collaborator filer cannot relabel or retitle after the fact, and the write does not come back. **One scope difference the refusal respects:** the upstream title convention is `[prawduct] <component>: <symptom>`, not §1's `area: summary`, so the area-prefix expectation does not apply to it; the budget, placeholder and atomicity rules do. This ruling widened the statement above from three named paths to four — the code already conformed, and the norm's text was describing the world before the path existed.
- **A fact written by a newer schema than the reader is surfaced as a loud block, never silently dropped.**
  Why: forward-incompatibility must be visible — silently skipping an ahead-of-schema fact would let a gate render a verdict on incomplete evidence.
  Status: steady-state. Mechanism: `evidence status` exit 2 (schema-ahead).
- **Two stores, two lifetimes: shared committed *answers* are kept distinct from per-clone, gitignored *nags and caches*.**
  Why: a teammate's committed decision must resolve state for everyone, while local nag/cache/session state must never pollute the shared record; collapsing the two would either leak local state into the repo or block a shared decision from propagating.
  Status: steady-state.
- **`backlog_service_repo` selects which backlog store is authoritative; once it is set, `.prawduct/backlog.md` is frozen history and no reader treats it as live state.** Readers reach the backlog through `/prawduct:backlog`, which routes on both sides of a cutover. A direct read of the markdown file is permitted only after checking the scalar and finding it **unset**, and only for detail the skill's views don't carry (full item bodies, for instance); writes never bypass the skill on either backend.
  Why: the markdown file survives the cutover intact, so every item archived at cutover still parses as open — a direct read answers with identical confidence whether it is right or months stale, and a confident wrong answer is indistinguishable from a clean bill of health. The gate, not a blanket ban, is the rule: banning direct reads outright would retire the janitor's full-body overlap read with no live replacement, which is the bespoke per-reader projection the read-through cache exists to avoid.
  Status: **steady-state** as of the 2026-09-16 Norm Health sweep — the condition this entry named for its own return was met and the entry had not been moved. It read "ratified but unenforced on `main` as of v3.1.1 … `backlog_service_repo` is read by no code and appears nowhere in `project-state.yaml` … returns to steady-state when v3.2.0 lands the adapter"; v3.2.0 shipped, the scalar is set in `project-state.yaml`, and 44 sites across `lib/` and `bin/` read it. Mechanism: the adapter routes on the scalar, `norm_probes` and `briefing` gate on it, `init_product._record_backlog_service_repo` writes it at onboarding, and `release_readiness` cites this Direction entry when it freezes the markdown file. The v3.1.1 text stood for roughly four releases after it stopped being true — a Status that names its own exit condition still needs a walker, and this sweep is it.
  Retroactivity: migrate — the reader inventory was swept across `skills/` and `lib/` at birth and every reader is gated (`lib/` probes and the briefing guard on the scalar; the Critic, PR reviewer, and janitor state dormancy). `skills/pr/SKILL.md` had overstated the rule as an unconditional ban and was corrected in the birthing changeset. No residual sites, so no tracking item.
  Ruled 2026-12-08 (owner, `.prawduct/owner-rulings.md` "#1327, revised: one selector"): **`backlog_backend` is the setting that selects the authoritative store; `backlog_service_repo` names the Issues backend's repo.** Unset, the selection is exactly this clause's: a repo set selects Issues, otherwise the markdown file. `backlog_backend: external` selects a tracker prawduct neither reads nor writes; there the markdown file is frozen history as this clause says, and the Issues cache is not live either, whatever repo is still set. Mechanism: `lib/backlog_selector.py` is the one owner of the answer; every reader asks it, and `tests/test_backlog_selector.py` fails on a direct read of either key. The clause's wording is left as ratified; this line carries the change (#1327).

## Entities

Prawduct's stores fall into three tiers: **ledger** (source of truth), **committed curated state**
(human/tool-authored, shared), and **ephemeral/derived** (per-session or regenerable).

### Tier 1 — Ledger (source of truth)

#### Evidence Store — `<git-common-dir>/prawduct/evidence.jsonl`

The append-only fact log. One JSON envelope per line. Lives *inside* `.git` (the common dir shared
by every worktree of a clone), so it is uncommitted by construction and shared across all worktrees.
An absent file is the empty store.

**Reach beyond the clone.** The kinds in `evidence.TRANSPORTED_KINDS` — `review`, `resolution`,
`disposition`, `chunk-imported`, `chunk-retracted` — are also written, as their store lines with the actor's locator fields
reduced (the worktree's basename, or `.claude/worktrees/<name>` for a harness scratch tree; no
session; never the path above it), into a note on
`refs/notes/prawduct` on the fact's anchor commit (a review's `head_commit`, or its
`dispatch_commit` for a dirty tree; a resolution or a disposition on the anchor of the review it answers; an import or
a retraction on the HEAD it was written at). `evidence ingest` appends note lines this store lacks, deduplicated by
`(kind, id)`, bounded to the branch's commits from the merge base unless `--all`; a schema-ahead
line is appended verbatim so the receiving clone blocks on it exactly as the writer's would.
`evidence sync` fetches, merges (`cat_sort_uniq`), ingests and pushes the ref. A note is a copy
and a locator: gates read only this store, and verdicts compose by the tree ids inside each fact,
so a clone that lacks a fact's tree reads that interval as a gap. The kinds that stay in the
clone that wrote them are `guard-refusal`, `test-run`, `test-command-run` and `session-start`.

| Field | Type | Purpose |
|-------|------|---------|
| `schema` | int | Envelope schema version (guards forward-compat; a record from a newer plugin is surfaced, never silently dropped) |
| `kind` | string | Fact namespace — `review`, `resolution`, `disposition`, `guard-refusal`, `test-run`, `test-command-run`, `session-start`, `chunk-imported`, `chunk-retracted` today; `promotion` reserved (intended) |
| `id` | string | Idempotency key, fixed at dispatch — re-running consolidation never double-appends |
| `ts` | string | ISO-8601 UTC |
| `actor` | object | `{session, worktree, plugin}` plus optional `branch` and `build` — provenance: which session, which worktree, which plugin version and build wrote it. `branch` is omitted (never null) on a detached/unreadable HEAD; it exists because the worktree path alone cannot say whether a tree was disposable (#648), and a reader cannot probe a tree that is usually already deleted. `build` is the plugin checkout's commit sha (12 hex), with `+dirty` when the plugin tree has uncommitted or untracked changes; omitted (never null) when the plugin is not a git checkout (a marketplace install, which its released `plugin` already identifies) or git fails. It exists because every dev build of one version shares `plugin` (#1086) |
| `body` | object | Kind-specific payload (see below) |

- **Review fact `body`** — the tree interval reviewed (`base_tree`/`head_tree` and their commits),
  `mode`, `stage` (`inner` | `boundary`, derived once at dispatch from the mode's interval; null on a
  fact consolidated from a manifest written before the field), `roster` (roles + models),
  `files_reviewed`/`files_changed`, `chunks[]` (the build-plan chunks this review **names**, each of which it certifies (as it
  does an unnamed chunk a scoped commit subject in its interval names), in plan order — declared at dispatch with `critic-begin --chunks`, or the code-derived
  proposal when omitted, in which a path proposes a chunk only while every earlier open chunk is
  proposed (#1198); ST8 of #1050), `chunks_proposed[]` (that proposal, recorded beside the
  declaration so an edit to it is visible on the record, never silent), `chunks_declared` (bool:
  whether `--chunks` was passed) and `chunks_evidence` (per proposed chunk `{paths[≤3], paths_more,
  commits[≤3]}`: what named it) — both optional, added 2026-11-23 (#1141), read for the route a
  `done` row prints and by the bug-report intake. `chunks_declared` also decides state when `chunks` is empty:
  `true` there is `--chunks none`, and the fact certifies nothing (`plan_status.declares_no_chunk`, 2026-12-17); `chunk` (on facts written
  by v3.8.1 and earlier only — `chunks[0]` or null, or alone on a fact from before `chunks`; new facts
  omit it, and `plan_status.fact_chunks` is the reader rule for both), `findings[]` (each with a
  stable `fid`, `goal`, `severity`, `title`, `recommendation`, and — on a test-failure finding —
  `failed_tests`, the ids it rates, omitted when none; `check`, the slug of the control it is a
  firing of (#548), absent when it is a firing of none; optionally (#847) `scope`
  (`instance`|`class`|`none`), `closure` (one sentence: the property that decides a class's
  membership) and `members[]` (`{id, site, note?}`, ids unique within the finding) — each absent
  when the reviewer gave none, and a malformed part dropped at consolidation, never refused),
  `counts`, `verifies` (a `verify-resolutions` pass only: the id of the review it anchored to,
  which every reader walking from a pass to its review follows; absent on a fact from a plugin
  version before the field, which older clones keep writing, and such a fact links by tree. A
  present value that does not resolve links to no review, never to the tree's: one that is not a
  non-empty string, one naming the pass itself, one whose review's `head_tree` is not the pass's
  `base_tree`, and one naming no review this store holds (when shaped like a review id, perhaps
  another clone's not yet synced). A pass with no usable `base_tree` links to none either way), and
  `observations[]` —
  what an inner-stage pass DEMOTED, each with an `oid`, `goal`, `title` and
  `recommendation` and no severity. A `verify-resolutions` pass keeps only observations whose
  `about: {review_id, fid}` names the finding or observation whose fix they judge; it counts the rest
  in `observations_dropped` (absent when none), so "noticed nothing" and "everything dropped" stay
  distinguishable. **A paired round (#1355)** carries a `native` block — `state` (`rated`,
  `unrated`, `unread`, `refused`), `closed_by` (`list`, `list-refused` with `unrated_reason`,
  `no-run`, `timed-out`, `closed-early`, `no-wait`), `rated_blocking`, `rated_observation`,
  `duplicates`, `waited_seconds`, and on a verify pass `observations_dropped` for the native
  observations it dropped. A native item rated BLOCKING is a `findings` entry with `source:
  native`, its `native_index`, `rating` and, when it rates a lower Critic item higher, that item's
  id as `duplicate_of`; it gates and resolves like any other. A native observation is an
  `observations` entry with the same keys. A Critic entry the native review rated too carries a
  `native` list of `{index, rating}`. An observation is data *about* the
  review, not a finding *in* it. It never reaches `counts`, composition walks
  `findings` alone, and so no gate can read one. What it buys is an id the builder can answer
  against, so declining an observation stops costing the reasoning — before it had one, the only
  discharges were to FIX it (moving the tree, buying a round) or to say nothing. The two id
  namespaces are disjoint (`R-1` against `O-1`), which is what lets one join key address both.
  **`record_lint` (old facts only):** a fact may carry a copy of its dispatch manifest's
  `record_lint` block (per-check results and counts). New facts omit it, since no reader took it
  from a fact and every gate parsed it (owner ruling, 2026-12-25, `.prawduct/owner-rulings.md`; #1398).
  Nothing rewrites the old ones, so a reader tolerates both shapes and may depend on neither. What a
  check found stays queryable: a result the review recorded is a `findings` or `observations` entry
  with `source: record-lint` and the check's slug in `check`, kept when a reviewer raised the same
  thing. A check that gave no answer has the `source` and no `check`, because it did not fire. An entry
  on an older fact names its check only in its title. A check that found nothing, or a result a verify pass dropped, leaves
  no trace on the fact.
  No envelope `schema` moves: the field was optional and unread, so a reader of either version
  answers the same with or without it, while a bump would make every older plugin block on new facts.
  `duration_seconds` is the reviewers' own **estimate** (the slowest partial's), never a clock.
  **`dispatched_at` (optional, UTC ISO-8601)** is the clock: the stamp `critic-begin`'s dispatch
  mark recorded, read by `critic-consolidate` when it mints the fact (`review_dispatch.peek`, the
  same tree check the ledger append's `consume` makes, clearing nothing — the fact is minted
  before the ledger append consumes the mark). The interval ends at the fact's own envelope `ts`,
  and `review_dispatch.fact_interval_seconds` is its one reader, which carries the plausibility
  bound. **Absent means NOT MEASURED**, never zero or null: a fact minted before the key existed,
  or from a review that was not marked, is estimate-only, and every consumer
  (`coverage.count_branch_rounds`, which the `uncovered:` gate's round tally renders) counts the
  clocked and estimated rounds apart and labels the estimate as one. No envelope `schema` moves:
  the key is additive, and absent is a valid, meaningful state.
  `[DECISION: 2026-09-25, #882, owner ruling (option 1): the dispatch clock rides the review FACT
  body, not only the ledger | the evidence store is shared by every worktree of the clone while a
  ledger is per worktree, so a tally joining facts to the ledger at read time (option 2) sees only
  its own worktree's rounds and undercounts delegated or parallel work. Only the start stamp is
  stored: the end is the envelope `ts`, so a stored "measured seconds" would be a second copy of
  a number two stored stamps already determine | owner can veto]` Authority sits outside this
  artifact, in `build-plan-review-friction.md` § Owner rulings.
- **Resolution fact `body`** — points at the finding it resolves (`{review_id, fid}`), the
  `disposition` (`fixed` | `waived`), the `verified_by` review that attests it, the `at_tree` it was
  verified against, and a `rationale` (required for `waived`). A `fixed` resolution of a finding
  that recorded `members` also carries `members[]` — one `{id, disposition: fixed, evidence?}` or
  `{id, disposition: waived, rationale}` per recorded id — and is appended only when it answers
  every id; otherwise `critic-consolidate` appends NO resolution fact (the finding keeps blocking,
  exactly as when it is left out) and its `NEXT-ACTION` names the unanswered ids (#847 D2).
  Withheld rather than marked partial because `coverage_algebra.resolution_index` lifts on any
  `fixed` fact, so a partial marker would open the gate under an older plugin. A resolution originates from a
  `verify-resolutions` review, or is an inherited-baseline waiver: `critic-consolidate` writes one in
  any mode for a BLOCKING finding of the review it consolidates when the newest `test-run` on the
  merge-base tree lists every id in the finding's `failed_tests`, with `disposition: waived`,
  `verified_by` that same review, `origin: inherited-baseline` and `base_run` (that run's fact id).
  The merge-base must be before the reviewed work — not the moving `HEAD~1` fallback, an ancestor
  of the review interval's base commit, and a tree other than the reviewed one — and the reviewed
  tree's own newest run must list every failure (its 100-id cap fails closed), each failure the
  base did not have named by a BLOCKING finding left unwaived. Either way it must reference a
  finding already in the store (fail-closed). **`origin` has one reader**,
  `dispositions.resolution_detail_index`, which reads an inherited-baseline waiver as its own
  state (`waived-inherited`): the census and `review-stats` count it apart from a judged waiver,
  and the derived findings cache reads the review's waivers from the store through it, so every
  clone renders them alike. The gate reads it as `waived` (`coverage_algebra` reads only the
  disposition). It may
  instead confirm an observation fix: `fid` then carries the observation's `O-n` id (the slot a
  disposition already uses for one; `R-n` and `O-n` never collide), and only `fixed` is accepted.
  No gate reads it, because no gate reads observations.
- **Disposition fact `body`** — the builder's answer to a finding that was *not* fixed: the target
  (`{review_id, fid}` — a finding's `fid` **or** an observation's `oid`, the one widening the
  additive-first norm sanctions), an `action` (`accept` | `file` | `fixed`), a `reason` (accept),
  `backlog_id` (file) or `paths` (fixed — refused on any judgeable path, so it can never claim a
  review nobody ran), and an `owner_ruling` (required to accept a BLOCKING finding). Field named
  `action`, not
  `disposition`, because that word already carries two other vocabularies here — release scope
  (`ships`/`withheld`) and resolution (`fixed`/`waived`). **A disposition never resolves anything:**
  gate composition filters on `kind` before reading a body, so a BLOCKING finding stays blocking until
  a real resolution lands. Written by the builder via `prawduct-hook disposition` (validated join, no
  reviewer in the loop); a changed answer is a newer fact under the id
  `disp:<review_id>:<fid>:<seq>:<tag>`, where `seq` is one above the greatest the finding's history
  holds and `tag` is the first 12 hex characters of SHA-256 over the canonical body. A finding's
  winner is its answer with the greatest `(seq, id)` (`dispositions.answer_key`), never the
  last-recorded by store order, so every clone holding the same facts shows the same answer: one
  given after seeing another outranks it on any clock, two given without seeing each other are both
  kept and ranked by id, and the same answer at one `seq` is one fact. Ids from before the tag
  (`disp:<review_id>:<fid>:<n>`) still read; an id that does not parse ranks below every one that
  does. **Droppability:** a disposition sits on no coverage path, so the store's reachability rule
  cannot speak to it — a disposition fact is droppable exactly when the review fact it targets is,
  and never on its own. Compaction that violated this would silently un-answer a finding; minting
  `seq` from the greatest held, never from the count of surviving history, keeps a new answer above
  the one it supersedes after a superseded line is pruned, and it steps past every `seq` already
  held, so a live id is never recycled.
- **Guard-refusal fact `body`** — that a **pre-dispatch guard** fired: a control that declined to
  spend something (a reviewer, a build) *before* spending it. Carries the `guard` name (the grouping
  key every yield query groups on, and the authority even if a caller's body offers its own), the
  `interval` it judged, and whatever that guard needs to answer its own yield question later — for
  `critic-dispatch-free-interval`, the `free_files` it waved through plus `mode`/`scope`/`chunk`/
  `branch`. The other two `critic-begin` exit-3 answers, `critic-dispatch-nothing-to-verify` (a verify
  pass over an unchanged tree) and `critic-dispatch-head-covered` (a `chunk`/`final` whose last review
  covers HEAD), carry `mode`/`scope`/`chunk`/`branch`/`dispatch_commit`: every exit 3 records one.
  `critic-dispatch-stale-evidence` (exit 7, a `verify-resolutions` refused on stale or red saved test
  evidence) carries `mode`/`branch`, the freshness verdict's prose as `verdict`, and `reason` from its
  closed set `running` | `interrupted` | `failing` | `degraded` | `not-current` — the state
  `gates.suite_remedy` reads off the record, the same reading that picks the remedy printed beside it. `critic-dispatch-credential-shape` (exit 9, a `cumulative` refused on a line the PR's credential check would refuse) carries `mode`/`branch` and the count of such `lines`, with `reason` `credential-shape`; the lines themselves are printed, never recorded. The PR gate's two guards are recorded the same way, a refusal declining to open a PR rather than to dispatch: `pr-hygiene` (reason the result's name: the refusing `credential-shape`, with file, line and shape class, never the matched text; or a warning that found something and declines nothing, `closes-unresolved` | `closes-still-open`, with its ids — an `unchecked` or information result records nothing) and `pr-body-template` (`missing-template-lines` | `ambiguous-template`). **The interval is nested under `interval`, never spread to the body's top level**, which
  is where a coverage edge carries `base_tree`/`head_tree`: one level down, no reader walking bodies
  for edges can mistake a refusal for one. **This kind is purely observational and CANNOT become
  authoritative** — composition derives edges from `kind == "review"` alone, so a refusal contributes
  neither node nor edge and can only ever coexist with a verdict, never produce one. It exists
  because `nonfunctional-requirements.md` requires a control to emit its expected yield observably;
  a guard whose only output is stderr can never be measured, and therefore never retired.
  **Droppability:** a refusal sits on no coverage path and targets no other fact, so it is droppable
  at any time — dropping one loses a data point about the guard's yield, never a governance answer.
  Nothing drops one yet: the store has no compaction (#953 measured this kind and session-start at
  0.27% of a real store's bytes; the `oversized-evidence-store` advisory surfaces growth instead).
  Written by `evidence.append_guard_refusal`, the one sink for the whole class (#596).
  **Stop-hook blocks ride this kind** rather than one of their own, because a Stop gate is a control
  like any guard and #563's owner decision (2026-09-30) asks for one firing shape across the class:
  one fact per gate that blocked a Stop, `guard` = `stop-gate:<gate id>`, with `gate`, a `stop` id
  shared by the facts of one Stop, and `co_gates` (the others that blocked it). A blocker carrying no
  gate id records as `unattributed`. A deferred gate records nothing, since it did not block. Written
  by `evidence.append_stop_block`.
- **Chunk-imported fact `body`** — that a build-plan chunk's completion was **imported from a
  legacy `## Status` tick** rather than evidenced by a review (MG2 of #1050; owner ruling D1,
  2026-10-24). Carries `scope` (the unit), `chunk` (the id as the plan spells it), `source`
  (`status-box` — the only value today) and `imported_at`. Written by `prawduct-hook plan
  import-status --apply`, code-reading the box with no judgment in the path; `plan_status.
  chunk_states` counts it as `done` and tags it `imported` in every rendering, so history is not
  rewritten and no gate loses its answer at cutover. Until a plan's block is imported, the same
  reader derives the identical answer from the boxes in memory and writes nothing. **This kind is
  observational for coverage** — it spans no trees and contributes neither node nor edge to
  composition — but it is **authoritative for chunk completion**, which is a plan-progress answer,
  not a coverage verdict. **Droppability:** it sits on no coverage path and targets no other fact,
  yet dropping one un-completes a chunk and re-arms the plan it belongs to as unfinished, so it is
  droppable only once the plan it names is archived — the archive renders its own history and
  reads no facts. Nothing drops one yet (no compaction).
- **Chunk-retracted fact `body`** — that one fact's certification of one chunk is **withdrawn**
  (#1072): a review that named a chunk nobody built certified it, and a fact is never edited, so
  the correction is a new fact. Carries `scope`, `chunk` (the id as the plan prints it),
  `fact_id` (the `review` or `chunk-imported` fact withdrawn), `reason` and `retracted_at`.
  Written by `prawduct-hook plan retract` behind `plan_status.retraction_target`'s check;
  `plan_status.chunk_states` then skips that one (fact, chunk) pair — the fact's other chunks stay
  done, a later fact naming the chunk certifies it again, and the open chunk's `reason` quotes the
  retraction. It can only reopen a chunk, so it needs no authority beyond its reason; an entry
  missing its fact id, chunk or reason withdraws nothing. Observational for coverage, like an
  import, and transported. **Droppability:** dropping one re-certifies a chunk, so it is droppable
  only with the fact it withdraws, or once the plan it names is archived. Nothing drops one yet.
- **Session-start fact `body`** — empty: the envelope (`ts`, `actor.session`, `actor.plugin`) is the
  record. One per session boundary (startup or `/clear`; a resume, compact or fork is a continuation
  and records none), written by `evidence.append_session_start` from `cmd_clear`. It is the
  denominator that turns a count of Stop blocks or guard firings into a per-session rate. No gate
  reads it, and it is one of `evidence.OBSERVATIONAL_KINDS`. **Droppability:** droppable at any time
  — dropping one undercounts sessions, never changes a governance answer. Nothing drops one yet (#953).
- **Test-run fact `body`** — one recorded suite run (#653): the `tree` it met (as `capture_tree`
  returned it just before a live run started — a run records no fact when that capture failed or
  when `gates._test_evidence_tree_valid` cannot confirm the tree held until it ended — or at ingest
  for `--from-junit`), `passed`/`failed`/`skipped`, `duration_seconds`, `source` (`run` | `from-junit`),
  `head` (the commit checked out, omitted on an unborn branch), `attempt` (the record attempt its
  `test-command-run` facts also name, so `tools/measure-test-runs.py` counts the two as one run; no
  gate reads it), `degraded` when the run reported itself so, and `failed_tests` (the evidence record's failing ids under its 100-id cap, omitted when
  none). With the `Test caching` switch on, a whole-suite run whose report carried the runner's cache
  verdict (`docs/test-report-contract.md` § Cache verdict) also holds `cache_judged: true` and
  `uncacheable`: `[{kind, site, scope, count, tests}]`, at most 50 causes and 5 test ids each, with
  `causes_left_out` (causes past the cap) and `values_dropped` (property values a check refused: a
  token, or an id naming no test) when either is non-zero, and `unjudged` with `unjudged_tests` (tests a judged suite left
  unjudged) when there are any. Never on a degraded or narrowed run. Absent `cache_judged`
  means no data; an empty `uncacheable` means zero undeclared causes. A `--narrow` fact (#1277)
  carries `narrowed: true`, `cleared` and `ran_at` instead; only an older plugin reads it, and
  this one reads the narrowed `test-command-run` fact written beside it. Written by `test-evidence record` through `evidence.append_test_run` — never by a
  restamp, which measured nothing, nor by `--from-counts`, which has no tree. Two readers decide
  anything by it (`evidence list` only displays it). The suite composition
  (`gates._suite_composition`, through `suite_ledger.compose`) lets a run recorded from
  another branch or worktree vouch for a tree judgeably identical to the one it met, weighed with
  this worktree's own record and the command runs; among the candidates, the newest run that met
  the tree decides it. `evidence.newest_suite_run` finds the newest non-narrowed run on a tree: on the
  merge-base's tree its `failed_tests` are what an inherited-baseline waiver may cover, and on the
  reviewed tree they must all be accounted for. **Observational to the coverage data plane**: composition never reads
  it, and it is one of `evidence.OBSERVATIONAL_KINDS`, which the verdict cache's key leaves out.
  **Droppability:** coverage-neutral, not freshness-neutral — `gates._suite_composition` reads it,
  and among the candidates the newest run that met a tree decides it, so dropping one can flip a
  freshness verdict (#953). Nothing drops one today.
- **Test-command-run fact `body`** — one run of ONE declared test command (#1289; design and its
  consumers' questions: `test-evidence-ledger-design.md`). A kind of its own because every
  `test-run` reader takes a fact as the whole suite: an older plugin keeps this kind and never
  vouches from it. `command_id` (the first 12 hex of the SHA-256 of the command as declared, or
  `default` for the interpreter fallback), `command` (that text), `tree` (as for `test-run`; omitted
  when the run met no tree), `head`, `passed`/`failed`/`skipped` (that command's report alone),
  `tests_seconds` (the sum of its per-test times), `wall_seconds` (measured around a run the
  recorder executed; absent on an ingest), `source`, `degraded`, `failed_tests` (ids under
  the 100-id cap, omitted when none; a retry-pass is an `r` in the results file), and what the
  runner's cache served of the run: `cache_served` and `cache_ran` (integers) and
  `cache_time_served_seconds`, present only when every suite holding tests in its report is judged
  and carries the counts (`caching_switch.cache_share`; testament from v0.103.0) and the run is not
  degraded. Absent means no data, never zero; read by `tools/measure-test-runs.py`. `tests` points at the per-test
  results: `{manifest, results, count}`, two SHA-256 addresses of gzipped canonical JSON under
  `<git-common-dir>/prawduct/test-runs/` — the manifest `{v, ids, files}` (sorted ids, each one's
  repo-relative file or null) and the results `{v, manifest, columns, outcome, seconds}`, aligned to
  it, `outcome` one code per test (`p` pass, `f` fail, `e` error, `s` skip, `r` passed on a retry
  within the run). A file missing or not hashing to its name is no data; `tests` is absent when the
  report's cases do not account for its counts. Written by `test-evidence record` for each declared
  command whose report it read (`--command` records one alone), beside the suite's `test-run`
  fact; `attempt` names the record attempt that wrote it, as the worktree's record does. Read by
  the suite readers through `suite_ledger.compose`, the one place a suite verdict is derived:
  `gates._suite_composition` (behind `tests_are_current` and `suite_vouches_for_tree`) and
  `gates.branch_run_vouching` decide per declared command, newest run that met the tree first, a
  whole-suite run answering for every command, and the suite vouches when every command does. A
  fact with no `tree` is weighed on its commit and branch as "cannot tell": refused, it denies;
  green, it proves nothing. The worktree's record is one candidate among the facts (the
  `session` answer is asked only when no command's deciding run is refused), ordered by the run
  whose counts it carries — `run_timestamp`, which a restamp writes and carries forward with the
  run's `attempt`, else `timestamp` — and wins a tie in one second, except for a command a fact
  of its own attempt can speak for (one naming a tree, or a tree-less one weighed there) — and
  only a record that landed: a void or an attempt in flight names no attempt and denies every
  command. A `--command` attempt voids its own command instead: a marker under
  `<git-common-dir>/prawduct/command-attempts/<worktree>/<command_id>.json`, written before the
  run and removed when its fact lands (a whole record removes them all), which the gates read as
  that command's newest, refused run. Consolidate's `_stale_test_evidence` counts the fact as
  evidence a suite exists. A **narrowed** fact (`narrowed: true`, and `ran_at`, when the run began)
  is a `record --narrow` report of one command (`--command`, or the only one declared; with
  several and none named, none is written), and is never a base: on the target tree, a command's
  narrow runs begun no earlier than its base overlay it per test, the latest result winning; a
  test that failed there and then passed is flaky, judged by `flaky_policy` (`block` keeps it
  failed; `warn` passes and names it); an id outside the base's manifest is reported, its pass not composed and its failure denying
  the command; a rerun refused for more than its failures (`degraded`) composes no pass, though
  its failures deny;
  a base with no readable results takes no rerun's pass, though a red rerun still denies it, and
  with no base on the tree a red rerun still decides its command, refused. It also answers a fix round
  (`gates.fix_round_clearance`, design L6): `verify-resolutions` dispatches over a stale suite when
  every command's newest whole run on this branch names its failures, each command's own narrow
  runs that met the current tree are green and passed all of that command's failures (another
  command's pass of the same id reruns nothing; a command no longer declared is ignored), and
  every test file changed since (one any manifest lists, or under `tests_dirs`) is in their
  manifests; a changed test file no manifest maps refuses. The PR gate never reads it. **Retention** (design L8): after each record the
  recorder prunes the per-test files (`suite_ledger.prune_sidecars`, best effort, a failure a
  note): a results file is kept while its fact is the newest whole run or the newest narrow run
  of its (command, branch) and that branch still exists, or was recorded within `RETENTION_DAYS`
  (30), and a file written
  within that window is kept whatever names it; a manifest while a kept results file names it.
  An unreadable or unknown file is left alone, and nothing is pruned while the store holds a
  newer plugin's facts. A pruned file reads as no per-test data, so a replayed verdict can only
  read staler. The facts are never touched; the store's size probe and `evidence status` report
  the directory's size. **The Critic's slow-test line** (design L9): `critic-begin` names on the
  manifest (`slow_tests`, at most ten, `slow_tests_left_out` past them) and in its `signals`
  line, as `test-economy:` evidence ("slow tests in changed test files": by file, since which
  test functions a diff changed needs a parser per language), each test in a file the reviewed
  diff changes whose time in
  its command's newest whole run on the branch with readable files is over one second or in that
  run's slowest decile (`suite_ledger.slow_changed_tests`); with none, nothing. Advice: it
  refuses nothing. **Observational to the coverage data plane**, one of
  `evidence.OBSERVATIONAL_KINDS`, and never transported.

**Tree-keying (the load-bearing idea).** Facts reference git *tree SHAs*, captured via a temporary
index that never touches the session's working tree or real index. Because a verbatim commit
preserves its tree, a fact recorded before commit still vouches for that tree from any checkout — so
the verdict is reproducible across worktrees and across time, not tied to a mutable branch pointer.

#### Governance Ledger — `.prawduct/.governance-ledger.jsonl` (gitignored)

Append-only telemetry of governance events (a consolidated review anchors a `review.critic` event
here; on a development build, a paired native review records a `native.review` event, counts and
range only — `plugin/docs/governance-telemetry.md`). Distinct from the evidence store: the ledger is *observability* (what happened, for
telemetry), the evidence store is *authority* (what the gate trusts). Intended to stay a
thin event trail, not a second source of truth. It is not an audit trail: it is per worktree, and it
holds no finding's outcome. The `resolution` and `disposition` facts that discharge a finding live
only in the evidence store, and `prawduct-hook render-dispositions` shows them (#606).

**`dispatched_at` (optional envelope key, UTC ISO-8601).** Present on a `review.*` event whose
dispatch was marked before the reviewer was spawned — `prawduct-hook pr-review-dispatch --begin`
for a `review.pr`, `critic-begin` itself for a `review.critic`; written at append from a per-clone
marker, once, never edited. A `native.review` event takes it from the dispatch stamp `critic-begin`
wrote into the native review's sidecar, which is the same code clock. It exists because the
envelope's `duration_seconds` is **self-reported by the reviewing model** — a recollection, not a
clock — and a performance target stated against an estimate is a target stated against an estimate.

- **Absence means NOT MEASURED, never zero.** The key is omitted entirely when there is no mark,
  and every consumer (`review-stats`, `tools/pr-review-yield.py`,
  `tools/measure-consumer-overhead.py`) reports the measured and self-reported populations
  **separately** rather than averaging a missing value into a real one. Pooling them re-creates the
  hazard the key was added to retire. A null or a zero would be a value NAMING the absence, which
  reads as deliberate and is the harder failure to see.
- **Staleness is a TREE question, not a clock one.** The marker records the `HEAD` it was written
  at, and consumption requires that same `HEAD` — a dispatch made against a different tree is not
  this review's dispatch. Same question the evidence store asks, and unlike an age threshold it
  invents no number. Consumers carry their own plausibility bound besides.
  `[DECISION: 2026-09-21, #845, owner-approved build: for a `review.pr` the tree the mark is checked
  against is the reviewer's own `commit_reviewed`, not `HEAD` at append time, and the interval ends
  at the evidence file's mtime, written as the optional envelope key `review_written_at` (present
  only beside a kept `dispatched_at`). An evidence file older than the mark is refused by name |
  the caller fixes a PR review's findings before `ledger-append`, so HEAD had moved on every review
  that found something and the clock discarded exactly those rows. That also biased the measured
  population toward clean reviews. Still a tree question, and it still invents no number. Relaxing
  the check was rejected, as #845 argues | user can veto/override]` Authority for this sits outside
  this artifact, in `build-plan-pr-review-clock.md` and #845.
- **Each consuming event kind owns its OWN marker; no append can reach another kind's.** The
  Critic and the PR reviewer run concurrently by deliberate arrangement
  (`nonfunctional-requirements.md`: the two boundary reviews run in parallel, never sequentially),
  so an append that cleared a *shared* marker would delete the other review's measurement —
  silently, and on exactly the timing the concurrent design wants. One slot per kind makes that
  failure **unreachable rather than avoided**: there is no shared cell, so no ordering of the two
  appends can lose either measurement. `review_dispatch.MARKER_BASENAMES` is the mapping, and
  adding a kind there gives it a file rather than a share of someone else's.
  Amended: 2026-09-19, owner decision. `[DECISION: the marker becomes one slot per consuming event
  kind, so a `review.critic` append consumes a Critic marker and never the PR reviewer's | the
  norm previously read "Only `review.pr` appends consume the marker" and its stated why was that a
  `review.critic` append clearing a shared marker would silently delete a live PR review's
  measurement. That why is preserved by CONSTRUCTION and is the reason this shape was chosen over
  the narrower one; what the old statement could not survive is that it was written over a singular
  marker, and the Critic needed a clock of its own — 901 of the first 1,026 ledger rounds were
  Critic rounds and not one was measured | user can veto/override]` The rejected alternative is
  recorded because it is the one a reader will reach for: widening a single marker's consumer set
  keeps the shared cell and asks every future caller to be careful around it, which is the failure
  the norm exists to forbid. This amendment's authority sits outside this artifact, in
  `build-plan-critic-dispatch-clock.md` § The norm departure, recorded — and what sits there is the
  DECISION, proposed for veto, landed in commit `592b9db3` ahead of both Chunk 01's code and this
  amendment. That separation is the claim: the amendment is not its own only witness. It is not a
  confirmation record, and calling it one would assert a reader-check as a fact — the plan's own
  next paragraph says confirmation is what Chunk 02 must cite.
- The markers themselves (`.prawduct/.critic-review-dispatch.json`,
  `.prawduct/.pr-review-dispatch.json`) are **Tier 3 per-clone state** — stopwatches, not answers —
  and are gitignored.
  Amended: 2026-11-10, owner ruling (`.prawduct/owner-rulings.md`): "yes fold PR reviewer in". `/prawduct:pr` dispatches no reviewer, so nothing writes a `review.pr` event, a PR-review dispatch mark (`pr-review-dispatch --begin`, `.prawduct/.pr-review-dispatch.json`) or a PR-review evidence file. The clauses above that describe them — the `review.pr` arm of `dispatched_at`, the 2026-09-21 `commit_reviewed`/`review_written_at` decision, the PR reviewer's slot in the one-marker-per-kind rule and its marker file — stand as the record of the `review.pr` events a ledger already holds, which `review-stats`, `stats` and `tools/pr-review-yield.py` still read. The one-marker-per-kind rule keeps its why with a single consuming kind: a kind added later gets its own slot rather than a share. The clauses keep their words.

**`trigger` (envelope key, `review.critic` only).** Which code path consolidated the review:
`subagent-stop`, `explicit` (`critic-consolidate`) or `session-end-backstop` (the Stop hook's
self-heal). Each caller passes its own name; `consolidate()` cannot infer it, because the three
paths reach it with identical state — which is how a dead `SubagentStop` hook once hid behind the
backstop. Required at `ledger-append` for `review.critic`, refused for `review.pr`. Lines written
before the key existed lack it; read absence as *not recorded*, never as any particular path.
`review-stats` reads it (`consolidated_by`, report schema 8).

### Tier 2 — Committed curated state (shared, source of truth for its domain)

#### Project State — `.prawduct/project-state.yaml`

The shared "answer store." Long-lived, hand- and tool-edited, committed. Holds product identity,
`classification.structural` (the six structural characteristics that drive artifact coverage),
`dependency_graph` (recorded design decisions and what they affect), the deprecated `active_build_plan`, the
governance flags (`coverage_required`, `operator_verification_required`, `base_branch`), and
resolution-condition state that advisory probes read (so a committed answer clears a nag for the
whole team).

#### Backlog — `.prawduct/backlog.md`

Committed, structured Markdown (format v2). Each item: an ID line (`**[GOV-4M7K]** <title>`), a
backticked metadata bar (`effort · impact · area · source · added · status · stage · refs`), and an
optional body. Sections model lifecycle placement: `## Open` (pickable) → `## Promoted` (in an
active plan) → `## Archive` (shipped/dropped, append-only, bodies preserved). Items move only via
the backlog skill, never hand-edited across sections.

#### Learnings — `.claude/rules/learnings/` (`core.md` + `<area>.md`)

Committed, harness-loaded — except in a repo that keeps its learnings out of git on purpose
(migrated with `learnings-migrate --local`), where the tree is gitignored and lives only in the
checkout; the harness loads it from disk either way. `core.md` holds cross-cutting "When X, do Y because Z" rules, one per
heading; each `<area>.md` carries `paths:` frontmatter and loads when a matching file is read.
Narrative lives in the commit message, not beside the rule. (Pre-v2: `.prawduct/learnings.md` +
`learnings-detail.md`, relaid by `learnings-migrate`; a legacy repo reads UNMIGRATED until then.) Intent: the rule
is the durable, index-surfaced artifact; the narrative is a deep-read reference, kept out of the
hot path. Cross-linked to principles and backlog ids.

#### Operator Verification Queue — `.prawduct/operator-verification.md`

Committed, append-only queue of human-verifiable checks (`## VRF-<id>` entries with a `**Status:**`
of `pending` | `verified` | `accepted`). Gates the PR when `operator_verification_required: true`.

#### Change Log — `.prawduct/change-log.md`

Committed narrative log, kept separate from `project-state.yaml` for merge-friendliness (state holds
only a compact `change_log_history`). **Bounded:** once it passes the oversized threshold,
`archive-change-log` moves shipped history verbatim into `.prawduct/change-log-archive/YYYY-MM.md`
(committed, same tier; one home per entry). Release-pending entries always stay in the live file.
In a repo that has moved onto change fragments (below), the live file holds shipped history only.

#### Change Fragments — `.prawduct/changes/<scope>.md`

Committed, one file per release-pending scope, so two branches never edit the same file and the
record merges without a union driver. The format's single owner is `lib/change_fragments.py`:
frontmatter `schema` (required, `1`; a higher value is refused, never misread), `type` (a closed
set of seven), `scope` (equals the filename stem and the build plan's `scope:`), `date`, `title`,
optional `closes` (backlog item IDs, the one home for which items the change closes) and
`reopens`; then a narrative and a required `## Consumer note` holding text or `none: <reason>`.
**Every file in the directory is release-pending**; a fragment never carries `release`.
`cut-change-log` moves shipped fragments into the change-log archive in its existing grammar
(tagged `release=vX.Y.Z`), writes their consumer notes into `plugin/CHANGELOG.md`, and removes
them; `withheld` scopes stay. Readers accept both shapes during the dual-shape window, and a scope
pending in both is refused (`scope-in-both-shapes`). `migrate-change-log` converts a legacy log's
release-pending entries into fragments.

### Tier 3 — Ephemeral / derived (per-session or regenerable)

- **`.critic-findings.json`** (gitignored) — derived *view* of the latest review fact, carrying a
  `fact_id` back-pointer. Regenerated by code on every consolidation, and by an evidence ingest
  that brings this branch a newer review than the one it names; read only for content
  (briefing, builders), never for a verdict. It carries the fact's `observations` as well as its
  findings, because the `O-n` ids are assigned at consolidation — the reviewer wrote prose and
  never saw one — so this is the only surface on which a builder told it may ACCEPT an observation
  can name the one it means. A finding the advisory duplicate matcher groups with another carries
  `same_defect_as` (the other ids), and `likely_duplicate_groups` lists the groups; both are
  recomputed from the fact whenever the view is rendered, so nothing is persisted and an ingesting
  clone renders the same groups. Between a `critic-begin` and the consolidation that
  replaces it the record holds the *previous* review, so `critic-begin` stamps it
  `superseded_by` / `superseded_at` / `superseded_notice` (first keys in the file) and leaves every
  other field untouched — the view says which review it is and which one displaced it, rather than
  leaving a reader to compare timestamps. It is stamped rather than deleted because `fact_id` is the
  anchor a `verify-resolutions` dispatch reads, and a review abandoned before consolidating must
  still leave the last completed review anchorable. Consolidation rewrites the whole record, so the
  keys clear themselves.
- **Dispatch manifest + partials** — `.prawduct/.critic-partials/manifest.json` (code-written at
  `critic-begin`: the tree interval, the roster a review will attest, `rendezvous`, the resolved
  per-role write paths, the review `stage` with the code-rendered `signals` line every reviewer
  is handed, and `reviewer_model`, the model a reviewer is dispatched on or null for the session's
  own — dispatch guidance no verdict reads; on a development build's `cumulative`, `chunk` and
  `verify-resolutions` that does not follow another, `native_review`, the paired native review's
  arguments, model, text path and wrapper prompt) and one partial per reviewer at those paths (model-written, schema-validated
  before consolidation, each declaring the `dispatch_id` that binds it to its review). Partial paths
  are keyed by review id, so two reviews in one worktree never share a name; the shape lives in
  `critic_consolidate.partial_path` and nothing else spells it. A paired round's `native` partial,
  the wrapper's rated list, sits beside them (`native-review submit` writes it, each `duplicate_of`
  pinned to its item as `duplicate_key`), and consolidation waits for it up to five minutes once
  the roster is in (#1355). The whole directory is removed on successful consolidation.
- **Review archive** — `.prawduct/.critic-partials-archive/<review-id>/` (gitignored) — where a
  review's manifest + partials go instead of being deleted, whenever a dispatch sweeps leftovers or
  `critic-discard` clears a stranded roster. **Not debris**: it is the last trace an unconsolidated
  review ever ran, and it is operator-addressable — `critic-restore <review-id>` copies a set back
  so it consolidates under its *own* id, which is sound only because partials carry review identity.
  Bounded: the newest three sets are kept, pruned best-effort at dispatch. A set archived before
  review-id keying carries no `rendezvous` and therefore restores as readable evidence that cannot
  be recorded as a fact; the restore says so rather than promising a consolidation.
- **Critic-active marker** — `.prawduct/.critic-active` — presence signals a review is in flight;
  guards against a reviewer mutating the session under review, and carries a TTL so a crashed review
  self-clears.
- **Advisory store** — `.prawduct/.advisories.json` (gitignored) — the per-clone "nag log":
  `{schema_version, advisories[]}`, each advisory carrying its trigger evidence, `state`
  (`active` | `resolved` | `dismissed`), and dismissal/resolution metadata. Reconciled against the
  committed answer store on each sync; dismissals are sticky per-clone.
- **Session/gate state** — `.session-start`, `.session-base-tree`, `.session-git-baseline`,
  `.session-learnings-base.json` (for the learnings files the base tree does not hold: sizes (of
  a legacy `learnings.md`, only the text its migration carries over), rule hashes and declared budgets, each file keyed by the sha256 of its path or name because a repo may
  commit the record while ignoring the files; also the digests of those the tree does hold),
  `.gates-waived`, `.session-handoff.md`, `.test-evidence.json` — all
  gitignored, all reset at session `clear`. They hold the current session's identity, its diff
  baseline, its gate waivers, and its most recent test-run evidence.

## Relationships

- A **dispatch manifest** defines the interval and roster for exactly one review; the reviewer
  **partials** it names are merged by consolidation into exactly one **review fact** (manifest → fact
  is 1:1, enforced by idempotency id).
- A **review fact** has many **findings** (each with a stable `fid`).
- A **resolution fact** references exactly one finding (`{review_id, fid}`) and is attested by
  exactly one **review fact** (`verified_by`): a later one, or, for an inherited-baseline waiver, the
  finding's own review, which cites a **test-run fact** (`base_run`). Findings ← resolutions is one-to-many over time
  (a finding may be re-addressed), but a gate reads the latest attesting resolution.
- **`.critic-findings.json`** is derived from one **review fact** — the latest consolidated here,
  or the newest on the branch after an ingest — (view → fact, via `fact_id`).
- **Advisory records** (per-clone nag log) reconcile against **resolution-condition state** in
  `project-state.yaml` (shared answer store): the committed answer is the input, the advisory state
  is the output.
- **Backlog items** are referenced by `refs`/`closes` from build plans and by `[[id]]` from
  learnings and norms; a shipped item moves to `## Archive` and is never deleted.

## State Machines

### Evidence fact (any kind)
`dispatched (manifest exists) → attested (fact appended, idempotent) → superseded (a later fact
references or overrides it)`. No transition ever mutates a prior fact; supersession is additive.

### Critic review (data-plane lifecycle)
`begin (manifest + active-marker written) → partials-collecting → consolidated (all roster partials
valid → review fact appended, view regenerated, partials + marker removed)`. Off-ramps:
`abandoned` (`critic-end` clears the marker with no fact), `expired` (active-marker TTL elapses),
and `archived` — a sweep at dispatch or a `critic-discard` moves the manifest + partials to the
review archive rather than deleting them. `archived` is the one off-ramp that is not terminal:
`critic-restore <review-id>` returns a set to `partials-collecting` **as the same review**, so it
can consolidate to a fact carrying its own id. Consolidation is fail-closed: it persists only when
*every* roster role has a schema-valid partial at the dispatch commit.

### Backlog item
`idea → requirements → design → ready` (stage) and `open → shipped | dropped` (status). Shipped/
dropped items move to `## Archive`; the transition is explicit (via the skill), never a silent edit.

### Advisory
`active → resolved` (committed answer satisfies the resolution condition) or
`active → dismissed` (owner dismisses; sticky per-clone) → optionally `→ active` (undismiss). A
probe-version bump supersedes the old advisory id with a fresh one.

## Constraints

- **Facts are append-only.** No tool edits or deletes an existing fact line. (Read repair may skip a
  torn tail line, but never rewrites content.)
- **A verdict never reads a derived view.** Gates read facts; views are for display only.
- **A resolution fact requires a `verify-resolutions` origin, or `origin: inherited-baseline` with a
  `base_run` that lists every test id the finding names, and a pre-existing target finding or
  observation** — fail-closed. The inherited-baseline waiver resolves only a BLOCKING finding of the
  review whose consolidation writes it.
  `[DECISION: 2026-10-21, #900, owner ruling (auto-waive): an inherited test failure stays BLOCKING
  and consolidation records its waiver from the base-tree run | the alternative cost a
  verify-resolutions round per branch whose base was already red, for a failure the branch did not
  cause; rating it below BLOCKING was rejected | owner can veto]` A `waived` disposition requires a non-empty rationale; an observation
  takes `fixed` only.
- **The evidence store is shared per-clone via the git common dir**; every worktree appends to and
  reads the same log. Single-syscall append writes keep concurrent whole-line writes safe. Its
  transported kinds cross clones only through `refs/notes/prawduct` and `evidence ingest`, which
  appends lines verbatim and never re-derives one.
- **Committed vs. gitignored is a deliberate boundary, not incidental**: shared decisions are
  committed (`project-state.yaml`, `backlog.md`, `learnings*.md`, `operator-verification.md`,
  `change-log.md`); per-clone nags, caches, and session state are gitignored; the evidence store is
  uncommitted-by-construction (inside `.git`).
- **A newer-schema fact is surfaced, never dropped.** A record written by a plugin ahead of the
  reader's schema causes a loud block, not a silent skip — forward-incompatibility must be visible.
