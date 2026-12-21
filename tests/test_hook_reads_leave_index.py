"""A hook's git reads never take the index lock.

``git status`` refreshes the index as a side effect, under ``index.lock``. The
hooks run it with a timeout, and a git killed while it holds that lock leaves
the file behind: every later commit in the checkout then fails. Observed as the
refresh itself, which either happens or does not, rather than as the race.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"
HOOKS = {
    "session-start": ["bin/prawduct-hook", "clear", "--session-start"],
    "stop": ["bin/prawduct-hook", "stop"],
}


def _git(repo: Path, *args: str, **env: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=repo, env={**os.environ, **env}, check=True,
        capture_output=True, text=True, timeout=10,
    ).stdout


@pytest.fixture
def stale_index(tmp_path: Path) -> Path:
    """A governed repo whose index git would want to refresh: one tracked
    file's timestamp moved, its content did not."""
    repo = tmp_path / "repo"
    (repo / ".prawduct" / "artifacts").mkdir(parents=True)
    (repo / ".prawduct" / "project-state.yaml").write_text("project: x\n")
    (repo / "app.py").write_text("x = 1\n")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "one")
    os.utime(repo / "app.py", (1_000_000_000, 1_000_000_000))
    return repo


def test_control_a_plain_status_rewrites_this_index(stale_index):
    before = (stale_index / ".git" / "index").read_bytes()
    _git(stale_index, "status", "--porcelain", GIT_OPTIONAL_LOCKS="1")
    assert (stale_index / ".git" / "index").read_bytes() != before


@pytest.mark.parametrize("hook", sorted(HOOKS))
def test_a_hook_leaves_the_index_as_it_found_it(stale_index, hook):
    before = (stale_index / ".git" / "index").read_bytes()
    script, *args = HOOKS[hook]
    env = {k: v for k, v in os.environ.items() if k != "GIT_OPTIONAL_LOCKS"}
    env |= {"CLAUDE_PROJECT_DIR": str(stale_index), "CLAUDE_PLUGIN_ROOT": str(PLUGIN)}
    proc = subprocess.run(
        [sys.executable, str(PLUGIN / script), *args], cwd=stale_index, env=env,
        input="{}", capture_output=True, text=True, timeout=60,
    )
    assert "Traceback" not in proc.stderr
    assert (stale_index / ".git" / "index").read_bytes() == before
