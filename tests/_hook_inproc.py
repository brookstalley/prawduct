"""Run `plugin/bin/prawduct-hook` inside the test process, as a fresh child would run it.

Why in-process at all: testament vouches for a git child run under the suite's isolated
environment, and for nothing else a test spawns, so a test that runs the hook as a `python3`
child can never have its result reused. Calling `main()` here keeps the hook's own git children
the only subprocesses, and those are the vouched kind.

What a fresh `python3 prawduct-hook <args>` child gave a test, and how :func:`run_hook` gives
the same:

- **argv dispatch and exit code.** `main()` reads `sys.argv` and returns the exit code, so argv
  is swapped for the call. A command that raises `SystemExit` is read the way the interpreter
  reads it: `None` is 0, an int is itself, anything else is printed to stderr and is 1.
- **stdout and stderr, at the file descriptors.** Fds 1 and 2 are pointed at temporary files for
  the call, and `sys.stdout`/`sys.stderr` write to them, so output from a child the hook starts
  without capturing lands in the same stream, in order, as it did through a pipe. stdin is empty,
  as a closed pipe is.
- **cwd and environment.** The caller's `cwd` (or the process's, as `subprocess.run` without
  `cwd` inherited it) and its environment overlay are applied for the call and restored after,
  over the suite's environment rather than in place of it, so `conftest.TEST_ENV` (git's
  isolation and the suite's one clock) and any seam a fixture sets reach the hook's git children
  and its code. What a scratch child environment used
  to keep out is stripped instead: :data:`STRIPPED_ENV` (the host's and CI's variables, which a
  developer's session or a CI job sets ambiently) and git's repository-locating variables.
- **process state.** Each call executes a fresh copy of the hook's module, so the hook's own
  globals start new. The library modules are shared with the test process, so every module-level
  value production mutates is listed in :data:`PROCESS_STATE`: emptied or reset before the call,
  restored after, so neither a previous call nor the test's own in-process use leaks into the
  hook, and the hook leaks nothing back. :data:`PROCESS_CONSTANTS` lists the values left alone:
  memos a fresh process computes the same (the running plugin's own build and code identity
  among them), and the seeded id sequence's draw count, whose reset would make two calls mint
  the same id where two children never did. `tests/test_hook_inproc.py` derives both from
  the code, so a new memo cannot be missed by forgetting to list it.
- **exit handlers.** The tree-key memo saves itself from an `atexit` handler; the call runs that
  save before it returns, as a child's exit did.
- **a process that is gone afterwards.** A child's pid named no live process once it exited, and
  the test-evidence recorder stamps its pid into an `in_progress` record that `test-status` later
  probes. So for the call `lib.record_progress` reads its pid as :data:`EXITED_PID`, which no
  process can hold, and a stamp the call leaves behind reads as interrupted, as the child's did.
  Only that module's view changes: anything else that writes or probes its own pid during the
  call (a temp-file name, a lock) sees a live process, as the child saw itself.

- **stub executables.** A fixture that put a stub `git` (a shell script) first on PATH gave the
  child a fake whose answers are a function of its argv. Run that way in this process, the stub
  would be the test's own child, which testament vouches for no more than the hook's `python3`.
  So a caller may hand :func:`run_hook` the same answers as Python (``stubs``, by executable
  name): for the call, a `subprocess.run` of that executable, by bare name or by any path, is
  answered by the stub rather than started, with the return code, the output streams, `check`
  and `text` handled as `subprocess.run` handles a child's. Every other `subprocess.run` (a real
  `git`, which testament does vouch for) starts as before. A call form `subprocess.run` itself
  refuses (`input=` beside `stdin=`, `capture_output=` beside a stream, a keyword `Popen` does
  not know) raises here too, so a production call that fails for real fails in the test
  (:func:`_refuse_what_run_refuses`). The caller keeps the stub file on PATH too, so a
  `shutil.which` still finds it, and owns a parity check that the two agree. A process table
  (`ps -o stat=,etime= -p PID`, what `lib.record_progress` asks) is answered by
  :func:`process_table`. A mock `git` (and `gh`) a fixture puts on PATH is built by
  :func:`write_mock_git` from one answer table, as the script and as the stub, so a new argv the
  hook asks is taught once; `tests/test_hook_inproc.py` holds the two equal.
- **Python children.** The hook starts Python scripts of its own: the test-evidence recorder runs
  `bin/test-reference-verify`, and a declared test command such as `python3 runner.py`. Each would
  be a `python3` child, as opaque to testament as the hook's. So for the call a `subprocess.run`
  of an interpreter on a script file or on `-c` runs that script in this process instead
  (:func:`_python_children`), the way the hook runs; `-m` (a real pytest), a call off the main
  thread, and any stream it does not model still start a real child. A command that cannot
  launch (a name on no `PATH`, a file without the execute bit) raises the `FileNotFoundError` or
  `PermissionError` `Popen` raises, without a child (:func:`_launch_failure`), unless a stub
  answers to its name.

What it cannot give: a timeout (nothing can stop a call in this process), and a different
interpreter. A test whose subject is the process boundary itself (the entry point parsing on an
old interpreter, the exit status the OS reports) runs a real child and says so with
`@pytest.mark.uncacheable`.
"""

from __future__ import annotations

import atexit
import errno
import inspect
import io
import os
import re
import runpy
import subprocess
import sys
import sysconfig
import tempfile
import threading
import traceback
import types
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

PLUGIN_ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = PLUGIN_ROOT / "bin" / "prawduct-hook"

#: Variables a fresh child never saw, because the helpers built its environment from scratch: the
#: host's and the plugin's own switches, and the CI context the backlog's write guards read. A
#: developer's Claude Code session or a GitHub Actions job sets these ambiently, and the hook
#: would act on them (`CLAUDE_CONFIG_DIR` points it at the real configuration home,
#: `GITHUB_ACTIONS` makes it an unattended actor). An overlay naming one sets it for the call.
#: `tests/test_hook_inproc.py` checks this against the names production reads.
STRIPPED_ENV = frozenset({
    "CLAUDE_CONFIG_DIR",
    "CLAUDE_PLUGIN_ROOT",
    "CLAUDE_PROJECT_DIR",
    "GITHUB_ACTIONS",
    "GITHUB_EVENT_NAME",
    "GITHUB_HEAD_REF",
    "GITHUB_REPOSITORY",
    "GITHUB_WORKFLOW",
    "PRAWDUCT_ACTOR_AUTHORIZED",
    "PRAWDUCT_ALLOW_EPHEMERAL_WRITES",
    "PRAWDUCT_GIT_TIMEOUT",
    "PRAWDUCT_HOST",
    "PRAWDUCT_PROJECT_DIR",
    "PRAWDUCT_PR_HEAD_REPO",
    "PRAWDUCT_PYTHON_REEXEC",
    "PRAWDUCT_UNATTENDED",
    "PRAWDUCT_VERIFY_CHUNK_ID",
    "PRAWDUCT_WORKER",
    "TESTAMENT_HOME",
})

#: Module-level values production changes while it runs, as `(module, attribute, fresh value)`.
#: A container is emptied in place (other modules may hold the same object); anything else is
#: rebound to the fresh value.
PROCESS_STATE = (
    ("lib.advisory_store", "_REGISTRY", dict),
    ("lib.buildplan_refs", "_GIT_REF_NAMES_CACHE", dict),
    ("lib.buildplan_refs", "_GIT_REMOTE_SLUGS_CACHE", dict),
    ("lib.critic_marker", "LAST_ROSTER_ERROR", None),
    ("lib.evidence", "_ATTRIBUTED_BAD_TIMEOUTS", set),
    ("lib.evidence", "_ATTRIBUTED_BAD_TREES", set),
    ("lib.evidence", "_confirmed_repositories", set),
    ("lib.evidence", "_kept_parse", None),
    ("lib.plan_status", "_INTERVAL_READS", dict),
    ("lib.record_progress", "_PROBED", dict),
    ("lib.tree_key_memo", "_MEMOS", dict),
    ("_python_floor", "REEXECUTED_FROM", None),
)

#: Per-process values deliberately NOT reset, with why: a memo a fresh process would compute the
#: same, or a count whose reset would make two calls collide where two processes did not.
#: The first three describe the running plugin, which is this checkout's: production memoises
#: them because the code that runs cannot change under a running process, and the code the hook
#: runs here is the test process's own. Resetting them would make every call probe this
#: checkout's repository, a live-state read no fixture controls.
PROCESS_CONSTANTS = {
    ("lib.evidence", "_build_memo"): "the running plugin's build, its checkout's commit",
    ("lib.verdict_cache", "_CODE_IDENTITY"): "the running plugin's code identity",
    ("lib.verdict_cache", "_MODULE_DIGEST"): "the bytes of the running plugin's identity modules",
    ("lib.learnings_files", "glob_to_regex"): "a pure function of its argument",
    ("lib.record_progress", "this_machine"): "this machine's boot identity, the same in any process",
    ("lib.entropy", "_drawn"): (
        "the seeded id sequence's draw count. Not reset, because a fresh process's tokens never"
        " repeated another process's: two calls in one test must mint distinct ids, as two"
        " children did, and this process's pid is the same for both"),
}

#: One above the largest pid Linux can allocate (`pid_max` is at most 2**22), and far above
#: macOS's 99,998, so no process holds it and a liveness probe of it reads "exited".
EXITED_PID = 2**22 + 1

_code: types.CodeType | None = None


def _hook_code() -> types.CodeType:
    """The hook's compiled code, compiled once per process: compiling it is most of a load."""
    global _code
    if _code is None:
        _code = compile(HOOK.read_text(encoding="utf-8"), str(HOOK), "exec")
    return _code


def _fresh_hook() -> types.ModuleType:
    """A new module executing the hook's code. Not named `__main__`, so the Python floor check
    (a re-exec on an old interpreter) and the script's own `sys.exit(main())` do not run."""
    module = types.ModuleType("prawduct_hook_inproc")
    module.__file__ = str(HOOK)
    exec(_hook_code(), module.__dict__)
    return module


def _repo_locating_env() -> frozenset[str]:
    from lib import gitstate  # noqa: PLC0415 — conftest seeds the plugin on sys.path

    return gitstate.REPO_LOCATING_ENV


@contextmanager
def _environment(overlay: dict[str, str]):
    saved = dict(os.environ)
    try:
        for name in STRIPPED_ENV | _repo_locating_env():
            os.environ.pop(name, None)
        os.environ.update(overlay)
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


@contextmanager
def _cwd(cwd: Path | str | None):
    if cwd is None:
        yield
        return
    saved = os.getcwd()
    os.chdir(cwd)
    try:
        yield
    finally:
        os.chdir(saved)


class _OsWithAnExitedPid:
    """`os`, as `lib.record_progress` sees it for a call: its own pid is :data:`EXITED_PID`."""

    @staticmethod
    def getpid() -> int:
        return EXITED_PID

    def __getattr__(self, name: str):
        return getattr(os, name)


@contextmanager
def _exited_pid():
    """The recorder's stamp names a process that is gone, and only the stamp: the rest of the
    process (a temp-file name, a lock, the test's own liveness probes) keeps its real pid."""
    from lib import record_progress  # noqa: PLC0415 — the module the hook's lazy import reaches

    saved = record_progress.os
    record_progress.os = _OsWithAnExitedPid()
    try:
        yield
    finally:
        record_progress.os = saved


@contextmanager
def _argv(argv: list[str]):
    saved = sys.argv
    sys.argv = argv
    try:
        yield
    finally:
        sys.argv = saved


def _reset(module: types.ModuleType, attr: str, fresh) -> None:
    current = getattr(module, attr)
    if isinstance(current, (dict, set, list)):
        current.clear()
    else:
        setattr(module, attr, fresh)


@contextmanager
def _fresh_process_state():
    """Every :data:`PROCESS_STATE` value as a new process has it, for the call; restored after.

    Only modules already imported hold state; one the call imports starts fresh by itself, and is
    reset again afterwards so the call's values do not reach the test's own use of it."""
    restore = []
    for module_name, attr, fresh in PROCESS_STATE:
        module = sys.modules.get(module_name)
        if module is None:
            restore.append((module_name, attr, fresh, None))
            continue
        current = getattr(module, attr)
        saved = current.copy() if isinstance(current, (dict, set, list)) else current
        _reset(module, attr, fresh)
        restore.append((module_name, attr, fresh, (saved,)))
    try:
        yield
    finally:
        for module_name, attr, fresh, saved in reversed(restore):
            module = sys.modules.get(module_name)
            if module is None:
                continue
            _reset(module, attr, fresh)
            if saved is None:
                continue
            (value,) = saved
            current = getattr(module, attr)
            if isinstance(current, list):
                current.extend(value)
            elif isinstance(current, (dict, set)):
                current.update(value)
            else:
                setattr(module, attr, value)


@contextmanager
def _captured_fds(stdin: str, *, merge: bool = False):
    """Point fds 1 and 2 (and `sys.stdout`/`sys.stderr`) at temp files and `sys.stdin` at
    ``stdin``; yield a dict holding their bytes once the call is over. ``merge`` points both at
    one file, as `stderr=subprocess.STDOUT` does, and its bytes are all under ``stdout``."""
    out_file = tempfile.TemporaryFile()
    err_file = out_file if merge else tempfile.TemporaryFile()
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass
    saved_fds = (os.dup(1), os.dup(2))
    saved_streams = (sys.stdout, sys.stderr, sys.stdin)
    os.dup2(out_file.fileno(), 1)
    os.dup2(err_file.fileno(), 2)
    # Unbuffered byte writes through to the fds, so the hook's prints and its children's
    # uncaptured output interleave as they did through a pipe.
    sys.stdout = io.TextIOWrapper(
        open(os.dup(1), "wb", buffering=0), encoding="utf-8", write_through=True
    )
    # The interpreter's own stderr escapes what it cannot encode (a surrogate from a
    # non-UTF-8 path) rather than raising; its stdout is strict.
    sys.stderr = io.TextIOWrapper(
        open(os.dup(2), "wb", buffering=0), encoding="utf-8", errors="backslashreplace",
        write_through=True,
    )
    sys.stdin = io.StringIO(stdin)
    result: dict[str, bytes] = {}
    try:
        yield result
    finally:
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.flush()
                stream.close()
            except (OSError, ValueError):
                pass
        sys.stdout, sys.stderr, sys.stdin = saved_streams
        os.dup2(saved_fds[0], 1)
        os.dup2(saved_fds[1], 2)
        os.close(saved_fds[0])
        os.close(saved_fds[1])
        for key, handle in (("stdout", out_file), ("stderr", err_file)):
            if merge and key == "stderr":
                result[key] = b""
                continue
            handle.seek(0)
            result[key] = handle.read()
            handle.close()


def _text(data: bytes) -> str:
    """Decode as `subprocess.run(text=True)` does: UTF-8, universal newlines."""
    return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8", errors="replace").read()


def _exit_code(exc: SystemExit) -> int:
    code = exc.code
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    print(code, file=sys.stderr)
    return 1


#: A stub executable: ``(argv, input) -> (returncode, stdout, stderr)``, all text.
Stub = Callable[[list[str], "str | None"], "tuple[int, str, str]"]

#: What `subprocess.run` takes besides what it hands to `Popen`.
_RUN_ONLY = frozenset({"input", "capture_output", "timeout", "check"})


def _refuse_what_run_refuses(args, posargs: tuple, kwargs: dict) -> None:
    """Raise what `subprocess.run(args, *posargs, **kwargs)` raises before it starts anything.

    A stand-in that answers a call in-process must not accept a form the real function rejects,
    or a production call that fails for real passes in a test (#1320). The checks are the real
    function's own, in its order, with `Popen`'s signature read live so a keyword it does not
    know raises as it does: a positional beyond `Popen`'s, an unknown keyword, ``input`` beside a
    ``stdin``, ``capture_output`` beside a ``stdout`` or ``stderr``, and an ``input`` of the type
    the stream's mode cannot take (:func:`_input_type_error`)."""
    popen_kwargs = {k: v for k, v in kwargs.items() if k not in _RUN_ONLY}
    inspect.signature(subprocess.Popen).bind(args, *posargs, **popen_kwargs)
    if kwargs.get("input") is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
    if kwargs.get("capture_output"):
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
    failure = _input_type_error(kwargs)
    if failure is not None:
        raise failure


def _input_type_error(kwargs: dict) -> "Exception | None":
    """What `subprocess.run` raises for an ``input`` its stdin cannot take, or ``None``.

    Which error, and whether one, depends on how `Popen.communicate` runs, so this follows it
    (the same on 3.12, 3.13 and 3.14, `tests/test_hook_inproc.py` checks each form against the
    real function). With stdin the only pipe and no timeout, the input is written as it is and
    only when it is not empty: text for a binary pipe is a `TypeError`, bytes for a text pipe is
    a `TypeError`, and an empty input of either type is never written. Otherwise the loop that
    serves several pipes (or a timeout) takes it: a text pipe encodes the input first, so bytes,
    empty or not, are an `AttributeError`, and a binary pipe sends it through a `memoryview`, so
    a non-empty `str` is a `TypeError`. An ``input`` of any other type is not modelled."""
    given = kwargs.get("input")
    if not isinstance(given, (str, bytes, bytearray)):
        return None
    as_text = bool(kwargs.get("text") or kwargs.get("universal_newlines")
                   or kwargs.get("encoding") or kwargs.get("errors"))
    capture = bool(kwargs.get("capture_output"))
    pipes = 1 + (capture or kwargs.get("stdout") == subprocess.PIPE) + (
        capture or kwargs.get("stderr") == subprocess.PIPE)
    wrong_type = isinstance(given, str) != as_text
    if kwargs.get("timeout") is None and pipes == 1:
        if given and wrong_type:
            if as_text:
                return TypeError(f"write() argument must be str, not {type(given).__name__}")
            return TypeError("a bytes-like object is required, not 'str'")
        return None
    if as_text and not isinstance(given, str):
        return AttributeError(f"'{type(given).__name__}' object has no attribute 'encode'")
    if not as_text and isinstance(given, str) and given:
        return TypeError("memoryview: a bytes-like object is required, not 'str'")
    return None


def _stub_output(kwargs: dict, stream: str, text: str, as_text: bool):
    """What `subprocess.run` hands back for one stream of a stub, and where else it goes: kept
    when captured, written to this process's fd when inherited (as a child's went), else dropped."""
    target = kwargs.get(stream)
    if target not in (None, subprocess.PIPE, subprocess.DEVNULL, subprocess.STDOUT):
        # A file or a descriptor: a real child would write there, and the stub has no way to.
        # Refuse rather than drop the output and hand back a result that looks like a run.
        raise TypeError(f"a stubbed executable cannot write {stream} to {target!r}; capture it")
    if kwargs.get("capture_output") or target == subprocess.PIPE:
        return text if as_text else text.encode("utf-8", "surrogateescape")
    if stream == "stderr" and target == subprocess.STDOUT:
        return None
    if target is None and text:
        os.write(1 if stream == "stdout" else 2, text.encode("utf-8", "surrogateescape"))
    return None


#: The executable names a stand-in answers right now, kept here and not on the `subprocess.run`
#: that answers them: a test's own wrapper around `subprocess.run` (a spy that records calls and
#: passes them on) drops an attribute, and the Python-child twin, which refuses a command that
#: cannot launch, must still leave a stubbed name to its stub, since a stub needs no file.
_stubbed_names: frozenset[str] = frozenset()


@contextmanager
def _stubbed_children(stubs: "dict[str, Stub]"):
    """`subprocess.run` answers a stubbed executable in-process, for the call; restored after."""
    global _stubbed_names
    if not stubs:
        yield
        return
    real_run, saved = subprocess.run, _stubbed_names
    subprocess.run = _stub_run(stubs, real_run)
    _stubbed_names = saved | frozenset(stubs)
    try:
        yield
    finally:
        subprocess.run = real_run
        _stubbed_names = saved


def _stub_run(stubs: "dict[str, Stub]", real_run):
    """A `subprocess.run` that answers each stubbed executable in-process and hands every other
    call to ``real_run``."""

    def run(args, *posargs, **kwargs):
        argv = [os.fsdecode(a) for a in args] if isinstance(args, (list, tuple)) else None
        stub = stubs.get(os.path.basename(argv[0])) if argv else None
        if stub is None:
            return real_run(args, *posargs, **kwargs)
        _refuse_what_run_refuses(args, posargs, kwargs)
        as_text = bool(kwargs.get("text") or kwargs.get("universal_newlines")
                       or kwargs.get("encoding") or kwargs.get("errors"))
        if kwargs.get("stdin") not in (None, subprocess.DEVNULL):
            raise TypeError("a stubbed executable reads only `input=`, not a `stdin=` stream")
        stdin = kwargs.get("input")
        if isinstance(stdin, bytes):
            # A child gets the bytes as they are; surrogateescape keeps every one of them.
            stdin = stdin.decode("utf-8", "surrogateescape")
        code, out, err = stub(argv, stdin)
        if kwargs.get("stderr") == subprocess.STDOUT:
            out, err = out + err, ""
        result = subprocess.CompletedProcess(
            args, code, _stub_output(kwargs, "stdout", out, as_text),
            _stub_output(kwargs, "stderr", err, as_text),
        )
        if kwargs.get("check") and code:
            raise subprocess.CalledProcessError(code, args, result.stdout, result.stderr)
        return result

    return run


def stub_children(monkeypatch, stubs: "dict[str, Stub]") -> None:
    """:func:`_stubbed_children` for a fixture, installed through ``monkeypatch``.

    A context manager entered by a fixture restores `subprocess.run` at the fixture's teardown,
    and ``monkeypatch`` is torn down after the fixtures that use it; a test that patched
    `subprocess.run` over the stub then puts the stub back, and every later test in the process
    gets it. Installed through ``monkeypatch``, all of them unwind in the order they were made;
    ``tests/test_hook_inproc.py`` refuses a fixture that enters the context manager instead."""
    monkeypatch.setattr(subprocess, "run", _stub_run(stubs, subprocess.run))
    monkeypatch.setattr(sys.modules[__name__], "_stubbed_names", _stubbed_names | frozenset(stubs))


def process_table(table: "dict[int, tuple[str, str]]") -> Stub:
    """A `ps` stand-in answering the one question `lib.record_progress` asks of the process table,
    `ps -o stat=,etime= -p PID`: the row for ``pid`` from ``table`` (``{pid: (stat, etime)}``), or
    exit 1 with no output for a pid the table does not hold, as `ps` answers a pid no process has.
    Any other `ps` argv is refused: a stand-in that answered a question it was never built for
    would give a test a table no `ps` has. Install it with ``stub_children(monkeypatch,
    {"ps": process_table({os.getpid(): ("S", "01:00")})})``. ``tests/test_hook_inproc.py`` checks
    its rows against a real `ps`."""

    def ps(argv: list[str], stdin: "str | None") -> "tuple[int, str, str]":
        # `stub_children` routes a `ps` by any path to this stand-in, so a path is the program.
        if (os.path.basename(argv[0]) != "ps" or argv[1:4] != ["-o", "stat=,etime=", "-p"]
                or len(argv) != 5):
            raise AssertionError(f"the ps stand-in answers `ps -o stat=,etime= -p PID`, not {argv}")
        row = table.get(int(argv[4]))
        if row is None:
            return 1, "", ""
        return 0, f"{row[0]:<4} {row[1]:>11}\n", ""

    return ps


def _sh(text: str) -> str:
    """``text`` as one single-quoted shell word."""
    return "'" + text.replace("'", "'\\''") + "'"


@dataclass(frozen=True)
class Answer:
    """One row of a mock executable's answer table. The first row whose ``args`` are the call's
    leading arguments (and whose ``last``, when given, is its final argument) answers it with
    ``code`` and ``out``: stdout exactly as written, or a file whose content is the stdout, read
    at each call (the way a script's `cat` reads it). A call no row matches exits 0 with nothing."""

    args: tuple[str, ...] = ()
    last: "str | None" = None
    code: int = 0
    out: "str | Path" = ""

    def matches(self, args: list[str]) -> bool:
        return (args[:len(self.args)] == list(self.args)
                and (self.last is None or bool(args) and args[-1] == self.last))

    def script_line(self) -> str:
        tests = [f'"${n}" == {_sh(a)}' for n, a in enumerate(self.args, 1)]
        if self.last is not None:
            tests.append(f'"${{@: -1}}" == {_sh(self.last)}')
        if isinstance(self.out, Path):
            say = f"cat {_sh(str(self.out))}; "
        else:
            say = f"printf %s {_sh(self.out)}; " if self.out else ""
        return f"if [[ {' && '.join(tests) or 'true'} ]]; then {say}exit {self.code}; fi"


@dataclass(frozen=True)
class MockExecutable:
    """A fake executable as one answer table, rendered twice: :meth:`script` is the file a test
    puts on PATH for a child (and for `shutil.which`), and :meth:`stub` answers the same argv in
    this process through ``run_hook(stubs=...)``. Both come from ``answers``, so a row added to
    the table is taught to both. ``log``, when set, takes one line per call: the arguments after
    the executable's name, joined by spaces."""

    name: str
    answers: "tuple[Answer, ...]"
    log: "Path | None" = None

    def script(self) -> str:
        lines = ["#!/bin/bash"]
        if self.log is not None:
            lines.append(f'echo "$@" >> {_sh(str(self.log))}')
        lines += [answer.script_line() for answer in self.answers]
        return "\n".join([*lines, "exit 0"]) + "\n"

    def stub(self) -> Stub:
        def answer(argv: list[str], _stdin: "str | None") -> "tuple[int, str, str]":
            args = argv[1:]
            if self.log is not None:
                with self.log.open("a", encoding="utf-8") as handle:
                    handle.write(" ".join(args) + "\n")
            for row in self.answers:
                if row.matches(args):
                    out = row.out.read_text() if isinstance(row.out, Path) else row.out
                    return row.code, out, ""
            return 0, "", ""

        return answer


@dataclass(frozen=True)
class MockTools:
    """What :func:`write_mock_git` built: the executables, the directory holding their scripts,
    and the git directory the mock git names."""

    bin: Path
    git_dir: Path
    executables: "dict[str, MockExecutable]"

    @property
    def stubs(self) -> "dict[str, Stub]":
        return {name: tool.stub() for name, tool in self.executables.items()}


#: The `gh` of the stop-gate fixtures: every call answers an empty list.
GH_EMPTY_LIST = (Answer(out="[]\n"),)


def write_mock_git(
    mock_bin: Path, *, status: str = "", branch: str = "main", head: str = "deadbeefdeadbeef",
    symbolic_ref: "str | None" = None, gh: "tuple[Answer, ...] | None" = GH_EMPTY_LIST,
    gh_log: "Path | None" = None,
) -> MockTools:
    """The mock `git` (and `gh`) the stop-gate fixtures put first on PATH, from one answer table.

    Writes the scripts into ``mock_bin`` and returns them with their stubs, so a test hands
    ``tools.stubs`` to ``run_hook`` and keeps ``mock_bin`` on PATH. The git's answers are the
    fixture's own: ``status`` (kept in ``mock_bin/_status`` and read at each call), ``branch``,
    ``head`` and ``symbolic_ref``, which answers `symbolic-ref ... HEAD`, the probe
    `work_unit.resolve` reads (``None`` is ``branch``; empty is a detached HEAD, which fails and
    arms no plan gate). Every other `symbolic-ref` fails and so does `ls-files`; `worktree` and
    anything else answer nothing.

    `rev-parse --absolute-git-dir` names a git directory of the mock's own, ``mock_bin/_git_dir``,
    holding an index, because the hook copies the index to seed a capture: answering `.git` sent
    it to read the index of whichever checkout the test ran in. Any other `rev-parse` answers
    `.git`. ``gh`` is its own table (``None`` writes no `gh`), logging to ``gh_log``. Teach a new
    argv here, once: `tests/test_hook_inproc.py` holds each script and its stub equal."""
    mock_bin.mkdir(parents=True, exist_ok=True)
    status_file = mock_bin / "_status"
    status_file.write_text(status)
    git_dir = mock_bin / "_git_dir"
    git_dir.mkdir(exist_ok=True)
    (git_dir / "index").write_bytes(b"DIRC")
    probe = branch if symbolic_ref is None else symbolic_ref
    git = (
        Answer(("rev-parse", "HEAD"), out=f"{head}\n"),
        Answer(("rev-parse", "--absolute-git-dir"), out=f"{git_dir}\n"),
        Answer(("rev-parse",), out=".git\n"),
        Answer(("status",), out=status_file),
        Answer(("branch", "--show-current"), out=f"{branch}\n"),
        *((Answer(("symbolic-ref",), last="HEAD", out=f"{probe}\n"),) if probe else ()),
        Answer(("symbolic-ref",), code=1),
        Answer(("worktree",)),
        Answer(("ls-files",), code=1),
    )
    executables = {"git": MockExecutable("git", git)}
    if gh is not None:
        executables["gh"] = MockExecutable("gh", gh, log=gh_log)
    for name, tool in executables.items():
        (mock_bin / name).write_text(tool.script())
        (mock_bin / name).chmod(0o755)
    return MockTools(mock_bin, git_dir, executables)


def mock_parity_mismatches(
    tools: MockTools, argvs: "dict[str, list[list[str]]]", *, cwd: Path
) -> dict:
    """``{(name, argv): (stub's answer, script's answer)}`` for each argv, by executable name in
    ``argvs``, where the script, run as a child, and the stub, run here, differ in code, stdout,
    stderr or the line each logs; empty when they agree. An executable ``argvs`` names that
    ``tools`` lacks is a mismatch of its own, so a stale list cannot pass. Starts real children,
    so a test that calls it is uncacheable."""
    mismatched = {(name, ()): "no such mock" for name in argvs if name not in tools.executables}
    for name, tool in tools.executables.items():
        stub = tool.stub()

        def logged() -> str:
            if tool.log is None or not tool.log.exists():
                return ""
            text = tool.log.read_text()
            tool.log.unlink()
            return text

        for args in argvs.get(name, []):
            logged()
            proc = subprocess.run([str(tools.bin / name), *args], capture_output=True, text=True,
                                  timeout=30, cwd=cwd)
            script = (proc.returncode, proc.stdout, proc.stderr, logged())
            stubbed = (*stub([name, *args], None), logged())
            if stubbed != script:
                mismatched[(name, tuple(args))] = (stubbed, script)
    return mismatched


#: The `subprocess.run` keywords a Python child twin models, and the stream values it models for
#: each; a call with any other keyword or value starts a real child instead.
_TWIN_KEYWORDS = frozenset({
    "cwd", "env", "input", "capture_output", "stdin", "stdout", "stderr", "text",
    "universal_newlines", "encoding", "errors", "check", "timeout",
})
_TWIN_STREAMS = (None, subprocess.PIPE, subprocess.DEVNULL)

#: The installed Python's own trees. A module a twin imports from anywhere else (the script's
#: directory, a plugin tree) is forgotten when the twin ends, as a child's imports died with it.
_INSTALLED = tuple(
    os.path.realpath(sysconfig.get_path(name))
    for name in ("stdlib", "platstdlib", "purelib", "platlib")
)


def _python_target(argv: list[str], cwd) -> "tuple[str, str, str, list[str]] | None":
    """``("path", script, resolved, args)`` or ``("code", source, "", args)`` when ``argv``
    starts a Python interpreter on a script file or on ``-c``; ``None`` for anything else (``-m``,
    an option before the script, another program). A relative script path is the child's, so it
    resolves against the call's ``cwd``."""
    if len(argv) < 2:
        return None
    name = os.path.basename(argv[0])
    if argv[0] != sys.executable and not re.fullmatch(r"python(3(\.\d+)?)?", name):
        return None
    if argv[1] == "-c" and len(argv) >= 3:
        return "code", argv[2], "", argv[3:]
    if argv[1].startswith("-"):
        return None
    resolved = os.path.abspath(os.path.join(os.fsdecode(cwd) if cwd else os.getcwd(), argv[1]))
    if not os.path.isfile(resolved):
        return None
    return "path", argv[1], resolved, argv[2:]


def _launch_failure(argv: list[str], kwargs: dict) -> "OSError | None":
    """The error `Popen` raises when ``argv[0]`` cannot be started, or ``None`` when it can (or
    when ``cwd`` cannot be entered, which is the real call's error to raise, not ``argv[0]``'s).

    A recorder whose declared command names a missing or non-executable file exits 2 with a clean
    message, and a test of that needs only the error `Popen` gives, not a child: a path with a
    separator is the caller's ``cwd``'s, a bare name is looked up on the call's ``PATH``, and what
    exists but cannot execute is a ``PermissionError`` ahead of the ``FileNotFoundError`` a name
    found nowhere gets, as `Popen`'s own search orders them."""
    name = argv[0]
    cwd = kwargs.get("cwd")
    if cwd is not None and not os.path.isdir(cwd):
        # `Popen` enters ``cwd`` first, so it is the ``cwd`` that cannot be entered (a
        # `FileNotFoundError` or `NotADirectoryError` of its own); the real call raises it.
        return None
    if os.sep in name:
        candidates = [os.path.join(os.fsdecode(cwd or os.getcwd()), name)]
    else:
        candidates = [os.path.join(d, name) for d in os.get_exec_path(kwargs.get("env"))]
    denied = False
    for candidate in candidates:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return None
        if os.path.exists(candidate):
            denied = True
    code = errno.EACCES if denied else errno.ENOENT
    return (PermissionError if denied else FileNotFoundError)(code, os.strerror(code), name)


@contextmanager
def _exact_environment(env: "dict[str, str] | None"):
    """``env`` as the whole environment, as `subprocess.run(env=...)` gives a child; ``None``
    keeps this process's, which a child inherits. Either way what the script changes in it is
    undone after, as a child's changes died with it."""
    saved = dict(os.environ)
    if env is not None:
        os.environ.clear()
        os.environ.update(env)
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


@contextmanager
def _script_imports(script_dir: str):
    """The script's directory first on `sys.path`, as Python puts it for a child, and every
    first-party module the script imported forgotten afterwards; whatever it did to `sys.path`
    is undone."""
    before = set(sys.modules)
    saved_path = list(sys.path)
    sys.path.insert(0, script_dir)
    try:
        yield
    finally:
        sys.path[:] = saved_path
        for name in set(sys.modules) - before:
            path = getattr(sys.modules[name], "__file__", None)
            if path and not os.path.realpath(path).startswith(_INSTALLED):
                del sys.modules[name]


def _run_python_twin(target: tuple[str, str, list[str]], kwargs: dict) -> int:
    """Run the script in this process as the child would; its streams go to fds 1 and 2."""
    kind, what, resolved, args = target
    if kind == "path":
        argv, script_dir = [what, *args], os.path.dirname(resolved)
    else:
        argv, script_dir = ["-c", *args], ""
    with ExitStack() as stack:
        stack.enter_context(_exact_environment(kwargs.get("env")))
        stack.enter_context(_cwd(kwargs.get("cwd")))
        stack.enter_context(_argv(argv))
        stack.enter_context(_script_imports(script_dir))
        # A child is a new process: the module state the hook holds is fresh for it, and the
        # hook's own comes back after.
        stack.enter_context(_fresh_process_state())
        memo_was_loaded = _MEMO_MODULE in sys.modules
        try:
            if kind == "path":
                runpy.run_path(resolved, run_name="__main__")
            else:
                exec(compile(what, "<string>", "exec"), {"__name__": "__main__"})  # noqa: S102
            return 0
        except SystemExit as exc:
            return _exit_code(exc)
        # A child prints an uncaught exception's traceback and exits 1. An interrupt is not the
        # script's to swallow: it reached the parent too, so it propagates.
        except Exception:  # prawduct:allow prawduct/broad-except -- the interpreter's own top level
            traceback.print_exc()
            return 1
        finally:
            _exit_as_the_child(memo_was_loaded)


#: The plugin module whose exit handler does something a test can see (its save of the tree keys
#: it computed). `lib.evidence` registers one too, which only drops the parse
#: :data:`PROCESS_STATE` already resets.
_MEMO_MODULE = "lib.tree_key_memo"


def _exit_as_the_child(memo_was_loaded: bool) -> None:
    """Run the exit handler a child's exit ran: the tree-key memo's save, on the twin's own memo
    state before :func:`_fresh_process_state` puts this process's back, its NOTE on the twin's
    stderr. A memo module the twin loaded is forgotten after it, so its handler is unregistered
    too, or it would fire at this process's exit against a repository long gone."""
    memo = sys.modules.get(_MEMO_MODULE)
    if memo is None:
        return
    memo.flush_all()
    if not memo_was_loaded:
        atexit.unregister(memo.flush_all)


def _twin_result(args, kwargs: dict, code: int, captured: dict[str, bytes]):
    """What `subprocess.run` returns for the twin: captured streams decoded as it decodes them,
    inherited ones written on to this process's fds, as the child's went."""
    as_text = bool(kwargs.get("text") or kwargs.get("universal_newlines")
                   or kwargs.get("encoding") or kwargs.get("errors"))
    encoding = kwargs.get("encoding") or "utf-8"
    errors = kwargs.get("errors") or "strict"
    capture = kwargs.get("capture_output")
    values = {}
    for stream, fd in (("stdout", 1), ("stderr", 2)):
        target = kwargs.get(stream)
        data = captured[stream]
        if capture or target == subprocess.PIPE:
            values[stream] = (
                io.TextIOWrapper(io.BytesIO(data), encoding=encoding, errors=errors).read()
                if as_text else data
            )
        else:
            values[stream] = None
            if target is None and data:
                os.write(fd, data)
    result = subprocess.CompletedProcess(args, code, values["stdout"], values["stderr"])
    if kwargs.get("check") and code:
        raise subprocess.CalledProcessError(code, args, result.stdout, result.stderr)
    return result


@contextmanager
def _python_children():
    """For the call, a `subprocess.run` that starts a Python script (the plugin's own entry
    points, such as `bin/test-reference-verify`, and a `python3 <script>` test command) runs the
    script in this process instead, as the hook itself runs: argv, cwd and the environment it was
    given, ``input=`` as stdin, its streams captured or inherited, and its exit status. A call off
    the main thread, or one using a keyword or stream the twin does not model, starts a real child.
    What a child gave that this cannot: a timeout, a different interpreter, and modules of its own
    (the script's first-party imports are forgotten afterwards, but a library module already
    loaded here is shared)."""
    real_run = subprocess.run

    def run(args, *posargs, **kwargs):
        argv = [os.fsdecode(a) for a in args] if isinstance(args, (list, tuple)) else None
        target = _python_target(argv, kwargs.get("cwd")) if argv else None
        if target is not None:
            _refuse_what_run_refuses(args, posargs, kwargs)
        modelled = (
            target is not None and not posargs
            and threading.current_thread() is threading.main_thread()
            and set(kwargs) <= _TWIN_KEYWORDS
            and kwargs.get("stdin") in (None, subprocess.DEVNULL)
            and kwargs.get("stdout") in _TWIN_STREAMS
            and kwargs.get("stderr") in (*_TWIN_STREAMS, subprocess.STDOUT)
        )
        if (target is None and argv and os.path.basename(argv[0]) not in _stubbed_names
                and not posargs and set(kwargs) <= _TWIN_KEYWORDS):
            _refuse_what_run_refuses(args, posargs, kwargs)
            failure = _launch_failure(argv, kwargs)
            if failure is not None:
                raise failure
        if not modelled:
            return real_run(args, *posargs, **kwargs)
        stdin = kwargs.get("input")
        if isinstance(stdin, bytes):
            stdin = stdin.decode("utf-8", "surrogateescape")
        merge = kwargs.get("stderr") == subprocess.STDOUT
        with _captured_fds(stdin or "", merge=merge) as captured:
            code = _run_python_twin(target, kwargs)
        return _twin_result(args, kwargs, code, captured)

    subprocess.run = run
    try:
        yield
    finally:
        subprocess.run = real_run


def run_hook(
    *args: str,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
    input: str | None = None,
    stubs: "dict[str, Stub] | None" = None,
) -> subprocess.CompletedProcess:
    """Run `prawduct-hook <args>` in this process; return what `subprocess.run(...,
    capture_output=True, text=True)` of a fresh child would have.

    ``env`` is overlaid on the suite's environment (after :data:`STRIPPED_ENV` and git's
    repository-locating variables are removed) for the call only. ``cwd`` is entered for the
    call; ``None`` keeps the current one, as `subprocess.run` without `cwd` did. ``input`` is
    what the hook reads from stdin, as `subprocess.run(input=...)`; ``None`` is an empty stdin.
    ``stubs`` answers the executables it names in-process (the module docstring says how).
    """
    argv = [str(HOOK), *args]
    with ExitStack() as stack:
        stack.enter_context(_environment(env or {}))
        stack.enter_context(_cwd(cwd))
        stack.enter_context(_argv(argv))
        stack.enter_context(_exited_pid())
        stack.enter_context(_fresh_process_state())
        stack.enter_context(_stubbed_children(stubs or {}))
        stack.enter_context(_python_children())
        captured = stack.enter_context(_captured_fds(input or ""))
        try:
            returncode = _fresh_hook().main()
        except SystemExit as exc:
            returncode = _exit_code(exc)
        finally:
            # A child's exit ran this `atexit` handler; its NOTE belongs to the call's stderr.
            memo = sys.modules.get("lib.tree_key_memo")
            if memo is not None:
                memo.flush_all()
    return subprocess.CompletedProcess(
        argv, returncode, _text(captured["stdout"]), _text(captured["stderr"])
    )


def run_python(
    script: Path | str,
    *args: str,
    input: str | None = None,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run ``python3 <script> <args>`` in this process; return what `subprocess.run([sys.executable,
    script, *args], input=input, cwd=cwd, env=env, capture_output=True, text=True)` of a fresh child
    would have.

    For an entry point that is not the hook and has no `main()` to call: an adapter's hook script,
    which runs as `__main__`, reads stdin and starts the canonical plugin's scripts as Python
    children of its own. It runs through the same twin a hook's Python child does
    (:func:`_python_children`), so its own Python children run in this process too and only the
    vouched git children start. ``env`` is the WHOLE environment, as `subprocess.run(env=...)`
    gives a child (``None`` inherits this process's), unlike :func:`run_hook`'s overlay. The pid is
    handled as :func:`run_hook` handles it, and each Python child's tree-key memo is saved at that
    child's end (:func:`_exit_as_the_child`)."""
    with ExitStack() as stack:
        stack.enter_context(_exited_pid())
        stack.enter_context(_python_children())
        return subprocess.run(
            [sys.executable, str(script), *args], input=input, cwd=cwd, env=env,
            capture_output=True, text=True,
        )


def _fresh_script(script: Path) -> types.ModuleType:
    """A new module executing ``script``. Not named `__main__`, so its own `sys.exit(main())`
    does not run."""
    module = types.ModuleType(f"prawduct_script_inproc_{script.stem}")
    module.__file__ = str(script)
    exec(compile(script.read_text(encoding="utf-8"), str(script), "exec"), module.__dict__)
    return module


def run_script(
    script: Path | str,
    *,
    cwd: Path | str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess:
    """Run a plugin script whose entry is `main()` (the SessionStart hooks, `hooks/banner.py`
    and `hooks/digest.py`) in this process; return what `subprocess.run([python3, script],
    capture_output=True, text=True)` of a fresh child would have.

    What :func:`run_hook` gives the hook, for a fresh copy of the script's module: ``env`` over
    the suite's environment less :data:`STRIPPED_ENV` and git's repository-locating variables,
    ``cwd`` entered (``None`` keeps the current one, even a deleted one), argv, process state as a
    new process has it, an empty stdin and the streams captured at the file descriptors."""
    script = Path(script)
    argv = [str(script)]
    with ExitStack() as stack:
        stack.enter_context(_environment(env or {}))
        stack.enter_context(_cwd(cwd))
        stack.enter_context(_argv(argv))
        stack.enter_context(_fresh_process_state())
        captured = stack.enter_context(_captured_fds(""))
        try:
            returncode = _fresh_script(script).main()
        except SystemExit as exc:
            returncode = _exit_code(exc)
    return subprocess.CompletedProcess(
        argv, returncode, _text(captured["stdout"]), _text(captured["stderr"])
    )
