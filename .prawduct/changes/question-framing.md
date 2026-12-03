---
schema: 1
type: feature
scope: question-framing
date: 2026-12-02
title: Every question says how it is pitched and offers the other levels
---
Owner request 2026-12-02 ("question framing"; design in
`.prawduct/artifacts/question-framing-design.md`, whose *Inferred:* lines wait on the owner).
Nothing in prawduct said in whose terms a question to the owner is put.

- **The rule.** The agent poses every question in product, business or technical terms by its best
  guess of the person's expertise, says which, and offers the other two. `docs/principles.md`
  § Agent Stance is its home: the "Frame decisions" bar carries the clause and a new paragraph,
  "Framing a question", defines the three framings, what the guess is formed from, and the one
  line that closes a question.
- **It reaches onboarded repos.** The session digest's stance block carries the same clause, word
  for word; one test pins the two.
- **The guides point there.** `session-hygiene.md`'s `**Needs you:**` rule and example, and
  `discovery.md`'s "Ask the fewest questions", name the home paragraph.
- **No state.** The guess is about a person, so it is formed in the session and kept, if at all,
  in the harness's memory. `project-state.yaml`'s `user_expertise`, where discovery filled it, is
  a starting point. No code, key or gate changed.
- **Paid in place.** The digest dropped "each operationalizing a principle" and a second route to
  the principles guide, both stated by § Agent Stance and the digest's own "Read on demand".

## Consumer note

When your agent asks you something, it now puts the question in product, business or technical
terms, whichever it judges you can best decide from, and ends with a line saying which it chose
and offering the other two. Say "business", "technical" or "product" to get the same question
in those terms; the options and the recommendation do not change, and the agent frames its next
questions the way you asked. A plain go-ahead ("say go") carries no such line.
