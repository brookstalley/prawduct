# Framework Repository Structure

Prawduct *is* a Claude Code plugin (and its own git-backed marketplace). The file-sync engine the
v1 distribution shipped was retired in M4 — governance now lives entirely under `plugin/`. **Every
framework path is under `plugin/`**, which is the single fact to carry away: the marketplace's
`source` is `./plugin`, so that subtree is what a consumer actually installs, and the repo root
holds only the things a consumer never receives.

```
prawduct/
├── CLAUDE.md                          # Framework operating instructions (principles + methodology pointers)
├── README.md                          # Human-facing project overview
├── .claude-plugin/
│   └── marketplace.json               # single-plugin marketplace entry; source: ./plugin
│
│   # ── plugin/ — the distribution. This subtree IS what installs. ──
├── plugin/
│   ├── .claude-plugin/plugin.json     # name: prawduct, version (mirrors plugin/VERSION)
│   ├── VERSION                        # semver (mirrored by plugin.json and pyproject.toml)
│   ├── CHANGELOG.md                   # consumer-facing release notes
│   ├── hooks/hooks.json               # SessionStart (banner + briefing + digest), Stop (Critic gate), SubagentStop
│   ├── bin/prawduct-hook              # the runtime: every gate, probe and state writer (Python)
│   ├── bin/_python_floor.py, _host_seam.py  # what every entry point loads first: the interpreter floor, the host seam
│   ├── lib/                           # the bodies the hook reaches lazily (init_product, migrate_plugin, core,
│   │                                  #   change_log, plan_index, plan_archive, critic_consolidate, release_readiness, …);
│   │                                  #   host.py is the one seam to the host harness (payloads, roots, responses)
│   ├── skills/                        # framework skills → /prawduct:* (critic, pr, backlog, doctor, janitor,
│   │   │                              #   methodology, migrate, onboard, report-bug, runbook, advisory, …)
│   │   ├── critic/                    # bundled Critic protocol (context:fork — SKILL.md, review-protocol.md,
│   │   │                              #   cross-checks.md, coordinator.md, goals-1-3.md, framework-checks.md;
│   │   │                              #   review-cycle.md is the builder's lifecycle, which no reviewer loads)
│   │   └── pr/                        # the PR lifecycle skill (create, update, merge, status)
│   ├── agents/critic-reviewer.md      # the coordinator's subagent definition (its own restricted tools)
│   ├── methodology/                   # Narrative guides (read via ${CLAUDE_PLUGIN_ROOT})
│   │   ├── discovery.md               # How to explore a problem space
│   │   ├── planning.md                # How to design artifacts and decompose into chunks
│   │   ├── building.md                # The build cycle, including the Critic review cycle
│   │   ├── reflection.md              # The learning loop
│   │   ├── session-hygiene.md         # How a turn ends: the closing line and the forward notes
│   │   ├── delegation.md              # When to delegate, what a delegate verifies, and what it costs
│   │   └── session-digest.md          # SessionStart additionalContext digest
│   ├── docs/                          # principles.md (the roster), norms.md, waivers.md, discipline.md,
│   │                                  #   doctor-vs-janitor.md, governance-telemetry.md, runbook-authoring.md,
│   │                                  #   test-report-contract.md, test-determinism.md, project-state-keys.md,
│   │                                  #   backlog-tracker-definitions.md, examples/
│   └── templates/                     # Place-once + planning artifact templates for product repos
│       ├── project-state.yaml         # Product state template (health_check, build_state)
│       ├── boundary-patterns.md       # Contract surfaces between components
│       ├── build-plan.md, product-brief.md, ...  # Artifact templates
│       ├── human-interface/           # has_human_interface templates
│       └── unattended-operation/      # runs_unattended templates
│
│   # ── repo root — development only; none of it installs ──
├── pyproject.toml                        # pytest configuration + project version (the third mirrored version file)
├── adapters/codex/                       # the experimental Codex host adapter over plugin/ (SessionStart, a Stop that runs no session-end gate, one skill, doctor)
├── tools/                                # measurement scripts and CI's suite runner (ci-suite.py); not shipped, and not the retired v1 sync engine
├── documentation/                        # framework design docs (this file lives here, NOT in plugin/docs/)
├── tests/
│   ├── test_plugin_runtime.py            # Plugin hook runtime (briefing, gates, canary, handoff)
│   ├── test_plugin_init.py               # init-product scaffolding (plugin-native)
│   ├── test_plugin_migrate.py            # /prawduct:migrate file-sync → plugin cutover
│   ├── test_plugin_manifest.py           # plugin.json / marketplace.json / hooks wiring
│   ├── test_plugin_methodology_digest.py # SessionStart digest + methodology reader skills
│   ├── test_plugin_version_banner.py     # version-delta SessionStart banner
│   ├── test_critic_mode_inference.py     # /critic mode inference
│   ├── test_critic_skill_metadata.py     # Critic skill tool restrictions (no test execution)
│   ├── test_build_plan_resolution.py     # active-build-plan resolver (lib ↔ hook parity)
│   ├── test_operator_verification.py     # operator-verification queue + gate
│   ├── test_advisory_store.py, test_advisory_cmd.py  # post-sync advisories
│   ├── test_reference_verifier.py        # coverage floor verifier
│   ├── test_v5_methodology.py            # Methodology + Critic skill content
│   ├── test_v5_templates.py              # Surviving template + plugin-skill content
│   ├── preferences/                      # Architecture/style preference tests
│   └── scenarios/                        # Framework-validation scenarios
├── .claude/rules/learnings/          # learnings rules, loaded by the harness (core.md always; <area>.md by paths:)
├── .prawduct/                         # Framework's own prawduct state — it governs itself
│   ├── project-state.yaml             # Source of truth for framework iteration
│   ├── changes/                       # one fragment per release-pending scope (<scope>.md); the cut removes shipped ones
│   ├── change-log.md                  # shipped history from before fragments, with release= tags
│   ├── change-log-archive/            # shipped entries by month: moved verbatim (archive-change-log) or cut from fragments (cut-change-log)
│   ├── releases/                      # one file per release since v3.8.0: the section the cut inserted into plugin/CHANGELOG.md
│   ├── release-headline.md            # the next release's headline, until the cut consumes it (absent between)
│   ├── cross-cutting-concerns.md      # Concern-to-pipeline coverage registry
│   ├── artifacts/                     # this repo's own specs and plans (+ archive/)
│   ├── runbooks/                      # operational procedures (release cut, pruned promotion)
│   └── archive/working-notes/         # Design notes from the v1-v3 era (Feb 2026)
└── .claude/
    └── settings.json                  # {} — this repo is governed by its own plugin (plugin/hooks/hooks.json)
```

> **Two paths people get wrong, because their names collide.** `documentation/` (repo root) holds
> framework *design* docs — including this file — and does not ship. `plugin/docs/` holds the
> reference material the *methodology cites by path* (`principles.md`, `norms.md`, `waivers.md`) and
> does ship. A pointer to `docs/principles.md` is wrong on both counts; it is
> `plugin/docs/principles.md`.

`plugin/` holds real files, not symlinks into the repo. A symlink farm was tried first and breaks
on any checkout without symlink support: with `core.symlinks=false`, the Git-for-Windows default,
every entry becomes a few-byte text stub and the plugin installs inert.

`tests/test_plugin_packaging.py` pins the `plugin/` boundary in both directions. A required file
going missing breaks governance for every consumer at once, and a leak puts prawduct's own
documentation in their plugin cache. Neither shows up locally, because `--plugin-dir` resolves
against the checkout.

## Product repos (plugin-governed)

A v2 product repo commits only its own state plus a small install reference and the unloaded-plugin tripwire hook beside it in `.claude/settings.json` — no framework files. Governance comes from the plugin; the tripwire only says when the plugin did not load.

```
my-product/
├── AGENTS.md                          # a thin static governance anchor (PRAWDUCT:ANCHOR), read by every agent host
├── CLAUDE.md                          # product instructions + `@AGENTS.md`, which imports the anchor
├── .claude/rules/learnings/          # learnings rules, loaded by the harness (core.md always; <area>.md by paths:)
├── .prawduct/
│   ├── project-state.yaml             # product state (classification, decisions, health_check; distribution: plugin)
│   ├── backlog.md                     # deferred work items (out-of-scope captures)
│   ├── changes/                       # the change record: one fragment per change, all release-pending
│   ├── change-log-archive/            # shipped history by month, written by the release cut
│   ├── releases/                      # with `consumer_digest:` declared: one file per release, the section the cut inserted into the changelog
│   ├── release-headline.md            # with `consumer_digest:` declared: the next release's headline, until the cut consumes it
│   ├── change-log.md                  # repos onboarded before fragments: the legacy log, until `migrate-change-log`
│   ├── artifacts/                     # generated specifications
│   │   ├── boundary-patterns.md       # contract surfaces between components
│   │   ├── project-preferences.md     # developer preferences (language, testing, style)
│   │   └── archive/                   # plans past their end of life (`prawduct-hook archive-plan`) — committed
│   │                                  #   history, pruned at directory level by every scan on a hot path
│   ├── .test-evidence.json            # test evidence for the Critic (gitignored)
│   ├── .critic-findings.json          # derived view of the latest Critic review fact (gitignored; gates compose over the evidence store under .git/, not this file — review facts reach other clones as notes on refs/notes/prawduct)
│   └── .governance-ledger.jsonl       # append-only governance-event history (gitignored; written only by `lib.ledger` — `ledger-append` for review events, the Stop hook and `critic-consolidate` for `learning.*`; reviews, never their outcome — `prawduct-hook render-dispositions` shows that)
├── .claude/
│   └── settings.json                  # the committed install reference (marketplace + enabled plugin) + the unloaded-plugin tripwire hook
└── src/                               # product source code (+ the product's own skills, MCP servers, configs)
```

Governance — `/prawduct:*` skills, the SessionStart + Stop hooks, methodology, and the Critic protocol — comes from the **plugin**, not the repo. (A v1 file-sync repo carries committed framework files until it runs `/prawduct:migrate`.)
