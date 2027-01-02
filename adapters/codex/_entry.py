"""What every Codex entry point needs before the canonical plugin is importable.

Standard library only, and it must parse on the oldest `python3` a machine still
resolves: hooks start under a bare `python3`, before the floor check has run.
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

CANONICAL_ROOT_VAR = "PRAWDUCT_CANONICAL_PLUGIN_ROOT"
REQUIRED_FILES = (
    "lib/host.py", "hooks/banner.py", "hooks/digest.py",
    "bin/prawduct-hook", "methodology/session-digest.md",
)
CANONICAL_PROBLEM = ""

_SECTION_RE = re.compile(r"^\[(.+)\]$")
_KV_RE = re.compile(r'^([A-Za-z0-9_-]+)\s*=\s*(.+)$')


def _strip_toml_comment(line: str) -> str:
    """Drop an unquoted trailing '#' comment from one TOML line."""
    in_quote = ""
    escaped = False
    for index, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if in_quote == '"' and char == "\\":
            escaped = True
            continue
        if char in ('"', "'"):
            if not in_quote:
                in_quote = char
            elif in_quote == char:
                in_quote = ""
            continue
        if char == "#" and not in_quote:
            return line[:index].strip()
    return line.strip()


def _parse_toml_string(raw: str) -> str | None:
    """Decode one basic or literal TOML string scalar."""
    value = raw.strip()
    if len(value) >= 2 and value[0] == "'" and value[-1] == "'" and "'" not in value[1:-1]:
        return value[1:-1]
    if len(value) >= 2 and value[0] == '"' and value[-1] == '"':
        try:
            decoded = json.loads(value)
        except ValueError:
            return None
        return decoded if isinstance(decoded, str) else None
    return None


def _read_marketplace_entry(config_path: Path, marketplace: str) -> dict[str, str] | None:
    """Read ``[marketplaces.<marketplace>]`` from ``config.toml``.

    Uses stdlib ``tomllib`` on Python >= 3.11 and falls back to a strict
    line-oriented reader on Python 3.9/3.10 so ``ensure_floor()`` can locate
    the canonical ``plugin/bin/_python_floor.py`` before re-execing into 3.14.
    """
    try:
        import tomllib
    except ImportError:
        tomllib = None
    if tomllib is not None:
        with config_path.open("rb") as handle:
            config = tomllib.load(handle)
        marketplaces = config.get("marketplaces")
        if not isinstance(marketplaces, dict):
            return None
        entry = marketplaces.get(marketplace)
        return entry if isinstance(entry, dict) else None

    targets = {
        f"marketplaces.{marketplace}",
        f'marketplaces."{marketplace}"',
        f"marketplaces.'{marketplace}'",
    }
    in_section = False
    found: dict[str, str] = {}
    for raw_line in config_path.read_text(encoding="utf-8").splitlines():
        line = _strip_toml_comment(raw_line)
        if not line:
            continue
        section = _SECTION_RE.match(line)
        if section:
            in_section = section.group(1).strip() in targets
            continue
        if not in_section:
            continue
        pair = _KV_RE.match(line)
        if not pair:
            continue
        key, raw_value = pair.group(1), pair.group(2)
        if key in {"source_type", "source"}:
            parsed = _parse_toml_string(raw_value)
            if parsed is not None:
                found[key] = parsed
    return found or None


def _cache_location(adapter: Path | None = None) -> tuple[str, Path, Path] | None:
    """Return ``(marketplace, cache_root, codex_home)`` when ``adapter`` runs from Codex's cache.

    Derived structurally from ``<codex_home>/plugins/cache/<marketplace>/<plugin>/<version>``
    so this bootstrap module never reads host environment variables outside ``plugin/lib/host.py``.
    """
    target = (adapter or Path(__file__).resolve().parent).expanduser().resolve()
    if len(target.parents) < 5:
        return None
    if target.parents[2].name != "cache" or target.parents[3].name != "plugins":
        return None
    marketplace = target.parents[1].name
    if not marketplace:
        return None
    return marketplace, target.parents[2], target.parents[4]


def is_marketplace_install(adapter: Path | None = None) -> tuple[str, Path] | None:
    """Return ``(marketplace_name, cache_root)`` if ``adapter`` runs from Codex's plugin cache."""
    located = _cache_location(adapter)
    if located is None:
        return None
    return located[0], located[1]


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
    return _marketplace_plugin()


def _marketplace_plugin() -> Path | None:
    """Resolve and version-lock the marketplace snapshot for an installed adapter."""
    global CANONICAL_PROBLEM
    adapter = Path(__file__).resolve().parent
    located = _cache_location(adapter)
    if located is None:
        CANONICAL_PROBLEM = "Prawduct Codex plugin root unavailable: no adjacent or installed marketplace root was found; no session state changed."
        return None
    marketplace, _cache, home = located
    try:
        entry = _read_marketplace_entry(home / "config.toml", marketplace)
        if not isinstance(entry, dict):
            raise KeyError(marketplace)
        if entry.get("source_type") == "local":
            raw_source = entry["source"]
            if not isinstance(raw_source, str) or not raw_source.strip():
                raise ValueError("empty local marketplace source")
            source_root = Path(raw_source).expanduser()
            if not source_root.is_absolute():
                raise ValueError("local marketplace source must be absolute")
            root = source_root
        else:
            root = home / ".tmp" / "marketplaces" / marketplace
        root = root.resolve(strict=True) / "plugin"
        installed = json.loads((adapter / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        canonical_version = (root / "VERSION").read_text(encoding="utf-8").strip()
        installed_version = installed.get("version")
        if not isinstance(installed_version, str) or not installed_version.strip() or not canonical_version:
            raise ValueError("missing version metadata")
        installed_version = installed_version.strip()
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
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
