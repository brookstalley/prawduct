"""Tests for the v2.0.0 plugin package: manifest, hooks, banner, ping skill (Chunk 1).

These enforce the load-bearing invariants of the thin vertical slice:
  * plugin.json is valid and its ``version`` mirrors the VERSION file — the
    release model (design §5b) makes the version bump the release trigger, so
    plugin.json and VERSION must never drift.
  * hooks/hooks.json declares a SessionStart hook that runs the bundled banner
    via ${CLAUDE_PLUGIN_ROOT}.
  * hooks/banner.py reads the version from the bundled plugin.json and prints it
    (behavioral: the script is actually executed, not just inspected).
  * skills/ping/SKILL.md exists with a description so /prawduct:ping resolves.
"""
from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent / "plugin"
PLUGIN_MANIFEST = ROOT / ".claude-plugin" / "plugin.json"
HOOKS_JSON = ROOT / "hooks" / "hooks.json"
BANNER = ROOT / "hooks" / "banner.py"
PING_SKILL = ROOT / "skills" / "ping" / "SKILL.md"
ALL_SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))


def _env_without_plugin_root(**overrides):
    env = dict(os.environ)
    env.pop("CLAUDE_PLUGIN_ROOT", None)
    env.update(overrides)
    return env


@pytest.fixture(scope="module")
def manifest():
    return json.loads(PLUGIN_MANIFEST.read_text(encoding="utf-8"))


class TestPluginManifest:
    def test_manifest_is_valid_json_object(self, manifest):
        assert isinstance(manifest, dict)

    def test_name_is_prawduct(self, manifest):
        # Drives skill namespacing: /prawduct:*
        assert manifest["name"] == "prawduct"

    def test_version_mirrors_VERSION_file(self, manifest):
        version_file = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        assert manifest["version"] == version_file, (
            "plugin.json version must mirror VERSION — the release model "
            "(design §5b) makes the version bump the release trigger; drift "
            "would ship the wrong version or silently skip an update."
        )

    def test_every_declared_release_carrier_agrees(self, manifest):
        """Every carrier in ``release_version_files:`` holds the same version.

        The sibling above pins plugin.json against VERSION and stops there, so
        a bump that moved two of the three carriers left ``pyproject.toml``
        behind with a green suite. ``check_version_files`` is no help between
        releases: it compares against ``git show <tag>:…``, so it only ever
        runs after a tag exists.

        Derived from the declaration rather than a hand-kept list, so a carrier
        added to ``release_version_files:`` is covered the day it lands.

        What turns this red: any declared carrier disagreeing with VERSION, and
        a declaration that stops naming pyproject.toml or parses to nothing.
        What it cannot check: a carrier whose format this interpreter cannot
        read (a format it does not know) — those are named in `unreadable` below
        and the assertion requires at least one real comparison regardless.
        """
        from lib import release_verification as rv

        repo_root = ROOT.parent
        state = (repo_root / ".prawduct" / "project-state.yaml").read_text(encoding="utf-8")
        specs = rv._read_declaration(state)
        assert specs, (
            "release_version_files: must declare the version carriers — an empty "
            f"or unparseable declaration checks nothing (status: {rv.declaration_status(state)!r})"
        )
        declared = {spec.path for spec in specs}
        assert "pyproject.toml" in declared, (
            "pyproject.toml must stay a declared carrier — it is the one this "
            f"test exists for; declaration names {sorted(declared)}"
        )

        expected = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        compared: list[str] = []
        unreadable: list[str] = []
        for spec in specs:
            path = repo_root / spec.path
            assert path.exists(), f"declared carrier {spec.path} does not exist"
            read = rv._read_version(spec, path.read_text(encoding="utf-8"))
            if read.blocked:
                unreadable.append(f"{spec.path} ({read.problem})")
                continue
            assert read.value == expected, (
                f"{spec.path} declares {read.value!r} but plugin/VERSION is "
                f"{expected!r} — a bump must move every declared carrier together, "
                "or develop ships disagreeing versions until the cut"
            )
            compared.append(spec.path)

        assert len(compared) >= 2, (
            "this test compared fewer than two carriers, so it proved almost "
            f"nothing: compared={compared}, unreadable={unreadable}"
        )

    def test_version_is_semver(self, manifest):
        # Bare major.minor.patch, or the one permitted prerelease form: a
        # `-dev` / `-dev.N` suffix, which develop carries between releases so
        # the verdict cache's version key and the session banner distinguish a
        # prerelease plugin from the release it precedes. Releases stay bare
        # because the runbook's step 7 overwrites all three version files with
        # the bare number — that is the only PREVENTIVE control.
        # `check_version_files` compares against `git show <tag>:…`, so it runs
        # after the tag exists: it detects a `-dev` residue that shipped, it
        # cannot stop one.
        version = manifest["version"]
        base, dash, prerelease = version.partition("-")
        parts = base.split(".")
        assert len(parts) == 3 and all(p.isdigit() for p in parts), (
            f"version must be semver major.minor.patch, got {version!r}"
        )
        if dash:
            assert re.fullmatch(r"dev(\.\d+)?", prerelease), (
                f"the only permitted prerelease suffix is -dev or -dev.N, got {version!r}"
            )


class TestHooksJson:
    def test_hooks_json_valid(self):
        data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        assert "SessionStart" in data["hooks"]

    def test_sessionstart_runs_bundled_banner(self):
        data = json.loads(HOOKS_JSON.read_text(encoding="utf-8"))
        commands = [
            h["command"]
            for entry in data["hooks"]["SessionStart"]
            for h in entry["hooks"]
        ]
        assert any(
            "${CLAUDE_PLUGIN_ROOT}" in c and "banner.py" in c for c in commands
        ), "SessionStart must run the bundled banner via ${CLAUDE_PLUGIN_ROOT}"


def _banner_module():
    """`hooks/banner.py` loaded by path, so a test can call its `main` in this process."""
    loader = importlib.machinery.SourceFileLoader("prawduct_banner_manifest_test", str(BANNER))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class TestBanner:
    @pytest.fixture
    def banner(self, monkeypatch):
        """The banner with no project context (it writes no marker) and no provenance probe:
        which checkout is loaded is not what these tests ask, and the probe would run git in
        the plugin's own tree."""
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
        monkeypatch.delenv("CLAUDE_PLUGIN_ROOT", raising=False)
        module = _banner_module()
        monkeypatch.setattr(module, "checkout_provenance", lambda _root: "")
        return module

    def test_banner_prints_version_from_manifest(self, manifest, banner, monkeypatch, capsys):
        # Behavioral: run banner.py's main with CLAUDE_PLUGIN_ROOT set to the repo.
        monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(ROOT))
        assert banner.main() == 0
        assert manifest["version"] in capsys.readouterr().out

    @pytest.mark.uncacheable("its subject is the script run directly, as the host starts it")
    def test_banner_resolves_root_without_env(self):
        # No CLAUDE_PLUGIN_ROOT -> falls back to hooks/ parent (the repo root).
        result = subprocess.run(
            [sys.executable, str(BANNER)],
            capture_output=True,
            text=True,
            env=_env_without_plugin_root(),
        )
        assert result.returncode == 0
        assert "Prawduct v" in result.stdout

    def test_banner_fallback_root_is_the_plugin_tree(self, banner, capsys):
        assert banner.main() == 0
        assert "Prawduct v" in capsys.readouterr().out

    def test_banner_never_breaks_session_start(self, tmp_path, banner, monkeypatch):
        # Missing manifest under CLAUDE_PLUGIN_ROOT -> still exit 0.
        monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(tmp_path))
        assert banner.main() == 0


class TestPingSkill:
    def test_ping_skill_has_description_frontmatter(self):
        text = PING_SKILL.read_text(encoding="utf-8")
        assert text.startswith("---"), "SKILL.md must open with YAML frontmatter"
        front = text.split("---", 2)[1]
        assert "description:" in front, "plugin skill requires a description"


class TestAllPluginSkillFrontmatter:
    """Every plugin skill must carry *parseable* YAML frontmatter with a
    non-empty description — the loader silently drops ALL fields when the
    frontmatter fails to parse, so a skill with a broken header loads
    unusable. Regression guard for the Chunk-6 defect (discovery / planning /
    reflection had an unquoted ``: `` colon-space in the description scalar,
    which YAML reads as a nested mapping → parse error → empty metadata). It
    was invisible to the suite and only surfaced via ``claude plugin
    validate`` during the Chunk-11 dogfood; this test makes the loader's own
    parse a CI invariant.
    """

    def test_skills_directory_is_populated(self):
        names = {p.parent.name for p in ALL_SKILLS}
        # Core skills must be in scope of this guard. (The original trio the
        # Chunk-6 bug broke — discovery/planning/reflection delegators — was
        # folded into /prawduct:methodology by the prose-diet.)
        assert {"methodology", "critic", "backlog"} <= names

    @pytest.mark.parametrize("skill", ALL_SKILLS, ids=lambda p: p.parent.name)
    def test_frontmatter_parses_with_nonempty_description(self, skill):
        text = skill.read_text(encoding="utf-8")
        assert text.startswith("---"), f"{skill} must open with YAML frontmatter"
        parts = text.split("---", 2)
        assert len(parts) >= 3, f"{skill} frontmatter is not closed with ---"
        front = yaml.safe_load(parts[1])  # raises on the colon-space bug
        assert isinstance(front, dict), f"{skill} frontmatter is not a YAML mapping"
        desc = front.get("description")
        assert isinstance(desc, str) and desc.strip(), (
            f"{skill} frontmatter must declare a non-empty description"
        )
