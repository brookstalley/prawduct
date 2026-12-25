---
paths:
  - "plugin/lib/gates.py"
  - "plugin/lib/coverage*.py"
  - "plugin/lib/evidence.py"
  - "plugin/lib/record_lint.py"
  - "plugin/lib/critic_*.py"
  - "plugin/lib/ledger.py"
  - "plugin/lib/telemetry.py"
  - "plugin/lib/review_dispatch.py"
  - "plugin/bin/prawduct-hook"
  - "plugin/hooks/**"
---
# Learnings — gates

- Editing a runtime that governs the current session (prawduct's hooks govern prawduct): run the changed detection against this repo first — a wrong signal can silently disable the very Stop gate enforcing this session, and no test fails
- Auto-enable belongs with visibility, not enforcement — a feature may flip on silently only if at worst it shows new output; anything that can BLOCK the next PR (Critic checks, gates, non-zero hooks) must be enabled explicitly
- Dogfooding the plugin on its own repo masks output-relative bugs: tree-relative reads resolve here because this checkout has the files. Prove self-containment by static audit for tree-relative reads plus a run in a real consumer
- Swapping a mechanism's input for a COPY of a file: ask what the original's METADATA was load-bearing for — `copyfile` dropped the git index mtime, silencing git's racily-clean rule, so the tree capture vouched for content never on disk.
- "Fail closed" means the channel's BLOCKING value, not any non-zero — a generic error code fails OPEN where the contract reads a specific code as block. Check the exit-code table the refusal reaches. Tell: "a refused gate is a blocked gate"
- A heuristic check never closes under review: say first what it does not promise and what a miss costs, and when a second round raises the same class take the limit to the owner, not another patch. Tell: each fix draws a new input that defeats it
- Changing what a rule does: grep the WHOLE repo for prose that restates it (module docstrings, `.prawduct/research/` READMEs), not the doc dirs you expect, and point each straggler at the one home. Tell: your grep named directories
- A fact a gate reads in several places (trigger, message, telemetry) gets ONE function naming its states before the second reader exists: three readers re-deriving it from flags drew a wrong combination in each of four review rounds
