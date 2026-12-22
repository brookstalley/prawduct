# Issue #1309: the build-cycle stage in each turn's close (requirements)

`status: ratified · stage: design · area: session-continuity · kind: feature · added: 2026-12-04 · source: user (Draupnir PW15) · issue: https://github.com/brookstalley/prawduct/issues/1309`

Related: #1310 (a close reader other programs can call, Draupnir PW1/PW2), #1311 (a version for
the closing-line grammar, PW3), #1293 (when prawduct relies on declaration vs passive detection).
The grammar's prose home is `plugin/methodology/session-hygiene.md`; its code home is
`plugin/lib/standing_block.py`.

## The need

Draupnir, the owner's work-tracking product, shows every session on one page. While nobody is
needed, each session shows its **stage** on a nine-arc ring: understanding, planning, building,
testing, critic, then PR open, merging, CI and live. The forge and the deploy tool supply the last
four. Only prawduct knows the first five.

Draupnir has no process on the session's machine and reads no repo storage. aidc gives it two things
per session: each finished turn's text, and live state changes (working, idle, waiting on permission,
failed, ended). For now the stage therefore has to be in the turn's text, in a form a program reads
reliably. A JSON record alongside the turn would need a new aidc requirement, and aidc reviews are
Draupnir's critical path. That route is for later, if a single line of text proves insufficient.

What Draupnir told us (session draupnir-3f, 2026-12-04):
- The stage at the end of a turn is enough. aidc's live busy and idle signals already show whether
  a session is running.
- A wrong stage is glance-only. Ordering, urgency, notifications and the action shape never read it,
  so it can't hide or misroute an ask. It does erode trust ("calm, but not hiding anything"), so
  `none` is better than a guess.
- prawduct's cycle maps onto the ring: understand → understanding, plan → planning, build → building,
  verify → testing, and both Critic and reflect → critic.
- `none` (a governed session outside a build cycle) must differ from *absent* (prawduct isn't writing
  the line). Both draw no stage, but absent lets Draupnir say why.
- Two stages at once is an ordered set. Draupnir shows the later one (its inference, not yet confirmed
  by its owner).
- A plan or chunk id is welcome but not needed.

## Owner rulings

Recorded in `.prawduct/owner-rulings.md`, both entries dated 2026-12-04.

- The model writes the stage. No Stop-hook check blocks on it. A check is added only if the model's
  self-report proves unreliable.
- A committed per-repo switch, a `project-preferences.md` row, turns the line on for every session in
  that repo, whoever runs it.
- The stage is a well-structured line of its own. It must not be mistakenly read from history or
  from quoted text. It is a visible `Stage:` line, not a hidden comment.
- The Stop hook compares the stated stage with what it can observe, blocks nothing, and reports how
  often the two disagreed once it has enough turns.

## Requirements

**The line**

- R1. With the switch on, a turn that closes writes a stage line: `Stage: <stage>[ + <stage>…]`.
  Each stage is one of `understanding`, `planning`, `building`, `testing`, `critic`. Alternatively
  the line is `Stage: none`, which never combines with another stage. Stages are written in cycle order.
- R2. **Position is what makes it the stage.** The stage line is the unquoted non-blank line directly
  above the one-line close, where the close is the line `standing_block` already finds: the turn's
  last line, or the line just before `**Needs you:**`. A blank line separates the two so markdown keeps
  them apart. Text shaped like a stage line anywhere else is prose. That covers an earlier draft
  close, an example, and anything quoted in a code fence, blockquote or indented block.
- R3. The line changes nothing about how the close is read. The close keeps its place (the last
  line, or just before the asks), and every existing reader of the close returns what it returned
  before.
- R4. The reader returns one of three answers, kept distinct: a stage set, `none`, or absent (no
  stage line above the close, or no close). A line that leads with `Stage:` but carries an unknown
  or contradictory value (`none` alongside a stage) reads as *malformed*. Malformed is reported
  apart from absent, and the reader never guesses a stage from it. Markdown decoration (`**Stage:**`)
  and out-of-order stages are accepted, and the set comes back in cycle order.

**The switch**

- R5. A `project-preferences.md` Workflow row, `Stage line`, read through
  `core.read_preference_row`. `on` turns the line on. A missing row, `off`, or anything unreadable
  is off. Off is the default, so a repo that doesn't feed Draupnir pays nothing.
- R6. With the switch on, every session in the repo is told to write the line. That covers
  startup, `/clear`, resume, compact and fork, through the session briefing. With it off, nothing is
  added to any session's context, and the always-injected digest doesn't mention the line.
- R7. The switch is on in this repo. Turning it on in the owner's other repos is the owner's act,
  done in each repo.

**Measuring the self-report (non-blocking)**

- R8. With the switch on, the Stop hook works out which stages it can observe this turn:
  - critic: a live Critic review, a review or resolution fact recorded this turn, or a reflection
    written this turn
  - testing: a test run recorded or in progress this turn
  - building: judgeable files changed this turn, in the working tree or in commits
  - planning: a build plan or requirements artifact changed this turn

  It never infers `understanding` or `none`. "This turn" means since the previous Stop in this
  worktree, or since session start for the first turn.
- R9. The hook compares the observed set with the stated one and records the result. It never
  blocks, never fails the Stop, and never changes another gate's verdict. Disagreement is recorded by
  direction, because the two mean different things: a stage observed but not stated is a model
  miss; a stage stated but not observed may be a model error or an observation gap (tests run outside
  the recorder, for example). A missing or malformed line under the switch is recorded too.
- R10. Recording is bounded. It stops once it has a sample large enough to judge, per plugin
  `major.minor`, so the clone-shared evidence store doesn't grow with every turn forever.
- R11. Once the sample is complete, the owner is told: the disagreement rate in each direction and by
  stage, the missing and malformed rates, and that this is the evidence for deciding whether a
  check is needed. `prawduct-hook stats` reports the same numbers at any time.

## Non-goals

- A blocking check on the stage. That needs the owner's call, on R11's evidence.
- A structured record outside the turn text (the R100(6) file plus a new aidc requirement). That
  comes later if text proves insufficient.
- A close reader that other programs can call (#1310) and a grammar version (#1311). Until those
  land, Draupnir parses against `session-hygiene.md`.
- A stage that updates mid-turn. A plan or chunk id on the line.

## Open questions

- Q1. Does aidc's `content` carry the whole turn or only its final message? If a blocked turn's
  continuation writes no close, the final message has no stage. *Inferred:* aidc reads the Stop
  hook's `last_assistant_message`, the same text this hook reads. The answer belongs to Draupnir and
  aidc, and nothing here depends on it.
- Q2. How large a sample is "enough" (R10)? The plan proposes a number with its reasoning, for the
  owner to veto.
