"""A whole-plan review is told which chunks it certifies (#1261).

A `final` or `cumulative` whose proposal leaves an open chunk unnamed used to
dispatch, certify fewer chunks than the builder meant, and archive built work as
uncertified. The builder is now told the subject form and `--chunks` where they
read before dispatching, and the dispatch asks when neither named a chunk.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from lib import critic_consolidate as cc
from lib import critic_mode, evidence, gates, plan_status
from test_critic_consolidate import (
    MARKER_REL,
    PARTIALS_REL,
    _ST8_PLAN,
    _abandon,
    _commit_file,
    _git,
    _run_begin,
    _run_consolidate,
    _st8_manifest,
    _st8_repo,
    _store_facts,
    _write_partial,
)

ROOT = Path(__file__).resolve().parent.parent / "plugin"
UNNAMED = "critic-dispatch-chunks-unnamed"


def _repo(tmp_path: Path, *, first: str = "feat(cs): one (Chunk 01)", **kw) -> Path:
    """Chunk 01 named by a scoped subject, 02 and 03 open with nothing naming them."""
    repo = _st8_repo(tmp_path, **kw)
    _git(repo, "checkout", "--", "src")
    _commit_file(repo, "lib/a.py", "a = 1\n", first)
    _commit_file(repo, "lib/b.py", "b = 1\n", "feat(cs): the rest")
    return repo


def _working_branch(tmp_path: Path) -> Path:
    """A checkout on a declared working branch, where the plan's `branch:` is
    another ref that does not hold the chunk's commit."""
    plan = _ST8_PLAN.replace("\n---\n", "\nworking-branches: [feat/cs-work]\n---\n", 1)
    repo = _st8_repo(tmp_path, plan=plan)
    _git(repo, "checkout", "--", "src")
    _git(repo, "checkout", "-q", "-b", "feat/cs-work")
    _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): one (Chunk 01)")
    return repo


def _offered(stdout: str) -> list[str]:
    return re.findall(r"`--chunks ([^`]+)`", stdout)


class TestTheAsk:
    @pytest.mark.parametrize("mode", ["final", "cumulative"])
    def test_an_unnamed_open_chunk_exits_8_and_writes_nothing_but_the_refusal_fact(self, tmp_path, mode):
        repo = _repo(tmp_path)
        (repo / "lib/wip.py").write_text("w = 1\n")  # a `final` interval ends at the working tree
        if mode == "cumulative":
            _git(repo, "add", "-A")
            _git(repo, "commit", "-qm", "feat(cs): more")
        leftover = repo / PARTIALS_REL / "reviewer-old.json"
        leftover.parent.mkdir(parents=True, exist_ok=True)
        leftover.write_text("{}\n")
        result = _run_begin(repo, "--mode", mode)
        assert result.returncode == 8, (result.stdout, result.stderr)
        assert f"PRAWDUCT: {mode} review refused" in result.stdout
        assert not (repo / PARTIALS_REL / "manifest.json").exists()
        assert not (repo / MARKER_REL).exists()
        assert leftover.read_text() == "{}\n"
        (refusal,) = _store_facts(repo, "guard-refusal")
        body = refusal["body"]
        assert body["guard"] == UNNAMED and body["reason"] == "chunks-unnamed"
        assert set(body["chunks_left_out"]) <= {"01", "02", "03"} and body["chunks_left_out"]

    def test_it_names_what_is_proposed_what_is_left_out_and_the_form(self, tmp_path):
        result = _run_begin(_repo(tmp_path), "--mode", "cumulative")
        assert result.returncode == 8, (result.stdout, result.stderr)
        assert "names chunk(s) 01 and leaves open chunk(s) 02, 03 unnamed" in result.stdout
        assert _offered(result.stdout) == ["01,02,03", "proposed", "none"]
        assert "`<type>(cs): … (Chunk <id>)`" in result.stdout

    def test_with_nothing_proposed_it_does_not_offer_an_empty_list(self, tmp_path):
        repo = _st8_repo(tmp_path)
        _git(repo, "checkout", "--", "src")
        _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): work")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8, (result.stdout, result.stderr)
        assert "names no chunk and leaves open chunk(s) 01, 02, 03 unnamed" in result.stdout
        assert _offered(result.stdout) == ["01,02,03", "proposed", "none"]

    @pytest.mark.parametrize(
        ("first", "line", "named"),
        [
            ("feat(cs): one (Chunk 01)", "01,02,03", ["01", "02", "03"]),
            ("feat(cs): one (Chunk 01)", "proposed", ["01"]),
            ("feat(cs): one (Chunk 01)", "none", []),
            ("feat(cs): one", "01,02,03", ["01", "02", "03"]),
            ("feat(cs): one", "proposed", []),
        ],
    )
    def test_each_printed_line_pasted_certifies_what_it_says(self, tmp_path, first, line, named):
        """Through to chunk state: the span certifies beside the names, so a
        manifest alone cannot show that an answer was kept."""
        repo = _repo(tmp_path, first=first)
        assert line in _offered(_run_begin(repo, "--mode", "cumulative").stdout)
        result = _run_begin(repo, "--mode", "cumulative", "--chunks", line)
        assert result.returncode == 0, (result.stdout, result.stderr)
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == named
        for role in manifest["roster"]:
            _write_partial(repo, role, manifest["commit_reviewed"])
        assert _run_consolidate(repo).returncode == 0
        states = plan_status.chunk_states(
            repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo), repo_dir=repo
        )
        assert [c for c, st in states.items() if st.state == "done"] == named

    def test_a_later_chunk_is_asked_about_however_many_there_are(self, tmp_path):
        """The ruling's whole case: an open chunk nothing names is asked about,
        with no guess that it must be unbuilt because it comes later."""
        repo = _st8_repo(tmp_path)
        _git(repo, "checkout", "--", "src")
        _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): one (Chunk 01)")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8 and "leaves open chunk(s) 02, 03 unnamed" in result.stdout

    def test_a_final_is_not_told_to_commit_first(self, tmp_path):
        """It reviews work not committed yet, so no subject can answer for it."""
        repo = _st8_repo(tmp_path)
        result = _run_begin(repo, "--mode", "final")
        assert result.returncode == 8 and "commit subject reading" not in result.stdout

    def test_why_a_chunk_is_not_proposed_reaches_stdout(self, tmp_path):
        repo = _repo(tmp_path, first="feat(other): theirs (Chunk 01)")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8
        assert "a commit subject names them without this plan's scope" in " ".join(result.stdout.split())

    def test_the_gate_stays_shut_to_force(self, tmp_path):
        """`--force` answers "review anyway", not "which chunks": a forced
        dispatch that named nothing is the silence this ends."""
        assert _run_begin(_repo(tmp_path), "--mode", "cumulative", "--force").returncode == 8


class TestWhatIsNeverAsked:
    def test_a_proposal_that_names_every_open_chunk(self, tmp_path):
        repo = _repo(tmp_path)
        _commit_file(repo, "lib/c.py", "c = 1\n", "feat(cs): two and three (Chunk 02, Chunk 03)")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert _st8_manifest(repo)["chunks"] == ["01", "02", "03"]

    def test_a_chunk_dispatch_with_later_chunks_open(self, tmp_path):
        repo = _repo(tmp_path)
        (repo / "src/one.py").write_text("one = 1\n")
        result = _run_begin(repo, "--mode", "chunk")
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_a_dropped_chunk_is_not_open(self, tmp_path):
        plan = _ST8_PLAN.replace("\n---\n", "\ndropped:\n  - 02: cut\n  - 03: cut\n---\n", 1)
        assert "dropped:" in plan
        result = _run_begin(_repo(tmp_path, plan=plan), "--mode", "cumulative")
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_no_plan(self, tmp_path):
        result = _run_begin(_repo(tmp_path, plan=None), "--mode", "cumulative")
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_a_plan_with_no_scope_no_review_can_certify(self, tmp_path):
        plan = re.sub(r"(?m)^scope:.*\n", "", _ST8_PLAN)
        assert "scope:" not in plan.split("---")[1]
        result = _run_begin(_repo(tmp_path, plan=plan), "--mode", "cumulative")
        assert result.returncode != 8, (result.stdout, result.stderr)

    def test_a_plan_with_no_branch_no_review_can_certify(self, tmp_path):
        plan = re.sub(r"(?m)^branch:.*\n", "", _ST8_PLAN)
        assert "branch:" not in plan.split("---")[1]
        result = _run_begin(_repo(tmp_path, plan=plan), "--mode", "cumulative", "--scope", "cs")
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_a_release_batch_review(self, tmp_path):
        """It completes none of a live plan's chunks. The plan is bound and
        would be asked about, which the last assertion shows."""
        import test_release_batch_review as rb

        repo = tmp_path / "rel"
        repo.mkdir()
        rb._git(repo, "init", "-q", "-b", "main")
        rb._commit(repo, {
            ".gitignore": ".prawduct/.*\n",
            ".prawduct/project-state.yaml": "project_name: t\nbase_branch: main\n",
            ".prawduct/artifacts/build-plan-cs.md": _ST8_PLAN.replace("branch: feat/cs", "branch: main"),
            "src/app.py": "x = 0\n",
        }, "init")
        rb._cut(repo, "v1.0.0")
        rb._lane(repo, "one")
        rb._lane(repo, "two")
        result = rb._begin_release(repo, tmp_path)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert rb._manifest(repo)["span"] == "release"
        plan = repo / ".prawduct/artifacts/build-plan-cs.md"
        proposal = plan_status.chunk_proposal(
            plan, {"facts": []}, ["src/app.py"], "cumulative", repo_dir=repo
        )
        assert proposal.left_out, "the fixture's plan must be one the dispatch would ask about"

    def test_a_verify_pass_carries_the_review_it_verifies(self, tmp_path):
        assert plan_status.chunk_proposal(
            _repo(tmp_path) / ".prawduct/artifacts/build-plan-cs.md", {"facts": []}, [],
            "verify-resolutions",
        ).left_out == ()


class TestTakingTheProposal:
    """`--chunks proposed` skips the question and changes nothing else, so it
    has no result to promise that a span could break."""

    def test_the_manifest_is_the_one_an_undeclared_dispatch_writes(self, tmp_path):
        repo = _repo(tmp_path)
        assert _run_begin(repo, "--mode", "cumulative", "--chunks", "proposed").returncode == 0
        manifest = _st8_manifest(repo)
        assert manifest["chunks"] == manifest["chunks_proposed"] == ["01"]
        assert manifest["chunks_declared"] is False

    def test_it_does_not_pass_a_chunk_reviews_own_question(self, tmp_path):
        """Two chunks proposed is `chunk` mode's refusal, and accepting both
        would certify an adjacent chunk the diff only touched."""
        result = _run_begin(_st8_repo(tmp_path), "--mode", "chunk", "--chunks", "proposed")
        assert result.returncode == 8 and "chunk review refused" in result.stdout

    @pytest.mark.parametrize("answer", ["proposed", "01,02,03"])
    def test_on_a_working_branch_it_reads_the_commit_it_reviews(self, tmp_path, answer):
        """The plan's `branch:` is another ref, and does not hold the commit."""
        repo = _working_branch(tmp_path)
        asked = _run_begin(repo, "--mode", "cumulative")
        assert asked.returncode == 8 and "names chunk(s) 01 and" in asked.stdout, asked.stdout
        result = _run_begin(repo, "--mode", "cumulative", "--chunks", answer)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert _st8_manifest(repo)["chunks_proposed"] == ["01"]

    def test_the_proposal_reads_the_captured_commit_not_a_head_that_moved(self, tmp_path, monkeypatch):
        repo = _repo(tmp_path)
        real = cc._dispatch_proposal

        def moved(*args, **kwargs):
            _commit_file(repo, "lib/late.py", "l = 1\n", "feat(cs): late (Chunk 02, Chunk 03)")
            return real(*args, **kwargs)

        monkeypatch.setattr(cc, "_dispatch_proposal", moved)
        result = cc.begin_review(repo, "cumulative")
        assert result["kind"] == cc.CHUNKS_UNNAMED_KIND and "02, 03 unnamed" in result["reason"]

    def test_record_lint_grades_no_chunk_of_an_empty_proposal(self, tmp_path):
        """Not the plan's first open one, whose files may not exist yet."""
        repo = _repo(tmp_path, first="feat(cs): one")
        assert _run_begin(repo, "--mode", "cumulative", "--chunks", "proposed").returncode == 0
        lint = _st8_manifest(repo)["record_lint"]
        assert (lint["chunk_graded"], lint["chunks_graded"]) == (None, [])
        assert lint["counts"]["chunk-ref-missing"] is None

    @pytest.mark.parametrize("value", ["proposed,01", "01,proposed"])
    def test_beside_an_id_it_is_refused_rather_than_guessed(self, tmp_path, value):
        result = _run_begin(_repo(tmp_path), "--mode", "cumulative", "--chunks", value)
        assert result.returncode == 1 and "proposed" in result.stderr

    def test_an_explicit_id_the_plan_declares_still_wins_over_the_word(self, tmp_path):
        result = _run_begin(_repo(tmp_path), "--mode", "cumulative", "--chunks", "02")
        assert result.returncode == 0 and _st8_manifest(tmp_path / "r")["chunks"] == ["02"]


_BLOCKER = {
    "severity": "blocking", "goal": "Nothing Is Broken", "name": "a blocker",
    "summary": "a blocker", "recommendation": "fix it", "files": ["src/one.py"],
}


def _reviewed(repo: Path, *argv: str, findings: "list | None" = None) -> dict:
    """Dispatch, consolidate (clean unless ``findings``), and return the
    manifest the review ran on."""
    result = _run_begin(repo, *argv)
    assert result.returncode == 0, (result.stdout, result.stderr)
    manifest = _st8_manifest(repo)
    for role in manifest["roster"]:
        _write_partial(repo, role, manifest["commit_reviewed"], findings=findings or [])
    done = _run_consolidate(repo)
    assert done.returncode == 0, (done.stdout, done.stderr)
    return manifest


def _done(repo: Path) -> list[str]:
    states = plan_status.chunk_states(
        repo / ".prawduct/artifacts/build-plan-cs.md", evidence.read_facts(repo), repo_dir=repo
    )
    return [c for c, st in states.items() if st.state == "done"]


class TestAHalfBuiltChunk:
    """`--chunks none`: the Stop gate asks for a review of committed work, and
    the chunk it belongs to is not finished. The review covers the work and no
    route (name, span, or the verify pass after it) completes the chunk."""

    def test_the_work_is_covered_and_a_later_review_completes_the_chunk(self, tmp_path):
        repo = _repo(tmp_path)
        _reviewed(repo, "--mode", "cumulative", "--chunks", "none")
        assert gates.check_cumulative_critic(repo) == 0
        assert _done(repo) == []
        _commit_file(repo, "src/one.py", "one = 2\n", "feat(cs): finish one (Chunk 01)")
        _reviewed(repo, "--mode", "cumulative", "--chunks", "proposed")
        assert _done(repo) == ["01"]

    def test_the_verify_pass_after_it_completes_nothing_either(self, tmp_path):
        """An earlier review on the chain named chunk 02. Inheriting past the
        declared none would hand this pass that chunk, and with it the range."""
        repo = _repo(tmp_path)
        _reviewed(repo, "--mode", "final", "--chunks", "02")
        _commit_file(repo, "lib/c.py", "c = 1\n", "feat(cs): more (Chunk 03)")
        _reviewed(repo, "--mode", "final", "--chunks", "none")
        _commit_file(repo, "lib/c.py", "c = 2\n", "fix(cs): a finding")
        manifest = _reviewed(repo, "--mode", "verify-resolutions")
        assert (manifest["chunks"], manifest["chunks_declared"]) == ([], True)
        assert "03" not in _done(repo)

    def test_no_deliverable_is_owed_yet(self, tmp_path):
        """The first open chunk's deliverable does not exist. Graded, it would
        block the review of a half-built chunk; reported as unchecked, it would
        be a warning on every such review, and something to "fix"."""
        plan = _ST8_PLAN.replace("`src/one.py`", "`src/not_built.py`")
        repo = _repo(tmp_path, plan=plan)
        lint = _reviewed(repo, "--mode", "cumulative", "--chunks", "none")["record_lint"]
        assert lint["findings"] == [] and lint["chunks_graded"] == []
        assert not [u for u in lint["unchecked"] if "chunk-ref-missing" in u]
        assert lint["counts"]["chunk-ref-missing"] is None
        assert "completes no chunk" in lint["not_run_because"]["chunk-ref-missing"]
        # The control: the same plan, graded.
        graded = _reviewed(repo, "--mode", "cumulative", "--chunks", "01")["record_lint"]
        assert [f for f in graded["findings"] if "src/not_built.py" in str(f)]

    @pytest.mark.parametrize("path", ["lib/a.py", "src/one.py"])
    def test_the_rest_of_the_chunk_does_not_ride_a_verify_pass(self, tmp_path, path):
        """A clean review leaves nothing to fix, so the next commit is more of the
        chunk, in a file that review read (`lib/a.py`) or not."""
        repo = _repo(tmp_path)
        _reviewed(repo, "--mode", "cumulative", "--chunks", "none")
        _commit_file(repo, path, "one = 2\n", "feat(cs): the rest (Chunk 01)")
        refused = _run_begin(repo, "--mode", "verify-resolutions")
        assert refused.returncode == 2, (refused.stdout, refused.stderr)
        assert "new-chunk" in refused.stderr and "`--chunks none`" in refused.stderr

    def test_its_fix_does_ride_one_even_committed_with_the_work(self, tmp_path):
        """The other side: a finding to answer, inside the files it read. No
        review named the chunk and the commit's tree is not the reviewed one,
        yet demanding a full review naming it is the certification declined."""
        repo = _st8_repo(tmp_path)
        _reviewed(repo, "--mode", "final", "--chunks", "none", findings=[_BLOCKER])
        (repo / "src/one.py").write_text("one = 3\n")
        _git(repo, "commit", "-qam", "feat(cs): part of one, fixed (Chunk 01)")
        naming = _run_begin(repo, "--mode", "verify-resolutions", "--chunks", "01")
        assert naming.returncode == 2 and "new-chunk" in naming.stderr, "it would complete the chunk"
        assert _reviewed(repo, "--mode", "verify-resolutions")["chunks"] == []
        assert _done(repo) == []

    def test_a_file_it_never_read_is_not_a_fix(self, tmp_path):
        repo = _st8_repo(tmp_path)
        _reviewed(repo, "--mode", "final", "--chunks", "none", findings=[_BLOCKER])
        _git(repo, "commit", "-qam", "feat(cs): part of one (Chunk 01)")
        _commit_file(repo, "src/three.py", "three = 1\n", "feat(cs): more (Chunk 03)")
        refused = _run_begin(repo, "--mode", "verify-resolutions")
        assert refused.returncode == 2, (refused.stdout, refused.stderr)
        assert "new-chunk" in refused.stderr and "chunk(s) 03," in refused.stderr, refused.stderr

    def test_it_is_not_the_plans_boundary_review(self, tmp_path):
        """It neither takes the plan's uncharged boundary round nor counts as
        that review having run, and its close never asks for the open chunks."""
        none, real = (
            {"mode": "cumulative", "chunks": c, "chunks_declared": True} for c in ([], ["01"])
        )
        unnamed = {"mode": "cumulative", "chunks": [], "chunks_declared": False}
        assert cc._cadence_round_ids(["a", "b"], {"a": none, "b": unnamed}) == {"b"}
        assert not critic_mode.boundary_review_on_chain([{"body": none}])
        assert critic_mode.boundary_review_on_chain([{"body": real}])
        repo = _repo(tmp_path)
        _reviewed(repo, "--mode", "cumulative", "--chunks", "none")
        findings = json.loads((repo / ".prawduct/.critic-findings.json").read_text())
        assert "--chunks 01" not in findings["next_action"], findings["next_action"]

    def test_ids_given_with_no_plan_are_not_a_declared_none(self, tmp_path):
        repo = _repo(tmp_path, plan=None)
        manifest = _reviewed(repo, "--mode", "cumulative", "--scope", "cs", "--chunks", "01")
        assert not plan_status.declares_no_chunk(manifest)

    def test_a_retraction_is_not_read_as_a_declared_none(self, tmp_path):
        """The verify pass inherits a set the retraction emptied; nobody said
        its work completes nothing, so a span may still credit a chunk."""
        repo = _repo(tmp_path)
        _reviewed(repo, "--mode", "final", "--chunks", "02")
        (review,) = _store_facts(repo, "review")
        evidence.append_fact(repo, "chunk-retracted", "retract-02", {
            "scope": "cs", "chunk": "02", "fact_id": review["id"], "reason": "named in error",
            "retracted_at": "2026-12-17T00:00:00Z",
        })
        _commit_file(repo, "lib/b.py", "b = 2\n", "fix(cs): a finding")
        manifest = _reviewed(repo, "--mode", "verify-resolutions")
        assert manifest["chunks"] == [] and not plan_status.declares_no_chunk(manifest)

    def test_chunk_mode_offers_it_and_takes_it(self, tmp_path):
        repo = _st8_repo(tmp_path)
        assert "none" in _offered(_run_begin(repo, "--mode", "chunk").stdout)
        assert _reviewed(repo, "--mode", "chunk", "--chunks", "none")["chunks"] == []

    def test_an_empty_proposal_is_not_a_declaration(self):
        """A review nothing named may still credit a chunk by span (#1082)."""
        assert plan_status.declares_no_chunk({"chunks": [], "chunks_declared": True})
        assert not plan_status.declares_no_chunk({"chunks": [], "chunks_declared": False})
        assert not plan_status.declares_no_chunk({"chunks": []})

    def test_beside_an_id_it_is_refused(self, tmp_path):
        result = _run_begin(_repo(tmp_path), "--mode", "cumulative", "--chunks", "none,01")
        assert result.returncode == 1 and "none" in result.stderr


class TestTheBuilderIsToldBeforehand:
    """Each place a builder reads before dispatching carries the one form."""

    FORM = plan_status.CHUNK_SUBJECT_FORM

    def test_the_form_is_one_the_certifying_rule_reads(self):
        subject = self.FORM.replace("<type>", "feat").replace("<scope>", "cs").replace("<id>", "02")
        assert plan_status._subject_chunks([subject], "cs", ["01", "02"]) == {"2"}

    @pytest.mark.parametrize("step", ["LAST_CHUNK_BOUNDARY_STEP", "LAST_CHUNK_RELEASE_STEP"])
    def test_the_last_chunk_steps(self, step):
        assert self.FORM in getattr(critic_mode, step)

    def test_every_done_when_in_the_template_commits_by_a_subject_the_rule_reads(self):
        text = (ROOT / "templates/build-plan.md").read_text()
        steps = [line for line in text.splitlines() if re.match(r"\s+\d+\. Committed", line)]
        assert len(steps) == text.count("- **Done when:**") >= 3
        for line in steps:
            subject = re.search(r"`([^`]+\(Chunk [^`]+)`", line)
            assert subject, line
            assert plan_status._subject_chunks([subject.group(1)], "pantry-v1", ["01", "02", "03"]), line

    def test_building_and_the_skill_hint_name_the_flag(self):
        building = (ROOT / "methodology/building.md").read_text()
        (critic,) = [p for p in building.split("\n\n") if p.startswith("**Critic review.**")]
        assert "--chunks" in critic and self.FORM in critic
        skill = (ROOT / "skills/critic/SKILL.md").read_text()
        (hint,) = [line for line in skill.splitlines() if line.startswith("argument-hint:")]
        assert "--chunks" in hint and "proposed" in hint

    def test_plan_new_prints_it_with_the_plans_own_scope(self, tmp_path):
        from test_critic_consolidate import _hook_in

        repo = _st8_repo(tmp_path, plan=None)
        _git(repo, "stash", "-q")
        out = _hook_in(repo, "plan", "new", "mine", "--branch", "feat/mine", "--base", "feat/cs")
        assert out.returncode == 0, out.stderr
        assert self.FORM.replace("<scope>", "mine") in out.stdout
