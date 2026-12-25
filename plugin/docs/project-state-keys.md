# project-state.yaml — Optional Keys

The reference for the optional and opt-in keys of a product's `.prawduct/project-state.yaml`.
The template a repo is scaffolded from carries each key as a one-line comment that points here,
so the full explanation is read when a key is being set rather than by every session that reads
the state file. Read it as `/prawduct:methodology project-state`.

The sections discovery fills (classification, product definition, decisions, open questions)
keep their guidance inline in the template, because that is where it is read.

## active_build_plan (optional, deprecated 2026-10-24)

**Deprecated.** A plan binds to a checkout by declaring `branch:` in its frontmatter
(`methodology/planning.md` "Which plan governs a checkout"); this scalar is served only when no
live plan declares `branch:`, as the legacy route, and the `plan-unbound-legacy` advisory names
each checkout it served. Migrate with `prawduct-hook plan bind <path> --branch <name>`. The window
closes no earlier than two minor releases after the deprecation, and only after that advisory has
been observed firing on no known consumer.

Names the in-progress build plan when it isn't the conventional `artifacts/build-plan.md` —
scope-named plans (`artifacts/build-plan-<scope>.md`) keep release-pending plans distinct under
gitflow. The value is a path relative to `.prawduct/` (a repo-relative `.prawduct/...` spelling is
tolerated). A plan that declares `branch:` is never served by this scalar, on any branch. Unset →
`artifacts/build-plan.md`.

A pointer to a file that doesn't exist means governance sees no active plan by this route — the
session briefing warns when resolution actually took it.

```yaml
active_build_plan: artifacts/build-plan-my-scope.md
```

## base_branch (opt-in, unset by default)

The branch this product's feature work integrates onto — the base every gate diffs against: the PR
gate, the doc-only gate, the cumulative-Critic span, and the reviewer's own range.

**Set it on a gitflow repo.** Unset, base resolution first asks the remote what it integrates onto
(`refs/remotes/origin/HEAD`, which a clone records) and prefers that when it names something
outside the main family; only if that yields nothing does it fall back to guessing `origin/main`,
then `main`, then `HEAD~1`. On a repo whose features cut from `develop`, reaching that guess
anchors every gate to `merge-base(main, HEAD)` — a two-commit branch reviewed as the entire
`develop..main` promotion delta, silently and plausibly.

**This key outranks the remote's answer**, deliberately: a remote default and a product's
integration branch are allowed to differ (a repo whose remote default is `main` while feature work
integrates onto `develop` is exactly the case `origin/HEAD` cannot see), and this is the one an
owner wrote down. `origin/<b>` is preferred over a bare `<b>` for a merge-base that is the same
value in every clone and worktree.

A configured-but-unresolvable value fails CLOSED — the gate refuses rather than quietly diffing the
wrong range — so a typo surfaces instead of shipping. `/prawduct:onboard` and `/prawduct:migrate`
write it when the remote's default is non-main; set it by hand otherwise.

```yaml
base_branch: develop
```

## build_plan_ref_root (opt-in, unset by default)

A second root that this repo's build-plan file refs may be written relative to.
`verify-chunk-refs` tries the repo root first, then this.

Set it when your plans name files the way they read from INSIDE a subdirectory rather than from
the repo root — e.g. a repo that ships a plugin, an extension, or a bundled tool, whose plans say
`lib/gates.py` meaning `plugin/lib/gates.py`. Without the declaration each such ref reports as a
missing deliverable.

DECLARED, never inferred: the verifier will not guess this from your layout, because "there is a
directory that looks like a plugin root" is an ordinary layout rather than a statement of intent,
and guessing would silently resolve a genuinely missing deliverable against an unrelated
directory. Unset (the default) means the repo root is the only root. A value that escapes the
repo, doesn't exist, or isn't a directory is ignored.

```yaml
build_plan_ref_root: plugin
```

## risk_surfaces (opt-in)

The paths where a missed defect costs your product the most — auth, payments, migrations, a public
API contract, whatever yours are. Two consumers read the list: `prawduct-hook classify-diff-risk`
(the review `tier`) and the Critic's roster derivation, which gives a diff touching any of them the
deeper two-reviewer review at any size.

Nothing asks for this list, and leaving it unset is a healthy state. Unset, two things escalate:
prawduct's framework-shaped defaults (`skills/`, `lib/gates*`, `bin/*hook*`, plus any contract
paths you list in boundary-patterns.md), which rarely match a product's own tree, and volume — 12
or more judgeable files, not counting declared static content (`static_content_prefixes`). There
is no file-count fallback below that: prawduct will not review a
small change to your riskiest code more deeply unless you have named that code here.

**A declared list REPLACES those defaults, it does not add to them** — the contract paths from
boundary-patterns.md stop escalating unless you list them here too. So declaring is not free: it
trades the defaults for your list.

Pattern semantics: a trailing `/` is a directory prefix; anything else is an fnmatch glob (a plain
path with no metacharacters is an exact match). Write it as a block list (one `- path` per line);
`[a, b]` flow style is refused and escalates every review until rewritten. An explicit empty list
(`risk_surfaces: []`) replaces the defaults with nothing and turns the tier check off — strictly
less review than leaving the key out.

```yaml
risk_surfaces:
  - src/auth/
  - src/billing/
  - migrations/
  - src/api/contract.py
```

## release_version_files (opt-in)

Which of YOUR files carry the release version, read by `prawduct-hook check-released`. One
consumer, three questions: which paths, how is each read, and which key holds the value.

**Declaring is what lets a mismatch FAIL your release.** Leave it unset and check-released falls
back to guessing prawduct's own layout (`plugin/VERSION`, `plugin/.claude-plugin/plugin.json`,
`pyproject.toml`) — and because that is a guess about a product that never claimed it, the guess
may only report `ok` or `unverifiable`, never `not-released`. That is deliberate: a setuptools-scm
project, or one whose `pyproject.toml` is tooling-only, must not be told its release is broken
against a layout it never chose. Declare your files and prawduct will hold you to them.

**Read from the TAG's tree, not your checkout** — which files carried a release's version is a
fact about that release. So a release cut before you added this key keeps grading through the
fallback, and reorganising your layout later cannot retroactively fail an old release.

`format` names a structural shape, not a language:

- `bare` — the whole file is the version string (no `key`)
- `json` — decoded, then `key` descended
- `toml` — decoded via stdlib `tomllib`, then `key` descended

`key` is a dotted path descended literally, which is what keeps the read dumb: you say
`project.version` and nothing has to decide which table of a manifest wins. A key name containing
a literal dot is not expressible — point at a `bare` or `json` file instead.

Block style only. An empty list is a deliberate "this product ships no version file" and reports
that nothing was checked.

```yaml
release_version_files:
  - path: VERSION
    format: bare
  - path: package.json
    format: json
    key: version
  - path: Cargo.toml
    format: toml
    key: package.version
```

## consumer_digest (opt-in)

Your changelog, so `prawduct-hook cut-change-log` writes each release's notes into it. Every
fragment's `## Consumer note` is required. Without this key, those notes stay in
`.prawduct/change-log-archive/` and reach no consumer.

**What the cut does with it.** At `--apply`, it renders the shipping notes into a new file,
`.prawduct/releases/<version>.md`: a heading, your headline, then the notes. It then inserts that
section into your changelog:
- directly below `marker` if you declare one;
- otherwise above the first `## ` heading that *leads with* a version (`## 1.4.0`, `## v1.4.0`,
  `## [1.4.0] - …`), as `heading` must, so `## [Unreleased]` or `## Contents` stays on top;
- with no such heading at all, at the end.

If your history spells headings another way (`## Release 1.4.0`), none of them leads with a
version, so the first cut would land at the bottom of the file. Declare a `marker` line above
your newest release to place it instead. Do the same if you file patch releases as `### [1.0.1]`
under a minor's `## ` heading: only `## ` headings count, so the new section would land below
those patches.

No other byte changes: line endings, a BOM, and the trailing newline are kept. The cut never
searches for an open section and never renames one. The release file is also the record that the
release is cut, so a re-run writes nothing twice. Commit it, along with `.prawduct/changes/` and
the archive, and keep every one: release files are permanent history, never pruned.

**The headline** is the release's one-line judgement, kept in `.prawduct/release-headline.md`
before the cut. The cut puts it under the heading and removes the file. With `headline: required`,
the cut refuses `no-headline` without it, and Phase 0 (`check-releasability`) warns first.

**Refusals**, each with nothing written. `check-releasability` warns ahead of the cut about every
one from `digest-missing` to `releases-ignored`:
- `digest-declaration-invalid`: the block below is malformed, or `project-state.yaml` cannot be
  read;
- `digest-missing`, `digest-unreadable`: the changelog is not a file, or not UTF-8;
- `marker-missing`: the declared marker line is not in the changelog;
- `release-in-changelog`: a section already names this release (remove it, or move its first
  paragraph into the headline file);
- `no-headline`;
- `releases-ignored`: git ignores `.prawduct/releases/`;
- `release-already-cut`: a fragment the release file doesn't hold is pending; it belongs to the
  next release.

The dry run prints the exact section, which you can paste into a release PR as the notes preview.

| Field | Values | Default |
|---|---|---|
| `path` | the changelog, repo-relative; must stay in the repo, outside `.git/` and `.prawduct/` | required |
| `heading` | quoted template: `{version}` (`v1.4.0`), `{version_no_prefix}` (`1.4.0`), `{date}` (your local date, `YYYY-MM-DD`); must start `## ` and lead with the version | `"## {version} - {date}"` |
| `headline` | `required` or `none` | `none` |
| `layout` | `paragraphs`, `bullets`, or `by-type` (a `### ` subsection per fragment type) | `bullets` |
| `entry` | quoted per-note template: `{note}` (required), `{scope}`, `{type}`, `{title}`; `{{` `}}` for literal braces | `"- {note}"`, or `` "**`{scope}`**: {note}" `` for `paragraphs` |
| `types` | `by-type` only, one flow mapping on one line: `{feature: Added, fix: Fixed}` | `feature`→Added, `fix`→Fixed, others→Changed |
| `marker` | a literal line; the section is inserted directly below it | none |

Quote `heading` and `entry`: YAML reads an unquoted `#` as the start of a comment.

Under `paragraphs`, a note that opens with a list item starts below the template's text on its
line, after a blank line: a list glued after a label renders its first item as plain text.

**With another release tool** (release-please, semantic-release, a script that dates or tags), run
the cut first and the tool after it. The cut writes a finished section and never needs a heading
renamed.

```yaml
# Keep a Changelog
consumer_digest:
  path: CHANGELOG.md
  heading: "## [{version_no_prefix}] - {date}"
  layout: by-type

# prawduct's own
consumer_digest:
  path: plugin/CHANGELOG.md
  heading: "## {version}"
  headline: required
  layout: paragraphs
```

## coverage_required (opt-in, default false)

When true, the Critic requires every changed file the verifier can judge to appear in
`.test-evidence.json`'s `changes_referenced` list. Files it cannot vouch for are reported, never
gated, in two distinct buckets: `changes_out_of_remit` (changed paths outside the producing
verifier's remit — files it never reads, with `changes_out_of_remit_reason` stating why in the
record — out of scope by construction, **not** missing evidence) and `changes_unjudged` (files the
verifier read and found nothing to judge). For the symbol-grep floor, out of remit is every
non-Python file and unjudged is symbol-less Python and deleted files; a stronger verifier draws its
own remit and says so in the reason. With `changes_referenced` and `changes_unreferenced` the four
partition the changed set. A floor record written before the split lists non-Python files in
`changes_unjudged`; the gate reads both. The Critic also scales severity language
to the declared `coverage_level` (`referenced` floor vs. `executed` real). The reference verifier
at `bin/test-reference-verify` emits the floor; products with non-trivial coverage concerns should
plug in a stronger verifier. See `/prawduct:methodology building` "Test Discipline". Default off —
schema is checked but content is not enforced.

## test_command, test_commands, test_rerun_command, test_rerun_commands, flaky_policy, tests_dirs (optional, gate-soundness)

`prawduct-hook test-evidence record` defaults to running `-m pytest`, under the `python3` the hook
was invoked with, from the repo root and grepping a single `tests/` dir. When the repo's real shape differs (uv/venv-managed
interpreter, no root pytest config, monorepo test trees), declare it — don't wrap it.

**`test_command:`** — the canonical suite invocation (the exact command CI runs), shlex-split and
run from the repo root. Must contain the `{junit_xml}` literal — the hook substitutes its report
path there. Shell operators (&&, |, FOO=1) are not supported; point the command at a script for
compound runs. Caveat: the value is read by a YAML-comment-aware reader, so a `#` that starts a word
outside quotes begins a comment — quote it (`-k "not #slow"`) or wrap the invocation in a script.

```yaml
test_command: uv run pytest --junit-xml={junit_xml} -q
```

A repo whose tests run on testament (`.testament.toml` at its root) declares
`test_command: testament run --junit-xml {junit_xml}` (or makes that command the `test_commands` entry
for the suite testament runs), so
the recorder records the testament run rather than running the suite a second time locally. A
declared command that runs an in-repo shell script which runs `testament run` counts too, given the
`{junit_xml}` argument to pass on. Where no declared command runs testament, as far as prawduct can
read, the session-start advisory `testament-evidence:declared-command-skips-testament` says so.

**`test_commands:`** — the several-suites form: one canonical invocation per suite (backend + web +
mobile, or a slow suite beside a fast one), each run under the same rules as `test_command:` (shlex-split,
mandatory `{junit_xml}`, an unquoted ` #` begins a comment); counts aggregate across all reports into ONE evidence
record, and any launch failure or unparseable report fails the whole record. Declare it ONLY as
this block-sequence-of-strings shape (flow style `[a, b]` and nested mappings are refused, not
silently ignored). Mutually exclusive with `test_command:`. Ingest path: repeat `--from-junit` once
per report, in declaration order. Each command is also recorded on its own, with its per-test
results: `record --command <n>` runs or ingests one alone, and `record --parallel` runs them side
by side (opt-in: commands sharing one machine contend). The PR gate wants a current record of every
declared command, so a suite owed only when some paths change has no declaration yet: declared, it
runs on every PR.

```yaml
test_commands:
  - pipenv run pytest --junit-xml={junit_xml} -q
  - npm run test:ci -- --junit --outputFile={junit_xml}
```

**`test_rerun_command:` / `test_rerun_commands:`** — how `test-evidence record --rerun-failed`
retries only a run's failing tests. A declared command is never retried by appending ids to it,
because one that already names a selection (`pytest tests/ -m "…"`) would rerun all of it.
`test_rerun_command:` pairs with `test_command:`. `test_rerun_commands:` pairs by position with
`test_commands:`, one entry per command, and `none` means that command is not retried. A length
mismatch is refused. Each template is shlex-split, needs `{junit_xml}`, and takes
`{pytest_node_ids}` as a separate argument, which becomes one argument per failing test
(`tests/test_x.py::TestY::test_z`). Without a declared command, the fallback pytest path builds
its own rerun. Checked before any suite runs.

```yaml
test_command: uv run pytest tests --junit-xml={junit_xml} -q
test_rerun_command: uv run pytest --junit-xml={junit_xml} -q {pytest_node_ids}
```

**`flaky_policy:`** (`accept` | `warn` | `block`, default `warn`) — what a flake earns when this
branch touched it. A flake is a test that passed only on retry, whether the recorder's
`--rerun-failed` or a runner that reports it (`<flakyFailure>`). Each flake is judged at record
time against the branch's changed files. The test file comes from the report, or from the
classname (pytest's module path, or the class's own file in any language). One whose file or
diff cannot be read counts as touched, and its status line says why. The policy's answer is
decided then and printed with the flake: `accept` notes it; `warn` has the boundary Critic warn;
`block` leaves it failed, so the record stays red. A flake outside the branch's diff is noted
under every policy. An unknown value is refused. A test that failed in a whole run and then
passed in a `record --narrow` rerun of the same tree is a flake too, judged when the gates compose
the rerun: `block` keeps it failed; `warn` and `accept` let it pass, and `warn` names it. Whatever
the policy, `/prawduct:pr` files one backlog item for each flaky test the branch did not touch; the
policy decides what the flake does to this branch's record, the item gets it fixed. A test that
fails on every attempt is not a flake: it is red, under every policy.

**`tests_dirs:`** — whitespace-separated test trees for the coverage verifier (default: `tests`).
One verifier run unions discovery across all of them. A fix round reads it too: a changed file
under it that no recorded run maps to a test keeps `verify-resolutions` from dispatching on narrow
runs.

```yaml
tests_dirs: engine/tests server/tests
```

## suite_coupled_prefixes (opt-in)

The test-evidence freshness check treats a doc or metadata change as unable to change what the
suite says, so evidence recorded before it still reads `current`. That is wrong for files a test
reads as data — a guard that scans `documentation/` prose goes red on a doc edit. Declare those
paths, and a change under one makes recorded evidence stale, as a code change does.

Entries are repo-relative path PREFIXES, not globs, so the trailing slash is yours to write
(`doc/` does not match `documentation/`), and a prefix couples every file under it. Declare it ONLY
as a block sequence of strings; a declaration the reader cannot read whole (flow style, a wrapped
or mis-indented entry, a bare dash) couples EVERY path rather than dropping an entry, so a typo
costs suite runs, never a false `current`. Absent or `[]` couples nothing extra.

```yaml
suite_coupled_prefixes:
  - documentation/
  - .prawduct/artifacts/data-model.md
```

## static_content_prefixes (opt-in)

Declare the paths that hold static content: files nothing in the product executes, serves as code
or parses, such as stylesheets, static example pages or a file of design values kept with the
documents. Without it a branch made of such files pays the whole code path at the PR boundary: a
fresh whole-suite run, and a two-reviewer boundary review once enough of them change.

A declared static file is still reviewed. It still needs review coverage, so the doc-only PR fast
path still refuses it, and it still needs a change record. What the declaration changes:

- a change confined to static content leaves recorded suite evidence `current`, so the suite is
  not re-run for it;
- the coverage floor (`coverage_required`) asks no test to reference a static file;
- static files do not count toward the boundary review's volume escalator, so a static-heavy
  branch gets one reviewer instead of three unless it touches a risk surface.

A declaration lightens work only once it is on the integration branch. Each check reads the
declarations from the tree it judges (the tree the suite ran against, `HEAD`, or the tree under
review), and a static prefix counts only when the merge-base with the integration branch declares
it or a prefix containing it. So the branch that adds or widens a declaration pays the full path for
its own suite runs, coverage floor and boundary review, a branch may narrow one, and an uncommitted
edit lightens nothing. A repo whose integration branch does not resolve (no `main`, `origin/main` or
`base_branch:`) gets nothing lighter from a declaration. A declaration the
reader refuses, or one not yet on the integration branch, is named in the `test-status` reason and
the roster rationale when it is why nothing was lightened.

A path under a `suite_coupled_prefixes` entry is never static: a test reads it as data, and that
declaration wins any overlap. Governance-protected prose is never static either, because an agent
executes it; that bound matches a path segment, so a file under any `skills/`, `templates/`,
`methodology/` or `agents/` directory is judged in full however you declare it.

Entries are repo-relative path PREFIXES, not globs, and the trailing slash is yours to write
(`site/` does not match `site-assets/`). Declare it ONLY as a block sequence of strings. A
declaration the reader cannot read whole declares NOTHING static, the reverse of
`suite_coupled_prefixes`, because being static only lightens a change's cost: a typo costs suite
runs and reviewers, never a lighter path. Absent or `[]` declares nothing.

```yaml
static_content_prefixes:
  - design-system/
```

## learnings_budgets (opt-in override)

Learnings live in `.claude/rules/learnings/`: `core.md` is in every session's context from launch,
and each `<area>.md` arrives when a file its `paths:` globs match is read. So a rule is paid for by
every session that follows it, and the corpus has no natural ceiling — compacted four times, and
regrown past where it started every time.

Every rule is ONE line of at most 250 characters, with no body. `core.md` is capped at 12 KB and
ONLY THE OWNER raises it: a `core.md` entry counts only with an `owner_approved:` date. Each area
file defaults to 16 KB and may be raised here with a reason. A raise counts from the next session,
never the one that writes it, so growth and its excuse cannot land together.

The Stop hook blocks a file over its budget that grew this session; the one-line form is advice, and
nothing blocks on it. A corpus not yet compacted is frozen: no file over its budget may grow. Pay by
merging or retiring a rule, or by moving a path-scoped rule to its area file.

Growth and raises are judged against what stood when the session began: git's tree for a tracked
file, and for one git does not hold (a repo that ignores its rules or this file) what a fresh session
or `/clear` records in `.prawduct/.session-learnings-base.json`: sizes, rule hashes and budgets, with
every file named only by a hash. With nothing recorded, an untracked file over the default cap blocks,
because growth cannot be ruled out; a fresh session or `/clear` records it, and a resume does not.
One limit there: a cap declared LOWER than the default is checked only once the session changes
something else git can see, so growth between the two in an ignored file alone passes that session.

```yaml
learnings_budgets:
  core.md: {kb: 16, reason: "the owner's call", owner_approved: 2026-09-24}
  critic.md:
    kb: 20
    reason: "review protocol rules, and reviewers read this file every cycle"
```

Both the flow form and the nested form above are read. `kb` is an integer; `reason` is REQUIRED —
an entry without one is its own finding, because an unreasoned ceiling only ever rises and the
next author inherits a number with no argument behind it. Same `#`-truncation caveat as
`test_command:`, except inside quotes: quote any reason containing a `#`.

## operator_verification_required (opt-in, default false)

When true, `/prawduct:pr create` BLOCKS if `.prawduct/operator-verification.md` has any entry with
`**Status:** pending`. The queue records pre-merge human-verification items for visual /
live-integration changes that automated tests can't fully cover. Drain via
`prawduct-hook verify-operator-verification <VRF-id>` or override per-PR with
`/prawduct:pr create --accept-pending-verification "rationale"`. Default off — opt in by setting
`operator_verification_required: true`.

An absent file or key reads as off. A `project-state.yaml` that exists but cannot be read (no
permission, not UTF-8) does NOT read as off: `check-operator-verification` refuses with exit 3 and
names the file, so a repo that opted in is never told its gate is off. An unreadable queue file
refuses the same way instead of crashing. Same rule for `coverage_required`.

## review_round_budget (on by default, 6)

The most full review rounds one body of work may buy before `critic-begin` refuses another (exit
4). `verify-resolutions` is never refused by the budget and never counted — it is how a BLOCKING finding clears,
so a ceiling that ate it would strand findings with no command that resolves them.

A plan's cadence is not counted either: the scope's first boundary review (its first `cumulative`), and each
chunk's first review in any other mode. The budget ends a review loop, and those reviews are the plan's own steps.
Counted, they ran out any plan with more chunks than the budget before its boundary review (owner ruling
2026-11-23). At the ceiling a dispatch that is itself one of them still runs. Its chunks are the ones it will
name, `--chunks` or the proposal. A later review of a chunk, a second `cumulative`, and a review naming no chunk
are counted. A release batch review (`span: release`) is never counted and takes no scope's boundary
slot: it is the release's own step on the integration branch, and counting it would leave `--force` as the only
route past a held `per_release` release (owner ruling 2026-11-26).

The unit is the build-plan SCOPE, not the branch: a branch may carry two scopes (one would charge
the other), and on a trunk-based repo the merge-base span is zeroed by every push, so a
branch-counted rule could never fire. A dispatch that resolves no scope, on a branch no plan claims, is
budgeted by the branch's own unplanned rounds: those that resolved no scope either and were recorded on this
branch's name, so neither a plan's rounds nor a merged-in branch's are charged (owner ruling 2026-12-17).
On a detached HEAD there is no such branch, and nothing is refused.

The scope's rounds are still bounded — the evidence store is shared by every worktree of the
clone, and holds the rounds other clones ran on this branch once their notes are ingested, so
something has to separate them. On a branch that is its lineage. Where the `base..HEAD`
span holds NO COMMITS, it is the worktree the rounds were recorded from, and on a trunk repo that
is the only reason the ceiling can fire at all.

Two consequences of that predicate, because it is about the SPAN and not about being a trunk repo:

- A branch cut and not yet committed to has an empty span too, so a branch RESUMING a scope that
  already ran rounds in this worktree inherits them. The budget's declared unit is the scope, so
  this is consistent — but it is a behaviour change on branch-based repos, not only trunk ones.
- Nothing resets the worktree count. On a branch, cutting a new one resets it; on trunk there is
  no cut, so REUSING a scope name for a second body of work inherits the first one's rounds and
  can refuse its very first dispatch (auto-accepting the OLD work's outstanding findings with it).
  Give each body of work its own scope name, or raise the budget.

At exhaustion the outstanding NON-blocking findings are auto-accepted with the budget as their
recorded reason and a census is rendered. BLOCKING is never swept: the budget can end a review
loop, never open a gate.

ON by default, at 6 — an off-by-default terminating rule is a mechanism that works and that nobody
knows exists. Six because it sits above every measured chain that ever produced a late BLOCKING
finding, while still catching the 20-to-34-round chains whose count is indefensible on any
reading.

Set to `null` to disable it entirely; raise it if this repo genuinely reviews more. A budget that
gets `--force`d past every time is a budget set wrong.

## boundary_review (opt-in)

Where the boundary review runs. `per_pr`, the default, runs it at every PR. `per_release` is for a
repo that releases often: eligible work takes its boundary review once per release batch instead
of at its own PR. The review is moved, not skipped: the release check refuses the release until a
boundary-stage review has read every merge since the last release, at its PR or in a release batch
review.

Eligible is derived, never declared: the branch's plan has at most three chunks, none declaring
`Critic mode:` or `Type: cumulative-final`, nothing it changed is a risk surface, and it changes at
most 10 judgeable files. That work's PR is covered by its inner review. In the same repo, a fix
tail after a blocker-free review may merge before a review reads it, deferred to that release
check; a tail on a risk surface still buys its verify round. BLOCKING findings clear only through
`verify-resolutions`, at either point.

The value in force is the repo's integration branch's, never a stacked unit's base: a PR needs
it at both the merge-base and that branch's tip, the release check at the tip. So the branch that adds `per_release` is still judged
`per_pr`, and so is one forked before the branch dropped it. A branch may drop it, never add it. Anything but exactly `per_release` (absent, null, a
typo, another case) reads `per_pr`. A PR in a repo whose integration branch does not resolve is
`per_pr`; the release check there takes this checkout's own value, the stricter reading for it.
The lane and the deferral read risk surfaces the same way: `risk_surfaces:` and
`boundary-patterns.md` as the integration branch holds them too, so a branch can add a surface,
never remove one.

**The release check blocks.** `check-releasability` refuses a `per_release` release, nothing
pending or not, with `boundary-uncovered:` while any entry `check-boundary-coverage` lists is not
covered, and `boundary-unevaluable:` when it cannot answer; `check-boundary-coverage --gate` exits
1 and 3 on the same verdict. Under `per_pr` both stay advice, except that `--gate` exits 3 on a
report it could not evaluate, and a `tail-deferred` tail (merged unread under `per_release`) still
refuses, exit 1. The route out of
`boundary-uncovered` is the release batch review: `/prawduct:critic cumulative` on the integration
branch's own checkout at its tip with a clean tree, where `critic-begin --mode cumulative` derives
the release span (`--span release` is the explicit form). It rates what no boundary review read
since the release anchor, or since the oldest such entry when one sits before the anchor. A blocker
it raises is fixed there and cleared by `verify-resolutions`. A merged branch's own blocker is not
re-checked: merging over it was the owner's call at the PR.

What a correct release can still meet, now that this blocks (each reads not covered unless said):

| Class | Blocks? | Route out |
|---|---|---|
| Squash merge (`direct`) | Yes, unless its PR review spans exactly the trees it landed (`batch-covered`) | The release batch review |
| Work committed on the base, a hotfix (`direct`) | Yes | The release batch review |
| A reopen commit's version bump | Only when `release_version_files:` was not declared at the anchor (`direct`) | Declare it (it counts from the next release); the batch review this time |
| Octopus merge (`unknown`) | Yes | The release batch review, which credits it like any merge |
| A merge of a history sharing no merge-base with the base (`--allow-unrelated-histories`, a subtree import), or one git could not diff or read (`unknown`) | Yes | The release batch review, which credits it by what it brought onto the base |
| A fragment no commit on the base added (untracked, or its branch unmerged): `unknown`, no commit | Yes, and no review can credit it | Commit or merge it, or delete a stray one |
| A pruned release's withheld scope, merged before the anchor | Yes | The release batch review, whose span then starts at that scope's first parent |
| #1250's base-advance transfer (`pr-transferred`) | No, covered. A transfer whose suite condition failed reads `uncovered` and blocks | The batch review, or the suite run its reason names |
| A boundary review recorded in another clone | Yes until synced | `prawduct-hook evidence sync` |
| Owed work whose every change is back to its content both at the release anchor and where the release span starts, or a merge that brought no judgeable change onto the base (`reverted`) | No, covered: nothing of it ships. A partial revert, or a revert of work the last release shipped, stays owed | — |
| No release anchor (no release file, no version tag) | Yes, `boundary-unevaluable` | Tag the commit your last release shipped (`git tag vX.Y.Z <commit>`) or cut with `cut-change-log`; with no release yet, opt in after the first |
| The walk since the anchor failed (`walk-failed`), an unreadable or newer-schema store, a refused fragment, an unresolvable base | Yes, `boundary-unevaluable` | Fix what the reason names (update the plugin for newer facts, `base_branch:` for the base) |

```yaml
boundary_review: per_release
```

## native_review_pairing (development builds only, on by default)

Only a development build of the plugin (a `-dev` version) reads this key. There, every
`cumulative` and `chunk` review also starts the host's native `/code-review` over the same
interval, at `high` (#1130, #1355). So does a `verify-resolutions` review when the review it verifies
is not itself a `verify-resolutions` review: the first fix round pairs, and the fix rounds after it
do not, and say so at dispatch (#1372). The native review runs beside the Critic's
reviewers and rates its own findings against theirs; once every reviewer has reported,
consolidation waits up to five minutes for that rated list, so the round's record holds both. An
item it rates BLOCKING is a BLOCKING finding of the round (`source: native`), cleared like any
other by a fix and `verify-resolutions`. An inner review's `NEXT-ACTION` says nothing more of the
list; a boundary review's points to the whole of it. Its text is kept per clone in `.prawduct/.native-reviews/`. An inner review of a working
tree is handed to the native review as a range whose working-tree end (and base, when no commit
holds it) is an unreachable commit over the reviewed tree; recording the run pins both reviewed
trees under `refs/prawduct/native-trees/` until the experiment stops. The native review runs in a
worktree of its own, detached at the reviewed head, and never moves this checkout's HEAD, index or
files (#1177). If HEAD leaves its branch during a review anyway, the review's `NEXT-ACTION` and
`critic-consolidate` say so, with the command that puts the work back on the branch.

Set `native_review_pairing: false` to opt this repo out. Only an explicit `false` does: the
pairing is the development build's default, so a misspelt value keeps it running rather than
silently ending the measurement. A released build ignores the key and never pairs.

## oversized_file_threshold_kb, evidence_store_threshold_mb (opt-in overrides)

Size thresholds for two advisories, as positive integers. `oversized_file_threshold_kb` (default
40, where KB is 1000 bytes) is the size above which a governance file earns the oversized-file
nudge. `evidence_store_threshold_mb` (default 50) is the size above which the clone-shared
evidence store earns the oversized-evidence-store advisory; at 50 MB one read of the store takes
about half a second. Both fail soft: an absent key, or a value that is not a positive integer,
uses the default, so a typo cannot silence a nudge or make it fire everywhere. Raise one when the
advisory names it and the size is expected for this repo.

## api_versioning_decided (advisory resolution fact)

The committed "answer store" fact the `api-versioning` sync probe consults. When the product
exposes a programmatic interface (detected from the code — web framework, OpenAPI/proto), the
probe raises a dismissable, auto-resolving session advisory until a versioning decision is
recorded — here, or under design_decisions.api_versioning_approach; either one resolves it. This
is the short form: the decision summary (e.g. "uri-path-v1", "header", "none-internal-only",
"deferred:<revisit-trigger>"). Unset/absent = undecided. Recording "none-internal-only" resolves
it; this is NOT a mandate to version.

## Backlog keys (structured backlog resolution conditions)

The shared "answer store" (committed) that backlog sync probes consult to know whether a migration
nudge is still needed. The per-clone nag log lives in `.prawduct/.advisories.json`; these committed
facts auto-resolve a teammate's advisory on next sync.

- **`backlog_format_version`** — set to 2 once `/prawduct:backlog migrate` has converted items to
  the [PFX-XXXX] structured format. Unset (or absent) means legacy/unmigrated; the
  `legacy-backlog-format` probe may nudge.
- **`backlog_prefixes`** — OPTIONAL declared prefix vocabulary for /prawduct:backlog validation
  (e.g. [STH, CRT, SYN]). Emergent by default; declare only if you want validation.
- **`backlog_backend`** — which backlog is live; one owner, `lib/backlog_selector.py`, answers it
  for every reader. Absent, it is inferred: GitHub Issues when `backlog_service_repo` is set, the
  markdown file otherwise — which is every product that has never set it. Values:
  - `markdown` — the product is staying on the markdown backlog PERMANENTLY: no GitHub remote,
    another forge, air-gapped, or an owner who does not want an Issues tracker. It resolves
    `backlog-service-migration-required` and NOTHING else — the format, schema and grooming nudges
    keep running, because a product staying on the file needs its hygiene more, not less. Set it
    with `/prawduct:backlog decline-migration <reason>`, which records the reason as a comment
    directly above the field; unset it by deleting the line. An actual cutover (the backlog-service
    repo scalar, written by `scrub`) wins if both are set — having migrated beats declaring you
    never will.
  - `issues` — GitHub Issues, stated rather than inferred; `backlog_service_repo` names the repo.
  - `external` — the backlog lives in a tracker prawduct cannot read, such as Jira, worked through
    the agent's connector for it. It wins over a `backlog_service_repo` left from an earlier
    cutover: prawduct then reads and writes neither GitHub Issues nor `.prawduct/backlog.md`, the
    advisories that read either store go quiet (a stray `TODO.md` is offered to the tracker
    instead of imported), the session briefing names the tracker instead of a count, and the
    adapter refuses its ops (`external-backend`) except `file-upstream`, which reports bugs to
    prawduct's own tracker. Name the tracker with `backlog_external_tracker`. How the tracker
    carries prawduct's items is the product's own, written by its agent to
    `.prawduct/backlog-tracker.md` from the questions in `docs/backlog-tracker-definitions.md`
    (`/prawduct:backlog define`); until it exists, the `backlog-tracker-definitions` advisory
    (`info`) says so.

  The value is read case-insensitively. Any other value is read as `external` — prawduct then uses
  neither of its own backlogs, so a typo cannot mean GitHub writes the owner asked to stop — and
  raises the `backlog-backend-declaration` advisory at `warn`. `external` with no tracker named, or
  `issues` with no repo, raises it at `info`. Either way it names what is wrong.
- **`backlog_external_tracker`** — under `backlog_backend: external`, the tracker's name as the
  owner says it (`Jira`, `Linear`); the briefing, the PR gate and `/prawduct:backlog` say it.
  Ignored on the other backends.
- **`backlog_external_item_url`** — OPTIONAL, under `backlog_backend: external`: a link template
  for one item, with `{key}` where the key goes (`https://acme.atlassian.net/browse/{key}`). The PR
  gate's `close-owed-at-merge` lines carry the link; without it they name the key alone.

- **`backlog_archive_scope`** — set to `open` by hand at cutover (beside `backlog_service_repo`)
  when the import ran with `--archive-scope open`, so the closed/archived items stayed off the
  tracker. Post-cutover `list` and add-time dedup cannot see them; the `backlog-archive-deferred`
  advisory (info) states that. Set it to `all` after a backfill, or delete it, to resolve.
  Absent means `all` or undecided; there is no other defined value.

Also read by the backlog probes:

- **`backlog_external_imports`** — list of external backlog files already audited via
  `/prawduct:backlog import` (resolves external-detected).
- **`backlog_last_groomed_at`** — ISO-8601 of the last /prawduct:backlog list|pick (resolves
  overdue-grooming).

```yaml
backlog_format_version:
backlog_backend:
backlog_external_tracker:
backlog_external_item_url:
backlog_prefixes: []
backlog_external_imports: []
backlog_last_groomed_at:
```
