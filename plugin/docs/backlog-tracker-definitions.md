# Working the backlog in an external tracker

For a product whose backlog lives in a tracker prawduct does not read (`backlog_backend: external`
in `.prawduct/project-state.yaml`; Jira, Linear and others). prawduct does not know your tracker
and does not specify how to use it. It states what a backlog item must carry and why, asks how your
tracker carries each, and relies on the answers the product writes down. You, the agent working in
the product, write those answers from how its repo and tracker work, the owner confirms them, and
every backlog act after that follows them.

## What an item must carry

| Concept | What prawduct relies on it for |
|---|---|
| Title and description | What the work is. The description also holds the reason for the item and the code paths it affects, as ordinary sections. |
| Kind: `bug`, `feature`, `task`, `chore`, `spike`, … | Telling defects from features in triage and when the Critic files a finding. |
| Impact and effort: `S`, `M`, `L` | Ranking what to pick: a quick win is high impact and low effort. |
| Area: the part of the product | Grouping, and filters such as "stop-hook work". |
| Stage: `idea`, `research`, `requirements`, `design`, `ready` | Requirements precede code: only a `ready` item is built; an earlier one, or one with no stage, goes to discovery first. |
| Status: open, in progress, shipped, dropped | Whether work is live, and, once closed, whether it shipped or was abandoned. Shipped and dropped must stay distinguishable. |
| Parent, related, blocks, duplicate | Hierarchy and dependency. A blocked item is not picked. |
| Claim: who is working it | Two agents never pick the same item. |
| Source: `user`, `critic`, `reflection`, `builder`, `janitor`, … | Where the item came from, which the learning loop reads. |

Two more requirements hold for every act:

- **Repeatable.** Two agents filing the same item produce the same ticket, because both follow the
  same written definitions rather than each one's sense of the tracker.
- **Readable.** A concept the tracker has no place for goes where people already look (a label, a
  section of the description), never into a hidden or machine-only block.

Anything prawduct does not model (sprints, versions, teams, estimates beyond effort) is the
product's own: leave it as the team uses it.

## Writing the definitions

The definitions are one file, `.prawduct/backlog-tracker.md`, committed with the product. It is the
product's own: prawduct reads it and never writes it.

1. **Learn how this product's tracker is used.** Read what the repo says (contributing guides,
   templates, links to tickets), and, where the tracker's connector can, read the tracker itself:
   its issue types, fields, priorities, labels or tags, components, link types and workflow, and a
   few recent tickets the team wrote by hand. The team's existing practice wins over a cleaner
   scheme you would invent.
2. **Answer each question below in a section of its own**, headed with the question's name. Answer
   with what to do, concretely and in the tracker's own terms: which type, field, value, label,
   transition or search to use. Where the tracker cannot carry a concept natively, say how it is
   carried instead. Where an act needs a person (the connector cannot do it, or the team requires a
   human to), say so. For a concept whose values are open (kinds, areas), say how an agent finds
   the values already in use, so two agents filing the same work choose the same one.
   Also say what a new item needs that prawduct does not model: fields the tracker requires, and
   the team's defaults for them.
3. **Show the owner the draft as one list to confirm or correct**, marking what you inferred rather
   than read. Commit it once confirmed.
4. **Keep it true.** When the tracker or the team's practice changes, or an act turns up a case the
   definitions do not cover, propose the edit to the owner.

## The questions

1. **Kinds of work.** How does the tracker tell a bug from a feature from a chore? What does each
   kind above become?
2. **Urgency and size.** How are impact and effort expressed: native fields, a scale, labels?
3. **Areas.** How is work grouped by part of the product?
4. **Maturity.** How is an item at each stage marked, and how do you find only the `ready` ones?
5. **Lifecycle.** Which of the tracker's states (and any resolution or reason it records on
   closing) mean open, in progress, shipped and dropped, and how does an item move from one to the
   next? How do shipped and dropped stay distinguishable once closed?
6. **Hierarchy and links.** How is a parent expressed, and how are related, blocking and duplicate
   items linked? Which way round does a blocking link read?
7. **Ownership.** How does an agent mark an item as being worked, and how does a reader tell that
   an agent holds it when the connector acts as a person's account?
8. **Origin.** How is an item's source recorded?
9. **Everything else.** Where do the reason for an item and the code paths it affects go?
10. **Finding items.** How do you search for a likely duplicate before filing, and for ready work?
11. **Reaching it.** Which connector or tool reaches the tracker, and what can it not do?

## Working by the definitions

Each act reaches the tracker through its connector, from the main session.

- **File** — a new requirement, deferred work, a Critic finding, a reflection's follow-up. Search
  for a likely duplicate first (question 10) and update that item instead when there is one.
  Otherwise create the item with every concept set as the definitions say, its source recorded, the
  reason and affected paths in the description, and its links made once it has a key.
- **Update** — status (question 5), stage (question 4), claim (question 7) or any other concept,
  the way the definitions set it.
- **Pick, list, find** — search the way question 10 says. Leave out blocked items and items someone
  else has claimed, and rank by impact and effort. An item below `ready` is offered for discovery,
  not for building.
- **Close at merge** — a change's `closes:` list carries the tracker's keys (`ABC-123`). After the
  merge, move each to shipped the way question 5 says (which may take several transitions), comment
  the pull request's link on it, and read it back to confirm. A key that is already closed is not
  reopened or re-resolved: if it was dropped, tell the owner that the change claims to close
  abandoned work.
- **A case the definitions do not cover** — do the nearest thing they imply, tell the owner what you
  did, and propose the edit that would cover it.

## Before the definitions exist

The session briefing says they are missing. Until they are written, work the tracker through its
connector by judgment, keep the requirements above, and close `closes:` keys at merge with the
transition the tracker offers for done.
