"""Tests for the F4b coverage gate — ``prawduct-hook verify-coverage``.

Gate-soundness ch.1: the gate compares the whole branch diff (+ untracked)
against the evidence, but its producer (``bin/test-reference-verify``) can only
judge Python files with symbols — so before the ``changes_unjudged`` split,
docs/config/deleted changes failed the gate by construction on every real
branch (scriob recurrence ×3, then the product neutralized the gate by
unioning the full diff into ``changes_referenced``). These tests pin the
reconciled contract:

  * files in ``changes_unjudged`` or ``changes_out_of_remit`` are reported,
    never ``missing-coverage``, each bucket under its own note (#682)
  * files deleted on the branch are never ``missing-coverage``
  * a judged file with no test reference still BLOCKS (exit 1) — the gate
    keeps its teeth where the evidence actually vouches
  * legacy evidence without the field keeps pre-split behavior (absent ⇒ empty)

The gate shipped (v1.4 F4b) with no direct test module — these are its first.
Real git repos, the real hook run in-process (`tests/_hook_inproc.py`): the gate's job is git
+ filesystem inspection, and mocking either would test nothing useful.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from _hook_inproc import EXITED_PID, run_hook

ROOT = Path(__file__).resolve().parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"


def _git(repo: Path, *args: str) -> None:
    env = os.environ.copy()
    subprocess.run(
        ["git", *args], cwd=str(repo), env=env, check=True, capture_output=True
    )


def _run_gate(repo: Path) -> subprocess.CompletedProcess:
    return run_hook("verify-coverage", cwd=repo, env={"CLAUDE_PROJECT_DIR": str(repo)})


def _write_evidence(repo: Path, **overrides) -> None:
    record = {
        "timestamp": "2026-06-10T10:00:00Z",
        "passed": 5,
        "failed": 0,
        "skipped": 0,
        "duration_seconds": 1.0,
        "command": "pytest",
        "verifier": "test-reference-verify (floor: symbol-grep)",
        "coverage_level": "referenced",
        "tests_executed": ["tests/test_core.py"],
        "changes_referenced": [],
        "changes_unjudged": [],
    }
    record.update(overrides)
    (repo / ".prawduct" / ".test-evidence.json").write_text(
        json.dumps(record, indent=2)
    )


@pytest.fixture
def gated_repo(tmp_path: Path) -> Path:
    """A repo with ``coverage_required: true``, one committed baseline, and a
    feature branch carrying a judged code change + a doc change."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    (repo / ".prawduct").mkdir()
    (repo / ".prawduct" / "project-state.yaml").write_text(
        "coverage_required: true\n"
    )
    (repo / "src").mkdir()
    (repo / "src" / "core.py").write_text("def helper():\n    return 1\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "test_core.py").write_text(
        "from src.core import helper\n\ndef test_helper():\n    assert helper() == 1\n"
    )
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "baseline")
    _git(repo, "checkout", "-q", "-b", "feature/x")
    return repo


class TestUnjudgedFilesAreNotGated:
    def test_doc_change_listed_unjudged_passes(self, gated_repo: Path):
        """A branch touching code (referenced) + a doc (unjudged) passes —
        the pre-split gate false-blocked exactly this shape."""
        (gated_repo / "src" / "core.py").write_text("def helper():\n    return 2\n")
        (gated_repo / "README.md").write_text("# docs\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "code + docs")
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_unjudged=["README.md", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "missing-coverage" not in result.stderr
        # A record written before the out-of-remit split lists non-Python here;
        # the unjudged note still names its own bucket.
        assert (
            "note: 2 changed file(s) the verifier could not judge "
            "(changes_unjudged / deleted: symbol-less or gone) — reported, "
            "not gated (level: referenced)." in result.stdout
        )
        assert "out of the verifier's remit" not in result.stdout

    def test_deleted_file_is_not_missing_coverage(self, gated_repo: Path):
        """A file deleted on the branch has nothing to test — never a
        blocker, even when the evidence doesn't list it as unjudged."""
        _git(gated_repo, "rm", "-q", "src/core.py")
        (gated_repo / "tests" / "test_core.py").write_text(
            "def test_helper_gone():\n    assert True\n"
        )
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "delete core")
        _write_evidence(
            gated_repo,
            changes_referenced=["tests/test_core.py"],
            changes_unjudged=[".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert "src/core.py" not in result.stderr
        assert result.returncode == 0, result.stderr


class TestOutOfRemitFilesAreNotGated:
    """#682: non-Python paths are reported as out of remit, under their own
    note, and never as unjudged or missing — a reader of the gate's output must
    not conclude evidence is missing."""

    def _commit_code_and_ts(self, repo: Path) -> None:
        (repo / "src" / "core.py").write_text("def helper():\n    return 2\n")
        (repo / "web").mkdir()
        (repo / "web" / "app.ts").write_text("export const a = 1;\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "code + ts")

    def test_out_of_remit_note_carries_the_records_reason(self, gated_repo: Path):
        self._commit_code_and_ts(gated_repo)
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit=["web/app.ts", ".prawduct/.test-evidence.json"],
            changes_out_of_remit_reason="not Python: for the test",
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert (
            "note: 2 changed file(s) out of the verifier's remit "
            "(changes_out_of_remit) — not Python: for the test; reported, "
            "not gated (level: referenced)." in result.stdout
        )
        assert "could not judge" not in result.stdout
        assert "ok: 1 judged changed file(s) covered" in result.stdout

    def test_out_of_remit_note_falls_back_to_a_verifier_neutral_reason(
        self, gated_repo: Path
    ):
        """Evidence from a producer that emits the bucket but no reason.

        Renegotiated (Critic R-3, rev-20261112T014213Z): the fallback was the
        Python floor's own reason ("not Python: the symbol-grep floor reads
        only Python"), which told a language-native verifier's operator that
        their files were "not Python". The field is verifier-generic, so the
        gate's fallback names no verifier; the floor's reason lives only in
        `bin/test-reference-verify`, which writes it into every record."""
        self._commit_code_and_ts(gated_repo)
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit=["web/app.ts", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        note = [ln for ln in result.stdout.splitlines() if "changes_out_of_remit" in ln]
        assert note == [
            "note: 2 changed file(s) out of the verifier's remit "
            "(changes_out_of_remit) — the verifier that wrote this record does "
            "not read them, and the record gives no reason; reported, not gated "
            "(level: referenced)."
        ], result.stdout
        assert "Python" not in note[0]

    def test_the_two_buckets_are_reported_under_their_own_counts(
        self, gated_repo: Path
    ):
        (gated_repo / "src" / "core.py").write_text("def helper():\n    return 2\n")
        (gated_repo / "src" / "consts.py").write_text("LIMIT = 1\n")
        (gated_repo / "README.md").write_text("# docs\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "mixed")
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_unjudged=["src/consts.py"],
            changes_out_of_remit=["README.md", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "note: 2 changed file(s) out of the verifier's remit" in result.stdout
        assert "note: 1 changed file(s) the verifier could not judge" in result.stdout

    def test_an_out_of_remit_executable_file_is_not_missing_coverage(
        self, gated_repo: Path
    ):
        """A `.ts` is executable (`is_executable_path`), so only the evidence's
        declaration keeps it out of `missing` — the control below shows the same
        file blocks when undeclared."""
        self._commit_code_and_ts(gated_repo)
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit=["web/app.ts", ".prawduct/.test-evidence.json"],
        )
        assert _run_gate(gated_repo).returncode == 0

        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit=[".prawduct/.test-evidence.json"],
        )
        control = _run_gate(gated_repo)
        assert control.returncode == 1
        assert "missing-coverage: web/app.ts" in control.stderr

    def test_a_change_in_only_an_unread_language_is_never_called_covered(
        self, gated_repo: Path
    ):
        """A product whose change is all Swift: the verifier read none of it,
        so the gate judged nothing. It must not gate on files it cannot vouch
        for (exit 0), and must not close on an `ok:` that reads as a coverage
        pass either — architecture.md's per-file dispatch norm: a language
        with no rules is never reported as passed. A prose-only change keeps
        its `ok: 0` (`test_a_declared_bucket_still_takes_precedence`): nothing
        there needed a test."""
        (gated_repo / "Sources").mkdir()
        (gated_repo / "Sources" / "App.swift").write_text("let a = 1\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "swift only")
        _write_evidence(
            gated_repo,
            changes_referenced=[],
            changes_out_of_remit=["Sources/App.swift", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "ok:" not in result.stdout
        assert (
            "unchecked: no changed file was judged; 1 of the 2 out-of-remit "
            "file(s) could be executed by a test and were not read"
        ) in result.stdout

    def test_a_config_only_change_is_unchecked_too(self, gated_repo: Path):
        """Config a test could execute (`is_executable_path`) is just as unread
        as Swift: the line names what was not read, not a language."""
        (gated_repo / "pyproject.toml").write_text("[project]\nname = 'x'\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "config only")
        _write_evidence(
            gated_repo,
            changes_referenced=[],
            changes_out_of_remit=["pyproject.toml", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "unchecked: no changed file was judged; 1 of the 2" in result.stdout
        assert "ok:" not in result.stdout

    def test_a_deleted_out_of_remit_file_leaves_nothing_unchecked(
        self, gated_repo: Path
    ):
        """A verifier may list a deleted path as out of remit. Nothing is left
        on disk to test, so it does not turn the result into `unchecked:`."""
        (gated_repo / "Sources").mkdir()
        (gated_repo / "Sources" / "Old.swift").write_text("let a = 1\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "add swift")
        _git(gated_repo, "checkout", "-q", "main")
        _git(gated_repo, "merge", "-q", "--ff-only", "feature/x")
        _git(gated_repo, "checkout", "-q", "feature/x")
        _git(gated_repo, "rm", "-q", "Sources/Old.swift")
        _git(gated_repo, "commit", "-q", "-m", "delete swift")
        _write_evidence(
            gated_repo,
            changes_referenced=[],
            changes_out_of_remit=["Sources/Old.swift", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "unchecked:" not in result.stdout
        assert "ok: 0 judged changed file(s) covered" in result.stdout

    def test_wrong_typed_out_of_remit_fields_are_schema_violations(
        self, gated_repo: Path
    ):
        self._commit_code_and_ts(gated_repo)
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit="not-a-list",
        )
        result = _run_gate(gated_repo)
        assert result.returncode == 1
        assert "changes_out_of_remit" in result.stderr

        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_out_of_remit_reason=["not", "a", "string"],
        )
        result = _run_gate(gated_repo)
        assert result.returncode == 1
        assert "changes_out_of_remit_reason" in result.stderr


class TestJudgedGapsStillBlock:
    def test_judged_file_missing_reference_blocks(self, gated_repo: Path):
        """The gate keeps its teeth: a Python file in neither list is a real
        gap and exits 1 with the per-file missing-coverage line."""
        (gated_repo / "src" / "untested.py").write_text(
            "def lonely():\n    return None\n"
        )
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "untested code")
        _write_evidence(
            gated_repo,
            changes_unjudged=[".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: src/untested.py" in result.stderr

    def test_only_listed_files_are_skipped_unlisted_judged_gaps_still_block(
        self, gated_repo: Path
    ):
        """Scope of the skip: a file in changes_unjudged is taken on the
        producer's word (the gate's threat model is honest-agent guidance —
        `changes_referenced` was always equally producer-attested); the
        contract pinned here is that the skip is PER-LISTED-FILE, so an
        unlisted judged file still blocks alongside a listed one."""
        (gated_repo / "src" / "a.py").write_text("def a():\n    return 1\n")
        (gated_repo / "src" / "b.py").write_text("def b():\n    return 2\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "two files")
        _write_evidence(
            gated_repo,
            changes_unjudged=["src/a.py", ".prawduct/.test-evidence.json"],
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: src/b.py" in result.stderr
        assert "src/a.py" not in result.stderr


class TestLegacyEvidenceCompat:
    def test_evidence_without_unjudged_field_keeps_old_behavior(
        self, gated_repo: Path
    ):
        """Product-authored evidence predating the field: absent ⇒ empty, so
        an on-disk file not in changes_referenced still blocks — the producer
        that doesn't declare unjudged files gets the old contract.

        **Re-anchored from `NOTES.md` to a `.py` (COV-8R2K).** The old subject
        proved the legacy contract through a file the gate should never have
        been gating in the first place: prose is not executable, so a
        missing-coverage line on it was the defect, not the contract. The
        contract this case is named for — absent field means empty, not
        lenient — needs a subject the gate legitimately owns.
        """
        (gated_repo / "src" / "legacy.py").write_text("def legacy():\n    return 0\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "undeclared code")
        _write_evidence(gated_repo, changes_referenced=[])
        # Strip the new field to simulate a legacy/product writer.
        evidence_path = gated_repo / ".prawduct" / ".test-evidence.json"
        record = json.loads(evidence_path.read_text())
        del record["changes_unjudged"]
        evidence_path.write_text(json.dumps(record))

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: src/legacy.py" in result.stderr

    def test_wrong_typed_unjudged_field_is_schema_violation(
        self, gated_repo: Path
    ):
        (gated_repo / "src" / "core.py").write_text("def helper():\n    return 3\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "change")
        _write_evidence(
            gated_repo,
            changes_referenced=["src/core.py"],
            changes_unjudged="not-a-list",
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "changes_unjudged" in result.stderr


class TestNonExecutableFilesAreNotGated:
    """COV-8R2K — the floor measures whether a test REFERENCES a file, so it
    may only be applied to files a test could execute.

    The floor is a symbol grep. Applied to prose it demands a reference that
    can only be satisfied by a token test naming the file, and
    `review-protocol.md` Goal 1 records a missing-coverage line as BLOCKING per
    file with no softening — so a chunk whose deliverables legitimately include
    a `.md` had no honest way through.

    **Reachable, despite looking dormant.** A freshly-run stock
    `bin/test-reference-verify` routes non-Python into `changes_out_of_remit`,
    which masks the symptom. The gate recomputes `changed` at gate time,
    independently of when the evidence was written, so any misalignment reopens
    it: evidence written before a doc edit, product-authored evidence, legacy
    evidence with no field, or a `coverage_level: executed` verifier. These
    fixtures reproduce that window by declaring nothing unjudged.
    """

    def test_a_prose_file_is_a_note_not_a_blocker(self, gated_repo: Path):
        (gated_repo / "NOTES.md").write_text("notes\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "doc only")
        _write_evidence(gated_repo, changes_referenced=[], changes_unjudged=[])

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "missing-coverage" not in result.stderr
        assert "no test can execute" in result.stdout
        assert "NOTES.md" in result.stdout, (
            "reported, not gated — a silent exemption teaches the operator "
            "nothing about why the file was let through"
        )

    def test_framework_state_is_a_note_not_a_blocker(self, gated_repo: Path):
        """The item's second repro: a branch editing `project-state.yaml` on an
        otherwise-clean tree exited 1 with a missing-coverage line."""
        (gated_repo / ".prawduct" / "project-state.yaml").write_text(
            "coverage_required: true\nproject_name: x\n"
        )
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "state edit")
        _write_evidence(gated_repo, changes_referenced=[], changes_unjudged=[])

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "missing-coverage" not in result.stderr

    def test_a_governance_protected_md_is_also_not_executable(
        self, gated_repo: Path
    ):
        """Protection makes fork-skill prose review-worthy, which is a
        different claim from testable. A second suffix table would have had to
        answer this one way; deriving it from `is_judgeable_path` plus the
        single `.md` clause answers it correctly."""
        (gated_repo / "methodology").mkdir()
        (gated_repo / "methodology" / "building.md").write_text("# build\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "governance prose")
        _write_evidence(gated_repo, changes_referenced=[], changes_unjudged=[])

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "missing-coverage" not in result.stderr

    def test_the_gate_keeps_its_teeth_on_a_mixed_change(self, gated_repo: Path):
        """The true-positive guard. Without it the exemption above could be a
        gate that stopped gating: an uncovered `.py` shipped beside the prose
        must still block, and must still be named."""
        (gated_repo / "NOTES.md").write_text("notes\n")
        (gated_repo / "src" / "untested.py").write_text("def lonely():\n    return 1\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "prose + untested code")
        _write_evidence(gated_repo, changes_referenced=[], changes_unjudged=[])

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: src/untested.py" in result.stderr
        assert "missing-coverage: NOTES.md" not in result.stderr

    def test_a_product_owned_config_file_still_gates(self, gated_repo: Path):
        """The recorded residual, pinned so it is a decision and not a silent
        gap: a non-code config OUTSIDE the metadata boundary is still
        executable by this reading and still blocks. Closing it needs the
        `coverage_exempt_paths:` knob COV-6T3P asks the owner for."""
        (gated_repo / "config").mkdir()
        (gated_repo / "config" / "app.yaml").write_text("debug: true\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "config")
        _write_evidence(gated_repo, changes_referenced=[], changes_unjudged=[])

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: config/app.yaml" in result.stderr

    def _declare(self, repo: Path, extra: str = "") -> None:
        """Declare on the integration branch and bring it into the feature
        branch, where a declaration is in force."""
        _git(repo, "checkout", "-q", "main")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "coverage_required: true\nstatic_content_prefixes:\n  - design/\n" + extra
        )
        _git(repo, "commit", "-q", "-am", "declare")
        _git(repo, "checkout", "-q", "feature/x")
        _git(repo, "merge", "-q", "--no-edit", "main")

    def _add_static(self, repo: Path) -> None:
        (repo / "design").mkdir(exist_ok=True)
        (repo / "design" / "site.css").write_text("body { margin: 0 }\n")
        _git(repo, "add", ".")
        _git(repo, "commit", "-q", "-m", "static")
        _write_evidence(repo, changes_referenced=[], changes_unjudged=[])

    def test_declared_static_content_is_a_note_not_a_blocker(self, gated_repo: Path):
        """#1239: nothing executes a declared static file, so the floor asks no
        test to reference it, and says so rather than dropping it silently."""
        self._declare(gated_repo)
        self._add_static(gated_repo)

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert "missing-coverage" not in result.stderr
        assert "design/site.css" in result.stdout

    def test_the_same_file_undeclared_still_gates(self, gated_repo: Path):
        self._add_static(gated_repo)

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: design/site.css" in result.stderr

    def test_an_uncommitted_declaration_exempts_nothing(self, gated_repo: Path):
        """The floor judges the committed diff, so it reads HEAD's declaration.
        One only in the working tree must not exempt a committed file."""
        self._add_static(gated_repo)
        (gated_repo / ".prawduct" / "project-state.yaml").write_text(
            "coverage_required: true\nstatic_content_prefixes:\n  - design/\n"
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: design/site.css" in result.stderr

    def test_a_declaration_only_this_branch_carries_exempts_nothing(self, gated_repo: Path):
        """A governance change cannot supply its own authority: a branch that
        declares its own files static still owes them a test reference."""
        (gated_repo / ".prawduct" / "project-state.yaml").write_text(
            "coverage_required: true\nstatic_content_prefixes:\n  - design/\n"
        )
        self._add_static(gated_repo)  # commits the declaration with the file

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: design/site.css" in result.stderr

    def test_a_coupled_prefix_under_the_declaration_still_gates(self, gated_repo: Path):
        """A path a test reads as data is never static, here as at the
        freshness check."""
        self._declare(gated_repo, "suite_coupled_prefixes:\n  - design/\n")
        self._add_static(gated_repo)

        result = _run_gate(gated_repo)

        assert result.returncode == 1
        assert "missing-coverage: design/site.css" in result.stderr

    @pytest.mark.parametrize(
        "bucket,note",
        [
            ("changes_unjudged", "the verifier could not judge"),
            ("changes_out_of_remit", "out of the verifier's remit"),
        ],
    )
    def test_a_declared_bucket_still_takes_precedence(
        self, gated_repo: Path, bucket: str, note: str
    ):
        """Bucket order is asserted rather than assumed: a file the verifier
        disclaimed (either bucket) is out of jurisdiction whatever its suffix,
        so it is reported by its own note and counted once, not twice."""
        (gated_repo / "NOTES.md").write_text("notes\n")
        _git(gated_repo, "add", ".")
        _git(gated_repo, "commit", "-q", "-m", "doc only")
        _write_evidence(
            gated_repo, changes_referenced=[], **{bucket: ["NOTES.md"]}
        )

        result = _run_gate(gated_repo)

        assert result.returncode == 0, result.stderr
        assert f"note: 1 changed file(s) {note}" in result.stdout
        nonexec_lines = [
            line for line in result.stdout.splitlines()
            if "no test can execute" in line
        ]
        assert all("NOTES.md" not in line for line in nonexec_lines), (
            "a disclaimed file counted in both buckets would be reported twice "
            "and subtracted twice from the covered count"
        )
        assert "ok: 0 judged changed file(s) covered" in result.stdout


def _now_ts() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TestVoidRecordGetsTheSuiteRemedy:
    """#1181: the recorder's write-ahead void is not a run. verify-coverage must
    answer with `gates.suite_remedy`'s remedy for the state the record is in,
    not "emit F4a fields" and not a coverage verdict over empty lists."""

    @pytest.fixture(autouse=True)
    def _fixed_hostname(self, monkeypatch):
        """The stamp and the gate both name this host; a fixed name keeps them equal without
        either asking the machine."""
        monkeypatch.setattr("socket.gethostname", lambda: "test-host")

    @staticmethod
    def _void(repo: Path, stamp: dict, **overrides) -> None:
        fields = dict(
            passed=0,
            verifier="none (no record has landed)",
            changes_referenced=[],
            void="record attempt at now (x) did not complete",
            void_counts_from=None,
            degraded="record attempt did not complete",
            in_progress=stamp,
        )
        fields.update(overrides)
        _write_evidence(repo, **fields)

    @staticmethod
    def _dead_stamp() -> dict:
        from lib import record_progress

        return {
            "pid": EXITED_PID,  # a pid no process can hold
            "host": record_progress.this_host(),
            "started_at": "2026-11-15T10:00:00Z",
            "command": "x",
        }

    @pytest.mark.uncacheable(
        "its subject is a live recorder process the gate probes through the process table"
    )
    def test_a_stub_in_progress_says_wait(self, gated_repo: Path):
        from lib import gates, record_progress

        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        try:
            stamp = record_progress.stamp("x", _now_ts())
            stamp["pid"] = child.pid  # a live recorder that is not the gate
            self._void(gated_repo, stamp)
            result = _run_gate(gated_repo)
        finally:
            child.kill()
            child.wait()
        assert result.returncode == 1
        assert gates.WAIT_FOR_RUN in result.stderr
        assert "F4a" not in result.stderr and "missing-coverage" not in result.stderr

    def test_an_interrupted_stub_says_run(self, gated_repo: Path):
        from lib import gates

        self._void(gated_repo, self._dead_stamp())
        result = _run_gate(gated_repo)
        assert result.returncode == 1
        assert gates.RUN_AND_RECORD in result.stderr
        assert "F4a" not in result.stderr and "missing-coverage" not in result.stderr

    def test_a_void_carrying_a_prior_runs_coverage_behaves_as_before(
        self, gated_repo: Path
    ):
        """A void over a run that had coverage fields keeps them and is judged
        on them (the degraded-is-accepted contract in the docstring)."""
        self._void(
            gated_repo,
            self._dead_stamp(),
            void_counts_from="2026-11-14T10:00:00Z",
            verifier="test-reference-verify (floor: symbol-grep)",
        )
        result = _run_gate(gated_repo)
        assert "record attempt" not in result.stderr
        assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "rel", ["skills/critic/goals-1-3.md", "skills/critic/review-protocol.md"]
)
def test_the_critic_reads_unchecked_as_neither_a_pass_nor_a_finding(rel: str):
    """The Critic is the gate's reader, and its Symbol coverage row once acted
    only on exit 1, so an exit-0 `unchecked:` would be recorded as covered. Both
    payloads carry the row (chunk mode reads goals-1-3.md alone), so both are
    read, each bound to its own Symbol coverage line."""
    rows = [
        line for line in (ROOT / rel).read_text().splitlines()
        if line.startswith("- **Symbol coverage:**")
    ]
    assert len(rows) == 1, rel
    assert "Exit 0 with `unchecked:` → neither a pass nor a finding." in rows[0]
