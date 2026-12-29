#!/usr/bin/env python3
"""Experimental Codex SessionStart bridge into the canonical Prawduct plugin.

The adapter owns registration and dispatch only. All governance text and state
transitions remain in the canonical ``plugin/`` tree.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import _entry
from _entry import canonical_plugin, ensure_floor, governed
from compatibility import evaluate, read_codex_version

CONTEXT_LIMIT = 5000
EXPERIMENTAL = "Prawduct experimental Codex Phase 1 SessionStart briefing."
REFUSAL = "Prawduct experimental Codex SessionStart refused: missing or unverified source; no session state changed."
UNAVAILABLE = ("Prawduct experimental Codex SessionStart unavailable: canonical "
               "plugin root missing or invalid. Set PRAWDUCT_CANONICAL_PLUGIN_ROOT "
               "to the absolute path of Prawduct's plugin/ directory; no session state changed.")


def _fail(reason: str) -> int:
    """Fail the hook with ``reason`` in a governed project; stay silent elsewhere."""
    if not governed(Path.cwd()):
        return 0
    print(reason, file=sys.stderr)
    return 1


def _run(path: Path, args: list[str], project: Path, env: dict) -> tuple[str, str]:
    """One canonical script's ``(output, notice)``. A script that fails costs its
    own part of the briefing, never the parts after it."""
    try:
        result = subprocess.run(
            [sys.executable, str(path), *args], cwd=project, env=env,
            capture_output=True, text=True, timeout=120, check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return "", f"Prawduct experimental SessionStart: {path.name} did not finish: {type(exc).__name__}: {exc}"
    if result.returncode:
        return "", f"Prawduct experimental SessionStart: {path.name} exited {result.returncode}: {result.stderr.strip()}"
    return result.stdout.strip(), result.stderr.strip()


def _digest_text(output: str) -> str:
    if not output:
        return ""
    try:
        return json.loads(output)["hookSpecificOutput"]["additionalContext"]
    except (ValueError, KeyError, TypeError):
        return "Prawduct experimental SessionStart: digest response could not be read."


def _core_learnings(project: Path) -> str:
    core = project / ".claude" / "rules" / "learnings" / "core.md"
    if not core.is_file():
        return ""
    try:
        return "Prawduct core learnings:\n" + core.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return f"Prawduct experimental SessionStart: core learnings could not be read: {type(exc).__name__}: {exc}"


def _doctor_command(session_id: str) -> str:
    """The doctor command for this session. A shell has neither the session ID
    nor the hook's PLUGIN_DATA, so the hook, which has both, prints it."""
    doctor = Path(__file__).resolve().parent / "bin" / "doctor"
    return "Prawduct Codex doctor: " + shlex.join([
        str(doctor), "--session-id", session_id, "--plugin-data", os.environ["PLUGIN_DATA"]])


def _context(parts: list[str]) -> str:
    text = "\n\n".join(part for part in parts if part)
    # Codex's handler threshold is approximate tokens. Four characters per
    # token is a conservative local signal, not a promise of host tokenization.
    if len(text) // 4 > CONTEXT_LIMIT:
        return ("Prawduct experimental Codex SessionStart context exceeds the "
                "5000-token handler limit; read the full briefing from Prawduct state.\n" + text)
    return text


def main() -> int:
    plugin = canonical_plugin()
    if plugin is None:
        # The host seam is unavailable, so fail the hook with a readable
        # diagnostic. No canonical script or state write has run.
        return _fail(_entry.CANONICAL_PROBLEM or UNAVAILABLE)
    sys.path.insert(0, str(plugin))
    from lib import host
    from lib.gitstate import resolve_project_dir
    from observation import record, unavailable_reason

    os.environ[host.HOST_VARIABLE] = "codex"
    try:
        raw = json.load(sys.stdin)
    except (ValueError, OSError):
        raw = {}
    event = host.read_event("session_start", raw)
    cwd = event.cwd or os.getcwd()
    project = resolve_project_dir(cwd, Path(cwd))
    if not (project / ".prawduct").is_dir():
        return 0
    if event.session_boundary is None:
        host.emit_session_context(f"{EXPERIMENTAL}\n{REFUSAL}")
        return 0
    if not event.cwd:
        host.emit_session_context(f"{EXPERIMENTAL}\nPrawduct SessionStart refused: missing cwd.")
        return 0

    prawduct_version = "unknown"
    try:
        prawduct_version = (plugin / "VERSION").read_text(encoding="utf-8").strip()
        manifest = (Path(__file__).resolve().parent / "compatibility.json").read_text(encoding="utf-8")
        compatibility = evaluate(manifest, prawduct_version, read_codex_version())
    except (OSError, UnicodeDecodeError) as exc:
        compatibility = {"status": "incompatible", "message":
                         f"Prawduct {prawduct_version} compatibility data is unavailable; observed Codex unavailable ({type(exc).__name__})."}
    if compatibility["status"] == "incompatible":
        message = compatibility["message"]
        print(message, file=sys.stderr)
        print(json.dumps({"continue": False, "stopReason": message}))
        return 0

    env = os.environ.copy()
    env[host._CODEX_PROJECT_DIR_VAR] = str(project)
    parts = [EXPERIMENTAL]
    if compatibility["status"] == "warn":
        parts.append("WARNING: " + compatibility["message"])
    for script, args in (
        (plugin / "hooks" / "banner.py", []),
        (plugin / "hooks" / "digest.py", []),
        (plugin / "bin" / "prawduct-hook", ["clear", "--session-start"] + ([] if event.session_boundary else ["--brief-only"])),
    ):
        output, errors = _run(script, args, project, env)
        # stderr notices that Claude shows in its terminal must be visible to
        # the Codex model. Place them before the briefing from this command.
        if errors:
            parts.append(errors)
        if output:
            parts.append(_digest_text(output) if script.name == "digest.py" else output)
    parts.append(_core_learnings(project))
    unrecorded = unavailable_reason(project, event.session_id)
    parts.append(f"Prawduct Codex doctor: no hook receipts this session: {unrecorded}"
                 if unrecorded else _doctor_command(event.session_id))
    context = _context(parts)
    failed = record(project, event, source=event.source,
                    overflow=context.startswith("Prawduct experimental Codex SessionStart context exceeds"))
    if failed:
        print(f"Prawduct experimental Codex SessionStart: no receipt written: {failed}", file=sys.stderr)
    host.emit_session_context(context)
    return 0


if __name__ == "__main__":
    try:
        ensure_floor(__file__)
        sys.exit(main())
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- the hook's floor: every unhandled error is attributed, never a traceback
        sys.exit(_fail(f"Prawduct experimental Codex SessionStart entry error: {type(exc).__name__}: {exc}"))
