# Issue #1310: a close reader other programs can call (requirements)

`status: draft · stage: requirements · area: session-continuity · kind: feature · added: 2026-12-05 ·
source: user (Draupnir PW1, PW2) · issue: https://github.com/brookstalley/prawduct/issues/1310`

Related: #1309 (the build-cycle stage line, branch `feat/stage-line-1309`, requirements ratified in
`documentation/issues/1309-requirements.md` on that branch), #1311 (a version for the closing-line
grammar). The grammar's prose home is `plugin/methodology/session-hygiene.md` § The closing line.
Its code home is `plugin/lib/standing_block.py`.

## The need

Draupnir, the owner's work-tracking product, gets each finished turn's text from aidc. For every
turn it must know two things:

- **PW1, the close.** The disposition (`RUNNING`, `YOUR TURN`, `COMPLETE`), the clear verdict
  (`SAFE TO CLEAR`, `DO NOT CLEAR`) and the reason. Or that the turn has no close, so Draupnir
  doesn't invent one.
- **PW2, the asks.** The numbered items under `**Needs you:**`, each with its decision and, kept
  separate, its recommendation.

Prawduct's own gates already answer PW1 from the same text. A program outside prawduct can't, and
nobody answers PW2.

## What exists today (read from code on `develop`, 2026-12-05)

- `standing_block.py` is the one reader. It imports only `re`. Its public readers are
  `clear_verdict`, `disposition`, `verdict_line`, `contradiction`, `self_citation_match` and
  `positional_pointer_match`. They share one private walk, `_read`, which returns a kind (one-line,
  asks or fallback) and a `(disposition, verdict, line)` triple.
- Callers are `lib/gates.py` (`turn_declares_in_flight`, the contradiction and pointer checks) and
  `cmd_stop` in `plugin/bin/prawduct-hook`. All of them are inside the Stop hook. No subcommand,
  module contract or schema exposes the reading.
- The reader tells several cases apart internally but collapses them to `None`: no text, no close,
  two asks headers, a header that opens the turn, a quoted line before the header, a close after the
  header, and a close naming both verdicts. A program can't tell "no close" from "a close we
  refuse to read".
- The asks block is located (`_opens_asks`, the first unquoted `**Needs you:**` line), and then
  nothing in it is read. No code knows the item grammar: numbered items, the bold decision as the
  item's first line, then a *Recommend …* paragraph indented under it, or on the same line for a
  plain ask, and no recommendation for an ask with no choice in it (session-hygiene.md, the
  paragraph opening "A turn that needs the user ends with the asks").
- The older three-paragraph form (`---` rule, then `STATE`, disposition and verdict paragraphs) is
  still read for sessions on an older digest.
- On `feat/stage-line-1309`, `standing_block.stage` adds the stage line, with four distinct states
  (stated, `none`, absent, malformed), found from the close's position.

## Goals

- **G1.** Another program gets the same answer about a turn's close that prawduct's gates get, from
  the turn text alone, without importing prawduct internals or tracking its private names.
- **G2.** The asks are readable as items, with decision and recommendation separate, and a block
  the reader can't fully parse is reported as such, never silently truncated.
- **G3.** A change to the grammar can't silently break the outside reader: it breaks a test in
  prawduct first.

## Requirements

**One reading, two audiences**

- R1. There is one function that returns the whole reading of a turn as a single structured value.
  Gates and the outside interface both call it, so they can't disagree. The existing public readers
  either become views over it or are pinned equal to it by a test over the shared corpus (R9). This
  exports the answer, not the walker: callers get finished fields, not `_read`'s triple or line
  indices.
- R2. The reading is a pure function of the text. It reads no repo, environment, clock or plugin
  state, so its result is the same wherever it runs, whether inside the hook or on Draupnir's host.

**PW1: the close**

- R3. The reading reports the close's **state** as exactly one of these:
  - `read`: a single disposition and a single verdict.
  - `absent`: the turn has no close where the grammar puts one.
  - `ambiguous`: something is there but the grammar refuses it. The reason is one of a closed set:
    `both-verdicts`, `two-asks-headers`, `header-opens-turn`, `quoted-before-header`,
    `close-after-asks`, `no-single-disposition`.

  Callers that relax a gate still treat anything but `read` as "no permission". The distinction is
  for readers.
- R4. With state `read`: the disposition, the verdict, the reason (the line's text after the
  verdict and its separator, with markdown decoration removed), and the form, either `one-line` or
  `three-paragraph`.
- R5. The reading carries the facts the gates already derive from the text alone: `contradiction`
  (a handed-over disposition with `DO NOT CLEAR`), the self-citation kind and the positional-pointer
  kind. They are reported as facts, not as verdicts about the turn. Facts that need the Stop hook's
  observation, such as a live review, are not part of this reading.

**PW2: the asks**

- R6. When the turn has an unquoted asks header, the reading returns the ordered list of items.
  Each item has its number as written, its decision (the bold first line, decoration removed), its
  recommendation (the text opening on *Recommend*, inline or in the indented paragraph under the
  decision, or null when it has none), and its full raw text. The raw text is kept so a reader can
  always show what was written, even if it disagrees with the parse.
- R7. The asks parse is **tolerant and honest**. An item without a bold decision, with two
  recommendations, out of sequence, or with stray text between items is still returned. It is
  flagged with a per-item problem from a closed set, and the block carries an overall `clean` or
  `irregular` mark. Text in the block that belongs to no item is returned as such and never dropped.
  A fenced or quoted region inside an item stays part of that item and never starts a new one.
- R8. Reading the asks never changes how the close is found. The close rules in R3 are exactly the
  rules `_read` applies today, and the asks are read only after the close has been located.

**Stage (once #1309 lands)**

- R9. The reading includes #1309's stage with the same four states, `stated` (an ordered set),
  `none`, `absent` and `malformed`, read only from #1309's position. If #1310 ships first, the field
  is present and `absent`, so the schema doesn't change shape when #1309 lands.

**The outside interface**

- R10. A supported, documented entry point takes the turn text on stdin and writes the reading as
  one JSON object to stdout. It exits 0 for every text, including one with no close; non-zero is
  kept for usage or I/O errors. It needs no project directory, writes nothing, and is safe in an
  ephemeral worktree. Its JSON shape is a published schema. Removing or renaming a field is a
  breaking change. Adding one is not.
- R11. The JSON carries the grammar version the text was read under (#1311). Until #1311 defines
  versions, the field is present with a fixed initial value, so readers can key on it from day one.
- R12. Choosing the entry point is part of the design. At least these options get weighed:
  1. a `prawduct-hook` subcommand (`read-close`)
  2. `standing_block.py` published as a dependency-free module with a stable function
  3. both, the CLI wrapping the module

  The design answers Q1 first, because a CLI is useless to a reader that can't run prawduct.

**Conformance**

- R13. A corpus of turn texts paired with their expected JSON readings is committed in this repo as
  plain files. The corpus is not Python fixtures, so a reader in another language can run it. It
  covers every R3 state and reason, both close forms, each R7 problem, quoted look-alikes (fence,
  blockquote, indented), and the session-hygiene.md examples verbatim.
- R14. prawduct's own suite runs the R1 function over the corpus. A test pins the session-hygiene.md
  example closes to the corpus, so a prose change to the grammar that the reader doesn't follow
  fails here, before Draupnir sees it (G3).

## Non-goals

- Defining grammar versions or the bump rule. That's #1311. This item only carries the field (R11).
- Changing the grammar. No new labels, no new asks layout, no stricter close rules.
- Anything needing the Stop hook's observation of disk or process state, such as whether a
  `YOUR TURN` · `DO NOT CLEAR` has real work behind it.
- Reading aidc, or delivering the reading to Draupnir. Draupnir calls the reader.
- Judging ask quality, such as whether a recommendation was invented for an ask with no choice in it.

## Open questions

- Q1. **Where does Draupnir run the reader?** The #1309 requirements say Draupnir "has no process on
  the session's machine and reads no repo storage". If its host has no prawduct plugin install, a
  `prawduct-hook` subcommand doesn't help it, and the module, or the corpus alone (Draupnir
  reimplements against it), is the route. *Ask Draupnir's owner:* what language, which host, and
  is vendoring a single stdlib-only Python file acceptable?
- Q2. **Does aidc's text include the asks?** It matters if aidc hands over only the final message
  and a blocked turn's continuation repeats the asks (session-hygiene.md "Answering a block").
  *Inferred:* yes, because the continuation re-ends with the asks unchanged. This is the same
  question as #1309's Q1.
- Q3. **Should `ambiguous` reasons be public?** They help Draupnir explain "no close". They also
  make the reason set part of the schema, so adding a refusal later is an additive change. *Lean:*
  public, with the set documented as open to additions.
- Q4. **Is a turn in the legacy three-paragraph form worth exposing as `read`,** or should outside
  readers see it as `absent`? Today's sessions shouldn't write it. *Lean:* `read` with
  `form: three-paragraph`, so the answer matches the gates (G1).

## Acceptance

- A program with no prawduct import, given only the R10 entry point or the R13 corpus, gets for
  every corpus text the same disposition, verdict and in-flight answer `lib/gates.py` acts on.
- For each session-hygiene.md example with asks, the decisions and recommendations come back
  separately, with `clean`.
- A deliberately broken asks block (a missing bold decision, stray text) comes back `irregular`,
  with no text lost.
- Changing a label in session-hygiene.md without the reader fails the suite.
