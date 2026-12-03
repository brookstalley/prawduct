---
schema: 1
type: feature
scope: question-framing
date: 2026-12-02
title: Questions are posed in terms the owner can judge from
---
Owner request 2026-12-02 ("question framing") and the owner's ruling of the same day on the
design's five forks (`.prawduct/owner-rulings.md`; design in
`.prawduct/artifacts/question-framing-design.md`). Nothing in prawduct said in whose terms a
question to the owner is put.

- **The rule is register matching.** The agent poses each question in product, business or
  technical terms the person can judge from. How much framing a question gets scales with how much
  it asks them to understand: one that takes understanding ends with a line naming its framing
  and offering the other two, and a bare proceed yes/no carries none. `plugin/docs/principles.md`
  § Agent Stance is its home: the "Frame decisions" bar carries the clause, and a new paragraph,
  "Framing a question", defines the three framings and the line.
- **The read of expertise is per domain and learned.** It comes from what the person shows, most
  of all what they ask: someone who keeps asking what a setting implies is not expert in that
  domain. `project-state.yaml`'s `user_expertise`, where discovery filled it, is the starting
  point. A read worth keeping goes in the harness's memory of the person, not in `.prawduct/`;
  that one line is marked *Inferred:* and waits on the owner.
- **It reaches onboarded repos.** The session digest's stance block carries the same clause, word
  for word; one test pins the two.
- **Four skills carry it too.** `report-bug`, `doctor`, `onboard` and `backlog`'s migration scrub
  state the clause word for word at their first question, since two of them can run where no
  digest is. The same test pins them.
- **The guides point there.** `session-hygiene.md`'s `**Needs you:**` rule and example and
  `discovery.md`'s "Ask the fewest questions" name the home paragraph. Every pointer names it as
  `/prawduct:methodology principles`, which resolves from a product repo.
- **Paid in place in the digest.** It dropped "each operationalizing a principle" and "with what
  it forbids", the bare `docs/principles.md` path beside the skill route, and the report-bug
  line's account of outbound bytes and approval, which the skill's own description states. No
  code, key or gate changed.

**Observed 2026-12-03, one trial.** A fresh Sonnet-class subagent was given only the digest's
stance block and the "Framing a question" paragraph, an owner who had shown product expertise and
twice asked what a larger TCP window would mean, and three asks to pose. The go-ahead to open a
pull request came back as one plain yes/no with no framing line. The TCP window choice came back
with no networking terms, as sync speed for big attachments against the server bill, with a
recommendation, closed by *Framed as a product question. Say "business" or "technical" for that
version.* The batch of two asks carried one such line under the second. All three match the rule.
Two things it shows the tests cannot: the window question mixed product and business terms under
the one label "product", and the batch line said "a product question" of two. Not tried: a tool
posing the question, and a turn closing on `**Needs you:**`.

## Consumer note

When your agent asks you something that takes understanding to answer, it now puts the question
in product, business or technical terms, whichever it judges you can best decide from, and ends
with a line saying which it chose and offering the other two. Say "business", "technical" or
"product" to get the same question in those terms; the options and the recommendation do not
change. It reads your expertise per subject from what you ask and adjusts as you go. A plain
"proceed: yes/no" stays plain.
