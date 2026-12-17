---
artifact: build-plan
version: 2
scope: tracker-definitions
branch: feat/tracker-definitions-1328
base: develop
working-branches: []
last_validated: 2026-12-08
depends_on:
  - artifact: tracker-definitions-discovery
  - artifact: build-plan-external-backlog
governed_by:
  - artifact: architecture
    dispositions:
      - "an independent reviewer never mutates the session it reviews → inapplicable, because nothing here touches review or its session state"
      - "authority fails closed; advice fails soft → conforms: a missing definitions file is an advisory (soft); the adapter still refuses its ops under external (closed)"
      - "local-first, no network, no daemon → conforms: prawduct reads one local file; the tracker is reached only by the agent's connector"
      - "the plugin writes nothing into a governed repo but its own state → conforms: the definitions file is written by the product's agent and confirmed by the owner; prawduct only reads it"
      - "never specific to Python → inapplicable, because nothing dispatches by file language"
      - "prawduct guides and reviews; it never implements → conforms, and is the reason for the shape: prawduct states the requirements and the questions, the product decides how its tracker carries them (owner ruling 2026-12-08)"
      - "goals and verification bind; prescribed method is advice → conforms: each chunk's Done when binds; its file list is a forecast"
      - "every fact has one home → conforms: the requirements and questions live on one docs page that the skill, the advisory and the refusal point at; the definitions path's one code home is backlog_selector.DEFINITIONS_PATH, and the prose that must name it for agents (skills, docs, specs) is pinned to it by tests/test_tracker_definitions.py"
  - artifact: api-contract
    dispositions:
      - "whole-surface semantic versioning → conforms: no subcommand gains a version"
      - "exit codes are the contract → conforms: the external-backend refusal keeps its exit code and error code; only its message and details change"
      - "additive-first evolution → conforms: one new advisory type and one new `details` key; nothing repurposed"
  - artifact: data-model
    dispositions:
      - "governance verdicts come from the append-only fact ledger → inapplicable, because no Critic verdict path changes"
      - "facts are immutable and append-only → inapplicable, because no fact is written"
      - "derived views are never authoritative → inapplicable, because no view is added"
      - "a governance document is archived, never deleted → inapplicable, because no document is retired"
      - "every issue written to the backlog store conforms to the title rules → inapplicable, because prawduct writes no issue under external; the product's tracker is its own"
      - "a fact from a newer schema is a loud block → inapplicable, because no schema changes"
      - "two stores, two lifetimes → conforms: the definitions are a committed answer; the advisory's dismissal stays per-clone"
      - "backlog_service_repo selects the authoritative store → conforms as ruled 2026-12-08 (backlog_backend is the selector); nothing here reads either key except through backlog_selector"
partition: "serial — chunk 2's messages point at the page chunk 1 writes, and chunk 1's trial shapes what they say"
lifecycle: completed
archived: 2026-12-15
released_in: v3.13.0
maintained: false
---

> **Archived — no longer maintained.** This plan records what was built, not what will be. Do not edit it to reflect later changes; write those where they are true.

# Build plan: an external tracker worked the product's way (#1328, wave 2)

## Goals

**Response taken:** proceed citing the owner rulings of 2026-12-08 on #1328 in
`.prawduct/owner-rulings.md` (governing: "prawduct enables, the product's agent defines; no hidden
blocks", "the questions approved" and "inferred choices confirmed") and the discovery doc
`.prawduct/artifacts/tracker-definitions-discovery.md`, whose eleven questions the owner approved.

**Product.** A product whose backlog lives in another tracker (Jira prompted this) gets the same
ticket every time an agent files, updates, picks or closes an item, and prawduct's governance holds
there: requirements before code, shipped vs dropped, close at merge. Owner's goals from wave 1
stand: no impact on existing prawduct users; for a product on another tracker, easy and
native-feeling. Wave 1 switched prawduct's own backlogs off under `external` and left the agent to
improvise; this wave replaces improvising with the product's own written definitions.

**Architecture.**
- prawduct enables; it does not specify (owner ruling 2026-12-08, applying the 2026-08-26 rule in
  `architecture.md` § Direction). prawduct states what an item must carry and asks tracker-agnostic
  questions; the product's agent answers them into a committed definitions file and follows it.
  prawduct knows no tracker: no field mapping, no rendered calls, no tracker name in code paths.
- The tracker is still configured under `backlog_backend: external`; no new backend value.
- One home for the requirements and the questions: a plugin docs page. The backlog skill, the
  advisory and the adapter's refusal point at it and do not restate it.
- Fields a tracker has no home for go into ordinary description sections. No hidden machine block.
- Must stay possible: wave 3 (#1329) gives the hook a reader for the tracker. Nothing here should
  assume the hook can never see it.

**Constraints.**
- No network from prawduct; it reads one local file.
- A product with no `external` declaration is byte-identical to today; an `external` product with
  no definitions keeps wave 1's behaviour plus one advisory.

**Inferred (mine; confirmed by the owner 2026-12-08, `.prawduct/owner-rulings.md`):**
- **The definitions file is `.prawduct/backlog-tracker.md`, at a fixed path, one section per
  question**, written by the product's agent and confirmed by the owner. A fixed path needs no new
  project-state key; the selector exports it so no reader spells it.
- **No completeness check on that file.** First read from the owner's "I love it, yes" as assent to
  the recommendation against it; the owner then confirmed it directly ("yes to all").
- **The advisory is `info`, owner and agent both**: the agent drafts the answers, the owner
  confirms them. It resolves when the file exists.

**Tradeoffs accepted.** prawduct cannot check that an agent followed the definitions: it never
reads the tracker (wave 3's question). What it can check is that definitions exist and that every
instruction surface points at them.

**Norms:** dispositions are in the frontmatter. The one this plan turns on is architecture's
*guides and reviews; never implements*: it is why there is no mapping in code.

**Decisions made mid-build:**
- Chunk 1: the skill gains a `define` op (the advisory's agent action) that returns the page's
  questions; on the markdown and Issues backends it says it does not apply. The trial's gaps were
  folded into the page, not into the skill, so the page stays the one home.
- Chunk 2: the two-state wording ("work it as … defines" / "no definitions yet … define asks the
  questions") is one selector function both the refusal and the briefing print, so they cannot
  disagree about which state the product is in (hook-surface rule: derive a two-state message from
  the state, one owner). The path guard is its own test rather than an extension of wave 1's key
  guard, because that guard counts uses of the selector's exported names, and the refusal's
  `details.definitions` legitimately uses one.
- Chunk 2: wave 1's whole-registry test now gives every fixture product a definitions file, so an
  external product still equals the no-backlog baseline; the missing-definitions advisory is pinned
  in `tests/test_tracker_definitions.py` instead. Renegotiated in the test's docstring.

**Level:** Medium-high. The mechanism is small and wave 1 built every seam it touches. What is
uncertain is whether the questions, as written, lead an agent to definitions it can act on
consistently; chunk 1's trial by a fresh agent is the cheapest step that raises it.

## Verification Strategy

Prose an agent acts on is verified by an agent using it, in the form it will meet it: chunk 1 has a
fresh agent with no context, in a scratch product declared `external` with a described tracker,
read only the shipped page and skill, write definitions, then file, pick and close an item by them.
What it gets wrong is what the questions get wrong. Chunk 2's messages are checked by rendering them
in both states (definitions present and absent) in a scratch product. The real check, in a product
on Jira, goes to `.prawduct/operator-verification.md`.

## Build Chunks

### Chunk 1: the requirements, the questions, and the skill's external route

- **Type:** doc-only
- **Description:** Write the one page a product's agent reads to define how its tracker carries
  prawduct's items, and route the backlog skill's external branch through the product's definitions.
- **Depends on:** none
- **Artifacts consumed:** `tracker-definitions-discovery.md` (requirements table, the questions)
- **Deliverables:**
  - new `plugin/docs/backlog-tracker-definitions.md`: what an item must carry and why (the
    discovery doc's requirements table), the eleven questions, the definitions file's path and
    shape (one section per question; the owner confirms), and what each backlog act does with it
    (add incl. Critic and chunk-close filing with a duplicate search first; update; pick/list/find
    with stage routing; close at merge). No tracker is named except as an example.
  - `plugin/skills/backlog/SKILL.md` external route: with definitions, read them and return what to
    do for the requested op through the tracker's connector, from the main session; without, return
    that they are missing and point at the page, and keep wave 1's floor (file and close through the
    connector; a new requirement still goes to discovery).
- **Acceptance criteria:** a fresh agent given only the page and the skill writes definitions for a
  described tracker and then files, picks and closes one item consistently with them, with no
  question the page did not answer.
- **Done when:**
  1. The trial above run with a fresh agent (a delegate, sonnet, scratch directory, no repo
     context); its gaps folded back into the page; the trial's transcript summary recorded in the
     change fragment's narrative.
  2. Committed as `docs(tracker-definitions): … (Chunk 1)`.

### Chunk 2: the nudge, the pointers, and the close at merge

- **Type:** cumulative-final
- **Visual change:** yes — the real check is a product on Jira, queued in operator verification
- **Description:** Make the definitions findable from every surface an external product meets, and
  nudge until they exist.
- **Depends on:** Chunk 1
- **Deliverables:**
  - `plugin/lib/backlog_selector.py` exports the definitions path and whether it exists for a
    project root; no other module spells the path (extend wave 1's ownership guard).
  - A `backlog-tracker-definitions` advisory in `plugin/lib/backlog_probes.py`: fires under
    `external` when the file is absent; `info`; owner action (confirm the agent's draft) and agent
    action (answer the questions on the page); resolves when the file exists.
  - The adapter's `external-backend` refusal (`plugin/lib/backlog/cli.py`) and the briefing's
    backlog line (`plugin/lib/briefing.py`) say, in two states derived from the file: follow
    the definitions file, or no definitions yet — see the page. The refusal adds a
    `definitions` key to `details`.
  - `plugin/skills/pr/SKILL.md`: the external Merge Flow paragraphs close each key the way the
    definitions say shipped is reached, falling back to today's text without them.
  - `plugin/docs/project-state-keys.md` (`external` names the definitions file) and
    `documentation/post-sync-advisory-spec.md` (the new advisory).
  - Change fragment `.prawduct/changes/tracker-definitions.md` with `closes:` for #1328.
- **Tests:** the advisory fires with the file absent and not with it present, and never off
  `external`; both message states of the refusal and the briefing line pinned; the selector guard
  goes red on a planted literal path. Each red-verified.
- **Done when:**
  1. Tests above pass and were seen to fail on the mutation; a scratch product shows both message
     states rendered.
  2. A search for the claim — every sentence telling an agent how to work an external tracker
     (`connector`, `external tracker`, `backlog_backend: external`) across skills, methodology and
     docs — finds none that ignores the definitions.
  3. An operator-verification entry for the real Jira product.
  4. The declared suite runs once and is recorded; committed as
     `feat(tracker-definitions): … (Chunk 2)`, then `/prawduct:critic cumulative` and blocking
     findings resolved.
