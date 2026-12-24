---
paths:
  - "plugin/methodology/**"
  - "plugin/docs/**"
  - "plugin/skills/**"
  - "plugin/agents/**"
  - ".claude/rules/learnings/**"
---
# Learnings — authoring

Rules that fire while writing durable prose: methodology, docs, specs, records.

- Scoping a NEW framework feature: list unmerged branches before writing requirements — this repo parks proposals on branches, so a HEAD-only grep of plugin/, .prawduct/ and backlog reads "no prior art". Tell: your search touched only paths on HEAD
- When a trim lands under a pinned budget, lower its ceiling in the same commit. session-digest.md also has a hard 10,000-character wall (test_plugin_methodology_digest.py) that token budgets do not see.
- A new project-wide concept here (a build-plan field, governance flag or convention) cascades to the product anchor, the Critic protocol, methodology, templates and their budget tests — list those surfaces in the chunk and expect the trim.
- A reviewer's or forked skill's model has ONE code home answering from the session's model, or is an owner-ruled front-matter line; dispatch prose passes that answer and never names an alias. Tell: a model alias literal in a skill body
- A 'canonical' platform mechanism can be disqualified by a plugin's always-on + composable constraints — verify before adopting: Output Styles' `force-for-plugin` clobbers the user's style, so stance stays in the additive SessionStart digest
- A new framework-wide DEFAULT must land in `session-digest.md` — the only surface every onboarded repo re-reads; place-once templates (project-preferences) and the thin governance anchor never reach already-onboarded repos
- A skill blocked reading its own bundled file under `--plugin-dir` is a dev-flag sandbox artifact, not a self-containment bug — add `--add-dir <plugin-path>`; a marketplace install grants plugin-tree reads. Don't 'fix' the skill's paths
- Verify the packaging boundary before duplicating a shared bundled file into each skill — a marketplace install copies the whole plugin tree, so one copy at plugin root works; a prior duplication may be an unverified-constraint workaround
- A format's schema legend authored from `templates/` is scaffold-only — adding an optional field needs BOTH a per-item backfill AND a legend-refresh step in migrate/triage, or onboarded repos get backfilled items no legend documents
- A subagent put in a worktree by PATH stays in yours: Bash `cd` does not persist between calls and skills fork in the session's dir — use `isolation: "worktree"`. Forks do follow EnterWorktree (measured, Claude Code 2.1.296).
- 'Has this repo already decided it?' is the cheapest check that could change a design — run it BEFORE deriving, against every doc your source names as `**Parent:**`, not only `## Direction`; decisions also live in `documentation/`.
- Editing a norm's STATEMENT in the same commit as the code it would bless is the amend-to-match-own-code tell — record the departure beneath the clause and leave the clause alone. Tell: the edit admits just what you wrote.
- Re-invoking a skill, hook payload or digest you just edited verifies NOTHING in the same session — the harness serves its cached pre-edit copy. Verify against disk or in a fresh session. Tell: your check is "run X, see the change" and X ran earlier
- Cutting prose because ANOTHER surface says it holds only for readers of that surface — the digest reaches the main agent, not subagents, so a building.md dedup deletes it for the delegate. Tell: "the digest states this" of a file subagents read
- A ruling recorded only where the deciders read it is NOT recorded — put it in the artifact the ASKERS receive, or "rule + filed as bug twice + no settlement" reads as an open bug. Tell: ruling in the change-log, the shipped copy has only the rule
- Don't swap a visible placeholder for something that merely READS as working — skill shell state doesn't survive between tool calls, so "$SCRATCH" set earlier is empty later. Pin the dangerous half with a positive control. Tell: a blank looks real
- An agent's `tools:` binds by TOOL (no `Bash` entry = no Bash); `Bash(pattern)` narrowing is declared, unverified. Make the tool SET the safety boundary; never call a pattern 'structurally enforced' without watching the harness refuse
