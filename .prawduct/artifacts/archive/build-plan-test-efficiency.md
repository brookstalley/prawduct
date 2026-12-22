---
artifact: build-plan
version: 2
scope: test-efficiency
branch: chore/test-efficiency
base: develop
working-branches: []
last_validated: 2026-12-07
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the review code changed (an archive's name, a marker's age) gives a reviewer no new write"
      - "authority fails closed; advice fails soft → conforms: no gate's verdict changes; production reads keep their meaning with an unpinned clock"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: test code and this repo's own manifest only"
      - "never specific to Python → conforms: findings for consumers are written up, not shipped"
      - "prawduct guides and reviews; it never implements → conforms"
      - "goals and verification bind; prescribed method is advice → conforms: each chunk's Done when binds; its named files are a starting guess"
      - "every fact has one home → conforms: the in-process runner stays `tests/_hook_inproc.py`, the clock stays `lib/clock.py`"
partition: "chunk 01, 04 and 05 are the lead's; chunks 02 and 03 fan out to six worktree-isolated delegates by disjoint test files (groups A-F below); the lead owns tests/conftest.py, tests/_hook_inproc.py, tests/test_hook_inproc.py, .testament.toml, plugin/ and the test files coupled to the clock chunk"
lifecycle: completed
archived: 2026-12-09
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: test efficiency, proportionality and cacheability

## Goals

**Level:** Medium. The owner's ask is clear (owner rulings 2026-12-07 "test-efficiency sweep" and
2026-12-02 "test proportionality"): spend less on running prawduct's own tests, chiefly by making
results reusable from testament's cache, and write up what belongs to the runner or the governance
tool.

**Response taken:** proceed citing the rulings and `plugin/skills/janitor/test-efficiency-brief.md`.

**Product.** Every test whose result depends only on the tree is served from the cache on an
unchanged tree; a test that reads the live world on purpose is declared, with its reason. No test
loses an assertion.

**Constraints.**
- Tests are contracts: a converted test gets what it read (a clock, a file, an in-process child)
  instead of reading it live, and keeps every assertion.
- A test whose subject is the process boundary keeps one real child, marked
  `@pytest.mark.uncacheable(why)`.
- Stay out of files unmerged branches change (`origin/codex-phase1-spike-1038`,
  `origin/feat/comment-content-norm`); where a fix must touch one, keep it minimal and say so.

**Inferred (mine, for the owner's veto):**
- Filesystem ages (a worktree's liveness, a handoff's age, a sidecar's retention) read the plugin's
  one clock, `lib.clock.now()`, like every other read. With the clock unpinned this is the same
  instant as before; under the suite's pin a file the test just wrote reads as fresh, as it did, and
  a test that needs an old file dates it from the suite clock. This reverses the "left on the real
  clock" list in `tests/test_clock.py`.

**Decisions made mid-build:**
- A test whose subject is a real child, a shell, a locale or the OS's real clock keeps it and is
  declared; a whole file is declared only where every case is that (the host-seam goldens).
- The recorder's in-progress stamp in `bin/prawduct-hook` stays on the real clock for now: moving it
  means re-deriving the pid-start comparison in `record_progress._probe`, and the file is changed on
  another branch. It is the largest remaining cause, written up in the change record.
- An unmanifested review archive's name carries an entropy token: under the pinned clock every
  archive in a run shares one stamp, and the directory is made with `exist_ok`.
- The residue left undeclared is attributed by cause in the change record rather than declared:
  each cause there is a fixture or reader to fix, not a read that is the test's subject.
- The stop-gate fixtures' mock git is written up rather than fixed: given the project directory as
  cwd their gates go quiet, so the fix is the fixtures' own paths, not a cwd.

## Build Chunks

### Chunk 01: the in-process runner reaches the hook's Python children

- **Deliverables:**
  - `tests/_hook_inproc.py`: during a hook call, a `subprocess.run` of a Python script (the
    interpreter and a script path, as the test-evidence recorder runs `bin/test-reference-verify`
    and a declared `python3 <script>` test command) runs that script in-process, the way the hook
    itself runs: argv, cwd, environment, stdin, captured or inherited streams and exit status as a
    child gives them. `-m` (a real pytest) and anything off the main thread start as before.
  - `tests/test_hook_inproc.py`: parity with a real child for the cases the twin models.
  - `tests/test_host_seam.py`: the seam-loader test restores `sys.modules` as it found it (a leaked
    broken seam failed a later in-process hook call in the same worker).
- **Tests:** the twin's parity cases; the seam test's restoration.
- **Done when:** the files' tests pass on the pool and the items the twin covers report no
  subprocess cause; Critic chunk review.

### Chunk 02: hook-CLI tests run in-process, groups A-C

- **Deliverables:** delegates A, B and C convert the test helpers in their files from a `python3`
  child of `prawduct-hook` (or another plugin entry point) to `_hook_inproc.run_hook`, fix the
  test-side clock and git reads in those files, and mark the tests whose subject is the boundary.
- **Tests:** each changed file's own tests, and every file importing a changed helper.
- **Done when:** each file's tests pass on the pool with no undeclared cause in their own code;
  Critic chunk review.

### Chunk 03: hook-CLI tests run in-process, groups D-F

- **Deliverables:** as chunk 02, for delegates D, E and F.
- **Tests:** as chunk 02.
- **Done when:** as chunk 02.

### Chunk 04: one clock for filesystem ages

- **Deliverables:**
  - `plugin/lib/clock.py` docstring, and the filesystem-age readers on `clock.now()`:
    `stranded_work.py`, `git_hygiene.py`, `briefing.py`, `suite_ledger.py`, `contribution.py`,
    `record_progress.py`, `critic_consolidate.py`. The recorder's stamp in `bin/prawduct-hook` is
    deferred (Decisions made mid-build).
  - `plugin/lib/host.py`: the transcript cache's eviction order is a sequence, not a clock read.
  - `tests/test_clock.py`: the left-on-the-real-clock list shrinks to what is left.
  - The tests that dated files from the real clock date them from the suite clock.
- **Tests:** the readers' tests with fixtures dated from the suite clock; a fresh file still reads
  as fresh and an old one as old.
- **Done when:** no `clock` cause remains in `plugin/` except what the list still names; Critic
  chunk review.

### Chunk 05: declarations, the rest, measurement and findings

- **Deliverables:**
  - `.testament.toml`: declarations for reads that are a test's subject.
  - The remaining causes (entropy, socket, file, git isolation) fixed or declared.
  - The agent block refreshed from `testament guide agent-block`, keeping the repo's additions.
  - `.prawduct/changes/test-efficiency.md`: the change fragment, with before/after figures as
    commands and the findings for testament and the governance tool.
- **Tests:** the declared suite once, recorded with `prawduct-hook test-evidence record`.
- **Done when:** the cumulative Critic passes and the PR into `develop` is open.
