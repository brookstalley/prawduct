#!/usr/bin/env python3
"""Observed-only diagnostics for the experimental Codex adapter."""

from __future__ import annotations

import argparse
import json
import os
import selectors
import shlex
import subprocess
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from compatibility import codex_bin, evaluate, read_codex_version
from observation import MAX_RECEIPT_AGE, marker_path, now, read_marker, unavailable_reason

PLUGIN_ID = "prawduct-codex@prawduct"
MARKETPLACE_NAME = "prawduct"
# Codex app-server ``hooks/list`` JSON-RPC response directory field (not a hook stdin payload).
_HOOKS_LIST_DIR_KEY = "cwd"


def _hook_declaration(adapter: Path) -> dict:
    """Return the expected Codex event names and scripts from the active declaration."""
    try:
        hooks = json.loads((adapter / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        expected = []
        for key, groups in hooks.items():
            if not isinstance(key, str) or not isinstance(groups, list):
                continue
            event = key[:1].lower() + key[1:]
            for group in groups:
                for handler in group.get("hooks", []):
                    command = handler.get("command", "")
                    script = Path(command.split("${PLUGIN_ROOT}/", 1)[-1].strip('"'))
                    if handler.get("type") != "command" or "${PLUGIN_ROOT}/" not in command or script.is_absolute():
                        raise ValueError("unsupported hook declaration")
                    expected.append({"event": event, "script": script.as_posix()})
        if not expected:
            raise ValueError("no adapter handlers declared")
        return {"status": "ok", "detail": "expected handlers derived from hooks/hooks.json",
                "expected": expected}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError):
        return {"status": "not-verified", "detail": "local hooks.json declaration unavailable or changed",
                "expected": []}


def _compatibility(adapter: Path) -> dict:
    """Evaluate the installed adapter's manifest using the observed Codex binary."""
    import _entry
    try:
        manifest = (adapter / "compatibility.json").read_text(encoding="utf-8")
        canonical = _entry.canonical_plugin()
        if canonical is None:
            return {"status": "incompatible", "message": _entry.CANONICAL_PROBLEM,
                    "observed_codex": read_codex_version(), "prawduct_version": "unknown"}
        product_version = (canonical / "VERSION").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        product_version = "unknown"
        manifest = ""
    observed = read_codex_version()
    result = evaluate(manifest, product_version, observed)
    return {**result, "observed_codex": observed, "prawduct_version": product_version}


def _project_state(project: Path) -> dict:
    """Report whether the repository's ``.prawduct/project-state.yaml`` is readable."""
    state_file = project / ".prawduct" / "project-state.yaml"
    if not state_file.is_file():
        return {"status": "not-verified", "detail": f"missing {state_file}"}
    try:
        text = state_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return {"status": "not-verified", "detail": f"unreadable {state_file}: {type(exc).__name__}"}
    if not text.strip():
        return {"status": "not-verified", "detail": f"empty {state_file}"}
    return {"status": "observed", "detail": str(state_file)}


def _json_command(args: list[str]) -> dict | None:
    """Run one read-only Codex JSON command with a short bound."""
    try:
        result = subprocess.run([codex_bin(), *args], capture_output=True, text=True,
                                timeout=5, check=False)
        if result.returncode == 0:
            value = json.loads(result.stdout)
            return value if isinstance(value, dict) else None
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return None


def _app_server_hooks(project: Path) -> dict | None:
    """Ask Codex's offline app-server for its live plugin hook registrations."""
    process = None
    selector = selectors.DefaultSelector()
    try:
        process = subprocess.Popen([codex_bin(), "app-server", "--listen", "stdio://"],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, text=False)
        assert process.stdin is not None and process.stdout is not None
        selector.register(process.stdout, selectors.EVENT_READ)
        deadline = time.monotonic() + 8
        buffer = b""
        next_id = 1

        def send(value: dict) -> None:
            process.stdin.write((json.dumps(value) + "\n").encode())
            process.stdin.flush()

        def response(wanted: int) -> dict | None:
            nonlocal buffer
            while time.monotonic() < deadline:
                if b"\n" in buffer:
                    line, buffer = buffer.split(b"\n", 1)
                    try:
                        item = json.loads(line)
                    except (ValueError, UnicodeDecodeError):
                        continue
                    if isinstance(item, dict) and item.get("id") == wanted:
                        return item.get("result") if isinstance(item.get("result"), dict) else None
                    continue
                events = selector.select(max(0.0, deadline - time.monotonic()))
                if not events:
                    return None
                chunk = os.read(process.stdout.fileno(), 4096)
                if not chunk:
                    return None
                buffer += chunk
            return None

        send({"jsonrpc": "2.0", "id": next_id, "method": "initialize",
              "params": {"clientInfo": {"name": "prawduct-doctor", "version": "1"},
                         "capabilities": {"experimentalApi": True}}})
        if response(next_id) is None:
            return None
        next_id += 1
        send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": next_id, "method": "hooks/list",
              "params": {"cwds": [str(project)]}})
        return response(next_id)
    except (OSError, ValueError, subprocess.SubprocessError, AssertionError):
        return None
    finally:
        selector.close()
        if process is not None:
            try:
                process.kill()
                process.wait(timeout=1)
            except (OSError, subprocess.SubprocessError):
                pass


def _extract_hooks_entry(hooks_result: dict, project: Path) -> tuple[list[dict], list] | None:
    """Extract ``(hooks, errors)`` for ``project`` from real ``hooks/list`` JSON."""
    data = hooks_result.get("data")
    if not isinstance(data, list):
        return None
    target = project.expanduser().resolve()
    for entry in data:
        if not isinstance(entry, dict):
            continue
        raw_cwd = entry.get(_HOOKS_LIST_DIR_KEY)
        if not isinstance(raw_cwd, str):
            continue
        try:
            if Path(raw_cwd).expanduser().resolve() != target:
                continue
        except (OSError, ValueError):
            continue
        hooks = entry.get("hooks")
        errors = entry.get("errors", [])
        if isinstance(hooks, list) and isinstance(errors, list):
            return hooks, errors
        return None
    return None


def _command_matches_script(command: object, script: str) -> bool:
    """Whether a Codex ``hooks/list`` handler command invokes ``script``."""
    if not isinstance(command, str) or not command.strip():
        return False
    try:
        tokens = shlex.split(command)
    except ValueError:
        tokens = command.split()
    suffix = "/" + script
    return any(tok == script or tok.endswith(suffix) for tok in tokens)


def _cache_root(adapter: Path, tier3: tuple[str, Path] | None) -> Path | None:
    """Return Codex's plugin cache root without reading host env vars outside ``lib.host``."""
    if tier3 is not None:
        return tier3[1]
    import _entry

    canonical = _entry.canonical_plugin()
    if canonical is None:
        return None
    added = str(canonical) not in sys.path
    if added:
        sys.path.insert(0, str(canonical))
    try:
        from lib import host
        codex_home = host.config_home({**os.environ, host.HOST_VARIABLE: "codex"})
        return codex_home.expanduser().resolve() / "plugins" / "cache"
    except (ImportError, OSError, RuntimeError, ValueError):
        return None
    finally:
        if added and str(canonical) in sys.path:
            sys.path.remove(str(canonical))


def _host_state(adapter: Path, project: Path) -> tuple[dict, dict]:
    """Return registration and trust only from independent Codex host receipts."""
    import _entry

    declaration = _hook_declaration(adapter)
    if declaration["status"] != "ok":
        unavailable = {"status": "not-verified", "detail": declaration["detail"]}
        return unavailable, unavailable
    plugins = _json_command(["plugin", "list", "--marketplace", MARKETPLACE_NAME, "--json"])
    marketplaces = _json_command(["plugin", "marketplace", "list", "--json"])
    hooks_result = _app_server_hooks(project)
    if not (isinstance(plugins, dict) and isinstance(marketplaces, dict) and isinstance(hooks_result, dict)):
        unavailable = {"status": "not-verified", "detail": "Codex plugin or app-server receipt unavailable"}
        return unavailable, unavailable
    extracted = _extract_hooks_entry(hooks_result, project)
    if extracted is None:
        unavailable = {"status": "not-verified", "detail": "Codex hooks/list response missing matching cwd entry"}
        return unavailable, unavailable
    handlers, hook_errors = extracted

    installed = plugins.get("installed")
    market_list = marketplaces.get("marketplaces")
    if not isinstance(installed, list) or not isinstance(market_list, list):
        unavailable = {"status": "not-verified", "detail": "Codex plugin or marketplace list schema unexpected"}
        return unavailable, unavailable

    plugin_record = next(
        (item for item in installed if isinstance(item, dict)
         and item.get("pluginId") == PLUGIN_ID),
        None,
    )
    market_record = next(
        (item for item in market_list if isinstance(item, dict)
         and item.get("name") == MARKETPLACE_NAME),
        None,
    )
    prawduct_handlers = [
        item for item in handlers
        if isinstance(item, dict) and item.get("pluginId") == PLUGIN_ID
    ]

    if plugin_record is None and not prawduct_handlers and not hook_errors:
        return (
            {"status": "not-registered", "detail": f"{PLUGIN_ID} is not installed in Codex"},
            {"status": "not-verified", "detail": f"{PLUGIN_ID} is not registered in Codex"},
        )

    expected = declaration["expected"]
    matched: list[dict] = []
    specs_exact = True
    for spec in expected:
        choices = [
            item for item in prawduct_handlers
            if item.get("eventName") == spec["event"]
            and _command_matches_script(item.get("command"), spec["script"])
        ]
        if len(choices) != 1:
            specs_exact = False
        matched.extend(choices)
    if len(matched) != len(expected) or len(prawduct_handlers) != len(expected):
        specs_exact = False

    source = plugin_record.get("source") if isinstance(plugin_record, dict) else None
    source_path = source.get("path") if isinstance(source, dict) else None
    marketplace_root = market_record.get("root") if isinstance(market_record, dict) else None
    try:
        resolved_market = Path(marketplace_root).expanduser().resolve()
        source_ok = Path(source_path).expanduser().resolve() == (resolved_market / "adapters" / "codex")
    except (OSError, TypeError, ValueError):
        resolved_market = None
        source_ok = False

    # Brooks Ruling #3: cross-check Tier 3's resolved canonical plugin root
    # against Codex's reported marketplace root.
    canonical_ok = True
    tier3 = _entry.is_marketplace_install(adapter)
    if tier3 is not None and os.environ.get(_entry.CANONICAL_ROOT_VAR) is None:
        resolved_canonical = _entry.canonical_plugin()
        canonical_ok = (
            resolved_market is not None
            and resolved_canonical is not None
            and resolved_canonical.resolve() == (resolved_market / "plugin").resolve()
        )

    hook_paths = [item.get("sourcePath") for item in matched]
    cache_root = _cache_root(adapter, tier3)
    plugin_version = plugin_record.get("version") if isinstance(plugin_record, dict) else None
    try:
        if cache_root is None:
            expected_hook_file = None
        elif tier3 is not None:
            expected_hook_file = (adapter.expanduser().resolve() / "hooks" / "hooks.json")
        elif isinstance(plugin_version, str) and plugin_version.strip():
            expected_hook_file = (
                cache_root / MARKETPLACE_NAME / "prawduct-codex" / plugin_version.strip() / "hooks" / "hooks.json"
            ).resolve()
        else:
            expected_hook_file = None
        hook_paths_ok = (
            cache_root is not None
            and expected_hook_file is not None
            and len(hook_paths) == len(expected)
            and all(
                isinstance(path, str) and path
                and Path(path).expanduser().resolve() == expected_hook_file
                and Path(path).expanduser().resolve().is_relative_to(cache_root)
                for path in hook_paths
            )
        )
    except (OSError, TypeError, ValueError):
        hook_paths_ok = False

    complete = (
        plugin_record is not None
        and market_record is not None
        and plugin_record.get("installed") is True
        and plugin_record.get("enabled") is True
        and not hook_errors
        and specs_exact
        and all(item.get("enabled") is True for item in matched)
        and source_ok
        and canonical_ok
        and hook_paths_ok
    )

    if complete:
        registration = {
            "status": "observed",
            "detail": "Codex reports the plugin and every declared handler",
            "source_path": source_path,
            "marketplace_root": marketplace_root,
            "hook_source_paths": hook_paths,
        }
    else:
        reasons = []
        if hook_errors:
            reasons.append("hooks/list reported errors")
        if not canonical_ok:
            reasons.append("Tier 3 canonical plugin root disagrees with marketplace root")
        if not reasons:
            reasons.append("Codex receipts do not match every declared adapter handler")
        registration = {"status": "not-verified", "detail": "; ".join(reasons)}

    if not complete:
        trust = {
            "status": "not-verified",
            "detail": "cannot verify hook trust until registration and hooks/list are clean",
        }
    else:
        statuses = {item.get("trustStatus") for item in matched}
        if statuses <= {"trusted", "managed"}:
            trust = {"status": "observed", "detail": "all declared handlers are trusted or managed"}
        elif "modified" in statuses:
            trust = {"status": "modified", "detail": "handler bundle changed; review and re-approve in Codex /hooks"}
        elif "untrusted" in statuses:
            trust = {"status": "untrusted", "detail": "handlers are untrusted; review and approve in Codex /hooks"}
        else:
            trust = {"status": "not-verified", "detail": "unexpected trustStatus from Codex hooks/list"}

    return registration, trust


def _fresh_events(marker: dict | None) -> list[dict]:
    if marker is None:
        return []
    fresh = []
    current = now()
    for event in marker["events"]:
        if not isinstance(event, dict):
            continue
        try:
            observed = datetime.fromisoformat(event["observed_at"])
            if observed.tzinfo is not None and (timedelta(0) <=
                    current - observed <= MAX_RECEIPT_AGE):
                fresh.append(event)
        except (ValueError, TypeError, KeyError):
            continue
    return fresh


def diagnose(project: Path, session_id: str | None, adapter: Path) -> dict:
    unlocated = unavailable_reason(project, session_id)
    marker = read_marker(project, session_id)
    events = _fresh_events(marker)
    starts = [item for item in events if item.get("event") == "session_start"]
    stops = [item for item in events if item.get("event") == "stop"]
    registration, trust = _host_state(adapter, project)
    # Hook stdin carries a current session_id, but this later CLI invocation
    # has no independent documented source for its current session ID. The
    # caller's argument and a matching marker cannot prove currentness.
    # So a receipt answers "observed" (the hook fired for that ID within the
    # last day), never "ok".
    def observed(items: list[dict]) -> dict:
        if not items:
            return {"status": "not-verified",
                    "detail": f"receipts could not be looked for: {unlocated}" if unlocated
                    else "no fresh matching hook observation"}
        return {"status": "observed",
                "detail": "fired for the supplied session ID; that it is the current session is unverified"}

    def overflow() -> dict:
        exceeded = starts[-1].get("overflow") if starts else None
        if not isinstance(exceeded, bool):
            return {"status": "not-verified",
                    "detail": f"receipts could not be looked for: {unlocated}" if unlocated
                    else "no fresh matching SessionStart overflow observation"}
        return {"status": "over-limit" if exceeded else "within-limit",
                "detail": "the last SessionStart context for the supplied session ID "
                          + ("exceeded" if exceeded else "fit") + " the handler limit"}

    return {
        "experimental": True,
        "compatibility": _compatibility(adapter),
        "project_state": _project_state(project),
        "session_identity": {"status": "not-verified",
                             "detail": "caller-supplied ID is not independent current-session evidence"
                             if session_id else "supply --session-id to inspect receipts"},
        "receipts": {"status": "not-verified" if unlocated else "located",
                     "detail": unlocated or str(marker_path(project, session_id))},
        "hook_declaration": _hook_declaration(adapter),
        "registration": registration,
        "trust": trust,
        "session_start": observed(starts),
        "stop": observed(stops),
        "d9_overflow": overflow(),
        "observed_events": events,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session-id", help="hook-supplied session ID whose receipts to inspect")
    parser.add_argument("--plugin-data", help="the hooks' PLUGIN_DATA directory, which a shell "
                        "does not have; the session briefing prints this command with it filled in")
    parser.add_argument("--repo", type=Path, default=Path.cwd())
    args = parser.parse_args()
    if args.plugin_data:
        os.environ["PLUGIN_DATA"] = args.plugin_data
    print(json.dumps(diagnose(args.repo.resolve(), args.session_id,
                              Path(__file__).resolve().parent), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
