---
schema: 1
type: chore
scope: learnings-cut
date: 2026-12-24
title: a learnings rule's length and shape no longer block a session or a review
---
Part of the deletion program (#181), decision 4 of the 2026-12-23 audit. Generic rules in the
learnings files do not stop the builder from repeating their defect; they help the reviewer name it.

- **Two gates are gone.** `learnings-rule-too-long` and `learnings-rule-body` no longer block a Stop or
  a review, and the session briefing no longer counts either. The size cap stays, with `core.md`'s
  owner-only raise and the reason a raised budget owes. One line per rule is still the advice.
- **The size cap reads as it is written.** A file over its budget blocks only when it grew. Lowering a
  budget no longer blocks the session that lowered it with a claim that the file grew.
- **The most-quoted generic rules moved to the reviewer.** The Critic now checks that a message is true in every
  state that prints it and its remedy works, that a fallback never reads "could not tell" as a pass,
  and that the code keeps a guarantee its prose states ("never raises"). It already asked for a
  defect's whole class. `docs/discipline.md` rows 12 to 14 say where they live.
- **This repo's rule files** hold facts about this repo only: 254 rules in 59 KB became 50 in 13 KB.
  `reviews.md` is deleted, and `authoring.md` no longer loads on every read of
  `.prawduct/`. The pull request lists each deleted rule.
- **One test guard went with the area files' tests:** nothing checks any more that a rule sits in only one
  file. A test that reads area files made every edit to one a possible suite failure that the saved test
  evidence could not see.

## Consumer note
A learnings rule longer than 250 characters, or with text under it, no longer blocks a session from
ending or counts against a review. A rules file over its size cap that grew still blocks. Reviews now
check that messages, remedies and fallbacks hold in every state.
