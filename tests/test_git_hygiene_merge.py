"""Tests for git-tidy's targeted moments: `--after-merge` and `--reap`."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
from pathlib import Path

import pytest

from _hook_inproc import run_hook, stub_children
from lib import git_hygiene as gh
from lib.git_hygiene import DONE, FAILED, KEPT, REMOVED, SKIPPED

REPO_ROOT = Path(__file__).resolve().parent.parent
HOOK = REPO_ROOT / "plugin" / "bin" / "prawduct-hook"

# Responses are files named by what was asked; every call is logged in order.
FAKE_GH = r'''#!PYTHON
import json, os, sys
d = os.environ["FAKE_GH_DIR"]
args = sys.argv[1:]
with open(os.path.join(d, "calls.log"), "a") as f:
    f.write(json.dumps(args) + "\n")
def opt(name):
    return args[args.index(name) + 1].replace("/", "--") if name in args else ""
if args[:2] == ["pr", "view"]:
    key = "view-" + args[2]
elif args[:2] == ["pr", "edit"]:
    key = "edit"
elif "--base" in args:
    key = "base-" + opt("--base")
else:
    key = opt("--state") + "-head-" + opt("--head")
if os.path.exists(os.path.join(d, "fail-" + key)):
    sys.exit(1)
if key == "edit":
    sys.exit(0)
path = os.path.join(d, key + ".json")
print(open(path).read() if os.path.exists(path) else "[]")
'''


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
        cwd=str(cwd), capture_output=True, text=True, check=True,
    ).stdout


def commit(repo: Path, name: str) -> str:
    (repo / name).write_text(name)
    git(repo, "add", name)
    git(repo, "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD").strip()


def tip(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", ref).strip()


def has_branch(repo: Path, name: str) -> bool:
    return bool(git(repo, "branch", "--list", name).strip())


def remote_has(repo: Path, name: str) -> bool:
    return bool(git(repo, "ls-remote", "origin", f"refs/heads/{name}").strip())


@pytest.fixture
def fake(tmp_path, monkeypatch):
    d = tmp_path / "fakegh"
    (d / "bin").mkdir(parents=True)
    exe = d / "bin" / "gh"
    exe.write_text(FAKE_GH.replace("#!PYTHON", f"#!{sys.executable}"))
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("FAKE_GH_DIR", str(d))
    monkeypatch.setenv("PATH", f"{d / 'bin'}{os.pathsep}{os.environ['PATH']}")

    class Fake:
        def serve(self, key, data):
            (d / f"{key.replace('/', '--')}.json").write_text(json.dumps(data))

        def fails(self, key):
            """Make the one query answered by ``key`` exit 1."""
            (d / f"fail-{key.replace('/', '--')}").write_text("")

        def base_listing_fails(self, branch):
            self.fails(f"base-{branch}")

        def edit_fails(self):
            self.fails("edit")

        def calls(self):
            log = d / "calls.log"
            return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

    # The script stays on PATH (a `which` finds it) while `gh` calls are answered in-process by
    # its Python twin, so no test starts the script as a child; TestFakeGhParity holds them equal.
    stub_children(monkeypatch, {"gh": _fake_gh_stub(d)})
    return Fake()


def _fake_gh_stub(d: Path):
    """`FAKE_GH`'s answers as Python: the same key from the same argv, call log and `fail-` files."""

    def gh(argv: list[str], _input):
        args = argv[1:]
        with open(d / "calls.log", "a") as f:
            f.write(json.dumps(args) + "\n")

        def opt(name):
            return args[args.index(name) + 1].replace("/", "--") if name in args else ""

        if args[:2] == ["pr", "view"]:
            key = "view-" + args[2]
        elif args[:2] == ["pr", "edit"]:
            key = "edit"
        elif "--base" in args:
            key = "base-" + opt("--base")
        else:
            key = opt("--state") + "-head-" + opt("--head")
        if (d / ("fail-" + key)).exists():
            return 1, "", ""
        if key == "edit":
            return 0, "", ""
        path = d / (key + ".json")
        return 0, (path.read_text() if path.exists() else "[]") + "\n", ""

    return gh


@pytest.fixture
def repo(tmp_path):
    origin = tmp_path / "origin.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    r = tmp_path / "repo"
    git(tmp_path, "init", "-q", str(r))
    commit(r, "a.txt")
    git(r, "remote", "add", "origin", str(origin))
    git(r, "branch", "develop")
    git(r, "push", "-q", "-u", "origin", "main", "develop")
    git(r, "remote", "set-head", "origin", "main")
    return r


def merge_on_remote(repo: Path, tmp_path: Path, branch: str, base: str = "develop") -> None:
    """What GitHub does on a merge-commit merge: merge the head into base on the
    remote, from a clone that is not this one."""
    other = tmp_path / f"merger-{branch.replace('/', '-')}"
    if not other.exists():
        git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    git(other, "fetch", "-q", "origin")
    git(other, "checkout", "-q", "-B", base, f"origin/{base}")
    git(other, "merge", "-q", "--no-ff", "-m", f"merge {branch}", f"origin/{branch}")
    git(other, "push", "-q", "origin", base)


def feature_pushed(repo: Path, branch: str, base: str = "develop") -> str:
    git(repo, "checkout", "-q", "-b", branch, base)
    sha = commit(repo, branch.replace("/", "-") + ".txt")
    git(repo, "push", "-q", "-u", "origin", branch)
    return sha


def serve_merged(fake, branch: str, sha: str, base: str = "develop", number: int = 12, **extra):
    fake.serve(f"merged-head-{branch}", [{
        "number": number, "state": "MERGED", "headRefName": branch, "headRefOid": sha,
        "baseRefName": base, "isCrossRepository": False, **extra}])


class TestAfterMergeFromTheMainWorktree:
    def test_it_deletes_both_copies_and_lands_on_the_updated_base(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        serve_merged(fake, "feat/x", sha)
        steps = gh.after_merge(repo, "feat/x")
        assert [s.result for s in steps] == [REMOVED, DONE, REMOVED], steps
        assert not has_branch(repo, "feat/x") and not remote_has(repo, "feat/x")
        assert git(repo, "symbolic-ref", "--short", "HEAD").strip() == "develop"
        assert tip(repo, "develop") == tip(repo, "origin/develop"), "fast-forwarded"

    def test_a_named_pull_request_is_read_with_pr_view(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        fake.serve("view-31", {"number": 31, "state": "MERGED", "headRefName": "feat/x",
                               "headRefOid": sha, "baseRefName": "develop", "isCrossRepository": False})
        steps = gh.after_merge(repo, "feat/x", pr="31")
        assert not has_branch(repo, "feat/x")
        assert ["pr", "view", "31"] == fake.calls()[0][:3]
        assert steps[-1].result == REMOVED

    def test_no_merged_request_fails_the_step_and_touches_nothing(self, repo, fake):
        """A merge flow that reaches this step with no merged request to follow has
        gone wrong, so the step fails (exit 1) rather than skipping quietly."""
        feature_pushed(repo, "feat/x")
        steps = gh.after_merge(repo, "feat/x")
        assert [s.result for s in steps] == [FAILED] and "no merged pull request" in steps[0].detail
        assert has_branch(repo, "feat/x") and remote_has(repo, "feat/x")

    def test_a_pr_number_from_another_branch_says_so(self, repo, fake):
        feature_pushed(repo, "feat/x")
        fake.serve("view-31", {"number": 31, "state": "MERGED", "headRefName": "feat/other",
                               "headRefOid": "0" * 40, "baseRefName": "develop", "isCrossRepository": False})
        [step] = gh.after_merge(repo, "feat/x", pr="31")
        assert step.result == FAILED and "'feat/other', not 'feat/x'" in step.detail


class TestAfterMergeFromALinkedWorktree:
    def test_it_detaches_at_the_base_when_another_worktree_holds_it(self, repo, tmp_path, fake):
        git(repo, "checkout", "-q", "develop")
        wt = tmp_path / "wt"
        git(repo, "worktree", "add", "-q", "-b", "feat/wt", str(wt), "develop")
        sha = commit(wt, "wt.txt")
        git(wt, "push", "-q", "-u", "origin", "feat/wt")
        merge_on_remote(repo, tmp_path, "feat/wt")
        serve_merged(fake, "feat/wt", sha)
        steps = gh.after_merge(wt, "feat/wt")
        assert [s.result for s in steps] == [REMOVED, DONE, REMOVED], steps
        assert "detach" in steps[1].name
        assert git(wt, "rev-parse", "HEAD").strip() == tip(repo, "origin/develop")
        assert not has_branch(repo, "feat/wt")


class TestTheGuards:
    def test_stacked_requests_are_retargeted_before_the_base_is_deleted(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/base")
        merge_on_remote(repo, tmp_path, "feat/base")
        serve_merged(fake, "feat/base", sha)
        fake.serve("base-feat/base", [{"number": 44}])
        gh.after_merge(repo, "feat/base")
        calls = fake.calls()
        edit = calls.index(["pr", "edit", "44", "--base", "develop"])
        assert not remote_has(repo, "feat/base")
        later_lookups = [c for c in calls[edit + 1:] if c[:2] == ["pr", "list"]]
        assert later_lookups, "the remote delete's own open-request check came after the retarget"

    def test_an_unreadable_stacked_list_keeps_both_branches(self, repo, tmp_path, fake):
        """A list that could not be read is never read as empty: deleting the base
        of an open request closes it."""
        sha = feature_pushed(repo, "feat/base")
        merge_on_remote(repo, tmp_path, "feat/base")
        serve_merged(fake, "feat/base", sha)
        fake.base_listing_fails("feat/base")
        [step] = gh.after_merge(repo, "feat/base")
        assert step.result == KEPT and "could not list" in step.detail
        assert remote_has(repo, "feat/base") and has_branch(repo, "feat/base")

    def test_a_full_page_of_stacked_requests_keeps_both_branches(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/base")
        merge_on_remote(repo, tmp_path, "feat/base")
        serve_merged(fake, "feat/base", sha)
        fake.serve("base-feat/base", [{"number": n} for n in range(gh.OPEN_PR_LIMIT)])
        [step] = gh.after_merge(repo, "feat/base")
        assert step.result == KEPT and remote_has(repo, "feat/base")
        assert not [c for c in fake.calls() if c[:2] == ["pr", "edit"]], "nothing retargeted from a partial list"

    def test_a_failed_retarget_keeps_the_remote_branch(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/base")
        merge_on_remote(repo, tmp_path, "feat/base")
        serve_merged(fake, "feat/base", sha)
        fake.serve("base-feat/base", [{"number": 44}])
        fake.edit_fails()
        steps = gh.after_merge(repo, "feat/base")
        assert steps[0].result == FAILED and steps[-1].result == KEPT
        assert remote_has(repo, "feat/base") and has_branch(repo, "feat/base")

    def test_local_commits_the_merge_did_not_take_keep_the_branch(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        commit(repo, "late-unpushed.txt")
        merge_on_remote(repo, tmp_path, "feat/x")
        serve_merged(fake, "feat/x", sha)
        steps = gh.after_merge(repo, "feat/x")
        assert steps[-1].result == KEPT and "did not take" in steps[-1].detail
        assert has_branch(repo, "feat/x")

    def test_a_remote_branch_pushed_to_after_the_merge_is_kept(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        other = tmp_path / "merger-feat-x"
        git(other, "checkout", "-q", "-B", "feat/x", "origin/feat/x")
        commit(other, "after-merge.txt")
        git(other, "push", "-q", "origin", "feat/x")
        serve_merged(fake, "feat/x", sha)
        steps = gh.after_merge(repo, "feat/x")
        assert steps[0].result == KEPT and remote_has(repo, "feat/x")

    def test_an_already_deleted_remote_is_fine(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        git(repo, "push", "-q", "origin", "--delete", "feat/x")
        serve_merged(fake, "feat/x", sha)
        steps = gh.after_merge(repo, "feat/x")
        assert steps[0].result == SKIPPED and steps[-1].result == REMOVED

    def test_a_fork_head_is_never_pushed_to(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        fake.serve("view-9", {"number": 9, "state": "MERGED", "headRefName": "feat/x", "headRefOid": sha,
                              "baseRefName": "develop", "isCrossRepository": True})
        steps = gh.after_merge(repo, "feat/x", pr="9")
        assert steps[0].result == SKIPPED and "fork" in steps[0].detail
        assert remote_has(repo, "feat/x")

    def test_a_long_lived_head_is_kept_and_nothing_moves(self, repo, fake):
        git(repo, "branch", "release/1.0", "main")
        steps = gh.after_merge(repo, "release/1.0")
        assert [s.result for s in steps] == [KEPT] and has_branch(repo, "release/1.0")
        assert fake.calls() == []

    def test_cleanup_off_keeps_both_branches(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        serve_merged(fake, "feat/x", sha)
        prefs = repo / ".prawduct" / "artifacts"
        prefs.mkdir(parents=True)
        (prefs / "project-preferences.md").write_text("- **Branch cleanup**: off\n")
        gh.after_merge(repo, "feat/x")
        assert has_branch(repo, "feat/x") and remote_has(repo, "feat/x")
        assert git(repo, "symbolic-ref", "--short", "HEAD").strip() == "develop", "it still moves off the branch"

    def test_cleanup_off_does_not_survive_a_squash_strategy(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        serve_merged(fake, "feat/x", sha)
        prefs = repo / ".prawduct" / "artifacts"
        prefs.mkdir(parents=True)
        (prefs / "project-preferences.md").write_text(
            "- **Branch cleanup**: off\n- **PR merge strategy**: squash\n")
        gh.after_merge(repo, "feat/x")
        assert not has_branch(repo, "feat/x"), "single-use branches are deleted regardless"


class TestReap:
    def _delegate(self, repo, tmp_path, *, integrate=True):
        git(repo, "checkout", "-q", "-b", "feat/coordinator", "develop")
        wt = tmp_path / "agent-1"
        git(repo, "worktree", "add", "-q", "-b", "worktree-agent-1", str(wt), "develop")
        commit(wt, "delegate.txt")
        if integrate:
            git(repo, "merge", "-q", "--no-ff", "-m", "take delegate", "worktree-agent-1")
        return wt

    def test_an_integrated_delegate_goes_with_its_branch(self, repo, tmp_path):
        wt = self._delegate(repo, tmp_path)
        steps = gh.reap(repo, str(wt))
        assert [s.result for s in steps] == [REMOVED, REMOVED], steps
        assert not wt.exists() and not has_branch(repo, "worktree-agent-1")

    def test_an_unintegrated_delegate_is_kept(self, repo, tmp_path):
        wt = self._delegate(repo, tmp_path, integrate=False)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "not integrated" in step.detail
        assert wt.exists() and has_branch(repo, "worktree-agent-1")

    def test_a_dirty_delegate_is_kept(self, repo, tmp_path):
        wt = self._delegate(repo, tmp_path)
        (wt / "leftover.txt").write_text("x")
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and wt.exists()

    def test_a_locked_delegate_is_kept(self, repo, tmp_path):
        wt = self._delegate(repo, tmp_path)
        git(repo, "worktree", "lock", "--reason", "agent running", str(wt))
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "locked" in step.detail and wt.exists()

    def test_unreadable_worktrees_fail_rather_than_not_found(self, repo, tmp_path, monkeypatch):
        from lib import gitstate
        wt = self._delegate(repo, tmp_path)
        monkeypatch.setattr(gitstate, "worktree_records", lambda _d: None)
        [step] = gh.reap(repo, str(wt))
        assert step.result == FAILED and "could not list" in step.detail and wt.exists()

    # --- a delegate that added a submodule -----------------------------------
    # Git refuses to remove such a worktree unforced, and a forced removal deletes
    # the submodule's repository, which lives under the worktree's own git dir.

    def _with_submodule(self, repo, tmp_path):
        lib = tmp_path / "lib"
        git(tmp_path, "init", "-q", str(lib))
        commit(lib, "lib.txt")
        wt = self._delegate(repo, tmp_path, integrate=False)
        git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/lib")
        git(wt, "commit", "-q", "-m", "add submodule")
        return wt

    def _integrate(self, repo):
        git(repo, "merge", "-q", "--no-ff", "-m", "take delegate", "worktree-agent-1")

    def test_an_integrated_delegate_with_a_published_submodule_goes(self, repo, tmp_path):
        wt = self._with_submodule(repo, tmp_path)
        self._integrate(repo)
        steps = gh.reap(repo, str(wt))
        assert [s.result for s in steps] == [REMOVED, REMOVED], steps
        assert not wt.exists() and not has_branch(repo, "worktree-agent-1")

    def test_a_submodule_commit_no_remote_has_keeps_the_worktree(self, repo, tmp_path):
        wt = self._with_submodule(repo, tmp_path)
        local_only = commit(wt / "vendor" / "lib", "local-only.txt")
        git(wt, "add", "vendor/lib")
        git(wt, "commit", "-q", "-m", "bump submodule")
        self._integrate(repo)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "vendor/lib holds commits none of its remote-tracking" in step.detail, step
        assert wt.exists() and has_branch(repo, "worktree-agent-1")
        assert git(wt / "vendor" / "lib", "cat-file", "-t", local_only).strip() == "commit"
        # Control: once the commit is published, the same worktree goes.
        git(wt / "vendor" / "lib", "push", "-q", "origin", "HEAD:refs/heads/published")
        git(wt / "vendor" / "lib", "fetch", "-q", "origin")
        assert [s.result for s in gh.reap(repo, str(wt))] == [REMOVED, REMOVED]

    @pytest.mark.parametrize("keep_it", [
        # Each leaves the submodule's HEAD, branches and checkout untouched, so
        # only a proof over every ref sees what a forced removal would delete.
        lambda sub: (
            (sub / "lib.txt").write_text("stashed edit"),
            git(sub, "stash", "-q"),
        ),
        lambda sub: (
            git(sub, "commit", "-q", "--allow-empty", "-m", "tagged only"),
            git(sub, "tag", "only-here"),
            git(sub, "reset", "-q", "--hard", "HEAD~1"),
        ),
    ], ids=["stash", "tag"])
    def test_a_submodule_ref_no_remote_has_keeps_the_worktree(self, repo, tmp_path, keep_it):
        wt = self._with_submodule(repo, tmp_path)
        self._integrate(repo)
        keep_it(wt / "vendor" / "lib")
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "holds commits none of its remote-tracking" in step.detail, step
        # A fetched release tag reads the same offline, so the refusal also names
        # the hand removal for work the owner knows is published.
        assert f"git worktree remove --force {wt.resolve()}" in step.detail
        assert wt.exists()

    def test_an_embedded_submodule_repo_is_checked_too(self, repo, tmp_path):
        """`git submodule add` over an existing clone keeps its `.git` in the
        checkout, outside `modules/`; a forced removal deletes it all the same."""
        lib = tmp_path / "lib"
        git(tmp_path, "init", "-q", str(lib))
        commit(lib, "lib.txt")
        wt = self._delegate(repo, tmp_path, integrate=False)
        git(wt, "clone", "-q", str(lib), "vendor/embedded")
        local_only = commit(wt / "vendor" / "embedded", "local-only.txt")
        git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/embedded")
        git(wt, "commit", "-q", "-m", "add embedded submodule")
        assert (wt / "vendor" / "embedded" / ".git").is_dir(), "fixture: the repo stays embedded"
        self._integrate(repo)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "vendor/embedded" in step.detail, step
        assert git(wt / "vendor" / "embedded", "cat-file", "-t", local_only).strip() == "commit"

    def test_a_name_shared_by_two_submodules_hides_neither(self, repo, tmp_path):
        """A submodule NAMED `a` lives at path `b`, absorbed under `modules/a`; an
        embedded one sits at PATH `a`. Keyed by name, one would shadow the other
        and the absorbed one's local commit would go unchecked."""
        lib = tmp_path / "lib"
        git(tmp_path, "init", "-q", str(lib))
        commit(lib, "lib.txt")
        wt = self._delegate(repo, tmp_path, integrate=False)
        allow = ("-c", "protocol.file.allow=always")
        git(wt, *allow, "submodule", "add", "-q", "--name", "a", str(lib), "b")
        git(wt, "clone", "-q", str(lib), "a")
        git(wt, *allow, "submodule", "add", "-q", "--name", "other", str(lib), "a")
        commit(wt / "b", "local-only.txt")
        git(wt, "add", "b")
        git(wt, "commit", "-q", "-m", "two submodules")
        assert (wt / "a" / ".git").is_dir(), "fixture: `a` stays embedded"
        self._integrate(repo)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "holds commits none of its remote-tracking" in step.detail, step
        assert wt.exists()

    def test_the_hand_removal_command_quotes_its_path(self, repo, tmp_path):
        lib = tmp_path / "lib"
        git(tmp_path, "init", "-q", str(lib))
        commit(lib, "lib.txt")
        git(repo, "checkout", "-q", "-b", "feat/coordinator", "develop")
        wt = tmp_path / "agent one"
        git(repo, "worktree", "add", "-q", "-b", "worktree-agent-1", str(wt), "develop")
        git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(lib), "vendor/lib")
        git(wt, "commit", "-q", "-m", "add submodule")
        git(wt / "vendor" / "lib", "tag", "local")
        git(wt / "vendor" / "lib", "commit", "-q", "--allow-empty", "-m", "tagged")
        git(wt / "vendor" / "lib", "tag", "-f", "local")
        git(wt / "vendor" / "lib", "reset", "-q", "--hard", "HEAD~1")
        self._integrate(repo)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT
        assert f"git worktree remove --force '{wt.resolve()}'" in step.detail, step.detail

    def test_a_deinitialised_submodule_with_local_commits_keeps_the_worktree(self, repo, tmp_path):
        wt = self._with_submodule(repo, tmp_path)
        commit(wt / "vendor" / "lib", "local-only.txt")
        git(wt, "add", "vendor/lib")
        git(wt, "commit", "-q", "-m", "bump submodule")
        git(wt, "submodule", "deinit", "-q", "-f", "vendor/lib")
        self._integrate(repo)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "vendor/lib" in step.detail, step

    def test_a_worktree_without_submodules_is_never_forced(self, repo, tmp_path, monkeypatch):
        """Git's own refusal of a dirty worktree is the second guard against an
        edit landing after the checks; only a submodule earns giving it up."""
        wt = self._delegate(repo, tmp_path)
        calls = []
        real = gh._git_write
        monkeypatch.setattr(gh, "_git_write", lambda cwd, *a, **k: (calls.append((a, k)), real(cwd, *a, **k))[1])
        assert [s.result for s in gh.reap(repo, str(wt))] == [REMOVED, REMOVED]
        [(removal, kwargs)] = [c for c in calls if c[0][:2] == ("worktree", "remove")]
        assert removal == ("worktree", "remove", str(wt.resolve())), removal
        # And it is never killed partway: a timeout mid-delete half-deletes the tree.
        assert kwargs == {"bounded": False}, kwargs

    @pytest.mark.parametrize("ignore, caught_by", [
        (None, "it has uncommitted"),  # the worktree's own status already sees it
        # A setting that hides submodule changes from a plain `git status`; only
        # the submodule proof, which overrides it, still sees them.
        ("all", "a submodule has uncommitted"),
    ], ids=["default", "submodule-ignore-all"])
    def test_a_dirty_submodule_keeps_the_worktree(self, repo, tmp_path, ignore, caught_by):
        wt = self._with_submodule(repo, tmp_path)
        if ignore:
            git(wt, "config", "submodule.vendor/lib.ignore", ignore)
        self._integrate(repo)
        (wt / "vendor" / "lib" / "scratch.txt").write_text("unsaved")
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and step.detail.startswith(caught_by), step
        assert (wt / "vendor" / "lib" / "scratch.txt").exists()

    # --- an earlier removal that stopped partway --------------------------------
    # The removal marks itself in the worktree's administrative directory before it
    # deletes anything. Only a tree that marker vouches for is finished; missing
    # files without it are somebody's uncommitted deletions.

    @staticmethod
    def _killed_partway(monkeypatch, *doomed):
        """Make the next removal delete ``doomed`` and then fail, the way a kill or
        an I/O error mid-delete leaves it; return the real writer to restore."""
        real = gh._git_write

        def killed(cwd, *a, **k):
            if a[:2] == ("worktree", "remove"):
                for path in doomed:
                    path.unlink()
                return False, "killed"
            return real(cwd, *a, **k)

        monkeypatch.setattr(gh, "_git_write", killed)
        return real

    def test_missing_files_without_a_marker_are_somebodys_deletions_and_kept(self, repo, tmp_path):
        """A delegate that deleted files and never committed looks exactly like an
        interrupted removal; with no marker it is kept, and told both readings."""
        wt = self._delegate(repo, tmp_path)
        (wt / "delegate.txt").unlink()
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and wt.exists() and has_branch(repo, "worktree-agent-1")
        assert "no removal by git-tidy stopped partway here" in step.detail
        assert "checkout -- ." in step.detail and "git worktree remove --force" in step.detail

    @pytest.mark.parametrize("more", [
        lambda wt: (wt / "new.txt").write_text("u"),
        lambda wt: (wt / "a.txt").write_text("edited"),
        lambda wt: (git(wt, "config", "status.showUntrackedFiles", "no"), (wt / "new.txt").write_text("u")),
    ], ids=["untracked", "modified", "untracked-hidden-by-config"])
    def test_deletions_beside_other_work_keep_the_worktree(self, repo, tmp_path, more):
        """Even when the configuration hides an untracked file from a plain status."""
        wt = self._delegate(repo, tmp_path)
        (wt / "delegate.txt").unlink()
        more(wt)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "uncommitted or untracked" in step.detail
        assert wt.exists()

    def test_a_removal_that_fails_partway_says_so_and_a_reap_finishes_it(self, repo, tmp_path, monkeypatch):
        wt = self._delegate(repo, tmp_path)
        real = self._killed_partway(monkeypatch, wt / "delegate.txt", wt / "a.txt")
        [step] = gh.reap(repo, str(wt))
        assert step.result == FAILED and step.detail.startswith("killed; it is partly deleted, still registered")
        assert step.detail.endswith(f"`prawduct-hook git-tidy --reap {wt.resolve()}` finishes it")
        monkeypatch.setattr(gh, "_git_write", real)
        steps = gh.reap(repo, str(wt))
        assert [(s.result, s.detail) for s in steps] == [
            (REMOVED, "finished an earlier removal that had stopped partway"), (REMOVED, "")]
        assert not wt.exists() and not has_branch(repo, "worktree-agent-1")

    def test_a_removal_that_took_the_git_file_is_finished(self, repo, tmp_path, monkeypatch):
        """git deletes in directory order and `.git` can go early; then no git
        command knows the tree. The finish puts the pointer back first."""
        wt = self._delegate(repo, tmp_path)
        real = self._killed_partway(monkeypatch, wt / ".git", wt / "a.txt")
        [step] = gh.reap(repo, str(wt))
        assert step.result == FAILED and "it is partly deleted" in step.detail and "--reap" in step.detail
        monkeypatch.setattr(gh, "_git_write", real)
        assert [s.result for s in gh.reap(repo, str(wt))] == [REMOVED, REMOVED]
        assert not wt.exists()

    def test_a_submodule_worktree_that_stopped_partway_is_finished(self, repo, tmp_path, monkeypatch):
        """Its own deletions, .gitmodules among them, must not read as a dirty
        submodule or an unlistable one; its submodule's repository is still
        checked for commits no remote has."""
        wt = self._with_submodule(repo, tmp_path)
        self._integrate(repo)
        real = self._killed_partway(monkeypatch, wt / ".gitmodules", wt / "delegate.txt")
        assert gh.reap(repo, str(wt))[0].result == FAILED
        monkeypatch.setattr(gh, "_git_write", real)
        assert [s.result for s in gh.reap(repo, str(wt))] == [REMOVED, REMOVED]
        assert not wt.exists()

    def test_a_submodule_commit_made_since_keeps_a_partway_tree(self, repo, tmp_path, monkeypatch):
        wt = self._with_submodule(repo, tmp_path)
        self._integrate(repo)
        real = self._killed_partway(monkeypatch, wt / "delegate.txt")
        gh.reap(repo, str(wt))
        monkeypatch.setattr(gh, "_git_write", real)
        sub = wt / "vendor" / "lib"
        git(sub, "checkout", "-q", "-b", "side")
        commit(sub, "unpublished.txt")
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "holds commits none of its remote-tracking" in step.detail and wt.exists()

    def test_a_file_added_since_keeps_a_partway_tree(self, repo, tmp_path, monkeypatch):
        wt = self._delegate(repo, tmp_path)
        real = self._killed_partway(monkeypatch, wt / "delegate.txt")
        gh.reap(repo, str(wt))
        monkeypatch.setattr(gh, "_git_write", real)
        (wt / "new.txt").write_text("u")
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "added or edited in it since" in step.detail and wt.exists()

    def test_a_removal_that_fails_before_deleting_says_only_why_and_leaves_no_marker(
        self, repo, tmp_path, monkeypatch
    ):
        wt = self._delegate(repo, tmp_path)
        real = gh._git_write
        monkeypatch.setattr(gh, "_git_write",
                            lambda cwd, *a, **k: (False, "refused") if a[:2] == ("worktree", "remove")
                            else real(cwd, *a, **k))
        [step] = gh.reap(repo, str(wt))
        assert (step.result, step.detail) == (FAILED, "refused") and wt.exists()
        # No marker: a later deletion in this tree is somebody's, not the removal's.
        (wt / "delegate.txt").unlink()
        monkeypatch.setattr(gh, "_git_write", real)
        [step] = gh.reap(repo, str(wt))
        assert step.result == KEPT and "no removal by git-tidy stopped partway" in step.detail

    def test_the_main_worktree_cannot_be_reaped(self, repo, tmp_path):
        wt = self._delegate(repo, tmp_path)
        [step] = gh.reap(wt, str(repo))
        assert step.result == SKIPPED and repo.exists()


class TestCommand:
    def _run(self, cwd, *args, home):
        return run_hook("git-tidy", *args, cwd=cwd, env={"HOME": str(home)})

    def test_after_merge_through_the_command(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/x")
        merge_on_remote(repo, tmp_path, "feat/x")
        serve_merged(fake, "feat/x", sha)
        result = self._run(repo, "--after-merge", "feat/x", "--json", home=tmp_path / "h")
        assert result.returncode == 0, result.stdout + result.stderr
        assert [s["result"] for s in json.loads(result.stdout)["steps"]] == ["removed", "done", "removed"]

    def test_a_failed_step_exits_1(self, repo, tmp_path, fake):
        sha = feature_pushed(repo, "feat/base")
        merge_on_remote(repo, tmp_path, "feat/base")
        serve_merged(fake, "feat/base", sha)
        fake.serve("base-feat/base", [{"number": 44}])
        fake.edit_fails()
        assert self._run(repo, "--after-merge", "feat/base", home=tmp_path / "h").returncode == 1

    @pytest.mark.parametrize("args", [
        ["--pr", "3"], ["--reap"], ["--after-merge", "x", "--reap", "y"], ["--apply", "f", "--reap", "y"],
        ["--after-merge", "x", "--offline"],
    ])
    def test_bad_combinations_are_usage(self, repo, tmp_path, args):
        assert self._run(repo, *args, home=tmp_path / "h").returncode == 2


class TestTheSurfacesDescribeThisMechanism:
    """The PR skill and the delegation guide are what an agent follows; pin that
    each names the command and that no surface still describes the old steps."""

    PLUGIN = REPO_ROOT / "plugin"

    def _step(self, text: str, marker: str) -> str:
        start = text.index(marker)
        end = text.find("\n", start)
        return text[start:end]

    def test_the_merge_flow_step_is_the_one_command(self):
        skill = (self.PLUGIN / "skills" / "pr" / "SKILL.md").read_text()
        step = self._step(skill, "7. **Clean up the branch")
        assert "prawduct-hook git-tidy --after-merge <headRefName> --pr <n>" in step
        assert "--delete-branch" in step, "it warns off the gh shortcut"

    def test_reaping_names_the_reap_command(self):
        guide = (self.PLUGIN / "methodology" / "delegation.md").read_text()
        para = self._step(guide, "**Reaping ends with the worktree")
        assert "prawduct-hook git-tidy --reap <worktree>" in para

    def test_no_shipped_surface_still_describes_the_old_cleanup(self):
        stale = ("switch to base branch, pull, delete local branch",
                 "only `git branch -d` notices", "`git branch -d` refusing the delete AFTER")
        hits = []
        for path in [*self.PLUGIN.rglob("*.md"), REPO_ROOT / ".claude" / "rules" / "learnings" / "pr.md"]:
            if path.name == "CHANGELOG.md":
                continue
            text = path.read_text()
            hits += [f"{path.relative_to(REPO_ROOT)}: {s}" for s in stale if s in text]
        assert hits == []
        assert any("git-tidy" in p.read_text() for p in self.PLUGIN.rglob("*.md")), "control: the sweep reads real files"


class TestTheEgressInventory:
    """Every `gh` subcommand and network git verb git_hygiene runs is named in
    project-state's egress_boundary, so the inventory cannot drift from the code."""

    def test_each_network_call_is_declared(self):
        import re
        source = (REPO_ROOT / "plugin" / "lib" / "git_hygiene.py").read_text()
        calls = set(re.findall(r'"gh", "pr", "(\w+)"|_gh_json\(project_dir, "pr", "(\w+)"', source))
        verbs = {a or b for a, b in calls}
        git_verbs = {v for v in ("fetch", "ls-remote", "push") if f'"{v}"' in source}
        assert {"list", "view", "edit"} <= verbs, f"the collector reached the calls: {verbs}"
        state = (REPO_ROOT / ".prawduct" / "project-state.yaml").read_text()
        clause = state[state.index("lib/git_hygiene.py"):]
        clause = clause[:clause.index('"')]
        missing = [f"gh pr {v}" for v in sorted(verbs) if f"gh pr {v}" not in clause]
        missing += [f"git {v}" for v in sorted(git_verbs) if v not in clause]
        assert missing == [], f"egress_boundary's git_hygiene clause omits: {missing}"


class TestEveryFailureBranchKeepsTheWork:
    """One test per way a read can fail in the targeted modes and the dry run:
    each reports it and deletes nothing."""

    def _merged(self, repo, tmp_path, fake, branch="feat/x"):
        sha = feature_pushed(repo, branch)
        merge_on_remote(repo, tmp_path, branch)
        serve_merged(fake, branch, sha)
        return sha

    def test_gh_failing_on_the_merged_lookup(self, repo, fake):
        feature_pushed(repo, "feat/x")
        fake.fails("merged-head-feat/x")
        [step] = gh.after_merge(repo, "feat/x")
        assert step.result == FAILED and "could not ask" in step.detail
        assert has_branch(repo, "feat/x") and remote_has(repo, "feat/x")

    def test_gh_failing_on_a_named_pull_request(self, repo, fake):
        feature_pushed(repo, "feat/x")
        fake.fails("view-31")
        [step] = gh.after_merge(repo, "feat/x", pr="31")
        assert step.result == FAILED and "could not read pull request #31" in step.detail
        assert has_branch(repo, "feat/x")

    def test_an_unreadable_open_list_keeps_the_remote_branch(self, repo, tmp_path, fake):
        self._merged(repo, tmp_path, fake)
        fake.fails("open-head-")
        steps = gh.after_merge(repo, "feat/x")
        assert steps[0].result == KEPT and "could not list open pull requests" in steps[0].detail
        assert remote_has(repo, "feat/x")

    def test_an_open_request_still_using_the_branch_keeps_the_remote(self, repo, tmp_path, fake):
        self._merged(repo, tmp_path, fake)
        fake.serve("open-head-", [{"number": 5, "headRefName": "feat/x", "baseRefName": "develop",
                                   "isCrossRepository": False}])
        steps = gh.after_merge(repo, "feat/x")
        assert steps[0].result == KEPT and "#5" in steps[0].detail and remote_has(repo, "feat/x")

    def test_a_failed_switch_keeps_the_branch(self, repo, tmp_path, fake, monkeypatch):
        self._merged(repo, tmp_path, fake)
        real = gh._git_write
        monkeypatch.setattr(gh, "_git_write", lambda cwd, *a: (False, "switch refused")
                            if a[:1] == ("switch",) else real(cwd, *a))
        steps = gh.after_merge(repo, "feat/x")
        assert [(s.result, s.detail) for s in steps[-2:]] == [
            (FAILED, "switch refused"), (KEPT, "it is still checked out here")]
        assert has_branch(repo, "feat/x")

    def test_a_base_that_cannot_fast_forward_keeps_the_branch(self, repo, tmp_path, fake):
        self._merged(repo, tmp_path, fake)
        git(repo, "checkout", "-q", "develop")
        commit(repo, "local-only-on-develop.txt")  # local develop diverges from origin's
        git(repo, "checkout", "-q", "feat/x")
        steps = gh.after_merge(repo, "feat/x")
        assert steps[-2].result == FAILED
        assert steps[-1].result == KEPT and "could not be fast-forwarded" in steps[-1].detail
        assert has_branch(repo, "feat/x")

    def test_unreadable_worktrees_fail_the_local_delete(self, repo, tmp_path, fake, monkeypatch):
        from lib import gitstate
        self._merged(repo, tmp_path, fake)
        git(repo, "checkout", "-q", "develop")
        monkeypatch.setattr(gitstate, "worktree_records", lambda _d: None)
        step = gh.after_merge(repo, "feat/x")[-1]
        assert step.result == FAILED and "could not list worktrees" in step.detail
        assert has_branch(repo, "feat/x")

    def test_reap_with_unreadable_status_fails(self, repo, tmp_path, monkeypatch):
        wt = TestReap()._delegate(repo, tmp_path)
        real = gh.evidence.run_git
        monkeypatch.setattr(gh.evidence, "run_git",
                            lambda cwd, *a, **k: (128, "", "") if a[:1] == ("status",) else real(cwd, *a, **k))
        [step] = gh.reap(repo, str(wt))
        assert step.result == FAILED and "could not read its status" in step.detail and wt.exists()

    def test_reap_with_unreadable_branches_fails(self, repo, tmp_path, monkeypatch):
        wt = TestReap()._delegate(repo, tmp_path, integrate=False)
        monkeypatch.setattr(gh, "_refs", lambda *a, **k: None)
        [step] = gh.reap(repo, str(wt))
        assert step.result == FAILED and "could not list branches" in step.detail and wt.exists()

    def test_an_unreadable_tracking_list_is_a_problem_not_tidy(self, repo, fake, monkeypatch):
        monkeypatch.setattr(gh, "_upstream_gone_and_age", lambda _d: None)
        p = gh.plan(repo, roots=[], offline=False)
        assert any("upstream tracking" in pr for pr in p.problems) and not p.fully_checked
        assert "Nothing to tidy." not in gh.render(p)


@pytest.mark.uncacheable("its subject is the fake gh script, run as the child it is")
class TestFakeGhParity:
    """`FAKE_GH` is the real-child fake and `_fake_gh_stub` its in-process twin: two copies of
    one fake, held equal over every branch of the script."""

    ARGVS = [
        ["pr", "view", "31"], ["pr", "view", "32"], ["pr", "edit", "7", "--base", "main"],
        ["pr", "list", "--base", "feat/x"],
        ["pr", "list", "--state", "merged", "--head", "feat/x"], ["pr", "list", "--state", "open"],
    ]

    def test_the_script_and_its_twin_answer_alike(self, tmp_path, monkeypatch):
        d = tmp_path / "fakegh"
        d.mkdir()
        exe = d / "gh"
        exe.write_text(FAKE_GH.replace("#!PYTHON", f"#!{sys.executable}"))
        exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
        monkeypatch.setenv("FAKE_GH_DIR", str(d))
        (d / "view-31.json").write_text('{"number": 31}')
        (d / "base-feat--x.json").write_text('[{"number": 4}]')
        (d / "fail-view-32").write_text("")
        twin = _fake_gh_stub(d)
        for argv in self.ARGVS:
            proc = subprocess.run([str(exe), *argv], capture_output=True, text=True)
            assert (proc.returncode, proc.stdout, proc.stderr) == twin(["gh", *argv], None), argv
