#!/usr/bin/env python3
"""Experimental Codex Stop bridge into the canonical Prawduct hook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import _entry
from _entry import canonical_plugin, ensure_floor, governed
from compatibility import evaluate, read_codex_version


def _fail(reason: str, project: Path | None = None) -> int:
    """Block a governed project's Stop with ``reason``; let any other through.

    Uses no canonical code: a broken canonical plugin is one of its callers.
    """
    if not governed(project or Path.cwd()):
        return 0
    sys.stderr.write(reason.rstrip("\n") + "\n")
    return 2


def main() -> int:
    from session_start import UNAVAILABLE

    plugin = canonical_plugin()
    if plugin is None:
        return _fail(_entry.CANONICAL_PROBLEM or UNAVAILABLE.replace("SessionStart", "Stop"))
    sys.path.insert(0, str(plugin))
    from lib import host
    from lib.gitstate import resolve_project_dir
    from observation import record

    os.environ[host.HOST_VARIABLE] = "codex"
    try:
        raw = json.load(sys.stdin)
    except (ValueError, OSError):
        raw = {}
    event = host.read_event("stop", raw)
    cwd = event.cwd or os.getcwd()
    project = resolve_project_dir(cwd, Path(cwd))
    if not (project / ".prawduct").is_dir():
        return 0
    try:
        manifest = (Path(__file__).resolve().parent / "compatibility.json").read_text(encoding="utf-8")
        prawduct_version = (plugin / "VERSION").read_text(encoding="utf-8").strip()
        compatibility = evaluate(manifest, prawduct_version, read_codex_version())
    except (OSError, UnicodeDecodeError) as exc:
        compatibility = {"status": "incompatible", "message":
                         f"Prawduct compatibility data is unavailable; observed Codex unavailable ({type(exc).__name__})."}
    if compatibility["status"] == "incompatible":
        return _fail(compatibility["message"], project)
    env = os.environ.copy()
    env[host._CODEX_PROJECT_DIR_VAR] = str(project)
    unrecorded = record(project, event)
    try:
        result = subprocess.run(
            [sys.executable, str(plugin / "bin" / "prawduct-hook"), "stop"],
            input=json.dumps(raw), capture_output=True, text=True,
            cwd=project, env=env, timeout=120, check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return _fail(
            f"Prawduct experimental Codex Stop entry error: {type(exc).__name__}: {exc}\n"
            + "\n".join(host.codex_stop_coverage()), project,
        )
    if result.returncode == 0:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
        if unrecorded:
            print(f"Prawduct experimental Codex Stop: no receipt written: {unrecorded}", file=sys.stderr)
        return 0
    if result.returncode == 2:
        return _fail(result.stderr, project)
    return _fail(
        f"Prawduct experimental Codex Stop core exited {result.returncode}: "
        f"{result.stderr.strip() or 'no diagnostic'}\n"
        + "\n".join(host.codex_stop_coverage()), project,
    )


if __name__ == "__main__":
    try:
        ensure_floor(__file__)
        sys.exit(main())
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- the hook's floor: Codex runs on past a hook that crashes, so every error must become an attributed block
        sys.exit(_fail(f"Prawduct experimental Codex Stop entry error: {type(exc).__name__}: {exc}"))
