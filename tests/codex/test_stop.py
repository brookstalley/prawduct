"""Recorded Codex Stop shapes: it runs no session-end gate and says so."""

from __future__ import annotations

import json
import importlib.machinery
import importlib.util
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from codex_fixtures import adapter, codex_is_pinned, plugin, run_adapter, source_copy  # noqa: F401


REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "adapters" / "codex" / "stop.py"
PLUGIN = REPO / "plugin"
REGISTERED = {gate["id"] for gate in
              json.loads((PLUGIN / "hooks" / "gates.json").read_text())["gates"]}
UNCOVERED = (REGISTERED - {"host"}) | {
    "clear-verdict", "clear-reason", "close-pointer"}
pytestmark = pytest.mark.usefixtures("codex_is_pinned")


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=repo, check=True)
    (repo / "code.py").write_text("value = 1\n")
    subprocess.run(["git", "add", "code.py"], cwd=repo, check=True)
    subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                    "commit", "-qm", "Fixture base"], cwd=repo, check=True)
    (repo / ".prawduct").mkdir()
    tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], cwd=repo, text=True).strip()
    (repo / ".prawduct" / ".session-base-tree").write_text(tree)
    (repo / "code.py").write_text("value = 2\n")
    return repo


@pytest.fixture
def script(adapter):
    """The copied adapter's Stop entry point, whose canonical plugin is the copy beside it."""
    return adapter / "stop.py"


@pytest.fixture
def fire(run_adapter, script, plugin):
    """Fire Stop with ``payload`` for ``repo`` through the copied adapter."""
    def run(repo, payload):
        env = os.environ.copy()
        env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(plugin)
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        return run_adapter(
            script, input=json.dumps({"cwd": str(repo), **payload}), cwd=repo, env=env)

    return run


def _assert_uncovered(text):
    for gate in UNCOVERED:
        assert f"{gate}: not covered by the experimental Codex Phase 1 spike" in text
    assert text.count(": not covered by") == len(UNCOVERED)


@pytest.mark.parametrize("payload", [
    {"session_id": "0199", "turn_id": "turn-1", "last_assistant_message": None},
    {"session_id": "0199", "stop_hook_active": True},
])
def test_changed_code_ends_unblocked_and_every_gate_is_named(tmp_path, fire, payload):
    result = fire(_repo(tmp_path), payload)
    assert result.returncode == 0, result.stderr
    assert "BLOCKED" not in result.stderr
    advisory = json.loads(result.stdout)["systemMessage"]
    assert "no session-end gate runs" in advisory
    _assert_uncovered(advisory)


def test_dead_waiver_keys_are_named(tmp_path, fire):
    repo = _repo(tmp_path)
    (repo / ".prawduct" / ".gates-waived").write_text('{"reflexion": "typo", "pr": "old"}')
    result = fire(repo, {})
    assert result.returncode == 0, result.stderr
    advisory = json.loads(result.stdout)["systemMessage"]
    assert "unknown keys (no effect): reflexion" in advisory
    assert "retired keys (no effect): pr" in advisory


@pytest.mark.uncacheable(
    "its subject is stop.py as a real python3 child: the exit status the OS reports and the "
    "stderr pipe a blocked Stop is read from")
def test_missing_canonical_root_blocks_with_stderr(tmp_path, script):
    repo = _repo(tmp_path)
    env = os.environ.copy()
    env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(tmp_path / "missing")
    result = subprocess.run(
        [sys.executable, str(script)], input=json.dumps({"cwd": str(repo)}),
        capture_output=True, text=True, cwd=repo, env=env,
    )
    assert result.returncode == 2
    assert "unavailable" in result.stderr
    assert not result.stdout


def test_unhandled_core_error_blocks_with_exit_two(monkeypatch, capsys):
    hook = PLUGIN / "bin" / "prawduct-hook"
    loader = importlib.machinery.SourceFileLoader("prawduct_codex_error_fixture", str(hook))
    spec = importlib.util.spec_from_loader("prawduct_codex_error_fixture", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setattr(sys, "argv", [str(hook), "stop"])
    monkeypatch.setattr(module, "_dispatch", lambda: (_ for _ in ()).throw(RuntimeError("fixture failure")))
    assert module.main() == 2
    assert "Codex Stop core error: RuntimeError: fixture failure" in capsys.readouterr().err


def test_registration_uses_installed_adapter_root():
    registration = json.loads((SCRIPT.parent / "hooks" / "hooks.json").read_text())
    command = registration["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert command == 'python3 "${PLUGIN_ROOT}/stop.py"'


def test_ungoverned_stop_is_silent(tmp_path, fire):
    repo = tmp_path / "ungoverned"
    repo.mkdir()
    result = fire(repo, {"last_assistant_message": None})
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


@pytest.mark.parametrize("host_source,error", [
    ('raise RuntimeError("broken host import")\n', "RuntimeError"),
    ("def broken(:\n", "SyntaxError"),
])
def test_host_import_failure_still_blocks(tmp_path, run_adapter, script, host_source, error):
    (tmp_path / ".prawduct").mkdir()
    plugin = tmp_path / "broken-plugin"
    for name in ("lib/host.py", "hooks/banner.py", "hooks/digest.py",
                 "bin/prawduct-hook", "methodology/session-digest.md"):
        path = plugin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(host_source if name == "lib/host.py" else "")
    env = os.environ.copy()
    env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(plugin)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = run_adapter(
        script, input=json.dumps({"cwd": str(tmp_path)}), cwd=tmp_path, env=env)
    assert result.returncode == 2, result.stderr
    assert not result.stdout
    assert f"experimental Codex Stop entry error: {error}" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("governed", [False, True])
def test_broken_install_blocks_only_a_repo_that_uses_prawduct(
        tmp_path, run_adapter, script, governed, nested):
    repo = tmp_path / "repo"
    work = repo / "src" if nested else repo
    work.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=repo, check=True)
    if governed:
        (repo / ".prawduct").mkdir()
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(tmp_path / "missing")}
    result = run_adapter(script, input=json.dumps({"cwd": str(work)}), cwd=work, env=env)
    assert result.returncode == (2 if governed else 0), result.stderr
    assert bool(result.stderr) == governed
    assert not result.stdout


def test_nested_directory_reads_the_checkout_root(tmp_path, fire):
    repo = _repo(tmp_path)
    nested = repo / "src"
    nested.mkdir()
    result = fire(nested, {})
    assert result.returncode == 0, result.stderr
    # An ungoverned directory is silent, so the notice is the root's.
    _assert_uncovered(json.loads(result.stdout)["systemMessage"])
    assert "WORKTREE:" not in result.stdout + result.stderr


def _plugin_with_core(tmp_path):
    """A canonical plugin complete enough to load, whose core each test supplies."""
    plugin = tmp_path / "plugin"
    for name in ("hooks/banner.py", "hooks/digest.py", "methodology/session-digest.md"):
        path = plugin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    shutil.copytree(PLUGIN / "lib", plugin / "lib", ignore=shutil.ignore_patterns("__pycache__"))
    (plugin / "bin").mkdir()
    (plugin / "VERSION").write_text("3.14.1-dev\n")
    return plugin


def test_a_missing_python_floor_fails_without_blocking(tmp_path, run_adapter, script):
    """Only the user can install Python, so blocking would loop the agent."""
    repo = _repo(tmp_path)
    plugin = _plugin_with_core(tmp_path)
    (plugin / "bin" / "prawduct-hook").write_text("")
    (plugin / "bin" / "_python_floor.py").write_text(
        "import sys\ndef ensure(entry):\n    sys.exit('needs a newer Python')\n")
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}
    result = run_adapter(script, input=json.dumps({"cwd": str(repo)}), cwd=repo, env=env)
    assert result.returncode == 1
    assert "needs a newer Python" in result.stderr


@pytest.mark.parametrize("governed", [False, True])
def test_failing_core_blocks_only_a_repo_that_uses_prawduct(
        tmp_path, run_adapter, script, governed):
    plugin = _plugin_with_core(tmp_path)
    (plugin / "bin" / "prawduct-hook").write_text("raise SystemExit('core is broken')\n")
    repo = tmp_path / "repo"
    repo.mkdir()
    if governed:
        (repo / ".prawduct").mkdir()
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}
    result = run_adapter(script, input=json.dumps({"cwd": str(repo)}), cwd=repo, env=env)
    assert result.returncode == (2 if governed else 0), result.stderr
    if governed:
        assert "core exited 1: core is broken" in result.stderr
        # This plugin tree has no gate registry, and the block still says so.
        assert "the gate registry could not be read (FileNotFoundError" in result.stderr


def test_core_floor_attributes_an_error_in_the_seam_itself(monkeypatch, capsys):
    hook = PLUGIN / "bin" / "prawduct-hook"
    loader = importlib.machinery.SourceFileLoader("prawduct_codex_seam_fixture", str(hook))
    spec = importlib.util.spec_from_loader("prawduct_codex_seam_fixture", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)

    def broken():
        raise RuntimeError("seam failure")

    monkeypatch.setattr(sys, "argv", [str(hook), "stop"])
    monkeypatch.setattr(module, "_host", broken)
    monkeypatch.setattr(module, "_dispatch", broken)
    assert module.main() == 1
    assert "error: stop: RuntimeError: seam failure" in capsys.readouterr().err


def test_stop_blocks_below_min_and_continues_above_tested_while_experimental(
        tmp_path, run_adapter, adapter, plugin):
    repo = _repo(tmp_path)
    manifest_path = adapter / "compatibility.json"
    original = manifest_path.read_text()
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}
    try:
        # Below min_version -> exit 2 naming both versions on stderr.
        below = json.loads(original)
        below["codex"]["min_version"] = "0.181.0"
        below["codex"]["max_tested_version"] = "0.181.0"
        below["codex"]["max_version_exclusive"] = "0.182.0"
        manifest_path.write_text(json.dumps(below))
        blocked = run_adapter(adapter / "stop.py", input=json.dumps({"cwd": str(repo)}),
                              cwd=repo, env=env)
        assert blocked.returncode == 2
        assert "Prawduct 3.14.1-dev" in blocked.stderr
        assert "0.180.0" in blocked.stderr

        # Above max_tested_version while experimental -> gates keep running (exit 0).
        newer = json.loads(original)
        newer["codex"]["min_version"] = "0.179.0"
        newer["codex"]["max_tested_version"] = "0.179.0"
        manifest_path.write_text(json.dumps(newer))
        warned = run_adapter(adapter / "stop.py", input=json.dumps({"cwd": str(repo)}),
                             cwd=repo, env=env)
        assert warned.returncode == 0, warned.stderr
        _assert_uncovered(json.loads(warned.stdout)["systemMessage"])
    finally:
        manifest_path.write_text(original)
