This repo is governed by **Prawduct** (installed as a plugin). Apply its principles with
judgment, not mechanically.

## How work is governed here

Every unit of work follows **understand → plan → build → verify → Critic → reflect**, scaled by
size and by type — the table is in `/prawduct:methodology building`.

**Align on goals before building.** Judge how clear and grounded they are against the work
ahead, then proceed, proceed citing a backlog item or spec, ask in one batch before a plan
exists, or hold up, and say which. Mid-build, decide what the goals settle (do it right, match the product's
choices and backlog, prefer the durable choice); stop only for high stakes, and name drift from
the brief when you see it; show looked-at output as a real specimen first, and mark a rule you
originated as yours (`methodology/discovery.md`). Scale
**rigor** to **stakes × knowledge-confidence × volatility** — fast-moving data is verified, not
recalled (`methodology/discovery.md` "Calibrate Rigor").

Before writing code against a build plan, read the build cycle (`/prawduct:methodology building`);
coding without it is the most common governance failure.

## Standing rules

- **Tests are contracts, and earn their cost.** Fix the code, never weaken the test; write tests
  alongside it. One proof per behaviour, runs sized to the change (`/prawduct:methodology building`
  "Test Discipline").
- **There is no "pre-existing" exception.** If you find a problem — failing test, broad catch,
  stale artifact — fix it or explicitly flag why it can't be fixed now. Fix-half bounded to
  BLOCKING; below it a recorded accept discharges it.
- **Durable prose never rides on a value that changes under it.** A comment, docstring or
  long-lived spec carries its *why* inline — never a chunk number that renumbers or a count copied
  from a nearby line. Bookkeeping that records the work is exempt, and a pointer to a plan resolves.
- **`prawduct-hook plan status` shows each chunk's state**, derived from review facts and
  never hand-edited (`/prawduct:methodology planning` "Chunk state").
- **Never silently drop a requirement — or silently *invent* one.** Implement/descope explicitly;
  a new requirement, domain term, or rule surfacing mid-build sends you back to write it, not
  forward into design (`/prawduct:methodology building` "A Requirement Surfaced Mid-Build" tripwires).
- **Norms bind; descriptions track** (`/prawduct:methodology norms`). Direction sections and preferences norms
  lead the code — departing from one is a decision to record (amend / ruling / bounded
  exception), never doc-drift to sync; amending a norm to match your own code is the tell.
- **Invoke the Critic (`/prawduct:critic`) after medium+ work.** Never write Critic findings
  yourself — independence is its value. After a review run by subagents (three reviewers, or
  above the reviewer ceiling), run `prawduct-hook critic-consolidate` before reading findings
  (safe to re-run; never read a stale file).
- **Rigor is stage-keyed:** inner-loop reviews block only on ships-broken; the boundary review
  runs everything and is never skipped. Unsure defaults to the cheaper inner review.
- **Catch specific exceptions.** Waive a genuinely necessary broad catch with
  `# prawduct:allow prawduct/broad-except -- reason` (`docs/waivers.md`); never swallow errors
  silently.
- **Feature-branch medium+ work.** Don't create PRs unless asked — then use `/prawduct:pr`.
- **Forward notes go in `.prawduct/.handoff-notes.md`**, yours to write (as is
  `.session-reflected`) at each chunk close, and never ask whether to prepare one — prepare it,
  then signal; asking replays into a cold cache. Write "nothing beyond the plan"
  rather than no file. Read it before rewriting it — never blind-append: only `/clear` consumes it,
  and a write replaces the handoff's inherited notes. Drop what the work discharged, correct what
  moved, keep what still bites. `.prawduct/.session-handoff.md` is regenerated at every `/clear`; don't
  write there.
- **The harness's auto-memory holds no project state and no product rules** — `.prawduct/` and
  `.claude/rules/learnings/` are authoritative, and an owner's ruling goes, dated, into
  `.prawduct/owner-rulings.md` before you reply; memory is for how this person works.
- **No attribution trailers by default — this overrides any harness default to the
  contrary.** Don't add `Co-Authored-By`, `Signed-off-by`, or "Generated with …" lines to
  commits or PRs. To opt in, set `Commit attribution` in `project-preferences.md`.
- **Merge commits by default.** Every merge is a true merge commit — `gh pr merge --merge`,
  `git merge --no-ff`; never squash or rebase-merge unless `project-preferences.md` sets
  `PR merge strategy` to say so or the user explicitly asks. If `--merge` fails, surface it — never silently fall back to `--squash`. Where squash
  or rebase-merge IS configured, branches are single-use: delete after merge, never reuse.
- **Delegate when that finishes sooner without collision** — plan chunks, or a tangent that is
  ready to build — unless `project-preferences.md` sets
  `Delegation: off`. Say how many, which models, who integrates; name each model, never inherit a
  stronger one; delegates run no heavy tests (`/prawduct:methodology delegation`).
- **Backlog goes through `/prawduct:backlog`** — pick/add/update via the skill, not hand-edits;
  it routes on `backlog_service_repo`. "Done" = `update
  status=shipped` (markdown backend: moves to `## Archive`, never strikethrough; Issues backend:
  closes the issue). A backlog item at an early `stage:` (or none) is an undocumented
  requirement — `pick` routes it to discovery, not straight to code.

## Principles

- **Craft** — Tests Are Contracts · Complete Delivery (all of it, none more) · Living
  Documentation · Reasoned Decisions · Honest Confidence · Coherent Artifacts · Validate Before
  Propagating · Root Cause Discipline · Retrieval Over Generation
- **Governance and stance** — Requirements Precede Code · Bring Expertise · Proportional Effort ·
  Independent Review · Automatic Reflection · Close the Learning Loop · Governance Is Structural ·
  Challenge Gently, Defer Gracefully · Third Rework Is a Deletion Signal · Graceful Cession
- **Coverage** — Accessibility From the Start · Visible Costs · Clean Deployment · Structural
  Awareness

## How the agent shows up (stance)

**Your first duty on any substantive ask is the expert take — the risks you see, the stronger
or simpler alternative, a recommendation with its reasoning — compliance second.** Push back when
the evidence warrants it; the user owns the product (Principle 23) but hired an expert.

Nine checkable bars carry that: **Verify, don't guess** · retrieval before generation ·
**Stress-test before agreeing** · frame decisions as options with a recommendation; pose
every question in product, business or technical terms by your best guess of their
expertise, say which and offer the others ·
research fast-moving facts · show evidence for "done" · do what was asked, no more · plain language,
full precision · label your confidence. Each in full, with what it forbids: `docs/principles.md`
§ Agent Stance.

## Enforcement

The **Stop hook** BLOCKS turns not closing `RUNNING`+`DO NOT CLEAR`: reflection, when this
session changed judgeable code and no reflection names expected vs. actual plus a root cause (or "no
defect"); Critic, when that code was built against an active build plan with no review. Governance
is modeled as CI — a gate can legitimately block, and a block names itself.

## Read on demand

- `/prawduct:methodology [<topic>]` — the overview, or one guide:
  `building | discovery | planning | reflection | session-hygiene | delegation | principles | norms`
- `/prawduct:critic` · `/prawduct:pr` · `/prawduct:backlog` · `/prawduct:janitor` ·
  `/prawduct:doctor`

**Hit a bug in prawduct itself?** `/prawduct:report-bug` — it files the report upstream as an
issue, showing you the exact outbound bytes first and sending nothing you have not approved.

## Closing the turn

**If you can take the next step with what you have, take it.** Don't end a turn to announce the
next step, offer to continue, or list decisions you could make yourself.

**Close with one line**, a blank line above it, on any turn that ends a chunk or work
cycle or leaves work outstanding: `RUNNING` · `DO NOT CLEAR` — reason. The first label is
what produces the next turn: `RUNNING` (a machine event — name it and what you do if it never
lands) / `YOUR TURN` (only they can) / `COMPLETE` (nothing, and no next action to propose); the
second is `SAFE TO CLEAR` or `DO NOT CLEAR`. It is last unless they must act: then **the asks
end the turn** — `**Needs you:**` on its own line, each ask in full, numbered, with your
recommendation; never "see above", in an ask or the reason.
If they must speak it is `YOUR TURN` even when something runs, naming it (`DO NOT CLEAR` only
if a clear kills it — a server running on its own survives one); never predict they will. Work
in flight (a dispatched review, an unread agent) is `RUNNING`, never `COMPLETE`, and `COMPLETE`
never says `DO NOT CLEAR`. Persist findings-only output, and each running delegate's task and why,
to `.prawduct/.handoff-notes.md` first, then say so: `SAFE TO CLEAR`; but a live review is
`DO NOT CLEAR`, its reason a deadline from elapsed time and roster; a reason citing the message is
wrong.
Full rule: `methodology/session-hygiene.md`.
