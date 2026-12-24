"""Tests for lib/stranded_work.py — stranded branches, finished branches never
landed, and worktree liveness."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import TEST_NOW_EPOCH
from lib import stranded_work as sw
from lib.stranded_work import ACTIVE, IDLE, MISSING, RECENT, UNKNOWN, Signal

DAY = 86400


def git(cwd: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        cwd=str(cwd), capture_output=True, text=True, check=True,
    )
    return result.stdout


def commit(repo: Path, name: str, text: str = "x") -> None:
    (repo / name).write_text(text)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)


@pytest.fixture
def clone(tmp_path):
    """A clone of a bare origin with `main` pushed. Returns the clone path."""
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", str(repo))
    commit(repo, "a.txt")
    git(repo, "remote", "add", "origin", str(origin))
    git(repo, "push", "-q", "origin", "main")
    git(repo, "fetch", "-q", "origin")
    return repo


def _scan(repo: Path, **kw):
    kw.setdefault("roots", [])
    return sw.scan(repo, **kw)


# --- pure classification ------------------------------------------------------


class TestClassify:
    NOW = 1_000_000_000.0

    @pytest.mark.parametrize("age, expected", [
        (0, ACTIVE),
        (sw.ACTIVE_WITHIN_SECONDS, ACTIVE),
        (sw.ACTIVE_WITHIN_SECONDS + 1, RECENT),
        (sw.IDLE_AFTER_SECONDS - 1, RECENT),
        (sw.IDLE_AFTER_SECONDS, IDLE),
    ])
    def test_boundaries(self, age, expected):
        assert sw.classify(Signal("reflog", self.NOW - age), self.NOW) == expected

    def test_no_signal_is_unknown_never_idle(self):
        # Absence of evidence is not evidence of abandonment.
        assert sw.classify(None, self.NOW) == UNKNOWN

    @pytest.mark.parametrize("winner", ["transcript", "reflog", "session-start", "file-edit"])
    def test_the_newest_signal_wins_whatever_its_source(self, winner):
        sources = ["transcript", "reflog", "session-start", "file-edit"]
        signals = [Signal(s, 100.0 + (50 if s == winner else sources.index(s))) for s in sources]
        assert sw.newest(signals + [None]).source == winner

    def test_newest_of_nothing_is_none(self):
        assert sw.newest([None, None]) is None


class TestEncoding:
    def test_slashes_and_dots_become_dashes(self):
        # Observed on real roots: `.claude/worktrees` appears as `--claude-worktrees`.
        assert (sw.encode_project_dir("/Users/a/src/p/.claude/worktrees/x")
                == "-Users-a-src-p--claude-worktrees-x")

    def test_letters_and_digits_survive(self):
        assert sw.encode_project_dir("/tmp/Ab9") == "-tmp-Ab9"


# --- config roots and transcripts ---------------------------------------------


def _root(home: Path, name: str) -> Path:
    root = home / name
    (root / "projects").mkdir(parents=True)
    return root


def _transcript(root: Path, worktree: Path, name: str, at: float) -> Path:
    d = root / "projects" / sw.encode_project_dir(worktree)
    d.mkdir(parents=True, exist_ok=True)
    f = d / name
    f.write_text("{}\n")
    os.utime(f, (at, at))
    return f


class TestConfigRoots:
    def test_every_account_root_with_projects_is_found(self, tmp_path):
        a = _root(tmp_path, ".claude")
        b = _root(tmp_path, ".claude-second")
        c = _root(tmp_path, ".claude-second-devcontainer")
        (tmp_path / ".claude-empty").mkdir()  # no projects/: not a transcript root
        roots = sw.config_roots(env={}, home=tmp_path)
        assert set(roots) == {a, b, c}

    def test_config_dir_env_is_included_and_not_doubled(self, tmp_path):
        a = _root(tmp_path, ".claude")
        elsewhere = _root(tmp_path / "x", "cfg")
        roots = sw.config_roots(env={"CLAUDE_CONFIG_DIR": str(elsewhere)}, home=tmp_path)
        assert set(roots) == {a, elsewhere}
        roots = sw.config_roots(env={"CLAUDE_CONFIG_DIR": str(a)}, home=tmp_path)
        assert roots == [a], "the env var usually names one of the home roots"


class TestTranscriptSignal:
    def test_newest_across_every_root_wins(self, tmp_path):
        # Several accounts keep transcripts of different ages for one worktree;
        # only the newest across all of them says anything about now.
        wt = tmp_path / "wt"
        old, new = _root(tmp_path, ".claude"), _root(tmp_path, ".claude-second")
        _transcript(old, wt, "s1.jsonl", 1000.0)
        _transcript(new, wt, "s2.jsonl", 5000.0)
        assert sw.transcript_signal(wt, [old, new]) == Signal("transcript", 5000.0)
        assert sw.transcript_signal(wt, [old]) == Signal("transcript", 1000.0), (
            "positive control: one root alone answers with its own age"
        )

    def test_subagent_and_non_transcript_files_do_not_count(self, tmp_path):
        wt = tmp_path / "wt"
        root = _root(tmp_path, ".claude")
        _transcript(root, wt, "s1.jsonl", 1000.0)
        nested = root / "projects" / sw.encode_project_dir(wt) / "s1" / "subagents"
        nested.mkdir(parents=True)
        (nested / "agent.jsonl").write_text("{}")
        os.utime(nested / "agent.jsonl", (9000.0, 9000.0))
        other = root / "projects" / sw.encode_project_dir(wt) / "notes.txt"
        other.write_text("x")
        os.utime(other, (9000.0, 9000.0))
        assert sw.transcript_signal(wt, [root]) == Signal("transcript", 1000.0)

    def test_no_transcripts_is_no_signal(self, tmp_path):
        assert sw.transcript_signal(tmp_path / "wt", [_root(tmp_path, ".claude")]) is None


# --- stranded branches --------------------------------------------------------


class TestStrandedBranches:
    def test_a_local_only_branch_checked_out_nowhere_is_stranded(self, clone):
        git(clone, "switch", "-q", "-c", "fix/orphan")
        commit(clone, "b.txt")
        git(clone, "switch", "-q", "main")

        report = _scan(clone)

        assert [b.name for b in report.branches] == ["fix/orphan"]
        assert report.branches[0].unique_commits is None, "counted only on request"
        assert _scan(clone, count_commits=True).branches[0].unique_commits == 1

    def test_a_branch_named_like_a_directory_still_counts(self, clone):
        # Without `refs/heads/`, `git rev-list docs` is ambiguous when a `docs/`
        # directory exists, and the count silently becomes "?".
        (clone / "docs").mkdir()
        (clone / "docs" / "x.md").write_text("x")
        git(clone, "add", "docs")
        git(clone, "commit", "-q", "-m", "docs dir")
        git(clone, "push", "-q", "origin", "main")
        git(clone, "switch", "-q", "-c", "docs")
        commit(clone, "b.txt")
        git(clone, "switch", "-q", "main")
        rows = _scan(clone, count_commits=True).branches
        assert [(b.name, b.unique_commits) for b in rows] == [("docs", 1)]

    def test_a_deleted_worktree_does_not_hide_its_branch(self, clone, tmp_path):
        # git still lists a deleted worktree (prunable) and its branch, but nobody
        # can be working there; counting it as checked out would hide exactly the
        # unpushed work a deleted tree leaves behind.
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "fix/abandoned", str(wt))
        commit(wt, "b.txt")
        shutil.rmtree(wt)
        assert [b.name for b in _scan(clone).branches] == ["fix/abandoned"]

    def test_a_fresh_branch_is_stranded_too(self, clone):
        # The motivating branch was 18 hours old when it was missed; an age
        # floor would have excluded it. A commit made seconds ago still counts.
        git(clone, "switch", "-q", "-c", "fix/just-now")
        commit(clone, "b.txt")
        git(clone, "switch", "-q", "main")
        assert [b.name for b in _scan(clone).branches] == ["fix/just-now"]

    def test_a_pushed_branch_is_not(self, clone):
        git(clone, "switch", "-q", "-c", "fix/pushed")
        commit(clone, "b.txt")
        git(clone, "push", "-q", "origin", "fix/pushed")
        git(clone, "switch", "-q", "main")
        assert _scan(clone).branches == []

    def test_a_branch_some_OTHER_remote_ref_contains_is_not(self, clone):
        # main and develop diverge by SHA here; a branch whose commits reached
        # origin/main but not origin/develop is carried, not stranded.
        git(clone, "switch", "-q", "-c", "release-copy")
        commit(clone, "b.txt")
        git(clone, "push", "-q", "origin", "release-copy:other")
        git(clone, "fetch", "-q", "origin")
        git(clone, "switch", "-q", "main")
        assert _scan(clone).branches == []

    def test_a_branch_checked_out_in_a_worktree_is_not(self, clone, tmp_path):
        git(clone, "worktree", "add", "-q", "-b", "fix/in-use", str(tmp_path / "wt"))
        commit(tmp_path / "wt", "b.txt")
        assert _scan(clone).branches == []

    def test_a_tag_named_like_a_checked_out_branch_does_not_strand_it(self, clone, tmp_path):
        # `%(refname:short)` becomes `heads/v1` when a tag `v1` exists, and would
        # then match no worktree's branch: a live branch reported as stranded.
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "v1", str(wt))
        commit(wt, "b.txt")
        git(clone, "tag", "v1", "main")
        assert _scan(clone).branches == []
        shutil.rmtree(wt)
        assert [b.name for b in _scan(clone).branches] == ["v1"], (
            "positive control: once nobody holds it, the same branch is stranded, by its plain name"
        )

    def test_a_repo_with_no_remotes_reports_none(self, tmp_path):
        repo = tmp_path / "solo"
        git(tmp_path, "init", "-q", str(repo))
        commit(repo, "a.txt")
        git(repo, "switch", "-q", "-c", "side")
        commit(repo, "b.txt")
        git(repo, "switch", "-q", "main")

        report = _scan(repo)

        assert report.has_remotes is False
        assert report.branches == [], "with no remote, every branch would qualify and say nothing"


# --- worktrees ----------------------------------------------------------------


class TestWorktrees:
    def test_the_current_worktree_is_marked(self, clone, tmp_path):
        git(clone, "worktree", "add", "-q", "-b", "side", str(tmp_path / "wt"))
        rows = {Path(w.path).name: w for w in _scan(clone).worktrees}
        assert rows["repo"].is_current and not rows["wt"].is_current
        assert not {Path(w.path).name: w for w in _scan(tmp_path / "wt").worktrees}["repo"].is_current

    def test_an_untouched_worktree_goes_idle_and_counts_its_changes(self, clone, tmp_path):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        (wt / "wip.txt").write_text("unsaved thought")

        later = TEST_NOW_EPOCH + 3650 * DAY  # far past every file the test just wrote
        row = next(w for w in _scan(clone, now=later).worktrees if Path(w.path) == wt.resolve())

        assert row.state == IDLE
        assert row.dirty == 1
        assert row.last_activity is not None

    def test_a_fresh_edit_makes_it_active(self, clone, tmp_path):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        old = TEST_NOW_EPOCH - 30 * DAY
        for p in [wt / "a.txt", Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "logs" / "HEAD"]:
            os.utime(p, (old, old))
        (wt / "a.txt").write_text("edited now")

        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())

        assert row.state == ACTIVE
        assert row.last_activity.source == "file-edit"

    @pytest.mark.parametrize("edited_at, expected", [
        (TEST_NOW_EPOCH - 60, ACTIVE),
        (TEST_NOW_EPOCH - 3 * DAY, RECENT),
        (TEST_NOW_EPOCH - 30 * DAY, IDLE),
        (None, ACTIVE),
    ], ids=["a-minute-ago", "three-days-ago", "a-month-ago", "just-written"])
    def test_a_worktrees_age_is_read_from_the_plugins_clock(self, clone, tmp_path, edited_at, expected):
        """No `now` given: ages are measured from the suite's instant, so a file dated a minute
        before it is active (the wall clock would call it eleven months old). A file written
        during the run has an mtime after the pinned instant, an age below zero: it reads active,
        never unknown or old."""
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        old = TEST_NOW_EPOCH - 30 * DAY
        reflog = Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "logs" / "HEAD"
        for p in [reflog, *wt.rglob("*")]:
            os.utime(p, (old, old), follow_symlinks=False)
        (wt / "a.txt").write_text("edited")
        if edited_at is not None:
            os.utime(wt / "a.txt", (edited_at, edited_at))
        else:
            assert (wt / "a.txt").stat().st_mtime > TEST_NOW_EPOCH, "precondition: after the pin"

        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())

        assert row.state == expected

    def test_a_signal_after_now_is_active_never_unknown(self):
        assert sw.classify(Signal("file-edit", 5000.0), 1000.0) == ACTIVE
        assert sw.age_text(-4000.0) == "0m ago"

    def test_a_session_the_hook_just_opened_makes_it_active(self, clone, tmp_path):
        """`.session-start` is dated by the plugin's clock, the clock every signal is aged
        against: a session the hook opened a moment ago reads as a moment ago."""
        from _hook_inproc import PLUGIN_ROOT, run_hook

        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        (wt / ".prawduct").mkdir()
        res = run_hook("clear", "--session-start", cwd=wt,
                       env={"CLAUDE_PROJECT_DIR": str(wt), "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT)})
        assert res.returncode == 0, res.stderr
        marker = wt / ".prawduct" / ".session-start"
        assert marker.stat().st_mtime == TEST_NOW_EPOCH, "precondition: the marker is on the suite clock"
        # Every other signal is a month old, so the marker alone can make the tree active.
        old = TEST_NOW_EPOCH - 30 * DAY
        reflog = Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "logs" / "HEAD"
        for p in [reflog, wt / ".prawduct", *(p for p in wt.rglob("*") if p != marker)]:
            os.utime(p, (old, old), follow_symlinks=False)

        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())

        assert (row.state, row.last_activity.source) == (ACTIVE, "session-start")
        # Control: the same tree a week later is idle, so the marker's age is what held it active.
        row = next(w for w in _scan(clone, now=TEST_NOW_EPOCH + 8 * DAY).worktrees
                   if Path(w.path) == wt.resolve())
        assert row.state == IDLE

    def test_a_fresh_commit_on_a_clean_tree_is_seen_through_the_reflog(self, clone, tmp_path):
        # Clean tree, no transcript, no governed session: the commit is the only
        # trace an agent left, and only the reflog carries it.
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        commit(wt, "b.txt")

        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())

        assert row.dirty == 0
        assert (row.state, row.last_activity.source) == (ACTIVE, "reflog")

    def test_a_transcript_in_any_root_makes_it_active(self, clone, tmp_path):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        old = TEST_NOW_EPOCH - 30 * DAY
        os.utime(Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "logs" / "HEAD", (old, old))
        root = _root(tmp_path / "home", ".claude-second")
        _transcript(root, wt.resolve(), "s.jsonl", TEST_NOW_EPOCH)

        row = next(w for w in _scan(clone, roots=[root]).worktrees if Path(w.path) == wt.resolve())

        assert (row.state, row.last_activity.source) == (ACTIVE, "transcript")

    def test_a_deleted_worktree_is_missing_not_idle(self, clone, tmp_path):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        shutil.rmtree(wt)
        states = {w.state for w in _scan(clone).worktrees if not w.is_current}
        assert states == {MISSING}

    def test_an_unreadable_worktree_is_unknown_not_missing(self, clone, tmp_path, monkeypatch):
        # A permission error says nothing about whether the tree exists, and
        # "missing" would tell the reader to prune it.
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        real_is_dir = Path.is_dir

        def is_dir(self):
            if self == wt.resolve():
                raise PermissionError("denied")
            return real_is_dir(self)
        monkeypatch.setattr(Path, "is_dir", is_dir)

        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())

        assert row.state == UNKNOWN

    def test_observing_a_sibling_never_rewrites_its_index(self, clone, tmp_path):
        """The index mtime would report the probe itself as activity, so the
        scan must not refresh it. Made stat-stale first, so a plain `git
        status` WOULD rewrite it — the positive control below proves that."""
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        index = Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "index"

        def make_stale():
            old = TEST_NOW_EPOCH - 5 * DAY
            os.utime(index, (old, old))
            os.utime(wt / "a.txt", None)  # tracked file newer than the index
            return index.stat().st_mtime

        before = make_stale()
        _scan(clone)
        assert index.stat().st_mtime == before

        before = make_stale()
        git(wt, "status", "--porcelain")
        assert index.stat().st_mtime != before, "positive control: a plain status does rewrite it"


# --- degradation --------------------------------------------------------------


class TestDegradation:
    """Every git call that can fail, failing: the report names it and nothing
    raises. Faked at the shared runner, the one door every call goes through."""

    @staticmethod
    def _fail(monkeypatch, *match, rc=1, err="fatal: timed out"):
        """Fail every call whose args START with ``match``; the rest run."""
        from lib import evidence
        real = evidence.run_git

        def run_git(root, *args, **kwargs):
            if args[:len(match)] == match:
                return rc, "", err
            return real(root, *args, **kwargs)
        monkeypatch.setattr(evidence, "run_git", run_git)

    def test_a_failed_worktree_listing_is_not_checked_not_nothing_found(self, clone, monkeypatch):
        monkeypatch.setattr(sw.gitstate, "worktree_records", lambda d: None)
        report = _scan(clone)
        assert report.worktrees_checked is False
        assert "could not list worktrees" in report.problems

    def test_a_failed_remote_listing_is_named(self, clone, monkeypatch):
        self._fail(monkeypatch, "for-each-ref")
        assert "could not list remote-tracking refs" in _scan(clone).problems

    def test_a_failed_branch_walk_is_named(self, clone, monkeypatch):
        self._fail(monkeypatch, "rev-list")
        assert "could not compare local branches with the remotes" in _scan(clone).problems

    def test_a_failed_branch_listing_is_named(self, clone, monkeypatch):
        # The SECOND for-each-ref (refs/heads), after the remotes one succeeded.
        from lib import evidence
        real = evidence.run_git

        def run_git(root, *args, **kwargs):
            if args[:1] == ("for-each-ref",) and args[-1] == "refs/heads/":
                return 1, "", "fatal"
            return real(root, *args, **kwargs)
        monkeypatch.setattr(evidence, "run_git", run_git)
        assert "could not compare local branches with the remotes" in _scan(clone).problems

    def test_a_failed_count_leaves_the_count_unknown_not_the_branch(self, clone, monkeypatch):
        git(clone, "switch", "-q", "-c", "fix/orphan")
        commit(clone, "b.txt")
        git(clone, "switch", "-q", "main")
        self._fail(monkeypatch, "rev-list", "--count")
        rows = _scan(clone, count_commits=True).branches
        assert [(b.name, b.unique_commits) for b in rows] == [("fix/orphan", None)]

    def test_no_git_dir_still_classifies_from_the_other_signals(self, clone, tmp_path, monkeypatch):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        (wt / "wip.txt").write_text("x")
        self._fail(monkeypatch, "rev-parse", "--absolute-git-dir")
        row = next(w for w in _scan(clone).worktrees if Path(w.path) == wt.resolve())
        assert (row.state, row.last_activity.source) == (ACTIVE, "file-edit")

    def test_no_toplevel_falls_back_to_the_directory_asked_about(self, clone, monkeypatch):
        self._fail(monkeypatch, "rev-parse", "--show-toplevel")
        rows = _scan(clone).worktrees
        assert [w.is_current for w in rows] == [True]

    def test_a_folder_that_is_not_a_repo_is_silent_not_a_problem(self, tmp_path):
        plain = tmp_path / "plain"
        plain.mkdir()
        report = _scan(plain)
        assert report.problems == [] and report.worktrees == [] and report.branches == []
        assert sw.stranded_branches(plain) == ([], True, None)

    def test_a_failed_status_leaves_the_dirty_count_unknown(self, clone, tmp_path, monkeypatch):
        git(clone, "worktree", "add", "-q", "-b", "side", str(tmp_path / "wt"))
        self._fail(monkeypatch, "status", err="fatal: index file corrupt")
        rows = [w for w in _scan(clone).worktrees if not w.is_current]
        assert rows and all(w.dirty is None for w in rows)

    def test_a_blown_budget_reports_the_rest_unchecked(self, clone, tmp_path):
        for name in ("a", "b"):
            git(clone, "worktree", "add", "-q", "-b", name, str(tmp_path / name))
        report = _scan(clone, budget_seconds=-1)
        assert all(w.state == UNKNOWN for w in report.worktrees)
        assert any("scan budget" in p for p in report.problems)

    def test_an_unresolvable_home_yields_no_roots(self, monkeypatch):
        def no_home():
            raise RuntimeError("Could not determine home directory.")
        monkeypatch.setattr(sw.Path, "home", staticmethod(no_home))
        assert sw.config_roots(env={}) == []


# --- command ------------------------------------------------------------------


class TestCommand:
    def test_json_is_versioned_and_parses(self, clone, capsys):
        assert sw.worktrees_cmd(clone, ["--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert payload["schema_version"] == sw.SCHEMA_VERSION
        assert payload["worktrees"][0]["is_current"] is True

    def test_json_keys_are_the_documented_contract(self, clone, capsys):
        """api-contract.md lists these keys. They come from dataclass field
        names, so a rename would change the published payload silently."""
        git(clone, "switch", "-q", "-c", "fix/orphan")
        commit(clone, "b.txt")
        git(clone, "switch", "-q", "main")
        assert sw.worktrees_cmd(clone, ["--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        assert set(payload) == {"schema_version", "worktrees", "branches", "unlanded",
                                "worktrees_checked", "has_remotes", "problems"}
        assert set(payload["worktrees"][0]) == {"path", "branch", "is_current", "ephemeral",
                                                "state", "last_activity", "dirty"}
        assert set(payload["worktrees"][0]["last_activity"]) == {"source", "at"}
        assert set(payload["branches"][0]) == {"name", "last_commit", "unique_commits"}
        assert payload["branches"][0]["unique_commits"] == 1, "the table asks for counts"

    def test_table_warns_that_liveness_is_inferred(self, clone, capsys):
        assert sw.worktrees_cmd(clone, []) == 0
        out = capsys.readouterr().out
        assert "this session" in out
        assert "looks idle" in out, "the reader is told liveness is inferred"
        # Deferring to advisories, not a flat "never adopt": the delegate-worktree
        # advisory legitimately directs cleanup of another worktree.
        assert "only when the user or an advisory asks" in out

    def test_transcripts_are_read_under_the_configured_home(self, clone, tmp_path, tmp_path_factory):
        """`CLAUDE_CONFIG_DIR` is where the command looks for session transcripts: a
        fresh one makes an otherwise idle sibling read as active. Control: the same
        tree without the variable reads idle, so the difference is the variable's."""
        from _hook_inproc import run_hook

        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "side", str(wt))
        reflog = Path(git(wt, "rev-parse", "--absolute-git-dir").strip()) / "logs" / "HEAD"
        month_ago = TEST_NOW_EPOCH - 30 * DAY
        os.utime(reflog, (month_ago, month_ago))
        transcripts = tmp_path / "config" / "projects" / sw.encode_project_dir(wt.resolve())
        transcripts.mkdir(parents=True)
        (transcripts / "session.jsonl").write_text("{}\n")

        def sibling(**env):
            res = run_hook("worktrees", "--json", cwd=clone,
                           env={"HOME": str(tmp_path_factory.mktemp("home")),
                                "CLAUDE_PROJECT_DIR": str(clone), **env})
            assert res.returncode == 0, res.stderr
            (row,) = [w for w in json.loads(res.stdout)["worktrees"] if not w["is_current"]]
            return row["state"], row["last_activity"]["source"]

        assert sibling() == (IDLE, "reflog")
        assert sibling(CLAUDE_CONFIG_DIR=str(tmp_path / "config")) == (ACTIVE, "transcript")

    def test_unknown_argument_is_a_usage_error(self, clone, capsys):
        assert sw.worktrees_cmd(clone, ["--all"]) == 2
        err = capsys.readouterr().err
        assert "usage" in err and "[--prs]" in err


# --- finished, pushed, unmerged branches and their pull requests (#843) ------


def _claim(repo: Path, branch: str, *, name: str | None = None, ticked: bool = True) -> None:
    """A build plan claiming ``branch`` with base ``main``, its one chunk ticked or not."""
    artifacts = repo / ".prawduct" / "artifacts"
    artifacts.mkdir(parents=True, exist_ok=True)
    (repo / ".prawduct" / "changes").mkdir(exist_ok=True)
    scope = name or branch.replace("/", "-")
    (artifacts / f"build-plan-{scope}.md").write_text(
        f"---\nartifact: build-plan\nscope: {scope}\nbranch: {branch}\nbase: main\n---\n\n"
        "# Build Plan\n\n## Build Chunks\n\n### Chunk 01: c01\n\n"
        f"## Status\n\n- [{'x' if ticked else ' '}] Chunk 01\n"
    )


def _finished(
    repo: Path, branch: str, *, age_days: float = 3, push: bool = True, ticked: bool = True
) -> None:
    """Cut ``branch`` from main, commit on it ``age_days`` ago, push it, and
    write the ticked build plan claiming it."""
    git(repo, "switch", "-q", "-c", branch, "main")
    name = f"{branch.replace('/', '-')}.txt"
    (repo / name).write_text(name)
    git(repo, "add", name)
    # The suite's clock, which dates git's commits and the plugin's ages of them alike.
    stamp = f"@{int(TEST_NOW_EPOCH - age_days * DAY)} +0000"
    subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "commit", "-q", "-m", name],
        cwd=str(repo), check=True, capture_output=True,
        env={**os.environ, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
    )
    if push:
        git(repo, "push", "-q", "origin", branch)
    git(repo, "switch", "-q", "main")
    _claim(repo, branch, ticked=ticked)


@pytest.fixture
def fake_gh(monkeypatch):
    """Answers `gh pr list` through the suite's child stand-in (`_hook_inproc.stub_children`),
    so `_gh_json`'s parsing and failure handling run for real and no `gh` child starts. Answers
    are per branch asked about (`--head`); every call is logged."""
    from _hook_inproc import stub_children

    served: dict[str, list] = {}
    failing: set[str] = set()
    calls: list[list[str]] = []

    def gh(argv: list[str], stdin: "str | None") -> "tuple[int, str, str]":
        gh_args = list(argv[1:])
        calls.append(gh_args)
        head = gh_args[gh_args.index("--head") + 1] if "--head" in gh_args else ""
        if head in failing:
            return 1, "", ""
        return 0, json.dumps(served.get(head, [])), ""

    stub_children(monkeypatch, {"gh": gh})

    class Fake:
        def serve(self, branch, prs):
            served[branch] = prs

        def fails(self, branch):
            failing.add(branch)

        def calls(self):
            return list(calls)
    return Fake()


def _section(out: str) -> str:
    """The table's finished-branch section, up to the next heading or note."""
    start = out.index("FINISHED BRANCHES")
    rest = out[start:].splitlines()
    lines = [rest[0]]
    for line in rest[1:]:
        if not line.startswith("  "):
            break
        lines.append(line)
    return "\n".join(lines)


class TestUnlandedBranches:
    def test_the_table_lists_them_offline_and_asks_nothing(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        assert sw.worktrees_cmd(clone, []) == 0
        section = _section(capsys.readouterr().out)
        assert "fix/x" in section and "build-plan-fix-x.md" in section
        # The commit is aged on the clock git dated it by, not the filesystem's.
        assert "  fix/x  last 3d ago  " in section, section
        assert "pull request not checked" in section
        assert "--prs" in section, "the table names how to ask"
        assert fake_gh.calls() == [], "the default table makes no network call"

    def test_prs_asks_once_per_branch_for_every_state(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        assert sw.worktrees_cmd(clone, ["--prs"]) == 0
        section = _section(capsys.readouterr().out)
        assert "no pull request, ever" in section
        [call] = fake_gh.calls()
        assert call[:6] == ["pr", "list", "--state", "all", "--head", "fix/x"]

    def test_a_pull_request_in_any_state_is_named(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        fake_gh.serve("fix/x", [
            {"number": 7, "state": "CLOSED", "isCrossRepository": False},
            {"number": 3, "state": "CLOSED", "isCrossRepository": False},
        ])
        assert sw.worktrees_cmd(clone, ["--prs"]) == 0
        section = _section(capsys.readouterr().out)
        assert "pull request #7 (closed)" in section
        assert "no pull request, ever" not in section

    def test_a_forks_same_named_branch_is_not_this_ones(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        fake_gh.serve("fix/x", [{"number": 9, "state": "OPEN", "isCrossRepository": True}])
        assert sw.worktrees_cmd(clone, ["--prs"]) == 0
        assert "no pull request, ever" in _section(capsys.readouterr().out)

    def test_gh_failing_is_could_not_ask_never_none(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        fake_gh.fails("fix/x")
        assert sw.worktrees_cmd(clone, ["--prs"]) == 0
        section = _section(capsys.readouterr().out)
        assert "could not ask gh" in section
        assert "no pull request, ever" not in section

    def test_checks_are_capped_oldest_first_and_the_rest_named(self, clone, fake_gh, capsys):
        for n in range(sw.MAX_PR_CHECKS + 1):
            _finished(clone, f"fix/b{n}", age_days=2 + n)
        assert sw.worktrees_cmd(clone, ["--prs", "--json"]) == 0
        payload = json.loads(capsys.readouterr().out)
        asked = [c[5] for c in fake_gh.calls()]
        assert len(asked) == sw.MAX_PR_CHECKS == 8
        assert "fix/b0" not in asked, "the newest is the one left unchecked"
        by_name = {r["name"]: r for r in payload["unlanded"]}
        assert by_name["fix/b0"]["pr_check"] == "unchecked"
        assert any("not checked" in p and "1 " in p for p in payload["problems"])

    def test_json_rows_carry_the_documented_keys(self, clone, fake_gh, capsys):
        _finished(clone, "fix/x")
        fake_gh.serve("fix/x", [{"number": 4, "state": "MERGED", "isCrossRepository": False}])
        assert sw.worktrees_cmd(clone, ["--json", "--prs"]) == 0
        [row] = json.loads(capsys.readouterr().out)["unlanded"]
        assert set(row) == {"name", "last_commit", "plans", "pr_check", "pull_request"}
        assert row["pr_check"] == "found"
        assert row["pull_request"] == {"number": 4, "state": "merged"}
        assert row["plans"] == ["build-plan-fix-x.md"]

    def test_the_egress_inventory_names_this_caller(self):
        """`--prs` reaches the network through git_hygiene's gh seam, so the
        egress_boundary clause for that seam must name it as a caller."""
        repo_root = Path(__file__).resolve().parents[1]
        state = (repo_root / ".prawduct" / "project-state.yaml").read_text()
        clause = state[state.index("lib/git_hygiene.py"):]
        clause = clause[:clause.index('"')]
        assert "any_pr_for" in clause and "worktrees --prs" in clause
        source = (repo_root / "plugin" / "lib" / "stranded_work.py").read_text()
        assert "git_hygiene.any_pr_for" in source, "control: the caller the clause names exists"

    def test_a_worktrees_only_scan_never_looks(self, clone, monkeypatch):
        _finished(clone, "fix/x")
        monkeypatch.setattr(sw, "unlanded_branches", lambda *a, **k: pytest.fail("asked about worktrees only"))
        assert _scan(clone, branches=False).unlanded == []


def _unlanded(repo: Path) -> list[str]:
    rows, problem = sw.unlanded_branches(repo)
    assert problem is None, problem
    return [r.name for r in rows]


class TestWhichBranchesAreUnlanded:
    """Each silent case carries the control that differs only in the fact it turns on."""

    def test_the_branch_checked_out_here_is_not_exempt(self, clone):
        # #843 Decision 3: the cost example was a finished branch its own session
        # had moved on from; "wherever I stand" is no pass.
        _finished(clone, "fix/x")
        git(clone, "switch", "-q", "fix/x")
        assert _unlanded(clone) == ["fix/x"]

    def test_one_open_claimant_among_several_keeps_it_quiet(self, clone):
        _finished(clone, "fix/x")
        assert _unlanded(clone) == ["fix/x"], "positive control"
        _claim(clone, "fix/x", name="second", ticked=False)
        assert _unlanded(clone) == []

    def test_a_branch_no_plan_claims_has_no_reading_of_finished(self, clone):
        _finished(clone, "fix/x")
        (clone / ".prawduct" / "artifacts" / "build-plan-fix-x.md").unlink()
        _claim(clone, "fix/other")
        assert _unlanded(clone) == []

    def test_a_branch_finished_within_a_day_is_not_yet_a_problem(self, clone):
        _finished(clone, "fix/x", age_days=0.5)
        _finished(clone, "fix/y", age_days=1.1)
        assert _unlanded(clone) == ["fix/y"]

    def test_an_unpushed_branch_is_stranded_not_unlanded(self, clone):
        _finished(clone, "fix/x", push=False)
        assert _unlanded(clone) == []
        assert [b.name for b in _scan(clone).branches] == ["fix/x"], "control: the other list has it"

    def test_a_merged_branch_has_landed(self, clone):
        _finished(clone, "fix/x")
        assert _unlanded(clone) == ["fix/x"], "positive control"
        git(clone, "merge", "-q", "--no-ff", "-m", "merge fix/x", "fix/x")
        git(clone, "push", "-q", "origin", "main")
        assert _unlanded(clone) == []

    def test_a_long_lived_branch_is_never_a_pull_requests_head(self, clone):
        _finished(clone, "release/1.0")
        _finished(clone, "relief/1.0")
        assert _unlanded(clone) == ["relief/1.0"]

    def test_a_branch_another_worktree_holds_is_left_alone(self, clone, tmp_path):
        _finished(clone, "fix/x")
        assert _unlanded(clone) == ["fix/x"], "positive control"
        git(clone, "worktree", "add", "-q", str(tmp_path / "wt"), "fix/x")
        assert _unlanded(clone) == []

    def test_a_failed_worktree_listing_is_a_problem_not_nothing_found(self, clone, monkeypatch):
        _finished(clone, "fix/x")
        monkeypatch.setattr(sw.gitstate, "worktree_records", lambda _root: None)
        rows, problem = sw.unlanded_branches(clone)
        assert rows == [] and "could not list worktrees" in problem


class TestSessionStartSweepsNothing:
    """Session start's cost must not grow with the clone's plans, branches or
    worktrees (issue #181), so the assertions are on the work itself, through the
    real ``clear``."""

    @staticmethod
    def _start(clone, tmp_path_factory):
        from _hook_inproc import run_hook
        home = tmp_path_factory.mktemp("home")
        res = run_hook("clear", "--session-start", cwd=clone,
                       env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(clone)})
        assert res.returncode == 0, res.stderr
        assert "== SESSION BRIEFING ==" in res.stdout, res.stdout
        return res.stdout

    def test_only_the_bound_plans_chunk_state_is_derived(self, clone, tmp_path_factory, monkeypatch):
        from lib import plan_status
        _finished(clone, "fix/pushed-unmerged")
        _claim(clone, "fix/never-created", ticked=False)
        _claim(clone, "fix/here", ticked=False)
        (clone / ".prawduct" / "project-state.yaml").write_text("product_identity:\n  name: P\n")
        git(clone, "switch", "-q", "-c", "fix/here")
        derived: list[str] = []
        real = plan_status.chunk_states

        def recording(plan_path, *a, **k):
            derived.append(Path(plan_path).name)
            return real(plan_path, *a, **k)
        monkeypatch.setattr(plan_status, "chunk_states", recording)
        self._start(clone, tmp_path_factory)
        assert set(derived) == {"build-plan-fix-here.md"}, "the bound plan's, and no other's"

    def test_no_worktree_is_walked(self, clone, tmp_path, tmp_path_factory, monkeypatch):
        _claim(clone, "fix/x")
        (clone / ".prawduct" / "project-state.yaml").write_text("product_identity:\n  name: P\n")
        git(clone, "worktree", "add", "-q", "-b", "side", str(tmp_path / "sibling"))
        walked: list[str] = []
        real = sw._scan_worktree

        def recording(record, **k):
            walked.append(Path(record["worktree"]).name)
            return real(record, **k)
        monkeypatch.setattr(sw, "_scan_worktree", recording)
        self._start(clone, tmp_path_factory)
        assert walked == []
        _scan(clone, branches=False)
        assert sorted(walked) == ["repo", "sibling"], "control: the recorder sees a walk"

    def test_an_advisory_whose_probe_was_retired_resolves_itself(self, clone, tmp_path_factory):
        """A clone that updates with one of these open must not carry it forever:
        nothing is left that could answer it."""
        prawduct = clone / ".prawduct"
        prawduct.mkdir()
        (prawduct / "project-state.yaml").write_text("product_identity:\n  name: P\n")
        retired = [("git-hygiene", "tidy-available"), ("flaky-tests", "unfiled-flaky-tests"),
                   ("branch-landing", "finished-branch-unlanded")]
        store = prawduct / ".advisories.json"
        store.write_text(json.dumps({"schema_version": 1, "advisories": [
            {"id": f"{feature}-{kind}-v1-abc123", "feature": feature, "type": kind,
             "probe_version": 1, "state": "active", "priority": "info", "evidence": ["x"],
             "trigger_summary": f"old {kind}", "triggered_at": "2026-01-01T00:00:00Z"}
            for feature, kind in retired
        ]}))
        out = self._start(clone, tmp_path_factory)
        assert not [kind for _f, kind in retired if f"old {kind}" in out]
        after = {a["id"]: a["state"] for a in json.loads(store.read_text())["advisories"]}
        assert [after[f"{f}-{k}-v1-abc123"] for f, k in retired] == ["resolved"] * 3


class TestRecordHelpers:
    """gitstate's two readers of a worktree record — one answer per question,
    so the scan and the branch check cannot disagree about the same tree."""

    def test_branch_strips_exactly_refs_heads(self):
        from lib import gitstate
        assert gitstate.record_branch({"branch": "refs/heads/heads/x"}) == "heads/x"
        assert gitstate.record_branch({"detached": ""}) is None

    def test_gone_means_prunable_or_no_directory(self, tmp_path):
        from lib import gitstate
        assert gitstate.record_is_gone({"worktree": str(tmp_path), "prunable": "gitdir missing"}) is True
        assert gitstate.record_is_gone({"worktree": str(tmp_path / "nope")}) is True
        assert gitstate.record_is_gone({"worktree": str(tmp_path)}) is False

    def test_a_locked_tree_on_absent_storage_is_unknown_not_gone(self, tmp_path):
        from lib import gitstate
        away = {"worktree": str(tmp_path / "on-unmounted-drive"), "locked": "usb stick"}
        assert gitstate.record_is_gone(away) is None
        assert gitstate.record_is_gone({**away, "prunable": "x"}) is True, "git's own verdict wins"

    def test_a_locked_absent_worktree_still_holds_its_branch(self, clone, tmp_path):
        wt = tmp_path / "wt"
        git(clone, "worktree", "add", "-q", "-b", "fix/on-usb", str(wt))
        commit(wt, "b.txt")
        git(clone, "worktree", "lock", "--reason", "usb", str(wt))
        shutil.rmtree(wt)
        assert _scan(clone).branches == []


class TestWorktreeRecords:
    """gitstate.worktree_records at its own door — every other test stubs it,
    so these are the only ones that reach its three answers."""

    def test_a_real_repo_lists_its_worktrees(self, clone, tmp_path):
        from lib import gitstate
        git(clone, "worktree", "add", "-q", "-b", "side", str(tmp_path / "wt"))
        records = gitstate.worktree_records(clone)
        assert [gitstate.record_branch(r) for r in records] == ["main", "side"]
        assert all("HEAD" in r for r in records)

    def test_a_plain_directory_is_empty_not_failed(self, tmp_path):
        from lib import gitstate
        plain = tmp_path / "plain"
        plain.mkdir()
        assert gitstate.worktree_records(plain) == []

    def test_git_failing_inside_a_real_repo_is_none(self, clone, monkeypatch):
        """The answer every "could not check" message depends on. Only the
        listing fails; the repo-ness check runs for real and says yes."""
        from lib import gitstate
        real = gitstate._run_git_text

        def run(project_dir, *args):
            if args[:1] == ("worktree",):
                return 128, ""
            return real(project_dir, *args)
        monkeypatch.setattr(gitstate, "_run_git_text", run)

        assert gitstate.worktree_records(clone) is None

    def test_git_missing_entirely_reads_as_no_repo(self, clone, monkeypatch):
        # With no git at all, repo-ness cannot be asked; the fail-soft answer is
        # the quiet one, and the runner must not raise on the way there.
        from lib import gitstate

        def no_git(*a, **k):
            raise FileNotFoundError("git")
        monkeypatch.setattr(gitstate.subprocess, "run", no_git)
        assert gitstate.worktree_records(clone) == []
