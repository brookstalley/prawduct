#!/usr/bin/env python3
"""Experimental Codex Stop bridge into the canonical Prawduct hook."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path


def _governed(directory: Path) -> bool:
    """Whether ``directory`` is in a checkout that uses Prawduct.

    Read from the filesystem alone, because it decides what a Stop does when the
    canonical plugin, and so its project resolution, is what failed.
    """
    for candidate in (directory, *directory.parents):
        if (candidate / ".git").exists():
            return (candidate / ".prawduct").is_dir()
    return (directory / ".prawduct").is_dir()


def _fail(reason: str, project: Path | None = None) -> int:
    """Block a governed project's Stop with ``reason``; let any other through.

    Uses no canonical code: a broken canonical plugin is one of its callers.
    """
    if not _governed(project or Path.cwd()):
        return 0
    sys.stderr.write(reason.rstrip("\n") + "\n")
    return 2


def main() -> int:
    from session_start import PLUGIN, UNAVAILABLE

    if PLUGIN is None:
        return _fail(UNAVAILABLE.replace("SessionStart", "Stop"))
    from lib import host
    from observation import record

    os.environ[host.HOST_VARIABLE] = "codex"
    try:
        raw = json.load(sys.stdin)
    except (ValueError, OSError):
        raw = {}
    event = host.read_event("stop", raw)
    project = Path(event.cwd or os.getcwd()).resolve()
    env = os.environ.copy()
    env[host._CODEX_PROJECT_DIR_VAR] = str(project)
    try:
        result = subprocess.run(
            [sys.executable, str(PLUGIN / "bin" / "prawduct-hook"), "stop"],
            input=json.dumps(raw), capture_output=True, text=True,
            cwd=project, env=env, timeout=120, check=False,
        )
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        record(project, event)
        return _fail(
            f"Prawduct experimental Codex Stop entry error: {type(exc).__name__}: {exc}\n"
            + "\n".join(host.codex_stop_coverage()), project,
        )
    record(project, event)
    if result.returncode == 0:
        sys.stdout.write(result.stdout)
        sys.stderr.write(result.stderr)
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
        sys.exit(main())
    except Exception as exc:  # prawduct:allow prawduct/broad-except -- the hook's floor: Codex runs on past a hook that crashes, so every error must become an attributed block
        sys.exit(_fail(f"Prawduct experimental Codex Stop entry error: {type(exc).__name__}: {exc}"))
