---
schema: 1
type: fix
scope: test-scope-false-blockers
date: 2026-12-24
title: the test-scope checks block only on an import that adds a dependency
closes: [brookstalley/prawduct#1371]
---
The two checks on what a `conftest.py` imports blocked a merge on imports that changed nothing: a module the
root conftest already loaded through another import, and an import an autouse fixture makes only once a test
has loaded the module itself. In the calibration behind #1355, neither of those two findings was real.

- **An import that loads nothing new is not reported.** The check follows the conftest's other top-level imports
  through the product's modules. The imports a change adds are left out of that comparison, so two new ones that
  load each other are both reported. A module it cannot resolve or read is still reported.
- **An import guarded by `sys.modules` is not reported** (`"x" in sys.modules`, or a `sys.modules.get("x")` that found
  it). Every other condition still counts, by choice: the conftest behind the calibrated case also imports a
  large module under a "not a docker test" condition, which nearly every test runs.
- **One finding per module per place.** Two `from x import …` lines for one module were two blockers. A statement
  importing two submodules is one finding naming both, and `from app import core` is now named `app.core`, so an
  old import of one submodule no longer stands in for a new import of another.
- **The "cannot parse" line names the Python that read the file.** A product on a newer Python was told its valid
  file does not parse as Python. The file is still unread, and still a warning.

Checked on real reviews: over the 14 recorded reviews with such a finding, 10 distinct findings go, 10 stay and none
is new. Two of the 10 were duplicates. The seven from one product were each checked by importing its conftest's
modules in a real interpreter: all were already loaded, and the check's list of loaded modules matched the
interpreter's exactly (171 of 171). The last is the guarded import.

An import of a module that itself imports nothing from the product is still reported where nothing else loads it;
that is #1295, which waits on the owner.

## Consumer note
Fewer false blockers at the merge review. A `conftest.py` import is no longer reported when the conftest already
loads that module another way, or when an autouse fixture imports it only under `if "app.db" in sys.modules:`.
Waivers you added for those cases can be deleted. An import that does add a dependency still blocks, as before.
