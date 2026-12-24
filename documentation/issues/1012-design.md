# Issue #1012 — Change-log: One Fragment File per Change: Design

`status: accepted · stage: design · area: release · added: 2026-10-19 · source: scheduled backlog
session · issue: https://github.com/brookstalley/prawduct/issues/1012`

**Amended 2026-10-19.** Owner decisions: D2's closed `type` set; D5's `reopens:` key; D3's
consumer note becomes required; and D2's `issues:` becomes `closes:`, backend-neutral and the single
source for the closes relation (requirements FRG2, FRG3). The build is split into two waves (end of this
doc): wave 1 moves prawduct itself onto fragments; wave 2 rolls the migration out to onboarded
repos.

Builds on `1012-requirements.md` (FRG1–FRG8 and Decisions 1–6; carried onto this branch unchanged from the
earlier session branch `claude/youthful-galileo-gs99al`). The owner has
not yet advanced the issue's stage label, so this design is **conditional on the requirements as
drafted**; every place it departs from them is flagged "Departs from FRG…". It answers the five
"Open for design" questions and fixes the module layout, the cut algorithm, the migration, and the
chunking.

## Grounding facts (re-verified 2026-10-19)

- **`type` is already a free vocabulary with synonyms.** Across the live log and archive:
  `feature` 103, `fix` 203, `feat` 30, `bugfix` 26, `chore` 25, `refactor` 18, `docs` 15,
  `governance` 2, `perf` 2, `improvement` 1. `change_log.py` does not validate it at all
  (`validate_change_log_tags` checks only `release=` shape and tag conflicts), and the template's
  grammar block does not document `type=`. The requirements' "the set `change_log.py` already
  accepts" does not exist; the design has to define it.
- **The release-time edit to `plugin/CHANGELOG.md` is adjudicated, not mechanical.** Runbook step
  10 renames the open `## vX.Y.Z-dev` section and asks a human to confirm its first non-empty line
  is the *release headline*; the banner reads that first physical line (runbook note near `:616`).
  Per-scope paragraphs follow. So the cut can render per-scope bodies, but cannot invent the
  headline.
- **Gitflow already self-converges the `release=` tag at the cut** (`pr/SKILL.md` Step 1d and the
  merge step: "release tags additionally self-converge at the release — it tags every unreleased
  entry"). Fragments make that a loop over files instead of an edit of the single shared log.
- **`change_log_archive.py` is content-agnostic about history**: `split` / `select` / `apply`
  operate on `## ` blocks, with `invariant_violations` comparing a before/after fingerprint of
  entry headers and tag lines. Rendering a fragment into a block in the existing grammar lets the
  archive reuse that machinery unchanged (FRG4 / Decision 4).
- **`.prawduct/` is non-judgeable**, so adding `.prawduct/changes/*.md` does not reopen cumulative
  review (`coverage_algebra.is_judgeable_path`). Step 1c's `check-change-log-entry` currently
  demands a new `## ` header in the log versus the merge base (`coverage.py` `no-entry`,
  `entry-edited-not-added`); under fragments it must demand a new file.

## Prior art: `change-log-ledger-design.md` (2026-07-31)

The earlier sessions did not cite `.prawduct/artifacts/archive/change-log-ledger-design.md`, a spiked but
unbuilt proposal for the same problem; it was found while planning (2026-10-19). It agrees on the
core: one file per change under `.prawduct/changes/`, typed frontmatter, a narrative body, and a gate
that asserts the branch added a file. It differs in two places, and this design keeps its own
answer in both:

- **Release membership.** The July proposal stores no `release` on a change and writes one
  `.prawduct/releases/vX.Y.Z.yaml` naming the shipped and withheld sets. Here the cut moves shipped
  fragments into the archive, so the directory is the pending set. A per-release record would
  duplicate the release plan's `## Release classification` table, which already names shipped and
  withheld scopes and is what `check-releasability` grades: two documents tracking one release's
  state, one of which is already wrong.
- **Rendered views.** The July proposal makes `change-log.md`, Status blocks and release notes
  regenerated views. The derived-views mechanism was retired on 2026-08-08 (`architecture.md`
  § Direction records the retirement), so this design renders only at the cut, into files that are
  then authoritative history, and nothing regenerates them.

One element is adopted: **`schema: 1` is a required frontmatter key** (D2), so a fragment written by
a newer plugin is refused loudly rather than misread, per `data-model.md` § Direction ("a fact
written by a newer schema than the reader is surfaced as a loud block"). The July proposal is
superseded by this design and is archived with that reason in wave 1.

## Design decisions

### D1 — Module: `plugin/lib/change_fragments.py` is the single owner

One new module owns the fragment format; no other module parses a fragment. Public surface:

| function | role |
|---|---|
| `FRAGMENT_DIR_REL = ".prawduct/changes"` | the layout constant (cf. `CHANGE_LOG_REL_PATH`) |
| `parse_fragment(text, *, filename) -> Fragment` | frontmatter + body split; raises `FragmentError(code, detail)` |
| `validate_fragment(fragment) -> list[Problem]` | schema problems as `Problem(code, detail)`, one per violation, so Step 1c surfaces the code |
| `read_fragment_file(path) -> FragmentFile` · `load_pending(root) -> list[FragmentFile]` | every `*.md` in the dir with its problems; never raises for a bad fragment, because readers need the invalid files too (all files are pending, see D4) |
| `render_entry(fragment, *, release=None) -> str` | the legacy `## date: title` + tag line + body block, for the archive; the cut passes `release` so the stamp lands at render, never on the file |
| `render_consumer_section(fragments) -> str` · `none_reasons(fragments)` | the `plugin/CHANGELOG.md` per-scope text, and the `none:` scopes with reasons for the cut's dry run |
| `legacy_entries_as_fragments(text)` | migration reader (D6) |

`Fragment` is a frozen dataclass holding the raw frontmatter keys, with typed properties (`scope`, `type`, `date`, `title`, `closes`, `reopens`), the narrative and the consumer note. It keeps the raw keys because validation must see unknown and duplicate ones.
The frontmatter block is found with the repo's shared block walker (`plan_index.frontmatter_span`),
but values are read by `change_fragments`' own parser: `plan_index`'s value reader treats any `#`
as a comment and would truncate `owner/repo#N`. Unknown keys are an error, not preserved (this **departs from the
legacy parser's "preserve unknown keys"** deliberately — the point of the move is that the tag
surface stops being open-ended; a new key is a schema change made in `change_fragments.py`).

`change_log.py` keeps `RETIRED_TAG_KEYS`, `RELEASE_VALUE_RE` and the legacy parser for the dual-shape
window; `change_fragments` imports `RELEASE_VALUE_RE` rather than copying it, so the
`release=unreleased` guard has one definition.

### D2 — Schema (settles FRG2 and the open `type` question)

```
---
schema: 1              # required; a higher value is refused (schema-ahead), never skipped
type: feature          # closed set, below
scope: change-log-fragments   # == filename stem; == build plan `scope:`
date: 2026-10-19
title: One fragment per change
closes: [brookstalley/prawduct#1012]   # optional; backlog item IDs, normalized by lib/backlog/ids.py
---
<narrative: names every chunk shipped>

## Consumer note
<optional; user-facing text>
```

**`type` is a closed set of seven: `feature`, `fix`, `chore`, `docs`, `refactor`, `perf`,
`governance`** (owner-confirmed 2026-10-19). Synonyms normalise at migration, never silently at read: `feat → feature`,
`bugfix → fix`, `improvement → feature`. Reasoning: five distinct spellings of two concepts across
~400 entries is exactly the drift a closed set exists to stop, and no reader keys on `type` today
(grep of `plugin/lib` finds none), so narrowing costs nothing. A fragment using a non-member is
refused with `bad-type`, whose detail names the value and the set. Legacy archived entries keep their original
spelling — history is not rewritten.

Other rules: `scope` must equal the filename stem (`scope-mismatch`); filename stems are
lowercase letters, digits and hyphens, starting with a letter or digit, with single interior dots
(`[a-z0-9](?:[a-z0-9-]|\.(?=[a-z0-9]))*`), so they are also safe as a path component on every
platform (`bad-scope-slug`). *Amended 2026-10-19:* dots were added when migrating this repo, whose
release and dev-track scopes are version-named (`release-v3.7.1`); a dot is never leading,
trailing or doubled; `date` must parse; `title` must be non-empty and single-line; the narrative
must be non-empty. `chunks` / `status` are refused with the existing retired-key message.

### D3 — Consumer note is a section of the same file (answers the issue's open question)

Confirmed as in requirements Decision 1. The parse rule is exact: the **first line that is
exactly `## Consumer note`** splits narrative from note; a second such heading is an error
(`duplicate-consumer-note`). A narrative that needs its own `##` headings must use `###`. The section is **required**. Its content is either consumer
text or exactly one line `none: <reason>` with a non-empty reason; a missing or empty section is
refused (`missing-consumer-note`, `empty-consumer-note`). The cut renders only fragments whose note
is text, and its dry run lists every `none:` scope with its reason. *Amended 2026-10-19 (owner):*
this replaces a release-time warning, and the scope-name digest-coverage advisory in
`check-releasability` is retired for fragment-shaped scopes. That warning already exists in today's `check-releasability` output and did
not prevent 16 of 26 v3.7.1 scopes from arriving without a note. `none: <reason>` answers the
filler concern that motivated the warning.

### D4 — The cut: `prawduct-hook cut-change-log --release vX.Y.Z [--apply]`

Name decided: it cuts the *change record*; `archive-change-log` keeps meaning "bound the live
log". Dry-run by default, `--apply` writes — the same two-mode shape as `archive-change-log`.
Algorithm, in an order chosen so a failure leaves a re-runnable state:

1. **Validate first, write nothing.** Load every fragment; any `validate_fragment` error or a
   `release` already set aborts with the full error list. Compute the plan and print it.
2. **Render archive blocks** with `render_entry`, newest `date` first (ties by scope), each tagged
   `release=vX.Y.Z`. Append to `.prawduct/change-log-archive/YYYY-MM.md` bucketed by the entry
   `date`'s month (the existing `_compose_bucket`). Idempotence: a block whose exact text is
   already in the target bucket is skipped, not duplicated (the existing `_compose_bucket` rule; the
   render is deterministic, so a re-run produces the same text) — this is what makes a
   re-run after a partial failure safe.
3. **Render `plugin/CHANGELOG.md`**: insert the per-scope consumer notes into the open
   `## vX.Y.Z-dev` section *under* its existing headline line, then leave the rename to
   `## vX.Y.Z` and the headline adjudication to the runbook (step 10 stays a human step). The cut
   never writes a headline; it refuses (`no-headline`) if the open section has none, matching the
   banner's reading rule.
4. **Remove** the cut fragments (`git rm`-equivalent; the history is the audit trail). The
   directory holds only pending fragments again.

Steps 2–4 run as one transaction over a staging copy, written with `os.replace` per file after
all renders succeed; if any render fails nothing is written. The `invariant_violations`
fingerprint check from `change_log_archive` is applied to each touched archive bucket as it is
today.

**Trunk bases are wave 2** (amended 2026-10-19, after Chunk 03's review). Cutting a trunk PR's
fragment at Step 1d, before the review and the merge, deletes the record that the PR reviewer's
payload, the Merge Flow's close step and a re-run of the Step 1c probe all read. The branch adds
the fragment and then removes it, so it is in neither the diff nor the merged tree. The trunk path
therefore needs one owner for "this PR's change record" that finds either a fragment the branch
added or an archive entry it added, and every one of those readers goes through it. No trunk repo
records fragments in wave 1, so that owner is built with the rollout. `cut-change-log --scope` exists
now for a release operator who cuts named scopes. `release` never appears on a file in the
directory: `load_pending` treats *every* file as pending, and a stray `release:` there is an error
(`released-fragment`).

### D5 — Reopens (answers #783 interaction)

(Owner-confirmed 2026-10-19.) A reopened scope is a **new fragment with a new scope**: `<original>-reopen-N` where N is the
count of existing archive entries whose scope is `<original>` or `<original>-reopen-*`, plus one.
The new fragment carries `reopens: <original-scope>` — one added optional frontmatter key
(schema addendum to D2). Editing the archived entry is rejected: the archive is verbatim and
append-only. This also settles #783's "no tag convention" because the convention is now a field
that validates (`reopens` must name a scope present in the archive or the pending set,
`unknown-reopen-target`). **Amended 2026-12-24:** that lookup ran only in review and went with the other
record checks (`critic-roster`); the PR check still validates the value's shape.

### D6 — Dual-shape window and migration

**Readers.** `release_readiness.release_pending_entries` becomes
`pending_scopes(project_dir) -> PendingSet` (the parsed entries, both scope lists and their union, refusals, and a read error) returning the union of (a) legacy-log entries with a
`scope=` and no `release=` and (b) fragments. A scope appearing in both is a hard error
(`scope-in-both-shapes`) — it is the migration's bug signature. Callers named in FRG6 switch to
`pending_scopes`; none reads either file directly any more, which is the single-owner fix for a
class (a reader that knows the storage shape) rather than for each caller. **Expiry:** the
legacy branch of `pending_scopes` is deleted one minor release after `doctor` reports no repo
shape drift in this repo's own telemetry; the requirement is recorded as a named backlog item at
build time rather than a date here, because the gate is "no migrated-by-hand stragglers", not time.

**Migration** (`prawduct-hook migrate-change-log`, called by `/prawduct:migrate` and offered by
`/prawduct:doctor`): for each legacy entry with a tag line and no `release=`, write
`.prawduct/changes/<scope>.md` (type normalised per D2, `title`/`date` from the `## ` header,
narrative = body, and a `none:` consumer note saying the entry was migrated, since the note is
required and the legacy log had none; the cut's dry run lists it) and remove the entry from
`change-log.md`; shipped entries
and untagged entries are left alone. Refusals, each a named code and no write: an entry with
`release=<non-version>` (`unreleased-placeholder` — the v3.2.8 incident class; the author
decides), two entries sharing a scope (`duplicate-scope`), an entry with two tag lines
(`multi-tag-line`), a `scope` that fails the slug rule. Built with more, each one an entry whose
author must decide: `conflicting-tags`, `unconvertible-key` (e.g. a retired `chunks=`),
`missing-scope`, `missing-type`, `bad-header`, any fragment validation code, and
`unrepresentable` (a title that would not read back from frontmatter as written); plus
`fragment-exists` and `fragments-ignored` from the command itself. Every refusal writes nothing. *Amended 2026-10-20 (wave 2, #1023), after a dry run over 22 onboarded repos' logs refused on 17:* a key a fragment cannot hold moves into the narrative as a `Legacy tags:` line instead of refusing (`unconvertible-key` retired); pending entries sharing a scope merge into that scope's one fragment, each under a `###` heading (`duplicate-scope` retired); `## date — title` headers read like `## date: title`; more legacy type synonyms normalise; and an entry with no type in the closed set refuses unless the owner passes `--default-type`, which the dry run reports per entry. `plugin-pin-too-old` joins the refusals: the committed install reference pins a release older than v3.7.2, whose readers predate fragments. *Amended again 2026-10-20 at the owner's request, after the dry run's last two refusals (cordyceps, faidh):* an entry holding several changes under one header, each a tag line over its own paragraph with its own scope, converts as one change per tag line, and the dry run names each scope the legacy reader never saw pending; `multi-tag-line` still refuses a second tag line that owns no prose or repeats a scope (a union merge's shape). Shipped or pending is read per tag line. `stranded-tag-line` joins the refusals (a pending tag line below an entry's prose or not on a line of its own, which no reader sees), and so does `mixed-release` (shipped and pending changes under one header). One commit, `git revert`-able, idempotent
(second run finds nothing to convert). New products: `init_product` scaffolds the directory with a
`.gitkeep` and a template fragment under `plugin/templates/change-fragment.md`, and no
`change-log.md`. Once a repo has no pending legacy entries, `gitattributes_probes` stops requiring
the `merge=union` line and a repo with fragments and no pending legacy entries gets an advisory
to remove it; `probe_change_log_union_merge` is gated on "legacy ledger still has pending
entries", not deleted, until the window closes.

### D7 — Gate wiring

- **PR Step 1c** (`coverage.check-change-log-entry`): in a repo with `.prawduct/changes/`, require
  the branch to add at least one new fragment (several plans may share a branch, each with its own
  scope; built that way rather than D7's original "exactly one"); run
  `validate_fragment`; surface its error codes as the probe's refusal. The legacy `no-entry` path
  stays for unmigrated repos. This makes FRG2's "refused mechanically" literal.
- **`check-releasability`**: the pending set, the `unclassifiable-pending-entry` check (now
  impossible by construction, kept as a defence for the legacy branch) and the classification
  coverage all read `pending_scopes`.
- **`record_lint`**: lints the fragment directory with the same `validate_fragment`; the
  retired-key probe collapses into it.
- **Critic cross-check and `pr_payload`**: read `load_pending` instead of grepping the log.
- **`banner.py`**: unchanged — it reads only `plugin/CHANGELOG.md`.

### D8 — #834 interaction

No change to the requirements' Decision 5. Concretely: #834's derivation target becomes "write
the fragment's `title`, `scope`, `closes` and narrative skeleton from the PR body and the active
build plan's `scope:`" at Create Step 5; its design should be rebased once this lands. Build
order is #1012 first because the fragment gives #834 a single new-file target and removes its
merge-with-existing-section problem.

## Alternatives rejected

- **Two files per change (consumer note separate).** Recreates the scope-present-in-one-absent-in-
  the-other pairing defect; rejected in requirements Decision 1, and nothing in the grounding
  facts argues otherwise.
- **Keep `merge=union` and only add validation.** Does not address the #857 resurrection class,
  and validation of an HTML-comment line still has no structural anchor.
- **Open `type` vocabulary with a warning.** Preserves the synonym drift measured above; a closed
  set costs one normalisation table at migration.
- **Cut stamps in place and leaves fragments until a later sweep.** Makes "directory = pending
  set" false and forces every reader to filter by `release`.
- **Generate the `plugin/CHANGELOG.md` headline.** The headline is the release's one-sentence
  adjudication (the banner shows it); a generated one would be filler and the runbook's human
  confirmation step would become rubber-stamping.

## Build plan sketch (chunks)

*Amended 2026-10-19: built as two waves.* Chunks 1–3 plus this repo's own migration and docs are
**wave 1** (`.prawduct/artifacts/build-plan-change-log-fragments.md`): prawduct moves onto
fragments, and onboarded repos are unaffected because every reader accepts both shapes. Chunk 4's
consumer rollout (`init_product` scaffolding, the onboard / migrate / doctor skill text and
`gitattributes_probes`) is **wave 2**, planned when wave 1 has shipped and the format has run on
real work. The migration command itself is built in wave 1, because this repo is its first user.

1. **Format core** — `change_fragments.py` (`parse`/`validate`/`render_*`; the cut stamps `release` at render, via `render_entry(release=)`),
   template, unit tests including a red-verified case per error code (feed each validator a case
   it must refuse — core.md: a check never seen to fail proves nothing). Done when every code in
   D2/D3 has a failing fixture.
2. **Readers** — `pending_scopes`, switch `release_readiness`, `record_lint`, `pr_payload`,
   `plan_backfill`, Critic cross-check; Step 1c probe. Done when the existing
   `release_readiness` test corpus passes unchanged against both shapes.
3. **Cut command** — `cut-change-log`, transactional, idempotent; the trunk path is wave 2 (D4). Done
   when a two-branch merge test (real `git merge`, no union driver) is clean and a cut over a
   fixture produces byte-identical archive output to the legacy renderer.
4. **Migration + scaffolding** — `migrate-change-log`, `init_product`, doctor/migrate/onboard
   skill text, `gitattributes_probes`. Done when all five fixtures in FRG7 pass and the second
   run is a no-op.
5. **Docs and runbooks** — `release-process.md`, both runbooks (Phase 1 steps 1–3 and step 10
   replaced by the cut command), the template grammar comment, PR skill Steps 1c/1d. Per the
   describing-artifacts rule in core.md, search for the *claim* ("release-pending is the absence of
   `release=`"; "append at the top"), not the edited tokens.

## Risks and open items

- **Dev-track consumers mid-migration** read a plugin that supports both shapes; a consumer pinned
  to an older plugin that reads only the legacy log would see an empty pending set after
  migration and report "nothing to cut". Mitigation: `migrate-change-log` refuses unless the
  installed plugin version is the one that introduced dual-shape readers, and `doctor` checks
  the same. Needs a version constant at build time. *Wave 1 (2026-10-19): moot here, since the
  command ships in the plugin that introduced the dual-shape readers and only this repo runs it;
  the `doctor` check moves to wave 2 with the rollout.*
- **Cut transaction on Windows** (`os.replace` across files is not atomic as a set). The staging
  copy plus idempotence key in D4 step 2 is the recovery story; confirm it is sufficient or add a
  `.cut-in-progress` marker.
- **`closes:` has two consumers** (owner, 2026-10-19): `/prawduct:pr` Create Step 5 generates the
  PR body's `Closes` lines from it, and the Merge Flow's "Close the backlog items this PR resolves"
  step closes those items from it. GitHub fires those keywords only for merges into the
  repository's default branch, so on a gitflow base the merge-time close is what closes them. Both ship in the chunk that adds the reader, per core.md ("name
  the consumer in the same change that adds the producer"). IDs are backlog item IDs, not GitHub
  issue numbers, so a markdown-backend repo uses the same field.
- ~~Owner confirmation needed on the closed `type` set (D2) and the `reopens` key (D5).~~ Both
  confirmed 2026-10-19.
