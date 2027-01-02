"""Canonical guide resolution and observed-only doctor receipts."""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import stat
import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from codex_fixtures import (  # noqa: F401
    adapter, codex_is_pinned, plugin, run_adapter, source_copy,
)
from conftest import suite_now

REPO = Path(__file__).resolve().parents[2]
ADAPTER = REPO / "adapters" / "codex"
PLUGIN = REPO / "plugin"
sys.path.insert(0, str(ADAPTER))
sys.path.insert(0, str(PLUGIN))

import doctor  # noqa: E402
import _entry  # noqa: E402
import observation  # noqa: E402
from lib import host  # noqa: E402

# No test here is about the real `codex` binary, except through the version probe's own test.
pytestmark = pytest.mark.usefixtures("codex_is_pinned")


def _repo(path):
    path.mkdir()
    subprocess.run(["git", "init", "-q", "-b", "develop"], cwd=path, check=True)
    (path / ".prawduct").mkdir()
    return path


def _event(kind, repo, session="current", source=None):
    raw = {"session_id": session, "cwd": str(repo)}
    if source is not None:
        raw["source"] = source
    return host.read_event(kind, raw)


def test_skill_resolves_exact_canonical_files_in_source_and_isolated_layout(tmp_path, run_adapter):
    overview = PLUGIN / "skills" / "methodology" / "SKILL.md"
    guide = PLUGIN / "methodology" / "building.md"
    expected = [overview.resolve(), guide.resolve()]
    for isolated in (False, True):
        root = tmp_path / "isolated" if isolated else ADAPTER
        if isolated:
            root.mkdir()
            for name in ("methodology.py", "_entry.py"):
                (root / name).write_bytes((ADAPTER / name).read_bytes())
        env = os.environ.copy()
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env.pop("PRAWDUCT_CANONICAL_PLUGIN_ROOT", None)
        if isolated:
            env["PRAWDUCT_CANONICAL_PLUGIN_ROOT"] = str(PLUGIN)
        result = run_adapter(root / "methodology.py", env=env)
        assert result.returncode == 0, result.stderr
        resolved = [Path(line) for line in result.stdout.splitlines()]
        assert resolved == expected
    assert not any(path.name == "building.md" for path in ADAPTER.rglob("*"))
    skill = ADAPTER / "skills" / "methodology" / "SKILL.md"
    assert "name: methodology\n" in skill.read_text()
    assert "Read the printed canonical overview in full first" in skill.read_text()
    link = tmp_path / "repo" / ".agents" / "skills" / "methodology"
    link.parent.mkdir(parents=True)
    link.symlink_to(skill.parent, target_is_directory=True)
    assert (link / "SKILL.md").resolve() == skill
    assert not any(path.name == "SKILL.md" and path != skill
                   for path in ADAPTER.rglob("SKILL.md"))


def test_no_canonical_plugin_files_are_copied_into_adapter():
    # Cache output is generated locally and is not part of the adapter artifact.
    canonical = {}
    for path in PLUGIN.rglob("*"):
        if path.is_file():
            data = path.read_bytes()
            canonical.setdefault(hashlib.sha256(data).digest(), []).append((path, data))
    copies = []
    for path in ADAPTER.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or ".pytest_cache" in path.parts:
            continue
        data = path.read_bytes()
        for original, expected in canonical.get(hashlib.sha256(data).digest(), []):
            if data == expected:
                copies.append((str(path.relative_to(ADAPTER)), str(original.relative_to(PLUGIN))))
    assert not copies, f"Canonical plugin files copied into adapter: {copies}"


def test_isolated_skill_refuses_missing_root(tmp_path, run_adapter):
    root = tmp_path / "isolated"
    root.mkdir()
    for name in ("methodology.py", "_entry.py"):
        (root / name).write_bytes((ADAPTER / name).read_bytes())
    env = {**os.environ, "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(tmp_path / "missing"),
           "PYTHONDONTWRITEBYTECODE": "1"}
    result = run_adapter(root / "methodology.py", env=env)
    assert result.returncode == 2
    assert "unavailable" in result.stderr


@pytest.mark.uncacheable(
    "its subject is bin/doctor as a real executable: the shebang, the exec bit and the exit "
    "status the OS reports")
def test_exact_doctor_entrypoint_in_governed_repo(tmp_path):
    repo = _repo(tmp_path / "repo")
    entry = ADAPTER / "bin" / "doctor"
    assert entry.stat().st_mode & stat.S_IXUSR
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([str(entry), "--session-id", "fixture"], cwd=repo,
                            env=env, capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["experimental"] is True
    assert report["hook_declaration"]["status"] == "ok"
    assert report["registration"]["status"] == "not-verified"
    assert report["session_identity"]["status"] == "not-verified"
    assert report["trust"]["status"] == "not-verified"


def test_uninstalled_adapter_declaration_is_not_effective_registration(tmp_path, run_adapter):
    repo = _repo(tmp_path / "repo")
    adapter = tmp_path / "uninstalled-adapter"
    (adapter / "hooks").mkdir(parents=True)
    for name in ("doctor.py", "observation.py", "_entry.py", "compatibility.py"):
        (adapter / name).write_bytes((ADAPTER / name).read_bytes())
    (adapter / "hooks" / "hooks.json").write_bytes(
        (ADAPTER / "hooks" / "hooks.json").read_bytes())
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = run_adapter(adapter / "doctor.py", "--repo", str(repo), "--session-id",
                         "uninstalled", env=env)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert report["hook_declaration"]["status"] == "ok"
    assert report["registration"]["status"] == "not-verified"
    assert "Codex plugin or app-server receipt unavailable" in report["registration"]["detail"]


def test_marker_is_bound_to_repo_session_and_boundary(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    other = _repo(tmp_path / "other")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(tmp_path / "state"))
    assert observation.record(repo, _event("session_start", repo, source="fork"),
                                  source="fork", overflow=False)
    assert not (tmp_path / "state").exists()
    first = _event("session_start", repo, source="startup")
    assert observation.record(repo, first, source=first.source, overflow=True) == ""
    stop = _event("stop", repo)
    assert observation.record(repo, stop) == ""
    assert observation.record(repo, stop) == ""
    assert [item["event"] for item in observation.read_marker(repo, "current")["events"]] == [
        "session_start", "stop"]
    assert observation.read_marker(repo, "other-session") is None
    assert observation.read_marker(other, "current") is None
    assert doctor.diagnose(repo, "other-session", ADAPTER)["stop"]["status"] == "not-verified"
    assert doctor.diagnose(other, "current", ADAPTER)["stop"]["status"] == "not-verified"
    assert doctor.diagnose(repo, "current", ADAPTER)["stop"]["status"] == "observed"
    assert doctor.diagnose(repo, "current", ADAPTER)["d9_overflow"]["status"] == "over-limit"
    boundary = _event("session_start", repo, source="clear")
    assert observation.record(repo, boundary, source=boundary.source, overflow=False) == ""
    events = observation.read_marker(repo, "current")["events"]
    assert [item["event"] for item in events] == ["session_start"]
    assert events[0]["fields_present"] == ["cwd", "session_id", "source"]
    assert events[0]["boundary"] is True
    assert doctor.diagnose(repo, "current", ADAPTER)["stop"]["status"] == "not-verified"


def test_doctor_never_promotes_stale_or_absent_identity_and_trust(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(tmp_path / "state"))
    start = _event("session_start", repo, source="startup")
    observation.record(repo, start, source=start.source, overflow=False)
    observation.record(repo, _event("stop", repo))
    assert doctor.diagnose(repo, None, ADAPTER)["session_start"]["status"] == "not-verified"
    result = doctor.diagnose(repo, "current", ADAPTER)
    assert result["trust"]["status"] == "not-verified"
    assert result["hook_declaration"]["status"] == "ok"
    assert result["registration"]["status"] == "not-verified"
    path = observation.marker_path(repo, "current")
    marker = json.loads(path.read_text())
    for event in marker["events"]:
        event["observed_at"] = suite_now(-timedelta(days=2).total_seconds()).isoformat()
    path.write_text(json.dumps(marker))
    stale = doctor.diagnose(repo, "current", ADAPTER)
    assert stale["session_start"]["status"] == "not-verified"
    assert stale["stop"]["status"] == "not-verified"
    assert stale["d9_overflow"]["status"] == "not-verified"


def test_receipt_does_not_write_inside_governed_repo(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(repo / "state"))
    why = observation.record(repo, _event("session_start", repo, source="startup"),
                             source="startup", overflow=False)
    assert why == "PLUGIN_DATA is inside the governed checkout"
    assert not (repo / "state").exists()


def test_entry_points_record_real_payloads_without_inventing_trust(
        tmp_path, monkeypatch, run_adapter, adapter, plugin):
    repo = _repo(tmp_path / "repo")
    state = tmp_path / "plugin-data"
    env = {**os.environ, "PLUGIN_DATA": str(state),
           "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}

    def fire(script, payload):
        return run_adapter(adapter / script, cwd=repo, env=env,
                           input=json.dumps({"cwd": str(repo), "session_id": "live-fixture",
                                             **payload}))

    assert fire("session_start.py", {"source": "unknown"}).returncode == 0
    assert not state.exists()
    assert fire("session_start.py", {"source": "startup"}).returncode == 0
    monkeypatch.setenv("PLUGIN_DATA", str(state))
    marker = observation.read_marker(repo, "live-fixture")
    assert marker["events"][0]["event"] == "session_start"
    assert marker["events"][0]["source"] == "startup"
    assert marker["events"][0]["boundary"] is True
    fire("stop.py", {"last_assistant_message": None})
    marker = observation.read_marker(repo, "live-fixture")
    assert marker["events"][-1]["event"] == "stop"
    assert "last_assistant_message" in marker["events"][-1]["fields_present"]
    result = doctor.diagnose(repo, "live-fixture", ADAPTER)
    assert result["session_identity"]["status"] == "not-verified"
    assert result["session_start"]["status"] == "observed"
    assert result["stop"]["status"] == "observed"
    assert result["d9_overflow"]["status"] == "within-limit"
    assert [item["event"] for item in result["observed_events"]] == ["session_start", "stop"]
    assert result["trust"]["status"] == "not-verified"


def test_compatibility_report_uses_manifest_and_observed_codex(monkeypatch):
    monkeypatch.setattr(doctor, "read_codex_version", lambda: "0.180.0")
    assert doctor._compatibility(ADAPTER)["status"] == "ok"
    monkeypatch.setattr(doctor, "read_codex_version", lambda: "0.181.0")
    assert doctor._compatibility(ADAPTER)["status"] == "warn"


def test_doctor_expected_handlers_follow_hooks_json(tmp_path):
    adapter = tmp_path / "adapter"
    (adapter / "hooks").mkdir(parents=True)
    hooks = json.loads((ADAPTER / "hooks" / "hooks.json").read_text())
    hooks["hooks"]["PreToolUse"] = [{"hooks": [{"type": "command",
        "command": 'python3 "${PLUGIN_ROOT}/pre_tool.py"'}]}]
    (adapter / "hooks" / "hooks.json").write_text(json.dumps(hooks))
    expected = doctor._hook_declaration(adapter)["expected"]
    assert {item["event"] for item in expected} == {"sessionStart", "stop", "preToolUse"}


def test_doctor_reports_registration_and_trust_from_independent_receipts(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    adapter = tmp_path / "adapter"
    (adapter / "hooks").mkdir(parents=True)
    (adapter / "hooks" / "hooks.json").write_bytes((ADAPTER / "hooks" / "hooks.json").read_bytes())
    marketplace_root = tmp_path / "marketplace"
    source_path = marketplace_root / "adapters" / "codex"
    cache = tmp_path / "codex-home" / "plugins" / "cache"
    hook_path = cache / "prawduct" / "prawduct-codex" / "3.14.1-dev" / "hooks" / "hooks.json"
    monkeypatch.setenv("CODEX_HOME", str(cache.parent.parent))
    monkeypatch.setattr(doctor, "_json_command", lambda args: (
        {"installed": [{"pluginId": "prawduct-codex@prawduct", "name": "prawduct-codex",
                        "version": "3.14.1-dev", "installed": True,
                        "enabled": True, "source": {"source": "local", "path": str(source_path)}}]}
        if args[:2] == ["plugin", "list"] else
        {"marketplaces": [{"name": "prawduct", "root": str(marketplace_root)}]}))
    declaration = doctor._hook_declaration(adapter)["expected"]
    monkeypatch.setattr(doctor, "_app_server_hooks", lambda project: {
        "data": [{
            "cwd": str(repo),
            "hooks": [{
                "eventName": item["event"],
                "pluginId": "prawduct-codex@prawduct",
                "command": f'python3 "{hook_path.parent.parent}/{item["script"]}"',
                "sourcePath": str(hook_path),
                "enabled": True,
                "trustStatus": "trusted",
            } for item in declaration],
            "warnings": [],
            "errors": [],
        }]
    })
    registration, trust = doctor._host_state(adapter, repo)
    assert registration["status"] == "observed"
    assert registration["source_path"] == str(source_path)
    assert registration["hook_source_paths"] == [str(hook_path)] * len(declaration)
    assert trust["status"] == "observed"


def test_doctor_host_state_negative_and_post_removal_cases(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    (repo / ".prawduct").mkdir(parents=True)
    (repo / ".prawduct" / "project-state.yaml").write_text("name: Fixture\n", encoding="utf-8")
    adapter = tmp_path / "adapter"
    (adapter / "hooks").mkdir(parents=True)
    (adapter / "hooks" / "hooks.json").write_bytes((ADAPTER / "hooks" / "hooks.json").read_bytes())
    marketplace_root = tmp_path / "marketplace"
    source_path = marketplace_root / "adapters" / "codex"
    cache = tmp_path / "codex-home" / "plugins" / "cache"
    hook_path = cache / "prawduct" / "prawduct-codex" / "3.14.1-dev" / "hooks" / "hooks.json"
    monkeypatch.setenv("CODEX_HOME", str(cache.parent.parent))
    declaration = doctor._hook_declaration(adapter)["expected"]

    def stub(installed, hooks, errors=None):
        monkeypatch.setattr(doctor, "_json_command", lambda args: (
            {"installed": installed} if args[:2] == ["plugin", "list"] else
            {"marketplaces": [{"name": "prawduct", "root": str(marketplace_root)}]}
        ))
        monkeypatch.setattr(doctor, "_app_server_hooks", lambda project: {
            "data": [{"cwd": str(repo), "hooks": hooks, "warnings": [], "errors": errors or []}]
        })

    base_plugin = {
        "pluginId": "prawduct-codex@prawduct", "name": "prawduct-codex",
        "version": "3.14.1-dev", "installed": True, "enabled": True,
        "source": {"source": "local", "path": str(source_path)},
    }

    def make_hooks(trust_status="trusted", *, override=None):
        items = [{
            "eventName": item["event"],
            "pluginId": "prawduct-codex@prawduct",
            "command": f'python3 "{hook_path.parent.parent}/{item["script"]}"',
            "sourcePath": str(hook_path),
            "enabled": True,
            "trustStatus": trust_status,
        } for item in declaration]
        return override(items) if override else items

    # Post-removal clean absence reports not-registered (not not-verified).
    stub([], [])
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-registered"
    assert trust["status"] == "not-verified"

    # Untrusted and modified report distinct actionable statuses while registration stays observed.
    stub([base_plugin], make_hooks("untrusted"))
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "observed"
    assert trust["status"] == "untrusted"

    stub([base_plugin], make_hooks("modified"))
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "observed"
    assert trust["status"] == "modified"

    # hooks/list errors fail closed on both registration and trust even if handlers claim trusted.
    stub([base_plugin], make_hooks("trusted"), errors=["load failed"])
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-verified"
    assert trust["status"] == "not-verified"

    # Duplicate sessionStart + missing stop cannot pass registration.
    stub([base_plugin], make_hooks("trusted", override=lambda items: [items[0], dict(items[0])]))
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-verified"
    assert trust["status"] == "not-verified"

    # Missing installed/enabled keys never fail open to True.
    stripped = {k: v for k, v in base_plugin.items() if k != "enabled"}
    stub([stripped], make_hooks("trusted"))
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-verified"
    assert trust["status"] == "not-verified"

    # Stale cache version in sourcePath fails registration.
    stale = str(cache / "prawduct" / "prawduct-codex" / "3.14.0" / "hooks" / "hooks.json")
    stub([base_plugin], make_hooks("trusted", override=lambda items: [{**i, "sourcePath": stale} for i in items]))
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-verified"

    # R-10 project_state check reports observed when readable, not-verified when absent.
    assert doctor._project_state(repo)["status"] == "observed"
    assert doctor._project_state(tmp_path / "ungoverned")["status"] == "not-verified"


def test_doctor_crosschecks_tier3_canonical_plugin_against_marketplace_root(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    home = tmp_path / "codex-home"
    adapter = home / "plugins" / "cache" / "prawduct" / "prawduct-codex" / "3.14.1-dev"
    (adapter / "hooks").mkdir(parents=True)
    (adapter / "hooks" / "hooks.json").write_bytes((ADAPTER / "hooks" / "hooks.json").read_bytes())
    (adapter / ".codex-plugin").mkdir(parents=True)
    (adapter / ".codex-plugin" / "plugin.json").write_text(json.dumps({"version": "3.14.1-dev"}))
    market_a = tmp_path / "market-a"
    market_b = tmp_path / "market-b"
    for name in _entry.REQUIRED_FILES:
        path = market_a / "plugin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture\n")
    (market_a / "plugin" / "VERSION").write_text("3.14.1-dev\n")
    (home / "config.toml").write_text(
        f'[marketplaces.prawduct]\nsource_type = "local"\nsource = "{market_a}"\n'
    )
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.delenv("PRAWDUCT_CANONICAL_PLUGIN_ROOT", raising=False)
    monkeypatch.setattr(_entry, "__file__", str(adapter / "_entry.py"))
    declaration = doctor._hook_declaration(adapter)["expected"]
    hook_path = adapter / "hooks" / "hooks.json"

    def set_market(root: Path):
        monkeypatch.setattr(doctor, "_json_command", lambda args: (
            {"installed": [{"pluginId": "prawduct-codex@prawduct", "name": "prawduct-codex",
                            "version": "3.14.1-dev", "installed": True, "enabled": True,
                            "source": {"source": "local", "path": str(root / "adapters" / "codex")}}]}
            if args[:2] == ["plugin", "list"] else
            {"marketplaces": [{"name": "prawduct", "root": str(root)}]}
        ))
        monkeypatch.setattr(doctor, "_app_server_hooks", lambda project: {
            "data": [{"cwd": str(repo), "warnings": [], "errors": [], "hooks": [{
                "eventName": item["event"], "pluginId": "prawduct-codex@prawduct",
                "command": f'python3 "{adapter}/{item["script"]}"',
                "sourcePath": str(hook_path), "enabled": True, "trustStatus": "trusted",
            } for item in declaration]}]
        })

    # Matching marketplace root passes.
    set_market(market_a)
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "observed"
    assert trust["status"] == "observed"

    # Drifted marketplace root fails closed with explicit detail.
    set_market(market_b)
    reg, trust = doctor._host_state(adapter, repo)
    assert reg["status"] == "not-verified"
    assert "Tier 3 canonical plugin root disagrees" in reg["detail"]
    assert trust["status"] == "not-verified"


def test_entry_reads_marketplace_config_without_tomllib_and_rejects_relative_source(tmp_path, monkeypatch):
    """Tier 3 bootstrap must work under Python 3.9/3.10 before ensure_floor re-execs to 3.14."""
    import builtins

    home = tmp_path / "codex-home"
    adapter = home / "plugins" / "cache" / "prawduct" / "prawduct-codex" / "3.14.1-dev"
    adapter.mkdir(parents=True)
    plugin = tmp_path / "marketplace" / "plugin"
    for name in _entry.REQUIRED_FILES:
        path = plugin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture\n")
    (plugin / "VERSION").write_text("3.14.1-dev\n")
    (adapter / ".codex-plugin").mkdir(parents=True)
    (adapter / ".codex-plugin" / "plugin.json").write_text(json.dumps({"version": "3.14.1-dev"}))
    (home / "config.toml").write_text(
        f'[marketplaces.prawduct]\nsource_type = "local" # inline comment\nsource = "{tmp_path / "marketplace"}"\n'
    )
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.delenv("PRAWDUCT_CANONICAL_PLUGIN_ROOT", raising=False)
    monkeypatch.setattr(_entry, "__file__", str(adapter / "_entry.py"))

    real_import = builtins.__import__

    def no_tomllib(name, *args, **kwargs):
        if name == "tomllib":
            raise ImportError("simulated python 3.9")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_tomllib)
    assert _entry.canonical_plugin() == plugin

    # Relative local source is refused fail-closed.
    (home / "config.toml").write_text('[marketplaces.prawduct]\nsource_type = "local"\nsource = "relative/path"\n')
    assert _entry.canonical_plugin() is None


def test_canonical_plugin_resolves_and_version_locks_marketplace_snapshot(tmp_path, monkeypatch):
    home = tmp_path / "codex-home"
    adapter = home / "plugins" / "cache" / "prawduct" / "prawduct-codex" / "3.14.1-dev"
    adapter.mkdir(parents=True)
    plugin = tmp_path / "marketplace" / "plugin"
    for name in _entry.REQUIRED_FILES:
        path = plugin / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("fixture\n")
    (plugin / "VERSION").write_text("3.14.1-dev\n")
    metadata = adapter / ".codex-plugin" / "plugin.json"
    metadata.parent.mkdir(parents=True)
    metadata.write_text(json.dumps({"version": "3.14.1-dev"}))
    (home / "config.toml").write_text(
        f'[marketplaces.prawduct]\nsource_type = "local"\nsource = "{tmp_path / "marketplace"}"\n')
    monkeypatch.setenv("CODEX_HOME", str(home))
    monkeypatch.delenv("PRAWDUCT_CANONICAL_PLUGIN_ROOT", raising=False)
    monkeypatch.setattr(_entry, "__file__", str(adapter / "_entry.py"))
    assert _entry.canonical_plugin() == plugin
    metadata.write_text(json.dumps({"version": "3.14.0"}))
    assert _entry.canonical_plugin() is None
    assert "3.14.0" in _entry.CANONICAL_PROBLEM
    assert "3.14.1-dev" in _entry.CANONICAL_PROBLEM
    assert "codex plugin marketplace upgrade prawduct" in _entry.CANONICAL_PROBLEM


def test_actual_session_start_overflow_reaches_doctor(
        tmp_path, monkeypatch, run_adapter, adapter, plugin):
    repo = _repo(tmp_path / "repo")
    core = repo / ".claude" / "rules" / "learnings" / "core.md"
    core.parent.mkdir(parents=True)
    core.write_text("x" * 25000)
    state = tmp_path / "plugin-data"
    env = {**os.environ, "PLUGIN_DATA": str(state),
           "PRAWDUCT_CANONICAL_PLUGIN_ROOT": str(plugin),
           "PYTHONDONTWRITEBYTECODE": "1"}
    payload = {"cwd": str(repo), "session_id": "overflow-fixture", "source": "startup"}
    result = run_adapter(adapter / "session_start.py", input=json.dumps(payload), cwd=repo,
                         env=env)
    assert result.returncode == 0, result.stderr
    context = json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]
    assert context.startswith("Prawduct experimental Codex SessionStart context exceeds")
    monkeypatch.setenv("PLUGIN_DATA", str(state))
    report = doctor.diagnose(repo, "overflow-fixture", ADAPTER)
    assert report["d9_overflow"]["status"] == "over-limit"
    assert report["observed_events"][0]["overflow"] is True


def test_fresh_old_session_receipt_cannot_make_current_claim(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(tmp_path / "state"))
    old = _event("session_start", repo, session="old-session", source="startup")
    observation.record(repo, old, source=old.source, overflow=False)
    observation.record(repo, _event("stop", repo, session="old-session"))
    new = _event("session_start", repo, session="new-session", source="startup")
    observation.record(repo, new, source=new.source, overflow=False)
    # Both markers are fresh and valid. The caller chooses the old ID.
    report = doctor.diagnose(repo, "old-session", ADAPTER)
    assert len(report["observed_events"]) == 2
    assert report["session_identity"]["status"] == "not-verified"
    for check in ("session_start", "stop"):
        assert report[check]["status"] == "observed"
        assert "current session is unverified" in report[check]["detail"]
    assert "ok" not in {report[check]["status"] for check in
                        ("session_identity", "session_start", "stop", "d9_overflow")}


def test_the_briefing_prints_a_doctor_command_that_finds_its_receipt(
        tmp_path, run_adapter, adapter):
    """A shell has no PLUGIN_DATA, so doctor works only as the briefing spells it."""
    repo = _repo(tmp_path / "repo")
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    env.pop("PLUGIN_DATA", None)
    started = run_adapter(
        adapter / "session_start.py",
        input=json.dumps({"cwd": str(repo), "session_id": "s 1", "source": "startup"}),
        cwd=repo, env={**env, "PLUGIN_DATA": str(tmp_path / "plugin data")})
    context = json.loads(started.stdout)["hookSpecificOutput"]["additionalContext"]
    command = shlex.split(context.split("Prawduct Codex doctor: ")[1].splitlines()[0])

    def doctor_report(argv):
        result = run_adapter(*argv, cwd=repo, env=env)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    report = doctor_report(command)
    assert report["session_start"]["status"] == "observed"
    assert report["stop"]["detail"] == "no fresh matching hook observation"
    blind = doctor_report(command[:3])
    assert blind["session_start"]["status"] == "not-verified"
    assert "PLUGIN_DATA is not set" in blind["session_start"]["detail"]
    assert blind["receipts"] == {"status": "not-verified", "detail": "PLUGIN_DATA is not set"}


def test_a_session_start_removes_receipts_doctor_no_longer_reads(tmp_path, monkeypatch):
    repo = _repo(tmp_path / "repo")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(tmp_path / "state"))
    for session in ("old", "recent"):
        observation.record(repo, _event("stop", repo, session=session))
    old = observation.marker_path(repo, "old")
    expired = suite_now() - observation.MAX_RECEIPT_AGE - timedelta(minutes=1)
    os.utime(old, (expired.timestamp(), expired.timestamp()))
    start = _event("session_start", repo, source="startup")
    assert observation.record(repo, start, source=start.source, overflow=False) == ""
    assert not old.exists()
    assert observation.marker_path(repo, "recent").exists()


@pytest.mark.parametrize("clock_source", [None, "def now(:\n", "raise RuntimeError('half')\n"],
                         ids=["missing", "syntax-error", "raises"])
def test_receipts_are_stamped_and_aged_on_a_canonical_clock_that_will_not_load(
        tmp_path, monkeypatch, clock_source):
    """A broken install still gets receipts and a doctor that reads them: when the canonical
    plugin's clock module is missing or cannot be loaded, the hooks stamp a receipt, and doctor
    ages it, by the wall clock (a stand-in here, an hour past the suite clock)."""
    import _entry

    broken = tmp_path / "broken-plugin"
    for name in _entry.REQUIRED_FILES:
        (broken / name).parent.mkdir(parents=True, exist_ok=True)
        (broken / name).write_text("")
    if clock_source is not None:
        (broken / "lib" / "clock.py").write_text(clock_source)
    monkeypatch.setenv("PRAWDUCT_CANONICAL_PLUGIN_ROOT", str(broken))
    wall = suite_now(3600)

    class Wall(observation.datetime):
        @classmethod
        def now(cls, tz=None):
            return wall

    monkeypatch.setattr(observation, "datetime", Wall)
    repo = _repo(tmp_path / "repo")
    monkeypatch.setenv("PRAWDUCT_HOST", "codex")
    monkeypatch.setenv("PLUGIN_DATA", str(tmp_path / "state"))

    assert observation.record(repo, _event("stop", repo)) == ""
    marker = observation.read_marker(repo, "current")
    assert [event["observed_at"] for event in marker["events"]] == [wall.isoformat()]
    assert doctor._fresh_events(marker) == marker["events"]
