# Issue #1324: the close reader as an importable Python module (requirements)

`status: draft · stage: requirements · area: session-continuity · kind: feature · added: 2026-12-23 ·
source: user (Draupnir PW1 to PW3) · issue: https://github.com/brookstalley/prawduct/issues/1324`

Related: #1310 (a close reader other programs can call, `documentation/issues/1310-requirements.md`),
#1311 (a version for the closing-line grammar, `documentation/issues/1311-requirements.md`), #1337
(the tracking item for the cluster), #1318 (`plugin/lib/__init__` and import closures). The reader's
code home is `plugin/lib/standing_block.py`.

## The need

Draupnir is a Python 3.14 service. It reads each finished turn once, in the step that stores the
turn and opens its asks, at a designed load of 20,000 turns a day. It will run prawduct's close
reader in its own process. So it needs the reader as a package it can add as a git dependency,
pinned to a commit of this repo, and import.

Two routes are closed by Draupnir's own rules. A subprocess per turn costs too much. A vendored
copy of the reader's source is a second copy of the grammar, which Draupnir doesn't hold.

This answers #1310's Q1 (where Draupnir runs the reader, and in what language) and settles #1310's
R12 in favour of option 2 or 3: a module with a stable function, with or without the CLI on top.
#1310 and #1311 say what the reading is. This item says how a program outside prawduct gets hold
of it.

## What exists today (read from code on `develop`, 2026-12-23)

- **The install holds no code.** `pyproject.toml` sets `[tool.setuptools] packages = []`. The repo
  installs only so CI's `pip install ".[dev]"` can read the dev extra. The comment there, the
  package-manager line in `.prawduct/artifacts/project-preferences.md` and a comment in
  `.github/workflows/tests.yml` all say nothing here is importable as installed.
- **The reader is one file with no prawduct imports.** `plugin/lib/standing_block.py` (647 lines)
  imports `re` and `typing.NamedTuple`, and nothing else. It reads no file, environment or clock.
- **Its import name is `lib`.** The hook and the tests put `plugin/` on `sys.path` and write
  `from lib import standing_block`. `lib` is too generic a name to install into another program's
  environment, and `plugin/lib/__init__.py` exports nothing (each name is imported from its
  own module).
- **Three things inside prawduct import the reader**: `plugin/lib/gates.py`, `plugin/lib/stage_line.py`
  and `cmd_stop` in `plugin/bin/prawduct-hook`. The plugin runs from its installed directory with
  no `pip install`, so those imports can't come to depend on one.
- **The function Draupnir wants doesn't exist yet.** The module has separate readers
  (`clear_verdict`, `disposition`, `contradiction`, `stage` and others) over a private walk. The
  single whole-turn reading is #1310's R1, the asks items are its R6 and R7, the corpus is its R13,
  and the grammar version is #1311. None has shipped.
- **Package metadata is called vestigial.** `pyproject.toml` carries `version = "3.13.2-dev"`, kept
  in step with `plugin/VERSION` by hand at release, and `requires-python = ">=3.14"`, which matches
  Draupnir.

## Goals

- **G1.** Draupnir adds one git dependency pinned to a commit, imports one name, calls one function,
  and gets the reading prawduct's own gates act on.
- **G2.** There is still exactly one copy of the reader. The package and the plugin run the same
  file.
- **G3.** What Draupnir depends on is small and named, and a change that breaks it fails a prawduct
  test before it reaches a commit Draupnir might pin.
- **G4.** Draupnir can tell, at the commit it pins, which grammar versions that reader knows, and
  can run prawduct's conformance cases against it.

## Requirements

**The package**

- R1. Installing this repo from git at a commit (`pip install "prawduct @ git+<repo>@<sha>"`, or
  the same line in Draupnir's dependency list) puts an importable reader in the environment. It
  needs no plugin install, no checkout beside it, and no `sys.path` change.
- R2. The installed import name is specific to prawduct and to the close. It is not `lib`, and it
  doesn't shadow or sit beside a top-level name another package is likely to use. The design picks
  the name, and it is then part of the public surface (R9).
- R3. The package has no runtime dependencies. It imports only the standard library, and importing
  it imports no other prawduct module: not `lib/__init__`, not `gates`, not the hook.
- R4. The package holds the reader and what the reader needs, and nothing else (see Q1). No
  governance module, skill, hook or template is installed with it.
- R5. **One file, two import routes.** The plugin keeps importing the reader from its own directory
  with no install, exactly as today. The package exposes the same source file under the R2 name.
  There is no second copy and no generated copy, and a test fails if the two routes ever resolve to
  different source.
- R6. `pip install ".[dev]"` keeps working for CI and carries the same dev extra. The package
  installs on Python 3.14 and up, as `requires-python` already says.
- R7. Importing the package does nothing but define names: no I/O, no environment read, no logging
  setup, no work at import time beyond compiling the reader's patterns.

**The function**

- R8. The package exposes #1310's R1 function: text in, the whole reading out. The reading carries
  the close (#1310 R3 to R5), the asks as items with each recommendation separate (R6, R7), the
  stage (R9), and the grammar version (R11, and #1311's R9). It is the same function the gates call,
  so Draupnir and the Stop hook can't disagree about a turn.
- R9. **A named public surface.** These names are public, and everything else in the module is
  private: the function, the type of the reading and of its parts, the constants for every value a
  field can take (dispositions, clear verdicts, close states, refusal reasons, stage states, item
  problems), the grammar-version constants (R13), and the corpus accessor (R15). The surface is
  declared in one place in the code, and a test pins it, so a rename or removal fails here.
- R10. The reading the function returns and the JSON #1310's R10 writes are one shape. A documented
  conversion turns the in-process value into exactly that JSON object, so a corpus case's expected
  JSON compares directly with what the function returned, with no mapping code on Draupnir's side.
- R11. The function accepts any `str` and returns a reading. It doesn't raise on any text: an empty
  string, a turn with no close, a huge turn, or text built to confuse it all come back as readings.
  The only error is a caller error, a value that isn't a `str`.
- R12. The function is pure and safe to call from any thread or task: no module-level state changes
  after import. Its cost is bounded for long input. The design states a size (lean: 1 MB of turn
  text) and a time it reads that in, checks the reader's patterns for catastrophic backtracking, and
  a test holds the bound. Turn text is model output, so it is treated as untrusted input.

**The grammar version**

- R13. The package exposes, as constants, the current grammar version and the full set of versions
  this reader reads (#1311's R10: the current one and the one before). Draupnir can check these once
  at start-up, or when it moves its pin, without reading a turn.
- R14. Every reading says which version it was read under (R8). The requirements state plainly what
  that does and doesn't give a pinned reader, because the issue asks for it "so Draupnir can refuse
  a version it doesn't know":
  - A reader can only report versions it knows. A close written in a **newer** grammar than the
    pinned reader knows comes back as `absent` or `ambiguous` (#1311's R13), not as an unknown
    version.
  - So the per-reading version lets Draupnir tell the current grammar from the previous one. It
    doesn't, alone, tell Draupnir that its pin has fallen behind. That is Q3, and it bears on
    #1311's Q1.

**The corpus**

- R15. #1310's conformance corpus (its R13, with #1311's version tags, R14) is reachable from the
  installed package at the pinned commit, as plain files, through a documented accessor. Draupnir's
  tests then run the cases that belong to exactly the reader it pinned, with no second checkout to
  keep at the same commit (see Q2).
- R16. The corpus stays plain files in the repo as well, at one path, in the format #1310 sets. The
  package ships those files. It doesn't hold a copy, and prawduct's own suite and the accessor read
  the same ones.

**Keeping it honest**

- R17. A check in CI builds the package from the tree, installs it into an environment with no
  plugin on the path, imports the R2 name, and runs the function over the corpus through R15's
  accessor. It also asserts what the built package contains: the reader, the corpus and nothing
  else (R4), with no declared dependencies (R3). This is the proof behind "importable as
  installed"; a test that reaches the reader through the `sys.path` shim doesn't prove it. Where
  the check runs (a test or a CI job) is the design's call, weighed against what a build costs in
  every suite run.
- R18. A change to the public surface (R9) or to the JSON shape is a release-note item of its own,
  in words Draupnir's owner can act on: what changed and what a reader must do. Removing or
  renaming is breaking. Adding is not. This is the same rule as #1310's R10, extended to the Python
  names.
- R19. Every statement that the repo packages nothing is corrected in the same change: the
  `pyproject.toml` comment, the package-manager line in project-preferences, the comment in
  `tests.yml`, and `documentation/project-structure.md` if it describes the install. A search for
  the claim, not only for `packages = []`, finds no survivor.
- R20. The package and its surface are documented in one place a reader's author is sent to: the
  dependency line, the import, the function, the reading's fields, the version constants, the corpus
  accessor, and the breaking-change rule. #1311's spec (its R1) points at it, and it points at the
  spec for the grammar.

**Sequencing**

- R21. The packaging (R1 to R7, R17) doesn't wait for the new function. It can ship first over the
  module as it stands, so Draupnir can add the dependency and prove its build early. R8 to R16 land
  with #1310 and #1311. Whether that is one plan or two is Q4.

## Non-goals

- Publishing to PyPI, or building wheels as release assets. Draupnir pins a git commit.
- Packaging the rest of `plugin/lib`, the hook or the skills.
- The stdin to JSON entry point. That is #1310's R10. It may ship, and Draupnir doesn't need it.
- Defining the reading, the asks parse, the corpus format or the version rules. Those are #1310 and
  #1311. This item delivers them through a package.
- Supporting Python older than 3.14, or a reader in another language. The corpus (R16) is what a
  reader in another language gets.
- A semantic-version promise for the package. The contract is the public surface, the JSON shape
  and the grammar version. `version` in `pyproject.toml` stays informational.
- Anything on Draupnir's side: its fake reader, its storage step, or how it gets turn text from aidc.
- Access to the repo. If the repo is private, Draupnir's build needs credentials for the git
  dependency. That is the owner's to arrange and nothing here changes it.

## Open questions

- Q1. **The reader alone, or the plugin's `lib` as it is?** The issue proposes the reader alone.
  The code agrees: `lib` is an unusable top-level name outside the plugin (R2), its `__init__`
  fronts every governance module, and Draupnir needs none of them. *Lean:* the reader alone. If #1310
  splits the reader across more than one file (the asks parse, the version table), "the reader" is
  that small set, still with no import outside it. *Ask the owner* only to confirm the issue's
  proposal stands.
- Q2. **Does the corpus ship inside the package?** The issue says "as plain files in the repo, so
  Draupnir's tests run the same cases against the commit it pins". A git dependency installs the
  package and not the rest of the repo. So either the corpus is package data (R15 as written), or
  Draupnir checks the repo out a second time at the same commit to find the files. *Lean:* package
  data. It keeps reader and cases at one commit by construction, at the cost of some test files in
  Draupnir's production install. *Ask Draupnir's owner* whether that cost is acceptable, and how
  large a corpus is too large.
- Q3. **How does Draupnir learn that its pin is behind the grammar?** With the reader pinned and
  #1311's Q1 leaning to "tell versions apart by shape", a session writing a grammar newer than the
  pin reads as `absent`, turn after turn, and nothing says why (R14). Options:
  1. **Accept it.** #1311's R11 keeps the previous version readable for a stated period and R16
     announces each bump, so the owner moves the pin inside the window. Nothing new is built. A
     missed window fails silently.
  2. **The reader reports a close it can see but can't read.** #1311's R13 already sends an
     attempted close to `ambiguous`. Draupnir alerts on a rise in `ambiguous` or `absent`. This is
     cheap, and it is a signal by inference, not a statement.
  3. **A marker in the text** (#1311's Q1, route 2). An older reader then reports "version N, which
     I don't read" exactly. It changes what every close looks like.

  *Lean:* option 1 plus option 2, and record in #1311 that a pinned in-process reader is the case
  that makes route 2 worth its cost if silent misses happen. *Ask the owner,* because this is the
  one place where the answer to this item changes the answer to #1311's Q1.
- Q4. **One plan or two?** R21 lets the packaging ship ahead. *Lean:* one plan for the cluster
  (#1310, #1311 and this item), with the packaging as its first chunk and #1311's spec as its
  second, since both are useful to Draupnir before the new function exists. Draupnir's first build
  runs on a fake reader either way, so nothing there waits.
- Q5. **Does the first packaged commit expose today's readers?** If packaging ships first (R21),
  the module's current functions (`clear_verdict`, `disposition` and the rest) are importable from
  that commit, before R9 names a public surface. *Lean:* the first commit declares an empty public
  surface and says so in the documentation, so nothing Draupnir could pin to is later withdrawn.

## Acceptance

- In a clean Python 3.14 environment with no prawduct checkout and no plugin install, installing
  the repo from git at a commit and importing the R2 name succeeds, and `pip` reports no
  dependencies installed with it.
- The built package lists the reader and the corpus files, and no other prawduct module.
- For every corpus case, the function's reading, converted by R10, equals the case's expected JSON,
  when run from the installed package and when run from the plugin directory.
- The Stop hook's gates and the installed package load the same source file. A test that swaps one
  route for a copy fails.
- Removing or renaming a public name, or a field of the reading, fails the suite with a message
  that names the breaking-change rule (R18).
- The function returns a reading for the empty string, for a 1 MB turn inside the stated time, and
  for a text built to make a pattern backtrack. It raises only for a value that isn't a `str`.
- The version constants (R13) equal the versions #1311's spec history lists as readable, and a test
  holds them together.
- A search of the repo for the claim that nothing here is importable as installed finds nothing.
- `pip install ".[dev]"` still installs the dev extra, and the existing CI jobs pass unchanged.
