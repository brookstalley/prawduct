---
schema: 1
type: feature
scope: tracker-definitions
date: 2026-12-08
title: A product on an external tracker writes its own definitions of how the tracker carries prawduct's items, and every backlog act follows them
closes: [brookstalley/prawduct#1328]
---
### The requirements, the questions, and the skill's external route (Chunk 1)

`plugin/docs/backlog-tracker-definitions.md` is the one page for a product whose backlog lives in
another tracker (`backlog_backend: external`). It states what an item must carry and what prawduct
relies on each concept for, asks eleven questions that name needs rather than any tracker's fields,
and says how each backlog act (file, update, pick, close at merge) works by the answers. The product's
agent writes the answers to `.prawduct/backlog-tracker.md` from how its repo and tracker are used,
the owner confirms them, and prawduct reads the file and never writes it. prawduct ships no tracker
mapping: the owner ruled that prawduct enables and does not specify. A concept the tracker cannot
hold goes in an ordinary place (a label, a description section), never in a hidden block.
`/prawduct:backlog` under an external tracker reads the definitions and returns the steps for the
requested op in the tracker's terms; without them, or for the new `define` op, it returns the
questions for the main session to answer through its connector.

Tried before shipping: a fresh agent with only the page, the skill's route and a scratch product
on a made-up tracker (quirks: priority left at the team's triage default, no component field,
dropped as Done with a won't-do resolution, a stepwise workflow) wrote usable definitions and
filed, picked, closed and claimed by them. Its gaps were folded into the page: an item with no stage
is below ready; a lifecycle question that fits a status plus a resolution; how a reader tells an
agent's claim from a person's; how two agents choose the same value for an open set such as an
area; what a new item needs that prawduct does not model; and a `closes:` key that is already closed
(not reopened; a dropped one is reported to the owner).

## Consumer note

A product with `backlog_backend: external` should run `/prawduct:backlog define` and commit the
definitions it drafts. Nothing changes for products on the markdown or GitHub Issues backlog.
