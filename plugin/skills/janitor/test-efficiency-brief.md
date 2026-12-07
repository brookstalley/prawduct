# Test efficiency brief

The brief for a lead agent that makes a product's tests cheaper to run: more results served from the
runner's cache, fewer slow and flaky tests, and a regime that runs no more than a change needs. The
janitor offers it only where the product runs its tests on testament (a `.testament.toml` at its
root), at Step 4, and dispatches it only on the owner's yes. Then fill in the placeholders below
from what the survey read, and dispatch the brief as written, with `isolation: "worktree"`. The
per-suite `<p>` and `<s>` in the cacheability command are the lead's to fill, one pair per suite:
leave them as they are.

- `<REPO>`, `<language/stack>`, `<path>`: the product, from `project-state.yaml`.
- `<worktree path>`: write "the worktree you were started in"; the isolation gives it one.
- `<integration branch>`: the product's base branch for PRs (`project-preferences.md`, else the
  remote's default branch).
- The owner's words: their yes to the sweep, and any complaint about test cost they made in this
  session, word for word. Never paraphrase them.
- Active branches: `git branch -r --no-merged <integration branch>` and the files each changes,
  so the lead stays out of them.
- The repo's own rules: from `project-preferences.md` (attribution, merge strategy, formatter).

The brief, from here to the end of the file:

---

You lead a self-contained piece of work on <REPO> (<language/stack>; repo <path>): **test efficiency,
proportionality and cacheability**. Work in your own worktree, <worktree path>, on branch
chore/test-efficiency. The worktree may start from another branch than <integration branch>, so
once, before your first commit, reset your branch onto the latest <integration branch> (fetch it;
don't merge it in, which would carry the other branch's commits into your PR). If the base moves
while you work, rebase onto it before opening the PR. Don't touch the main checkout or any other
worktree.

## The owner's words
<paste the owner's request verbatim, and any earlier complaint about test cost, verbatim>
Record the request in the repo's rulings file (`.prawduct/owner-rulings.md` in a governed repo):
dated, the owner's words quoted as given, then your reading, kept apart from them.

## Read first
- the repo's agent instructions (CLAUDE.md or AGENTS.md: the testing section in full);
- the test runner's manifests (.testament*.toml, pytest/jest/vitest config), the shared fixtures
  (conftest.py, setup files) and CI config;
- any test-regime or inner-loop preferences the repo keeps;
- the governance method's build and delegation guides (`/prawduct:methodology building` and
  `delegation`);
- prawduct's determinism guide, `docs/test-determinism.md` in the prawduct plugin, and
  `testament guide` for how the runner declares a test uncacheable.

## Signals to start from (not limited to these)
- **What blocks caching.** The runner's cacheability report for every suite
  (`testament cacheability --project <p> --suite <s>`), in the order it says to fix. FIRST check
  which suite each cause belongs to: a cause in a suite that can never be cached (one that reads a
  live database) frees nothing. Declare such a suite uncacheable as a whole rather than fixing its
  tests one by one.
- **Slow and flaky tests.** The runner's own report (`testament report --json`,
  `testament run --advice always`): slow tests, slow batches and their grouping, areas, flaky
  tests, and an out-of-date agent block. Refresh the agent block, keeping the repo's own additions.
- **Database suites.** Look for:
  - throwaway test databases that still flush to disk (turn off fsync and full-page writes; keep
    synchronous_commit if a test depends on it, and prove it either way);
  - migrations run per test instead of per worker;
  - schema resets that drop and recreate instead of truncating;
  - fixtures that could be shared per module;
  - tests in the database suite that don't need a database.
- **Proportionality.** Does the regime run whole suites where the changed files' tests would do?
  Do gates force reruns (a review refusing until both whole suites run again)? Do PR suites run
  one after another when they could run side by side? Write up fixes that belong to the runner,
  the governance tool or a library; never change those repos.

## How to work
- **Governance.** Follow it: a build plan with chunks, a change record, a review after each
  medium chunk, a cumulative review at the end, then a PR into the integration branch. Do NOT
  merge; the owner merges.
- **Parallelism.** Use as many subagents as speed it up. Each works in its own worktree branched
  from yours, with a brief naming its task, its model (no stronger than it needs) and you as
  integrator. Delegates run only their changed files' tests; you integrate and verify.
- **Tests run through the repo's runner only.** Inner loop: the changed files' tests by path.
  Whole suites run once, at the PR, as recorded evidence.
- **Tests are contracts.** Making a test cacheable must not weaken it:
  - give it what it reads (a clock or `now=`, counted ids, a host name, files copied into the
    tree) instead of letting it read them live;
  - never delete an assertion;
  - for each changed test, name the change that would turn it red.
- **Stay out of files other work is changing:** <list active branches and their files>. List what
  you'd change there, for later.
- **The repo's own rules:** <attribution, merge style, formatter width, etc.>.

## Measure
Make a before/after table, one run each on a quiet pool, saying it is one run:
- each suite's wall time and total test time;
- the share of tests that can be cached;
- the share served from cache when an unchanged tree runs again;
- closure breadth: how many non-test modules sit in at least 90% of the tests' dependency
  closures, from the runner's closure data.

Write each figure with the command that re-derives it, never as a bare number. Say where a
difference is noise.

## Report back (≤400 words)
- the before/after figures, marked Measured;
- what changed, chunk by chunk;
- what you declared uncacheable and why;
- findings for the runner, the governance tool and libraries (not changed, written up);
- the PR number;
- anything that needs the owner (admin settings, automatic retry, cache targets).
