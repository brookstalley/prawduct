---
artifact: design
scope: question-framing
drawn: 2026-12-02
status: built on `feature/question-framing`; the owner ruled on five forks 2026-12-02 (`.prawduct/owner-rulings.md`, "question framing, the delegate's forks"); and on where the read is kept 2026-12-03; refined on `feature/question-framing-judgment` by the owner's ruling of 2026-12-03 ("judgment not labels"), which replaced the labelling line
---

# Question framing: questions are posed in terms the owner can judge from

## The request

The owner, 2026-12-02: "update prawduct so questions can be posed to users as product questions,
business questions, or technical questions. Prawduct should take best guess at the user's
expertise and frame accordingly, but ALWAYS acknowledge the framing and offer the user more
business level or more technical level descriptions."

The owner then ruled on this design's forks, the same day: "context is important. A simple
"proceed: yes/no" doesn't need the same level of framing. I'm trying to capture register matching
where a question needs to be framed in terms that the user can undertand." And on the expertise
read: keep `user_expertise` "as starting pount, and make it more dynamic and learnign. If the user
us constantly asking implicstions of a large tcp window size, not a networking expert. If they are
asking what size buttons to use, not a UI expert, etc."

So the owner's are: three framings; the rule is register matching, a question put in terms its
reader can understand; how much framing a question gets depends on how much understanding it
needs, and a bare proceed yes/no needs none; the read of expertise is per domain and learned from
what the person asks; `user_expertise` is its starting point; the skills that question the owner
point at the rule; the digest raise is accepted and to be offset. Answer 5 ("Yes confirmed")
confirmed the rest of the design as it stood: the definitions of the three framings, that a
framing never changes the options or the recommendation, the evidence for the read, one framing
line per batch, and the line's form and place. The one thing it did not explicitly confirm,
where a durable read of the person is kept, the owner ruled on 2026-12-03.

## What already existed

Checked 2026-12-02 by grepping `plugin/`, `documentation/`, `.prawduct/` and `tests/` on `develop`
for expertise, audience, technical level, non-technical and jargon. Unmerged branches
(`git branch -a --no-merged origin/develop`) were listed, and one diff was grepped
(`origin/feat/comment-content-norm`, no match); `origin/codex-phase1-spike-1038`,
`fix/1272-change-record-scope` and `feature/test-proportionality-wave2` were judged by their
commit subjects or file lists, and the ten `origin/claude/youthful-galileo-*` branches by name
only. So no proposal was found, and the branches were not all searched. On `develop`:

- `plugin/templates/project-state.yaml` has a `user_expertise` block (five dimensions, "inferred
  from conversation signals, never self-assessed", "drives vocabulary, explanation depth, and
  involvement calibration"), and `discovery.md` "What Discovery Produces" lists it. Nothing in
  `plugin/lib/`, `plugin/bin/` or any methodology guide read it: it was written and never used.
- § Agent Stance has "Frame decisions" (question, options, recommendation) and "Plain language,
  full precision". Neither says in whose terms a question is put.
- `session-hygiene.md` owns where asks go (`**Needs you:**`, last) and, before this work, said nothing of their terms.

## The three framings

One question can be put three ways. The options, the recommendation and the consequence that
decides it are the same in each; only the terms change.

| Framing | Put in terms of | Tell |
|---|---|---|
| Product | what the people using it see and can do: behaviour, flows, who is served | a user could describe the difference |
| Business | what it costs, earns, risks or commits: money, time, exposure, obligations | a budget or a contract changes |
| Technical | how it works: architecture, data, interfaces, failure modes, named technologies | an engineer would name the mechanism |

The definitions and the tells are the agent's, confirmed by answer 5. The owner named the three and did not define them.

Confirmed by answer 5: a framing changes terms and never substance. The same options and the same
recommendation appear at every level. This is "Plain language, full precision" applied to
questions; without it the product version of a question could quietly drop the option that only
makes sense technically.

## The read of expertise

The owner's: it is per domain, it is learned from what the person asks, and it keeps updating.
Someone who keeps asking what a large TCP window implies is not a networking expert; someone
asking what size the buttons should be is not a UI expert. `user_expertise` in
`project-state.yaml`, where discovery filled it, is the starting point, and that block gains its
first reader here.

Confirmed by answer 5: the other evidence (the words they use, what they wrote in the repo, what they
correct), that what the person has shown since discovery outranks the profile, and that the agent
never asks them to rate themselves (the `user_expertise` template already said so).

Confirmed by answer 5: asking for it in other terms is evidence for that domain. The agent poses the same question again
in the terms asked for.

**Where a durable read is kept.** Ruled 2026-12-03: in the harness's per-account memory, as a fact about
the person, and never in prawduct state beyond the profile discovery already writes. `.prawduct/`
is per repo and committed, so a read written there describes whoever was asked, is served to
every collaborator's agent, and is published with the repo. The digest already reserves the
harness's memory for "how this person works". With no memory the agent reads again from the
session, which is cheap because the read is learned from questions as they come.

## The obligation

Stated once, word for word, in the home and in the digest:

> pose each question in product, business or technical terms they can judge from,
> without naming the framing; add another angle only where it helps them decide

The owner's: the obligation scales with how much understanding the question needs. This replaces
the first draft's list of exempt question kinds (go-aheads, access requests) with a criterion.

**Superseded 2026-12-03** ("judgment not labels"): the first build ended each such question with
one line naming its framing and offering the other two (*Framed as a product question. Say
"business" or "technical" for that version.*), one line per batch, in the question text when a
tool posed it. In use the owner found it rote: the label told them nothing, and the offer of a
frame with nothing to add cost a line. Now the agent uses the frames without naming them, chooses
the main terms by judgment, and brings in another angle only where it would help them
decide, as a plain sentence beside the recommendation (for example, concretely what the agent will
do). A frame with nothing to add is left out. The owner's worked example is quoted in the ruling.

## Where it lives

| Surface | What it carries | Why |
|---|---|---|
| `plugin/docs/principles.md` § Agent Stance | the home: the clause in the "Frame decisions" bar, and the paragraph "Framing a question" (definitions, the guess, when another angle earns a sentence, where the guess is held) | the stance bars are defined here; this extends one of them, so the roster stays at nine |
| `plugin/methodology/session-digest.md` stance block | the clause, word for word | the only surface an already-onboarded repo's agent reads every session; the rule fires on every question, so a pointer to an on-demand file would leave it unread when it applies |
| `plugin/methodology/session-hygiene.md` | a pointer in the `**Needs you:**` paragraph; its example's asks use their terms and label none, each decision bold with any *Recommend …* under it or beside it (Chunk 03, owner ruling 2026-12-03) | the asks' own guide; the example is what agents copy |
| `plugin/methodology/discovery.md` | a pointer in "Ask the fewest questions", and four words on the expertise-profile bullet | where owners are questioned most |
| `plugin/skills/report-bug/SKILL.md`, `skills/doctor/SKILL.md`, `skills/onboard/SKILL.md`, `skills/backlog/migration-scrub.md` | the clause, word for word, and the pointer, in one line at the skill's first question to its user, worded to cover the rest of the skill | owner ruling 2026-12-02 names these four; 2026-12-03 rules they keep the clause beside the pointer. Two of them can run with no digest (onboarding an ungoverned directory; the backlog skill's forked context), so a pointer alone, or half the clause, would be the whole rule there |
| `tests/test_plugin_methodology_digest.py` | one test: the clause is identical in the home, the digest and the four skills; the home paragraph exists; the two guides and the four skills point at it by a route that resolves from a product repo | a reworded carrier is a second rule |

The digest and the principles are read by the same agent, so this is not the disjoint-readers
case `architecture.md` Direction excuses. The digest's stance block already restates every bar it
summarises, on the ground that the bars must be present when they apply; this follows that
pattern and pins the copy. Confirmed with the rest of the design, 2026-12-02.

**What it costs every session.** The clause is paid by three cuts in place in the digest, each of
text another surface states: "each operationalizing a principle" and "with what it forbids"
(§ Agent Stance says both of its own bars), the bare `docs/principles.md` path beside the
skill route (one route is kept, the one that resolves from a product repo), and the report-bug
line's account of outbound bytes and approval (the skill's own description carries it into
every session's skill list). The readings that show the net are
`LAST_MEASURED_INJECTED_TOKENS` in `tests/test_v5_methodology.py`.

## Left out, on purpose

- **No code, no state key, no gate.** Nothing in `plugin/lib/` or `plugin/bin/` changes. The
  framing is judgment about a person; a field or an enum for it would be form-filling.
- **No Critic check.** The Critic reviews code and artifacts, never the conversation.
- **Advisories' `owner →` lines.** They are fixed strings composed in `plugin/lib/` with no
  reader in view, and most are actions rather than questions. When the agent relays one as a
  question the stance rule applies to the relay.
- **Artifacts and reports.** The request is about questions. A design doc or a status report is
  not reframed.
- **`plugin/templates/project-state.yaml`.** Its `user_expertise` comment already says the block
  drives vocabulary and explanation depth; no edit was needed to make the rule true.

## Open, for the owner

None. Every fork this section raised is ruled: five on 2026-12-02, and where a durable read is
kept on 2026-12-03 (the harness's per-account memory, never `.prawduct/`).
