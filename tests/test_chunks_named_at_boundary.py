"""A whole-plan review is told which chunks it certifies (#1261).

A `final` or `cumulative` whose proposal leaves an open chunk unnamed used to
dispatch, certify fewer chunks than the builder meant, and archive built work as
uncertified. The builder is now told the subject form and `--chunks` where they
read before dispatching, and the dispatch asks when neither named a chunk.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from lib import critic_mode, plan_status
from test_critic_consolidate import (
    MARKER_REL,
    PARTIALS_REL,
    _ST8_PLAN,
    _abandon,
    _commit_file,
    _git,
    _run_begin,
    _st8_manifest,
    _st8_repo,
    _store_facts,
)

ROOT = Path(__file__).resolve().parent.parent / "plugin"
UNNAMED = "critic-dispatch-chunks-unnamed"


def _repo(tmp_path: Path, **kw) -> Path:
    """Chunk 01 named by a scoped subject, 02 and 03 built with nothing naming them."""
    repo = _st8_repo(tmp_path, **kw)
    _git(repo, "checkout", "--", "src")
    _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): one (Chunk 01)")
    _commit_file(repo, "lib/b.py", "b = 1\n", "feat(cs): the rest, through Chunk 03")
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
        assert _offered(result.stdout) == ["01,02,03", "01", "none"]
        assert "`<type>(cs): … (Chunk <id>)`" in result.stdout

    def test_with_nothing_proposed_it_does_not_offer_an_empty_list(self, tmp_path):
        repo = _st8_repo(tmp_path)
        _git(repo, "checkout", "--", "src")
        _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): work")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8, (result.stdout, result.stderr)
        assert "names no chunk and leaves open chunk(s) 01, 02, 03 unnamed" in result.stdout
        assert _offered(result.stdout) == ["01,02,03", "none"]

    @pytest.mark.parametrize(
        ("line", "named"), [("01,02,03", ["01", "02", "03"]), ("01", ["01"]), ("none", [])]
    )
    def test_each_printed_line_pasted_dispatches(self, tmp_path, line, named):
        repo = _repo(tmp_path)
        assert line in _offered(_run_begin(repo, "--mode", "cumulative").stdout)
        result = _run_begin(repo, "--mode", "cumulative", "--chunks", line)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert _st8_manifest(repo)["chunks"] == named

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

    def _tail(self, tmp_path: Path, *subjects: str, path: str = "lib/x.py") -> Path:
        """Chunk 01 named by its subject; 02 and 03 open after it."""
        repo = _st8_repo(tmp_path)
        _git(repo, "checkout", "--", "src")
        _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): one (Chunk 01)")
        for i, subject in enumerate(subjects):
            _commit_file(repo, path, f"x = {i}\n", subject)
        return repo

    def test_an_unbuilt_tail_is_noted_not_asked(self, tmp_path):
        result = _run_begin(self._tail(tmp_path, "docs(cs): notes"), "--mode", "cumulative")
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert "chunk(s) 02, 03 stay open" in result.stderr

    @pytest.mark.parametrize(
        ("subject", "path"),
        [
            pytest.param("docs(cs): the records (Chunk 03, part 2)", "lib/x.py", id="a part"),
            pytest.param("docs(cs): ahead of Chunk 02", "lib/x.py", id="a mention"),
            pytest.param("feat(other): theirs (Chunk 02)", "lib/x.py", id="another scope"),
        ],
    )
    def test_a_tail_with_any_sign_of_work_is_asked(self, tmp_path, subject, path):
        result = _run_begin(self._tail(tmp_path, subject, path=path), "--mode", "cumulative")
        assert result.returncode == 8, (result.stdout, result.stderr)

    def test_a_later_chunks_file_written_early_is_no_sign_of_work(self, tmp_path):
        result = _run_begin(
            self._tail(tmp_path, "feat(cs): more", path="src/three.py"), "--mode", "cumulative"
        )
        assert result.returncode == 0, (result.stdout, result.stderr)

    def test_a_single_chunk_left_is_asked(self, tmp_path):
        repo = self._tail(tmp_path, "feat(cs): two (Chunk 02)")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8 and "leaves open chunk(s) 03 unnamed" in result.stdout

    def test_a_chunk_left_out_before_a_named_one_is_asked(self, tmp_path):
        repo = _st8_repo(tmp_path)
        _git(repo, "checkout", "--", "src")
        _commit_file(repo, "lib/a.py", "a = 1\n", "feat(cs): two (Chunk 02)")
        result = _run_begin(repo, "--mode", "cumulative")
        assert result.returncode == 8 and "leaves open chunk(s) 01, 03 unnamed" in result.stdout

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

    def test_a_verify_pass_carries_the_review_it_verifies(self, tmp_path):
        assert plan_status.chunk_proposal(
            _repo(tmp_path) / ".prawduct/artifacts/build-plan-cs.md", {"facts": []}, [],
            "verify-resolutions",
        ).left_out == ()


class TestNoneIsNotAChunk:
    @pytest.mark.parametrize("value", ["none,01", "01,none"])
    def test_none_beside_an_id_is_refused_rather_than_guessed(self, tmp_path, value):
        result = _run_begin(_repo(tmp_path), "--mode", "cumulative", "--chunks", value)
        assert result.returncode == 1 and "none" in result.stderr


class TestTheBuilderIsToldBeforehand:
    """Each place a builder reads before dispatching carries the one form."""

    FORM = plan_status.CHUNK_SUBJECT_FORM

    def test_the_form_is_one_the_certifying_rule_reads(self):
        subject = self.FORM.replace("<type>", "feat").replace("<scope>", "cs").replace("<id>", "02")
        assert plan_status._subject_chunks([subject], "cs") == {"2"}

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
            assert plan_status._subject_chunks([subject.group(1)], "pantry-v1"), line

    def test_building_and_the_skill_hint_name_the_flag(self):
        building = (ROOT / "methodology/building.md").read_text()
        (critic,) = [p for p in building.split("\n\n") if p.startswith("**Critic review.**")]
        assert "--chunks" in critic and self.FORM in critic
        skill = (ROOT / "skills/critic/SKILL.md").read_text()
        (hint,) = [line for line in skill.splitlines() if line.startswith("argument-hint:")]
        assert "--chunks" in hint and "none" in hint

    def test_plan_new_prints_it_with_the_plans_own_scope(self, tmp_path):
        from test_critic_consolidate import _hook_in

        repo = _st8_repo(tmp_path, plan=None)
        _git(repo, "stash", "-q")
        out = _hook_in(repo, "plan", "new", "mine", "--branch", "feat/mine", "--base", "feat/cs")
        assert out.returncode == 0, out.stderr
        assert self.FORM.replace("<scope>", "mine") in out.stdout
