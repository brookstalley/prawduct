---
schema: 1
type: feature
scope: question-framing-judgment
date: 2026-12-03
title: Questions use their framing without naming it, and asks show the recommendation at a glance
---
Owner rulings 2026-12-03 ("judgment not labels" and "asks: the recommendation visible",
`.prawduct/owner-rulings.md`), built as Chunks 02 and 03 of `build-plan-question-framing.md`. This
refines the unreleased `question-framing` record before it ships; that record already describes
the result, so release notes read the two together.

- **No framing labels.** The line naming a question's framing and offering the other two is gone.
  The agent uses the terms without naming them and adds another angle only where it helps the
  owner decide; the clause in the digest, `principles.md` and the four skills says so, and a test
  fails on any labelling line in a carrier.
- **Asks show the recommendation.** In a `**Needs you:**` block each ask's decision is bold, and a
  recommendation, where there is one, opens on *Recommend* under it or beside it; an ask with no
  choice in it carries none. `session-hygiene.md` and the digest's closing section carry it.

## Consumer note

Your agent no longer ends questions with "Framed as … say business or technical". It picks the
terms you can judge from and adds a sentence from another angle only when that helps you decide.
When a turn ends needing you, each ask's decision is in bold and the agent's recommendation, when
it has one, starts with "Recommend".
