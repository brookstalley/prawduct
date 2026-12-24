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
- **The most-quoted generic rules moved to the reviewer.** The Critic now checks that a message is true in every
  state that prints it and its remedy works, that a fallback never reads "could not tell" as a pass,
  and that a fix covers its defect's other sites. Goal 4 also reads a stated guarantee ("never
  raises") against the code. `docs/discipline.md` rows 12 and 13 say where they live.
- **This repo's rule files** hold facts about this repo only: 254 rules in 59 KB became 48 in 12.5 KB.
  `reviews.md` and `release.md` are deleted, and `authoring.md` no longer loads on every read of
  `.prawduct/`. The pull request lists each deleted rule.

## Consumer note
A learnings rule longer than 250 characters, or with text under it, no longer blocks a session from
ending or counts against a review. A rules file over its size cap that grew still blocks. Reviews now
check that messages, remedies and fallbacks hold in every state, and that a fix covers its defect's
other sites.
