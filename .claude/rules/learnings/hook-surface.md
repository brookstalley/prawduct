---
paths:
  - "plugin/bin/**"
  - "plugin/lib/**"
---
# Learnings — hook-surface

Rules that fire while changing the hook, its ops, or a library reader.

- Verifying a lib/ or bin/ change by running the hook: use repo-local `python3 plugin/bin/prawduct-hook` — PATH's is the plugin cache, which harness-dispatched actions always run; "nothing happened" suggests skew first
- A `context:fork` skill (no Bash) cannot import `lib/` — its logic is prose the agent executes. So `lib/` carries only the DATA layer the runtime needs; a `lib/` 'logic helper' for the skill is dead code nothing imports
- Pre-dispatch code in `prawduct-hook` `main()` fails open on a `lib/` ImportError (fall back to env/cwd), else it pre-empts each command's graceful handling — except the host seam (`bin/_host_seam.py`): a tree without it is not a plugin
- Keep the shared ANSWER to a question (committed, e.g. project-state) separate from personal 'dealt with this nag' state (gitignored, per-clone) — conflating them either leaks dismissals across clones or stops an answer clearing the nag for all
- 'The framework owns this file' follows the WRITE STRATEGY, not registry membership — files it overwrites every run are framework-owned; place-once files become the user's after creation and must not be swept into framework commits
- A leftover marker is not an in-progress signal — check whether the tool REMOVES it when the condition ends (git leaves REBASE_HEAD; use the rebase-merge dir), and test the real-world leftover case, not only the canonical marker
- Validate a CLI's JSON by feeding jq the raw bytes (pipe or file) — never `echo "$captured" | jq` under zsh, whose echo expands `\n` and turns valid JSON into a false 'malformed output' finding
- Preserve line endings in any writer editing a file it didn't create (`newline=""` on BOTH read and write) — otherwise a CRLF repo gets a whole-file reformat hiding the real change. Tell: you used `read_text`/`write_text` in a repair.
- 'Its only caller ships in the same commit' doesn't make a deletion safe if the HARNESS invokes that caller — plugin pins are per-project and lazy. Unregister now; keep the subcommand inert until no supported install still registers it.
- A new op whose NAME EXTENDS an existing one silently widens every prefix-matching Bash grant — test grants by rule over the dispatcher's op set. Tell: the new op shares a granted prefix
- A message from a hook that exits 0 — or from code a hook runs (consolidate under SubagentStop) — must use the host's delivery channel or a file the reader opens; plain stderr is logged, read by nobody. Tell: the test reads stderr of a direct call
- A new session file sits untracked, not ignored, in every onboarded repo until `update-gitignore` runs, so it holds nothing the repo ignores on purpose: a learnings record stored ignored rules files' names until review made them digests
