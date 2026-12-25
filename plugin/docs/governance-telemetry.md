# Governance Telemetry

Visible Costs (Principle 9) applied to the framework itself: every independent
review appends one event to an append-only ledger, and `prawduct-hook
review-stats` aggregates that history into the numbers proportionality
decisions need. Telemetry is **pulled, not pushed** — no hook nags about it;
`/prawduct:janitor` reads it during maintenance.

## The event ledger

`.prawduct/.governance-ledger.jsonl` (gitignored) — one JSON event per line,
written ONLY by `lib.ledger` — `prawduct-hook ledger-append` for review events,
the Stop hook and `critic-consolidate` in-process for `learning.*` (agents never
hand-author JSONL; the one append validates the record and computes the envelope). It is per worktree and
records that a review happened and what it raised, never a finding's outcome: a
`resolution` or `disposition` fact in the evidence store holds that, and
`prawduct-hook render-dispositions` shows it. Resolutions and dispositions reach
other clones on `refs/notes/prawduct` (`evidence sync`).

Every event shares the **envelope**; the kind-specific payload nests beneath a
kind-named key (`review` for `review.*`):

```json
{"schema_version": 1,
 "event": "review.critic",
 "ts": "2026-06-10T16:20:00Z",
 "trigger": "subagent-stop",
 "duration_seconds": 720,
 "project": "my-product",
 "scope": "my-feature",
 "chunk": "02",
 "actor": {"role": "critic", "model": "claude-opus-4-8[1m]"},
 "git": {"head": "<sha>", "base": "origin/develop"},
 "review": { ...the full .critic-findings.json record... }}
```

- `schema_version` is **per line** — a long-lived ledger can mix versions.
- `scope` is the build-plan feature key (taken by `critic-begin` from the checkout's work-unit binding, or passed explicitly as an override;
  `null` when the checkout is bound to no plan).
- `duration_seconds` and `actor.model` are nullable — recorded, never invented.
  `duration_seconds` is the reviewing model's **own estimate**, never a clock. The clock is the
  optional `dispatched_at` key, written only when the review's dispatch was marked before the
  reviewer was spawned; its interval ends at `ts` (at `review_written_at` on a `review.pr` that
  carries it). An absent key means *not measured*, never zero. `lib/review_dispatch.py` owns the
  interval, and every reader goes through it.
- `trigger` is on every `review.critic` event and no other kind: which code path consolidated the
  review — `subagent-stop` (the hook), `explicit` (`critic-consolidate`), `session-end-backstop`
  (the Stop hook's self-heal) or `native` (`native-review submit`, when a paired native review's
  rated list is the last thing its round waits for, #1355). The caller names itself (`ledger-append`
  refuses a `review.critic` without one) because the four leave identical state, so a dead trigger covered by another looks
  like a working one. Lines written before the field existed lack it. `review-stats` counts it as
  `consolidated_by`, where a dead path reads as a zero beside the paths covering for it.
- `review.critic` (the Critic, after writing its findings file, whose only trusted source is the
  canonical `.critic-findings.json`). A ledger may also hold `review.pr` events, which `stats` and
  `review-stats` read and `ledger-append` refuses to write.
- `native.review` (role `native`; a development build's paired native review, #1130), written only
  by `native-review record` once the wrapper has saved the review's text, one per Critic review it
  was paired with (`native.critic_review_id`). Its `native` payload carries the range, the level,
  each finding's `file` and `line` — never its text, which stays in `.prawduct/.native-reviews/` —
  and `findings_parsed` (false when the text held nothing countable); the paired review's `mode`
  and `stage`; `synthetic_range` (true when the range was named by unreachable commits because the
  interval had no commit at one end); and `tree_moved` (true when a file in the reviewed interval,
  outside `.prawduct/`, differed in the working tree by the time the run was recorded, `null` when
  it could not be told; always false for a run that read its own worktree at the reviewed head,
  the way every run is dispatched since #1177). `dispatched_at` is the time
  `critic-begin` stamped. The kind sits outside `review.` and the payload under `native`, so a
  reader that takes `review.*` events as Critic reviews (older builds of this plugin included)
  skips it as unknown; `review-stats` reports the run in its own `native_review` block, and the
  findings its wrapper rated BLOCKING in the paired round's (#1355). `ledger-append` refuses to write it.
- `learning.written`, `learning.fired` and `learning.compacted` — the learning loop, below.
- **Consumers skip unknown event kinds and unknown fields** — that contract is
  what lets producers grow without migrating the ledger.

## The learning-loop events

Measure the loop or do not claim it. Three kinds record what the rules corpus
actually does, so an audit reads a number instead of sampling transcripts:

| kind | `actor.role` | emitted by | means |
|---|---|---|---|
| `learning.written` | `builder` | the Stop hook, after the learnings budget check | a rule unit that is new since this session's base revision, **committed work included** |
| `learning.fired` | `critic` | `critic-consolidate`, after the `review.critic` anchor | a consolidated finding quoted a rule's opening words |
| `learning.compacted` | `builder` | `learnings-compact --apply` | a rule was rewritten or merged: `from_hash` is the unit it was, `unit_hash` the unit it became. `review-stats` reads citations and authorship through it, and the Stop hook does not count the new unit as written |

All three nest under a `learning` key, under the same envelope:

```json
{"schema_version": 1,
 "event": "learning.fired",
 "ts": "2026-09-02T18:40:00Z",
 "duration_seconds": null,
 "project": "my-product",
 "scope": "my-feature",
 "chunk": null,
 "actor": {"role": "critic", "model": null},
 "git": {"head": "<sha>", "base": "origin/develop"},
 "learning": {"file": ".claude/rules/learnings/core.md",
              "unit_hash": "45f9c4da0a95f423",
              "session": "2026-09-02T17:02:11Z",
              "review_id": "rev-9f21c0"}}
```

- **A rule unit** is a `##`/`###` heading below a rules file's title, or a
  top-level `- ` bullet (`lib/learnings_files.rule_units` — the one
  definition both emitters use). `unit_hash` is sha256 of the unit lowercased,
  whitespace-collapsed and stripped of trailing punctuation, first 16 hex.
  **Rewording a rule mints a new hash on purpose**: a rule whose text changed is
  a different rule to a reader, so "never fired" must not be answered from text
  the corpus no longer carries.
- **A citation** is a unit's opening eight words (the whole unit when shorter),
  matched against a finding's `summary` + `recommendation` after the same
  normalization. A unit of fewer than three words — a section banner such as
  `## Unsorted` — is **uncitable**: it can be written, it just cannot fire, or a
  single stray word would report a rule as exercised by a review that never read
  it.
- **The span is the session's work, not its uncommitted work.** The Stop hook
  reaches `learning.written` off `gates.session_work_span`, which diffs the
  session's base tree against the working tree, less history a pull, merge or
  branch switch brought in and less commits another session in the same
  checkout made while this one had no tool call or `!` command running, in
  files this one did not write — none named by its edit tools (Edit, Write,
  MultiEdit, NotebookEdit), and none last written while one of its tool calls or
  `!` commands ran and before the commit was made, which covers Bash, delegate and background writes (each
  dropped commit named on the Stop hook's stderr and recorded once as an
  `other-session-commit` observation, below) — so a rule written and
  committed in one turn is still counted at that turn's Stop. Without the
  marker there is no base to diff, and then nothing is recorded and the Stop
  hook says so on stderr; that one missing state is also why the budget check
  reports itself unchecked.
- **The base of a file git does not hold is the session record.** The boundary
  records the unit hashes of each rules file the base tree has no entry for, and
  a unit found there is not new. A file neither of them can answer for gets no
  events at all, even one staged or committed since, and neither does one git
  failed to answer for. The Stop hook says so on stderr: guessing would log the
  whole corpus as written.
- **`session`** is the `.session-start` marker's mtime as UTC ISO
  (`evidence._session_epoch`) — nullable, never invented.
- **`review_id`** is the review fact's id on `learning.fired`, and `null` on
  `learning.written`.
- **Idempotence key: `(kind, session, file, unit_hash, review_id)`.** The Stop
  hook runs every turn, so a rule written once is re-observed as new on every
  turn until the session ends; re-consolidating a review re-reads its findings.
  The key is what keeps each at one line. It is also why `session` is in the
  payload rather than derived at read time: the same rule written in two
  sessions must count twice.
- **Machine-emitted only.** `ledger-append --event learning.*` exits 1 with a
  reason. The fields are derived — a unit hash from the corpus, a session from
  disk — so a hand-typed event measures nothing.
- **Best-effort at both call sites.** A failure to record is one `NOTE:` on
  stderr naming the consequence; the Stop gate's exit code and the
  consolidation's exit code are unaffected. A measurement never changes a
  verdict.

### The questions these answer

The format is lock-in, so the queries came before the fields:

1. **How many rules were written** per session / scope / repo / window —
   count `learning.written` by `learning.session`, `scope`, `project`, `ts`.
   The count is of rules the session wrote, committed or not. It is short for a session
   that ran with no base-tree marker, and it is HIGH under rewording: an edited rule mints
   a new unit hash and is counted as written, so merge-and-reword curation inflates it —
   read Q1 as writes-or-rewrites, and use Q3 for the corpus.
2. **Which rules fire, how often, and in which review** — count
   `learning.fired` by `learning.unit_hash`, read `learning.review_id`.
3. **Which rules never fire** — join the corpus's units (hash each with
   `rule_units` + `unit_hash`) against the `learning.fired` hashes. This is the
   question the corpus cannot answer about itself, and the reason `unit_hash`
   is a content hash rather than a heading string or a line number. **Read it
   as a floor, not a census:** a rule fires only when a reviewer QUOTES it, so
   a rule that shaped a finding without being quoted reads here as never fired.
   The instruction to quote lives with the reviewers (`agents/critic-reviewer.md`,
   and `cross-checks.md` for a single-pass review), but nothing enforces it — so this
   answer under-counts by however often reviewers paraphrase.
4. **All of the above across a fleet** — key by the envelope's `project`.

`prawduct-hook review-stats` reads them: its `learning` block (below) reports
all four counts, and its human rendering closes with the number question 3
asks for.

## Control firings and sessions (evidence store)

Two facts outside the ledger feed the friction side of the picture. Both live in
the clone-shared evidence store, because the ledger is per worktree and
worktrees get deleted.

- **A Stop-hook block** appends one `guard-refusal` fact per gate that blocked,
  with `guard` = `stop-gate:<gate id>`. It uses the same sink as every other
  control firing, so `prawduct-hook evidence list --kind guard-refusal` lists
  them beside guard refusals. A deferred gate did not block and records nothing.
- **A Stop-hook check that observes without blocking** appends one
  `guard-refusal` fact per firing, with `guard` = `stop-observed:<check id>`,
  through `append_stop_observation`, carrying the same `reason` and `observed`
  a block of that check would. `clear-verdict` (#1044), `clear-reason`
  (#1131) and `close-pointer` (owner ruling 2026-11-11, asks come last) are the three such checks; no Stop
  gate blocks on the close's wording. A `clear-verdict` firing whose `work_live` is `false` also adds one
  Stop advisory (`standing_block.clear_verdict_note`, owner ruling 2026-11-29): a clear is safe if the
  forward notes carry the work. It is added only when the host sent its task list and that list is
  empty or holds only agents. It reaches the user at exit 0 and rides in the block reason when another gate
  blocks. The fact is unchanged.
  `stats` scores these with the block verdict
  rules and reports them as *observed only*, never as Stops blocked or guard
  refusals.
- **The stage line's measurement** (#1309, owner ruling 2026-12-04) uses the same
  sink, `guard` = `stop-observed:stage-line`, but it is a measurement, not a check
  that fired: in a repo with the `Stage line` switch on, every turn the Stop lets
  end on a close is recorded, agreeing or not (`lib/stage_line.measure`), until
  a plugin `major.minor`'s sample is complete: `stage_line.SAMPLE_SIZE` turns that
  compared a stated stage, or `stage_line.RECORD_CAP` records of any kind. `stats`
  reports it in its own block and never among the firings. The session boundary
  anchors the first turn at session start. A turn without a close and a Stop that
  blocks record nothing; a blocked turn is measured at the Stop that ends it. A
  git failure records nothing, says so in a NOTE, and starts a fresh span.
- **A session boundary** (startup or `/clear`) appends one `session-start` fact,
  the denominator for per-session rates.

Their writers are `lib/evidence.py`'s `append_stop_block`,
`append_stop_observation` and `append_session_start`. None is read by any gate. A failed append prints a `NOTE:` and changes
nothing else.

**Why a control fired.** Any control firing, blocking or not, may carry two
more fields in its body, through the sink's `reason` and `observed` arguments:

- `reason`: which of the control's checks failed, a slug from a closed set the
  control declares.
- `observed`: a flat map of the few facts the control could see when it fired,
  each a boolean, integer, slug or `null` ("could not tell").

A value of any other shape is dropped and named in the body's `refused_fields`,
and the firing still counts, as `unspecified`. The shape keeps a sentence out,
not a short phrase. What keeps turn text out of the shared store is that
producers pass declared constants and observations, never the turn's words.
Each firing records what was observed, never a judgment of it. A reader derives the
judgment (below), so a revised definition re-reads every recorded firing. A
control that records neither is counted as `unspecified`.

The Stop checks that record a reason (all observe without blocking):

| Gate | `reason` | `observed` |
|---|---|---|
| `clear-verdict` | `handed-over-your-turn`, `handed-over-complete`: the disposition paired with `DO NOT CLEAR` | `work_live`: a live Critic review, or harness background tasks in flight while `.handoff-notes.md` is empty. `notes_present`: a non-empty `.handoff-notes.md`. `session_changed`: the session authored a non-metadata change, committed or not (`gates.session_work_span`) |
| `clear-reason` | `in-this-message`, `message-holds`, `above-below`: the self-citation's form (`standing_block.SELF_CITATION_KINDS`); the phrase itself is not recorded | the same three |
| `close-pointer` | `points-above`, `points-below`: which way the close's reason points at the turn by position, under any disposition (`standing_block.POSITIONAL_POINTER_KINDS`); the phrase itself is not recorded. A `SAFE TO CLEAR` reason saying "is above" can fire this and `clear-reason` both | the same three |
| `stage-line` | `agree`, `disagree`: the stated and observed sets compared on the stages the hook can see (planning, building, testing, critic; never `understanding`); `absent`, `malformed`: the stage line's state (`standing_block.stage`) | `observed_<stage>` for each of those four: whether the hook saw the turn do it — planning, a changed path under `.prawduct/artifacts/` or a changed `.md` named for requirements or design; building, any other changed path that is judgeable (`coverage_algebra.is_judgeable_path`); testing, `.test-evidence.json` or `.test-report.xml` written; critic, a Critic review live within its time limit, or the findings view written. "Changed" and "written" mean since the turn began: the previous Stop that ended one, or session start, read from the per-worktree `.turn-anchor.json`. Commits count when HEAD moved forward from the anchor's, less content that was already dirty at the anchor; a checkout or rebase counts nothing. With a stated or `none` line, also `stated_<stage>` for all five stages and `stated_none` |
| `other-session-commit` | `idle-and-unwritten`: a commit left out of the session's span as another session's, made while this one ran nothing and touching no file it wrote before the commit (`gates.record_dropped_commits`). One fact per commit per session, deduped on the session's transcript path (never stored: it is hashed into the id) and the sha, so a commit the span keeps leaving out is not re-counted at every Stop and two sessions dropping one commit are two facts; a Stop with no transcript records none | `commit`: the sha. `files`: how many files it touched; their names are not recorded |

## `prawduct-hook review-stats [--json] [--since <stamp>] [--until <stamp>]`

Aggregates `review.*` events and tallies `learning.*` ones; skips corrupt
lines, kinds it aggregates neither of, and unusable payloads **with counts**
(never silently). A `learning.*` event carrying no `unit_hash` is an
`invalid_payload`, not a skip nobody names — it can answer none of the four
questions. A `learning.` kind this report has no column for counts
under `unknown_kinds`. Missing ledger → "no
review history", exit 0. Exit 1 only on bad arguments — **including a window bound this reader
cannot interpret**, which is refused rather than filtered on as a bare string: a bound silently
meaning something other than what was typed moves events between the halves of a before/after
comparison, and the difference is then attributed to whatever change was under test.

Per grouping — overall, `actor.role` × `actor.model` × review mode,
per-`scope`, and per review `stage` — it reports: review count; duration led by the **clocked**
population (reviews whose dispatch was marked) and then the **unclocked** reviews' self-reported
estimate, labelled as one — two disjoint populations, never pooled; findings by severity, **actionable rate** (share of reviews with ≥1
blocking/warning: what a reviewer *labelled*), **what the builder did** with those findings
(`dispositions`, below), and findings-per-review. Plus a findings-by-file rollup
from per-finding `files` attribution (top paths by actionable findings,
capped at 10 with the total attributed count alongside).

### The `--json` contract

The machine shape is the seam cross-project aggregation builds on.
Top-level keys, in order:

```
schema_version   report schema (bumped on any key change — pinned by
                 tests/test_review_stats.py)
project          the repo's identity: product_identity.name, else the push
                 remote's repository name, else the main checkout's directory
generated_at     ISO-8601 UTC
window           {since, until} — the bounds in force, stated even when both
                 are null so a slice is never mistaken for the whole corpus
dispositions     {status: available, as_of} or {status: unavailable, reason}
                 — whether the evidence store could be joined (below)
events_total     reportable review.* events (Critic reviews; native.review is
                 not one)
native_review    {runs, duration_measured, countable_runs, findings, by_stage}
                 — a development build's paired native review runs (#1130),
                 each run counted here only; the BLOCKING it rated is a finding
                 of its Critic round, so a stat block's `findings` holds it.
                 by_stage (schema 14) holds the same four figures per stage of
                 the paired Critic review (an event with no stage counts as
                 boundary)
skipped          {corrupt_lines, unknown_kinds, invalid_payloads}
overall          one stat block (below)
by_role_model_mode  [{role, model, mode, ...stat block}]
by_scope         [{scope, ...stat block}]
by_stage         [{stage, ...stat block}] — `inner` / `boundary` / null
by_span          [{span, ...stat block}] — `bounded` / `full` / `release`, cumulatives
                 only; the `full` entry adds `reasons` {decline code: count}
read_sort        {reviews, unsorted, never_read, changed, unchanged} — repeat
                 cumulatives' bundle files by what the branch had rated (below)
consolidated_by  {subagent-stop, explicit, session-end-backstop, native, unrecorded}
                 — review.critic events per `trigger`, every path listed even
                 at zero; `unrecorded` is events without a known value
above_reviewer_ceiling  {reviews, model_unrecorded} — reviews recorded on a
                 model above the reviewer ceiling (below)
top_files        [{path, actionable_findings, findings}]
files_attributed_total  count behind the top_files cap
learning         {written, fired, units_written, units_fired, units_uncited}
```

`learning` counts the learning-loop events: `written`/`fired` are events,
`units_*` are distinct `unit_hash` values. `units_uncited` is the SET of written
units minus the set of fired ones (never a subtraction of the two counts — the sets
are not nested, and on a repo whose corpus predates the telemetry they are disjoint): the
rules no review has ever cited among those WRITTEN since the telemetry shipped — a floor under
question 3 (whose full answer is the corpus's units minus the fired set), reported rather than
by hand. They are **not** in `events_total`, which counts reviews.

Stat block: `reviews`, `duration_total_seconds`, `duration_median_seconds`
(the reviewing models' **estimates** over every review that carried one, clocked reviews
included; null when no event carried one — kept because a published key is never dropped or
repurposed, and not what the human headline shows), `duration_measured` /
`duration_self_reported` (each `{reviews, total_seconds, median_seconds}` —
a clock read either side of dispatch, and the estimate of the reviews that have NO clock:
two disjoint populations, because a median over the mixture measures
neither; schema 6 added them — the human line leads with the first and labels the second an
estimate), `findings`
(`{blocking, warning, note, other}`: every finding on the round's fact, whatever its `source` — a
reviewer's, record-lint's, and since #1355 the paired native review's BLOCKING, so a development
build's rounds count the native blockers too; the fact's `source` field separates them), `remedies` (below), `findings_per_review`,
`actionable_rate` (0–1; severity-labelled — the human line calls it `severity-actionable`),
`dispositions` (below), `observations` (items a reviewer rated below a finding —
never counted in `findings`), `reviews_recording_observations`
(reviews whose event carried the array; events written before it existed are
excluded, so `observations: 0` over `0` recording reviews means *not measured*,
not *nothing demoted*). Schema 4 added the last two keys.

`remedies` reports, per severity (`blocking`/`warning`/`note`/`other`), whether a finding ships a
fix plan: `{findings, with_remedy, blank_remedy, no_remedy_field, rate, median_words}`. The severity
label says what a finding is worth and the remedy beside it is what makes it read as work, so the two
can disagree — a NOTE carrying a finished fix plan is indistinguishable from a WARNING at the moment
the builder decides what to do. Three outcomes are counted, not two: **absent** (no `recommendation`
key at all) is a different claim from **blank**, because a `review.pr` event's findings carry
`{goal, severity, file, line, summary}` and have no remedy field in their schema. `rate` is over
findings whose schema HAS the field, and is `null` when none does — reporting 0% there would be a
claim about a population's behaviour that its schema cannot support. Schema 7 added the key.

`dispositions` reports what the builder **did** with the blocking and warning findings of the
block's reviews, which `actionable_rate` cannot: a finding that was fixed and one that was accepted
and left carry the same severity. It is read from the clone-shared evidence store, once per run.
A ledger `review.*` event joins when its `review.fact_id` names a review the store holds. Each
finding's outcome comes from `stats.finding_outcome`, the rule `prawduct-hook stats` and
`render-dispositions` use, so the reports never disagree about a finding.

- `status`: `available`, or `unavailable` with a `reason` (outside git, no store yet, unreadable).
  When it is unavailable, the block carries no counts and no rate rather than a 0%, and every
  severity figure is unchanged.
- `joined_reviews` / `unjoined_reviews`: every review in the block is in one of the two. A
  `review.pr` event carries no `fact_id`, so it is always unjoined, and so is an event whose fact
  is not in this clone's store. The rate is over the joined reviews only.
- `by_outcome`: blocking and warning findings of the joined reviews, by `stats`'s outcome names
  (`fixed`, `fixed_unreviewed`, `filed`, `accepted`, `waived`, `waived_inherited`,
  `undispositioned`, `other`). A finding with no `fid` is `other`. Schema 12 added
  `waived_inherited`.
- `answered` and `acted_on_rate`: the same definition as `stats` (§ below, through the one
  helper `stats.acted_on`). `acted_on_rate` is `null` when nothing was answered.

The window selects reviews; their outcomes are read as the store stands now, and the top-level
`dispositions` header states that moment as `as_of`. Schema 9 added the key.

### Windowing (`--since` / `--until`)

Both bounds are **inclusive**, and a bound shorter than a full timestamp names a **period** rather
than an instant: `2026` is a year, `2026-09` the whole of September, `2026-09-01` that whole day.
Compared as bare strings every one of those excludes its own period, which silently shortens
whichever window the bound closes — and the window a before/after comparison closes is the one the
conclusion is read from. A full timestamp is parsed, so a zone offset means what it says.

**The window scopes the read, not the result.** Reviews, skips and the `learning` tallies all
describe the windowed population, so two adjacent windows partition the corpus and a `--json`
consumer summing them double-counts nothing. A human report carries a `WINDOW:` banner when either
bound is set.

The predicates live in `lib/timewindow.py` and are shared with `tools/pr-review-yield.py`, so the two
instruments grade a before/after split identically.

`by_stage` groups on the record's `stage` — `inner` (`chunk`, `final`, `verify-resolutions`) or
`boundary` (`cumulative`), stamped by `critic-begin` and carried through the fact and the findings
cache onto `review.critic` events. It is **read, never derived from the mode**: an event written
before the field existed groups under `null` (rendered "(unrecorded)"), and so does a `review.pr`
event, which carries none. Schema 5 added the key. This is the yield-by-stage query the
stage-keyed rigor norm (`nonfunctional-requirements.md` § Direction) was drawn to answer.

`by_span` groups `cumulative` reviews by the record's `span`: `bounded` (the delta since an earlier
boundary review), `full` (the whole bundle) or `release` (a release batch review, from the release
anchor; schema 15). All are listed even at zero. A cumulative event
written before the field reads `full`, which is true, because nothing was bounded then; its reason
is `unrecorded`. The `full` entry's `reasons` counts each recorded decline code (`gates.SPAN_FULL_*`),
so why a repeat ran full is a query. Other modes carry no span and are not grouped. Schema 11 added
the key. This is the bounded-cumulative lever's yield, read against its falsifier
(`.prawduct/artifacts/bounded-cumulative-design.md`).

`read_sort` sums how repeat cumulatives' bundles sorted (#1355): each judgeable subject file is
`never_read` (no boundary review on the branch rated it on every goal), `changed` (rated, and
differing from every rating) or `unchanged` (byte-identical to one that did not fail it), per the record's `read_sort`
(`gates.read_sort`). `reviews` counts the cumulatives that recorded a sort; `unsorted` the rest: a
first review, a sort that could not be derived, a release batch review (which never sorts), an
event from before the key. Schema 16 added it. Schema 17 added `native` to `consolidated_by`'s
paths: a round its paired native review's `submit` consolidated (#1355).
Which class a finding's files fell in is a query over the review fact, which carries the lists.

Mode keys are the short tokens (`chunk` / `final` / `cumulative` /
`verify-resolutions`), derived from the persisted verbose strings. `review.pr`
events carry `pr`.

Model keys are **folded to a family label** (`opus` / `sonnet` / `haiku` /
`fable`): one model is recorded under several id strings (`opus`,
`claude-opus-4-8`, `claude-opus-4-8[1m]` are all `opus`), so the aggregation
key collapses the aliases — otherwise the reviewer-model dimension fragments
into noise. An unfamiliar id passes through verbatim (never bucketed
under a known family). This folds **values, not keys**, so `schema_version`
holds; the raw id stays in each ledger line untouched, so the fold is a
read-time view, not a rewrite. The fold is `lib/model_tier.py`'s, the one the
reviewer ceiling applies.

A reviewer runs on the session's model up to Opus-class and on Opus-class above
it, so the model dimension shows the sessions' models, capped there.
`above_reviewer_ceiling.reviews` counts the reviews in the window recorded on a
model the dispatch would have capped — a stronger family, or an id nobody
recognises — judged by the dispatch's own function (`reviewer_model_for`), so the
count and the cap cannot disagree about a model. A review with no recorded model
is not counted as above; `model_unrecorded` says how many there were. After the
cap the count should only fall, and one that grows is a dispatch passing no model
on a session above the ceiling. Schema 10 added the key.

## `prawduct-hook stats [--json] [--by-build] [--since <stamp>] [--until <stamp>]`

What governance cost and what it caught, **per plugin version** (`major.minor`).
It reads the clone-shared evidence store, not the ledger. Every fact there
carries the plugin version that wrote it, and nothing is lost when a worktree is
deleted. The store also holds the review, resolution and disposition facts ingested
from other clones' notes (`refs/notes/prawduct`), so two clones of one product count
those reviews in both, and each finding's outcome once. `review-stats` answers a different question: what a review costs, by
mode and model, in this worktree. Exit 0 with a report (an empty store is an
answer); exit 1 on bad arguments or a store that cannot be read. `--since` and
`--until` scope facts by their `ts`, and take the same bounds `review-stats`
does. A finding's outcome is read from every fact, whatever its date, so a
finding raised inside the window and fixed after it counts as fixed.

The definitions (their one home):

**Cost**
- **rounds per scope**: reviews per work unit (a review's `scope`, else its
  branch), as median, p90 (nearest rank) and max. A unit whose reviews span a
  version bump counts once in each version.
- **review time**: measured only where the review's dispatch was clocked
  (`dispatched_at` to the fact's `ts`), as median per review and per scope.
  Reviews carrying only the reviewer's self-estimate are counted separately and
  never summed into the measured total, because the estimate runs high.
- **empty verify rounds**: `verify-resolutions` reviews that confirmed no
  resolution and raised no blocking or warning finding.
- **re-reviews**:
  - *same interval*: a review of exactly the (base, head) tree pair an earlier
    review covered.
  - *same head tree*: a review of a head tree already reviewed, whatever its
    base.
  - "Already reviewed" reads the whole store, so under `--since` a review of a
    tree reviewed before the window still counts.
- **stop blocks**:
  - Stops blocked, and stops blocked per recorded session. Only sessions with a
    `session-start` fact are counted, and only blocks from those sessions are
    divided by them, so a version whose early sessions predate the fact is not
    inflated.
  - Blocks by gate.
  - *loops*: (session, gate) pairs where one gate blocked three or more times in
    a session. A Stop that passes records nothing, so "consecutive" cannot be
    measured.
  - Blocks by gate and reason (`by_gate_reason`), with `unspecified` for a
    block that recorded none.
  - *verdicts*, for a gate with a rule (`stats.SLIP_WHEN_OBSERVED`): each block
    is a **catch** when the harm the gate guards against was real when it
    fired, a **slip** when the turn's words were wrong but the situation was
    already handled, and **unclassified** when the deciding observation is
    absent or `null`. The rules can be revised, because they are applied at read
    time:
    - `clear-reason` is a slip when `notes_present`: the content had a home, and
      the reason only failed to name it. It is a catch when notes were absent
      and `session_changed`: a clear would have lost what only the turn held
      about work the session did. In a session that changed nothing, the turn
      is an answer its reader has just read, and whether clearing it loses
      anything is a judgment no observation makes, so it is unclassified, as is
      a firing recorded before `session_changed` existed
      (`stats.CATCH_REQUIRES_OBSERVED`). Its firings are observations, not
      blocks, since #1131 (counts across that change do not compare: a block
      forced a rewrite, so one bad close fired once, while an observation
      fires once per Stop that carries it), scored by this same rule under
      *observed only*.
    - `clear-verdict` is a slip when `work_live`: the hold was right, and only
      the disposition label was wrong. Since `clear-gate-telemetry` the gate no
      longer fires on `YOUR TURN` with `work_live`, so its slips are only
      `COMPLETE` turns, and its counts on either side of that release do not
      compare. Nor do `clear-reason`'s catches, which then began to require
      `session_changed`. Otherwise a reader was told to keep a
      session open for nothing, which is a catch. `work_live` is a live Critic
      review, or harness background work while the forward notes are empty:
      since `clear-verdict-delegates` a clear is known to stop no background
      agent, so background work beside written notes is a hold for nothing, and
      `work_live` counts on either side of that release do not compare. Whether
      the notes describe that work, and a finished delegate whose output was
      never read, are not observable, so this rule leans towards catch, which
      is the direction that keeps a gate. Its firings are now observations, not blocks
      (counts across that change do not compare), scored by this same rule
      under *observed only*.
    - `close-pointer` has no rule: a reason that points by position is the
      defect whatever the session's state, so no observation separates a catch
      from a slip. Its firings are counted by kind only.
- **observed only**: firings of a Stop check that records without blocking
  (`stop-observed:` facts), by check, with the verdicts above. Never counted
  in stops blocked or guard refusals.
- **guard refusals**: control firings other than Stop blocks, per recorded
  session (the same rule), by guard, and by guard and reason
  (`by_guard_reason`). A base-advance transfer grant shares their sink, but it
  is a pass, so it is counted under Benefit instead.

**Benefit**
- **findings**: per severity, raised, then what became of each one.
  - Each finding's state comes from the same rule `render-dispositions` uses
    (`dispositions.finding_state`), so the two reports never disagree about a
    finding.
  - A resolution outranks any disposition; among dispositions, the newest
    wins.
  - Outcomes are fixed (a verify pass confirmed it), fixed_unreviewed (recorded
    fixed with no review), filed, accepted, waived, waived_inherited
    (consolidation waived a failure the base tree already had; schema 4) and
    undispositioned. Anything else lands in `other`, including a state a later
    plugin adds or a malformed finding.
  - *acted on* = (fixed + fixed_unreviewed + filed) / (those + accepted +
    waived). Undispositioned and waived_inherited findings are left out of the
    rate (the latter is a fact about the base, not an answer to the finding)
    and reported beside it. The denominator is exported as `answered`.
- **distinct findings** (`findings_distinct`, schema 5): the findings counted
  under *findings*, with each likely-duplicate group counted once (the grouping
  the review's findings file shows, `critic_consolidate.likely_duplicate_groups`,
  recomputed from each review fact). It sits beside the per-finding counts, which
  keep their meaning so a series stays comparable across versions.
- **blocking fixed by goal**, and **blocking and warnings fixed per scope**.
  Both kinds of fixed count.
- **red suite runs**: recorded suite runs with a failure.
- **command runs** (`command_runs`, schema 6): recorded runs of one declared command
  (`test-command-run`, narrow reruns left out), and how many had a failure. A full record writes
  one per command beside its suite run, so this tally overlaps *red suite runs* and is never
  added to it.
- **transfer grants**: base-advance transfers that granted, each a review round
  the transfer saved, per recorded session.
- **stage line** (`stage_line`, schema 7; definitions' one home is
  `stage_line.summary`): turns measured, turns that compared a stated stage
  (agree plus disagree) against the sample size, whether the sample is complete,
  the turns by reason (agree, disagree, absent, malformed), and the two
  directions kept apart — compared turns with a stage stated that the hook did
  not see (a model error, or a gap in what the hook can see: a test run outside
  the recorder, a plan document it does not recognise), and compared turns with
  a stage the hook saw that the turn did not state (a model miss) — in total
  (`by_direction`) and per observable stage (`by_stage`). It is the evidence for deciding whether the stage line
  needs a check (owner ruling 2026-12-04), so it is a measurement, not a benefit,
  and it is listed here only because it shares this report.

Rates with no denominator print as `-` (`null` in `--json`), never as zero.
`--json` carries `schema_version`, `project`, `generated_at`, `window`,
`schema_ahead` (facts a newer plugin wrote, not counted) and `by_version` (each version carries `stop_observations` beside `stop_blocks` from schema 3), keyed
by `major.minor` (`unknown` when a fact names no version).

`--by-build` splits each version by the plugin build that wrote the fact
(`actor.build`: the plugin checkout's commit sha, `+dirty` for a working tree).
Every dev build of one version shares its version string, so this is how two
dev builds are told apart. Facts with no build (a marketplace install, or ones
written before the field existed) form one `unstamped` row. Each row is defined
exactly as a version's numbers are, over that build's facts, so rows need not
sum to the version's totals: a session that ran on two builds counts in both.
Builds are listed in the order the store first saw them. The human report prints one block per build instead of
per version, and `--json` adds `by_build`, keyed by `major.minor` and then by
build, beside an unchanged `by_version`. The contribution report never carries
the build: it stays at `major.minor` plus the dev flag.

## `prawduct-hook contribute [--json]` and `contribute --send [--approve sha256:<digest>]`

Anonymous stats contribution, **off unless the product's owner opts in**. The
`Stats contribution` row in `.prawduct/artifacts/project-preferences.md` says
`never`, `ask` or `always`. The template ships it unset, and an absent, unset,
misspelled or unreadable row reads as `never`.

- **Bare** previews every pending report's exact bytes and one digest over them,
  and opens no socket. `--json` gives `pending` (window and report) and `digest`.
- **`--send`** sends each report as one POST to prawduct's collector, whose
  address is a plugin constant. Under `ask` it needs `--approve` with the
  previewed digest; under `always` it needs none. Exit 2 when the product has not
  opted in, the digest does not match, or the store holds facts a newer plugin
  wrote; exit 1 when a send fails.
- **A report** covers one ISO week for one plugin version, offered once the week
  ended at least seven days ago, and only the eight most recent such weeks. It
  carries only keys from `lib/contribution_schema.json`, the allowlist, and every
  value is an integer, a stepped number, a fixed-list value or a volume band.
  The metrics are this file's `stats` definitions over that week, coarsened, and
  a metric whose denominator is under the schema's floor is left out.
- **Sent at most once.** A window is recorded as sent before its request, in
  `<git-common-dir>/prawduct/contributions.json`, and the record is withdrawn only
  when the report provably was not stored: the request never arrived (a refused
  connection, a failed proxy tunnel or TLS handshake), or the reply says so (400,
  429 or 503). A send that may have arrived keeps its window spent.
- **Where it shows up:** under `ask` or `always`, the session briefing says when
  reports are waiting, and it names a row that is present but misspelled.
  `/prawduct:janitor` asks once whether to opt in, while the row is absent or
  still unset.

## `prawduct-hook aggregate-stats [<product-dir>...] [--from-file <list>] [--bundles <file-or-dir>]... [--collector] [--json]`

Governance stats pooled **across products**, per plugin version. It has two
inputs, and both are in the contribution report's shape, so every number has
one definition:

- **Local products the operator names**, as arguments or one per line in
  `--from-file` (blank and `#` lines are skipped). Each product's evidence store
  becomes the weekly reports `contribute` would build for it, over every settled
  week rather than only the eight it offers. Nothing is discovered. A product that
  cannot be read is skipped with its reason, and the rest still report. The
  reasons are `invalid-path`, `not-a-git-repo`, `no-store`, `unreadable-store`,
  `same-store` (a second path into one clone, whose worktrees share a store) and
  `unreadable-sent-record`.
- **Contributed reports** from the collector's daily bundles. `--bundles` reads
  one file, or every `*.jsonl` in a directory. `--collector` fetches every bundle
  the collector's index lists, from the origin of the pinned upload endpoint.
  Only `--collector` opens a socket: a GET with redirects refused and each
  response capped. Every line is re-validated against the allowlist. A line that
  fails is counted under `refused`; a line written under a newer allowlist
  schema is counted under `schema_ahead`, since a newer prawduct can read it.
  Identical lines are kept, because two contributors can send identical reports.

**Counted once.** When contributed data is included, a window the product's
clone has already sent is left out and counted as `already_contributed`,
because it is in a bundle. So name every bundle when using `--bundles`: a window
sent on a day whose bundle is not named appears in neither input. A report sent
but not yet flushed is missing for up to a day.

**Per version** (`major.minor`, with `-dev` for dev builds; versions never
pool):
- reports by origin;
- the first and last ISO week;
- a count of reports per volume band;
- for each metric, `n`, `median` and `trimmed_mean`, which drops a tenth of the
  values from each end, rounded down.

Each report is one product-week for one version, and every number is over
reports. A metric a report left out under its floor is absent there, not zero,
so `n` varies by metric. The view uses medians and trimmed means because bundle
lines carry no identity, so a poisoned line cannot be found.

Exit 0 with a report (no reports is an answer); exit 1 on bad arguments, a
`--bundles` path that cannot be read, or a `--collector` fetch that fails, since a
view missing some bundles would look complete. `--json` carries
`schema_version`, `generated_at`, `sources` (`local`, `local_skipped`, and
`contributed`, which is `null` without a bundle source) and `by_version`. It
writes nothing.
