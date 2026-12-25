---
schema: 1
type: fix
scope: test-scope-false-blockers
date: 2026-12-24
title: the test-scope checks stop blocking on two kinds of import that change nothing
closes: [brookstalley/prawduct#1371]
---
The two checks on what a `conftest.py` imports blocked a merge on imports that changed nothing: a module the
root conftest already loaded through another import, and an import an autouse fixture makes only once a test
has loaded something itself. In the calibration behind #1355, neither of those two findings was real.

- **A new import the conftest already loads is not reported.** The check follows the conftest's unchanged top-level
  imports through the product's modules. If they already load every module the new import asks for, no test depends on
  more. `from app import db` may load a module or take a value, and the check does not try to tell which: such a line never
  proves `app.db` loaded, and a new one is reported unless something loads `app.db` by its full name.
  Imports the change adds excuse nothing, so two new ones that load each other are both reported.
- **An autouse import under `if "x" in sys.modules:` is not reported**, nor one under a `sys.modules.get("x")` that found
  it. The guard is taken at its word. Every other condition still counts, by choice: the conftest behind the calibrated
  case also imports a large module under a "not a docker test" condition, which nearly every test runs.
- **One finding per module per place.** Two `from x import …` lines for one module were two blockers. The finding names each
  line, so an answer recorded for two of them does not cover a third.
- **The "cannot parse" line names the Python that read the file.** A product on a newer Python was told its valid
  file does not parse as Python. The file is still unread, and still a warning.

The check only takes findings away, with one exception: a guarded import no longer stands in for an unguarded one from the
same package, so an import that loses its guard, or is added beside a guarded one, is reported.

An earlier version did more: it compared everything both sides loaded, followed renames and judged whether a guard
could be trusted. Three review rounds found 7, 4 and 6 blocking problems, most of them in those parts, so they were
deleted and the check rebuilt as a small addition to what `develop` had. Two more rounds found 7 and 3, mostly in how
the rebuilt check told a package's attributes from its submodules, so it no longer tries. A sixth found 3: two wrong
sentences in the docs, and a harmless import reported because of a `del` inside a function. A seventh found 1, a rare
way to delete a name that the check missed, so a module that mentions `__getattr__` or `sys.modules` now excuses no name
and deletions are not followed. An eighth found 1 of the same kind, and the owner accepted that kind as a known limit
(2026-12-24): a module can be made to load more code when a name is imported from it in ways its source does not show.
Such a miss costs test reruns, not a wrong result, and `determinism-scan` still lists the import.

Harmless imports of other kinds are still reported, as before: one that follows a renamed module, one that only another
fixture already loads, and a nested conftest's autouse import that a conftest above it loads. An import line edited to
take something else from the same package is still not reported, as before.

Checked on the 14 recorded reviews with such a finding: 9 of the 15 false findings go, the real ones stay and none is new.
Of the six left, four follow a rename, one repeats another fixture's import and one is loaded only through a
`from app import db` line. In 39 other reviews nothing changes. Also checked on 60,000 small generated projects, each
changed at random and imported in real Python: no import it dropped loaded anything new, apart from ones under a guard
that is always true. The same check on the version the fifth round rejected finds 30 such imports in 15,000 projects.

An import of a module that itself imports nothing from the product is still reported where nothing else loads it;
that is #1295, which waits on the owner.

## Consumer note
Fewer false blockers at the merge review. A new `conftest.py` import is no longer reported when that conftest's existing
top-level imports already load the module, or when an autouse fixture imports it only under
`if "app.db" in sys.modules:`.
A waiver you added for either case may no longer be needed: delete it, and put it back if the next review still reports
the line. One on a line that takes a name from a package (`from app import create_app`) usually is still needed. An
import that does add a dependency still blocks, as before.

Use the `sys.modules` guard only in a fixture that resets what a test has loaded: a module the test imports later is not
patched.
