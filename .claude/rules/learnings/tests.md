---
paths:
  - "tests/**"
---
# Learnings — tests

Rules that fire while writing or changing a test.

- Test subprocesses with HOME=tmp_path (== the test repo) leak macOS Python's pyc cache into it as untracked files, skewing git-status-based helpers — point HOME at a directory OUTSIDE the test repo
- A repo-coupled test that reads committed docs/state makes every 'doc-only' change a silent test-breaker — doc-only and test-status fast paths assume non-code can't change outcomes. Make it robust to expected state changes, or its inputs judgeable
- A test asserting its OWN repo's live state pins the current PHASE — a release empties it and the suite reds at the worst moment. Make it name WHICH emptiness it rejects ('just shipped' vs 'join broken'). Tell: reads the real tree, asserts nonempty.
- On stale test evidence, run the suite THROUGH `test-evidence record`, or run the declared command WITH --junit-xml and ingest via --from-junit (or a contract report); --from-counts is refused. Tell: test-status said stale, you reached for pytest
- Where the shell is zsh, an unquoted `$var` holding a list or a command does NOT word-split — pytest saw one bogus path ("no tests ran") and `$H args` was "no such file". Use xargs, a function, or `${=var}`. Tell: a zero or error over N items
- A delegate's narrowest-run ceiling excludes every test reading files OUTSIDE its change — guards, prose/payload budgets, goldens, fragment schema: name the CLASS in the brief, not examples. Tell: your list is last brief's three filenames.
- A test that reads a REAL pending fragment (`.prawduct/changes/<scope>.md`) dies at the release that ships its scope — read the record through `change_fragments.scope_change_record`, fragment or archive. Tell: green on every branch, red at the cut
