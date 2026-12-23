---
schema: 1
type: feature
scope: codex-phase1-spike-1038
date: 2026-10-28
title: Add an experimental Codex Phase 1 adapter
closes: [brookstalley/prawduct#1038]
---
Add an experimental Codex adapter over the canonical Prawduct host seam, with
SessionStart briefing and core learnings injection, reflection-only Stop handling,
skill entry points, and doctor diagnostics for configuration and observed hooks.
The adapter keeps governance in the canonical plugin instead of copying its rules.

Stop blocks with an experimental diagnostic even when the canonical host import
raises RuntimeError or SyntaxError. SessionStart resolves the active worktree root
when invoked from a subdirectory, initializes boundary state at that root, and
preserves it for resume and compact events. Regression coverage includes these
failure paths, recorded hook shapes, packaging, host behavior, and the Python floor.

Claude and Codex Stops share one reflection gate and one block text. A broken install blocks Stop only in a repository that uses Prawduct. The uncovered
gates Stop names come from `plugin/hooks/gates.json`. Doctor answers `observed` when
a hook left a fresh receipt and `not-verified` when none did.

## Consumer note
Adds a Codex SessionStart briefing with core learnings, a reflection-only Stop
gate, the `methodology building` skill, and observed-only doctor diagnostics.
The adapter is not part of the installed plugin: it lives in `adapters/codex/` of
the prawduct repository and is set up from a source checkout, per its README.
Claude Code sessions are unchanged.
This is an experimental Phase 1 spike, not supported Codex parity. A canonical
Prawduct plugin root and explicit host hook setup are required; observed receipts
do not prove current hook trust. Stop covers reflection only and names every other
gate as uncovered. No Gemini/Antigravity or Phase 2/3 support is included.
