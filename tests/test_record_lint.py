"""Tests for deterministic record-lint — the record-class checks that used to
cost review rounds, answered in code at dispatch time.

The claims pinned here are the design's load-bearing ones:

* **Cost is proportional to the diff.** Every line-scoped check reads only the
  lines a change ADDED. A record whose history is full of old claims (the
  change-log) must not report them when one new entry lands, or the control is
  unusable on a real repo.
* **An unrun check reports itself.** A check that cannot read its inputs lands
  in ``unchecked`` with a reason. Silence-as-pass is the failure mode the
  per-language dispatch norm exists to prevent, and this control must not
  reproduce it.
* **The real 2026-07-29 defect is caught.** The GOV-8C3W under-disposition — an
  artifact carrying three ``## Direction`` norms against a plan disposing of
  one — is the fixture, because it is the finding that actually bought review
  rounds.
* **The right chunk is graded.** Build-plan Status resolves "current" to the
  first *unchecked* box, so a finished chunk's review silently grades the NEXT
  chunk's unbuilt deliverables. The dispatched chunk wins; an inference is
  reported as one.
* **Advice, never authority.** ``lint_records`` returns findings; nothing here
  gates, and a lint finding cannot change a review's verdict. ``_safe`` extends
  that to crashes: advice must never take down the dispatch it advises.

Real git repos, sterile config, mirroring ``test_dispositions.py``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"

sys.path.insert(0, str(ROOT))
from lib import determinism_lint, learnings_files, record_lint  # noqa: E402
from conftest import scrubbed_env  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402


def _run_hook(repo: Path, *args: str) -> subprocess.CompletedProcess:
    home = repo.parent / "_home"
    home.mkdir(exist_ok=True)
    return run_hook(
        *args,
        cwd=repo,
        env=scrubbed_env(
            home,
            CLAUDE_PROJECT_DIR=str(repo),
            CLAUDE_PLUGIN_ROOT=str(ROOT),
            PATH=os.environ.get("PATH", "/usr/bin:/bin"),
        ),
    )


# ---------------------------------------------------------------------------
# Helpers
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


def _make_repo(base: Path, name: str = "repo") -> Path:
    repo = base / name
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
    (repo / ".prawduct" / "backlog.md").write_text(
        "# Backlog\n\n## Open\n\n- **[GOV-8C3W]** a real item\n"
        "- **[CRT-3X9D]** another real item\n"
    )
    (repo / "code.py").write_text("x = 1\n")
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "c1")
    return repo


def _tree(repo: Path, ref: str = "HEAD") -> str:
    return _git(repo, "rev-parse", f"{ref}^{{tree}}")


def _commit(repo: Path, message: str = "c") -> str:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", message)
    return _tree(repo)


def _lint(repo: Path, paths: list[str], base: str, head: str) -> dict:
    return record_lint.lint_records(repo, repo / ".prawduct", paths, base, head)


def _checks(result: dict, check: str) -> list[dict]:
    return [f for f in result["findings"] if f["check"] == check]


# ---------------------------------------------------------------------------
# Record classification
# ---------------------------------------------------------------------------


class TestRecordClassification:
    def test_markdown_is_a_record(self):
        assert record_lint.is_record(".prawduct/artifacts/architecture.md")
        assert record_lint.is_record("plugin/skills/critic/review-protocol.md")
        assert record_lint.is_record("README.md")

    def test_non_markdown_is_not_a_record(self):
        assert not record_lint.is_record("plugin/lib/gates.py")
        assert not record_lint.is_record("plugin/lib/Foo.swift")

    def test_governance_state_yaml_is_a_record(self):
        """The boundary this file used to pin the other way.

        ``.prawduct/project-state.yaml`` was excluded while "a record is
        markdown" was the whole rule, and the suite-total claim it excluded is
        exactly the one that survived: ten products carry a hand-maintained test
        count in that file, one of them on a 52 KB line the markdown-only sweep
        could not see. The state file is hand-authored governance too, so it is
        linted as one. Changed deliberately, on the owner's decision — the
        pinned behaviour is what was re-decided, not an assertion relaxed to let
        code pass.
        """
        assert record_lint.is_record(".prawduct/project-state.yaml")
        assert record_lint.is_record(".prawduct/some-config.yml")

    def test_yaml_outside_the_governance_dir_is_not_a_record(self):
        """The widening is scoped to governance state, not to YAML.

        A product's CI config, its dependency lockfiles and its own app config
        are not governance records, and linting them would put this control in
        the business of reviewing product data.
        """
        assert not record_lint.is_record(".github/workflows/ci.yaml")
        assert not record_lint.is_record("config/settings.yaml")
        assert not record_lint.is_record("plugin/templates/project-state.yaml")

    def test_archived_history_is_excluded(self):
        assert not record_lint.is_record(".prawduct/archive/artifacts/old-plan.md")
        assert not record_lint.is_record("archive/notes.md")
        # The exclusion reaches the newly-included suffix too — archived state is
        # not being asserted any more, whatever its file type.
        assert not record_lint.is_record(".prawduct/archive/project-state.yaml")

    def test_records_in_preserves_order_and_is_none_safe(self):
        assert record_lint.records_in(None) == []
        assert record_lint.records_in(["b.md", "a.py", "a.md"]) == ["b.md", "a.md"]


# ---------------------------------------------------------------------------
# Added-line scoping — the cost boundary
# ---------------------------------------------------------------------------


class TestAddedLineScoping:
    def test_only_added_lines_are_linted(self, tmp_path):
        """A record whose HISTORY carries a claim reports nothing when an
        unrelated line is added — the property that makes this runnable against
        a change-log with years of suite totals in it."""
        repo = _make_repo(tmp_path)
        log = repo / ".prawduct" / "change-log.md"
        log.write_text("# Change Log\n\n## Old entry\n\n**Tests:** 1724 passing.\n")
        base = _commit(repo, "seed history")

        log.write_text(log.read_text() + "\n## New entry\n\nNothing numeric here.\n")
        head = _commit(repo, "new entry")

        result = _lint(repo, [".prawduct/change-log.md"], base, head)
        assert _checks(result, "suite-total-claim") == []

    def test_a_new_claim_on_an_added_line_is_caught(self, tmp_path):
        repo = _make_repo(tmp_path)
        log = repo / ".prawduct" / "change-log.md"
        log.write_text("# Change Log\n\n## Old entry\n\nNothing numeric here.\n")
        base = _commit(repo, "seed history")

        log.write_text(log.read_text() + "\n## New entry\n\n**Tests:** 1812 passing.\n")
        head = _commit(repo, "new entry")

        found = _checks(_lint(repo, [".prawduct/change-log.md"], base, head), "suite-total-claim")
        assert len(found) == 1
        assert found[0]["path"] == ".prawduct/change-log.md"
        assert found[0]["line"] > 0

    def test_many_records_are_attributed_correctly_from_one_diff(self, tmp_path):
        """Added lines come from a SINGLE `git diff` over every record — a
        subprocess per file would make this control's cost scale with file count
        rather than with the diff. Each finding must still land on its own file
        and line."""
        repo = _make_repo(tmp_path)
        arts = repo / ".prawduct" / "artifacts"
        for name in ("a", "b", "c"):
            (arts / f"{name}.md").write_text("seed\n")
        base = _commit(repo, "seed")
        (arts / "a.md").write_text("seed\n1812 tests pass.\n")
        (arts / "b.md").write_text("seed\nnothing numeric here\n")
        (arts / "c.md").write_text("seed\nfiller\nfull suite 849 green\n")
        head = _commit(repo, "add")

        paths = [f".prawduct/artifacts/{n}.md" for n in ("a", "b", "c")]
        found = _checks(_lint(repo, paths, base, head), "suite-total-claim")
        assert {(f["path"], f["line"]) for f in found} == {
            (".prawduct/artifacts/a.md", 2),
            (".prawduct/artifacts/c.md", 3),
        }

    def test_an_added_line_starting_with_plusplus_is_not_a_header(self, tmp_path):
        """`+++ b/x` is file metadata; `++foo` as content produces the same
        three leading `+` in the diff. Hunk-gating tells them apart."""
        repo = _make_repo(tmp_path)
        doc = repo / ".prawduct" / "artifacts" / "notes.md"
        doc.write_text("seed\n")
        base = _commit(repo, "seed")
        doc.write_text("seed\n++ and then 1812 tests pass\n")
        head = _commit(repo, "add")

        found = _checks(_lint(repo, [".prawduct/artifacts/notes.md"], base, head), "suite-total-claim")
        assert [f["line"] for f in found] == [2]

    def test_a_non_utf8_byte_in_the_diff_is_linted_not_unchecked(self, tmp_path):
        """`git diff` output carries file CONTENT, so one non-UTF-8 byte in a
        consumer's changed `.md` is ordinary input. It used to make the whole
        diff unchecked (#1188), which hid every other line from every check; the
        diff now decodes losslessly and the line beside the byte is still read.
        An interval git cannot diff at all stays unchecked
        (`TestUncheckedReporting`)."""
        repo = _make_repo(tmp_path)
        doc = repo / ".prawduct" / "artifacts" / "notes.md"
        doc.write_text("seed\n")
        base = _commit(repo, "seed")
        doc.write_bytes("seed\nlatin1: caf\xe9\nfull suite 900\n".encode("latin-1"))
        head = _commit(repo, "add")

        result = _lint(repo, [".prawduct/artifacts/notes.md"], base, head)
        assert [f["line"] for f in _checks(result, "suite-total-claim")] == [3]
        assert not any("could not read the diff" in r for r in result["unchecked"])

    def test_line_numbers_point_at_the_added_line(self, tmp_path):
        repo = _make_repo(tmp_path)
        doc = repo / ".prawduct" / "artifacts" / "notes.md"
        doc.write_text("a\nb\nc\n")
        base = _commit(repo, "seed")
        doc.write_text("a\nb\nc\nfull suite 900\n")
        head = _commit(repo, "add")

        found = _checks(_lint(repo, [".prawduct/artifacts/notes.md"], base, head), "suite-total-claim")
        assert [f["line"] for f in found] == [4]

    def test_a_non_ascii_pathname_is_attributed_to_itself(self, tmp_path):
        """`core.quotepath` defaults on, and git then C-quotes the whole
        `diff --git` header for a non-ASCII name. Read raw, the header parser
        misses it and this record's added line lands on the PREVIOUS file's
        findings — a finding naming a record that never held the text.

        The two files and their order are the whole test: `a.md` sorts first and
        adds nothing lintable, so a misattributed `café.md` line surfaces as a
        finding against `a.md` rather than as no finding at all."""
        repo = _make_repo(tmp_path)
        arts = repo / ".prawduct" / "artifacts"
        (arts / "a.md").write_text("seed\n")
        (arts / "café.md").write_text("seed\n")
        base = _commit(repo, "seed")
        (arts / "a.md").write_text("seed\nnothing numeric here\n")
        (arts / "café.md").write_text("seed\n1812 tests pass.\n")
        head = _commit(repo, "add")

        paths = [".prawduct/artifacts/a.md", ".prawduct/artifacts/café.md"]
        found = _checks(_lint(repo, paths, base, head), "suite-total-claim")
        assert [(f["path"], f["line"]) for f in found] == [
            (".prawduct/artifacts/café.md", 2)
        ]

    def test_a_quoted_header_names_its_own_file(self):
        """git C-quotes a header's name when it holds `"` or `\\`, whatever `core.quotepath`
        says. The header is decoded (`gitstate.diff_header_path`), so the file's added lines
        land under its real name, never on the previous file. Parsed at the unit rather than
        through a repo because git will not let a pathname with a quote in it exist on every
        platform this runs on."""
        diff = (
            'diff --git a/one.md b/one.md\n'
            "--- a/one.md\n"
            "+++ b/one.md\n"
            "@@ -1,0 +2 @@\n"
            "+belongs to one\n"
            'diff --git "a/we\\"ird.md" "b/we\\"ird.md"\n'
            '--- "a/we\\"ird.md"\n'
            '+++ "b/we\\"ird.md"\n'
            "@@ -1,0 +2 @@\n"
            "+belongs to we\"ird\n"
        )
        by_path = record_lint._parse_diff(diff)
        assert by_path == {"one.md": [(2, "belongs to one")], 'we"ird.md': [(2, 'belongs to we"ird')]}

    def test_an_unreadable_header_still_drops_its_file_rather_than_misattributing(self):
        """The invariant the decoder does not change: a header it cannot read (malformed
        quoting here) drops that file. Losing one file's findings is recoverable; attaching its
        lines to the previous file is a confident finding against a record that never held
        the text."""
        diff = (
            'diff --git a/one.md b/one.md\n'
            "@@ -1,0 +2 @@\n"
            "+belongs to one\n"
            'diff --git "a/bad\\q.md" "b/bad\\q.md"\n'
            "@@ -1,0 +2 @@\n"
            "+must not land on one.md\n"
        )
        assert record_lint._parse_diff(diff) == {"one.md": [(2, "belongs to one")]}


# ---------------------------------------------------------------------------
# suite-total-claim — the subtraction tripwire
# ---------------------------------------------------------------------------


class TestSuiteTotalClaim:
    """Fires on a suite TOTAL; stays quiet on a delta or a scoped count.

    Phrasings here are deliberately different from each other — a tripwire that
    only matches the one sentence that prompted it passes for every rewording of
    the same defect.
    """

    def _fires(self, tmp_path, text: str) -> bool:
        repo = _make_repo(tmp_path, name=f"r{abs(hash(text)) % 100000}")
        doc = repo / ".prawduct" / "artifacts" / "notes.md"
        doc.write_text("seed\n")
        base = _commit(repo, "seed")
        doc.write_text(f"seed\n{text}\n")
        head = _commit(repo, "add")
        return bool(_checks(_lint(repo, [".prawduct/artifacts/notes.md"], base, head), "suite-total-claim"))

    def test_fires_on_total_phrasings(self, tmp_path):
        for text in (
            "**Tests:** 812 passing (+8).",
            "1012 tests pass.",
            "full suite 849 passing",
            "694 tests green.",
            "the whole suite (1724 tests) passes with no regression",
            "suite total 92 after the split",
        ):
            assert self._fires(tmp_path, text), f"expected a finding for {text!r}"

    def test_quiet_on_deltas_and_scoped_counts(self, tmp_path):
        for text in (
            "New regression class `TestFoo` (+14 tests).",
            "28 tests cover the recognizer.",
            "0 blocking, 3 warning, 2 note across 1 reviewer(s).",
            "Released as v3.2.1 with 2 fixes.",
            "~30 tests in `test_views.py` target `parse_change_log` directly.",
            "A total of 25 backlog items were triaged this session.",
            "The migration moved 295 items in total.",
        ):
            assert not self._fires(tmp_path, text), f"unexpected finding for {text!r}"


class TestTheStateFileIsLintedToo:
    """The tripwire that keeps `build_state.test_tracking` from coming back.

    It has come back once already: prawduct removed the block through the
    file-sync engine's `strip_test_tracking()`, that engine was retired, and the
    block is live in ten products today. Deleting a field does not delete the
    habit that writes it — so the deletion ships with a check that sees the file
    the habit writes into.

    Nothing about the PATTERN changes here; it already matched the real offending
    line many times over. What changed is which files the check is allowed to
    look at.
    """

    def _findings(self, tmp_path, rel: str, added: str, name: str) -> list[dict]:
        repo = _make_repo(tmp_path, name=name)
        doc = repo / rel
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("seed: 1\n")
        base = _commit(repo, "seed")
        doc.write_text(f"seed: 1\n{added}\n")
        head = _commit(repo, "add")
        return _lint(repo, [rel], base, head)

    def test_a_reintroduced_test_count_is_caught(self, tmp_path):
        """The shape that actually recurs: the block, with its provenance."""
        block = (
            "build_state:\n"
            "  test_tracking:\n"
            "    test_count: 27414  # post-Stage-4 GREEN: recorder line "
            "27064 passed / 0 failed / 33 skipped"
        )
        found = _checks(
            self._findings(tmp_path, ".prawduct/project-state.yaml", block, "reintro"),
            "suite-total-claim",
        )
        assert found, "the state file's suite-total claim went unseen"

    def test_one_finding_per_line_not_one_per_match(self, tmp_path):
        """The real line matched the pattern 33 times.

        A finding per match would bury a reviewer in one line's worth of noise
        and make the check's own yield unreadable.
        """
        crowded = "  note: 27064 passed, then 27062 passed, then 27059 passed"
        found = _checks(
            self._findings(tmp_path, ".prawduct/project-state.yaml", crowded, "crowded"),
            "suite-total-claim",
        )
        assert len(found) == 1, f"expected one finding, got {len(found)}"

    def test_a_products_own_yaml_is_not_linted(self, tmp_path):
        """Scoped to governance state, not to YAML.

        A product's CI config legitimately says "1200 tests"; this control has no
        business grading it.
        """
        found = _checks(
            self._findings(
                tmp_path, ".github/workflows/ci.yaml", "  # 1200 tests pass", "ci"
            ),
            "suite-total-claim",
        )
        assert not found, "linted a product file this control does not own"

    def test_the_markdown_only_checks_stay_markdown_only(self, tmp_path):
        """The markdown checks must not start firing on a YAML path.

        `governed-by-gap` already self-filters, running only over paths matching
        a build-plan name — so this pins the guard rather than adding one.
        Without it, widening the record set is a silent widening of an unrelated
        check.
        """
        result = self._findings(
            tmp_path, ".prawduct/project-state.yaml", "  harmless: true", "guards"
        )
        assert not _checks(result, "governed-by-gap"), (
            "governed-by-gap fired on a YAML path — it is a markdown check"
        )


# ---------------------------------------------------------------------------
# chunk-ref-missing — the deliverable check, moved from a reviewer instruction
# ---------------------------------------------------------------------------


class TestChunkRefs:
    """`verify-chunk-refs` used to be an instruction a reviewer ran by hand.
    It now runs at dispatch and the answer rides the manifest — which means
    getting the SUBJECT right is load-bearing, since there is no longer a
    reviewer re-deriving it."""

    def _repo_with_plan(self, tmp_path, plan: str, name: str):
        repo = _make_repo(tmp_path, name=name)
        (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(plan)
        return repo, _commit(repo, "plan")

    def test_structurally_ungradeable_plan_is_not_quiet(self, tmp_path):
        """#642 Route 2 — the wholly-silent one.

        Chunks written as list items under `## Chunks` match no heading pattern,
        so no chunk section can be located and the deliverable check grades
        nothing for the plan's whole life. Unlike every other failure on this
        path it emitted no `unchecked` line at all — a null count that reads
        exactly like a healthy plan — so nothing downstream had a word to carry.
        """
        plan = "# Plan\n\n## Chunks\n\n- Chunk 01: do it\n"
        repo, head = self._repo_with_plan(tmp_path, plan, "nogradeable")
        result = _lint(repo, [], head, head)
        assert result["findings"] == [], "this is a gap, not a per-chunk finding"
        assert any("no parseable chunk heading" in u for u in result["unchecked"]), (
            f"the silent route stayed silent: {result['unchecked']}"
        )

    def test_a_finished_plan_stays_quiet(self, tmp_path):
        """The discriminator, pinned from the other side.

        Every box ticked ALSO yields "no current chunk", and that is grading
        being over rather than disabled. A first draft of the check above keyed
        only on the absent heading and reported this healthy case too — a
        signal whose first firing is wrong is one its readers learn to ignore.
        """
        plan = (
            "# Plan\n\n## Status\n\n- [x] Chunk 01: done\n\n"
            "### Chunk 01: done\n\n- **Deliverables:** none\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "finishedquiet")
        result = _lint(repo, [], head, head)
        assert not any("no parseable chunk heading" in u for u in result["unchecked"])

    def test_missing_deliverable_is_reported(self, tmp_path):
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n- **Deliverables:** `src/never.py`\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "missingdeliv")
        found = _checks(_lint(repo, [], head, head), "chunk-ref-missing")
        assert len(found) == 1
        assert "src/never.py" in found[0]["detail"]

    def test_a_citation_by_name_checks_its_file(self, tmp_path):
        """#1326, at the layer it was reported: `pkg/mod.py:helper` on a present
        file raised a BLOCKING missing deliverable. Control: the same citation of
        a file that is not there still fires, naming the file."""
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n"
            "- Leave the teardown in `pkg/mod.py:helper` declared.\n"
            "- And the one in `pkg/gone.py:helper`.\n"
        )
        repo = _make_repo(tmp_path, name="namecite")
        (repo / "pkg").mkdir()
        (repo / "pkg" / "mod.py").write_text("def helper(): pass\n")
        (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(plan)
        head = _commit(repo, "plan")
        found = _checks(_lint(repo, [], head, head), "chunk-ref-missing")
        assert [f["detail"] for f in found if "pkg/mod.py" in f["detail"]] == []
        assert len(found) == 1 and "pkg/gone.py" in found[0]["detail"]
        assert "pkg/gone.py:helper" not in found[0]["detail"]

    def test_it_runs_even_when_no_record_changed(self, tmp_path):
        """A code-only diff still has a reviewed chunk whose declared outputs
        must exist by review time."""
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n- **Deliverables:** `src/never.py`\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "codeonly")
        result = _lint(repo, ["code.py"], head, head)
        assert result["records"] == []
        assert [f["check"] for f in result["findings"]] == ["chunk-ref-missing"]

    def test_unparseable_plan_reports_unchecked_never_clean(self, tmp_path):
        plan = "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\nNo chunk section here.\n"
        repo, head = self._repo_with_plan(tmp_path, plan, "unparseable")
        result = _lint(repo, [], head, head)
        assert _checks(result, "chunk-ref-missing") == []
        assert any("chunk-ref-missing unchecked" in r for r in result["unchecked"])
        assert result["chunk_graded"] is None

    def test_an_unfinished_plan_with_no_readable_chunk_is_not_quiet(self, tmp_path):
        """#1051: a plan whose only open entry is a heading `plan_status` cannot
        read is unfinished with no chunk to infer — `current_chunks` is empty
        but `is_finished` is false, and that must say so rather than read as the
        finished case below."""
        plan = "# Plan\n\n## Build Chunks\n\n#### Chunk 01: too deep for the parser\n"
        repo, head = self._repo_with_plan(tmp_path, plan, "unfinishednone")
        result = _lint(repo, [], head, head)
        assert result["chunk_graded"] is None
        assert any(
            "is unfinished but names no open chunk" in u and "unparseable-chunk-heading" in u
            for u in result["unchecked"]
        ), result["unchecked"]

    def test_the_inferred_chunk_is_plan_status_first_open_chunk(self, tmp_path):
        """The fallback is `plan_status.current_chunks`, not the first unticked
        box: a `dropped:` chunk is not open, so inference skips it although its
        box is unticked."""
        plan = (
            "---\nscope: s\ndropped:\n  - 01: descoped\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: dropped\n- [ ] Chunk 02: next\n\n"
            "### Chunk 01: dropped\n\n- **Deliverables:** `src/gone.py`\n\n"
            "### Chunk 02: next\n\n- **Deliverables:** `code.py`\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "inferdropped")
        result = _lint(repo, [], head, head)
        assert result["chunk_graded"] == "02"
        assert result["findings"] == []

    def test_no_current_chunk_is_quiet(self, tmp_path):
        plan = "# Plan\n\n## Status\n\n- [x] Chunk 01: done\n"
        repo, head = self._repo_with_plan(tmp_path, plan, "allcomplete")
        result = _lint(repo, [], head, head)
        assert result["findings"] == []
        assert result["unchecked"] == []
        assert result["chunk_graded"] is None

    def test_the_dispatched_chunk_wins_over_build_plan_status(self, tmp_path):
        """The defect this closes: Status resolves "current" to the first
        UNCHECKED box, so the moment chunk 02 is marked `[x]` the check silently
        grades chunk 03's unbuilt deliverables and reports a confident zero.
        The manifest's chunk is the subject; Status is not."""
        plan = (
            "# Plan\n\n## Status\n\n- [x] Chunk 02: done\n- [ ] Chunk 03: next\n\n"
            "### Chunk 02: done\n\n- **Deliverables:** `src/built.py`\n\n"
            "### Chunk 03: next\n\n- **Deliverables:** `src/not_yet.py`\n"
        )
        repo, _base = self._repo_with_plan(tmp_path, plan, "wrongchunk")
        (repo / "src").mkdir()
        (repo / "src" / "built.py").write_text("x = 1\n")
        head = _commit(repo, "build 02")

        graded_02 = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="02"
        )
        assert graded_02["chunk_graded"] == "02"
        assert graded_02["findings"] == [], "02's declared deliverable exists"

        inferred = _lint(repo, [], head, head)
        assert inferred["chunk_graded"] == "03", "Status points at the NEXT chunk"
        assert [f["check"] for f in inferred["findings"]] == ["chunk-ref-missing"]

    def _repo_with_two_scoped_plans(self, tmp_path, name: str):
        """Two plans, both declaring a scope, with the pointer aimed at the one
        the review is NOT about — the shape that cost a true positive.

        `pointed` chunk 03 declares a deliverable that exists; `reviewed` chunk
        03 declares one that does not. So grading the pointer's plan reports a
        confident zero over a diff with a missing deliverable in it.
        """
        repo = _make_repo(tmp_path, name=name)
        artifacts = repo / ".prawduct" / "artifacts"
        (artifacts / "build-plan-pointed.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 03: pointed\n\n"
            "### Chunk 03: pointed\n\n- **Deliverables:** `code.py`\n"
        )
        (artifacts / "build-plan-reviewed.md").write_text(
            "---\nartifact: build-plan\nscope: reviewed\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 03: reviewed\n\n"
            "### Chunk 03: reviewed\n\n- **Deliverables:** `src/absent.py`\n"
        )
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: t\nactive_build_plan: artifacts/build-plan-pointed.md\n"
        )
        return repo, _commit(repo, "two plans")

    def test_the_dispatched_scope_selects_the_plan_not_the_pointer(self, tmp_path):
        """The measured defect: the chunk came from the dispatch and the plan
        came from `active_build_plan`, and nothing checked they agreed.

        The deliverable check grades the pointer's plan while the reviewed plan
        cites deliverables that do not exist, and reports 0 — the check that
        exists to catch "a declared deliverable that isn't there" reporting
        clean on a diff full of them.
        """
        repo, head = self._repo_with_two_scoped_plans(tmp_path, "scoped")

        pointed = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        assert pointed["findings"] == [], "the pointer's plan is genuinely clean"
        assert pointed["plan_graded"].endswith("build-plan-pointed.md")

        reviewed = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="reviewed"
        )
        assert reviewed["plan_graded"].endswith("build-plan-reviewed.md")
        assert [f["check"] for f in reviewed["findings"]] == ["chunk-ref-missing"]
        assert "src/absent.py" in reviewed["findings"][0]["detail"]
        assert reviewed["counts"]["chunk-ref-missing"] == 1

    def test_a_scope_naming_no_plan_is_unchecked_not_a_fallback(self, tmp_path):
        """A scope no plan declares cannot be resolved — and falling back to the
        pointer is precisely the silent grade of another plan.

        The counter must say so too: a zero here reads exactly like "checked the
        deliverables, all present", and a tally gets quoted without its caveat.
        """
        repo, head = self._repo_with_two_scoped_plans(tmp_path, "noplan")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="ghost"
        )
        assert result["plan_graded"] is None
        assert result["chunk_graded"] is None
        assert result["findings"] == []
        assert result["counts"]["chunk-ref-missing"] is None, (
            "a zero would read identically to a clean check"
        )
        assert any("chunk-ref-missing unchecked" in r for r in result["unchecked"])
        assert any("'ghost'" in r for r in result["unchecked"])

    def test_a_change_log_declared_scope_with_no_plan_is_no_subject_not_unchecked(
        self, tmp_path
    ):
        """A framework-only fix has no build plan — `building.md` says small work
        needs none — so `unchecked` made it a false blocker whose only exits were
        a retroactive plan or a silent departure from the rule. Three consecutive
        reviews took the second, which is what a rule with no remedy buys.

        The change-log is what tells this apart from a typo: a code branch cannot
        reach a PR without an entry tagged with its scope, so a real scope is
        declared there and a typo is declared nowhere.
        """
        repo, _head = self._repo_with_two_scoped_plans(tmp_path, "declared")
        (repo / ".prawduct" / "change-log.md").write_text(
            "# Change Log\n\n## 2026-08-15: a framework-only fix\n\n"
            "<!-- prawduct: type=bugfix | scope=planless -->\n\nBody.\n"
        )
        head = _commit(repo, "change-log declares the scope")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="planless"
        )
        entry = next(
            r for r in result["unchecked"] if r.startswith("chunk-ref-missing")
        )
        assert entry.startswith("chunk-ref-missing no-subject"), entry
        assert "'planless'" in entry
        # Still an honest non-answer: nothing was graded, so the count stays
        # null. The downgrade is of SEVERITY, not of the absence itself.
        assert result["counts"]["chunk-ref-missing"] is None
        assert result["plan_graded"] is None

    def test_an_undeclared_scope_still_blocks_even_with_a_change_log(self, tmp_path):
        """The other half — otherwise the downgrade is unconditional and a
        typo'd or stale scope quietly stops grading a plan that exists. The
        witness has to be the scope, not the mere presence of a change-log.
        """
        repo, _head = self._repo_with_two_scoped_plans(tmp_path, "undeclared")
        (repo / ".prawduct" / "change-log.md").write_text(
            "# Change Log\n\n## 2026-08-15: something else entirely\n\n"
            "<!-- prawduct: type=bugfix | scope=unrelated -->\n\nBody.\n"
        )
        head = _commit(repo, "change-log declares a different scope")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="ghost"
        )
        entry = next(
            r for r in result["unchecked"] if r.startswith("chunk-ref-missing")
        )
        assert entry.startswith("chunk-ref-missing unchecked"), entry

    def test_an_unreadable_change_log_keeps_the_block(self, tmp_path):
        """Fail closed. An absent or malformed witness proves nothing, and the
        severity it would otherwise grant is the one that stops a deliverable
        check from going quiet.
        """
        repo, head = self._repo_with_two_scoped_plans(tmp_path, "nolog")
        assert not (repo / ".prawduct" / "change-log.md").exists(), (
            "the fixture must reach the unreadable-witness branch, not pass "
            "because some change-log happened to be absent of the scope"
        )
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="ghost"
        )
        entry = next(
            r for r in result["unchecked"] if r.startswith("chunk-ref-missing")
        )
        assert entry.startswith("chunk-ref-missing unchecked"), entry

    def test_the_pointer_assumption_is_reported_when_plans_are_ambiguous(
        self, tmp_path
    ):
        """Supplying `--chunk` without `--scope` still assumes a plan.

        `_check_chunk_refs`'s older `assumed` flag could not see this: it fires
        only when the dispatch carried NO chunk, so an explicitly-supplied chunk
        graded against the wrong plan produced no gap line at all.
        """
        repo, head = self._repo_with_two_scoped_plans(tmp_path, "ambiguous")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        assert result["chunk_graded"] == "03"
        # R-2: the caveat is bound to the entry that carries it and names the
        # route that fired, not merely present somewhere in `unchecked`.
        entry = next(r for r in result["unchecked"] if r.startswith("chunk-ref-missing graded"))
        assert entry.startswith(
            "chunk-ref-missing graded chunk 03 of .prawduct/artifacts/build-plan-pointed.md: "
        ), entry
        assert "bound through the active_build_plan pointer because no plan claims" in entry
        assert "pass `--scope` to name it" in entry
        # NOT the BLOCKING prefix: the check ran, against a named plan.
        assert not any(
            r.startswith("chunk-ref-missing unchecked") for r in result["unchecked"]
        )

    def test_the_conventional_path_route_is_named_as_such(self, tmp_path):
        """The other legacy route: no pointer, the plan at `artifacts/build-plan.md`
        and a second scope-declaring plan beside it. The caveat names the route
        that answered — a two-state message derived from the binding's case."""
        repo, _head = self._repo_with_two_scoped_plans(tmp_path, "conventional")
        artifacts = repo / ".prawduct" / "artifacts"
        (artifacts / "build-plan-pointed.md").rename(artifacts / "build-plan.md")
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: t\n")
        head = _commit(repo, "conventional path, no pointer")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        entry = next(r for r in result["unchecked"] if r.startswith("chunk-ref-missing graded"))
        assert entry.startswith(
            "chunk-ref-missing graded chunk 03 of .prawduct/artifacts/build-plan.md: "
        ), entry
        assert "bound through the conventional path because no plan claims" in entry
        assert "active_build_plan pointer" not in entry

    def test_a_claimed_plan_in_a_multi_plan_repo_carries_no_caveat(self, tmp_path):
        """The control that differs only in HOW the plan was reached: the same
        two scope-declaring plans, but the graded one claims the checked-out
        branch. A claim is the grounding, so nothing is assumed and no
        `graded … bound through` line is written — the caveat is the legacy
        window's, not the multi-plan repo's."""
        repo, _head = self._repo_with_two_scoped_plans(tmp_path, "claimed")
        branch = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
        plan = repo / ".prawduct" / "artifacts" / "build-plan-pointed.md"
        plan.write_text(plan.read_text().replace(
            "scope: pointed\n", f"scope: pointed\nbranch: {branch}\n"
        ))
        head = _commit(repo, "pointed claims the branch")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        assert result["chunk_graded"] == "03"
        assert result["plan_graded"] == ".prawduct/artifacts/build-plan-pointed.md"
        assert not any("bound through" in r for r in result["unchecked"]), result["unchecked"]
        assert not any(r.startswith("chunk-ref-missing graded") for r in result["unchecked"])

    def test_a_single_plan_repo_reports_no_pointer_assumption(self, tmp_path):
        """With one plan there was nothing to choose between, and a note on
        every review of every such repo is how a channel stops being read.

        A GUARD, not evidence: it passes against the pre-fix code too. What it
        pins is that the assumption line beside it stays bounded.
        """
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n- **Deliverables:** `code.py`\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "singleplan")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="01"
        )
        assert result["unchecked"] == []
        assert result["counts"]["chunk-ref-missing"] == 0

    def test_an_inferred_chunk_is_reported_as_an_assumption(self, tmp_path):
        """Inference is allowed but never silent — a zero from the wrong chunk
        reads exactly like a zero from the right one."""
        plan = (
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n- **Deliverables:** `src/never.py`\n"
        )
        repo, head = self._repo_with_plan(tmp_path, plan, "inferred")
        result = _lint(repo, [], head, head)
        assert any("inferred as the plan's first open chunk" in r for r in result["unchecked"])

        named = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="01"
        )
        assert named["unchecked"] == [], "no assumption to report when told"

    def _repo_with_a_claim_elsewhere(self, tmp_path, name: str, *, also_claim: bool = False):
        """The pointer names a plan whose chunk 03 deliverable is missing, and
        another plan claims a different branch — so the legacy window is shut
        and, on an unclaimed branch, the pointer answers nothing."""
        repo = _make_repo(tmp_path, name=name)
        artifacts = repo / ".prawduct" / "artifacts"
        (artifacts / "build-plan-pointed.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 03: pointed\n\n"
            "### Chunk 03: pointed\n\n- **Deliverables:** `src/absent.py`\n"
        )
        claimed = "feat/work" if also_claim else "feat/elsewhere"
        for plan in ("a", "b") if also_claim else ("a",):
            (artifacts / f"build-plan-{plan}.md").write_text(
                f"---\nartifact: build-plan\nscope: {plan}\nbranch: {claimed}\n---\n\n"
                "# Plan\n\n## Status\n\n- [ ] Chunk 03: x\n\n"
                "### Chunk 03: x\n\n- **Deliverables:** `src/absent.py`\n"
            )
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: t\nactive_build_plan: artifacts/build-plan-pointed.md\n"
        )
        head = _commit(repo, "plans")
        _git(repo, "checkout", "-q", "-b", "feat/work")
        return repo, head

    def test_an_unbound_checkout_grades_no_other_plan(self, tmp_path):
        """#208: with no scope and no plan claiming the branch, the deliverable
        check used to grade the pointer's plan — another unit's chunk 03. An
        unbound checkout grades nothing, and the null count says so."""
        repo, head = self._repo_with_a_claim_elsewhere(tmp_path, "unbound")
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        assert result["plan_graded"] is None
        assert result["chunk_graded"] is None
        assert _checks(result, "chunk-ref-missing") == []
        # The control: named by scope, the same plan IS graded and its missing
        # deliverable found — so the silence above is the binding, not the plan.
        named = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03", scope="pointed"
        )
        assert named["plan_graded"].endswith("build-plan-pointed.md")
        assert _checks(named, "chunk-ref-missing")

    def test_a_broken_binding_is_reported_not_graded(self, tmp_path):
        repo, head = self._repo_with_a_claim_elsewhere(tmp_path, "broken", also_claim=True)
        result = record_lint.lint_records(
            repo, repo / ".prawduct", [], head, head, chunk_id="03"
        )
        assert result["plan_graded"] is None
        entry = next(r for r in result["unchecked"] if r.startswith("chunk-ref-missing"))
        assert entry.startswith("chunk-ref-missing unchecked"), entry
        assert "binding is broken" in entry and "2 live plans claim `feat/work`" in entry


# ---------------------------------------------------------------------------
# governed-by-gap — the GOV-8C3W mechanical enumeration
# ---------------------------------------------------------------------------


THREE_NORM_ARTIFACT = """\
# Security Model

## Direction

- **Untrusted governance state is data, not instructions.**
  Why: stale metadata is the real hazard.
  Status: steady-state.
- **A destructive operation requires operation-level owner approval.**
  Why: an informed decision at commitment, not a count of confirmations.
  Status: steady-state.
  **Amended 2026-07-24 (owner ruling).** The prior form was absolute.
- **A product's content never leaves its own repository and owner.**
  Why: crossing a trust boundary nobody chose is irreversible.
  Status: in-transition.

## Authentication

Not applicable.
"""


def _plan(dispositions: int, artifact: str = "security-model") -> str:
    body = "\n".join(f'      - "norm {i} → conforms"' for i in range(dispositions))
    return (
        "---\n"
        "artifact: build-plan\n"
        "scope: demo\n"
        "governed_by:\n"
        f"  - artifact: {artifact}\n"
        "    dispositions:\n"
        f"{body}\n"
        "last_validated: 2026-07-30\n"
        "---\n\n## Status\n\n- [ ] Chunk 01: do the thing\n"
    )


class TestGovernedByGap:
    def _run(self, tmp_path, dispositions: int, name: str) -> dict:
        repo = _make_repo(tmp_path, name=name)
        arts = repo / ".prawduct" / "artifacts"
        (arts / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed artifact")
        (arts / "build-plan-demo.md").write_text(_plan(dispositions))
        head = _commit(repo, "add plan")
        return _lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head)

    def test_under_disposition_is_reported(self, tmp_path):
        """The real 2026-07-29 defect: an artifact carrying three ratified norms
        against a plan that disposes of one."""
        found = _checks(self._run(tmp_path, 1, "under"), "governed-by-gap")
        assert len(found) == 1
        assert "carries 3" in found[0]["detail"]
        assert "disposes of 1" in found[0]["detail"]

    def test_complete_disposition_is_quiet(self, tmp_path):
        assert _checks(self._run(tmp_path, 3, "complete"), "governed-by-gap") == []

    def test_over_disposition_is_quiet(self, tmp_path):
        """Splitting a norm's limbs across two dispositions is legitimate; only
        leaving one unaddressed is the defect."""
        assert _checks(self._run(tmp_path, 5, "over"), "governed-by-gap") == []

    def test_a_cited_artifact_that_does_not_exist_is_reported(self, tmp_path):
        """A `governed_by:` name is a bare token, not a backticked path, so the
        citation scanner never sees it. A plan governed by a file nobody can
        read reads as MORE governed than an omission would."""
        repo = _make_repo(tmp_path, name="ghostartifact")
        arts = repo / ".prawduct" / "artifacts"
        base = _tree(repo)
        (arts / "build-plan-demo.md").write_text(_plan(2, artifact="no-such-artifact"))
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1
        assert "no-such-artifact" in found[0]["detail"]

    def test_an_artifact_outside_the_canonical_dir_still_resolves(self, tmp_path):
        """`.prawduct/artifacts/` is the canonical home, not the only one — this
        repo keeps several governing artifacts under `documentation/`. Guessing
        a second directory would be a guess about layout; asking git for a
        tracked basename is neither layout- nor language-specific. Without this
        the check cried wolf on a plan whose artifact was merely elsewhere."""
        repo = _make_repo(tmp_path, name="noncanonical")
        (repo / "documentation").mkdir()
        (repo / "documentation" / "service-contract.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed elsewhere")
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            _plan(1, artifact="service-contract")
        )
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1, "resolved, then graded on its norm count"
        assert "carries 3" in found[0]["detail"]
        assert "no readable" not in found[0]["detail"]

    @pytest.mark.parametrize(
        "cited",
        ["documentation/service-contract.md", "service-contract.md", "documentation/service-contract"],
        ids=["path-with-extension", "name-with-extension", "path-without-extension"],
    )
    def test_an_artifact_named_by_its_file_resolves(self, tmp_path, cited):
        """#1330: `- artifact: docs/x.md` was looked up as `docs/x.md.md`, so
        every entry citing a file by its own name read as a missing artifact. A
        value that names a file is checked as written; a name without `.md` gets
        the extension, as a bare artifact name always has."""
        repo = _make_repo(tmp_path, name="byfile")
        (repo / "documentation").mkdir()
        (repo / "documentation" / "service-contract.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed")
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(_plan(1, artifact=cited))
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1, "resolved, then graded on its norm count"
        assert "carries 3" in found[0]["detail"]

    def test_an_uncommitted_artifact_named_by_its_path_resolves(self, tmp_path):
        """A review runs over uncommitted work, where git cannot list a governing
        doc written in the same change; a value naming its path is read from the
        tree, as the bare-path form `- docs/x.md` already is."""
        repo = _make_repo(tmp_path, name="byfileuntracked")
        base = _tree(repo)
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            _plan(1, artifact="docs/new-contract.md")
        )
        head = _commit(repo, "add plan")
        (repo / "docs").mkdir()
        (repo / "docs" / "new-contract.md").write_text(THREE_NORM_ARTIFACT)

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1 and "carries 3" in found[0]["detail"]

    def test_a_name_with_its_extension_still_prefers_the_canonical_home(self, tmp_path):
        """`data-model.md` is an artifact NAME with its extension, not a path: a
        repo-root stub of the same name must not shadow the canonical artifact."""
        repo = _make_repo(tmp_path, name="canonfirst")
        (repo / "security-model.md").write_text("# A stub\n\nNo norms here.\n")
        (repo / ".prawduct" / "artifacts" / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed")
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            _plan(1, artifact="security-model.md")
        )
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1 and "carries 3" in found[0]["detail"]

    @pytest.mark.parametrize("quote", ['"', "'"])
    def test_a_quoted_value_reads_as_its_file(self, tmp_path, quote):
        repo = _make_repo(tmp_path, name="quoted")
        (repo / "documentation").mkdir()
        (repo / "documentation" / "service-contract.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed")
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            _plan(1, artifact=f"{quote}documentation/service-contract.md{quote}")
        )
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1 and "carries 3" in found[0]["detail"]

    @pytest.mark.parametrize("form", ["artifact", "bare"])
    def test_a_path_outside_the_repo_is_not_read(self, tmp_path, form):
        """Plan text must not open a file the repo does not hold. Control: the
        outside file is real and full of norms, so reading it would grade it."""
        (tmp_path / "outside.md").write_text(THREE_NORM_ARTIFACT)
        repo = _make_repo(tmp_path, name="contained")
        base = _tree(repo)
        plan = _plan(1, artifact="../outside.md")
        if form == "bare":
            plan = plan.replace("  - artifact: ../outside.md\n    dispositions:\n", "  - ../outside.md\n")
            plan = "\n".join(l for l in plan.splitlines() if "norm 0" not in l) + "\n"
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(plan)
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1, found
        assert "no readable ../outside.md exists" in found[0]["detail"]

    def test_a_missing_file_named_with_its_extension_is_named_once(self, tmp_path):
        """Control for #1330: a cited file that is absent still fires, and the
        message names the file the plan wrote, not one with `.md` doubled."""
        repo = _make_repo(tmp_path, name="byfilemissing")
        base = _tree(repo)
        (repo / ".prawduct" / "artifacts" / "build-plan-demo.md").write_text(
            _plan(1, artifact="docs/absent.md")
        )
        head = _commit(repo, "add plan")

        found = _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")
        assert len(found) == 1
        assert "no readable docs/absent.md exists" in found[0]["detail"]
        assert ".md.md" not in found[0]["detail"]

    def test_artifact_without_direction_section_is_skipped(self, tmp_path):
        repo = _make_repo(tmp_path, name="nodirection")
        arts = repo / ".prawduct" / "artifacts"
        (arts / "data-model.md").write_text("# Data Model\n\n## Entities\n\n- Thing\n")
        base = _commit(repo, "seed artifact")
        (arts / "build-plan-demo.md").write_text(_plan(0, artifact="data-model"))
        head = _commit(repo, "add plan")

        assert _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap") == []

    def test_a_changed_artifact_pulls_in_the_active_plan(self, tmp_path):
        """The GOV-8C3W CLASS, not its instance: adding a norm to an artifact
        silently shortens the disposition block of a plan that did not itself
        change, so a governing-artifact edit re-checks the active plan."""
        repo = _make_repo(tmp_path, name="classcheck")
        arts = repo / ".prawduct" / "artifacts"
        (arts / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        (arts / "build-plan-demo.md").write_text(_plan(3))
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: t\nactive_build_plan: artifacts/build-plan-demo.md\n"
        )
        base = _commit(repo, "seed complete plan")

        (arts / "security-model.md").write_text(
            THREE_NORM_ARTIFACT.replace(
                "## Authentication",
                "- **A fourth norm lands.**\n  Status: steady-state.\n\n## Authentication",
            )
        )
        head = _commit(repo, "add a norm")

        found = _checks(_lint(repo, [".prawduct/artifacts/security-model.md"], base, head), "governed-by-gap")
        assert len(found) == 1, "the untouched active plan is now short a disposition"
        assert found[0]["path"].endswith("build-plan-demo.md")


class TestDirectionNormCount:
    def test_counts_top_level_bullets_only(self):
        assert record_lint.direction_norm_count(THREE_NORM_ARTIFACT) == 3

    def test_absent_section_is_none_not_zero(self):
        assert record_lint.direction_norm_count("# Doc\n\n## Other\n\n- a\n") is None

    def test_prose_mentioning_the_heading_does_not_open_a_section(self):
        text = "# Doc\n\nA `## Direction` section carries norms.\n\n- not a norm\n"
        assert record_lint.direction_norm_count(text) is None

    def test_section_closes_at_the_next_equal_level_heading(self):
        # Bullets carry a norm field because a norm entry IS a field-bearing
        # bullet; the bare `- one` these fixtures used encoded the older
        # count-every-bullet definition as a side effect of testing heading
        # levels. Assertions unchanged — only the scaffolding is now well-formed.
        text = (
            "## Direction\n\n- one\n  Why: because.\n\n"
            "## Elsewhere\n\n- two\n  Why: x.\n- three\n  Why: y.\n"
        )
        assert record_lint.direction_norm_count(text) == 1

    def test_a_deeper_heading_does_not_close_the_section(self):
        text = (
            "## Direction\n\n- one\n  Why: because.\n\n"
            "### Sub\n\n- two\n  Why: also.\n\n"
            "## Elsewhere\n\n- three\n  Why: nope.\n"
        )
        assert record_lint.direction_norm_count(text) == 2


class TestPlansToCheckPath:
    """`_plans_to_check` names the bound plan by `work_unit.repo_rel` — POSIX,
    both sides resolved, an out-of-root plan kept absolute — rather than a
    hand-rolled `relative_to` that answered `""` (and dropped the plan from the
    `governed_by:` enumeration) whenever the two sides were spelled differently
    (#1051 Chunk 04, inherited from Wave 1's cumulative)."""

    _GOVERNING = [".prawduct/artifacts/architecture.md"]

    def _real_and_link(self, tmp_path: Path) -> "tuple[Path, Path]":
        real = _make_repo(tmp_path.resolve(), name="real")
        _git(real, "checkout", "-q", "-b", "feat/s")
        (real / ".prawduct" / "artifacts" / "build-plan-s.md").write_text(
            "---\nartifact: build-plan\nscope: s\nbranch: feat/s\n---\n\n### Chunk 01: a\n"
        )
        link = tmp_path.resolve() / "link"
        link.symlink_to(real)
        return real, link

    def test_a_symlinked_root_gives_a_posix_repo_relative_path(self, tmp_path):
        """End to end through the real binding — a guard: `work_unit.resolve`
        resolves its paths, so this held before the fix too."""
        _real, link = self._real_and_link(tmp_path)
        plans = record_lint._plans_to_check(link / ".prawduct", self._GOVERNING)
        assert plans == [".prawduct/artifacts/build-plan-s.md"]

    def test_a_binding_spelled_through_the_link_still_reads_repo_relative(
        self, tmp_path, monkeypatch
    ):
        """The red: a `Binding` whose path is spelled through the symlink (one
        built by hand, or by a resolver that stops resolving) against a resolved
        root. `relative_to` raised there and the plan vanished as `""`."""
        from lib import work_unit

        _real, link = self._real_and_link(tmp_path)
        spelled = link / ".prawduct" / "artifacts" / "build-plan-s.md"
        monkeypatch.setattr(work_unit, "resolve", lambda d, **_k: work_unit.Binding(
            "bound", "s", spelled, "integration", None, "binding"
        ))
        plans = record_lint._plans_to_check(link / ".prawduct", self._GOVERNING)
        assert plans == [".prawduct/artifacts/build-plan-s.md"]

    def test_a_plan_outside_the_root_is_kept_absolute(self, tmp_path, monkeypatch):
        from lib import work_unit

        real, _link = self._real_and_link(tmp_path)
        outside = tmp_path.resolve() / "elsewhere" / "build-plan-s.md"
        outside.parent.mkdir()
        outside.write_text("---\nscope: s\n---\n")
        monkeypatch.setattr(work_unit, "resolve", lambda d, **_k: work_unit.Binding(
            "bound", "s", outside, "integration", None, "binding"
        ))
        plans = record_lint._plans_to_check(real / ".prawduct", self._GOVERNING)
        assert plans == [outside.as_posix()]


class TestGovernedByParsing:
    def test_soft_wrapped_disposition_counts_once(self):
        text = (
            "---\n"
            "governed_by:\n"
            "  - artifact: architecture\n"
            "    dispositions:\n"
            '      - "a long disposition that\n'
            '        wraps across physical lines"\n'
            '      - "a second one"\n'
            "---\n"
        )
        assert record_lint._parse_governed_by(text) == [
            {"artifact": "architecture", "dispositions": 2, "line": 3}
        ]

    def test_multiple_artifacts_are_counted_separately(self):
        text = (
            "---\n"
            "governed_by:\n"
            "  - artifact: a\n"
            "    dispositions:\n"
            '      - "one"\n'
            "  - artifact: b\n"
            "    dispositions:\n"
            '      - "one"\n'
            '      - "two"\n'
            "---\n"
        )
        counts = {e["artifact"]: e["dispositions"] for e in record_lint._parse_governed_by(text)}
        assert counts == {"a": 1, "b": 2}

    def test_a_later_top_level_key_closes_the_block(self):
        text = (
            "---\n"
            "governed_by:\n"
            "  - artifact: a\n"
            "    dispositions:\n"
            '      - "one"\n'
            "depends_on:\n"
            "  - artifact: b\n"
            "---\n"
        )
        assert [e["artifact"] for e in record_lint._parse_governed_by(text)] == ["a"]

    def test_no_frontmatter_yields_nothing(self):
        assert record_lint._parse_governed_by("# Plan\n\ngoverned_by:\n  - artifact: a\n") == []

    def test_a_bare_path_is_an_entry_with_no_dispositions(self):
        """`- .prawduct/artifacts/x.md` is the form most plans here use; read as
        an entry it is graded, never skipped as though it disposed of nothing."""
        text = "---\ngoverned_by:\n  - .prawduct/artifacts/architecture.md\n  - artifact: b\n---\n"
        assert record_lint._parse_governed_by(text) == [
            {"artifact": ".prawduct/artifacts/architecture.md", "dispositions": 0, "line": 3,
             "path": True},
            {"artifact": "b", "dispositions": 0, "line": 4},
        ]

    def test_an_item_no_form_reads_is_kept_as_unreadable(self):
        text = "---\ngoverned_by:\n  - owner: someone\n---\n"
        assert record_lint._parse_governed_by(text) == [
            {"artifact": "owner: someone", "dispositions": 0, "line": 3, "unreadable": True}
        ]


class TestGovernedByBarePaths:
    """A bare-path `governed_by:` entry used to parse as nothing, so the check
    reported zero gaps for a plan that disposed of no norm at all."""

    def _plan_text(self, entry: str) -> str:
        return (
            "---\nartifact: build-plan\nscope: demo\ngoverned_by:\n"
            f"{entry}\nlast_validated: 2026-07-30\n---\n\n## Status\n\n- [ ] Chunk 01: x\n"
        )

    def _run(self, tmp_path, entry: str, name: str) -> list:
        repo = _make_repo(tmp_path, name=name)
        arts = repo / ".prawduct" / "artifacts"
        (arts / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        (arts / "empty.md").write_text("# No norms\n\nNothing here.\n")
        base = _commit(repo, "seed artifact")
        (arts / "build-plan-demo.md").write_text(self._plan_text(entry))
        head = _commit(repo, "add plan")
        return _checks(_lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head), "governed-by-gap")

    def test_a_bare_path_to_an_artifact_with_norms_is_a_gap(self, tmp_path):
        found = self._run(tmp_path, "  - .prawduct/artifacts/security-model.md", "barenorms")
        assert len(found) == 1
        assert "carries 3" in found[0]["detail"] and "disposes of 0" in found[0]["detail"]
        assert "- artifact:" in found[0]["detail"]

    def test_a_bare_path_to_an_artifact_with_no_norms_is_quiet(self, tmp_path):
        assert self._run(tmp_path, "  - .prawduct/artifacts/empty.md", "barequiet") == []

    def test_a_bare_path_naming_no_file_is_a_gap(self, tmp_path):
        found = self._run(tmp_path, "  - .prawduct/artifacts/missing.md", "baremissing")
        assert len(found) == 1 and "missing.md" in found[0]["detail"]

    def test_an_unreadable_item_is_a_gap(self, tmp_path):
        found = self._run(tmp_path, "  - owner: someone", "unreadable")
        assert len(found) == 1 and "owner: someone" in found[0]["detail"]

    def test_an_archived_plan_is_not_graded(self, tmp_path):
        """A release moves every shipped plan into `archive/`, and an archived
        record is no record (`is_record`), so grading bare paths raises nothing
        on those moves. Control: the same plan, live, is graded."""
        repo = _make_repo(tmp_path, name="archived")
        arts = repo / ".prawduct" / "artifacts"
        (arts / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        (arts / "archive").mkdir()
        base = _commit(repo, "seed artifact")
        text = self._plan_text("  - .prawduct/artifacts/security-model.md")
        (arts / "archive" / "build-plan-demo.md").write_text(text)
        (arts / "build-plan-live.md").write_text(text)
        head = _commit(repo, "add plans")
        found = _checks(_lint(repo, [
            ".prawduct/artifacts/archive/build-plan-demo.md", ".prawduct/artifacts/build-plan-live.md",
        ], base, head), "governed-by-gap")
        assert [f["path"] for f in found] == [".prawduct/artifacts/build-plan-live.md"]


# ---------------------------------------------------------------------------
# Unchecked reporting — an unrun check is never a clean one
# ---------------------------------------------------------------------------


class TestUncheckedReporting:
    def test_undiffable_interval_reports_unchecked(self, tmp_path):
        repo = _make_repo(tmp_path)
        head = _tree(repo)
        result = _lint(repo, [".prawduct/artifacts/notes.md"], "0" * 40, head)
        assert result["findings"] == []
        assert any("could not read the diff" in reason for reason in result["unchecked"])

    def test_no_records_means_no_line_scoped_work(self, tmp_path):
        repo = _make_repo(tmp_path)
        result = _lint(repo, ["plugin/lib/gates.py"], _tree(repo), _tree(repo))
        assert result == {
            "records": [],
            "chunk_graded": None,
            # Added in the open (#1051): every chunk graded, listed — none here.
            "chunks_graded": [],
            "plan_graded": None,
            "findings": [],
            "unchecked": [],
            # `chunk-ref-missing` is None, not 0: no chunk was in scope, so the
            # check produced no answer — the same fact `chunk_graded: None`
            # already carried while the counter beside it said zero. The other
            # rest ran over an empty record set and honestly found nothing.
            "counts": {
                "chunk-ref-missing": None,
                "governed-by-gap": 0,
                "suite-total-claim": 0,
                # The budget check is not record-scoped — it runs over the rules
                # corpus whatever the diff touched. This fixture has none, so it
                # honestly found nothing.
                "learnings-over-budget": 0,
                "learnings-budget-unreasoned": 0,
                "learnings-core-raise-unapproved": 0,
                "learnings-rule-too-long": 0,
                "learnings-rule-body": 0,
                "learnings-area-dead": 0,
                # Record-scoped: no fragment changed, so it honestly found nothing.
                "change-fragment": 0,
                # Repo-wide, but this fixture declares no retired phrase.
                "retired-claim-survives": 0,
                # No record changed, so no late requirement was added to grade.
                "late-requirement-record": 0,
                # Not record-scoped: the change touched no test file and no
                # package `__init__.py`, so the test-scope arm read nothing.
                "test-scope-conftest": 0,
                "test-scope-autouse": 0,
                "test-scope-init": 0,
                "test-clock-fake": 0,
                "test-clock-import": 0,
                # The test-caching merge check: this fixture has no `Test caching` switch, so
                # it reads nothing and counts zero rather than "did not run" (off is silent).
                "test-uncacheable": 0,
            },
            # Nothing went unrun, so no check needs a reason beside its count.
            "not_run_because": {},
        }

    def test_a_crash_degrades_to_unchecked_never_taking_dispatch_down(self, tmp_path, monkeypatch):
        """`lint_records_safe` is the only form the dispatch path may call.
        Advice failing hard on the authority path it advises is the inversion
        this guards — measured against a real crash, not a mocked return."""
        repo = _make_repo(tmp_path)

        def boom(*_a, **_k):
            raise RuntimeError("git exploded")

        monkeypatch.setattr(record_lint, "_check_chunk_refs", boom)
        result = record_lint.lint_records_safe(
            repo, repo / ".prawduct", ["a.md"], _tree(repo), _tree(repo), "02"
        )
        assert result["findings"] == []
        # Every counter is None. Zeros here would be the crash reporting itself
        # in the shape of a clean check, and a tally gets quoted without the
        # caveat line above it.
        assert result["counts"] == {check: None for check in record_lint.CHECKS}
        assert any("record-lint did not run" in r for r in result["unchecked"])
        assert any("git exploded" in r for r in result["unchecked"]), "the cause is named"
        # The crash must reach the reviewer at the DELIVERABLE check's severity:
        # `cross-checks.md` grades this prefix BLOCKING, inheriting the retired
        # `cannot-verify:` bar. A generic note is the BLD-5J8N habituation.
        assert any(
            r.startswith("chunk-ref-missing unchecked") for r in result["unchecked"]
        )
        # …and nothing was graded, so the subject is null — a named chunk with
        # zero counts is the shape a CLEAN result has.
        assert result["chunk_graded"] is None

    def test_safe_is_transparent_when_nothing_throws(self, tmp_path):
        repo = _make_repo(tmp_path)
        head = _tree(repo)
        assert record_lint.lint_records_safe(
            repo, repo / ".prawduct", [], head, head
        ) == record_lint.lint_records(repo, repo / ".prawduct", [], head, head)


# ---------------------------------------------------------------------------
# Result shape — what the manifest and the fact carry
# ---------------------------------------------------------------------------


class TestResultShape:
    def test_counts_cover_every_check(self, tmp_path):
        repo = _make_repo(tmp_path)
        doc = repo / ".prawduct" / "artifacts" / "notes.md"
        doc.write_text("seed\n")
        base = _commit(repo, "seed")
        doc.write_text("seed\nSee `plugin/lib/nope.py`; tracked by ZZZ-9Q1K; 1812 tests pass.\n")
        head = _commit(repo, "add")

        result = _lint(repo, [".prawduct/artifacts/notes.md"], base, head)
        assert set(result["counts"]) == set(record_lint.CHECKS)
        assert result["counts"]["suite-total-claim"] == 1
        assert result["counts"]["governed-by-gap"] == 0
        # No plan in this fixture, so no chunk was graded — None, not a zero
        # that reads as "checked the deliverables and they were all there".
        assert result["counts"]["chunk-ref-missing"] is None
        assert result["chunk_graded"] is None
        assert result["records"] == [".prawduct/artifacts/notes.md"]

    def test_a_partial_run_withholds_its_tally(self):
        """A check can be BOTH skipped and productive, and the tally must withhold.

        `governed-by-gap` lands in `no_answer` per unreadable plan while other,
        readable plans still contribute findings. Reporting that partial as a
        bare integer says "this check ran and found N" — the exact confusion the
        None exists to remove, reachable through the increment loop rather than
        the initialiser. Nothing is lost: the findings stay in `findings`, and
        only the count withholds, because a count over some of the inputs is not
        a count.
        """
        counts = record_lint._count(
            [{"check": "governed-by-gap", "path": "b.md", "line": 1, "detail": "x"}],
            {"governed-by-gap"},
        )
        assert counts["governed-by-gap"] is None, (
            "a check that produced no answer for one input must not report an "
            "integer because another input produced findings"
        )
        # A check that genuinely ran still counts normally.
        assert record_lint._count(
            [{"check": "suite-total-claim", "path": "a.md", "line": 1, "detail": "x"}],
            {"governed-by-gap"},
        )["suite-total-claim"] == 1

    def test_retired_checks_are_absent_from_the_contract(self):
        """`dangling-ref` and `unknown-backlog-id` were measured at zero true
        positives and removed. Their absence is a decision, and a consumer
        reading `counts` must not find a key that never fills."""
        assert "dangling-ref" not in record_lint.CHECKS
        assert "unknown-backlog-id" not in record_lint.CHECKS

    def test_format_findings_names_location_and_unchecked(self, tmp_path):
        result = {
            "findings": [
                {"check": "governed-by-gap", "path": "a.md", "line": 7, "detail": "short 2 of 3"}
            ],
            "unchecked": ["chunk-ref-missing unchecked — reason"],
        }
        lines = record_lint.format_findings(result)
        assert lines[0] == "governed-by-gap: a.md:7: short 2 of 3"
        assert lines[1] == "unchecked: chunk-ref-missing unchecked — reason"


# ---------------------------------------------------------------------------
# The `verify-records` CLI — the by-hand form of what critic-begin computes
# ---------------------------------------------------------------------------


class TestVerifyRecordsCLI:
    """`Exposed API: prawduct-hook-cli`, and `api-contract.md` records a
    three-way exit contract plus a `--json`-equals-the-manifest-block claim.
    Both are pinned here, because a contract nothing exercises is a sentence."""

    def _repo(self, tmp_path, name="cli"):
        repo = _make_repo(tmp_path, name=name)
        (repo / ".prawduct" / "artifacts" / "build-plan.md").write_text(
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: do it\n\n"
            "### Chunk 01: do it\n\n- **Deliverables:** `src/never.py`\n"
        )
        _commit(repo, "plan")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "work")
        (repo / ".prawduct" / "artifacts" / "notes.md").write_text(
            "# Notes\n\n1812 tests pass.\n"
        )
        _commit(repo, "work")
        return repo

    def test_findings_exit_zero_because_the_lint_is_advice(self, tmp_path):
        """Exit 0 WITH findings is the contract: record-lint advises the builder
        and gates nothing. Exit 1 is reserved for could-not-run, so a failure to
        check is never confusable with a clean check."""
        result = _run_hook(self._repo(tmp_path, "advice"), "verify-records")
        assert result.returncode == 0, result.stderr
        assert "suite-total-claim" in result.stdout
        assert "chunk-ref-missing" in result.stdout

    def test_an_unresolvable_interval_exits_one(self, tmp_path):
        result = _run_hook(self._repo(tmp_path, "badbase"), "verify-records",
                           "--base", "definitely-not-a-ref")
        assert result.returncode == 1
        assert "cannot resolve" in result.stderr

    def test_json_is_the_manifest_record_lint_block_verbatim(self, tmp_path):
        """`api-contract.md` says the `--json` shape IS the manifest's
        `record_lint` block — which is what makes either surface readable by one
        consumer. Compared field-for-field against the library call the manifest
        stores, not eyeballed."""
        repo = self._repo(tmp_path, "jsonshape")
        result = _run_hook(repo, "verify-records", "--json")
        assert result.returncode == 0, result.stderr
        payload = json.loads(result.stdout)

        base = _git(repo, "rev-parse", "main^{tree}")
        head = _git(repo, "rev-parse", "HEAD^{tree}")
        changed = _git(repo, "diff", "--name-only", base, head).splitlines()
        direct = record_lint.lint_records_safe(
            repo, repo / ".prawduct", changed, base, head, None
        )
        assert payload == direct

    def test_chunk_flag_names_the_subject(self, tmp_path):
        repo = self._repo(tmp_path, "chunkflag")
        result = _run_hook(repo, "verify-records", "--chunk", "01", "--json")
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["chunk_graded"] == "01"

    def test_summary_line_names_the_chunk_it_graded(self, tmp_path):
        """A zero count is only meaningful once the reader knows whose
        deliverables were counted."""
        result = _run_hook(self._repo(tmp_path, "subject"), "verify-records",
                           "--chunk", "01")
        assert result.returncode == 0, result.stderr
        assert "deliverables of chunk 01" in result.stdout

    def test_outside_an_onboarded_repo_it_is_a_clean_no_op(self, tmp_path):
        bare = tmp_path / "bare"
        bare.mkdir()
        _git(bare, "init", "-q")
        result = _run_hook(bare, "verify-records")
        assert result.returncode == 0, result.stderr
        assert "not an onboarded repo" in result.stdout

    def test_a_null_count_renders_as_did_not_run_never_as_a_tally(self, tmp_path):
        """The rendering is where the `0` -> `None` change is actually kept.

        The data contract is pinned elsewhere; this pins the only surface an
        operator reads. A tidy-up back to `f"{k}={v}"` would print
        `chunk-ref-missing=None` beside three integers — which scans as a tally,
        and a tally of nothing is what reads as clean — with the suite green.
        """
        repo = _make_repo(tmp_path, name="nullrender")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "work")
        (repo / ".prawduct" / "artifacts" / "notes.md").write_text("# Notes\n\nplain\n")
        _commit(repo, "work")

        result = _run_hook(repo, "verify-records")
        assert result.returncode == 0, result.stderr
        # No build plan in this fixture, so the deliverable check has no subject.
        assert "chunk-ref-missing=did-not-run" in result.stdout
        assert "chunk-ref-missing=None" not in result.stdout
        assert "chunk-ref-missing=0" not in result.stdout
        # The checks that DID run still report real integers.
        assert "governed-by-gap=0" in result.stdout
        assert "no chunk in scope" in result.stdout

    def test_the_command_says_why_a_check_with_no_unchecked_line_did_not_run(self, tmp_path):
        """A test file in a language without rules answers None with no unchecked
        line; the command's tally carries the reason instead."""
        repo = _make_repo(tmp_path, name="unruled")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "work")
        (repo / ".prawduct" / "artifacts" / "notes.md").write_text("# Notes\n\nplain\n")
        (repo / "web").mkdir()
        (repo / "web" / "cart.test.ts").write_text("test('x', () => {})\n")
        _commit(repo, "work")

        result = _run_hook(repo, "verify-records")
        assert result.returncode == 0, result.stderr
        assert "test-scope-conftest=did-not-run" in result.stdout
        assert f"did not run: {determinism_lint.UNRULED_NOTE}" in result.stdout, result.stdout
        assert "no chunk in scope" in result.stdout

    def test_it_derives_the_same_scope_the_dispatch_would(self, tmp_path):
        """The by-hand form exists to pre-answer the record checks. Grading a
        different plan than `critic-begin` will makes it answer a different
        question — confidently, and in the shape of the real answer.

        Both take the checkout's binding: `build-plan-mine.md` claims `fix/mine`
        with `branch:`, so that plan is graded while the pointer names the other
        (#1050 — the claim, not the branch NAME, is what binds)."""
        repo = _make_repo(tmp_path, name="scopeparity")
        artifacts = repo / ".prawduct" / "artifacts"
        (artifacts / "build-plan-pointed.md").write_text(
            "---\nartifact: build-plan\nscope: pointed\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: pointed\n\n"
            "### Chunk 01: pointed\n\n- **Deliverables:** `code.py`\n"
        )
        (artifacts / "build-plan-mine.md").write_text(
            "---\nartifact: build-plan\nscope: mine\nbranch: fix/mine\n---\n\n"
            "# Plan\n\n## Status\n\n- [ ] Chunk 01: mine\n\n"
            "### Chunk 01: mine\n\n- **Deliverables:** `code.py`\n"
        )
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: t\nactive_build_plan: artifacts/build-plan-pointed.md\n"
        )
        _commit(repo, "plans")
        _git(repo, "branch", "-M", "main")
        _git(repo, "checkout", "-q", "-b", "fix/mine")
        (artifacts / "notes.md").write_text("# Notes\n\nnothing numeric\n")
        _commit(repo, "work")

        result = _run_hook(repo, "verify-records", "--chunk", "01", "--json")
        assert result.returncode == 0, result.stderr
        assert json.loads(result.stdout)["plan_graded"].endswith("build-plan-mine.md")


class TestEveryCheckCarriesASeverity:
    """`CHECKS` and the severity table cannot drift apart.

    A check that fires with no severity used to leave the Goal-2 reviewer to
    invent one or drop the finding. The ratings now live in one table in code,
    `record_lint.SEVERITY`, which consolidation applies itself — so the pin is
    on that table, and on the `unchecked` shapes as the emitters spell them.
    """

    def test_every_check_has_exactly_one_rating(self):
        assert set(record_lint.SEVERITY) == set(record_lint.CHECKS), (
            "record_lint.SEVERITY and CHECKS disagree — a check with no rating "
            "reaches the review as an observation whatever it means"
        )
        assert set(record_lint.SEVERITY.values()) <= {"blocking", "warning", None}
        assert record_lint.INNER_BLOCKING <= {
            c for c, sev in record_lint.SEVERITY.items() if sev == "blocking"
        }

    def test_the_unchecked_shapes_are_graded_by_their_emitted_prefix(self):
        """`_check_chunk_refs` emits textually distinct strings and only one
        means the check could not run. Reading every `chunk-ref-missing` entry
        as BLOCKING turns the *assumption* shape into a blocker no `--chunks`
        value can clear. Keyed off the strings the emitters produce, so the pin
        tracks the code."""
        emitter_src = Path(record_lint.__file__).read_text()
        for prefix in ("chunk-ref-missing unchecked — ", "chunk-ref-missing no-subject — ",
                       "chunk-ref-missing graded chunk "):
            assert prefix in emitter_src, prefix
        grade = record_lint._unchecked_severity
        assert grade("chunk-ref-missing unchecked — x") == ("chunk-ref-missing", "blocking")
        assert grade("chunk-ref-missing no-subject — x") == ("chunk-ref-missing", None)
        assert grade("chunk-ref-missing graded chunk 01 of p.md: x") == ("chunk-ref-missing", None)
        # Everything else inherits one step below its check's rating.
        assert grade("learnings-rule-body unchecked on f — x")[1] == "warning"
        assert grade("change-fragment unchecked on f — x")[1] is None

    def test_a_crash_reaches_the_review_at_the_deliverable_checks_severity(self):
        """`lint_records_safe`'s crash return carries the cannot-run prefix, so a
        lint that never ran blocks rather than reading as clean."""
        result = {"findings": [], "unchecked": [
            "chunk-ref-missing unchecked — record-lint did not run at all (X: y)."
        ]}
        [item] = record_lint.graded(result)
        assert item["severity"] == "blocking"


# ---------------------------------------------------------------------------
# A frontmatter no parser can read
# ---------------------------------------------------------------------------


class TestFrontmatterBreak:
    """A machine-read header that no machine can read.

    This repo's own build plan carried an unterminated double-quoted scalar for
    two commits and every reader passed it, because `record_lint`, the
    branch-plan resolver of the day and `verify-chunk-refs` all matched line
    patterns rather than parsing (the work-unit binding that replaced the
    resolver refuses an unclosed block — `work_unit._frontmatter_unterminated`). That is the same failure shape as `governed_by:` citing a file
    nobody can open, which is why the finding is that check: the header presents
    as *more* governed than an absent one.
    """

    fb = staticmethod(record_lint._frontmatter_break)

    def test_a_stranded_line_after_a_late_close_is_a_break(self):
        """The real shape. An unterminated scalar does not run to end-of-file —
        it swallows the next line and closes on ITS opening quote, leaving that
        line's content stranded after the close."""
        text = (
            "---\n"
            'a: "value one\n'
            '- "value two"\n'
            "---\n"
        )
        assert self.fb(text) == (
            2,
            "a double-quoted value opens here and closes only on a later line, "
            "stranding that line's content after it, so no YAML reader can parse "
            "this frontmatter",
        )

    def test_an_unclosed_fence_is_a_break(self):
        line, why = self.fb("---\nfoo: bar\n\n# Body\n")
        assert line == 1 and "never closed" in why

    def test_a_well_formed_frontmatter_is_quiet(self):
        assert self.fb(_plan(3)) is None

    def test_a_multi_line_quoted_scalar_is_quiet(self):
        """Legitimate and common in this repo's plans — a disposition wrapped
        across two lines."""
        assert self.fb('---\nmsg: "line one\n  line two"\nx: 1\n---\n') is None

    def test_a_quote_inside_a_plain_scalar_is_quiet(self):
        """A `"` only opens a scalar at the START of a value; anywhere else in a
        plain scalar it is an ordinary character. Treating every quote as an
        opener is how this check would cry wolf on ordinary prose."""
        assert self.fb('---\nmsg: he said "hi" loudly\nx: 1\n---\n') is None

    def test_a_block_scalar_carrying_quotes_is_quiet(self):
        """`>-` and `|` content is literal text, quotes included. A real archived
        plan in this repo quotes `"inapplicable, because —"` inside a `>-` note;
        without this the check reported that as a broken header."""
        text = (
            "---\n"
            "governed_by:\n"
            "  - norm: \"a norm\"\n"
            "    note: >-\n"
            '      Recorded rather than omitted: "inapplicable, because —" is a\n'
            "      disposition, and an absent entry reads as unconsidered.\n"
            "x: 1\n"
            "---\n"
        )
        assert self.fb(text) is None

    def test_a_quoted_key_is_quiet(self):
        """`- "a b": 1` opens a scalar at a value position, closes it, and leaves
        a colon. The ONLY legal shape that still reaches the trailing-content
        branch — which is why `:` is in `_LEGAL_AFTER_CLOSING_QUOTE` and the flow
        punctuation is not."""
        assert self.fb('---\n- "a b": 1\nx: 2\n---\n') is None

    def test_a_quote_initial_continuation_of_a_plain_scalar_is_quiet(self):
        """A wrapped plain scalar whose second line begins with a quote opens
        nothing — it carries no `- `/`key: ` marker. Reading it as an opener
        reported legal YAML as broken."""
        text = '---\nnote: the rule says\n  "the thing" is true\nx: 1\n---\n'
        assert self.fb(text) is None

    def test_a_flow_collection_continuation_is_quiet(self):
        """Same marker rule closes the multi-line `[...]` case, which is why the
        trailing-content branch never needs to admit `,`/`]`/`}`."""
        assert self.fb('---\nk: ["a",\n  "b"]\nx: 1\n---\n') is None

    def test_a_stranded_fragment_beginning_with_a_comma_is_still_a_break(self):
        """THE REGRESSION GUARD. Admitting flow punctuation after a closing quote
        looks harmless — the shapes it was meant for are already excluded by the
        marker rule — but it is reachable with a scalar ALREADY OPEN, which is
        the break case. Here the unterminated scalar on line 2 swallows line 3
        and closes on its quote, stranding `, two"`. Genuinely unparseable YAML,
        and a false negative here is silent by construction: `governed-by-gap` is
        the machine-answered channel a reviewer relays verbatim."""
        line, why = self.fb('---\na: "one\nb: ", two"\n---\n')
        assert line == 2
        assert "closes only on a later line" in why

    def test_no_frontmatter_at_all_is_not_a_break(self):
        """A missing header is a different (and lesser) thing than a broken one;
        `governed-by-gap` already grades the absence via its own rules."""
        assert self.fb("# Plan\n\n## Status\n") is None

    def test_the_break_reaches_the_lint_as_a_governed_by_gap(self, tmp_path):
        repo = _make_repo(tmp_path, name="brokenheader")
        arts = repo / ".prawduct" / "artifacts"
        (arts / "security-model.md").write_text(THREE_NORM_ARTIFACT)
        base = _commit(repo, "seed artifact")
        # UNDER-disposed *and* broken: the fixture has to be able to produce the
        # spurious second finding, or "exactly one" passes against an
        # append-and-continue implementation too and pins nothing. One
        # disposition against a three-norm artifact is a real `governed-by-gap`
        # that the line-based parser still reports from the broken block.
        broken = _plan(1).replace('      - "norm 0 → conforms"\n',
                                  '      - "norm 0 → conforms\n')
        (arts / "build-plan-demo.md").write_text(broken)
        head = _commit(repo, "add plan")
        found = _checks(
            _lint(repo, [".prawduct/artifacts/build-plan-demo.md"], base, head),
            "governed-by-gap",
        )
        assert any("structurally broken" in f["detail"] for f in found), found
        # ONE structural defect, ONE finding. The line-based parser still yields
        # entries from a broken block, and they are entries no YAML reader would
        # agree with — a stranded fragment reads as an artifact name and renders
        # a spurious "cites an artifact that does not exist" beside the break.
        # Grading a block the same function just called untrustworthy is the
        # contradiction the early return exists to prevent.
        assert len(found) == 1, f"the broken block was graded anyway: {found}"


# The learnings budget — over AND grown blocks the next addition
# ---------------------------------------------------------------------------


def _rules_file(repo: Path, name: str, size: int) -> Path:
    """A rules file of exactly ``size`` bytes under the resolver's directory."""
    path = repo / learnings_files.RULES_DIR_REL / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x" * size)
    return path


_CORE_REL = f"{learnings_files.RULES_DIR_REL}/{learnings_files.CORE_NAME}"
_BUDGET = record_lint._LEARNINGS_BUDGET_DEFAULT_KB * 1024
_CORE_CAP = learnings_files.CORE_CAP_KB * 1024


def _state(repo: Path, block: str) -> None:
    (repo / ".prawduct" / "project-state.yaml").write_text(
        f"project_name: t\n{block}"
    )


class TestLearningsBudget:
    """The curation gate. Direction of travel is the finding, not size.

    Every fixture writes the CURRENT size into the working tree and compares it
    against a committed base tree, because that is the pair the check reads: a
    session's growth is only visible as working-tree-vs-base, and a check that
    compared two commits would go quiet for exactly the session that is adding
    the rule.
    """

    def _lint_budget(self, repo: Path, base: str) -> dict:
        return _lint(repo, [], base, _tree(repo))

    def test_over_budget_and_grown_blocks(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 1000)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert findings[0]["path"] == _CORE_REL
        detail = findings[0]["detail"]
        # Both sizes and the cap, so the author can see the trade without
        # re-deriving any of the three. core.md is judged against ITS cap, not
        # an area file's default.
        assert str(_BUDGET + 500) in detail and "1000B" in detail
        assert f"{_CORE_CAP}B budget" in detail
        # The payment rule: what paying looks like, and who raises the cap.
        assert "merging or retiring a rule" in detail
        assert "owner_approved" in detail
        # Renegotiated 2026-09-24 (learnings-one-line): the finding used to say
        # "never trim a rule to fit" and offer an agent-written raise. The corpus
        # regrew four times under that advice; the owner ruled core.md's cap is
        # theirs alone, and a rule is now one line, so trimming is the method.
        assert "never trim" not in detail

    def test_over_budget_but_shrunk_passes(self, tmp_path):
        """An inherited corpus is not asked to stop the world and compact.

        The two prior sweeps were one-time subtractions against a continuous
        addition and the file regrew both times; what this gate buys is payment
        for the NEXT addition, so a file moving in the right direction is quiet
        even while it is still over.
        """
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 5000)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_unchanged_over_budget_file_is_quiet(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)
        base = _commit(repo, "seed rules")

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_under_budget_growth_passes(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 100)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, 8000)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_absent_at_base_counts_as_grown(self, tmp_path):
        """A file that did not exist before is all addition.

        Exempting the first commit of an area file would let a repo land a 40KB
        one and be told from then on that it may never touch it.
        """
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _rules_file(repo, "critic.md", _BUDGET + 1)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert findings[0]["path"].endswith("critic.md")
        assert "grown from 0B" in findings[0]["detail"]

    def test_the_migration_commit_measures_against_the_legacy_file(self, tmp_path):
        """core.md absent at base while .prawduct/learnings.md was present is the
        relayout every fleet repo passes through once: the corpus moved, it did not
        grow. Read as "grown from 0B" the gate would block the migration the
        framework itself directed (this repo, 2026-09-02: 100KB, first run)."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        legacy_size = legacy.stat().st_size
        assert legacy_size > _BUDGET
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules_file(repo, learnings_files.CORE_NAME, legacy_size - 200)

        assert _checks(self._lint_budget(repo, base), "learnings-over-budget") == []

    def test_a_migration_that_also_grew_still_pays(self, tmp_path):
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        legacy_size = legacy.stat().st_size
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules_file(repo, learnings_files.CORE_NAME, legacy_size + 200)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1
        assert f"grown from {legacy_size}B" in findings[0]["detail"]

    def test_an_area_file_absent_at_base_gets_no_legacy_credit(self, tmp_path):
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- rule\n" * 3000))
        base = _commit(repo, "legacy corpus")
        _rules_file(repo, "critic.md", _BUDGET + 1)

        findings = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert len(findings) == 1 and "grown from 0B" in findings[0]["detail"]

    def test_an_area_file_is_budgeted_beside_core(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _rules_file(repo, "critic.md", 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 1)
        _rules_file(repo, "critic.md", _BUDGET + 1)

        paths = {
            f["path"] for f in _checks(self._lint_budget(repo, base), "learnings-over-budget")
        }
        assert paths == {_CORE_REL, f"{learnings_files.RULES_DIR_REL}/critic.md"}

    def test_a_declared_budget_raises_an_area_ceiling(self, tmp_path):
        """Area files keep raise-with-reason (owner, 2026-09-24): they load only
        on a matching read, so an agent may buy room there."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, "critic.md", 10)
        _state(
            repo,
            'learnings_budgets:\n'
            '  critic.md: {kb: 32, reason: "the review rules, sweep is done"}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, "critic.md", _BUDGET + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert _checks(result, "learnings-budget-unreasoned") == []

    def test_the_nested_form_is_read_too(self, tmp_path):
        """A user writing ordinary block YAML must not have the override
        silently dropped — a half-read declaration applies the default while the
        operator believes their number is in force."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, "critic.md", 10)
        _state(
            repo,
            "learnings_budgets:\n"
            "  critic.md:\n"
            "    kb: 32\n"
            '    reason: "reviewers read this file every cycle"\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, "critic.md", _BUDGET + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert result["unchecked"] == []

    def test_an_agent_raise_of_core_is_ignored_and_named(self, tmp_path):
        """No `owner_approved:` → the declared number is inert, core.md keeps its
        cap, and the finding says so. The agent-written raise is the control that
        never held: six of them in five days on this repo."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _state(
            repo,
            'learnings_budgets:\n  core.md: {kb: 32, reason: "room for more"}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)

        result = self._lint_budget(repo, base)
        over = _checks(result, "learnings-over-budget")
        assert len(over) == 1 and f"{_CORE_CAP}B budget" in over[0]["detail"]
        named = _checks(result, "learnings-core-raise-unapproved")
        assert len(named) == 1
        assert "IGNORED" in named[0]["detail"] and "owner_approved" in named[0]["detail"]

    def test_an_owner_approved_core_raise_counts_from_the_next_interval(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "owner raised it", owner_approved: 2026-09-24}\n',
        )
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert _checks(result, "learnings-core-raise-unapproved") == []

    def test_a_raise_written_with_the_growth_does_not_count_yet(self, tmp_path):
        """Growth and the raise that would excuse it cannot land in one interval,
        or the raise is just a way to write the growth. Holds for an owner-approved
        core raise and for an area raise alike."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        _rules_file(repo, "critic.md", 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 500)
        _rules_file(repo, "critic.md", _BUDGET + 500)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "owner raised it", owner_approved: 2026-09-24}\n'
            '  critic.md: {kb: 32, reason: "room"}\n',
        )

        over = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert {f["path"].rsplit("/", 1)[1] for f in over} == {"core.md", "critic.md"}
        assert all("does not count until the next one" in f["detail"] for f in over)

    def test_owner_approved_must_be_a_date(self, tmp_path):
        """`owner_approved: yes` would let an approval be written without saying
        when anyone gave it; it is unparseable, and unparseable is loud."""
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            'learnings_budgets:\n  core.md: {kb: 32, reason: "r", owner_approved: yes}\n',
        )

        assert any(
            "learnings_budgets.core.md" in r and "NOT applied" in r
            for r in self._lint_budget(repo, base)["unchecked"]
        )

    def test_a_declared_budget_without_a_reason_blocks(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(repo, "learnings_budgets:\n  core.md: {kb: 32}\n")

        findings = _checks(self._lint_budget(repo, base), "learnings-budget-unreasoned")
        assert len(findings) == 1
        assert findings[0]["path"] == ".prawduct/project-state.yaml"
        assert "learnings_budgets.core.md" in findings[0]["detail"]
        assert "`reason:`" in findings[0]["detail"]

    def test_an_empty_reason_is_no_reason(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(repo, 'learnings_budgets:\n  core.md: {kb: 32, reason: ""}\n')

        assert _checks(self._lint_budget(repo, base), "learnings-budget-unreasoned")

    def test_a_reason_holding_a_comma_or_hash_survives(self, tmp_path):
        """The reason is prose, and both separators this file's other readers
        split on appear in prose. Truncating inside the quotes and then
        reporting the truncation as "no reason given" manufactures a blocking
        finding out of punctuation."""
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            "learnings_budgets:\n"
            '  core.md: {kb: 32, reason: "merged, deduped # see PR 12"}\n',
        )

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-budget-unreasoned") == []
        assert result["unchecked"] == []
        budgets, malformed = record_lint.parse_learnings_budgets(
            (repo / ".prawduct" / "project-state.yaml").read_text()
        )
        assert malformed == []
        assert budgets["core.md"]["reason"] == "merged, deduped # see PR 12"

    def test_a_legacy_layout_yields_no_finding(self, tmp_path):
        """The unmigrated state is the migration directive's business (R4).
        Two controls naming the same state teach a reader to skip both."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("x" * (_BUDGET * 4))
        base = _tree(repo)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-over-budget") == []
        assert result["unchecked"] == []

    def test_an_unparseable_entry_is_unchecked_never_a_silent_default(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 10)
        base = _commit(repo, "seed rules")
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)
        _state(repo, "learnings_budgets:\n  core.md: 32\n")

        result = self._lint_budget(repo, base)
        loud = [
            r for r in result["unchecked"]
            if r.startswith("learnings-over-budget, learnings-budget-unreasoned unchecked")
        ]
        assert len(loud) == 1, result["unchecked"]
        assert "learnings_budgets.core.md" in loud[0], "it must name the entry"
        assert "NOT applied" in loud[0] and "default governs" in loud[0], (
            "the operator has to be told their declaration is inert and which "
            "ceiling took over — a silent fallback is the failure mode"
        )
        # A check that produced no answer counts None, never 0 — the tally is
        # what gets quoted, so the distinction has to live in the number.
        assert result["counts"]["learnings-over-budget"] is None
        assert result["counts"]["learnings-budget-unreasoned"] is None

    def test_each_unreadable_entry_gets_its_own_line(self, tmp_path):
        """Joining several into one line buries the one the operator must fix.

        This is the only branch here a person triggers by hand, and it fails in
        the dangerous direction: the declaration stays in the file, looks
        applied, and the default ceiling quietly governs instead.
        """
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _state(
            repo,
            "learnings_budgets:\n  core.md: 32\n  critic.md: {kb: big}\n",
        )

        lines = [
            r for r in self._lint_budget(repo, base)["unchecked"]
            if "learnings_budgets." in r
        ]
        assert len(lines) == 2, lines
        assert {"core.md", "critic.md"} == {
            r.split("learnings_budgets.")[1].split("`")[0] for r in lines
        }

    def test_an_unresolvable_base_tree_is_unchecked_not_a_wall_of_blockers(
        self, tmp_path
    ):
        """Reading a per-file `cat-file` failure as "absent at base" would make
        every rules file look grown-from-nothing whenever the interval itself is
        the broken thing. The tree is validated once, before any file is."""
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 500)

        result = _lint(repo, [], "0" * 40, _tree(repo))
        assert _checks(result, "learnings-over-budget") == []
        assert any(
            "learnings-over-budget unchecked" in r and "base tree" in r
            for r in result["unchecked"]
        ), result["unchecked"]
        assert result["counts"]["learnings-over-budget"] is None

    def test_the_budget_runs_without_a_changed_record(self, tmp_path):
        """The corpus grows on commits that change nothing else, and the budget
        is about the file's size rather than its added lines — so this check
        cannot be gated on the record subset the line-scoped checks read."""
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        _rules_file(repo, learnings_files.CORE_NAME, _BUDGET + 1)

        result = record_lint.lint_records(
            repo, repo / ".prawduct", ["code.py"], base, _tree(repo)
        )
        assert result["records"] == []
        assert len(_checks(result, "learnings-over-budget")) == 1


def _rules(repo: Path, name: str, lines: "list[str]", header: str = "# Learnings\n\n") -> Path:
    """A rules file built from real rule lines, for the format checks."""
    path = repo / learnings_files.RULES_DIR_REL / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "".join(line + "\n" for line in lines))
    return path


_LONG = "- " + "a long rule " * 30  # well over the line limit


class TestLearningsFormat:
    """One line per rule, no bodies, and which lines a check may read.

    The regime is decided by the corpus at the BASE tree: a compacted corpus
    fails on any violation, a not-yet-compacted one is frozen, so only lines this
    interval added are graded. Each test names the change that turns it red.
    """

    def _lint_budget(self, repo: Path, base: str) -> dict:
        return _lint(repo, [], base, _tree(repo))

    def test_a_compacted_corpus_fails_on_a_new_long_rule(self, tmp_path):
        # Red if the too-long check is removed or the limit is raised past _LONG.
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- short rule"])
        base = _commit(repo, "compliant")
        _rules(repo, "core.md", ["- short rule", _LONG])

        found = _checks(self._lint_budget(repo, base), "learnings-rule-too-long")
        assert len(found) == 1 and found[0]["line"] == 4
        assert str(learnings_files.RULE_LINE_MAX) in found[0]["detail"]

    def test_a_compacted_corpus_fails_on_a_body(self, tmp_path):
        # Red if body lines stop being flagged under a rule.
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- short rule"])
        base = _commit(repo, "compliant")
        _rules(repo, "core.md", ["- short rule", "", "The story of how we learned it."])

        found = _checks(self._lint_budget(repo, base), "learnings-rule-body")
        assert len(found) == 1 and ".session-reflected" in found[0]["detail"]

    def test_a_frozen_corpus_passes_what_it_already_held(self, tmp_path):
        """Not compacted yet: the old long rules and bodies are not this
        interval's doing, so they are not this interval's finding. Red if the
        freeze regime grades the whole file."""
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", [_LONG, "body text under it", "- short"])
        base = _commit(repo, "legacy shape")
        _rules(repo, "core.md", [_LONG, "body text under it"])  # shrank

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-rule-too-long") == []
        assert _checks(result, "learnings-rule-body") == []

    def test_a_frozen_corpus_fails_on_an_added_violation(self, tmp_path):
        # Red if the freeze regime stops grading added lines.
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", [_LONG, "old body"])
        base = _commit(repo, "legacy shape")
        _rules(repo, "core.md", [_LONG, "old body", _LONG + " and another", "new body"])

        result = self._lint_budget(repo, base)
        assert len(_checks(result, "learnings-rule-too-long")) == 1
        assert len(_checks(result, "learnings-rule-body")) == 1

    def test_a_moved_line_is_not_an_added_line(self, tmp_path):
        """A rule moved between files, or reordered, is the same text. Red if
        the added-line diff is positional rather than by content."""
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", [_LONG, "- b"])
        base = _commit(repo, "legacy shape")
        _rules(repo, "core.md", ["- b", _LONG])

        assert _checks(self._lint_budget(repo, base), "learnings-rule-too-long") == []

    def test_a_rule_moved_to_an_area_file_is_not_an_added_line(self, tmp_path):
        """Moving a legacy-shaped rule out of core.md is the over-budget remedy,
        so the frozen regime must not grade it as written in its new file. A
        genuinely new long rule in the same file is the control. Red if the
        already-held lines come from the same file's base rather than the
        corpus's."""
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", [_LONG, "body text under it", "- b"])
        base = _commit(repo, "legacy shape")
        _rules(repo, "core.md", ["- b"])
        _rules(repo, "tests.md", [_LONG, "body text under it", _LONG + " and a new one"])

        result = self._lint_budget(repo, base)
        too_long = _checks(result, "learnings-rule-too-long")
        assert [f["path"].endswith("tests.md") for f in too_long] == [True]
        assert _checks(result, "learnings-rule-body") == []

    def test_the_post_migration_move_into_core_blocks(self, tmp_path):
        """Outside the migration session, core.md is judged per file: moving rules
        into an over-cap core.md from an area file blocks, even though the
        corpus total shrank. discodon moved 19 rules area→core right after its
        migration; its migration session itself is judged on the total (next
        test), so this pins every session after it. Red if the total-corpus
        judgement leaks past the session whose base lacks core.md."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + ("- a legacy rule\n" * 3000))
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 1000)
        _rules_file(repo, "eval.md", 4000)
        base = _commit(repo, "migrated (legacy still in the tree)")
        _rules_file(repo, learnings_files.CORE_NAME, _CORE_CAP + 4000)
        _rules_file(repo, "eval.md", 1000)

        over = _checks(self._lint_budget(repo, base), "learnings-over-budget")
        assert [f["path"] for f in over] == [_CORE_REL]

    def test_the_migration_session_is_judged_on_the_total_not_the_lines(self, tmp_path):
        """The migration commit writes every line fresh, so its lines are moved,
        not authored, and the format check does not read them. Red if the
        migration session grades added lines (it would block the migration the
        framework directs)."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + (_LONG + "\n") * 60)
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules(repo, "core.md", [_LONG] * 50)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-rule-too-long") == []
        assert _checks(result, "learnings-over-budget") == []


    def test_the_migration_session_grades_no_area_file_lines_either(self, tmp_path):
        """learnings-migrate writes area files from the legacy corpus, so their
        lines are moved too. Red if the migration session reads as compliant at
        base (no new-layout file existed there), which grades every written
        area file as authored."""
        repo = _make_repo(tmp_path)
        legacy = repo / learnings_files.LEGACY_REL
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("# Learnings\n" + (_LONG + "\nand a body\n") * 10)
        base = _commit(repo, "legacy corpus")
        legacy.unlink()
        _rules(repo, "core.md", ["- short"])
        _rules(repo, "eval.md", [_LONG, "and a body"] * 10)

        result = self._lint_budget(repo, base)
        assert _checks(result, "learnings-rule-too-long") == []
        assert _checks(result, "learnings-rule-body") == []

    def test_an_unresolvable_base_counts_the_format_checks_as_not_run(self, tmp_path):
        # Red if the format counters read 0 ("ran, found nothing") there.
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", [_LONG])
        result = _lint(repo, [], "0" * 40, _tree(repo))
        assert result["counts"]["learnings-rule-too-long"] is None
        assert result["counts"]["learnings-rule-body"] is None


class TestCorpusStatus:
    """What the session briefing prints. Red if a violation stops counting."""

    def test_counts_and_compliance(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- ok", _LONG, "a body line"])
        status = record_lint.corpus_status(repo, repo / ".prawduct")
        assert status["compliant"] is False
        assert (status["too_long"], status["body"]) == (1, 1)
        assert status["core_cap_bytes"] == _CORE_CAP

    def test_a_compliant_corpus(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules(repo, "core.md", ["- ok", "- also ok"])
        assert record_lint.corpus_status(repo, repo / ".prawduct")["compliant"] is True

    def test_no_rules_tree_is_none(self, tmp_path):
        assert record_lint.corpus_status(_make_repo(tmp_path), tmp_path / ".prawduct") is None


class TestLearningsAreaDead:
    """An area file reachable by nothing is a rule nobody will ever be shown.

    The rules directory only grows, and an area file is reached by its globs or
    not at all. Rename the directory those globs name and the harness stops
    loading the file — while it sits there, valid and full of rules, looking
    exactly like a live one.
    """

    def _area(self, repo: Path, name: str, globs: list[str]) -> None:
        path = repo / learnings_files.RULES_DIR_REL / name
        path.parent.mkdir(parents=True, exist_ok=True)
        body = "\n".join(f'  - "{glob}"' for glob in globs)
        path.write_text(f"---\npaths:\n{body}\n---\n\n## a rule\n")

    def _dead(self, repo: Path) -> list[dict]:
        return _checks(
            _lint(repo, [], _tree(repo), _tree(repo)), "learnings-area-dead"
        )

    def test_globs_matching_no_tracked_file_fire(self, tmp_path):
        repo = _make_repo(tmp_path)
        self._area(repo, "engine.md", ["engine/**", "engine/*.py"])
        _commit(repo, "add a dead area")

        findings = self._dead(repo)
        assert len(findings) == 1
        assert findings[0]["path"].endswith("engine.md")
        # The globs are named, or the reader cannot tell which one to rename.
        assert "`engine/**`" in findings[0]["detail"]
        assert "fold the rules into core.md" in findings[0]["detail"]
        # The reason the check exists, and nothing that is not true: no
        # cross-check reads area files, so the finding names only the harness.
        assert (
            "the harness loads this file only when a file its globs match is read, "
            "so its rules reach no session"
        ) in findings[0]["detail"]
        assert "cross-check" not in findings[0]["detail"]

    def test_globs_matching_a_tracked_file_are_quiet(self, tmp_path):
        repo = _make_repo(tmp_path)
        self._area(repo, "code.md", ["code.py"])
        _commit(repo, "add a live area")

        assert self._dead(repo) == []

    def test_an_unscoped_area_is_exempt(self, tmp_path):
        """No `paths:` means the harness loads it unconditionally, exactly like
        `core.md` — it cannot be unreachable, so it cannot be dead."""
        repo = _make_repo(tmp_path)
        path = repo / learnings_files.RULES_DIR_REL / "always.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("## a rule that applies everywhere\n")
        _commit(repo, "add an unscoped area")

        assert self._dead(repo) == []

    def test_core_is_never_reported(self, tmp_path):
        repo = _make_repo(tmp_path)
        _rules_file(repo, learnings_files.CORE_NAME, 100)
        _commit(repo, "seed core")

        assert self._dead(repo) == []

    def test_an_untracked_area_file_is_still_matched_against_tracked_paths(
        self, tmp_path
    ):
        """Matched against `git ls-files`, not the working tree: build output and
        ignored scratch trees would keep a dead area alive, and the globs are
        meant to name code that is committed."""
        repo = _make_repo(tmp_path)
        (repo / "build").mkdir()
        (repo / "build" / "out.py").write_text("x = 1\n")
        self._area(repo, "build.md", ["build/**"])

        assert len(self._dead(repo)) == 1

    def test_an_unlistable_tree_is_unchecked_never_a_wall_of_dead_areas(
        self, tmp_path, monkeypatch
    ):
        """A glob matches nothing when nothing can be listed — reporting that as
        a dead area would blame the corpus for a broken git call."""
        repo = _make_repo(tmp_path)
        self._area(repo, "code.md", ["code.py"])
        _commit(repo, "add a live area")

        real = record_lint.evidence.run_git

        def fail(project_dir, *args, **kwargs):
            if args and args[0] == "ls-files":
                return 1, "", "fatal: not a git repository"
            return real(project_dir, *args, **kwargs)

        monkeypatch.setattr(record_lint.evidence, "run_git", fail)
        result = _lint(repo, [], _tree(repo), _tree(repo))
        assert _checks(result, "learnings-area-dead") == []
        assert any(
            "learnings-area-dead unchecked" in r for r in result["unchecked"]
        ), result["unchecked"]
        assert result["counts"]["learnings-area-dead"] is None


class TestBudgetDeclarationParsing:
    def test_absent_key_is_no_budgets_and_no_complaint(self):
        assert record_lint.parse_learnings_budgets("project_name: t\n") == ({}, [])

    def test_comments_and_blanks_are_inert_inside_the_block(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            "learnings_budgets:\n"
            "  # why these are raised\n"
            "\n"
            '  core.md: {kb: 24, reason: "swept"}\n'
            "next_key: 1\n"
            "  core.md: {kb: 99}\n"
        )
        assert malformed == []
        # A column-0 key ends the block; anything after it belongs to that key.
        assert budgets == {"core.md": {"kb": 24, "reason": "swept"}}

    def test_an_unknown_field_makes_the_entry_malformed_not_partial(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            'learnings_budgets:\n  core.md: {kb: 24, why: "swept"}\n'
        )
        assert budgets == {}
        assert malformed == ["core.md"]

    def test_a_non_integer_kb_is_malformed(self):
        budgets, malformed = record_lint.parse_learnings_budgets(
            'learnings_budgets:\n  core.md: {kb: big, reason: "swept"}\n'
        )
        assert budgets == {}
        assert malformed == ["core.md"]


# ---------------------------------------------------------------------------
# change-fragment: the one-file-per-scope change record (#1012)
# ---------------------------------------------------------------------------


def _fragment_text(scope: str, **front: str) -> str:
    keys = {"schema": "1", "type": "fix", "scope": scope, "date": "2026-10-19", "title": f"{scope} work"}
    keys.update(front)
    body = "\n".join(f"{k}: {v}" for k, v in keys.items())
    return f"---\n{body}\n---\nWhat changed.\n\n## Consumer note\nnone: fixture\n"


def _write_fragment(repo: Path, scope: str, **front: str) -> str:
    rel = f".prawduct/changes/{scope}.md"
    (repo / ".prawduct" / "changes").mkdir(parents=True, exist_ok=True)
    (repo / rel).write_text(_fragment_text(scope, **front))
    return rel


class TestChangeFragments:
    def test_a_valid_changed_fragment_is_silent(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        rel = _write_fragment(repo, "alpha")
        result = _lint(repo, [rel], base, _commit(repo))
        assert _checks(result, "change-fragment") == []
        assert result["counts"]["change-fragment"] == 0

    def test_a_schema_problem_is_a_finding_naming_its_code(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        rel = _write_fragment(repo, "alpha", type="bugfix")
        found = _checks(_lint(repo, [rel], base, _commit(repo)), "change-fragment")
        assert len(found) == 1
        assert found[0]["path"] == rel
        assert found[0]["detail"].startswith("bad-type:")

    def test_a_reopen_of_an_unknown_scope_is_a_finding(self, tmp_path):
        repo = _make_repo(tmp_path)
        base = _tree(repo)
        rel = _write_fragment(repo, "alpha-reopen-1", reopens="alpha")
        found = _checks(_lint(repo, [rel], base, _commit(repo)), "change-fragment")
        assert [f["detail"].split(":")[0] for f in found] == ["unknown-reopen-target"]

    def test_a_reopen_of_an_archived_scope_is_silent(self, tmp_path):
        # The control for the case above: the same fragment, with the scope it
        # reopens declared in the change log, must raise nothing.
        repo = _make_repo(tmp_path)
        (repo / ".prawduct" / "change-log.md").write_text(
            "# Change Log\n\n## 2026-10-01: alpha\n\n"
            "<!-- prawduct: type=fix | scope=alpha | release=v1.0.0 -->\n\nBody.\n"
        )
        base = _commit(repo)
        rel = _write_fragment(repo, "alpha-reopen-1", reopens="alpha")
        assert _checks(_lint(repo, [rel], base, _commit(repo)), "change-fragment") == []

    def test_a_fragment_the_change_deleted_is_not_read(self, tmp_path):
        repo = _make_repo(tmp_path)
        rel = _write_fragment(repo, "alpha", type="bugfix")
        base = _commit(repo)
        (repo / rel).unlink()
        result = _lint(repo, [rel], base, _commit(repo))
        assert _checks(result, "change-fragment") == []

    def test_a_pending_fragment_declares_its_scope(self, tmp_path):
        repo = _make_repo(tmp_path)
        assert not record_lint._scope_declared_in_change_log(repo / ".prawduct", "alpha")
        _write_fragment(repo, "alpha")
        assert record_lint._scope_declared_in_change_log(repo / ".prawduct", "alpha")

    def test_an_unreadable_log_leaves_the_reopen_unchecked_not_passed(self, tmp_path):
        repo = _make_repo(tmp_path)
        (repo / ".prawduct" / "change-log.md").write_bytes(b"\xff\xfe not utf-8")
        base = _commit(repo)
        rel = _write_fragment(repo, "alpha-reopen-1", reopens="alpha")
        result = _lint(repo, [rel], base, _commit(repo))
        assert _checks(result, "change-fragment") == []
        assert any("unknown-reopen-target unchecked" in u for u in result["unchecked"])
        assert result["counts"]["change-fragment"] is None


# ---------------------------------------------------------------------------
# late-requirement-record (#1034)
# ---------------------------------------------------------------------------

_LR_CHECK = "late-requirement-record"


def _lr(n: int, why: str = "operating", surfaced: str = "03") -> str:
    return f"- **LR-{n}** (2026-11-18 · why: {why} · surfaced: {surfaced}) — It must hold {n}."


def _brief(*items: str) -> str:
    body = "\n".join(items)
    return f"# Product brief\n\nScope.\n\n## Late requirements\n\n{body}\n\n## Glossary\n\nTerms.\n"


class TestLateRequirementRecord:
    """The record shape is graded on the lines a change ADDED, product-wide for
    ids, and is silent where no `## Late requirements` section exists (LR-M3)."""

    BRIEF = ".prawduct/artifacts/product-brief.md"

    def _seed(self, tmp_path: Path, *items: str) -> "tuple[Path, str]":
        repo = _make_repo(tmp_path)
        (repo / self.BRIEF).write_text(_brief(*items))
        return repo, _commit(repo, "seed brief")

    def test_a_duplicate_id_and_a_missing_why_are_one_finding_each(self, tmp_path):
        # The issue's red-first acceptance fixture.
        repo, base = self._seed(tmp_path, _lr(1), _lr(2))
        (repo / self.BRIEF).write_text(_brief(
            _lr(1), _lr(2),
            _lr(2, why="constraint"),
            "- **LR-3** (2026-11-18 · surfaced: 04) — Missing its why.",
        ))
        head = _commit(repo, "add two records")
        found = _checks(_lint(repo, [self.BRIEF], base, head), _LR_CHECK)
        assert len(found) == 2, found
        dup, missing = sorted(found, key=lambda f: f["line"])
        assert "LR-2" in dup["detail"] and "duplicate" in dup["detail"]
        assert "`why`" in missing["detail"]
        assert dup["path"] == self.BRIEF
        # The finding sits on the ADDED duplicate, never on the original.
        lines = (repo / self.BRIEF).read_text().splitlines()
        assert lines[dup["line"] - 1] == _lr(2, why="constraint")
        assert lines[missing["line"] - 1].startswith("- **LR-3**")

    def test_a_why_outside_the_fixed_set_is_a_finding(self, tmp_path):
        repo, base = self._seed(tmp_path, _lr(1))
        (repo / self.BRIEF).write_text(_brief(_lr(1), _lr(2, why="hunch")))
        found = _checks(_lint(repo, [self.BRIEF], base, _commit(repo)), _LR_CHECK)
        assert len(found) == 1 and "`why: hunch`" in found[0]["detail"]

    def test_well_formed_and_superseded_records_are_not_findings(self, tmp_path):
        repo, base = self._seed(tmp_path, _lr(1))
        superseded = _lr(1) + " SUPERSEDED 2026-11-19: replaced by LR-2."
        (repo / self.BRIEF).write_text(_brief(superseded, _lr(2)))
        result = _lint(repo, [self.BRIEF], base, _commit(repo))
        assert _checks(result, _LR_CHECK) == []
        assert result["counts"][_LR_CHECK] == 0

    def test_two_added_duplicates_are_one_finding_not_two(self, tmp_path):
        repo, base = self._seed(tmp_path)
        (repo / self.BRIEF).write_text(_brief(_lr(4), _lr(4, why="constraint")))
        found = _checks(_lint(repo, [self.BRIEF], base, _commit(repo)), _LR_CHECK)
        assert len(found) == 1 and "LR-4" in found[0]["detail"]

    def test_ids_are_unique_across_the_product_not_per_file(self, tmp_path):
        repo, _ = self._seed(tmp_path, _lr(1))
        plan = ".prawduct/artifacts/build-plan-x.md"
        base = _tree(repo)
        (repo / plan).write_text(_brief(_lr(1, why="constraint")))
        found = _checks(_lint(repo, [plan], base, _commit(repo)), _LR_CHECK)
        assert len(found) == 1
        assert found[0]["path"] == plan and self.BRIEF in found[0]["detail"]

    def test_only_added_lines_are_graded(self, tmp_path):
        # A malformed record already in history is not re-reported when an
        # unrelated well-formed one is added beside it.
        repo, base = self._seed(tmp_path, "- **LR-1** (2026-11-18) — old, malformed.")
        (repo / self.BRIEF).write_text(_brief(
            "- **LR-1** (2026-11-18) — old, malformed.", _lr(2)
        ))
        assert _checks(_lint(repo, [self.BRIEF], base, _commit(repo)), _LR_CHECK) == []

    def test_a_record_shaped_line_outside_the_section_is_not_graded(self, tmp_path):
        repo = _make_repo(tmp_path)
        notes = ".prawduct/artifacts/notes.md"
        (repo / notes).write_text("# Notes\n")
        base = _commit(repo)
        (repo / notes).write_text("# Notes\n\n- **LR-1** (bad) — not in a section.\n")
        assert _checks(_lint(repo, [notes], base, _commit(repo)), _LR_CHECK) == []

    def test_no_section_anywhere_emits_nothing(self, tmp_path, monkeypatch):
        """LR-M3: with no `## Late requirements` section the check emits no
        finding, no unchecked line, and never walks the product."""
        from lib import late_requirements

        def _no_scan(*_a, **_k):
            raise AssertionError("scanned the product with no section in the diff")

        monkeypatch.setattr(late_requirements, "scan", _no_scan)
        repo = _make_repo(tmp_path)
        doc = ".prawduct/artifacts/notes.md"
        (repo / doc).write_text("# Notes\n")
        base = _commit(repo)
        (repo / doc).write_text("# Notes\n\n- an ordinary bullet\n")
        result = _lint(repo, [doc], base, _commit(repo))
        assert _checks(result, _LR_CHECK) == []
        assert not any(u.startswith(_LR_CHECK) for u in result["unchecked"])
        assert result["counts"][_LR_CHECK] == 0

    def test_an_unreadable_product_scan_is_unchecked_not_clean(self, tmp_path, monkeypatch):
        from lib import late_requirements

        def _broken(*_a, **_k):
            raise late_requirements.ScanError("git grep failed")

        repo, base = self._seed(tmp_path)
        (repo / self.BRIEF).write_text(_brief(_lr(1)))
        head = _commit(repo)
        monkeypatch.setattr(late_requirements, "scan", _broken)
        result = _lint(repo, [self.BRIEF], base, head)
        assert result["counts"][_LR_CHECK] is None
        assert any(u.startswith(f"{_LR_CHECK} unchecked") for u in result["unchecked"])

    def test_the_check_is_rated_and_advisory(self):
        assert _LR_CHECK in record_lint.CHECKS
        assert record_lint.SEVERITY[_LR_CHECK] == "warning"
        assert _LR_CHECK not in record_lint.INNER_BLOCKING


def test_a_mixed_change_reports_python_findings_and_says_why_the_counts_are_none(tmp_path):
    """A Python finding and a test file no rule reads in one change: the finding stands,
    every count is None, and the reason given is true of the mixed case too."""
    repo = _make_repo(tmp_path)
    base = _tree(repo)
    (repo / "tests").mkdir(exist_ok=True)
    (repo / "tests" / "conftest.py").write_text("import myapp\n")
    (repo / "myapp").mkdir(exist_ok=True)
    (repo / "myapp" / "__init__.py").write_text("")
    (repo / "web").mkdir(exist_ok=True)
    (repo / "web" / "cart.test.ts").write_text("test('x', () => {})\n")
    head = _commit(repo, "mixed")
    result = _lint(repo, ["tests/conftest.py", "myapp/__init__.py", "web/cart.test.ts"], base, head)
    assert [f["check"] for f in _checks(result, "test-scope-conftest")] == ["test-scope-conftest"]
    assert result["counts"]["test-scope-conftest"] is None
    assert result["not_run_because"]["test-scope-conftest"] == determinism_lint.UNRULED_NOTE
    assert "only" not in determinism_lint.UNRULED_NOTE
