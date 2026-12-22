"""What every Codex entry point needs before the canonical plugin is importable.

Standard library only, and it must parse on the oldest `python3` a machine still
resolves: hooks start under a bare `python3`, before the floor check has run.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

CANONICAL_ROOT_VAR = "PRAWDUCT_CANONICAL_PLUGIN_ROOT"
REQUIRED_FILES = (
    "lib/host.py", "hooks/banner.py", "hooks/digest.py",
    "bin/prawduct-hook", "methodology/session-digest.md",
)


def canonical_plugin() -> Path | None:
    """Use an explicit installed root, or the adjacent source-checkout tree."""
    configured = os.environ.get(CANONICAL_ROOT_VAR)
    if configured is not None:
        if not configured.strip() or not Path(configured).is_absolute():
            return None
        candidate = Path(configured)
    else:
        candidate = Path(__file__).resolve().parents[2] / "plugin"
    try:
        root = candidate.resolve(strict=True)
        if root.is_dir() and all((root / name).is_file() for name in REQUIRED_FILES):
            return root
    except (OSError, RuntimeError):
        pass
    return None


def governed(directory: Path) -> bool:
    """Whether ``directory`` is in a checkout that uses Prawduct.

    Read from the filesystem alone, because it decides what a hook does when the
    canonical plugin, and so its project resolution, is what failed.
    """
    for candidate in (directory, *directory.parents):
        if (candidate / ".git").exists():
            return (candidate / ".prawduct").is_dir()
    return (directory / ".prawduct").is_dir()


def ensure_floor(entry: str) -> None:
    """Re-run ``entry`` under a Python the canonical plugin supports, or exit
    with the floor's own message. Call it before stdin is read."""
    root = canonical_plugin()
    if root is None:
        return
    sys.path.insert(0, str(root / "bin"))
    try:
        import _python_floor
    except ImportError:
        return  # An incomplete plugin: the entry point reports what it is missing.
    finally:
        del sys.path[0]
    _python_floor.ensure(entry)
