"""Shared subprocess harness for the kernel-v3 end-to-end scenario files.

Everything drives the REAL plugin surface — the repo-local
``bin/prawduct-hook`` (in-process through ``tests/_hook_inproc.py``, with no
hand-written facts) in a scratch git repo — because the scenarios exist to prove
the production pipeline, not a simulation of it. Extracted verbatim from
``test_kernel_v3_gate_cutover.py`` when chunk 06 added a second scenario
file (``test_kernel_v3_upgrade.py``); the assertions live with the
scenarios, only the plumbing lives here.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

from _hook_inproc import run_hook
from conftest import pre_session_git_env

ROOT = Path(__file__).resolve().parent.parent.parent / "plugin"
HOOK = ROOT / "bin" / "prawduct-hook"


def _git(repo: Path, *args: str, env: "dict[str, str] | None" = None) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(repo),
        capture_output=True,
        text=True,
        timeout=15,
        env=env,
    )
    assert proc.returncode == 0, f"git {args} failed: {proc.stderr}"
    return proc.stdout.strip()


def _hook(repo: Path, *args: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    home = repo.parent / "_home"
    home.mkdir(parents=True, exist_ok=True)
    return run_hook(
        *args,
        cwd=repo,
        input=stdin,
        env={"HOME": str(home), "CLAUDE_PROJECT_DIR": str(repo), "CLAUDE_PLUGIN_ROOT": str(ROOT),
             "GIT_TERMINAL_PROMPT": "0", "PYTHONDONTWRITEBYTECODE": "1"},
    )


def _scratch_repo(tmp_path: Path) -> Path:
    (tmp_path / "_home").mkdir(exist_ok=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q", "-b", "main")
    # Mirrors the product-repo gitignore contract (core.GITIGNORE_ENTRIES)
    # for every session/derived file these scenarios can produce, so
    # working-tree footprint assertions see what a real consumer would.
    (repo / ".gitignore").write_text(
        ".prawduct/.session-*\n"
        ".prawduct/.critic-*\n"
        ".prawduct/.gates-waived\n"
        ".prawduct/.governance-ledger.jsonl\n"
    )
    (repo / "code.py").write_text("x = 1\n")
    _git(repo, "add", "-A")
    # The repo's history predates any session a scenario starts: a session's work span
    # walks the HEAD reflog back to an entry older than its start, and gives up without one.
    _git(repo, "commit", "-q", "-m", "c1", env=pre_session_git_env())
    (repo / ".prawduct").mkdir()
    _git(repo, "checkout", "-q", "-b", "feature", env=pre_session_git_env())
    return repo


def _write_edit(repo: Path, rel: str, content: str) -> None:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)


def _run_review(repo: Path, mode: str, *, findings: "list[dict] | None" = None) -> None:
    """One full review cycle exactly as the skill drives it: critic-begin
    (code-written manifest) → the single-pass reviewer partial → deterministic
    critic-consolidate."""
    begin = _hook(repo, "critic-begin", "--mode", mode, "--chosen-by", "scenario")
    assert begin.returncode == 0, begin.stderr
    manifest = json.loads(
        (repo / ".prawduct" / ".critic-partials" / "manifest.json").read_text()
    )
    assert manifest["roster"] == ["reviewer"], manifest["roster"]
    partial = {
        "role": "reviewer",
        "goals": ["Nothing Is Broken", "Nothing Is Missing", "Nothing Is Unintended"],
        "dispatch_id": manifest["id"],
        "commit_reviewed": manifest["commit_reviewed"],
        "model": None,
        "duration_seconds": 1,
        "findings": findings or [],
        "summary": "scenario review",
    }
    # The manifest names where each role writes; composing the path here would
    # make the harness a second home for a shape only `partial_path` owns.
    (repo / manifest["rendezvous"]["reviewer"]["partial"]).write_text(
        json.dumps(partial)
    )
    consolidate = _hook(repo, "critic-consolidate")
    assert consolidate.returncode == 0, consolidate.stderr


def _commit_all(repo: Path, msg: str) -> None:
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)


def _gate(repo: Path) -> subprocess.CompletedProcess:
    return _hook(repo, "check-cumulative-critic")
