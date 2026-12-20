# Issue #1311: a version for the closing-line grammar (requirements)

`status: draft · stage: requirements · area: session-continuity · kind: feature · added: 2026-12-20 ·
source: user (Draupnir PW3) · issue: https://github.com/brookstalley/prawduct/issues/1311`

Related: #1310 (a close reader other programs can call; its R11 carries the version field this item
defines, in `documentation/issues/1310-requirements.md`), #1309 (the build-cycle stage line, shipped
in v3.12.0, requirements in `documentation/issues/1309-requirements.md`). The grammar's prose home is
`plugin/methodology/session-hygiene.md` § The closing line, with a short form in
`plugin/methodology/session-digest.md`. Its code home is `plugin/lib/standing_block.py`.

## The need

Draupnir reads each finished turn's text and parses the close out of it (PW3). The grammar it parses
has changed several times and will change again. Nothing tells a reader which grammar a given close
was written in, so:

- a reader can't tell "this close is in a grammar I don't know" from "this turn has no close";
- prawduct can't change the grammar without every outside reader breaking on the same day;
- nobody can say what "the grammar" is without reading two prose files and a 650-line module.

The need has three parts: a written spec that states its version, a rule for when a change bumps
it, and a reader that keeps reading the version before the current one.

## What exists today (read from code on `develop`, 2026-12-20)

- **The grammar has had four shapes, none numbered.** From `plugin/CHANGELOG.md` and the module:
  1. the three-paragraph block: a `---` rule, then paragraphs led by `STATE`, the disposition and
     the clear verdict;
  2. the one-line close: disposition, clear verdict, reason, as the turn's last line;
  3. the one-line close followed by the asks block (`**Needs you:**` and numbered items), where the
     close is the last line before the header;
  4. shape 3 with an optional `Stage:` line directly above the close, on only where the repo's
     `Stage line` preference is set (#1309).
- **The reader already reads two generations, by shape.** `standing_block._read` tries the one-line
  close first and falls back to the three-paragraph form "for sessions on an older digest". That
  is a previous-version reader in everything but name. No rule says how long the fallback lives or
  what would retire it.
- **The grammar is stated in three places.** `session-hygiene.md` (full prose), `session-digest.md`
  (the injected short form) and `standing_block.py` (the labels, the header, the position rules and
  the refusals). A test pins the labels and the asks header between prose and constants in both
  directions. Nothing pins the position rules, the separator set, the refusals or the asks item
  layout, and the asks item layout has no code at all (#1310 adds it).
- **A close doesn't say what wrote it.** The turn text carries no grammar marker and no plugin
  version. The session digest that taught the agent the grammar is injected at session start, so a
  long-lived session keeps writing the grammar of the plugin it started under, after the installed
  plugin has moved on. The plugin version at read time is therefore not the grammar version of the
  text.
- **Other persisted shapes are versioned.** The advisory store, the aggregate report and change
  fragments each carry an integer `schema_version` and migrate forward on read. The whole plugin is
  semantically versioned. The close grammar is the one read-by-others format with neither.
- **#1310 reserves the slot.** Its R11 says the reader's JSON carries the grammar version, "present
  with a fixed initial value" until this item defines it.

## Goals

- **G1.** One document says what the grammar is, completely enough that a reader in another
  language can be written from it and the conformance corpus alone.
- **G2.** A reader can always tell which grammar version it read a close under, and can tell a
  close it doesn't know how to read from a turn with no close.
- **G3.** The grammar can change without breaking a reader that hasn't caught up: the previous
  version stays readable for a stated period.
- **G4.** A change to the grammar that doesn't declare itself fails a prawduct test, so a version
  can't go stale silently.

## Requirements

**The spec**

- R1. There is one normative spec of the close grammar, in a file of its own, and it states its
  version at the top. It covers every part a reader depends on: the labels and their case rule; the
  one-line close's order, the decoration and separators allowed between its parts; where the reason
  starts; the position rule (last non-blank line, or the last before the asks header); what counts
  as quoted; the asks header and the item layout (number, bold decision, the *Recommend* paragraph);
  the stage line's position and value set; and every refusal, with the name #1310's R3 gives it.
- R2. The spec describes what a close **is**, not when to write which one. The guidance (which
  disposition a situation earns, what buys `SAFE TO CLEAR`, how to frame an ask) stays in
  `session-hygiene.md`, which points at the spec for the shape and stops restating it. The digest
  keeps its short form, because the agent writes from it, and that form is pinned to the spec (R10).
- R3. The spec carries a short history: each version, what changed from the one before, and the
  plugin release it shipped in. The shapes that predate this item are listed there with the versions
  R5 assigns them, so "the previous version" has a meaning on the day this ships.

**The version**

- R4. The version is a single positive integer, matching the `schema_version` convention the stores
  already use. It versions the grammar, not the plugin and not #1310's JSON schema. A plugin release
  may leave it untouched, and the JSON schema may gain a field without the grammar changing.
- R5. The grammar in force when this ships is given a number, and each earlier shape still readable
  is given a lower one. Whether the three-paragraph form is version 1 and today's is 2, or the
  history is finer than that, is settled in the design. The rule is that every shape the reader
  accepts has exactly one version.
- R6. **The bump rule.** A change bumps the version when a reader written to the current spec would,
  for some text, read a different disposition, clear verdict, reason, stage, or asks item than the
  new reader does, or would read `absent` or `ambiguous` where the new reader reads a close. In
  practice: a new or renamed label, a new line with a position rule (as the stage line was), a
  changed position or separator rule, a changed asks item layout, a refusal added or removed.
- R7. **What doesn't bump.** Guidance about when to use a label; the wording of examples; a new
  value in a set the spec declares open (R8); a new field in #1310's JSON; a reader bug fixed to
  match the spec as written. The spec states this list, so the call isn't made fresh each time.
- R8. The spec marks each value set as **closed** or **open**. A reader must accept an unknown
  member of an open set without failing the whole close, and report it as unknown. Adding to an
  open set doesn't bump. This is what lets small additions ship without a version change, and the
  design names which sets are open. Candidates: the stage values and the refusal reasons. The
  disposition and clear labels are closed.

**Reading more than one version**

- R9. The reader reports, with every reading, the version it read the text under (#1310's R11).
  For a turn with no close it reports the current version, since nothing was read under an older
  one.
- R10. The reader reads the current version and the one before it. A text in the previous grammar
  comes back as a normal reading with the lower version number, not as `absent`. Support for
  anything older may be removed, and the spec's history says in which release it was.
- R11. A previous version stays readable for a stated minimum period after the next one ships. The
  period is counted in a way a reader's owner can plan against (plugin minor releases, or calendar
  time), and the design picks one with its reasoning. It must be long enough to cover a session
  started under the old digest and still running (see "What exists today").
- R12. How the reader decides which version a text is in is a design decision (Q1), under two
  constraints. It must work from the turn text alone, with no repo, plugin or session state (#1310's
  R2). And when two versions could both read a text, the result is deterministic and the spec says
  which wins.
- R13. A text that fits no version the reader knows is never guessed into one. Where the reader can
  see that a close was attempted but not read (a disposition label leading the last line with no
  verdict after it, say), it reports that under #1310's `ambiguous` state. The rest read as
  `absent`. This item adds no new state.

**Keeping the version honest**

- R14. Each version has its conformance cases in #1310's corpus (its R13), tagged with the version.
  Cases for the previous version stay in the corpus for as long as R11 keeps that version readable.
- R15. A test fails when the grammar changes and the version doesn't. At least: the labels, the
  asks header, the separator set and the stage values are compared between the spec, the constants
  in `standing_block.py` and the digest's short form, and the current version's corpus is run
  unchanged. A corpus case for the current version that has to be edited to pass is, by
  definition, a bump (R6), and the test's failure message says so.
- R16. A version bump is a release-note item of its own, in words a reader's owner can act on: what
  changed, the new number, and until when the previous version stays readable. The release check
  that already reads change fragments is where this is enforced, if the design finds a cheap way.
  Otherwise it is a line in the release guide.

## Non-goals

- Changing the grammar. This item numbers and specifies what exists. If writing the spec turns up
  an inconsistency between prose and code, it is filed as its own item, and the spec records what
  the code does.
- A version marker written into every close, unless Q1 is answered that way. The close is read by a
  person first, and nothing here assumes they should see a version.
- The reader's interface, its JSON shape and the corpus format. Those are #1310. This item supplies
  the number and the rules.
- Negotiation between prawduct and a reader (a reader announcing which versions it supports).
- Versioning the forward notes, the handoff file or any other session-continuity text.
- Reading closes older than the previous version, beyond what `_read` already does on the day this
  ships.

## Open questions

- Q1. **How does a reader know the version of a close from the text alone?** Three routes:
  1. **By shape.** Each bump must leave the new grammar distinguishable from the old one by form,
     as one-line versus three-paragraph is today. No visible change to closes. It constrains future
     changes: a bump that only alters meaning, with the same form, can't be told apart.
  2. **An in-text marker.** The close, or a line beside it, states the version. Always exact. It
     costs every human reader a token of noise on every turn, and the agent must write it
     correctly, which is one more thing to get wrong.
  3. **Out of band.** The plugin version or grammar version travels beside the text (aidc, or a
     record the Stop hook writes). Exact and invisible. It breaks #1310's rule that the reading is
     a function of the text, and it needs something from aidc.

  *Lean:* route 1, with the spec requiring every bump to be shape-distinguishable, and route 2 held
  back for the first change that can't be. *Ask the owner,* because route 2 changes what every
  close looks like and route 3 adds a requirement on aidc.
- Q2. **How far back does the numbering go?** The three-paragraph form is still read. The
  asks-after-the-line change and the stage line each altered what a strict reader would see.
  *Lean:* two versions on day one, the three-paragraph form as 1 and everything one-line as 2,
  with the stage line treated as an addition that an older reader skips. That only holds if the
  spec makes "an unknown line above the close" ignorable, which the design must check against
  `_read`.
- Q3. **How long is the previous version kept (R11)?** *Lean:* two plugin minor releases after the
  bump ships, and never less than 30 days. *Ask Draupnir's owner* what notice a reader needs.
- Q4. **Where does the spec live?** In `plugin/methodology/` beside the guide it is split from
  (ships with the plugin, so the agent could be sent to it), or in `plugin/docs/` as reference (not
  read by the agent, which writes from the digest). *Lean:* `plugin/docs/`, since its audience is
  people writing readers.
- Q5. **Does this ship with #1310 or before it?** The spec and the number are useful to Draupnir
  alone, since #1309's requirements say it parses against `session-hygiene.md` until these land. R9,
  R10 and R14 need #1310's reading and corpus. *Lean:* one plan, the spec and bump rule as the first
  chunk.

## Acceptance

- A reader's author, given only the spec and the corpus, can state for any corpus text which
  version it is in and what the reading is, and matches prawduct's reader on every case.
- Every shape `standing_block._read` accepts today has exactly one version in the spec's history,
  and a corpus case reads back under that version.
- Renaming a label, changing the separator set or adding a positioned line, in code or in the
  digest, without a version bump, fails the suite with a message naming R6.
- Adding a value to a set the spec declares open passes the suite with no bump, and the reader
  returns the value as unknown for a reader pinned to the older set.
- A simulated bump (a throwaway version in a test) leaves the previous version's corpus cases
  reading as before, under the previous number.
- `session-hygiene.md` no longer restates the shape rules the spec owns. A search for the
  position rule's wording finds one normative statement.
