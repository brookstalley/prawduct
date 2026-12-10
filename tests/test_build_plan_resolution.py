"""Tests for build-plan resolution: the work-unit binding's plan answer, and
the chunk readers that resolve "the active plan" through it.

Which plan governs a checkout is ``lib.work_unit.resolve``'s answer (#1050):
the live plan whose ``branch:`` claims the checked-out branch, else — only in a
repo where no live plan declares a branch — the ``active_build_plan`` pointer
or the conventional ``artifacts/build-plan.md`` (the legacy window). Two
claimants, or a plan that cannot be read, is ``broken`` and serves nothing.
The cases below pin that answer — the bound plan, or ``None`` — asked of
``work_unit.resolve`` through :func:`_bound_plan`. They once asked
``core.resolve_build_plan_path``, a shim kept "for one release" that no
deployment could reach (a pinned plugin imports its own ``lib/``); it was
deleted (R-8) and every assertion kept, through the owner.

There is no inline mirror of the resolver in ``bin/prawduct-hook`` any more,
and nothing pins one: the hook asks ``work_unit`` like every other caller
(``TestProductHookMirrorParity`` pins that the mirror stays retired).
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import re
import subprocess

import pytest
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent / "plugin"

# lib resolver — the plugin's lib/core
import sys
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
from _hook_inproc import run_hook  # noqa: E402
from lib import core as _mod  # noqa: E402
from lib import work_unit as _work_unit  # noqa: E402
read_str_yaml_key = _mod.read_str_yaml_key
BUILD_PLAN_POINTER_KEY = _mod.BUILD_PLAN_POINTER_KEY
DEFAULT_BUILD_PLAN_REL = _mod.DEFAULT_BUILD_PLAN_REL

# chunk-ref parsing + verification moved to lib/buildplan_refs (STH-9V4K ch.3) —
# test the parsers where they now live, not via the hook (which only keeps a
# thin wrapper).
from lib import buildplan_refs as _bpr  # noqa: E402
from lib import plan_index as _plan_index  # noqa: E402
from lib import evidence as _evidence  # noqa: E402
from lib import plan_status as _plan_status  # noqa: E402

# The hook, loaded via SourceFileLoader (extensionless shebang script), for the
# pins that ask what it does NOT carry.
_hook_loader = importlib.machinery.SourceFileLoader("prawduct_hook_res", str(_ROOT / "bin" / "prawduct-hook"))
_hook_spec = importlib.util.spec_from_loader("prawduct_hook_res", _hook_loader)
_hook = importlib.util.module_from_spec(_hook_spec)
_hook_loader.exec_module(_hook)


def _bound_plan(prawduct: Path) -> "Path | None":
    """The plan the checkout governing ``prawduct`` is bound to, or ``None``
    when it is unbound or broken — the answer the deleted shim returned."""
    binding = _work_unit.resolve(prawduct.parent)
    return binding.plan_path if binding.state == "bound" else None


def _prawduct(tmp_path: Path, state: str = "") -> Path:
    p = tmp_path / ".prawduct"
    (p / "artifacts").mkdir(parents=True)
    (p / "project-state.yaml").write_text(state)
    return p


class TestPointerSpelling:
    """How the ``active_build_plan`` scalar becomes a path (``core.pointer_plan_path``
    and ``core.fallback_plan_path``, the raw candidate the legacy window reads).

    These pinned ``resolve_build_plan_path`` until it became a shim over the
    binding (#1050); the spelling rules they pin now live in the two helpers the
    binding reads, so they are asked there — the binding answers only about a plan
    that exists and binds, which no fixture here builds.
    """

    def test_pointer_set_names_the_pointed_file(self, tmp_path: Path):
        prawduct = _prawduct(tmp_path, "active_build_plan: artifacts/v1.6.0-foo-plan.md\n")
        assert _mod.fallback_plan_path(prawduct) == prawduct / "artifacts" / "v1.6.0-foo-plan.md"

    def test_pointer_absent_falls_back_to_default(self, tmp_path: Path):
        prawduct = _prawduct(tmp_path, "coverage_required: true\n")
        assert _mod.pointer_plan_path(prawduct) is None
        assert _mod.fallback_plan_path(prawduct) == prawduct / "artifacts" / "build-plan.md"

    def test_no_project_state_falls_back_to_default(self, tmp_path: Path):
        prawduct = tmp_path / ".prawduct"
        prawduct.mkdir()
        assert _mod.fallback_plan_path(prawduct) == prawduct / "artifacts" / "build-plan.md"

    def test_pointer_to_missing_file_is_a_candidate_the_binding_refuses(self, tmp_path: Path):
        """The raw candidate is still the pointed path; the old resolver returned
        it and left "does it exist" to each caller. The binding answers that once,
        through the binding: a pointer naming no live plan binds nothing."""
        repo = _branch_repo(tmp_path, "feat/x", "active_build_plan: artifacts/gone-plan.md\n")
        prawduct = repo / ".prawduct"
        assert _mod.fallback_plan_path(prawduct) == prawduct / "artifacts" / "gone-plan.md"
        assert _bound_plan(prawduct) is None
        # The control: the same pointer naming a plan that exists binds it.
        _plan(prawduct, "gone-plan.md")
        assert _bound_plan(prawduct) == prawduct / "artifacts" / "gone-plan.md"

    def test_repo_relative_pointer_accepted(self, tmp_path: Path):
        # STH-5P2W: the natural repo-relative spelling (".prawduct/artifacts/…")
        # resolves to the same file as the canonical .prawduct/-relative form —
        # it once shipped and silently disabled the gates for a work cycle.
        prawduct = _prawduct(
            tmp_path, "active_build_plan: .prawduct/artifacts/v1.6.0-foo-plan.md\n"
        )
        assert _mod.pointer_plan_path(prawduct) == prawduct / "artifacts" / "v1.6.0-foo-plan.md"

    def test_prefix_stripped_only_at_start(self, tmp_path: Path):
        # The strip is a leading-prefix fix, not a path rewrite — an interior
        # ".prawduct/" segment is preserved verbatim.
        prawduct = _prawduct(
            tmp_path, "active_build_plan: artifacts/.prawduct/odd-plan.md\n"
        )
        assert _mod.pointer_plan_path(prawduct) == prawduct / "artifacts" / ".prawduct" / "odd-plan.md"

    def test_null_pointer_falls_back_to_default(self, tmp_path: Path):
        # VWS-7N3K: `active_build_plan: null` must behave like an absent pointer
        # (fall back to the default plan), NOT resolve to the phantom
        # `.prawduct/null` that mis-fired the STH-5P2W briefing guard.
        prawduct = _prawduct(tmp_path, "active_build_plan: null\n")
        assert _mod.pointer_plan_path(prawduct) is None
        assert _mod.fallback_plan_path(prawduct) == prawduct / "artifacts" / "build-plan.md"

    def test_default_constant(self):
        assert DEFAULT_BUILD_PLAN_REL == "artifacts/build-plan.md"
        assert BUILD_PLAN_POINTER_KEY == "active_build_plan"


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, check=True
    )


def _branch_repo(tmp_path: Path, branch: str, state: str = "") -> Path:
    """A real git work tree on ``branch``, with a ``.prawduct/`` inside it.

    Real git rather than a monkeypatch: the resolver asks git for the branch, and
    the detached-HEAD and no-work-tree cases only exist in git.
    """
    repo = tmp_path / "repo"
    repo.mkdir(parents=True)
    _git(repo, "init", "-q", "-b", branch)
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    (repo / "seed.txt").write_text("seed\n")
    _git(repo, "add", "seed.txt")
    _git(repo, "commit", "-qm", "seed")
    prawduct = repo / ".prawduct"
    (prawduct / "artifacts").mkdir(parents=True)
    (prawduct / "project-state.yaml").write_text(state)
    return repo


def _plan(
    prawduct: Path,
    rel: str,
    *,
    branch: str | None = None,
    artifact: str | None = "build-plan",
    chunks: str = "- [ ] Chunk 01: a chunk\n",
) -> Path:
    path = prawduct / "artifacts" / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    fm = ["---"]
    if artifact is not None:
        fm.append(f"artifact: {artifact}")
    if branch is not None:
        fm.append(f"branch: {branch}")
    fm.append("---")
    path.write_text("\n".join(fm) + f"\n\n## Status\n\n{chunks}")
    return path


class TestBranchScopedResolution:
    """The work-unit binding's answer: (1) the one live plan claiming
    the checked-out branch, else (2) — only while no live plan in the repo
    declares a branch — the ``active_build_plan`` pointer or (3) the
    conventional default, else nothing.

    The pointer is branch state kept in a product-level scalar: two concurrent
    branches conflict on that one line every time, and after the merge one plan
    is invisible to every pointer-resolved surface. Inverting it — the plan
    declares its branch — is what these pin. Several cases here pinned the
    precedence the old resolver applied among several claimants (open chunks,
    then the pointer, then path order); #1050 retired it (BR5: a branch has one
    unit, and two claimants are reported, never chosen between), so those cases
    now pin that no tie-break of any kind serves a plan.
    """

    def test_branch_claim_wins_over_the_scalar(self, tmp_path: Path):
        # Demonstrated against a scalar pointing SOMEWHERE ELSE. Pointing it at
        # the same plan would make both routes agree and test nothing.
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/other-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "other-plan.md")
        claimed = _plan(prawduct, "branch-plan.md", branch="feat/x")
        assert _bound_plan(prawduct) == claimed

    def test_a_claim_elsewhere_closes_the_scalar_route(self, tmp_path: Path):
        """Was ``test_scalar_still_wins_when_no_plan_claims_the_branch``. The
        legacy window is per REPO, not per branch: once any live plan claims a
        branch, claims are how this repo binds, and a pointer-only plan serves
        no branch (MG3) — the old answer handed every unclaimed branch the
        pointed plan, which is the misattribution class itself."""
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/other-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "other-plan.md")
        _plan(prawduct, "branch-plan.md", branch="feat/somewhere-else")
        assert _bound_plan(prawduct) is None
        binding = _work_unit.resolve(repo)
        assert binding.state == "unbound"
        assert "`active_build_plan` names other-plan.md" in binding.reason

    def test_nothing_when_neither_claims_nor_points(self, tmp_path: Path):
        """Was ``test_default_when_neither_claims_nor_points``, which answered
        the conventional path for a file that did not exist. The binding answers
        existence once: no plan, no path."""
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "branch-plan.md", branch="feat/other")
        assert _bound_plan(prawduct) is None

    def test_a_repo_with_no_opt_in_is_unchanged(self, tmp_path: Path):
        # The compatibility contract: existing repos behave identically until a
        # plan opts in. Nothing here declares `branch:`, so the scalar route
        # answers exactly as it did before — through the legacy window.
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/pointed-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "pointed-plan.md")
        assert _bound_plan(prawduct) == prawduct / "artifacts" / "pointed-plan.md"
        assert _work_unit.resolve(repo).chosen_by == "legacy-pointer"

    @pytest.mark.parametrize(
        "case,state,plans",
        [
            # Every shape the retired tie-break decided, and the one it named.
            ("both-open-no-pointer", "", {"a-plan.md": "open", "b-plan.md": "open"}),
            ("both-done", "", {"a-plan.md": "done", "b-plan.md": "done"}),
            ("one-open", "", {"a-plan.md": "open", "b-plan.md": "done"}),
            ("pointer-names-one", "active_build_plan: artifacts/b-plan.md\n",
             {"a-plan.md": "open", "b-plan.md": "open"}),
            ("pointer-names-a-finished-one", "active_build_plan: artifacts/c-plan.md\n",
             {"a-plan.md": "open", "b-plan.md": "open", "c-plan.md": "done"}),
            ("pointer-elsewhere", "active_build_plan: artifacts/elsewhere.md\n",
             {"a-plan.md": "done", "b-plan.md": "done"}),
            ("three-open", "", {"a-plan.md": "open", "b-plan.md": "open", "c-plan.md": "open"}),
        ],
    )
    def test_several_claimants_bind_nothing_and_are_all_named(
        self, tmp_path: Path, case: str, state: str, plans: dict
    ):
        """Replaces the precedence cases (``several_plans_may_claim_one_branch``,
        the ``order``-sentence states, ``pointer_breaks_a_tie``,
        ``claimant_with_open_chunks_wins``, ``pointer_does_not_resurrect``,
        ``three_claimants_are_all_named``, ``all_claimants_complete``). They
        pinned a choice among claimants; the choice is gone (BR5), so each shape
        now binds nothing — ``broken`` — whatever the boxes say and whatever the
        pointer names, and the reason names every claimant so the author can
        archive or re-bind all but one."""
        repo = _branch_repo(tmp_path, "feat/x", state)
        prawduct = repo / ".prawduct"
        boxes = {"open": "- [ ] Chunk 01: open\n", "done": "- [x] Chunk 01: shipped\n"}
        for name, kind in plans.items():
            _plan(prawduct, name, branch="feat/x", chunks=boxes[kind])
        assert _bound_plan(prawduct) is None
        binding = _work_unit.resolve(repo)
        assert binding.state == "broken"
        assert f"{len(plans)} live plans claim `feat/x`" in binding.reason
        assert {p.name for p in binding.claimants} == set(plans)
        for name in plans:
            assert name in binding.reason

    def test_a_sole_claimant_governs_after_its_last_box_is_ticked(self, tmp_path: Path):
        # The closing-PR case. Every box is ticked BEFORE the merge, so a sole
        # claimant must not stop governing between its final review and its PR
        # — and a scalar naming another plan does not displace it.
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/other-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "other-plan.md")
        plan = _plan(prawduct, "the-plan.md", branch="feat/x", chunks="- [x] Chunk 01: shipped\n")
        assert _bound_plan(prawduct) == plan

    def test_the_consumer_shape_that_found_this_resolves(self, tmp_path: Path):
        # The population that produced the defect: a repo carrying five plans
        # that declare `branch:` as free-text documentation, three of them naming
        # one branch, one of them naming something that is not a branch name at
        # all. Every branch answers without raising: the triple-claimed branch is
        # broken (named, not chosen — it was resolved by precedence before
        # #1050), the singly-claimed one binds its plan.
        shapes = {
            "prompt-type-registry": "fix/research-forced-synthesis-never-empty",
            "research-forced-synthesis": "fix/research-forced-synthesis-never-empty",
            "research-budget-transparency": "fix/research-forced-synthesis-never-empty",
            "eval-context-observability": "feature/eval-context-observability",
            "reasoning-token-telemetry": "feature/reasoning-token-telemetry (off develop)",
        }
        prose = "feature/reasoning-token-telemetry (off develop)"
        for branch in sorted({v for v in shapes.values() if v != prose}):
            repo = _branch_repo(tmp_path / branch.replace("/", "_"), branch)
            prawduct = repo / ".prawduct"
            for name, claimed in shapes.items():
                _plan(prawduct, f"build-plan-{name}.md", branch=claimed,
                      chunks="- [x] Chunk 01: shipped\n")
            binding = _work_unit.resolve(repo)
            expected = [n for n, c in shapes.items() if c == branch]
            assert {p.name for p in binding.claimants} == {f"build-plan-{n}.md" for n in expected}
            # The prose-valued claim is inert wherever it appears: git cannot
            # name a branch that, so nothing ever matches it.
            if len(expected) == 1:
                assert binding.state == "bound"
                assert _bound_plan(prawduct) == binding.plan_path
            else:
                assert binding.state == "broken"
                assert _bound_plan(prawduct) is None

    def test_an_archived_plan_claims_nothing(self, tmp_path: Path):
        # Archiving ends the claim, which is what makes the move the whole
        # retirement step — no pointer to un-set afterwards. With no live plan
        # left, nothing binds (the old answer named a nonexistent default).
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "archive/old-plan.md", branch="feat/x")
        assert _bound_plan(prawduct) is None
        assert _work_unit.resolve(repo).claimants == ()

    def test_an_archived_twin_does_not_make_a_live_claim_ambiguous(self, tmp_path: Path):
        # The pair of the case above: the live plan still resolves, rather than
        # colliding with its own archived copy.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "archive/plan.md", branch="feat/x")
        live = _plan(prawduct, "plan.md", branch="feat/x")
        assert _bound_plan(prawduct) == live

    def test_a_default_plan_claiming_another_branch_governs_nothing_here(
        self, tmp_path: Path
    ):
        """The defect this rule closes: a finished plan retained live at the
        conventional path for its release kept governing every branch no plan
        claimed — its gates armed, reviews and ledger events attributed to its
        scope — and clearing the pointer could not end it."""
        repo = _branch_repo(tmp_path, "fix/unrelated")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "build-plan.md", branch="feature/finished", chunks="- [x] Chunk 01: a\n")
        assert _bound_plan(prawduct) is None

    def test_a_pointed_plan_claiming_another_branch_governs_nothing_here(
        self, tmp_path: Path
    ):
        repo = _branch_repo(
            tmp_path, "fix/unrelated", "active_build_plan: artifacts/build-plan-other.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "build-plan-other.md", branch="feature/other")
        assert _bound_plan(prawduct) is None

    def test_a_fallback_plan_declaring_no_branch_still_governs(self, tmp_path: Path):
        """The control: only a DECLARED other branch refuses. A plan that claims
        nothing is the pointer-only repo, which must resolve as before."""
        repo = _branch_repo(tmp_path, "fix/unrelated")
        prawduct = repo / ".prawduct"
        plan = _plan(prawduct, "build-plan.md")
        assert _bound_plan(prawduct) == plan

    def test_detached_head_binds_nothing_even_to_a_branchless_fallback(self, tmp_path: Path):
        """Was ``test_detached_head_keeps_a_fallback_that_claims_a_branch``,
        which pinned the fallback answering on a detached HEAD. On a detached
        HEAD which branch's plan governs is unknowable — mid-rebase, a bisect —
        and serving the pointer there is the misattribution class (#1050,
        Chunk 01 ruling). It is unbound even inside the legacy window, and
        re-binds the moment a branch is checked out."""
        repo = _branch_repo(tmp_path, "feature/finished")
        prawduct = repo / ".prawduct"
        plan = _plan(prawduct, "build-plan.md")
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "checkout", "-q", "--detach", head)
        assert _bound_plan(prawduct) is None
        assert _work_unit.resolve(repo).reason == "HEAD is detached, so no branch can be claimed"
        _git(repo, "checkout", "-q", "feature/finished")
        assert _bound_plan(prawduct) == plan

    def test_chunk_readers_say_no_plan_governs_rather_than_naming_a_file(
        self, tmp_path: Path
    ):
        """Both chunk readers report the refusal in words: the plan FILE exists,
        so "missing build-plan: <its path>" would send the reader to a file that
        is right there. Pinned at the CLI too, where the Critic meets it."""
        repo = _branch_repo(tmp_path, "fix/unrelated")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "build-plan.md", branch="feature/finished")
        governs = "no build plan governs this branch"
        assert governs in _bpr._parse_build_plan_chunk_refs(prawduct, "01")["error"]
        assert governs in _bpr._parse_build_plan_chunk_type(prawduct, "01")[1]
        proc = run_hook("verify-chunk-refs", "01", cwd=repo)
        assert proc.returncode == 1
        assert governs in proc.stderr
        # The control: on the branch the plan claims, the same call reads it.
        _git(repo, "checkout", "-q", "-b", "feature/finished")
        assert governs not in (_bpr._parse_build_plan_chunk_refs(prawduct, "01")["error"] or "")

    def test_verify_chunk_refs_with_no_chunk_named_says_no_plan_governs(
        self, tmp_path: Path
    ):
        """The inference path on an unbound checkout: nothing to verify, said in
        words with the binding's reason — not another plan's current chunk."""
        repo = _branch_repo(tmp_path, "fix/unrelated")
        _plan(repo / ".prawduct", "build-plan.md", branch="feature/finished")
        proc = run_hook("verify-chunk-refs", cwd=repo)
        assert proc.returncode == 0, proc.stderr
        assert "no plan governs this checkout" in proc.stdout
        assert "no live plan claims `fix/unrelated`" in proc.stdout

    def test_verify_chunk_refs_on_a_broken_binding_cannot_verify(self, tmp_path: Path):
        """Two claimants: neither may be chosen, so the check does not run and
        says why (exit 1, the can't-evaluate signal) rather than grading one."""
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "build-plan-a.md", branch="feat/x")
        _plan(prawduct, "build-plan-b.md", branch="feat/x")
        proc = run_hook("verify-chunk-refs", "01", cwd=repo)
        assert proc.returncode == 1
        assert "cannot-verify: the plan binding is broken" in proc.stderr
        assert "2 live plans claim `feat/x`" in proc.stderr

    def test_detached_head_does_not_fall_through_to_the_scalar(self, tmp_path: Path):
        """Was ``test_detached_head_falls_through_to_the_scalar``. The rule it
        pinned is retired for the reason the case above states: a detached
        HEAD is ``unbound``, and neither the claim nor the pointer answers."""
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/other-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "other-plan.md")
        _plan(prawduct, "branch-plan.md", branch="feat/x")
        head = _git(repo, "rev-parse", "HEAD").stdout.strip()
        _git(repo, "checkout", "-q", "--detach", head)
        assert _bound_plan(prawduct) is None
        assert _work_unit.resolve(repo).state == "unbound"

    def test_outside_a_work_tree_binds_nothing(self, tmp_path: Path):
        """Was ``test_outside_a_work_tree_falls_through_to_the_scalar``. With no
        git at all there is no branch for any plan to claim, so the checkout is
        ``unbound`` and says so (#1050, BR3) — the pointer is not consulted,
        because "which branch is this" has no answer to check it against. A
        branchless pointed plan is the control: even that one is not served."""
        prawduct = _prawduct(tmp_path, "active_build_plan: artifacts/other-plan.md\n")
        _plan(prawduct, "other-plan.md")
        assert _bound_plan(prawduct) is None
        binding = _work_unit.resolve(tmp_path)
        assert binding.reason == "not inside a git work tree, so no branch can be claimed"

    def test_a_non_plan_artifact_cannot_claim_a_branch(self, tmp_path: Path):
        # `branch:` on a design note must not make that note the document every
        # gate reads chunk Status from — it has no roster, so governance would
        # go quiet rather than fail. Nor does it close the legacy window: a
        # branchless plan at the conventional path still binds beside it.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "a-design-note.md", branch="feat/x", artifact="design")
        assert _bound_plan(prawduct) is None
        plan = _plan(prawduct, "build-plan.md")
        assert _bound_plan(prawduct) == plan

    def test_a_plan_declaring_no_artifact_type_may_still_claim(self, tmp_path: Path):
        # Inherits `plan_index`'s fail-safe direction: at least one real plan in
        # this repo declares no `artifact:` at all, so absence reads as a plan.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        claimed = _plan(prawduct, "typeless-plan.md", branch="feat/x", artifact=None)
        assert _bound_plan(prawduct) == claimed

    def test_a_nested_plan_can_claim(self, tmp_path: Path):
        # Discovery is recursive, as it is for `scope:` — repos that organize
        # plans as `plans/<id>/build-plan.md` are a surveyed real shape.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        claimed = _plan(prawduct, "plans/007/build-plan.md", branch="feat/x")
        assert _bound_plan(prawduct) == claimed

    def test_long_frontmatter_still_yields_its_claim(self, tmp_path: Path):
        # The bounded header read must not become a silent correctness knob: a
        # plan whose frontmatter exceeds the probe is re-read whole.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        path = prawduct / "artifacts" / "verbose-plan.md"
        filler = "\n".join(f"note_{i}: {'x' * 200}" for i in range(200))
        path.write_text(f"---\nartifact: build-plan\n{filler}\nbranch: feat/x\n---\n\n# P\n")
        assert len(path.read_text()) > _plan_index._FRONTMATTER_PROBE_CHARS
        assert _bound_plan(prawduct) == path

    def test_a_null_branch_claims_nothing(self, tmp_path: Path):
        repo = _branch_repo(
            tmp_path, "feat/x", "active_build_plan: artifacts/other-plan.md\n"
        )
        prawduct = repo / ".prawduct"
        _plan(prawduct, "other-plan.md")
        _plan(prawduct, "opted-out.md", branch="null")
        assert _bound_plan(prawduct) == prawduct / "artifacts" / "other-plan.md"

    def test_a_nested_branch_key_does_not_claim(self, tmp_path: Path):
        # Indented under another key, `branch:` is not a claim — the file binds
        # nothing (the old answer named a nonexistent default), and it does not
        # close the window either.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts" / "nested.md").write_text(
            "---\nartifact: build-plan\nwip:\n  branch: feat/x\n---\n\n# P\n"
        )
        assert _bound_plan(prawduct) is None
        assert _work_unit.resolve(repo).claimants == ()


class TestTheBindingStatesThroughTheirConsumers:
    """Each binding state, read by the two consumer-facing answers that
    replaced the shims: the governing plan (``_bound_plan``) and the
    scope-less review subject (``buildplan_refs.resolve_reviewed_plan`` with
    no scope). Both must agree with the binding on every state."""

    def _shapes(self, tmp_path: Path):
        bound = _branch_repo(tmp_path / "bound", "feat/x")
        (bound / ".prawduct" / "artifacts" / "build-plan-x.md").write_text(
            "---\nartifact: build-plan\nscope: x\nbranch: feat/x\n---\n\n"
            "## Status\n\n- [ ] Chunk 01: a chunk\n"
        )
        legacy = _branch_repo(tmp_path / "legacy", "feat/x")
        _plan(legacy / ".prawduct", "build-plan.md")
        unbound = _branch_repo(tmp_path / "unbound", "fix/y")
        _plan(unbound / ".prawduct", "build-plan-x.md", branch="feat/x")
        broken = _branch_repo(tmp_path / "broken", "feat/x")
        _plan(broken / ".prawduct", "build-plan-a.md", branch="feat/x")
        _plan(broken / ".prawduct", "build-plan-b.md", branch="feat/x")
        return {"bound": bound, "legacy": legacy, "unbound": unbound, "broken": broken}

    def test_the_governing_plan_is_the_bound_plan_or_none(self, tmp_path: Path):
        for state, repo in self._shapes(tmp_path).items():
            binding = _work_unit.resolve(repo)
            expected = binding.plan_path if binding.state == "bound" else None
            assert _bound_plan(repo / ".prawduct") == expected, state
            assert (expected is not None) == (state in ("bound", "legacy")), state

    def test_the_scopeless_review_subject_carries_the_binding_and_its_reason(self, tmp_path: Path):
        shapes = self._shapes(tmp_path)
        for state, repo in shapes.items():
            binding = _work_unit.resolve(repo)
            plan = _bpr.resolve_reviewed_plan(repo, repo / ".prawduct", None)
            assert plan.path == (binding.plan_path if binding.state == "bound" else None), state
            assert plan.gap == binding.reason, state
        claimed = _bpr.resolve_reviewed_plan(shapes["bound"], shapes["bound"] / ".prawduct", None)
        assert (claimed.scope, claimed.gap, claimed.rel) == (
            "x", None, ".prawduct/artifacts/build-plan-x.md",
        )
        assert _work_unit.resolve(shapes["bound"]).case == "claim"
        # #1007(a): a legacy-window answer is never silent, even on a repo with
        # one plan — it was, and read exactly like a grounded one. Which route
        # answered is the binding's case (the review answer no longer restates it).
        legacy = _bpr.resolve_reviewed_plan(shapes["legacy"], shapes["legacy"] / ".prawduct", None)
        assert _work_unit.resolve(shapes["legacy"]).case == "legacy-default"
        assert legacy.gap.startswith(f"{_work_unit.LEGACY_ADVISORY_KEY}:")

    def test_the_retired_shims_stay_deleted(self):
        """R-8: two public names answering the question `work_unit.resolve`
        owns are how the next consumer gets a second walker."""
        assert not hasattr(_mod, "resolve_build_plan_path")
        assert not hasattr(_bpr, "resolve_branch_plan")


class TestTheCliResolvesRatherThanRefusing:
    """A contested branch is ordinary, through the real binary.

    Resolution used to refuse when a second plan claimed the branch, which
    blocked the arrangement the declaration exists to serve. Through the hook's own
    entry point because the whole point is what the operator's command actually does — a command
    that exits non-zero on a legitimate repo shape is the defect.
    """

    def _run(self, repo: Path, *args: str) -> subprocess.CompletedProcess:
        return run_hook(*args, cwd=repo)

    def test_a_contested_branch_answers_instead_of_refusing(self, tmp_path: Path):
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "a-plan.md", branch="feat/x")
        _plan(prawduct, "b-plan.md", branch="feat/x")
        result = self._run(repo, "infer-critic-mode")
        assert result.returncode == 0, result.stderr
        assert "REFUSING" not in result.stderr
        assert "Traceback" not in result.stderr

    def test_one_claim_and_two_claims_reach_the_same_exit(self, tmp_path: Path):
        # The control. Without it the assertion above is satisfied by any repo
        # shape that makes the command exit 0 for unrelated reasons.
        repo = _branch_repo(tmp_path, "feat/x")
        prawduct = repo / ".prawduct"
        _plan(prawduct, "a-plan.md", branch="feat/x")
        _plan(prawduct, "b-plan.md")
        result = self._run(repo, "infer-critic-mode")
        assert result.returncode == 0, result.stderr


class TestBranchClaimParsing:
    def test_reads_the_claim(self):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            "---\nartifact: build-plan\nbranch: feat/x\n---\n"
        ) == "feat/x"

    def test_strips_quotes_and_comments(self):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            '---\nbranch: "feat/x"  # the branch this plan governs\n---\n'
        ) == "feat/x"

    def test_tolerates_a_leading_html_comment_header(self):
        # A third of this repo's plans open with one, and the template does too.
        assert _plan_index.parse_build_plan_frontmatter_branch(
            "<!-- header -->\n---\nbranch: feat/x\n---\n"
        ) == "feat/x"

    def test_absent_key_reads_as_no_claim(self):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            "---\nartifact: build-plan\n---\n"
        ) is None

    @pytest.mark.parametrize("literal", ["null", "~", "NULL", ""])
    def test_null_literals_read_as_no_claim(self, literal: str):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            f"---\nbranch: {literal}\n---\n"
        ) is None

    def test_a_key_merely_starting_with_branch_does_not_match(self):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            "---\nbranches: feat/x\nbranch_base: develop\n---\n"
        ) is None

    def test_outside_the_frontmatter_does_not_claim(self):
        assert _plan_index.parse_build_plan_frontmatter_branch(
            "---\nartifact: build-plan\n---\n\nbranch: feat/x\n"
        ) is None

    def test_no_frontmatter_at_all(self):
        assert _plan_index.parse_build_plan_frontmatter_branch("# Just a doc\n") is None


class TestReadStrYamlKey:
    def test_reads_top_level_scalar(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: artifacts/x-plan.md\nother: 1\n")
        assert read_str_yaml_key(p, "active_build_plan") == "artifacts/x-plan.md"

    def test_strips_quotes_and_comments(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text('active_build_plan: "artifacts/y-plan.md"  # the active one\n')
        assert read_str_yaml_key(p, "active_build_plan") == "artifacts/y-plan.md"

    def test_ignores_nested_key(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("nested:\n  active_build_plan: artifacts/z-plan.md\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_missing_key_returns_none(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("coverage_required: true\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_missing_file_returns_none(self, tmp_path: Path):
        assert read_str_yaml_key(tmp_path / "nope.yaml", "active_build_plan") is None

    def test_null_literal_reads_as_none(self, tmp_path: Path):
        # VWS-7N3K: the YAML null literal is the canonical "no active plan" form;
        # it must read as unset, not as the truthy string "null".
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: null\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_tilde_literal_reads_as_none(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: ~\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_null_literal_case_insensitive(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: NULL\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_null_with_inline_comment_reads_as_none(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: null  # no plan between build plans\n")
        assert read_str_yaml_key(p, "active_build_plan") is None

    def test_value_containing_null_substring_preserved(self, tmp_path: Path):
        # Only the bare null/~ literal normalizes — a real path that merely
        # contains "null" is a value, not the opt-out.
        p = tmp_path / "s.yaml"
        p.write_text("active_build_plan: artifacts/nullable-plan.md\n")
        assert read_str_yaml_key(p, "active_build_plan") == "artifacts/nullable-plan.md"


class TestProductHookMirrorParity:
    """The inline prawduct-hook scalar reader must match the lib one on the same
    inputs (same discipline as the GITIGNORE_ENTRIES mirror test).

    The RESOLVER half of this mirror is gone. ``_resolve_build_plan_path`` lost
    its last caller when ``staleness_scan`` moved to ``lib/briefing.py`` and was
    rewritten onto the lib resolver (now ``work_unit.resolve``), so the cases deleted here
    pinned two implementations of which only one was ever run — and branch-scoped
    resolution would have meant duplicating a directory walk and a git subprocess
    into the unreachable one. What is asserted instead is that the mirror is
    really gone, so a future edit cannot quietly restore the duplicate.

    ``_read_str_yaml_key`` STAYS: it has four live callers in the hook, and its
    parity cases below are unchanged.
    """

    def test_the_resolver_mirror_is_retired(self):
        # Deletion is the contract now. A reinstated inline resolver is a second
        # implementation of branch precedence that nothing calls and nothing
        # would notice drifting.
        assert not hasattr(_hook, "_resolve_build_plan_path")
        assert not hasattr(_hook, "_BUILD_PLAN_POINTER_KEY")
        assert not hasattr(_hook, "_DEFAULT_BUILD_PLAN_REL")

    def test_the_lib_constants_are_still_the_contract(self):
        # They were asserted through the mirror; they are still the public names
        # every consumer reads, so they keep a home here.
        assert DEFAULT_BUILD_PLAN_REL == "artifacts/build-plan.md"
        assert BUILD_PLAN_POINTER_KEY == "active_build_plan"

    def test_str_key_parity(self, tmp_path: Path):
        p = tmp_path / "s.yaml"
        p.write_text('active_build_plan: "artifacts/y-plan.md"  # c\n')
        assert _hook._read_str_yaml_key(p, "active_build_plan") == read_str_yaml_key(p, "active_build_plan")

    def test_str_key_null_parity(self, tmp_path: Path):
        # VWS-7N3K: both mirrors normalize the YAML null literal to None.
        for literal in ("null", "~", "NULL"):
            p = tmp_path / "s.yaml"
            p.write_text(f"active_build_plan: {literal}\n")
            assert _hook._read_str_yaml_key(p, "active_build_plan") is None
            assert _hook._read_str_yaml_key(p, "active_build_plan") == read_str_yaml_key(
                p, "active_build_plan"
            )


class TestSessionGitignoreMirror:
    """The hook's inline ``_SESSION_GITIGNORED_PATHS`` (used by
    ``_untrack_session_files``) must stay in sync with ``core.GITIGNORE_ENTRIES``
    (the ``.gitignore`` writer's source). The two cover the same session-file set;
    the documented differences are that core additionally carries ``__pycache__/``
    and trailing slashes on its directories (it writes ``.gitignore`` lines),
    while the hook uses bare paths (it feeds ``git ls-files`` untracking).

    Restores the parity test deleted with ``tests/test_coverage_gaps.py`` in M4 —
    without it the two lists drift silently, re-tracking a session file in one path
    while gitignoring it in the other.
    """

    def test_session_file_sets_match(self):
        hook_set = {p.rstrip("/") for p in _hook._SESSION_GITIGNORED_PATHS}
        core_session = {p.rstrip("/") for p in _mod.GITIGNORE_ENTRIES} - {"__pycache__"}
        assert hook_set == core_session

    def test_pycache_is_core_only(self):
        # core writes __pycache__/ to .gitignore; the hook never untracks it.
        assert any(p.rstrip("/") == "__pycache__" for p in _mod.GITIGNORE_ENTRIES)
        assert not any(p.rstrip("/") == "__pycache__" for p in _hook._SESSION_GITIGNORED_PATHS)


# --- build-plan chunk-heading parse guard (BLD-7P3K) ------------------------
#
# A plan that lists chunks in `## Status` as `- [ ] Chunk NN: ...` but writes
# their bodies as `#### Chunk NN:` (four-hash, e.g. nested under a `### Lane`
# grouping) silently defeats every `### Chunk ` parser in the codebase —
# verify-chunk-refs, `_parse_build_plan_chunk_type` (fail-closes the chunk
# type to `code`), and the `lib/critic_mode.py` plan-override. Nothing errors;
# governance just quietly stops resolving the chunk. These helpers mirror the
# production heading rule exactly (``lib/buildplan_refs.py`` — moved there in
# STH-9V4K ch.3): a heading counts only if it `startswith("### Chunk ")` AND
# carries a colon, with the leading-zero-tolerant ID before the colon.

# Status line: "- [ ] Chunk 01: ..." / "- [x] Chunk 01: ..." (checkbox + colon).
_STATUS_CHUNK_RE = re.compile(r"^- \[[ xX]\] Chunk (\S+):")


def _status_chunk_ids(content: str) -> list[str]:
    """Chunk IDs listed in the plan's ``## Status`` section, in order."""
    ids: list[str] = []
    in_status = False
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            in_status = stripped == "## Status"
            continue
        if not in_status:
            continue
        m = _STATUS_CHUNK_RE.match(line)
        if m:
            ids.append(m.group(1))
    return ids


def _parseable_body_chunk_ids(content: str) -> set[str]:
    """Leading-zero-normalized IDs of chunk headings **the production parser accepts**.

    #211: this used to REPLICATE the matcher (hard-coded three-hash + a literal
    colon) and had drifted strictly narrower than production, which accepts
    ``##`` or ``###`` and any of ``: — – ( -`` or end-of-line
    (``_CHUNK_HEADING_RE``, broadened by BLD-5J8N for the em-dash research-plan
    form). A guard narrower than the thing it guards fails plans that parse
    perfectly well.

    The fix is to CONSUME the production regex rather than widen a copy of it —
    `plugin/lib/buildplan_refs.py` owns the chunk-heading contract, and a second
    implementation of an owned contract is what drifted in the first place. Do
    NOT re-narrow `_CHUNK_ID_SEP` to match what this used to accept: that would
    re-break the em-dash form on purpose enabled earlier.
    """
    found: set[str] = set()
    for line in content.splitlines():
        match = _bpr._CHUNK_HEADING_RE.match(line.strip())
        if match:
            found.add(match.group(1).lstrip("0") or "0")
    return found


def _assert_status_chunks_parse(content: str) -> None:
    """Every ``## Status`` chunk ID must resolve to a parseable body heading."""
    body = _parseable_body_chunk_ids(content)
    unresolved = [
        cid for cid in _status_chunk_ids(content)
        if (cid.lstrip("0") or "0") not in body
    ]
    assert not unresolved, (
        f"Status chunk IDs with no parseable chunk heading: {unresolved}. "
        f"`buildplan_refs._CHUNK_HEADING_RE` accepts `##` or `###` + `Chunk "
        f"<id>` + one of `: — – ( -` or end-of-line; a `#### Chunk` (wrong "
        f"depth) or a separator outside that set silently defeats every chunk "
        f"parser — fix the heading depth/form."
    )


class TestGuardMatchesProductionHeadingContract:
    """#211: the guard must not be narrower than the parser it guards.

    It replicated the matcher as three-hash + a literal colon while production
    accepted `##`/`###` and five separators, so a plan using an authoring form
    the runtime parses fine failed the guard. Consuming `_CHUNK_HEADING_RE`
    makes the drift structurally impossible; these cases pin that it is really
    consumed, so re-introducing a copy fails here.
    """

    @pytest.mark.parametrize(
        "heading",
        [
            "### Chunk 01: Name",
            "## Chunk 01: Name",
            "### Chunk 01 — Name",
            "## Chunk 01 — Name",
            "### Chunk 01 – Name",
            "### Chunk 01 (adapter)",
            "### Chunk 01 - Name",
            "### Chunk 01",
            # The leading checkbox: a plan that carries its roster's tick marks
            # into the body headings.
            "### [ ] Chunk 01: Name",
            "### - [x] Chunk 01 — Name",
        ],
    )
    def test_production_accepted_forms_are_accepted_by_the_guard(self, heading: str):
        assert _parseable_body_chunk_ids(heading + "\n") == {"1"}

    def test_a_dotted_id_survives_normalization_intact(self):
        # Sub-chunk numbering: the guard normalizes leading zeros only, so the
        # dot must reach the comparison — `1.2` folding to `1` would silently
        # resolve a Status entry against the wrong chunk's heading.
        assert _parseable_body_chunk_ids("### Chunk 01.2: Name\n") == {"1.2"}

    def test_wrong_depth_is_still_rejected(self):
        # The silent-defeat the guard exists for: `####` is outside `#{2,3}`.
        assert _parseable_body_chunk_ids("#### Chunk 01: Name\n") == set()


class TestChunkLineForms:
    """The Status-line matcher must accept every form plans actually write.

    This class once pinned an AGREEMENT between two matchers — the derived-view
    module matched the Status line to flip its box, `buildplan_refs` parsed the
    id out of the same line, and widening one side alone was a new defect rather
    than a partial fix: a bold Status line whose box flipped but whose id could
    not be parsed made the plan read as having NO current chunk, so
    `verify-chunk-refs` exited 0 having verified nothing — strictly worse than
    the uniformly-invisible pre-state.

    There is one matcher now, so the two cannot disagree. What survives is the
    obligation that made the disagreement matter: every form a plan author
    writes must parse. The bold form is in the list because it is the one that
    was silently unparseable.
    """

    @pytest.mark.parametrize(
        "item_text,expected",
        [
            ("Chunk 01: A", "01"),
            ("Chunk 01 — A", "01"),
            ("**Chunk 01** — A", "01"),
            ("**Chunk 01**: A", "01"),
            ("Chunk 01", "01"),
        ],
    )
    def test_item_matcher_accepts_every_status_form(self, item_text: str, expected: str):
        assert _bpr._chunk_id_from_item_text(item_text) == expected

    def test_a_bold_status_line_resolves_end_to_end(self):
        """The end-to-end shape of the original defect, now single-sided: the id
        must come out of a real Status line including its `- [ ] ` prefix."""
        line = "- [ ] **Chunk 03** — the adapter"
        items = list(_plan_index.iter_status_section_items(f"## Status\n\n{line}\n"))
        assert items == [(False, "**Chunk 03** — the adapter")]
        assert _bpr._chunk_id_from_item_text(items[0][1]) == "03"


class TestGitRefPrefixes:
    """#333: `missing-ref:` is BLOCKING, so a branch name in plan prose that is
    not recognized as a ref fails a review on the branch name itself."""

    @pytest.mark.parametrize(
        "token",
        [
            "feat/backlog-burndown",
            "chore/deps",
            "refactor/views",
            "perf/pacer",
            "ci/matrix",
            "wip/spike",
            "dependabot/pip/urllib3-2.0.7",
            "renovate/lock-file-maintenance",
            # pre-existing git-flow coverage must not regress
            "feature/upgrade-discovery-relay",
            "release/v3.2.0",
            "origin/develop",
        ],
    )
    def test_branch_token_is_not_treated_as_a_file_path(self, token: str):
        assert not _bpr._looks_like_file_path(token)

    @pytest.mark.parametrize(
        "token",
        [
            # A real extensionless path under a ref-shaped first segment stays
            # checked only when it carries an extension — this is the coverage
            # the rejected shape-rule alternative would have dropped wholesale.
            "feat/module.py",
            "ci/config.yml",
            # Ordinary source paths are unaffected.
            "plugin/lib/plan_index.py",
            "documentation/release-process.md",
            # THE load-bearing case for rejecting the shape-rule alternative:
            # this repo's most-cited path carries no extension, so "a token is a
            # path only if its final segment looks like a filename" would stop
            # verifying it. If this ever stops being checked, the rationale in
            # `_GIT_REF_PREFIXES` is void and needs rewriting, not patching.
            "plugin/bin/prawduct-hook",
        ],
    )
    def test_real_paths_are_still_checked(self, token: str):
        assert _bpr._looks_like_file_path(token)


class TestActiveBuildPlanChunkHeadingsParse:
    """Guard: the active build plan's `## Status` chunk IDs each map to a body
    heading the production parser accepts (`buildplan_refs._CHUNK_HEADING_RE` —
    `##`/`###` plus any of `: — – ( -` or end-of-line, consumed here rather than
    replicated; #211).

    Scope is **test-only** for this batch; a runtime-check-for-any-product
    variant (the hook flagging the active plan at session start) is deferred —
    backlog BLD-7P3K.

    The live-active-plan guard is the primary requirement; the in-test fixtures
    keep the guard deterministic even when this worktree's active pointer is
    unset (the integrator sets it, so the live check dogfoods the cleanup-batch
    plan once merged).
    """

    @pytest.mark.uncacheable("its subject is this checkout's own active build plan, via its .git/HEAD")
    def test_active_plan_status_chunks_have_parseable_headings(self):
        # The repo's own `.prawduct/`: `_ROOT` is `plugin/`, and resolving under
        # it found no plan in any state, so this guard skipped unconditionally.
        binding = _work_unit.resolve(_ROOT.parent)
        plan_path = binding.plan_path
        if plan_path is None or not plan_path.is_file():
            pytest.skip(f"no build plan governs this checkout ({binding.reason})")
        content = plan_path.read_text()
        status_ids = _status_chunk_ids(content)
        if not status_ids:
            pytest.skip(f"active plan {plan_path.name} has no `## Status` chunk list")
        _assert_status_chunks_parse(content)

    def test_fixture_good_plan_passes(self):
        good = (
            "## Status\n"
            "- [ ] Chunk 01: AAA — do a thing\n"
            "- [x] Chunk 02: BBB — done thing\n"
            "## Build Chunks\n"
            "### Chunk 01: AAA — do a thing\n"
            "**Type:** code\n"
            "### Chunk 02: BBB — done thing\n"
            "**Type:** doc-only\n"
        )
        _assert_status_chunks_parse(good)  # no AssertionError

    def test_fixture_four_hash_heading_fails(self):
        # The exact bug: bodies written as `#### Chunk` under a `### Lane`.
        malformed = (
            "## Status\n"
            "- [ ] Chunk 01: AAA — do a thing\n"
            "## Build Chunks\n"
            "### Lane A\n"
            "#### Chunk 01: AAA — do a thing\n"
            "**Type:** code\n"
        )
        with pytest.raises(AssertionError):
            _assert_status_chunks_parse(malformed)

    def test_fixture_missing_colon_heading_fails(self):
        # `### Chunk 01 AAA` (no colon) — the parsers split on ":" and miss it.
        malformed = (
            "## Status\n"
            "- [ ] Chunk 01: AAA — do a thing\n"
            "## Build Chunks\n"
            "### Chunk 01 AAA — do a thing\n"
            "**Type:** code\n"
        )
        with pytest.raises(AssertionError):
            _assert_status_chunks_parse(malformed)


# =============================================================================
# BLD-8F2Q — verify-chunk-refs handles `path::symbol` tokens (path-only check)
# =============================================================================


def _work_tree(project: Path) -> None:
    """Make ``project`` a git work tree on ``main``, with nothing committed.

    The readers these fixtures exercise resolve "the active plan" through the
    work-unit binding, and outside a work tree there is no branch to bind, so
    the checkout is unbound and no plan is read (#1050: the old resolver fell
    through to the conventional path there). A fixture whose subject is the
    parser, not the binding, is therefore a work tree; its plan declares no
    ``branch:``, so the legacy window binds it. Unborn on purpose: the branch is
    read from HEAD, and a test that commits its own seed still can.
    """
    project.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=project, check=True)


def _project_with_chunk(tmp_path: Path, chunk_body: str) -> tuple[Path, Path]:
    """Create a project root with a one-chunk build-plan. Returns (project, prawduct)."""
    project = tmp_path / "proj"
    prawduct = project / ".prawduct"
    (prawduct / "artifacts").mkdir(parents=True)
    _work_tree(project)
    (prawduct / "project-state.yaml").write_text("")
    plan = (
        "---\nartifact: build-plan\n---\n\n"
        "## Build Chunks\n\n"
        "### Chunk 01: a chunk\n\n"
        + chunk_body
        + "\n## Next Section\n"
    )
    (prawduct / "artifacts" / "build-plan.md").write_text(plan)
    return project, prawduct


def _project_with_status_and_chunk(
    tmp_path: Path, status: str, chunk_body: str
) -> tuple[Path, Path]:
    """Like `_project_with_chunk` but with a real `## Status` roster, which
    `plan_status.chunk_states` reads as done (in memory) for a ticked box."""
    project = tmp_path / "proj"
    prawduct = project / ".prawduct"
    (prawduct / "artifacts").mkdir(parents=True)
    _work_tree(project)
    (prawduct / "project-state.yaml").write_text("")
    plan = (
        "---\nartifact: build-plan\n---\n\n"
        f"## Status\n\n{status}\n"
        "## Build Chunks\n\n"
        "### Chunk 01: a chunk\n\n" + chunk_body + "\n## Next Section\n"
    )
    (prawduct / "artifacts" / "build-plan.md").write_text(plan)
    return project, prawduct


class TestBuiltNotDoneNoticeNarrowing:
    """The built-but-not-done notice's silence conditions (#1051; it replaced
    the unticked-committed-chunk tripwire, whose silences this class pinned).

    A control that fires on every session stops being read
    (`nonfunctional-requirements.md` § Direction), so it must stay quiet unless
    it has something to say — and say nothing before paying for a git walk it
    does not need. Its POSITIVE behaviour, and both call sites, are pinned in
    `test_handoff_parser_correctness.py::TestBuiltNotDoneNotice`.
    """

    def _repo(self, tmp_path: Path, *, status: str, work_tree: bool = True) -> Path:
        project = tmp_path / "proj"
        prawduct = project / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        if work_tree:
            _work_tree(project)
        (prawduct / "project-state.yaml").write_text("base_branch: main\n")
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "---\nartifact: build-plan\n---\n\n"
            f"## Status\n\n{status}\n"
            "## Build Chunks\n\n### Chunk 01: a chunk\n\n- does a thing\n"
        )
        return project

    def test_silent_outside_a_git_work_tree(self, tmp_path: Path):
        # No work tree, so no branch binds a plan and none is borrowed.
        project = self._repo(tmp_path, status="- [ ] Chunk 01: a chunk\n", work_tree=False)
        assert _plan_status.built_not_done_notice(project) is None

    def test_silent_when_there_is_no_plan(self, tmp_path: Path):
        project = tmp_path / "proj"
        (project / ".prawduct" / "artifacts").mkdir(parents=True)
        _work_tree(project)
        assert _plan_status.built_not_done_notice(project) is None

    def test_silent_when_nothing_is_open_and_git_is_never_walked(
        self, tmp_path: Path, monkeypatch
    ):
        # Nothing open means nothing to report, before `built_chunks` runs —
        # the cheap exit that keeps the walk off the boundary's budget.
        project = self._repo(tmp_path, status="- [x] Chunk 01: a chunk\n")

        def no_walk(*_a, **_k):
            raise AssertionError("built_report walked git for a plan with nothing open")

        monkeypatch.setattr(_plan_status, "built_report", no_walk)
        assert _plan_status.built_not_done_notice(project) is None

    def test_an_open_chunk_does_walk_git(self, tmp_path: Path, monkeypatch):
        # The control for the test above: with a chunk open the walk runs, so
        # the stub's silence there is the cheap exit, not an unreached stub.
        project = self._repo(tmp_path, status="- [ ] Chunk 01: a chunk\n")
        calls = []
        monkeypatch.setattr(
            _plan_status, "built_report",
            lambda *a, **k: calls.append(a) or _plan_status.BuiltReport(set()),
        )
        assert _plan_status.built_not_done_notice(project) is None
        assert len(calls) == 1

    def test_the_token_is_stable_and_greppable(self):
        # A control whose findings are printed and forgotten can never be
        # retired on evidence, so the token is a fixed literal, pinned absolute.
        assert _plan_status.BUILT_NOT_DONE_TOKEN == "built-not-done"


class TestChunkRefWaiver:
    """A chunk body DISCUSSES paths as well as declaring them, and a backtick
    scan cannot tell the two apart.

    The forcing case: a carried-in review observation naming the path a past
    defect was about — a scan root that never existed on any branch. The prose
    is correct *because* the path is missing, so the check fires on every future
    run and the only escapes are to launder the record to satisfy the linter or
    to carry a permanent blocking finding. The exemption is the repo's ordinary
    waiver pragma, so it demands a reason and stays visible where it applies.
    """

    _REASON = "the path is the SUBJECT of a recorded defect, not a deliverable"

    def test_a_waived_line_contributes_no_refs(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path,
            f"- <!-- prawduct:allow prawduct/chunk-ref-missing -- {self._REASON} -->\n"
            "  the `lib/never_existed.py` scan root\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_the_same_line_without_the_waiver_still_reports(self, tmp_path: Path):
        """The paired positive. Without it, the test above is satisfied by an
        extractor that stopped reporting anything at all."""
        _project, prawduct = _project_with_chunk(
            tmp_path, "- the `lib/never_existed.py` scan root\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/never_existed.py"]

    def test_a_reasonless_waiver_does_not_waive(self, tmp_path: Path):
        """`waivers.line_waives` requires a reason, and this check must inherit
        that rather than accept a bare pragma — an unexplained exemption is the
        thing the waiver mechanism exists to prevent."""
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- <!-- prawduct:allow prawduct/chunk-ref-missing -->\n"
            "  the `lib/never_existed.py` scan root\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/never_existed.py"]

    def test_the_waiver_does_not_leak_to_other_lines(self, tmp_path: Path):
        """Scoped to the line it sits on (and the one below, per `waivers.waives`)
        — a chunk-wide exemption would silently stop checking real deliverables."""
        _project, prawduct = _project_with_chunk(
            tmp_path,
            f"- <!-- prawduct:allow prawduct/chunk-ref-missing -- {self._REASON} -->\n"
            "  the `lib/never_existed.py` scan root\n"
            "\n"
            "- touches `lib/also_missing.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/also_missing.py"]

    def test_an_unrelated_rule_id_does_not_waive(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- <!-- prawduct:allow prawduct/broad-except -- unrelated -->\n"
            "  the `lib/never_existed.py` scan root\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/never_existed.py"]


class TestNewQualifierExpiry:
    """#224(a): `new `path`` is a forward reference only while the chunk is open.

    An exemption that never expires means a chunk can promise to create a file,
    not create it, and never be caught.
    """

    def test_exemption_holds_while_the_chunk_is_open(self, tmp_path: Path):
        _project, prawduct = _project_with_status_and_chunk(
            tmp_path,
            "- [ ] Chunk 01: a chunk\n",
            "- creates new `lib/created.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_exemption_expires_once_the_chunk_is_complete(self, tmp_path: Path):
        _project, prawduct = _project_with_status_and_chunk(
            tmp_path,
            "- [x] Chunk 01: a chunk\n",
            "- creates new `lib/created.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]

    def _scoped_project(self, tmp_path: Path) -> tuple[Path, Path]:
        project = tmp_path / "proj"
        prawduct = project / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        _work_tree(project)
        (prawduct / "project-state.yaml").write_text("")
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "---\nartifact: build-plan\nscope: expiry\n---\n\n"
            "## Build Chunks\n\n### Chunk 01: a chunk\n\n- creates new `lib/created.py`\n"
            "\n## Next Section\n"
        )
        return project, prawduct

    def test_a_fact_certified_chunk_expires_its_exemption(self, tmp_path: Path):
        """#1051: done is `plan_status.chunk_states`' answer, read from the
        fact store — no box involved. The control is the same plan before the
        fact lands."""
        project, prawduct = self._scoped_project(tmp_path)
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []
        appended = _evidence.append_fact(project, "chunk-imported", "chunk-imported-x", {
            "scope": "expiry", "chunk": "01", "source": "status-box",
            "imported_at": "2026-10-25T00:00:00Z",
        })
        assert appended.get("status") == "appended", appended
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]

    def test_facts_the_caller_holds_are_the_ones_read(self, tmp_path: Path):
        """`facts=` is honoured instead of the store: an empty store on disk,
        and the done answer comes from what the caller passed."""
        _project, prawduct = self._scoped_project(tmp_path)
        facts = {"status": "ok", "facts": [{
            "schema": 1, "kind": "chunk-imported", "id": "chunk-imported-y",
            "ts": "2026-10-25T00:00:00Z", "actor": {},
            "body": {"scope": "expiry", "chunk": "01", "source": "status-box",
                     "imported_at": "2026-10-25T00:00:00Z"},
        }]}
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01", facts=facts)
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]

    def test_uncertain_completion_fails_toward_the_exemption(self, tmp_path: Path):
        # No `## Status` roster at all — nothing to reason about, so nothing
        # expires. A false missing-ref fires on every review of an open chunk;
        # a missed one surfaces at the next verify.
        _project, prawduct = _project_with_chunk(
            tmp_path, "- creates new `lib/created.py`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_non_contiguous_roster_never_expires_an_open_chunk(
        self, tmp_path: Path
    ):
        # `- [x] 01, - [ ] 02, - [x] 03` on the CHECKBOX path. This roster is
        # chosen to be wrong under BOTH rival rules, and each assertion below
        # kills a different one:
        #   * a count-slice (`progress.complete` is 2) names 01 and 02, expiring
        #     the exemption on 02 — which is OPEN;
        #   * a uniform prefix-before-`current_id` names only 01, letting 03 —
        #     which is CHECKED, i.e. done under the reading in force — keep an
        #     exemption it has no claim to.
        # So on this path the `checked` flags are read directly — which is now
        # the ONLY path: the git-derived reading this sentence used to contrast
        # against was retired with the derived-view model, and the test it named
        # went with it. Kept as the reason the flags are read directly rather
        # than rewritten away, because the alternative it rejects is the one a
        # future reader would otherwise re-propose.
        project = tmp_path / "proj"
        prawduct = project / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        _work_tree(project)
        (prawduct / "project-state.yaml").write_text("")
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "---\nartifact: build-plan\n---\n\n"
            "## Status\n\n"
            "- [x] Chunk 01: first\n- [ ] Chunk 02: open\n- [x] Chunk 03: later\n\n"
            "## Build Chunks\n\n"
            "### Chunk 02: open\n\n- creates new `lib/open.py`\n\n"
            "### Chunk 03: later\n\n- creates new `lib/later.py`\n"
        )
        # Chunk 02 is OPEN — exempt under any correct rule. This is the
        # assertion the count-slice defect breaks.
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "02")["file_paths"] == []
        # Chunk 03 is CHECKED, i.e. complete under the reading actually in force,
        # but it sits AFTER `current_id`. A uniform prefix-before-current rule
        # under-reports it and lets it keep an exemption it has no claim to —
        # so on the checkbox path the `checked` flags are read directly, and
        # this is the assertion that tells the two rules apart.
        refs03 = _bpr._parse_build_plan_chunk_refs(prawduct, "03")
        assert [r["ref"] for r in refs03["file_paths"]] == ["lib/later.py"]

    # `test_git_derived_reading_drives_the_expiry_when_boxes_are_unflipped` stood
    # here. It pinned the count-slice defect, which existed only on the retired
    # git-derived reading: there `progress.complete` was a bare COUNT and slicing
    # a non-contiguous roster by it expired the exemption on the OPEN chunk. With
    # one reading the `checked` flag is per-item and exact, so the defect has no
    # route back. The non-contiguous case itself is still covered — by the
    # checkbox test directly above, which is where it now belongs.

    def test_a_non_chunk_roster_entry_does_not_withhold_a_done_chunks_expiry(
        self, tmp_path: Path
    ):
        """Renegotiated by #1051 Chunk 06 (was
        `test_unparseable_roster_entry_fails_toward_the_exemption`, which
        asserted the exemption was KEPT). The old reader reasoned by roster
        POSITION, so one entry naming no chunk made every placement unsafe and
        it answered "cannot tell". Done is now `plan_status.chunk_states`' answer
        per chunk id, which a non-chunk entry cannot shift: chunk 01 is done, so
        its `new` exemption expires. What still fails toward the exemption — a
        plan that cannot be read, a rejected heading — reads `open` there."""
        _project, prawduct = _project_with_status_and_chunk(
            tmp_path,
            "- [x] Chunk 01: a chunk\n- [x] not a chunk line at all\n",
            "- creates new `lib/created.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]

    def test_completed_chunk_still_exempts_a_file_that_now_exists(
        self, tmp_path: Path
    ):
        # Expiry is not "always report" — the file the chunk promised was
        # created, so there is nothing to report.
        project, prawduct = _project_with_status_and_chunk(
            tmp_path,
            "- [x] Chunk 01: a chunk\n",
            "- creates new `lib/created.py`\n",
        )
        (project / "lib").mkdir()
        (project / "lib" / "created.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        # The ref is now CHECKED (the exemption expired)...
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]
        # ...and passes, because the chunk really did create it. Expiry surfaces
        # the ref for verification; it does not assert the file is missing.
        assert _bpr._verify_chunk_refs(project, refs) == []


class TestRemovalQualifier:
    """A deliverable declared as a REMOVAL is satisfied by absence.

    Without this the check is structurally unable to pass a retirement chunk: it
    asserts existence for every backticked deliverable ref, so a chunk whose job
    is deleting `x.py` reports `missing-ref: x.py` **because it succeeded** — at
    BLOCKING severity, so the work cannot be closed honestly. It bit this repo's
    own derived-views retirement, on three refs at once.
    """

    def test_verb_before_the_path_exempts(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path, "- deleted `lib/gone.py` — the derived-view module\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    @pytest.mark.parametrize("phrase", ["deleted", "removed", "retired", "is deleted", "are removed"])
    def test_verb_after_the_path_exempts(self, tmp_path: Path, phrase: str):
        """Both orders, because both read naturally in a Deliverables line and a
        plan author should not have to know which one the parser prefers."""
        _project, prawduct = _project_with_chunk(
            tmp_path, f"- `lib/gone.py` {phrase} here\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_wrapped_list_item_continuation_still_exempts(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Deliverables:**\n"
            "  - the machinery goes, which means\n"
            "    deleted `lib/gone.py` alongside its tests\n",
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_narrative_prose_does_not_exempt(self, tmp_path: Path):
        """Same narrowing as `new`, for the same reason: one sentence mentioning
        a deletion must not exempt a real deliverable for the whole chunk.

        And the same #552 restatement as its `new` sibling — the property is
        asserted about the DECLARED deliverable, since the narrative mention is
        a citation that now contributes nothing on its own. Both halves matter:
        the prose does not exempt, and the prose is not itself reported.
        """
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "Context: this follows the run that deleted `lib/gone.py` last week.\n"
            "\n"
            "- **Deliverables:** `lib/gone.py` lands here\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]

    def test_an_undeclared_missing_path_is_still_reported(self, tmp_path: Path):
        """The exemption must be NARROW — the control's whole value is catching a
        deliverable that was promised and skipped. A removal declaration for one
        path must not blanket the item it sits in.
        """
        project, prawduct = _project_with_chunk(
            tmp_path, "- deleted `lib/gone.py`, and `lib/promised.py` lands\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/promised.py"]
        assert [m["ref"] for m in _bpr._verify_chunk_refs(project, refs)] == [
            "lib/promised.py"
        ]

    def test_a_removed_path_that_still_exists_is_not_reported_either(
        self, tmp_path: Path
    ):
        """No expiry, where `new` has one, and this is the asymmetry.

        `new` expires when the chunk completes because a promised file that still
        does not exist is a real miss. A removal is the opposite: before the work
        lands the file is still there and resolves on its own, and after it lands
        its absence IS the delivery — so there is no state in which the ref check
        is the right instrument for "was it actually deleted?".
        """
        project, prawduct = _project_with_chunk(
            tmp_path, "- deleted `lib/gone.py` — retiring the module\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "gone.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []


class TestNewQualifierScope:
    """#224(b): `new` before a backticked token is not always a declaration."""

    def test_list_item_declaration_exempts(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path, "- new `lib/created.py` — the parser\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_numbered_list_item_declaration_exempts(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path, "1. new `lib/created.py` — the parser\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_wrapped_list_item_continuation_still_exempts(self, tmp_path: Path):
        # A list item does not end at its first newline, and this repo's plans
        # wrap deliverable bullets — the declaration routinely lands on a
        # continuation line. Matching per-line dropped the exemption for the
        # DOMINANT declaration form and would have emitted BLOCKING
        # `missing-ref:` on open chunks.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Deliverables:**\n"
            "  - the parser rewrite, which lands as\n"
            "    new `lib/created.py` alongside the existing walk\n",
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_narrative_prose_does_not_exempt(self, tmp_path: Path):
        # The defect: one adjectival sentence in a paragraph silently exempted a
        # real path from verification for the WHOLE chunk section.
        #
        # Asserted against a DECLARED deliverable since #552, because the prose
        # occurrence is now a citation and contributes no ref of its own. That
        # is the stronger form of the same property rather than a weaker one: it
        # pins both rules at once — the narrative `new` exempts nothing, AND the
        # deliverable it sits above is still verified. Asserting on the prose
        # occurrence alone would have made this test's subject the citation, and
        # a citation being reported is the defect #552 is about.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "Context: this reworks the new `lib/created.py` behaviour.\n"
            "\n"
            "- **Deliverables:** `lib/created.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["lib/created.py"]

    def test_declaration_still_exempts_outside_deliverables(self, tmp_path: Path):
        # Why this is scoped to list items and not to the Deliverables block:
        # real plans name files they create in `- **Tests:**` and in acceptance
        # criteria, and those are legitimate forward references.
        _project, prawduct = _project_with_chunk(
            tmp_path, "- **Tests:** the new `tests/test_created.py` above\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []


class TestCitationsAreNotDeclarations:
    """#552: a path the chunk DISCUSSES is not a path the chunk owes.

    The reported case: a plan enumerating broken paths by name as its
    adversarial evidence drew eight BLOCKING `chunk-ref-missing` findings
    against a record that was correct *because* those paths were absent. Two
    extractors then disagreed about one tree — `test_path_reference_resolution`
    had already moved to form-based extraction and called the same references
    clean — with the naive one holding the veto.

    Position decides and command position overrides. These pin both halves,
    and the second half is not garnish: a rule that only ever *removes* refs
    can be made to pass by removing all of them, so every test here that
    asserts a citation is dropped has a sibling asserting a declaration is not.
    """

    def test_a_path_in_a_narrative_paragraph_is_not_a_deliverable(self, tmp_path: Path):
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "The defect was a scan root that never existed on any branch:\n"
            "`plugin/tests` is named here because it is missing.\n",
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_a_path_in_the_description_field_is_not_a_deliverable(self, tmp_path: Path):
        # A `Description` bullet IS a list item, so the list-item scoping the
        # `new` qualifier uses does not reach it. The label rule does.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Description:** the old reader looked in `plugin/nowhere/gone.py`,\n"
            "  which is the whole reason this chunk exists.\n",
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []

    def test_a_deliverable_beside_a_description_is_still_verified(self, tmp_path: Path):
        # The sibling that stops the rule from being satisfiable by extracting
        # nothing: one bullet is dropped and the next is not.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Description:** the old reader looked in `plugin/nowhere/gone.py`.\n"
            "- **Deliverables:** `plugin/lib/replacement.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/replacement.py"]

    def test_a_wrapped_description_continuation_stays_excluded(self, tmp_path: Path):
        # This repo's plans wrap a Description across many indented lines. If the
        # label's scope ended at its first newline, most of the prose #552 is
        # about would still be extracted and the fix would look like it worked.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Description:** the reader is wrong. It resolves against\n"
            "  `plugin/nowhere/one.py` and then falls back to\n"
            "  `plugin/nowhere/two.py`, neither of which exists.\n"
            "- **Deliverables:** `plugin/lib/replacement.py`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/replacement.py"]

    @pytest.mark.parametrize(
        "label", ["Tests", "Artifacts consumed", "Done when", "Acceptance criteria"]
    )
    def test_every_other_declaration_field_stays_checked(self, tmp_path: Path, label: str):
        # `_LIST_ITEM_RE` already argues against scoping to Deliverables alone,
        # and the corpus agrees: plans name load-bearing paths in all four of
        # these. A denylist of prose labels keeps them; an allowlist of
        # declaration labels would have to enumerate them and would miss the
        # long tail of ad-hoc ones authors actually write.
        _project, prawduct = _project_with_chunk(
            tmp_path, f"- **{label}:** `plugin/lib/target.py`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/target.py"]

    def test_an_invented_declaration_label_stays_checked(self, tmp_path: Path):
        # The reason the rule is a denylist. Real plans in this repo carry
        # `Surfaces this touches`, `Delivers`, `Deliverable files`,
        # `Scope — delete`. None of those would survive an allowlist.
        _project, prawduct = _project_with_chunk(
            tmp_path, "- **Surfaces this touches:** `plugin/lib/target.py`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/target.py"]

    def test_command_position_in_prose_is_still_an_instruction(self, tmp_path: Path):
        # Form overrides position. A Description that tells the reader to run
        # something names a path a relocation would strand, and prose is where
        # that instruction legitimately lives.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Description:** confirm with `grep -rn installed_plugins plugin/lib/gone.py`\n"
            "  before starting.\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/gone.py"]

    def test_a_bare_citation_beside_a_command_is_still_dropped(self, tmp_path: Path):
        # The grant is per-PATH, not per-line: one instruction in a Description
        # must not re-admit every other path in it.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "- **Description:** run `python3 plugin/lib/runner.py` — the old\n"
            "  `plugin/nowhere/gone.py` is what it replaces.\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["plugin/lib/runner.py"]

    def test_the_waiver_still_works_inside_a_declaration(self, tmp_path: Path):
        # The residue the position rule cannot reach: a citation inside a
        # Deliverables bullet. The pragma stays the honest answer there, which
        # is why #552 narrows the waiver's job rather than retiring it.
        _project, prawduct = _project_with_chunk(
            tmp_path,
            "  <!-- prawduct:allow prawduct/chunk-ref-missing -- naming the removed file -->\n"
            "- **Deliverables:** `plugin/nowhere/gone.py` is what we are removing\n",
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []


class TestInstructionFormsHaveOneHome:
    """#552's other half: the form vocabulary is a library function, not a test's.

    It shipped inside `tests/test_path_reference_resolution.py` and stayed
    there while the extractor wired to the BLOCKING gate read by shape. Sharing
    the matcher is not enough on its own — the norm registry learned that one
    module over — so this pins the exported surface the test module now imports.
    """

    def test_a_bare_backticked_path_is_not_an_instruction(self):
        assert _bpr.instruction_references("the reader consults `plugin/lib/x.py`") == []

    def test_command_position_inline_and_fenced(self):
        inline = _bpr.instruction_references("run `python3 plugin/lib/x.py --json`")
        fenced = _bpr.instruction_references("```\npytest tests/test_x.py -q\n```")
        assert inline == [("command", "plugin/lib/x.py")]
        assert fenced == [("command", "tests/test_x.py")]

    def test_an_allowed_tools_grant_is_a_reference(self):
        text = "---\nallowed-tools: Read, Bash(python3 plugin/bin/prawduct-hook stop *)\n---\nbody\n"
        assert ("allowed-tools", "plugin/bin/prawduct-hook") in _bpr.instruction_references(text)

    def test_a_repository_argument_is_not_a_path(self):
        # `owner/repo` is path-shaped, sits in command position, and names
        # nothing on disk. It is the reason `is_repo_path_token` exists.
        text = "run `prawduct-hook backlog list --repo brookstalley/prawduct`"
        assert _bpr.instruction_references(text) == []

    def test_a_quoted_markdown_link_is_a_citation(self):
        # A link inside backticks is being quoted as evidence, not offered.
        assert _bpr.instruction_references("it links to `[x](../nowhere/absent.md)`") == []

    def test_invocation_forms_are_the_two_that_run_something(self):
        assert _bpr.INVOCATION_FORMS == frozenset({"command", "allowed-tools"})


class TestVerifyChunkRefsPathSymbol:
    def test_existing_path_symbol_reports_no_missing(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gone.py::some_symbol`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "gone.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        # The stored ref is the PATH portion only — not the full `path::symbol`.
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_a_broken_symlink_is_diagnosed_as_escaping_the_worktree(
        self, tmp_path: Path
    ):
        """#147: the deliverable WAS written — just not reachably from here.

        A review dispatched into a linked worktree whose `.prawduct/artifacts`
        is symlinked back at the primary checkout hits this: `Path.exists()`
        follows the link and returns False, so the ref reported as plainly
        absent and sent the reader hunting for a file that exists. The verdict
        is unchanged (it IS missing at this ref); only the diagnosis moves.
        """
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/linked.py`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "linked.py").symlink_to(
            tmp_path / "elsewhere" / "linked.py"
        )
        assert (project / "lib" / "linked.py").is_symlink()
        assert not (project / "lib" / "linked.py").exists()

        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert len(missing) == 1
        assert missing[0]["ref"] == "lib/linked.py"
        assert missing[0]["reason"] == "symlink escapes the worktree"

    def test_a_plainly_absent_file_keeps_the_ordinary_reason(self, tmp_path: Path):
        """The negative control for the branch above: no symlink, no rewording."""
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/absent.py`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert len(missing) == 1
        assert missing[0]["reason"] == "file does not exist"

    def test_missing_path_symbol_reports_path_portion_only(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gone.py::foo`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]
        missing = _bpr._verify_chunk_refs(project, refs)
        assert len(missing) == 1
        # The missing-ref message names the path, not `lib/gone.py::foo`.
        assert missing[0]["ref"] == "lib/gone.py"

    def test_new_qualifier_with_symbol_is_forward_ref(self, tmp_path: Path):
        # `new `-prefixed path::symbol -> skipped (a file the chunk creates).
        project, prawduct = _project_with_chunk(
            tmp_path, "- creates new `lib/created.py::bar`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_path_and_path_symbol_same_line_dedup(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- see `lib/gone.py` and `lib/gone.py::sym`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "gone.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        # Both collapse to one path existence-check.
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]

    def test_plain_path_unchanged(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(tmp_path, "- see `docs/x.md`\n")
        (project / "docs").mkdir()
        (project / "docs" / "x.md").write_text("doc\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["docs/x.md"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_symbol_without_slashed_path_skipped(self, tmp_path: Path):
        # No `/` before `::` -> not a path reference (e.g. a bare class::method).
        project, prawduct = _project_with_chunk(
            tmp_path, "- the `SomeClass::method` helper\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []


# =============================================================================
# BLD-2R9X — verify-chunk-refs skips glob patterns written as prose
# =============================================================================


class TestVerifyChunkRefsGlobPaths:
    """A backticked token carrying a shell-glob metacharacter (`*`, `?`, `[`) is a
    glob written in prose (e.g. `docs/requirements/*.md` in a Tests bullet), not a
    literal file. The parser must skip it, not capture it as a `missing-ref`
    (BLD-2R9X) — a literal source path never contains glob metacharacters."""

    def test_star_glob_is_skipped(self, tmp_path: Path):
        # The exact shape from the filing: a Tests bullet naming a `*.md` set.
        project, prawduct = _project_with_chunk(
            tmp_path, "- Tests: uncaptured + `docs/requirements/*.md` present\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        # And it produces no missing-ref at verification time.
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_question_mark_glob_is_skipped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(tmp_path, "- see `src/foo?.py`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_bracket_glob_is_skipped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(tmp_path, "- see `src/[abc].py`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_literal_path_alongside_glob_still_captured(self, tmp_path: Path):
        # Per-token filter: the glob is skipped while a real path on the SAME line
        # is still existence-checked (the fix doesn't drop the whole line).
        project, prawduct = _project_with_chunk(
            tmp_path, "- `lib/gone.py` plus all `docs/*.md`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "gone.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []


class TestVerifyChunkRefsGitRefs:
    """Git branch/ref names backticked in a build/release plan (`feature/…`,
    `origin/develop`) contain `/` but name a branch, not a file — the parser must
    skip them, not flag a `missing-ref`. The carveout is gated on the SUFFIX SHAPE
    of the final segment, not on the presence of a dot: a real path that merely
    starts with a git-flow prefix keeps being captured (so the carveout does not
    blind the verifier to genuine drift), while a version-numbered branch is still
    recognised as a ref."""

    def test_feature_branch_name_is_skipped(self, tmp_path: Path):
        # The exact shape that false-positived: a Prerequisites bullet naming a branch.
        project, prawduct = _project_with_chunk(
            tmp_path, "- resumes by landing `feature/backlog-service-relayout`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_remote_tracking_ref_is_skipped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(tmp_path, "- rebased on `origin/develop`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_extensioned_path_under_git_prefix_still_captured(self, tmp_path: Path):
        # Extension-gated: a real file whose path starts with a git-flow prefix is
        # still captured for existence-checking, so drift under such a path is not
        # silently skipped by the carveout.
        project, prawduct = _project_with_chunk(tmp_path, "- touches `feature/gen.py`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["feature/gen.py"]

    @pytest.mark.parametrize(
        "branch",
        [
            "release/v3.2.0",
            "release/v3.1.2",
            "feature/v3.2.0-c02-adapter-safety",
            "hotfix/v10.0.1",
        ],
    )
    def test_version_numbered_branch_is_skipped(self, tmp_path: Path, branch: str):
        """A dot in a branch name is not an extension.

        Keying the carveout on "contains no dot" left it inert for every
        version-numbered branch — precisely the ones a release cuts — so a plan
        naming its own release branch drew a BLOCKING `missing-ref:`. The gate is
        the suffix SHAPE, so `v3.2.0` (trailing dot-part `0`) reads as a ref.
        """
        project, prawduct = _project_with_chunk(tmp_path, f"- cut from `{branch}`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    @pytest.mark.parametrize(
        "ref",
        ["refs/tags/v3.2.1", "refs/heads/develop", "refs/remotes/origin/main"],
    )
    def test_full_ref_namespace_is_skipped(self, tmp_path: Path, ref: str):
        """`refs/…` names the git ref namespace, not a path on disk — a release
        plan backticks it for the same reason it backticks a branch."""
        project, prawduct = _project_with_chunk(tmp_path, f"- tag `{ref}`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_extensioned_path_under_refs_still_captured(self, tmp_path: Path):
        """The carveout is suffix-gated, so it does not blind the verifier: a
        real file under `refs/` is still captured and still reported missing."""
        project, prawduct = _project_with_chunk(tmp_path, "- touches `refs/gen.py`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["refs/gen.py"]
        assert [m["ref"] for m in _bpr._verify_chunk_refs(project, refs)] == ["refs/gen.py"]

    def test_multi_dot_path_under_git_prefix_still_captured(self, tmp_path: Path):
        # The counter-case to the version branches above: a genuine path whose
        # stem carries dots still ends in an extension-shaped suffix, so it stays
        # captured rather than being waved through as a ref.
        project, prawduct = _project_with_chunk(
            tmp_path, "- edits `release/notes.v2.md`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["release/notes.v2.md"]


class TestGitAnswersTheBranchQuestion:
    """#537: the repo classifies its own branch names; the allowlist is history.

    `_GIT_REF_PREFIXES` was a guess about other teams' branch naming, extended
    once already (#333) and still missing `epic/`, `spike/`, `deps/` and
    `PROJ-123/` — every one of which is a real convention, and every one of
    which drew a BLOCKING `missing-ref:` for a branch named in plan prose. An
    allowlist of naming conventions cannot finish, because the conventions
    belong to the consuming team.

    So the primary question goes to git. The allowlist stays for the one thing
    git cannot answer — a branch that has since been deleted, which is every
    archived plan naming the branch it shipped on — and a NEGATIVE from git is
    deliberately not evidence, or the whole archive would redden.
    """

    def _repo_with_branch(self, tmp_path: Path, branch: str, body: str):
        project, prawduct = _project_with_chunk(tmp_path, body)
        _git(project, "init", "-q", "-b", "main")
        _git(project, "config", "user.email", "t@example.com")
        _git(project, "config", "user.name", "T")
        _git(project, "add", "-A")
        _git(project, "commit", "-qm", "seed")
        _git(project, "branch", branch)
        return project, prawduct

    @pytest.mark.parametrize(
        "branch",
        ["epic/observability", "spike/cache-shape", "deps/bump-ruff", "PROJ-123/adapter"],
    )
    def test_a_live_branch_outside_the_allowlist_is_a_ref(self, tmp_path: Path, branch: str):
        # None of these prefixes is in `_GIT_REF_PREFIXES`, and none should have
        # to be. Before #537 each drew a BLOCKING missing-ref against a plan
        # that was simply naming the branch it was built on.
        project, prawduct = self._repo_with_branch(
            tmp_path, branch, f"- **Deliverables:** landed on `{branch}`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_a_deleted_branch_still_falls_back_to_the_allowlist(self, tmp_path: Path):
        # The reason the allowlist is kept rather than narrowed. This repo has a
        # git checkout that answers fine — it simply has never heard of the
        # branch, which is the permanent state of every archived plan.
        project, prawduct = self._repo_with_branch(
            tmp_path, "epic/live", "- **Deliverables:** built on `feature/long-since-merged`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_a_negative_from_git_does_not_reclassify_an_unknown_prefix(self, tmp_path: Path):
        # The corollary, and the one that decides whether this change is safe to
        # ship: git saying "not a ref" must leave the verdict exactly where the
        # shape rule puts it. `epic/gone` has no allowlisted prefix and no
        # extension, so it stays a path and stays reported — the pre-#537
        # verdict, unchanged. Narrowing on a negative is what would redden the
        # archive.
        project, prawduct = self._repo_with_branch(
            tmp_path, "epic/live", "- **Deliverables:** `epic/gone`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [r["ref"] for r in refs["file_paths"]] == ["epic/gone"]
        assert [m["ref"] for m in _bpr._verify_chunk_refs(project, refs)] == ["epic/gone"]

    def test_a_real_file_shadowed_by_a_branch_name_is_still_checked(self, tmp_path: Path):
        # The risk the git arm introduces: a branch and a path can collide. The
        # extension guard is what keeps the collision from blinding the verifier
        # — a real path keeps its suffix, and `epic/thing.py` is checked even
        # while a branch literally named `epic/thing.py` exists.
        project, prawduct = self._repo_with_branch(
            tmp_path, "epic/live", "- **Deliverables:** `plugin/lib/absent.py`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [m["ref"] for m in _bpr._verify_chunk_refs(project, refs)] == [
            "plugin/lib/absent.py"
        ]

    def test_both_ref_spellings_answer_the_same(self, tmp_path: Path):
        # `refs/heads/epic/x` and `epic/x` are one object written two ways. A
        # classifier that knew only the short form would answer differently
        # about the same ref depending on how the plan wrote it.
        project, prawduct = self._repo_with_branch(tmp_path, "epic/x", "- x\n")
        names = _bpr._git_ref_names(project)
        assert names is not None
        assert {"epic/x", "refs/heads/epic/x"} <= names

    def test_a_non_checkout_falls_back_rather_than_reclassifying(self, tmp_path: Path):
        # `None` means COULD NOT ASK, and every caller must read it that way.
        # Reading it as "there are no refs" would make an unavailable git
        # silently turn every branch name in every plan into a missing file.
        not_a_repo = tmp_path / "bare"
        not_a_repo.mkdir()
        assert _bpr._git_ref_names(not_a_repo) is None
        assert not _bpr._names_a_live_git_ref("feature/x", not_a_repo)
        # …and the shape rule still carries the verdict it always did.
        assert not _bpr._looks_like_file_path("feature/x", not_a_repo)
        assert _bpr._looks_like_file_path("feature/x.py", not_a_repo)

    def test_the_predicate_still_works_with_no_repo_at_all(self):
        # `lib.risk` shares this predicate to classify tokens in a diff, where
        # there is no plan and no repo question to ask. Omitting `project_dir`
        # must be the pre-#537 behaviour exactly, or #537 breaks a second caller.
        assert not _bpr._looks_like_file_path("feature/backlog-relayout")
        assert _bpr._looks_like_file_path("plugin/lib/gates.py")
        assert not _bpr._looks_like_file_path("epic/observability") is False

    def test_git_is_asked_once_per_repo_not_once_per_token(self, tmp_path: Path, monkeypatch):
        # A gate reads every backticked token of every chunk of every plan. One
        # `git rev-parse` per token turns one gate into hundreds of process
        # spawns, which is why the whole ref namespace is fetched once.
        project, prawduct = self._repo_with_branch(
            tmp_path,
            "epic/live",
            "- **Deliverables:** `epic/live`, `epic/live`, `feature/a`, `plugin/lib/x.py`\n"
            "- **Tests:** `epic/live` and `refs/heads/epic/live`\n",
        )
        _bpr._GIT_REF_NAMES_CACHE.clear()
        calls = []
        real = _bpr.subprocess.run

        def counting(cmd, *a, **kw):
            if isinstance(cmd, list) and "for-each-ref" in cmd:
                calls.append(cmd)
            return real(cmd, *a, **kw)

        monkeypatch.setattr(_bpr.subprocess, "run", counting)
        _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert len(calls) == 1, f"{len(calls)} for-each-ref calls for one chunk"


class TestVerifyChunkRefsNonPathTokens:
    """BLD-4K7P: backticked tokens that aren't literal on-disk paths must not
    produce false `missing-ref` positives — angle-bracket write-target templates
    (`<target-repo>/<slug>.md`) and URLs (`https://…`) are skipped at parse (same
    form-family as the glob carveout), and an intentionally-gitignored managed
    path (`.prawduct/.test-evidence.json`) is captured but skipped at verification because
    it's a generated/managed file, legitimately absent from a fresh checkout."""

    def test_angle_bracket_template_is_skipped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- writes `<target-repo>/<kebab-slug>.md` per report\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_url_is_skipped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- see `https://example.com/spec/x.md`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    @pytest.mark.parametrize("token", ["${CLAUDE_SKILL_DIR}/../..", "$HOME/notes/x.md"])
    def test_a_variable_rooted_token_is_skipped(self, tmp_path: Path, token: str):
        # A plan describing where plugin paths resolve backticks the variable
        # form; that is prose about a root, not a deliverable in this repo.
        project, prawduct = _project_with_chunk(
            tmp_path, f"- one line stating paths resolve against `{token}`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_a_literal_path_beside_a_variable_one_is_still_checked(self, tmp_path: Path):
        # Control: the carveout is per token, not per line.
        project, prawduct = _project_with_chunk(
            tmp_path, "- `lib/does_not_exist.py` resolves against `${CLAUDE_SKILL_DIR}/../..`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/does_not_exist.py"]

    def test_gitignored_managed_path_not_flagged_missing(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- the run is recorded in `.prawduct/.test-evidence.json`\n"
        )
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        (project / ".gitignore").write_text(".prawduct/.test-evidence.json\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        # It IS a path-shaped token (captured), but verification skips it.
        assert [e["ref"] for e in refs["file_paths"]] == [".prawduct/.test-evidence.json"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_non_ignored_missing_path_still_flagged(self, tmp_path: Path):
        # Contrast: a genuinely-missing, NON-ignored path is still a missing-ref —
        # the gitignore skip must not suppress real drift.
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/does_not_exist.py`\n"
        )
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        (project / ".gitignore").write_text(".prawduct/.test-evidence.json\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/does_not_exist.py"]


# =============================================================================
# BLD-4V7Q — a `path:line` citation is existence-checked as the file alone
# =============================================================================


class TestVerifyChunkRefsLineSuffix:
    """A backticked code-location citation carries a `:line` or `:line-range`
    suffix (`lib/critic_mode.py:452`, `lib/foo.py:5-8`). The suffix names a
    location inside the file, so the existence check must run against the path
    half — checking the literal `path:line` string reports a present file as a
    missing ref. Sibling of the `path::symbol` carveout above."""

    def test_line_suffix_stripped_before_existence_check(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- the guard at `lib/critic_mode.py:452`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "critic_mode.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/critic_mode.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_line_range_suffix_stripped(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(tmp_path, "- see `lib/foo.py:5-8`\n")
        (project / "lib").mkdir()
        (project / "lib" / "foo.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/foo.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_missing_path_with_line_suffix_reports_path_only(self, tmp_path: Path):
        # The fix must not suppress real drift: a citation of a file that does
        # not exist is still a missing-ref, named by its path.
        project, prawduct = _project_with_chunk(tmp_path, "- see `lib/gone.py:12`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/gone.py"]

    def test_symbol_suffix_ending_in_digits_not_read_as_line(self, tmp_path: Path):
        # `::` splits first, so a digit-tailed symbol is discarded with the
        # symbol half rather than mistaken for a line number.
        project, prawduct = _project_with_chunk(
            tmp_path, "- see `lib/rules.py::rule42`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "rules.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/rules.py"]

    def test_path_and_line_citation_dedup_on_same_line(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- `lib/gone.py` at `lib/gone.py:10`\n"
        )
        (project / "lib").mkdir()
        (project / "lib" / "gone.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/gone.py"]

    def test_line_and_column_suffix_stripped(self, tmp_path: Path):
        # Editor-style `path:line:col` — both numeric groups belong to the
        # citation, so the whole suffix comes off (not just the column).
        project, prawduct = _project_with_chunk(tmp_path, "- see `lib/foo.py:12:34`\n")
        (project / "lib").mkdir()
        (project / "lib" / "foo.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/foo.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_a_suffix_that_names_nothing_is_not_stripped(self, tmp_path: Path):
        # Only a line or a name is a location citation. This used to be pinned
        # with `lib/odd.py:x`, which a reader writes to mean "x in lib/odd.py";
        # reading it literally raised a blocking missing-ref on a present file
        # (#1326). A suffix that is neither still keeps its shape.
        project, prawduct = _project_with_chunk(tmp_path, "- see `lib/odd.py:x/y`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/odd.py:x/y"]


class TestVerifyChunkRefsNameSuffix:
    """#1326: a code location cited by NAME (`pkg/mod.py:helper`) is the same
    citation as one by line, so the file half is what gets existence-checked.
    Checked literally, a present file raised a blocking missing-ref whose only
    way out was rewording the plan."""

    @pytest.mark.parametrize(
        "citation",
        ["pkg/mod.py:helper", "pkg/mod.py:Klass.method", "pkg/mod.py:helper()",
         "pkg/mod.py:build-and-test", "pkg/mod.py:12:helper"],
        ids=["function", "qualname", "call-parens", "hyphenated", "line-then-name"],
    )
    def test_name_suffix_stripped_before_existence_check(self, tmp_path: Path, citation):
        project, prawduct = _project_with_chunk(
            tmp_path, f"- Leave the teardown in `{citation}` declared, since it decides nothing.\n"
        )
        (project / "pkg").mkdir()
        (project / "pkg" / "mod.py").write_text("def helper(): pass\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert [e["ref"] for e in refs["file_paths"]] == ["pkg/mod.py"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_missing_file_with_name_suffix_reports_the_file(self, tmp_path: Path):
        # Real drift still fires, and the finding names the file, not the citation.
        project, prawduct = _project_with_chunk(tmp_path, "- see `lib/gone.py:helper`\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/gone.py"]

    @pytest.mark.parametrize(
        "token",
        [
            "org/image:latest", "origin/main:plugin", "v3.2.4:plugin", "lib/odd.py:x/y", "lib/odd.py:",
            # a `rev:path` on a ref whose name has a dot reads like `file.ext:name`
            "release/1.x:CHANGELOG.md", "origin/feat.v2:README", "refs/tags/v1.rc:x", "feature/foo.bar:baz",
        ],
    )
    def test_a_colon_after_no_filename_keeps_its_shape(self, token):
        # Only a citation of a file reduces: an image tag or a `rev:path` is
        # judged whole, by the classifiers that know what those are.
        assert _bpr._ref_path_part(token) == token

    def test_a_live_ref_with_a_dotted_name_keeps_its_shape(self, tmp_path: Path):
        # A ref prefix list cannot name every branch; git can. Control: without
        # the ref, the same token reads as a filename citation.
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                        "--allow-empty", "-m", "c"], cwd=repo, check=True)
        assert _bpr._ref_path_part("team/x.y:notes", repo) == "team/x.y"
        subprocess.run(["git", "branch", "team/x.y"], cwd=repo, check=True)
        _bpr._GIT_REF_NAMES_CACHE.pop(str(repo), None)
        assert _bpr._ref_path_part("team/x.y:notes", repo) == "team/x.y:notes"

    def test_an_existing_file_answers_for_itself(self, tmp_path: Path):
        # A file with no extension is a file when the repo holds it; the shape
        # rule alone could not tell `docker/Dockerfile:builder` from `org/image:tag`.
        project, prawduct = _project_with_chunk(tmp_path, "- the stage in `docker/Dockerfile:builder`\n")
        (project / "docker").mkdir()
        (project / "docker" / "Dockerfile").write_text("FROM scratch AS builder\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["docker/Dockerfile"]
        assert _bpr._verify_chunk_refs(project, refs) == []

    @pytest.mark.parametrize("qualifier", ["removed `lib/foo.py:legacy_parse`", "`lib/foo.py::legacy` is deleted"])
    def test_a_removed_location_exempts_no_citation_of_its_file(self, tmp_path: Path, qualifier):
        # Removing one function says nothing about whether the file should
        # exist, and a removal exemption never expires. So both citations of the
        # missing file fire: the removal's own and the later one. Control: a
        # removal of the bare file exempts every citation of it.
        project, prawduct = _project_with_chunk(tmp_path, f"- {qualifier}\n- update `lib/foo.py`\n")
        missing = _bpr._verify_chunk_refs(project, _bpr._parse_build_plan_chunk_refs(prawduct, "01"))
        assert [m["ref"] for m in missing] == ["lib/foo.py", "lib/foo.py"]
        project, prawduct = _project_with_chunk(
            tmp_path / "control", "- removed `lib/foo.py`\n- update `lib/foo.py`\n"
        )
        assert _bpr._verify_chunk_refs(project, _bpr._parse_build_plan_chunk_refs(prawduct, "01")) == []


# =============================================================================
# BLD-6T4R — the `new ` forward-ref exemption is chunk-scoped, not line-local
# =============================================================================


class TestVerifyChunkRefsForwardRefScope:
    """A path declared `new` on a Deliverables line is a file the chunk creates.
    Naming it again in a later Done-when step doesn't make it exist yet, so the
    exemption must cover the whole chunk section — not only the occurrence that
    carried the qualifier."""

    def test_new_path_rereferenced_later_in_chunk_is_exempt(self, tmp_path: Path):
        # The filed shape: declared `new` on Deliverables, re-referenced bare in
        # a Done-when step.
        project, prawduct = _project_with_chunk(
            tmp_path,
            "- Deliverables: new `docs/api-notes.md`\n"
            "- Done when: `docs/api-notes.md` documents the contract\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["error"] is None
        assert refs["file_paths"] == []
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_new_declaration_after_the_reference_still_exempts(self, tmp_path: Path):
        # Order-independent: the whole section is scanned for `new` before any
        # token is judged, so a declaration below the citation still exempts it.
        project, prawduct = _project_with_chunk(
            tmp_path,
            "- Done when: `docs/api-notes.md` documents the contract\n"
            "- Deliverables: new `docs/api-notes.md`\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_new_declaration_exempts_a_later_line_citation(self, tmp_path: Path):
        # The two fixes compose: the `new` set is normalized like the tokens, so
        # a `new `path`` declaration also covers a later `path:line` citation.
        project, prawduct = _project_with_chunk(
            tmp_path,
            "- Deliverables: new `lib/created.py`\n"
            "- Done when: the guard at `lib/created.py:42` returns early\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert refs["file_paths"] == []

    def test_exemption_does_not_leak_to_a_sibling_chunk(self, tmp_path: Path):
        # Scoped to the chunk, not the file: chunk 02's reference to a path that
        # chunk 01 declares `new` is still existence-checked.
        project = tmp_path / "proj"
        prawduct = project / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        _work_tree(project)
        (prawduct / "project-state.yaml").write_text("")
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "---\nartifact: build-plan\n---\n\n"
            "## Build Chunks\n\n"
            "### Chunk 01: creates it\n\n"
            "- Deliverables: new `lib/created.py`\n\n"
            "### Chunk 02: uses it\n\n"
            "- Done when: `lib/created.py` is wired in\n\n"
            "## Next Section\n"
        )
        assert _bpr._parse_build_plan_chunk_refs(prawduct, "01")["file_paths"] == []
        refs2 = _bpr._parse_build_plan_chunk_refs(prawduct, "02")
        assert [e["ref"] for e in refs2["file_paths"]] == ["lib/created.py"]

    def test_undeclared_path_in_same_chunk_still_flagged(self, tmp_path: Path):
        # The exemption is per-path, not per-chunk: one `new` declaration must
        # not silence every other missing ref in the section.
        project, prawduct = _project_with_chunk(
            tmp_path,
            "- Deliverables: new `docs/api-notes.md`\n"
            "- Done when: `lib/does_not_exist.py` is updated\n",
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert [e["ref"] for e in refs["file_paths"]] == ["lib/does_not_exist.py"]
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/does_not_exist.py"]


# =============================================================================
# BLD-ZQ2V — plugin-relative shorthand resolves; ambiguity is reported, not excused
# =============================================================================


def _declare_ref_root(project: Path, name: str = "plugin") -> Path:
    """Declare an additional build-plan ref root, the way a repo opts in."""
    state = project / ".prawduct" / "project-state.yaml"
    state.write_text(state.read_text() + f"\n{_bpr.REF_ROOT_KEY}: {name}\n")
    root = project / name
    root.mkdir(parents=True, exist_ok=True)
    return root


class TestVerifyChunkRefsDeclaredRefRoot:
    """A repo may DECLARE a second root its plan refs are written relative to.
    Declared, never inferred — see `test_undeclared_repo_does_NOT_resolve`."""

    def test_plugin_relative_ref_resolves(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gates.py`\n"
        )
        plugin = _declare_ref_root(project)
        (plugin / "lib").mkdir()
        (plugin / "lib" / "gates.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_plugin_relative_directory_ref_resolves(self, tmp_path: Path):
        # A trailing-slash directory ref has no file extension; it must still
        # resolve under the plugin subtree rather than being second-guessed.
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/backlog/`\n"
        )
        plugin = _declare_ref_root(project)
        (plugin / "lib" / "backlog").mkdir(parents=True)
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_undeclared_repo_does_NOT_resolve(self, tmp_path: Path):
        """The load-bearing guard for every consuming product.

        A repo with a `plugin/` tree it never declared — a product that ships a
        Claude Code plugin, a VS Code extension, a vendored bundle — must not
        get refs resolved against it. Inferring the affordance from layout
        silently excuses a genuinely missing deliverable, i.e. weakens the gate
        everywhere its shape happens to match. Absence of the key is the
        fail-closed default.
        """
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gates.py`\n"
        )
        plugin = project / "plugin"  # present, and even plugin-shaped...
        (plugin / ".claude-plugin").mkdir(parents=True)
        (plugin / ".claude-plugin" / "plugin.json").write_text('{"name": "x"}\n')
        (plugin / "lib").mkdir()
        (plugin / "lib" / "gates.py").write_text("x = 1\n")
        # ...but never declared, so it is not a ref root.
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/gates.py"]

    def test_declared_root_escaping_the_repo_is_ignored(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gates.py`\n"
        )
        outside = tmp_path / "outside"
        (outside / "lib").mkdir(parents=True)
        (outside / "lib" / "gates.py").write_text("x = 1\n")
        state = project / ".prawduct" / "project-state.yaml"
        state.write_text(
            state.read_text() + f"\n{_bpr.REF_ROOT_KEY}: ../outside\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/gates.py"]

    def test_declared_root_that_does_not_exist_is_ignored(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gates.py`\n"
        )
        state = project / ".prawduct" / "project-state.yaml"
        state.write_text(state.read_text() + f"\n{_bpr.REF_ROOT_KEY}: nope\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/gates.py"]

    def test_root_wins_over_plugin(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/gates.py`\n"
        )
        _declare_ref_root(project)
        (project / "lib").mkdir()
        (project / "lib" / "gates.py").write_text("x = 1\n")
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        assert _bpr._verify_chunk_refs(project, refs) == []

    def test_absent_from_both_still_reports(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `lib/nope.py`\n"
        )
        _declare_ref_root(project)
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/nope.py"]


class TestIssueRefsAreNotFilePaths:
    """`#` names a location in a tracker or document, never a source file."""

    def test_issue_reference_excluded(self):
        assert not _bpr._looks_like_file_path("owner/repo#12")

    def test_document_anchor_excluded(self):
        assert not _bpr._looks_like_file_path("docs/api#usage")

    def test_ordinary_path_still_included(self):
        assert _bpr._looks_like_file_path("lib/gates.py")


class TestPathShapedAmbiguityIsReported:
    """A gate that guesses "probably prose" fails open on the exact input it
    exists to judge. A bare `owner/repo` slug is path-shaped and stays checked
    unless git names it as one of the checkout's remotes
    (`TestOutOfRepoTokensAreNotFilePaths`); otherwise the author disambiguates
    in the plan (`<owner>/<repo>`, or unbackticked).

    These pin the ABSENCE of a fail-open heuristic — if a later change teaches
    the verifier to skip extension-less refs whose first segment is missing,
    these fail, which is the point.
    """

    def test_repo_slug_is_still_path_shaped(self):
        assert _bpr._looks_like_file_path("brookstalley/prawduct")

    def test_unresolvable_slug_is_reported_not_excused(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- see `brookstalley/prawduct`\n"
        )
        _declare_ref_root(project)
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["brookstalley/prawduct"]

    def test_extensionless_ref_under_absent_dir_is_reported(self, tmp_path: Path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- touches `docs/design`\n"
        )
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["docs/design"]

    def test_placeholder_form_is_the_disambiguator(self):
        # The escape hatch the docstring points authors at, already supported.
        assert not _bpr._looks_like_file_path("<owner>/<repo>")


class TestOutOfRepoTokensAreNotFilePaths:
    """A token anchored outside the repo, or naming the repo itself, is not a
    deliverable. Each shape drew a BLOCKING `chunk-ref-missing` against a
    correct plan in a sibling repo."""

    @pytest.mark.parametrize(
        "token",
        [
            "/usr/local/bin/lane-status",
            "/etc/systemd/system/app.service",
            "~/testruns",
            "~/.config/app/settings.toml",
            "~deploy/releases",
            # The slash-command carveout this generalises.
            "/prawduct:pr",
            "/prawduct:backlog",
        ],
    )
    def test_anchored_tokens_are_excluded_with_or_without_a_repo(self, token, tmp_path):
        assert not _bpr._looks_like_file_path(token)
        assert not _bpr._looks_like_file_path(token, tmp_path)

    @staticmethod
    def _repo_with_remotes(tmp_path: Path, **remotes: str) -> Path:
        repo = tmp_path / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        for name, url in remotes.items():
            subprocess.run(["git", "remote", "add", name, url], cwd=repo, check=True)
        _bpr._GIT_REMOTE_SLUGS_CACHE.pop(str(repo), None)
        return repo

    @pytest.mark.parametrize(
        "url",
        [
            "git@github.com:brookstalley/arrt.git",
            "https://github.com/brookstalley/arrt.git",
            "https://github.com/brookstalley/arrt",
        ],
    )
    def test_a_configured_remote_slug_is_excluded(self, tmp_path, url):
        repo = self._repo_with_remotes(tmp_path, origin=url)
        assert not _bpr._looks_like_file_path("brookstalley/arrt", repo)
        # GitHub slugs are case-insensitive; a plan may not match the URL's case.
        assert not _bpr._looks_like_file_path("BrooksTalley/ARRT", repo)

    def test_every_remote_counts_not_only_origin(self, tmp_path):
        repo = self._repo_with_remotes(
            tmp_path,
            origin="git@github.com:me/fork.git",
            upstream="https://github.com/them/project.git",
        )
        assert not _bpr._looks_like_file_path("them/project", repo)
        assert not _bpr._looks_like_file_path("me/fork", repo)

    def test_a_two_segment_path_is_still_checked(self, tmp_path):
        # Excused by git's answer, not by shape: `docs/api` is the same shape.
        repo = self._repo_with_remotes(tmp_path, origin="git@github.com:brookstalley/arrt.git")
        assert _bpr._looks_like_file_path("docs/api", repo)
        assert _bpr._looks_like_file_path("brookstalley/prawduct", repo)
        # A deeper path under the slug is a path, not the slug.
        assert _bpr._looks_like_file_path("brookstalley/arrt/README.md", repo)

    def test_no_remote_and_no_repo_keep_the_slug_checked(self, tmp_path):
        repo = self._repo_with_remotes(tmp_path)
        assert _bpr._looks_like_file_path("brookstalley/arrt", repo)
        not_a_repo = tmp_path / "bare"
        not_a_repo.mkdir()
        assert _bpr._looks_like_file_path("brookstalley/arrt", not_a_repo)

    def test_the_remote_slug_is_not_reported_end_to_end(self, tmp_path):
        project, prawduct = _project_with_chunk(
            tmp_path, "- deploys from `brookstalley/arrt` to `/opt/arrt/bin` via `~/deploy.sh`; touches `lib/nope.py`\n"
        )
        subprocess.run(["git", "init", "-q"], cwd=project, check=True)
        subprocess.run(
            ["git", "remote", "add", "origin", "git@github.com:brookstalley/arrt.git"],
            cwd=project, check=True,
        )
        _bpr._GIT_REMOTE_SLUGS_CACHE.pop(str(project), None)
        refs = _bpr._parse_build_plan_chunk_refs(prawduct, "01")
        missing = _bpr._verify_chunk_refs(project, refs)
        assert [m["ref"] for m in missing] == ["lib/nope.py"]


def test_the_heading_label_reaches_the_completed_chunk_join():
    r"""`--chunk "Chunk 01"` must normalize for BOTH uses of the id.

    The label strip first landed only in the section walk, leaving
    `_normalize_chunk_id(chunk_id) in completed` comparing a label against bare
    ids. It could never be true, so a completed chunk's `new \`path\`` forward-ref
    exemption never expired and the check reported zero refs while claiming to run.
    """
    from lib.buildplan_refs import _normalize_chunk_id
    assert _normalize_chunk_id("Chunk 01") == _normalize_chunk_id("01") == "1"
    assert _normalize_chunk_id("chunk 1.2") == _normalize_chunk_id("1.2") == "1.2"
