# Experimental Codex adapter

This Phase 1 spike registers Codex SessionStart and Stop hooks. SessionStart runs
`python3 "${PLUGIN_ROOT}/session_start.py"`; `PLUGIN_ROOT` identifies this adapter's
installed root. The adapter uses the canonical Prawduct `plugin/` tree without
copying governance files. When installed outside the Prawduct source checkout,
set `PRAWDUCT_CANONICAL_PLUGIN_ROOT` in the hook process environment to the
absolute path of the canonical `plugin/` directory. In the source checkout,
the adjacent `plugin/` tree is used when that variable is unset. An absent or
invalid canonical root fails the hook with an experimental unavailability notice
on stderr before any session state changes. `startup` and `clear` create a session boundary;
`resume` and `compact` continue it. Missing or other sources are refused before
session state changes. Stop runs `python3 "${PLUGIN_ROOT}/stop.py"` and evaluates
reflection only. Every Stop names each gate this experimental Phase 1 spike does
not cover, read from the canonical `plugin/hooks/gates.json`. When the canonical
plugin is missing or broken, Stop blocks with the reason. Both hooks are silent in
a repository without `.prawduct/`. Both need the Python version the canonical
plugin needs: they re-run under one when it is installed, and otherwise
SessionStart says governance is off and Stop fails without blocking. Commits that
another session makes in the same checkout count as this session's, and a move
into another worktree is not announced. A missing reflection blocks with exit 2 and stderr until `.prawduct/.session-reflected`
contains the required reflection lines.

The hook emits an experimental briefing, the existing banner, governance digest,
session briefing, and `core.md` learnings. A context overflow notice is placed
first when the combined text exceeds the configured handler limit. This adapter
has fixture and disposable-repository live checks. Installed-plugin discovery,
trust, and supported status remain unverified.

The `methodology` skill accepts `building` and resolves the canonical
`plugin/skills/methodology/SKILL.md` overview and then
`plugin/methodology/building.md` at use time through `methodology.py`.
Read both in that order. It never bundles the canonical prose. In an
isolated installation, set `PRAWDUCT_CANONICAL_PLUGIN_ROOT` to the absolute
canonical `plugin/` directory before invoking the skill.

The session briefing prints the doctor command for that session, with its session
ID and `PLUGIN_DATA` directory filled in, because a shell has neither:
`<adapter>/bin/doctor --session-id <id> --plugin-data <dir>`. Run it from the
governed repository for experimental diagnostics. The session ID chooses which
receipts to inspect; doctor does not infer an ID from old receipts, and says so
when it could not look for any.
Hook observations are written under Codex's `PLUGIN_DATA` directory, outside
the repository, for a canonical Git identity and hook-supplied session ID. Each
session keeps the latest event of each kind, and receipts over a day old are removed.
A receipt no older than one day makes SessionStart and Stop `observed` and D-9
overflow `over-limit` or `within-limit`; without one they are `not-verified`.
Session identity is always `not-verified`: a caller-supplied ID is not independent
evidence of the current Codex session, so `observed` never means `ok`. The local
`hooks.json` declaration and pinned binary version are checked separately.
Effective registration and trust remain `not-verified` because this spike has
no independent read-only host registry or trust receipt. A local declaration
does not establish that Codex currently runs or trusts these hooks.
