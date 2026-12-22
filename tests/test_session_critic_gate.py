"""The Stop-hook Critic gate answers by composition (kernel-v3 chunk 04, Q2).

``gates.session_review_verdict`` replaces the mtime-vs-``.session-start``
freshness check and the verify-resolutions scope-subset check: the gate's
question is whether composed review coverage spans the session's base tree
(``.session-base-tree``, HEAD's tree recorded at session start) → the
current working tree (D3 capture), with zero unresolved blocking findings.
Both consumers — ``cmd_stop``'s blocking gate and the session-start advisory
(``briefing._check_previous_session_gates``) — delegate here, preserving the
STH-4F7C single-source property across the cutover.

Still-blocks regressions for the deleted mechanisms (learnings rule):

* mtime freshness → a fact at the wrong TREE never satisfies, however fresh;
  post-review edits leave a gap (the v2 file-level scope check's soundness
  hole — an in-scope edit after the review passed — cannot recur).
* verify-resolutions scope subsets → out-of-scope-shaped states are simply
  uncovered trees; no mode-specific carveout exists to widen.

Also pins the deliberate degradations: marker missing → HEAD-tree base (v2
jurisdiction, never a wedge); committed-unreviewed mid-session → satisfiable
via the merge-base fallback (composed coverage of merge-base → working tree,
the PR gate's own bar); schema-ahead facts → loud block with the reload
remedy, never a pass.
"""

from __future__ import annotations

import importlib.machinery
import importlib.util
import itertools
import json
import subprocess
import sys
from pathlib import Path

import pytest

from conftest import SHAPED_REFLECTION, TEST_NOW_EPOCH, scrubbed_env
from _hook_inproc import run_hook

ROOT = Path(__file__).resolve().parent.parent / "plugin"

sys.path.insert(0, str(ROOT))
from lib import briefing, evidence, gates  # noqa: E402

# The Stop hook itself, for the one class that pins its RENDERING rather than
# the shared verdict (extensionless shebang script; the module name is not
# "__main__", so CLI dispatch stays inert on import).
_hook_loader = importlib.machinery.SourceFileLoader(
    "prawduct_hook_session_gate", str(ROOT / "bin" / "prawduct-hook")
)
_hook = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("prawduct_hook_session_gate", _hook_loader)
)
_hook_loader.exec_module(_hook)

_ids = itertools.count(1)


# ---------------------------------------------------------------------------
# Helpers (real git — capture/diff must behave as in production)
# ---------------------------------------------------------------------------


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=15,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _commit(repo: Path, rel: str, content: str, msg: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)


def _tree(repo: Path, rev: str = "HEAD") -> str:
    return _git(repo, "rev-parse", f"{rev}^{{tree}}")


def _session_repo(tmp_path: Path) -> Path:
    """One-commit repo with .prawduct/ and the session base-tree marker set
    to HEAD's tree — the state cmd_clear leaves behind at session start."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    # Session-state files are gitignored in every onboarded repo (the
    # GITIGNORE_ENTRIES contract) — without this, the D3 capture would sweep
    # the markers themselves into the tree and every verdict would churn.
    (repo / ".gitignore").write_text(".prawduct/.session-*\n")
    _commit(repo, "code.py", "x = 1\n", "c1")
    (repo / ".prawduct").mkdir()
    _write_marker(repo)
    return repo


def _write_marker(repo: Path, tree: "str | None" = None) -> None:
    (repo / ".prawduct" / ".session-base-tree").write_text(tree or _tree(repo))


def _captured_tree(repo: Path) -> str:
    capture = evidence.capture_tree(repo)
    assert capture["status"] == "ok", capture
    return capture["tree"]


def _fact(
    repo: Path,
    base_tree: str,
    head_tree: str,
    files: list[str],
    *,
    findings: "list[dict] | None" = None,
    head_commit: "str | None" = None,
) -> str:
    fact_id = f"rev-test-{next(_ids):04d}"
    body = {
        "base_tree": base_tree,
        "head_tree": head_tree,
        "files_changed": list(files),
        "files_reviewed": list(files),
        "findings": findings or [],
    }
    # Only the branch's lineage can place a review whose interval a base merge
    # sits inside, and a review is placed by the commit it was taken at.
    if head_commit is not None:
        body["head_commit"] = head_commit
    result = evidence.append_fact(repo, "review", fact_id, body)
    assert result["status"] == "appended", result
    return fact_id


# ---------------------------------------------------------------------------
# Truth table
# ---------------------------------------------------------------------------


class TestSessionVerdictTruthTable:
    def test_fact_spanning_base_to_working_tree_covers(self, tmp_path):
        # The canonical chunk flow: edit → review (fact base=HEAD tree,
        # head=captured dirty tree) → gate at session end, pre-commit.
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict
        assert verdict["base_source"] == "marker"

    def test_clean_unchanged_tree_is_trivially_covered(self, tmp_path):
        repo = _session_repo(tmp_path)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered"
        assert verdict["path"] == []

    def test_unreviewed_judgeable_edit_is_uncovered(self, tmp_path):
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert verdict["base"] and verdict["target"]

    def test_post_review_edit_reopens_the_gap(self, tmp_path):
        # The v2 soundness hole closed: an edit AFTER the review — even to a
        # file the review saw — moves the tree, and the old fact no longer
        # reaches the current state. Remedy: verify-resolutions (new fact).
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        reviewed = _captured_tree(repo)
        _fact(repo, _tree(repo), reviewed, ["code.py"])
        (repo / "code.py").write_text("x = 3\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"

    def test_verify_resolutions_shaped_fact_closes_the_gap(self, tmp_path):
        # …and the v-r fact (base = prior fact's head tree, head = current
        # capture) composes: review → fix → verify chains to covered.
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        reviewed = _captured_tree(repo)
        _fact(repo, _tree(repo), reviewed, ["code.py"])
        (repo / "code.py").write_text("x = 3\n")
        _fact(repo, reviewed, _captured_tree(repo), ["code.py"])
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict

    def test_non_judgeable_edit_composes_as_free_edge(self, tmp_path):
        # cmd_stop skips the gate for doc-only sessions, but the verdict
        # itself must also hold: a plain-.md delta needs no fact.
        repo = _session_repo(tmp_path)
        (repo / "notes.md").write_text("notes\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered"
        assert any(step["kind"] == "free" for step in verdict["path"])

    def test_protected_md_edit_still_uncovered(self, tmp_path):
        # CRT-5D8Q pin at the session boundary: skills/ prose is judgeable.
        repo = _session_repo(tmp_path)
        (repo / "skills" / "demo").mkdir(parents=True)
        (repo / "skills" / "demo" / "SKILL.md").write_text("prose\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"


class TestBlockingAndResolutions:
    def test_blocking_finding_on_path_blocks_and_lists(self, tmp_path):
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        rid = _fact(
            repo,
            _tree(repo),
            _captured_tree(repo),
            ["code.py"],
            findings=[{"fid": "R-1", "severity": "BLOCKING", "title": "boom"}],
        )
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "blocked"
        assert verdict["unresolved"][0]["review_id"] == rid
        assert verdict["unresolved"][0]["fid"] == "R-1"

    def test_resolution_fact_flips_blocked_to_covered(self, tmp_path):
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        rid = _fact(
            repo,
            _tree(repo),
            _captured_tree(repo),
            ["code.py"],
            findings=[{"fid": "R-1", "severity": "BLOCKING", "title": "boom"}],
        )
        result = evidence.append_fact(
            repo,
            "resolution",
            "res-1",
            {"finding": {"review_id": rid, "fid": "R-1"}, "disposition": "fixed"},
        )
        assert result["status"] == "appended"
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict


# ---------------------------------------------------------------------------
# Degradations and fallbacks
# ---------------------------------------------------------------------------


class TestBaseFallbacks:
    def test_missing_marker_degrades_to_head_tree_base(self, tmp_path):
        # Pre-upgrade session / mid-session worktree entry: jurisdiction
        # shrinks to uncommitted work instead of wedging.
        repo = _session_repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").unlink()
        (repo / "code.py").write_text("x = 2\n")
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered"
        assert verdict["base_source"] == "head-fallback"

    def test_missing_marker_still_blocks_unreviewed_uncommitted_work(self, tmp_path):
        repo = _session_repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").unlink()
        (repo / "code.py").write_text("x = 2\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"

    def test_merge_base_fallback_unwedges_committed_unreviewed_history(self, tmp_path):
        # Session base S is a mid-branch tree; a commit lands without review
        # (no dispatchable review can ever anchor at S again), then a
        # cumulative-shaped fact spans merge-base → HEAD. Q2 from S cannot
        # compose — the fallback accepts the strictly-stronger merge-base
        # coverage instead of leaving the session permanently blocked.
        repo = _session_repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "feature")
        _commit(repo, "feature.py", "y = 1\n", "f1")
        _write_marker(repo)  # session starts here: S = feature tip tree
        _commit(repo, "more.py", "z = 1\n", "f2 (unreviewed commit)")
        _fact(repo, _tree(repo, "main"), _tree(repo), ["feature.py", "more.py"])
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict
        assert verdict["base_source"] == "merge-base-fallback"

    def test_merge_base_fallback_is_not_a_soft_pass(self, tmp_path):
        # Without evidence spanning merge-base → working tree, the fallback
        # changes nothing: still uncovered.
        repo = _session_repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "feature")
        _commit(repo, "feature.py", "y = 1\n", "f1")
        _write_marker(repo)
        _commit(repo, "more.py", "z = 1\n", "f2 (unreviewed commit)")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"


def _write_test_evidence(repo: Path, *, tree: "str | None" = ...) -> None:
    """A saved suite run in the shape ``gates.suite_vouches_for_tree``
    accepts — recorded ``evidence_tree`` == the current working tree. Timing is
    deliberately not what the transfer's third condition reads, so pass an
    explicit ``tree`` to model a run that predates the base advance."""
    prawduct = repo / ".prawduct"
    prawduct.mkdir(parents=True, exist_ok=True)
    (prawduct / ".test-evidence.json").write_text(
        json.dumps(
            {
                "timestamp": "2026-08-13T12:00:00Z",
                "passed": 12,
                "failed": 0,
                "skipped": 0,
                "duration_seconds": 3,
                "command": "pytest",
                "verifier": "test-reference-verify (floor: symbol-grep)",
                "tests_executed": ["tests/test_x.py"],
                "changes_referenced": ["feature.py"],
                "coverage_level": "referenced",
                "evidence_tree": (
                    _captured_tree(repo) if tree is ... else tree
                ),
            }
        )
    )


def _advanced_base_session(tmp_path: Path) -> tuple[Path, str, str]:
    """The shape #654 is about: a branch reviewed at its tip, the session opens
    THERE, and the base is then synced into it during the session.

    The session base marker is the pre-sync branch tip, so the gate's own span
    (marker → working tree) is the advance itself and cannot compose; the
    merge-base span is the branch diff, which the review already covered before
    the base moved. That is exactly the span `/prawduct:pr` passes by transfer.
    """
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text(".prawduct/.session-*\n")
    _commit(repo, "code.py", "x = 1\n", "c1")
    (repo / ".prawduct").mkdir()
    _git(repo, "checkout", "-q", "-b", "feature")
    _commit(repo, "feature.py", "y = 2\n", "f1")
    prior_base, prior_head = _tree(repo, "main"), _tree(repo)
    _fact(repo, prior_base, prior_head, ["feature.py"])
    _write_marker(repo)  # the session opens at the reviewed branch tip
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "upstream.py", "u = 1\n", "u1")
    _git(repo, "checkout", "-q", "feature")
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
    return repo, prior_base, prior_head


class TestBaseAdvanceTransferAtTheSessionGate:
    """This gate asks the PR gate's composition question, so a span the PR gate
    passes by transfer has to pass here too.

    Before #654 it did not: `/prawduct:pr` Step 1 prescribes syncing the base,
    the synced span passed the PR gate by transfer, and the same tree was then
    blocked at session end — sending the builder to run exactly the cumulative
    round the transfer exists to remove. The conditions are unchanged; only this
    gate's merge-base fallback gained the attempt.
    """

    def test_a_base_advanced_session_passing_the_pr_gate_passes_here_too(
        self, tmp_path, capsys
    ):
        repo, prior_base, prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        # Both gates, one fixture — the claim is about their agreement, and
        # asserting only this gate would let them drift apart again.
        assert gates.check_cumulative_critic(repo) == 0, capsys.readouterr().err
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict
        assert verdict["base_source"] == "merge-base-fallback"
        assert verdict["transferred"]["prior_base"] == prior_base
        assert verdict["transferred"]["prior_head"] == prior_head
        assert verdict["transferred"]["files"] == ["feature.py"]

    def test_the_grant_emits_the_same_yield_signal(self, tmp_path):
        # `record_grants=True` is the AUTHORITY path — what the Stop hook passes
        # at session end. See the sibling below for why it is not the default.
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        assert gates.session_review_verdict(repo, record_grants=True)["status"] == "covered"
        records = [
            f
            for f in evidence.read_facts(repo)["facts"]
            if f.get("kind") == "guard-refusal"
        ]
        assert len(records) == 1
        assert records[0]["body"]["guard"] == "base-advance-transfer"
        assert records[0]["body"]["gate"] == "session-review-verdict"

    def test_the_advice_path_records_nothing(self, tmp_path):
        """The same verdict is read twice: by the Stop gate (authority, session
        END) and by the session-START briefing (advice), which wraps the call in
        a broad `except`. Recording from the advice path would be a store write
        on a session-start read whose fail-soft attribution is swallowed, filed
        under a gate that did not run. Authority records its own yield; advice
        observes and writes nothing."""
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        before = evidence.store_path(repo).read_bytes()
        assert gates.session_review_verdict(repo)["status"] == "covered"
        assert evidence.store_path(repo).read_bytes() == before

    def test_a_repeated_gate_call_leaves_the_store_byte_identical(self, tmp_path):
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        assert gates.session_review_verdict(repo, record_grants=True)["status"] == "covered"
        store = evidence.store_path(repo)
        after_first = store.read_bytes()
        # The repeats must ALSO take the recording path, or this proves nothing:
        # the advice path writes nothing by construction, so a loop without
        # `record_grants=True` would pass whether or not the dedupe key works.
        for _ in range(3):
            assert gates.session_review_verdict(repo, record_grants=True)["status"] == "covered"
        assert store.read_bytes() == after_first

    def test_a_base_merge_inside_the_fix_round_transfers_here_too(self, tmp_path):
        """#1304 at this gate: a boundary review after one sync, a second sync
        and a fix, one verify pass over both. The session opened after the
        second sync, so its own span starts where no review does and this gate
        falls back to the merge-base span, where only the branch's own commits
        find the verify pass (its interval carries a base file and leaves out a
        branch file the fix did not touch)."""
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".prawduct/.session-*\n")
        _commit(repo, "code.py", "x = 1\n", "c1")
        (repo / ".prawduct").mkdir()
        _git(repo, "checkout", "-q", "-b", "feature")
        _commit(repo, "feature.py", "y = 2\n", "f1")
        _commit(repo, "other.py", "o = 1\n", "f2")
        first_base = _tree(repo, "main")

        def sync(rel: str) -> None:
            _git(repo, "checkout", "-q", "main")
            _commit(repo, rel, "b = 1\n", rel)
            _git(repo, "checkout", "-q", "feature")
            _git(repo, "merge", "-q", "--no-ff", "-m", f"sync {rel}", "main")

        def review(base: str) -> None:
            head = _tree(repo)
            _fact(repo, base, head, evidence.tree_diff(repo, base, head),
                  head_commit=_git(repo, "rev-parse", "HEAD"))

        sync("b2.py")
        boundary = _tree(repo)
        review(first_base)
        sync("b3.py")
        _write_marker(repo)  # the session opens after the second sync
        _commit(repo, "feature.py", "y = 2\nz = 3\n", "fix")
        review(boundary)
        _write_test_evidence(repo)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict
        assert verdict["base_source"] == "merge-base-fallback"
        assert verdict["transferred"]["surplus_files"] == ["b2.py", "b3.py"]

    def test_an_unreviewed_judgeable_change_on_an_advanced_base_still_blocks(
        self, tmp_path
    ):
        # The regression the transfer must not weaken: the branch diff is no
        # longer the reviewed one, so nothing transfers.
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _commit(repo, "extra.py", "w = 4\n", "new work, unreviewed")
        _write_test_evidence(repo)
        assert gates.session_review_verdict(repo)["status"] == "uncovered"

    def test_uncommitted_judgeable_work_denies_the_transfer(self, tmp_path):
        # This gate's target is the WORKING tree, not HEAD's — the one shape
        # difference from the PR gate. An uncommitted edit is in the required
        # diff, so no reviewed span matches it and the transfer fails closed
        # with no special case needed.
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        (repo / "feature.py").write_text("y = 2  # uncommitted\n")
        _write_test_evidence(repo)
        assert gates.session_review_verdict(repo)["status"] == "uncovered"

    def test_a_blocked_prior_span_transfers_nothing(self, tmp_path):
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".prawduct/.session-*\n")
        _commit(repo, "code.py", "x = 1\n", "c1")
        (repo / ".prawduct").mkdir()
        _git(repo, "checkout", "-q", "-b", "feature")
        _commit(repo, "feature.py", "y = 2\n", "f1")
        _fact(
            repo,
            _tree(repo, "main"),
            _tree(repo),
            ["feature.py"],
            findings=[{"fid": "R-1", "severity": "BLOCKING", "title": "unsound"}],
        )
        _write_marker(repo)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "upstream.py", "u = 1\n", "u1")
        _git(repo, "checkout", "-q", "feature")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        _write_test_evidence(repo)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] != "covered", verdict
        assert "transferred" not in verdict

    def test_a_stale_suite_denies_and_names_the_cheap_remedy_in_the_reason(
        self, tmp_path
    ):
        # The near miss worth naming: a suite run is minutes, and the block this
        # gate renders otherwise sends the builder to a full cumulative. This
        # gate has no stderr of its own, so the sentence rides on `reason` —
        # which is what the Stop hook prints.
        repo, _prior_base, prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo, tree=prior_head)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "ONLY condition denying the transfer" in verdict["reason"]
        assert "test-evidence record" in verdict["reason"]

    def test_no_saved_suite_at_all_still_names_the_remedy(self, tmp_path):
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "no .test-evidence.json on disk" in verdict["reason"]

    @staticmethod
    def _prune_reviewed_heads(repo):
        store = evidence.store_path(repo)
        lines = [json.loads(line) for line in store.read_text().splitlines()]
        for line in lines:
            if line.get("kind") == "review":
                line["body"]["head_tree"] = "0" * 40  # well-formed, absent
        store.write_text("".join(json.dumps(line) + "\n" for line in lines))

    def test_a_degraded_transfer_check_says_it_never_ran(self, tmp_path, monkeypatch):
        # "Advice fails soft" is not "advice fails silent": a check that could
        # not run must not read as a finding that the gap is genuine work. Git
        # failing to say which objects it holds is what "could not run" means;
        # an absent tree it CAN name is a pruned snapshot (the test below).
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        self._prune_reviewed_heads(repo)
        monkeypatch.setattr(evidence, "missing_objects", lambda *a, **k: None)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "could not run" in verdict["reason"]

    def test_a_pruned_reviewed_tree_is_not_a_check_that_never_ran(self, tmp_path):
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        self._prune_reviewed_heads(repo)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "could not run" not in verdict["reason"]

    def test_an_unreviewed_branch_gets_the_unchanged_message(self, tmp_path):
        # The still-blocks regression: no prior review means no transfer, and
        # nothing about the transfer appears in what the builder reads.
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".gitignore").write_text(".prawduct/.session-*\n")
        _commit(repo, "code.py", "x = 1\n", "c1")
        (repo / ".prawduct").mkdir()
        _git(repo, "checkout", "-q", "-b", "feature")
        _commit(repo, "feature.py", "y = 2\n", "f1")
        _write_marker(repo)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "upstream.py", "u = 1\n", "u1")
        _git(repo, "checkout", "-q", "feature")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        _write_test_evidence(repo)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "transfer" not in verdict["reason"]

    def test_the_verdict_never_carries_the_internal_note_key(self, tmp_path):
        # `transfer_note` is a channel between the fallback and its caller, not
        # part of the verdict shape two consumers render.
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        assert "transfer_note" not in gates.session_review_verdict(repo)

    def test_only_a_match_grants_the_transfer_at_either_gate(
        self, tmp_path, monkeypatch, capsys
    ):
        """A transfer status neither gate recognizes must DENY at both.

        The PR gate grants on a positive test for `match`. This gate must too,
        rather than on "anything but `unavailable`" — the two readings agree for
        every status the diagnosis returns today, so the property is the gates
        agreeing by construction when a new status appears. Fabricated
        deliberately: the case is a status no real tree can produce yet.
        """
        repo, _prior_base, _prior_head = _advanced_base_session(tmp_path)
        _write_test_evidence(repo)
        # Baseline: this fixture DOES transfer at both gates, so a denial below
        # is the unknown status doing it and not the fixture failing elsewhere.
        assert gates.session_review_verdict(repo)["status"] == "covered"
        assert gates.check_cumulative_critic(repo) == 0

        monkeypatch.setattr(
            gates.coverage,
            "diagnose_base_advance_transfer",
            lambda *a, **k: {"status": "partial", "reason": "from the future"},
        )
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered"
        assert "transferred" not in verdict
        # It denies SILENTLY: `transfer_remedy` reads fields only `match` and
        # `unavailable` carry, and rendering an unmeasured status as a near miss
        # would tell the builder a suite run fixes it.
        assert "transfer" not in verdict.get("reason", "")
        assert gates.check_cumulative_critic(repo) != 0
        # ...and the PR gate's rendered remedy stays silent on it too: its
        # "could not run" NOTE is for `unavailable`, which this is not.
        assert "transfer check could not run" not in capsys.readouterr().err

    def test_classify_transfer_names_every_shape_and_denies_the_rest(self):
        """The one reading every gate site branches on. An unrecognized status
        must come back as its own class — never `match`, which grants, and
        never `unavailable`, whose remedy reads a `reason` it may not carry."""
        classify = gates.coverage.classify_transfer
        assert classify(None) == "absent"
        assert classify({"status": gates.coverage.TRANSFER_MATCH}) == "match"
        assert classify({"status": "unavailable", "reason": "r"}) == "unavailable"
        assert classify({"status": "partial"}) == "unknown"
        assert classify({}) == "unknown"


class TestFailClosed:
    def test_schema_ahead_fact_blocks_with_remedy(self, tmp_path):
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        store = evidence.store_path(repo)
        with open(store, "a", encoding="utf-8") as fh:
            fh.write(
                json.dumps(
                    {"schema": 99, "kind": "review", "id": "future-1", "ts": "t", "body": {}}
                )
                + "\n"
            )
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "schema-ahead"
        assert "Update the plugin" in verdict["reason"]

    def test_no_repo_is_an_error_not_a_pass(self, tmp_path):
        plain = tmp_path / "plain"
        (plain / ".prawduct").mkdir(parents=True)
        verdict = gates.session_review_verdict(plain)
        assert verdict["status"] == "error"


# ---------------------------------------------------------------------------
# The Stop hook's doc-only carveout has one answer: the session work span
# ---------------------------------------------------------------------------


class TestDocOnlyCarveoutIsTheWorkSpan:
    def test_gates_carries_no_second_doc_only_predicate(self):
        """The Stop hook's carveout is ``not session_work_span(...)["judgeable"]``;
        a second session-scoped doc-only predicate in ``gates`` would be a
        rival answer with no caller to keep it honest."""
        assert not hasattr(gates, "session_changes_all_non_judgeable")
        source = Path(ROOT / "bin" / "prawduct-hook").read_text(encoding="utf-8")
        assert 'critic_doc_only = not reflection_span["judgeable"]' in source

    def test_a_protected_md_is_judgeable_in_the_span(self, tmp_path):
        """Skill prose is behavioral logic: editing one is not a doc-only
        session. Control: a plain `.md` beside it is not judgeable."""
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _commit(repo, "skills/demo/SKILL.md", "prose\n", "c1")
        _commit(repo, "notes.md", "n\n", "c2")
        (repo / ".prawduct").mkdir()
        (repo / ".prawduct" / ".session-git-baseline").write_text("")
        (repo / "notes.md").write_text("n2\n")
        span = gates.session_work_span(repo)
        assert span["changed"] == ["notes.md"] and span["judgeable"] is False
        (repo / "skills" / "demo" / "SKILL.md").write_text("prose 2\n")
        span = gates.session_work_span(repo)
        assert "skills/demo/SKILL.md" in span["changed"] and span["judgeable"] is True


# ---------------------------------------------------------------------------
# The session-start advisory delegates to the same verdict (STH-4F7C survives)
# ---------------------------------------------------------------------------


class TestBriefingAdvisoryUsesSharedGate:
    def _plan_repo(self, tmp_path: Path) -> Path:
        repo = _session_repo(tmp_path)
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: Demo\n"
        )
        (repo / ".prawduct" / ".session-git-baseline").write_text("")
        (repo / ".prawduct" / ".session-reflected").write_text(SHAPED_REFLECTION)
        return repo

    def test_uncovered_changes_warn(self, tmp_path):
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        warnings = briefing._check_previous_session_gates(repo)
        assert "Critic review not recorded" in warnings

    def test_committed_changes_warn_like_the_gate(self, tmp_path, monkeypatch):
        """The advisory reads the work span the blocking gate reads (#304), so
        a session that committed its work is not silent here either."""
        repo = self._plan_repo(tmp_path)
        _commit(repo, "code.py", "x = 2\n", "c2")
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda *_a, **_k: {"status": "uncovered", "reason": "r"},
        )
        warnings = briefing._check_previous_session_gates(repo)
        assert "Critic review not recorded" in warnings

    def test_committed_doc_only_changes_do_not_warn(self, tmp_path, monkeypatch):
        repo = self._plan_repo(tmp_path)
        _commit(repo, "notes.md", "n\n", "c2")
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda *_a, **_k: {"status": "uncovered", "reason": "r"},
        )
        warnings = briefing._check_previous_session_gates(repo)
        assert not any("Critic" in w for w in warnings)

    def test_schema_ahead_names_the_update_remedy(self, tmp_path):
        """#305(a): a store this plugin cannot read is not "no review"."""
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        with open(evidence.store_path(repo), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(
                {"schema": 99, "kind": "review", "id": "future-1", "ts": "t", "body": {}}
            ) + "\n")
        warnings = briefing._check_previous_session_gates(repo)
        assert "Critic review not recorded" not in warnings
        assert any("newer plugin" in w and "update the plugin" in w for w in warnings)

    def test_an_error_verdict_names_its_reason(self, tmp_path, monkeypatch):
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda *_a, **_k: {"status": "error", "reason": "no HEAD tree to compose from"},
        )
        warnings = briefing._check_previous_session_gates(repo)
        assert "Critic review not recorded" not in warnings
        assert "Critic review check failed (no HEAD tree to compose from)" in warnings

    def test_covered_changes_do_not_warn(self, tmp_path):
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        warnings = briefing._check_previous_session_gates(repo)
        assert not any("Critic" in w for w in warnings)

    def test_unresolved_blocking_findings_warn_with_count(self, tmp_path):
        repo = self._plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        _fact(
            repo,
            _tree(repo),
            _captured_tree(repo),
            ["code.py"],
            findings=[{"fid": "R-1", "severity": "BLOCKING", "title": "boom"}],
        )
        warnings = briefing._check_previous_session_gates(repo)
        assert any("unresolved blocking" in w for w in warnings)


# ---------------------------------------------------------------------------
# Source-level: both consumers delegate; no inline copy re-grows
# ---------------------------------------------------------------------------


class TestSessionBaseTreeMarker:
    """`clear --session-start` records HEAD's tree — the base of every Q2
    verdict this session. Written best-effort: an unborn HEAD leaves the
    marker absent (the gate degrades to head-fallback) and never blocks
    session start."""

    def _run_clear(self, repo: Path) -> subprocess.CompletedProcess:
        return run_hook(
            "clear", "--session-start",
            cwd=repo,
            env=scrubbed_env(
                repo.parent / "_home",
                CLAUDE_PROJECT_DIR=str(repo),
                CLAUDE_PLUGIN_ROOT=str(ROOT),
            ),
        )

    def test_clear_writes_head_tree_marker(self, tmp_path):
        (tmp_path / "_home").mkdir()
        repo = _session_repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").unlink()
        result = self._run_clear(repo)
        assert result.returncode == 0, result.stderr
        marker = (repo / ".prawduct" / ".session-base-tree").read_text().strip()
        assert marker == _tree(repo)

    def test_unborn_head_leaves_marker_absent_and_does_not_block(self, tmp_path):
        (tmp_path / "_home").mkdir()
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        (repo / ".prawduct").mkdir()
        result = self._run_clear(repo)
        assert result.returncode == 0, result.stderr
        assert not (repo / ".prawduct" / ".session-base-tree").is_file()

    def test_clear_replaces_a_stale_marker(self, tmp_path):
        # The delete-then-rewrite in cmd_clear: a marker from the previous
        # session never leaks into this one.
        (tmp_path / "_home").mkdir()
        repo = _session_repo(tmp_path)
        (repo / ".prawduct" / ".session-base-tree").write_text("stale" * 8)
        result = self._run_clear(repo)
        assert result.returncode == 0, result.stderr
        marker = (repo / ".prawduct" / ".session-base-tree").read_text().strip()
        assert marker == _tree(repo)


class TestNoInlineCopiesRemain:
    def test_both_consumers_delegate_to_the_shared_verdict(self):
        hook = (ROOT / "bin" / "prawduct-hook").read_text()
        brief = (ROOT / "lib" / "briefing.py").read_text()
        assert "session_review_verdict" in hook
        assert "session_review_verdict" in brief

    def test_no_mtime_freshness_against_findings_file_anywhere(self):
        # The deleted mechanism's signature: an mtime read of the findings
        # cache. Neither consumer nor the gate module may re-grow it.
        for rel in ("lib/gates.py", "lib/briefing.py"):
            source = (ROOT / rel).read_text()
            assert "critic_findings.stat" not in source, rel


class TestBriefingAdvisoryReadsTheBranchsPlan:
    """The advisory and the blocking gate must resolve the SAME plan.

    `briefing.py`'s comment promises they "can never diverge". Reading the
    pointer here while `cmd_stop` reads the branch is a divergence, and in the
    silent direction: nothing at session start about the gate that blocks at
    session end. The sibling suite stubs the predicate, so this is the only
    place the resolution itself is exercised.

    Discriminating by construction — the conventional-path plan is all `[x]`
    (so `_has_active_build_plan_file` reads False through it and the advisory
    goes quiet), the plan CLAIMING the branch has an open chunk. Revert to a
    pointer reading and this warning disappears.
    """

    def _two_plan_repo(self, tmp_path: Path) -> Path:
        repo = _session_repo(tmp_path)
        artifacts = repo / ".prawduct" / "artifacts"
        artifacts.mkdir(parents=True)
        (artifacts / "build-plan.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Build Plan\n\n## Status\n- [x] Chunk 01: shipped\n"
        )
        (artifacts / "build-plan-mine.md").write_text(
            "---\nartifact: build-plan\nscope: mine\nbranch: fix/mine\n---\n\n"
            "# Build Plan\n\n## Status\n- [ ] Chunk 01: in progress\n"
        )
        (repo / ".prawduct" / ".session-git-baseline").write_text("")
        (repo / ".prawduct" / ".session-reflected").write_text(SHAPED_REFLECTION)
        _git(repo, "checkout", "-q", "-b", "fix/mine")
        return repo

    def test_the_advisory_follows_the_branchs_plan(self, tmp_path):
        repo = self._two_plan_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        warnings = briefing._check_previous_session_gates(repo)
        assert "Critic review not recorded" in " ".join(warnings), (
            "the branch's plan has an open chunk, so there IS governed work and "
            f"the advisory must fire. warnings={warnings!r}"
        )

    def test_an_unclaimed_branch_borrows_no_plan(self, tmp_path):
        """An unbound checkout has no governed work: the claimed plan's open
        chunk is another branch's, and the all-[x] conventional-path plan is
        not consulted once any plan claims a branch."""
        repo = self._two_plan_repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "fix/unrelated-name")
        (repo / "code.py").write_text("x = 2\n")
        warnings = briefing._check_previous_session_gates(repo)
        assert not any("Critic" in w for w in warnings), (
            f"an unbound checkout borrowed another branch's plan. warnings={warnings!r}"
        )


# ---------------------------------------------------------------------------
# The superseded-blocker remedy reaches the Stop hook's message too (#536)
# ---------------------------------------------------------------------------


class TestAFinishedPlanPassesOnCoverageAlone:
    """#1051 (ST2): the gate arms on the binding, so a plan with every box
    ticked no longer disarms it. The other half of that contract: nothing has
    to disarm it either. The verdict is still the session's coverage, so once
    a review covers the tree, the finished plan's Stop passes with no
    disarming step. Real verdict, real git; the uncovered run is the control.
    """

    def _finished_plan_session(self, tmp_path: Path) -> Path:
        repo = _session_repo(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "---\nartifact: build-plan\nscope: done\nbranch: main\n---\n\n"
            "# Build Plan\n\n## Status\n\n- [x] Chunk 01: a\n- [x] Chunk 02: b\n\n"
            "## Build Chunks\n\n### Chunk 01: a\n\n### Chunk 02: b\n"
        )
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "plan")
        _write_marker(repo)
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (repo / "code.py").write_text("x = 2\n")
        return repo

    def test_unreviewed_work_on_a_finished_plan_blocks(self, tmp_path, capsys):
        repo = self._finished_plan_session(tmp_path)
        rc = _hook.cmd_stop(repo, {})
        err = capsys.readouterr().err
        assert rc == 2, err
        assert "CRITIC REVIEW" in err

    def test_a_review_covering_the_tree_passes_with_no_disarming_step(self, tmp_path, capsys):
        repo = self._finished_plan_session(tmp_path)
        _fact(repo, _tree(repo), _captured_tree(repo), ["code.py"])
        rc = _hook.cmd_stop(repo, {})
        err = capsys.readouterr().err
        assert rc == 0, err
        assert "CRITIC REVIEW" not in err


class TestSupersededAdviceReachesTheStopHook:
    """Two gates render a blocking verdict — the PR gate (pinned in
    ``test_cumulative_gate.py``) and ``cmd_stop``. Both prescribe
    verify-resolutions, which cannot clear a superseded blocker, so both must
    carry the spanning-review escape. This is the second site: the wording is
    shared, but a call site that never runs is the failure mode this catches.
    """

    @staticmethod
    def _blocking_session(tmp_path: Path) -> Path:
        """A session whose Stop reaches the Critic gate: committed baseline, an
        uncommitted judgeable change, an active build plan, reflection already
        satisfied so the Critic gate is the only blocker."""
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _commit(repo, "code.py", "x = 1\n", "c1")
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n- [ ] Chunk 01: work\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (repo / "code.py").write_text("x = 2\n")
        return repo

    def _run_stop(self, repo: Path, monkeypatch, capsys, *, superseded: bool) -> str:
        monkeypatch.setattr(
            gates,
            "session_review_verdict",
            lambda project_dir, **_kw: {
                "status": "blocked",
                "unresolved": [
                    {
                        "review_id": "rev-test-stranded",
                        "fid": "R-1",
                        "title": "a blocker",
                        "superseded": superseded,
                    }
                ],
                "base": "a" * 40,
                "target": "b" * 40,
            },
        )
        _hook.cmd_stop(repo, {})
        return capsys.readouterr().err

    @staticmethod
    def _shared_lines(*, superseded: bool) -> list[str]:
        return gates.blocking_remedy_lines([{"superseded": superseded}])

    def test_blocked_render_names_the_spanning_review(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._run_stop(
            self._blocking_session(tmp_path), monkeypatch, capsys, superseded=True
        )
        assert "unresolved blocking findings" in err
        assert "/prawduct:critic cumulative" in err

    def test_reachable_blocker_keeps_the_standard_remedy_only(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._run_stop(
            self._blocking_session(tmp_path), monkeypatch, capsys, superseded=False
        )
        assert "verify-resolutions" in err
        assert "/prawduct:critic cumulative" not in err

    @pytest.mark.parametrize("superseded", [True, False])
    def test_the_rendered_remedy_is_the_shared_one_verbatim(
        self, tmp_path, monkeypatch, capsys, superseded
    ):
        """The drift guard the two tests above do NOT give: they match a phrase,
        so a future edit that inlined divergent wording at ``cmd_stop`` would
        keep passing as long as that phrase survived. Every shared line must
        appear intact (indented) in the rendered block, which is what makes the
        one-home claim mechanical rather than aspirational."""
        err = self._run_stop(
            self._blocking_session(tmp_path), monkeypatch, capsys, superseded=superseded
        )
        for line in self._shared_lines(superseded=superseded):
            assert f"  {line}\n" in err, line


class TestModeAdvisoryReadsTheWorkSpan:
    """Gate 2.5 (the end-of-cycle mode advisory) is one of the Critic gate
    family and reads the session work span Gates 2a and 2 read (R-5): a
    session that committed its work still gets the advisory once its review
    composes, where the porcelain-keyed guard went silent."""

    _SENTINEL = "MODE-ADVISORY-SENTINEL"

    def _committed_session(self, tmp_path: Path, rel: str) -> Path:
        repo = _session_repo(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n- [x] Chunk 01: a\n- [x] Chunk 02: b\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        _commit(repo, rel, "x = 2\n", "c2")
        assert _git(repo, "status", "--porcelain", "--", rel) == ""
        return repo

    def _run_stop(self, repo: Path, monkeypatch, capsys) -> str:
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda project_dir, **_kw: {"status": "covered"},
        )
        monkeypatch.setattr(
            gates, "_critic_session_satisfies_gate",
            lambda project_dir: (False, self._SENTINEL),
        )
        _hook.cmd_stop(repo, {})
        return capsys.readouterr().err

    def test_committed_code_session_gets_the_advisory(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._run_stop(
            self._committed_session(tmp_path, "code.py"), monkeypatch, capsys
        )
        assert f"NOTE: {self._SENTINEL}" in err

    def test_committed_doc_only_session_does_not(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._run_stop(
            self._committed_session(tmp_path, "notes.md"), monkeypatch, capsys
        )
        assert self._SENTINEL not in err


class TestModeAdvisoryAfterAVerifyPass:
    """Gate 2.5 as the Stop hook prints it, with the REAL predicate: a finished
    plan closed by a boundary `cumulative` whose findings one clean
    `verify-resolutions` pass resolved owes no `final`, so the hook prints no
    synthesis NOTE. The defect was reported as that printed line (2026-11-23);
    a test on the predicate alone stays green with the hook's call deleted.

    Only the coverage verdict is stubbed, to "covered" — Gate 2.5 runs only
    when Gate 2 passes, and composition is not what this pins."""

    _NOTE = "Run /prawduct:critic final for end-of-cycle synthesis"
    _CUMULATIVE = "cumulative (bundle review, ready for merge)"
    _CHUNK = "chunk (lighter pass, not ready for push)"
    _VERIFY = "verify-resolutions (delta review, prior findings only)"

    def _stop_after(self, tmp_path, monkeypatch, capsys, boundary_mode: str) -> str:
        repo = _session_repo(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n"
            "- [x] Chunk 01: a\n- [x] Chunk 02: b\n- [x] Chunk 03: c\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        _commit(repo, "code.py", "x = 2\n", "c2")
        t0, t1, t2 = _tree(repo, "HEAD~1"), "1" * 40, _tree(repo)
        for fid, mode, base, head in (
            ("rev-boundary", boundary_mode, t0, t1),
            ("rev-verify", self._VERIFY, t1, t2),
        ):
            appended = evidence.append_fact(repo, "review", fid, {
                "mode": mode, "findings": [], "files_reviewed": ["code.py"],
                "base_tree": base, "head_tree": head,
            })
            assert appended["status"] == "appended", appended
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda project_dir, **_kw: {"status": "covered"},
        )
        _hook.cmd_stop(repo, {})
        return capsys.readouterr().err

    def test_a_verify_pass_over_a_cumulative_prints_no_synthesis_note(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._stop_after(tmp_path, monkeypatch, capsys, self._CUMULATIVE)
        assert self._NOTE not in err, err

    def test_the_control_a_verify_pass_over_a_chunk_prints_it(
        self, tmp_path, monkeypatch, capsys
    ):
        """Same session, a `chunk` where the `cumulative` was: the NOTE prints,
        naming the review that decided — so the absence above is the
        predicate's answer, not a path that never reached Gate 2.5."""
        err = self._stop_after(tmp_path, monkeypatch, capsys, self._CHUNK)
        note = next(
            (line for line in err.splitlines() if self._NOTE in line), None
        )
        assert note is not None, err
        assert note.startswith("NOTE: All 3 chunks done or dropped;"), note
        assert f"a verify-resolutions pass over a '{self._CHUNK}' review" in note


class TestModeAdvisoryFollowsTheVerifiedReview:
    """Gate 2.5 as the Stop hook prints it when another worktree of the clone
    reviewed the same tree after this one did. The pass records the review it
    anchored to (`verifies`), and the advisory judges that review, not the
    newest review at the pass's base tree — read by tree, a sibling's `chunk`
    drew a NOTE for a `final` this worktree's `cumulative` had made unowed.

    Same stubbing as `TestModeAdvisoryAfterAVerifyPass`: only the coverage
    verdict, to "covered", so Gate 2.5 runs."""

    _NOTE = TestModeAdvisoryAfterAVerifyPass._NOTE
    _CUMULATIVE = TestModeAdvisoryAfterAVerifyPass._CUMULATIVE
    _CHUNK = TestModeAdvisoryAfterAVerifyPass._CHUNK
    _VERIFY = TestModeAdvisoryAfterAVerifyPass._VERIFY

    def _stop_after(
        self, tmp_path, monkeypatch, capsys, own_mode, sibling_mode, verifies="rev-own"
    ) -> str:
        repo = _session_repo(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n"
            "- [x] Chunk 01: a\n- [x] Chunk 02: b\n- [x] Chunk 03: c\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        _commit(repo, "code.py", "x = 2\n", "c2")
        t0, t1, t2 = _tree(repo, "HEAD~1"), "1" * 40, _tree(repo)

        def body(mode, base, head, **extra):
            return {"mode": mode, "findings": [], "files_reviewed": ["code.py"],
                    "base_tree": base, "head_tree": head, **extra}

        appended = evidence.append_fact(repo, "review", "rev-own", body(own_mode, t0, t1))
        assert appended["status"] == "appended", appended
        store = evidence.store_path(repo)
        with open(store, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({
                "schema": evidence.SCHEMA_VERSION, "kind": "review", "id": "rev-sibling",
                "ts": "2026-11-23T00:00:00Z",
                "actor": {"session": "s", "worktree": "/sibling", "plugin": "x", "branch": "main"},
                "body": body(sibling_mode, "2" * 40, t1),
            }) + "\n")
        appended = evidence.append_fact(
            repo, "review", "rev-verify", body(self._VERIFY, t1, t2, verifies=verifies)
        )
        assert appended["status"] == "appended", appended
        monkeypatch.setattr(
            gates, "session_review_verdict",
            lambda project_dir, **_kw: {"status": "covered"},
        )
        _hook.cmd_stop(repo, {})
        return capsys.readouterr().err

    def test_a_pass_over_this_worktrees_cumulative_prints_no_note(
        self, tmp_path, monkeypatch, capsys
    ):
        err = self._stop_after(tmp_path, monkeypatch, capsys, self._CUMULATIVE, self._CHUNK)
        assert self._NOTE not in err, err

    def test_the_mirror_a_pass_over_this_worktrees_chunk_prints_it(
        self, tmp_path, monkeypatch, capsys
    ):
        """A sibling's newer `cumulative` at the tree does not silence the NOTE
        this worktree's `chunk` owes — and the line names that `chunk`."""
        err = self._stop_after(tmp_path, monkeypatch, capsys, self._CHUNK, self._CUMULATIVE)
        note = next((line for line in err.splitlines() if self._NOTE in line), None)
        assert note is not None, err
        assert f"a verify-resolutions pass over a '{self._CHUNK}' review" in note, note

    _ELSEWHERE = "rev-20261123T120000Z-0e1f2a3b"

    def test_a_pass_naming_a_review_this_store_lacks_names_both_repairs(
        self, tmp_path, monkeypatch, capsys
    ):
        """The named review, shaped like a minted id, is not in this clone's
        store. It may be another clone's, not yet synced, or a fact this store
        dropped, which no sync brings back: the NOTE names the review and
        offers both repairs in one sentence. The other two tests are its
        controls."""
        err = self._stop_after(
            tmp_path, monkeypatch, capsys, self._CHUNK, self._CHUNK, verifies=self._ELSEWHERE
        )
        note = next((line for line in err.splitlines() if self._ELSEWHERE in line), None)
        assert note is not None, err
        assert note.startswith("NOTE: All 3 chunks done or dropped;"), note
        assert f"({self._ELSEWHERE}) is not in this clone's evidence store" in note, note
        assert (
            "If that review was recorded in another clone, run `prawduct-hook evidence "
            "sync` to ingest it and this NOTE re-judges; otherwise run /prawduct:critic "
            "final for end-of-cycle synthesis"
        ) in note, note

    def test_a_pass_naming_no_review_id_prints_the_run_final_note(
        self, tmp_path, monkeypatch, capsys
    ):
        """A value shaped like no minted id names no review any clone holds, so
        the NOTE offers no sync and asks for the `final`."""
        err = self._stop_after(
            tmp_path, monkeypatch, capsys, self._CHUNK, self._CHUNK, verifies="rev-elsewhere"
        )
        note = next((line for line in err.splitlines() if "no review it verifies" in line), None)
        assert note is not None, err
        assert self._NOTE in note, note
        assert "evidence sync" not in err, err


def _imported_history_session(
    tmp_path: Path, *, review_own: bool = True, findings: "list[dict] | None" = None
) -> Path:
    """#1098's shape: a session on a feature branch commits its own file
    (`a.py`), then merges the base, which advanced BEFORE the session with a
    file nobody on this branch reviewed (`b.py`).

    The session's start is pinned ten minutes ahead of the real clock and its
    git moves stamped after it, so the reflog tells the session's own commit
    and merge from the history made before it — the authorship read the
    firing span already trusts (`gates._session_authored_paths`)."""
    import os  # noqa: PLC0415 — only this fixture needs a pinned clock
    import time  # noqa: PLC0415

    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".gitignore").write_text(".prawduct/.session-*\n")
    _commit(repo, "code.py", "x = 1\n", "c1")
    (repo / ".prawduct").mkdir()
    _git(repo, "checkout", "-q", "-b", "feature")
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "b.py", "b = 1\n", "upstream work, made before the session")
    _git(repo, "checkout", "-q", "feature")

    started = TEST_NOW_EPOCH + 600
    _write_marker(repo)
    (repo / ".prawduct" / ".session-start").write_text(
        time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(started))
    )
    session_base = _tree(repo)
    env = dict(os.environ, GIT_COMMITTER_DATE=f"@{started + 60} +0000")

    def _session_git(*args: str) -> None:
        subprocess.run(
            ["git", *args],
            cwd=str(repo), capture_output=True, text=True, timeout=15,
            check=True, env=env,
        )

    (repo / "a.py").write_text("a = 1\n")
    _session_git("add", "a.py")
    _session_git("commit", "-q", "-m", "the session's own work")
    if review_own:
        _fact(repo, session_base, _tree(repo), ["a.py"], findings=findings)
    _session_git("merge", "-q", "--no-ff", "-m", "merge main", "main")
    assert (repo / "b.py").is_file()
    return repo


class TestHistoryThisSessionDidNotWrite:
    """#1098: the session gate's span is base tree → working tree, so a session
    that wrote code AND synced was asked to cover the sync's history too. The
    third arm excuses an unreviewed interval holding only files the session did
    not author; it never relaxes anything else, and never without authorship."""

    def test_an_imported_unreviewed_file_does_not_block_reviewed_own_work(self, tmp_path):
        repo = _imported_history_session(tmp_path)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "covered", verdict
        assert verdict["imported"] == ["b.py"]
        assert verdict["base_source"] == "marker"

    def test_the_same_session_blocked_before_the_third_arm(self, tmp_path, monkeypatch):
        """The control: with authorship unavailable the verdict is today's —
        uncovered — on the very fixture the case above passes."""
        repo = _imported_history_session(tmp_path)
        monkeypatch.setattr(gates, "_session_authored_paths", lambda *a, **k: None)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict

    def test_unreviewed_own_work_still_blocks_and_is_named(self, tmp_path):
        repo = _imported_history_session(tmp_path, review_own=False)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "unreviewed files this session wrote: a.py" in verdict["reason"]
        assert "b.py" not in verdict["reason"].split("wrote:")[1]

    def test_an_unreadable_reflog_blocks_as_today(self, tmp_path, monkeypatch):
        repo = _imported_history_session(tmp_path)
        real = gates.evidence.run_git

        def _no_reflog(project_dir, *args, **kwargs):
            if args and args[0] == "reflog":
                return 1, "", "simulated failure"
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(gates.evidence, "run_git", _no_reflog)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict
        assert "this session wrote" not in verdict["reason"]

    def test_a_blocking_finding_on_own_work_still_blocks(self, tmp_path):
        blocker = {"fid": "R-1", "severity": "BLOCKING", "title": "a.py is wrong",
                   "files": ["a.py"]}
        repo = _imported_history_session(tmp_path, findings=[blocker])
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "blocked", verdict
        assert [u["fid"] for u in verdict["unresolved"]] == ["R-1"]

    def test_the_pr_gate_is_untouched(self, tmp_path, capsys):
        """The PR gate still composes over the whole merge-base span: the
        session's review of a.py does not span it, so it stays uncovered."""
        repo = _imported_history_session(tmp_path)
        assert gates.check_cumulative_critic(repo) == 1
        assert "uncovered" in capsys.readouterr().err

    # -- The arm's fail-open guards (Critic R-1, rev-20261112T014213Z) ------
    #
    # `_session_authored_paths` reads untracked files only through the list
    # the arm passes it — its final `git diff HEAD` never lists one — so that
    # list is the only thing keeping a new file the session wrote from reading
    # as something a sync brought in.

    def test_an_untracked_file_the_session_wrote_is_not_excused(self, tmp_path):
        repo = _imported_history_session(tmp_path)
        (repo / "x.py").write_text("x = 1\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict
        own = verdict["reason"].split("unreviewed files this session wrote: ")[1]
        assert own.startswith("x.py"), verdict["reason"]
        assert "b.py" not in own

    def test_a_session_edit_to_an_imported_file_keeps_it_required(self, tmp_path):
        """b.py arrived with the merge, then the session edited it: authorship
        is per path, so the file is the session's and stays required."""
        repo = _imported_history_session(tmp_path)
        (repo / "b.py").write_text("b = 2  # the session's own edit\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict
        assert "unreviewed files this session wrote: b.py" in verdict["reason"]

    def test_an_unlistable_untracked_set_declines_and_says_why(self, tmp_path, monkeypatch):
        """The arm's own `ls-files` read failing leaves the verdict as before
        the arm existed — and the reason says the excuse was not applied."""
        repo = _imported_history_session(tmp_path)
        real = gates.evidence.run_git

        def _no_ls_files_in_the_arm(project_dir, *args, **kwargs):
            caller = sys._getframe(1).f_code.co_name
            if caller == "_imported_history_verdict" and args[:1] == ("ls-files",):
                return 1, "", "simulated failure"
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(gates.evidence, "run_git", _no_ls_files_in_the_arm)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict
        assert self._decline(verdict) == "untracked files could not be listed", (
            verdict["reason"]
        )

    # -- Why the arm declined (Critic R-5) ----------------------------------

    _DECLINED = " — imported-history excuse not applied: "

    @classmethod
    def _decline(cls, verdict: dict) -> str:
        """The one decline clause in a verdict's reason, up to the next
        ` — ` (a transfer note may follow it)."""
        reason = verdict["reason"]
        assert reason.count(cls._DECLINED) == 1, reason
        return reason.split(cls._DECLINED)[1].split(" — ")[0]

    @pytest.mark.parametrize(
        "command,reason",
        [
            ("rev-parse", "HEAD's tree could not be read"),
            ("reflog", "the HEAD reflog could not be read"),
            ("log", "the session's commits could not be listed"),
            ("diff-tree", "the session's commits could not be diffed"),
            ("diff", "the working tree could not be diffed against HEAD"),
        ],
    )
    def test_a_failed_authorship_read_says_which_read_failed(
        self, tmp_path, monkeypatch, command, reason
    ):
        repo = _imported_history_session(tmp_path)
        real = gates.evidence.run_git

        def _fail_in_the_authorship_read(project_dir, *args, **kwargs):
            caller = sys._getframe(1).f_code.co_name
            # The `log` read is made by the shared lister the authorship read calls.
            if caller in ("_session_authored_paths", "commits_since") and args[:1] == (command,):
                return 1, "", "simulated failure"
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(gates.evidence, "run_git", _fail_in_the_authorship_read)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported" not in verdict
        assert self._decline(verdict) == reason, verdict["reason"]

    @pytest.mark.parametrize(
        "rewrite,reason",
        [
            (
                lambda sha, sel, subj: (sha, sel, "frobnicate: a git this reader predates"),
                "a HEAD reflog subject this reader does not recognise "
                "('frobnicate: a git this reader predates')",
            ),
            (
                lambda sha, sel, subj: (sha, "HEAD@{yesterday}", subj),
                "a HEAD reflog entry carries no timestamp",
            ),
        ],
    )
    def test_an_unreadable_reflog_entry_says_what_was_unreadable(
        self, tmp_path, monkeypatch, rewrite, reason
    ):
        """The newest entry is rewritten, so the walk meets it first."""
        repo = _imported_history_session(tmp_path)
        real = gates.evidence.run_git

        def _rewrite_newest(project_dir, *args, **kwargs):
            rc, out, err = real(project_dir, *args, **kwargs)
            if args[:1] == ("reflog",) and rc == 0:
                lines = out.splitlines()
                lines[0] = "\0".join(rewrite(*lines[0].split("\0")))
                out = "\n".join(lines)
            return rc, out, err

        monkeypatch.setattr(gates.evidence, "run_git", _rewrite_newest)
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert self._decline(verdict) == reason, verdict["reason"]

    def test_a_missing_session_start_says_so(self, tmp_path):
        repo = _imported_history_session(tmp_path)
        (repo / ".prawduct" / ".session-start").unlink()
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert self._decline(verdict) == (
            "no readable .session-start stamp to bound the reflog walk"
        ), verdict["reason"]

    def test_a_reflog_that_misses_the_session_start_says_so(self, tmp_path):
        repo = _imported_history_session(tmp_path)
        (repo / ".prawduct" / ".session-start").write_text("2000-01-01T00:00:00Z")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert self._decline(verdict) == (
            "the HEAD reflog does not reach back to the session start"
        ), verdict["reason"]

    def test_no_diffable_interval_says_so(self, tmp_path, monkeypatch):
        repo = _imported_history_session(tmp_path)
        monkeypatch.setattr(
            gates.coverage_algebra, "excused_gap_verdict",
            lambda *a, **k: {"status": "uncovered", "gap": None},
        )
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert self._decline(verdict) == (
            "no interval between reviewed trees could be diffed"
        ), verdict["reason"]

    def test_the_search_cap_says_so(self, tmp_path, monkeypatch):
        """A real search cut to zero pairs: the cap, not "nothing excusable",
        is why the arm declined, and the message must say which."""
        repo = _imported_history_session(tmp_path)
        real = gates.coverage_algebra.excused_gap_verdict
        monkeypatch.setattr(
            gates.coverage_algebra, "excused_gap_verdict",
            lambda *a, **k: real(*a, **k, max_pairs=0),
        )
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert self._decline(verdict) == (
            "the interval search stopped at its cap of "
            f"{gates.coverage_algebra.EXCUSED_GAP_MAX_PAIRS} pairs"
        ), verdict["reason"]

    def test_a_session_no_sync_touched_adds_nothing(self, tmp_path):
        """The control: HEAD's tree never moved, so there was nothing a sync
        could have brought in — the arm stays silent rather than adding a
        decline to every ordinary unreviewed session."""
        repo = _session_repo(tmp_path)
        (repo / "code.py").write_text("x = 2\n")
        verdict = gates.session_review_verdict(repo)
        assert verdict["status"] == "uncovered", verdict
        assert "imported-history" not in verdict["reason"], verdict["reason"]

    def test_the_stop_block_carries_the_decline(self, tmp_path, capsys):
        repo = _imported_history_session(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n- [x] Chunk 01: a\n- [x] Chunk 02: b\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        (prawduct / ".session-start").unlink()
        rc = _hook.cmd_stop(repo, {})
        err = capsys.readouterr().err
        assert rc == 2, err
        span_line = next(ln for ln in err.splitlines() if "imported-history" in ln)
        assert span_line.lstrip().startswith("changes"), err
        assert (
            self._DECLINED + "no readable .session-start stamp to bound the reflog walk"
        ) in span_line, err

    def test_the_stop_hook_says_what_it_excused_in_one_line(self, tmp_path, capsys):
        repo = _imported_history_session(tmp_path)
        prawduct = repo / ".prawduct"
        (prawduct / "artifacts").mkdir(parents=True)
        (prawduct / "artifacts" / "build-plan.md").write_text(
            "# Build Plan\n\n## Status\n\n- [ ] Chunk 01: work\n"
        )
        (prawduct / ".session-reflected").write_text(SHAPED_REFLECTION)
        rc = _hook.cmd_stop(repo, {})
        captured = capsys.readouterr()
        assert rc == 0, captured.err
        # Read what the user is shown — the exit-0 systemMessage — never stderr,
        # which at exit 0 is logged and reaches nobody.
        shown = json.loads(captured.out)["systemMessage"] if captured.out.strip() else ""
        notes = [ln for ln in shown.splitlines() if "a sync brought in" in ln]
        assert notes == [
            "NOTE: the Critic gate judged this session's own work; 1 judgeable "
            "file(s) a sync brought in were not judged here (b.py) — the PR "
            "gate's merge-base span still requires review of any not already on "
            "the base branch."
        ], captured


class TestStopNotesReachAReader:
    """A `NOTE:` from the Stop hook is an advisory, and at exit 0 an advisory
    reaches the user only through `_deliver_stop_advisories` (systemMessage):
    plain stderr there is logged and read by nobody. So `cmd_stop` never prints
    a `NOTE:` itself — it appends to `stop_advisories`, which also carries it
    into the block reason when another gate blocks."""

    def test_cmd_stop_prints_no_note_directly(self):
        import ast
        tree = ast.parse(Path(_hook.__file__).read_text())
        fn = next(n for n in ast.walk(tree)
                  if isinstance(n, ast.FunctionDef) and n.name == "cmd_stop")
        direct = []
        for node in ast.walk(fn):
            if not (isinstance(node, ast.Call) and getattr(node.func, "id", None) == "print"):
                continue
            literal = "".join(
                c.value for a in node.args for c in ast.walk(a)
                if isinstance(c, ast.Constant) and isinstance(c.value, str)
            )
            if "NOTE:" in literal:
                direct.append(node.lineno)
        assert direct == [], f"cmd_stop prints a NOTE: directly at line(s) {direct}"

