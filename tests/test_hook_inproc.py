"""The in-process hook runner (`tests/_hook_inproc.py`) gives a test what a fresh `python3
prawduct-hook` child gave it.

Two kinds of check. The inventories are derived from the code, so a memo or an environment
switch added to production fails here until the runner says what to do with it. The behaviour
checks call `run_hook` and observe, from inside the hook's own first step, what the call ran
under: its argv, environment, cwd, pid and library state.
"""

from __future__ import annotations

import ast
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

import pytest

import _hook_inproc
from _hook_inproc import EXITED_PID, HOOK, PLUGIN_ROOT, run_hook

_CACHE_DECORATORS = {"cache", "lru_cache", "functools.cache", "functools.lru_cache"}
_MUTATORS = {
    "append", "add", "update", "setdefault", "pop", "popitem", "clear", "extend", "insert",
    "remove", "discard",
}


def _production_files() -> list[tuple[str, Path]]:
    """`(module name, path)` for every production Python module the hook can load."""
    files = [
        (".".join(path.relative_to(PLUGIN_ROOT).with_suffix("").parts).removesuffix(".__init__"),
         path)
        for path in sorted((PLUGIN_ROOT / "lib").rglob("*.py"))
    ]
    files += [(path.stem, path) for path in sorted((PLUGIN_ROOT / "bin").glob("*.py"))]
    files.append(("prawduct-hook", HOOK))
    return files


def _process_state_in(tree: ast.Module) -> set[str]:
    """Module-level names a function rebinds (`global`) or mutates in place, plus functions a
    per-process cache decorates: what a long-lived process carries from one call to the next."""
    module_names = set()
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) else [])
        module_names.update(t.id for t in targets if isinstance(t, ast.Name))
    found = set()
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in fn.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            if ast.unparse(target) in _CACHE_DECORATORS:
                found.add(fn.name)
        for node in ast.walk(fn):
            if isinstance(node, ast.Global):
                found.update(node.names)
            elif isinstance(node, (ast.Assign, ast.AugAssign, ast.Delete)):
                targets = node.targets if not isinstance(node, ast.AugAssign) else [node.target]
                found.update(
                    t.value.id for t in targets
                    if isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name)
                    and t.value.id in module_names
                )
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in _MUTATORS and isinstance(node.func.value, ast.Name)
                  and node.func.value.id in module_names):
                found.add(node.func.value.id)
    return found


def _production_process_state() -> set[tuple[str, str]]:
    found = set()
    for module_name, path in _production_files():
        for name in _process_state_in(ast.parse(path.read_text(encoding="utf-8"))):
            found.add((module_name, name))
    return found


class TestInventories:
    def test_every_value_production_keeps_across_calls_is_reset_or_declared_constant(self):
        """A memo the runner neither resets nor declares would carry one test's repository
        into the next test's hook. The hook script's own globals are exempt: each call
        executes a fresh copy of it."""
        found = {entry for entry in _production_process_state() if entry[0] != "prawduct-hook"}
        assert ("lib.tree_key_memo", "_MEMOS") in found, "the scan found nothing: it is broken"
        assert ("lib.record_progress", "this_machine") in found, "decorated caches not scanned"
        reset = {(module, attr) for module, attr, _fresh in _hook_inproc.PROCESS_STATE}
        constant = set(_hook_inproc.PROCESS_CONSTANTS)
        assert not reset & constant, reset & constant
        assert found - reset - constant == set(), (
            "module state the in-process runner does not handle: add it to PROCESS_STATE "
            "(reset per call) or PROCESS_CONSTANTS (with why a fresh process computes the same)"
        )
        assert (reset | constant) - found == set(), "entries that no longer name process state"

    def test_the_scan_sees_each_shape_of_process_state(self):
        """The scan's own control: each shape it must catch, and a constant table it must not."""
        source = (
            "import functools\n"
            "TABLE = {'a': 1}\n_MEMO = {}\n_SEEN = set()\n_ONCE = None\n_ROWS = []\n"
            "def lookup(k):\n    return TABLE[k]\n"
            "def remember(k, v):\n    _MEMO[k] = v\n"
            "def note(x):\n    _SEEN.add(x)\n"
            "def once():\n    global _ONCE\n    _ONCE = 1\n"
            "def row(x):\n    _ROWS.append(x)\n"
            "@functools.lru_cache(maxsize=4)\ndef pure(x):\n    return x\n"
        )
        assert _process_state_in(ast.parse(source)) == {"_MEMO", "_SEEN", "_ONCE", "_ROWS", "pure"}

    def test_every_switch_production_reads_from_the_environment_is_classified(self):
        """The helpers this runner replaced gave the hook a scratch environment, so no host or
        CI variable reached it. A new switch production reads must be stripped (the caller's
        session or CI job would otherwise steer the hook) or named as not an environment read."""
        literal = re.compile(r"""["']((?:CLAUDE|PRAWDUCT|TESTAMENT|GITHUB)_[A-Z0-9_]+)["']""")
        names = set()
        for _module, path in _production_files():
            names.update(literal.findall(path.read_text(encoding="utf-8")))
        assert "CLAUDE_CONFIG_DIR" in names, "the scan found nothing: it is broken"
        # Names that must reach the hook, or are no environment read at all. A test seam a
        # fixture sets (a clock, say) belongs here: stripping it would hand the hook the real one.
        passed_through = {
            "PRAWDUCT_VERSION",  # `lib/__init__`'s export table names the constant
            "PRAWDUCT_TEST_ONLY_FROZEN_NOW",  # the suite's one clock (`lib/clock.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_ENTROPY_SEED",  # the suite's id tokens (`lib/entropy.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_PINNED_PLUGIN_BUILD",  # the plugin's build (`lib/evidence.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_PINNED_CODE_IDENTITY",  # the plugin's code identity (`lib/verdict_cache.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_MANAGED_SETTINGS_DIR",  # the machine's managed settings (`lib/plugin_activation.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_PINNED_HOST",  # the hostname (`lib/record_progress.py`), set by conftest
            "PRAWDUCT_TEST_ONLY_PINNED_MACHINE",  # the machine scope (`lib/record_progress.py`), set by conftest
        }
        assert names - _hook_inproc.STRIPPED_ENV - passed_through == set()
        assert _hook_inproc.STRIPPED_ENV - names == set(), "stripped names production never reads"


@pytest.fixture
def seen(monkeypatch, tmp_path):
    """Record what the hook ran under, from its first act: `get_project_dir` asks the host seam
    for the launch-dir hint before any command runs."""
    run_hook("version", cwd=tmp_path)  # loads the host seam into this process
    host = sys.modules["prawduct_host"]
    record: dict = {}
    real_hint = host.project_dir_hint

    def probe():
        from lib import buildplan_refs, critic_marker, record_progress  # noqa: PLC0415

        record.update(
            argv=list(sys.argv), cwd=os.getcwd(), pid=os.getpid(), env=dict(os.environ),
            recorder_pid=record_progress.stamp("probe", "2026-01-01T12:00:00Z")["pid"],
            ref_cache=dict(buildplan_refs._GIT_REF_NAMES_CACHE),
            roster_error=critic_marker.LAST_ROSTER_ERROR,
        )
        if "raise" in record:
            raise record["raise"]
        return real_hint()

    monkeypatch.setattr(host, "project_dir_hint", probe)
    return record


class TestWhatTheCallRunsUnder:
    def test_argv_cwd_and_pid_are_a_childs_and_are_restored(self, seen, tmp_path):
        before = (list(sys.argv), os.getcwd(), os.getpid())
        result = run_hook("resolve-base", cwd=tmp_path)
        assert seen["argv"] == [str(HOOK), "resolve-base"]
        assert Path(seen["cwd"]).resolve() == tmp_path.resolve()
        # The recorder's stamp names a gone process; the process itself keeps its pid.
        assert seen["recorder_pid"] == EXITED_PID
        assert seen["pid"] == os.getpid()
        assert (list(sys.argv), os.getcwd(), os.getpid()) == before
        assert result.args == [str(HOOK), "resolve-base"]

    def test_the_environment_is_overlaid_stripped_and_restored(self, seen, monkeypatch, tmp_path):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "real-config"))
        monkeypatch.setenv("GITHUB_ACTIONS", "true")
        monkeypatch.setenv("GIT_DIR", str(tmp_path / "another" / ".git"))
        monkeypatch.setenv("PRAWDUCT_TEST_SEAM_PROBE", "set by a fixture")
        before = dict(os.environ)
        run_hook("resolve-base", cwd=tmp_path, env={"HOME": str(tmp_path / "home")})
        env = seen["env"]
        assert env["HOME"] == str(tmp_path / "home")
        assert env["PRAWDUCT_TEST_SEAM_PROBE"] == "set by a fixture"
        assert env["GIT_AUTHOR_NAME"] == os.environ["GIT_AUTHOR_NAME"]  # the suite's git env
        for stripped in ("CLAUDE_CONFIG_DIR", "GITHUB_ACTIONS", "GIT_DIR"):
            assert stripped not in env, stripped
        assert dict(os.environ) == before

    def test_an_overlay_may_set_a_stripped_variable(self, seen, tmp_path):
        run_hook("resolve-base", cwd=tmp_path, env={"CLAUDE_PROJECT_DIR": str(tmp_path)})
        assert seen["env"]["CLAUDE_PROJECT_DIR"] == str(tmp_path)

    def test_library_state_starts_fresh_and_the_tests_own_comes_back(self, seen, tmp_path):
        from lib import buildplan_refs, critic_marker  # noqa: PLC0415

        buildplan_refs._GIT_REF_NAMES_CACHE["/elsewhere"] = frozenset({"main"})
        critic_marker.LAST_ROSTER_ERROR = "left by an earlier call"
        before = dict(buildplan_refs._GIT_REF_NAMES_CACHE)  # an earlier test may add its own
        try:
            run_hook("resolve-base", cwd=tmp_path)
            assert seen["ref_cache"] == {}
            assert seen["roster_error"] is None
            assert buildplan_refs._GIT_REF_NAMES_CACHE == before
            assert critic_marker.LAST_ROSTER_ERROR == "left by an earlier call"
        finally:
            buildplan_refs._GIT_REF_NAMES_CACHE.pop("/elsewhere", None)
            critic_marker.LAST_ROSTER_ERROR = None


class TestWhatTheCallReturns:
    @pytest.mark.parametrize(("code", "returncode"), [(None, 0), (0, 0), (3, 3), ("why", 1)])
    def test_a_system_exit_is_read_as_the_interpreter_reads_it(self, seen, tmp_path, code, returncode):
        seen["raise"] = SystemExit(code)
        result = run_hook("resolve-base", cwd=tmp_path)
        assert result.returncode == returncode
        assert ("why" in result.stderr) == (code == "why")

    def test_the_exit_code_is_mains(self, tmp_path):
        assert run_hook("version", cwd=tmp_path).returncode == 0
        unknown = run_hook("no-such-command", cwd=tmp_path)
        assert unknown.returncode == 1
        assert "Usage" in unknown.stderr or "usage" in unknown.stderr, unknown.stderr
        assert unknown.stdout == ""

    def test_output_written_to_the_descriptors_is_captured_in_order(self, monkeypatch, tmp_path):
        """A child the hook starts without capturing writes to fd 1 and 2, not to
        `sys.stdout`; both must land in the call's streams, interleaved as written."""
        def probe_writes():
            print("from print")
            os.write(1, b"from the descriptor\n")
            print("to stderr", file=sys.stderr)
            os.write(2, b"stderr descriptor\n")
            raise SystemExit(0)

        run_hook("version", cwd=tmp_path)  # loads the host seam into this process
        monkeypatch.setattr(sys.modules["prawduct_host"], "project_dir_hint", probe_writes)
        result = run_hook("resolve-base", cwd=tmp_path)
        assert result.stdout == "from print\nfrom the descriptor\n"
        assert result.stderr == "to stderr\nstderr descriptor\n"

    def test_the_exit_handler_runs_inside_the_call(self, monkeypatch, tmp_path):
        from lib import tree_key_memo  # noqa: PLC0415

        calls = []

        def flush_all():
            calls.append(1)
            print("NOTE: flushed", file=sys.stderr)

        monkeypatch.setattr(tree_key_memo, "flush_all", flush_all)
        result = run_hook("version", cwd=tmp_path)
        assert calls == [1]
        assert "NOTE: flushed" in result.stderr

    def test_stderr_escapes_what_it_cannot_encode_as_the_interpreters_does(self):
        """Before `main` reconfigures the streams (the hook module's own load, an exit
        message after it), the call's stderr is the runner's, so it must escape as the
        interpreter's stderr does rather than raise."""
        with _hook_inproc._captured_fds("") as captured:
            print("path-\udcff", file=sys.stderr)
        assert captured["stderr"] == b"path-\\udcff\n"

    def test_the_calls_pid_names_no_process(self):
        """What the recorder's liveness probe asks first. End to end, a recorder stamp a call
        leaves reads `stale (interrupted)` (`test_plugin_runtime.py`'s
        `_assert_only_the_attempts_stub`), as a dead child's did."""
        with pytest.raises(ProcessLookupError):
            os.kill(EXITED_PID, 0)
        os.kill(os.getpid(), 0)  # control: the live process answers


class TestStubbedExecutables:
    """`stubs` answers a stubbed executable's `subprocess.run` as a child's would be read."""

    @staticmethod
    def _stub(argv, stdin):
        return (3 if "fail" in argv else 0), f"out {argv[1:]} {stdin}\n", "err\n"

    def test_a_captured_call_gets_the_answer_as_text_or_bytes(self):
        with _hook_inproc._stubbed_children({"git": self._stub}):
            text = subprocess.run(["git", "a"], capture_output=True, text=True, input="in")
            raw = subprocess.run(["/opt/x/git", "a"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert (text.returncode, text.stdout, text.stderr) == (0, "out ['a'] in\n", "err\n")
        assert (raw.stdout, raw.stderr) == (b"out ['a'] None\n", b"err\n"), "any path to the name"

    def test_bytes_input_reaches_the_stub_and_comes_back_byte_for_byte(self):
        """A child gets ``input=`` bytes as they are, so the stub hands them on losslessly."""
        raw = b"\xff\xfe not utf-8"
        with _hook_inproc._stubbed_children({"git": lambda argv, stdin: (0, stdin, "")}):
            echoed = subprocess.run(["git"], input=raw, capture_output=True)
        assert echoed.stdout == raw

    @pytest.mark.parametrize("kwargs", [
        {"stdout": "FILE"}, {"stderr": "FILE"}, {"stdout": 1}, {"stdin": "FILE"},
    ])
    def test_a_stream_the_stub_cannot_model_is_refused_not_dropped(self, tmp_path, kwargs):
        """A file or descriptor target: a child would write or read there, and the stub cannot,
        so it refuses rather than return a result that looks like a run."""
        with open(tmp_path / "f", "w+") as handle:
            kwargs = {k: (handle if v == "FILE" else v) for k, v in kwargs.items()}
            with _hook_inproc._stubbed_children({"git": self._stub}):
                with pytest.raises(TypeError, match="stubbed executable"):
                    subprocess.run(["git", "a"], **kwargs)
            with _hook_inproc._stubbed_children({"gh": self._stub}):  # control: unstubbed git runs
                assert subprocess.run(
                    ["git", "--version"], cwd=tmp_path, **{**kwargs, "stdin": None}
                ).returncode == 0

    def test_check_raises_on_a_non_zero_answer(self):
        with _hook_inproc._stubbed_children({"git": self._stub}):
            with pytest.raises(subprocess.CalledProcessError) as raised:
                subprocess.run(["git", "fail"], capture_output=True, text=True, check=True)
            unchecked = subprocess.run(["git", "fail"], capture_output=True, text=True)
        assert raised.value.returncode == 3
        assert unchecked.returncode == 3, "control: without check the code is returned"

    def test_stderr_to_stdout_merges_and_an_uncaptured_stream_reaches_the_descriptor(self):
        with _hook_inproc._captured_fds("") as captured:
            with _hook_inproc._stubbed_children({"git": self._stub}):
                merged = subprocess.run(["git", "m"], stdout=subprocess.PIPE,
                                        stderr=subprocess.STDOUT, text=True)
                inherited = subprocess.run(["git", "i"])
                dropped = subprocess.run(["git", "d"], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
        assert (merged.stdout, merged.stderr) == ("out ['m'] None\nerr\n", None)
        assert (inherited.stdout, inherited.stderr, dropped.stdout) == (None, None, None)
        assert captured["stdout"] == b"out ['i'] None\n"
        assert captured["stderr"] == b"err\n"

    def test_an_unstubbed_executable_still_starts_and_the_patch_is_gone_after(self, tmp_path):
        real = subprocess.run
        with _hook_inproc._stubbed_children({"gh": self._stub}):
            started = subprocess.run(["git", "--version"], capture_output=True, text=True,
                                     cwd=tmp_path)
        assert started.returncode == 0 and started.stdout.startswith("git version"), started
        assert subprocess.run is real

    def test_run_hook_answers_the_hooks_own_git_from_the_stub(self, tmp_path):
        """End to end: the hook's `git` reaches the stub, and nothing reaches it without one."""
        asked: list[list[str]] = []

        def git(argv, _stdin):
            asked.append(argv[1:])
            return 0, "stubbed-base\n", ""

        run_hook("resolve-base", cwd=tmp_path, stubs={"git": git})
        assert asked, "the hook's git calls never reached the stub"
        asked.clear()
        run_hook("resolve-base", cwd=tmp_path, stubs={"gh": git})
        assert asked == [], "control: a stub answers only the executable it is named for"


#: A script that reports what it ran under: its pid, argv, cwd, one environment variable and its
#: stdin on stdout, a line on stderr, and the exit status its first argument names.
_PROBE_SCRIPT = """\
import json, os, sys
print(json.dumps({"pid": os.getpid(), "argv": sys.argv[1:], "cwd": os.getcwd(),
                  "var": os.environ.get("TWIN_PROBE"), "stdin": sys.stdin.read(),
                  "main": __name__, "path0": sys.path[0]}))
print("probe-err", file=sys.stderr)
if sys.argv[1:2] == ["raise"]:
    raise ValueError("probe-raised")
sys.exit(int(sys.argv[1]) if sys.argv[1:] and sys.argv[1].isdigit() else 0)
"""


def _probe(tmp_path: Path) -> Path:
    script = tmp_path / "scripts" / "probe.py"
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(_PROBE_SCRIPT)
    return script


def test_a_fixtures_stub_unwinds_under_a_tests_own_patch_of_run():
    """A fixture's stub, then a test's own `monkeypatch` of `subprocess.run` over it: undone in
    order, the real `subprocess.run` is back. Entered as a context manager by the fixture, the
    stub was restored first and the test's patch then put it back for every later test."""
    real = subprocess.run
    mp = pytest.MonkeyPatch()
    try:
        _hook_inproc.stub_children(mp, {"gh": lambda argv, _input: (0, "stubbed\n", "")})
        assert subprocess.run(["gh"], capture_output=True, text=True).stdout == "stubbed\n"
        stubbed = subprocess.run
        mp.setattr(subprocess, "run", lambda *a, **k: stubbed(*a, **k))
    finally:
        mp.undo()
        # Restored whatever the undo left, so a failure here leaks no stub into later tests.
        left, subprocess.run = subprocess.run, real
    assert left is real


def test_no_fixture_enters_the_stub_context_manager():
    """A fixture that enters `_stubbed_children` restores `subprocess.run` before `monkeypatch`
    does, which is the leak `stub_children` exists to prevent; a hook call (`run_hook`) and the
    helper itself are the only users of the context manager."""
    tests = Path(__file__).resolve().parent
    scanned = [p for p in tests.rglob("*.py") if p.name not in ("_hook_inproc.py", Path(__file__).name)]
    assert any(p.name == "test_git_hygiene_apply.py" for p in scanned), "the scan reached the fixtures"
    found = sorted(
        str(p.relative_to(tests)) for p in scanned
        if "_stubbed_children(" in p.read_text(encoding="utf-8")
    )
    assert found == []


class TestPythonChildren:
    """During a hook call, a Python script child runs in this process as a child would."""

    def _run(self, *argv, **kwargs):
        with _hook_inproc._python_children():
            return subprocess.run([sys.executable, *map(str, argv)], **kwargs)

    def test_a_script_runs_here_with_a_childs_argv_cwd_env_stdin_and_status(self, tmp_path):
        script = _probe(tmp_path)
        work = tmp_path / "work"
        work.mkdir()
        before = (list(sys.argv), os.getcwd(), list(sys.path))
        proc = self._run(script, "3", "b", cwd=work, env={"TWIN_PROBE": "given", "PATH": "/bin"},
                         input="in-bytes", capture_output=True, text=True)
        seen = json.loads(proc.stdout)
        assert seen["pid"] == os.getpid(), "the script ran in this process"
        assert (seen["argv"], seen["cwd"], seen["var"], seen["stdin"]) == (
            ["3", "b"], str(work.resolve()), "given", "in-bytes")
        assert (seen["main"], seen["path0"]) == ("__main__", str(script.parent))
        assert (proc.returncode, proc.stderr) == (3, "probe-err\n")
        assert (list(sys.argv), os.getcwd(), list(sys.path)) == before, "all restored"
        assert "TWIN_PROBE" not in os.environ, "the given environment was the call's only"

    def test_a_childs_memo_is_saved_at_its_end_from_its_own_state(self, monkeypatch, tmp_path):
        """A child's exit ran the tree-key memo's save on the memos the child made, its NOTE on
        the child's stderr. The twin runs it at the script's end, before this process's memo
        state comes back."""
        from lib import tree_key_memo  # noqa: PLC0415

        saved = []

        def flush_all():
            saved.append(dict(tree_key_memo._MEMOS))
            print("NOTE: saved", file=sys.stderr)

        monkeypatch.setattr(tree_key_memo, "flush_all", flush_all)
        script = tmp_path / "memo_user.py"
        script.write_text("from lib import tree_key_memo\ntree_key_memo._MEMOS['repo'] = 'child'\n")
        proc = self._run(script, capture_output=True, text=True)
        assert (proc.returncode, saved) == (0, [{"repo": "child"}])
        assert proc.stderr == "NOTE: saved\n"
        assert "repo" not in tree_key_memo._MEMOS, "this process's memo state came back"

    def test_a_memo_module_the_child_loaded_leaves_no_exit_handler(self, monkeypatch, tmp_path):
        """A child that loads the memo module registers its save at exit; the twin forgets the
        module after the script, so it unregisters that handler, or it would fire at this
        process's exit. Control: the module did load fresh, and did register."""
        import atexit  # noqa: PLC0415

        import lib  # noqa: PLC0415
        from lib import tree_key_memo  # noqa: PLC0415, F401 — loaded, so there is one to hide

        monkeypatch.delitem(sys.modules, "lib.tree_key_memo")
        monkeypatch.delattr(lib, "tree_key_memo")
        script = tmp_path / "memo_loader.py"
        script.write_text(
            "import atexit, importlib, sys\n"
            "before = atexit._ncallbacks()\n"
            "importlib.import_module('lib.tree_key_memo')\n"
            "print(atexit._ncallbacks() - before)\n"
        )
        handlers = atexit._ncallbacks()
        proc = self._run(script, capture_output=True, text=True)
        assert (proc.returncode, proc.stdout, proc.stderr) == (0, "1\n", "")
        assert atexit._ncallbacks() == handlers

    def test_c_code_runs_here_too(self):
        proc = self._run("-c", "import os, sys; print(os.getpid(), sys.argv[1:])", "x",
                         capture_output=True, text=True)
        assert proc.stdout == f"{os.getpid()} ['x']\n"

    def test_an_uncaught_exception_is_a_traceback_and_exit_1(self, tmp_path):
        proc = self._run(_probe(tmp_path), "raise", capture_output=True, text=True)
        assert json.loads(proc.stdout)["pid"] == os.getpid(), "precondition: it ran here"
        assert proc.returncode == 1
        assert proc.stderr.splitlines()[-1] == "ValueError: probe-raised"
        assert "Traceback (most recent call last)" in proc.stderr

    def test_streams_merge_drop_or_reach_the_descriptor_and_check_raises(self, tmp_path):
        script = _probe(tmp_path)
        with _hook_inproc._captured_fds("") as captured:
            merged = self._run(script, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            inherited = self._run(script, "0")
            dropped = self._run(script, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            with pytest.raises(subprocess.CalledProcessError) as raised:
                self._run(script, "4", capture_output=True, check=True)
        assert merged.stdout.endswith(b"probe-err\n") and merged.stderr is None
        assert (inherited.stdout, dropped.stdout, raised.value.returncode) == (None, None, 4)
        assert captured["stdout"].count(b'"pid"') == 1, "only the inherited run reached fd 1"
        assert captured["stderr"] == b"probe-err\n"

    def test_its_own_modules_are_forgotten_afterwards(self, tmp_path):
        script = _probe(tmp_path)
        (script.parent / "twin_helper_mod.py").write_text("VALUE = 1\n")
        script.write_text("import twin_helper_mod\n" + _PROBE_SCRIPT)
        proc = self._run(script, capture_output=True)
        assert json.loads(proc.stdout)["pid"] == os.getpid(), "precondition: it ran here"
        assert "twin_helper_mod" not in sys.modules

    def test_a_relative_script_is_the_calls_cwds(self, tmp_path):
        """A child resolves `python3 runner.py` against its own cwd, as the recorder runs a
        declared command from the project directory."""
        script = _probe(tmp_path)
        proc = self._run("probe.py", "0", cwd=script.parent, capture_output=True, text=True)
        seen = json.loads(proc.stdout)
        assert (seen["pid"], seen["path0"]) == (os.getpid(), str(script.parent))

    def test_what_the_script_does_to_the_path_and_environment_is_undone(self, tmp_path):
        script = tmp_path / "meddle.py"
        script.write_text(
            "import os, sys\n"
            "sys.path.pop(0)\n"
            "sys.path.append('/twin-added')\n"
            "os.environ['TWIN_SET'] = '1'\n"
            "os.environ.pop('GIT_AUTHOR_DATE')\n"
            "print(os.getpid())\n"
        )
        path, env = list(sys.path), dict(os.environ)
        proc = self._run(script, capture_output=True, text=True)
        assert (proc.returncode, proc.stdout) == (0, f"{os.getpid()}\n"), proc.stderr
        assert list(sys.path) == path and dict(os.environ) == env

    @pytest.mark.uncacheable(
        "its subject is the fallback to a real python3 child: -m, a file target, a worker thread"
    )
    def test_m_a_worker_thread_and_an_unmodelled_stream_start_a_real_child(self, tmp_path):
        script = _probe(tmp_path)
        code = "import os; print(os.getpid())"
        real = self._run("-m", "this", capture_output=True, text=True)
        assert real.stdout.startswith("The Zen of Python"), "control: -m still runs"
        with open(tmp_path / "out", "w+") as handle:
            self._run("-c", code, stdout=handle)
            handle.seek(0)
            assert int(handle.read()) != os.getpid(), "a file target starts a real child"
        pids = []
        worker = threading.Thread(target=lambda: pids.append(
            self._run(script, capture_output=True, text=True).stdout))
        worker.start()
        worker.join()
        assert json.loads(pids[0])["pid"] != os.getpid(), "off the main thread, a real child"


def test_run_hook_runs_the_recorders_test_command_in_this_process(tmp_path):
    """End to end: `test-evidence record` runs the declared `python3 runner.py` command, and
    under `run_hook` that runner is this process, not a child."""
    repo = tmp_path / "repo"
    (repo / ".prawduct").mkdir(parents=True)
    pid_file = tmp_path / "runner-pid"
    (repo / "runner.py").write_text(
        "import os, sys\n"
        f"open({str(pid_file)!r}, 'w').write(str(os.getpid()))\n"
        "open(sys.argv[1], 'w').write('<testsuites><testsuite name=\"t\" tests=\"1\" "
        "failures=\"0\" errors=\"0\" skipped=\"0\"><testcase name=\"a\"/></testsuite>"
        "</testsuites>')\n"
    )
    (repo / ".prawduct" / "project-state.yaml").write_text(
        f"test_command: {sys.executable} runner.py {{junit_xml}}\n"
    )
    for cmd in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-q", "-m", "c1")):
        subprocess.run(["git", *cmd], cwd=repo, capture_output=True, check=True)
    home = tmp_path / "home"
    home.mkdir()
    proc = run_hook("test-evidence", "record", cwd=repo,
                    env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(repo)})
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert pid_file.read_text() == str(os.getpid()), "the declared command ran in this process"


@pytest.mark.uncacheable(
    "its subject is the process boundary: a real python3 child of a script, compared with the "
    "in-process twin"
)
@pytest.mark.parametrize("args", [("0",), ("5", "x"), ("raise",)], ids=["ok", "status", "raises"])
def test_a_real_python_child_and_the_twin_answer_alike(tmp_path, args):
    script = _probe(tmp_path)
    kwargs = {"cwd": tmp_path, "input": "fed", "capture_output": True, "text": True,
              "env": {"TWIN_PROBE": "v", "PATH": os.environ["PATH"]}}
    child = subprocess.run([sys.executable, str(script), *args], **kwargs)
    with _hook_inproc._python_children():
        twin = subprocess.run([sys.executable, str(script), *args], **kwargs)

    def comparable(proc):
        seen = json.loads(proc.stdout.splitlines()[0])
        del seen["pid"]
        # A traceback names the frames that ran it, which differ by design; its last line does not.
        return proc.returncode, seen, proc.stderr.splitlines()[0], proc.stderr.splitlines()[-1]

    assert comparable(twin) == comparable(child)
    assert json.loads(child.stdout.splitlines()[0])["pid"] != os.getpid(), "precondition: a child"


@pytest.mark.uncacheable(
    "its subject is the process boundary: a real python3 child of the entry point, compared "
    "with the in-process call"
)
class TestAChildAgrees:
    @pytest.mark.parametrize(("args", "pin"), [
        (("version",), None), (("no-such-command",), None), (("resolve-base",), None),
        # A path that is not UTF-8 reaches stderr as a surrogate, which both escape.
        (("contribute",), "not-utf8-\udcff"),
    ], ids=["version", "unknown", "resolve-base", "surrogate-on-stderr"])
    def test_a_real_child_and_the_in_process_call_answer_alike(self, tmp_path, args, pin):
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        (repo / "f").write_text("x\n")
        subprocess.run(["git", "add", "-A"], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "c"], cwd=repo, check=True)
        env = {"HOME": str(tmp_path / "home"), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
               "PYTHONDONTWRITEBYTECODE": "1"}
        if pin is not None:
            env["CLAUDE_PROJECT_DIR"] = str(tmp_path / pin)
        child = subprocess.run(
            [sys.executable, str(HOOK), *args], cwd=repo, capture_output=True, text=True,
            env={**{k: v for k, v in os.environ.items()
                    if k not in _hook_inproc.STRIPPED_ENV}, **env},
            timeout=90,
        )
        inproc = run_hook(*args, cwd=repo, env=env)
        assert (inproc.returncode, inproc.stdout, inproc.stderr) == (
            child.returncode, child.stdout, child.stderr
        )
        if pin is not None:
            assert "not-utf8-\\udcff" in child.stderr, "precondition: the surrogate reached stderr"


# --- no hook child is started with a hand-built environment ---------------------------------
#
# `conftest.TEST_ENV` (git's isolation, the test identity and the suite's one clock) reaches a
# child through the environment it is given: the process's own (`os.environ`, or `run_hook`'s
# overlay on it) or `conftest.scrubbed_env`. A child of the hook given an environment written out
# key by key gets none of it, so the git it runs reads the machine's global config and the hook
# stamps the wall clock beside commits dated on the suite's. The shape is found by what it is,
# whatever the helper is called: a subprocess call whose argv names the hook and whose `env` is
# a dict built only from literal keys, directly or through a name assigned in the same function.

_SUBPROCESS_CALLS = {"run", "Popen", "check_output", "check_call", "call"}
_NAMES_THE_HOOK = re.compile(r"HOOK|prawduct-hook")


def _built_from_scratch(node: ast.AST) -> bool:
    """A dict display with no `**` spread, or `dict(...)` with keywords only."""
    if isinstance(node, ast.Dict):
        return all(key is not None for key in node.keys)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "dict":
        return not node.args and all(kw.arg is not None for kw in node.keywords)
    return False


def _hand_built_hook_children(source: str, filename: str) -> list[str]:
    found = []
    tree = ast.parse(source, filename)
    for scope in ast.walk(tree):
        if not isinstance(scope, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        assigned = {
            node.targets[0].id: node.value
            for node in ast.walk(scope)
            if isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name)
        }
        for call in ast.walk(scope):
            if not isinstance(call, ast.Call) or not call.args:
                continue
            func = call.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            argv = call.args[0]
            if isinstance(argv, ast.Name):
                argv = assigned.get(argv.id, argv)
            if name not in _SUBPROCESS_CALLS or not _NAMES_THE_HOOK.search(ast.unparse(argv)):
                continue
            env = next((kw.value for kw in call.keywords if kw.arg == "env"), None)
            if isinstance(env, ast.Name):
                env = assigned.get(env.id)
            if env is not None and _built_from_scratch(env):
                found.append(f"{filename}:{call.lineno}")
    return sorted(set(found))


_A_HAND_BUILT_HOOK_CHILD = '''
import subprocess, sys
def _cli(root):
    return subprocess.run([sys.executable, str(_HOOK), "install-tripwire"],
                          env={"PATH": "/usr/bin:/bin", "CLAUDE_PROJECT_DIR": str(root)})
def _named(root):
    env = dict(PATH="/usr/bin:/bin")
    return subprocess.Popen([sys.executable, str(HOOK_PATH), "stop"], env=env)
def _argv_by_name(root):
    cmd = [sys.executable, str(REPO_ROOT / "bin" / "prawduct-hook"), "x"]
    return subprocess.run(cmd, env={"PATH": "/usr/bin:/bin"})
'''

_HOOK_CHILDREN_THAT_INHERIT = '''
import os, subprocess, sys
def _ok(root, home):
    subprocess.run([sys.executable, str(HOOK), "x"], env=scrubbed_env(home, A="1"))
    subprocess.run([sys.executable, str(HOOK), "x"], env={**os.environ, "A": "1"})
    subprocess.run([sys.executable, str(HOOK), "x"], env={**_git_env(root), "A": "1"})
    subprocess.run(["git", "status"], env={"PATH": "/usr/bin"})  # not the hook
'''


class TestNoHookChildIsStartedWithAHandBuiltEnvironment:
    def test_the_scan_flags_the_shape_and_passes_what_inherits(self):
        assert _hand_built_hook_children(_A_HAND_BUILT_HOOK_CHILD, "fixture.py") == [
            "fixture.py:11", "fixture.py:4", "fixture.py:8",
        ]
        assert _hand_built_hook_children(_HOOK_CHILDREN_THAT_INHERIT, "fixture.py") == []

    def test_no_test_starts_one(self):
        tests_dir = Path(__file__).resolve().parent
        found: list[str] = []
        scanned: set[str] = set()
        with_hook_children: set[str] = set()
        for path in sorted(tests_dir.rglob("*.py")):
            source = path.read_text(encoding="utf-8")
            rel = str(path.relative_to(tests_dir))
            scanned.add(rel)
            found += _hand_built_hook_children(source, rel)
            if re.search(r"str\(_?HOOK(?:_PATH)?\)", source):
                with_hook_children.add(rel)
        # The scan reached the suite: its files, not a count of hook children, which falls each
        # time a test moves its hook call in-process (what this file asks for). The children kept
        # on purpose, the host-seam goldens and the unknown host's child, must still be seen.
        assert len(scanned) > 250 and {"conftest.py", "test_hook_inproc.py"} <= scanned
        assert {"test_host_seam_golden.py", "test_host_seam.py"} <= with_hook_children, (
            "the scan must reach the hook children the suite keeps on purpose"
        )
        assert found == [], (
            "build the child's environment with conftest.scrubbed_env, or call run_hook:\n  "
            + "\n  ".join(found)
        )


# --- the stand-ins refuse the call forms `subprocess.run` refuses (#1320) ---------------------

#: Call forms the real `subprocess.run` rejects, each with what it raises. A stand-in that
#: answers one in-process would let a production call that fails for real pass in a test.
_FORMS_RUN_REFUSES = [
    pytest.param({"input": "x", "text": True, "stdin": subprocess.DEVNULL}, ValueError,
                 id="input-beside-stdin"),
    pytest.param({"capture_output": True, "stdout": subprocess.PIPE}, ValueError,
                 id="capture-output-beside-stdout"),
    pytest.param({"capture_output": True, "stderr": subprocess.STDOUT}, ValueError,
                 id="capture-output-beside-stderr"),
    pytest.param({"no_such_keyword": 1}, TypeError, id="unknown-keyword"),
    pytest.param({"input": "text for a binary pipe"}, TypeError, id="text-input-binary-pipe"),
    pytest.param({"input": b"bytes for a text pipe", "text": True}, TypeError,
                 id="bytes-input-text-pipe"),
    # With more than one pipe, or a timeout, `communicate` takes another path and raises another
    # error: a text pipe encodes its input first, a binary pipe sends it through a memoryview.
    pytest.param({"input": b"x", "text": True, "capture_output": True}, AttributeError,
                 id="bytes-input-text-pipe-captured"),
    pytest.param({"input": b"", "text": True, "capture_output": True}, AttributeError,
                 id="empty-bytes-input-text-pipe-captured"),
    pytest.param({"input": b"x", "text": True, "timeout": 30}, AttributeError,
                 id="bytes-input-text-pipe-with-a-timeout"),
    pytest.param({"input": "x", "capture_output": True}, TypeError,
                 id="text-input-binary-pipe-captured"),
]

#: Call forms the real `subprocess.run` accepts that a stricter stand-in refused: an empty input
#: is never written to a pipe that serves only stdin, whatever its type, and `str` is the input
#: of a binary pipe only when it is empty.
_FORMS_RUN_ACCEPTS = [
    pytest.param({"input": ""}, id="empty-text-input-binary-pipe"),
    pytest.param({"input": "", "capture_output": True}, id="empty-text-input-captured"),
    pytest.param({"input": b"", "text": True}, id="empty-bytes-input-text-pipe"),
    pytest.param({"input": b"x", "capture_output": True}, id="bytes-input-captured"),
    pytest.param({"input": "x", "text": True, "capture_output": True}, id="text-input-captured"),
]


class TestTheStandInsRefuseWhatRunRefuses:
    @pytest.mark.parametrize("kwargs, raises", _FORMS_RUN_REFUSES)
    def test_a_stubbed_executable_raises_and_never_answers(self, kwargs, raises):
        asked = []

        def stub(argv, stdin):
            asked.append(argv)
            return 0, "", ""

        with _hook_inproc._stubbed_children({"git": stub}):
            with pytest.raises(raises):
                subprocess.run(["git", "status"], **kwargs)
        assert asked == [], "the stub was asked a question the real function would have refused"

    @pytest.mark.parametrize("kwargs, raises", _FORMS_RUN_REFUSES)
    def test_a_python_child_twin_raises_and_never_runs(self, tmp_path, kwargs, raises):
        marker = tmp_path / "ran"
        code = f"open({str(marker)!r}, 'w').close()"
        with _hook_inproc._python_children():
            with pytest.raises(raises):
                subprocess.run([sys.executable, "-c", code], **kwargs)
        assert not marker.exists(), "the script ran for a call the real function refuses"

    @pytest.mark.parametrize("kwargs", _FORMS_RUN_ACCEPTS)
    def test_a_stubbed_executable_answers_a_form_the_real_function_accepts(self, kwargs):
        with _hook_inproc._stubbed_children({"git": lambda argv, stdin: (0, "ok\n", "")}):
            answer = subprocess.run(["git", "status"], **kwargs)
        assert answer.returncode == 0

    @pytest.mark.parametrize("kwargs", _FORMS_RUN_ACCEPTS)
    def test_a_python_child_twin_runs_a_form_the_real_function_accepts(self, tmp_path, kwargs):
        marker = tmp_path / "ran"
        code = f"open({str(marker)!r}, 'w').close()"
        with _hook_inproc._python_children():
            subprocess.run([sys.executable, "-c", code], **kwargs)
        assert marker.exists()

    def test_a_positional_beyond_popens_is_refused_too(self):
        with _hook_inproc._stubbed_children({"git": lambda argv, stdin: (0, "", "")}):
            with pytest.raises(TypeError):
                subprocess.run(["git"], *range(40))

    @pytest.mark.uncacheable(
        "its subject is the real `subprocess.run`, which these forms are checked against"
    )
    @pytest.mark.parametrize("kwargs, raises", _FORMS_RUN_REFUSES)
    def test_the_real_function_refuses_each_form(self, kwargs, raises):
        with pytest.raises(raises):
            subprocess.run([sys.executable, "-c", "pass"], **kwargs)


    @pytest.mark.uncacheable(
        "its subject is the real `subprocess.run`, which the stand-in's model is checked against"
    )
    @pytest.mark.parametrize("kwargs", _FORMS_RUN_ACCEPTS)
    def test_the_real_function_accepts_each_accepted_form(self, kwargs):
        subprocess.run([sys.executable, "-c", "pass"], **kwargs)

    @pytest.mark.uncacheable(
        "its subject is the real `subprocess.run`, which the stand-in's model is checked against"
    )
    def test_the_input_model_agrees_with_the_real_function_over_every_combination(self):
        """The model of which `input=` the real function takes is a function of stream, mode,
        input and timeout; each combination is run for real, and what it raised is what the
        stand-in says it raises."""
        streams = [{}, {"stdout": subprocess.PIPE}, {"capture_output": True},
                   {"stdout": subprocess.DEVNULL}, {"stdout": subprocess.PIPE, "stderr": subprocess.STDOUT}]
        modes = [{}, {"text": True}, {"encoding": "utf-8"}]
        inputs = ["", "x", b"", b"x"]
        # What is checked is the parent's handling of `input=`, so the child is the cheapest one
        # that exits at once: 120 interpreter starts were most of this test's time.
        child = [shutil.which("true")] if shutil.which("true") else [sys.executable, "-c", "pass"]
        ran = 0
        for stream, mode, given, timeout in itertools.product(streams, modes, inputs, (None, 30)):
            kwargs = {**stream, **mode, "input": given, "timeout": timeout}
            try:
                subprocess.run(child, **kwargs)
                raised = None
            except (TypeError, AttributeError) as error:
                raised = type(error)
            modelled = _hook_inproc._input_type_error(kwargs)
            assert (None if modelled is None else type(modelled)) is raised, kwargs
            ran += 1
        assert ran == 120, "the combinations the model was checked over"


class TestTheProcessTableStandIn:
    def test_it_answers_the_one_question_record_progress_asks(self):
        ask = _hook_inproc.process_table({7: ("Ss", "01:02:03")})
        assert ask(["ps", "-o", "stat=,etime=", "-p", "7"], None) == (0, "Ss      01:02:03\n", "")
        assert ask(["ps", "-o", "stat=,etime=", "-p", "8"], None) == (1, "", "")

    def test_a_ps_by_any_path_is_answered_as_stub_children_routes_it(self):
        ask = _hook_inproc.process_table({7: ("Ss", "01:02:03")})
        argv = ["/bin/ps", "-o", "stat=,etime=", "-p", "7"]
        assert ask(argv, None) == (0, "Ss      01:02:03\n", "")
        with _hook_inproc._stubbed_children({"ps": ask}):
            routed = subprocess.run(argv, capture_output=True, text=True)
        assert routed.stdout == "Ss      01:02:03\n"
        with pytest.raises(AssertionError, match="answers"):  # control: the rest is still checked
            ask(["/bin/ps", "-p", "7"], None)
        with pytest.raises(AssertionError, match="answers"):
            ask(["/bin/notps", "-o", "stat=,etime=", "-p", "7"], None)

    @pytest.mark.parametrize("argv", [
        ["ps"], ["ps", "-p", "7"], ["ps", "-o", "stat=", "-p", "7"],
        ["ps", "-o", "stat=,etime=", "-p", "7", "-x"],
    ])
    def test_it_refuses_any_other_question(self, argv):
        with pytest.raises(AssertionError, match="answers"):
            _hook_inproc.process_table({7: ("S", "01:00")})(argv, None)

    @pytest.mark.uncacheable(
        "its subject is the real `ps`, which the stand-in's rows are checked against"
    )
    def test_its_rows_read_as_a_real_ps_rows_do(self):
        from lib import record_progress  # noqa: PLC0415

        ask = _hook_inproc.process_table({os.getpid(): ("S", "01:00")})
        argv = ["ps", "-o", "stat=,etime=", "-p", str(os.getpid())]
        real = subprocess.run(argv, capture_output=True, text=True)
        fake = ask(argv, None)
        assert real.returncode == fake[0] == 0
        assert len(real.stdout.split()) == len(fake[1].split()) == 2
        for line in (real.stdout, fake[1]):
            assert record_progress._etime_seconds(line.split()[-1]) is not None, line
        gone = ["ps", "-o", "stat=,etime=", "-p", str(EXITED_PID)]
        real_gone = subprocess.run(gone, capture_output=True, text=True)
        assert (real_gone.returncode, real_gone.stdout) == ask(gone, None)[:2] == (1, "")


class TestAChildThatCannotLaunchFailsAsPopenDoes:
    """A declared command naming a missing or non-executable file is a launch failure in the
    recorder's own handling; the twin raises what `Popen` raises rather than start anything."""

    @pytest.fixture(autouse=True)
    def _no_real_child(self, monkeypatch, request):
        """The refusal is the twin's own: a call that reached the real `subprocess.run` would
        have raised the same error from a real `Popen`, and cached nothing."""
        if request.node.get_closest_marker("uncacheable"):
            return

        def reached(*args, **kwargs):
            raise AssertionError(f"reached the real subprocess.run: {args}")

        monkeypatch.setattr(subprocess, "run", reached)

    @staticmethod
    def _script(tmp_path, mode):
        script = tmp_path / "tool.sh"
        script.write_text("#!/bin/sh\necho hi\n")
        script.chmod(mode)
        return script

    def test_a_name_found_nowhere_is_file_not_found(self, tmp_path):
        with _hook_inproc._python_children():
            with pytest.raises(FileNotFoundError) as raised:
                subprocess.run(["no-such-binary-xyz", "--flag"], cwd=tmp_path)
        assert raised.value.errno == 2 and raised.value.filename == "no-such-binary-xyz"

    def test_a_path_is_the_calls_cwds_and_a_file_without_x_is_permission_denied(self, tmp_path):
        self._script(tmp_path, 0o644)
        with _hook_inproc._python_children():
            with pytest.raises(PermissionError) as denied:
                subprocess.run(["./tool.sh"], cwd=tmp_path)
            with pytest.raises(FileNotFoundError):
                subprocess.run(["./missing.sh"], cwd=tmp_path)
        assert denied.value.errno == 13

    def test_a_bare_name_is_looked_up_on_the_calls_path(self, tmp_path):
        self._script(tmp_path, 0o755)
        with _hook_inproc._python_children():
            with pytest.raises(FileNotFoundError):
                subprocess.run(["tool.sh"], cwd=tmp_path, env={"PATH": str(tmp_path / "elsewhere")})
        # Control: found and executable on that PATH, nothing refuses it as a launch failure.
        assert _hook_inproc._launch_failure(["tool.sh"], {"env": {"PATH": f"{tmp_path}:/bin"}}) is None

    def test_a_cwd_that_does_not_exist_is_the_real_calls_error_not_the_commands(self, tmp_path):
        """`Popen` enters ``cwd`` first, so a missing one is what fails, whatever the command is:
        the twin lets the call through to raise it rather than blame `argv[0]`."""
        missing = tmp_path / "no-such-directory"
        assert _hook_inproc._launch_failure(["no-such-binary-xyz"], {"cwd": missing}) is None
        assert _hook_inproc._launch_failure(["./tool.sh"], {"cwd": str(missing)}) is None
        assert _hook_inproc._launch_failure(["no-such-binary-xyz"], {"cwd": tmp_path}) is not None
        with _hook_inproc._python_children():
            with pytest.raises(AssertionError, match="reached the real subprocess.run"):
                subprocess.run(["no-such-binary-xyz"], cwd=missing)

    def test_a_stubbed_executable_needs_no_file(self):
        with _hook_inproc._stubbed_children({"no-such-binary-xyz": lambda argv, stdin: (0, "ok", "")}):
            with _hook_inproc._python_children():
                answer = subprocess.run(["no-such-binary-xyz"], capture_output=True, text=True)
        assert answer.stdout == "ok"

    def test_a_stub_under_a_tests_own_wrapper_of_run_still_needs_no_file(self, tmp_path, monkeypatch):
        """A spy that wraps `subprocess.run` (recording calls, passing them on) carries none of
        the stub's attributes; a name no PATH holds is still the stub's, not a launch failure."""
        name, seen = "no-such-binary-xyz", []
        stub = lambda argv, stdin: (0, "ok", "")  # noqa: E731
        env = {"PATH": str(tmp_path)}
        with _hook_inproc._stubbed_children({name: stub}):
            answering = subprocess.run

            def spy(*args, **kwargs):
                seen.append(args[0])
                return answering(*args, **kwargs)

            monkeypatch.setattr(subprocess, "run", spy)
            with _hook_inproc._python_children():
                answer = subprocess.run([name], capture_output=True, text=True, env=env)
                with pytest.raises(FileNotFoundError):  # control: the twin still checks the others
                    subprocess.run(["no-such-other-xyz"], env=env)
        assert answer.stdout == "ok" and seen == [[name]]

    def test_a_fixtures_stub_under_a_wrapper_needs_no_file_either(self, tmp_path, monkeypatch):
        name = "no-such-binary-xyz"
        _hook_inproc.stub_children(monkeypatch, {name: lambda argv, stdin: (0, "ok", "")})
        answering = subprocess.run
        monkeypatch.setattr(subprocess, "run", lambda *a, **k: answering(*a, **k))
        with _hook_inproc._python_children():
            answer = subprocess.run([name], capture_output=True, text=True, env={"PATH": str(tmp_path)})
        assert answer.stdout == "ok"

    def test_the_stubbed_names_are_restored_after_each_form_of_stub(self):
        assert _hook_inproc._stubbed_names == frozenset()
        with _hook_inproc._stubbed_children({"a": lambda argv, stdin: (0, "", "")}):
            assert _hook_inproc._stubbed_names == {"a"}
        assert _hook_inproc._stubbed_names == frozenset()
        mp = pytest.MonkeyPatch()
        try:
            _hook_inproc.stub_children(mp, {"b": lambda argv, stdin: (0, "", "")})
            assert _hook_inproc._stubbed_names == {"b"}
        finally:
            mp.undo()
        assert _hook_inproc._stubbed_names == frozenset()

    @pytest.mark.uncacheable(
        "its subject is the real `Popen`, whose launch failures these are checked against"
    )
    def test_the_real_popen_fails_the_same_way(self, tmp_path):
        script = self._script(tmp_path, 0o644)
        with pytest.raises(FileNotFoundError) as missing:
            subprocess.run(["no-such-binary-xyz"], cwd=tmp_path)
        with pytest.raises(PermissionError) as denied:
            subprocess.run([str(script)])
        assert (missing.value.errno, denied.value.errno) == (2, 13)

    @pytest.mark.uncacheable(
        "its subject is the real `Popen`, which names the cwd when the cwd cannot be entered"
    )
    def test_the_real_popen_names_the_cwd_not_the_command(self, tmp_path):
        gone = tmp_path / "no-such-directory"
        with pytest.raises(FileNotFoundError) as raised:
            subprocess.run(["no-such-binary-xyz"], cwd=gone)
        assert os.fspath(raised.value.filename) == str(gone)


# --- the mock git the stop-gate fixtures put on PATH: one table, two renderings ----------------

#: Every argv any member's parity test once tried, so the table is held equal over all of them.
_MOCK_GIT_ARGVS = [
    ["rev-parse", "HEAD"], ["rev-parse", "--show-toplevel"], ["rev-parse", "--git-common-dir"],
    ["rev-parse", "--absolute-git-dir"], ["status", "--porcelain"], ["branch", "--show-current"],
    ["branch", "-a"], ["symbolic-ref", "--short", "HEAD"], ["symbolic-ref", "-q", "HEAD"],
    ["symbolic-ref", "HEAD", "x"], ["symbolic-ref", "refs/remotes/origin/HEAD"],
    ["worktree", "list"], ["ls-files"], ["log", "-1"], ["-C", "somewhere", "status"], [],
]
_MOCK_GH_ARGVS = [["pr", "list"], ["pr", "list", "--state", "open"], ["pr", "view"], []]


class TestTheMockGit:
    @pytest.mark.uncacheable("its subject is the shell scripts' answers, which run as children")
    @pytest.mark.parametrize("build", [
        pytest.param(lambda tmp: {}, id="defaults"),
        pytest.param(lambda tmp: {
            "status": " M src/app.py\n?? new.txt\n", "branch": "feature/x",
            "symbolic_ref": "fix/mine", "head": "deadbeef" * 5}, id="the-fixtures-own-answers"),
        pytest.param(lambda tmp: {"symbolic_ref": ""}, id="detached-head"),
        pytest.param(lambda tmp: {"status": "\n", "gh": None}, id="no-gh"),
        pytest.param(lambda tmp: {
            "gh": (_hook_inproc.Answer(("pr", "list"), out='[{"number": 42}]\n'),),
            "gh_log": tmp / "gh.log"}, id="a-gh-that-logs"),
    ])
    def test_the_scripts_and_the_stubs_answer_every_argv_alike(self, tmp_path, build):
        tools = _hook_inproc.write_mock_git(tmp_path / "bin", **build(tmp_path))
        argvs = {"git": _MOCK_GIT_ARGVS, "gh": _MOCK_GH_ARGVS}
        assert set(tools.executables) <= set(argvs), "a mock this test holds no argvs for"
        assert _hook_inproc.mock_parity_mismatches(
            tools, {name: argvs[name] for name in tools.executables}, cwd=tmp_path) == {}

    @pytest.mark.uncacheable("its subject is the shell scripts' answers, which run as children")
    def test_the_parity_check_sees_a_script_and_a_stub_that_differ(self, tmp_path):
        """Control: the check returns something when the two renderings disagree."""
        tools = _hook_inproc.write_mock_git(tmp_path / "bin", gh=None)
        script = tools.bin / "git"
        script.write_text(script.read_text().replace(
            "exit 0\n", "if [[ \"$1\" == 'fetch' ]]; then exit 7; fi\nexit 0\n"))
        found = _hook_inproc.mock_parity_mismatches(
            tools, {"git": [["fetch"], ["status"]]}, cwd=tmp_path)
        assert list(found) == [("git", ("fetch",))]
        assert found[("git", ("fetch",))][1][0] == 7

    def test_the_git_dir_is_the_mocks_own_and_holds_an_index(self, tmp_path):
        """What the hook copies to seed a capture is the mock's, not the checkout the test ran in."""
        tools = _hook_inproc.write_mock_git(tmp_path / "bin")
        asked = tools.stubs["git"](["git", "rev-parse", "--absolute-git-dir"], None)
        assert asked == (0, f"{tools.git_dir}\n", "")
        assert tools.git_dir.is_relative_to(tmp_path) and (tools.git_dir / "index").is_file()
        assert tools.stubs["git"](["git", "rev-parse", "--show-toplevel"], None) == (0, ".git\n", "")

    def test_the_status_is_read_at_each_call_and_a_detached_head_fails_its_probe(self, tmp_path):
        tools = _hook_inproc.write_mock_git(tmp_path / "bin", status=" M a.py\n", symbolic_ref="")
        git = tools.stubs["git"]
        assert git(["git", "status", "--porcelain"], None)[1] == " M a.py\n"
        (tools.bin / "_status").write_text("")
        assert git(["git", "status", "--porcelain"], None)[1] == ""
        assert git(["git", "symbolic-ref", "--short", "HEAD"], None)[0] == 1

    def test_no_test_file_builds_a_mock_git_of_its_own(self):
        """Each hand-built copy had to be taught every argv the hook began to ask, and one that
        was not answered `.git` and read the developer's checkout. They are built there."""
        shape = re.compile(r'echo "\.git"|"\.git\\n"')
        assert shape.search('echo ".git"') and shape.search('return 0, ".git\\n", ""'), "control"
        tests = Path(__file__).resolve().parent
        assert shape.search((tests / "_hook_inproc.py").read_text(encoding="utf-8")), "the owner"
        scanned = [p for p in tests.rglob("*.py") if p.name not in ("_hook_inproc.py", Path(__file__).name)]
        assert any(p.name == "test_plugin_runtime.py" for p in scanned), "the scan reached the fixtures"
        found = sorted(str(p.relative_to(tests)) for p in scanned
                       if shape.search(p.read_text(encoding="utf-8")))
        assert found == []
