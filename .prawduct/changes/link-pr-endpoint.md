---
schema: 1
type: fix
scope: link-pr-endpoint
date: 2026-12-23
title: backlog link names a pull request end instead of passing GitHub's bare 422 through
---
GitHub's dependency and sub-issue endpoints relate issues only. Given a pull request at either end
they answer with a bare 422, which `prawduct-hook backlog link` passed through as "GitHub rejected
the request as invalid". That message names neither the pull request nor what to do. Observed
2026-12-23: `link <issue> --edge blocked-by --to <pr>`.

`link` on a native edge (`blocks`, `blocked-by`, `parent`, `child`) now reads both ends after a
`validation` refusal. When one is a pull request, the error names it and says GitHub's
dependencies or sub-issues relate issues only. It points to `--edge related`, or to linking the
issue the pull request resolves. A link that succeeds makes no extra read. Three cases keep
GitHub's own words: a 422 with no pull request involved, one whose ends cannot be read afterwards
(for any reason), and any `unlink` refusal. No unlink has been seen to fail this way, and advice
to link something would not fit one.

The test fake now refuses a pull request on its dependency and sub-issue writes, as GitHub does.

Not verified against live GitHub: whether a pull request on the blocked side (rather than the
blocker) is also a 422 rather than another code. The explanation covers any end once GitHub's
refusal is a 422.

## Consumer note
`prawduct-hook backlog link` now explains a refused `blocks`/`blocked-by`/`parent`/`child` link
whose end is a pull request, and points to `--edge related`. `unlink` is unchanged.
