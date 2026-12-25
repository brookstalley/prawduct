"""
Root conftest.py — import path for the relocated plugin, plus test parallelization.

Auto-groups tests by directory so same-directory tests run serially on one
worker (preserving fixture/state isolation) while different directories
run in parallel across workers.
"""

from __future__ import annotations

import atexit
import contextlib
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import pytest

# The plugin lives in plugin/, not at the repo root (v3.1.1, GOV-4H7T): the marketplace copies its
# source directory wholesale with no exclusion mechanism, so anything beside the plugin ships to
# every consumer. `from lib import ...` and `from hooks import ...` therefore resolve against
# plugin/, and this is the one place that is stated.
#
# Individual test modules still compute a repo root and sys.path-insert it; that is now a harmless
# no-op for imports (the repo root holds no `lib/`) and is left alone rather than swept, because
# those inserts are also how each module finds its own fixtures.
_PLUGIN_ROOT = Path(__file__).resolve().parent.parent / "plugin"
if str(_PLUGIN_ROOT) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_ROOT))

#: The environment every child of this suite runs under, and the one clock its code reads, set
#: once at import (below) so that a git or a hook the PRODUCTION code spawns, and production code
#: called in-process, inherit it as surely as a child a test spawns.
#:
#: Two reasons, one set of variables. A git child that reads the machine's system or global
#: config, its global attributes or ignore file, or the wall clock is a test whose result depends
#: on the machine and the moment it ran; testament refuses to reuse such a result, and a suite
#: that is half git is half uncached (its run advice, 2026-11-23). And the pool's runners have no
#: global git config at all, while a developer's machine has one, so the same test saw a
#: different git on each: this makes every machine the runner's.
#:
#: - `GIT_CONFIG_NOSYSTEM`, `GIT_CONFIG_GLOBAL`, `GIT_ATTR_NOSYSTEM`: no system or global config
#:   and no system attributes.
#: - `XDG_CONFIG_HOME`: an empty directory, so the default global ignore and attributes files
#:   (`~/.config/git/ignore`, `.../attributes`) that `GIT_CONFIG_GLOBAL` does not reach are not
#:   read either. A test that wants one sets its own (`test_gitignore_contract_semantics.py`).
#:   It is a fresh `mkdtemp` per process, never a fixed path: testament vouches for any config
#:   directory under temp as the test's own without looking inside it, so a `git/ignore` that a
#:   past run, another checkout or another user left at a shared path would change every later
#:   run's git unseen. testament keys no environment value, so the path changing costs no cache
#:   hit; each pytest process (an xdist worker included) makes its own and removes it at exit.
#: - `GIT_AUTHOR_DATE`, `GIT_COMMITTER_DATE` and `lib.clock.FROZEN_ENV`: all :data:`TEST_NOW`, so a
#:   commit and the code that stamps records both read one fixed clock, and the same commit has
#:   the same SHA on every run. The gates compare the two: the session work span is the HEAD
#:   reflog walked back to the `.session-start` stamp plus the commits `evidence.commits_since`
#:   lists from it (cut on each commit's own date), the handoff lists the same, and a HEAD move after a test run is found at
#:   `HEAD@{<run start>}`; git dates every reflog entry by the committer date. With the two
#:   clocks equal, a commit made after a session starts is in that session (the walk's bound is
#:   `moved_at < started_at`, so an equal instant counts as in-session). History that must
#:   PRECEDE the session is dated before it explicitly (:func:`pre_session_git_env`, or
#:   `test_session_work_span.py`'s `_Session`, which pins its start ten minutes ahead). Every commit
#:   made under it carries the SAME date, as commits made within one second already did: a test
#:   about commit-time ORDER sets its own dates. Noon UTC, so a local calendar date read from it
#:   is the same day in every zone from UTC-11 to UTC+11; not epoch 0, which reads as "no
#:   timestamp" to a truthiness check.
#: - `GIT_ALLOW_PROTOCOL=file`: a clone or fetch reaches only local repositories.
#: - `HOME`: an empty directory of its own, made like `XDG_CONFIG_HOME`'s. The plugin looks for
#:   the host's configuration homes under it (`lib.host.config_roots` globs `~/.claude-*`), so a
#:   test run on a machine whose user has Claude profiles read them, and its result depended on
#:   that machine. `CLAUDE_CONFIG_DIR`, the host's own override of that search, is removed for the
#:   same reason; a test about either sets its own.
#: - The author and committer identity, which the global config used to supply on a developer's
#:   machine: a test making a commit needs one, and the runner never had one to give. It
#:   outranks any `user.*` config, so a test needs no `-c user.email=...` of its own.
#: - `lib.entropy.SEED_ENV` (:data:`ENTROPY_SEED_ENV`): :data:`TEST_ENTROPY_SEED`, so the random
#:   token in an evidence fact's or a review's id is drawn from a seeded sequence instead of
#:   `os.urandom`. testament refuses to reuse a result that read randomness, and nearly every
#:   hook test mints a fact. Seeded ids stay distinct within a process and across processes
#:   (`lib/entropy.py` says how). The name is spelled here rather than imported, so every test's
#:   import closure does not grow by the module; `tests/test_entropy.py` holds the two equal.
#:
#: A helper that hands a child a SCRUBBED environment builds it with :func:`scrubbed_env`, which
#: carries these; one that spreads `os.environ` already has them.
TEST_NOW_EPOCH = 1767268800  # 2026-01-01T12:00:00Z
TEST_NOW = f"@{TEST_NOW_EPOCH} +0000"
ENTROPY_SEED_ENV = "PRAWDUCT_TEST_ONLY_ENTROPY_SEED"
TEST_ENTROPY_SEED = "prawduct-tests"
_GIT_XDG_CONFIG_HOME = Path(tempfile.mkdtemp(prefix="prawduct-tests-empty-xdg-config-"))
atexit.register(shutil.rmtree, _GIT_XDG_CONFIG_HOME, ignore_errors=True)
_EMPTY_HOME = Path(tempfile.mkdtemp(prefix="prawduct-tests-empty-home-"))
atexit.register(shutil.rmtree, _EMPTY_HOME, ignore_errors=True)
try:
    from lib import clock as _clock  # noqa: E402 — needs the plugin root on sys.path, set above
except ModuleNotFoundError:
    # A copy of this file run in a scratch project with no plugin beside it (the producer's
    # integration tests do that): there is no plugin code there to put on the test clock.
    _clock = None

TEST_ENV = {
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_ATTR_NOSYSTEM": "1",
    "XDG_CONFIG_HOME": str(_GIT_XDG_CONFIG_HOME),
    "HOME": str(_EMPTY_HOME),
    # git discovery stops at the parent of the temp base: a test repository's search for a repository
    # otherwise climbs through directories above temp (a `.git` there is read, and answers),
    # outside the checkout and the test's own temp, which testament cannot vouch for.
    "GIT_CEILING_DIRECTORIES": str(_GIT_XDG_CONFIG_HOME.resolve().parent.parent),
    "GIT_AUTHOR_DATE": TEST_NOW,
    "GIT_COMMITTER_DATE": TEST_NOW,
    "GIT_ALLOW_PROTOCOL": "file",
    "GIT_AUTHOR_NAME": "Prawduct Tests",
    "GIT_AUTHOR_EMAIL": "tests@prawduct.invalid",
    "GIT_COMMITTER_NAME": "Prawduct Tests",
    "GIT_COMMITTER_EMAIL": "tests@prawduct.invalid",
}
if _clock is not None:
    TEST_ENV[_clock.FROZEN_ENV] = TEST_NOW
TEST_ENV[ENTROPY_SEED_ENV] = TEST_ENTROPY_SEED
#: The running plugin's build and code identity, pinned: both are read from the checkout the suite
#: runs in (`git status`, `git rev-parse`), so an unpinned test's result moves with every commit
#: and testament cannot reuse it. The names are `lib.evidence.PINNED_BUILD_ENV` and
#: `lib.verdict_cache.PINNED_CODE_IDENTITY_ENV` (a root conftest must not import the app, so
#: they are spelled here and held to those names by `test_pinned_suite_identity.py`).
TEST_ENV["PRAWDUCT_TEST_ONLY_PINNED_PLUGIN_BUILD"] = "0123456789ab"
TEST_ENV["PRAWDUCT_TEST_ONLY_PINNED_CODE_IDENTITY"] = "pinned-by-the-suite"
#: This machine's managed-settings directory belongs to whoever administers it; the suite reads
#: an empty one of its own (`lib.plugin_activation.PINNED_MANAGED_DIR_ENV`).
TEST_ENV["PRAWDUCT_TEST_ONLY_MANAGED_SETTINGS_DIR"] = str(_EMPTY_HOME / "managed-settings")
#: The hostname and the machine scope (boot id, pid namespace), pinned: a stamp the recorder
#: writes and the liveness check that reads it ask the OS for both (`socket.gethostname`, a
#: `sysctl` subprocess, `/proc`), so an unpinned test's result moves with the machine and
#: testament cannot reuse it. The names are `lib.record_progress.PINNED_HOST_ENV` and
#: `PINNED_MACHINE_ENV`, held to them by `test_pinned_suite_identity.py`. A test whose subject
#: is the host or machine distinction removes the variable or patches the function.
TEST_ENV["PRAWDUCT_TEST_ONLY_PINNED_HOST"] = "pinned-host.suite.invalid"
TEST_ENV["PRAWDUCT_TEST_ONLY_PINNED_MACHINE"] = "pinned-machine-of-the-suite"
os.environ.update(TEST_ENV)
os.environ.pop("CLAUDE_CONFIG_DIR", None)

#: The PATH a scrubbed child gets: the system tools and git, wherever the machine keeps them.
SCRUBBED_PATH = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"


def plugin_python_sources() -> list[Path]:
    """Every Python source the plugin ships: ``*.py`` anywhere under ``plugin/``
    and the extensionless Python executables in ``plugin/bin/``.

    The hook's whole CLI lives in the extensionless ``bin/prawduct-hook``, so a
    structural scan that globs ``*.py`` alone passes over the largest module in
    the runtime and goes green on a defect there. A scan over the shipped runtime
    reads this set; ``tests/test_source_scans_reach_the_hook.py`` holds every
    ``*.py`` scan of ``plugin/`` to it."""
    found = sorted(p for p in _PLUGIN_ROOT.rglob("*.py") if "__pycache__" not in p.parts)
    for path in sorted((_PLUGIN_ROOT / "bin").iterdir()):
        if path.is_file() and path.suffix == "" and _PYTHON_SHEBANG.match(
            path.read_text(encoding="utf-8", errors="replace").partition("\n")[0]
        ):
            found.append(path)
    return found


#: Any Python interpreter line: `env python3`, `/usr/bin/python3`, `#! /usr/bin/env python`.
_PYTHON_SHEBANG = re.compile(r"#!.*\bpython[0-9.]*\b")


def scrubbed_env(home: "Path | str", **extra: str) -> dict[str, str]:
    """A minimal environment for a child that must not inherit this process's.

    :data:`TEST_ENV` (git isolation, identity and the suite's one clock), ``HOME`` (created if
    missing; put it OUTSIDE any repository the test inspects, or macOS Python's bytecode cache
    lands in it as untracked files), :data:`SCRUBBED_PATH`, no credential prompt and no bytecode
    writes. ``extra`` adds or overrides keys, so a test that must lift one of the suite's
    settings says so at its call site.

    Each :data:`TEST_ENV` key takes this process's current value, so a test that moved the
    clock (:func:`set_suite_clock`) moves its scrubbed children's with it, and one that removed
    a key on purpose (`monkeypatch.delenv("GIT_CONFIG_GLOBAL")` to lift git's isolation) leaves
    it out of them too."""
    Path(home).mkdir(parents=True, exist_ok=True)
    return {
        **{name: os.environ[name] for name in TEST_ENV if name in os.environ},
        "HOME": str(home),
        "PATH": SCRUBBED_PATH,
        "GIT_TERMINAL_PROMPT": "0",
        "PYTHONDONTWRITEBYTECODE": "1",
        **extra,
    }


def suite_now(offset_seconds: float = 0) -> datetime:
    """:data:`TEST_NOW` (plus ``offset_seconds``) as an aware UTC datetime: the instant the
    plugin's clock reads in this suite, for a fixture that writes a stamp the code compares."""
    return datetime.fromtimestamp(TEST_NOW_EPOCH + offset_seconds, timezone.utc)


def suite_stamp(offset_seconds: float = 0) -> str:
    """:func:`suite_now` as the ``YYYY-MM-DDTHH:MM:SSZ`` stamp `.session-start` and the records use."""
    return suite_now(offset_seconds).strftime("%Y-%m-%dT%H:%M:%SZ")


def set_suite_clock(monkeypatch, offset_seconds: int) -> str:
    """Move the suite's one clock to :data:`TEST_NOW` plus ``offset_seconds`` for the rest of
    this test: git's dates and the plugin's (``lib.clock.FROZEN_ENV``) together, so they never
    disagree. For a test whose subject is an ORDER of moments, such as two sessions, where one
    frozen instant would put both at once. Returns the new instant in git's date form."""
    instant = f"@{TEST_NOW_EPOCH + offset_seconds} +0000"
    for name in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE", *([_clock.FROZEN_ENV] if _clock else [])):
        monkeypatch.setenv(name, instant)
    return instant


#: An hour before :data:`TEST_NOW`, in git's date form: when history that must precede the
#: session was made.
PRE_SESSION_DATE = f"@{TEST_NOW_EPOCH - 3600} +0000"


def pre_session_git_env(base: "dict[str, str] | None" = None) -> dict[str, str]:
    """``base`` (default: this process's environment) with git's dates an hour before
    :data:`TEST_NOW`, for a commit or checkout whose move must PRECEDE the session.

    The session walk needs history older than `.session-start` to know it read the whole
    session (it gives up otherwise), and a commit made at :data:`TEST_NOW` is in the session."""
    env = dict(os.environ if base is None else base)
    env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = PRE_SESSION_DATE
    return env

# What an entry point loads from its OWN plugin tree before any `lib/` is chosen: the
# host seam and its loader. A test that runs a copy of an entry point from a hand-built
# plugin tree copies these beside it, as every real plugin tree carries them.
SEAM_FILES = ("bin/_host_seam.py", "lib/host.py")


def copy_seam_files(plugin_dir: Path) -> None:
    """Copy :data:`SEAM_FILES` from this checkout's plugin into ``plugin_dir``."""
    import shutil

    for rel in SEAM_FILES:
        (plugin_dir / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(_PLUGIN_ROOT / rel, plugin_dir / rel)


def portable_param_id(val: object, argname: str) -> "str | None":
    """A stable id for a string parameter pytest's generated id cannot carry
    between machines, else ``None`` (pytest's own id stands).

    The suite runs on a pool: one runner collects, another runs the id it was
    handed, and an id built from a value with a newline, a leading or trailing
    space, a tab or non-ASCII text, or one long enough to be truncated by a
    transport, did not match on the far side, so a passing test reported an
    error. Such a value gets ``<argname>-<sha1 prefix>``: deterministic, ASCII,
    and distinct per value."""
    import hashlib

    if not isinstance(val, str):
        return None
    if val.isascii() and val == val.strip() and len(val) <= 80 and val.isprintable():
        return None
    return f"{argname}-{hashlib.sha1(val.encode('utf-8')).hexdigest()[:10]}"


def pytest_make_parametrize_id(config, val, argname):
    return portable_param_id(val, argname)


def pytest_collection_modifyitems(config, items):
    """Skip `non_root` tests under root, then auto-assign xdist_group marks by test directory.

    `@pytest.mark.non_root` marks a test whose fixture removes its own access (`0o000`, a
    read-only `0o500` directory): root walks through the mode, so the refusal the test asserts
    never happens (#860). Which tests need it is observed as they run (`_observed_chmod`).

    Auto-assign xdist_group marks by test directory.

    Tests in the same directory run serially on one worker (deterministic order).
    Different directories run in parallel across workers.

    Example groups: "unit/eval", "unit/web", "integration", "root".
    """
    tests_root = Path(config.rootpath) / "tests"
    is_root = hasattr(os, "geteuid") and os.geteuid() == 0
    for item in items:
        if is_root and item.get_closest_marker("non_root"):
            item.add_marker(pytest.mark.skip(reason="permission fixture does not discriminate under root"))
        if item.get_closest_marker("xdist_group"):
            continue  # Respect explicit marks
        try:
            rel = item.path.relative_to(tests_root)
            group = "/".join(rel.parts[:-1]) or "root"
        except ValueError:
            group = "root"
        item.add_marker(pytest.mark.xdist_group(group))


# =============================================================================
# The scope record — this repo's producer for `docs/test-report-contract.md`
# =============================================================================
#
# `pyproject.toml`'s `addopts` makes a JUnit report a side effect of every run,
# so a run made outside `prawduct-hook test-evidence record` can be ingested
# instead of paid for twice. That is only safe if the recorder can tell a
# whole-suite report from a narrowed one, because both now sit at the same path
# and look alike. This writes the record that tells them apart.
#
# The framework does not install this: prawduct states the requirement and reads
# the record, and each product wires its own runner — its ratified norms say it
# guides and reviews and never implements. This repo is a product like any
# other, and this is its implementation. (No `artifacts/…` citation here on
# purpose: this file is also the worked example a consumer copies, and in their
# repo that path resolves to THEIR artifact.)

SCOPE_RECORD_SUFFIX = ".scope.json"

#: The contract's two verdict values, spelled literally rather than imported
#: from `lib.report_scope`: this file is also the worked example a consumer
#: copies into a repo that has no `plugin/` beside it, and the integration test
#: runs a COPY of it in a scratch project for exactly that reason. The two
#: spellings are pinned against each other in `tests/test_test_report_scope.py`,
#: so they cannot drift even though neither imports the other.
FULL = "full"
PARTIAL = "partial"

#: pytest exit statuses that mean the report cannot be a complete account of the
#: selection, whatever the selection was. `1` (tests failed) is deliberately
#: absent: a red suite is a complete run and recording it is the point of
#: record-on-red.
_INCOMPLETE_EXIT_STATUSES = {
    2: "the run was interrupted",
    3: "pytest hit an internal error",
    4: "pytest was invoked incorrectly",
    5: "no tests were collected",
}


def _selection_is_the_default(config) -> bool:
    """True when this invocation selected what a bare run selects.

    Compares RESOLVED paths, not the strings: the declared command says
    `pytest tests/` while `testpaths` says `tests`, and those are the same
    selection spelled two ways. Any node id (`::`) is a narrowing by
    definition and short-circuits.
    """
    args = list(config.args)
    if any("::" in arg for arg in args):
        return False
    invocation_dir = Path(config.invocation_params.dir)
    chosen = {(invocation_dir / arg).resolve() for arg in args}
    testpaths = [str(p) for p in config.getini("testpaths")]
    if testpaths:
        return chosen == {(Path(config.rootpath) / p).resolve() for p in testpaths}
    # No testpaths configured: a bare run collects from where it was invoked.
    return chosen in ({invocation_dir.resolve()}, {Path(config.rootpath).resolve()})


def classify_invocation(config, exitstatus) -> tuple[str, str | None]:
    """`("full", None)` or `("partial", why)` for one pytest invocation.

    Answers ONE question — *was anything narrowed?* — about the invocation,
    never about the result. A run that merely *could* stop early (`-x`) is
    `partial` even when it completed, because classifying the invocation needs
    no arithmetic over the report and arithmetic is where a false refusal
    would come from. `--ff` is absent on purpose: it reorders the selection
    without reducing it.
    """
    option = config.option
    incomplete = _INCOMPLETE_EXIT_STATUSES.get(exitstatus)
    if incomplete:
        return PARTIAL, f"{incomplete} (pytest exit {exitstatus})"
    if getattr(option, "keyword", ""):
        return PARTIAL, f"-k {option.keyword!r} narrowed the selection"
    if getattr(option, "markexpr", ""):
        return PARTIAL, f"-m {option.markexpr!r} narrowed the selection"
    if getattr(option, "deselect", None):
        return PARTIAL, "--deselect removed tests from the selection"
    if getattr(option, "ignore", None) or getattr(option, "ignore_glob", None):
        return PARTIAL, "--ignore removed paths from the selection"
    if getattr(option, "lf", False) or getattr(option, "stepwise", False):
        return PARTIAL, "the run was scoped to a previous run's failures (--lf/--sw)"
    if getattr(option, "collectonly", False):
        return PARTIAL, "--collect-only ran no tests"
    maxfail = getattr(option, "maxfail", 0) or 0
    if maxfail:
        return PARTIAL, f"--maxfail={maxfail} (or -x) can stop the run before the end"
    if not _selection_is_the_default(config):
        return PARTIAL, "the invocation named specific paths rather than the whole suite"
    return FULL, None


def write_scope_record(config, scope: str, why: str | None) -> Path | None:
    """Write the scope record beside this run's JUnit report; return its path.

    Returns None when there is nothing to describe — no `--junit-xml`, or an
    xdist worker process, which shares the controller's options but writes no
    report of its own. Atomic, because a reader that catches the file
    half-written sees malformed JSON, and malformed refuses.
    """
    xmlpath = getattr(config.option, "xmlpath", None)
    if not xmlpath or hasattr(config, "workerinput"):
        return None
    report = Path(xmlpath).resolve()
    record = {
        "v": 1,
        "scope": scope,
        "report": str(report),
    }
    if why:
        record["why"] = why
    target = report.with_name(report.name + SCOPE_RECORD_SUFFIX)
    tmp = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Named with prawduct's temp suffix (spelled out, since this file is copied
        # into repos with no `plugin/`), which the managed `.gitignore` ignores under
        # `.prawduct/` — the conventional report's directory; a report kept elsewhere
        # needs its own ignore line for `*.prawduct.tmp`. This write runs before any
        # test, and testament treats an in-tree write git does not ignore as making
        # every later test in the process uncacheable across commits.
        fd, tmp = tempfile.mkstemp(
            dir=str(target.parent), prefix=target.name + ".", suffix=".prawduct.tmp"
        )
        with os.fdopen(fd, "w") as handle:
            handle.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
        # `mkstemp` creates 0600. The report beside this is world-readable, and
        # the recorder can be a different user from the one who ran the suite (a
        # container, a CI runner) — where it is, an unreadable record REFUSES
        # the ingest, because the reader fails closed on what it cannot read.
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
    except OSError as exc:
        # A read-only directory or a full disk must not take the suite down
        # with it: this describes the run, it is not part of it. Absence is the
        # permissive case, so failing here costs the guard and never produces a
        # false green — but it is said out loud, because an advisory that fails
        # silently manufactures the confidence it was meant to check.
        if tmp is not None:
            # The temp's name is ignored, so a leftover would pile up unseen.
            # Failing to remove it adds nothing to the NOTE below.
            with contextlib.suppress(OSError):
                os.unlink(tmp)
        print(f"NOTE: could not write the test-report scope record ({exc}) — "
              f"{target} will be absent, and an ingest of this report will be "
              "trusted rather than checked", file=sys.stderr)
        return None
    return target


def venv_warning(prefix: str, executable: str, repo: Path, env: dict[str, str]) -> str | None:
    """The loud message when pytest runs outside the repo's `.venv`, else None (#750).

    Warn, not fail (decided): CI installs into its own interpreter via `pip install ".[dev]"`
    and must keep passing, and a hard fail would also block a deliberate out-of-venv run. CI is
    recognised by `CI`; `PRAWDUCT_ALLOW_ANY_PYTHON` is the explicit opt-out.
    """
    if env.get("CI") or env.get("PRAWDUCT_ALLOW_ANY_PYTHON"):
        return None
    venv = (repo / ".venv").resolve()
    here = Path(prefix).resolve()
    if here == venv or venv in here.parents:
        return None
    return (
        f"WARNING: pytest is running outside the repo venv. Expected {venv}; "
        f"running {executable} (sys.prefix {prefix}). A different interpreter can fail tests "
        "that pass in the venv (a fresh worktree needs `uv sync --extra dev`). "
        "Set PRAWDUCT_ALLOW_ANY_PYTHON=1 to silence."
    )


# --- #860: a test that removes its own access must say so -----------------------
#
# Root walks through any mode, so a test asserting that an unreadable or
# read-only fixture refuses passes only for an ordinary user. Such a test carries
# `@pytest.mark.non_root`, which the hook above skips under root. Which tests
# need it is OBSERVED, not parsed: a scan of the source misses every route but
# the ones it was written for (a fixture, a helper calling a helper, a mode held
# in a variable), and the ranch runners run the suite as root.

#: The drops made by test code during the current test (setup, call, teardown).
_ACCESS_DROPS: "list[str]" = []
_TESTS_DIR = str(Path(__file__).resolve().parent)
_STDLIB_DIR = os.path.dirname(os.__file__)
_real_chmod = os.chmod


def drops_owner_access(path, mode: int) -> bool:
    """Would ``mode`` take the owner's own access away from ``path``?

    A directory needs read, write and search to be listed, changed and entered;
    a file needs read and write. Asked before the mode changes, of the path as
    it is.
    """
    try:
        is_dir = os.path.isdir(path)
    except (OSError, TypeError, ValueError):
        return False
    needed = 0o700 if is_dir else 0o600
    return (mode & needed) != needed


def _called_from_test_code() -> bool:
    """Is the nearest caller outside the standard library a file under
    `tests/`? Product code a test runs may change modes for its own reasons;
    only a test's own fixture is the test's claim."""
    frame = sys._getframe(2)
    while frame is not None:
        filename = frame.f_code.co_filename
        if not filename.startswith(_STDLIB_DIR):
            return filename.startswith(_TESTS_DIR)
        frame = frame.f_back
    return False


def _observed_chmod(path, mode, *args, **kwargs):
    if _called_from_test_code() and drops_owner_access(path, mode):
        _ACCESS_DROPS.append(f"{os.fspath(path) if not isinstance(path, int) else path} -> {oct(mode)}")
    return _real_chmod(path, mode, *args, **kwargs)


_observed_chmod.observes_access_drops = True


def access_drop_failure(item, drops: "list[str]") -> "str | None":
    """The failure for a test that dropped its own access unmarked, or None."""
    if not drops or item.get_closest_marker("non_root") is not None:
        return None
    return (
        f"{item.nodeid} takes its own access away ({drops[0]}) and carries no "
        "@pytest.mark.non_root. Root walks through that mode, so under root the refusal this "
        "test relies on never happens; mark it so the shared hook skips it there."
    )


# --- a fact read from the evidence store is shared, so nothing may write to it ----
#
# `evidence.read_facts` hands every caller in a process the same fact dicts, so a caller that
# writes to one changes what the next gate reads. Whether any does is OBSERVED across the whole
# suite rather than tested caller by caller: the parses a test's code was given are kept, and
# when the test ends each is compared with a fresh parse of the same bytes. The module is looked
# up in `sys.modules`, never imported, so no test's import closure grows by it.

#: `(evidence module, parse)` for each parse handed out during the current test.
_STORE_PARSES: "list[tuple]" = []


def _keep_store_parse(evidence, parse) -> None:
    """Keep ``parse`` for the end of the test. One begun from the last one holds the same fact
    dicts and more, so it takes that one's place: a test that appends in a loop costs one check."""
    if any(kept is parse for _module, kept in _STORE_PARSES):
        return
    if _STORE_PARSES:
        last = _STORE_PARSES[-1][1]
        if last.facts and parse.facts and parse.facts[0] is last.facts[0]:
            _STORE_PARSES.pop()
    _STORE_PARSES.append((evidence, parse))


def watch_store_parses() -> bool:
    """Observe every parse the loaded `lib.evidence` hands out. True when this call began it."""
    evidence = sys.modules.get("lib.evidence")
    real = getattr(evidence, "_parse_store", None)
    if real is None or getattr(real, "observes_store_parses", False):
        return False

    def observed(path, raw):
        parse = real(path, raw)
        _keep_store_parse(evidence, parse)
        return parse

    observed.observes_store_parses = True
    evidence._parse_store = observed
    return True


def store_write_failure(item, parses: "list[tuple]") -> "str | None":
    """The failure for a test whose code wrote to a fact it was given, or None."""
    for evidence, parse in parses:
        fresh = evidence._StoreParse(parse.path, parse.raw, None)
        evidence._parse_lines(fresh, evidence._store_text(parse.raw))
        if fresh.facts == parse.facts:
            continue
        written = [
            f"{was['kind']} {was['id']}" for was, now in zip(fresh.facts, parse.facts) if was != now
        ]
        return (
            f"{item.nodeid} ran code that wrote to a fact `evidence.read_facts` gave it "
            f"({', '.join(written[:3])}). Every reader in the process shares that dict, so the "
            "next gate would read the change as evidence; build a new dict instead."
        )
    return None


@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item):
    _ACCESS_DROPS.clear()
    _STORE_PARSES.clear()
    watch_store_parses()
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item, nextitem):
    result = yield
    if watch_store_parses():
        # The module was first loaded by this test, so nothing watched it: its last parse stands in.
        kept = sys.modules["lib.evidence"]._kept_parse
        if kept is not None:
            _keep_store_parse(sys.modules["lib.evidence"], kept)
    failure = access_drop_failure(item, _ACCESS_DROPS) or store_write_failure(item, _STORE_PARSES)
    _ACCESS_DROPS.clear()
    _STORE_PARSES.clear()
    if failure:
        pytest.fail(failure, pytrace=False)
    return result


def pytest_configure(config):
    """Anchor the report to the project root, then claim it as incomplete.

    **The anchoring is not cosmetic.** pytest resolves `--junit-xml` against the
    INVOCATION directory (`os.path.abspath`), not the rootdir, so
    `cd tests && pytest` would write `tests/.prawduct/.test-report.xml` — a path
    the managed `.gitignore` entries do not match (a pattern containing a slash
    is anchored to the repo root) and the session boundary does not clear, which
    is untracked run output one `git add -A` from being committed. Rewriting the
    option here, before the junitxml plugin builds its writer, makes the
    conventional path mean the same thing from any working directory. Only a
    RELATIVE path is touched: an explicit absolute one is the caller's choice.

    **Then the record is claimed as incomplete.** A run that is killed, crashes,
    or is interrupted never reaches `pytest_sessionfinish`, and what it leaves
    behind is a truncated report. Writing `partial` first means the record
    beside such a report says so, rather than the PREVIOUS run's `full` verdict
    sitting there vouching for it.
    """
    if not hasattr(config, "workerinput"):
        warning = venv_warning(sys.prefix, sys.executable, Path(config.rootpath), dict(os.environ))
        if warning:
            sys.stderr.write(warning + "\n")
    xmlpath = getattr(config.option, "xmlpath", None)
    if xmlpath and not os.path.isabs(xmlpath):
        config.option.xmlpath = str(Path(config.rootpath) / xmlpath)
    write_scope_record(config, PARTIAL, "the run did not finish")
    # Installed once per process. A second copy of this module (`import tests.conftest`, whose
    # configure a test calls) would wrap the observer in itself, and from then on every mode
    # change, a product's included, would be called from this file and credited to the tests.
    if not getattr(os.chmod, "observes_access_drops", False):
        os.chmod = _observed_chmod


def pytest_sessionfinish(session, exitstatus):
    scope, why = classify_invocation(session.config, exitstatus)
    write_scope_record(session.config, scope, why)


def pytest_report_header(config):
    """Print a notice when tests run in parallel via pytest-xdist."""
    worker_count = getattr(config, "workerinput", None)
    if worker_count is not None:
        return []  # Worker process — don't print
    num_workers = getattr(config.option, "numprocesses", None)
    if num_workers and num_workers != 0:
        return [
            "NOTE: Running with pytest-xdist (parallel). Use '-n0' for sequential execution.",
        ]
    return []


#: The v2 (pre-3.3.4, model-written) dispatch-manifest shape: parseable JSON
#: carrying none of the v3 interval fields. Lives HERE because two test modules
#: import it, pinning three distinct behaviours — the CRT-W2NV validation
#: regression and the #676 message readings in `test_critic_consolidate.py`, and
#: the Stop-hook backstop's version-skew cause in `test_stop_abandoned_critic.py`.
#: Hoisting it into ONE of those modules and hand-inlining the copy into the
#: other is how a "one definition" rationale ships with two definitions under it.
V2_MANIFEST = {
    "mode": "final-chunk-review", "mode_chosen_by": "rule-3",
    "roster": ["correctness", "design", "sustainability"],
    "commit_reviewed": "abc", "files_reviewed": ["x.py"],
    "scope": "demo", "model": "opus",
}


@pytest.fixture(autouse=True, scope="session")
def _unpin_project_dir():
    """Remove `CLAUDE_PROJECT_DIR` from the environment for the whole session.

    **This closes a class that three hand-copied helpers could not.**
    `gitstate.resolve_project_dir` returns that pin whenever cwd is not a git
    work tree, and a pytest `tmp_path` never is — so any test spawning
    `prawduct-hook` with an inherited environment targets whatever the harness
    pinned instead of its fixture. Under a harness that sets the variable (Claude
    Code does), `tests/test_lifecycle_cli.py` and `tests/test_plan_archive.py`
    would run `lifecycle-repair` and `archive-plan` — both WRITERS — against the
    real repository. They pass today only because the variable happens to be
    unset here, which is the worst way for a hazard to be invisible.

    The per-file remedy was a pinned-env helper copied into each file that
    noticed. Three near-identical copies later, two write-command call sites
    were still open, because a convention only protects the files whose author
    knew about it. Deleting the variable once protects every test, including
    ones not yet written — which is the difference between fixing instances and
    closing a class.

    A test that WANTS the pin still sets it explicitly (`env={...}` on the
    subprocess, or `monkeypatch.setenv`); this only removes the ambient
    inheritance that nobody asked for.
    """
    import os

    saved = os.environ.pop("CLAUDE_PROJECT_DIR", None)
    try:
        yield
    finally:
        if saved is not None:
            os.environ["CLAUDE_PROJECT_DIR"] = saved


#: The deployed stats collector's host, from `lib.collector_endpoint`, which imports nothing:
#: whatever this file imports is in every test's dependency closure, and the client
#: (`lib.contribution`) reaches most of `lib/`. None when no collector is pinned.
try:
    from lib.collector_endpoint import COLLECTOR_ENDPOINT  # noqa: E402
except ModuleNotFoundError:
    # The scratch-project copy of this file (see the clock import above): no plugin beside
    # it, so no client that could send.
    COLLECTOR_ENDPOINT = ""
LIVE_COLLECTOR_HOST = urlsplit(COLLECTOR_ENDPOINT).hostname


def refuse_live_collector(monkeypatch) -> None:
    """Make every urllib request to :data:`LIVE_COLLECTOR_HOST` fail loudly, for this test.

    The guard sits at `urllib.request.OpenerDirector.open`, which every urllib request goes
    through (`urlopen` and a built opener alike), and judges the request's own URL, so a
    proxy in the environment does not hide the destination. A test's own local server, and
    any other host, is untouched."""
    import urllib.request

    real_open = urllib.request.OpenerDirector.open

    def guarded(self, fullurl, *args, **kwargs):
        url = fullurl if isinstance(fullurl, str) else fullurl.full_url
        if LIVE_COLLECTOR_HOST and urlsplit(url).hostname == LIVE_COLLECTOR_HOST:
            raise AssertionError(
                f"a test tried to reach the live collector ({LIVE_COLLECTOR_HOST})"
            )
        return real_open(self, fullurl, *args, **kwargs)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", guarded)


@pytest.fixture(autouse=True)
def _never_post_to_the_live_collector(monkeypatch):
    """Refuse, in every test, a request bound for the deployed collector.

    `contribution.COLLECTOR_ENDPOINT` is the live collector, and its bundles are
    public. A test that forgot to stub the transport would publish a synthetic
    report to them, and the collector cannot tell it from a real contribution.
    So every test runs under :func:`refuse_live_collector`: a request to the pinned
    endpoint's host fails loudly, whichever module sends it.
    """
    refuse_live_collector(monkeypatch)
