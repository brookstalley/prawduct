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

When the check fires and the hook saw no live review, and either no background work or background
work beside written notes, the Stop prints one line to the user (`standing_block.clear_verdict_note`).
It is never shown when a clear would lose something (`work_live` true) or when the hook could not tell.
The Stop still never blocks on the close. No state carries to a later turn: the owner declined a
prompt-time reminder to the model because carried state can go stale.

Paid in place in the digest by tightening the same paragraph, so the injected footprint fell by two tokens
(framework 3053 -> 3051, product 2174 -> 2172) and both ceilings ratcheted down with it.
`session-hygiene.md` is a declared raise on an on-demand guide (+51).

## Consumer note
When a turn hands the session to you but says `DO NOT CLEAR`, and nothing prawduct can see would be
lost, you now see one line under it: a clear is safe if `.prawduct/.handoff-notes.md` carries the
work. Agents are told to close `SAFE TO CLEAR` in that case themselves.
