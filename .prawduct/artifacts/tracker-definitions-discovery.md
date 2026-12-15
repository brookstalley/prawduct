---
artifact: discovery
scope: tracker-definitions
item: brookstalley/prawduct#1328
last_validated: 2026-12-08
---

# Discovery: an external tracker, worked the product's way (#1328, wave 2)

## What this is for

A governed product whose backlog lives in another tracker (Jira prompted this) should get the same
native-feeling ticket every time an agent files, updates, picks or closes an item, and prawduct's
governance — requirements before code, done vs dropped, close at merge — should hold there.
Wave 1 (#1327) switched prawduct's own backlogs off under `backlog_backend: external`, and left
each agent to improvise against the tracker. Wave 2 removes the improvising without prawduct
learning any tracker.

Owner rulings that bind this (all 2026-12-08, `.prawduct/owner-rulings.md`; the last governs):
- Transport is the agent's connector; no record or digest step presented as verification.
- The tracker is configured under `external`, not as a further `backlog_backend` value.
- Not designed around one product or one tracker.
- **prawduct enables; it does not specify.** It states what an item must carry and asks questions
  no particular tracker shapes; the agent in each product writes that product's definitions from how
  its repo and tracker work, and follows them. This is the 2026-08-26 rule ("We provide absolute
  business requirements, consuming repos decide the best way to implement for their project",
  `architecture.md` § Direction, *guides and reviews; never implements*) applied to the backlog. It
  revises the earlier wave-2 shape, in which prawduct's code owned a Jira field mapping and rendered
  each call.
- Fields a tracker has no home for go into ordinary description sections. No hidden machine block.

The connector research (`.prawduct/research/jira-connector/README.md`) stays as background: it is
what showed that no tracker-specific rendering prawduct could ship would hold across servers, and
it is a worked example of the facts a Jira product's agent will find when it answers the questions.

## What prawduct needs (the requirements)

An item in an external tracker must carry, in whatever form the tracker has:

| Concept | What prawduct relies on it for |
|---|---|
| title and description | what the work is; the description also holds the reason for the item (*why*) and the code paths it affects, as ordinary sections |
| kind (`bug`, `feature`, `task`, `chore`, `spike`, …) | telling defects from features in triage and in the Critic's filing |
| impact and effort (`S`/`M`/`L`) | `pick`'s ranking (quick win, warm-up, focus) |
| area | grouping, and `pick`'s "stop-hook stuff" style filters |
| stage (`idea` → `ready`) | **requirements before code**: an item below `ready` goes to discovery, not to a build |
| status: open, in progress, shipped, dropped | shipped and dropped must stay distinguishable after closing |
| parent, related, blocks, duplicate | hierarchy and dependency; a blocked item is not picked |
| claim (who is working it) | two agents do not pick the same item |
| source (`user`, `critic`, `reflection`, …) | where the item came from, for the learning loop |

And every backlog act must be repeatable: two agents filing the same item produce the same ticket,
because both follow the same committed definitions.

Fields prawduct does not model (sprints, versions, teams) are the product's own and are left alone.

## The questions

Asked of the product's agent, answered from its repo and tracker (reading the tracker through its
connector where that helps), confirmed by the owner, and committed. Each names the need, never a
tracker's field:

1. **Kinds of work.** How does your tracker tell a bug from a feature from a chore? What does each
   prawduct kind become?
2. **Urgency and size.** How are impact and effort expressed — native fields, a scale, labels?
3. **Areas.** How is work grouped by part of the product?
4. **Maturity.** How will an item at `idea`, `research`, `requirements`, `design` and `ready` be
   marked, and how do you find only the `ready` ones?
5. **Lifecycle.** What does open, in progress, shipped and dropped each look like, and how does
   an item get from one to the next? How do shipped and dropped stay distinguishable?
6. **Hierarchy and links.** How is a parent expressed, and how are related, blocking and duplicate
   items linked (and which way round)?
7. **Ownership.** How does an agent mark an item as being worked, and by whom?
8. **Origin.** How is an item's source recorded?
9. **Everything else.** Where do the reason for an item and the code paths it affects go?
10. **Finding items.** How do you search for a likely duplicate before filing, and for ready work?
11. **Reaching it.** Which connector or tool the agent uses, and what it cannot do (an act that must
    fall to a person).

## What changes

- **The product's definitions file.** Inferred (mine; confirmed by the owner 2026-12-08,
  `.prawduct/owner-rulings.md`): one committed file at a fixed path in the
  product, `.prawduct/backlog-tracker.md`, one section per question. Written by the product's agent,
  confirmed by the owner, and the product's own: prawduct reads it and never writes it.
- **A nudge until it exists.** Under `external` with no definitions file, the session briefing says
  so, with the questions' home, so the first agent to meet the gap writes them (an advisory; owner:
  confirm the agent's draft; agent: answer the questions).
- **Every backlog act under `external` follows the definitions.** The backlog skill's external route
  reads the file and returns what to do through the connector (from the main session; the skill's
  fork has no connector). The adapter's `external-backend` refusal and the briefing's backlog line
  point at the file. `/prawduct:pr`'s close at merge, the Critic's filing and chunk-close filing say
  "as the product's definitions say".
- **One home for the questions and requirements** in the plugin's docs, which the skill, the
  advisory and the refusal all point at rather than restate.

## What does not change

- prawduct never reads or writes the tracker; the hook makes no network call. Counts, advisories
  and the `closes:` check stay as wave 1 left them under `external` (wave 3, #1329, is the reader).
- The markdown and Issues backends, and products that never declare `external`, are untouched.
- An `external` product with no definitions keeps wave 1's behaviour, plus the nudge.

## Verification

Prose an agent acts on is checked by an agent using it: a fresh agent, in a scratch product declared
`external` with a described (fake) tracker, answers the questions and files, picks and closes an item
by the result; what it got wrong is what the questions get wrong. The real check is in a product on
Jira, recorded as an operator verification.

## Offered, mine (declined: confirmed by the owner 2026-12-08, `.prawduct/owner-rulings.md`)

- **A completeness check on the definitions file** — each question's section present — so a
  half-written file does not read as done. It checks presence only, never content. Offered with
  "don't have this" as the first option: the owner's rule is that prawduct does not specify.
