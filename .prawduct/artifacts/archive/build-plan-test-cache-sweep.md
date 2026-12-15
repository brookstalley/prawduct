---
artifact: build-plan
version: 2
scope: test-cache-sweep
branch: chore/test-efficiency
base: develop
working-branches: []
last_validated: 2026-12-09
governed_by:
  - artifact: architecture
    dispositions:
      - "authority fails closed; advice fails soft → conforms: no gate's verdict changes; a production read keeps its meaning with an unpinned clock"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: test code, research and tools scripts, one production clock read"
      - "every fact has one home → conforms: the in-process runner stays `tests/_hook_inproc.py`, the clock stays `lib/clock.py`, randomness stays `lib/entropy.py`"
      - "an independent reviewer never mutates the session it reviews → inapplicable, because no review machinery changes; one marker's age reads lib.clock"
      - "Prawduct is written in Python and must never be specific to Python → inapplicable, because only this repo's own tests and research tools change, no gate"
      - "Prawduct guides and reviews; it never implements → inapplicable, because nothing here reaches a governed product"
      - "goals and verification bind; prescribed method is advice → conforms: every listed cause is fixed or declared, and each changed test names what turns it red"
partition: "chunk 01 fans out to four worktree-isolated delegates by disjoint test files (groups A-D below); the lead owns plugin/, tests/test_clock.py and the critic-marker tests. Chunk 02's audit is one delegate that changes nothing; the lead applies what it finds. Chunk 03 is the lead's."
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the remaining uncacheable-test causes, one sweep

## Goals

**Level:** Medium. The owner's ask (2026-12-09, `.prawduct/owner-rulings.md`, "#1349's removal
budget, the test-cache sweep, and checking the stage line", item 2, recorded on
`fix/1349-reap-interrupted-removal`, which owns that file and lands it in `develop`): the causes the
`testament-cache` advisory lists go through as one sweep, each fixed or declared expected, measured
before and after. It carries out the 2026-12-07 ruling (4) and closes #1340.

**Response taken:** proceed citing the ruling and #1340.

**Product.** `testament cacheability --project prawduct --suite default` lists no cause to fix: each
of the 25 causes a full run of `develop` at `05d06c21` reports (77 items) is fixed or declared with
its reason. No test loses an assertion. Declarations that no longer hold are removed, so a test
whose read was fixed is served again.

**Constraints.**
- Tests are contracts: a converted test gets what it read (a clock or `now=`, a counted draw, a
  file in its own temp, an in-process call) and keeps every assertion. For each changed test the
  change record can name the change that turns it red.
- A test whose subject is the live world (this checkout's git, a real child, a socket) is declared
  with `@pytest.mark.uncacheable(why)`.
- Stay out of files other branches change: `chore/ci-ranch` (`.testament.toml`, `pyproject.toml`,
  `documentation/running-tests.md`, `.github/workflows/tests.yml`, `tools/ci-suite.py`,
  `tests/test_ci_suite.py`, `project-preferences.md`, `architecture.md`, its plan and change record,
  `tests/preferences/test_ci_workflow_conventions.py`) and `fix/1349-reap-interrupted-removal`
  (`plugin/lib/git_hygiene.py`, `plugin/lib/evidence.py`, `.prawduct/owner-rulings.md`,
  `tests/test_evidence_store.py`, `tests/test_git_hygiene_apply.py`,
  `tests/test_git_hygiene_merge.py`). What would change there is listed in the change record.

**Inferred (mine, for the owner's veto):**
- The research script's blind sheet orders each pair from a hash of the seed and the pair's own
  ids instead of a `random.Random` draw: as deterministic per seed as before, and no draw for the
  runner to count.

**Decisions made mid-build:**
- Declared, because this checkout or a real child is the subject: the onboarding probes on this
  repo, the active plan read through this checkout's `.git/HEAD`, this checkout's origin remote,
  its git toplevel, the no-git and caller's-git-config gitignore cases, the committed alignment
  baseline's commit basis, the hook child stamping the session in `test_clock.py`, and one real
  `prawduct-hook` child under an unknown host (the host-seam file kept none otherwise).
- `git-tidy`'s unreadable-git test passes `--offline`: `gh` is not its subject, and without it the
  library started a real `gh`.
- The hook-child scan in `test_hook_inproc.py` proves its reach by the files it read: its floor
  was a count of hook children, which falls each time a test moves in-process.
- Chunk 02's audit lifted every declaration for one pool run. Nothing is removed: the 14
  `test_path_reference_resolution.py` tests that came back cacheable read the tracked set through
  a per-process memo (`_tracked`), so whichever runs first carries the read and the others look
  clean; four `test_hook_inproc.py` parameters that refuse before any launch share a marker with
  six that launch, and their time is a millisecond. The input-model test, declared and so run on
  every run, starts `true` instead of an interpreter for its 120 combinations (outcomes checked
  identical to the interpreter's).

## Build Chunks

### Chunk 01: every listed cause fixed or declared

- **Deliverables:**
  - Group A: `.prawduct/research/native-review-paired/compare.py` (clock at `stop_progress`,
    entropy at `blind_sheet`), `tools/measure-alignment-yield.py` (`_saved_blob`'s git read of the
    checkout, `main`'s `date.today`), `tools/measure-duplicate-calibration.py` (`random.seed`), and
    their tests.
  - Group B: `tests/test_git_hygiene.py`, `tests/test_git_hygiene_probes.py`,
    `tests/test_stranded_work.py`: the hook run in-process, `gh` answered by a stand-in, `rm`
    children replaced.
  - Group C: `tests/test_host_seam.py`: the unknown-host cases run in-process.
  - Group D: the tail in `tests/test_gitignore_contract_semantics.py`,
    `tests/test_onboarding_probes.py`, `tests/test_backlog_migrate.py`,
    `tests/test_verify_links_review_id.py`, `tests/preferences/test_no_upstream_content_egress.py`,
    `tests/test_aggregate_stats.py`, `tests/test_build_plan_resolution.py`,
    `tests/test_project_dir_resolution.py`.
  - Lead: `plugin/lib/critic_marker.py`'s mtime fallback reads `lib.clock` (the 2026-12-07 ruling
    (1) on filesystem ages), its tests date the marker from the suite clock; `tests/test_clock.py`'s
    hook child.
- **Tests:** each changed file's own tests, by path, on the pool, reading each item's `cache`.
- **Done when:** a pool run of the changed files reports no undeclared uncacheable item; Critic
  chunk review.

### Chunk 02: declarations that still hold, and what declared tests cost

- **Deliverables:**
  - An audit run of every declared test with its declaration lifted, in a scratch worktree that is
    never committed: which declarations still name a read, and which tests now come back cacheable.
  - Stale `@pytest.mark.uncacheable` markers removed; stale `.testament.toml` entries listed for
    the `chore/ci-ranch` owner.
  - Where a declared test spends wall time on a real wait it does not need, made cheaper.
- **Tests:** the files whose markers changed, by path, reading each item's `cache`.
- **Done when:** every remaining declaration names a read its test still makes.

### Chunk 03: measurement, findings and the record

- **Type:** cumulative-final
- **Deliverables:**
  - Before/after table in `.prawduct/changes/test-cache-sweep.md`, each figure with its command.
  - Findings for testament, the governance tool and libraries, written up, not changed.
- **Tests:** the declared suite once, recorded with `prawduct-hook test-evidence record`.
- **Done when:** the cumulative Critic passes and the PR into `develop` is open.
