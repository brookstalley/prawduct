"""A repeat cumulative reviews the delta since the last boundary review.

``gates.boundary_frontier`` finds the newest boundary review that the current
bundle extends cleanly (the design's conditions 1-5,
`.prawduct/artifacts/bounded-cumulative-design.md` § The anchor), and
``critic_consolidate.begin_review`` bounds a ``cumulative`` interval to
``frontier → HEAD`` when one exists. Every declined condition falls back to the
full span and says why. Composition and the PR gate are unchanged: a bounded
fact composes with the frontier's.

Real git repos throughout; facts are written through ``evidence.append_fact``,
the writer consolidation uses, and the end-to-end cases run the real
``critic-consolidate``.
"""

from __future__ import annotations

import copy
import itertools
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"

sys.path.insert(0, str(ROOT))
from lib import critic_consolidate as cc  # noqa: E402
from lib import core, coverage_algebra, critic_mode, evidence, gates  # noqa: E402
from conftest import scrubbed_env  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402

CUMULATIVE = cc.MODE_TOKEN_TO_VERBOSE["cumulative"]
CHUNK = cc.MODE_TOKEN_TO_VERBOSE["chunk"]
_ids = itertools.count(1)

PLAN = (
    "---\nartifact: build-plan\nscope: bc\nbranch: feat/bc\nbase: main\n---\n\n# Plan\n\n"
    "### Chunk 01: one\n\n- **Deliverables:** `src/b.py`\n\n"
    "### Chunk 02: two\n\n- **Deliverables:** `src/c.py`\n"
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _env(repo: Path) -> dict:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return scrubbed_env(home)


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True,
        env=_env(repo), timeout=15,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _commit(repo: Path, rel: str, content: str, msg: str) -> str:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def _tree(repo: Path, rev: str = "HEAD") -> str:
    return _git(repo, "rev-parse", f"{rev}^{{tree}}")


def _repo(tmp_path: Path) -> Path:
    """main → feat/bc with one reviewed commit (src/b.py plus a record), so a
    frontier fact can be written at its tip. The caller commits the delta."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@example.com")
    _git(repo, "config", "user.name", "T")
    _git(repo, "config", "commit.gpgsign", "false")
    _commit(repo, "src/a.py", "a = 1\n", "a")
    _commit(repo, ".prawduct/project-state.yaml", "project_name: t\n", "state")
    _commit(repo, ".prawduct/artifacts/build-plan-bc.md", PLAN, "plan")
    _git(repo, "checkout", "-q", "-b", "feat/bc")
    _commit(repo, "docs/notes.md", "# Notes\n", "notes")
    _commit(repo, "src/b.py", "b = 1\n", "b")
    return repo


def _merge_base(repo: Path) -> str:
    return _git(repo, "merge-base", "main", "HEAD")


def _fact(
    repo: Path,
    base_tree: str,
    head_tree: str,
    *,
    head_commit: "str | None",
    mode: str = CUMULATIVE,
    stage: "str | None" = "boundary",
    findings: "list[dict] | None" = None,
    base_reviewed: "str | None" = None,
    extra: "dict | None" = None,
) -> str:
    fact_id = f"rev-bc-{next(_ids):04d}"
    files = evidence.tree_diff(repo, base_tree, head_tree)
    body = {
        "base_tree": base_tree,
        "head_tree": head_tree,
        "head_commit": head_commit,
        "dispatch_commit": head_commit,
        "files_changed": list(files),
        "files_reviewed": list(files),
        "findings": findings or [],
        "counts": {"blocking": sum(1 for f in findings or [] if f.get("severity") == "blocking"),
                   "warning": 0, "note": 0},
        "mode": mode,
        "base_reviewed": base_reviewed,
    }
    if stage is not None:
        body["stage"] = stage
    body.update(extra or {})
    result = evidence.append_fact(repo, "review", fact_id, body)
    assert result["status"] == "appended", result
    return fact_id


def _frontier_fact(repo: Path, **kwargs) -> str:
    """A full-span cumulative over merge-base → HEAD, as one would record it."""
    mb = _merge_base(repo)
    return _fact(repo, _tree(repo, mb), _tree(repo), head_commit=_git(repo, "rev-parse", "HEAD"),
                 base_reviewed=mb, **kwargs)


def _blocker(fid: str = "R-1") -> dict:
    return {"fid": fid, "severity": "blocking", "title": "broken", "files": ["src/b.py"]}


def _frontier(repo: Path) -> dict:
    return gates.boundary_frontier(repo)


# ---------------------------------------------------------------------------
# The frontier: each condition, and the walk
# ---------------------------------------------------------------------------


class TestFrontier:
    def test_a_clean_boundary_review_behind_head_is_the_frontier(self, tmp_path):
        repo = _repo(tmp_path)
        fid = _frontier_fact(repo)
        t1, c1 = _tree(repo), _git(repo, "rev-parse", "HEAD")
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = _frontier(repo)
        assert got["status"] == "bounded", got
        assert (got["fact_id"], got["head_tree"], got["head_commit"]) == (fid, t1, c1)

    def test_condition_1_no_boundary_review_declines(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo, mode=CHUNK, stage="inner")
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_NO_BOUNDARY_REVIEW), got
        assert got["reason"]

    def test_an_old_fact_without_stage_is_read_from_its_mode(self, tmp_path):
        repo = _repo(tmp_path)
        fid = _frontier_fact(repo, stage=None)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        assert _frontier(repo)["fact_id"] == fid

    def test_condition_2_base_moved_declines(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "src/up.py", "u = 1\n", "upstream")
        _git(repo, "checkout", "-q", "feat/bc")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_BASE_MOVED), got

    def test_condition_3_a_review_off_this_lineage_is_not_this_branch_s(self, tmp_path):
        repo = _repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "sibling")
        _commit(repo, "src/s.py", "s = 1\n", "sibling work")
        _frontier_fact(repo)
        _git(repo, "checkout", "-q", "feat/bc")
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_NO_BOUNDARY_REVIEW), got

    def test_another_branch_s_review_on_another_base_never_reads_as_base_moved(self, tmp_path):
        # The store is clone-wide: a sibling reviewed against an older base must
        # not tell this branch, which has no boundary review, that its base moved.
        repo = _repo(tmp_path)
        _git(repo, "checkout", "-q", "-b", "old-sibling", "main")
        _commit(repo, "src/s.py", "s = 1\n", "sibling work")
        _frontier_fact(repo)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "src/up.py", "u = 1\n", "upstream")
        _git(repo, "checkout", "-q", "feat/bc")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_NO_BOUNDARY_REVIEW), got

    def test_a_sibling_lineage_s_newer_fact_is_skipped_not_taken(self, tmp_path):
        repo = _repo(tmp_path)
        fid = _frontier_fact(repo)
        _git(repo, "checkout", "-q", "-b", "sibling")
        _commit(repo, "src/s.py", "s = 1\n", "sibling work")
        _frontier_fact(repo)  # newer, same base, not an ancestor of feat/bc
        _git(repo, "checkout", "-q", "feat/bc")
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = _frontier(repo)
        assert (got["status"], got["fact_id"]) == ("bounded", fid), got

    def test_condition_4_head_already_reviewed_declines(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_HEAD_REVIEWED), got

    def test_condition_5_a_blocker_at_the_frontier_declines(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo, findings=[_blocker()])
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_PATH_NOT_CLEAN), got

    def test_condition_5_a_resolved_blocker_does_not_decline(self, tmp_path):
        repo = _repo(tmp_path)
        fid = _frontier_fact(repo, findings=[_blocker()])
        res = evidence.append_fact(
            repo, "resolution", "res-bc-0001",
            {"finding": {"review_id": fid, "fid": "R-1"}, "disposition": "fixed"},
        )
        assert res["status"] == "appended", res
        _commit(repo, "src/c.py", "c = 1\n", "c")
        assert _frontier(repo)["fact_id"] == fid

    def test_a_release_batch_review_is_never_the_frontier(self, tmp_path):
        # It rated the base's merges, not this branch, and is never an edge; the
        # read sort already skipped it, and the frontier walks the same reviews.
        repo = _repo(tmp_path)
        fid = _frontier_fact(repo)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        _frontier_fact(repo, extra={"span": coverage_algebra.RELEASE_SPAN})
        _commit(repo, "src/d.py", "d = 1\n", "d")
        assert _frontier(repo)["fact_id"] == fid

    def test_a_blocked_newest_review_forces_full_not_an_older_frontier(self, tmp_path):
        # Falling back to the older clean review would bound the interval
        # around the newer one's blocker; only a full span may do that.
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        _frontier_fact(repo, findings=[_blocker()])
        _commit(repo, "src/d.py", "d = 1\n", "d")
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_PATH_NOT_CLEAN), got

    def test_an_unusable_store_falls_back_to_full_as_unreadable(self, tmp_path):
        # A clone shared by worktrees on different plugin builds can hold a
        # newer-schema fact; every dispatch there must fall back, not raise.
        repo = _repo(tmp_path)
        for read in (
            {"status": "error", "reason": "store corrupt"},
            {"status": "ok", "facts": [], "schema_ahead": [{"schema": 99}]},
        ):
            got = gates.boundary_frontier(repo, read=read)
            assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_UNREADABLE), got
            assert "could not be read" in got["reason"]

    def test_an_unresolvable_merge_base_falls_back_to_full_as_unreadable(self, tmp_path, monkeypatch):
        # Injected: a repo whose base cannot resolve falls back to another
        # base rather than failing, so no fixture reaches this branch honestly.
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        from lib import coverage

        monkeypatch.setattr(coverage, "resolve_merge_base_tree",
                            lambda _p: {"status": "error", "step": "merge-base", "reason": "no base"})
        got = _frontier(repo)
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_UNREADABLE), got
        assert "no base" in got["reason"]

    def test_an_unresolvable_recorded_base_is_unreadable_not_base_moved(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        facts = copy.deepcopy(evidence.read_facts(repo)["facts"])
        facts[-1]["body"]["base_reviewed"] = "f" * 40  # a commit git does not hold
        _commit(repo, "src/c.py", "c = 1\n", "c")
        got = gates.boundary_frontier(repo, read={"status": "ok", "facts": facts})
        assert (got["status"], got["code"]) == ("full", gates.SPAN_FULL_UNREADABLE), got

    def test_a_bounded_review_is_itself_a_frontier_for_the_next_repeat(self, tmp_path):
        # Its base_tree is the earlier frontier, not the merge-base: condition 2
        # reads the bundle base it records (`base_reviewed`).
        repo = _repo(tmp_path)
        _frontier_fact(repo)
        t1 = _tree(repo)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        fid = _fact(repo, t1, _tree(repo), head_commit=_git(repo, "rev-parse", "HEAD"),
                    base_reviewed=_merge_base(repo),
                    extra={"span": "bounded", "bounded_from": "rev-x"})
        _commit(repo, "src/d.py", "d = 1\n", "d")
        got = _frontier(repo)
        assert (got["status"], got["fact_id"]) == ("bounded", fid), got


# ---------------------------------------------------------------------------
# The dispatch
# ---------------------------------------------------------------------------


def _manifest(repo: Path) -> dict:
    return json.loads((repo / ".prawduct" / ".critic-partials" / "manifest.json").read_text())


def _abandon(repo: Path) -> None:
    proc = run_hook(
        "critic-end", cwd=repo, env={**_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stderr


def _consolidate(repo: Path) -> None:
    manifest = _manifest(repo)
    partial = {
        "role": "reviewer", "goals": "1-7", "dispatch_id": manifest["id"],
        "commit_reviewed": manifest["commit_reviewed"], "model": "opus",
        "duration_seconds": 60, "findings": [], "summary": "clean",
    }
    path = Path(manifest["rendezvous"]["reviewer"]["partial"])
    if not path.is_absolute():
        path = repo / path
    path.write_text(json.dumps(partial))
    proc = run_hook(
        "critic-consolidate", cwd=repo, env={**_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr


def _bounded_repo(tmp_path: Path) -> "tuple[Path, str, str]":
    """A frontier that recorded what it read, as a review from this code does;
    one from before the read record makes the next repeat read the whole
    bundle (`TestNarrowedRepeat`)."""
    repo = _repo(tmp_path)
    fid = _rated(repo, full=["src/b.py"])
    t1 = _tree(repo)
    _commit(repo, "src/c.py", "c = 1\n", "c")
    return repo, fid, t1


class TestBoundedDispatch:
    def test_the_interval_is_frontier_to_head_and_the_record_says_so(self, tmp_path):
        repo, fid, t1 = _bounded_repo(tmp_path)
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert (m["span"], m["bounded_from"], m["span_reason"]) == ("bounded", fid, None)
        assert (m["base_tree"], m["head_tree"]) == (t1, _tree(repo))
        assert m["base_commit"] == _git(repo, "rev-parse", "HEAD~1")
        assert m["base_reviewed"] == _merge_base(repo)
        assert m["stage"] == "boundary"
        assert m["files_changed"] == ["src/c.py"]
        assert m["files_reviewed"] == ["src/c.py"]
        # The rest of the bundle is read, not rated — and not handed over as
        # oracle, from which the boundary stage rates a record that ships.
        assert m["files_context"] == ["docs/notes.md", "src/b.py"]
        assert not {"docs/notes.md", "src/b.py"} & set(m["files_oracle"])
        assert m["signals"].endswith(f" · Span: bounded from {fid}")
        assert any(fid in n and "bounded" in n for n in result["notes"]), result["notes"]

    def test_the_machine_relays_grade_the_bundle_as_a_full_span_would(self, tmp_path):
        repo = _repo(tmp_path)
        _commit(repo, "myapp/__init__.py", "", "the package")
        _commit(repo, "tests/conftest.py", "import myapp\n", "a wide test import")
        _rated(repo, full=["src/b.py", "myapp/__init__.py", "tests/conftest.py"])
        _commit(repo, "src/c.py", "c = 1\n", "c")
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        bounded = _manifest(repo)
        assert bounded["span"] == "bounded"
        _abandon(repo)
        full = cc.begin_review(
            repo, "cumulative", chosen_by=critic_mode.FULL_SPAN_RATIONALE, force=True
        )
        assert full["status"] == "ok", full
        whole = _manifest(repo)
        assert whole["span"] == "full"
        # A file changed before the frontier is still checked.
        assert "tests/conftest.py" not in bounded["files_changed"]
        [found] = bounded["record_lint"]["findings"]
        assert (found["check"], found["path"]) == ("test-scope-conftest", "tests/conftest.py")
        assert bounded["record_lint"] == whole["record_lint"]
        assert bounded["chunks_proposed"] == whole["chunks_proposed"] == ["01", "02"]

    def test_the_roster_comes_from_the_delta(self, tmp_path, monkeypatch):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        seen = []
        real = cc._derive_roster

        def spy(mode_token, files_changed, prawduct_dir, **kwargs):
            seen.append(list(files_changed))
            return real(mode_token, files_changed, prawduct_dir, **kwargs)

        monkeypatch.setattr(cc, "_derive_roster", spy)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        assert seen == [["src/c.py"]]

    def test_the_full_override_dispatches_the_whole_bundle_and_says_why(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        result = cc.begin_review(
            repo, "cumulative", chosen_by=critic_mode.FULL_SPAN_RATIONALE, force=True
        )
        m = _manifest(repo)
        assert (m["span"], m["bounded_from"], m["span_reason"]) == (
            "full", None, gates.SPAN_FULL_OVERRIDE
        )
        assert m["base_tree"] == _tree(repo, _merge_base(repo))
        assert m["files_context"] == []
        assert m["signals"].endswith(" · Span: full")
        assert any("full" in n and "override" in n for n in result["notes"]), result["notes"]

    def test_a_declined_frontier_dispatches_full_with_its_reason(self, tmp_path):
        repo = _repo(tmp_path)
        _frontier_fact(repo, findings=[_blocker()])
        _commit(repo, "src/c.py", "c = 1\n", "c")
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_PATH_NOT_CLEAN)
        assert m["base_tree"] == _tree(repo, _merge_base(repo))
        reason = _frontier(repo)["reason"]
        assert any(reason in n for n in result["notes"]), result["notes"]

    def test_other_modes_carry_no_span(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        (repo / "src/c.py").write_text("c = 2\n")
        assert cc.begin_review(repo, "chunk", chosen_by="rule-4", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert (m.get("span"), m.get("bounded_from"), m.get("span_reason")) == (None, None, None)
        assert "files_context" not in m and "Span:" not in m["signals"]


class TestTheRecordAndTheGate:
    def test_a_bounded_fact_composes_to_a_passing_pr_gate(self, tmp_path):
        repo, fid, _t1 = _bounded_repo(tmp_path)
        assert gates.check_cumulative_critic(repo) != 0  # the delta is unreviewed
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        _consolidate(repo)
        facts = [f for f in evidence.read_facts(repo)["facts"] if f.get("kind") == "review"]
        body = facts[-1]["body"]
        assert (body["span"], body["bounded_from"], body["span_reason"]) == ("bounded", fid, None)
        cache = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())
        assert (cache["span"], cache["bounded_from"]) == ("bounded", fid)
        ledger = repo / ".prawduct" / ".governance-ledger.jsonl"
        events = [json.loads(line) for line in ledger.read_text().splitlines()]
        (event,) = [e for e in events if e.get("event") == "review.critic"]
        assert (event["review"]["span"], event["review"]["bounded_from"]) == ("bounded", fid)
        assert gates.check_cumulative_critic(repo) == 0

    def test_a_full_fact_records_its_span_and_reason(self, tmp_path):
        repo = _repo(tmp_path)
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        _consolidate(repo)
        body = [f for f in evidence.read_facts(repo)["facts"] if f.get("kind") == "review"][-1]["body"]
        assert (body["span"], body["bounded_from"], body["span_reason"]) == (
            "full", None, gates.SPAN_FULL_NO_BOUNDARY_REVIEW
        )
        # The reason reaches the ledger, which `review-stats`'s `by_span` counts.
        ledger = repo / ".prawduct" / ".governance-ledger.jsonl"
        (event,) = [json.loads(ln) for ln in ledger.read_text().splitlines()
                    if json.loads(ln).get("event") == "review.critic"]
        assert event["review"]["span_reason"] == gates.SPAN_FULL_NO_BOUNDARY_REVIEW


class TestManifestValidation:
    def _valid(self, tmp_path) -> dict:
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        return _manifest(repo)

    def test_the_derived_manifest_validates(self, tmp_path):
        assert cc.validate_manifest(self._valid(tmp_path)) == (True, "")

    def test_an_unknown_span_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        m["span"] = "partial"
        ok, reason = cc.validate_manifest(m)
        assert not ok and "span" in reason

    def test_a_malformed_context_set_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        m["files_context"] = ["ok.py", ""]
        ok, reason = cc.validate_manifest(m)
        assert not ok and "files_context" in reason

    def test_bounded_without_its_frontier_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        m["bounded_from"] = None
        ok, reason = cc.validate_manifest(m)
        assert not ok and "bounded_from" in reason

    def test_a_manifest_from_before_the_fields_still_validates(self, tmp_path):
        m = self._valid(tmp_path)
        for key in ("span", "bounded_from", "span_reason", "files_context"):
            m.pop(key)
        assert cc.validate_manifest(m) == (True, "")


# ---------------------------------------------------------------------------
# The override token
# ---------------------------------------------------------------------------


class TestFullToken:
    def test_cumulative_full_is_explicit_and_says_full(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        assert critic_mode.infer_mode(repo, "cumulative full") == (
            "cumulative", critic_mode.FULL_SPAN_RATIONALE
        )

    def test_full_alone_means_a_full_cumulative(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        assert critic_mode.infer_mode(repo, "full") == (
            "cumulative", critic_mode.FULL_SPAN_RATIONALE
        )

    def test_plain_cumulative_is_unchanged(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        assert critic_mode.infer_mode(repo, "cumulative") == ("cumulative", "explicit-args")


# ---------------------------------------------------------------------------
# The protocol names what the code renders
# ---------------------------------------------------------------------------


class TestProtocolAgreesWithCode:
    """The reviewer meets the span through the `Signals:` line (code) and the
    protocol's `cumulative` bullet (prose); the operator meets the override
    through the skill and `review-cycle.md`. Each pair is pinned both ways."""

    def _bullet(self) -> str:
        text = (ROOT / "skills" / "critic" / "review-protocol.md").read_text(encoding="utf-8")
        (line,) = [ln for ln in text.splitlines() if ln.startswith("- **`cumulative`**")]
        return line

    def test_the_cumulative_bullet_reads_the_rendered_span(self):
        rendered = cc.signals_line({"stage": "boundary", "span": cc.SPAN_BOUNDED, "bounded_from": "<id>"})
        assert rendered.endswith(" · Span: bounded from <id>")
        assert "`Span: bounded from <id>`" in self._bullet()

    def test_the_cumulative_bullet_names_the_kept_relays_and_the_rule_has_one_home(self):
        bullet = self._bullet()
        assert "`files_context`" in bullet
        assert "Record-lint" in bullet and "`test-status`" in bullet
        text = (ROOT / "skills" / "critic" / "review-protocol.md").read_text(encoding="utf-8")
        (home,) = [ln for ln in text.splitlines() if ln.startswith("**Subject and oracle")]
        # Relational, not absolute: a context file is not rated on its own merits,
        # but a description there the subject made false is the subject's finding.
        assert "never rated on its own merits" in home
        assert "a finding about the subject file" in home

    def test_the_override_is_spelled_as_the_code_answers_it(self):
        cycle = (ROOT / "skills" / "critic" / "review-cycle.md").read_text(encoding="utf-8")
        skill = (ROOT / "skills" / "critic" / "SKILL.md").read_text(encoding="utf-8")
        assert f"`{critic_mode.FULL_SPAN_RATIONALE}`" in cycle
        assert f"cumulative {critic_mode.FULL_SPAN_TOKEN}" in cycle
        assert f"cumulative [{critic_mode.FULL_SPAN_TOKEN}]" in skill


class TestAStaticContentBranchDispatchesOneReviewer:
    """#1239's acceptance, through `begin_review`: a boundary review of a
    branch made of declared static content dispatches one reviewer, and the
    same branch undeclared dispatches the coordinator."""

    def _branch(self, tmp_path: Path, declare: str) -> Path:
        """``declare`` is where the declaration lives: ``"base"`` (the
        integration branch, merged in), ``"branch"`` (this branch only) or
        ``""`` (nowhere)."""
        repo = _repo(tmp_path)
        state = "project_name: t\nrisk_surfaces:\n  - untouched/by/this/test/\n"
        declared = state + "static_content_prefixes:\n  - design/\n"
        if declare == "base":
            _git(repo, "checkout", "-q", "main")
            _commit(repo, ".prawduct/project-state.yaml", declared, "declare")
            _git(repo, "checkout", "-q", "feat/bc")
            _git(repo, "merge", "-q", "--no-edit", "main")
        else:
            _commit(repo, ".prawduct/project-state.yaml",
                    declared if declare == "branch" else state, "state")
        for i in range(cc.COORDINATOR_JUDGEABLE_THRESHOLD + 1):
            _commit(repo, f"design/page-{i:02d}.html", f"<p>{i}</p>\n", f"page {i}")
        return repo

    def test_declared_it_is_single_pass(self, tmp_path):
        repo = self._branch(tmp_path, declare="base")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        m = _manifest(repo)
        assert m["roster"] == list(cc.SINGLE_PASS_ROSTER), m["roster_chosen_by"]
        assert "declared static, not counted" in m["roster_chosen_by"]
        assert m["head_tree"] == _tree(repo)

    def test_undeclared_it_is_the_coordinator(self, tmp_path):
        repo = self._branch(tmp_path, declare="")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        m = _manifest(repo)
        assert m["roster"] == list(cc.COORDINATOR_ROSTER), m["roster_chosen_by"]

    def test_a_declaration_only_this_branch_carries_buys_nothing(self, tmp_path):
        """The branch that adds the declaration takes the full roster for its
        own boundary review: a governance change cannot supply its own
        authority."""
        repo = self._branch(tmp_path, declare="branch")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        m = _manifest(repo)
        assert m["roster"] == list(cc.COORDINATOR_ROSTER), m["roster_chosen_by"]
        assert "not yet on the integration branch" in m["roster_chosen_by"]


# ---------------------------------------------------------------------------
# The read record and the sort (#1355): what each boundary review rated, and
# how a repeat cumulative's bundle sorts by it. Nothing here changes what a
# review reads.
# ---------------------------------------------------------------------------


def _rated(repo: Path, *, full: "list[str]", blocking: "list[str] | None" = None,
           **kwargs) -> str:
    """A boundary review of merge-base → HEAD that records what it rated."""
    extra = {gates.READ_FULL_KEY: full, gates.READ_BLOCKING_KEY: blocking or []}
    extra.update(kwargs.pop("extra", {}))
    return _frontier_fact(repo, extra=extra, **kwargs)


def _sort(repo: Path) -> dict:
    got = gates.read_sort(repo, _tree(repo))
    assert got["status"] == gates.READ_SORT_OK, got
    return got["sort"]


def _classes(never=(), changed=(), unchanged=()) -> dict:
    return {gates.READ_NEVER: list(never), gates.READ_CHANGED: list(changed),
            gates.READ_UNCHANGED: list(unchanged)}


def _three_files(tmp_path: Path) -> Path:
    """feat/bc carrying src/b.py, src/c.py and src/d.py, all rated on every goal."""
    repo = _repo(tmp_path)
    _commit(repo, "src/c.py", "c = 1\n", "c")
    _commit(repo, "src/d.py", "d = 1\n", "d")
    _rated(repo, full=["src/b.py", "src/c.py", "src/d.py"])
    return repo


class TestReadSort:
    def test_each_class_and_only_judgeable_files(self, tmp_path):
        repo = _three_files(tmp_path)
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        _commit(repo, "src/e.py", "e = 1\n", "add e")
        _commit(repo, "docs/notes.md", "# Notes, more\n", "a record")  # not judgeable
        assert _sort(repo) == _classes(
            never=["src/e.py"], changed=["src/c.py"], unchanged=["src/b.py", "src/d.py"]
        )

    def test_a_renamed_file_is_a_new_path_and_never_read(self, tmp_path):
        repo = _three_files(tmp_path)
        _git(repo, "mv", "src/d.py", "src/d2.py")
        _git(repo, "commit", "-q", "-m", "rename")
        assert _sort(repo) == _classes(never=["src/d2.py"], unchanged=["src/b.py", "src/c.py"])

    def test_a_file_changed_and_changed_back_is_unchanged(self, tmp_path):
        repo = _three_files(tmp_path)
        _commit(repo, "src/c.py", "c = 2\n", "change c")
        _commit(repo, "src/c.py", "c = 1\n", "change it back")
        assert _sort(repo) == _classes(unchanged=["src/b.py", "src/c.py", "src/d.py"])

    def test_a_blocking_only_pass_rates_the_bytes_it_read(self, tmp_path):
        repo = _three_files(tmp_path)
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        _rated(repo, full=[], blocking=["src/c.py"])
        assert _sort(repo) == _classes(unchanged=["src/b.py", "src/c.py", "src/d.py"])
        _commit(repo, "src/c.py", "c = 3\n", "fix c again")
        assert _sort(repo) == _classes(changed=["src/c.py"], unchanged=["src/b.py", "src/d.py"])

    def test_a_blocking_only_pass_alone_is_not_a_full_read(self, tmp_path):
        repo = _repo(tmp_path)
        _rated(repo, full=[], blocking=["src/b.py"])
        assert _sort(repo) == _classes(never=["src/b.py"])

    def test_a_fact_without_the_keys_records_nothing_as_read(self, tmp_path):
        # Its `files_reviewed` names every file; trusting it would read them all
        # as unchanged.
        (tmp_path / "older").mkdir()
        older = _repo(tmp_path / "older")
        _commit(older, "src/c.py", "c = 1\n", "c")
        _frontier_fact(older)  # written as a fact from before the keys
        assert _sort(older) == _classes(never=["src/b.py", "src/c.py"])

    def test_a_sibling_branch_s_review_of_the_same_bytes_never_counts(self, tmp_path):
        repo = _repo(tmp_path)
        _rated(repo, full=["src/b.py"])
        _git(repo, "checkout", "-q", "-b", "feat/sibling")
        _commit(repo, "src/c.py", "c = 1\n", "c on the sibling")
        _rated(repo, full=["src/b.py", "src/c.py"])
        _git(repo, "checkout", "-q", "feat/bc")
        _commit(repo, "src/c.py", "c = 1\n", "the same bytes here")
        assert _sort(repo) == _classes(never=["src/c.py"], unchanged=["src/b.py"])

    def test_a_release_batch_review_never_counts(self, tmp_path):
        repo = _repo(tmp_path)
        _rated(repo, full=["src/b.py"], extra={"span": "release"})
        assert gates.read_sort(repo, _tree(repo))["status"] == gates.READ_SORT_FIRST

    def test_a_judgeable_record_is_never_sorted(self, tmp_path):
        # Judgeable (not markdown) but a record, so no review rates it and no read
        # record can name it: sorted, it would stay never read and send every
        # repeat on this branch to the full span.
        repo = _three_files(tmp_path)
        record = ".claude/rules/learnings/index.json"
        assert coverage_algebra.is_judgeable_path(record)
        assert not coverage_algebra.is_review_subject(record)
        _commit(repo, record, "{}\n", "a record")
        assert _sort(repo) == _classes(unchanged=["src/b.py", "src/c.py", "src/d.py"])

    def test_a_rating_never_vouches_for_bytes_its_own_blocker_failed(self, tmp_path):
        # A fix reverted after its resolution was recorded puts back the bytes the
        # review failed. The rating still names them; it must not vouch for them.
        repo = _repo(tmp_path)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        _rated(repo, full=["src/b.py", "src/c.py"], findings=[_finding("blocking", "src/c.py:1")])
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        _commit(repo, "src/c.py", "c = 1\n", "revert the fix")
        assert _sort(repo) == _classes(changed=["src/c.py"], unchanged=["src/b.py"])

    def test_an_inner_stage_review_never_counts(self, tmp_path):
        repo = _repo(tmp_path)
        _rated(repo, full=["src/b.py"], mode=CHUNK, stage="inner")
        assert gates.read_sort(repo, _tree(repo))["status"] == gates.READ_SORT_FIRST

    def test_a_tree_git_cannot_diff_leaves_its_files_never_read(self, tmp_path):
        repo = _repo(tmp_path)
        _rated(repo, full=["src/b.py"])
        facts = copy.deepcopy(evidence.read_facts(repo)["facts"])
        facts[-1]["body"]["head_tree"] = "f" * 40  # a tree git does not hold
        got = gates.read_sort(repo, _tree(repo), read={"status": "ok", "facts": facts})
        assert got["sort"] == _classes(never=["src/b.py"]), got

    def test_a_read_survives_a_base_advance(self, tmp_path):
        repo = _three_files(tmp_path)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, "src/a.py", "a = 2\n", "the base moves")
        _git(repo, "checkout", "-q", "feat/bc")
        _git(repo, "merge", "-q", "--no-edit", "main")
        assert _sort(repo) == _classes(unchanged=["src/b.py", "src/c.py", "src/d.py"])

    def test_no_boundary_review_is_a_first_review(self, tmp_path):
        repo = _repo(tmp_path)
        assert gates.read_sort(repo, _tree(repo)) == {"status": gates.READ_SORT_FIRST}

    def test_an_unusable_store_gives_no_sort(self, tmp_path):
        repo = _repo(tmp_path)
        for read in (
            {"status": "error", "reason": "store corrupt"},
            {"status": "ok", "facts": [], "schema_ahead": [{"schema": 99}]},
        ):
            got = gates.read_sort(repo, _tree(repo), read=read)
            assert got["status"] == gates.READ_SORT_UNAVAILABLE and "could not be read" in got["reason"]

    def test_another_worktree_of_the_clone_reaches_the_same_answer(self, tmp_path):
        repo = _three_files(tmp_path)
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        other = tmp_path / "other"
        _git(repo, "worktree", "add", "-q", "-b", "feat/bc-other", str(other), "HEAD")
        assert gates.read_sort(other, _tree(other)) == gates.read_sort(repo, _tree(repo))
        assert _sort(other) == _classes(changed=["src/c.py"], unchanged=["src/b.py", "src/d.py"])


def _reviewed_then_fixed(tmp_path: Path) -> Path:
    """feat/bc reviewed by a real cumulative (so its fact carries the read record),
    then one commit that fixes src/c.py and adds src/e.py."""
    repo = _repo(tmp_path)
    _commit(repo, "src/c.py", "c = 1\n", "c")
    assert cc.begin_review(
        repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
    )["status"] == "ok"
    _consolidate(repo)
    (repo / "src" / "c.py").write_text("c = 2\n")
    _commit(repo, "src/e.py", "e = 1\n", "fix c, add e")
    return repo


class TestReadRecordOnDispatch:
    def test_a_first_cumulative_records_what_it_rates_and_no_sort(self, tmp_path):
        repo = _repo(tmp_path)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        m = _manifest(repo)
        assert m[gates.READ_FULL_KEY] == ["src/b.py", "src/c.py"]
        assert m[gates.READ_BLOCKING_KEY] == []
        assert gates.READ_SORT_KEY not in m
        _consolidate(repo)
        body = [f for f in evidence.read_facts(repo)["facts"] if f.get("kind") == "review"][-1]["body"]
        assert (body[gates.READ_FULL_KEY], body[gates.READ_BLOCKING_KEY]) == (["src/b.py", "src/c.py"], [])
        assert gates.READ_SORT_KEY not in body

    def test_a_repeat_sorts_the_fix_and_reads_what_it_read_before(self, tmp_path, monkeypatch):
        # The fixed file is changed, the added one never read, the rest
        # unchanged. The reviewer's subject, oracle and context sets are what a
        # dispatch without the sort gives; what the sort moves is the rigor,
        # recorded as what was read in full and what for BLOCKING only.
        repo = _reviewed_then_fixed(tmp_path)
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert m[gates.READ_SORT_KEY] == _classes(
            never=["src/e.py"], changed=["src/c.py"], unchanged=["src/b.py"]
        )
        assert any("1 never read" in n and "1 changed since rated" in n
                   and "1 unchanged since rated" in n for n in result["notes"]), result["notes"]
        _abandon(repo)
        monkeypatch.setattr(gates, "read_sort", lambda *_a, **_k: {
            "status": gates.READ_SORT_UNAVAILABLE, "reason": "switched off for the comparison"})
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        without = _manifest(repo)
        assert gates.READ_SORT_KEY not in without
        for key in ("span", "base_tree", "files_reviewed", "files_oracle", "files_context",
                    "roster"):
            assert m[key] == without[key], key
        assert without[gates.READ_FULL_KEY] == ["src/c.py", "src/e.py"]  # the bounded subject
        assert (m[gates.READ_FULL_KEY], m[gates.READ_BLOCKING_KEY]) == (["src/e.py"], ["src/c.py"])

    def test_the_sort_reaches_the_fact_the_cache_and_the_ledger(self, tmp_path):
        repo = _reviewed_then_fixed(tmp_path)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        _consolidate(repo)
        want = _classes(never=["src/e.py"], changed=["src/c.py"], unchanged=["src/b.py"])
        body = [f for f in evidence.read_facts(repo)["facts"] if f.get("kind") == "review"][-1]["body"]
        assert body[gates.READ_SORT_KEY] == want
        cache = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())
        assert cache[gates.READ_SORT_KEY] == want
        ledger = repo / ".prawduct" / ".governance-ledger.jsonl"
        events = [json.loads(ln) for ln in ledger.read_text().splitlines()]
        assert [e["review"].get(gates.READ_SORT_KEY) for e in events
                if e.get("event") == "review.critic"] == [None, want]

    def test_an_underivable_sort_dispatches_as_today_and_says_so(self, tmp_path, monkeypatch):
        repo = _reviewed_then_fixed(tmp_path)
        monkeypatch.setattr(gates, "read_sort", lambda *_a, **_k: {
            "status": gates.READ_SORT_UNAVAILABLE, "reason": "the store could not be read (x)"})
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        assert gates.READ_SORT_KEY not in _manifest(repo)
        assert any("no read sort" in n and "(x)" in n for n in result["notes"]), result["notes"]

    def test_inner_stage_modes_record_no_reads(self, tmp_path):
        repo, _fid, _t1 = _bounded_repo(tmp_path)
        (repo / "src/c.py").write_text("c = 2\n")
        assert cc.begin_review(repo, "chunk", chosen_by="rule-4", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert not {gates.READ_FULL_KEY, gates.READ_BLOCKING_KEY, gates.READ_SORT_KEY} & set(m)


class TestReadRecordValidation:
    def _valid(self, tmp_path) -> dict:
        repo = _reviewed_then_fixed(tmp_path)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert cc.validate_manifest(m) == (True, "")
        return m

    def test_malformed_records_are_refused(self, tmp_path):
        m = self._valid(tmp_path)
        bad = [
            {gates.READ_FULL_KEY: "src/c.py"},
            {gates.READ_BLOCKING_KEY: [""]},
            {gates.READ_FULL_KEY: ["src/c.py"], gates.READ_BLOCKING_KEY: ["src/c.py"]},
            {gates.READ_SORT_KEY: {"never_read": []}},
            {gates.READ_SORT_KEY: {**_classes(), "extra": []}},
            {gates.READ_SORT_KEY: _classes(never=["a.py"], changed=["a.py"])},
            {gates.READ_SORT_KEY: ["src/c.py"]},
        ]
        for patch in bad:
            ok, reason = cc.validate_manifest({**m, **patch})
            assert not ok and reason, patch

    def test_a_record_on_an_inner_stage_manifest_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        ok, reason = cc.validate_manifest({**m, "mode": CHUNK, "stage": "inner"})
        assert not ok and "boundary" in reason, reason

    def test_a_manifest_without_the_keys_still_validates(self, tmp_path):
        m = self._valid(tmp_path)
        for key in (gates.READ_FULL_KEY, gates.READ_BLOCKING_KEY, gates.READ_SORT_KEY,
                    cc.FILES_BLOCKING_ONLY_KEY, cc.FILES_SHAPE_REOPENED_KEY):
            m.pop(key, None)
        assert cc.validate_manifest(m) == (True, "")


# ---------------------------------------------------------------------------
# A bounded repeat reads a changed file for BLOCKING only and a new file in
# full (decision 5): the subject is still the delta, so the coverage edge is
# unchanged, and what moves is the rigor per file and the roster.
# ---------------------------------------------------------------------------


def _consolidate_with(repo: Path, findings: "list[dict]", observations: "list[dict] | None" = None) -> dict:
    """Consolidate the live dispatch with one partial carrying ``findings``, and
    return the fact it appends."""
    manifest = _manifest(repo)
    partial = {
        "role": "reviewer", "goals": "1-7", "dispatch_id": manifest["id"],
        "commit_reviewed": manifest["commit_reviewed"], "model": "opus",
        "duration_seconds": 60, "findings": findings, "summary": "reviewed",
        "observations": observations or [],
    }
    path = Path(manifest["rendezvous"]["reviewer"]["partial"])
    if not path.is_absolute():
        path = repo / path
    path.write_text(json.dumps(partial))
    proc = run_hook(
        "critic-consolidate", cwd=repo, env={**_env(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT)},
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return [f for f in evidence.read_facts(repo)["facts"] if f.get("kind") == "review"][-1]


def _finding(severity: str, *files: str, name: str = "a name") -> dict:
    return {"name": name, "goal": "6", "severity": severity,
            "recommendation": "rename it", "files": list(files)}


def _reviewed_then_two_fixes(tmp_path: Path, *, add: "str | None" = None) -> Path:
    """feat/bc reviewed by a real cumulative over src/b.py and src/c.py, then one
    commit fixing both (two warnings' fixes), optionally adding a new file."""
    repo = _repo(tmp_path)
    _commit(repo, "src/c.py", "c = 1\n", "c")
    assert cc.begin_review(
        repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
    )["status"] == "ok"
    _consolidate(repo)
    (repo / "src" / "b.py").write_text("b = 2\n")
    if add:
        (repo / add).parent.mkdir(parents=True, exist_ok=True)
        (repo / add).write_text("new = 1\n")
    _commit(repo, "src/c.py", "c = 2\n", "fix two warnings")
    return repo


class TestNarrowedRepeat:
    def test_two_fixed_warnings_get_a_single_blocking_only_pass_and_the_gate_passes(self, tmp_path):
        # The acceptance criterion's first half.
        repo = _reviewed_then_two_fixes(tmp_path)
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert m["span"] == "bounded"
        assert m["files_reviewed"] == ["src/b.py", "src/c.py"]  # the subject is still the delta
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["src/b.py", "src/c.py"]
        assert m[cc.FILES_SHAPE_REOPENED_KEY] == []
        assert (m[gates.READ_FULL_KEY], m[gates.READ_BLOCKING_KEY]) == ([], ["src/b.py", "src/c.py"])
        assert m["roster"] == list(cc.SINGLE_PASS_ROSTER)
        directives = cc.dispatch_directives(m, [])
        assert directives == [cc.narrowed_cumulative_directive(["src/b.py", "src/c.py"], [])]
        assert any("0 file(s) in full" in n and "2 for BLOCKING only" in n
                   and "cumulative full" in n for n in result["notes"]), result["notes"]
        fact = _consolidate_with(repo, [_finding("warning", "src/b.py:3")])
        body = fact["body"]
        assert body["findings"] == []
        assert [o["title"] for o in body["observations"]] == ["a name"]
        assert body[cc.FINDINGS_NARROWED_KEY] == 1
        assert body[gates.READ_BLOCKING_KEY] == ["src/b.py", "src/c.py"]
        assert gates.check_cumulative_critic(repo) == 0

    def test_a_new_file_brings_the_full_read_back_for_that_file_alone(self, tmp_path, monkeypatch):
        # The acceptance criterion's second half: and only the new file counts
        # toward the roster.
        repo = _reviewed_then_two_fixes(tmp_path, add="src/e.py")
        seen = []
        real = cc._derive_roster

        def spy(mode_token, files_changed, prawduct_dir, **kwargs):
            seen.append(list(files_changed))
            return real(mode_token, files_changed, prawduct_dir, **kwargs)

        monkeypatch.setattr(cc, "_derive_roster", spy)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["src/b.py", "src/c.py"]
        assert (m[gates.READ_FULL_KEY], m[gates.READ_BLOCKING_KEY]) == (["src/e.py"], ["src/b.py", "src/c.py"])
        assert [coverage_algebra.judgeable_files(files) for files in seen] == [["src/e.py"]]
        assert "2 file(s) read for BLOCKING only, not counted" in m["roster_chosen_by"]

    def test_with_no_never_read_file_a_coordinator_sized_delta_is_one_pass(self, tmp_path):
        # Red against develop: there, twelve judgeable files buy the coordinator.
        repo = _repo(tmp_path)
        names = [f"src/m{i:02d}.py" for i in range(cc.COORDINATOR_JUDGEABLE_THRESHOLD)]
        for n in names:
            (repo / n).write_text("x = 1\n")
        _commit(repo, "src/b.py", "b = 1\n", "twelve modules")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        assert _manifest(repo)["roster"] == list(cc.COORDINATOR_ROSTER)
        _abandon(repo)
        _rated(repo, full=["src/b.py", *names])
        for n in names:
            (repo / n).write_text("x = 2\n")
        _commit(repo, "src/b.py", "b = 2\n", "fix them all")
        result = cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert m["roster"] == list(cc.SINGLE_PASS_ROSTER), m["roster_chosen_by"]
        assert len(m[cc.FILES_BLOCKING_ONLY_KEY]) == len(names) + 1

    def test_a_three_reviewer_narrowed_repeat_hands_its_rule_through_the_manifest(self, tmp_path):
        # Twelve new files buy the coordinator; with no reviewer model the three
        # reviewers read the manifest, never the fork's printed directives.
        repo = _reviewed_then_two_fixes(tmp_path)
        names = [f"src/n{i:02d}.py" for i in range(cc.COORDINATOR_JUDGEABLE_THRESHOLD)]
        for n in names:
            (repo / n).write_text("x = 1\n")
        _commit(repo, "src/b.py", "b = 3\n", "new modules")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True,
            session_model="claude-opus-4-8[1m]",
        )["status"] == "ok"
        m = _manifest(repo)
        assert (m["reviewer_model"], m["roster"]) == (None, list(cc.COORDINATOR_ROSTER))
        assert m["dispatch_directives"] == [
            cc.narrowed_cumulative_directive(m[cc.FILES_BLOCKING_ONLY_KEY], [])
        ]

    def test_a_risk_surface_or_a_dependency_manifest_reopens_shape(self, tmp_path):
        repo = _repo(tmp_path)
        _git(repo, "checkout", "-q", "main")
        _commit(repo, ".prawduct/project-state.yaml",
                "project_name: t\nrisk_surfaces:\n  - src/c.py\n", "declare a risk surface")
        _git(repo, "checkout", "-q", "feat/bc")
        _git(repo, "merge", "-q", "--no-edit", "main")
        _commit(repo, "src/c.py", "c = 1\n", "c")
        _commit(repo, "pyproject.toml", "[project]\nname = 't'\n", "a manifest")
        _rated(repo, full=["src/b.py", "src/c.py", "pyproject.toml"])
        (repo / "src" / "b.py").write_text("b = 2\n")
        (repo / "src" / "c.py").write_text("c = 2\n")
        _commit(repo, "pyproject.toml", "[project]\nname = 't'\ndependencies = ['x']\n", "fixes")
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["pyproject.toml", "src/b.py", "src/c.py"]
        assert m[cc.FILES_SHAPE_REOPENED_KEY] == ["pyproject.toml", "src/c.py"]
        # A reopened file buys no roster of its own.
        assert m["roster"] == list(cc.SINGLE_PASS_ROSTER), m["roster_chosen_by"]
        (directive,) = cc.dispatch_directives(m, [])
        assert "except of the change to pyproject.toml, src/c.py" in directive
        # A shape WARNING on a reopened file is still an observation.
        fact = _consolidate_with(repo, [_finding("warning", "src/c.py")])
        assert fact["body"]["findings"] == [] and fact["body"][cc.FINDINGS_NARROWED_KEY] == 1
        assert fact["body"][cc.FILES_SHAPE_REOPENED_KEY] == ["pyproject.toml", "src/c.py"]

    def test_an_unparseable_risk_declaration_reopens_every_file(self, tmp_path):
        repo = tmp_path / "r"
        (repo / ".prawduct").mkdir(parents=True)
        (repo / ".prawduct" / "project-state.yaml").write_text("risk_surfaces: [src/\n")
        sort = _classes(changed=["src/b.py"])
        assert cc.narrowed_subject(repo / ".prawduct", ["src/b.py"], sort) == (["src/b.py"], ["src/b.py"])

    def test_never_read_files_outside_the_delta_read_the_whole_bundle_once(self, tmp_path):
        # Right after this ships, the frontier is a fact without the keys: every
        # bundle file is never read, and a bounded subject would leave the ones
        # outside the delta unread. The next repeat is bounded and narrowed.
        repo = _repo(tmp_path)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        fid = _frontier_fact(repo)  # written as a fact from before the keys
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        result = cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_NEVER_READ)
        assert m["base_tree"] == _tree(repo, _merge_base(repo))
        assert cc.FILES_BLOCKING_ONLY_KEY not in m
        assert m[gates.READ_FULL_KEY] == ["src/b.py", "src/c.py"]
        assert any(fid in n and "src/b.py" in n and "never read" in n for n in result["notes"])
        _consolidate(repo)
        _commit(repo, "src/c.py", "c = 3\n", "fix c again")
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        again = _manifest(repo)
        assert (again["span"], again[cc.FILES_BLOCKING_ONLY_KEY]) == ("bounded", ["src/c.py"])

    def test_a_reverted_fix_outside_the_delta_reads_the_whole_bundle(self, tmp_path):
        # The review that failed src/c.py is the frontier and its blocker is
        # resolved; the revert puts its failed bytes back outside the delta since
        # it, where a bounded subject would never read them.
        repo = _repo(tmp_path)
        _commit(repo, "src/c.py", "c = 1\n", "c")
        assert cc.begin_review(
            repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        fact = _consolidate_with(repo, [_finding("blocking", "src/c.py")])
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        res = evidence.append_fact(
            repo, "resolution", "res-bc-revert",
            {"finding": {"review_id": fact["id"], "fid": fact["body"]["findings"][0]["fid"]},
             "disposition": "fixed"},
        )
        assert res["status"] == "appended", res
        _commit(repo, "src/c.py", "c = 1\n", "revert the fix")
        _commit(repo, "src/e.py", "e = 1\n", "and new work")
        assert _frontier(repo)["fact_id"] == fact["id"]
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_NEVER_READ)
        assert "src/c.py" in m["files_reviewed"]
        assert any("src/c.py" in n and "failed" in n for n in result["notes"]), result["notes"]

    def test_a_full_override_or_an_underivable_sort_narrows_nothing(self, tmp_path, monkeypatch):
        repo = _reviewed_then_two_fixes(tmp_path)
        assert cc.begin_review(
            repo, "cumulative", chosen_by=critic_mode.FULL_SPAN_RATIONALE, force=True
        )["status"] == "ok"
        m = _manifest(repo)
        assert cc.FILES_BLOCKING_ONLY_KEY not in m and m[gates.READ_BLOCKING_KEY] == []
        assert cc.dispatch_directives(m, []) == []
        _abandon(repo)
        monkeypatch.setattr(gates, "read_sort", lambda *_a, **_k: {
            "status": gates.READ_SORT_UNAVAILABLE, "reason": "x"})
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert m["span"] == "bounded" and cc.FILES_BLOCKING_ONLY_KEY not in m
        assert m[gates.READ_FULL_KEY] == ["src/b.py", "src/c.py"]

    def test_a_rated_observation_on_a_narrowed_file_is_not_counted_as_a_demotion(self, tmp_path):
        # At the boundary a WARNING-rated observation is promoted into findings;
        # on a narrowed file it stays where the reviewer put it, so the count is
        # only what consolidation had to demote.
        repo = _reviewed_then_two_fixes(tmp_path, add="src/e.py")
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        parked = {"name": "a name", "goal": "6", "recommendation": "rename it", "severity": "warning"}
        body = _consolidate_with(repo, [], [
            {**parked, "files": ["src/b.py"]}, {**parked, "name": "on e", "files": ["src/e.py"]},
        ])["body"]
        assert body[cc.FINDINGS_NARROWED_KEY] == 0
        assert [f["title"] for f in body["findings"]] == ["on e"]  # a never-read file's is promoted
        assert "a name" in [o.get("title") or o.get("name") for o in body["observations"]]

    def test_a_review_that_narrowed_nothing_records_none_and_counts_zero(self, tmp_path):
        repo = _reviewed_then_two_fixes(tmp_path)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        assert _consolidate_with(repo, [])["body"][cc.FINDINGS_NARROWED_KEY] == 0
        (tmp_path / "first").mkdir()
        repo2 = _repo(tmp_path / "first")
        assert cc.begin_review(
            repo2, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
        )["status"] == "ok"
        assert cc.FINDINGS_NARROWED_KEY not in _consolidate_with(repo2, [])["body"]


class TestNarrowingEnforcement:
    """Consolidation holds a finding on a BLOCKING-only file to BLOCKING."""

    NARROWED = ["src/b.py", "src/c.py"]

    def _run(self, *findings: dict) -> "tuple[list[dict], list[dict], int]":
        partials = [{"role": "reviewer", "findings": list(findings), "observations": []}]
        out, moved = cc.narrow_blocking_only_findings(partials, self.NARROWED)
        return out[0]["findings"], out[0]["observations"], moved

    def test_a_warning_on_a_changed_file_is_an_observation(self):
        kept, observed, moved = self._run(_finding("warning", "src/b.py"))
        assert (kept, moved) == ([], 1)
        assert observed == [{k: v for k, v in _finding("warning", "src/b.py").items() if k != "severity"}]

    def test_a_blocking_finding_stands(self):
        assert self._run(_finding("blocking", "src/b.py"))[2] == 0

    def test_a_warning_on_a_never_read_file_stands(self):
        assert self._run(_finding("warning", "src/e.py"))[2] == 0

    def test_a_warning_naming_a_changed_and_a_never_read_file_stands(self):
        assert self._run(_finding("warning", "src/b.py", "src/e.py"))[2] == 0

    def test_a_warning_naming_no_file_stands(self):
        assert self._run(_finding("warning"))[2] == 0

    def test_a_line_reference_names_the_same_file(self):
        assert self._run(_finding("warning", "src/b.py:12", "src/c.py:3-9"))[2] == 1


class TestNarrowingValidation:
    def _valid(self, tmp_path) -> dict:
        repo = _reviewed_then_two_fixes(tmp_path)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert cc.validate_manifest(m) == (True, "")
        return m

    def test_malformed_or_inconsistent_narrowing_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        bad = [
            {cc.FILES_BLOCKING_ONLY_KEY: "src/b.py"},
            {cc.FILES_SHAPE_REOPENED_KEY: [""]},
            {cc.FILES_BLOCKING_ONLY_KEY: ["src/b.py"]},  # not what read_blocking records
            {cc.FILES_SHAPE_REOPENED_KEY: ["src/e.py"]},  # not read BLOCKING-only
        ]
        for patch in bad:
            ok, reason = cc.validate_manifest({**m, **patch})
            assert not ok and reason, patch


# ---------------------------------------------------------------------------
# A moved base does not reopen what was read (decision 6): the span is the
# whole bundle from the new merge-base, the sort decides the subject, and a
# file rated and unchanged since is carried (`gates.carry_verdict`).
# ---------------------------------------------------------------------------

K_REVIEWED = "k1 = 1\nk2 = 2\nk3 = 3\nk4 = 4\nk5 = 50\n"


def _suite_met(repo: Path) -> None:
    """Saved test evidence whose run met HEAD's tree, the shape
    `gates.suite_vouches_for_tree` reads."""
    record = {
        "timestamp": "2026-12-15T12:00:00Z", "passed": 3, "failed": 0, "skipped": 0,
        "duration_seconds": 1, "command": "pytest", "evidence_tree": _tree(repo),
        "verifier": "test-reference-verify (floor: symbol-grep)",
        "tests_executed": ["tests/test_b.py"], "changes_referenced": ["src/b.py"],
        "coverage_level": "referenced",
    }
    (repo / ".prawduct" / ".test-evidence.json").write_text(json.dumps(record))


def _review_branch_with_base_file(tmp_path: Path, findings: "list[dict] | None" = None) -> Path:
    """feat/bc holding src/k.py (the base's file, changed on the branch), src/b.py
    and src/c.py, reviewed by a real cumulative that recorded what it read."""
    repo = _repo(tmp_path)
    _git(repo, "checkout", "-q", "main")
    _commit(repo, "src/k.py", "k1 = 1\nk2 = 2\nk3 = 3\nk4 = 4\nk5 = 5\n", "k")
    _git(repo, "checkout", "-q", "feat/bc")
    _git(repo, "merge", "-q", "--no-ff", "-m", "sync", "main")
    (repo / "src" / "k.py").write_text(K_REVIEWED)
    _commit(repo, "src/c.py", "c = 1\n", "c, and k5 on the branch")
    assert cc.begin_review(
        repo, "cumulative", chosen_by="rule-2", force=True, chunks=[cc.PROPOSED_CHUNKS]
    )["status"] == "ok"
    _consolidate_with(repo, findings or [])
    return repo


def _advance_base(repo: Path, *, touch_branch_file: bool = True) -> None:
    """main changes src/k.py away from the branch's line (when asked) and adds an
    unrelated file."""
    _git(repo, "checkout", "-q", "main")
    if touch_branch_file:
        (repo / "src" / "k.py").write_text("k1 = 10\nk2 = 2\nk3 = 3\nk4 = 4\nk5 = 5\n")
    _commit(repo, "src/up.py", "u = 1\n", "upstream")
    _git(repo, "checkout", "-q", "feat/bc")


def _reviewed_then_base_merged(tmp_path: Path, findings: "list[dict] | None" = None) -> Path:
    repo = _review_branch_with_base_file(tmp_path, findings)
    _advance_base(repo)
    _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
    return repo


class TestCarriedRepeat:
    def test_a_moved_base_rates_only_what_the_merge_changed_and_the_gate_agrees(self, tmp_path, monkeypatch):
        monkeypatch.setattr(core, "PRAWDUCT_VERSION", "3.14.0-dev")  # a released build never pairs
        # The acceptance criterion: after merging the base and running the suite,
        # a cumulative rates only the branch file the merge changed, and the PR
        # gate reads the result as covering the branch.
        repo = _reviewed_then_base_merged(tmp_path)
        _suite_met(repo)
        assert gates.check_cumulative_critic(repo) != 0  # the base touched src/k.py: no transfer
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_CARRIED)
        assert m["base_tree"] == _tree(repo, _merge_base(repo))
        assert "src/up.py" not in m["files_changed"]
        assert coverage_algebra.judgeable_files(m["files_reviewed"]) == ["src/k.py"]
        assert m[coverage_algebra.FILES_CARRIED_KEY] == ["src/b.py", "src/c.py"]
        assert m["files_context"] == ["src/b.py", "src/c.py"]
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["src/k.py"]
        assert (m[gates.READ_FULL_KEY], m[gates.READ_BLOCKING_KEY]) == ([], ["src/k.py"])
        assert m["roster"] == list(cc.SINGLE_PASS_ROSTER)
        assert m["signals"].endswith(" · Span: full, 2 file(s) carried as `files_context`")
        assert "native_review" not in m
        assert any("carries the 2 file(s)" in n for n in result["notes"]), result["notes"]
        fact = _consolidate_with(repo, [])
        assert fact["body"][coverage_algebra.FILES_CARRIED_KEY] == ["src/b.py", "src/c.py"]
        assert fact["body"]["span_reason"] == gates.SPAN_FULL_CARRIED
        assert gates.check_cumulative_critic(repo) == 0
        # `review-stats` counts carried repeats among the full spans' reasons, from the ledger.
        ledger = repo / ".prawduct" / ".governance-ledger.jsonl"
        reasons = [json.loads(ln)["review"].get("span_reason") for ln in ledger.read_text().splitlines()
                   if json.loads(ln).get("event") == "review.critic"]
        assert reasons[-1] == gates.SPAN_FULL_CARRIED

    def test_the_next_repeat_is_bounded_from_the_carried_review(self, tmp_path):
        repo = _reviewed_then_base_merged(tmp_path)
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        carried_id = _consolidate_with(repo, [])["id"]
        _commit(repo, "src/c.py", "c = 2\n", "fix c")
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert (m["span"], m["bounded_from"]) == ("bounded", carried_id)
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["src/c.py"]

    def test_with_no_suite_run_on_the_merged_tree_it_reads_the_whole_span_and_names_the_run(self, tmp_path, monkeypatch):
        monkeypatch.setattr(core, "PRAWDUCT_VERSION", "3.14.0-dev")  # a released build never pairs
        repo = _reviewed_then_base_merged(tmp_path)
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_BASE_MOVED)
        assert coverage_algebra.FILES_CARRIED_KEY not in m and cc.FILES_BLOCKING_ONLY_KEY not in m
        assert coverage_algebra.judgeable_files(m["files_reviewed"]) == ["src/b.py", "src/c.py", "src/k.py"]
        assert "native_review" in m  # a full span pairs as it always did
        assert any("no suite run has met HEAD's tree" in n and "test-evidence record" in n
                   and "ask for this cumulative again" in n for n in result["notes"]), result["notes"]

    def test_an_open_blocker_at_the_earlier_review_reads_the_whole_span(self, tmp_path):
        # Red against a carry that does not ask for a clean path: the blocker is
        # on src/c.py, which the merge left unchanged, so it would be carried and
        # the new fact would route around the blocker without re-reading it.
        repo = _reviewed_then_base_merged(tmp_path, [_finding("blocking", "src/c.py")])
        _suite_met(repo)
        result = cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)
        assert result["status"] == "ok", result
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_BASE_MOVED)
        assert "src/c.py" in m["files_reviewed"]
        assert coverage_algebra.FILES_CARRIED_KEY not in m
        assert any("is blocked" in n and "route around a blocker" in n
                   for n in result["notes"]), result["notes"]

    def test_a_merge_resolved_to_the_branch_side_is_not_carried(self, tmp_path):
        # Red against a sort that compares only HEAD's bytes: src/k.py is the
        # bytes the review rated, but against the new base its change now
        # reverts the base's own edit, which no review read.
        repo = _review_branch_with_base_file(tmp_path)
        _git(repo, "checkout", "-q", "main")
        (repo / "src" / "k.py").write_text("k1 = 1\nk2 = 2\nk3 = 3\nk4 = 4\nk5 = 55\n")
        _commit(repo, "src/up.py", "u = 1\n", "upstream edits k5 too")
        _git(repo, "checkout", "-q", "feat/bc")
        _git(repo, "merge", "-q", "--no-ff", "-X", "ours", "-m", "merge main, keep ours", "main")
        assert (repo / "src" / "k.py").read_text() == K_REVIEWED
        _commit(repo, "src/e.py", "e = 1\n", "a new file, so the repeat has something to rate")
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert m["span_reason"] == gates.SPAN_FULL_CARRIED
        assert m[coverage_algebra.FILES_CARRIED_KEY] == ["src/b.py", "src/c.py"]
        assert m[cc.FILES_BLOCKING_ONLY_KEY] == ["src/k.py"]
        assert m[gates.READ_FULL_KEY] == ["src/e.py"]

    def test_a_fix_after_a_carried_review_is_priced_against_what_it_vouched_for(self, tmp_path):
        # The carried review rated src/k.py and carried src/b.py and src/c.py. A
        # fix touching a carried file is still a fix of that review, and one of
        # eight judgeable files is within 2 x 3 + 5 of what it vouched for, though
        # past 2 x 1 + 5 of what it rated.
        repo = _reviewed_then_base_merged(tmp_path)
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        assert _manifest(repo)["span_reason"] == gates.SPAN_FULL_CARRIED
        _consolidate_with(repo, [_finding("blocking", "src/k.py")])
        cache = json.loads((repo / ".prawduct" / ".critic-findings.json").read_text())
        assert cache[coverage_algebra.FILES_CARRIED_KEY] == ["src/b.py", "src/c.py"]
        (repo / "src" / "b.py").write_text("b = 9\n")
        assert critic_mode._rule_verify_resolutions_fires(
            repo / ".prawduct", repo, prior_record=cache
        )
        (repo / "src" / "c.py").write_text("c = 9\n")
        (repo / "src" / "k.py").write_text(K_REVIEWED + "k6 = 6\n")
        for i in range(5):
            (repo / "src" / f"n{i}.py").write_text(f"n = {i}\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-q", "-m", "fix k, touching what was carried")
        # `force` passes the suite precondition only; the scope check still runs.
        result = cc.begin_review(repo, "verify-resolutions", force=True)
        assert result["status"] == "ok", result

    def test_with_nothing_left_to_rate_it_reads_the_whole_span(self, tmp_path):
        # The base touched no branch file: every file would be carried and the
        # subject would rate nothing, which a cumulative never answers.
        repo = _review_branch_with_base_file(tmp_path)
        _advance_base(repo, touch_branch_file=False)
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge main", "main")
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_BASE_MOVED)
        assert coverage_algebra.FILES_CARRIED_KEY not in m

    def test_after_a_rebase_everything_is_read(self, tmp_path):
        repo = _review_branch_with_base_file(tmp_path)
        _advance_base(repo)
        _git(repo, "rebase", "-q", "main")
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert (m["span"], m["span_reason"]) == ("full", gates.SPAN_FULL_NO_BOUNDARY_REVIEW)
        assert coverage_algebra.FILES_CARRIED_KEY not in m
        assert m[gates.READ_FULL_KEY] == ["src/b.py", "src/c.py", "src/k.py"]


class TestCarriedValidation:
    def _valid(self, tmp_path) -> dict:
        repo = _reviewed_then_base_merged(tmp_path)
        _suite_met(repo)
        assert cc.begin_review(repo, "cumulative", chosen_by="rule-2", force=True)["status"] == "ok"
        m = _manifest(repo)
        assert cc.validate_manifest(m) == (True, "")
        return m

    def test_a_carried_set_nothing_vouches_for_is_refused(self, tmp_path):
        m = self._valid(tmp_path)
        key = coverage_algebra.FILES_CARRIED_KEY
        bad = [
            {key: "src/b.py"},
            {key: ["src/b.py"], "span_reason": gates.SPAN_FULL_BASE_MOVED},  # not a carried repeat
            {key: ["src/b.py", "src/k.py"]},  # src/k.py is rated
            {key: ["src/b.py", "src/zz.py"]},  # not in the interval
            {key: ["src/b.py"], gates.READ_SORT_KEY: _classes(
                never=["src/c.py"], changed=["src/k.py"], unchanged=[])},  # the sort vouches for none
        ]
        for patch in bad:
            ok, reason = cc.validate_manifest({**m, **patch})
            assert not ok and reason, patch
