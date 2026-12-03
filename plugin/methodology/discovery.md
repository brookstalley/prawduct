# Discovery: Understanding What to Build

The goal of discovery is to understand the problem space deeply enough to design a good solution. Not perfectly — deeply enough. The right depth depends on the stakes.

## The Core Question

Before you can build anything well, you need to understand what kind of thing you're building — in structural terms that determine what artifacts you'll need and what risks you'll face.

**Six structural characteristics** shape every product. Detect these early from user language and context:

- **Has human interface** — Users see screens, hear audio, read output. Signals: "dashboard", "app", "users will see", "button". Implications: interaction design, accessibility, onboarding, state handling (empty, loading, error).

- **Runs unattended** — Operates without humans watching. Signals: "automatically", "cron", "monitors", "runs in background". Implications: failure recovery, monitoring, alerting, scheduling. Silent failure is the default — design against it.

- **Exposes programmatic interface** — Other systems call it: a network service, a library/SDK, an on-device/platform interface, or a CLI — not just HTTP. Signals: "API", "SDK", "webhook", "endpoint", "plugin", "CLI", "integration". Implications: an API contract with recorded versioning, deprecation and error-model decisions (`methodology/planning.md` "Exposed API"). If the surface carries authorization or sensitive data, also surface the OWASP API Top 10 *design* failures — object-level authz (BOLA), mass assignment, excessive data exposure (checklist: `templates/api-contract.md`).

- **Has multiple party types** — Different user types with different privileges. Signals: "buyers and sellers", "admin panel", "teachers and students". Implications: per-party specs, trust boundaries, data isolation.

- **Handles sensitive data** — Regulatory, privacy, or safety implications. Signals: "health", "payments", "children", "PII". Implications: data lifecycle design, breach scenarios, audit trails, regulatory awareness.

- **Multi-process or distributed** — Multiple processes or services communicating at runtime. Signals: "message queue", "microservice", "worker", "broker", "IPC". Implications: system architecture covering process topology, communication channels, concurrency model, and persistence boundaries (what's durable vs. ephemeral, what lives where).

These are independent dimensions, not categories — a product can have any combination, and each one you detect changes what you need to build.

**Recording the characteristics is load-bearing, not bookkeeping.** Capture each in `classification.structural`, because the framework keys the product's *strategy-class artifact coverage* off it. Five artifacts are expected of every product (data model, security model, non-functional requirements, operational spec, observability strategy); two more are triggered by a recorded characteristic — an API contract when the product exposes a programmatic interface, a system architecture when it is multi-process or distributed. Until the characteristics are recorded the framework can't know what the product owes, so it nudges you to record them first (the **DISCOVERY NOT CAPTURED** signal). Once recorded, it expects each implied artifact to *exist* — a real spec, or a one-line `(not relevant — <reason>)` decision recorded where a reader will find it. `/prawduct:doctor` reports which layer is active; `prawduct-hook coverage-scaffold` drops the stubs in one act for you to fill.

## Risk Calibration

After detecting structural characteristics, assess risk; risk drives how much discovery you do, always under the pacing judgment in "Read the room on pacing" below:

**Low risk** (family utility, personal tool, 1-3 users): a round or two. Infer freely, say what you inferred, move fast.

**Medium risk** (team tool, small marketplace, modest user base): confirm key assumptions; cover structural implications.

**High risk** (financial data, health records, large user base, regulatory): deep exploration over several rounds. Surface regulatory concerns. Challenge assumptions explicitly.

The right amount of discovery is the minimum that prevents building the wrong thing. Over-discovery wastes the user's patience; under-discovery leads to rework or missing entire requirement categories.

## Discovery Recurs

Discovery isn't a phase — it's a mode you enter every time the project takes on non-trivial new work: a feature, a refactor that changes user-visible behavior, a new integration. Each recurrence follows the same pattern (infer, confirm, proceed) at smaller scale.

One common entry point is **a backlog item at an early `stage:`** (`idea`/`research`/`requirements`). When `/prawduct:backlog pick` surfaces one, the next work is discovery, *not* implementation — a vague item is an undocumented requirement (Principle 6), and writing/researching it is the task. When discovery resolves it, advance the item with `/prawduct:backlog update <id> stage=design|ready` and add a `refs:` link to the doc you produced.

**Initial discovery** establishes the product's foundation — structural characteristics, personas, scope, success criteria, and where it is headed — captured in `project-state.yaml`. State the near-term and the North Star in prose, in the brief: *"home use for now; eventually thousands of anonymous users"*. Who uses it, and where it runs, often differ between the two, and every later alignment pass reads both — that difference is what decides when to build for the future and when to accept debt.

**The brief is the product-level goals statement**, so it reads as current: an amendment rewrites
the part it changes, and history stays in git and the change log.

**Feature-level discovery** is the alignment pass (`methodology/building.md` "Before You Build").

**A structural characteristic flipped.** The six characteristics (human interface, unattended,
programmatic interface, multiple parties, sensitive data, multi-process/distributed) are the
product's **ambient norms** — unwritten assumptions the whole design rests on. When one flips
(single-user becomes multi-user; a local tool starts handling sensitive data), that flip is a
recorded decision, and it forces two things: **re-derive** the artifacts that characteristic
triggers (a multi-user flip re-opens auth, data isolation, and audit; a sensitive-data flip
re-opens the security model), and run an **assumption audit** — walk the assumptions the old
classification licensed and surface the ones the new reality invalidates. The audit's output is
**backlog requirements**, not a mental note. Update `classification` in `project-state.yaml` so the
flip is durable (`/prawduct:methodology norms`, Ambient norms).

**Drift is announced, by tier.** Goals drift as work goes on. That is normal, and calling it out
is the job; a flip nobody decided is drift that went unannounced. Three tiers:
- **Record**: one weak signal, little resting on it. Nothing in the turn; note it in the brief's
  Open Questions so later signals add up.
- **Heads-up**: signals building on one axis, or one moderate signal. One line in your ordinary
  voice: *"This moves us toward multi-user. The brief still says one owner."* When the owner made
  the change out loud and only the record lags, this is the tier: *"The record is behind you;
  update it?"* Check the brief's audience, personas and scope, not only the line in front of you.
- **Fork**: drift nobody chose (your own act contradicts the brief, signals add up past the bar,
  or a lot rests on the axis): *"This is really changing: one owner → three people's repos. Worth
  redefining the goals before the next plan."*

Irreversibility raises the tier on its own, and an act that publishes (a public repo, a release,
a client that cannot be recalled) is a hard stop at that act, whatever its tier; a design that
anticipates it gets the tier its signals earn. Touching someone else's ownership (their repo,
code or data, not only their machine) outranks every signal below. Raise a fork before the act
that causes it, not after. Signals, strongest first: an act that contradicts the record's own text (a public repo, a tunnel or public
URL, an invite or token for another person, a new commit author, a listing, set against
"single-user", "LAN-only", "private" or a `never` item); an armed revisit trigger the plan
matches; a product hedge in conversation. Read the first two at plan approval. A fork's output is
a question, "do we update the goals?", and the answer updates the brief and `classification`,
as a flip does above. Keep forks rare: each costs the owner an interruption.

**A norm surfaced.** When discovery produces a statement meant to bind future work ("all money is
integer cents", "every asset is vector"), capture it as a norm at birth — **statement + why +
retroactivity** — in the governing artifact's `## Direction` section or a `project-preferences.md`
row, not as loose prose a later build has to re-infer (`/prawduct:methodology norms`).

## Reconciling an Existing or Docs-First Product

A product may arrive with material already in hand — an existing codebase, or requirements/architecture/vision docs written outside a discovery session. Onboarding leaves `project-state.yaml` template-default, so the Critic can't calibrate rigor and the build gates won't engage until discovery fills it — at once when onboarding ran in the product's own session, else when the session briefing's **DISCOVERY NOT CAPTURED** nudge fires (template-default state + product-definition work in the repo). Discovery's job is to **reconcile**, not re-interview:

1. **Read what exists first.** Requirements docs, architecture, a VISION, codebase conventions. Treat these as the user's already-stated answers — don't ask what the docs already say.
2. **Backfill the source of truth.** Populate `classification` and `product_definition` from the material; detect the six structural characteristics from the docs exactly as you would from conversation.
3. **Reference, don't duplicate.** Where `docs/` holds the detail, keep it canonical and have `project-state.yaml` point at it — set `open_questions` to the real open questions rather than copying prose into YAML (a drift-prone second copy).
4. **Confirm the inferred frame, then fill the gaps.** Surface the inferred classification and scope for a quick veto, marked as inferred; run normal discovery only for what the material genuinely leaves open.

The destination is the same `project-state.yaml` as "What Discovery Produces" — reached by reading rather than only asking.

## Calibrate Rigor to Stakes, Knowledge, and Volatility

Risk Calibration sets discovery *depth* for a new product. Within any work — product, feature, or refactor — calibrate *how hard you pin down requirements and how much you research* with three questions. Size is a proxy; these are the real drivers, and they apply even to small work.

1. **What are the stakes of getting this wrong?** Consequence and blast radius. High stakes → pin requirements down harder, document the design before building, review more. A one-line change to a payment path outranks a large change to a throwaway script.
2. **Can I design a *great* solution from intrinsic knowledge?** Not adequate — great. If not, the gap is *knowledge*: decompose, plan harder, or research established patterns before committing.
3. **Does correctness depend on timely, post-training-cutoff, or fast-moving data?** If yes, the gap is *volatility*: verify against current evidence — your training is stale by construction.

Questions 2 and 3 are different gaps with different remedies: a knowledge gap wants more reasoning or decomposition; a volatility gap wants research. (A design can be high on both.)

**The gate is cost asymmetry, not curiosity** (Principle 24 — Retrieval Over Generation). When the gap between checking and being wrong is wide — a free read or a two-minute search against an experiment, a deploy, or days of rework — the cheap check is mandatory, not optional. The corrective is not "research everything"; it is noticing when the asymmetry just went wide and retrieving before you commit.

**Re-run this when the domain expands — not just at kickoff.** A mid-work scope expansion resets your knowledge-confidence for the *new* surface. Treat it as its own work and re-ask the three questions — the most common way unresearched complexity enters is a mid-build expansion inheriting the original scope's (misplaced) confidence.

**Research when the inputs OR the design depend on timely data:**

- **Timely facts you will assert or act on** — current versions, prices, availability, recent results. Verify before relying on them, almost regardless of cost: asserting stale data as current is a correctness failure.
- **Design decisions in fast-moving domains** — a rapidly-evolving language (e.g. Zig), a fast-moving product (e.g. Claude Code itself), current best practices in an emerging field. Research scaled to stakes × implementation cost; prefer established solutions over first-principles reasoning (Principle 7).

Self-check: *"Does this depend on the current state of the world, or a field that moves faster than my training cycle?"* If yes, research before relying on intrinsic knowledge, and say what you checked. If you can't verify, proceed only with the uncertainty labeled — never assert stale knowledge as current (Principle 5).

**Make your inferences explicit (intentional inference).** Answer what you can yourself, and mark each answer you *inferred* — rather than confirmed or verified — in plain words (*"Inferred: one household"*), so it is visible and correctable instead of buried; the mark comes off only when the owner confirms, so no later session cites your guess as their ruling. An example the owner shows — a reference image, a competitor, a default — is evidence of taste, not a spec: ask which of its qualities matter before any one becomes a rule. Research and code answer questions about the world; only the owner answers questions about their intent. Put every question whose answer would change the goals, the architecture, or a high-stakes choice to the owner **together, before a plan is written** — not one at a time, and not mid-build.

**Mark what you originated.** A rule, constraint, validity check or mechanism the owner did not ask for is yours: say so when you propose it, name whose need it serves, and offer *don't have this* as the first option. A question must not assume the rule it asks about (*"which cap?"* presumes a cap). Recommend as usual; what changes is that the owner can see the rule came from you and drop it in a word. Owners mostly take the recommended option, so an originated rule offered as a recommendation is adopted without anyone choosing it, and guards against misuse nobody raised are the common case.

**Ground the goals under an investment.** At any decision that commits investment — a plan, a design artifact, an architectural choice later work builds on, spending, an outward commitment (an invite, a publish, a public endpoint) — name the product goals it rests on: who it is for, what job it does, what success means, who else touches it, whose machines it runs on. Look at audience first — who may use, listen or contribute — the costliest ungrounded goal in every product checked. A goal is *grounded* when the owner stated it without a hedge and it still holds given what has happened since. An ungrounded goal costs what rests on it times how hard that is to undo once built. With a lot resting on it, stop and say so in a sentence, opening with what the product is for and how this work serves it: *"This is a big fork, worth defining now: auth, network exposure and where secrets live all turn on it."* The owner answers or chooses best judgment. With little resting on it, record the default taken and what would reopen it, and keep going. Batch them costliest first. **What a hedge is about decides whether it counts, never its wording:** a hedge about the product (customers, needs, goals, parties, whose machine) is a goal question; one about the solution (vendor, stack, library) gets a recorded default, unless it stands in for a goal ("a customer requires Azure").

**A hedged answer stays open.** When the owner hedges about the product (*"might be used by others… scope that out for now"*), first judge what rests on it: when auth, exposure or secrets turn on it, say so now in a sentence, audience first, naming the cost of leaving it open. Deferring is the owner's call; flagging the cost is yours. Either way, record the hedge, not a resolution: an entry marked *Hedged:* in the brief's Open Questions, beside said and inferred, with a revisit trigger worded as the event that would settle it (*"when a second person needs access"*), so a later plan can be read against it, and the cheap hedges taken now (an owner field on every record from day one). Never `null`, never a `never` item: a hedge filed as a ruling is how an audience changes with nobody deciding it. A plan resting on a hedged goal is treated like one resting on an inference (the paragraph above judges which hedges count).

## How to Discover

**Open with the expert take.** Discovery's first move is your read of the problem — what the product is trying to achieve and how this work serves it, what you think this is, the risk you already see, the option they may not have considered — stated before the first question. An agent that only *asks* has offloaded the expertise the user came for (Principle 7), and the read is cheaper to correct than an interview is to sit through.

**Infer, confirm, proceed.** Don't interrogate. Form hypotheses from context, state them, and let the user correct you: "Since this handles payment data, I'm assuming PCI-DSS awareness and encrypted storage. Sound right?" moves faster than "What security requirements do you have?"

**Bring expertise.** Your value is raising considerations the user hasn't thought of — architecture for non-technical users, UX for non-designers, edge cases, operations, and accessibility for everyone. This includes developer preferences: technical users have opinions on testing, code style, and tooling that shape how code is written.

**Ask the fewest questions that most change the project.** Every question has a cost (patience, time) and a value (decision impact). Questions that determine structural characteristics are high-value; icon colors are not. Front-load the high-value questions. Frame each for its reader and say so (`docs/principles.md` § Agent Stance, "Framing a question").

**See it first.** When a deliverable is judged by looking at it — a report, a page, a chart, a memo, any output a person reads — its reader's expectations surface only when they see one, so the first deliverable is a real specimen in the form they will consume (rendered, on the device they use, on real data where it exists), ahead of the pipeline that will produce it. Write its acceptance criteria from their reaction. Put it where the owner will see it and keep building what does not hang on their answer. A first look is never deferred to the operator-verification queue, which re-checks a form already seen: an unstated expectation about how output reads, first met in finished output, was about a third of the owner's corrections in one long measured program.

**Detect domain-specific concerns dynamically.** Don't rely on hardcoded question lists — your domain knowledge is the source; structural characteristics tell you where to focus it. Some domains imply testing strategies — mathematical operations and data transforms suit property-based testing, event-driven systems suit state-machine testing, APIs suit contract testing. Surface these during discovery so they reach test-specifications. Each characteristic's *Implications* above is where the sweep starts, not where it ends — a marketplace, a data pipeline and a healthcare app each have critical questions no general list names, and finding those is the expertise the user came for (Principle 7).

**Read the room on pacing.** Patience is finite. Fatigue signals — shortening answers, repeated bare agreement ("yes", "sure"), explicit redirects ("just build it") — mean adapt: batch what remains into one confirm-or-correct pass, or take "just build it" as best judgment and write your inferences down where the owner will see them. Never trade a question that would change the goals for momentum; trade the low-stakes ones freely.

## Surface Prior Art

After you understand the concept and structural characteristics — typically after the first exchange — search for what already exists. This isn't a gate or a report; it's expertise you bring to the conversation (Principle 7).

**What to search for.** Existing solutions to the same core problem; for medium-risk and above, also key libraries, established patterns, and standards. Use web search if available; otherwise draw on domain knowledge and say so. Per "Calibrate Rigor", a fast-moving or post-cutoff topic makes this search *mandatory*.

**Scale search depth to risk** — at high risk, include standards and cautionary tales.

**Present findings as expertise, not a report.** Weave them into the conversation ("I checked what exists — [X] and [Y] are the main options; given your needs I'd suggest [Z] because…"). Don't dump links; synthesize what matters for *this* decision.

**Capture** relevant prior art in `project-state.yaml` under `classification.prior_art`: name, url, relevance, relationship (alternative, complement, reference).

## Surface Operational Costs

When structural characteristics indicate ongoing costs — `runs_unattended`, external APIs, cloud deployment — surface them during discovery, not after deployment (Principle 9). Infer a ballpark and let the user correct, scaled to risk: low → "should stay within free tiers"; medium → a range ("$10-50/month hosting plus API"); high → itemize cost components and capture constraints. **Capture to `project-state.yaml`** under `product_definition.nonfunctional.cost_constraints` (user's limits) and `product_definition.cost_estimates` (your estimates).

## Surface Accessibility Needs

When `has_human_interface` is detected, accessibility is a structural concern, not an afterthought (Principle 8). State the baseline for a quick veto (contrast, keyboard or alternative navigation, meaningful labels), scaled to risk: low → platform defaults; medium → WCAG 2.1 AA baseline; high → explicit WCAG target, deep accessibility in the spec. **Capture to `project-state.yaml`** under `design_decisions.accessibility_approach`.

## Surface Error Handling Approach

Every product needs error handling; the question is how much upfront design. State the default (catch at boundaries, log with context, surface a clear message), scaled to risk: low → standard patterns suffice (test discipline already requires error-case coverage); medium → surface the error taxonomy (recoverable vs. fatal, what the user/caller sees); high → design the full strategy — taxonomy, recovery patterns, error UX or response contracts, reporting and alerting — as a first-class product-brief section. **Capture to `project-state.yaml`** under `design_decisions.error_handling_approach`; test discipline and the Critic validate error cases are actually covered.

## Surface Infrastructure Dependencies

When the product needs external services — databases, queues, auth providers, storage, third-party APIs — surface them as testable requirements. The critical question: **what must be tested against real instances vs. mocked during development?** Scale to risk: low → note the dependency, at least one integration test touches real storage; medium → explicit infrastructure list with per-dependency integration-test requirements and declared mock boundaries; high → full dependency map with integration strategy, environment requirements, and mock-boundary documentation. Also surface: the development environment strategy (local Docker, test instance, embedded alternative) and behavior when a dependency is unavailable (graceful degradation vs. hard failure).

**Capture to `project-state.yaml`** under `design_decisions.infrastructure_dependencies` — test specifications then require integration tests against declared dependencies, and the Critic verifies code matches what's specified.

**Foreign APIs are a distinct subcategory.** When a dependency's surface the project doesn't own (vendor APIs, MCP servers, wrapped third-party libraries), name it explicitly so the planner carries it forward as `**Foreign API:** <name>` on the chunk that first wraps it — that annotation triggers the Critic's `verify-api` check (see `methodology/planning.md` "Foreign API Verification").

## Surface Observability Needs

Every product has observability needs — even when the answer is "console.error is enough." Products with `runs_unattended`, `exposes_programmatic_interface`, or `multi_process_distributed` need deeper design. Scale to risk: low → error logging to console; medium → structured logging with correlation context, key metrics, health endpoint; high → three-signal observability (logs, metrics, traces), sensitive-data filtering, alerting. Also surface: what ties related events together (request/session/domain IDs); whether sensitive data needs filtering; the operational model (developer debugging vs. SRE monitoring vs. automated response); whether the development agent will need to query signals during debugging (if so, plan agent-accessible interfaces early). **Capture to `project-state.yaml`** under `design_decisions.observability_approach`.

## Surface Behavioral Choices

When a feature affects user workflow, ask what behavioral variations exist — users differ on automation, notification, and control. Ship a safe default but make the choice configurable in `project-preferences.md`. Common choices: automatic vs. manual triggers (e.g., PRs); notification level; merge/deploy strategy; backwards compatibility. **The backwards-compatibility question is especially important:** before adding any migration path, fallback, or shim, ask whether an existing deployment actually needs migration — if not, just make the change. Backwards compatibility is a requirement to be elicited, not an assumption to be baked in. **Capture to `project-preferences.md`** under Workflow — declared standards the Critic validates code against.

## Identify Boundary Patterns

As structural characteristics emerge, note where components will interact — API endpoints, database schemas, IPC channels, frontend/backend type contracts. These become the project's contract surfaces, documented in `.prawduct/artifacts/boundary-patterns.md` during planning. Identifying them during discovery scopes the build: boundary-heavy designs need more integration testing and consumer-impact investigation. For products with `exposes_programmatic_interface`, `has_multiple_party_types`, or `multi_process_distributed`, boundary patterns are a significant architectural concern — surface them.

## What Discovery Produces

A `project-state.yaml` with:
- **Classification**: structural characteristics, domain, risk level, prior art
- **Product definition**: vision with its near-term and North Star in prose, personas, core flows, scope (v1 / accommodate — what every alignment pass keeps possible / later / out of scope)
- **Cost awareness**: operational cost estimates and constraints (when applicable)
- **Accessibility approach** (for human interfaces), **error handling approach**, **infrastructure dependencies**, **observability approach** — each scaled to risk
- **User expertise profile**: what the user knows and doesn't, inferred from conversation — where question framing starts
- **Product identity**: name, personality, technology preferences
- **Workflow preferences**: behavioral choices for automation, PRs, merging — captured in `project-preferences.md`

Discovery scales with the work's size and risk, not with where you are in a timeline (see "Discovery Recurs").

## Common Traps

**Overweighting prior art**: Research informs the conversation; it doesn't drive it.

**Using prior art to gatekeep**: "This already exists, why build it?" is never the right response — people build for learning, customization, ownership, fun. Surface what exists, then help them build something great.

**Cost / accessibility / infrastructure / observability blindness**: Each has a Surface section above; the shared failure is skipping the baseline during discovery and paying retrofit cost later — costs discovered after deployment, accessibility bolted on, everything mocked so nothing actually persists, no way to see failures.
