---
schema: 1
type: fix
scope: retired-claims-scan-cost
date: 2026-12-24
title: the retired-claims check searches a file only for phrases whose key word is in it
closes: [brookstalley/prawduct#1385]
---
The check that finds surviving copies of a retired phrase ran every declared phrase's pattern over
every candidate file. Over this repo that was 7.8 s of CPU, so the test that runs it on the repo
itself hit its 30 s limit on a busy machine, twice on 2026-12-24. A phrase is now searched for
only in a file that holds its longest word, and a file's line index is built only when something
matched: 1.5 s of CPU, with the same findings.

The check itself was removed later in the same release (`critic-roster`), so nothing of this ships.

## Consumer note
none: the check this made faster was removed in the same release
