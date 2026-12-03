---
artifact: design
scope: question-framing
drawn: 2026-12-02
status: proposed — built on `feature/question-framing`; every line marked *Inferred:* waits on the owner
---

# Question framing: every question says how it is pitched and offers the other levels

## The request

The owner, 2026-12-02: "update prawduct so questions can be posed to users as product questions,
business questions, or technical questions. Prawduct should take best guess at the user's
expertise and frame accordingly, but ALWAYS acknowledge the framing and offer the user more
business level or more technical level descriptions."

Four things are the owner's: three framings; the agent guesses the person's expertise and frames
by it; every framed question says which framing it is; every one offers the others. Everything
below that goes further is marked *Inferred:*.

## What already existed

Checked 2026-12-02 by grepping `plugin/`, `documentation/`, `.prawduct/` and the diff of every
branch `git branch -a --no-merged origin/develop` lists for expertise, audience, technical level,
non-technical, jargon and framing. No branch proposes this. On `develop`:

- `plugin/templates/project-state.yaml` has a `user_expertise` block (five dimensions, "inferred
  from conversation signals, never self-assessed", "drives vocabulary, explanation depth, and
  involvement calibration"), and `discovery.md` "What Discovery Produces" lists it. Nothing in
  `plugin/lib/`, `plugin/bin/` or any methodology guide read it: it was written and never used.
- § Agent Stance has "Frame decisions" (question, options, recommendation) and "Plain language,
  full precision". Neither says in whose terms a question is put.
- `session-hygiene.md` owns where asks go (`**Needs you:**`, last) and says nothing of their terms.

## The three framings

One question can be put three ways. The options, the recommendation and the consequence that
decides it are the same in each; only the terms change.

| Framing | Put in terms of | Tell |
|---|---|---|
| Product | what the people using it see and can do: behaviour, flows, who is served | a user could describe the difference |
| Business | what it costs, earns, risks or commits: money, time, exposure, obligations | a budget or a contract changes |
| Technical | how it works: architecture, data, interfaces, failure modes, named technologies | an engineer would name the mechanism |

*Inferred:* the definitions and the tells. The owner named the three and did not define them.

*Inferred:* a framing changes terms and never substance. The same options and the same
recommendation appear at every level. This is "Plain language, full precision" applied to
questions; without it the product version of a question could quietly drop the option that only
makes sense technically.

## The guess

*Inferred:* the evidence is what the person shows: the words they use, what they wrote in the
repo, what they correct, what they ask to have explained. The agent never asks them to rate
themselves (the `user_expertise` template already said so).

*Inferred:* the guess is per subject. An engineer new to a market is technical about the queue and
not about the pricing.

*Inferred:* the framing chosen is the one this person can best judge from, which is the owner's
"frame accordingly" read as a purpose.

**Where it is held.** *Inferred:* nowhere new. A guess about a person is a fact about how that
person works. `.prawduct/` is per repo and committed, so a guess written there describes whoever
did discovery, is read by every collaborator's agent, and is published with the repo. The
harness's memory is per person and private, and the digest already reserves it for "how this
person works". So: the agent forms the guess in the session, a harness with memory may keep it,
and with no memory the agent forms it again. Persistence can be this weak because the owner's
second requirement makes a wrong guess cost one reply: the offer is on every question.

`user_expertise` in `project-state.yaml` stays as it is and gains its first reader: where
discovery filled it, it is where the guess starts, and what the person in front of the agent
shows outranks it. Whether that block should exist at all is an open question below.

*Inferred:* taking the offer is evidence. When the person asks for another version, the agent
poses the same question in those terms and frames the next one that way.

## The obligation

Stated once, word for word, in the two places below:

> pose every question in product, business or technical terms by your best guess of their
> expertise, say which and offer the others

*Inferred:* its form is one line at the end of the question, for example *Framed as a product
question. Say "business" or "technical" for that version.* The wording is free; the two parts
(the framing named, the other two offered) are not.

*Inferred:* one line covers a batch whose questions share a framing, so a `**Needs you:**` block
of four technical asks carries one line, not four.

*Inferred:* when a tool poses the question (`AskUserQuestion`), the line goes in the question
text.

*Inferred, and the one that narrows the owner's "ALWAYS":* a bare go-ahead ("say go to open the
PR") or a request for access poses nothing to reframe and carries no line. Without this every
approval prompt grows a line that offers nothing.

## Where it lives

| Surface | What it carries | Why |
|---|---|---|
| `plugin/docs/principles.md` § Agent Stance | the home: the clause in the "Frame decisions" bar, and the paragraph "Framing a question" (definitions, the guess, the line, where the guess is held) | the stance bars are defined here; this extends one of them, so the roster stays at nine |
| `plugin/methodology/session-digest.md` stance block | the clause, word for word | the only surface an already-onboarded repo's agent reads every session; the rule fires on every question, so a pointer to an on-demand file would leave it unread when it applies |
| `plugin/methodology/session-hygiene.md` | a pointer in the `**Needs you:**` paragraph, and the line added to its example block | the asks' own guide; the example is what agents copy |
| `plugin/methodology/discovery.md` | a pointer in "Ask the fewest questions", and four words on the expertise-profile bullet | where owners are questioned most |
| `tests/test_plugin_methodology_digest.py` | one test: the clause is identical in both carriers, the home paragraph exists, both guides point at it | a reworded carrier is a second rule |

The digest and the principles are read by the same agent, so this is not the disjoint-readers
case `architecture.md` Direction excuses. The digest's stance block already restates every bar it
summarises, on the ground that the bars must be present when they apply; this follows that
pattern and pins the copy. *Inferred:* that this is acceptable under "every fact has one home".

## Left out, on purpose

- **No code, no state key, no gate.** Nothing in `plugin/lib/` or `plugin/bin/` changes. The
  framing is judgment about a person; a field or an enum for it would be form-filling.
- **No Critic check.** The Critic reviews code and artifacts, never the conversation.
- **Skills that ask the user** (`report-bug`, `doctor`, `onboard`, `backlog/migration-scrub.md`,
  found by grepping `plugin/` for `AskUserQuestion`, "Needs you" and "ask the owner/user"). They
  run in the session that has the digest, so the rule reaches them; restating it in four skills
  would be four more copies.
- **Advisories' `owner →` lines.** They are fixed strings composed in `plugin/lib/` with no
  reader in view, and most are actions rather than questions. When the agent relays one as a
  question the stance rule applies to the relay.
- **Artifacts and reports.** The request is about questions. A design doc or a status report is
  not reframed.
- **`plugin/templates/project-state.yaml`.** Its `user_expertise` comment already says the block
  drives vocabulary and explanation depth; no edit was needed to make the rule true.

## Open, for the owner

1. **Should `user_expertise` stay in `project-state.yaml`?** It is a per-person guess in a
   per-repo, committed file. Recommended: keep it for now as the starting point this design reads,
   and decide its retirement separately, because removing a template block is a migration for
   onboarded repos and this change needs none.
2. **Does "ALWAYS" include go-aheads and access requests?** Recommended: no, as built.
3. **One line per batch, or per question?** Recommended: per batch when the framings match, as
   built.
