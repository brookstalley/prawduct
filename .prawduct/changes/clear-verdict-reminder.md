---
schema: 1
type: governance
scope: clear-verdict-reminder
date: 2026-11-29
title: A close that says DO NOT CLEAR over nothing at risk shows you a one-line note, and the digest says to close SAFE TO CLEAR when the notes carry the work
---
Owner ruling 2026-11-29. Across the fleet in the four days after v3.10.0, the clear-verdict check
recorded 150 handed-over turns closing `DO NOT CLEAR`, 100 of them in one repo, most over
background work the forward notes already carried. Under the 2026-11-18 ruling, that work survives a
clear. The digest's closing rule now ends its persist clause "then say so: `SAFE TO CLEAR`", and
`session-hygiene.md`'s delegate paragraph says the close names the record in its `SAFE TO CLEAR`.

When the check fires and the hook saw no live review, and the host's task list is either empty or holds
only background agents beside written notes, the Stop adds one advisory (`standing_block.clear_verdict_note`).
It is never shown when a clear would lose something (`work_live` true), when the hook could not tell,
when the host sent no task list, or beside a background shell command, monitor or MCP task, since
whether a clear stops those is not documented.
The Stop still never blocks on the close. No state carries to a later turn: the owner declined a
prompt-time reminder to the model because carried state can go stale.

Paid in place in the digest by tightening the same paragraph, so the injected footprint is unchanged
(framework 3053, product 2174). The live-review rule now follows the new clause, so a live review
stays `DO NOT CLEAR` even with its reviewers in the notes.
`session-hygiene.md` is a declared raise on an on-demand guide (+51).

## Consumer note
When a turn hands the session to you but says `DO NOT CLEAR`, and nothing prawduct can see would be
lost, you now see one line under it: a clear is safe if `.prawduct/.handoff-notes.md` carries the
work. Agents are told to close `SAFE TO CLEAR` in that case themselves.
