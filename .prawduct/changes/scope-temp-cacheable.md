---
schema: 1
type: fix
scope: scope-temp-cacheable
date: 2026-12-01
title: The scope record's temp file is ignored, so testament can cache tests across commits
---
Owner ruling 2026-12-01. The scope-record producer (`tests/conftest.py`'s `write_scope_record`, run from
`pytest_configure`) staged its write as `.prawduct/.scope-XXXX.tmp`, a name git does not ignore. testament treats
the first unignored in-tree write in a pytest process as making every later test in it unkeyable, so prawduct
had no "same inputs" (tier 2) cache key on any test: 0 of about 2.69M judged results, where other Python
projects on the pool reach 10–25%. The worked producer in `plugin/docs/test-report-contract.md`, which products
copy, had the same defect with mkstemp's default `tmpXXXX` name.

Both now stage under prawduct's temp suffix (`.prawduct.tmp`), which the managed `.gitignore` ignores under
`.prawduct/`. `tests/test_temp_suffix.py`'s staged-rename sweep, which covered only `plugin/` and `tools/`, now
also covers `tests/conftest.py` and the python examples in `plugin/docs/`, and judges a `mkstemp` source by its
`suffix=` alone. Both producers remove the temp file when the write fails, since its name is now ignored.

## Consumer note
If you copied the worked pytest producer from `docs/test-report-contract.md`, change its `mkstemp` call to
`tempfile.mkstemp(dir=str(target.parent), prefix=target.name + ".", suffix=".prawduct.tmp")`. The default name
is an untracked file in `.prawduct/` that git does not ignore, written before any test runs, and a result cache
that watches the tree (testament) then caches none of your tests across commits. The managed ignore covers the
conventional report path under `.prawduct/`; a report kept elsewhere needs its own ignore line for `*.prawduct.tmp`.
Also unlink the temp file in the `except OSError` branch: its name is now ignored, so a failed write's leftover
would otherwise pile up unseen.
