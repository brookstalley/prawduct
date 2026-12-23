#!/usr/bin/env python3
"""Observed-only diagnostics for the experimental Codex adapter."""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from observation import MAX_RECEIPT_AGE, marker_path, read_marker, unavailable_reason

PINNED_VERSION = "0.156.1"


def _version() -> dict:
    try:
        output = subprocess.check_output(["codex", "--version"], text=True,
                                         stderr=subprocess.DEVNULL, timeout=5).strip()
    except (OSError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        output = "unavailable"
    version = output.split()[-1] if output.split() else "unavailable"
    return {"status": "ok" if version == PINNED_VERSION else "not-verified",
            "detail": f"observed {output}; pinned fixture target {PINNED_VERSION}"}


def _hook_declaration(adapter: Path) -> dict:
    try:
        hooks = json.loads((adapter / "hooks" / "hooks.json").read_text())['hooks']
        expected = {"SessionStart": "session_start.py", "Stop": "stop.py"}
        valid = all(hooks[name][0]["hooks"][0]["command"] ==
                    f'python3 "${{PLUGIN_ROOT}}/{script}"' for name, script in expected.items())
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        valid = False
    return {"status": "ok" if valid else "not-verified",
            "detail": "local hooks.json declares expected adapter commands" if valid
            else "local hooks.json declaration unavailable or changed"}


def _now() -> datetime:
    """The instant receipts are aged against: the canonical plugin's one clock, so the suite's
    pin reaches it. The wall clock answers only where no canonical plugin (or no ``_entry``
    beside this file) can be found, since this diagnostic must still run on a broken install."""
    try:
        from _entry import canonical_plugin
        root = canonical_plugin()
        if root is not None:
            spec = importlib.util.spec_from_file_location("_doctor_clock", root / "lib" / "clock.py")
            clock = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(clock)
            return clock.now()
    except Exception:  # prawduct:allow prawduct/broad-except -- a diagnostic on a broken install reads the wall clock rather than fail on a canonical clock.py that will not load
        pass
    return datetime.now(timezone.utc)


def _fresh_events(marker: dict | None) -> list[dict]:
    if marker is None:
        return []
    fresh = []
    now = _now()
    for event in marker["events"]:
        if not isinstance(event, dict):
            continue
        try:
            observed = datetime.fromisoformat(event["observed_at"])
            if observed.tzinfo is not None and (timedelta(0) <=
                    now - observed <= MAX_RECEIPT_AGE):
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
        "session_identity": {"status": "not-verified",
                             "detail": "caller-supplied ID is not independent current-session evidence"
                             if session_id else "supply --session-id to inspect receipts"},
        "receipts": {"status": "not-verified" if unlocated else "located",
                     "detail": unlocated or str(marker_path(project, session_id))},
        "pinned_codex_version": _version(),
        "hook_declaration": _hook_declaration(adapter),
        "registration": {"status": "not-verified",
                         "detail": "no independent read-only Codex host registry receipt"},
        "trust": {"status": "not-verified", "detail": "no read-only Codex hook trust receipt"},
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
