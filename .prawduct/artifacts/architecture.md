---
artifact: architecture
version: 1
depends_on:
  - artifact: product-brief   # purpose lives in documentation/purpose.md
  - artifact: data-model
last_validated: null
---

# System Architecture

<!-- Triggered by classification.structural.multi_process_distributed (monolith-with-workers).
     Describes the intended process topology, communication channels, concurrency model, and
     persistence boundaries. Written toward the design we want to hold — where the current code
     has not fully arrived, the text says so. -->

## Design Intent

Prawduct's architecture serves one goal: **govern an AI coding session without ever trusting the
governed party to certify itself.** Everything below follows from that. Five invariants express
what we want to be true.

1. **Code owns the data plane; the model supplies judgment as content.** Every file a gate trusts
   is written by deterministic code. A reviewer's judgment enters only as *content inside a
   validated partial*, which code checks against a code-written manifest before it becomes a fact.
   The line between "what a reviewer claimed" and "what the ledger attests" is code, always.

2. **An independent reviewer never mutates the session it reviews.** This is the load-bearing
   governance invariant. It is enforced at the *mutation site* (the session-reset command refuses to
   run while a review is active), not merely by restricting a reviewer's tools — because a
   dispatched subagent does not inherit the coordinator's tool restrictions.

3. **Local-first, no network, no daemon — in governance.** Coordination is process-spawn +
   atomically-written files + the git object database. There is no socket, port, or long-running
   server. This is a deliberate constraint: a governance layer that required infrastructure would
   not survive contact with "I just want to code." **Three network surfaces are admitted, and none is
   reached unless a person acts** — that property, not a configuration scalar, is what carries this
   constraint (§ Direction *Local-first*, amended 2026-09-07). The **principal** one is the
   **opt-in** backlog backend (`backlog_service_repo`), which reaches GitHub Issues through the
   `gh` CLI; it is off by default, degrades to the markdown backend, and no gate or review verdict
   depends on it. The second is **owner-approved upstream filing** (`file-upstream`), which rides
   the same `gh` seam to the plugin's pinned upstream repo and is therefore reachable **with
   `backlog_service_repo` unset** — its default state files nothing, so a product that never reports
   a bug upstream never opens a socket. The third is the **opt-in stats upload** (`contribute
   --send`), which POSTs coarsened, allowlisted reports to the plugin's pinned collector through
   the stdlib's `urllib`. It is off unless the product's own `project-preferences.md` says `ask` or
   `always`, and a person or the agent runs it; no hook does. None of the three is the whole list — the full one, including one call
   that does run on a hook path, is enumerated in `security-model.md` and `project-state.yaml`'s
   `egress_boundary`.
   Kept as a pointer rather than a second copy, so the two cannot drift.

4. **Coordination is decoupled, idempotent, and fail-closed.** The processes that produce a review
   (coordinator, reviewers, consolidator) are never all alive at once; they communicate through
   files and reconverge through idempotent operations keyed by identity fixed at dispatch. When
   state is incomplete or ambiguous, the system blocks (fail-closed on *authority*), while probes
   that merely inform never block (fail-soft on *advice* — see the Failure Model).

5. **The plugin writes nothing into a repo it governs, except its own version marker and the
   guidance it injects.** All mutable state lives under the product's `.prawduct/` (per-worktree) or
   the clone's shared evidence store (inside `.git`). Governance code and methodology ship in the
   plugin and stay there, with one exception: the unloaded-plugin tripwire, a short SessionStart
   hook in the repo's committed `.claude/settings.json` (`lib/unloaded_tripwire.py`). It has to run
   when the plugin does not load, so it cannot live in the plugin. It only reports, and gates
   nothing. This is what lets a repo commit only a tiny install reference and that one hook.

## Direction

<!-- Ratified norms (2026-07-17). The descriptive Design Intent above motivates these; the entries
     below are their binding form. See docs/norms.md. -->

- **An independent reviewer never mutates the session it reviews — enforced at the mutation site, not by tool-restriction alone.**
  Why: a dispatched subagent does not inherit the coordinator's tool limits, so the invariant must be enforced where mutation happens; this is the load-bearing governance guarantee — without it the reviewed party could quietly rewrite what it is being judged on.
  Status: steady-state. Mechanism: a *bare* `prawduct-hook clear` — the form a reviewer subagent can issue — refuses while a review is active (`critic-begin` … `critic-consolidate`/`critic-end`). A session **boundary** (`--session-start`, the hook's own invocation) is not refused; it retains the marker instead — a live one always, and an expired one whose reviewer roster is complete, because that is a finished review whose findings the Stop hook can still consolidate. Asking whether a review is active is itself pure: the predicate releases nothing, so the two surfaces that meet a marker without forcing share one decision and neither destroys a review as a side effect of answering.
- **Authority fails closed; advice fails soft.**
  Why: anything that produces or consumes a governance *verdict* blocks on incomplete, malformed, or ambiguous state (so governance means something), while anything that merely *informs* degrades to a note (so governance stays bearable) — the split is also an abuse-resistance property: you cannot make a gate pass by feeding it garbage, garbage makes it block.
  Status: steady-state.
  Rulings: none live. **[[regen-views-is-advice]] retired 2026-08-08 — subject removed, recorded here rather than deleted (GD4).** That ruling reconciled this norm against `data-model.md`'s *derived views are never authoritative* for exactly one command, `regen-views`, by giving a view *writer* the fail-soft posture. The derived views are gone and so is the command, so the collision has no case to decide. **The category-level generalisation it produced is kept and promoted out of the ruling, because it never depended on that command:** *a command's failure posture follows what it produces* — this norm's why is that a verdict must not be satisfiable by feeding it garbage, which reaches a command only where a verdict exists to corrupt. Nothing that emits no verdict can attach the fail-closed half. A future view writer needs no new ruling; it inherits that sentence.
- **Local-first: *governance* coordination is process-spawn + atomically-written files + the git object database — no network, no daemon, and the governance runtime carries no third-party dependencies (dev/test tooling excepted). Three network surfaces are admitted, all off unless a person acts and none carrying a governance verdict: an *opt-in backlog backend*, which must degrade to the markdown backend when unconfigured; *owner-approved upstream filing*, which must send nothing without an owner approval of the exact outbound bytes; and the *opt-in stats upload*, which must send nothing unless the product's own preferences opt in (`ask`, approving the exact bytes of each send, or `always`, standing consent) and must carry only values a committed allowlist admits, none of which can express text. **A *surface* here is a path by which a governed product's own content leaves it; that is what the count of three binds. It is not the count of egress *sites*, which is larger and lives in exactly one place — `security-model.md` and `project-state.yaml`'s `egress_boundary` — and which includes calls that carry no product content and are therefore outside this count (`check-released`, operator/CI-invoked; `cmd_stop`'s `gh pr list`, which does run on the Stop hook). Clarified 2026-09-07 alongside the same-day amendment: it states what the count already meant and admits nothing new — a further *surface* remains a fresh decision, not an increment on these.**
  Why: a governance layer that *required* infrastructure would not survive contact with "I just want to code," and a zero-dependency stdlib runtime shrinks the supply-chain surface to prawduct's own code plus git. Both rationales survive, and the property that carries them is **not** that the surfaces are confined to one subsystem — it is that none is ever reached without a person acting. The backlog backend is opt-in per product (`backlog_service_repo` unset ⇒ the markdown backend); upstream filing needs an owner approval per filing, so its default state files nothing and a product that never reports a bug upstream never opens a socket. The stats upload is opt-in per product: a missing, misspelled or unreadable `Stats contribution` row reads as `never`, so a product whose owner never wrote `ask` or `always` never opens that socket. A repo that does none of the three runs exactly the substrate this norm has always described. The zero-dependency half is untouched — `gh` owns the first two surfaces' calls and the stats upload uses the stdlib's `urllib`, so the governance runtime still imports nothing outside the stdlib — and no gate, evidence fact, or review verdict crosses the network on any surface.
  Status: steady-state.
  Amended: 2026-10-03, on the owner's confirmation, 2026-10-03, "yes, with consumer consent", and the owner's condition on the collector the same day, "off by default and consuming repos must affirmatively opt in" (`roi-audit-2026-10-02.md` § Owner decisions; #949, #950), admitting the opt-in stats upload as the third network surface. `[DECISION: admit a third surface, the opt-in stats upload, rather than route contribution through an existing one | this norm's why is that nothing reaches the network unprompted, and the upload holds it by construction: the preference row is the product's own, every unreadable or unrecognised state reads as `never`, and no hook sends. Routing it through `gh` (an issue on a tracker) was rejected in the audit because it attaches the contributor's GitHub identity, which defeats the owner's second goal, "avoid knowing anything about the contributor". The one thing this surface changes is that `gh` no longer owns every network call. The zero-dependency property that sentence served still holds, because `urllib` is stdlib | user can veto/override]`
  Amended: 2026-09-07, owner ruling in-session, admitting owner-approved upstream filing as the second network surface. `[DECISION: widen the admitted network surface from "opt-in backlog storage" to "opt-in backlog storage AND owner-approved upstream filing", rather than gating `file-upstream` on `backlog_service_repo` | this norm's why is that a governance layer requiring infrastructure does not survive contact with "I just want to code" — the load-bearing property is that nothing reaches the network unprompted, which `file-upstream` satisfies through per-filing owner approval rather than through a configuration scalar. The rejected alternative reads as the smaller change and is not: keying a bug-reporting capability on an unrelated storage choice re-introduces exactly the `backlog_service_repo`-keyed fail-open that the filing design's own §5 check-3 amendment removed, and it would leave a product that never adopted the backlog backend unable to report a bug upstream for a reason with no relation to reporting bugs | user can veto/override]` The prior scope sentence claimed the surface was "confined to backlog storage", which `file-upstream` breaks literally — it targets the plugin's pinned upstream repo, not the product's own, so it is reachable with `backlog_service_repo` unset. Naming the surface is the honest resolution; the `Why:` above is repaired to rest on the guarantee that actually holds. No structural characteristic flips: `gh` still owns the credential and the adapter still manages no token.
  Clarified 2026-09-07 (same day, separate act; **ratified by the owner the same day** — the veto was offered and withheld): the statement now distinguishes an admitted *surface* — a path by which a governed product's own content leaves it, which is what the count of two binds — from an enumerated egress *site*, of which there are more, and which keeps its single home in `security-model.md` and `project-state.yaml`'s `egress_boundary`. `[DECISION: state the surface/site distinction in the norm rather than leave the count to be read against a longer inventory | a reader consulting this sentence to decide whether a new call needs an owner ruling could not tell whether `check-released` and `cmd_stop`'s `gh pr list` were exempt non-surfaces, admitted surfaces the count omits, or departures the sentence now forbids | admits nothing new and blesses no code in this bundle — a third SURFACE remains a fresh decision | user can veto/override]` Drafted by the builder rather than by the owner ruling above, which is why it was put up for veto separately: the widening was the owner's, this sentence was not. It is theirs now — the clarification stands on the same authority as the amendment it sits under, and reverting it is an ordinary amendment rather than the withdrawal of an unratified line.
  Amended: 2026-07-21, owner decision at the backlog-service cutover. The original entry declared that any future network surface would be "a characteristic flip, not a quiet addition" — this is that decision, taken deliberately rather than by accretion. Scope narrows from "no network anywhere" to "no network in governance; opt-in network for backlog storage." The dependency is the `gh` CLI, recorded in `project-state.yaml` `design_decisions.infrastructure_dependencies`. No structural characteristic flips: `gh` owns the credential (`~/.config/gh`) and the adapter never manages a token, so `handles_sensitive_data` stays absent.
  Decision: 2026-10-25 (evidence-transport), builder-drafted for the owner's veto — `[DECISION: record prawduct-hook evidence sync (a git fetch and git push of refs/notes/prawduct to the product's own remote, run by /prawduct:pr create|update after the branch push or by a person, never by a hook) as an egress SITE, not a fourth surface, beside plan status --probe-pr's gh pr list against the product's own repo, which runs only behind that flag; and cut critic-consolidate --github-status (a prawduct/critic commit status) from the wave, filed with the ruling it needs | the notes carry the product's own review facts to the product's own remote, so no product content leaves its repository and owner, which is what the surface count binds (Clarified 2026-09-07), and they carry facts rather than a verdict: each clone's gates compute their own verdict from its store, and nothing outside a clone reads the ref as authority — the same class as git-tidy's fetch and push. A commit status is the opposite case, a review verdict published to the host for branch protection to read, which is what the statement's "none carrying a governance verdict" names; admitting it is a ruling on this norm, not a build decision. The sites themselves are enumerated in security-model.md and egress_boundary | user can veto/override]`. The statement is left as ratified.
- **The plugin writes nothing into a governed repo except its own `.prawduct/` state, the shared evidence store, and the files it must reconcile — `.gitignore`, `.claude/settings*.json`, and `CLAUDE.md`'s governance anchor — never framework files.**
  Why: least authority over the machine is what makes running the plugin a safe trust decision and what lets a governed repo commit only a tiny install reference; framework code stays in the plugin, read-only from the repo's perspective. The three reconciled files share one property that the carve-out turns on: each is the *product's own* file, which the plugin edits at a declared seam rather than authors wholesale — `CLAUDE.md` receives the thin `PRAWDUCT:ANCHOR` block and nothing else, exactly as `.gitignore` receives its managed section.
  Status: steady-state.
  Amended: 2026-07-30 — `CLAUDE.md` added to the enumeration. `[DECISION: name CLAUDE.md in the reconciled-files carve-out | the enumeration was incomplete at ratification, not permissive-by-omission: init_product.py has created-or-anchored CLAUDE.md and migrate_plugin.py has edited it in place (_EDIT_IN_PLACE) since before this norm was written, and the governance anchor is what makes plugin-based onboarding work at all. Leaving it unnamed meant the norm read as prohibiting the plugin's own installer, and the sibling 'never implements' norm named it while this one did not — a reader following the trust argument landed in the gap | user can veto/override]` This widens the written enumeration to match long-sanctioned behaviour; it authorizes no new write, and the "never framework files" limit is untouched.
  Decision: 2026-10-14 (agents-md-anchor) — `[DECISION: the anchor seam is now root AGENTS.md's PRAWDUCT:ANCHOR block plus CLAUDE.md's one line @AGENTS.md, read wherever the clause says "CLAUDE.md's governance anchor" | the clause's property still holds — both are the product's own files, edited at a declared seam and nowhere else — and the move is what lets a second agent host (Codex, #928) read the same anchor; deleting CLAUDE.md instead fails open, because a CLAUDE.local.md or a parent CLAUDE.md stops Claude reading AGENTS.md | authority: owner rulings on #942 (2026-09-30) and #928 D-8 (2026-10-10), recorded on those issues; user can veto/override]`. The clause's wording is left as ratified; amending it to name `AGENTS.md` is the owner's act.
  Decision: 2026-10-25 (evidence-transport), builder-drafted for the owner's veto — `[DECISION: read refs/notes/prawduct and the clone's two .git/config keys (the notes fetch refspec in remote.<remote>.fetch, and notes.rewriteRef) as the shared evidence store's class, not a new write into the repo | all three live inside .git beside the store, are never in the work tree or a commit, and carry only the store's own lines or the settings that move them; the keys are written only by evidence configure --apply, which /prawduct:doctor offers and /prawduct:onboard runs, and the notes only by consolidation, the chunk-import writer and evidence sync | user can veto/override]`. The clause's wording is left as ratified.
  Decision: 2026-10-27 (unloaded-tripwire, #1078), builder-drafted for the owner's veto — `[DECISION: read the unloaded-plugin tripwire, a SessionStart hook prawduct merges into the product's committed .claude/settings.json, as a write at the settings seam this clause already names, not as framework code in the repo | the clause's limit is "never framework files", and the hook is one entry in a file the clause lists, edited at a declared seam with every other key kept. What it departs from is the Why's "framework code stays in the plugin": the hook carries a self-contained copy of plugin_activation's install-record rule, because the case it reports on is that the plugin is absent, so it cannot call back into the plugin. It reports and never gates, and the owner opts out by deleting the one SessionStart group whose command starts with `: prawduct-unloaded-tripwire` | user can veto/override]`. The clause's wording is left as ratified.
  Ruling: 2026-10-25 (consumer-digest, #733), **owner-ruled** in session ("1 yes", answering "may the plugin write a product's declared changelog?") — `[DECISION: a product's declared consumer_digest: path is a product-owned file the plugin may write at a declared seam: cut-change-log --apply inserts one new release section and changes no byte outside it, and writes .prawduct/releases/<version>.md beside it | the carve-out's own property holds — the product's own file, edited at a seam it declared, never authored wholesale — and the write needs both the product's opt-in declaration and an operator running the cut; nothing writes it from a hook | authority: owner ruling 2026-10-25, quoted on issue #733 (comment of 2026-10-26T04:51:25Z) and recorded in documentation/issues/733-requirements.md Decision 7]`. The clause's wording is left as ratified.
- **Prawduct is written in Python and must never be specific to Python. Gates and canaries dispatch per *file* by language, never per repo; no gate may assume the governed product shares the runtime's language; and a language with no populated rules is never reported as passed: a gate's record says its checks did not run, and a sweep lists what they did not read. A review need not repeat that on every change.**
  Why: the runtime's implementation language is an accident of the framework, not a property of the products it governs — those are Swift, Rust, C#, C, TypeScript and Python, and they are **routinely polyglot inside one repo** (a large Python service with a TypeScript frontend is the common shape, not the exception), which is what makes a repo-level language flag wrong at the file level and per-file dispatch the only correct granularity. The fail-open clause carries equal weight: a language with no rules currently yields the same output as a language that passed, so Python-specificity is invisible to exactly the person who would otherwise catch it — visibility is what keeps this norm from decaying into aspiration. Scope note: the framework's own `lib/` may of course be Python; this norm governs what gates *assume about the code they inspect*.
  Status: in-transition — LNG-5W8R tracks the migration. Interim rule: new gate code delegates first (below); where prawduct must classify a file itself, it dispatches from a per-suffix table and reports an unknown suffix as **unchecked** rather than passing it. No gate acquires a language-specific parser — suffix matching only. A parser per language, and a syntax-pattern table per language, are both the complexity ratchet this norm exists to prevent.
  Stopgap: renewed 2026-12-03, expires 2027-03-01, replacing the 2026-09-01 stopgap (#732) that lapsed 2026-12-01. The interim rule above stands as a **bounded exception** for the duration. `[DECISION: the per-suffix dispatch interim rule is extended as a bounded exception until 2027-03-01 | the interim rule still holds the line this norm defends: new gate code delegates, an unknown suffix is reported out of remit rather than passed, and no gate has acquired a language parser. What is stalled is the enumeration sweep of existing sites, a multi-chunk plan rather than a fix, though it moved twice under the last bound (#561 discharged the gitstate suffix table 2026-10-21; #682 split out-of-remit files from judged ones 2026-11-11). Its sharpest remaining site, `verify-coverage` closing on `ok:` when it judged no changed file, is pulled forward as its own work rather than waiting on the sweep | user can veto/override]` Owner ruling, 2026-12-03 (`.prawduct/owner-rulings.md`). Clock: the `expires 2027-03-01` bound above, machine-read by `norm_probes._expired_stopgaps`, which raises the stall advisory once it passes. LNG-5W8R also carries it as prose.
  Amended 2026-12-02 (owner ruling, `.prawduct/owner-rulings.md`): the unchecked clause no longer requires a review line on every change. The determinism detector's "unchecked" line for test files in languages without rules reached every non-Python product's reviews, which could do nothing with it. Visibility is kept where it is read: the review record answers no count rather than zero, and the janitor's `determinism-scan` lists the files.
  Decision: `[DECISION: adopt per-file language dispatch as binding, with an unpopulated language reported unchecked rather than passed | the norm's why is that governed products are Swift/Rust/C#/C/TS and routinely polyglot, so a repo-level language assumption is wrong at the file level; the unchecked clause is what stops the norm decaying, since a silent no-op and a clean pass are indistinguishable at the output | user can veto/override]` Owner decision, 2026-07-29, stated directly ("we cannot let prawduct drift into being python-specific, even if we use python to drive the framework").
  Retroactivity: migrate: LNG-5W8R — inventory 2026-07-29, **partial by declaration, not exhaustive**. Confirmed compliant: `gates.py`, `coverage_algebra.py` (no language literals; path-based). Confirmed violating: `compliance.py` (`_is_dependency_file`, `_check_broad_exceptions`; `_is_test_file` left with the code-without-tests check, deleted 2026-09-30 under LNG-5W8R); `plugin/bin/test-reference-verify` (`_PY_SYMBOL_RE`, `_is_python_file` — it feeds `verify-coverage`, a **BLOCKING** Goal 1 check; since #682, 2026-11-11, the check names the files it could not read and does not gate on them, so their pass is no longer silent, and the residual, a closing `ok:` line when no changed file was judged, was pulled forward 2026-12-03); ~~`gitstate.py` `_PRODUCT_CODE_SUFFIXES`~~ — **discharged 2026-10-21 (#561)**: `_has_product_code` now classifies by exclusion and the allowlist is deleted; ~~`release_verification.py`~~ — **discharged 2026-08-04**, both grounds, before the module's first release. `_VERSION_FILES` was a prawduct-layout table and `_version_from`'s `toml` branch a hand-rolled parser for one language's manifest format — the "no gate acquires a language-specific parser" clause exactly. Products now declare `release_version_files:` (path + format + key path), which is the remedy as owner-ruled — **declaration** rather than broader parsing — and the TOML read **delegates to stdlib `tomllib`** per this norm's own interim rule ("new gate code delegates first"), so the parser was deleted rather than taught about tables. The layout table survives only as an explicitly-labelled fallback *guess* that cannot produce a failure. ~~`audit_learnings_cmd.py` `run_sentinel`~~ — **discharged 2026-08-26**, and it is the warning the "not closed until the sweep runs" sentence below was written for: found by triaging an upstream bug report, not by the inventory. It hardcoded `sys.executable -m pytest`, so in any non-Python product the learnings sentinel mechanism was inert *and* reported green tests as failing — and because a failing sentinel argues for retiring the rule it guards, the fail-open clause was inverted into something worse than silence: a gate arguing *against* a live rule on evidence it never gathered. Remedied by **declaration** on the `release_verification.py` precedent, and **as owner-ruled** (2026-08-26, stated directly: *"NEVER python specific, never requiring a specific implementation of testing or anything else. We provide absolute business requirements, consuming repos decide the best way to implement for their project"*) — products declare `sentinel_command:` with a `{sentinel}` placeholder — and the ungradeable case now reports **ungraded**, distinct from failed, exactly as this norm's fail-visible clause requires. No default survives: a pytest fallback would be the same violation wearing a default's clothes. That the fallback was deleted outright rather than held through a deprecation window is recorded where the clause it departs from lives — `api-contract.md` § Direction, case law [[inert-retention-cannot-be-extended-across-norms]]. Kept in this list, struck rather than removed: the enumeration is the migration's record, and a reader checking whether a named site was ever addressed needs the answer, not a gap. Completing this enumeration is LNG-5W8R's first acceptance criterion — an earlier revision of this line claimed `compliance.py` held *every* violation, which was false, and no reader should treat this list as closed until that sweep runs.
- **Prawduct guides and reviews; it never implements. It writes no product code, no config, and no tooling — a best practice enters as a *requirement* captured at discovery, Claude Code implements it, and the Critic blocks on a requirement that went unimplemented. The same line one level down: prawduct never re-implements what a product's own tooling already does. A bare-except check belongs to ruff or clippy, not to a prawduct gate.**
  Why: the framework's whole leverage is judgment about *what should be true*, delivered through artifacts and review. The moment it authors the thing it judges, it is both builder and reviewer and the independence that makes its verdicts worth anything is gone — the same reason the reviewer may not mutate the session it reviews, applied to the framework as a whole. The tooling corollary is that error one level down: a check prawduct writes to duplicate a linter is a worse version, maintained by non-specialists, that must be re-derived for every language the framework meets — while the ecosystem's own tool is both better and language-agnostic for free (prawduct never needs to know Swift's syntax because SwiftLint does). **The enforcement chain needs no new machinery downstream of discovery**: the Enforcement table already assigns each preference to Test/Linter/Critic, and an unimplemented requirement is already a blocking Goal 2 finding, so an iOS product whose requirements name SwiftLint and which ships without `.swiftlint.yml` is caught today. What *is* missing sits upstream, in discovery itself: `discovery.md` captures "testing, tooling, code style" preferences generally but never asks, per ecosystem present, which checker is standard — and with no captured requirement there is nothing for Goal 2 to enforce. LNG-5W8R carries that one gap.
  Scope: this norm governs prawduct-the-framework's relationship to the products it governs. Prawduct-the-product — this repo — is a product like any other and is built normally; writing Python here is not a departure. Owner ruling, 2026-07-29: conflating the two is a category error, and it is pre-decided at the category level so the next reader does not re-derive it.
  Rulings: [[credential-floor-at-the-pr-gate]] — **owner ruling, 2026-11-11 (#1129): a refusal on a credential-shaped line a PR adds is in-bounds, as a bounded exception to the tooling corollary.** `check-pr-hygiene` reads the lines a branch adds against the one credential denylist the plugin already keeps for its own output (`backlog.transport`), and refuses the PR on a match that carries no waiver. A secret scanner owns this rule where a product has one, so the check overlaps what the corollary forbids. The corollary's why is that a re-implemented linter rule is a worse copy that must be re-derived for every language; this check reads no language, adds no pattern list of its own, and guards the one PR mistake that cannot be undone once pushed. Put to the owner with the alternative (drop it and leave secrets to each product's scanner) and answered "yes to both of your recommendations" (`.prawduct/owner-rulings.md`). **Scope of the exception:** credential shapes on added lines, from that one denylist. It licenses no other content check at the PR gate: a debug-statement, TODO or commented-out-code check is a linter's rule and stays unwritten under the interim rule below. Category-level: a floor that is language-agnostic, reuses a list the plugin already owns, and refuses only the irreversible is not the re-implementation this norm forbids; anything a language's own tooling would have to be taught is.
  Status: in-transition — LNG-5W8R retires the two `compliance.py` checks that violate the corollary, and configures ruff for prawduct itself first so nothing is lost. Interim rule: a new check that duplicates an existing linter rule is not written — capture the toolchain standard as a requirement instead.
  Stopgap: renewed 2026-12-03, expires 2027-03-01, replacing the 2026-09-01 stopgap (#732) that lapsed 2026-12-01. The interim rule above stands as a **bounded exception** for the duration. `[DECISION: the no-new-duplicate-checks interim rule is extended as a bounded exception until 2027-03-01 | the corollary's live edge is new checks, and the interim rule still closes it, so the framework is not accumulating the re-implementations this norm forbids. Check 1 was retired 2026-09-30 (#938). Check 3, the broad-except scan, cannot honestly be retired before ruff gates prawduct itself, or coverage is lost rather than delegated, and that waits on migrating the broad-except waiver pragmas to ruff's form (#742) | user can veto/override]` Owner ruling, 2026-12-03 (`.prawduct/owner-rulings.md`). Clock: the `expires 2027-03-01` bound above, machine-read by `norm_probes._expired_stopgaps`; LNG-5W8R also carries it as prose.
  Decision: `[DECISION: prawduct never writes product code, config or tooling; best practices are enforced as requirements through review, and prawduct never re-implements a rule an ecosystem's own tooling owns | the norm's why is that authoring what it judges makes prawduct both builder and reviewer, collapsing the independence its verdicts rest on — the same reason a reviewer may not mutate the session it reviews; the tooling corollary is that error one level down, and it is what the per-language ratchet grows from | user can veto/override]` Owner decision, 2026-07-29, stated directly ("Prawduct is *never* responsible for writing code… it's a framework that helps guide Claude Code to build better applications"), rejecting a provisioning design drafted earlier the same session.
  Retroactivity: migrate: LNG-5W8R — violating sites are `compliance.py` checks 1 and 3 (a re-implemented linter rule, and a re-implemented coverage judgment Goal 1 already owns). Explicitly **not** violations, because they are prawduct's own state and reconciled config rather than product code: everything the reconciled-files carve-out above enumerates, `CLAUDE.md` included — `init_product.py` creates-or-anchors it and `migrate_plugin.py` edits it in place (`_EDIT_IN_PLACE`). That carve-out is the enumeration's one home and this line stopped restating it on 2026-08-02: two enumerations in one document is the shape that let the 2026-07-30 amendment land in the norm and miss its copies elsewhere.

- **Goals and verification bind; prescribed method is advice.** A governing artifact says what must be true and how it will be checked, and those bind. Where it also prescribes *how* — a chunk's `Deliverables`, a named call site or file, a skill's ordering of steps — that is the author's best guess, made before the code was read, and a builder who finds a better route **takes it and records why** rather than conforming to a guess. Verification structure is not method and is untouched by this: independent review, mutation-proof, mechanical enumeration, and the gates all bind exactly as before, because they constrain the *output contract* rather than the route to it. Neither are the load-bearing invariants stated elsewhere in this section — reviewer non-mutation, authority-fails-closed, least-authority writes — which state what must be true, not how to get there.
  Why: the framework's leverage is accumulated judgment — learnings, artifacts, ratified norms — delivered to a model capable of reasoning from it, not a script for that model to execute. A method prescription written before the code was read carries the full authority of a spec while being a guess, and the builder standing at the call site routinely holds better information than the plan's author did. **Measured, not asserted:** on `learnings-firing` (2026-07-31), three chunk-level prescriptions were wrong — a delivery site that was structurally inert, a test file that does not exist, and a deliverable that was decorative because the constant it named was dead code — while every goal-level statement (Problem, Success, acceptance criteria) held. Faithful conformance would have produced strictly worse work in all three. The converse held in the same session, which is why the split is not simply "fewer constraints": mutation-proving caught two tests the builder was confident about and wrong about, and the mechanical `governed-by-gap` enumeration found 22 gaps across 8 plans. **A constraint earns its keep when it catches what the builder is structurally blind to; it costs more than it is worth when it prescribes a route the builder can derive better in context.**
  Scope: applies to prawduct's own artifacts and skills *and* to the products it governs — the owner's call was to loosen globally rather than gate it behind a preference, on the reasoning that a capable model working to goals beats one following a procedure, and that where the bet is wrong the cost is a recoverable miss rather than a silent one. It does **not** license skipping verification, dropping a requirement, or departing from a norm without the recorded decision this document already requires: a better route is still a route to the same stated goal, and Principle 2 (Complete Delivery) is unchanged.
  Decision: `[DECISION: prescribed method in governing artifacts is advisory; goals, acceptance criteria and verification structure bind | the framework's leverage is accumulated judgment delivered to a capable reasoner, not a script — and a prescription authored before the code was read has spec authority with guess reliability, which this session demonstrated three times in one plan; the carve-out for verification structure is what keeps this from being "fewer constraints," since the same session showed mechanical checks catching what judgment missed | user can veto/override]` Owner decision, 2026-07-31, stated directly ("I think it's ok for you to change specs unilaterally… if the change proves positive, it's a win. if it's negative, we learn… we may be over-constraining models here… models usually get better results working to goals versus prescriptive processes").
  Retroactivity: migrate: #341 — completed 2026-09-28 by W4 of the Opus 5.5 prompt audit (`.prawduct/artifacts/opus-55-prompt-audit-2026-09.md`); #341 closes when W4 merges. The enumeration ended at three sites, all phrasing that authors copy rather than a defect in the file: `methodology/planning.md`'s chunk-shape block, now advice with one firm limit (one Critic pass) and the sentence "a builder who finds a better route takes it and records why"; its artifact-phase choreography and between-phase self-review, now one dependency-order sentence; and `templates/build-plan.md`'s worked-example `Deliverables:` lines, now stating what a chunk delivers, with a path backticked only when that file existing is itself the requirement. No residual sites. Explicitly **not** violations, and not to be relaxed by a later reader working from this line: `methodology/building.md`'s read-this-first instruction (knowledge delivery, not method), every `## Direction` invariant in this file, the Critic and PR gates, and the commit/merge conventions in `CLAUDE.md`.

- **Every fact has one home; every other mention is a reference to it.** A fact is anything checkable that can change — a number, a behaviour claim, a path, a rule statement, a schema. Its home is the place closest to the mechanism that owns it. Elsewhere: cite the symbol, the heading, or the command that yields it. Never restate it. **If changing a fact requires editing N places, N−1 of them are already wrong** — the only question is when someone notices. **A fact is the whole predicate, not a token inside it:** sharing a constant shares *syntax*; sharing the constant AND the reader that feeds it is what shares the *definition*.
  Why: coherence findings are the largest category the Critic produces and nearly all of them are one fact, copied, drifting — 9 of 23 on the changeset that prompted this norm. Correcting every copy is the wrong repair: it restores agreement and preserves the duplication that will break it again. The norm reframes the review question from *"do these agree?"* to *"why are there two?"*, and the fix from *update both* to *delete one*. This repo had already invented the rule four times for four fact types without stating it once — `LAST_MEASURED_TOKENS` ("do not keep a prose copy of a figure a mechanism can own"), `record_lint`'s `suite-total-claim`, learning 322 ("cite the command, never the digits"), and the `governed_by:` pointer table ("the statement lives in each artifact; this table is the index"). `data-model.md`'s **derived views never authoritative** is this same rule scoped to the evidence store; this is its general form.
  Scope: prawduct's own artifacts, code, comments and tests, *and* the products it governs. Not a ban on repetition for emphasis — a ban on a second **authoritative** statement. Quoting a fact and naming its home is a reference; restating it so a reader could act on the copy alone is a second home. **An index entry is a name, not a copy** — the `project-preferences.md` norm table carries a short title per norm and points at the artifact, which is a handle; the first draft of this norm's own row instead paraphrased the whole statement, which was a second home, caught on the day it shipped and shortened to a title. That is the line: a reader who can act on your text without following the pointer is holding a copy. **The granularity clause binds, and it is the harder half, because importing a symbol LOOKS like compliance.** Worked counter-example (2026-08-11): `record_lint._norm_field_re` imported `norm_probes._FIELD_MARKER_RE` *specifically* so two definitions of a norm entry could not drift, and its docstring asserted they "cannot drift apart on an edit". They drifted on the first edit — one module stripped blockquote markers before matching and the other walked raw text, so the byte-identical regex answered **differently on identical input**, and a quoted registry counted N entries in one module and 0 in the other. The shared symbol read as proof of agreement, which makes this failure worse than two frank copies: nobody re-checks a fact with one home. **So the test is not "did I import it" but "does the shared thing include the INPUT"** — a caller sharing a matcher must also share the normalization that feeds it, or move both behind one handle that returns them together.
  Status: in-transition — GOV-2R8K tracks the sweep.
  Stopgap: renewed 2026-12-03, expires 2027-03-01, replacing the 2026-09-01 stopgap (#732) that lapsed 2026-12-01. `[DECISION: the not-yet-enumerated GOV-2R8K retroactivity is recorded as a bounded exception until 2027-03-01 | this norm's Enforcement row is Critic-judgment-only, so it binds every review today whether or not the sweep is finished, and the sweep buys back-catalogue coverage rather than forward authority. Its prose half shipped (#926); the remainder stalled because its requirements never reached develop, and they are restored there alongside this renewal (`documentation/one-home-per-fact-requirements.md`), so the sweep has something to be planned from | user can veto/override]` Owner ruling, 2026-12-03 (`.prawduct/owner-rulings.md`). Clock: the `expires 2027-03-01` bound above, machine-read by `norm_probes._expired_stopgaps`; GOV-2R8K also carries it as prose.
  Decision: `[DECISION: one home per fact, everything else by reference | 40% of one review's findings were copies drifting, and the repair I applied (correct all four copies) preserved the defect; the rule already existed four times for four fact types, which is the upleveling failure this plan is about | user can veto/override]` Owner decision, 2026-07-31 ("we should have one source of truth for any fact, everything else by reference. we should enforce that on consuming repos").
  Decision: `[DECISION: a fact is the whole predicate — sharing a constant shares syntax, sharing the constant AND the reader that feeds it shares the definition | the norm was FOLLOWED (one home, imported symbol) and still produced two answers, because a token-level reading satisfies its letter; the shared symbol then reads as proof of agreement, so nobody re-checks it | user can veto/override]` Owner amendment, 2026-08-11 (#643), on the branch whose own code the stricter reading had already been fixed to (`b0a96583`) — the norm tightened against the code, not the code blessed by the norm. Case that produced it: [[one-home-is-the-predicate-not-the-token]]. **This DOES forbid something previously permitted**, and the earlier draft of this line wrongly claimed otherwise. Sharing a constant while leaving its input unshared satisfied the norm as written and does not now; #643's own problem statement says so ("any product following the norm as written will share a constant and believe the job is done"), and this branch is the proof. The patch-release argument does not rest on the amendment being toothless — it rests on the amendment being small, its only known violating site being already fixed, and — the half that matters for governed products rather than this tree — this norm's Enforcement row being Critic-judgment-only (GOV-2R8K records why: the question has no reliable mechanical hook for prose). No consumer's gates change behaviour on upgrade; what changes is what a reviewer asks.
  Decision: `[DECISION: a rule whose readers load DISJOINT payloads may carry one statement per carrier, provided a construction pins their agreement | the norm's why is that N copies means N−1 are already wrong and nobody notices; a pinned map removes the second half — the copies cannot disagree without a test going red — while a single home would put the rule behind a pointer the reviewer is forbidden to follow, which is not one home but zero for half its audience | user can veto/override]` Recorded 2026-08-20 at the CATEGORY level, because the edge had already been decided twice case-by-case (`RESOLUTION_IS_A_CLAIM_DIRECTIVE`, `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`) and a third case still re-derived it from scratch against four constraints — which is the cost this norm's own rationale predicts for an unstated rule. Scope of the exception, and it is narrow: the carriers' audiences must be disjoint (a reader who could open the other carrier has a pointer available and takes it), and the construction must fail when they disagree — `tests/test_prose_severity_ceiling.py` and `tests/test_finding_scope_rule.py` are the two worked examples. Absent that pin this is an ordinary second home and the norm applies unchanged.
  Retroactivity: migrate: GOV-2R8K — **not yet enumerated.** **A THIRD KIND, added 2026-08-11 with the granularity amendment and stated here rather than discovered mid-pass — GOV-2R8K's own practice:** a *shared symbol with an unshared reader* — two call sites importing one constant but normalizing their input differently. **What separates it from the copied-derivation kind is not invisibility** — GOV-2R8K already records that a derivation has no shared string and a prose sweep walks straight past it, so both evade text search. It is that **a shared symbol reads as proof of agreement**: the norm's operative review question is *why are there two?*, and a shared symbol answers it in the negative by presenting one site. A copied derivation at least presents N sites for that question to land on — though a reviewer may not recognize them as one predicate, so the difference is degree, not kind, on the review axis. It survived this branch's own chunk review on exactly that reading (a commit message asserting `record_lint` "needs to know nothing about blockquotes" because the regex bytes matched) and was caught only at the cumulative, by two reviewers independently. Known site: `record_lint._norm_field_re` / `norm_probes._FIELD_MARKER_RE`, fixed in `b0a96583`. Known duplications from the review that prompted this: the restamp claim (4 copies), "sentinel tracker" (2), the empty-pointer promise (3), `changes_referenced`-means-judged-code (3). Enumerating the rest is the item's first acceptance criterion.

## Process Topology — "monolith with workers"

The **monolith** is a single long-lived Claude Code session. The **workers** are short-lived: hook
processes the harness spawns on lifecycle events, and reviewer subagents the session dispatches.

```
Claude Code harness (external)
  │  fires lifecycle hooks (python3, one process per event); backgrounds Agent subagents
  ├─ SessionStart  → identity/version banner · guidance digest (injected as context)
  │                → briefing (every source) · session reset (boundary sources only)
  ├─ Stop          → governance gates (Critic coverage + reflection) + consolidation backstop
  └─ SubagentStop  → (scoped to critic-reviewer) consolidate when all reviewers reported
  │
  ▼
Main Claude session  (the monolith / coordinator of work)
  │  invokes /prawduct:critic → forked context (own tool allow-list)
  ▼
Critic coordinator  (forked skill context)
  │  small change  → reviews itself, single-pass
  │  risk surface / 12+ judgeable (static not counted) → dispatches worker subagents, then STOPS
  ▼
critic-reviewer subagents (parallel workers, read-only + Write-partial only)
  │  each writes exactly one partial findings file
  ▼
critic-consolidate  (deterministic code — not a process of its own)
      runs from whichever trigger fires first: SubagentStop, the single-pass fork inline,
      or the Stop-hook backstop — all idempotent
```

The coordinator and reviewers are separate agent contexts; the hooks are separate OS processes.
`critic-consolidate` is code run inside whichever process invokes it.

## The Critic Data Plane

The flagship multi-process flow, and the clearest expression of invariant 1.

- **`critic-begin` (code).** Captures the working tree into the shared git object DB via a
  *temporary* index (never touching the session's real index or working tree), derives the review
  interval and reviewer roster from git + mode in code, and writes the dispatch manifest and the
  active-review marker. The manifest is the contract: it names the exact tree interval and roster a
  review will attest. It also carries `record_lint` — the deterministic record checks (`lib/record_lint.py`)
  answered here so no reviewer re-derives them. They never refuse a dispatch; consolidation rates each
  result into the review at the severity `record_lint.SEVERITY` assigns for the review's stage
  (`record_lint_partial`), so a blocking one gates as a finding of the review that carried it, and
  their per-check counts ride into the review fact so the control's own yield is a query rather than
  an argument. Not every check's subject is a record: the test-scope and test-clock checks
  (`lib/determinism_lint.py`) read the changed test files and package `__init__.py` files, and ride here for
  the one severity table and the one delivery. Cost is proportional to the diff, not the
  repo: line-scoped checks read one `git diff --unified=0` over the changed records and see only
  added lines. The repo-wide checks: `retired-claim-survives`, because a retired claim's
  survivors are by definition text the diff did not touch; it pays one `git grep -l` plus a read of
  the files that grep names, and nothing in a repo that declares no `Retires:` phrase.
  `late-requirement-record` pays the same shape (one `git grep -l` for `## Late requirements`, a
  read of the files it names) to check an added record's id product-wide, and nothing when the diff
  added no record. The test-scope arm lists both trees' file names (never their contents) and reads
  only the changed test files and package `__init__.py` files at both trees, and pays nothing when the
  change touches neither. It also **hands the reviewer the rules its payload cannot carry** — the dispatch
  directives (`critic_consolidate`'s `FINDING_SCOPE_DIRECTIVE`, `VERIFY_RATES_BLOCKING_ONLY_DIRECTIVE`,
  `RESOLUTION_IS_A_CLAIM_DIRECTIVE`), printed per mode. They are instruction text, never data: no
  gate reads them, and a mode's total load — payload file plus whatever its dispatch prints — is
  what the unit-cost norm governs and what `tests/test_finding_scope_rule.py` meters.
- **Reviewers write partials (model judgment as content).** Single-pass: the fork writes one
  partial. Coordinator: each worker writes exactly the two paths the manifest's `rendezvous`
  records for its role — its started marker and its partial — and nothing else. Every partial is
  schema-validated, and declares the `dispatch_id` of the review that dispatched it, so a
  straggler from an abandoned review cannot satisfy a roster it never reviewed.
- **`critic-consolidate` (code).** Reads the manifest, collects the partials, and **fails closed**
  on any gap (missing role, wrong reviewed-commit, malformed partial → no fact). On success it
  appends the review fact (and any resolution facts) to the evidence store, regenerates the derived
  findings view, anchors a telemetry event, clears the marker, and removes the partials.
- **A review that never consolidates is archived, not deleted — and the archive is addressable.**
  A dispatch sweeping leftovers, and `critic-discard` clearing a stranded roster, both move the
  manifest + partials to `.prawduct/.critic-partials-archive/<review-id>/` (newest three kept).
  `critic-restore <review-id>` copies a set back so it consolidates **as itself**. That inverse is
  only sound because partials carry review identity: the recovery it replaces copied one review's
  partials into another's directory, which succeeded precisely because a partial was bound to a
  commit rather than to a review, and therefore recorded findings under the wrong review's id.
  Restoring the manifest alongside the partials is what makes the round trip lossless.

**Why consolidation is decoupled from dispatch.** The harness backgrounds dispatched subagents, so
the coordinator cannot reliably resume to aggregate. Instead, consolidation runs from three
independent triggers — the per-reviewer `SubagentStop` hook, the single-pass fork
inline, and the Stop-hook backstop — so the review lands regardless of which fires. **"Exactly once"
holds for the review *fact*, not for every output:** the fact is idempotent by `(kind, id)`, while the
governance-ledger anchor is replay-closed by `ledger.review_event_exists` and merely overlap-narrowed
(read-then-write, no lock). A concurrent overlap can still anchor twice — observed live 2026-07-29 —
and mandating concurrent coordinator dispatch made that path more reachable, not less. Residual:
CRT-8L3Q.

## Worktree & Distribution Model

"**Tree-keyed**" carries two distinct meanings; both are intentional.

- **Facts are keyed by git *tree SHA*, not by branch or commit.** A verbatim commit preserves its
  tree, so a review recorded before commit still vouches for the eventual commit from any checkout.
  Gates answer coverage by *composition over trees*: a squash-merge (same tree) stays covered, and a
  rebase or amend (new tree) opens a coverage gap that composition alone cannot close. This is what
  makes governance survive normal git workflows instead of fighting them. Both review gates close one
  case of that gap by a separate *computed* route rather than by composition — a base advance (merge
  or rebase) that leaves the branch's own diff byte-identical transfers its coverage, subject to a
  suite run that has met the tree that gate vouches for (decided by `gates.base_advance_transfer`
  over `coverage.diagnose_base_advance_transfer`). Only the authority paths record a grant; the
  session-start briefing reads the same verdict as advice and writes nothing. The release's
  boundary-coverage op reads the PR gate's recorded grant (`gates.recorded_transfer_grant`) and
  re-decides only when none is recorded in its clone.
- **The evidence store is shared across all worktrees of a clone**, because it lives inside the
  shared `.git` common dir. Every worktree appends to and reads the same log, so review coverage
  composes across worktrees. The store itself never leaves its clone; its verdict-bearing kinds
  (`review`, `resolution`, `chunk-imported`, `chunk-retracted`) also ride `refs/notes/prawduct` as notes on the
  commit each fact anchors to. `/prawduct:pr create|update` pushes that ref with the branch
  (`evidence sync`), session start ingests the branch's notes, and another clone then composes
  the same verdict from the same facts — wherever it holds the trees they name. A review of an
  uncommitted tree travels as a fact, but reads as a gap in a clone without that tree.

**Session/gate state is per-worktree**, deliberately, so parallel worktree agents don't clobber each
other's session markers. The resolver pins governance reads and writes to the session's active
worktree. The split is the design: *shared* where coverage must compose (the evidence store),
*local* where sessions must stay isolated (session markers). Readers fail safe toward more gating
when the two disagree.

**Distribution.** Prawduct ships as a Claude Code plugin (skills, hooks, methodology, the
`prawduct-hook` CLI). A governed repo commits an install *reference* and one SessionStart hook
beside it in `.claude/settings.json`: the unloaded-plugin tripwire, which says when the plugin
did not load. Every other piece of framework code lives in the plugin root and is read-only from
the repo's perspective. The one legacy exception — the 1.x
file-sync file registry — exists now only so migration can *remove* committed framework copies;
the plugin no longer places them.

## Concurrency Model

- **Races are avoided by construction wherever a design choice can avoid them.** Parallel reviewers
  each write a distinct partial file; a deterministic merge unions them. No *governance* state is a
  shared mutable file two writers contend on.
- **The one exception is the backlog cache, and it is a lock-based design on purpose.** The optional
  SQLite read-through store (`<git-common-dir>/prawduct/backlog-cache.sqlite3`) *is* a shared
  mutable file that several agents across several worktrees write concurrently, resolved by WAL plus
  a busy timeout rather than by partitioning. Construction cannot avoid it here: the store's value
  is that every worktree of a clone shares one cache, and a per-writer file would be a per-writer
  cache. It is safe to make the exception precisely because it holds **no governance verdict** — it
  is derived, gitignored, and rebuildable from the provider, so the worst outcome of a lost race is
  a re-fetch. A shared-mutable *authority* store would still be forbidden.
- **Idempotency absorbs the multi-trigger race.** The review's identity is fixed at dispatch, and
  every append is existence-guarded, so the three consolidation triggers collapse to exactly one
  fact — every repeat is a clean no-op.
- **Atomic writes everywhere.** All `.prawduct/` state files are written tmp-sibling-then-rename, so
  a reader sees old-or-new, never a torn prefix. Append-only stores use a single append-mode write
  syscall so concurrent whole-line appends from multiple worktrees interleave cleanly. Read paths
  self-heal a torn tail line rather than trusting it.
- **In-flight vs. abandoned.** When the Stop gate sees an active-review marker, it distinguishes
  "reviewers still running" (defer) from "review abandoned" (self-heal or block) by consulting the
  harness's background-task state — and fails closed on any ambiguity.

## Persistence Boundaries

| Tier | Where | Holds | Sharing |
|------|-------|-------|---------|
| Ledger (source of truth) | `<git-common-dir>/prawduct/` (inside `.git`) | evidence facts | shared by all worktrees of a clone; never committed |
| Ledger transport (copies, never truth) | `refs/notes/prawduct` (inside `.git`), plus its fetch refspec and `notes.rewriteRef` in the clone's `.git/config` | the store lines of every `review`, `resolution`, `chunk-imported` and `chunk-retracted` fact, as notes on each fact's anchor commit. A receiving clone ingests them into its own ledger, deduplicated by fact id; gates read only the ledger | per clone until pushed — `/prawduct:pr create\|update` runs `evidence sync` (fetch, merge, reconcile, ingest, push) against the product's own remote; the config keys are written only by `evidence configure --apply`; never committed |
| Local-only undo | `<git-common-dir>/prawduct/learnings-backup/<UTC stamp>/` (inside `.git`) | the byte-verified copy of a legacy learnings corpus that `learnings-migrate --local` deleted — for a repo that keeps its learnings out of git, the **only** copy, since no commit holds it. Never read by prawduct; an operator restores from it by hand | shared by all worktrees of a clone (the common dir survives `git worktree remove`); never committed |
| Derived cache (never truth) | `<git-common-dir>/prawduct/` (inside `.git`) | the optional backlog read-through store and the briefing-counts snapshot — **the same directory as the ledger above, and a different tier**: the provider is the home of every fact here, nothing originates, and a drop-and-rebuild is the mechanical proof of it. Discarded on any schema mismatch rather than migrated | shared by all worktrees of a clone; never committed |
| Session/gate state | `.prawduct/.*` (gitignored) | markers, partials, caches, session baselines, advisories | per-worktree |
| Committed product state | `.prawduct/` (tracked) | project-state, learnings, artifacts, change log, build plan — **and `backlog.md` only while a product is pre-cutover** | shared via git, owned by the product |
| Backlog, post-cutover | GitHub Issues on `backlog_service_repo` | the live backlog, reached through the `gh` CLI (channel 5) | owned by the target repo; `.prawduct/backlog.md` becomes **frozen history** and is no longer read as live state |
| Plugin (distributed) | `plugin/` in the prawduct repo; the plugin root once installed | skills, hooks, methodology, CLI, templates | read-only; never placed into a repo |
| Framework docs (this repo) | `documentation/` (tracked) | long-form requirements, PRDs, research, and the migration guide — human-facing working docs, framework-repo only (distinct from the plugin-bundled `docs/` reference) | committed to the framework repo |
| Upstream bug intake (this repo) | GitHub Issues on this repo | bug reports products file about prawduct itself. `/prawduct:report-bug` files them as issues through the backlog adapter's `file-upstream`, and `untriaged-upstream-reports` counts the open prefixed ones nobody has staged. Triage happens on the issue — it is already the durable record. The `incoming-bugs/` drop-box that preceded this retired with the repoint (2026-09-08); reports written before it are untracked files on one machine, with no channel behind them | issues are public and permanent, which is what the filing side's per-report owner approval exists for |
| CI (this repo) | the owner's self-hosted CI, and `.github/workflows/` (tracked) | the suite on every push to a branch and on a pull request whose merge result is not its head's tree, on the owner's self-hosted CI; a pull request from a fork on GitHub (`tests.yml`, no secret; `documentation/running-tests.md` § In CI); `check-released` on a tag push, and on the `workflow_dispatch` the release runbooks issue — which is the route that fires on the release path, since the tag is created through the Releases API and so emits no push. Framework-repo only — it governs prawduct's own code, is never copied into a governed product, and never publishes a release | committed to the framework repo |
| Test-pool image (this repo) | `docker/` (tracked) | the container image Testament's runners execute the suite in, named by `.testament.toml`'s `[image]`. It mirrors what CI gives the suite (git, `python3` on the minimal hook PATH, `uv` for the `dev` extra) so a pool run and a CI run test the same thing. Framework-repo only, and not a deployment surface: prawduct ships as a plugin, never as an image | committed to the framework repo |

### What counts as a session boundary

Session/gate state is scoped to a *session*, so the definition of where one ends is load-bearing for
every gate that reads it. Claude Code fires `SessionStart` with five sources, and they divide on one
question — **was the transcript restored?**

| | Sources | What the hook does |
|---|---|---|
| **Boundary** | `startup`, `clear` | orientation **+** the reset (generate the handoff, consume the forward notes, archive the reflection, delete `.gates-waived`, re-capture the three session anchors) **+** the two boundary-dependent readers below |
| **Continuation** | `resume`, `compact`, `fork` | orientation **only**: briefing, advisories, session-file untracking, the state-size and preferences checks, the subagent briefing |

Statements sort into **three** categories, not two — the middle one is the easy mistake:

1. **Destructive boundary acts** — they delete or overwrite session-scoped evidence.
2. **Boundary-dependent readers** — they destroy nothing, but *interpret* session state as belonging
   to a session that has **finished**. Two qualify: the critic-active marker sweep (it may delete a
   marker once its writer's process is judged gone — the first of the two questions it asks) and the previous-session gate check (it
   reads `.session-reflected`/`.gates-waived`/the change baseline and reports them as a completed
   session's record). Both are boundary-only. However read-only such a statement looks, it is not
   orientation — and sorting purely on "does it destroy evidence" puts it in the wrong column, which
   is exactly what the first cut of this split did.

   **The marker sweep is scoped a second time, inside this column, and the reason generalises.** The
   table's question is *was the transcript restored?*; the sweep's is *is the dispatching process
   gone?* The two come apart at `clear`, which discards the transcript **without** ending the
   process — so a review subagent dispatched before it may still be running. (They also come apart
   at `resume`, in the safe direction: the resumed session's dispatcher is typically gone, so a
   sweep would be licensed where the table forbids one.) The sweep therefore fires at a boundary
   only on a marker that has already failed the 30-minute TTL — necessary, and on its own not
   sufficient: the TTL answers *is the dispatching process gone*, and the reviewer roster answers
   *is there anything left to finish*, so a complete roster is retained at any age rather than
   swept (the age test alone would discard exactly the finished review the Stop hook self-heals
   from). A sweep that does fire says so, naming the review it ended, because the act destroys the
   only handle any later gate has on it. Read the general form off this case
   rather than the instance: **a boundary-dependent reader that turns on process death, not on
   transcript loss, is not fully scoped by this table** — the table is a proxy for it, and the one
   place the proxy is *unsafe* is `clear`. A reader in that class states its own predicate, as the
   sweep now does by keying on the marker's age and its roster; `startup|clear` share one hook entry and are
   indistinguishable to the command, so a source-based fix would have needed a finer matcher to do
   worse. Why retaining a marker is the cheaper error, and what it actually costs, is priced once
   in `plugin/lib/critic_marker.py`'s module docstring and not restated here.
3. **Orientation** — everything else: safe on every source, because it neither destroys session
   evidence nor assumes a boundary just happened.

The split is carried by the hooks.json matcher rather than by parsing the event payload, because the
matcher already carries the one fact needed. `--brief-only` selects the continuation path; it is
orthogonal to `--session-start`, which keeps meaning "a genuine hook invocation" (as opposed to a
reviewer subagent's bare `clear`, which the CRT-3X9D guard refuses). Note the ceiling on that
mechanism: `--brief-only` distinguishes continuation from boundary and **nothing finer**, so `resume`,
`compact` and `fork` are indistinguishable to the hook. Anything needing to tell them apart must split
the matcher further or read `source` from the event payload.

Two properties are easy to get backwards. First, a continuation must never re-capture an anchor **even
when one is missing**: stamping a resume-time clock onto a session that began earlier narrows the
Critic gate's jurisdiction, which is the defect the split exists to remove. An absent anchor already
fails closed, and failing closed is the safe direction. A third consequence follows from the same rule and is easy to miss: `.gates-waived` is deleted only at a boundary, so a declared waiver **outlives a continuation**. That is correct — a waiver is session-scoped and the session is continuing — but it means a waiver survives an unbounded number of resumes, which is a longer life than the pre-split behaviour gave it. Second, the marker sweep is **boundary-only *and* TTL-gated**,
which is the opposite of the intuitive call: sweeping looks like a repair, and a crashed Critic's
marker does wedge an operator. But the premise that licenses deleting someone else's marker — an
in-flight review dies with the process that dispatched it — holds only for a session whose *process*
ended. `compact` fires mid-session in-process, `fork`'s parent is frequently still running, and
`clear` resets context in-process too, so a marker seen at any of the three may be **live**.
Sweeping a live marker is a *silent* governance failure; retaining a dead one is *loud* and
recoverable by a named command — that asymmetry, and the honest price of each side, is stated once
in `plugin/lib/critic_marker.py`'s module docstring. `--force` is unconditional wherever a sweep is
licensed at all — boundary or guarded — and never on a continuation, precisely because it is the
operator's documented escape from a marker the TTL has not released, not a way to promote a
continuation into a boundary. A crashed Critic is
rescued by the TTL, at whichever check reaches it first.

`fork` is the source most easily overlooked (it postdates the other four and was missing from this
plan's first draft). It restores the transcript *and* allocates a new session id, so the parent
session is frequently still running — making it the source where a boundary reset would destroy a
**live** session's evidence rather than a finished one's.

### The two model-owned session files

Session/gate state is machine-written by default — the model reads it, code writes it. Models do
write into `.prawduct/` elsewhere (reviewer subagents emit their own review partials), but those are
inputs to a machine consolidation step. Two files are different: they are narrative, and the machine
cannot synthesize them — `.session-reflected` (backward — what happened) and `.handoff-notes.md`
(forward — what the next session needs to know). The handoff pair's contract, which is the lock-in
that matters more than either file's format:

| | `.handoff-notes.md` | `.session-handoff.md` |
|---|---|---|
| Writer | the model, any time | the machine, at a session **boundary** only (`startup` / `clear` — never on a continuation) |
| Reader | the handoff generator, and nothing else | the next session (via the briefing pointer), and the next boundary's generator, which carries its fenced notes forward |
| Lifetime | the file: until *delivered*, then cleared (see below); its text: in each handoff, marked inherited, until a session writes notes of its own | until the next boundary regenerates it |
| Scope | per-worktree, like every session file | per-worktree |

Consumption is transactional and keys on **delivery, not on the handoff having been written**: a
note is cleared only once its text is in the handoff, so one that was unreadable — or lost to a
failed write — survives for the next `/clear`. (Gating on "a handoff was written" is the near-miss:
it is true whenever any *other* section had content, so an unreadable note would be deleted
undelivered.) Notes get no archive of their own — their text is carried verbatim into the handoff,
which is where it is read. The handoff fences that text (and defangs any fence-shaped line inside
it, so the generator owns the only fences), and when the session now ending delivered no notes —
none, an empty file, or an unreadable one — the generator carries the previous handoff's fenced
notes forward under an *inherited* heading with the count of boundaries crossed: notes end when a
session writes its own ("nothing beyond the plan" included), never because a session ended without
writing. Only the notes section that opens a generated handoff is read, so text quoted later in it
neither hides nor invents notes; notes it cannot delimit (a pre-fence handoff, a hand-edit) are
named in the next handoff, not dropped silently. The inherited text is never restored to
`.handoff-notes.md`, so every check asking whether *this* session left notes still sees none, and
the "no forward note" section still fires beside inherited notes; the briefing's pointer names both. A generated handoff carries a machine marker; a `.session-handoff.md`
lacking it was hand-authored, and is folded into the new handoff rather than overwritten. Advice
fails soft applies throughout: none of this can block `/clear` — but every failure names its
consequence, because silent degradation is the bug this pair exists to fix. Failures split by
audience: housekeeping goes to stderr (the operator's), while "a note was left for you and did not
arrive" goes to stdout, which is the channel the incoming agent reads.

**What "survives" actually means, stated honestly** — the three survival paths differ, and only one
of them self-clears:

- *Delivered but not unlinked* — the text IS in the handoff; the stale copy is consumed on the next
  `/clear`. One hop, bounded.
- *Undelivered* (the handoff write failed) — the note is kept and persists until some later `/clear`
  writes successfully. Its text is in no handoff meanwhile.
- *Unreadable* — kept, and **unbounded**: nothing clears it until a human fixes or removes the file,
  and its text never reaches any handoff.

The last two are announced on stdout every session, which is what keeps them from being silent, but
neither is bounded by the mechanism and neither is visible *in the handoff*. Preferring an
unbounded, announced failure over an automatic deletion is the deliberate trade — this channel
exists because deleting an agent's note is the loss that matters — but the bound is the operator's
to close, not the code's.

**Both sides of the boundary can see the channel's state.** The failure this pair exists to fix was
silent in both directions, so two surfaces make it visible, and neither is a gate. *Forward:* when a
session did work and left no note — and left no hand-authored handoff to rescue either — the
generated handoff says so, in the position the note would have occupied, because a file listing a
session's commits and nothing else reads as a complete account of it. It is deliberately not raised
when a note exists but could not be *read*: that is the machine's failure, has its own notice at the
consumption site, and blaming the agent for it would contradict that notice. *Backward:* `handoff
preview` renders through the same function `/clear` does and stops there, so checking what the next
session would receive is no longer the same act as replacing what is there. The asymmetry is real
and worth stating: the absence signal reaches the incoming agent, who cannot act on it. What reaches
the agent who still could — the chunk-close step, the digest line, the preview, and the Stop hook's
`HANDOFF NOTE:` advisory (judgeable code changed under an active build plan, note empty or missing;
silent on a `RUNNING` + `DO NOT CLEAR` turn; the user's transcript at exit 0, the agent's stderr
when another gate blocks) — is all advisory too, by the same norm.

**Known gap in the marker scheme:** it recognises a handoff that was *replaced* (no marker), not one
that was *appended to* (marker still present) — that text is still overwritten. Closing it needs a
retained copy or hash to diff against, judged disproportionate against a marker that already
redirects the writer. Tracked as SCN-2M6P; revisit if the net is observed firing at all, since that
is evidence agents still reach for the wrong file.

## Communication Channels

Four are local, and they are the only channels governance uses. A fifth exists only when a product
opts into the backlog service:

1. **CLI invocation + JSON on stdin/stdout** — the harness passes event payloads to `prawduct-hook`
   on stdin; skills and the Critic fork reach the data plane by invoking `prawduct-hook`
   subcommands. This channel also carries **behavioural directives**, not just data: a command whose
   output an agent reads at a decision point may state the rule that applies there
   (`critic_consolidate._CACHE_WARM_DIRECTIVE`, `_BATCH_FIX_DIRECTIVE`). The move is
   deliberate — a guide is read hours earlier if at all, and on the Critic's coordinator path the
   reviewing fork returns no findings summary, so this is the only surface the builder is guaranteed
   to meet. It is also *unbudgeted*, which is the bound worth stating: relocating instruction text
   out of a measured methodology file into a runtime string is legitimate when the string fires at
   the moment the rule applies, and is budget laundering when it does not. Directives here are
   advisory (they never block) and carry no prawduct-internal ids, per
   `observability-strategy.md`.
2. **Files as the shared bus** — the dispatch manifest, per-role partials, evidence store, findings
   view, and session markers let the decoupled coordinator, reviewers, and consolidator communicate
   without ever being alive simultaneously.
3. **Hook stdout injected as session context** — SessionStart hooks print the briefing and inject
   guidance; this is the harness→model channel.
4. **The git object database as a side channel** — tree objects written to the shared ODB, then
   referenced by SHA, are the substrate that makes tree-keying work across worktrees. The same
   database carries review facts across *clones*: `refs/notes/prawduct` holds them as notes, and
   it leaves the clone only through `evidence sync`, a push to the product's own remote that
   `/prawduct:pr create|update` runs after the branch push and no hook runs (recorded beneath
   § Direction *Local-first*).
5. **`gh` subprocess → GitHub Issues REST** — **off unless a person acts, which is not the same as
   keyed on `backlog_service_repo`.** `lib/backlog/transport.py` carries TWO callers: the opt-in
   backlog backend, present when that scalar is set, and the owner-approved `file-upstream` op,
   which targets the plugin's pinned upstream repo and so is reachable **with the scalar unset**.
   Reading this channel as gated on the scalar is what let the previous phrasing stand; the counts cache under
   `<git-common-dir>/prawduct/` is a disposable, network-independent read-through of channel 2, never
   an authority. This opt-in is the only network surface a *governance verdict* depends on, and it
   is **not** the only network call the runtime makes: `security-model.md` enumerates the sites;
   this section deliberately keeps no second copy.

   **One non-governance egress, added 2026-08-04.** `prawduct-hook check-released` shells to
   `gh` to ask whether a Release exists. It is an operator/CI command: it never runs on a
   session hot path, is never invoked by a hook, and produces no session governance verdict —
   so the local-first norm, whose subject is the governance runtime, does not reach it. It is
   named here rather than left to be discovered, because "prawduct makes no network call" was
   flatly true before this and is now true only with a qualifier. When `gh` cannot answer, the
   command reports *unverifiable* and exits 3 rather than guessing in either direction.

## Failure Model

The architecture holds two failure postures on purpose, and keeps them apart:

- **Authority fails closed.** Anything that produces or consumes a governance *verdict* blocks when
  state is incomplete, malformed, or ambiguous — a missing reviewer partial, an unreadable marker, a
  newer-than-known schema. A gate that cannot be sure prefers to block.
- **Advice fails soft.** Anything that merely *informs* — the SessionStart briefing, advisory
  probes, version banner — must never block session start or interrupt work. A probe that errors is
  swallowed with attribution, not raised. (See `observability-strategy.md` for how failures surface,
  and `nonfunctional-requirements.md` for the wall-clock budget this posture protects.)

The distinction is the whole ballgame: gates are strict so governance means something; probes are
gentle so governance is bearable.
