#!/usr/bin/env python3
"""Run this repo's pytest suite for CI: on testament's pool when the job can use it, on the CI
job itself when it cannot. Three stages, which CI runs as separate jobs (GitHub's word; on the
self-hosted CI they are steps, each its own container):

    python tools/ci-suite.py pool       the job that holds the pool's key
    python tools/ci-suite.py local      the job that runs the tests the pool never runs
    python tools/ci-suite.py fallback   the job that runs the pool's share when the pool did not

The suite runs on the owner's self-hosted CI for every push to a branch of this repository, and
for a pull request whose merge result is not already its head's tree; there the three stages are
three steps, each its own container, and the collector's node suite a fourth, reported together
as one check. A pull request from a fork never reaches that CI: `.github/workflows/tests.yml` runs
it on GitHub's runner, which gives a fork no secrets, as `local` and `fallback` with no word from
a pool, so between them the whole suite runs there with no key in reach.

The suite is split in two by the one `-m` expression in `.testament.toml`'s `command`: the tests it
selects are the pool's share, and the tests it selects out (they read git history or a clone's
cache, which a pool runner has neither of) are the local share. `local` runs its share whatever
the pool does, so it runs beside the pool rather than after it. `fallback` waits for the pool and
runs the pool's share on the job only when the pool did not run it; CI skips that job when the
pool did. The two shares are each other's complement, so between them the whole suite runs, and
each runs once.

`pool`, `local` and `fallback` are separate jobs, each with its own machine or container and so
its own process tree, because the key must not be within reach of a test. Keeping it out of pytest's environment is not enough: a
process can read its parent's environment (`/proc/<ppid>/environ`), and whatever a test imports
runs as the same user. So the `pool` stage installs nothing from a package index and runs no test,
and the two stages that run pytest are never given the key. `pool` tells `fallback` where the
pool's share ran, as one word; `local` needs no word from it.

The `pool` stage reads three settings from the environment:

    TESTAMENT_KEY          a client key for the pool (a CI secret)
    TESTAMENT_COORDINATOR  the pool's wire address, which `testament run` submits to
    TESTAMENT_CONSOLE      the pool's console (https), which serves the pool's CLI build

What each stage does, and which jobs can fail. `local` runs the local share in every row:

    no key                         `pool` passes and says so; `fallback` runs the pool's share.
    a key, and the pool answers    `pool` takes the pool's result for its share; `fallback` is
                                   skipped.
    a key, and the pool cannot     `pool` passes with a warning; `fallback` runs the pool's share.
    be reached                     An outage says nothing about the tree.
    a key, and the pool refuses    `pool` fails; `fallback` runs the pool's share, so the tree
    it, or a setting is missing    still gets its verdict. CI has stopped using the pool, and
                                   a red job is the only thing that says so to the person who
                                   can fix it.

A manifest whose selection cannot be read is refused by every stage that reads it: `pool` fails
before asking the pool, and `local` and `fallback` each run the whole suite and fail, so the tree
still gets a verdict and nothing says green.

Anything not known to be an outage is a refusal: the two are told apart by the `verdict` the
pool's envelope carries (`unavailable` is an outage; a `failed` test is the tree's result) or by
what the console answers, and an ending this file does not recognise fails the job rather than
passing as a fallback nobody reads.

A failed test gets one rerun, and it is testament's: the manifest's `[retry] failed = 1` runs it
once more, alone, on another runner, inside the same pool run. A test that fails both times is
red. One that passes on its retry is a flake: the run passes (`verdict_reason` `passed_flaky`),
and the job names it, under "Passed only on retry" in the summary and as a warning on the run's
page, so a green that needed a retry never reads as a clean one. This runner never runs the pool
again to clear a red. The local and fallback stages run plain pytest, which has no retry: there a
test that flips is red.

The CLI is the pool's own published build, fetched from its console with the job's key.
Testament's source is private, so a public repository's job cannot install it from source, and
a build taken from the pool is never the wrong version for that pool.

A stage hands its word back through the file `GITHUB_OUTPUT` names and writes its summary to the file
`GITHUB_STEP_SUMMARY` names, or to stdout when there is none; its notices, warnings and errors are
GitHub workflow commands, which a log that is not GitHub's shows as plain lines. The self-hosted CI
names an output file and reads `suite=` back from it, as GitHub does.

Standard library only: the `pool` stage runs where nothing has been installed.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

REPO_ROOT = Path(__file__).resolve().parent.parent
MANIFEST = REPO_ROOT / ".testament.toml"
PYPROJECT = REPO_ROOT / "pyproject.toml"


def test_paths(pyproject: Path = PYPROJECT) -> list[str]:
    """The suite's own test paths, from the one place pytest reads them. Read when needed, not
    at import: a `pyproject.toml` this cannot read must refuse the selection (so the stages that
    run pytest run the whole suite and fail), never stop the script before a stage starts."""
    try:
        paths = tomllib.loads(pyproject.read_text())["tool"]["pytest"]["ini_options"]["testpaths"]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise Refused(f"{pyproject.name}: `[tool.pytest.ini_options].testpaths` cannot be read ({e})") from e
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise Refused(f"{pyproject.name}: `testpaths` is not a list of paths")
    return paths

# Where the console serves the pool's current CLI build to a client key, and the header that
# carries its sha256. The digest comes in the same HTTPS answer as the build, so checking it
# catches a body cut short or corrupted, and guarantees nothing TLS does not: no signature is
# verified here.
CLI_WHEEL_PATH = "/api/v1/cli/wheel"
WHEEL_SHA256 = "X-Testament-Wheel-SHA256"
# The download's name becomes a path and is handed to pip, which reads a wheel's name.
WHEEL_NAME = re.compile(r"testament-[0-9A-Za-z_.!+]+-py3-none-any\.whl")
DOWNLOAD_SECONDS = 120

# How long the `pool` stage waits on the pool, over both attempts, before leaving its share to
# the `fallback` stage. The pool's own run of this suite takes about a minute; the rest is room to
# queue behind other people's work. It is bounded so that a busy pool costs a fallback rather
# than the job's time limit, which would end it with no verdict at all. The self-hosted CI sets its
# `pool` step's limit above this plus DOWNLOAD_SECONDS and a margin, and its own tests pin that
# floor from these two numbers, so a change to either here is a change there too.
POOL_WAIT_SECONDS = 600

# The one word the `pool` stage hands the `fallback` stage: where the pool's share ran. The
# CI carries it as a job output into this variable. Any other value, an empty one included,
# is read as "not on the pool", so a `pool` job that died before answering costs a run of the
# pool's share on the job and never a share that ran nowhere.
RAN_ON = "CI_SUITE_RAN_ON"
ON_POOL, ON_JOB = "pool", "job"

# Console answers that mean "not now" rather than "not you": the server is failing, or busy.
CONSOLE_OUTAGES = (408, 429)

# testament's envelope says how a run ended in `verdict` (`testament run --help`: its exit codes
# are frozen, and a script keys on `verdict`). `failed` covers a failed test, an empty selection
# and a refusal alike, so `verdict_reason` tells the tree's result from the pool's refusal: a
# test that failed wins over how the run then ended, and the run is never sent again to clear it.
# `passed_flaky` is a `passed` verdict: a test failed and passed on testament's own retry.
VERDICT_PASSED, VERDICT_FAILED, VERDICT_UNAVAILABLE = "passed", "failed", "unavailable"
TREE_RESULTS = ("tests_failed", "no_tests")
NOTHING_COLLECTED = 5
# The pytest flags a manifest's command may carry beside its one `-m`: they change what is
# printed, never which tests run. Anything else could narrow the pool's run in a way the
# local stage cannot complement, so the tests it dropped would run in no job.
OUTPUT_ONLY = ("-q", "-qq", "-v", "-vv", "--no-header")
# Failing tests named in the summary and annotated; the log holds the rest.
NAMED_FAILURES = 50


class Unavailable(Exception):
    """The pool cannot be used right now, and that says nothing about the job or the tree."""


class Refused(Exception):
    """The pool, or the job's own settings, will not let this job use the pool."""


@dataclass(frozen=True)
class Settings:
    key: str
    coordinator: str
    console: str


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """The download carries the key in a header, and urllib sends a request's headers on to
    wherever a redirect points. A redirect is therefore an error, never followed."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _open(request: urllib.request.Request, timeout: float):
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)


def read_settings(env: Mapping[str, str]) -> tuple[Settings | None, str | None]:
    """The job's pool settings, or why it has none.

    `(None, None)` is the ordinary case of a job given no key. `(None, problem)` is a job
    given a key it cannot use, which is the repository's configuration being wrong. An empty
    value is an unset one: GitHub renders a secret or variable the job may not read as "".
    """
    key = env.get("TESTAMENT_KEY", "").strip()
    if not key:
        return None, None
    values = {}
    for name in ("TESTAMENT_COORDINATOR", "TESTAMENT_CONSOLE"):
        values[name] = env.get(name, "").strip()
        if not values[name]:
            return None, f"TESTAMENT_KEY is set and {name} is not: set {name} for this job"
    console = urllib.parse.urlsplit(values["TESTAMENT_CONSOLE"])
    if console.scheme != "https" or not console.netloc:
        return None, "TESTAMENT_CONSOLE must be an https address: the key is sent to it"
    return Settings(key, values["TESTAMENT_COORDINATOR"], values["TESTAMENT_CONSOLE"]), None


def suite_env(env: Mapping[str, str]) -> dict[str, str]:
    """The environment a process that is not the pool's client runs in: nothing of testament's.

    This keeps the settings out of what an installer or pytest is handed, so a suite run here
    sees what it saw before CI knew of a pool. It is not what keeps the key from a test: a
    child can read its parent's environment. The stages being separate jobs is.
    """
    return {name: value for name, value in env.items() if not name.startswith("TESTAMENT_")}


def pool_selection(manifest: Path) -> str | None:
    """The marker expression for the pool's share of the suite, or None when it is all of it.

    The manifest's command selects with `-m <expression>`, and that expression is the one place
    the split is written. A command this cannot read is refused rather than read as "nothing
    selected out", which would stop those tests running anywhere without a word.
    """
    data = tomllib.loads(manifest.read_text())
    command = data.get("command")
    if not isinstance(command, list) or "pytest" not in command:
        raise Refused(f"{manifest.name}: `command` does not run pytest, so what it selects out is unknown")
    if "PYTEST_ADDOPTS" in (data.get("env") or {}):
        raise Refused(f"{manifest.name}: `[env]` sets PYTEST_ADDOPTS, which can narrow the pool's run unseen")
    paths = data.get("default_selection")
    own = test_paths()
    if paths is not None and [str(p).rstrip("/") for p in paths] != [p.rstrip("/") for p in own]:
        raise Refused(
            f"{manifest.name}: `default_selection` {paths} is not the suite's own test paths "
            f"{own}, so the tests it leaves out would run in neither job"
        )
    # After `pytest`: `python -m pytest` carries a `-m` of its own before it.
    selection = command[command.index("pytest") + 1 :]
    expression = None
    i = 0
    while i < len(selection):
        token = selection[i]
        if token == "-m":
            if expression is not None:
                raise Refused(f"{manifest.name}: `command` has a second `-m`; pytest would take the last")
            if i + 1 >= len(selection):
                raise Refused(f"{manifest.name}: `command` ends at `-m` with no expression")
            expression = selection[i + 1]
            i += 2
            continue
        if token not in OUTPUT_ONLY:
            raise Refused(
                f"{manifest.name}: `command` passes pytest `{token}`, which this cannot complement; "
                "the manifest selects with one `-m <expression>` and nothing else"
            )
        i += 1
    return expression


def selected_out(manifest: Path) -> str | None:
    """The marker expression for the tests the pool does not run, or None when it runs all:
    the pool's own expression negated, so the two shares are the whole suite by construction."""
    expression = pool_selection(manifest)
    return None if expression is None else f"not ({expression})"


def fetch_cli(settings: Settings, dest: Path, opener: Callable = _open) -> Path:
    """Download the pool's CLI build into `dest`, checked against the pool's digest for it."""
    url = settings.console.rstrip("/") + CLI_WHEEL_PATH
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {settings.key}"})
    try:
        with opener(request, timeout=DOWNLOAD_SECONDS) as response:
            body = response.read()
            headers = response.headers
    except urllib.error.HTTPError as e:
        if e.code >= 500 or e.code in CONSOLE_OUTAGES:
            raise Unavailable(f"the pool's console answered {e.code} for its CLI build") from e
        hint = " (the key is unknown to the pool, or revoked)" if e.code in (401, 403) else ""
        raise Refused(f"the pool's console answered {e.code} for its CLI build{hint}") from e
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
        # HTTPException: the console dropped the connection partway through the body.
        raise Unavailable(f"the pool's console could not be reached: {e}") from e
    expected = (headers.get(WHEEL_SHA256) or "").strip().lower()
    if not expected:
        raise Refused("the pool's console named no checksum for its CLI build")
    got = hashlib.sha256(body).hexdigest()
    if got != expected:
        raise Refused(f"the pool's CLI build has sha256 {got}, not the {expected} the pool names")
    named = re.search(r'filename="?([^";]+)"?', headers.get("Content-Disposition") or "")
    name = named.group(1) if named else ""
    if not WHEEL_NAME.fullmatch(name):
        raise Refused(f"the pool's console named its CLI build {name!r}, which is not a testament wheel")
    wheel = dest / name
    wheel.write_bytes(body)
    return wheel


def install_cli(wheel: Path, venv: Path, env: Mapping[str, str], run: Callable = subprocess.run) -> Path:
    """Install the build into an environment of its own and return its `testament`.

    `--no-index`, because the job that holds the key installs the build the pool sent and
    nothing from a package index: a build that came to need one fails here, by name, and
    someone decides whether that job may fetch it.
    """
    steps = (
        [sys.executable, "-m", "venv", str(venv)],
        [str(venv / "bin" / "python"), "-m", "pip", "install", "--quiet", "--no-index", str(wheel)],
    )
    for argv in steps:
        done = run(argv, env=suite_env(env), check=False)  # noqa: S603 — list-form argv, no shell (project preference)
        if done.returncode != 0:
            raise Refused(f"installing the pool's CLI build failed: `{' '.join(argv[1:4])} …` exited {done.returncode}")
    return venv / "bin" / "testament"


def pool_run(
    testament: Path,
    settings: Settings,
    wait: float,
    env: Mapping[str, str],
    work: Path,
    run: Callable = subprocess.run,
) -> tuple[int, dict | None]:
    """One `testament run` of the manifest's default selection, given `wait` seconds: its exit
    code and envelope.

    `--no-fallback`: the client's own fallback would run the suite in this job, which holds
    the key and has none of the suite's dependencies; the fallback is the `fallback` stage.
    `--advice never`: its advice is for someone at a desk, about caching and slow tests.
    """
    child = suite_env(env) | {"TESTAMENT_KEY": settings.key, "TESTAMENT_COORDINATOR": settings.coordinator}
    if env.get("TESTAMENT_BRANCH"):
        child["TESTAMENT_BRANCH"] = env["TESTAMENT_BRANCH"]
    argv = [str(testament), "run", "--json=summary", "--no-fallback", "--advice", "never"]
    envelope_path = work / "envelope.json"
    with envelope_path.open("wb") as stdout:
        try:
            # From the repo root: testament reads the manifest where it starts, and the local
            # stage complements the repo root's.
            done = run(argv, env=child, stdout=stdout, timeout=wait, cwd=REPO_ROOT, check=False)  # noqa: S603 — list-form argv, no shell (project preference)
        except subprocess.TimeoutExpired as e:
            raise Unavailable(f"the pool did not finish the run in the {POOL_WAIT_SECONDS // 60} minutes it is given") from e
    try:
        envelope = json.loads(envelope_path.read_text())
    except (OSError, ValueError):
        envelope = None
    return done.returncode, envelope if isinstance(envelope, dict) else None


def run_pytest(args: list[str], env: Mapping[str, str], run: Callable = subprocess.run) -> int:
    """pytest on the job, configured by `pyproject.toml` and by nothing here."""
    argv = [sys.executable, "-m", "pytest", *args]
    return run(argv, env=suite_env(env), cwd=REPO_ROOT, check=False).returncode  # noqa: S603 — list-form argv, no shell (project preference)


def _escape(text: str, *, property_value: bool = False) -> str:
    """GitHub's workflow-command encoding: a message may not end its command or start one."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    if property_value:
        text = text.replace(":", "%3A").replace(",", "%2C")
    return text


class Report:
    """What the job says: annotations on the run's page, and its summary."""

    def __init__(self, stream: TextIO, summarize: Callable[[str], None]):
        self._stream = stream
        self._summarize = summarize

    def _annotate(self, level: str, message: str, title: str = "") -> None:
        head = f"::{level} title={_escape(title, property_value=True)}::" if title else f"::{level}::"
        print(head + _escape(message), file=self._stream, flush=True)

    def notice(self, message: str) -> None:
        self._annotate("notice", message)

    def warning(self, message: str, title: str = "") -> None:
        self._annotate("warning", message, title)

    def error(self, message: str, title: str = "") -> None:
        self._annotate("error", message, title)

    def summary(self, line: str) -> None:
        self._summarize(line)


def _why(code: int, envelope: dict | None) -> str:
    error = (envelope or {}).get("error")
    if isinstance(error, dict) and error.get("code"):
        return f"`{error['code']}`" + (f": {error['message']}" if error.get("message") else "")
    if envelope is None:
        return f"`testament run` exited {code} and printed no result"
    if envelope.get("verdict_reason"):
        return f"`{envelope['verdict_reason']}` (`testament run` exited {code})"
    return f"`testament run` exited {code}"


def _name_missing(envelope: dict | None, report: Report) -> None:
    missing = ((envelope or {}).get("report") or {}).get("missing") or []
    if missing:
        report.summary(f"Never reported by the pool ({len(missing)}): " + ", ".join(f"`{m}`" for m in missing[:20]))


def _pool_verdict(
    testament: Path, settings: Settings, pool: Callable, report: Report, clock: Callable[[], float]
) -> tuple[int, dict]:
    """The pool's result for the suite, or the reason there is none.

    Decided by the envelope's `verdict`, never by the exit code alone. An `unavailable` ending
    (the pool could not give a verdict: exit 75) is run once more; twice is an outage. A
    `failed` verdict from a failed test is the tree's result even when the run was then cut
    short, and the run is never sent again: a second run could let it pass and vanish. The one
    retry a failed test gets is testament's, inside the run, and a test it passes is reported
    as flaky (:func:`_name_flaky`). Both attempts share one allowance, so a run lost late leaves
    the second only what remains of it.
    """
    deadline = clock() + POOL_WAIT_SECONDS
    code, envelope = 2, None
    for attempt in (1, 2):
        left = deadline - clock()
        if left <= 0:
            break
        code, envelope = pool(testament, settings, left)
        verdict = (envelope or {}).get("verdict")
        reason = (envelope or {}).get("verdict_reason")
        if verdict == VERDICT_PASSED and code == 0:
            return code, envelope
        if verdict == VERDICT_FAILED and reason in TREE_RESULTS:
            # The tree's result, however the run then ended: never sent to the pool again.
            return (code or 1), envelope
        _name_missing(envelope, report)
        if verdict != VERDICT_UNAVAILABLE:
            # A refusal, a usage error, or an ending this runner cannot read: fail closed.
            raise Refused(_why(code, envelope))
        if attempt == 1:
            report.notice(f"the pool could not give a verdict ({_why(code, envelope)}); running it once more")
    raise Unavailable(_why(code, envelope))


def _first_line(message: object) -> str:
    """The line of a failure that says the most: pytest's own assertion line (``E   …``) over
    the file:line that follows it, cut to fit a summary."""
    text = str(message or "").strip().splitlines() or [""]
    said = [line[1:].strip() for line in text if line.startswith("E ")]
    return (said[0] if said else text[-1])[:300]


def _name_flaky(envelope: dict, report: Report) -> None:
    """Each test that passed only on testament's retry, under its own heading and as a warning
    on the run's page, whatever the run's verdict: a green that needed a retry must not read as
    a clean one. The first attempt's failure is named; the runner it failed on is not, for the
    reason :func:`_describe` gives, and `testament history '<id>'` names it to whoever holds a
    key."""
    flaky = [f for f in ((envelope.get("report") or {}).get("flaky") or []) if isinstance(f, dict)]
    if not flaky:
        return
    report.summary(f"#### Passed only on retry ({len(flaky)})")
    for entry in flaky[:NAMED_FAILURES]:
        first = _first_line(entry.get("message"))
        outcome = entry.get("first_outcome") or "failed"
        report.summary(f"- `{entry.get('id')}` {outcome} first, then passed on its retry: {first}")
        report.warning(f"flaky: {outcome} first, then passed on its retry: {first}", title=str(entry.get("id")))
    if len(flaky) > NAMED_FAILURES:
        report.summary(f"…and {len(flaky) - NAMED_FAILURES} more")


def _describe(envelope: dict, report: Report) -> None:
    """The pool run in the summary: its counts, each failing test and each flaky one. No runner
    is named: the summary is as public as the repository, and a runner's name is somebody's
    machine."""
    result = envelope.get("report") or {}
    counts = result.get("counts")
    tally = ", ".join(f"{n} {outcome}" for outcome, n in counts.items()) if isinstance(counts, dict) and counts else ""
    report.summary(f"Ran on the pool: {tally or 'no counts reported'}")
    _name_missing(envelope, report)
    failing = [i for i in result.get("items") or [] if isinstance(i, dict) and i.get("outcome") in ("failed", "error")]
    for item in failing[:NAMED_FAILURES]:
        last = _first_line(item.get("message"))
        report.summary(f"- `{item.get('id')}` {item.get('outcome')}: {last}")
        report.error(last, title=str(item.get("id")))
    if len(failing) > NAMED_FAILURES:
        report.summary(f"…and {len(failing) - NAMED_FAILURES} more")
    _name_flaky(envelope, report)


def pool_stage(
    env: Mapping[str, str],
    *,
    install: Callable[[Settings], Path],
    pool: Callable[[Path, Settings, float], tuple[int, dict | None]],
    report: Report,
    manifest: Path = MANIFEST,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[int, str]:
    """The job that holds the key: its exit code, and where the pool's share ran.

    It never runs a test. When the answer is `ON_JOB` the `fallback` stage runs the pool's share,
    whatever this job's own result.
    """
    report.summary("### pytest suite: the pool")
    settings, problem = read_settings(env)
    if settings is None and problem is None:
        why = "this job was given no TESTAMENT_KEY"
        report.notice(f"the suite is not sent to the pool: {why}")
        report.summary(f"Not sent to the pool: {why}. The fallback job runs the pool's share.")
        return 0, ON_JOB
    try:
        if settings is None:
            raise Refused(problem or "the job's pool settings are unusable")
        # Before the pool is asked: a manifest whose selection cannot be read would leave the
        # `local` stage unable to say which tests the pool did not run.
        selected_out(manifest)
        code, envelope = _pool_verdict(install(settings), settings, pool, report, clock)
    except Unavailable as e:
        report.warning(f"the pool could not be used, so the fallback job runs the pool's share: {e}")
        report.summary(f"Not run on the pool: {e}. The fallback job runs the pool's share.")
        return 0, ON_JOB
    except Refused as e:
        report.error(
            f"CI cannot use the pool: {e}. The fallback job still runs the pool's share, for "
            "the tree's verdict, and this job fails until the pool takes it again."
        )
        report.summary(f"Refused by the pool, or misconfigured: {e}. The fallback job runs the pool's share.")
        return 1, ON_JOB
    _describe(envelope, report)
    return code, ON_POOL


def _unreadable(e: Refused, pytest: Callable[[list[str]], int], report: Report) -> int:
    """A manifest whose split cannot be read: the whole suite runs here, and the job fails."""
    report.error(f"{e}. The whole suite runs here, and this job fails until the manifest can be read.")
    return pytest([]) or 1


def local_stage(*, pytest: Callable[[list[str]], int], report: Report, manifest: Path = MANIFEST) -> int:
    """The job that runs the tests the pool never runs, beside the pool: its exit code.

    It reads no word from the `pool` stage. Its share is the same whatever the pool does, which
    is what lets it start before the pool has answered.
    """
    report.summary("### pytest suite: the tests the pool selects out")
    try:
        rest = selected_out(manifest)
    except Refused as e:
        return _unreadable(e, pytest, report)
    if rest is None:
        report.summary("The manifest selects nothing out of the pool's share; nothing runs here.")
        return 0
    code = pytest(["-m", rest])
    if code == NOTHING_COLLECTED:
        report.summary(f"No test matches what the manifest selects out (`{rest}`); nothing ran here.")
        return 0
    report.summary(f"The tests the manifest selects out (`{rest}`) ran here: exit {code}.")
    return code


def fallback_stage(
    ran_on: str, *, pytest: Callable[[list[str]], int], report: Report, manifest: Path = MANIFEST
) -> int:
    """The job that runs the pool's share when the pool did not: its exit code.

    CI skips this job when the pool ran its share; the check here is the same rule
    again, so a CI that stops skipping it costs a job that runs nothing, never a second run.
    """
    report.summary("### pytest suite: the pool's share, when the pool did not run it")
    if ran_on == ON_POOL:
        report.summary("The pool ran its share of the suite; nothing runs here.")
        return 0
    try:
        selection = pool_selection(manifest)
    except Refused as e:
        return _unreadable(e, pytest, report)
    if selection is None:
        report.summary("The pool did not run the suite, and its share is all of it: the whole suite ran here.")
        return pytest([])
    report.summary(f"The pool did not run its share (`{selection}`), so it ran here.")
    return pytest(["-m", selection])


def _append(path: str | None, line: str) -> None:
    """A line for one of the files GitHub reads back from a step, or stdout where there is none."""
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    else:
        print(line, flush=True)


def main(argv: list[str]) -> int:
    env = dict(os.environ)
    report = Report(sys.stdout, lambda line: _append(env.get("GITHUB_STEP_SUMMARY"), line))
    stage = argv[1] if len(argv) == 2 else ""
    if stage == "pool":
        work = Path(tempfile.mkdtemp(prefix="ci-suite-"))
        code, ran_on = pool_stage(
            env,
            install=lambda settings: install_cli(fetch_cli(settings, work), work / "venv", env),
            pool=lambda testament, settings, wait: pool_run(testament, settings, wait, env, work),
            report=report,
        )
        _append(env.get("GITHUB_OUTPUT"), f"suite={ran_on}")
        return code
    if stage == "local":
        return local_stage(pytest=lambda args: run_pytest(args, env), report=report)
    if stage == "fallback":
        return fallback_stage(env.get(RAN_ON, ""), pytest=lambda args: run_pytest(args, env), report=report)
    print("usage: ci-suite.py pool | local | fallback", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
