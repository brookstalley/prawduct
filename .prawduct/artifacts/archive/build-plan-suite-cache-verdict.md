---
artifact: build-plan
version: 2
scope: suite-cache-verdict
branch: fix/1285-suite-cache-verdict
base: develop
working-branches: []
last_validated: 2026-12-02
depends_on:
  - artifact: data-model
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable because no review path changes"
      - "authority fails closed; advice fails soft → conforms: an unjudged suite, an id naming no test, or a token that will not decode keeps nothing, and the check reports not checked"
      - "local-first, no network, no daemon → conforms"
      - "the plugin writes nothing into a governed repo but its own state → conforms"
      - "never specific to Python; a language with no rules is never reported as passed → conforms: the properties name no runner or language"
      - "prawduct guides and reviews; it never implements → inapplicable because this is framework code"
      - "goals and verification bind; prescribed method is advice → conforms"
      - "every fact has one home → conforms: the shape lives in docs/test-report-contract.md and one reader, caching_switch.cache_verdict"
partition: serial — one chunk: the contract and its one reader change together
lifecycle: completed
archived: 2026-12-07
released_in: v3.12.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: the cache verdict is read from testament's suite-level properties

## Goals

**Response taken:** Proceed, citing brookstalley/prawduct#1285 (stage ready, filed by the owner, `source: owner`) and
the owner's ruling relayed by the testament session on 2026-12-02 (`.prawduct/owner-rulings.md`).

**Product.** testament v0.86.0 writes the cache verdict in each `<testsuite>`'s properties, because pytest's default
`xunit2` JUnit family forbids `<properties>` in a `<testcase>`. prawduct's contract (merged in #1284) read a per-test
shape no runner writes, so every testament run would read as no data. The contract and reader move to the
suite-level shape: `cache.judged`; `uncacheable` as `ID KIND SITE SCOPE`; `cache.unjudged`; percent-encoded UTF-8
tokens, `-` for empty.

**Decisions made mid-build:**
- *Inferred:* the old per-test shape is not also read. No released runner wrote it, and two shapes would be two
  readers to keep in step (#1285 left it open).
- A cause joins its test by `ID`; one naming no `<testcase>` in the reports is dropped and counted, so the store never
  holds an id the report did not carry.
- `cache.unjudged` tests are kept as a count and first ids, and the merge check reports them as not checked (an
  observation with the check's count withheld), while the rest of the run still counts.

**Level:** High. What could move: testament's encoding rules are in their last review round (#1285's body is updated
if they change); the decoder takes any percent-encoded UTF-8, which covers the rules as filed.

## Build Chunks

### Chunk 01: The suite-level shape

- **Description:** `docs/test-report-contract.md` § Cache verdict states the suite-level shape and the encoding;
  `caching_switch.cache_verdict` reads it, joins each cause to its test by `ID`, and keeps `unjudged`;
  `cache_verdict_lint` reports unjudged tests as not checked.
- **Deliverables:** `plugin/docs/test-report-contract.md`; `plugin/lib/caching_switch.py`;
  `plugin/lib/cache_verdict_lint.py`; `.prawduct/artifacts/data-model.md`; `tests/test_cache_verdict_record.py`;
  `tests/test_cache_verdict_lint.py`; `.prawduct/changes/suite-cache-verdict.md`
- **Tests:** #1285's acceptance (an id with a space, a `cache.unjudged` entry, a suite without `cache.judged` is no
  data), UTF-8 decoding, an id naming no test is dropped, the old marker reads as no data; each seen red.
- **Type:** cumulative-final
- **Done when:**
  1. Tests pass
  2. Committed, its subject ending `(Chunk 01)`, then `/prawduct:critic cumulative` and blocking findings resolved
