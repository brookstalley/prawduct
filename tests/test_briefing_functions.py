"""Per-branch unit coverage for the lib/briefing functions (STH-9V4K ch.7).

The SessionStart briefing/handoff functions were extracted into `lib/briefing.py`
behavior-preserving (AST byte-identical to the pre-refactor hook). Before this,
they were exercised ONLY through the `clear` CLI integration path — their
conditional branches (WIP-format detection, worktree porcelain parsing, the
previous-session gate logic, the optional briefing sections, the handoff
assembly) had no direct coverage. These are characterization tests: they pin the
existing, long-standing behavior so a future edit to a now-isolated module can't
silently regress a branch the integration tests don't reach.

Pure/file-driven branches use tmp_path fixtures. The git-subprocess branches use
a real throwaway repo where the real interaction matters, and a monkeypatched
`subprocess.run` where it's the porcelain *parsing* that's regression-prone. The
gate/handoff functions that delegate to sibling lib modules monkeypatch those
siblings (the modules briefing imports), keeping each test to one function.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from conftest import SHAPED_REFLECTION, TEST_NOW_EPOCH

from lib import briefing, gates, gitstate, work_unit


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _prawduct(tmp_path: Path) -> Path:
    p = tmp_path / ".prawduct"
    p.mkdir(exist_ok=True)
    return p


def _init_git_repo(path: Path, branch: str = "work") -> None:
    env = dict(os.environ)

    def run(*args: str) -> None:
        subprocess.run(["git", *args], cwd=str(path), env=env,
                       capture_output=True, text=True, check=True)

    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "Test")
    run("checkout", "-q", "-b", branch)
    (path / "f.txt").write_text("x")
    run("add", ".")
    run("commit", "-q", "-m", "init commit")


class _FakeProc:
    def __init__(self, returncode: int = 0, stdout: str = ""):
        self.returncode = returncode
        self.stdout = stdout


def _plan(prawduct: Path, rel: str, body: str) -> Path:
    path = prawduct / "artifacts" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body)
    return path


_BOUND = work_unit.Binding("bound", "s", Path("plan.md"), "integration", None, "binding")
_UNBOUND = work_unit.Binding("unbound", None, None, None, "no live plan claims `x`", "none")
_BROKEN = work_unit.Binding("broken", None, None, None, "2 live plans claim `x`", "none")


class TestBranchScopedPlanBriefing:
    """What the briefing says about `branch:`-declaring plans.

    All of it is advice — the briefing must still be produced whatever it finds.
    """

    def test_a_failed_pointer_check_is_attributed_not_swallowed(
        self, tmp_path: Path, monkeypatch
    ):
        """Advice fails soft; it does not fail silent.

        The dangling-pointer line is the only surface that says governance is
        blind on this branch. It is emitted from inside a broad `except`, so
        without this test a refactor back to a bare `pass` restores the silence
        and nothing notices — which is the defect a previous review found here.
        """
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text(
            "active_build_plan: artifacts/build-plan-vanished.md\n"
        )

        def _boom(_prawduct_dir):
            raise OSError("the plan directory could not be read")

        monkeypatch.setattr(briefing, "pointer_plan_path", _boom)
        text = briefing.assemble_session_briefing(tmp_path, [])
        assert "== SESSION BRIEFING ==" in text, "the briefing must still be produced"
        assert "the build-plan pointer could not be checked" in text
        assert "OSError" in text, "the reader is owed what actually failed"

    def test_a_retained_plan_with_its_pointer_cleared_says_nothing(self, tmp_path: Path):
        """The gitflow retention window, after a branch-declaring plan merges.

        Its branch is deleted, so the claim resolves for nobody; with the pointer
        cleared, nothing resolves the finished plan and the briefing is silent.
        Leaving the pointer aimed at it is what produced an "archive the plan"
        advisory during the one window the PR skill says to retain it — an
        advisory whose only correct action was to ignore it.
        """
        _init_git_repo(tmp_path, branch="develop")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")  # pointer cleared
        _plan(
            prawduct,
            "build-plan-shipped.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n---\n\n"
            "## Status\n\n- [x] Chunk 01: shipped\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert not any("archive the plan" in f for f in findings), findings
        assert "== SESSION BRIEFING ==" in briefing.assemble_session_briefing(
            tmp_path, findings
        )

    def test_the_pointer_left_on_a_branch_declaring_plan_is_now_inert(
        self, tmp_path: Path
    ):
        """A plan declaring ``branch:`` governs that branch and no other, so a
        pointer left aimed at it after the merge no longer puts it back in force
        on ``develop`` — the advisory whose only correct action was to ignore it
        cannot fire, whether or not the pointer was cleared."""
        _init_git_repo(tmp_path, branch="develop")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text(
            "active_build_plan: artifacts/build-plan-shipped.md\n"
        )
        _plan(
            prawduct,
            "build-plan-shipped.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n---\n\n"
            "## Status\n\n- [x] Chunk 01: shipped\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert not any("archive the plan" in f for f in findings), findings

    def test_a_pointer_only_plan_still_nags(self, tmp_path: Path):
        """The control, and the pointer-resolved case the rule keeps: a plan
        declaring no branch is governed by the pointer as before. Without it the
        assertions above pass on any repo where the advisory is broken."""
        _init_git_repo(tmp_path, branch="develop")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text(
            "active_build_plan: artifacts/build-plan-shipped.md\n"
        )
        _plan(
            prawduct,
            "build-plan-shipped.md",
            "---\nartifact: build-plan\n---\n\n## Status\n\n- [x] Chunk 01: shipped\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert any("archive the plan" in f for f in findings), findings

    def test_a_plan_claiming_a_missing_branch_is_reported(self, tmp_path: Path):
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct,
            "build-plan-gone.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert any("feat/long-merged" in f and "not a branch in this repo" in f
                   for f in findings), findings

    def test_a_FINISHED_plan_claiming_a_missing_branch_says_nothing(self, tmp_path: Path):
        """The gitflow retention window, which is the whole point of the narrowing.

        A merged branch goes away, so a plan with every box ticked and a claim on
        a branch that is gone is the documented end state — `/prawduct:pr`'s Merge
        Flow "Confirm the bookkeeping merged WITH the PR" step says to RETAIN it there until the release archives it. Firing would nag
        every session for weeks with the one remedy that flow forbids.

        This is the test that fails if the `plan_status.is_finished` filter is
        deleted (it was `_has_unfinished_chunk`, a box count, before #1051; the
        ticked box still reads as an imported `done` until the plan is
        migrated); the sibling above passes either way, because its plan has an
        open chunk.
        """
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct,
            "build-plan-merged.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n---\n\n"
            "## Status\n\n- [x] Chunk 01: a chunk\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert not any("not a branch in this repo" in f for f in findings), findings

    def test_a_plan_finished_by_a_dropped_chunk_claiming_a_missing_branch_says_nothing(
        self, tmp_path: Path
    ):
        """`is_finished` is the facts' and the declarations' answer, not the
        boxes': the box is unticked, but the chunk is DROPPED, so the plan is
        finished and the narrowing above holds. The missing-branch sibling with
        the same unticked box and no `dropped:` is the control."""
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct,
            "build-plan-merged.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n"
            "dropped:\n  - 01: descoped\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert not any("not a branch in this repo" in f for f in findings), findings

    @staticmethod
    def _git(repo: Path, *args: str) -> None:
        env = dict(os.environ)
        subprocess.run(["git", *args], cwd=str(repo), env=env,
                       capture_output=True, text=True, check=True)

    @staticmethod
    def _unit(prawduct: Path, scope: str, branch: str) -> None:
        """A plan with an open chunk and its fragment, as `plan new` mints them."""
        _plan(
            prawduct,
            f"build-plan-{scope}.md",
            f"---\nartifact: build-plan\nscope: {scope}\nbranch: {branch}\nbase: develop\n"
            "---\n\n### Chunk 01: a chunk\n\n- **Deliverables:** `src/a.py`\n",
        )
        (prawduct / "changes").mkdir(exist_ok=True)
        (prawduct / "changes" / f"{scope}.md").write_text(
            f"---\nschema: 1\ntype: fix\nscope: {scope}\ndate: 2026-10-27\n"
            f"title: {scope}\n---\n\nWhat changed.\n\n## Consumer note\nNothing to do.\n"
        )

    def test_a_merged_unreleased_plan_with_an_open_chunk_says_nothing(self, tmp_path: Path):
        """#1106: a plan merged `--no-ff` into develop, its branch deleted, waiting for
        its release. Whatever makes a chunk read open (#1065, #1079), its lifecycle is
        already past the merge, so "fix the frontmatter, or create the branch" is the
        wrong remedy: the PR skill says to RETAIN it until the release."""
        _init_git_repo(tmp_path, branch="develop")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        self._git(tmp_path, "add", ".")
        self._git(tmp_path, "commit", "-q", "-m", "state")
        self._git(tmp_path, "checkout", "-q", "-b", "fix/merged")
        self._unit(prawduct, "merged", "fix/merged")
        self._git(tmp_path, "add", ".")
        self._git(tmp_path, "commit", "-q", "-m", "plan(merged): the plan")
        self._git(tmp_path, "checkout", "-q", "develop")
        self._git(tmp_path, "merge", "-q", "--no-ff", "-m", "merge fix/merged", "fix/merged")
        self._git(tmp_path, "branch", "-q", "-D", "fix/merged")
        findings = briefing.staleness_scan(tmp_path)
        assert not any("not a branch in this repo" in f for f in findings), findings

    def test_a_mistyped_branch_on_unmerged_work_still_nags(self, tmp_path: Path):
        """The control, and the case the check exists for: the plan and its fragment
        are on the feature branch only, and the plan names a branch that was never
        created. Its pending fragment is no evidence of a merge, so the lifecycle
        must not read it as merged — else this goes silent with the sibling above."""
        _init_git_repo(tmp_path, branch="develop")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        self._git(tmp_path, "add", ".")
        self._git(tmp_path, "commit", "-q", "-m", "state")
        self._git(tmp_path, "checkout", "-q", "-b", "fix/real")
        self._unit(prawduct, "typo", "fix/typo")
        self._git(tmp_path, "add", ".")
        self._git(tmp_path, "commit", "-q", "-m", "plan(typo): the plan")
        findings = briefing.staleness_scan(tmp_path)
        assert any("fix/typo" in f and "not a branch in this repo" in f
                   for f in findings), findings

    def test_a_bound_plan_with_every_chunk_dropped_suggests_archiving(self, tmp_path: Path):
        """The "all chunks complete" line reads `plan_status`: every chunk done
        or dropped. The control is the same plan with the chunk left open —
        active work, no line."""
        _init_git_repo(tmp_path, branch="feat/s")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        body = (
            "---\nartifact: build-plan\nscope: s\nbranch: feat/s\n{extra}---\n\n"
            "## Build Chunks\n\n### Chunk 01: a chunk\n"
        )
        plan = _plan(prawduct, "build-plan-s.md", body.format(extra=""))
        assert not any("done or dropped" in f for f in briefing.staleness_scan(tmp_path))
        plan.write_text(body.format(extra="dropped:\n  - 01: descoped\n"))
        findings = briefing.staleness_scan(tmp_path)
        assert any(
            "build-plan-s.md has every chunk done or dropped" in f for f in findings
        ), findings

    def test_a_plan_claiming_an_existing_branch_is_not_reported(self, tmp_path: Path):
        # The paired negative, or the assertion above passes against a scan that
        # reports every branch-declaring plan.
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct,
            "build-plan-live.md",
            "---\nartifact: build-plan\nbranch: work\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n",
        )
        findings = briefing.staleness_scan(tmp_path)
        assert not any("not a branch in this repo" in f for f in findings), findings

    def test_an_unaskable_git_accuses_nobody(self, tmp_path: Path, monkeypatch):
        # `local_branches` returning None means "could not ask", which is not
        # evidence that the branch is missing. Treating the two alike would
        # accuse every plan in every repo where git is unavailable — the
        # fail-open shape, pointed the other way.
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct,
            "build-plan-gone.md",
            "---\nartifact: build-plan\nbranch: feat/long-merged\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n",
        )
        monkeypatch.setattr(gitstate, "local_branches", lambda _p: None)
        findings = briefing.staleness_scan(tmp_path)
        assert not any("not a branch in this repo" in f for f in findings), findings

    def test_two_claimants_are_a_broken_binding_and_the_briefing_names_both(
        self, tmp_path: Path
    ):
        # Two live plans claiming one branch is a broken binding, reported and
        # never resolved by precedence: the briefing names both claimants so the
        # author can archive or re-bind one. A session that learns of it by
        # watching a gate behave unexpectedly was told too late.
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        for name, boxes in (("a", "- [x] Chunk 01: shipped"), ("b", "- [ ] Chunk 01: open")):
            _plan(
                prawduct,
                f"build-plan-{name}.md",
                "---\nartifact: build-plan\nbranch: work\n---\n\n"
                f"## Status\n\n{boxes}\n",
            )
        findings = briefing.staleness_scan(tmp_path)
        text = briefing.assemble_session_briefing(tmp_path, findings)
        assert "== SESSION BRIEFING ==" in text
        line = next(ln for ln in text.splitlines() if "binding is broken" in ln)
        assert "2 live plans claim `work`" in line
        assert "build-plan-a.md" in line and "build-plan-b.md" in line
        # Reported in ONE place: repeating it as a staleness finding teaches the
        # reader to skip both copies, and neither plan governs, so neither is
        # this branch's to call stale.
        assert not any("build-plan-" in f for f in findings), findings

    def test_a_legacy_binding_names_its_route_and_the_remedy(self, tmp_path: Path):
        """A plan governing through the legacy window says so where the author
        reads: the advisory key and the `plan bind` command. Since Chunk 06 that
        sentence is the `plan-unbound-legacy` advisory's text and renders in the
        advisory block (pinned in tests/test_work_unit_probes.py), so the
        binding line no longer repeats it — before the sync there is no line
        here at all. A claimed plan in the same shape is the control — it has
        nothing to say either way."""
        from lib import probe_families
        from lib.advisory_store import clear_registry, run_sync_advisories

        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(prawduct, "build-plan.md", "## Status\n\n- [ ] Chunk 01: open\n")
        text = briefing.assemble_session_briefing(tmp_path, [])
        assert not any(ln.startswith("⚠ build plan:") for ln in text.splitlines())

        def synced_briefing() -> str:
            clear_registry()
            try:
                probe_families.register_all()
                run_sync_advisories(tmp_path)
                return briefing.assemble_session_briefing(tmp_path, [])
            finally:
                clear_registry()

        text = synced_briefing()
        line = next(ln for ln in text.splitlines() if work_unit.LEGACY_ADVISORY_KEY in ln)
        assert line.lstrip().startswith("• [work-unit]")
        assert work_unit.BIND_COMMAND in line

        _plan(prawduct, "build-plan.md", "---\nbranch: work\n---\n\n## Status\n\n- [ ] Chunk 01: open\n")
        assert work_unit.LEGACY_ADVISORY_KEY not in synced_briefing()

    def test_an_unbound_checkout_says_why_beside_the_work(self, tmp_path: Path):
        """Unbound is normal, so it qualifies the Work field rather than raising
        a warning — and it never borrows the plan another branch claims."""
        _init_git_repo(tmp_path, branch="chore")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text("")
        _plan(
            prawduct, "build-plan-a.md",
            "---\nartifact: build-plan\nscope: a\nbranch: work\n---\n\n"
            "# Build Plan — Other work\n\n## Status\n\n- [ ] Chunk 01: open\n",
        )
        text = briefing.assemble_session_briefing(tmp_path, [])
        work = next(ln for ln in text.splitlines() if ln.startswith("Project:"))
        assert "Work: none active (unbound: no live plan claims `chore`)" in work
        assert "Resume:" not in text

    def test_the_dangling_pointer_warning_defers_to_a_branch_claim(self, tmp_path: Path):
        # A plan claiming this branch outranks the scalar, so a stale pointer
        # misleads nobody — and a ⚠ that is usually wrong trains the reader to
        # scroll past it.
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "project-state.yaml").write_text(
            "active_build_plan: artifacts/build-plan-vanished.md\n"
        )
        _plan(
            prawduct,
            "build-plan-live.md",
            "---\nartifact: build-plan\nbranch: work\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n",
        )
        text = briefing.assemble_session_briefing(tmp_path, [])
        assert "points at a MISSING file" not in text

    def test_the_dangling_pointer_warning_still_fires_without_a_claim(
        self, tmp_path: Path
    ):
        """STH-5P2W's guard, unchanged where it is still true — the case the
        narrowing above must not have swallowed."""
        _init_git_repo(tmp_path, branch="work")
        prawduct = _prawduct(tmp_path)
        (prawduct / "artifacts").mkdir(exist_ok=True)
        (prawduct / "project-state.yaml").write_text(
            "active_build_plan: artifacts/build-plan-vanished.md\n"
        )
        text = briefing.assemble_session_briefing(tmp_path, [])
        assert "points at a MISSING file" in text


# --------------------------------------------------------------------------- #
# _extract_dependency_names
# --------------------------------------------------------------------------- #
class TestExtractDependencyNames:
    def test_requirements_txt_skips_comments_blanks_options_and_lowercases(self, tmp_path):
        f = tmp_path / "requirements.txt"
        f.write_text("# comment\n\nDjango==4.2\nrequests>=2\n-e .\n--index-url x\nPyYAML\n")
        assert briefing._extract_dependency_names(f) == ["django", "requests", "pyyaml"]

    def test_package_json_merges_deps_and_devdeps(self, tmp_path):
        f = tmp_path / "package.json"
        f.write_text(json.dumps({"dependencies": {"react": "1"}, "devDependencies": {"jest": "2"}}))
        assert briefing._extract_dependency_names(f) == ["react", "jest"]

    def test_package_json_malformed_returns_empty(self, tmp_path):
        f = tmp_path / "package.json"
        f.write_text("{not valid json")
        assert briefing._extract_dependency_names(f) == []

    def test_unknown_filename_returns_empty(self, tmp_path):
        f = tmp_path / "Cargo.toml"
        f.write_text("[package]\nname = 'x'\n")
        assert briefing._extract_dependency_names(f) == []

    def test_unreadable_file_returns_empty(self, tmp_path):
        assert briefing._extract_dependency_names(tmp_path / "nope.txt") == []


# --------------------------------------------------------------------------- #
# _get_product_name
# --------------------------------------------------------------------------- #
class TestGetProductName:
    def test_reads_name_under_product_identity(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: Acme\n")
        assert briefing._get_product_name(pr) == "Acme"

    def test_missing_file_is_unknown(self, tmp_path):
        assert briefing._get_product_name(_prawduct(tmp_path)) == "Unknown"

    def test_null_name_is_unknown(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: null\n")
        assert briefing._get_product_name(pr) == "Unknown"

    def test_template_placeholder_is_unknown(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: {{product_name}}\n")
        assert briefing._get_product_name(pr) == "Unknown"


# --------------------------------------------------------------------------- #
# _get_current_branch  (git subprocess)
# --------------------------------------------------------------------------- #
class TestGetCurrentBranch:
    def test_returns_actual_branch_in_repo(self, tmp_path):
        _init_git_repo(tmp_path, branch="feature/x")
        assert briefing._get_current_branch(tmp_path) == "feature/x"

    def test_non_git_dir_falls_back_to_main(self, tmp_path):
        assert briefing._get_current_branch(tmp_path) == "main"


# --------------------------------------------------------------------------- #
# _parse_wip
# --------------------------------------------------------------------------- #
class TestParseWip:
    def test_flat_format(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: build\n  size: small\n  type: feature\n"
        )
        assert briefing._parse_wip(pr, branch="anything") == {
            "description": "build", "size": "small", "type": "feature"
        }

    def test_branch_keyed_selects_named_branch(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n"
            "  main:\n    description: main work\n"
            "  feature/x:\n    description: x work\n    size: medium\n"
        )
        assert briefing._parse_wip(pr, branch="feature/x") == {
            "description": "x work", "size": "medium"
        }

    def test_branch_keyed_unknown_branch_is_empty(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  main:\n    description: main work\n"
        )
        assert briefing._parse_wip(pr, branch="nope") == {}

    def test_null_values_skipped(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: foo\n  size: null\n"
        )
        assert briefing._parse_wip(pr, branch="b") == {"description": "foo"}

    def test_missing_file_is_empty(self, tmp_path):
        assert briefing._parse_wip(_prawduct(tmp_path), branch="b") == {}


# --------------------------------------------------------------------------- #
# _parse_all_wip_branches
# --------------------------------------------------------------------------- #
class TestParseAllWipBranches:
    def test_branch_keyed_returns_all(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n"
            "  main:\n    description: m\n"
            "  feature/y:\n    description: y\n"
        )
        assert briefing._parse_all_wip_branches(pr) == {
            "main": {"description": "m"}, "feature/y": {"description": "y"}
        }

    def test_flat_returns_under_flat_key(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: flatwork\n  size: small\n"
        )
        assert briefing._parse_all_wip_branches(pr) == {
            "_flat": {"description": "flatwork", "size": "small"}
        }

    def test_missing_file_is_empty(self, tmp_path):
        assert briefing._parse_all_wip_branches(_prawduct(tmp_path)) == {}


# --------------------------------------------------------------------------- #
# _get_active_work  (the bound plan preferred over WIP; progress from plan_status)
# --------------------------------------------------------------------------- #
_TWO_CHUNK_PLAN = (
    "---\nscope: s\n---\n\n# Build Plan — from plan (2026-10-25)\n\n"
    "**Size**: small | **Type**: refactor\n\n"
    "## Build Chunks\n\n### Chunk 01: First\n\n### Chunk 02: Second\n"
)


def _bound_to(plan: Path) -> "work_unit.Binding":
    return work_unit.Binding("bound", "s", plan, "integration", None, "binding")


class TestGetActiveWork:
    """Renegotiated for #1051: the work context is read from the bound plan
    itself and its progress from ``plan_status`` — the earlier versions stubbed
    ``buildplan_refs._parse_build_plan_status``, which this function no longer
    calls, so a stub of it would now pass against any code."""

    def test_prefers_the_bound_plan_and_names_its_first_open_chunk(self, tmp_path):
        # `_get_active_work` takes the PROJECT dir rather than `.prawduct/`,
        # because the project dir is what resolves the branch's plan (BLD-7K3Q).
        pr = _prawduct(tmp_path)
        plan = pr / "plan.md"
        plan.write_text(_TWO_CHUNK_PLAN)
        (pr / "project-state.yaml").write_text("work_in_progress:\n  description: wip work\n")
        assert briefing._get_active_work(tmp_path, _bound_to(plan)) == {
            "description": "from plan", "size": "small", "type": "refactor",
            "current_chunk": "Chunk 01: First",
        }

    def test_the_first_open_chunk_moves_when_a_chunk_is_dropped(self, tmp_path):
        """The control for the test above: the answer is `plan_status`', so a
        `dropped:` declaration moves it — a reader of headings or boxes would
        still say 01."""
        pr = _prawduct(tmp_path)
        plan = pr / "plan.md"
        plan.write_text(_TWO_CHUNK_PLAN.replace(
            "scope: s\n", "scope: s\ndropped:\n  - 01: descoped\n"
        ))
        work = briefing._get_active_work(tmp_path, _bound_to(plan))
        assert work["current_chunk"] == "Chunk 02: Second"

    def test_an_unbound_checkout_reads_no_plan(self, tmp_path):
        """Reading a plan with no binding would be the borrowing an unbound
        binding refuses. The bound test above is the control: the same plan
        answers when it is bound."""
        pr = _prawduct(tmp_path)
        (pr / "plan.md").write_text(_TWO_CHUNK_PLAN)
        (pr / "project-state.yaml").write_text("work_in_progress:\n  description: wip work\n")
        assert briefing._get_active_work(tmp_path, _UNBOUND) == {"description": "wip work"}

    def test_falls_back_to_wip_when_the_plan_cannot_be_read(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: wip work\n"
        )
        assert briefing._get_active_work(tmp_path, _BOUND) == {"description": "wip work"}

    def test_a_finished_plan_is_reported_as_finished(self, tmp_path):
        """Renegotiated (#1051). This was `test_completed_plan_is_not_active_work`:
        a ticked-box plan fell back to WIP, because the handoff stamped it as the
        next session's **Task** "in progress" while `staleness_scan` said "all
        chunks complete" from the same bytes (SCN-4H9T). Both now read
        `plan_status`, and the work line says `finished` rather than naming a
        chunk — so the two cannot disagree, which was the defect — while a plan
        that stays live until it is archived is shown for what it is."""
        pr = _prawduct(tmp_path)
        plan = pr / "plan.md"
        plan.write_text(_TWO_CHUNK_PLAN.replace(
            "scope: s\n", "scope: s\ndropped:\n  - 01: descoped\n  - 02: descoped\n"
        ))
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: wip work\n"
        )
        work = briefing._get_active_work(tmp_path, _bound_to(plan))
        assert work["description"] == "from plan"
        assert work["current_chunk"] == briefing.CURRENT_CHUNK_FINISHED == "finished"

    def test_an_unreadable_heading_is_not_finished(self, tmp_path):
        """A plan whose only open entry is one `plan_status` could not read is
        UNFINISHED with nothing current — the line names that, never `finished`."""
        pr = _prawduct(tmp_path)
        plan = pr / "plan.md"
        plan.write_text(
            "---\nscope: s\n---\n\n# Build Plan — p\n\n## Build Chunks\n\n"
            "#### Chunk 01: too deep for the parser\n"
        )
        work = briefing._get_active_work(tmp_path, _bound_to(plan))
        assert work["current_chunk"] != briefing.CURRENT_CHUNK_FINISHED
        assert work["current_chunk"].startswith("unfinished, no readable chunk — ")


class TestResumeLine:
    """The briefing's `Resume:` line, end to end through `assemble_session_briefing`."""

    def _repo(self, tmp_path: Path, frontmatter_extra: str = "") -> Path:
        _init_git_repo(tmp_path, branch="feat/s")
        plan_dir = tmp_path / ".prawduct" / "artifacts"
        plan_dir.mkdir(parents=True)
        (plan_dir / "build-plan-s.md").write_text(_TWO_CHUNK_PLAN.replace(
            "scope: s\n", f"scope: s\nbranch: feat/s\n{frontmatter_extra}"
        ))
        return tmp_path

    def test_resume_names_the_first_open_chunk(self, tmp_path):
        text = briefing.assemble_session_briefing(self._repo(tmp_path), [])
        assert "\nResume: Chunk 01: First\n" in text + "\n"

    def test_resume_says_finished_when_every_chunk_is_dropped(self, tmp_path):
        repo = self._repo(tmp_path, "dropped:\n  - 01: x\n  - 02: y\n")
        text = briefing.assemble_session_briefing(repo, [])
        assert "\nResume: finished\n" in text + "\n"

    def test_the_handoff_carries_the_plan_status_table(self, tmp_path):
        """The handoff's progress block is `plan status`' table, read in-process
        from `plan_status` — the same columns, one row per chunk in plan order."""
        repo = self._repo(tmp_path, "dropped:\n  - 02: descoped\n")
        text = briefing.render_session_handoff(repo).text
        assert "**Current chunk**: Chunk 01: First\n" in text
        block = text.split("**Progress** (`prawduct-hook plan status`):\n```\n", 1)[1]
        rows = block.split("```", 1)[0].splitlines()
        assert rows[0].split() == ["chunk", "state", "fact", "date", "tags"]
        assert rows[1].split() == ["01", "open", "-", "-", "-"]
        assert rows[2].split() == ["02", "dropped", "-", "-", "-"]
        assert rows[3].strip() == "descoped", "a dropped chunk's reason is shown beneath it"


# --------------------------------------------------------------------------- #
# _get_work_in_progress  (one-line formatting)
# --------------------------------------------------------------------------- #
class TestGetWorkInProgress:
    def test_formats_with_qualifiers(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            briefing, "_get_active_work",
            lambda d: {"description": "do it", "size": "small", "type": "refactor"},
        )
        assert briefing._get_work_in_progress(tmp_path) == "do it (small, refactor)"

    def test_description_only(self, tmp_path, monkeypatch):
        monkeypatch.setattr(briefing, "_get_active_work", lambda d: {"description": "do it"})
        assert briefing._get_work_in_progress(tmp_path) == "do it"

    def test_none_active(self, tmp_path, monkeypatch):
        monkeypatch.setattr(briefing, "_get_active_work", lambda d: {})
        assert briefing._get_work_in_progress(tmp_path) == "none active"


# --------------------------------------------------------------------------- #
# _detect_worktrees  (porcelain parsing)
# --------------------------------------------------------------------------- #
class TestDetectWorktrees:
    """Faked at `gitstate.worktree_records`, the one porcelain parser (#843
    Decision 4); the parser's own cases live in test_stranded_work.py."""

    def test_non_git_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.setattr(briefing.gitstate, "worktree_records", lambda d: [])
        assert briefing._detect_worktrees(tmp_path) == []

    def test_a_failed_listing_returns_empty(self, tmp_path, monkeypatch):
        monkeypatch.setattr(briefing.gitstate, "worktree_records", lambda d: None)
        assert briefing._detect_worktrees(tmp_path) == []

    def test_single_worktree_returns_empty(self, tmp_path, monkeypatch):
        records = [{"worktree": str(tmp_path), "HEAD": "abc", "branch": "refs/heads/main"}]
        monkeypatch.setattr(briefing.gitstate, "worktree_records", lambda d: records)
        assert briefing._detect_worktrees(tmp_path) == []

    def test_multiple_worktrees_marks_active_and_parses_detached(self, tmp_path, monkeypatch):
        other = tmp_path.parent / "other-wt"
        records = [
            {"worktree": str(tmp_path), "HEAD": "a", "branch": "refs/heads/main"},
            {"worktree": str(other), "HEAD": "b", "detached": ""},
        ]
        monkeypatch.setattr(briefing.gitstate, "worktree_records", lambda d: records)
        wts = briefing._detect_worktrees(tmp_path)
        assert len(wts) == 2
        active = [w for w in wts if w["is_active"] == "true"]
        assert len(active) == 1 and active[0]["branch"] == "main"
        detached = [w for w in wts if w.get("branch") == "(detached)"]
        assert len(detached) == 1 and detached[0]["is_active"] == "false"


# --------------------------------------------------------------------------- #
# _get_other_branch_wip
# --------------------------------------------------------------------------- #
class TestGetOtherBranchWip:
    def test_excludes_current_and_flat_keeps_described(self, tmp_path, monkeypatch):
        monkeypatch.setattr(
            briefing, "_parse_all_wip_branches",
            lambda d: {
                "main": {"description": "main work"},
                "feature/a": {"description": "a work"},
                "feature/b": {},               # no description -> dropped
                "_flat": {"description": "flat"},  # _flat -> dropped
            },
        )
        result = briefing._get_other_branch_wip(tmp_path, current_branch="main")
        assert result == ["feature/a: a work"]


# --------------------------------------------------------------------------- #
# _extract_critical_rules
# --------------------------------------------------------------------------- #
class TestExtractCriticalRules:
    def test_missing_claude_md_returns_fallback(self, tmp_path):
        rules = briefing._extract_critical_rules(tmp_path)
        assert rules and all(r.startswith("- ") for r in rules)
        assert any("Never weaken a test" in r for r in rules)

    def test_extracts_bold_bullets_from_section(self, tmp_path):
        (tmp_path / "CLAUDE.md").write_text(
            "# Title\n\n## Critical Rules\n\n- **Do X** always\n- plain bullet ignored\n"
            "- **Do Y** never\n\n## Next\n- **Not a rule** here\n"
        )
        rules = briefing._extract_critical_rules(tmp_path)
        assert rules == ["- **Do X** always", "- **Do Y** never"]

    def test_reads_the_rules_from_an_imported_agents_md(self, tmp_path):
        """Since #942 the contract can live in AGENTS.md with CLAUDE.md the one
        line `@AGENTS.md`; Claude loads both, so the rules are read from both."""
        (tmp_path / "CLAUDE.md").write_text("@AGENTS.md\n")
        (tmp_path / "AGENTS.md").write_text(
            "# Contract\n\n## Critical Rules\n\n- **Do Z** always\n"
        )
        assert briefing._extract_critical_rules(tmp_path) == ["- **Do Z** always"]

    def test_an_agents_md_with_no_claude_md_is_read(self, tmp_path):
        """With no CLAUDE.md, Claude Code reads AGENTS.md natively, so its rules
        are the session's rules (before #942 the briefing fell back to its
        defaults here)."""
        (tmp_path / "AGENTS.md").write_text("## Critical Rules\n\n- **Only here**\n")
        assert briefing._extract_critical_rules(tmp_path) == ["- **Only here**"]

    def test_one_file_behind_two_names_is_read_once(self, tmp_path):
        """CLAUDE.md symlinked to AGENTS.md is one file; read twice, every
        Critical Rule would be listed twice and every line counted twice."""
        import os

        (tmp_path / "AGENTS.md").write_text(
            "@AGENTS.md\n\n## Critical Rules\n\n- **Once**\n"
        )
        os.symlink("AGENTS.md", tmp_path / "CLAUDE.md")
        assert briefing._extract_critical_rules(tmp_path) == ["- **Once**"]
        assert len(briefing._loaded_instruction_files(tmp_path)) == 1

    def test_an_agents_md_nothing_imports_is_not_read(self, tmp_path):
        """Claude Code does not load an AGENTS.md beside a CLAUDE.md that does
        not import it, so its rules are not the session's rules."""
        (tmp_path / "CLAUDE.md").write_text("## Critical Rules\n\n- **Mine** only\n")
        (tmp_path / "AGENTS.md").write_text("## Critical Rules\n\n- **Not loaded**\n")
        assert briefing._extract_critical_rules(tmp_path) == ["- **Mine** only"]

    def test_section_without_bold_bullets_falls_back(self, tmp_path):
        (tmp_path / "CLAUDE.md").write_text("## Critical Rules\n\n- plain only\n")
        rules = briefing._extract_critical_rules(tmp_path)
        assert any("Fix the code" in r for r in rules)  # fallback set


# --------------------------------------------------------------------------- #
# generate_subagent_briefing
# --------------------------------------------------------------------------- #
class TestGenerateSubagentBriefing:
    def test_writes_file_with_name_and_rules(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: Widget\n")
        briefing.generate_subagent_briefing(tmp_path)
        text = (pr / ".subagent-briefing.md").read_text()
        assert "# Subagent Briefing — Widget" in text
        assert "## Governance Rules" in text

    def test_no_learnings_section_even_when_a_corpus_is_present(self, tmp_path):
        """The rules are `.claude/rules/` files the harness loads for a subagent
        too, so the briefing embeds no copy of them.

        Both corpora are written, because "absent" has to hold against the file
        the embedding used to read (`.prawduct/learnings.md`) AND against the
        one rules live in now — a briefing that quietly re-pointed at the new
        home would still be spending a subagent's context on a duplicate. The
        positive assertions are what keep the two negatives honest: without them
        a generator that wrote nothing at all would pass.
        """
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: Widget\n")
        (pr / "artifacts").mkdir(exist_ok=True)
        (pr / "artifacts" / "project-preferences.md").write_text(
            "# Preferences\n\n- **Testing**: pytest-marker-xyz\n"
        )
        (pr / "learnings.md").write_text("# Learnings\n- legacy-corpus-marker\n")
        rules = tmp_path / ".claude" / "rules" / "learnings"
        rules.mkdir(parents=True)
        (rules / "core.md").write_text("# Learnings — core\n\n### new-corpus-marker\n")

        briefing.generate_subagent_briefing(tmp_path)
        text = (pr / ".subagent-briefing.md").read_text()

        assert "# Subagent Briefing — Widget" in text
        assert "## Governance Rules" in text
        assert "## Project Preferences" in text and "pytest-marker-xyz" in text
        assert "## Active Learnings" not in text
        assert "legacy-corpus-marker" not in text
        assert "new-corpus-marker" not in text

    def test_no_prawduct_dir_is_noop(self, tmp_path):
        # project dir has no .prawduct -> returns without writing
        briefing.generate_subagent_briefing(tmp_path)
        assert not (tmp_path / ".prawduct").exists()


# --------------------------------------------------------------------------- #
# _git_session_commits  (git subprocess)
# --------------------------------------------------------------------------- #
class TestGitSessionCommits:
    def test_no_session_start_returns_empty(self, tmp_path):
        _prawduct(tmp_path)
        assert briefing._git_session_commits(tmp_path) == []

    def test_lists_commits_since_session_start(self, tmp_path):
        _init_git_repo(tmp_path)
        pr = _prawduct(tmp_path)
        (pr / ".session-start").write_text("2000-01-01T00:00:00Z")
        commits = briefing._git_session_commits(tmp_path)
        assert any("init commit" in c for c in commits)


# --------------------------------------------------------------------------- #
# _summarize_critic_findings
# --------------------------------------------------------------------------- #
class TestSummarizeCriticFindings:
    def test_missing_file_returns_none(self, tmp_path):
        assert briefing._summarize_critic_findings(_prawduct(tmp_path)) is None

    def test_empty_summary_and_findings_returns_none(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({"summary": "", "findings": []}))
        assert briefing._summarize_critic_findings(pr) is None

    def test_a_superseded_record_says_so_before_anything_it_qualifies(self, tmp_path):
        """The marker `critic-begin` stamps must survive into THIS renderer.

        `_mark_cache_superseded` writes `superseded_by`/`superseded_at`/
        `superseded_notice` first in the record so a direct reader meets them
        before the findings and the `next_action` they qualify — but this
        function reads the same file and rebuilds the section field by field, so
        it dropped all three and presented a superseded review's counts and
        `NEXT-ACTION:` as current. That reader is the one the marker was written
        for: definitionally the builder who lost the reviewer's report, and so
        the one who cannot compare what they are holding against a review id
        they never saw.

        Reachable in normal operation despite `clear` refusing to run while a
        review is active: a dispatched review's marker expires by TTL and is
        swept at the next session boundary, so the record outlives every
        in-session signal that a newer review was dispatched.
        """
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "superseded_by": "rev-20260805T165453Z-2cf52cde",
            "superseded_at": "2026-08-05T16:55:14Z",
            "superseded_notice": "SUPERSEDED — …",
            "summary": "0 blocking, 4 warning, 0 note across 3 reviewer(s).",
            "findings": [{"severity": "warning", "summary": "a stale warning"}],
            "next_action": "0 blocking — THE REVIEW IS OVER.",
        }))
        out = briefing._summarize_critic_findings(pr)
        assert out is not None
        assert "SUPERSEDED" in out
        assert "rev-20260805T165453Z-2cf52cde" in out, "name the review that displaced it"
        # BEFORE the summary and the directive it qualifies — a reader that stops
        # early must stop on the warning, not on the stale next_action.
        assert out.index("SUPERSEDED") < out.index("0 blocking, 4 warning")
        assert out.index("SUPERSEDED") < out.index("NEXT-ACTION")

    def test_an_unsuperseded_record_carries_no_marker_prose(self, tmp_path):
        """The ordinary case stays clean — the notice appears only when the
        record actually carries the marker, so its presence is information."""
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "summary": "0 blocking, 0 warning, 0 note across 1 reviewer(s).",
            "findings": [],
            "next_action": "0 blocking — THE REVIEW IS OVER.",
        }))
        out = briefing._summarize_critic_findings(pr)
        assert out is not None
        assert "SUPERSEDED" not in out

    def test_an_unreadable_record_says_so_rather_than_going_quiet(self, tmp_path):
        """A record that EXISTS but cannot be parsed is not the same answer as
        no record, and rendering them identically is the failure this whole
        surface exists to prevent.

        `None` drops the entire `## Critic Findings` section from the briefing,
        which reads exactly like "no review has run" — and the reader here is
        definitionally the builder who lost the reviewer's report across
        `/clear`, the one context where that difference decides whether a round
        gets run. The missing-FIELD paths are covered above; this is the
        missing-RECORD path.

        Same rule its sibling advisory follows in `coverage.diagnose_fix_churn`
        (`unavailable` vs `None`), and the same learning both cite: "'advice
        fails soft' is not 'advice fails silent'."
        """
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text('{"summary": "truncated mid-w')
        out = briefing._summarize_critic_findings(pr)
        assert out is not None, (
            "an unparseable findings record renders identically to no review "
            "having run — the builder inherits silence and re-reviews"
        )
        assert "could not be read" in out
        assert "NOT a statement" in out, "the degraded path must name its consequence"
        assert "critic-consolidate" in out, "and the route back to the real record"

    def test_counts_and_lists_blocking_and_warnings(self, tmp_path):
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "summary": "Review done.",
            "findings": [
                {"severity": "blocking", "summary": "must fix"},
                {"severity": "warning", "summary": "should fix"},
                {"severity": "note", "summary": "fyi"},
            ],
        }))
        out = briefing._summarize_critic_findings(pr)
        assert "Review done." in out
        assert "1 blocking" in out and "1 warning" in out and "1 note" in out
        assert "BLOCKING: must fix" in out and "WARNING: should fix" in out

    def test_next_action_reaches_the_cross_session_builder(self, tmp_path):
        """The handoff is the ONLY carrier of the loop-termination rule that
        survives `/clear`, and its reader is by definition the one who lost the
        reviewer's report — so a silent loss here is unobservable in-session,
        which is the exact failure mode this whole change exists to close.
        Every sibling carrier is pinned; this one was not."""
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "summary": "0 blocking, 4 warning, 2 note.",
            "findings": [{"severity": "warning", "summary": "should fix"}],
            "next_action": "0 blocking — THE REVIEW IS OVER. They gate NOTHING.",
        }))
        out = briefing._summarize_critic_findings(pr)
        assert "NEXT-ACTION: 0 blocking — THE REVIEW IS OVER" in out
        # Inheriting a warning list with no statement that warnings gate
        # nothing is the state the measured ten-round failure started from.
        assert out.index("1 warning") < out.index("NEXT-ACTION:")

    def test_next_action_survives_a_clean_pass_with_no_findings(self, tmp_path):
        """The clean pass is where "the review is over" is the entire message,
        and it is the one shape the early `not summary and not findings` return
        can swallow: with an empty `findings` list, only the summary keeps the
        record from short-circuiting to `None` and taking `next_action` with it.
        Pinned with a summary present because that is what `fact_to_cache_record`
        writes; the summary-less case is `test_empty_summary_and_findings_returns_none`."""
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "summary": "0 blocking, 0 warning, 0 note across 1 reviewer(s).",
            "findings": [],
            "next_action": "0 blocking, 0 other findings — THE REVIEW IS OVER.",
        }))
        out = briefing._summarize_critic_findings(pr)
        assert out is not None
        assert "NEXT-ACTION: 0 blocking, 0 other findings" in out

    def test_a_record_without_next_action_still_summarizes(self, tmp_path):
        # Records written before the field existed must not lose their summary.
        # In a git repo, as every governed product is: without one the evidence
        # store cannot be read, and the section rightly says so under the record
        # rather than letting it stand as the branch's whole story (#334).
        _init_git_repo(tmp_path)
        pr = _prawduct(tmp_path)
        (pr / ".critic-findings.json").write_text(json.dumps({
            "summary": "Legacy record.", "findings": [],
        }))
        out = briefing._summarize_critic_findings(pr)
        assert out == "Legacy record."


# --------------------------------------------------------------------------- #
# generate_session_handoff
# --------------------------------------------------------------------------- #
class TestGenerateSessionHandoff:
    def test_assembles_wip_and_reflection_sections(self, tmp_path, monkeypatch):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text(
            "work_in_progress:\n  description: ship it\n  current_chunk: C3\n"
        )
        (pr / ".session-reflected").write_text("learned a thing during this session here")
        monkeypatch.setattr(briefing.gitstate, "_get_session_changed_files", lambda d: [])
        briefing.generate_session_handoff(tmp_path)
        text = (pr / ".session-handoff.md").read_text()
        assert "## Work In Progress" in text and "ship it" in text
        assert "**Current chunk**: C3" in text
        assert "## Previous Session Reflection" in text and "learned a thing" in text

    def test_no_content_writes_nothing(self, tmp_path, monkeypatch):
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: X\n")  # no WIP
        monkeypatch.setattr(briefing.gitstate, "_get_session_changed_files", lambda d: [])
        briefing.generate_session_handoff(tmp_path)
        assert not (pr / ".session-handoff.md").exists()

    def test_no_prawduct_dir_is_noop(self, tmp_path):
        briefing.generate_session_handoff(tmp_path)
        assert not (tmp_path / ".prawduct").exists()


# --------------------------------------------------------------------------- #
# _check_previous_session_gates  (governance warnings — delegates to siblings)
# --------------------------------------------------------------------------- #
class TestCheckPreviousSessionGates:
    """Renegotiated for #1051: the arming question is `plan_status.gate_arms`,
    the one predicate `cmd_stop` reads — run for real here, not stubbed. The
    earlier `_patch` stubbed `_has_active_build_plan_file` (an unticked-box
    count) and `_has_build_plan_in_state` (a project-state chunk scan), neither
    of which the briefing reads any more; `build_plan` now chooses the binding:
    bound to a live plan file whose every box is TICKED (which the old count
    read as "nothing to govern"), or unbound."""

    def _patch(self, monkeypatch, *, judgeable=True, changed=None,
               waivers=None, build_plan=True, tmp_path=None):
        # Both halves read the session's WORK span (the helper cmd_stop's gates
        # read), so the span is the one input: `judgeable` and the changed paths.
        if changed is None:
            changed = ["x.py"] if judgeable else []
        monkeypatch.setattr(
            briefing.gates, "session_work_span",
            lambda d, s=None: {"changed": changed, "judgeable": judgeable, "source": "base-tree"},
        )
        monkeypatch.setattr(briefing.gates, "_read_gates_waived", lambda d: waivers or {})
        binding = _UNBOUND
        if build_plan:
            plan = _plan(
                _prawduct(tmp_path), "build-plan-s.md",
                "---\nscope: s\n---\n\n## Status\n\n- [x] Chunk 01: a\n- [x] Chunk 02: b\n",
            )
            binding = work_unit.Binding("bound", "s", plan, "integration", None, "binding")
        monkeypatch.setattr(briefing.work_unit, "resolve", lambda d, **_k: binding)
        monkeypatch.setattr(
            briefing.gates, "session_review_verdict", lambda d, **_kw: {"status": "uncovered", "reason": "no facts"}
        )

    def test_no_changes_short_circuits(self, tmp_path, monkeypatch):
        self._patch(monkeypatch, judgeable=False, build_plan=False)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_missing_reflection_warns(self, tmp_path, monkeypatch):
        _prawduct(tmp_path)
        self._patch(monkeypatch, build_plan=False)  # isolate reflection gate
        assert "reflection not captured" in briefing._check_previous_session_gates(tmp_path)

    def test_doc_only_skips_reflection(self, tmp_path, monkeypatch):
        _prawduct(tmp_path)
        self._patch(monkeypatch, judgeable=False, changed=["README.md"], build_plan=False)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_reflection_waiver_skips(self, tmp_path, monkeypatch):
        _prawduct(tmp_path)
        self._patch(monkeypatch, waivers={"reflection": "n/a"}, build_plan=False)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_shaped_reflection_no_warning(self, tmp_path, monkeypatch):
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text(SHAPED_REFLECTION)
        self._patch(monkeypatch, build_plan=False)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_a_shapeless_sixty_characters_warns(self, tmp_path, monkeypatch):
        """The advisory grades SHAPE, as the Stop gate does — sixty characters
        with no expected/actual and no root-cause line passed the old floor and
        blocks at session end, which is the advisory/gate divergence this pins."""
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text("x" * 60)
        self._patch(monkeypatch, build_plan=False)
        assert "reflection not captured" in briefing._check_previous_session_gates(tmp_path)

    def test_committed_work_with_clean_porcelain_still_warns(self, tmp_path, monkeypatch):
        """A session that committed its code has clean porcelain and a non-empty
        work span; the Stop gate blocks on the span, so the advisory must too."""
        _prawduct(tmp_path)
        self._patch(monkeypatch, judgeable=True, build_plan=False)
        assert "reflection not captured" in briefing._check_previous_session_gates(tmp_path)

    def test_a_bound_all_ticked_plan_arms_the_critic_advisory(self, tmp_path, monkeypatch):
        """Was `test_build_plan_with_code_and_no_findings_warns_critic`, over a
        stubbed `_has_active_build_plan_file`. A bound live plan arms the
        advisory however many boxes are ticked — a tick cannot disarm it (ST2),
        which the old unticked count did. The unbound case is the control."""
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text(SHAPED_REFLECTION)  # silence reflection gate
        self._patch(monkeypatch, build_plan=True, tmp_path=tmp_path)
        assert "Critic review not recorded" in briefing._check_previous_session_gates(tmp_path)
        monkeypatch.setattr(briefing.work_unit, "resolve", lambda d, **_k: _UNBOUND)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_the_advisory_and_the_stop_gate_share_one_arming_predicate(self, tmp_path, monkeypatch):
        """The briefing asks `plan_status.gate_arms` — the function `cmd_stop`
        asks — so stubbing it to False silences the advisory on a bound plan."""
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text(SHAPED_REFLECTION)
        self._patch(monkeypatch, build_plan=True, tmp_path=tmp_path)
        monkeypatch.setattr(briefing.plan_status, "gate_arms", lambda b: False)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_a_broken_binding_arms_the_critic_advisory(self, tmp_path, monkeypatch):
        """Authority fails closed: two plans claiming the branch is not "no
        plan", so the advisory the Stop gate mirrors still fires. The unbound
        case beside it is the control."""
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text(SHAPED_REFLECTION)
        self._patch(monkeypatch, build_plan=False)
        monkeypatch.setattr(briefing.work_unit, "resolve", lambda d, **_k: _BROKEN)
        assert "Critic review not recorded" in briefing._check_previous_session_gates(tmp_path)
        monkeypatch.setattr(briefing.work_unit, "resolve", lambda d, **_k: _UNBOUND)
        assert briefing._check_previous_session_gates(tmp_path) == []

    def test_critic_waiver_skips_critic_gate(self, tmp_path, monkeypatch):
        pr = _prawduct(tmp_path)
        (pr / ".session-reflected").write_text(SHAPED_REFLECTION)
        self._patch(monkeypatch, build_plan=True, waivers={"critic": "n/a"}, tmp_path=tmp_path)
        assert briefing._check_previous_session_gates(tmp_path) == []


# --------------------------------------------------------------------------- #
# assemble_session_briefing  (optional-section branches)
# --------------------------------------------------------------------------- #
class TestAssembleSessionBriefingSections:
    def _state(self, tmp_path, body: str) -> Path:
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: P\n" + body)
        return pr

    def test_resume_and_truncated_context(self, tmp_path, monkeypatch):
        pr = self._state(tmp_path, "")
        long_ctx = "C" * 300
        monkeypatch.setattr(
            briefing, "_get_active_work",
            lambda d, *_: {"description": "w", "current_chunk": "CH1", "context": long_ctx},
        )
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Resume: CH1" in out
        ctx_line = next(line for line in out.splitlines() if line.startswith("Context: "))
        assert ctx_line.endswith("...") and len(ctx_line) < 300

    def test_other_branches_section(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        monkeypatch.setattr(briefing, "_get_other_branch_wip",
                            lambda d, cb: ["feature/z: z work"])
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Other active branches: 1" in out and "feature/z: z work" in out

    def test_worktree_orientation_without_sibling_enumeration(self, tmp_path, monkeypatch):
        # The briefing orients the agent to ITS worktree but must NOT enumerate
        # sibling worktrees' branches/paths — that list read as a menu of
        # adoptable work and lured agents into working in the wrong worktree.
        self._state(tmp_path, "")
        monkeypatch.setattr(briefing, "_detect_worktrees", lambda d: [
            {"path": "/a", "branch": "main", "is_active": "true"},
            {"path": "/b", "branch": "side", "is_active": "false"},
        ])
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "operating on 'main'" in out
        assert "scoped to THIS worktree only" in out
        # The orientation line and the worktree-count line give ONE rule: the
        # delegate-worktree advisory legitimately directs cleanup elsewhere, so a
        # flat prohibition here would contradict it one line down.
        assert "do not read or modify them unless the user or an advisory asks you to" in out
        assert "do not read or modify them." not in out
        # Regression guard: the old "- <branch> @ <path>" sibling enumeration must not
        # return. Guard the enumeration format and the sibling path — not the bare word
        # "side", which collides with "conSIDEr" elsewhere in the briefing vocabulary.
        assert "- side @ /b" not in out
        assert "/b" not in out

    def test_sibling_worktrees_are_counted_never_named(self, tmp_path):
        """A real idle sibling worktree reaches the briefing as a count; its path
        and branch, like the sibling in the test above, must not (#410). A
        stranded branch does not reach the briefing at all: it travels as its
        own advisory."""
        from lib import stranded_work

        def git(cwd, *args):
            subprocess.run(
                ["git", "-c", "commit.gpgsign=false",
                 "-c", "init.defaultBranch=main", *args],
                cwd=str(cwd), check=True, capture_output=True,
            )
        repo = tmp_path / "repo"
        git(tmp_path, "init", "-q", "--bare", str(tmp_path / "origin.git"))
        git(tmp_path, "init", "-q", str(repo))
        self._state(repo, "")
        (repo / "a.txt").write_text("a")
        git(repo, "add", "a.txt")
        git(repo, "commit", "-q", "-m", "a")
        git(repo, "remote", "add", "origin", str(tmp_path / "origin.git"))
        git(repo, "push", "-q", "origin", "main")
        wt = tmp_path / "sibling-secret-path"
        git(repo, "worktree", "add", "-q", "-b", "fix/secret-sibling-branch", str(wt))
        git(repo, "switch", "-q", "-c", "fix/stranded-elsewhere")
        (repo / "b.txt").write_text("b")
        git(repo, "add", "b.txt")
        git(repo, "commit", "-q", "-m", "b")
        git(repo, "switch", "-q", "main")
        old = TEST_NOW_EPOCH - 30 * 86400
        for p in wt.rglob("*"):
            os.utime(p, (old, old), follow_symlinks=False)
        gitdir = subprocess.run(["git", "rev-parse", "--absolute-git-dir"], cwd=str(wt),
                                capture_output=True, text=True, check=True).stdout.strip()
        os.utime(Path(gitdir) / "logs" / "HEAD", (old, old))
        out = briefing.assemble_session_briefing(repo, [])

        line = next((ln for ln in out.splitlines() if ln.startswith("Worktrees:")), None)
        assert line is not None, "positive control: the idle sibling is reported"
        assert "1 idle 7+ days" in line
        for name in ("sibling-secret-path", "secret-sibling-branch", "stranded-elsewhere"):
            assert name not in out

    def test_no_worktree_line_when_there_is_nothing_to_say(self, tmp_path, monkeypatch):
        from lib import stranded_work
        self._state(tmp_path, "")
        monkeypatch.setattr(stranded_work, "scan", lambda d, **k: stranded_work.Report())
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Worktrees:" not in out

    def test_the_briefing_never_pays_for_the_branch_scan(self, tmp_path, monkeypatch):
        """Stranded branches reach the session through their advisory, which
        runs its own scan; the briefing asking too would walk every branch twice
        at every session start."""
        from lib import stranded_work
        self._state(tmp_path, "")
        calls = []
        monkeypatch.setattr(stranded_work, "scan", lambda d, **k: calls.append(k) or stranded_work.Report())
        briefing.assemble_session_briefing(tmp_path, [])
        assert calls == [{"branches": False}]

    def test_a_raising_scan_costs_its_own_line_only(self, tmp_path, monkeypatch):
        """The scan fails soft by contract; if the contract is ever wrong, one
        line — not the whole briefing — is what is lost."""
        from lib import stranded_work
        self._state(tmp_path, "")

        def boom(d, **k):
            raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid start byte")
        monkeypatch.setattr(stranded_work, "scan", boom)

        out = briefing.assemble_session_briefing(tmp_path, [])

        assert "== SESSION BRIEFING ==" in out and "Project: P" in out
        assert "Worktrees: could not check sibling worktrees (UnicodeDecodeError)" in out

    def test_staleness_lines_rendered(self, tmp_path):
        self._state(tmp_path, "")
        out = briefing.assemble_session_briefing(tmp_path, ["thing A", "thing B"])
        assert "Stale: thing A" in out and "Stale: thing B" in out

    def test_dangling_build_plan_pointer_warns_loudly(self, tmp_path):
        # STH-5P2W: a SET pointer resolving to no file = governance is blind;
        # the briefing must say so (this failure shipped silently once).
        self._state(tmp_path, "active_build_plan: artifacts/gone-plan.md\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "active_build_plan" in out and "MISSING" in out
        assert "gone-plan.md" in out
        assert "no active plan" in out  # the consequence is taught

    def test_pointer_to_existing_plan_no_warning(self, tmp_path):
        pr = self._state(tmp_path, "active_build_plan: artifacts/x-plan.md\n")
        (pr / "artifacts").mkdir(exist_ok=True)
        (pr / "artifacts" / "x-plan.md").write_text("# plan\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "MISSING" not in out

    def test_repo_relative_pointer_to_existing_plan_no_warning(self, tmp_path):
        # The repo-relative spelling now RESOLVES (stripped prefix) — no warning.
        pr = self._state(tmp_path, "active_build_plan: .prawduct/artifacts/x-plan.md\n")
        (pr / "artifacts").mkdir(exist_ok=True)
        (pr / "artifacts" / "x-plan.md").write_text("# plan\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "MISSING" not in out

    def test_unset_pointer_no_warning(self, tmp_path):
        self._state(tmp_path, "")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "active_build_plan" not in out

    def test_null_pointer_no_warning(self, tmp_path):
        # VWS-7N3K: `active_build_plan: null` is the canonical "no active plan"
        # opt-out — it must NOT trip the dangling-pointer guard (which used to
        # mis-fire with "'null' resolved to .prawduct/null").
        self._state(tmp_path, "active_build_plan: null\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "MISSING" not in out
        assert ".prawduct/null" not in out

    def test_handoff_pointer_when_present(self, tmp_path):
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text("prior")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Previous session context available" in out

    def test_handoff_pointer_on_a_continuation_leads_with_applicability(self, tmp_path):
        # SCN-5B8Q Chunk 02: the pointer is boundary-scoped, the briefing carrying
        # it is not. On resume/compact/fork the reader's transcript already covers
        # the handoff, so the line must lead with THAT fact — source is the fact,
        # age is only a proxy for it.
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text("prior")
        out = briefing.assemble_session_briefing(tmp_path, [], continuation=True)
        pointer = next(ln for ln in out.splitlines() if ".session-handoff.md" in ln)
        assert "predates THIS session" in pointer
        assert "continuation" in pointer
        # Applicability LEADS; age trails it rather than opening the line.
        assert pointer.index("predates THIS session") < pointer.index("(just now)")
        # ...and it is never withheld: advice fails soft, so the path is still named.
        assert ".prawduct/.session-handoff.md" in pointer

    def test_handoff_pointer_at_a_boundary_is_unchanged_but_dated(self, tmp_path):
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text("prior")
        out = briefing.assemble_session_briefing(tmp_path, [], continuation=False)
        assert (
            "Previous session context available: read .prawduct/.session-handoff.md (just now)"
            in out
        )
        assert "predates THIS session" not in out

    def test_a_handoff_without_a_forward_note_is_not_offered_as_context(self, tmp_path):
        # The first governed session after an onboarding discovery read "Previous
        # session context available" over a handoff that only listed one changed
        # file, and reported a handoff document it had yet to read.
        pr = self._state(tmp_path, "")
        sections = briefing._no_forward_note_section([".prawduct/project-state.yaml"], [])
        (pr / ".session-handoff.md").write_text(
            "# Session Handoff\n\n" + "\n".join(sections), encoding="utf-8"
        )
        out = briefing.assemble_session_briefing(tmp_path, [], continuation=False)
        pointer = next(ln for ln in out.splitlines() if ".session-handoff.md" in ln)
        assert pointer.startswith("Previous session left no forward note")
        assert "context available" not in pointer
        assert ".prawduct/.session-handoff.md (just now)" in pointer

    def test_a_handoff_with_a_forward_note_keeps_the_context_pointer(self, tmp_path):
        # Control: the heading is what flips it, not the file being machine-made.
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text(
            "# Session Handoff\n\n## Forward Notes\nPlanning is next.\n", encoding="utf-8"
        )
        out = briefing.assemble_session_briefing(tmp_path, [], continuation=False)
        assert "Previous session context available" in out
        assert "no forward note" not in out

    def test_a_continuation_pointer_ignores_the_forward_note_heading(self, tmp_path):
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text(
            briefing.NO_FORWARD_NOTE_HEADING + "\n", encoding="utf-8"
        )
        out = briefing.assemble_session_briefing(tmp_path, [], continuation=True)
        assert "predates THIS session" in out

    def test_handoff_pointer_defaults_to_the_boundary_reading(self, tmp_path):
        # A caller that does not know its source must not be told a possibly-false
        # thing about its own context.
        pr = self._state(tmp_path, "")
        (pr / ".session-handoff.md").write_text("prior")
        assert "predates THIS session" not in briefing.assemble_session_briefing(tmp_path, [])

    def test_handoff_pointer_reports_a_real_age(self, tmp_path):
        pr = self._state(tmp_path, "")
        handoff = pr / ".session-handoff.md"
        handoff.write_text("prior")
        old = TEST_NOW_EPOCH - 3 * 86400
        os.utime(handoff, (old, old))
        for continuation in (False, True):
            out = briefing.assemble_session_briefing(tmp_path, [], continuation=continuation)
            assert "(3d old)" in out, continuation

    def test_a_handoff_written_during_the_run_reads_as_just_now(self, tmp_path):
        """Its mtime is after the suite clock's instant, so its age is below zero: fresh, not
        unknown and not old."""
        pr = self._state(tmp_path, "")
        handoff = pr / ".session-handoff.md"
        handoff.write_text("prior")
        assert handoff.stat().st_mtime > TEST_NOW_EPOCH, "precondition: after the pin"
        pointer = briefing._handoff_pointer(handoff, continuation=False)
        assert "just now" in pointer and "age unknown" not in pointer and "d old" not in pointer

    def test_handoff_pointer_survives_an_unreadable_mtime(self, tmp_path):
        # An unreadable stat is a reason to say LESS, never a reason to withhold
        # the pointer — the handoff is advice, and advice fails soft.
        gone = tmp_path / "nope" / ".session-handoff.md"  # stat() raises OSError
        for continuation in (False, True):
            pointer = briefing._handoff_pointer(gone, continuation=continuation)
            assert ".prawduct/.session-handoff.md" in pointer
            assert "old)" not in pointer and "just now" not in pointer
        assert "predates THIS session" in briefing._handoff_pointer(gone, continuation=True)

    def test_backlog_count(self, tmp_path):
        pr = self._state(tmp_path, "")
        (pr / "backlog.md").write_text("# Backlog\n## Open\n- [A-1] one\n- [A-2] two\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Backlog: 2 pending (/prawduct:backlog to triage)" in out

    def test_backlog_excludes_resolved_section_and_strikethrough(self, tmp_path):
        pr = self._state(tmp_path, "")
        (pr / "backlog.md").write_text(
            "# Backlog\n## Open\n- [A-1] keep\n- ~~[A-2] struck~~\n## Resolved\n- [A-3] done\n"
        )
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "Backlog: 1 pending" in out

    def test_size_warning_counts_the_imported_agents_md(self, tmp_path):
        """The size check measures what Claude loads: a one-line CLAUDE.md that
        imports a 260-line AGENTS.md is a 260-line contract."""
        self._state(tmp_path, "")
        (tmp_path / "CLAUDE.md").write_text("@AGENTS.md\n")
        (tmp_path / "AGENTS.md").write_text("\n".join(f"line {i}" for i in range(260)))
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "CLAUDE.md + AGENTS.md are large" in out

    def test_claude_md_size_warning_over_threshold(self, tmp_path):
        self._state(tmp_path, "")
        (tmp_path / "CLAUDE.md").write_text("\n".join(f"line {i}" for i in range(260)))
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "CLAUDE.md is large" in out

    def test_active_advisories_section(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        monkeypatch.setattr(briefing.gitstate, "_read_advisory_store", lambda d: {"advisories": [
            {"id": "ADV-1", "state": "active", "feature": "feat", "trigger_summary": "do x",
             "owner_action": "Decide whether y.", "recommended_action": "/prawduct:doctor",
             "priority": "warn", "triggered_at": "2026-01-01"},
        ]})
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "ADVISORIES (post-sync, 1 active):" in out
        assert "• [feat] do x (id: ADV-1)" in out
        assert "owner → Decide whether y." in out
        assert "agent → /prawduct:doctor" in out
        assert "Dismiss any of these: /prawduct:advisory dismiss <id>" in out

    def test_the_single_untyped_action_line_is_gone_from_the_renderer(self, tmp_path, monkeypatch):
        """A "renders-but-doesn't-resolve" leak is a surface, not a line: assert the
        bad form is ABSENT rather than only that the good form is present. `→ Run`
        prefixed one untyped field, which produced `→ Run no action needed` for a
        probe with no command and handed owners `prawduct-hook` invocations to type.
        """
        self._state(tmp_path, "")
        monkeypatch.setattr(briefing.gitstate, "_read_advisory_store", lambda d: {"advisories": [
            {"id": "ADV-1", "state": "active", "feature": "feat", "trigger_summary": "do x",
             "owner_action": "Decide whether y.", "recommended_action": "prawduct-hook fix",
             "priority": "info", "triggered_at": "2026-01-01"},
        ]})
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "→ Run " not in out
        # And the dismissal hint is not repeated under every entry.
        assert out.count("/prawduct:advisory dismiss") == 1

    def test_owner_line_is_rendered_even_when_the_field_is_absent(self, tmp_path, monkeypatch):
        """A store written before the two-audience schema, or a probe not yet
        carrying it. Absence must read as "approval only", never as a missing line —
        a fail-soft path that renders a signal's inverse is worse than one that
        renders nothing (`learnings.md`: audit the degradation paths first).
        """
        self._state(tmp_path, "")
        monkeypatch.setattr(briefing.gitstate, "_read_advisory_store", lambda d: {"advisories": [
            {"id": "ADV-OLD", "state": "active", "feature": "feat", "trigger_summary": "do x",
             "recommended_action": "/prawduct:doctor", "priority": "info",
             "triggered_at": "2026-01-01"},
        ]})
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert f"owner → {briefing.OWNER_ACTION_FALLBACK}" in out


#: An advisory id is ``<feature>-<probe>-v<n>-<hash6>`` (lib/advisory_store.compute_id);
#: a prawduct-internal requirement/defect id is ``ABC-1D2E``. Neither may appear in
#: operator-emitted text (observability-strategy: "no prawduct-internal ids"), and the
#: learnings directive is the surface most likely to grow one, because the thing it
#: replaced WAS an advisory.
_ID_SHAPES = (
    re.compile(r"-v\d+-[0-9a-f]{6}\b"),
    re.compile(r"\b[A-Z]{3}-[A-Z0-9]{4}\b"),
)


def _assert_no_ids(lines) -> None:
    for line in lines:
        for shape in _ID_SHAPES:
            assert not shape.search(line), f"id-shaped token in operator text: {line}"


class TestLearningsLayoutLine:
    """The briefing's learnings block — three states, and a directive, not an advisory.

    The failure this block exists to make loud: a repo on the pre-cutover layout
    gets NO rules loaded by the harness, and to every session that reads exactly
    like a repo which has none. So `legacy` says UNMIGRATED before it says
    anything else, and the follow-up is an `agent →` directive with no id and no
    dismiss key — an advisory would be dismissed once and then never seen again
    by the sessions that most need it (audit §8.7).
    """

    def _state(self, tmp_path: Path) -> Path:
        pr = _prawduct(tmp_path)
        (pr / "project-state.yaml").write_text("product_identity:\n  name: P\n")
        return pr

    def _rules(self, tmp_path: Path) -> Path:
        d = tmp_path / ".claude" / "rules" / "learnings"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _learnings_lines(self, out: str) -> list[str]:
        return [
            ln for ln in out.splitlines()
            if ln.startswith("Learnings:") or ln.startswith("agent →")
        ]

    def test_none_state_says_nothing(self, tmp_path):
        self._state(tmp_path)
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert self._learnings_lines(out) == []

    def test_an_over_limit_corpus_is_named_with_a_directive(self, tmp_path):
        """Not an advisory: the corpus regrew four times behind advisories that
        were read once and dismissed. Red if the limit lines stop rendering, or
        render for a compliant corpus (the next test)."""
        self._state(tmp_path)
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text(
            "# core\n\n- a rule\nA body line under it.\n- " + "long " * 60 + "\n"
        )
        lines = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))
        over = [ln for ln in lines if "OVER LIMIT" in ln]
        assert len(over) == 1
        assert "1 rule line(s) over 250 characters" in over[0]
        assert "1 body line(s)" in over[0]
        assert "frozen until compacted" in over[0]
        assert any(ln.startswith("agent →") and "learnings-compact" in ln for ln in lines)

    def test_an_unapproved_core_raise_is_named_as_ignored(self, tmp_path):
        pr = self._state(tmp_path)
        (pr / "project-state.yaml").write_text(
            'product_identity:\n  name: P\nlearnings_budgets:\n'
            '  core.md: {kb: 64, reason: "room"}\n'
        )
        (self._rules(tmp_path) / "core.md").write_text("# core\n\n" + "- a rule\n" * 3000)
        lines = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))
        over = [ln for ln in lines if "OVER LIMIT" in ln][0]
        assert "(cap 12KB)" in over and "is ignored" in over

    def test_an_approved_core_raise_is_shown_even_when_compliant(self, tmp_path):
        """`owner_approved:` is text an agent can write, so being seen every
        session is its only check. Red if the line needs a violation to render."""
        pr = self._state(tmp_path)
        (pr / "project-state.yaml").write_text(
            'product_identity:\n  name: P\nlearnings_budgets:\n'
            '  core.md: {kb: 24, reason: "owner", owner_approved: 2026-09-24}\n'
        )
        (self._rules(tmp_path) / "core.md").write_text("# core\n\n- a rule\n")
        lines = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))
        assert any("cap is 24KB" in ln and "2026-09-24" in ln for ln in lines)
        assert not any("OVER LIMIT" in ln for ln in lines)

    def test_an_unreadable_rules_file_is_named_not_left_blank(self, tmp_path):
        """The old line read 'OVER LIMIT —  — frozen' with an empty fact list."""
        self._state(tmp_path)
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n\n- a rule\n")
        (rules / "bad.md").write_bytes(b"\xff\xfe")
        lines = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))
        assert any("could not read bad.md" in ln for ln in lines)
        assert not any("OVER LIMIT —  —" in ln for ln in lines)

    def test_new_state_names_the_files_and_the_obligation(self, tmp_path):
        self._state(tmp_path)
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n" + "x" * 3000)
        (rules / "critic.md").write_text('---\npaths: ["plugin/skills/critic/**"]\n---\n# c\n')
        (rules / "gates.md").write_text('---\npaths: ["plugin/bin/**"]\n---\n# g\n')
        out = briefing.assemble_session_briefing(tmp_path, [])
        lines = self._learnings_lines(out)
        assert lines == [
            "Learnings: core.md (3KB) + 2 area files — loaded by the harness; "
            "rules apply, cite the one you applied"
        ]
        _assert_no_ids(lines)

    def test_one_area_file_is_singular(self, tmp_path):
        self._state(tmp_path)
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n")
        (rules / "one.md").write_text("# one\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "+ 1 area file —" in out

    def test_legacy_state_says_unmigrated_and_directs(self, tmp_path):
        pr = self._state(tmp_path)
        (pr / "learnings.md").write_text("# L\n\n## a rule\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        lines = self._learnings_lines(out)
        assert lines[0] == "Learnings: UNMIGRATED — not loaded"
        directive = lines[1]
        # The whole recipe, in order: propose, edit, apply, commit — and the
        # "before other work" that makes it a directive rather than a suggestion.
        assert directive.startswith("agent → run prawduct-hook learnings-migrate --propose-map")
        assert "--apply --map <file>" in directive
        assert 'chore(learnings): migrate to .claude/rules/learnings (prawduct ' in directive
        assert directive.endswith("— before other work")
        _assert_no_ids(lines)

    def test_the_directive_carries_no_dismiss_route(self, tmp_path):
        # An advisory offers `/prawduct:advisory dismiss <id>`; this must not.
        pr = self._state(tmp_path)
        (pr / "learnings.md").write_text("# L\n\n## a rule\n")
        out = "\n".join(self._learnings_lines(briefing.assemble_session_briefing(tmp_path, [])))
        assert "dismiss" not in out

    def test_both_state_keeps_the_layout_line_and_adds_the_fold(self, tmp_path):
        pr = self._state(tmp_path)
        (pr / "learnings.md").write_text("# L\n\n## a rule\n")
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        lines = self._learnings_lines(out)
        assert lines[0].startswith("Learnings: core.md (")
        # The re-run comes first: an interrupted `--apply` leaves exactly this
        # shape on purpose, and after a write that failed partway the rules that
        # never landed exist ONLY in the legacy file — so "delete it" as the
        # opening instruction is the destructive reading.
        assert lines[1] == (
            "agent → if a `learnings-migrate --apply` was interrupted, re-run it — it "
            "recognises and finishes a half-written tree; otherwise fold "
            ".prawduct/learnings.md into .claude/rules/learnings/ by hand and delete it"
        )
        _assert_no_ids(lines)

    def test_gitignored_rules_tree_is_named(self, tmp_path):
        # The harness still loads the tree; nothing survives a clone. Invisible
        # until someone clones, which is why the briefing says it every session.
        _init_git_repo(tmp_path)
        self._state(tmp_path)
        (tmp_path / ".gitignore").write_text(".claude/\n")
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        line = self._learnings_lines(out)[0]
        assert line.endswith(
            " — GITIGNORED: the rules tree exists only in this checkout; "
            "a clone will not have it"
        )

    def test_a_deliberately_local_rules_tree_is_not_told_to_unignore(self, tmp_path):
        """#889: `learnings-migrate --local` leaves the tree ignored ON PURPOSE,
        in a public repo whose learnings hold private notes. The suffix used to
        end "unignore .claude/rules/" — read every session by an agent, that is
        one `git add -A` from publishing them. The consequence is still named;
        the instruction is gone. Built by the real migration, not by hand, so
        the fixture is the state the reporter's repo is actually in."""
        import shutil
        from lib import learnings_migrate as lm

        _init_git_repo(tmp_path)
        self._state(tmp_path)
        fixture = (
            Path(__file__).resolve().parent / "fixtures" / "learnings_migrate" / "topic"
        )
        shutil.copytree(fixture / ".prawduct", tmp_path / ".prawduct", dirs_exist_ok=True)
        (tmp_path / ".gitignore").write_text(
            "\n".join((*lm.LEGACY_FILES, ".claude/*")) + "\n"
        )
        migration = lm.plan(tmp_path, local=True)
        assert migration.refusals == []
        lm.apply(tmp_path, migration)

        line = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))[0]
        assert "exists only in this checkout" in line
        assert "unignore" not in line.lower()

    def test_tracked_rules_tree_carries_no_gitignored_suffix(self, tmp_path):
        _init_git_repo(tmp_path)
        self._state(tmp_path)
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n")
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "GITIGNORED" not in out

    def test_gitignored_suffix_also_fires_in_the_both_state(self, tmp_path):
        _init_git_repo(tmp_path)
        pr = self._state(tmp_path)
        (pr / "learnings.md").write_text("# L\n\n## a rule\n")
        (tmp_path / ".gitignore").write_text(".claude/\n")
        rules = self._rules(tmp_path)
        (rules / "core.md").write_text("# core\n")
        lines = self._learnings_lines(briefing.assemble_session_briefing(tmp_path, []))
        assert "GITIGNORED" in lines[0]
        assert lines[1].startswith("agent → if a `learnings-migrate --apply` was interrupted")

    def test_an_unreadable_tree_never_blocks_session_start(self, tmp_path, monkeypatch):
        self._state(tmp_path)
        monkeypatch.setattr(
            briefing.learnings_files, "resolve",
            lambda d: (_ for _ in ()).throw(OSError("boom")),
        )
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert "== SESSION BRIEFING ==" in out
        assert self._learnings_lines(out) == []


class TestAdvisoryRelayDirective:
    """The briefing renders to stdout — the agent-facing channel — so an advisory
    is an instruction the model reads, never a nudge the owner reads. A `warn`
    that needs an owner decision therefore has to be relayed into conversation or
    it goes unanswered every session while appearing, from the inside, delivered.

    Covers EVERY active priority. Relaying `info` was excluded as nagging until
    2026-08-03, when the owner ruled that an advisory printed only to the agent is
    not quiet but undelivered — the same failure the relay exists to fix, one
    severity band down. Volume is bounded by verbosity instead: `warn`/`urgent`
    relayed in full, the rest one compact line each.
    """

    def _state(self, tmp_path: Path, body: str) -> Path:
        pr = tmp_path / ".prawduct"
        pr.mkdir(parents=True, exist_ok=True)
        (pr / "project-state.yaml").write_text(body)
        return pr

    def _advisories(self, monkeypatch, *advisories):
        monkeypatch.setattr(
            briefing.gitstate, "_read_advisory_store", lambda d: {"advisories": list(advisories)}
        )

    def _adv(self, priority: str, aid: str = "ADV-1") -> dict:
        return {
            "id": aid, "state": "active", "feature": "feat",
            "trigger_summary": "do x", "recommended_action": "/prawduct:doctor",
            "priority": priority, "triggered_at": "2026-01-01",
        }

    def test_warn_triggers_the_relay(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        self._advisories(monkeypatch, self._adv("warn"))
        assert briefing.ADVISORY_RELAY_MARKER in briefing.assemble_session_briefing(tmp_path, [])

    def test_urgent_triggers_the_relay(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        self._advisories(monkeypatch, self._adv("urgent"))
        assert briefing.ADVISORY_RELAY_MARKER in briefing.assemble_session_briefing(tmp_path, [])

    def test_info_only_still_triggers_the_relay(self, tmp_path, monkeypatch):
        # The case the amendment exists for. This repo's own briefing was here:
        # one active `info` advisory, printed to the agent, relayed to nobody.
        self._state(tmp_path, "")
        self._advisories(monkeypatch, self._adv("info"), self._adv("info", "ADV-2"))
        assert briefing.ADVISORY_RELAY_MARKER in briefing.assemble_session_briefing(tmp_path, [])

    def test_relay_directive_carries_both_audiences_and_forbids_owner_commands(self):
        # The directive's shape is the deliverable, not just its presence: without
        # these clauses the model re-derives an owner action from the summary, and
        # what it derives is a command for the person to type.
        text = briefing.ADVISORY_RELAY_TEXT
        assert "owner →" in text and "agent →" in text
        assert "never hand them a command to type" in text
        assert "after →" in text, "sequencing must survive the relay"
        # A relay that ends the reply turns every advisory into an early stop:
        # the user's own request goes ahead after it.
        assert "carry on with what they asked" in text

    def test_no_active_advisories_is_silent(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        self._advisories(monkeypatch)
        assert briefing.ADVISORY_RELAY_MARKER not in briefing.assemble_session_briefing(tmp_path, [])

    def test_resolved_advisory_does_not_trigger_the_relay(self, tmp_path, monkeypatch):
        # State, not priority, decides: a resolved `warn` has nothing to relay.
        self._state(tmp_path, "")
        resolved = self._adv("warn") | {"state": "resolved", "resolved_at": "2026-01-02"}
        self._advisories(monkeypatch, resolved)
        assert briefing.ADVISORY_RELAY_MARKER not in briefing.assemble_session_briefing(tmp_path, [])

    def test_relay_is_last_in_the_block(self, tmp_path, monkeypatch):
        # The directive refers to everything above it, so trailing block content
        # would make it read as covering only the part it precedes. Its banner twin
        # is pinned by an equivalent test; this site was moved to satisfy a review
        # finding with nothing holding it there, so the position is pinned now.
        # `dismissed`/`resolved` are the lines that follow the advisory list, so a
        # regression puts them after the directive.
        self._state(tmp_path, "")
        (tmp_path / ".prawduct" / ".session-start").write_text("2026-01-01T00:00:00Z")
        dismissed = self._adv("info", "ADV-D") | {
            "state": "dismissed", "dismissed_at": "2026-01-02T00:00:00Z"
        }
        self._advisories(monkeypatch, self._adv("warn"), dismissed)
        out = briefing.assemble_session_briefing(tmp_path, [])
        block_lines = out.splitlines()
        assert "Dismissed since last session" in out, "fixture must produce a trailing line"
        relay_at = block_lines.index(briefing.ADVISORY_RELAY_TEXT)
        dismissed_at = next(
            i for i, ln in enumerate(block_lines) if "Dismissed since last session" in ln
        )
        assert relay_at > dismissed_at, "relay must follow every line of its block"

    def test_display_cap_can_never_hide_a_consequential_advisory(self, tmp_path, monkeypatch):
        # The block displays 5 of N. That cap can only mislead if a relay-priority
        # advisory is ever pushed out of the visible set — which the priority sort
        # forbids: `urgent`/`warn` rank ahead of `info`, so the only thing that can
        # displace a `warn` is an `urgent`, itself worth relaying. This pins the
        # sort, not the relay: reorder it to newest-first and a `warn` buried under
        # six fresh `info`s would be relayed but never shown, so the person is told
        # to look at something they cannot see.
        self._state(tmp_path, "")
        infos = [self._adv("info", f"ADV-{i}") for i in range(6)]
        monkeypatch.setattr(briefing.gitstate, "_read_advisory_store", lambda d: {
            "advisories": infos + [self._adv("warn", "ADV-LATE")]
        })
        out = briefing.assemble_session_briefing(tmp_path, [])
        assert briefing.ADVISORY_RELAY_MARKER in out
        assert "... and 2 more" in out, "expected 7 active with 5 displayed"
        # Bound the "displayed" set by the overflow line rather than by the relay's
        # position: the relay moved once already, and a proxy that tracks it would
        # keep passing while measuring something else.
        overflow_at = next(
            i for i, ln in enumerate(out.splitlines()) if "... and 2 more" in ln
        )
        shown = "\n".join(out.splitlines()[:overflow_at])
        assert "ADV-LATE" in shown, "a warn must be inside the displayed set, not just relayed"

    def test_relay_names_no_internal_identifier(self, tmp_path, monkeypatch):
        self._state(tmp_path, "")
        self._advisories(monkeypatch, self._adv("warn"))
        out = briefing.assemble_session_briefing(tmp_path, [])
        line = next(ln for ln in out.splitlines() if briefing.ADVISORY_RELAY_MARKER in ln)
        assert not re.search(r"\b[A-Z]{2,4}-[A-Z0-9]{3,4}\b", line), line


class TestAdvisoryPrerequisiteOrdering:
    """Priority ranks by severity; severity is not sequence. Where the two
    disagree the block used to recommend the wrong order — and the live case is
    exactly that shape: incoming-bug triage (`info`) files items into the backlog
    that the migration nudge (`warn`) then migrates in one irreversible batch.
    """

    def _state(self, tmp_path: Path) -> Path:
        pr = tmp_path / ".prawduct"
        pr.mkdir(parents=True, exist_ok=True)
        (pr / "project-state.yaml").write_text("")
        return pr

    def _adv(self, feature, type_, priority, *, prerequisite_of=None, aid=None):
        return {
            "id": aid or f"{feature}-{type_}", "state": "active", "feature": feature,
            "type": type_, "trigger_summary": f"{feature} summary",
            "owner_action": f"{feature} decision.", "recommended_action": f"/{feature}",
            "priority": priority, "triggered_at": "2026-01-01",
            "prerequisite_of": prerequisite_of or [],
        }

    def _render(self, tmp_path, monkeypatch, *advisories):
        self._state(tmp_path)
        monkeypatch.setattr(
            briefing.gitstate, "_read_advisory_store", lambda d: {"advisories": list(advisories)}
        )
        return briefing.assemble_session_briefing(tmp_path, [])

    def _order_of(self, out, *features):
        lines = out.splitlines()
        return [
            next(i for i, ln in enumerate(lines) if f"• [{f}]" in ln) for f in features
        ]

    def _after_lines(self, out):
        """Rendered `after →` annotations only.

        Matched on line START, not substring: the relay directive quotes the label
        while teaching the model to preserve sequencing, so a substring check reads
        the directive as a rendered annotation and passes on every input.
        """
        return [ln.strip() for ln in out.splitlines() if ln.strip().startswith("after →")]

    def test_prerequisite_precedes_a_higher_priority_dependent(self, tmp_path, monkeypatch):
        triage = self._adv(
            "report-bug", "untriaged", "info",
            prerequisite_of=[{"type": "backlog:migrate", "because": "triage first, so one batch"}],
        )
        migrate = self._adv("backlog", "migrate", "warn")
        out = self._render(tmp_path, monkeypatch, migrate, triage)
        triage_at, migrate_at = self._order_of(out, "report-bug", "backlog")
        assert triage_at < migrate_at, "the `info` prerequisite must precede the `warn` dependent"
        # The annotation belongs to the dependent — it renders directly under the
        # backlog entry, not under the triage entry that declared the edge.
        assert self._after_lines(out) == ["after → triage first, so one batch"]
        lines = out.splitlines()
        assert lines[migrate_at + 1].strip() == "after → triage first, so one batch"

    def test_one_edge_does_not_demote_the_warn_below_unrelated_infos(self, tmp_path, monkeypatch):
        """The four-advisory shape reported from a real product, and the reason
        ordering is a pull-up rather than a re-sort.

        A ready-queue toposort drains every zero-indegree node before releasing the
        dependent, so one `info`→`warn` edge lands the `warn` beneath all three
        unrelated `info` advisories — a single edge quietly demoting the most severe
        item in the block. Only the prerequisite may move, and only to just ahead of
        what it feeds.
        """
        triage = self._adv(
            "report-bug", "untriaged", "info",
            prerequisite_of=[{"type": "backlog:migrate", "because": "triage first"}],
        )
        out = self._render(
            tmp_path, monkeypatch,
            self._adv("backlog", "migrate", "warn"),
            self._adv("gitignore", "drift", "info"),
            self._adv("coverage", "missing", "info"),
            triage,
        )
        triage_at, migrate_at, gitignore_at, coverage_at = self._order_of(
            out, "report-bug", "backlog", "gitignore", "coverage"
        )
        assert triage_at < migrate_at, "the prerequisite comes first"
        assert migrate_at < gitignore_at < coverage_at, (
            "the warn keeps its rank over unrelated infos, which keep theirs"
        )

    def test_prerequisites_cannot_push_a_warn_past_the_display_cap(self, tmp_path, monkeypatch):
        """The cap is a floor for consequential advisories.

        `TestAdvisoryRelayDirective` pins that the cap can never hide something
        worth interrupting a person for — an invariant that predates ordering and
        that ordering could otherwise break, since enough prerequisites pulled
        ahead of a `warn` push it out of the visible slice while the relay still
        claims to have relayed everything above.
        """
        prereqs = [
            self._adv(
                f"pre{i}", f"p{i}", "info",
                prerequisite_of=[{"type": "backlog:migrate", "because": f"pre{i} first"}],
            )
            for i in range(5)
        ]
        out = self._render(
            tmp_path, monkeypatch, self._adv("backlog", "migrate", "warn"), *prereqs
        )
        assert "• [backlog]" in out, "a warn behind five prerequisites is still displayed"
        # The prefix stretched rather than the warn being dropped, so nothing is
        # reported as hidden.
        assert "... and" not in out

    def test_priority_order_survives_where_no_edge_forces_otherwise(self, tmp_path, monkeypatch):
        out = self._render(
            tmp_path, monkeypatch,
            self._adv("alpha", "a", "info"), self._adv("beta", "b", "warn"),
        )
        beta_at, alpha_at = self._order_of(out, "beta", "alpha")
        assert beta_at < alpha_at

    def test_edge_to_an_inactive_advisory_is_inert(self, tmp_path, monkeypatch):
        lone = self._adv(
            "report-bug", "untriaged", "info",
            prerequisite_of=[{"type": "backlog:migrate", "because": "triage first"}],
        )
        out = self._render(tmp_path, monkeypatch, lone)
        assert "• [report-bug]" in out
        assert self._after_lines(out) == [], "nothing is sequenced after an inactive advisory"

    def test_unknown_and_malformed_edges_are_ignored(self, tmp_path, monkeypatch):
        out = self._render(
            tmp_path, monkeypatch,
            self._adv("alpha", "a", "info", prerequisite_of=[
                {"type": "nobody:home", "because": "x"},   # unknown target
                {"because": "no type"},                    # malformed
                "not-a-mapping",                           # malformed
            ]),
            self._adv("beta", "b", "info"),
        )
        assert "• [alpha]" in out and "• [beta]" in out
        assert self._after_lines(out) == []

    def test_a_cycle_falls_back_to_priority_order_without_losing_an_advisory(
        self, tmp_path, monkeypatch
    ):
        # Advice fails soft: two probes disagreeing about sequence must cost the
        # ordering hint, never the block.
        alpha = self._adv("alpha", "a", "warn", prerequisite_of=[
            {"type": "beta:b", "because": "alpha first"}
        ])
        beta = self._adv("beta", "b", "warn", prerequisite_of=[
            {"type": "alpha:a", "because": "beta first"}
        ])
        out = self._render(tmp_path, monkeypatch, alpha, beta)
        assert "ADVISORIES (post-sync, 2 active):" in out
        assert "• [alpha]" in out and "• [beta]" in out
        # The annotations go with the ordering they describe: "do this after that"
        # is worse than silent when the sequence it names never resolved.
        assert self._after_lines(out) == []


# --------------------------------------------------------------------------- #
# _backlog_pending_line — cutover-aware backlog rollup (BKL-8P2R)
# --------------------------------------------------------------------------- #
class _PopenRecorder:
    """Records the spawn; blows up if anything WAITS on the child (the briefing
    must be fire-and-forget)."""

    def __init__(self):
        self.calls = []

    def __call__(self, argv, **kwargs):
        self.calls.append((argv, kwargs))
        return self

    def wait(self, *a, **k):  # pragma: no cover - reaching this IS the failure
        raise AssertionError("briefing waited on the detached refresh child")

    communicate = wait
    poll = wait


def _warmed_ops(recorder: _PopenRecorder) -> set[str]:
    """The backlog ops the recorder saw warmed, by name.

    Two stores are warmed at session start — the briefing counts snapshot
    (`refresh-counts`) and the backlog cache (`sync`) — and they are separate
    subprocesses on purpose: two ops against two stores, where deriving a count is
    not the sync that fills the item rows the review-time consumers read.
    """
    return {argv[argv.index("backlog") + 1] for argv, _kwargs in recorder.calls}


def _warm_argv(recorder: _PopenRecorder, op: str) -> list[str]:
    """The argv of the warm for ``op``. Fails loudly if it never fired, so a
    missing warm reads as a missing warm rather than as an index error."""
    for argv, _kwargs in recorder.calls:
        if argv[argv.index("backlog") + 1] == op:
            return argv
    raise AssertionError(f"no detached warm fired for `backlog {op}`")


_ABSENT = object()  # "the snapshot has no `untriaged` key at all" — the pre-#532 shape


class TestBacklogPendingLine:
    def _state(self, prawduct_dir: Path, scope: str | None):
        text = "product_name: t\n"
        if scope:
            text += f"backlog_service_repo: {scope}\n"
        (prawduct_dir / "project-state.yaml").write_text(text, encoding="utf-8")

    def _snapshot(self, project_dir: Path, scope: str, by_status: dict, untriaged=_ABSENT):
        from lib.backlog import snapshot

        path = snapshot.snapshot_path(project_dir)
        assert path is not None
        counts = {"total": sum(by_status.values()), "by_status": by_status, "by_stage": {}}
        if untriaged is not _ABSENT:
            counts["untriaged"] = untriaged
        snapshot.write(path, scope, counts)

    def test_pre_cutover_reads_markdown(self, tmp_path):
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, None)
        (prawduct / "backlog.md").write_text(
            "# Backlog\n\n## Open\n\n- **[X-0001]** One thing\n- **[X-0002]** Another\n",
            encoding="utf-8",
        )
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
        assert line == "Backlog: 2 pending (/prawduct:backlog to triage)"

    def test_post_cutover_reads_snapshot_with_age_and_warms(self, tmp_path):
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog",
                       {"open": 3, "in-progress": 1, "submitted": 1, "shipped": 9})
        recorder = _PopenRecorder()
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=recorder)
        assert line is not None
        assert "5 pending on octo/backlog" in line
        assert "snapshot just now" in line
        # Both warms fired, detached, and neither was waited on. Asserting the
        # OPS rather than a count: the number is the thing that changes when a
        # third store gains a trigger, and a count assertion turns that into a
        # failure about arithmetic instead of about which warms ran.
        assert _warmed_ops(recorder) == {"refresh-counts", "sync"}
        for _argv, kwargs in recorder.calls:
            assert kwargs.get("start_new_session") is True
        for op in ("refresh-counts", "sync"):
            argv = _warm_argv(recorder, op)
            assert argv[-4:] == ["backlog", op, "--repo", "octo/backlog"]
        # The cache warm is incremental — never `--rebuild`. A rebuild on every
        # session start would refetch the whole backlog to learn nothing changed.
        assert "--rebuild" not in _warm_argv(recorder, "sync")

    def test_post_cutover_no_snapshot_degrades_visibly(self, tmp_path):
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        recorder = _PopenRecorder()
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=recorder)
        assert line == "Backlog: counts warming for octo/backlog (/prawduct:backlog to triage)"
        assert _warmed_ops(recorder) == {"refresh-counts", "sync"}  # warms still fired

    def test_post_cutover_zero_pending_suppresses_line_but_warms(self, tmp_path):
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog", {"shipped": 7, "dropped": 2})
        recorder = _PopenRecorder()
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=recorder)
        assert line is None
        assert _warmed_ops(recorder) == {"refresh-counts", "sync"}

    def test_untriaged_is_surfaced_by_exception_when_non_zero(self, tmp_path):
        # #532's thesis: an untriaged item is invisible to the tooling, so it must
        # be LOUDER than a triaged one. The briefing is the most-read governance
        # line in the product; absorbing untriaged into an undifferentiated
        # "N pending" is the quietest possible treatment.
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog", {"open": 5}, untriaged=2)
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
        assert line == (
            "Backlog: 5 pending (2 untriaged) on octo/backlog "
            "(snapshot just now; /prawduct:backlog to triage)"
        )

    def test_zero_untriaged_adds_nothing_to_the_line(self, tmp_path):
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog", {"open": 5}, untriaged=0)
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
        assert line == (
            "Backlog: 5 pending on octo/backlog (snapshot just now; /prawduct:backlog to triage)"
        )

    def test_snapshot_predating_the_untriaged_key_renders_unchanged(self, tmp_path):
        # Tolerant reader: the snapshot on disk was written by whatever version
        # last ran `refresh-counts`, which may predate the key entirely. A
        # briefing line is not the place to refuse an old cache.
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog", {"open": 5})  # no `untriaged` key
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
        assert line == (
            "Backlog: 5 pending on octo/backlog (snapshot just now; /prawduct:backlog to triage)"
        )

    def test_untriaged_of_a_junk_type_is_ignored_not_rendered(self, tmp_path):
        # A hand-edited or half-written snapshot must not put `(None untriaged)`
        # or `(True untriaged)` on the most-read line in the product.
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        for junk in (None, True, "3", -1, 1.5):
            self._snapshot(tmp_path, "octo/backlog", {"open": 5}, untriaged=junk)
            line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
            assert line is not None
            assert "untriaged" not in line, junk

    def test_never_blocks_even_with_a_hanging_backend(self, tmp_path):
        # The G2 real-slowness contract: the briefing path touches no network
        # and never waits on the child, so a backend that WOULD hang forever
        # (the recorder's wait raises if touched) cannot slow session start.
        import time

        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        self._snapshot(tmp_path, "octo/backlog", {"open": 1})
        start = time.monotonic()
        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_PopenRecorder())
        elapsed = time.monotonic() - start
        assert line is not None
        assert elapsed < 2.0  # NFR §6 "few s" — structural, not timeout-dependent

    def test_post_cutover_warm_that_never_starts_does_not_claim_warming(self, tmp_path):
        # Regression: the warm's bool return was discarded, so a warm that could
        # not launch still printed "counts warming" — indistinguishable from one
        # genuinely in flight, every session, forever, with the child's stderr on
        # DEVNULL. Degrade visibly (G3) means saying which of the two it is.
        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")  # no snapshot written — warm path

        def _spawn_refuses(argv, **kwargs):
            raise OSError("cannot exec")  # spawn_detached swallows this → False

        line = briefing._backlog_pending_line(prawduct, tmp_path, popen=_spawn_refuses)
        assert line is not None
        assert "warming" not in line
        assert "counts unavailable for octo/backlog" in line
        assert "refresh-counts --repo octo/backlog" in line  # the manual path

    # --- #755: a recorded failure is stuck, not warming ------------------------

    _T0 = datetime(2026, 7, 17, 12, 0, 0, tzinfo=timezone.utc)

    def test_post_cutover_never_synced_and_failing_reads_stuck_not_warming(self, tmp_path):
        from lib.backlog import snapshot

        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        path = snapshot.snapshot_path(tmp_path)
        # What the detached child records when its refresh fails.
        snapshot.record_attempt(path, "octo/backlog", error="unavailable: gh auth failed", now=self._T0)
        recorder = _PopenRecorder()
        line = briefing._backlog_pending_line(
            prawduct, tmp_path, popen=recorder, now=self._T0 + timedelta(hours=1)
        )
        assert line == (
            "Backlog: counts stuck for octo/backlog — background refresh keeps failing "
            "(unavailable: gh auth failed; last tried 1h ago); run `prawduct-hook backlog "
            "refresh-counts --repo octo/backlog` (/prawduct:backlog to triage)"
        )
        assert _warmed_ops(recorder) == {"refresh-counts", "sync"}  # still retried

    def test_post_cutover_stale_snapshot_and_failing_annotates_the_pending_line(self, tmp_path):
        from lib.backlog import snapshot

        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        path = snapshot.snapshot_path(tmp_path)
        counts = {"total": 5, "by_status": {"open": 5}, "by_stage": {}}
        snapshot.write(path, "octo/backlog", counts, now=self._T0)
        snapshot.record_attempt(path, "octo/backlog", error="unavailable: down", now=self._T0 + timedelta(days=2))
        line = briefing._backlog_pending_line(
            prawduct, tmp_path, popen=_PopenRecorder(), now=self._T0 + timedelta(days=3)
        )
        assert line == (
            "Backlog: 5 pending on octo/backlog (snapshot 3d old; /prawduct:backlog to triage)"
            " — refresh failing (unavailable: down; last tried 1d ago); run `prawduct-hook "
            "backlog refresh-counts --repo octo/backlog` to see the error"
        )

    def test_post_cutover_zero_pending_and_failing_is_not_silent(self, tmp_path):
        """The zero-pending path prints nothing when healthy; with a failing
        refresh, "nothing pending" is a claim the briefing can no longer stand
        behind, so the failure is said."""
        from lib.backlog import snapshot

        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        path = snapshot.snapshot_path(tmp_path)
        snapshot.write(path, "octo/backlog", {"total": 7, "by_status": {"shipped": 7}, "by_stage": {}}, now=self._T0)
        snapshot.record_attempt(path, "octo/backlog", error="unavailable: down", now=self._T0 + timedelta(days=1))
        line = briefing._backlog_pending_line(
            prawduct, tmp_path, popen=_PopenRecorder(), now=self._T0 + timedelta(days=1)
        )
        assert line is not None
        assert "0 pending on octo/backlog" in line and "refresh failing (unavailable: down" in line

    def test_post_cutover_recorded_failure_cleared_by_a_later_success_stays_silent(self, tmp_path):
        from lib.backlog import snapshot

        _init_git_repo(tmp_path)
        prawduct = _prawduct(tmp_path)
        self._state(prawduct, "octo/backlog")
        path = snapshot.snapshot_path(tmp_path)
        snapshot.record_attempt(path, "octo/backlog", error="unavailable: down", now=self._T0)
        counts = {"total": 5, "by_status": {"open": 5}, "by_stage": {}}
        snapshot.write(path, "octo/backlog", counts, now=self._T0 + timedelta(minutes=5))
        line = briefing._backlog_pending_line(
            prawduct, tmp_path, popen=_PopenRecorder(), now=self._T0 + timedelta(minutes=5)
        )
        assert line == (
            "Backlog: 5 pending on octo/backlog (snapshot just now; /prawduct:backlog to triage)"
        )

    def test_refresh_failure_carries_a_bounded_first_line(self):
        """The recorded error can be a multi-line stderr; the briefing line
        carries its first line, bounded, and names the full-text command."""
        long_first = "unavailable: " + "x" * 400
        text = briefing._refresh_failure(
            {"last_error": f"{long_first}\nsecond line\n", "attempt_age_seconds": 5}
        )
        error, _, tried = text.rpartition("; ")
        assert len(error) == briefing._REFRESH_ERROR_CHARS and error.endswith("…")
        assert "second line" not in text
        assert tried == "last tried just now"
        # Control: a short error passes through whole.
        assert briefing._refresh_failure(
            {"last_error": "unavailable: down", "attempt_age_seconds": 7200}
        ) == "unavailable: down; last tried 2h ago"

    def test_humanize_age_buckets(self):
        assert briefing._humanize_age(5) == "just now"
        assert briefing._humanize_age(240) == "4m old"
        assert briefing._humanize_age(7200) == "2h old"
        assert briefing._humanize_age(172800) == "2d old"
        assert briefing._humanize_age(None) == "age unknown"
