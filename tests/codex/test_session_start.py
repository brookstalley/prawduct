"""Recorded Codex SessionStart shapes and the experimental boundary contract."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from codex_fixtures import adapter, codex_is_pinned, plugin, run_adapter, source_copy  # noqa: F401
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "adapters" / "codex"))
from compatibility import evaluate  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "adapters" / "codex" / "session_start.py"
pytestmark = pytest.mark.usefixtures("codex_is_pinned")


@pytest.fixture
def script(adapter):
    """The copied adapter's entry point, whose canonical plugin is the copy beside it."""
    return adapter / "session_start.py"


def test_registration_uses_installed_adapter_root():
    registration = json.loads((SCRIPT.parent / "hooks" / "hooks.json").read_text())
    command = registration["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    assert command == 'python3 "${PLUGIN_ROOT}/session_start.py"'


def test_compatibility_warns_above_tested_version_and_keeps_experimental_gates():
    manifest = (REPO / "adapters" / "codex" / "compatibility.json").read_text()
    result = evaluate(manifest, "3.14.1-dev", "0.182.0")
    assert result["status"] == "warn"
    assert "Prawduct 3.14.1-dev" in result["message"]
    assert "tested through Codex 0.180.0" in result["message"]
    assert "observed Codex 0.182.0" in result["message"]
    assert "gates keep running" in result["message"]


@pytest.mark.parametrize("token", ["0.179.0", "0.180.0-rc.1", "unavailable"])
def test_compatibility_rejects_below_floor_or_unparseable_codex(token):
    manifest = (REPO / "adapters" / "codex" / "compatibility.json").read_text()
    assert evaluate(manifest, "3.14.1-dev", token)["status"] == "incompatible"


def test_compatibility_accepts_one_leading_v_on_a_stable_token():
    manifest = (REPO / "adapters" / "codex" / "compatibility.json").read_text()
    assert evaluate(manifest, "3.14.1-dev", "v0.180.0")["status"] == "ok"


def test_compatibility_fails_closed_on_product_skew_and_invalid_manifest():
    manifest = (REPO / "adapters" / "codex" / "compatibility.json").read_text()
    assert evaluate(manifest, "3.14.2", "0.180.0")["status"] == "incompatible"
    assert evaluate("{broken", "3.14.1-dev", "0.180.0")["status"] == "incompatible"


def test_incompatible_session_start_stops_before_session_state_changes(
        tmp_path, run_adapter, adapter, plugin):
    repo = _repo(tmp_path)
    manifest_path = adapter / "compatibility.json"
    original = manifest_path.read_text()
    data = json.loads(original)
    data["codex"]["min_version"] = "0.181.0"
    manifest_path.write_text(json.dumps(data))
    try:
        output = _fire(run_adapter, adapter / "session_start.py", repo, tmp_path, "startup",
                       canonical_root=plugin)
    finally:
        manifest_path.write_text(original)
    assert output["continue"] is False
    assert "Prawduct 3.14.1-dev" in output["stopReason"]
    assert "Codex 0.180.0" in output["stopReason"]
    assert not (repo / ".prawduct" / ".session-start").exists()


def test_newer_codex_warns_and_keeps_governing_session_start(
        tmp_path, run_adapter, adapter, plugin):
    repo = _repo(tmp_path)
    manifest_path = adapter / "compatibility.json"
    original = manifest_path.read_text()
    data = json.loads(original)
    data["codex"]["min_version"] = "0.179.0"
    data["codex"]["max_tested_version"] = "0.179.0"
    manifest_path.write_text(json.dumps(data))
    try:
        output = _fire(run_adapter, adapter / "session_start.py", repo, tmp_path, "startup",
                       canonical_root=plugin)
    finally:
        manifest_path.write_text(original)
    assert isinstance(output, str)
    assert "WARNING:" in output
    assert "Prawduct 3.14.1-dev" in output
    assert "0.179.0" in output
    assert "0.180.0" in output
    assert "gates keep running" in output
    assert "== SESSION BRIEFING ==" in output
    assert (repo / ".prawduct" / ".session-start").is_file()


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=repo, check=True)
    (repo / ".prawduct").mkdir()
    core = repo / ".claude" / "rules" / "learnings"
    core.mkdir(parents=True)
    (core / "core.md").write_text("- Keep the current project rules.\n")
    return repo


def _fire(run_adapter, script, repo, tmp_path, source, *, canonical_root=None,
          expect_unavailable=False):
    env = os.environ.copy()
    env["CODEX_HOME"] = str(tmp_path / "codex-home")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env["PLUGIN_ROOT"] = str(script.parent)
    env.pop("PRAWDUCT_CANONICAL_PLUGIN_ROOT", None)
    if canonical_root is not None:
        env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(canonical_root)
    payload = {"session_id": "0199-test", "cwd": str(repo)}
    if source is not None:
        payload["source"] = source
    result = run_adapter(script, input=json.dumps(payload), cwd=repo, env=env)
    if expect_unavailable:
        assert result.returncode == 1
        assert not result.stdout
        return result.stderr
    assert result.returncode == 0, result.stderr
    payload = json.loads(result.stdout)
    if "continue" in payload:
        return payload
    return payload["hookSpecificOutput"]["additionalContext"]


def _isolated_script(tmp_path, adapter):
    root = tmp_path / "isolated-codex-plugin"
    root.mkdir()
    script = root / "session_start.py"
    script.write_bytes((adapter / "session_start.py").read_bytes())
    for name in ("observation.py", "_entry.py", "compatibility.py", "compatibility.json"):
        (root / name).write_bytes((adapter / name).read_bytes())
    return script


def test_isolated_plugin_uses_explicit_canonical_root(tmp_path, run_adapter, adapter, plugin):
    repo = _repo(tmp_path)
    output = _fire(run_adapter, _isolated_script(tmp_path, adapter), repo, tmp_path, "startup",
                   canonical_root=plugin)
    assert output.startswith("Prawduct experimental Codex Phase 1")
    assert "═══ Prawduct v" in output
    assert "Keep the current project rules" in output
    assert (repo / ".prawduct" / ".session-start").exists()


@pytest.mark.parametrize("canonical_root", [None, "/missing/prawduct/plugin", "relative/plugin"])
def test_isolated_plugin_without_valid_canonical_root_refuses(
        tmp_path, run_adapter, adapter, canonical_root):
    repo = _repo(tmp_path)
    before = sorted(p.name for p in (repo / ".prawduct").iterdir())
    output = _fire(run_adapter, _isolated_script(tmp_path, adapter), repo, tmp_path, "startup",
                   canonical_root=canonical_root, expect_unavailable=True)
    assert "Prawduct" in output
    assert "no session state changed" in output
    assert sorted(p.name for p in (repo / ".prawduct").iterdir()) == before


@pytest.mark.parametrize("source,boundary", [
    ("startup", True), ("clear", True), ("resume", False), ("compact", False),
])
def test_recorded_sources_select_boundary_and_inject_core(
        tmp_path, run_adapter, script, source, boundary):
    repo = _repo(tmp_path)
    output = _fire(run_adapter, script, repo, tmp_path, source)
    assert output.startswith("Prawduct experimental Codex Phase 1")
    assert "Keep the current project rules" in output
    assert "═══ Prawduct v" in output
    assert (repo / ".prawduct" / ".session-start").exists() == boundary
    if not boundary:
        # The canonical clear hook prints this notice to stderr; the adapter
        # must carry it into Codex's model-facing SessionStart context.
        assert "no .prawduct/.session-base-tree" in output


@pytest.mark.parametrize("source", [None, "fork", "something-new"])
def test_unverified_source_refuses_before_state_writes(tmp_path, run_adapter, script, source):
    repo = _repo(tmp_path)
    before = sorted(p.name for p in (repo / ".prawduct").iterdir())
    output = _fire(run_adapter, script, repo, tmp_path, source)
    assert "refused" in output
    assert sorted(p.name for p in (repo / ".prawduct").iterdir()) == before


def test_ungoverned_nested_startup_remains_silent(tmp_path, run_adapter, script, plugin):
    repo = tmp_path / "ungoverned"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=repo, check=True)
    nested = repo / "src"
    nested.mkdir()
    env = os.environ.copy()
    env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(plugin)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    result = run_adapter(
        script, input=json.dumps({"cwd": str(nested), "source": "startup"}), cwd=nested, env=env,
    )
    assert result.returncode == 0, result.stderr
    assert not result.stdout
    assert not (repo / ".prawduct").exists()
    assert not (nested / ".prawduct").exists()


def test_overflow_notice_is_first(monkeypatch):
    spec = importlib.util.spec_from_file_location("codex_session_start", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    spec.loader.exec_module(module)
    output = module._context([module.EXPERIMENTAL, "x" * 25000])
    assert output.startswith("Prawduct experimental Codex SessionStart context exceeds")
    assert module.EXPERIMENTAL in output


@pytest.mark.parametrize("continuation", ["resume", "compact"])
def test_nested_startup_initializes_root_and_continuation_preserves_it(
        tmp_path, monkeypatch, run_adapter, script, continuation):
    repo = _repo(tmp_path)
    nested = repo / "src"
    nested.mkdir()
    data = tmp_path / "plugin-data"
    monkeypatch.setenv("PLUGIN_DATA", str(data))
    output = _fire(run_adapter, script, nested, tmp_path, "startup")
    assert "Keep the current project rules" in output
    marker = repo / ".prawduct" / ".session-start"
    assert marker.is_file()
    marker.write_text("preserve boundary\n")
    output = _fire(run_adapter, script, nested, tmp_path, continuation)
    assert "Keep the current project rules" in output
    assert marker.read_text() == "preserve boundary\n"
    assert not (nested / ".prawduct").exists()
    receipts = list((data / "prawduct-observed-hooks").glob("*.json"))
    assert len(receipts) == 1
    events = json.loads(receipts[0].read_text())["events"]
    # The latest event of each kind, so a long session's receipt does not grow.
    assert [(event["source"], event["boundary"]) for event in events] == [(continuation, False)]


@pytest.mark.parametrize("host_source,cwd,real_child", [
    ('raise RuntimeError("broken host import")\n', ".", False),
    pytest.param(None, "bad\0path", True, marks=pytest.mark.uncacheable(
        "its subject is session_start.py as a real python3 child: the exit status the OS "
        "reports, the stdout pipe and a stderr carrying no interpreter traceback")),
])
def test_unexpected_error_is_attributed_without_a_traceback(
        tmp_path, run_adapter, script, plugin, host_source, cwd, real_child):
    (tmp_path / ".prawduct").mkdir()
    if host_source is not None:
        plugin = tmp_path / "broken-plugin"
        for name in ("lib/host.py", "hooks/banner.py", "hooks/digest.py",
                     "bin/prawduct-hook", "methodology/session-digest.md"):
            path = plugin / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(host_source if name == "lib/host.py" else "")
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}
    payload = json.dumps({"cwd": cwd, "source": "startup"})
    if real_child:
        result = subprocess.run([sys.executable, str(script)], input=payload,
                                capture_output=True, text=True, cwd=tmp_path, env=env, timeout=120)
    else:
        result = run_adapter(script, input=payload, cwd=tmp_path, env=env)
    assert result.returncode == 1
    assert not result.stdout
    assert "Codex SessionStart entry error: " in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("missing,source", [(True, "startup"), (False, "fork")],
                         ids=["missing-plugin", "unknown-source"])
def test_ungoverned_repo_is_silent_when_the_hook_would_refuse(
        tmp_path, run_adapter, script, plugin, missing, source):
    repo = tmp_path / "ungoverned"
    repo.mkdir()
    canonical_root = "/missing/prawduct/plugin" if missing else str(plugin)
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": canonical_root,
           "PYTHONDONTWRITEBYTECODE": "1"}
    result = run_adapter(
        script, input=json.dumps({"cwd": str(repo), "source": source}), cwd=repo, env=env)
    assert (result.returncode, result.stdout, result.stderr) == (0, "", "")


def test_unreadable_core_learnings_cost_only_their_own_part(tmp_path, run_adapter, script):
    repo = _repo(tmp_path)
    (repo / ".claude" / "rules" / "learnings" / "core.md").write_bytes(b"\xff")
    output = _fire(run_adapter, script, repo, tmp_path, "startup")
    assert "core learnings could not be read: UnicodeDecodeError" in output
    assert "== SESSION BRIEFING ==" in output


def test_a_script_that_hangs_costs_only_its_own_part(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    import session_start

    def hang(*args, **kwargs):
        raise subprocess.TimeoutExpired(args[0], 120)

    monkeypatch.setattr(session_start.subprocess, "run", hang)
    output, notice = session_start._run(Path("banner.py"), [], tmp_path, {})
    assert output == ""
    assert "banner.py did not finish: TimeoutExpired" in notice
