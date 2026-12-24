# Critic: Cross-Checks

The reviewer-facing half of the review cycle, loaded by every `final`/`cumulative` reviewer: the
chunk `Type:` selector, the rule that a finding never names a destination, and the cross-checks
`chunk` mode skips. The builder's lifecycle (mode selection, dispositions, the census, the round
budget, the ledger) is `review-cycle.md`, which reviewers do not load.

## Per-Chunk Type Protocol Selector

Each chunk also declares `Type:` — a separate axis from `Critic mode:`; definitions and when to declare each value live in `methodology/planning.md` "Choosing a Chunk Type". The Critic reads both fields and selects protocol per the matrix below. A missing or unrecognized `Type:` is treated as `code` (full protocol, fail-closed) — the Critic refuses to honor an unknown Type.

| Chunk type | When to use | Goals 1 (Broken) | Goal 2 (Missing) | Goal 3 (Unintended) | Test-evidence check | Stop-hook Critic gate |
|---|---|---|---|---|---|---|
| `code` (default) | Code or behavior changes | full | full | full | required | fires |
| `doc-only` | Methodology / template / prose-only edits | prose only | requirement coverage of prose deliverables | scope discipline | skipped | fires unless session is empirically doc-only too (file-extension based) |
| `trivial` | Code change whose low risk the author can name in `**Trivial because:**` | full | full | full + **rationale-vs-diff fit** sub-check (Goal 3) | required | fires |
| `cleanup` | Branch hygiene, file moves, dead-code removal | structural-only (no broken refs) | requirement coverage | scope discipline; tolerate zero diff | skipped | fires |
| `designer-handoff` | Visual / token / design-asset handoff to a human designer | skipped | skipped | skipped | skipped | **skipped** |
| `cumulative-final` | Marker on the last chunk of a multi-chunk plan | marker only — the chunk's review is the one `/prawduct:critic cumulative` (commit first, then run it once; no separate `final`) | — | — | — | fires |

When chunk type is `designer-handoff` and the Critic is invoked anyway, output a single line: `Review skipped — Type: designer-handoff (visual handoff; review-by-human)` and exit clean — BEFORE `prawduct-hook critic-begin` (SKILL step 1), so no critic-active marker is left to block `clear`. No findings file is required; the stop-hook gate skip is the structural enforcement.

## A Finding Never Names a Destination

**Reviewers: never name the backlog as a finding's destination, at any severity.** Disposition is
the builder's call, made once with the whole diff in view; a reviewer-suggested destination
pre-empts it and reads as a licence to file without deciding. State
the defect and its consequence, say what a fix would take when that isn't obvious, and stop.

## Final-Mode Cross-Checks

After the goal-based review in `final` mode, run one additional pass that `chunk` mode skips, the Governing-Artifact Reconciliation. **`final`/`cumulative` owns it.** Record-lint is not a pass of yours (below).

### A Written Rule With No Enforcer

**When a written rule has no enforcer, the finding is the rule — once.** It binds every reviewer role, and its canonical statement — the two conditions and the `rule-unenforced:` title prefix that keeps the yield countable — lives in `agents/critic-reviewer.md`. Coordinator roles get it as their brief; **single-pass, open it from here** — no `SKILL.md` protocol file carries it. When a finding rests on a `.claude/rules/learnings/` rule, quote that rule's opening words in the finding, so the citation is countable.

### Record-Lint — recorded by consolidation, never by you

`prawduct-hook critic-begin` runs deterministic record checks into the manifest's `record_lint`, and
`critic-consolidate` records every result and every `unchecked` entry in the review itself, at the
severity `record_lint.SEVERITY` assigns for the review's stage. **Never raise, restate, re-derive or
recount one** — your copy would be a second finding about the same record. Read them as context:
`chunks_graded`/`plan_graded` name whose deliverables were checked, and a `null` count is a check
that produced no answer, not a zero.

### Governing-Artifact Reconciliation

**Judged against the goals:** the `## Goals` of the build plan the manifest names, the product
brief's near-term and North Star where there is a brief, and the owner's recorded rulings, not only
the chunks. Work that drops or alters a goal or ruling the owner stated → **BLOCKING**; a goal still marked inferred or hedged → **WARNING** naming it.

**The missing paperwork is record-lint's, not yours.** A governing norm with no disposition line, a
cited artifact that does not exist, or a frontmatter no parser can read is `governed-by-gap`, which
consolidation records — never raise it. What the lint cannot see is whether a recorded disposition
is **true**: a `conforms` (or `inapplicable because X`) over a diff that departs from the norm is a
departure without a recorded decision — the Authority Rule's territory, **BLOCKING** via Goal 3.
A plan with no `governed_by:` field in a product that already carries `## Direction` sections is an
observation recommending the `prawduct-hook jurisdiction` seed. Under the coordinator pattern this
pass is the `correctness` reviewer's, which holds Goal 3.
