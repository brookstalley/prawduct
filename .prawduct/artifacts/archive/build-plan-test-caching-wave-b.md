---
artifact: build-plan
version: 2
scope: test-caching-wave-b
branch: feature/test-caching-wave-b
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: api-contract
  - artifact: architecture
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → conforms: the check reads recorded facts; the recorder writes"
      - "authority fails closed; advice fails soft → conforms: no cache data is an observation (owner ruling), never a pass and never a blocker"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms: the switch is a preferences row the owner confirms; the testing-document section is text the agent adds on the owner's yes"
      - "never specific to Python; a language with no rules is never reported as passed → conforms: the primitive is a JUnit property any runner can write"
      - "prawduct guides and reviews; it never implements → conforms: prawduct reads the runner's verdict, it does not compute cacheability"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the property names live in docs/test-report-contract.md, read by one recorder function"
  - artifact: nonfunctional-requirements
    dispositions:
      - "review wall-clock is a P0 constraint (unit-cost x run-count) → conforms: the check reads one recorded fact and adds no reviewer payload outside opted-in products; the switch saves rounds a later uncacheable-test cleanup would cost"
      - "proportionality ratchets both ways; a control names the yield it expects → conforms: the merge check's yield is undeclared causes caught at the boundary, and it applies only to products that opted in at zero"
      - "state-file growth surfaces as an advisory, never a block → inapplicable because no state file grows: one optional field on the test-run fact, capped"
      - "review rigor is stage-keyed → conforms: blocking at the boundary, an observation inside (owner ruling on #1244)"
partition: serial — 02 and 03 share the fact field, and 01's switch gates both; one builder
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: test caching, wave B — one opt-in switch, the authoring step, and the merge check

## Goals

**Response taken:** Proceed, citing `documentation/issues/1244-1276-test-caching-requirements.md` and the owner
rulings of 2026-12-02. Two decisions are the owner's before Chunk 02 (end of this section).

**Product.** A product that opts in stays at zero undeclared uncacheable tests: the agent is told while writing
tests, and the merge boundary blocks one that slips through. A product that doesn't opt in sees nothing new (G2).

**Architecture.** One `Test caching` preferences row, unset reading off, gates every new path. The runner's
per-test verdict travels in the JUnit report prawduct already ingests, as a property defined in
`docs/test-report-contract.md`; the recorder stores it on the `test-run` fact; record-lint reads that fact at
review time. No base comparison: the switch turns on only at zero, so an undeclared cause at head is the work's.

**The persisted format (a lock-in decision).** The questions the stored data must answer, from its consumers:
1. Which undeclared causes did the whole-suite run on tree T observe? (the boundary check, R8)
2. Did that run carry cache data at all, or none? (could-not-check, R10; absent vs empty, R5)
3. Which tests does each cause block? (the finding's text, so the builder fixes the site, not the test)
4. Which site, for the finding's text and the builder's fix (R11's one-finding-per-site was descoped; see below)

So the field is `uncacheable: [{kind, site, scope, tests: [ids, capped], count}]`, plus `cache_judged: true` on a
run whose report carried the suite marker. Absent `cache_judged` is "no data", an empty list is "zero causes".

**Constraints.** testament must write the property (brookstalley/testament#1174, open, no reply yet). The owner
ruled a stdout-capture stopgap acceptable only if that does not land soon.

**Decisions made mid-build:**
- Owner 2026-12-02: plan approved; Q1 — wait for testament#1174, build 02 and 03 against fixture reports, no stopgap;
  Q2 — prawduct and one Python product on the pool measure first, each after the janitor's sweep.
- Chunk 02 (superseded by #1285, suite-cache-verdict: testament writes everything at suite level): the property names are final as `cache-judged` (suite) and `uncacheable` (testcase, `<kind> <site>
  <scope>`), the shape proposed on testament#1174; the fact field is documented in `data-model.md` (where the
  `test-run` body lives), not `api-contract.md`.
- Chunk 03: the check's findings arrive mechanically through record-lint, as the static detector's do, so no
  reviewer prose changes (`goals-1-3.md` is untouched, and its payload budget with it); the check's row sits in
  `docs/test-determinism.md`'s detector table. With the switch off it reads nothing and counts 0, so no review in a
  product that did not opt in shows a not-run line for it.
- From the cumulative review (rev-20261202T173145Z-6141d69a): `check-pr-hygiene` gains `cache-verdict`, which carries
  "the merge check did not run" into the PR description (R10's second half, owner ruling 2026-12-02); the check reads
  the newest run carrying a verdict, so a verdict-less run cannot clear a block; a marker on any ancestor suite covers
  the suites below it; could-not-check is rated by `record_lint._UNCHECKED_SHAPES`.
- [DECISION: R11 (one finding per site, naming both detectors) is not built | the static detector keys a site by
  file and line and the runner by file and function, so no sound match exists without a language parser, which the
  architecture norm forbids; folding by file swallowed unrelated static findings and miscounted them | user can
  veto/override] Both findings appear; A6 is dropped with it. Accepted by the owner 2026-12-02.
- Accepted from the verify pass: `cache-verdict` reads the captured tree, not HEAD's commit tree, because the recorder
  keys a run by the captured tree and the review reads the same one; at the PR, with nothing uncommitted, they agree.
  The test-caching readiness reasons are collected through a context variable rather than returned up three call
  levels, keeping the advisory's code path unchanged.
- Chunk 01: readiness reads testament's snapshot through the advisory's own per-suite choice, extracted to
  `testament_cache_probes._speaking`, so the switch and the advisory never disagree about which run a suite's state
  is. Doctor writes only `.prawduct/` state, so it writes the row but leaves the testing-document section (R16) to
  an ordinary agent edit. Onboard mentions the switch and leaves the offer to doctor in the target's own session.
  `.testament.toml`'s name has one home, `core.TESTAMENT_MANIFEST`, which the switch and both testament probes read.
- From Chunk 01's review: readiness checks every suite the manifest declares (`[suites.*]`, else testament's
  `default`) and requires a run of HEAD's tree, where the advisory accepts any recent commit; `off` ends doctor's
  offer; a lib/ import failure exits 3, not 1. Confirmed from the real snapshot that `uncacheable` excludes declared
  tests. Accepted: the plan's "no read" for R3 holds only without `.testament.toml` (reading the row is how an unset
  row is known), and `_speaking`'s notes now print after the history read.

**Level:** Medium. What would raise it: testament#1174's answer on the property shape, and one real report
carrying it.

**Departures recorded:**
- R14 says the building guide gains the step. *Inferred:* `building.md` is read in every governed repo, and G2 says
  a product without the switch sees nothing new. So the step lives in `docs/test-determinism.md` (read on demand)
  and the briefing line of R13, shown only when the switch is on, points there. `building.md` is not touched.

**Owner decisions before Chunk 02:**
- **Q1. Build the stdout stopgap now, or wait for testament#1174?** Recommended: wait, and build Chunks 01 and 03
  against fixture reports. Without a producer the check reads "could not check" everywhere, which is honest. The
  stopgap would parse testament's `--json` envelope, a second format to retire later.
- **Q2. Which products measure first (R15)?** Recommended: prawduct itself and one Python product already on the
  pool, after the janitor's test sweep brings each to zero.

## Build Chunks

### Chunk 01: The switch, and what it turns on for the agent

- **Description:** `Test caching` row (`on`/`off`, unset off) read through `core.read_preference_row`. Doctor and
  onboard offer it only where `.testament.toml` exists, and turn it on only when testament's cacheability snapshot
  for every suite shows no undeclared uncacheable tests; otherwise they name the count and the janitor's sweep.
  With the switch on, the session briefing carries one line (R13) pointing to the cacheable-tests step, which
  `docs/test-determinism.md` gains (R14, placed per the departure above). Turning it on also offers the
  testing-document section (R16), a new template the agent adds on the owner's yes.
- **Deliverables:** new `plugin/lib/caching_switch.py` (the switch's one owner, and `prawduct-hook test-caching`);
  `plugin/lib/testament_cache_probes.py` (the per-suite snapshot choice, shared); `plugin/lib/briefing.py`;
  `plugin/bin/prawduct-hook`; `plugin/templates/project-preferences.md`; `plugin/skills/doctor/SKILL.md`;
  `plugin/skills/onboard/SKILL.md`; `plugin/docs/test-determinism.md`; new
  `plugin/templates/testing-cacheable-section.md`; new `tests/test_caching_switch.py`
- **Tests:** with the row unset and a `.testament.toml` present, no line and no read (R3, A1); the briefing line
  appears only with `on`; the doctor offer refuses with causes outstanding (A2) and names the sweep.
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic` and blocking findings resolved

### Chunk 02: The recorder keeps the runner's verdict with the run

- **Description:** `docs/test-report-contract.md` defines the per-testcase property and the suite marker. With the
  switch on, `test-evidence record` (run or `--from-junit`) reads them into `uncacheable` and `cache_judged` on the
  `test-run` fact, sanitised through `testament_cache_probes`' token rules moved to one shared function (R6). A
  narrowed run never stands for the suite (R7).
- **Deliverables:** `plugin/docs/test-report-contract.md`; `plugin/bin/prawduct-hook`; `plugin/lib/caching_switch.py`
  (`cache_verdict`, the one reader of the properties); `plugin/lib/testament_cache_probes.py` (`checked_cause`, the
  shared token check); `.prawduct/artifacts/data-model.md`; new `tests/test_cache_verdict_record.py`
- **Tests:** A3 (field present, absent, empty); a property with free text is dropped; switch off reads nothing.
  Carried from Chunk 01's verify pass: test `cmd_test_caching`'s exit 3 when lib/ cannot be imported, and
  `_declared_suites`'s unreadable-manifest branch.
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 02)`, then `/prawduct:critic` and blocking findings resolved

### Chunk 03: The merge check

- **Description:** a record-lint arm reads the newest whole-suite `test-run` fact that met the reviewed tree. Each
  undeclared cause is a `test-uncacheable` finding: blocking at the boundary, an observation at mid-build reviews
  (R8, record-lint's stage narrowing). No fact, or one without `cache_judged`, is a "could not check" observation
  naming why (R10); the PR description says so too (`check-pr-hygiene`'s `cache-verdict`). The finding says the
  cause may predate the change (R9).
- **Deliverables:** `plugin/lib/record_lint.py`; new `plugin/lib/cache_verdict_lint.py`;
  `plugin/docs/test-determinism.md` (the check's row and its could-not-check rule); new
  `tests/test_cache_verdict_lint.py`; `.prawduct/changes/test-caching-wave-b.md`
- **Tests:** A4 (blocks at `cumulative`, observation at `chunk`, seen red with the arm disabled); A5 in both stages;
  the PR's `cache-verdict` line. (A6 dropped with R11; see the decision above.)
- **Type:** cumulative-final
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 03)`, then `/prawduct:critic cumulative` and blocking findings resolved

R15's measurement follows the merge, on the two products of Q2, and is recorded beside the requirements.
