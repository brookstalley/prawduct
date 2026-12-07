"""Tests for the v2.0.0 version-delta banner + new-gate attribution (Chunk 7).

The banner is the *safety net* for always-latest distribution (design §5/§5a):
because the plugin auto-updates, every version move must be VISIBLE.

  * **Unit** — the pure parse/range/render helpers in hooks/banner.py against the
    real bundled CHANGELOG.md + hooks/gates.json, plus synthetic inputs for the
    range math (highlights and new-gate selection over (last, current]).
  * **Behavioral** — banner.py's main() run in-process with CLAUDE_PLUGIN_ROOT +
    CLAUDE_PROJECT_DIR: first run records the marker quietly, an unchanged
    version stays quiet, a bumped version prints `vX → vY` + a highlight and
    advances the marker, and the ONLY thing written is the gitignored marker
    under .prawduct/ (the §2 write-isolation + no-noise guarantee).
  * **Attribution** — the Stop hook's blocking messages name the version + gate
    (design §5a), via helpers imported from bin/prawduct-hook.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from importlib.machinery import SourceFileLoader
from pathlib import Path

import pytest

from _hook_inproc import STRIPPED_ENV

ROOT = Path(__file__).resolve().parent.parent / "plugin"
BANNER = ROOT / "hooks" / "banner.py"
GATES_JSON = ROOT / "hooks" / "gates.json"
CHANGELOG = ROOT / "CHANGELOG.md"
HOOK = ROOT / "bin" / "prawduct-hook"
PLUGIN_VERSION = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())["version"]


def _changelog_problem(version: str, changelog: str, banner) -> str | None:
    """Why ``changelog`` does not fit plugin ``version``, else ``None`` (CD15)."""
    if "-" not in version:
        pairs = dict(_parse_text(banner, changelog))
        if version not in pairs:
            return f"CHANGELOG.md must carry the released version {version}"
        if not pairs[version]:
            return f"the {version} section's headline must be non-empty"
        return None
    # The cut's own heading recogniser, so this test and the cut agree on what
    # a version heading is (three- and four-part versions alike).
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from lib import consumer_digest

    base = version.split("-", 1)[0]
    for line in changelog.splitlines():
        found = consumer_digest.heading_version(line)
        if found is not None and found.split("-", 1)[0] == base:
            return (
                f"prerelease {version} must have no section for {base} (found {line!r}): the cut writes "
                "the release's section itself and refuses release-in-changelog while one exists"
            )
    return None


def _parse_text(banner, changelog: str):
    """``banner.parse_changelog`` over text rather than a plugin root."""
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        Path(tmp, "CHANGELOG.md").write_text(changelog, encoding="utf-8")
        return banner.parse_changelog(Path(tmp))


@pytest.fixture(scope="module")
def banner():
    """Import hooks/banner.py as a module (its main() runs only under __main__)."""
    spec = importlib.util.spec_from_file_location("prawduct_banner", BANNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def hook_mod():
    """Import bin/prawduct-hook (no .py extension) for its attribution helpers."""
    loader = SourceFileLoader("prawduct_hook_under_test", str(HOOK))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def _banner_inproc(overlay: dict[str, str]) -> subprocess.CompletedProcess:
    """`hooks/banner.py` run in this process as `python3 banner.py` would run it: a fresh module,
    ``overlay`` over this process's environment (less the host's ambient variables and the
    project dir, which the overlay alone names), the streams captured, `main()`'s return the
    exit status."""
    spec = importlib.util.spec_from_file_location("prawduct_banner_run", BANNER)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    saved = dict(os.environ)
    out, err = io.StringIO(), io.StringIO()
    try:
        for name in STRIPPED_ENV | {"CLAUDE_PROJECT_DIR"}:
            os.environ.pop(name, None)
        os.environ.update(overlay)
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = mod.main()
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return subprocess.CompletedProcess([str(BANNER)], code, out.getvalue(), err.getvalue())


def _run_banner(plugin_root: Path, project_dir: Path | None) -> subprocess.CompletedProcess:
    """The banner for ``plugin_root``. This checkout's own `plugin/` is copied (manifest,
    changelog, gates) outside any repository first: the banner probes a local checkout's git
    for its provenance segment, and these tests are about the version line and the marker."""
    with tempfile.TemporaryDirectory() as tmp:
        if plugin_root == ROOT:
            copy = Path(tmp) / "plugin"
            (copy / "hooks").mkdir(parents=True)
            shutil.copytree(ROOT / ".claude-plugin", copy / ".claude-plugin")
            shutil.copy2(CHANGELOG, copy / "CHANGELOG.md")
            shutil.copy2(GATES_JSON, copy / "hooks" / "gates.json")
            plugin_root = copy
        env = {"CLAUDE_PLUGIN_ROOT": str(plugin_root), "PYTHONDONTWRITEBYTECODE": "1"}
        if project_dir is not None:
            env["CLAUDE_PROJECT_DIR"] = str(project_dir)
        return _banner_inproc(env)


def _repo(tmp_path: Path) -> Path:
    prawduct = tmp_path / ".prawduct"
    prawduct.mkdir()
    return prawduct


# =============================================================================
# Bundled data — CHANGELOG.md + gates.json are well-formed
# =============================================================================


class TestBundledData:
    def test_changelog_matches_the_current_version(self, banner):
        """A released version has its section and headline; a prerelease has none.

        Renegotiated with #733's release-file model (CD15), not relaxed. The cut
        now writes a release's section itself, as a new section, and refuses
        `release-in-changelog` while one already names the release. So `develop`
        carries no open `## vX.Y.Z-dev` section: the pending notes live in
        `.prawduct/changes/` and the headline in `.prawduct/release-headline.md`.
        What still holds, unchanged, is that a released version's section
        exists with a headline the banner can show. What is new is that a
        prerelease must NOT have one. A leftover `-dev` section would ship in the
        released changelog beside the section the cut writes, and a hand-written
        final `## vX.Y.Z` section would make the cut refuse `release-in-changelog`.
        """
        problem = _changelog_problem(PLUGIN_VERSION, CHANGELOG.read_text(encoding="utf-8"), banner)
        assert problem is None, problem

    @pytest.mark.parametrize(
        ("version", "changelog", "bad"),
        [
            ("3.8.0", "# C\n\n## v3.8.0\n\nHeadline.\n\n## v3.7.2\n\nOld.\n", False),
            ("3.8.0", "# C\n\n## v3.7.2\n\nOld.\n", True),                       # released, no section
            ("3.8.0", "# C\n\n## v3.8.0\n\n## v3.7.2\n\nOld.\n", True),        # released, no headline
            ("3.8.0-dev", "# C\n\n## v3.7.2\n\nOld.\n", False),
            ("3.8.0-dev.2", "# C\n\n## v3.8.0-dev.2\n\nRolling.\n\n## v3.7.2\n", True),  # leftover open section
            ("3.8.0-dev", "# C\n\n## v3.8.0\n\nToo early.\n\n## v3.7.2\n", True),        # final section before the cut
            ("3.7.1.1-dev", "# C\n\n## v3.7.1.1-dev\n\nRolling.\n\n## v3.7.1\n", True),  # four-part leftover
            ("3.7.1.1-dev", "# C\n\n## v3.7.1\n\nOld.\n", False),                          # its base's parent is history
        ],
    )
    def test_the_contract_both_ways(self, banner, version, changelog, bad):
        assert (_changelog_problem(version, changelog, banner) is not None) is bad

    def test_gates_json_well_formed(self):
        data = json.loads(GATES_JSON.read_text())
        gates = data["gates"]
        assert {g["id"] for g in gates} >= {"reflection", "critic"}
        # The PR-review gate left with the PR reviewer (#1129); an entry would
        # attribute blocks to a gate that can no longer fire.
        assert "pr" not in {g["id"] for g in gates}
        # #301 retired the trivial gate; a registry entry would announce and
        # attribute a gate that can no longer fire.
        assert "trivial" not in {g["id"] for g in gates}
        for g in gates:
            assert g["name"] and g["since"] and g["summary"]
            parts = g["since"].split(".")
            assert len(parts) == 3 and all(p.isdigit() for p in parts), g

    def test_parse_gates_reads_registry(self, banner):
        ids = {g["id"] for g in banner.parse_gates(ROOT)}
        assert {"reflection", "critic"} <= ids


# =============================================================================
# Unit — version math, highlight + new-gate range selection
# =============================================================================


class TestVersionMath:
    def test_version_tuple_orders(self, banner):
        assert banner.version_tuple("1.8.0") < banner.version_tuple("1.8.1")
        assert banner.version_tuple("1.8.1") < banner.version_tuple("2.0.0")
        assert banner.version_tuple("garbage") == (-1,)  # sorts below everything

    def test_version_tuple_orders_a_dev_prerelease(self, banner):
        """`develop` carries `X.Y.Z-dev`; the cut promotes it to `X.Y.Z`.

        Asserted directly because nothing else does: no other test parses a
        `-dev` version through the banner. Coverage that came incidentally from
        the live manifest's version would **evaporate at every release cut**,
        when the version is bare again, so the released plugin would ship this
        branch untested by construction. That is exactly backwards from what the
        suffix is for.

        Both directions, and the trailing sentinel is the reason both are needed:
        before it, any prerelease collapsed to the malformed `(-1,)`, which sorts
        below every real version, so a consumer moving onto `-dev` read as having
        moved BACKWARDS — no update banner and an empty highlight range.
        """
        assert banner.version_tuple("3.4.0-dev") < banner.version_tuple("3.4.0")
        assert banner.version_tuple("3.3.4") < banner.version_tuple("3.4.0-dev")
        assert banner.version_tuple("3.4.0-dev") != (-1,), (
            "a permitted prerelease collapsed to the malformed sentinel — it "
            "would sort below every real version and suppress its own banner"
        )

    def test_version_tuple_ranks_successive_dev_pushes(self, banner):
        """`-dev.N` is what makes a develop-pinned consumer see each push.

        `version` is the update cache key, so a static `-dev` resolves once and
        then freezes; `-dev.N` is the increment that unfreezes it. The ordering
        has to be numeric, not lexical, or `-dev.10` sorts below `-dev.2` and the
        tenth push reads as a downgrade.
        """
        assert banner.version_tuple("3.4.0-dev") < banner.version_tuple("3.4.0-dev.1")
        assert banner.version_tuple("3.4.0-dev.2") < banner.version_tuple("3.4.0-dev.10")
        assert banner.version_tuple("3.4.0-dev.10") < banner.version_tuple("3.4.0")

    def test_version_tuple_refuses_an_unpermitted_prerelease(self, banner):
        """`-dev`/`-dev.N` are the ONLY suffixes this project permits.

        The discriminating half of the pair above: widening the parser to any
        semver prerelease would silently admit `-rc.1` or `-alpha`, which
        `test_version_is_semver` rejects, so the banner and the manifest guard
        would disagree about what a legal version is. Refusing here keeps them
        answering the same question.
        """
        for rejected in ("3.4.0-rc.1", "3.4.0-alpha", "3.4.0-devel", "3.4.0-dev.x"):
            assert banner.version_tuple(rejected) == (-1,), (
                f"{rejected!r} parsed as a version — the banner now admits a "
                "suffix test_version_is_semver refuses"
            )

    def test_changelog_headings_keep_the_dev_suffix(self, banner):
        """The section key must equal the manifest string exactly.

        A pattern capturing only the numeric core files `## v3.4.0-dev` under
        `3.4.0`, so the lookup for the RUNNING version misses its own entry and
        the banner renders a version move with no highlights — the one case the
        changelog exists to serve.

        Driven against the pattern with synthetic headings so it keeps testing
        the rule after this repo's own CHANGELOG stops carrying a prerelease.
        """
        for heading, expected in (
            ("## v3.4.0-dev", "3.4.0-dev"),
            ("## v3.4.0-dev.2", "3.4.0-dev.2"),
            ("## v3.4.0", "3.4.0"),
        ):
            m = banner._SEMVER_HEADER.match(heading)
            assert m, f"{heading!r} is no longer recognized as a version section"
            assert m.group(1) == expected, (
                f"{heading!r} keyed its section under {m.group(1)!r} — the "
                "manifest string and the changelog key must be the same string"
            )

    def test_a_dev_consumer_gets_the_prerelease_highlight(self, banner):
        """The whole point, end to end: crossing onto `-dev` shows its notes, and
        crossing `-dev` → release shows that release ONCE rather than replaying.
        """
        cl = [("3.4.0-dev", "prerelease notes"), ("3.3.4", "last release")]
        assert [v for v, _ in banner.highlights_in_range(cl, "3.3.4", "3.4.0-dev")] == [
            "3.4.0-dev"
        ]
        cl_cut = [("3.4.0", "the release"), ("3.3.4", "last release")]
        assert [v for v, _ in banner.highlights_in_range(cl_cut, "3.4.0-dev", "3.4.0")] == [
            "3.4.0"
        ]

    def test_highlights_select_open_lower_closed_upper(self, banner):
        cl = [("1.8.1", "patch"), ("1.8.0", "minor"), ("1.7.0", "old")]
        picked = banner.highlights_in_range(cl, "1.7.0", "1.8.1")
        # (1.7.0, 1.8.1] excludes 1.7.0, includes 1.8.0 and 1.8.1, newest first
        assert [v for v, _ in picked] == ["1.8.1", "1.8.0"]

    def test_highlights_empty_on_same_version(self, banner):
        cl = [("1.8.1", "patch")]
        assert banner.highlights_in_range(cl, "1.8.1", "1.8.1") == []

    def test_highlights_empty_on_downgrade(self, banner):
        cl = [("1.8.1", "patch"), ("1.8.0", "minor")]
        assert banner.highlights_in_range(cl, "1.8.1", "1.8.0") == []

    def test_new_gates_in_range(self, banner):
        gates = [
            {"id": "old", "name": "old", "since": "1.0.0", "summary": "s"},
            {"id": "mid", "name": "mid", "since": "1.5.0", "summary": "s"},
            {"id": "new", "name": "new", "since": "2.1.0", "summary": "s"},
        ]
        # crossing 2.0.0 -> 2.1.0 surfaces only the gate introduced in 2.1.0
        picked = banner.new_gates_in_range(gates, "2.0.0", "2.1.0")
        assert [g["id"] for g in picked] == ["new"]
        # a foundational gate surfaces when its introduction is freshly crossed
        assert [g["id"] for g in banner.new_gates_in_range(gates, "1.0.0", "1.5.0")] == ["mid"]

    def test_render_delta_includes_arrow_and_highlight(self, banner):
        lines = banner.render_delta("1.8.0", "1.8.1", ROOT)
        assert lines[0] == "↑ Prawduct updated: v1.8.0 → v1.8.1"
        assert any(line.startswith("  • ") for line in lines), "expected a changelog highlight"

    def test_render_delta_announces_new_gate(self, banner, tmp_path):
        # A synthetic plugin root whose gates.json introduces a gate in 2.1.0.
        root = tmp_path / "plugin"
        (root / "hooks").mkdir(parents=True)
        (root / "CHANGELOG.md").write_text("# CL\n\n## v2.1.0\nNew release.\n")
        (root / "hooks" / "gates.json").write_text(json.dumps({"gates": [
            {"id": "cumulative-critic", "name": "cumulative-critic", "since": "2.1.0",
             "summary": "PR bundle review required"}
        ]}))
        lines = banner.render_delta("2.0.0", "2.1.0", root)
        assert any("new gate" in line and "cumulative-critic" in line for line in lines)

    def _rollback_root(self, tmp_path: Path) -> Path:
        """The plugin a downgrade actually runs: the OLDER one, whose changelog
        and gates stop at its own version."""
        root = tmp_path / "plugin"
        (root / "hooks").mkdir(parents=True, exist_ok=True)
        (root / "CHANGELOG.md").write_text("# CL\n\n## v2.0.0\nThe older release.\n")
        (root / "hooks" / "gates.json").write_text(json.dumps({"gates": [
            {"id": "old-gate", "name": "old-gate", "since": "2.0.0"}
        ]}))
        return root

    def test_a_downgrade_is_not_announced_as_an_update(self, banner, tmp_path):
        lines = banner.render_delta("2.1.0", "2.0.0", self._rollback_root(tmp_path))
        assert lines[0] == "↓ Prawduct downgraded: v2.1.0 → v2.0.0"
        assert not any("updated" in line for line in lines)

    def test_a_downgrade_names_the_rollback_and_lists_no_highlight(self, banner, tmp_path):
        lines = banner.render_delta("2.1.0", "2.0.0", self._rollback_root(tmp_path))
        assert lines[1] == "  changes after v2.0.0 are no longer running"
        assert not any(line.startswith(("  • ", "  ⊕ ")) for line in lines), lines
        # Control: the same root does carry a highlight an upgrade into it lists.
        up = banner.render_delta("1.9.0", "2.0.0", self._rollback_root(tmp_path))
        assert "  • The older release." in up

    def test_a_dev_prerelease_downgrade_is_a_downgrade(self, banner):
        # The case that surfaced this: develop at -dev.2, then the -dev.1 beta.
        lines = banner.render_delta("3.8.0-dev.2", "3.8.0-dev.1", ROOT)
        assert lines[0] == "↓ Prawduct downgraded: v3.8.0-dev.2 → v3.8.0-dev.1"

    def test_an_unorderable_change_says_changed(self, banner):
        # An unparseable marker sorts below everything, so the move cannot be
        # called a downgrade; nor is it known to be an update.
        lines = banner.render_delta("garbage", "2.0.0", ROOT)
        assert lines[0] == "Prawduct changed: vgarbage → v2.0.0"

    def test_a_downgrade_still_relays(self, banner, tmp_path):
        lines = banner.render_delta("2.1.0", "2.0.0", self._rollback_root(tmp_path))
        assert lines[-1].startswith(banner.RELAY_MARKER)
        assert "rolled back" in lines[-1] and "above" not in lines[-1]


class TestUpgradeRelay:
    """The delta block is emitted on stdout — the agent-facing channel — and the
    marker advances immediately, so it renders exactly once and the human never
    sees it. Without an explicit instruction to pass it on, a shipped capability
    is announced to nobody: the relay directive is what closes that gap."""

    def test_delta_carries_a_relay_directive(self, banner):
        lines = banner.render_delta("1.8.0", "1.8.1", ROOT)
        assert any(
            line.startswith(banner.RELAY_MARKER) for line in lines
        ), "a delta the user cannot see must instruct the agent to relay it"

    def test_relay_directive_is_last(self, banner):
        # It has to follow the content it refers to; a directive above the
        # headlines reads as being about the version line alone.
        lines = banner.render_delta("1.8.0", "1.8.1", ROOT)
        assert lines[-1].startswith(banner.RELAY_MARKER)

    def test_relay_accompanies_a_new_gate_delta(self, banner, tmp_path):
        # A newly-enforced gate changes what blocks the user mid-session. That is
        # the delta they most need relayed, so it must not depend on the release
        # happening to carry a changelog headline.
        root = tmp_path / "plugin"
        (root / "hooks").mkdir(parents=True)
        (root / "CHANGELOG.md").write_text("# CL\n\n## v2.1.0\n\n")
        (root / "hooks" / "gates.json").write_text(json.dumps({"gates": [
            {"id": "cumulative-critic", "name": "cumulative-critic", "since": "2.1.0",
             "summary": "PR bundle review required"}
        ]}))
        lines = banner.render_delta("2.0.0", "2.1.0", root)
        assert any("new gate" in line for line in lines)
        assert lines[-1].startswith(banner.RELAY_MARKER)

    def test_relay_names_no_internal_identifier(self, banner):
        # § Direction: text emitted into a governed product carries the plain-language
        # reason, never a requirement/chunk/backlog id the reader cannot resolve.
        directive = next(
            line for line in banner.render_delta("1.8.0", "1.8.1", ROOT)
            if line.startswith(banner.RELAY_MARKER)
        )
        assert not re.search(r"\b[A-Z]{2,4}-[A-Z0-9]{3,4}\b", directive), directive

    def test_no_relay_when_version_is_unchanged(self, tmp_path, banner):
        # Assert the marker, not the word "relay": the identity line carries a
        # provenance segment naming the checked-out branch, so a loose substring
        # match here passes or fails on what the branch happens to be called.
        prawduct = _repo(tmp_path)
        (prawduct / ".prawduct-version").write_text(PLUGIN_VERSION + "\n")
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert banner.RELAY_MARKER not in r.stdout

    def test_no_relay_on_first_marker_write(self, tmp_path, banner):
        # First contact has no prior version to diff, so there is no news to pass
        # on — telling the user "something changed" here would be a false claim.
        prawduct = _repo(tmp_path)
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert banner.RELAY_MARKER not in r.stdout
        assert (prawduct / ".prawduct-version").read_text().strip() == PLUGIN_VERSION

    def test_relay_reaches_stdout_on_a_real_crossing(self, tmp_path, banner):
        prawduct = _repo(tmp_path)
        (prawduct / ".prawduct-version").write_text("1.8.0\n")
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert banner.RELAY_MARKER in r.stdout


# =============================================================================
# Behavioral — marker lifecycle + write isolation
# =============================================================================


class TestBannerBehavior:
    def test_identity_line_always_prints(self, tmp_path):
        prawduct = _repo(tmp_path)
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert f"Prawduct v{PLUGIN_VERSION}" in r.stdout

    def test_first_run_records_marker_quietly(self, tmp_path):
        prawduct = _repo(tmp_path)
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert "→" not in r.stdout, "first run has no prior version to diff against"
        assert (prawduct / ".prawduct-version").read_text().strip() == PLUGIN_VERSION

    def test_same_version_is_quiet(self, tmp_path):
        prawduct = _repo(tmp_path)
        (prawduct / ".prawduct-version").write_text(PLUGIN_VERSION + "\n")
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert "→" not in r.stdout
        assert "updated:" not in r.stdout

    def test_bumped_version_shows_delta_and_advances_marker(self, tmp_path):
        prawduct = _repo(tmp_path)
        (prawduct / ".prawduct-version").write_text("1.8.0\n")
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert f"v1.8.0 → v{PLUGIN_VERSION}" in r.stdout
        assert "  • " in r.stdout, "expected at least one changelog highlight"
        # marker advanced so the next session is quiet
        assert (prawduct / ".prawduct-version").read_text().strip() == PLUGIN_VERSION

    def test_no_prawduct_dir_is_identity_only_no_crash(self, tmp_path):
        # tmp_path has no .prawduct/
        r = _run_banner(ROOT, tmp_path)
        assert r.returncode == 0, r.stderr
        assert f"Prawduct v{PLUGIN_VERSION}" in r.stdout
        assert not (tmp_path / ".prawduct").exists()

    def test_no_project_dir_writes_nothing(self, tmp_path):
        # Without CLAUDE_PROJECT_DIR the marker logic is skipped entirely, so a
        # bare run never mutates whatever repo happens to be cwd.
        prawduct = _repo(tmp_path)
        r = _run_banner(ROOT, project_dir=None)
        assert r.returncode == 0, r.stderr
        assert f"Prawduct v{PLUGIN_VERSION}" in r.stdout
        assert not (prawduct / ".prawduct-version").exists()

    def test_writes_only_the_marker(self, tmp_path):
        project = tmp_path / "repo"
        project.mkdir()
        prawduct = project / ".prawduct"
        prawduct.mkdir()
        (project / "app.py").write_text("print('hi')\n")
        (prawduct / "project-state.yaml").write_text("backlog_format_version: 2\n")
        (prawduct / ".prawduct-version").write_text("1.8.0\n")

        def snapshot() -> dict[str, bytes]:
            return {
                str(p.relative_to(project)): p.read_bytes()
                for p in project.rglob("*")
                if p.is_file() and p.name != ".prawduct-version"
            }

        before = snapshot()
        r = _run_banner(ROOT, project)
        after = snapshot()
        assert r.returncode == 0, r.stderr
        assert before == after, "banner wrote outside the version marker"
        assert (prawduct / ".prawduct-version").read_text().strip() == PLUGIN_VERSION

    def test_corrupt_manifest_degrades_gracefully(self, tmp_path):
        root = tmp_path / "plugin"
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin" / "plugin.json").write_text("{ not json")
        r = _run_banner(root, tmp_path)
        assert r.returncode == 0  # never breaks session start
        assert "NOTE: Prawduct banner could not read plugin version" in r.stderr


# =============================================================================
# Attribution — Stop-hook block messages name version + gate (design §5a)
# =============================================================================


class TestGateAttributionHelpers:
    def test_attribution_names_version_and_gate(self, hook_mod):
        reg = hook_mod._load_gate_registry()
        out = hook_mod._gate_attribution("critic", reg, "2.0.0")
        assert "prawduct v2.0.0" in out and "gate: critic-review" in out

    def test_attribution_flags_new_gate_when_since_equals_current(self, hook_mod):
        reg = {"foo": {"id": "foo", "name": "foo-gate", "since": "2.1.0", "summary": "s"}}
        out = hook_mod._gate_attribution("foo", reg, "2.1.0")
        assert "NEW this release (v2.1.0)" in out

    def test_attribution_falls_back_when_registry_empty(self, hook_mod):
        out = hook_mod._gate_attribution("critic", {}, "2.0.0")
        assert "gate: critic" in out  # bare id, no crash

    def test_attribution_handles_missing_version(self, hook_mod):
        out = hook_mod._gate_attribution("critic", hook_mod._load_gate_registry(), None)
        assert "gate: critic-review" in out and "v" not in out.split("gate:")[0].replace("prawduct", "")

    def test_load_registry_reads_real_gates(self, hook_mod):
        reg = hook_mod._load_gate_registry()
        assert reg["critic"]["name"] == "critic-review"
        assert reg["reflection"]["since"] == "1.0.0"

    def test_manifest_version_matches_file(self, hook_mod):
        assert hook_mod._plugin_manifest_version() == PLUGIN_VERSION


# =============================================================================
# Load provenance — which plugin code is actually loaded
# =============================================================================


def _git_repo(path: Path, *, branch: str = "testbranch") -> Path:
    """A real git checkout with one commit, on a named branch."""
    path.mkdir(parents=True, exist_ok=True)
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], capture_output=True, check=True)
    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "T")
    run("checkout", "-q", "-b", branch)
    (path / "tracked.txt").write_text("one\n")
    run("add", "tracked.txt")
    run("commit", "-q", "-m", "init")
    return path


def _plugin_tree(root: Path, version: str = "9.9.9") -> Path:
    """Minimal plugin layout so read_version() succeeds."""
    manifest_dir = root / ".claude-plugin"
    manifest_dir.mkdir(parents=True, exist_ok=True)
    (manifest_dir / "plugin.json").write_text(json.dumps({"version": version}))
    return root


class TestManagedInstallDetection:
    def test_root_under_managed_dir_is_managed(self, banner, tmp_path, monkeypatch):
        cfg = tmp_path / "cfgdir"
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
        root = cfg / "plugins" / "marketplaces" / "prawduct"
        root.mkdir(parents=True)
        assert banner.is_managed_install(root) is True

    def test_unresolvable_path_is_treated_as_managed(self, banner, tmp_path, monkeypatch):
        """Fail toward "managed": answering False would send a genuine managed
        install into the git probe, which succeeds (marketplace installs are
        clones) and would render a segment — inverting presence-is-proof."""
        def boom():
            raise RuntimeError("no home directory")
        monkeypatch.setattr(banner, "managed_plugin_home", boom)
        assert banner.is_managed_install(tmp_path) is True

    def test_root_outside_managed_dir_is_not_managed(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = tmp_path / "source" / "prawduct"
        root.mkdir(parents=True)
        assert banner.is_managed_install(root) is False

    def test_missing_root_is_not_managed(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        assert banner.is_managed_install(tmp_path / "does" / "not" / "exist") is False


class TestGitRunner:
    """`_git`'s contract is depended on by checkout_provenance's type test, so
    pin it directly rather than only through a stub that presumes it."""

    def test_returns_completed_process_on_success(self, banner, tmp_path):
        root = _git_repo(tmp_path / "src" / "ok")
        result = banner._git(root, "rev-parse", "HEAD")
        assert isinstance(result, subprocess.CompletedProcess)
        assert result.returncode == 0

    def test_returns_the_exception_on_launch_failure(self, banner, tmp_path, monkeypatch):
        def boom(*a, **k):
            raise FileNotFoundError("git")
        monkeypatch.setattr(banner.subprocess, "run", boom)
        result = banner._git(tmp_path, "status")
        assert isinstance(result, FileNotFoundError)

    def test_returns_the_exception_on_timeout(self, banner, tmp_path, monkeypatch):
        def boom(*a, **k):
            raise subprocess.TimeoutExpired(cmd="git", timeout=5)
        monkeypatch.setattr(banner.subprocess, "run", boom)
        assert isinstance(banner._git(tmp_path, "status"), subprocess.TimeoutExpired)

    def test_decode_error_does_not_escape(self, banner, tmp_path, monkeypatch):
        """`text=True` can raise UnicodeDecodeError (a ValueError, not an
        OSError/SubprocessError) on a non-UTF-8 ref name."""
        def boom(*a, **k):
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        monkeypatch.setattr(banner.subprocess, "run", boom)
        assert isinstance(banner._git(tmp_path, "status"), UnicodeDecodeError)


class TestCheckoutProvenance:
    def test_unexpected_git_return_is_guarded_not_raised(self, banner, tmp_path, monkeypatch, capsys):
        """A `_git` regressing to None must take the guarded path, not explode on
        `.returncode` — main() calls this outside its try blocks."""
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct")
        monkeypatch.setattr(banner, "_git", lambda *a, **k: None)
        assert banner.checkout_provenance(root) == ""
        assert "could not read plugin load provenance" in capsys.readouterr().err


    def test_managed_install_reports_nothing(self, banner, tmp_path, monkeypatch):
        """A marketplace install has a .git dir too — the path gate must win so
        real users pay no subprocess cost and see an unchanged banner."""
        cfg = tmp_path / "cfgdir"
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
        root = _git_repo(cfg / "plugins" / "marketplaces" / "prawduct")
        assert (root / ".git").is_dir()          # the naive discriminator WOULD fire
        assert banner.checkout_provenance(root) == ""

    def test_local_checkout_reports_ref_and_sha(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct", branch="develop")
        prov = banner.checkout_provenance(root)
        sha = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"],
            capture_output=True, text=True,
        ).stdout.strip()
        assert prov == f"develop@{sha[:banner._SHA_CHARS]}"

    def test_dirty_checkout_is_marked(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct", branch="develop")
        (root / "tracked.txt").write_text("modified\n")
        assert banner.checkout_provenance(root).endswith("+dirty")

    def test_untracked_file_alone_is_not_dirty(self, banner, tmp_path, monkeypatch):
        """Untracked files are noise during local dev; only tracked edits change
        what the plugin actually executes."""
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct", branch="develop")
        (root / "scratch.txt").write_text("noise\n")
        assert not banner.checkout_provenance(root).endswith("+dirty")

    def test_non_git_checkout_reports_nothing(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = tmp_path / "src" / "plain"
        root.mkdir(parents=True)
        assert banner.checkout_provenance(root) == ""

    def test_unborn_branch_reports_nothing(self, banner, tmp_path, monkeypatch):
        """A freshly `git init`-ed tree has a branch but no commit — porcelain-v2
        reports `branch.oid (initial)`, which is not a sha to name."""
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = tmp_path / "src" / "fresh"
        root.mkdir(parents=True)
        subprocess.run(["git", "-C", str(root), "init", "-q"], capture_output=True, check=True)
        assert banner.checkout_provenance(root) == ""

    def test_git_unavailable_reports_nothing_but_says_so(self, banner, tmp_path, monkeypatch, capsys):
        """Absence of a segment normally reads as "a managed install won", so a
        probe that could not run must not degrade into that same silence."""
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct")
        boom = subprocess.TimeoutExpired(cmd="git", timeout=5)
        monkeypatch.setattr(banner, "_git", lambda *a, **k: boom)
        assert banner.checkout_provenance(root) == ""
        err = capsys.readouterr().err
        assert "could not read plugin load provenance" in err
        # the cause must be named: "unavailable" and "timed out" want different fixes
        assert "TimeoutExpired" in err

    def test_plain_directory_stays_quiet(self, banner, tmp_path, monkeypatch, capsys):
        """The genuinely-nothing-to-report path emits no noise."""
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = tmp_path / "src" / "plain2"
        root.mkdir(parents=True)
        assert banner.checkout_provenance(root) == ""
        assert capsys.readouterr().err == ""

    def test_detached_head_is_labelled(self, banner, tmp_path, monkeypatch):
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "cfgdir"))
        root = _git_repo(tmp_path / "src" / "prawduct")
        sha = subprocess.run(
            ["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True
        ).stdout.strip()
        subprocess.run(["git", "-C", str(root), "checkout", "-q", sha], capture_output=True, check=True)
        assert banner.checkout_provenance(root).startswith("detached@")


class TestBannerIdentityLine:
    def test_managed_install_line_is_unchanged(self, tmp_path, monkeypatch):
        """Byte-for-byte the pre-provenance banner — real users see no change."""
        cfg = tmp_path / "cfgdir"
        root = _plugin_tree(_git_repo(cfg / "plugins" / "marketplaces" / "prawduct"))
        out = _banner_inproc(
            {"CLAUDE_CONFIG_DIR": str(cfg), "CLAUDE_PLUGIN_ROOT": str(root)}
        ).stdout
        assert out.splitlines()[0] == "═══ Prawduct v9.9.9 (plugin) ═══"

    def test_local_checkout_line_carries_provenance(self, tmp_path):
        root = _plugin_tree(_git_repo(tmp_path / "src" / "prawduct", branch="develop"))
        out = _banner_inproc(
            {"CLAUDE_CONFIG_DIR": str(tmp_path / "cfgdir"), "CLAUDE_PLUGIN_ROOT": str(root)}
        ).stdout
        first = out.splitlines()[0]
        assert first.startswith("═══ Prawduct v9.9.9 (plugin · develop@")
        assert first.endswith(") ═══")


class TestHeadlineEmphasisStripping:
    """A bolded lead-in must not leave its closing marker mid-sentence.

    `lstrip("-* ")` removed the leading bullet AND the opening `**` of a bolded
    lead-in — they share a character — so the closing marker had nothing to pair
    against and survived into every rendered headline:
    `…fewer rounds in review.** Gate checks stop timing out…`. Cosmetic, but it
    lands on the single most-read line prawduct emits, and it rendered that way
    from at least v3.3.2.

    The preservation tests are the load-bearing half. Emphasis the author put
    mid-sentence is theirs and carries meaning, so a blanket `replace("**", "")`
    would fix the symptom by flattening the feature.
    """

    def test_a_bolded_lead_in_leaves_no_marker(self, banner):
        assert banner._strip_list_and_emphasis(
            "**Less waiting on the gates.** Gate checks stop timing out."
        ) == "Less waiting on the gates. Gate checks stop timing out."

    def test_a_bulleted_bolded_lead_in_leaves_no_marker(self, banner):
        assert banner._strip_list_and_emphasis(
            "- **Lead-in.** The rest."
        ) == "Lead-in. The rest."

    @pytest.mark.parametrize("bullet", ["- ", "* ", "+ ", ""])
    def test_every_bullet_form_is_removed(self, banner, bullet):
        assert banner._strip_list_and_emphasis(f"{bullet}Plain sentence.") == "Plain sentence."

    def test_a_star_bullet_is_not_confused_with_emphasis(self, banner):
        """A bullet is a marker followed by WHITESPACE; anything else opening
        with a marker is emphasis. Sharing a character is the whole reason the
        original strip set was wrong, and testing only "is the next character
        another star" fixed `**` while leaving single `*` broken."""
        assert banner._strip_list_and_emphasis("* **Lead-in.** Rest.") == "Lead-in. Rest."

    def test_mid_sentence_emphasis_is_preserved(self, banner):
        """The author's markup, not punctuation to strip."""
        line = "A sentence with **emphasis** in the middle."
        assert banner._strip_list_and_emphasis(line) == line

    def test_only_the_leading_pair_is_removed(self, banner):
        assert banner._strip_list_and_emphasis(
            "**Lead-in.** Rest with **more** emphasis."
        ) == "Lead-in. Rest with **more** emphasis."

    def test_an_unclosed_marker_is_left_alone(self, banner):
        """Nothing to pair with, so nothing is a matched wrapper — guessing
        here would delete a character the author typed."""
        line = "**An unclosed lead-in with no partner"
        assert banner._strip_list_and_emphasis(line) == line

    def test_underscore_emphasis_is_handled_too(self, banner):
        assert banner._strip_list_and_emphasis("__Lead-in.__ Rest.") == "Lead-in. Rest."

    def test_a_plain_headline_is_unchanged(self, banner):
        assert banner._strip_list_and_emphasis("Just a sentence.") == "Just a sentence."

    def test_no_live_headline_begins_with_an_emphasis_marker(self, banner):
        """The real artifact, and the property the function actually promises.

        Two weaker guards were tried first and both were wrong, in the same
        direction — they asserted a GLOBAL parity of markers across the whole
        headline. Changelog prose is full of markers that are not emphasis: a
        snake_case identifier (`unbuilt_at_archive`) makes the `_` count odd,
        and a shell glob inside a code span (`~/.claude*/plugins/…`) makes the
        `*` count odd. Both fired on healthy entries.

        What the stripper guarantees is narrower and is exactly the reported
        symptom's inverse: after stripping, a headline does not START with an
        emphasis marker. A bolded lead-in has been unwrapped; anything left
        leading is text. Markers deeper in the line are the author's and are
        none of this function's business.
        """
        plugin_root = Path(__file__).resolve().parent.parent / "plugin"
        rows = banner.parse_changelog(plugin_root)

        assert rows, "the live CHANGELOG should parse"
        for version, headline in rows:
            assert not headline.startswith(("**", "__", "*", "_")), (
                version, headline[:90],
            )

    def test_no_live_headline_opens_with_a_stray_closing_marker(self, banner):
        """The reported symptom, stated as the shape a reader would notice.

        The stray always landed at the END of the lead-in clause — before any
        other marker — so the test is whether the FIRST `**` has a partner
        after it. That is scoped to the first occurrence precisely so a later
        legitimate pair cannot mask a leading orphan.
        """
        plugin_root = Path(__file__).resolve().parent.parent / "plugin"

        for version, headline in banner.parse_changelog(plugin_root):
            first = headline.find("**")
            if first == -1:
                continue
            assert headline.find("**", first + 2) != -1, (
                f"{version}: an opening marker with no partner — {headline[:90]}"
            )

    @pytest.mark.parametrize("line,expected", [
        ("*Single.* Rest.", "Single. Rest."),
        ("_Single._ Rest.", "Single. Rest."),
        ("- *Single.* Rest.", "Single. Rest."),
        ("* **Bold.** Rest.", "Bold. Rest."),
    ])
    def test_single_marker_emphasis_is_unwrapped_too(self, banner, line, expected):
        """`**` was handled and `*` was not, so the reported symptom survived one
        marker narrower — and the bullet test ate the opening `*` outright."""
        assert banner._strip_list_and_emphasis(line) == expected

    def test_a_bullet_needs_the_space_that_distinguishes_it_from_emphasis(self, banner):
        """The discriminator, stated as the two cases it separates."""
        assert banner._strip_list_and_emphasis("* item") == "item"
        assert banner._strip_list_and_emphasis("*emphasis* rest") == "emphasis rest"

    def test_a_bolded_lead_in_is_not_unwrapped_one_marker_at_a_time(self, banner):
        """`**` must be tried before `*`, or the pair loop strips the inner
        markers and strands their partners."""
        assert banner._strip_list_and_emphasis("**Bold.** Rest.") == "Bold. Rest."


def test_every_attributed_gate_id_has_a_registry_row():
    """A gate `cmd_stop` attributes a blocker to must have a `gates.json` row.

    `_gate_attribution` degrades on an unknown id — the name falls back to the
    id and the NEW-this-release flag never fires — so a gate added without its
    row ships to every consumer repo unannounced by the version-delta banner,
    which is the one thing the registry exists to prevent. Three did (the
    learnings cutover and budget gates), found by a Critic review; this makes
    the set the code attributes the thing the registry is checked against.
    The ids come from the source (the `_attributed("...")` literals, and the
    `_gate_attribution('...')` literal of the unknown-host block, which runs
    before `_attributed` exists) plus the one dynamic site, record-lint's
    budget checks, which `cmd_stop` passes through `_attributed(_check, ...)`.
    """
    hook = (ROOT / "bin" / "prawduct-hook").read_text()
    literal_ids = set(re.findall(r'_attributed\("([a-z-]+)"', hook))
    literal_ids |= set(re.findall(r"""_gate_attribution\(['"]([a-z-]+)['"]""", hook))
    sys.path.insert(0, str(ROOT))
    from lib import record_lint  # noqa: PLC0415 — the dynamic site's id set

    attributed = literal_ids | set(record_lint._BUDGET_CHECKS)
    # Reachability: the scan must have found the sites it exists to check.
    assert {"reflection", "critic", "learnings-unmigrated", "learnings-over-budget", "host"} <= attributed
    registered = {g["id"] for g in json.loads(GATES_JSON.read_text())["gates"]}
    missing = sorted(attributed - registered)
    assert not missing, (
        f"cmd_stop attributes blockers to {missing} but hooks/gates.json has no row "
        "for them — add one with `since` = the release that introduces the gate"
    )
