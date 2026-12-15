"""Tests for the PR gate commands — ``check-pr-hygiene`` and ``check-pr-body``.

Both are read-only gates the `/prawduct:pr` flow runs by command. Each test
names the input that must trip it, and the fixture is built so that input is
the only thing between a pass and the result asserted: a guard test whose
fixture cannot reach the guard passes forever.

The PR template layouts below are built from GitHub's documented rules (read
2026-11-11, recorded in the build plan's Constraints): one
``pull_request_template`` in the root, ``docs/`` or ``.github/``, the filename
case-insensitive and taking an extension such as ``.md`` or ``.txt``; several
templates in a ``PULL_REQUEST_TEMPLATE/`` subdirectory of any of those.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
HOOK = REPO_ROOT / "plugin" / "bin" / "prawduct-hook"

sys.path.insert(0, str(REPO_ROOT / "plugin"))
from lib import evidence, pr_gate  # noqa: E402
from _hook_inproc import run_hook  # noqa: E402


# --- fixtures ---------------------------------------------------------------


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    return subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True, text=True, env=env, timeout=30
    )


def _fragment(scope: str, closes: list[str]) -> str:
    closes_line = f"closes: [{', '.join(closes)}]\n" if closes else ""
    return (
        "---\n"
        "schema: 1\n"
        "type: feature\n"
        f"scope: {scope}\n"
        "date: 2026-11-11\n"
        "title: the widget arrives\n"
        f"{closes_line}"
        "---\n"
        "The widget arrives.\n\n"
        "## Consumer note\n"
        "none: internal\n"
    )


def _repo(
    tmp_path: Path,
    *,
    base_branch: str = "develop",
    state_extra: str = "",
    backlog: str | None = None,
    closes: list[str] | None = None,
    branch_files: dict[str, str] | None = None,
) -> Path:
    """A governed repo: ``develop`` carries the base, ``feat/widget`` one commit.

    ``closes`` writes the branch's change fragment; ``backlog`` the markdown
    backlog at the base; ``branch_files`` anything else the branch adds.
    """
    repo = tmp_path / "repo"
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "develop")
    (repo / "app.py").write_text("print(1)\n")
    (repo / ".prawduct" / "project-state.yaml").write_text(
        f"project_name: fixture\nbase_branch: {base_branch}\n{state_extra}"
    )
    if backlog is not None:
        (repo / ".prawduct" / "backlog.md").write_text(backlog)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")

    _git(repo, "checkout", "-q", "-b", "feat/widget")
    (repo / "app.py").write_text("print(2)\n")
    if closes is not None:
        (repo / ".prawduct" / "changes").mkdir(exist_ok=True)
        (repo / ".prawduct" / "changes" / "widget.md").write_text(_fragment("widget", closes))
    for rel, text in (branch_files or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "feat(widget): the widget thing")
    return repo


def _run(repo: Path, *args: str, cwd: Path | None = None) -> subprocess.CompletedProcess:
    """`prawduct-hook <args>` in-process (`tests/_hook_inproc.py`); `CLAUDE_PLUGIN_ROOT` stays
    unset, as run_hook strips it."""
    return run_hook(*args, cwd=cwd or repo, env={"CLAUDE_PROJECT_DIR": str(repo)})


def _refusals(repo: Path, guard: str) -> list[dict]:
    read = evidence.read_facts(repo)
    return [
        f for f in evidence.facts_of_kind(read, "guard-refusal")
        if (f.get("body") or {}).get("guard") == guard
    ]


@pytest.fixture
def real_test_evidence():
    """Requested by a test that runs the real test-evidence check (see below)."""


@pytest.fixture(autouse=True)
def _suite_answered_elsewhere(request, monkeypatch):
    """Fixture repos here record no suite run, so a test of another result could
    meet the test-evidence check instead of its own input. Every test stubs that
    check out unless it requests ``real_test_evidence``, which keeps the input a
    test names the only thing between a pass and its result."""
    if "real_test_evidence" in request.fixturenames:
        return
    monkeypatch.setattr(pr_gate, "_test_evidence", lambda _d: [])


BACKLOG = (
    "# Backlog\n\n"
    "## Open\n\n"
    "- **[BKL-0PEN]** A thing still to do\n"
    "  `effort: S · impact: S · area: core · source: builder · added: 2026-11-01 · status: open`\n\n"
    "## Archive\n\n"
    "- **[BKL-D0NE]** A thing already done\n"
    "  `effort: S · impact: S · area: core · source: builder · added: 2026-11-01 · status: done`\n"
)


# --- check-pr-hygiene: answering at all --------------------------------------


class TestHygieneAnswers:
    def test_an_unresolvable_base_exits_3(self, tmp_path):
        """Input that trips it: `base_branch:` names a branch no ref resolves.
        No base means no interval, so nothing can be answered."""
        repo = _repo(tmp_path, base_branch="no-such-branch")
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 3, (r.stdout, r.stderr)
        assert "could not answer" in r.stderr
        assert "base" in r.stderr

    def test_an_unresolvable_base_exits_3_under_json_too(self, tmp_path):
        repo = _repo(tmp_path, base_branch="no-such-branch")
        r = _run(repo, "check-pr-hygiene", "--json")
        assert r.returncode == 3
        data = json.loads(r.stdout)
        assert data["exit"] == 3 and data["error"]

    def test_a_clean_branch_prints_one_line(self, tmp_path):
        """The control: same fixture, nothing for any result to find."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert len(r.stdout.strip().splitlines()) == 1, r.stdout
        assert "nothing to report" in r.stdout

    def test_an_unknown_argument_is_a_usage_error(self, tmp_path):
        repo = _repo(tmp_path)
        r = _run(repo, "check-pr-hygiene", "--nope")
        assert r.returncode == 2
        assert "--nope" in r.stderr


# --- check-pr-hygiene: the suite is owed at the PR ---------------------------


def _tree(repo: Path, rev: str) -> str:
    return _git(repo, "rev-parse", f"{rev}^{{tree}}").stdout.strip()


def _record_run(repo: Path, tree: str, *, failed: int = 0) -> None:
    """A whole-suite record as the recorder writes it, stamped with the tree its
    run met. No session marker exists in these fixtures, so only the tree
    comparison can call it current: nothing here depends on the clock."""
    (repo / ".prawduct" / ".test-evidence.json").write_text(json.dumps({
        "timestamp": "2026-12-15T00:00:00Z", "passed": 3, "failed": failed, "skipped": 0,
        "duration_seconds": 1.0, "command": "pytest", "evidence_tree": tree,
        "failed_tests": [f"tests/test_app.py::test_{i}" for i in range(failed)],
        "verifier": "fixture", "tests_executed": [], "changes_referenced": [],
        "coverage_level": "referenced",
    }))


@pytest.mark.usefixtures("real_test_evidence")
class TestTestEvidence:
    def test_a_green_run_on_the_base_tree_is_refused_and_recorded(self, tmp_path):
        """Input that trips it: the run met the base's tree, and the branch has
        since changed `app.py`. The real verdict answers, and the refusal names
        the remedy `test-status` prints."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        _record_run(repo, _tree(repo, "develop"))
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "test-evidence (refuse)" in r.stdout
        assert "test-evidence record" in r.stdout
        facts = _refusals(repo, pr_gate.HYGIENE_GUARD)
        assert [f["body"]["reason"] for f in facts] == ["test-evidence"]

    def test_the_same_run_on_this_tree_passes(self, tmp_path):
        """The control: the same record, stamped with the branch's own tree."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        _record_run(repo, _tree(repo, "HEAD"))
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "nothing to report" in r.stdout

    def test_a_red_run_on_an_older_tree_is_refused_not_warned(self, tmp_path):
        """Input that trips it: a red whole run on the base's tree, then fix
        commits, with no whole run since (the record a fix round cleared by
        narrow reruns leaves). That evidence is stale, so it is refused; the
        red-run warning is only for a run that met this tree."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        _record_run(repo, _tree(repo, "develop"), failed=2)
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "test-evidence (refuse)" in r.stdout
        assert "test-evidence-red" not in r.stdout

    def test_a_red_run_on_this_tree_warns_and_does_not_refuse(self, tmp_path):
        """Input that trips it: the run that met this tree failed. The review
        owns that red (its BLOCKING finding, and the waiver for failures the base
        already had), so this check names it as a warning and exits 0."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        _record_run(repo, _tree(repo, "HEAD"), failed=2)
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "test-evidence-red (warning)" in r.stdout
        assert "test-evidence (refuse)" not in r.stdout

    def test_a_product_with_no_suite_owes_no_run(self, tmp_path):
        """No record on disk and no run in the store reads as a product with no
        suite, as the Critic's own stale-evidence guard reads it. A judgeable
        branch then opens; refusing would leave nothing to run."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "nothing to report" in r.stdout

    def test_a_doc_only_branch_owes_no_run(self, tmp_path):
        """The flow sends a doc-only branch to this step without a suite run. The
        record here met the base's tree and the branch adds only `docs/notes.md`:
        the same stale record that refuses a code branch passes this one."""
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        _git(repo, "init", "-q", "-b", "develop")
        (repo / "app.py").write_text("print(1)\n")
        (repo / ".prawduct" / "project-state.yaml").write_text(
            "project_name: fixture\nbase_branch: develop\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        _git(repo, "checkout", "-q", "-b", "docs/notes")
        (repo / "docs").mkdir()
        (repo / "docs" / "notes.md").write_text("# Notes\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "docs: notes")
        _record_run(repo, _tree(repo, "develop"), failed=2)
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "nothing to report" in r.stdout

    def test_a_run_in_progress_is_told_to_wait(self, tmp_path, monkeypatch):
        """A stale verdict while a run is recording refuses with the wait remedy,
        never 'run the suite', which would start a second run on top of it."""
        from lib import critic_consolidate, gates
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        monkeypatch.setattr(critic_consolidate, "_stale_test_evidence", lambda _d: "a run is going")
        monkeypatch.setattr(gates, "suite_remedy",
                            lambda _d: gates.SuiteStep(gates.SUITE_RUNNING, gates.WAIT_FOR_RUN))
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "test-status --wait" in r.stdout


# --- check-pr-hygiene: the closure check -------------------------------------


class TestClosuresMarkdownBackend:
    def test_an_id_the_backlog_does_not_know_warns(self, tmp_path):
        """Input that trips it: `closes: [BKL-GH0S]`, an id in neither file."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["BKL-GH0S"])
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, r.stderr
        assert "closes-unresolved" in r.stdout
        assert "BKL-GH0S" in r.stdout

    def test_a_warning_lands_one_fact_and_a_rerun_lands_none(self, tmp_path):
        """Input that trips it: `closes: [BKL-GH0S]`. A warning's yield is a
        query like a refusal's: one `guard-refusal` fact under `pr-hygiene`
        with the result's name as the reason, the same event on a re-run of
        the unchanged branch."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["BKL-GH0S"])
        assert _run(repo, "check-pr-hygiene").returncode == 0
        facts = _refusals(repo, pr_gate.HYGIENE_GUARD)
        assert len(facts) == 1, facts
        assert facts[0]["body"]["reason"] == "closes-unresolved"
        assert facts[0]["body"]["results"] == {"closes-unresolved": ["BKL-GH0S"]}
        assert _run(repo, "check-pr-hygiene").returncode == 0
        assert len(_refusals(repo, pr_gate.HYGIENE_GUARD)) == 1

    def test_a_clean_branch_and_an_unchecked_warning_land_no_fact(self, tmp_path):
        """Controls: nothing found records nothing, and a closure check that
        could not look (no backlog file) found nothing either."""
        clean = _repo(tmp_path / "clean", backlog=BACKLOG, closes=["BKL-D0NE"])
        assert _run(clean, "check-pr-hygiene").returncode == 0
        assert _refusals(clean, pr_gate.HYGIENE_GUARD) == []
        blind = _repo(tmp_path / "blind", closes=["BKL-0PEN"])
        r = _run(blind, "check-pr-hygiene")
        assert "unchecked" in r.stdout
        assert _refusals(blind, pr_gate.HYGIENE_GUARD) == []

    def test_information_results_land_no_fact(self, tmp_path, monkeypatch):
        """`chunks-open` and the rest are not a control firing."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=[])
        monkeypatch.setattr(pr_gate, "_chunks_open", lambda _d: [
            pr_gate.Result("chunks-open", pr_gate.INFO, ["Chunk 02: x"])])
        assert pr_gate.hygiene_cmd(repo, []) == 0
        assert _refusals(repo, pr_gate.HYGIENE_GUARD) == []

    def test_an_id_still_open_warns(self, tmp_path):
        """Input that trips it: `closes: [BKL-0PEN]`, an item under `## Open`
        on the branch's own backlog — the archive rides the branch, so a close
        the branch claims should have moved it."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["BKL-0PEN"])
        r = _run(repo, "check-pr-hygiene", "--json")
        assert r.returncode == 0, r.stderr
        results = {res["name"]: res for res in json.loads(r.stdout)["results"]}
        assert "closes-still-open" in results, results
        assert any("BKL-0PEN" in item for item in results["closes-still-open"]["items"])
        assert results["closes-still-open"]["severity"] == "warning"

    def test_an_archived_id_is_a_clean_close(self, tmp_path):
        """The control for both above: the archived item reports nothing."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["BKL-D0NE"])
        r = _run(repo, "check-pr-hygiene", "--json")
        data = json.loads(r.stdout)
        assert data["results"] == [], data

    def test_an_issue_id_on_a_markdown_backend_is_unchecked_not_clean(self, tmp_path):
        """The markdown backlog cannot say whether a GitHub issue is open; saying
        nothing would read as reconciled."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["owner/repo#41"])
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0
        assert "unchecked" in r.stdout and "owner/repo#41" in r.stdout

    def test_no_backlog_file_is_unchecked_not_clean(self, tmp_path):
        repo = _repo(tmp_path, closes=["BKL-0PEN"])
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0
        assert "unchecked" in r.stdout
        assert "nothing to report" not in r.stdout

    def test_a_legacy_log_entry_is_unchecked_not_clean(self, tmp_path):
        """Input that trips it: the branch records its change only in the
        single-file log, which this check does not read."""
        repo = _repo(
            tmp_path,
            backlog=BACKLOG,
            branch_files={".prawduct/change-log.md": "# Change Log\n\n## 2026-11-11: x\n"},
        )
        r = _run(repo, "check-pr-hygiene")
        assert "unchecked" in r.stdout and "change-log.md" in r.stdout


class TestClosuresIssuesBackend:
    STATE = "backlog_service_repo: owner/repo\n"

    @staticmethod
    def _envelope(data: dict) -> dict:
        """The shape `cachequery.resolve` actually returns: `resolved` inside `data`."""
        return {"status": "ok", "data": data, "warnings": []}

    def _resolver(self, table: dict):
        def _resolve(project_dir, *, scope, id_raw, now, default_owner=None):
            assert scope == "owner/repo"
            return table[id_raw]
        return _resolve

    def test_an_open_id_is_owed_at_merge_and_a_malformed_one_warns(self, tmp_path, monkeypatch):
        """Inputs that trip it: `#41` resolves open (owed: GitHub closes it from
        the PR description), `owner/repo#x` is no id spelling at all — no backlog
        could resolve it, so it stays a finding. `resolve` reports the spelling's
        complaint as `reason`, which is the shape it returns for one."""
        import lib.backlog.cachequery as cq

        repo = _repo(tmp_path, state_extra=self.STATE, closes=["owner/repo#41", "owner/repo#x", "owner/repo#7"])
        monkeypatch.setattr(cq, "resolve", self._resolver({
            "owner/repo#41": self._envelope({"resolved": True, "dead": False, "status": "open", "title": "the widget"}),
            "owner/repo#x": self._envelope({
                "resolved": False, "reason": "issue number after '#' must be digits, got 'x'",
            }),
            "owner/repo#7": self._envelope({"resolved": True, "dead": True, "status": "closed"}),
        }))
        report = pr_gate.hygiene(repo)
        assert report.error is None, report.error
        results = {r.name: r for r in report.results}
        assert set(results) == {"close-owed-at-merge", "closes-unresolved"}, results
        assert results["close-owed-at-merge"].severity == "information"
        assert any("owner/repo#41" in i for i in results["close-owed-at-merge"].items)
        assert not any("#7" in i for i in results["close-owed-at-merge"].items)
        assert any("owner/repo#x" in i for i in results["closes-unresolved"].items)
        assert results["closes-unresolved"].unchecked is None
        # Never the markdown-only result on this backend.
        assert "closes-still-open" not in results
        assert pr_gate.hygiene_exit(report) == 0

    def test_a_well_formed_id_the_cache_does_not_hold_is_unchecked_not_unresolved(
        self, tmp_path, monkeypatch
    ):
        """#1195. The local cache can be stale or partial, so a miss on a
        well-formed id — an issue spelling or a `PFX` alias — says the cache
        could not answer; it is never "the backlog does not resolve". An id on
        another repo is one this single-repo store never holds and a rebuild
        would not fetch, so it names the lookup that can answer instead.
        `resolve`'s miss on a well-formed issue spelling carries `reason: None`."""
        import lib.backlog.cachequery as cq

        miss = self._envelope({"resolved": False, "reason": None})
        repo = _repo(tmp_path, state_extra=self.STATE, closes=["owner/repo#99", "BKL-7M4Q", "other/repo#5"])
        monkeypatch.setattr(cq, "resolve", self._resolver({
            "owner/repo#99": miss,
            "BKL-7M4Q": self._envelope({
                "resolved": False, "reason": "unrecognized ID spelling 'BKL-7M4Q' (expected owner/repo#number)",
            }),
            "other/repo#5": miss,
        }))
        report = pr_gate.hygiene(repo)
        results = {r.name: r for r in report.results}
        assert set(results) == {"closes-unresolved"}, results
        result = results["closes-unresolved"]
        assert result.items == [], "a cache miss is not a finding"
        assert result.unchecked is not None
        stale_part, _, other_part = result.unchecked.partition("; ")
        assert "owner/repo#99" in stale_part and "BKL-7M4Q" in stale_part
        assert "prawduct-hook backlog sync --rebuild --repo owner/repo" in stale_part
        assert "other/repo#5" in other_part and "--rebuild" not in other_part
        assert "prawduct-hook backlog get other/repo#5" in other_part
        assert pr_gate.hygiene_exit(report) == 0

    def test_a_differently_cased_spelling_of_this_repo_is_this_repo(self, tmp_path, monkeypatch):
        """GitHub owner and repo names are case-insensitive: `Owner/Repo#99` is
        this repo's item, so a cache miss on it names the rebuild, never the
        other-repo lookup. Control: `other/repo#5` still reads as another repo."""
        import lib.backlog.cachequery as cq

        miss = self._envelope({"resolved": False, "reason": None})
        repo = _repo(tmp_path, state_extra=self.STATE, closes=["Owner/Repo#99", "other/repo#5"])
        monkeypatch.setattr(cq, "resolve", self._resolver({"Owner/Repo#99": miss, "other/repo#5": miss}))
        report = pr_gate.hygiene(repo)
        result = {r.name: r for r in report.results}["closes-unresolved"]
        stale_part, _, other_part = result.unchecked.partition("; ")
        assert "Owner/Repo#99" in stale_part and "--rebuild --repo owner/repo" in stale_part
        assert "Owner/Repo#99" not in other_part
        assert "other/repo#5" in other_part

    def test_an_open_issue_missing_from_a_real_partial_cache_is_unchecked(self, tmp_path):
        """#1195 at the layer it was reported, through the real cache: `#1` was
        synced, `#2` was filed afterwards and never synced. Both are open on the
        backend; before the fix `#2` read `closes-unresolved`."""
        tests_dir = str(REPO_ROOT / "tests")
        if tests_dir not in sys.path:
            sys.path.insert(0, tests_dir)
        from fakes.fake_github import FakeGitHub
        from lib.backlog import core as backlog_core, sync

        repo = _repo(tmp_path, state_extra=self.STATE, closes=["owner/repo#1", "owner/repo#2"])
        fake = FakeGitHub(user={"login": "agent-a", "id": 1})
        first = backlog_core.file_item(fake, owner="owner", repo="repo", title="gate: the synced item", body="b")
        assert first["data"]["id"] == "owner/repo#1", first
        assert sync.full_rebuild(fake, project_dir=repo, owner="owner", repo="repo")["status"] == "ok"
        second = backlog_core.file_item(fake, owner="owner", repo="repo", title="gate: the unsynced item", body="b")
        assert second["data"]["id"] == "owner/repo#2", second

        report = pr_gate.hygiene(repo)
        results = {r.name: r for r in report.results}
        assert any("owner/repo#1" in i for i in results["close-owed-at-merge"].items), results
        assert results["closes-unresolved"].items == []
        assert "owner/repo#2" in results["closes-unresolved"].unchecked
        assert "sync --rebuild" in results["closes-unresolved"].unchecked

    def test_a_cache_that_cannot_answer_is_unchecked_not_clean(self, tmp_path, monkeypatch):
        import lib.backlog.cachequery as cq

        repo = _repo(tmp_path, state_extra=self.STATE, closes=["owner/repo#41"])
        monkeypatch.setattr(cq, "resolve", self._resolver({
            "owner/repo#41": {"status": "error", "error": {"code": "no-cache", "message": "no cache"}},
        }))
        report = pr_gate.hygiene(repo)
        unchecked = [r for r in report.results if r.unchecked]
        assert unchecked, report.results
        assert "owner/repo#41" in unchecked[0].unchecked and "no cache" in unchecked[0].unchecked


# --- check-pr-hygiene: chunks and review attestations ------------------------


PLAN = (
    "---\n"
    "artifact: build-plan\n"
    "scope: widget\n"
    "branch: feat/widget\n"
    "---\n\n"
    "## Build Chunks\n\n"
    "### Chunk 01: the first one\n\n"
    "### Chunk 02: the second one\n"
)


class TestClosuresExternalBackend:
    """``backlog_backend: external``: prawduct cannot read the tracker, so its keys
    are owed at merge and never verified, and a GitHub issue id is a finding. The
    leftover ``backlog_service_repo`` is set in every fixture: the product that
    prompted this had cut over to Issues before moving its backlog to Jira."""

    STATE = (
        "backlog_service_repo: owner/repo\nbacklog_backend: external\n"
        "backlog_external_tracker: Jira\n"
        "backlog_external_item_url: https://x.atlassian.net/browse/{key}\n"
    )

    def _results(self, repo: Path) -> dict:
        r = _run(repo, "check-pr-hygiene", "--json")
        assert r.returncode == 0, r.stderr
        return {res["name"]: res for res in json.loads(r.stdout)["results"]}

    def test_a_tracker_key_is_owed_at_merge_with_its_link(self, tmp_path):
        repo = _repo(tmp_path, state_extra=self.STATE, backlog=BACKLOG, closes=["ABC-123"])
        results = self._results(repo)
        assert results["close-owed-at-merge"]["items"] == [
            "Close ABC-123 in Jira — https://x.atlassian.net/browse/ABC-123"
        ]
        assert "closes-unresolved" not in results and "closes-still-open" not in results

    def test_without_a_link_template_the_key_is_owed_by_name(self, tmp_path):
        state = self.STATE.replace("backlog_external_item_url: https://x.atlassian.net/browse/{key}\n", "")
        assert state != self.STATE
        repo = _repo(tmp_path, state_extra=state, closes=["ABC-123"])
        assert self._results(repo)["close-owed-at-merge"]["items"] == ["Close ABC-123 in Jira"]

    def test_a_github_issue_id_is_a_finding(self, tmp_path):
        repo = _repo(tmp_path, state_extra=self.STATE, closes=["owner/repo#41"])
        results = self._results(repo)
        assert results["closes-unresolved"]["severity"] == "warning"
        assert any("owner/repo#41" in i and "Jira" in i for i in results["closes-unresolved"]["items"])

    def test_control_the_same_key_on_markdown_reads_the_file(self, tmp_path):
        """Without the declaration the same key is judged against backlog.md,
        which does not know it."""
        repo = _repo(tmp_path, backlog=BACKLOG, closes=["ABC-123"])
        results = self._results(repo)
        assert "close-owed-at-merge" not in results
        assert "closes-unresolved" in results


class TestChunksOpen:
    def test_a_bound_plans_open_chunks_are_listed(self, tmp_path):
        """Input that trips it: a plan claiming this branch with chunks no fact
        has certified."""
        repo = _repo(tmp_path, branch_files={".prawduct/artifacts/build-plan-widget.md": PLAN})
        r = _run(repo, "check-pr-hygiene", "--json")
        assert r.returncode == 0, r.stderr
        results = {res["name"]: res for res in json.loads(r.stdout)["results"]}
        assert "chunks-open" in results, results
        items = " ".join(results["chunks-open"]["items"])
        assert "01" in items and "02" in items

    def test_an_unbound_branch_prints_nothing_for_chunks(self, tmp_path):
        """The control: the same branch with no plan claiming it."""
        repo = _repo(tmp_path)
        data = json.loads(_run(repo, "check-pr-hygiene", "--json").stdout)
        assert all(res["name"] != "chunks-open" for res in data["results"]), data


class TestReviewTreeChanged:
    def test_a_review_consolidated_over_a_changed_tree_is_listed(self, tmp_path, monkeypatch):
        """Input that trips it: a review on the composed coverage path whose
        fact carries the builder's tree-changed attestation."""
        from lib import critic_consolidate, gates

        repo = _repo(tmp_path)
        monkeypatch.setattr(gates, "branch_coverage_verdict", lambda _d, **_k: {
            "status": "covered",
            "verdict": {"path": [{"kind": "review", "id": "rev-1"}, {"kind": "review", "id": "rev-2"}]},
        })
        monkeypatch.setattr(evidence, "read_facts", lambda _d: {"facts": [
            {"kind": "review", "id": "rev-1", "body": {
                critic_consolidate.TREE_CHANGED_KEY: {"paths": ["app.py"], "reason": "my own fix"}}},
            {"kind": "review", "id": "rev-2", "body": {}},
            {"kind": "review", "id": "rev-off-path", "body": {
                critic_consolidate.TREE_CHANGED_KEY: {"paths": ["x.py"], "reason": "elsewhere"}}},
        ]})
        monkeypatch.setattr(evidence, "facts_of_kind", lambda read, kind: [
            f for f in read["facts"] if f["kind"] == kind
        ])
        result = pr_gate._review_tree_changed(repo)
        assert len(result) == 1 and result[0].name == "review-tree-changed"
        assert len(result[0].items) == 1
        assert "rev-1" in result[0].items[0] and "my own fix" in result[0].items[0]

    def test_an_unreadable_store_is_unchecked(self, tmp_path, monkeypatch):
        from lib import gates

        repo = _repo(tmp_path)

        def _boom(*_a, **_k):
            raise OSError("store gone")

        monkeypatch.setattr(gates, "branch_coverage_verdict", _boom)
        result = pr_gate._review_tree_changed(repo)
        assert result and result[0].unchecked and "store gone" in result[0].unchecked


# --- check-pr-body ----------------------------------------------------------


TEMPLATE = (
    "<!-- Describe the change. This comment is an instruction, not a section. -->\n"
    "## Summary\n\n"
    "<!--\n## Not a section either\n-->\n"
    "## Test plan\n\n"
    "```\n# a code comment, not a heading\n```\n\n"
    "- [ ] Tests added\n"
    "- [ ] Docs updated\n"
)

GOOD_BODY = (
    "##   Summary\n\nWidgets.\n\n"
    "## Test plan ##\n\nRan it.\n\n"
    "- [x] Tests added\n"
    "* [ ]   Docs   updated\n"
)


def _body_repo(tmp_path: Path, templates: dict[str, str] | None = None) -> Path:
    repo = tmp_path / "repo"
    (repo / ".prawduct").mkdir(parents=True)
    _git(repo, "init", "-q", "-b", "develop")
    for rel, text in (templates or {}).items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text)
    return repo


def _write_body(tmp_path: Path, text: str) -> Path:
    body = tmp_path / "body.md"
    body.write_text(text)
    return body


class TestPrBodyFollowsTheTemplate:
    def test_a_body_with_every_heading_and_item_exits_0(self, tmp_path):
        """Whitespace, closing hashes, bullet marker and checkbox state differ
        from the template and must not matter; the template's HTML comments and
        fenced code are not required."""
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, GOOD_BODY)))
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert len(r.stdout.strip().splitlines()) == 1, r.stdout
        assert ".github/pull_request_template.md" in r.stdout

    def test_a_body_missing_one_heading_exits_1_naming_it(self, tmp_path):
        """Input that trips it: the body drops `## Test plan`."""
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        body = GOOD_BODY.replace("## Test plan ##", "Testing:")
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "## Test plan" in r.stdout
        assert "## Summary" not in r.stdout.split("missing", 1)[-1]

    def test_a_body_missing_one_checklist_item_exits_1_naming_it(self, tmp_path):
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        body = GOOD_BODY.replace("* [ ]   Docs   updated\n", "")
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert r.returncode == 1
        assert "Docs updated" in r.stdout

    def test_a_checklist_item_written_as_prose_does_not_count(self, tmp_path):
        """Input that trips it: the item's text present, but not as a checkbox."""
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        body = GOOD_BODY.replace("* [ ]   Docs   updated\n", "Docs updated\n")
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert r.returncode == 1
        assert "Docs updated" in r.stdout

    def test_a_heading_hidden_in_a_body_comment_does_not_count(self, tmp_path):
        """Input that trips it: the body carries `## Test plan` only inside an
        HTML comment, which GitHub does not render. Multi-line, so the heading
        is a line of its own: a one-line `<!-- ## x -->` is no heading anyway,
        and would pass with the comment handling deleted."""
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        body = GOOD_BODY.replace("## Test plan ##", "<!--\n## Test plan\n-->")
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert r.returncode == 1
        assert "## Test plan" in r.stdout

    def test_a_refusal_lands_a_guard_refusal_fact(self, tmp_path):
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        body = GOOD_BODY.replace("## Test plan ##", "Testing:")
        assert _refusals(repo, pr_gate.BODY_GUARD) == []
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert r.returncode == 1
        facts = _refusals(repo, pr_gate.BODY_GUARD)
        assert len(facts) == 1, facts
        assert facts[0]["body"]["reason"] == "missing-template-lines"
        # Re-asking about the same body records the same event, not a second one.
        _run(repo, "check-pr-body", str(_write_body(tmp_path, body)))
        assert len(_refusals(repo, pr_gate.BODY_GUARD)) == 1

    def test_a_passing_body_records_no_refusal(self, tmp_path):
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        _run(repo, "check-pr-body", str(_write_body(tmp_path, GOOD_BODY)))
        assert _refusals(repo, pr_gate.BODY_GUARD) == []

    def test_an_unreadable_body_exits_3(self, tmp_path):
        repo = _body_repo(tmp_path, {".github/pull_request_template.md": TEMPLATE})
        r = _run(repo, "check-pr-body", str(tmp_path / "no-such-body.md"))
        assert r.returncode == 3, (r.stdout, r.stderr)
        assert "no-such-body.md" in r.stderr


class TestPrTemplateDiscovery:
    @pytest.mark.parametrize("rel", [
        "pull_request_template.md",
        "PULL_REQUEST_TEMPLATE.md",
        "docs/Pull_Request_Template.txt",
        ".github/pull_request_template",
        ".github/PULL_REQUEST_TEMPLATE.TXT",
    ])
    def test_a_template_in_each_location_and_spelling_is_found(self, tmp_path, rel):
        repo = _body_repo(tmp_path, {rel: TEMPLATE})
        assert [p.relative_to(repo).as_posix() for p in pr_gate.find_templates(repo)] == [rel]
        r = _run(repo, "check-pr-body")
        assert r.returncode == 0
        assert rel in r.stdout

    @pytest.mark.parametrize("rel", [
        "src/pull_request_template.md",          # not one of the three locations
        "docs/sub/pull_request_template.md",     # not directly in one
        ".github/pull_request_template.md.bak",  # a backup, not a template
        ".github/my_pull_request_template.md",
    ])
    def test_a_file_outside_the_documented_rules_is_not_a_template(self, tmp_path, rel):
        repo = _body_repo(tmp_path, {rel: TEMPLATE})
        assert pr_gate.find_templates(repo) == []

    def test_the_multiple_template_directory_contributes_each_file(self, tmp_path):
        repo = _body_repo(tmp_path, {
            ".github/PULL_REQUEST_TEMPLATE/feature.md": TEMPLATE,
            ".github/PULL_REQUEST_TEMPLATE/fix.md": "## Fix\n",
        })
        found = [p.relative_to(repo).as_posix() for p in pr_gate.find_templates(repo)]
        assert found == [
            ".github/PULL_REQUEST_TEMPLATE/feature.md",
            ".github/PULL_REQUEST_TEMPLATE/fix.md",
        ]

    def test_no_template_exits_0_and_names_the_locations_searched(self, tmp_path):
        repo = _body_repo(tmp_path)
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, "anything")))
        assert r.returncode == 0, (r.stdout, r.stderr)
        for where in ("docs/", ".github/", "PULL_REQUEST_TEMPLATE/"):
            assert where in r.stdout, r.stdout
        assert len(r.stdout.strip().splitlines()) == 1

    def test_two_candidates_without_template_exit_1_and_list_both(self, tmp_path):
        repo = _body_repo(tmp_path, {
            "pull_request_template.md": TEMPLATE,
            ".github/pull_request_template.md": "## Other\n",
        })
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, GOOD_BODY)))
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "pull_request_template.md" in r.stdout
        assert ".github/pull_request_template.md" in r.stdout
        assert "--template" in r.stdout
        facts = _refusals(repo, pr_gate.BODY_GUARD)
        assert [f["body"]["reason"] for f in facts] == ["ambiguous-template"]

    def test_template_flag_resolves_the_ambiguity(self, tmp_path):
        repo = _body_repo(tmp_path, {
            "pull_request_template.md": TEMPLATE,
            ".github/pull_request_template.md": "## Other\n",
        })
        body = _write_body(tmp_path, GOOD_BODY)
        ok = _run(repo, "check-pr-body", str(body), "--template", "pull_request_template.md")
        assert ok.returncode == 0, (ok.stdout, ok.stderr)
        other = _run(repo, "check-pr-body", str(body), "--template", ".github/pull_request_template.md")
        assert other.returncode == 1
        assert "## Other" in other.stdout

    def test_an_unreadable_template_flag_exits_3(self, tmp_path):
        repo = _body_repo(tmp_path, {"pull_request_template.md": TEMPLATE})
        r = _run(repo, "check-pr-body", str(_write_body(tmp_path, GOOD_BODY)), "--template", "nope.md")
        assert r.returncode == 3
        assert "nope.md" in r.stderr

    def test_no_file_prints_what_the_description_must_follow(self, tmp_path):
        repo = _body_repo(tmp_path, {
            ".github/pull_request_template.md": TEMPLATE,
            "docs/CONTRIBUTING.md": "# Contributing\n",
        })
        r = _run(repo, "check-pr-body")
        assert r.returncode == 0
        assert ".github/pull_request_template.md" in r.stdout
        assert "docs/CONTRIBUTING.md" in r.stdout
        # The required lines, so the description can be drafted against them.
        assert "## Summary" in r.stdout and "- [ ] Tests added" in r.stdout
        assert "Not a section either" not in r.stdout

    def test_no_file_with_two_candidates_lists_both_and_exits_0(self, tmp_path):
        repo = _body_repo(tmp_path, {
            "pull_request_template.md": TEMPLATE,
            "docs/pull_request_template.md": "## Other\n",
        })
        r = _run(repo, "check-pr-body", "--json")
        assert r.returncode == 0
        data = json.loads(r.stdout)
        # Location order (root, docs/, .github/) — a listing, never a precedence.
        assert data["templates"] == ["pull_request_template.md", "docs/pull_request_template.md"]
        assert data["template"] is None

    def test_a_usage_error_exits_2(self, tmp_path):
        repo = _body_repo(tmp_path)
        assert _run(repo, "check-pr-body", "a.md", "b.md").returncode == 2
        assert _run(repo, "check-pr-body", "--template").returncode == 2
        assert _run(repo, "check-pr-body", "--nope").returncode == 2


# --- the dispatcher's classification ----------------------------------------


def _hook_module():
    import importlib.machinery
    import importlib.util

    loader = importlib.machinery.SourceFileLoader("prawduct_hook_pr_gate", str(HOOK))
    spec = importlib.util.spec_from_loader("prawduct_hook_pr_gate", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


@pytest.mark.parametrize("command", ["check-pr-hygiene", "check-pr-body"])
def test_both_commands_are_read_only_to_both_guards(command):
    """Neither strands anything in a disposable worktree: the one thing either
    writes is a `guard-refusal` fact in the clone-shared store, which outlives
    the tree. Neither is a governance write the skew guard refuses."""
    hook = _hook_module()
    assert command in hook._EPHEMERAL_SAFE_COMMANDS
    assert not hook._is_data_plane_write(command, [])
    assert command in hook._USAGE


# --- check-pr-hygiene: credential shapes on added lines ----------------------
#
# Every credential below is assembled at run time, so this file's own source
# carries no line the check would flag.

_TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
_KEY_HEADER = "-----BEGIN " + "RSA PRIVATE KEY-----"
_WAIVER = "prawduct:allow " + "prawduct/credential-shape -- a documented fixture token, revoked"


class TestCredentialShapeClassifier:
    """The per-line classifier on the one credential denylist."""

    def test_each_credential_class_is_named_never_echoed(self):
        from lib.backlog import transport

        cases = {
            f"token = '{_TOKEN}'": "github token",
            "pat = github_pat_" + "x" * 30: "github fine-grained token",
            "auth: eyJ" + "hbGciOi.eyJzdWIiOi.SflKxwRJSMeKKF2QT4": "jwt",
            _KEY_HEADER: "private key",
            "url = https://" + "user:hunter2@example.com/x": "url-embedded password",
        }
        for line, expected in cases.items():
            assert transport.credential_shape(line) == expected, line

    def test_ordinary_lines_and_the_placeholder_are_not_credentials(self):
        """The control, and the one shape the denylist carries that is not a
        credential: the cloud proxy's placeholder literal, named in docs."""
        from lib.backlog import transport

        for line in ("print('hello')", "https://example.com/a:b", "the " + "proxy-injected" + " token"):
            assert transport.credential_shape(line) is None, line

    @pytest.mark.parametrize(
        "creds",
        [
            "user:" + "password",  # a placeholder word
            "app:" + "Secret",  # any case
            "x-access-token:" + "TOKEN",  # the documented token-in-URL form
            "orders:" + "orders",  # the same as its user: a dev default
            "u:" + "p",  # three characters or fewer
            "app:" + "${PG_PASS}",  # read from the environment
            "app:" + "$PG_PASS",
            "app:" + "{password}",  # a template field
            "app:" + "{{db.password}}",
            "app:" + "{_PG_PASSWORD}",
            "shop_dev:" + "$_pw",
            "app:" + "<password>",
            "app:" + "%(password)s",
            "app:" + "****",  # masked
            "app:" + "xxxx",
            "app:" + "...",
        ],
    )
    def test_a_placeholder_url_password_is_not_a_credential(self, creds):
        """The placeholder families a survey of every governed repo here found
        refused at PR time (2026-11-24), none of them secrets."""
        from lib.backlog import transport

        assert transport.credential_shape(f"DSN = postgres://{creds}@db:5432/app") is None

    @pytest.mark.parametrize(
        "line",
        [
            "url = https://" + "user:s3cr3tpass@github.com/o/r.git",  # random-looking
            "url = https://" + "user:password1@host",  # contains a word, is not one
            "url = https://" + "admin:" + "Xk9#mQ2vL@host",
            # A generated secret inside a template wrapper is a secret in a wrapper.
            "url = postgres://" + "app:$Kx9fPq2mZ@db",
            "url = postgres://" + "app:{Kx9fPq2mZ}@db",
            "url = postgres://" + "app:<Xk9mQ2vLr7>@db",
            "url = postgres://" + "app:${PG_PASS@db",  # unbalanced: not a template field
            # An unencoded `@` in the password: the piece before it is not the password.
            "url = https://" + "admin:ab@Xk9mQ2vLr7@host/x",
            # One placeholder beside a real one on the same line is still reported.
            "a = postgres://" + "u:password@h  b = postgres://" + "u:hunter2x@h",
        ],
    )
    def test_a_real_looking_url_password_is_still_a_credential(self, line):
        from lib.backlog import transport

        assert transport.credential_shape(line) == "url-embedded password", line

    @pytest.mark.parametrize(
        "line",
        [
            # A password holding an unencoded `@`, then a `/`, `?` or `#`: the
            # piece before the first `@` is not the password.
            "url = https://" + "admin:ab@Xk9/mQ2vLr7@host",
            "url = postgres://" + "app:password@Kx9fPq?2mZ@db",
            "url = postgres://" + "app:pw@Kx9#2mZ@db",
            # `,` `'` and `<` are legal in a URL too, so they cannot end it.
            "url = https://" + "admin:ab@Xk9,mQ2vLr7@host",
            "url = postgres://" + "app:pw@Kx9'2mZ@db",
            "url = postgres://" + "app:<x>@Kx9mQ2vL@db",
            # The same syntax as a placeholder followed by an email in the query:
            # settled toward reporting, and a waiver answers it.
            "url = postgres://" + "app:password@db?notify=ops@example.com",
        ],
    )
    def test_a_second_at_sign_anywhere_in_the_url_reports(self, line):
        from lib.backlog import transport

        assert transport.credential_shape(line) == "url-embedded password", line

    def test_the_url_ends_at_a_quote_or_comma(self):
        """A later `@` on the same line is outside the URL: an email beside a DSN
        in JSON or a quoted assignment does not make the placeholder refuse."""
        from lib.backlog import transport

        for line in (
            '{"dsn":"postgres://' + 'app:password@db","owner":"ops@example.com"}',  # compact JSON
            "DSN = 'postgres://" + "app:password@db'  # ask ops@example.com",
            "postgres://" + "app:password@db, ops@example.com",
        ):
            assert transport.credential_shape(line) is None, line

    @pytest.mark.parametrize(
        "creds",
        [
            "Ab3kZ9qLmX2pT7:" + "X",  # an API key as the user, a dummy password
            "sk_live_" + "Ab3kZ9qLmX2p:" + "password",
            "a" * 30 + ":" + "x",  # too long to be a name
        ],
    )
    def test_a_secret_in_the_user_position_reports(self, creds):
        from lib.backlog import transport

        assert transport.credential_shape(f"url = https://{creds}@api.example.com") == "url-embedded password"

    def test_a_placeholder_is_still_scrubbed_from_output(self):
        """Exemption is the CHECK's; hiding a placeholder from output costs nothing."""
        from lib.backlog import transport

        assert transport.scrub_secrets("postgres://" + "u:password@h/x") == "postgres://[REDACTED]@h/x"

    def test_scrubbing_is_unchanged_by_the_classifier(self):
        """The scrub still reads every pattern, the placeholder and the whole
        multi-line key included."""
        from lib.backlog import transport

        key = _KEY_HEADER + "\nMIIabc\n-----END " + "RSA PRIVATE KEY-----"
        assert transport.scrub_secrets(f"a {_TOKEN} b") == "a [REDACTED] b"
        assert transport.scrub_secrets(key) == "[REDACTED]"
        assert transport.scrub_secrets("x proxy-" + "injected y") == "x [REDACTED] y"


class TestCredentialShape:
    def test_an_added_credential_line_refuses_and_never_prints_it(self, tmp_path):
        """Input that trips it: the branch adds `token = '<github token>'`."""
        repo = _repo(tmp_path, branch_files={"config.py": f"x = 1\ntoken = '{_TOKEN}'\n"})
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "credential-shape" in r.stdout
        assert "config.py:2" in r.stdout and "github token" in r.stdout
        assert _TOKEN not in r.stdout + r.stderr
        facts = _refusals(repo, pr_gate.HYGIENE_GUARD)
        assert len(facts) == 1, facts
        assert facts[0]["body"]["reason"] == "credential-shape"
        assert _TOKEN not in json.dumps(facts)
        # A re-check of the unchanged branch is the same event, not a second one.
        _run(repo, "check-pr-hygiene")
        assert len(_refusals(repo, pr_gate.HYGIENE_GUARD)) == 1

    def test_a_branch_adding_only_placeholder_dsns_passes_without_waivers(self, tmp_path):
        """The consumer case: docs and tests carry `user:password@host` DSNs."""
        repo = _repo(tmp_path, branch_files={
            "README.md": "Connect with postgres://" + "shop:password@localhost/shop\n",
            "settings.py": 'DATABASES = "postgres://' + 'app:${PG_PASS}@db/app"\n',
        })
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert _refusals(repo, pr_gate.HYGIENE_GUARD) == []

    def test_a_real_looking_dsn_beside_them_still_refuses(self, tmp_path):
        repo = _repo(tmp_path, branch_files={
            "README.md": "Connect with postgres://" + "shop:password@localhost/shop\n",
            "settings.py": 'DATABASES = "postgres://' + 'app:Xk9mQ2vLr7@db/app"\n',
        })
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "settings.py:1" in r.stdout and "README.md" not in r.stdout

    def test_the_branch_entry_point_reports_what_it_could_not_read(self, tmp_path, monkeypatch):
        """`branch_credential_shapes` is what `critic-begin` asks before a
        cumulative: a span it cannot read, or a check that raises, comes back
        `unchecked`, never as a clean empty answer."""
        repo = _repo(tmp_path, branch_files={"config.py": f"token = '{_TOKEN}'\n"})
        found, unchecked = pr_gate.branch_credential_shapes(repo)
        assert found and unchecked is None, (found, unchecked)

        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: f\nbase_branch: nowhere\n")
        found, unchecked = pr_gate.branch_credential_shapes(repo)
        assert found == [] and unchecked and "base branch" in unchecked, unchecked

        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: f\nbase_branch: develop\n")

        def _boom(*_a, **_k):
            raise RuntimeError("diff reader fell over")

        monkeypatch.setattr(pr_gate, "_credential_shape", _boom)
        found, unchecked = pr_gate.branch_credential_shapes(repo)
        assert found == [] and "RuntimeError" in unchecked, unchecked

    def test_the_same_line_with_a_waiver_passes(self, tmp_path):
        repo = _repo(tmp_path, branch_files={"config.py": f"token = '{_TOKEN}'  # {_WAIVER}\n"})
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert _refusals(repo, pr_gate.HYGIENE_GUARD) == []

    def test_a_waiver_on_the_line_above_passes(self, tmp_path):
        repo = _repo(tmp_path, branch_files={"config.py": f"# {_WAIVER}\ntoken = '{_TOKEN}'\n"})
        assert _run(repo, "check-pr-hygiene").returncode == 0

    def test_a_reasonless_waiver_does_not_waive(self, tmp_path):
        bare = "prawduct:allow " + "prawduct/credential-shape"
        repo = _repo(tmp_path, branch_files={"config.py": f"token = '{_TOKEN}'  # {bare}\n"})
        assert _run(repo, "check-pr-hygiene").returncode == 1

    def test_another_rules_waiver_does_not_waive(self, tmp_path):
        other = "prawduct:allow " + "prawduct/broad-except -- not this rule"
        repo = _repo(tmp_path, branch_files={"config.py": f"token = '{_TOKEN}'  # {other}\n"})
        assert _run(repo, "check-pr-hygiene").returncode == 1

    def test_a_credential_on_a_line_the_branch_did_not_add_is_not_reported(self, tmp_path):
        """The base already carries the token; the branch edits another line of
        the same file. Only added lines are this PR's."""
        repo = tmp_path / "repo"
        (repo / ".prawduct").mkdir(parents=True)
        _git(repo, "init", "-q", "-b", "develop")
        (repo / ".prawduct" / "project-state.yaml").write_text("project_name: f\nbase_branch: develop\n")
        (repo / "config.py").write_text(f"token = '{_TOKEN}'\nx = 1\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        _git(repo, "checkout", "-q", "-b", "feat/x")
        (repo / "config.py").write_text(f"token = '{_TOKEN}'\nx = 2\n")
        _git(repo, "commit", "-qam", "change x")
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "nothing to report" in r.stdout and "config.py" not in r.stdout

    def test_a_private_key_header_line_refuses(self, tmp_path):
        """The denylist's key pattern spans lines; one added header line is a key."""
        repo = _repo(tmp_path, branch_files={"id_rsa": f"{_KEY_HEADER}\nMIIabc\n"})
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1
        assert "id_rsa:1" in r.stdout and "private key" in r.stdout

    def test_a_non_utf8_file_does_not_hide_the_rest_of_the_diff(self, tmp_path):
        """#1188: a vendored header whose comment is Windows-1251 made the whole
        diff "could not be read" (exit 3), so the credential in ANOTHER file went
        unchecked. The control is the same branch without the legacy file."""
        legacy = b"/* \xcf\xf0\xe8\xe2\xe5\xf2 */\nint x;\n"
        repo = _repo(tmp_path, branch_files={"config.py": f"token = '{_TOKEN}'\n"})
        (repo / "legacy.h").write_bytes(legacy)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "vendor a legacy header")
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        assert "config.py:1: github token" in r.stdout
        assert "could not be read" not in r.stdout

        clean = _repo(tmp_path / "clean")
        (clean / "legacy.h").write_bytes(legacy)
        _git(clean, "add", "-A")
        _git(clean, "commit", "-qm", "vendor a legacy header")
        r = _run(clean, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert "nothing to report" in r.stdout

    def test_a_non_utf8_pathname_round_trips_and_prints(self, tmp_path):
        """A pathname that is not UTF-8 must survive the trip back into
        ``git show HEAD:<path>`` (the waiver on the line above is read from
        there), and naming it must not crash the output. Built with plumbing,
        because some filesystems refuse to store the name."""
        repo = _repo(tmp_path)
        name = b"n\xe9.cfg"

        def plumb(*args: bytes, stdin: bytes | None = None) -> bytes:
            proc = subprocess.run(
                [b"git", *args], cwd=repo, input=stdin, capture_output=True, check=True,
                env=dict(os.environ),
            )
            return proc.stdout

        def commit(content: str) -> None:
            blob = plumb(b"hash-object", b"-w", b"--stdin", stdin=content.encode()).strip()
            plumb(b"update-index", b"--add", b"--cacheinfo", b"100644," + blob + b"," + name)
            plumb(b"commit", b"-qm", b"add a legacy-named file")

        commit(f"# {_WAIVER}\ntoken = '{_TOKEN}'\n")
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 0, (r.stdout, r.stderr)

        commit(f"# nothing waived here\ntoken = '{_TOKEN}'\n")
        r = _run(repo, "check-pr-hygiene")
        assert r.returncode == 1, (r.stdout, r.stderr)
        # The byte prints as its escape: 0xE9 decoded to U+DCE9.
        assert "n\\udce9.cfg:2: github token" in r.stdout
        assert "Error" not in r.stderr

    def test_an_unreadable_diff_is_3_never_clean(self, tmp_path, monkeypatch):
        """Authority fails closed: the refusing check could not look."""
        from lib import record_lint

        repo = _repo(tmp_path)
        monkeypatch.setattr(record_lint, "_added_lines", lambda *_a, **_k: None)
        report = pr_gate.hygiene(repo)
        cred = [r for r in report.results if r.name == "credential-shape"]
        assert cred and cred[0].unchecked and not cred[0].items
        assert pr_gate.hygiene_exit(report) == 3
