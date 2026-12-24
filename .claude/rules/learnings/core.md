# Learnings — core

**Apply a rule below where it bears on the decision in front of you, and cite it where it changed what you did.**

Each rule is one line of at most 250 characters. This file is capped, so a new rule is paid for by merging or retiring one.

- Before the first write to a shared surface (push, issue, PR, comment, artifact) after reading private sources, check its visibility and grep the payload for their names — your own tracker may be public. Tell: the content came from other repos.
- A governance change cannot supply its own authority: when an agent amends a binding norm mid-build, land the owner's confirmation somewhere the amendment isn't — a change that is its own only witness reads as laundering
- Uncommitted work in a worktree this session did NOT launch in is another session's territory — leave it alone; adopting sibling WIP collides with a possibly-live session and writes into clone-shared governance state
- File a backlog item the moment you decide it should exist — routing it to the handoff is not filing it, and a crash or exhausted context loses an unwritten handoff.
- Build-plan chunk parsers accept `### Chunk N:` and `## Chunk N (ID) — Name`, but NUMBER your chunks — `built_chunks` and the built-not-done notice match `Chunk <n>` with a numeric id in commit subjects, so `Chunk A` is never seen as built
