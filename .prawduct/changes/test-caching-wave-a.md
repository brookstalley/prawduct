---
schema: 1
type: feature
scope: test-caching-wave-a
date: 2026-12-02
title: The uncacheable-tests advisory now points to the janitor's test sweep for projects on testament
---
Owner rulings 2026-12-02. A product on testament that gets the `uncacheable-tests` advisory
is now pointed at the janitor. The janitor offers to work through the causes as one piece of
work, with a before-and-after measurement. A product not on testament sees none of this.

- **The advisory names a route.** Its agent line is `/prawduct:janitor scope=tests`, and its
  owner line says the janitor's test check offers a sweep and starts it only on a yes.
- **The janitor offers the sweep.** The Test Fitness theme offers the test-efficiency sweep only
  where the product has a `.testament.toml`. Its brief, `skills/janitor/test-efficiency-brief.md`,
  is filled in by the janitor and dispatched to a lead agent once the owner says yes. Its Measure
  section includes closure breadth, which #1244's success check compares.
- **Reviews stop reporting test files no rule reads.** A changed test file in a language the
  determinism detector has no rules for no longer adds an "unchecked" line to every review. It
  still never counts as passed: the review record answers no count, and the janitor's
  `determinism-scan` lists those files. A change touching only such files reads no tree. The
  architecture norm was amended to match, by owner ruling.

## Consumer note

If your product runs its tests on testament and the session briefing shows the `uncacheable-tests`
advisory, ask for the janitor's test sweep (`/prawduct:janitor scope=tests`). It works through
the causes in one branch and reports before-and-after figures. Products not on testament see no
change, except that reviews of test files in languages other than Python no longer carry an
"unchecked" line.
