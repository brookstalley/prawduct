---
paths:
  - ".prawduct/change-log.md"
  - ".prawduct/changes/**"
  - ".prawduct/change-log-archive/**"
  - "plugin/CHANGELOG.md"
  - "plugin/VERSION"
  - ".prawduct/artifacts/*release*"
  - "documentation/release-process.md"
---
# Learnings — release

- Under single-parent promotion, "did this ship?" is about TREE CONTENT, never ancestry: `git tag --contains` is a confident false negative. Compare the content against the release's tree.
- `check-releasability` pairs a change's `scope` with a plan's frontmatter `scope:` by exact string: one plan per shipped scope, and a copied scope misattributes the work silently.
- `check-releasability` grades which scopes ship, not the version it prints. Take the version tier from the final scope set, never from a release-prep draft.
