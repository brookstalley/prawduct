---
schema: 1
type: chore
scope: testament-cache
date: 2026-11-29
title: Twenty of testament's cacheability blockers cleared; the uncacheable share falls from 21% to 12%
---
The `testament-cache` advisory listed twenty causes that kept a test's result from being reused.
All twenty are cleared, and the uncacheable share of the suite falls from about a fifth to about an
eighth. Testament's next twenty are the advisory's new list.

### Production code
- **The suite's clock reaches the review id and the review marker.** `mint_review_id`, a review
  marker's `started_at`, `dispatch_age_minutes`' default `now` and the superseded-at notice read
  `lib.clock`. Liveness is unchanged outside a test: nothing pins the clock there. A marker's
  mtime and a started marker's mtime are still aged against the real clock, since the filesystem
  dates them.
- **The running plugin's build and code identity can be pinned** by the test-only environment
  variables `PRAWDUCT_TEST_ONLY_PINNED_PLUGIN_BUILD` and `PRAWDUCT_TEST_ONLY_PINNED_CODE_IDENTITY`
  (`evidence._plugin_build`, `verdict_cache._code_identity`), read once when the per-process memo
  first fills. `backlog/upstream.plugin_build`, called with no root, now reads the same memo.
- **`evidence.commits_since`** lists the commits since an instant, cut on each commit's own date.
  The session-work walk (`gates._session_authored_paths`) and the handoff's session commits
  (`briefing._git_session_commits`) use it where they passed `git log --since`, an option testament
  cannot replay.
- **`core._shared_ignore_matches`** removes its scratch repository by absolute path
  (`_remove_scratch_tree`), where `shutil.rmtree` opened `.git` by a bare relative name.

### Tests
Fourteen helpers that started `prawduct-hook` (or another script) as a child now run it in-process
through `tests/_hook_inproc.run_hook`. The suite's git environment gains `GIT_CEILING_DIRECTORIES`
at the parent of the temp base, and the suite pins the plugin's build and code identity. Tests that built stale
markers and ids from the real clock build them from `lib.clock`.
`tests/test_unloaded_tripwire.py:_run_hook`, whose subject is the shell command itself, is declared
uncacheable in `.testament.toml`.

## Consumer note
none: test-suite and test-runner work; the production changes keep every behaviour a consumer sees.
