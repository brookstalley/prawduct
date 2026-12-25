# Issue #1398: bounding what a gate reads as the evidence store grows (design)

`status: proposed · stage: design · area: lib/evidence · added: 2026-12-25 · issue:
https://github.com/brookstalley/prawduct/issues/1398`

**Decided by the owner, 2026-12-25** (`.prawduct/owner-rulings.md`, 2026-12-25): the archive of settled
reviews waits. The parse-once fix ships, and this is revisited when a store reaches 100 MB or one parse
takes half a second. New review facts stop carrying the record check's results. D2 to D5 were not asked
and stay open until option B is taken up.

**The rest is proposed, not ratified, and not built.** Decisions D1 to D6 at the end are the owner's,
because every gate in every governed repo reads this file, clones exchange its lines through git notes,
and governed repos run different plugin versions at the same time. Figures marked **measured** come
from a copy of this repo's store on 2026-12-25 (21.09 MB, 9,628 lines, Apple M5, Python 3.14). The
rest is reasoning from the code and says so.

## The short answer

The store holds two very different things: what the branches in flight need, and the settled record of
branches that shipped. **Measured:** 88% of this repo's store (18.56 MB of 21.09) belongs to reviews
that are in a past release, or whose branch is gone, and that have no open blocker, and to the answers
given to them. A gate parses all
of it to answer about a branch that needs none of it.

- The report's suggestion, moving the long text out, takes 47% of the bytes but only 30% of the parse,
  and what is left still grows at about half today's rate for ever.
- Moving settled facts to a file a gate does not read by default takes 88% of the bytes and 85% of the
  parse, and what is left is bounded by the work in flight.
- A derived index still has to read and hash the whole store to know it is current, and about sixty call
  sites would have to ask narrower questions.

**Proposed: move settled facts (option B), at a release, by an explicit command.** Leave the review
facts' text where it is.

## What is already true

- **One command parses the store once** (`evidence._parse_store`, the first half of this issue). Before
  it, the Stop hook parsed the store seven times, `check-pr-hygiene` six, session start five. That
  divided the cost; it did not bound it. A gate that reads the store once is no faster for it.
- **The norm the report cites.** `nonfunctional-requirements.md`: *"Gate cost scales with the diff, not
  the repo. Any check whose work is proportional to repo size fails at consumer scale […] Costs that are
  genuinely repo-scale are paid once per repo and cached"*. The parse is proportional to the repo's whole
  review history, so the norm is not met today, and it is still not met after the change above.
- **The store's own design named this moment.** `kernel-v3-evidence-design.md` D2: *"No pruning tooling
  until a real store needs it […] and any future compaction must respect composition: never drop a fact
  on a path the PR gate can still need (in practice facts older than the base branch's merge-base age
  out)."* Its revisit trigger is size or gate latency a human notices, which this report is.
- **Size is said out loud.** `evidence status` prints it, and the `oversized-evidence-store` advisory
  fires at 50 MB. `documentation/issues/953-design.md` designed a command that would *delete* old
  `guard-refusal` and `session-start` facts. It was not built, and those two kinds are under 2% of the
  bytes here.
- **A precedent for text beside the store.** Per-test results live in `test-runs/`, named by the hash of
  their content, with counts and a pointer on the fact (`suite_ledger`).

## What the store holds, and who reads it

**Measured.** Review facts are 16.17 MB of the 21.09. Their largest fields:

| Field | MB | Read on a gate's path? |
|---|---|---|
| `findings[].recommendation` | 7.41 | No. Read when one review is shown (`critic_consolidate.fact_to_cache_record`, `likely_duplicate_groups`) and by the offline measures |
| `findings[]`, everything else | 1.83 | Yes: `severity` and `fid` decide a blocker (`coverage_algebra.blocking_findings`), `title` names it in the message |
| `observations` | 1.71 | No verdict reads it. `oid`, `title` and `goal` are read by the disposition census; `recommendation` is 1.26 MB of it |
| `files_reviewed` | 1.25 | **Yes.** `coverage_algebra.review_edges`: a fact is an edge only if it reviewed every judgeable file it changed |
| `record_lint` | 1.16 | No reader in `plugin/` or `tools/` takes it from a stored fact. Consolidation reads the dispatch manifest's copy |
| `files_changed` | 0.75 | **Yes.** Same edge test, and the base-advance transfer (`coverage.diagnose_base_advance_transfer`) |
| `files_oracle` | 0.18 | No gate. A verify dispatch carries it forward from the review it verifies |

So the report's unchecked inference, that a gate needs little beyond trees, mode and each finding's id,
severity and state, is **half right**. It is right about the text. It is wrong about `files_reviewed`
and `files_changed`: without them no fact is an edge and every branch reads as uncovered. Chunk state
also needs `scope`, the `chunks*` fields, `counts` and the three commit fields; a verify round needs
`verifies`; the release check needs `span` and `stage`.

How it was checked: the review bodies were wrapped so that every key read was recorded with its reader,
over fourteen commands run on a clone of this repo with the store's copy, then the remaining readers
were found by searching for the field names.

**The questions the stored data must still answer**, from the call sites of `evidence.read_facts`:

| Question | Asked by | Kinds | How far back it looks |
|---|---|---|---|
| Is this span covered, and does a blocker stand on it? | `gates.check_cumulative_critic`, `branch_coverage_verdict`, `session_review_verdict`, `commit_coverage`, `covered_frontier`, `boundary_frontier`, `read_sort`, `session_fix_tail_deferral`, `session_uncovered_cause`, `carry_verdict` | review, resolution | the branch's merge base |
| Which chunks are done? | `plan_status.chunk_states`, through the Stop hook, `plan status`, `critic_mode`, `briefing`, `pr_gate`, `buildplan_refs`, `lifecycle_repair` | review, resolution, chunk-imported, chunk-retracted | the life of a **live** plan, which can outlast a release |
| Did this scope's review happen before its merge? | `plan_lifecycle.observe`, `plan_archive`, `plan_backfill`, `stranded_work` | review, resolution, chunk kinds | any shipped plan someone asks about |
| Was every merge since the last release reviewed? | `boundary_coverage` | review, resolution, guard-refusal (transfer grants) | the release anchor, or an older fragment's commit |
| How many rounds has this branch had? | `critic_consolidate._round_budget_verdict` | review | the branch |
| What did we decide about this finding? | `dispositions` (record, sweep, census, prior answers) | review, disposition, resolution | the reviews it is asked about |
| Did the suite pass on this tree? | `gates._suite_composition`, `branch_run_vouching`, `fix_round_clearance`, `suite_ledger`, `evidence.newest_suite_run` | test-run, test-command-run | any tree, so no age rule is safe (`953-design.md` D2) |
| Is this fact already here? | `evidence.has_fact`, `evidence_notes.ingest` and `unattached`, consolidation | any | `ingest --all`: all of it |
| What has the process cost and caught? | `stats`, `contribution`, `telemetry`, `aggregate`, `stage_line`, `tools/measure-*` | all | all of it, or the weeks not yet sent |
| Show me an old fact | `evidence list` | any | all of it |

Only the third and the last three look past the last release, and none of those decides whether work may
go ahead.

## The options

All parse figures are **measured**: decoding the file that option leaves, on a quiet machine. The gate
row is `check-cumulative-critic` end to end, all variants interleaved on a busier one, so compare
across the row and not with the figures elsewhere.

| | Today | A: text out | B: settled facts out | A and B | C: index |
|---|---|---|---|---|---|
| A gate reads | 21.09 MB | 11.27 MB | 2.53 MB | 1.85 MB | 21.09 MB hashed, then a few hundred facts |
| Decode | 101 ms | 71 ms | 15 ms | 12 ms | 18 ms including the hash (prototype) |
| `check-cumulative-critic` | 848 ms | 711 ms | 533 ms | 543 ms | not measured |
| Trees the coverage search considers | 2,118 | 2,118 | 94 | 94 | unchanged unless its callers change |
| Grows with | all history | all history, about half as fast | work in flight, plus one slow part (below) | same as B | all history, about 0.7 ms per MB |

Five commands (`check-cumulative-critic`, `check-boundary-coverage`, `infer-critic-mode`,
`check-pr-hygiene`, `plan status`) gave the same output and exit code on the A, B and A-and-B stores as
on today's, for one recently merged branch. That is one branch, not a proof (see "Acceptance"). The B
measured here is slightly more eager than the rule below: it also moved 62 reviews (0.55 MB) that only a
remote branch or another ref still reaches, and it did not look at live plans.

### A. The long text of a review moves to one file per review

The fact keeps every field a verdict reads. `findings[].recommendation`, `observations[].recommendation`
and `record_lint` go to `review-text/<sha256>.json.gz` beside the store, with the hash on the fact, as
`suite_ledger` does. **Measured:** 9.7 MB of text, 4.1 MB compressed.

- **Sync and notes.** A note must stay self-contained, because another clone cannot reach the file. The
  sender puts the text back before it writes the note, and the receiver takes it out again as it
  appends. The bytes on the wire stay what they are, so a clone on either version can receive from
  either. If the file is lost, the note goes out without its recommendations.
- **An older plugin, new layout.** It finds a fact whose findings have no `recommendation`. Every verdict
  is the same. A shown finding has an empty recommendation. **`findings` itself must stay on the line:**
  `coverage_algebra.blocking_findings` reads a missing list as no blockers, so an older plugin would
  *pass* a blocked branch.
- **A newer plugin, old store.** It finds the text inline and uses it.
- **Migration and undo.** New facts only. The 21 MB already there stays as it is unless old lines are
  rewritten, and `data-model.md` forbids that: *"Facts are immutable and append-only; a state change is
  expressed as a new fact, never an edit or delete in place."* So A alone barely shrinks an existing
  store, the one the report is about, without a ruling. Undo: put the text back for new facts and leave
  the files.
- **Norms.** *"Every fact has one home"* holds, since the text moves rather than being copied. Gate cost
  still scales with the repo's history, at about half the slope.

### B. Settled facts move to a file a gate does not read by default

A review is **settled** when all of these hold: its anchor commit (`evidence.review_anchor`) is in the
history of the last release on the integration base, or no ref reaches it; it has no open BLOCKING
finding; and no live build plan has its scope. The resolutions and dispositions that answer it go with
it, except one that also touches a review that stays. Everything else stays: suite runs, guard firings,
session starts, chunk records, unknown kinds, and any line that cannot be read or is from a newer schema.

`prawduct-hook evidence archive` (a dry run unless told to apply) then:

1. links the current file as `evidence-archive/<date>.jsonl`;
2. writes the lines that stay, byte for byte, to a new file, and renames it over `evidence.jsonl`;
3. records the linked file's length, and copies across any line another process appended to it meanwhile.

No line is edited or deleted, and the old file is never written again. An older plugin takes no lock,
so it can append to the old file in the instant before the rename. That line is not lost: the archive is
then longer than its recorded length, and the next read or archive run picks it up. The race that made
`953-design.md` accept a possible lost fact came from discarding the old file, which this does not do.

- **Why a gate cannot be fooled.** Leaving a fact out can only remove coverage, which makes a gate ask
  for more. The one thing that could make a gate *pass* is leaving out an open blocker, and those stay.
  A blocker cannot reopen: nothing withdraws a resolution. **Measured:** 28 settled-looking reviews here
  carry one and would stay. One case needs a test: a verdict that finds a clean path in the short file
  where the full one would have picked a path with a blocker on it.
- **Before a gate refuses, it looks.** When the answer from the short file is not "covered", the gate
  reads the archive and asks again. A long-idle branch forked before the last release is then judged on
  everything. The worst case is today's cost, on a refusal; the ordinary pass is cheap.
- **Sync and notes.** Notes are untouched. `evidence sync` handles this branch's facts, which are never
  settled. `evidence ingest --all` must check the archive for facts it already has, or it appends them all
  again. A clone receives the same lines as before and archives on its own schedule: the layout is local
  and never travels.
- **An older plugin, new layout.** It reads the short file only. It may ask for a review of an old branch
  that already had one, or show a shipped plan's chunk as open. It never passes what it would have
  blocked. Its `evidence ingest --all` appends the archived facts again: bigger, not wrong, and the next
  archive run moves them back.
- **A newer plugin, old store.** No archive directory, so it reads one file, as now. No flag day.
- **Undo.** Append the archived lines to the current file and remove the directory. Readers already keep
  the first of two facts with one id, so an interrupted undo is harmless.
- **What must learn to read the archive:** `evidence list`, `stats`, `contribution`, `telemetry`,
  `aggregate`, `ingest --all`, `plan_lifecycle`, `plan_archive`, `plan_backfill`, `stranded_work`, and
  the `tools/` scripts that open the file by path. `contribution.briefing_line` runs at session start
  and looks at recent weeks only; it needs a bound, or it brings the whole parse back there.
- **The slow part that stays.** Suite runs, guard firings and session starts are 1.25 MB here after six
  months, and no rule here moves them. They are half of what stays, so they are the next thing to look
  at if the short file ever grows too long.
- **Disk.** Nothing shrinks: the archive keeps the old file whole, so the lines that stay exist in both.
- **Norms.** Immutability holds by content; that a fact may live in a second append-only file is a
  reading the owner should confirm (D2). *"Every fact has one home"*: the kept lines are in two files,
  the current one being the one read first. Because a fact never changes, the copies cannot disagree.
  *"Local-first […] atomically-written files + the git object database"* holds. *"Gate cost scales with
  the diff"* is met for the first time, for everything but the slow part.

### C. A derived index beside the store

The store stays as it is. A SQLite file maps kind, id, trees, anchor and target to each line's offset,
and a gate decodes only the lines it asks for. **Measured** on a prototype: 154 ms to build, 1.9 MB,
and 18 ms to read the store, hash it and fetch the facts of 40 reviews.

- **Validity.** To be provably current it must be keyed by the store's content, so each gate still reads
  and hashes the whole file. A size or an mtime would be cheaper and is not proof.
- **Callers.** `read_facts` returns every fact, and its callers filter. The saving arrives only as each
  one is rewritten to ask a narrow question, and the coverage search asks about every tree in the store.
- **Sync, older plugin, migration, undo.** All free: the store is unchanged, an older plugin ignores the
  index, and deleting the file undoes it.
- **Norms.** `data-model.md`: *"Derived views are disposable and never authoritative — no gate reads a
  view to reach a verdict."* `verdict_cache` is the precedent for a memo keyed on all its inputs, but this
  one would sit under every gate. Cost still grows with the repo's history.
- A simpler form, a copy of the store without the text keyed the same way, costs 14 ms to verify and then
  parses A's 11.27 MB. It saves under a fifth. Not worth having.

### D. Nothing more

One parse per command, about 135 ms here and 340 to 390 ms at 55 MB (**measured** on a store scaled up
with copies), growing about 3 MB a month at this repo's rate. A defensible answer here for most of a
year. The reporting repo is past it already.

## Recommendation (proposed)

**Build B, on its own.** It is the only option that bounds the cost, it is the rule the store's design
already named, it leaves the notes and every line alone, and an older plugin errs towards asking for more
review. Do not build A: on top of B it saves 3 ms, and it alone would touch what a fact is. Do not build C.

Separately and cheaply, **stop writing `record_lint` onto new review facts** (D6): no code reads it there.

### Acceptance, if B is approved

- For every branch and merge the store can still name, each gate gives the same verdict from the short
  file plus the fallback as from the full store. Replay it over a copy of this repo's store.
- A review with an open blocker, an unreadable line, a newer-schema line and an unknown kind all stay,
  each shown by a test that fails when its rule is removed.
- A line appended by another process between the link and the rename is found by the next read.
- The released plugin, run on an archived store, never passes a branch the full store blocks.
- Undo gives back the same set of facts.

## Decisions for the owner

- **D1. Is it worth bounding now?** After the first half of this issue a gate spends about 0.14 s here
  on the store, and about 0.37 s in a repo with 55 MB. Build B now, or wait until the 50 MB advisory
  fires in a repo you use daily? *Proposed: now, because the reporting repo is past it and every repo
  gets there.*
  **Decided 2026-12-25: not now.** The parse-once fix ships. Revisit when a store reaches 100 MB or one
  parse takes half a second. Record: `.prawduct/owner-rulings.md` (2026-12-25).
  *What will say so:* nothing reports either condition. The only size signal is the
  `oversized-evidence-store` advisory at 50 MB, so treat that advisory as the signal to time a parse.
  Half a second comes first, well before 100 MB, and two figures disagree on where. **Measured** near
  that size with the current reader: 340 to 400 ms at 55 MB, which puts half a second between about 69
  and 81 MB. The advisory's own rate, 9 ms per MB, puts it near 56 MB; that is an extrapolation from an
  older timing of a 14 MB store. Go by a fresh timing, not by the milliseconds the advisory prints.
- **D2. May a settled fact live in a second append-only file?** The norm says facts are never edited or
  deleted. B does neither, but a gate no longer sees them unless it looks. Does that keep the norm as you
  meant it? *Proposed: yes, recorded as a ruling under it.*
- **D3. When a gate is about to refuse, should it read the archive first?** Yes costs today's full parse
  on each refusal. No means a branch idle across a release may be asked for a review it already had.
  *Proposed: yes.*
- **D4. What settles a review in a repo that cuts no releases?** Either being merged for a number of days
  (90, say), or nothing, so its store is never archived. *Proposed: 90 days after it reached the
  integration base.*
- **D5. Who runs it?** A person or agent, when the size advisory says so; or the release procedure, every
  time. It never runs from a hook in either case. *Proposed: the release procedure, with the advisory
  naming the command for repos that do not release.*
- **D6. Stop recording `record_lint` on review facts?** It is 1.16 MB here, 5% of the store, and no code
  reads it. You would lose the ability to ask later what the record check said at an old review.
  *Proposed: stop.*
  **Decided 2026-12-25: stop.** Record: `.prawduct/owner-rulings.md` (2026-12-25).

D2, D3, D4 and D5 were not asked on 2026-12-25. They stay open, each with its proposal, until option B
is taken up.
