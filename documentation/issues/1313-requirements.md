# Issue #1313: check a product's triggered artifacts exist before a plan (requirements)

`status: draft · stage: requirements · area: planning · kind: feature · added: 2026-12-19 ·
source: upstream (Draupnir) · issue: https://github.com/brookstalley/prawduct/issues/1313`

Related: the structural-coverage chain (`plugin/lib/coverage_probes.py`, registry row "Strategy-class
artifact coverage" in `.prawduct/cross-cutting-concerns.md`). Draupnir's write-up is in its own repo
at `docs/history/evidence/design-gaps.md` and was not read for this draft (see Q6).

## The need

Draupnir records `has_human_interface`. `plugin/methodology/planning.md` says that calls for
interaction design, information architecture, an accessibility specification and an onboarding flow.
Draupnir reached its first build plan with a design system and three drawn screens and none of the
rest, and nothing said so:

- A document named "information architecture" existed, but it held the domain model. A check by
  name would have passed it.
- `design_decisions.information_architecture`, `interaction_patterns` and `accessibility_approach`
  were empty in `project-state.yaml`.
- Later steps of a staged design plan lived only in handoff notes.

The owner found the gap by hand, just before the plan. The ask: before a build plan, prawduct
compares what the product's characteristics call for with what exists, and tells the owner what is
missing.

## What exists today (read from code on `main`, 2026-12-19)

- **The coverage chain covers two of six characteristics.** `coverage_probes.TRIGGERED_ARTIFACTS`
  maps `exposes_programmatic_interface` to `api-contract.md` and `multi_process_distributed` to
  `architecture.md`. `has_human_interface`, `runs_unattended` and `has_multiple_party_types` trigger
  nothing in code. `handles_sensitive_data` deepens existing artifacts and creates none.
- **planning.md names more than code checks.** Its "Structurally-triggered artifacts" list names
  artifacts for five characteristics. Only the two above are checked.
- **The names don't line up.** planning.md says "interaction design, information architecture,
  accessibility specification, onboarding flow". `plugin/templates/human-interface/` ships
  `information-architecture.md`, `screen-spec.md`, `accessibility-spec.md`, `onboarding-spec.md`,
  `design-direction.md` and `localization-requirements.md`. Nothing is called "interaction design".
  `plugin/templates/unattended-operation/` ships five templates that do match planning.md's list.
  Multiple party types has no templates.
- **Coverage is file existence, by design.** `_artifact_exists` checks for
  `.prawduct/artifacts/<name>`. The module docstring says "satisfied by the artifact existing — full
  stop", with a `(not relevant — <reason>)` stub counting as coverage and the Critic owning whether
  the decision holds. That is exactly the check Draupnir's misnamed document would pass.
- **The `design_decisions` keys are read for one characteristic only.** The Critic checks
  `api_versioning_approach` and `api_error_model_approach` when a chunk declares an exposed API.
  No code or review step reads `information_architecture`, `interaction_patterns` or
  `accessibility_approach`.
- **Nothing runs at the plan.** The chain speaks through the `strategy-artifact-missing` advisory
  (`info` priority, at session start) and `/prawduct:doctor`. The alignment pass
  (`plugin/methodology/building.md` "Before You Build") judges goals, not artifacts. Writing a build
  plan triggers no coverage check.
- **A machine-readable surface exists.** `prawduct-hook coverage-status --json` reports the chain's
  state, built on `missing_expected_artifacts`, the single home of the expectation table.

## Goals

- **G1.** A product doesn't reach a build plan missing an artifact its recorded characteristics call
  for without the owner having been told.
- **G2.** "Present" means the artifact answers its questions. A file with the right name and the
  wrong content doesn't count.
- **G3.** The owner hears about it once, at the moment it matters, as a finding they can act on:
  write it, or record that it isn't needed and why.
- **G4.** The cost fits the product. A small tool with a terminal interface isn't asked for six
  design documents.

## Requirements

**The expectation table**

- R1. One table says which artifacts each recorded structural characteristic calls for. It covers
  at least `has_human_interface` and `runs_unattended`, alongside the two characteristics covered
  today. It extends the table in `coverage_probes.py` and is not a second one, and every surface
  that reads it (probe, doctor, scaffold, the new check) imports it.
- R2. planning.md's "Structurally-triggered artifacts" list, the templates directory and the table
  name the same artifacts. A test fails when one names an artifact another doesn't. (Today they
  disagree, per above.)
- R3. Each table entry says what the artifact must answer, as a short list of questions. For an
  information architecture: which screens exist, how you move between them, and which screens each
  core flow from the product brief passes through. The questions live with the table, or in the
  template's frontmatter, in one place the check and the reviewer both read.
- R4. An entry can be satisfied three ways: the artifact answers its questions; a recorded "not
  needed, because …" with a reason (today's stub); or, where the design allows it, a section of
  another artifact that answers the same questions (Q2). A recorded reason is never checked for
  content beyond being non-empty; whether it holds stays the Critic's call.

**Checked by what it answers**

- R5. The check has a mechanical floor and a judged part, and says which is which:
  - *Mechanical.* The file exists at its expected path, is not the untouched template, and carries
    the sections its entry requires with something in them. This runs in code and costs nothing.
  - *Judged.* Whether the content answers the R3 questions. This is done by the agent writing the
    plan (or a reviewer the design names), which opens the artifact and answers each question with
    a location in the file or "not answered".
- R6. An artifact found under the expected name that fails the judged part is reported as "present
  by name, does not answer: …" and treated as missing. This is the Draupnir case, and it has a test
  fixture: a file named `information-architecture.md` holding a domain model.
- R7. The judged part is not allowed to pass by default. A check that could not be made (the
  artifact was not opened, the questions were not answered) is reported as unchecked, not as
  present.

**Empty design decisions**

- R8. For each recorded characteristic, the table names the `design_decisions` keys that belong to
  it (for `has_human_interface`: `information_architecture`, `interaction_patterns`,
  `accessibility_approach`; the API keys for `exposes_programmatic_interface`). A key that is empty
  while its characteristic is recorded is flagged, in the same finding as the artifact gaps.
- R9. A key can be answered by pointing at the artifact that holds the decision, so the owner
  isn't asked to write the same thing in two places.

**When it runs and what the owner sees**

- R10. The check runs before a build plan is written or presented, as part of the planning step
  and not only at session start. A plan presented without it having run is detectable (Q1 picks
  the mechanism).
- R11. The result reaches the owner as one finding, before the chunks: what is missing, what is
  present by name only, which decisions are empty, and for each the two ways out (write it, or
  record that it's not needed). It is written for an owner who has never seen the table, in the
  same register as the `strategy-artifact-missing` advisory's owner action.
- R12. The finding doesn't block the plan. The owner can say "plan anyway"; that answer is recorded
  with the plan, so the boundary review can see which artifacts the build went ahead without.
- R13. Work that exists only in handoff notes or chat doesn't count as an artifact. If the planning
  agent knows of design steps recorded nowhere durable, the finding says so. This part is judgment
  and is stated as methodology, not enforced in code.

**Proportion**

- R14. The set expected scales with risk and modality, as planning.md "Proportionality" already
  says for universal artifacts. A low-risk product may be owed a subset, or one combined artifact.
  The table records which entries are owed at which risk level; the design sets the levels (Q3).
- R15. A product that has recorded no characteristics gets today's layer 0 nudge and nothing new.
  The new check never guesses a characteristic from the tree.

**Readable by another program**

- R16. The result is available as JSON from a documented command: per characteristic, each expected
  artifact with its state (`present`, `present-by-name`, `missing`, `not-needed` with the reason,
  `unchecked`), and each expected decision key with `set` or `empty`. `coverage-status --json` is
  the likely home. Adding fields is not a breaking change; renaming or removing one is.
- R17. The JSON's mechanical states are computed by code alone, so a program on another host gets
  them without an agent. The judged state is included only when a judgment has been recorded, with
  when and against which file content it was made, and reads `unchecked` otherwise.

## Non-goals

- A design tool, or generating the missing artifacts. The check reports; the owner chooses.
- Judging artifact quality beyond "answers its questions". Depth and correctness stay with the
  Critic.
- Blocking a plan or a build on a missing artifact.
- Tracking coverage across products. That is Draupnir's PW16; this item only gives it R16 to read.
- Changing how characteristics are detected or recorded.
- Retrofitting the five universal strategy artifacts with question lists. They may adopt R3 later;
  this item covers the characteristic-triggered ones.

## Open questions

- Q1. **What makes the check happen before a plan?** Options: (a) methodology text in planning.md
  plus a line in the build-plan template that records the result, with the Critic's plan-shaped
  checks flagging a plan that lacks it; (b) a `prawduct-hook` command the planning step runs, whose
  output the plan must cite; (c) raising the advisory's priority when a plan is being authored.
  *Lean:* (b) feeding (a). A rule the agent must recall at the right moment is the weak form, and
  a plan that cites a command's output is checkable.
- Q2. **Can one artifact satisfy another's entry?** A small product may put navigation and flows in
  the product brief. *Lean:* yes, by an explicit pointer (`answered in: product-brief.md §
  Flows`), which the judged part then checks. A pointer keeps the decision findable without
  demanding a file per entry.
- Q3. **Which human-interface artifacts are owed at each risk level?** The templates directory has
  six; planning.md names four; Draupnir missed three. *Lean:* information architecture and an
  accessibility approach at every level (the second may be the `design_decisions` key alone at low
  risk); screen specs, onboarding, design direction and localization from medium risk up, or when
  the owner asks. **This is the owner's call** and it sets how loud the check is on small products.
- Q4. **What is "interaction design" in planning.md?** No template has that name. *Lean:* it is
  `screen-spec.md` plus the `interaction_patterns` key, and planning.md is reworded to the template
  names under R2.
- Q5. **Does `has_multiple_party_types` join the table now?** planning.md names three artifacts for
  it and no templates exist. *Lean:* not in this item. File it separately once the first two
  characteristics have shown the check earns its cost.
- Q6. **Is anything in Draupnir's write-up not in the issue?** This draft worked from the issue text
  alone. *Ask Draupnir's owner* whether `design-gaps.md` records a gap the four numbered needs
  don't cover, in particular how the staged design plan's later steps should have been held.
- Q7. **Where is a judgment recorded (R17)?** It needs a durable home that goes stale when the
  artifact changes. *Lean:* a content hash beside the verdict, in the shared evidence store or the
  artifact's `last_validated` frontmatter. The design chooses.

## Acceptance

- A fixture product recording `has_human_interface`, with a design system and no information
  architecture, gets a finding naming the missing artifacts before its build plan's chunks.
- The same product with a file named `information-architecture.md` that holds a domain model is
  reported `present-by-name`, with the unanswered questions listed, not `present`.
- Empty `design_decisions.information_architecture`, `interaction_patterns` and
  `accessibility_approach` on that product are flagged in the same finding; filling one, or pointing
  it at an artifact, clears its line.
- A recorded "not needed, because …" clears an entry, and the reason appears in the JSON.
- A fixture recording `runs_unattended` with no runbook or pipeline artifacts gets the equivalent
  finding, showing the check isn't specific to design.
- `coverage-status --json` (or the command the design names) returns the R16 shape with no agent
  involved, and a test pins the shape.
- planning.md, the templates directory and the table agree on artifact names, pinned by a test that
  has been seen to fail.
- A product with no recorded characteristics sees no new output.
