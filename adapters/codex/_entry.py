"""What every Codex entry point needs before the canonical plugin is importable.

Standard library only, and it must parse on the oldest `python3` a machine still
resolves: hooks start under a bare `python3`, before the floor check has run.
"""

from __future__ import annotations

import os
import json
import sys
from pathlib import Path

CANONICAL_ROOT_VAR = "PRAWDUCT_CANONICAL_PLUGIN_ROOT"
REQUIRED_FILES = (
    "lib/host.py", "hooks/banner.py", "hooks/digest.py",
    "bin/prawduct-hook", "methodology/session-digest.md",
)
CANONICAL_PROBLEM = ""


def canonical_plugin() -> Path | None:
    """Resolve an explicit, source-checkout, or Codex marketplace plugin root."""
    global CANONICAL_PROBLEM
    CANONICAL_PROBLEM = ""
    configured = os.environ.get(CANONICAL_ROOT_VAR)
    if configured is not None:
        if not configured.strip() or not Path(configured).is_absolute():
            CANONICAL_PROBLEM = "Prawduct PRAWDUCT_CANONICAL_PLUGIN_ROOT must be an absolute path; no session state changed."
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
    if configured is not None:
        CANONICAL_PROBLEM = f"Prawduct configured canonical plugin root is unavailable or incomplete: {candidate}; no session state changed."
        return None
    if candidate.is_dir() and all((candidate / name).is_file() for name in REQUIRED_FILES):
        return candidate.resolve()
    return _marketplace_plugin()


def _marketplace_plugin() -> Path | None:
    """Resolve and version-lock the marketplace snapshot for an installed adapter."""
    global CANONICAL_PROBLEM
    adapter = Path(__file__).resolve().parent
    home = Path(os.environ.get("CODEX_HOME", str(Path.home() / ".codex"))).expanduser().resolve()
    cache = home / "plugins" / "cache"
    try:
        relative = adapter.relative_to(cache)
    except ValueError:
        CANONICAL_PROBLEM = "Prawduct Codex plugin root unavailable: no adjacent or installed marketplace root was found; no session state changed."
        return None
    if len(relative.parts) < 3:
        CANONICAL_PROBLEM = "Installed Codex adapter path does not identify a marketplace."
        return None
    marketplace = relative.parts[0]
    try:
        import tomllib
        with (home / "config.toml").open("rb") as handle:
            config = tomllib.load(handle)
        entry = config["marketplaces"][marketplace]
        if entry.get("source_type") == "local":
            root = Path(entry["source"]).expanduser()
        else:
            root = home / ".tmp" / "marketplaces" / marketplace
        root = root.resolve(strict=True) / "plugin"
        installed = json.loads((adapter / ".codex-plugin" / "plugin.json").read_text())
        canonical_version = (root / "VERSION").read_text(encoding="utf-8").strip()
        installed_version = installed["version"]
    except (ImportError, OSError, ValueError, KeyError, TypeError, AttributeError):
        CANONICAL_PROBLEM = "Installed Codex marketplace snapshot or version metadata is unavailable."
        return None
    if installed_version != canonical_version:
        CANONICAL_PROBLEM = (
            f"Prawduct Codex adapter version {installed_version} does not match canonical plugin "
            f"version {canonical_version}; run codex plugin marketplace upgrade {marketplace}."
        )
        return None
    if not all((root / name).is_file() for name in REQUIRED_FILES):
        CANONICAL_PROBLEM = "Configured Codex marketplace plugin root is incomplete."
        return None
    return root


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
