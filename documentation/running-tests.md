# Running tests

How agents run this repo's tests. `AGENTS.md` points here rather than carrying it, because
everything in `AGENTS.md` is injected into every session and this is read only when running tests.

Run tests with `testament run`, not `pytest` directly. It sends this worktree (uncommitted
and untracked files included; ignored files such as `.env` never leave the machine) to
testament's runners and streams the results back. If no coordinator answers, it runs the same
tests here under this machine's test-slot cap and says so.

If `testament` isn't installed: `uv tool install --python 3.14
git+ssh://git@github.com/brookstalley/testament@main` (or `git+https://…`), then
`testament guide client`. Until it is, run `pytest` as before. To set testament up here,
ask the person for their pool's console address and follow `<console>/public/docs/start`
(a pool too old to serve that page has `<console>/public/docs/client` instead).

    testament run --json -- tests/unit/test_foo.py -k bar   # any pytest selection
    testament run --json                                     # the project's default suite

Read the JSON on stdout:

- `exit_code`: 0 all passed; 1 tests failed (a real red: fix it); 5 nothing collected
  (an existing selection; a path that does not exist is 2, `path_not_found`);
  75 the pool could not give a verdict and no test failed (a later run may); 2 anything else:
  a refusal or usage error, or a test that failed before the pool cut the run short. Read
  `verdict` first: when it is `unavailable` and `error.retryable` is true, run again; a
  `failed` verdict is a result and never retryable, so fix it rather than rerun it away.
  130 is an interrupt (no verdict). These codes are frozen: none changes meaning, a new one
  is announced a release ahead, and any other code is a failure (never fall back on it).
- `verdict`: `passed`, `failed` or `unavailable`, with `verdict_reason` (`passed`, `passed_flaky`,
  `tests_failed`, `session_failed`, `no_tests` or the `error.code`). A failed or errored test makes it `failed` whatever ended the
  run; `unavailable` (exit 75) is only the pool's own trouble, never a refusal.
  Key a script on `verdict` (and `error.retryable`) rather than `exit_code`: `verdict` carries
  the reason, and 0.46 moved "the pool could not decide" from 2 to 75 before the codes froze.
- `report.items[]`: one per test, with `outcome` (`passed`, `failed`, `error`, `skipped`,
  or `not_run`), `message` (pytest's failure text for a failed or errored test, or why a
  skipped test skipped) and `runner`.
- `report.session_failures`: present when a pytest session (a pool batch, or the one run
  here) exited non-zero after every test it ran reported, with no failing test to explain
  it (a conftest or plugin failing the session, a coverage threshold, an INTERNALERROR): the
  run is red (exit 1, `session_failed`) though its tests passed. Each entry has `runner`,
  `exit_code`, `kind`, `tests` and `message`, whose end is the session's output; fix what it
  names. A whole-session threshold fails on the pool, where each batch is a session.
  `report.sessions_unjudged`, in the same shape, lists sessions nothing judged (killed by a
  signal after they ended cleanly, an OOM or a kill at exit; or their exit unseen): with no
  test or session failed, that is `session_unjudged`, exit 75, verdict `unavailable`,
  retryable.
- `report.missing`: tests that were requested but never reported. A non-empty list is never a
  pass: `population_mismatch`, exit 2, verdict `failed` (a test of the project's own that hung past its timeout ends this way too, so it never falls back). When every missing test is also in `report.given_up`
  (the pool gave it up after the batches holding it were lost or crashed three times: runners
  dropped, or pytest died), the code is `batches_lost` instead, and it is retryable unless a
  test failed.
- `report.counts`: how many tests ended each way, over the whole run.
- `report.stopped`: present when `-x` or `--maxfail N` stopped the run on the pool after N
  failures (`limit`, `failures`, `not_run`; counted per suite). The tests it never started
  are `not_run`, never `missing`, and the run is a red: exit 1, verdict `failed`.
- `report.last_failed`: present when `--lf` or `--ff` ran on the pool, from the failures
  this machine recorded for this worktree's last runs (`recorded`, `matched` of `collected`,
  and what `ran`: `failed`, `failed_first`, `all` or `none`), as pytest would choose.
- `fallback`: present when the tests ran on this machine instead of the runners. Flags
  that need one local pytest process (`--sw`, `--nf`) always run here;
  `fallback.reason` names the flag. `-n` doesn't: the pool is sent the selection without
  it, since it splits the tests itself, and `notes` says so. Flags that need a terminal
  (`--pdb`, `-s`, `--co`) are refused under `--json`.
- `setup`: present when testament isn't fully set up for this repo or machine. The tests
  still ran; tell the person, and point them to the `guide` command it names.
- `report.advice[]`: what the run advises, none of it a test result. Kind `cache` (also
  `report.cache.advice`): what keeps the most tests from ever being reused, each cause with
  its `share` of the run and a one-line `fix`. Kind `slow_test`: one test that delayed the
  run, with its `delay_s`; split or parametrize it, or make it cheaper. Kind `slow_batch`:
  the batch that ended the run late, with its `cause` (`group`, `slow_test`, `pool` or none);
  for a group, give its tests finer group keys. Kind `upgrade`: the pool runs a newer
  testament than this machine (`coordinator_version`, `client_version`); run its `command`,
  which replaces only the testament tool, and the next run uses it. Kind `areas`:
  more than 5,000 of a suite's tests ran in no area (`tests`, `declared`); declare areas
  (`testament guide project`, "Areas within a suite") when that is your task, or tell
  the person. Kind `agent_block`: this repo's copy of these instructions is older than the
  client's (`files`, `block_version`, `current_version`); replace it with what
  `testament guide agent-block` prints, keeping the repo's own additions, when that is
  your task, or tell the person. Kind `retry_flaky`: which of a run's failures have flipped
  before (`tests`, `suite`), on a run that asked for no retry, and that `--retry-failed`
  would retry them once on another runner; it is `info`, and acting on it is the person's
  call. Kind `process_dependent`: one of the run's tests contradicted the cache recently (a
  pass, then a failure on the same inputs) while running with fewer of its own file's
  tests than the pass did (`test`, `prior`, `run`, `says`, `hint`): its result likely
  depends on what ran earlier in its process; fix the test (run `pytest <id>` alone and
  look for module-level state, mocks bound at import, fixtures relying on an earlier
  import) when that is your task, or tell the person. Kind `setup_unstable`: a file the
  suite's `[setup] outputs` names that runs of this tree built two ways on one platform
  (`path`, `platform`, `digests`): no result that read it is served from the cache there;
  make the step that builds it reproducible (a fixed build directory, no timestamps or build
  ids, one toolchain on every runner) when that is your task, or tell the person. Kind
  `cache_contradicted` (always important): a pass the cache held failed in this run; tell the
  person, and run its `command` to investigate when that is your task. Every entry has an `id`
  (its kind and eight hex digits, stable while what it names is unchanged), a `severity` and
  a one-line `headline`; entries are ordered `cache_contradicted`, then `upgrade`, then the
  other important ones by delay, then `info` (cache, slow tests, slow batch, retry flaky, process dependent, setup
  unstable). `important` is every `upgrade`, every `areas` and every `agent_block`, a
  `slow_test` that delayed the run over 30 s, a `slow_batch` that did, from a group, and the `cache`
  advice when at least a quarter of a full run's tests are uncacheable and not declined; a batch slow from a slow test is `info` (its test's entry carries it), and one slow from the
  pool is no advice at all, only a figure (the pool's operator hears of it). Important entries are the last lines of the run's output (stderr
  under `--json`), at most three, as `testament ADVICE [<id>]: <headline>`, then `testament
  ADVICE: <n> more in report.advice`; they print on every run while they hold, because a
  wrapper's log tail is often all that gets read. When you see one, run the upgrade, or fix
  the test, group or cache cause or refresh the block it names when that is your task, or
  tell the person. The rest (`info`,
  smaller cache causes included) appears about once a day per project, and again at once when it
  names something new; `report.advice_state` is `throttled` on the runs in between. When it's
  non-empty, tell the person, and act on it only when that is your task, except `upgrade`,
  which you run. `--advice always` (or `TESTAMENT_ADVICE=always`) shows every entry on every
  run while you work through fixes, and `never` hides all of it. The same text goes to stderr
  for whoever watches. An entry's `docs` links the guide section that fixes it;
  `testament guide optimize` prints the whole guide to fast, cacheable tests.
- `report.durations`: every run, the shape of its test time (mean, stdev, median, p90,
  p99, max, the five longest and their share) for its tests, files and groups, and how
  parallel it ran. `report.slow_tests` and `report.slow_batches` are the figures behind the
  slow-test and slow-batch advice, on every run and never throttled: how much later the run
  ended because of each (`delay_s`), at most five tests and one batch. `report.long_poles`
  is the older long-pole figure, kept for older clients.

Progress (request accepted, tests collected, each failure) arrives on stderr as the run
goes; stdout is the envelope alone. A run that ends `upgrade_required` with a message
naming an install command comes from a testament too old to have `upgrade` advice,
which the pool no longer serves: run that command, then run again (one that names
none means the coordinator is the older side: tell the person). Keep one envelope per run, in a file of its own in a temp
directory that you age out, so a failure can be re-read without running again. Give each run
a fresh file name (`mktemp`): agents running at once on one machine, or sharing one scratch
directory, otherwise overwrite each other's envelopes, and the one read back is another run's.
Before acting on an envelope read from a file, check it is your run's: its `request_id`
holds the ids your run named on stderr (`request <id> accepted`, one per suite the pool ran;
several are joined with commas). A run that fell back to this machine names none. When you
need only the verdict and the tests that didn't pass, run `testament run --json=summary`:
the same envelope, but `report.items` lists only the tests that failed, errored, skipped or
never reported, each with its `outcome` and `message` (a skip is not a failure: read
`outcome`; `report.detail` is `"summary"`); `report.counts`, `report.missing` and
`error.ran` still describe the whole run.

A test that fails and then passes when you run it again may be flaky, not fixed. Before
deciding, `testament history '<test id>' --json` shows its past runs here and on the
pool, newest first, each with its outcome, runner, commit and failure text, and how often
it flipped on one tree. `testament report --json` ranks the project's slowest and flakiest
tests and those failing only on some runners.

A run with `--retry-failed` (or `[retry] failed = 1` in the manifest) retries each failed
test once, alone, on another runner when one can take it. A test that passed only on its
retry carries `flaky` (its first outcome, runner and failure text), is listed in
`report.flaky`, and makes `verdict_reason` `passed_flaky`; the run passed (exit 0). A flaky
test isn't yours to fix and testament tracks it (`testament history`, `testament report`):
tell the person, and don't rerun the run to clear it. A test that failed on both attempts
carries `retried` and is a real red. `report.retry` says what was retried, or why nothing
was (`skipped.reason`, for example `too_many` failures, a `missing` test, a `stopped` run, a
non-pytest or exclusive suite, an older coordinator, or a run that ran here).

`testament status` shows the runners and what's queued.

This is testament agent block v8. When a newer testament changes it, `testament run`
says so on every run, and `testament guide agent-block` prints the current one.

Until testament is installed here, record evidence the way "Recording evidence" below describes
for a machine without testament.

## Recording evidence

`prawduct-hook test-evidence record` records the boundary run, and it runs on the pool. The
first `test_commands` entry in `.prawduct/project-state.yaml` is
`testament run --junit-xml {junit_xml}`, and the recorder ingests the JUnit report it writes.
If no coordinator answers, testament runs the same tests on this machine and the recorder takes
that run the same way. The other two entries run on this machine: the collector's node suite,
and the tests the pool selects out because runners have no git history and no local prawduct
state, meaning the backlog cache and the evidence store (`requires_history`,
`requires_local_cache`). Together the three entries are the whole suite. They share no test, so
`prawduct-hook test-evidence record --parallel` starts all three at once and the record takes
as long as the slowest of them rather than their sum.

The manifest turns on testament's retry (`[retry] failed = 1`): a test that fails is run once more,
alone, on another runner. One that passes there is a flake. The run passes, and testament's JUnit
report marks the test with a `<flakyFailure>`, which the recorder keeps as a `flaky` entry that
`test-status` and the handoff print. One that fails again is red. That retry is the only rerun a
failure gets: a red run is fixed, never rerun until it passes.

A run that reaches no result leaves no report, and the recorder refuses to record it. So does a
command that exits non-zero while its report shows no failing test, which is what a pool run
reporting `population_mismatch` looks like. A refused or interrupted record does not leave the
previous green in place: the recorder marks the standing record void before it runs anything.
While that run is going, `test-status` prints `running:` with the elapsed time and an estimate
from the last run, a worktree's first run included; wait for it with `prawduct-hook test-status
--wait` (exit 75 if its timeout passes first) rather than starting a second run. If the recorder
dies without recording, `test-status` prints `stale (interrupted):`. A run on another machine,
whose process this one cannot check, reads as interrupted once it is three times the last run's
duration old (at least 30 minutes).

Recording needs `testament` and node installed: any command that cannot start fails the whole
record. On a machine without testament, run the two suites yourself and ingest both reports in
one call:

    uv run --extra dev python -m pytest tests/ --junit-xml=/tmp/py.xml -q
    node --test --test-reporter=junit --test-reporter-destination=/tmp/node.xml collector/test/*.test.mjs
    prawduct-hook test-evidence record --from-junit /tmp/py.xml --from-junit /tmp/node.xml

A plain `pytest tests/` run already includes the marked tests, so these two reports are the whole
suite.

## In CI

`.github/workflows/tests.yml` runs the pytest suite through `tools/ci-suite.py`, whose docstring
is the reference for what follows. The `-m` expression in `.testament.toml`'s `command` splits the
suite in two: the pool's share, and the tests it selects out (they need git history or a clone's
local state, which a runner has neither of). Three jobs run them, and a small job in front decides
whether a pull request needs them at all:

- **`plan`** exists only for a pull request from a branch of this repository. It skips the pull
  request's other jobs (they report as skipped) when two things hold:
  the merge commit's tree is the tree of the head the event names, which is so when the base was
  merged into the branch before the PR opened; and GitHub lists a `push` run of this workflow for
  that head that is queued, running, or finished green or red, so that run is the verdict. It
  installs nothing and holds no pool key; its token is the workflow's own with `actions: read` added.
  It runs in full instead when the base moved on without being merged in, when no such push run is
  found (a commit pushed with a workflow's own token starts none; a run can be cancelled; a push run
  not yet registered when the PR run asks lands here too), and whenever the answer is in doubt. A
  fork's pull request has no `plan` job and runs in full, unless the fork edits the workflow file,
  which its diff shows. The stage always exits 0 and the job is `continue-on-error`, so a failure of
  `plan` itself does not fail the run and the jobs below it run.

- **`pool`** holds the pool's key. It downloads the pool's own CLI build from the pool's console,
  runs `testament run --no-fallback` on the pool's share, and says whether the pool ran it. It
  installs nothing from a package index and runs no test, which is why it may hold the key.
- **`pytest-local`** runs the tests `.testament.toml` selects out, beside `pool` rather than after
  it: what it runs does not depend on the pool, so it starts as soon as `plan` allows. It is given
  no secret and reads nothing from `pool`.
- **`pytest-fallback`** waits for `pool` and runs the pool's share on GitHub's runner when the pool
  did not run it, whatever `pool`'s result; it is skipped when the pool did run it. It is given no
  secret, and reads only `pool`'s word on where the share ran. A pull request from a fork always
  runs it: it gets no key. It runs plain pytest, so it has no retry: a test that flips is red
  there where the pool would have passed it as a flake.

Each job's summary on GitHub says what it ran.

Three repository settings feed it (*Settings → Secrets and variables → Actions*):

- `TESTAMENT_KEY`, a secret: a client key made for this CI in the pool's console (People, **+ New
  client key**). Revoke it there when CI should stop using the pool.
- `TESTAMENT_COORDINATOR`, a variable: the pool's wire address, the one `testament run` submits to.
- `TESTAMENT_CONSOLE`, a variable: the address the console is opened at, `https://…`. The CLI
  build is downloaded from it.

Reading a red or yellow run:

The runner decides by the `verdict` testament's envelope carries, not by its exit code.

- **A warning on `pool`, "the pool could not be used"**: the pool could not give a verdict twice
  (`unavailable`: unreachable, no runner, a lost connection or batches), its console did not
  answer or was busy, or the run took longer than the ten minutes the runner gives it. `pool`
  passes, `pytest-fallback` ran the pool's share, and it and `pytest-local` are the verdict.
  Nothing to fix in the repository.
- **`pool` failed with "this workflow cannot use the pool"**: an ending that is neither a result
  nor an outage. The error names it. Often it is the key (refused or revoked) or a missing
  variable, but it can be an error the pool reports about the run itself, such as
  `population_mismatch` (a requested test never reported), or a manifest selection the runner
  cannot complement. `pytest-fallback` still ran the pool's share, so it and `pytest-local` say
  whether the tree is sound, and `pool` stays red until the cause is fixed. Read the named error
  before replacing the key.
- **`pool` failed with failing tests**: the pool ran the suite and tests failed there, even when
  the run was then cut short. Each of them already had testament's one retry and failed it too,
  so it is a real red, fixed as a defect. The run is never sent to the pool again to clear it.
  `pytest-local` ran the tests the pool leaves out, and `pytest-fallback` is skipped: the pool's
  red is the verdict.
- **`pool` passed with warnings, "Passed only on retry"**: a test failed and then passed on
  testament's retry (`[retry] failed = 1` in `.testament.toml`, one retry, alone, on another
  runner). The run is green and the summary names each such test with its first failure; the
  runner it failed on is in `testament history '<test id>'`. A flake is not fixed by the retry: it
  gets a backlog item of its own, filed by hand through `/prawduct:backlog` (titled `Flaky test: <id>` where that fits, the full id in its body)
  when only CI saw it, because the session-start advisory that asks for one reads only runs this
  clone recorded.
- **Failing tests** are named in the summary whichever machine ran them.
