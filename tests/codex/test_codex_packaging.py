"""What the Codex adapter distributes.

Codex copies the marketplace source directory into the plugin cache and has no
exclude list. ``adapters/codex/`` is that directory. These tests pin the
required surface, the top-level allowlist, the forbidden development paths,
and a byte-level check that nothing from ``plugin/`` was copied in.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ADAPTER = REPO / "adapters" / "codex"
PLUGIN = REPO / "plugin"
MARKETPLACE = REPO / ".agents" / "plugins" / "marketplace.json"

REQUIRED = [
    ".codex-plugin/plugin.json",
    "README.md",
    "_entry.py",
    "bin/doctor",
    "compatibility.json",
    "compatibility.py",
    "doctor.py",
    "hooks/hooks.json",
    "methodology.py",
    "observation.py",
    "session_start.py",
    "skills/methodology/SKILL.md",
    "stop.py",
]

ALLOWED_TOP_LEVEL = frozenset({
    ".codex-plugin",
    "README.md",
    "_entry.py",
    "bin",
    "compatibility.json",
    "compatibility.py",
    "doctor.py",
    "hooks",
    "methodology.py",
    "observation.py",
    "session_start.py",
    "skills",
    "stop.py",
})

# A name anywhere under the bundle. ``*.pyc`` is matched by suffix.
FORBIDDEN_PARTS = frozenset({
    ".prawduct",
    "documentation",
    "tests",
    "plugin",
    ".claude",
    ".claude-plugin",
    ".agents",
    ".github",
    "collector",
    "docker",
    "tools",
    "AGENTS.md",
    "CLAUDE.md",
    "pyproject.toml",
    "compatibility.schema.json",
    "__pycache__",
    ".venv",
})

FILE_LEAKS = (
    "AGENTS.md",
    "CLAUDE.md",
    "pyproject.toml",
    "compatibility.schema.json",
    "leaked.pyc",
)


def _source_path(source):
    """The relative directory a marketplace plugin entry copies."""
    if isinstance(source, str):
        return source
    if isinstance(source, dict):
        return source.get("path")
    return None


def _forbidden_reason(relative: str) -> str | None:
    """Why a bundle-relative path must not ship, or None when it may."""
    parts = relative.split("/")
    for part in parts:
        if part in FORBIDDEN_PARTS or part.endswith(".pyc"):
            return part
    return None


def _plugin_hashes() -> dict[str, list[str]]:
    """SHA-256 of every regular file under ``plugin/``."""
    found = {}
    for path in PLUGIN.rglob("*"):
        if not path.is_file() or path.is_symlink():
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        found.setdefault(digest, []).append(path.relative_to(PLUGIN).as_posix())
    return found


def bundle_problems(bundle: Path) -> list[str]:
    """Reasons ``bundle`` is not a shippable Codex adapter directory."""
    problems = []
    for rel in REQUIRED:
        if not (bundle / rel).is_file():
            problems.append(f"missing required {rel}")
    doctor = bundle / "bin" / "doctor"
    if doctor.is_file() and doctor.stat().st_mode & stat.S_IXUSR == 0:
        problems.append("bin/doctor is not executable")
    if bundle.is_dir():
        for child in bundle.iterdir():
            if child.name not in ALLOWED_TOP_LEVEL:
                problems.append(f"top-level {child.name} is outside ALLOWED_TOP_LEVEL")
    hashes = _plugin_hashes()
    for path in bundle.rglob("*"):
        relative = path.relative_to(bundle).as_posix()
        if path.is_symlink():
            problems.append(f"symlink {relative}")
            continue
        reason = _forbidden_reason(relative)
        if reason is not None and path.exists():
            problems.append(f"forbidden {reason} at {relative}")
        if path.is_file():
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            copied = hashes.get(digest)
            if copied:
                problems.append(f"{relative} copies plugin/{copied[0]}")
    return problems


def _copy_bundle(tmp_path: Path) -> Path:
    """A temp copy of the adapter tree for a negative case."""
    dest = tmp_path / "codex"
    shutil.copytree(
        ADAPTER, dest, symlinks=False,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    return dest


def test_codex_marketplace_points_only_at_the_adapter():
    """``.agents/plugins/marketplace.json`` publishes ``./adapters/codex`` and nothing else."""
    manifest = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    plugins = manifest["plugins"]
    assert manifest["name"] == "prawduct"
    assert len(plugins) == 1
    entry = plugins[0]
    assert entry["name"] == "prawduct-codex"
    source = entry["source"]
    if isinstance(source, dict):
        assert source.get("source") == "local"
    assert _source_path(source) == "./adapters/codex"
    assert "./plugin" not in json.dumps(source)


def test_claude_marketplace_stays_on_the_plugin_root():
    """The Claude marketplace still publishes only ``./plugin``."""
    manifest = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    sources = [plugin.get("source") for plugin in manifest["plugins"]]
    assert sources == ["./plugin"]


def test_release_train_name_and_version_agree():
    """Name and version match across the marketplace, plugin manifest, compatibility file, and ``plugin/VERSION``."""
    version = (PLUGIN / "VERSION").read_text(encoding="utf-8").strip()
    plugin_json = json.loads((ADAPTER / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
    compatibility = json.loads((ADAPTER / "compatibility.json").read_text(encoding="utf-8"))
    marketplace = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    entry = marketplace["plugins"][0]
    assert plugin_json["name"] == "prawduct-codex"
    assert entry["name"] == "prawduct-codex"
    assert plugin_json["version"] == version
    assert compatibility["prawduct_version"] == version
    if "version" in entry:
        assert entry["version"] == version


def _tracked(pathspec: str) -> set[str]:
    """Paths git would ship for ``pathspec``. A test run's bytecode is untracked."""
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z", "--", pathspec],
        capture_output=True, text=True, check=True,
    ).stdout
    return {item for item in out.split("\0") if item}


def _bytecode_problem(item: str) -> bool:
    """True when a bundle finding is about compiled bytecode."""
    return "__pycache__" in item or ".pyc" in item


def test_required_files_ship_and_doctor_is_executable():
    """The allowlist's required files are present and ``bin/doctor`` is executable.

    Untracked ``__pycache__`` from an interpreter that imported the adapter is
    ignored here. Tracked bytecode still fails, and the negative tests still
    reject a ``.pyc`` planted in a copy.
    """
    tracked = _tracked("adapters/codex")
    tracked_bytecode = [rel for rel in tracked if "__pycache__" in rel or rel.endswith(".pyc")]
    assert tracked_bytecode == []
    problems = [
        item for item in bundle_problems(ADAPTER)
        if tracked_bytecode or not _bytecode_problem(item)
    ]
    assert problems == []


def test_adapter_copies_no_plugin_bytes():
    """No file under the adapter has the same bytes as a file under ``plugin/``."""
    copied = [item for item in bundle_problems(ADAPTER) if " copies plugin/" in item]
    assert copied == []


@pytest.mark.parametrize("name", FILE_LEAKS)
def test_forbidden_file_fails(tmp_path, name):
    """Injecting a forbidden file into a copy makes the bundle check fail."""
    bundle = _copy_bundle(tmp_path)
    (bundle / name).write_text("not for the cache\n", encoding="utf-8")
    found = bundle_problems(bundle)
    assert any(name in item or name.removesuffix(".pyc") in item or "pyc" in item for item in found), found


@pytest.mark.parametrize("name", sorted(FORBIDDEN_PARTS - {"AGENTS.md", "CLAUDE.md", "pyproject.toml", "compatibility.schema.json"}))
def test_forbidden_directory_fails(tmp_path, name):
    """Injecting a forbidden directory into a copy makes the bundle check fail."""
    bundle = _copy_bundle(tmp_path)
    leaked = bundle / name
    leaked.mkdir()
    (leaked / "leaked.txt").write_text("not for the cache\n", encoding="utf-8")
    found = bundle_problems(bundle)
    assert any(name in item for item in found), found


def test_symlink_fails(tmp_path):
    """A symlink inside the bundle fails. Codex skips symlinks and then hashes reject them."""
    bundle = _copy_bundle(tmp_path)
    os.symlink(bundle / "README.md", bundle / "alias.md")
    found = bundle_problems(bundle)
    assert any("symlink" in item for item in found), found


def test_unknown_top_level_fails(tmp_path):
    """A new top-level name is refused until it is added to the allowlist."""
    bundle = _copy_bundle(tmp_path)
    (bundle / "NOTES.md").write_text("extra\n", encoding="utf-8")
    found = bundle_problems(bundle)
    assert any("ALLOWED_TOP_LEVEL" in item for item in found), found


def test_doctor_without_the_exec_bit_fails(tmp_path):
    """``bin/doctor`` has to stay executable in the shipped tree."""
    bundle = _copy_bundle(tmp_path)
    os.chmod(bundle / "bin" / "doctor", 0o644)
    found = bundle_problems(bundle)
    assert any("not executable" in item for item in found), found


def test_materialized_cache_obeys_the_same_boundary(tmp_path):
    """Install into an isolated Codex home and run the same checks on the cache.

    When the ``codex`` binary is absent, this skips with an R-12 reason. Every
    other test in this module still runs.
    """
    binary = os.environ.get("PRAWDUCT_CODEX_BIN") or shutil.which("codex")
    if not binary:
        pytest.skip(
            "R-12: codex binary is absent; the materialized cache check does not run"
        )
    manifest = json.loads(MARKETPLACE.read_text(encoding="utf-8"))
    home = tmp_path / "codex-home"
    home.mkdir()
    env = os.environ.copy()
    env["CODEX_HOME"] = str(home)
    add = subprocess.run(
        [binary, "plugin", "marketplace", "add", str(REPO), "--json"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120, check=False,
    )
    assert add.returncode == 0, add.stderr or add.stdout
    selector = f"{manifest['plugins'][0]['name']}@{manifest['name']}"
    install = subprocess.run(
        [binary, "plugin", "add", selector, "--json"],
        cwd=REPO, env=env, capture_output=True, text=True, timeout=120, check=False,
    )
    assert install.returncode == 0, install.stderr or install.stdout
    caches = list(home.rglob(".codex-plugin/plugin.json"))
    assert caches, f"no materialized plugin cache under {home}"
    bundle = caches[0].parent.parent
    assert bundle_problems(bundle) == []
