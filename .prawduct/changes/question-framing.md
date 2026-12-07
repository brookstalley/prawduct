---
schema: 1
type: feature
scope: question-framing
date: 2026-12-02
title: Questions are posed in terms the owner can judge from
---
Owner request 2026-12-02 ("question framing"), the owner's ruling of the same day on the
design's five forks, and their refinement of 2026-12-03 ("judgment not labels") (`.prawduct/owner-rulings.md`; design in
`.prawduct/artifacts/question-framing-design.md`). Nothing in prawduct said in whose terms a
question to the owner is put.

- **The rule is register matching.** The agent poses each question in product, business or
  technical terms the person can judge from. How much framing a question gets scales with how much
  it asks them to understand, and a bare proceed yes/no carries none. The agent uses the terms and
  never names them; it brings in another angle (a cost, what users would notice, concretely what it
  will do) only where it would help them decide, as a plain sentence. `plugin/docs/principles.md`
  § Agent Stance is its home: the "Frame decisions" bar carries the clause, and a new paragraph,
  "Framing a question", defines the three framings and when another angle earns a sentence.
- **The read of expertise is per domain and learned.** It comes from what the person shows, most
  of all what they ask: someone who keeps asking what a setting implies is not expert in that
  domain. `project-state.yaml`'s `user_expertise`, where discovery filled it, is the starting
  point. A read worth keeping goes in the harness's memory of the person, not in `.prawduct/`.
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
  line's account of outbound bytes and approval, which the skill's own description states. The
  refinements were paid the same way: "(Principle 23)", "explicitly", "never reuse",
  "legitimately" and "never read a stale file", each restating a neighbour. No code, key or gate
  changed.
- **The recommendation is visible at a glance.** In the `**Needs you:**` block that ends a turn,
  each ask's decision is its bold first line, and the advice opens on *Recommend* (*Recommend yes,
  but at 1 MB*) in an indented paragraph under it, with its reason; a plain ask stays on one line, and an ask with no choice in it carries none.
  Layout carries it, not labels, and *Recommend* keeps it reading as advice rather than an answer
  the agent gave itself. `session-hygiene.md` shows both forms; the digest's closing section names
  the layout, paid for in place.

**Refined 2026-12-03, from use.** The first build closed each such question with a line naming
its framing and offering the other two (*Framed as a product question. Say "business" or
"technical" for that version.*). A fresh subagent given the rule followed it on three asks; the
owner, reading it in this session's own closes, found it rote: the label told them nothing, and
for a question like moving a plugin copy forward there was no business angle to offer. The line
and the standing offer are gone; another angle now has to earn its sentence.

**Observed 2026-12-03, one trial of the refined rule.** A fresh Sonnet-class subagent was given
only the digest's stance block and the "Framing a question" paragraph, an owner who writes product
requirements and twice asked what a larger TCP window would mean for users, and three asks to
pose. No ask named its framing or offered another. The TCP window choice came back as upload speed
for far-away users against the worst-case server bill, recommending the middle setting; the
plugin-copy ask said what moving does for the other repos and how to undo it, with no business
angle; deleting a scratch branch came back as one plain line. Not tried: a question posed through
a tool, and an owner who asks for a question in other terms.

## Consumer note

When your agent asks you something that takes understanding to answer, it now puts the question
in product, business or technical terms, whichever it judges you can best decide from, without
labelling them. Where another angle matters to your decision, such as what it costs or exactly what
the agent will do, it adds a plain sentence; where none does, it adds nothing. Ask for it in other
terms at any time; the options and the recommendation do not change. When a turn ends needing you,
each ask leads with the decision in bold and puts the agent's recommendation, opening on
"Recommend", right under it. It reads your expertise per subject from what you ask and adjusts
as you go. A plain "proceed: yes/no" stays plain.
