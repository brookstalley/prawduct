"""A hook's git reads never take the index lock.

``git status`` refreshes the index as a side effect, under ``index.lock``. The
hooks run it with a timeout, and a git killed while it holds that lock leaves
the file behind: every later commit in the checkout then fails. Observed as the
refresh itself, which either happens or does not, rather than as the race.
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

import _hook_inproc

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"


def _registered_hooks() -> "dict[str, list[str]]":
    """Every command ``hooks.json`` runs, so a new entry point is covered."""
    groups = json.loads((PLUGIN / "hooks" / "hooks.json").read_text())["hooks"]
    commands = {h["command"] for g in groups.values() for m in g for h in m["hooks"]}
    return {
        " ".join([Path(argv[1]).name, *argv[2:]]): argv[1:]
        for argv in (shlex.split(c.replace("${CLAUDE_PLUGIN_ROOT}/", "")) for c in commands)
    }


HOOKS = _registered_hooks()


def _git(repo: Path, *args: str, **env: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env={**os.environ, **env}, check=True,
        capture_output=True, text=True, timeout=10,
    ).stdout


@pytest.fixture
def stale_index(tmp_path: Path) -> Path:
    """A governed repo, and a plugin checkout to the banner, whose index git would want to refresh: one tracked
    file's timestamp moved, its content did not."""
    repo = tmp_path / "repo"
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    (repo / ".prawduct" / "project-state.yaml").write_text("project: x\n")
    (repo / "app.py").write_text("x = 1\n")
    (repo / ".claude-plugin").mkdir()
    (repo / ".claude-plugin" / "plugin.json").write_text('{"version": "1.2.3"}\n')
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one")
    os.utime(repo / "app.py", (1_000_000_000, 1_000_000_000))
    return repo


def test_control_a_plain_status_rewrites_this_index(stale_index):
    before = (stale_index / ".git" / "index").read_bytes()
    _git(stale_index, "status", "--porcelain", GIT_OPTIONAL_LOCKS="1")
    assert (stale_index / ".git" / "index").read_bytes() != before


def _run_registered(hook: str, repo: Path) -> "subprocess.CompletedProcess":
    """What ``python3 <registered script> <args>`` gives, run in this process: the hook's own
    git children stay real, and they are what writes (or leaves) the index."""
    script, *args = HOOKS[hook]
    env = {"CLAUDE_PROJECT_DIR": str(repo), "CLAUDE_PLUGIN_ROOT": str(repo)}
    if script == "bin/prawduct-hook":
        return _hook_inproc.run_hook(*args, cwd=repo, env=env, input="{}")
    assert not args, f"{script} takes no arguments here"
    return _hook_inproc.run_script(PLUGIN / script, cwd=repo, env=env)


@pytest.mark.parametrize("hook", sorted(HOOKS))
def test_a_hook_leaves_the_index_as_it_found_it(stale_index, hook, monkeypatch):
    before = (stale_index / ".git" / "index").read_bytes()
    monkeypatch.delenv("GIT_OPTIONAL_LOCKS", raising=False)
    proc = _run_registered(hook, stale_index)
    assert "Traceback" not in proc.stderr
    if hook == "banner.py":
        assert "main@" in proc.stdout  # it did ask git about this checkout
    assert (stale_index / ".git" / "index").read_bytes() == before


@pytest.mark.parametrize("caller", [None, "1"])
def test_a_products_own_tests_run_in_the_callers_environment(stale_index, caller, monkeypatch):
    """A suite recorded through the hook must see what it sees run by hand."""
    seen = stale_index / "seen.txt"
    (stale_index / "suite.py").write_text(
        "import os, pathlib\n"
        f"pathlib.Path({str(seen)!r}).write_text(repr(os.environ.get('GIT_OPTIONAL_LOCKS')))\n"
    )
    (stale_index / ".prawduct" / "project-state.yaml").write_text(
        f"project: x\ntest_command: {shlex.quote(sys.executable)} suite.py {{junit_xml}}\n"
    )
    monkeypatch.delenv("GIT_OPTIONAL_LOCKS", raising=False)
    overlay = {"GIT_OPTIONAL_LOCKS": caller} if caller else {}
    proc = _hook_inproc.run_hook("test-evidence", "record", cwd=stale_index, env=overlay)
    assert seen.exists(), proc.stdout + proc.stderr
    assert seen.read_text() == repr(caller)
