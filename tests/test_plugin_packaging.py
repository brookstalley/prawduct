"""What the plugin distributes — the boundary between prawduct and its consumers.

The marketplace copies a *source directory* into every consumer's plugin cache. There is no
exclusion mechanism in the plugin system — no ``exclude``/``files`` field, no ``.claudeignore`` —
so the only lever is which directory ``marketplace.json`` points at. Before v3.1.1 that was ``"./"``,
which meant the whole repo shipped: prawduct's own backlog, learnings, change-log, build plans,
test suite and internal requirements docs all landed in the cache of every product using prawduct.

That is not a tidiness problem. A model working in a *consuming* repo reads the plugin root
legitimately — skills instruct it to, through the skill-dir-relative form that expands in prose —
and a broad glob there returns another product's requirements as though they were relevant. Confidently wrong context is the
failure mode this whole framework exists to prevent.

The fix is ``plugin/``: a curated plugin root holding the distributed surface as **real files**.
An earlier attempt used relative symlinks (much smaller diff) and was verified broken: with
``core.symlinks=false`` — the Git-for-Windows default — every entry checks out as a 6-14 byte text
stub and the plugin installs inert. A macOS install test cannot observe that, which is exactly why
``test_curated_root_holds_real_files_not_symlinks`` exists.

These tests pin the boundary in both directions, because the failure is silent either way — a leak
ships someone else's documentation, and an omission breaks governance for every consumer at once
with no recall.

Deliberately asserted against **git-tracked** state rather than the working tree: a git-sourced
install (what consumers get) sees only tracked files. A *local-path* install additionally copies
untracked working-tree files, which is how 132 stray ``.pyc`` files were caught during the v3.1.1
packaging work — see ``test_no_bytecode_in_tracked_package``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO / "plugin"

# Reachable from the curated root, and required. Each entry is load-bearing:
# a consumer missing any of these has broken governance, not degraded governance.
REQUIRED = [
    ".claude-plugin/plugin.json",  # identity + the auto-update cache key
    "VERSION",                     # read at runtime by lib/core.py and lib/evidence.py
    "CHANGELOG.md",                # the version-delta banner reads this, not .prawduct/change-log.md
    "bin/prawduct-hook",
    "hooks/hooks.json",
    "hooks/gates.json",
    "hooks/banner.py",
    "hooks/digest.py",
    "lib/core.py",
    "methodology/building.md",
    "skills/runbook/SKILL.md",
    "templates/runbook.md",
    "docs/runbook-authoring.md",
]

# Must NEVER reach a consumer's plugin cache. These are prawduct's own product state and
# development surface — not secret, but actively confusing in someone else's repo.
FORBIDDEN = [
    ".prawduct",                        # backlog, learnings, change-log, every build/release plan
    "adapters",                         # sibling host adapters are not Claude plugin content
    "tests",                            # prawduct's own suite (including this file)
    "documentation",                    # prawduct's own internal requirements/specs
    "CLAUDE.md",                        # prawduct's own operating instructions (the import)
    "AGENTS.md",                        # ...and the contract it imports
    "pyproject.toml",
    ".claude",                          # repo-local harness config
    ".gitignore",
    "plugin",                           # the curated root must not nest inside itself
    ".claude-plugin/marketplace.json",  # marketplace-level, not plugin-level
    "incoming-bugs",
    ".agents",
]


def _tracked(pathspec: str) -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z", pathspec],
        capture_output=True, text=True, check=True,
    ).stdout
    return [p for p in out.split("\0") if p]


def _ancestors(rel: str) -> set[str]:
    """Every directory prefix of a shipped path — a reference to a shipped *directory* is valid."""
    parts, out, cur = rel.split("/")[:-1], set(), ""
    for part in parts:
        cur = f"{cur}/{part}" if cur else part
        out.add(cur)
    return out


def _shipped_paths() -> set[str]:
    """Tracked paths under ``plugin/``, keyed by their path *inside* the plugin.

    This is the whole model now that ``plugin/`` holds real files: the installer copies the source
    directory, and a git-sourced install sees exactly the tracked set.
    """
    return {p[len("plugin/"):] for p in _tracked("plugin")}


@pytest.fixture(scope="module")
def shipped() -> set[str]:
    return _shipped_paths()


def test_marketplace_points_at_the_curated_root():
    """``source`` must be the curated root, never the repo root.

    A regression here reverts silently — nothing fails, the plugin still works, and every
    consumer quietly starts receiving prawduct's internal state again.
    """
    manifest = json.loads((REPO / ".claude-plugin" / "marketplace.json").read_text())
    sources = [p.get("source") for p in manifest["plugins"]]
    assert sources == ["./plugin"], (
        f"marketplace source is {sources!r}; expected ['./plugin']. "
        "'./' ships the entire repository — see GOV-4H7T."
    )


@pytest.mark.parametrize("rel", REQUIRED)
def test_required_component_ships(rel: str, shipped: set[str]):
    assert rel in shipped, (
        f"{rel} is missing from the distributed plugin. Governance breaks for every consumer "
        "at their next session start, and a release cannot be recalled."
    )


@pytest.mark.parametrize("rel", FORBIDDEN)
def test_forbidden_path_does_not_ship(rel: str, shipped: set[str]):
    leaked = sorted(p for p in shipped if p == rel or p.startswith(f"{rel}/"))
    assert not leaked, (
        f"{rel} reaches consumer plugin caches ({len(leaked)} file(s), e.g. {leaked[:3]}). "
        "This is prawduct's own state; a model in a consuming repo would read it as that "
        "project's own context."
    )


def test_this_test_file_does_not_ship(shipped: set[str]):
    """The packaging test is itself development surface — it must not be distributed."""
    me = Path(__file__).resolve().relative_to(REPO).as_posix()
    assert not any(p == me or p.endswith("test_plugin_packaging.py") for p in shipped), (
        "the packaging test ships to consumers, which is exactly what it exists to prevent"
    )


def test_curated_root_holds_real_files_not_symlinks():
    """No symlinks under ``plugin/`` — they do not survive a no-symlink checkout.

    This is a regression guard for a real, verified failure. The first version of the curated root
    was a symlink farm; cloned with ``core.symlinks=false`` (the Git-for-Windows default) every
    entry became a 6-14 byte text file containing its target path, so the installed plugin was
    inert: no skills, no hooks, no lib. Nothing on macOS or Linux reproduces it, and the failure
    reaches every affected consumer simultaneously with no recall.
    """
    links = sorted(
        f"{p.relative_to(REPO).as_posix()} -> {p.readlink()}"
        for p in PLUGIN_ROOT.rglob("*")
        if p.is_symlink()
    )
    assert not links, (
        "symlinks under plugin/ do not survive a core.symlinks=false checkout and would ship the "
        f"plugin as text stubs: {links}"
    )


def test_no_bytecode_in_tracked_package(shipped: set[str]):
    """No compiled bytecode in the distributed set.

    Caught for real during v3.1.1: a *local-path* install copies untracked working-tree files, and
    132 ``.pyc`` files (3.1 MB) landed in the cache — including ``lib/backlog/__pycache__``, i.e.
    compiled bytecode of the very modules that release deliberately withheld. Git-sourced installs
    are clean because the files are untracked; this test pins the tracked set so a committed
    ``.pyc`` could never make it universal.
    """
    bytecode = sorted(p for p in shipped if p.endswith((".pyc", ".pyo")) or "__pycache__" in p)
    assert not bytecode, f"compiled bytecode in the distributed plugin: {bytecode[:5]}"


# Top-level tracked directories that are deliberately NOT distributed. Anything tracked at the
# repo root that is neither shipped nor listed here fails the reachability test below — so a new
# component directory cannot be added without an explicit decision either way.
#: ``.github`` is prawduct's own CI. It governs this repo's code and must never be
#: copied into a governed product — prawduct guides and reviews, it does not write
#: a product's tooling — so it is excluded rather than moved under ``plugin/``.
NOT_DISTRIBUTED_DIRS = {
    # The experimental Codex adapter is a sibling of the Claude plugin root.
    # It has its own host entry points and is not part of the Claude distribution.
    "adapters",
    ".claude",
    ".claude-plugin",
    ".agents",
    ".github",
    ".prawduct",
    # The stats collector: a Cloudflare Worker deployed from the owner's account.
    # It is the far end of the opt-in upload, not part of the plugin, and a
    # governed product must never carry its code.
    "collector",
    "documentation",
    "plugin",
    "tests",
    # The image Testament's runners run this repo's own suite in (`.testament.toml`):
    # test infrastructure for developing prawduct, nothing a governed product uses.
    "docker",
    # Repo-local analysis scripts that back a claim in an artifact — the committed
    # derivation behind a measured figure, so the number stays falsifiable instead
    # of being a digit transcribed into prose. Deliberately NOT shipped: a product
    # meets these concerns through the plugin's own surfaces (a corpus measurement
    # matters here because two products' corpora had to be compared to design a
    # rule; a product measuring its own reaches for the lint, not for this).
    "tools",
}


def test_every_top_level_directory_is_shipped_or_explicitly_excluded(shipped: set[str]):
    """Every tracked top-level dir must be either placed under ``plugin/`` or explicitly excluded.

    Adding a new component directory (say ``commands/``) without moving it under ``plugin/`` works locally via
    ``--plugin-dir`` on the repo root and is simply absent for everyone else.

    Phrased as a partition rather than a hardcoded list of the eight dirs that already ship: an
    earlier version iterated only those eight, so it could not fail for the very scenario its
    docstring described. (Critic, 2026-07-21.)
    """
    top_level = {p.split("/", 1)[0] for p in _tracked(".") if "/" in p}
    for d in sorted(top_level):
        if d in NOT_DISTRIBUTED_DIRS:
            continue
        assert any(p.startswith(f"{d}/") for p in shipped), (
            f"{d}/ is tracked at the repo root but nothing under it ships. Either move it under "
            f"plugin/, or add it to NOT_DISTRIBUTED_DIRS to record that the exclusion is deliberate."
        )


def test_no_shipped_file_cites_a_NORM_from_an_artifact_the_reader_does_not_have():
    """A shipped file may name the product's own `artifacts/<x>.md`; it may not
    cite a *norm* out of one.

    The sibling below asks whether a referenced path SHIPS. This asks something
    it cannot: `artifacts/architecture.md` resolves fine in a consumer repo —
    to THEIR architecture artifact, carrying norms they never ratified. A
    citation of the form ``artifacts/<x>.md` § Direction` therefore misattributes
    prawduct's own governance to the reader's document, and nothing about the
    path is wrong.

    **Why this narrow shape rather than all `artifacts/` references.** Three
    shipped sites legitimately name a consumer's own artifacts (`core.py`'s
    `artifacts/build-plan.md`, `onboarding_probes.py`'s
    `artifacts/project-preferences.md`), so path-shaped bans cannot separate the
    two. What separates them is the *claim*: a Direction section is where norms
    live, so citing one is claiming authority. What this does NOT catch: the
    same misattribution phrased without the section name — that half is left to
    review, and is why the instances found with this were fixed by hand rather
    than only by the guard. It also reaches only the SHIPPED tree, so the copy
    of `tests/conftest.py` a consumer takes as the worked example is outside it;
    that instance was found by review and fixed by hand too.
    """
    import re

    # `\x60{0,2}` because a Python docstring writes the path in RST double
    # backticks and markdown writes it in one: the first cut allowed at most
    # one, so it saw two of the five instances it was written for and its
    # docstring still read as covering the shape. A hard-wrapped citation is
    # still caught without normalising the text, because the pattern's own
    # `\s*` spans the one place a wrap can fall inside a match.
    cite = re.compile(r"artifacts/[A-Za-z0-9_-]+\.md`{0,2}\s*(?:§|section)\s*Direction")
    # Positive control, stated rather than assumed: a guard nobody has seen
    # fail is a guard that has measured nothing.
    assert cite.search("see ``artifacts/architecture.md`` § Direction for the rule")
    assert cite.search("see `artifacts/data-model.md` section Direction")
    assert not cite.search("the product's own artifacts/build-plan.md lists the chunks")

    scanned = _tracked("plugin")
    assert len(scanned) > 50, f"expected to scan the shipped tree, got {len(scanned)} files"
    offenders = []
    for rel in scanned:
        try:
            text = (REPO / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for hit in cite.findall(text):
            offenders.append(f"{rel} -> {hit}")
    assert not offenders, (
        "shipped file(s) cite a Direction norm out of an `artifacts/` document "
        "the reader does not have — in a consumer repo that path is THEIR "
        "artifact. Name it as prawduct's own, or cite the shipped home "
        "(`docs/norms.md`):\n  " + "\n  ".join(sorted(offenders))
    )


def test_no_shipped_file_points_at_an_unshipped_plugin_root_path():
    """A shipped doc must not send a model to ``${CLAUDE_PLUGIN_ROOT}/<path>`` that does not ship.

    This is the generalised form of a real defect: ``docs/runbook-authoring.md`` — which
    ``skills/runbook/SKILL.md`` instructs models to read — pointed at
    ``${CLAUDE_PLUGIN_ROOT}/.prawduct/research/.../CHECKPOINT.md``. Under the old ``source: "./"``
    that resolved; curating the root broke it, and nothing caught it because the path is
    git-tracked and the reference is prose. The failure is a model told to read a file that is not
    there — the exact confidently-wrong state the packaging change exists to prevent.
    """
    import re

    # BOTH spellings of "go read this file inside the plugin". The check used to key
    # on `${CLAUDE_PLUGIN_ROOT}` alone, and when the prose reads were repointed to the
    # skill-dir-relative form — because the plugin-root variable does not expand in
    # prose — every one of them fell out of this sweep and out of
    # `test_path_reference_resolution.py` too, whose extractor rejects any token
    # holding `$`, `{` or `}`. They were checked by nothing, and a relocation could
    # strand them with the suite green. Keying on both sigils keeps one owner for the
    # question regardless of which spelling a file uses.
    pattern = re.compile(
        r"\$\{CLAUDE_PLUGIN_ROOT\}/([A-Za-z0-9_.@/-]+)"
        # The captured segment may not itself start with `.`, so a bare
        # `${CLAUDE_SKILL_DIR}/../../` — the plugin root with no file named, which is
        # how prose refers to the root itself — is not read as a reference to `..`.
        r"|\$\{CLAUDE_SKILL_DIR\}/(?:\.\./)+([A-Za-z0-9_@-][A-Za-z0-9_.@/-]*)"
    )
    # Compare against exact tracked paths, not just top-level names. A first-segment check passes
    # `${CLAUDE_PLUGIN_ROOT}/docs/work-model.md` because `docs` ships -- yet that file moved to
    # documentation/ in 003599e, i.e. the exact defect this bundle fixed by hand. And it must read
    # the TRACKED set, not the working tree: an untracked leftover directory would otherwise vouch
    # for itself. (Critic verify-resolutions, 2026-07-21.)
    shipped_exact = _shipped_paths()
    shipped_dirs = {d for p in shipped_exact for d in _ancestors(p)}
    # Scan the SHIPPED files -- everything tracked under plugin/. An earlier version iterated
    # `_tracked(".")` and skipped anything whose top-level dir was in NOT_DISTRIBUTED_DIRS; once
    # the files moved into plugin/ (which is in that set) it scanned the exact COMPLEMENT of the
    # shipped set -- five repo-root files, none of which ship -- so it could no longer catch the
    # defect its own docstring describes. (Critic, 2026-07-21.)
    scanned = _tracked("plugin")
    assert len(scanned) > 50, f"expected to scan the shipped tree, got {len(scanned)} files"
    offenders: list[str] = []
    for rel in scanned:
        try:
            text = (REPO / rel).read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for plugin_root_ref, skill_dir_ref in pattern.findall(text):
            ref = plugin_root_ref or skill_dir_ref
            sigil = "${CLAUDE_PLUGIN_ROOT}" if plugin_root_ref else "${CLAUDE_SKILL_DIR}/../.."
            ref = ref.rstrip(".,;:)`").rstrip("/")  # trailing-slash dir refs are legitimate
            if ref not in shipped_exact and ref not in shipped_dirs:
                offenders.append(f"{rel} -> {sigil}/{ref}")
    assert not offenders, (
        "shipped files reference plugin-root paths that are not distributed:\n  "
        + "\n  ".join(sorted(offenders))
    )
