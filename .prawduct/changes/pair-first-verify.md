---
schema: 1
type: chore
scope: pair-first-verify
date: 2026-12-25
title: on a development build, only the first verify round after a boundary or chunk review pairs the native review
---
Since 2026-12-23 every `verify-resolutions` round on a development build also ran the host's native
`/code-review`, and a finding it rated BLOCKING held the round. On fix rounds the native review found far
more than the Critic did, nearly all of it on the lines the fix changed, and it found as much on a later
fix round as on the first. So a branch that fixed what it raised drew another round, and that round
another. The owner decided the shape on 2026-12-25, ahead of #1372's checkpoint.

A `verify-resolutions` round now pairs only when the review it verifies is a `cumulative`, `chunk` or
`final` review. One that verifies another `verify-resolutions` round does not pair, and its dispatch says
why in a note. Such a round still checks the fixes to everything the earlier rounds raised, the native
review's blocking findings included, because those are findings of the earlier round's record.
`cumulative` and `chunk` rounds pair as before, and `native_review_pairing: false` still switches all of
it off. Released builds never paired and still do not.

What is given up: a defect that a second or later fix introduces is not read by the native review until
the branch's next paired boundary review. A repeat boundary review that carries files forward from the
last one does not pair, as before.

## Consumer note
On a development build, the second and later fix rounds of a review are shorter and no longer wait for a
native review. Nothing changes on a released build.
