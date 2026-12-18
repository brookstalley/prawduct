# Issue #1358: a plan review before a chunked plan's first chunk (design)

Status: **proposed, for the owner**. Written 2026-12-18 against develop 71436402. The ruling that the
review exists, its cap and its place are settled (`documentation/issues/1355-design.md` decisions 7
and 8; `.prawduct/owner-rulings.md`, entries "#1355: the plan review, its replay test, the first build
plan, the push" and "#1355: five asks ruled, and how the build is run"). This document settles how it
is built. The questions that need the owner are under "Decisions for the owner"; each carries a
recommendation.

## The goal

**Settle the decisions a plan forces before code is written to one answer.** The replay
(`1355-design.md` "What a replay says it would have caught") found the questions covered 24 of 65
mid-build decisions that were knowable from the plan, and 11 of 153 later review findings. The plan
review exists for the first number. It is not expected to shorten the review loop, and nothing below
should be measured as if it were.

## What #1358 asks for (acceptance, restated)

- A1. A chunked plan's first chunk does not start until the plan review has run once and the owner has
  answered or dismissed each question.
- A2. Output is questions only, at most five, the ones rated blocking first.
- A3. A second run on the same plan is not offered.
- A4. The share of questions the owner marks useful is recorded, so yield can be read.

Scope-out (from the issue): unchunked or short plans; any change to what code reviews read (#1355);
re-running when a plan is amended.

## Constraints the design inherits

- **Every Critic mode is anchored to git, and there is no non-git mode, by decision**
  (`plugin/skills/critic/review-cycle.md` "Reviewing a proposed artifact"). The plan is a tracked
  file, so the review anchors to the commit that holds it (`1355-design.md` constraints). It still
  must not be a *fifth Critic mode*: a review fact in the evidence store is read by coverage
  composition and chunk state (`plan_status.chunk_states`), and the issue says the plan review
  "marks no file as read". So it writes no review fact.
- **"Short plan" already has one owner**: `critic_mode._short_plan_shape` /
  `short_plan_deferral` (at most `SHORT_PLAN_MAX_CHUNKS` = 3 chunks, no chunk declaring `Critic mode:`,
  no risk surface changed). Eligibility must reuse that owner, not restate it.
- **Which plan governs a checkout is the binding** (`work_unit.resolve`); nothing walks for plans on
  its own.
- **Prawduct sees a turn only at Stop** (SessionStart + Stop are its only hooks). Nothing can refuse
  an edit before it happens; "does not start" can only be enforced at the end of the turn that
  started it, and at the reviews that certify a chunk.
- **A produced channel needs a named consumer in the same change** (core learnings). The yield
  record's consumer is `prawduct-hook stats`.
- **When the owner rules, their words go to `.prawduct/owner-rulings.md`**
  (`plugin/methodology/building.md` "When the Owner Rules"). Answers to plan-review questions are
  rulings like any other; the plan-review record points at them rather than restating them.

## The design

### 1. Who owes one (eligibility)

A plan owes a plan review when the checkout is bound to it and **all** of:

- it is **not short by shape**: more than `SHORT_PLAN_MAX_CHUNKS` chunks, **or** any chunk declares a
  `Critic mode:` (the plan opted into per-chunk review, which is exactly the "keystone seen early"
  case the short-plan rule names);
- **no chunk has started**: none is done, dropped or built (`plan_status.chunk_states` and
  `plan_status.built_chunks`). This exempts every plan in flight when the feature ships, and it is the
  "first chunk" in the issue's own words;
- the plan has **no plan-review section** (§3) — the once-only rule.

The risk-surface arm of the short-plan rule is deliberately **not** used. It is evaluated against the
tree, and before the first chunk the tree holds nothing to evaluate; a short plan whose later chunk
lands on a risk surface already loses its deferral and gets per-chunk review, which is the remedy the
existing rule provides.

Owner of the predicate: a new `critic_mode.plan_review_owed(project_dir, prawduct_dir, plan,
progress) -> PlanReviewOwed(owed: bool, reason: str)`, beside `_short_plan_shape`, calling the same
shape checks (chunk count, `_declared_chunk_modes`) rather than copying them. Every reader (the
skill, the Stop gate, `critic-begin`, the session digest) asks it. It fails **toward not owed** when
the plan cannot be read: an unreadable plan already has louder surfaces, and a gate that blocks on a
parse failure would stop building over a typo.

### 2. How it runs

`/prawduct:critic plan` is the entry point (the Critic skill owns review dispatch; a new skill would
be a second home). It is a route inside the skill, not a value of `Critic mode:` and not an answer of
`infer-critic-mode`, so the four-mode tables stay true.

1. `prawduct-hook plan-review begin` — code, no model:
   - asks `plan_review_owed`; refuses with its reason when not owed (A3: on a plan that already has a
     section it says "this plan was reviewed on <date>; the review is not repeated").
   - requires the plan to be **committed** and unchanged in the working tree, and records the
     commit and the plan's blob sha. That is the git anchor.
   - writes a dispatch manifest to `.prawduct/.plan-review/manifest.json` (gitignored, like
     `.critic-partials/`): plan path, anchor commit, blob sha, the plan's `refs`, the governing
     artifacts `prawduct-hook jurisdiction` ranks for the plan's area, the owner-rulings path, the
     reviewer model, and the output path.
2. **One reviewer**, a fresh subagent with no build context, on the model and effort the Critic's
   reviewer uses (the replay ran Opus at high effort, per the ruling). Its brief is the replay's
   reviewer brief (`.prawduct/research/review-gates-1355/replay-briefs.md`), moved into the plugin as
   `plugin/skills/critic/plan-review.md` with four edits:
   - the tree is the live checkout at the anchor commit, not an export;
   - **at most five questions**, the ones rated blocking first, then by importance (A2; the replay
     allowed eight and its blocking-rated ones matched later items 15 in 24, the rest 14 in 37);
   - the Critic's no-execution contract replaces the replay's "work only inside TREE" sentence;
   - the output schema drops `files_read` from the owner-facing record (kept in the manifest
     directory for audit) — it must not be confused with a review fact's `files_reviewed`.
3. `prawduct-hook plan-review record` — code: validates the reviewer's JSON (≤ 5 questions; every
   `blocking` before every `ask`; each has `kind`, `question`, `checked`; the manifest's anchor and
   blob sha still match the plan) and writes the plan section (§3). It writes **no** evidence-store
   fact, so coverage, chunk state and review budgets never see it. Zero questions is valid and closes
   the review at once.
4. The builder puts the questions to the owner **in one batch**, verbatim, leading with its own
   reading where it has one (the alignment pass's "Ask, in one batch" form,
   `plugin/methodology/building.md`).

### 3. Where the record lives: in the plan

A `## Plan review` section in the build plan, written by `record` and closed by `close`:

```markdown
## Plan review

<!-- prawduct:plan-review v1 anchor=<short sha> blob=<sha> reviewed=2026-12-18 -->

1. **[blocking · B]** Where does the record of what each review read live — on the review fact, or in
   a sidecar the PR gate reads? *Checked: data-model.md, 1355-design.md decision 10.*
   - **Answered 2026-12-18** (owner-rulings "#NNNN plan review"): on the fact. · useful: yes
2. **[ask · C]** …
   - **Dismissed 2026-12-18**: "already obvious from the design". · useful: no
```

Why the plan and not the evidence store or the rulings file:

- The plan is tracked, so the once-only marker and the answers reach every clone and every later
  session without a new channel, and the boundary review reads them as part of the bundle.
- The answers are decisions about the plan; the plan's Goals already record such decisions
  (`plugin/methodology/planning.md` "Goals"). The rulings file still gets the owner's words, and the
  section cites the entry, which is the existing norm.
- The evidence store is the wrong home by constraint: a fact there is read as coverage.

The section format has **one owner**, a new `plugin/lib/plan_review.py`: a reader (questions,
dispositions, open count, useful marks) and a writer that re-reads what it wrote before it lands, the
`plan_mint` pattern. The writer only edits inside the section's delimiters (the `<!-- -->` header to
the next `## `), and refuses when it cannot find them — it never "writes to EOF".

`prawduct-hook plan-review close <n> --answered|--dismissed --useful yes|no --ruling "<entry title>"`
records one disposition. `--answered` requires `--ruling`, so an answer always has the owner's words
somewhere they live. A question is **open** until it has a disposition; the review is **complete**
when none is open.

### 4. Enforcing "does not start" (A1)

Two checkpoints, both asking `plan_review_owed` plus the section's open count:

- **Stop gate, new id `plan-review-owed`.** Blocks a turn's end when the bound plan owes a review, or
  has one with open questions, **and** the turn observed building: a judgeable file changed this turn
  that is not the plan itself or under `.prawduct/` — the same predicate as review coverage and the
  stage line's building observation (#1350's comment rates it "close to certain"). The block names
  the remedy: `/prawduct:critic plan`, or the open question numbers. It never blocks a turn that only
  wrote or committed the plan, ran the review, or asked the questions, so the turn that hands the
  owner the batch ends normally and waits for them.
- **`critic-begin` refuses** a `chunk`, `final` or `cumulative` review that would name a chunk of a
  plan whose review is owed or open, with the same remedy line. This is what stops a first chunk from
  being certified done even if the Stop block was waived.

A waiver is the existing `.gates-waived` route with a recorded reason, which is the
"first-class recorded opt-out" the gates learnings ask for. A plan-review waiver also writes a
one-line section (`<!-- prawduct:plan-review v1 waived=… -->` and the reason), so it counts as
"reviewed" for A3 and as zero yield for A4, rather than silently vanishing from the denominator.

The agent is at the write (gates learnings, "who is at the write"): the honest limit is that the
agent records the owner's disposition, and code cannot verify a human said it. The `--ruling`
requirement puts the owner's words in the rulings file, where the boundary review's Records Pass
already reads, and a dismissal with no quoted reason is refused by `close`.

### 5. Recording yield (A4)

- `record` appends a `review.plan` event to the governance-event ledger (`plugin/lib/ledger.py`;
  readers skip unknown kinds, so the addition is additive): plan scope, question count, blocking
  count, reviewer model, duration, tokens when known.
- `close` appends `review.plan.disposition` per question: number, rating, kind, answered/dismissed,
  useful.
- **Consumer, same change:** `prawduct-hook stats` gains a "plan review" line per plugin version:
  plans reviewed, questions asked, share marked useful, share of blocking-rated marked useful, and
  waivers. `plugin/docs/governance-telemetry.md` documents it.

### 6. Methodology and documents that must agree

A mechanism change is done when every artifact describing it agrees (core learnings). Search for the
claims, not the tokens, at build time; the known sites are:

- `plugin/methodology/planning.md` "Build Planning": after the plan is committed and presented, a
  plan that owes a review gets one before the first chunk.
- `plugin/methodology/building.md` "Before You Build": the plan review is how a chunked plan's
  alignment pass reaches the owner.
- `plugin/skills/critic/SKILL.md` and `review-cycle.md`: the `plan` route, and that it is not a mode
  and writes no review fact; the "no non-git mode" paragraph gains a sentence saying why this does not
  contradict it.
- `documentation/work-model-spec.md` A4 ("a diff-less plan review doesn't exist"): superseded.
- `plugin/templates/build-plan.md`: no placeholder section (the writer adds it); one line under the
  plan's cadence note saying a plan of this size gets one.
- `.prawduct/artifacts/data-model.md`: the two ledger kinds and the plan section.
- `plugin/hooks/gates.json`: the `plan-review-owed` id.
- `documentation/issues/1355-design.md` decision 8: a pointer here.

## Decisions for the owner

1. **How hard the Stop gate is.** *Recommend: block, on observed building only (§4).* The issue's
   acceptance says the first chunk "does not start", which a warning cannot deliver; blocking only on
   observed building keeps it off every turn that is asking or waiting. Alternative: warn at Stop,
   refuse only at `critic-begin`, which costs nothing per turn but lets a whole chunk be built before
   anything says no.
2. **How "useful" is marked.** *Recommend: the builder asks it in the same batch ("answer or dismiss
   each, and say which were worth asking"), and `close` requires it.* A default (answered = useful,
   dismissed = not) would make A4 measure dispositions, not usefulness: an owner answers plenty of
   questions they did not need asked.
3. **Does a ≤3-chunk plan that declares `Critic mode:` owe one?** *Recommend: yes.* Declaring a mode
   is how a plan says an early chunk is a keystone, which is the case the review is for. Alternative:
   chunk count alone (more than three), which matches the replay's sample (four or more chunks)
   exactly.
4. **Rollout.** *Recommend: everywhere at once, with `stats` read after the first ten reviewed plans
   to decide whether it stays.* `1355-design.md` "Measured after it ships" rolled #1130 out on
   development builds first, but that was a paired review with no per-turn effect; this one adds a
   gate, so a development-build-only rollout would govern only this repo and teach little.
   Alternative: development builds first, as #1130 did.

What would change these: if the replay's ~half-noise rate (32 of 61 matched nothing) holds in `stats`
with the cap at five, decision 4's review point is where the review is cut or reshaped.

## Build shape (for the plan)

Five chunks, which itself owes a plan review under decision 3's recommendation:

1. `lib/plan_review.py` (section reader/writer, validator) and `critic_mode.plan_review_owed`.
2. `prawduct-hook plan-review begin|record|close`, the skill route and `plan-review.md` brief.
3. The Stop gate and the `critic-begin` refusal.
4. Ledger kinds and the `stats` line.
5. The documents in §6.

Tests, each red-verified (core learnings: a check never seen to fail proves nothing):

- eligibility: a 4-chunk plan owes; a 3-chunk plan with no declared mode does not; a 3-chunk plan
  declaring a mode does (if decision 3 holds); a plan with one chunk done or built does not; a plan
  with a section does not; an unreadable plan does not.
- `record` refuses six questions, an `ask` before a `blocking`, a stale blob sha, and a second run.
- the writer edits only inside its section, keeps line endings, and refuses a section it cannot
  delimit.
- the Stop gate blocks a turn that changed a judgeable file with the review owed or open, and passes
  turns that changed only the plan or `.prawduct/`, and passes once every question is closed.
- `critic-begin` refuses a `chunk` review naming a chunk of a plan whose review is open.
- `stats` reads the two ledger kinds and ignores a ledger without them.

## Out of scope

Everything the issue scopes out. Reviewing a plan amended after its review. Using the plan review's
questions as findings anywhere. Any change to coverage, chunk state or review budgets.
