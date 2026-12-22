# Issue #1295: the P2 autouse detector blocks P11's own suite-pinned owner (Requirements)

`status: draft · stage: requirements · area: tests · added: 2026-12-04 · source: user (consumer
report, 3tears) · issue: https://github.com/brookstalley/prawduct/issues/1295`

Related: #1243 (taught the review regime P1-P8 and shipped the detector), #1244/#1276 (the
measured `test-uncacheable` check, which names P11 causes), `plugin/docs/test-determinism.md`
(the catalogue: P2 and P11 rows, § What the review detects), `plugin/lib/determinism_lint.py`
(the detector).

## Problem

P11's remedy is "one owner per source, which the product calls and the suite replaces". In pytest
the natural way for a suite to replace that owner for every test is an autouse fixture in the root
`conftest.py`:

```python
@pytest.fixture(autouse=True)
def _frozen_clock(monkeypatch):
    from myapp import clock
    monkeypatch.setattr(clock, "now", lambda: FIXED)
```

The `test-scope-autouse` check (P2) reports exactly this shape, and it is **blocking at the merge
boundary** (`test-determinism.md` § What the review detects). So following one pattern's remedy
trips another pattern's block, and the catalogue does not say how to avoid it. The consumer was
told by hand: use an env-var pin, else waive with a reason.

### What the detector does today (read from code, 2026-12-04)

- `determinism_lint.python_sites` (`plugin/lib/determinism_lint.py:455-470`): in any `conftest.py`
  under a test tree, every function decorated `fixture(..., autouse=True)` is walked with
  `ast.walk`, and every `import` / `from ... import` inside it whose top-level name is first-party
  is a site. The key is `(conftest path, fixture qualname, imported module)`.
- Nothing about the imported module is read: a stdlib-only leaf counts the same as `myapp.core`.
- Only sites a change introduces are reported; a key the base also carried is not.
- *First-party* (`_first_party`, `:211`) means a package or module at a project root (a directory
  holding `pyproject.toml`, `setup.py` or `setup.cfg`) or its `src/`, outside test dirs.

### What P2 is meant to cost, and what this shape actually costs

P2's stated cost is "every test depends on every module: reuse and closure breadth". An autouse
fixture that imports a module adds to every beneath-the-conftest test's closure:

1. the imported module itself;
2. every package `__init__.py` on its dotted path (`from myapp import clock` runs
   `myapp/__init__.py` first);
3. the first-party closure of 1 and 2.

When 2 and 3 are empty or trivial, the added breadth is one small, rarely edited file. An edit to it
re-runs every test beneath the conftest, which is the honest price of a suite-wide pin, and is the
same price an env-var pin pays through the conftest itself. The rule over-reaches only for this
case. It does **not** over-reach when the owner's package `__init__` eagerly imports the app,
which is common, and which turns a "leaf" import into P1.

### A claim in the issue that does not hold as written

The issue says prawduct's own suite avoids the block with the env-var pin (`lib/clock.py`
`FROZEN_ENV`, set by the root conftest, no import). The env pin is real, but it is not why
prawduct's suite is clean:

- `tests/conftest.py:91` imports `from lib import clock` at **module level** in the root conftest
  (a P1 shape), to read `FROZEN_ENV`'s name.
- `tests/conftest.py:566-580`, the autouse fixture `_never_post_to_the_live_collector`, imports
  `from lib import contribution`.
- Neither is reported because `lib` lives under `plugin/`, which holds no project file, so `lib` is
  not first-party to the detector at all.

So prawduct's suite is not evidence for either option; it is invisible to P1 and P2. That is a
separate blind spot (a plugin-style tree put on `sys.path` by the conftest; the docs already say
"a tree put on the import path some other way is not seen"). It is out of scope here and should be
filed on its own, but it means the acceptance test cannot be "prawduct's suite stays green".

## Goals

- **G1.** A consumer who follows P11's remedy in the natural pytest shape meets no P2 block **when
  that shape costs what P2 guards against no more than any suite-wide pin must**.
- **G2.** Where the shape does carry P2's cost, the finding tells the consumer the shape that
  avoids it, in the finding text and in the catalogue, instead of leaving them to discover a
  waiver.
- **G3.** P2 keeps catching what it exists for: an autouse fixture that widens every test's closure
  to the app.

## Options

The issue offers two. They are not exclusive.

| | Option 1: name the env pin as the prescribed form | Option 2: exempt a leaf import from P2 |
|---|---|---|
| Change | Docs only: P11's remedy and P2's row name the env-pin shape; the finding text points to it | Detector: an autouse import of a *leaf* is not a site; docs say what a leaf is |
| G1 | No: the natural shape still blocks; the consumer must restructure | Yes, for a true leaf |
| G2 | Yes | Only with the doc half of option 1 |
| G3 | Unchanged | Kept, if "leaf" includes the package `__init__` chain (below) |
| Cost to the product | A test-only env read in production code; reaches subprocesses, which a monkeypatch does not | None |
| Cost to the detector | None | One more blob read per autouse-imported module and its ancestor `__init__`s, per side |
| Runner-neutral | Yes | The leaf definition is per language; Python only today, like every rule |

**Recommendation: both** — option 2 in the detector, and the doc half of option 1 so the finding
that still fires (non-leaf) names both ways out. The env pin stays a documented choice for a
product whose clock must also reach child processes (prawduct's own reason, `lib/clock.py`
docstring), not the only accepted form.

## Requirements

**R1. Leaf exemption.** An import inside a conftest autouse fixture is not a `test-scope-autouse`
site when the imported module is a *leaf* on that side's tree. A module is a leaf when, at module
level (outside `if TYPE_CHECKING:`, matching the existing exemption):

- the module itself imports no first-party module, and
- every package `__init__.py` on its dotted path imports no first-party module other than
  submodules of that package that are themselves leaves — simplest acceptable reading: imports no
  first-party module at all.

A module the detector cannot read or parse on that side is **not** a leaf (fail toward reporting,
since the check is blocking only for introduced sites and a waiver exists).

**R2. Exemption is evaluated per side, so losing it is an introduced site.** If a change adds a
first-party import to a leaf (or to an ancestor `__init__`), an existing autouse import of it
becomes a site in head that was not one in base, and is reported on that change at the conftest
line, even though the conftest was not edited. The finding says which file made it stop being a
leaf. (This is the same "a change can create a site in a file it did not touch" class the module
docstring already lists; the files to read are every module an autouse fixture imports.)

**R3. Scope of the exemption.** R1 applies to `test-scope-autouse` only. A **module-level** import
in the root conftest stays a `test-scope-conftest` (P1) site whether or not the module is a leaf;
P1 is out of scope for this issue. *(Open question Q2.)*

**R4. Finding text names the ways out.** A `test-scope-autouse` finding on a non-leaf says, in its
detail: make the fixture opt-in; or pin a leaf owner (name what stopped it being one); or pin by an
environment variable the owner reads; or waive with a reason.

**R5. Catalogue.** `plugin/docs/test-determinism.md`:

- P11's remedy says how the suite replaces the owner without a P2 cost: an autouse fixture
  importing a leaf owner, or an environment pin the owner reads (with when to prefer each:
  the env pin reaches child processes).
- § What the review detects: the P2 bullet states the leaf exemption and its definition, replacing
  "imports any first-party module".
- Module docstring of `determinism_lint.py` says the same, in the same change (core rule: every
  artifact describing a mechanism agrees).

**R6. Loopholes are named, not chased.** The docs say that a pytest plugin entry point and a
string-target `monkeypatch.setattr("myapp.clock.now", ...)` both import at runtime and so carry
the same closure cost, though the static check cannot see them. They are not detected by this
change; the measured check (`test-uncacheable`, closure breadth from the runner) is where they show.

## Acceptance

- **A1** (detector test, R1). A root conftest autouse fixture importing `myapp.clock`, where
  `myapp/__init__.py` and `myapp/clock.py` import only stdlib, introduces no finding.
- **A2** (R1, G3). The same fixture, with `myapp/__init__.py` importing `myapp.core`, is reported;
  and with `myapp/clock.py` importing `myapp.config`, is reported.
- **A3** (R2). A change that edits only `myapp/clock.py` to add a first-party import, under an
  existing autouse fixture importing it, is reported at the conftest line, and the detail names
  `myapp/clock.py`.
- **A4** (R1). An import under `if TYPE_CHECKING:` in the leaf does not disqualify it.
- **A5** (R3). A module-level `from myapp import clock` in the root conftest is still a
  `test-scope-conftest` site.
- **A6** (G2, R4). The non-leaf finding's detail names the opt-in, leaf, env-pin and waiver routes
  (assertion on the rendered string).
- **A7** (issue's acceptance). Both shapes the issue names are pinned: the env pin (conftest sets
  an env var, imports nothing first-party) produces no finding, and the leaf-import fixture
  produces none.
- **A8** (R5). The P2 bullet and P11 remedy in `test-determinism.md` and the detector docstring
  state the leaf rule; a grep for "imports any first-party module" over `plugin/` returns nothing.

## Out of scope

- prawduct's own `lib` being invisible to the detector (see "A claim … that does not hold").
  File separately.
- Any change to P1, P3/P4 (`test-clock-*`) or the measured check.
- Languages other than Python (no rules exist for them today).

## Open questions for the owner

- **Q1.** Option 2 + doc (recommended), or option 1 alone (docs only, natural shape keeps
  blocking)? The issue's acceptance accepts either.
- **Q2.** Should the leaf exemption also relax P1 for a module-level leaf import in the root
  conftest? The cost is the same as R1's; recommended no for now, because a module-level import is
  a habit worth discouraging even when cheap, and nobody has reported it.
- **Q3.** Leaf strictness for ancestor `__init__`s: "imports no first-party module" (simple, may
  reject a package whose `__init__` re-exports one leaf), or "imports only leaves" (recursive)?
  Recommended the simple form until a consumer hits it.
