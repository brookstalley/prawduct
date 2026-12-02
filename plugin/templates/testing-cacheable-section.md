<!-- A section for this product's testing document (often docs/testing.md), offered when
     `project-preferences.md`'s `Test caching` row is turned on. Adapt the commands to this
     product's runner and suites; keep the rule. -->

## Cacheable tests

`Test caching` is on for this product: every test must be cacheable by the runner, or declared
uncacheable on purpose. Tolerance is zero.

- **On every run of tests you wrote or changed**, read each test's cache note
  (`testament run --json`, `report.items[].cache`: `why`, `reason`, `at`, `via`).
- **A test uncacheable for a cause nobody declared** is fixed by the matching pattern in prawduct's
  `docs/test-determinism.md`, at the site the note names (`at`), not on the test it shows on.
- **Declare it instead** only when the uncached read is the test's subject: an
  `@pytest.mark.uncacheable("why")` marker or an `[[uncacheable]]` entry with a `why` in
  `.testament.toml` (`testament guide` says how).
- **A run that fell back to the local machine** carries no cache notes: it was not checked, so say
  so rather than report a pass.
- The merge boundary review blocks an undeclared cause the work brings in.
