#!/usr/bin/env python3
"""Observed-only diagnostics for the experimental Codex adapter."""

from __future__ import annotations

import argparse
import json
import os
import selectors
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path

from compatibility import codex_bin, evaluate, read_codex_version
from observation import MAX_RECEIPT_AGE, marker_path, now, read_marker, unavailable_reason

def _hook_declaration(adapter: Path) -> dict:
    """Return the expected Codex event names from the active declaration."""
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


def _host_state(adapter: Path, project: Path) -> tuple[dict, dict]:
    """Return registration and trust only from independent Codex host receipts."""
    declaration = _hook_declaration(adapter)
    if declaration["status"] != "ok":
        unavailable = {"status": "not-verified", "detail": declaration["detail"]}
        return unavailable, unavailable
    plugins = _json_command(["plugin", "list", "--json"])
    marketplaces = _json_command(["plugin", "marketplace", "list", "--json"])
    hooks_result = _app_server_hooks(project)
    if not (plugins and marketplaces and hooks_result):
        unavailable = {"status": "not-verified", "detail": "Codex plugin or app-server receipt unavailable"}
        return unavailable, unavailable
    installed = plugins.get("installed", [])
    market_list = marketplaces.get("marketplaces", [])
    plugin_record = next((item for item in installed if isinstance(item, dict)
                          and item.get("id", item.get("name")) == "prawduct-codex@prawduct"), None)
    market_record = next((item for item in market_list if isinstance(item, dict)
                          and item.get("name") == "prawduct"), None)
    handlers = hooks_result.get("hooks", [])
    if not isinstance(handlers, list):
        handlers = []
    expected = declaration["expected"]
    matched = []
    for spec in expected:
        choices = [item for item in handlers if isinstance(item, dict)
                   and item.get("event", item.get("eventName", item.get("hookEvent"))) == spec["event"]
                   and item.get("pluginId") == "prawduct-codex@prawduct"]
        matched.extend(choices)
    source = plugin_record.get("source") if isinstance(plugin_record, dict) else None
    source_path = source.get("path") if isinstance(source, dict) else None
    marketplace_root = market_record.get("root") if isinstance(market_record, dict) else None
    try:
        source_ok = (Path(source_path).expanduser().resolve() ==
                     (Path(marketplace_root).expanduser().resolve() / "adapters" / "codex"))
    except (OSError, TypeError, ValueError):
        source_ok = False
    hook_paths = [item.get("sourcePath") for item in matched]
    cache_root = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser().resolve() / "plugins" / "cache"
    try:
        hook_paths_ok = (len(hook_paths) == len(expected)
                         and all(path and Path(path).expanduser().resolve().is_relative_to(cache_root)
                                 and Path(path).name == "hooks.json" for path in hook_paths))
    except (OSError, TypeError, ValueError):
        hook_paths_ok = False
    complete = (plugin_record is not None and market_record is not None
                and plugin_record.get("installed", True) is True
                and plugin_record.get("enabled", True) is True
                and len(matched) == len(expected)
                and all(item.get("enabled") is True for item in matched)
                and source_ok and hook_paths_ok)
    if complete:
        registration = {"status": "observed", "detail": "Codex reports the plugin and every declared handler",
                        "source_path": source_path, "marketplace_root": marketplace_root,
                        "hook_source_paths": hook_paths}
    else:
        registration = {"status": "not-verified", "detail": "Codex receipts do not match every declared adapter handler"}
    trusted = bool(matched) and len(matched) == len(expected) and all(
        item.get("trustStatus") in {"trusted", "managed"} for item in matched)
    trust = {"status": "observed" if trusted else "not-verified",
             "detail": "all declared handlers are trusted or managed" if trusted
             else "use Codex /hooks to review untrusted or modified handlers"}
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
