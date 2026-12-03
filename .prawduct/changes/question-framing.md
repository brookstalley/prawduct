---
schema: 1
type: feature
scope: question-framing
date: 2026-12-02
title: Every question says how it is pitched and offers the other levels
---
Owner request 2026-12-02 ("question framing") and the owner's ruling of the same day on the
design's five forks (`.prawduct/owner-rulings.md`; design in
`.prawduct/artifacts/question-framing-design.md`). Nothing in prawduct said in whose terms a
question to the owner is put.

- **The rule is register matching.** The agent poses each question in product, business or
  technical terms the person can judge from. How much framing a question gets scales with how much
  it asks them to understand: one that takes understanding ends with a line naming its framing
  and offering the other two, and a bare proceed yes/no carries none. `docs/principles.md`
  § Agent Stance is its home: the "Frame decisions" bar carries the clause, and a new paragraph,
  "Framing a question", defines the three framings and the line.
- **The read of expertise is per domain and learned.** It comes from what the person shows, most
  of all what they ask: someone who keeps asking what a setting implies is not expert in that
  domain. `project-state.yaml`'s `user_expertise`, where discovery filled it, is the starting
  point. A read worth keeping goes in the harness's memory of the person, not in `.prawduct/`.
- **It reaches onboarded repos.** The session digest's stance block carries the same clause, word
  for word; one test pins the two.
- **The guides and skills point there.** `session-hygiene.md`'s `**Needs you:**` rule and example,
  `discovery.md`'s "Ask the fewest questions", and the four skills that question the owner
  (`report-bug`, `doctor`, `onboard`, `backlog`'s migration scrub) name the home paragraph.
- **Paid in place in the digest.** It dropped "each operationalizing a principle", a second route
  to the principles guide, and the report-bug line's account of outbound bytes and approval, which
  the skill's own description states. No code, key or gate changed.

## Consumer note

When your agent asks you something that takes understanding to answer, it now puts the question
in product, business or technical terms, whichever it judges you can best decide from, and ends
with a line saying which it chose and offering the other two. Say "business", "technical" or
"product" to get the same question in those terms; the options and the recommendation do not
change. It reads your expertise per subject from what you ask and adjusts as you go. A plain
"proceed: yes/no" stays plain.
