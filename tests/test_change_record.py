"""Tests for the one owner of "this PR's change record" (#1023, wave 2 of #1012).

A trunk PR cuts its own fragment into the archive before review (PR Step 1d),
so the fragment is in neither its diff nor the merged tree. Every reader that
later asks for the branch's record (Step 1c, the reviewer payload, the
merge-time close) goes through `change_fragments.branch_change_record` or
`scope_change_records`, and these tests walk that path end to end on a real
trunk repo, as the release operator and the PR flow would.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

_PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
if str(_PLUGIN) not in sys.path:
    sys.path.insert(0, str(_PLUGIN))

from lib import change_fragments  # noqa: E402
from conftest import scrubbed_env  # noqa: E402

HOOK = _PLUGIN / "bin" / "prawduct-hook"
ARCHIVE = ".prawduct/change-log-archive"


def _env(repo: Path) -> dict[str, str]:
    return scrubbed_env(repo.parent / "_home", CLAUDE_PROJECT_DIR=str(repo))


def _git(repo: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", *args],
        cwd=str(repo), capture_output=True, text=True, env=_env(repo), check=True, timeout=15,
    ).stdout


def _hook(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(HOOK), *args], cwd=str(repo), capture_output=True, text=True,
        env=_env(repo), timeout=60,
    )


def _write(repo: Path, rel: str, text: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _fragment(scope: str, closes: str = "") -> str:
    extra = f"closes: [{closes}]\n" if closes else ""
    return (
        f"---\nschema: 1\ntype: fix\nscope: {scope}\ndate: 2026-10-20\ntitle: {scope} work\n{extra}---\n"
        f"What {scope} changed.\n\n## Consumer note\nnone: test fixture\n"
    )


SHIPPED = "## 2026-09-01: old work\n\n<!-- prawduct: type=fix | scope=old | release=v0.9.0 -->\n\nOld body.\n"


def _trunk(tmp_path: Path) -> Path:
    """A trunk repo recording fragments, with one shipped entry in its live log."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    _write(repo, "app.py", "print(1)\n")
    _write(repo, ".prawduct/changes/.gitkeep", "")
    _write(repo, ".prawduct/change-log.md", "# Change Log\n\n" + SHIPPED)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    _git(repo, "checkout", "-qb", "feature/x")
    return repo


def _branch_with_fragment(tmp_path: Path) -> Path:
    repo = _trunk(tmp_path)
    _write(repo, "app.py", "print(2)\n")
    _write(repo, ".prawduct/changes/x.md", _fragment("x", "owner/repo#7"))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "work")
    return repo


def _cut_own_fragment(repo: Path) -> None:
    cut = _hook(repo, "cut-change-log", "--release", "v1.0.0", "--scope", "x", "--apply")
    assert cut.returncode == 0, cut.stderr
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "Step 1d: cut x")


class TestTheTrunkWalk:
    def test_step_1c_and_the_close_both_find_a_cut_record(self, tmp_path):
        repo = _branch_with_fragment(tmp_path)
        before = _hook(repo, "check-change-log-entry")
        assert before.returncode == 0 and before.stdout.startswith("fragment-present:"), before.stderr

        _cut_own_fragment(repo)
        assert not (repo / ".prawduct/changes/x.md").exists()

        after = _hook(repo, "check-change-log-entry")
        assert after.returncode == 0, after.stderr
        assert after.stdout.startswith("fragment-cut: x cut into the change-log archive")

        record = change_fragments.branch_change_record(repo, "main")
        assert record.error is None
        assert [(c.scope, c.source) for c in record.changes] == [("x", "archive")]
        assert [c.closes for c in record.changes] == [("owner/repo#7",)]

        _git(repo, "checkout", "-q", "main")
        _git(repo, "merge", "-q", "--no-ff", "-m", "merge", "feature/x")
        close = _hook(repo, "change-record", "x", "--json")
        assert close.returncode == 0, close.stderr
        assert json.loads(close.stdout)["x"] == {
            "source": "archive", "path": f"{ARCHIVE}/2026-10.md", "closes": ["owner/repo#7"],
        }

    def test_a_pending_fragment_is_its_own_record_before_the_cut(self, tmp_path):
        repo = _branch_with_fragment(tmp_path)
        record = change_fragments.branch_change_record(repo, "main")
        assert [(c.scope, c.source, c.path) for c in record.changes] == [("x", "fragment", ".prawduct/changes/x.md")]
        close = _hook(repo, "change-record", "x")
        assert close.returncode == 0 and "x: fragment .prawduct/changes/x.md; closes: owner/repo#7" in close.stdout


class TestWhatIsNotTheBranchsRecord:
    def test_entries_the_size_archive_moved_out_of_the_live_log_are_history(self, tmp_path):
        # The size archive moves shipped entries verbatim; a branch doing that
        # added no record of its own and must still be told to write one.
        repo = _trunk(tmp_path)
        _write(repo, "app.py", "print(2)\n")
        _write(repo, f"{ARCHIVE}/2026-09.md", "# Archive\n\n" + SHIPPED)
        _write(repo, ".prawduct/change-log.md", "# Change Log\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "archive move")
        assert change_fragments.branch_change_record(repo, "main").changes == ()
        probe = _hook(repo, "check-change-log-entry")
        # Refused (the legacy branch names the edited log); never `fragment-cut`.
        assert probe.returncode == 1 and "fragment-cut" not in probe.stdout + probe.stderr

    def test_a_branch_with_no_record_at_all_is_no_entry(self, tmp_path):
        repo = _trunk(tmp_path)
        _write(repo, "app.py", "print(2)\n")
        _git(repo, "commit", "-qam", "code only")
        probe = _hook(repo, "check-change-log-entry")
        assert probe.returncode == 1 and "no-entry:" in probe.stderr

    def test_an_unknown_scope_has_no_record_and_exits_1(self, tmp_path):
        repo = _trunk(tmp_path)
        result = _hook(repo, "change-record", "nope")
        assert result.returncode == 1 and "nope: no record" in result.stdout

    def test_change_record_without_a_scope_is_a_usage_error(self, tmp_path):
        assert _hook(_trunk(tmp_path), "change-record").returncode == 2

    def test_an_unreadable_base_is_an_error_not_an_empty_record(self, tmp_path):
        record = change_fragments.branch_change_record(_trunk(tmp_path), "no-such-base")
        assert record.error is not None and record.changes == ()


AUGUST = "## 2026-08-20: august work\n\n<!-- prawduct: type=fix | scope=aug | release=v0.8.0 -->\n\nAug body.\n"


class TestStepOneDAsPrescribed:
    def test_a_cut_followed_by_a_size_archive_move_still_reads_as_the_cut(self, tmp_path):
        # Step 1d runs the cut, then `archive-change-log --apply`, which edits the
        # live log when its shipped history is over the threshold.
        repo = _branch_with_fragment(tmp_path)
        _cut_own_fragment(repo)
        _write(repo, ".prawduct/change-log.md", "# Change Log\n")
        _write(repo, f"{ARCHIVE}/2026-09.md", "# Archive\n\n" + SHIPPED)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "Step 1d: size archive")
        probe = _hook(repo, "check-change-log-entry")
        assert probe.returncode == 0, probe.stderr
        assert probe.stdout.startswith("fragment-cut: x ")


class TestMovedHistoryAcrossFiles:
    def test_a_move_spanning_months_and_an_existing_bucket_is_not_a_record(self, tmp_path):
        # The writer ends a middle block with a blank line and the last with none,
        # so a moved entry's text changes with its position; identity must not.
        repo = tmp_path / "repo"
        repo.mkdir()
        _git(repo, "init", "-q", "-b", "main")
        _write(repo, "app.py", "print(1)\n")
        _write(repo, ".prawduct/changes/.gitkeep", "")
        _write(repo, ".prawduct/change-log.md", "# Change Log\n\n" + SHIPPED + "\n" + AUGUST)
        _write(repo, f"{ARCHIVE}/2026-08.md", "# Archive\n\n" + AUGUST.replace("aug", "aug0").replace("08-20", "08-01"))
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "base")
        _git(repo, "checkout", "-qb", "feature/x")
        _write(repo, "app.py", "print(2)\n")
        _write(repo, ".prawduct/change-log.md", "# Change Log\n")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "code")
        moved = _hook(repo, "archive-change-log", "--apply")
        assert moved.returncode == 0, moved.stderr
        # Re-create the move by hand if the threshold left everything live.
        _write(repo, f"{ARCHIVE}/2026-09.md", "# Archive\n\n" + SHIPPED)
        bucket = (repo / ARCHIVE / "2026-08.md").read_text()
        if "scope=aug |" not in bucket:
            _write(repo, f"{ARCHIVE}/2026-08.md", bucket.rstrip("\n") + "\n\n" + AUGUST)
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "move")
        assert change_fragments.branch_change_record(repo, "main").changes == ()
        probe = _hook(repo, "check-change-log-entry")
        assert probe.returncode == 1 and "fragment-cut" not in probe.stdout


class TestAGitFailureIsNotAMissingRecord:
    def test_step_1c_says_git_failed(self, tmp_path, monkeypatch, capsys):
        from lib import coverage

        repo = _trunk(tmp_path)
        _write(repo, "app.py", "print(2)\n")
        _git(repo, "commit", "-qam", "code only")
        monkeypatch.setattr(
            change_fragments, "branch_change_record",
            lambda *_a, **_k: change_fragments.BranchRecord(error="git diff exited 128"),
        )
        verdict = coverage._fragment_entry_verdict(repo, "main", ["app.py"], ["app.py"])
        err = capsys.readouterr().err
        assert verdict == 1
        assert err.startswith("git-failed: git diff exited 128") and "no-entry" not in err


class TestAnUnreadableArchiveBucket:
    def test_change_record_names_the_bucket_it_could_not_search(self, tmp_path):
        repo = _trunk(tmp_path)
        (repo / ARCHIVE).mkdir(parents=True)
        (repo / ARCHIVE / "2026-08.md").write_bytes(b"# Archive\n\n\xff\xfe not utf-8\n")
        _write(repo, f"{ARCHIVE}/2026-09.md", "# Archive\n\n" + SHIPPED)
        found = _hook(repo, "change-record", "old")
        assert found.returncode == 0 and "old: archive" in found.stdout  # the readable bucket is still searched
        assert "NOTE: could not read 2026-08.md" in found.stderr
        missing = _hook(repo, "change-record", "nope")
        assert missing.returncode == 1 and "NOTE: could not read 2026-08.md" in missing.stderr


def _cut(repo: Path, release: str, date: str, closes: str, scope: str = "x") -> None:
    """Cut one fragment through the real command, as PR Step 1d does."""
    _write(repo, f".prawduct/changes/{scope}.md", _fragment(scope, closes).replace("2026-10-20", date))
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", f"fragment for {release}")
    cut = _hook(repo, "cut-change-log", "--release", release, "--scope", scope, "--apply")
    assert cut.returncode == 0, cut.stderr
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", f"cut {release}")


def _closes(repo: Path, *args: str) -> list[str]:
    out = _hook(repo, "change-record", "x", "--json", *args)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)["x"]["closes"]


class TestAScopeCutInTwoReleases:
    @pytest.mark.parametrize(
        ("first", "second"),
        [
            pytest.param("2026-10-20", "2026-10-20", id="same date"),
            pytest.param("2026-10-25", "2026-10-20", id="cut later, earlier authored date"),
            pytest.param("2026-11-02", "2026-10-20", id="cut later, earlier month"),
            pytest.param("2026-10-20", "2026-10-25", id="later date, same month"),
            pytest.param("2026-09-20", "2026-10-25", id="later month"),
        ],
    )
    def test_the_later_release_answers_whatever_the_dates(self, tmp_path, first, second):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.9.0", first, "owner/repo#1")
        _cut(repo, "v1.10.0", second, "owner/repo#2")
        assert _closes(repo) == ["owner/repo#2"]

    def test_a_prerelease_is_older_than_its_release(self, tmp_path):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#2")
        _cut(repo, "v1.0.0-rc.1", "2026-10-25", "owner/repo#1")
        assert _closes(repo) == ["owner/repo#2"]

    @pytest.mark.parametrize("named", ["v1.0.0", "1.0.0"])
    def test_release_names_an_earlier_one(self, tmp_path, named):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#1")
        _cut(repo, "v1.1.0", "2026-10-20", "owner/repo#2")
        assert _closes(repo, "--release", named) == ["owner/repo#1"]

    def test_release_reads_the_archive_though_a_fragment_is_pending(self, tmp_path):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#1")
        _write(repo, ".prawduct/changes/x.md", _fragment("x", "owner/repo#2"))
        assert _closes(repo) == ["owner/repo#2"]
        assert _closes(repo, "--release", "v1.0.0") == ["owner/repo#1"]

    def test_a_release_without_the_scope_is_no_record(self, tmp_path):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#1")
        out = _hook(repo, "change-record", "x", "--release", "v1.1.0")
        assert out.returncode == 1
        assert "x: no record" in out.stdout and "v1.1.0" in out.stdout and "#1" not in out.stdout

    @pytest.mark.parametrize("args", [("--release",), ("--release", "soon"), ("--release", "--json")])
    def test_a_release_that_is_no_version_is_a_usage_error(self, tmp_path, args):
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#1")
        out = _hook(repo, "change-record", "x", *args)
        assert out.returncode == 2 and "usage: change-record" in out.stderr


class TestSeveralEntriesForOneScopeInOneRelease:
    def _repo(self, tmp_path: Path) -> Path:
        repo = _trunk(tmp_path)
        _cut(repo, "v1.0.0", "2026-10-20", "owner/repo#1")
        _cut(repo, "v1.1.0", "2026-10-21", "owner/repo#2, owner/repo#3")
        _cut(repo, "v1.1.0", "2026-10-22", "owner/repo#3, owner/repo#4")
        return repo

    def test_every_entry_is_printed_and_the_older_release_is_not(self, tmp_path):
        out = _hook(self._repo(tmp_path), "change-record", "x")
        assert out.returncode == 0, out.stderr
        lines = [line for line in out.stdout.splitlines() if line.startswith("x: ")]
        assert len(lines) == 2 and all("release v1.1.0" in line for line in lines)
        assert "#1" not in out.stdout

    def test_json_closes_is_their_union(self, tmp_path):
        assert _closes(self._repo(tmp_path)) == ["owner/repo#3", "owner/repo#4", "owner/repo#2"]


class TestEntriesWithNoReadableVersion:
    def _archive(self, tmp_path: Path, *entries: str) -> Path:
        repo = _trunk(tmp_path)
        _write(repo, f"{ARCHIVE}/2026-10.md", "# Archive\n\n" + "\n".join(entries))
        return repo

    @staticmethod
    def _entry(date: str, closes: str, release: str = "") -> str:
        tag = f" | release={release}" if release else ""
        return f"## {date}: x\n\n<!-- prawduct: type=fix | scope=x | closes={closes}{tag} -->\n\nBody.\n"

    def test_a_versioned_entry_outranks_a_newer_unversioned_one(self, tmp_path):
        repo = self._archive(
            tmp_path, self._entry("2026-10-25", "owner/repo#1"), self._entry("2026-10-20", "owner/repo#2", "v1.0.0")
        )
        assert _closes(repo) == ["owner/repo#2"]

    def test_among_unversioned_entries_the_newest_date_answers(self, tmp_path):
        repo = self._archive(
            tmp_path, self._entry("2026-10-25", "owner/repo#2"), self._entry("2026-10-20", "owner/repo#1", "soon")
        )
        assert _closes(repo) == ["owner/repo#2"]

    def test_unversioned_entries_sharing_the_newest_date_are_not_merged(self, tmp_path):
        repo = self._archive(
            tmp_path, self._entry("2026-10-25", "owner/repo#2", "soon"), self._entry("2026-10-25", "owner/repo#1")
        )
        assert _closes(repo) == ["owner/repo#2"]

    def test_a_tag_written_without_its_v_is_the_version_it_names(self, tmp_path):
        repo = self._archive(
            tmp_path, self._entry("2026-10-25", "owner/repo#1", "v1.9.0"),
            self._entry("2026-10-20", "owner/repo#2", "1.10.0"),
        )
        assert _closes(repo) == ["owner/repo#2"]
        assert _closes(repo, "--release", "v1.10.0") == ["owner/repo#2"]


class TestOneHomeForTheRank:
    def test_change_record_and_plan_backfill_read_one_rank(self, tmp_path, monkeypatch):
        """The rank of a scope's entries lives in ``change_log.release_rank``; a
        policy change there must move change-record and plan-backfill together."""
        from lib import change_log, plan_backfill  # noqa: PLC0415

        entry = TestEntriesWithNoReadableVersion._entry
        repo = _trunk(tmp_path)
        _write(repo, f"{ARCHIVE}/2026-10.md", "# Archive\n\n" + entry("2026-10-25", "owner/repo#1", "v1.0.0")
               + "\n" + entry("2026-10-20", "owner/repo#2", "v2.0.0"))
        log = (repo / ARCHIVE / "2026-10.md").read_text(encoding="utf-8")
        assert [r.release for r in change_fragments.scope_change_records(repo, "x")] == ["v2.0.0"]
        assert plan_backfill.shipped_scopes(log)["x"] == "v2.0.0"
        # Change the policy in its home: rank by date alone, so the newer v1.0.0 entry leads.
        monkeypatch.setattr(change_log, "release_rank", lambda release, date: (0, (), date))
        assert [r.release for r in change_fragments.scope_change_records(repo, "x")] == ["v1.0.0"]
        assert plan_backfill.shipped_scopes(log)["x"] == "v1.0.0"


class TestEntriesPrintNewestFirst:
    def test_an_undated_or_out_of_order_bucket_does_not_lead(self, tmp_path):
        entry = TestEntriesWithNoReadableVersion._entry
        repo = _trunk(tmp_path)
        _write(repo, f"{ARCHIVE}/undated.md", "# Archive\n\n" + entry("", "owner/repo#1", "v1.0.0").replace("## : x", "## x"))
        _write(repo, f"{ARCHIVE}/2026-10.md", "# Archive\n\n" + entry("2026-10-05", "owner/repo#2", "v1.0.0")
               + "\n" + entry("2026-10-20", "owner/repo#3", "v1.0.0"))
        assert _closes(repo) == ["owner/repo#3", "owner/repo#2", "owner/repo#1"]


class TestTwoPullRequestsCutOneScopeIntoOneRelease:
    def test_each_line_names_its_entry_so_one_can_be_told_from_the_other(self, tmp_path):
        repo = TestEntriesWithNoReadableVersion()._archive(
            tmp_path,
            TestEntriesWithNoReadableVersion._entry("2026-10-25", "owner/repo#2", "v1.0.0").replace(": x\n", ": later work\n", 1),
            TestEntriesWithNoReadableVersion._entry("2026-10-20", "owner/repo#1", "v1.0.0").replace(": x\n", ": earlier work\n", 1),
        )
        lines = _hook(repo, "change-record", "x").stdout.splitlines()
        assert [("later work" in line, "#2" in line) for line in lines] == [(True, True), (False, False)]
        assert "2026-10-20: earlier work" in lines[1]
