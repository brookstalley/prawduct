"""Guards for `tools/measure-test-runs.py`, the derivation behind the test-proportionality
requirements. Each count it prints must be one a wrong filter would change: a narrowed run, a run
from a disposable worktree, a run with no branch, a run with no duration, a refusal by another
guard whose prose names the stale-evidence slug, and facts before `--since` are all present and
must not count. Fixtures take the shapes the writers produce: a refusal's slug is `body.guard`
(`append_guard_refusal`), beside `mode`, `verdict`, `branch` and `reason`."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_TOOL = REPO_ROOT / "tools" / "measure-test-runs.py"
_spec = importlib.util.spec_from_file_location("measure_test_runs", _TOOL)
tool = importlib.util.module_from_spec(_spec)
sys.modules["measure_test_runs"] = tool
_spec.loader.exec_module(tool)


def _run(ts: str, branch, seconds, worktree: str = "/repo", **body) -> dict:
    return {
        "kind": "test-run", "ts": ts, "actor": {"branch": branch, "worktree": worktree},
        "body": {"duration_seconds": seconds, **body},
    }


def _refusal(ts: str, guard: str, verdict: str = "the saved evidence is stale") -> dict:
    return {
        "kind": "guard-refusal", "ts": ts,
        "body": {"mode": "verify-resolutions", "verdict": verdict, "branch": "a",
                 "reason": "stale", "guard": guard},
    }


FACTS = [
    _run("2026-10-31T23:59:59Z", "old", 6000),  # before --since
    _run("2026-11-02T00:00:00Z", "a", 60),
    _run("2026-11-02T01:00:00Z", "a", 120),
    _run("2026-11-02T02:00:00Z", "a", 180),
    _run("2026-11-03T00:00:00Z", "b", 240),
    _run("2026-11-03T00:30:00Z", "b", None),  # counts as a run; has no duration to average
    _run("2026-11-03T01:00:00Z", "b", 9999, narrowed=True),  # a narrow run is not a suite run
    _run("2026-11-03T01:30:00Z", None, 9999),  # no branch: vouches for none
    _run("2026-11-03T01:45:00Z", "worktree-agent-a1b2c3", 9999,
         worktree="/repo/.claude/worktrees/agent-a1b2c3"),  # a disposable worktree
    _refusal("2026-11-03T02:00:00Z", tool.STALE_REFUSAL),
    _refusal("2026-11-03T03:00:00Z", tool.STALE_REFUSAL),
    # Another guard whose prose names the slug: a match on the text would count it.
    _refusal("2026-11-03T04:00:00Z", "critic-dispatch-review-in-flight",
             verdict=f"not {tool.STALE_REFUSAL}: a review is in flight"),
    _refusal("2026-10-30T00:00:00Z", tool.STALE_REFUSAL),  # before --since
]


def _store(tmp_path: Path) -> Path:
    path = tmp_path / "evidence.jsonl"
    path.write_text("\n".join(json.dumps(f) for f in FACTS) + "\nnot json\n", encoding="utf-8")
    return path


def test_counts_only_branch_suite_runs_and_stale_refusals_since_the_date(tmp_path):
    summary = tool.summarize(tool.read_facts(_store(tmp_path), "2026-11-01"))
    assert summary == {
        "runs": 5,
        "branches": 2,
        "runs_per_branch_median": 2.5,
        "runs_per_branch_max": 3,
        "command_runs": 0,
        "wall": {"facts": 0, "median_min": 0, "sum_h": 0},
        "tests": {"facts": 0, "median_min": 0, "sum_h": 0},
        "cache": {"facts": 0, "served": 0, "ran": 0, "served_share": None, "time_facts": 0,
                  "time_served_h": 0},
        "duration_median_min": 2.5,
        "duration_mean_min": 2.5,
        "duration_sum_h": 0.2,
        "stale_evidence_refusals": 2,
    }


def _command_run(ts: str, branch: str, wall=None, tests=None, **body) -> dict:
    fields = {"command_id": "abc", "command": "pytest", **body}
    if wall is not None:
        fields["wall_seconds"] = wall
    if tests is not None:
        fields["tests_seconds"] = tests
    return {"kind": tool.COMMAND_RUN, "id": f"c-{ts}", "ts": ts,
            "actor": {"branch": branch, "worktree": "/repo"}, "body": fields}


def test_a_record_attempt_is_one_run_however_many_facts_it_wrote():
    """A whole record writes its suite's `test-run` and a `test-command-run` per command, all
    naming its attempt: one run. A `--command` record names none and is a run of its own; a
    narrow rerun is none. Wall and summed test time are read apart, from the command facts."""
    facts = [
        {**_run("2026-11-02T00:00:00Z", "a", 300), "id": "t1"},
        _command_run("2026-11-02T00:00:01Z", "a", wall=120, tests=600),
        _command_run("2026-11-02T00:00:02Z", "a", wall=60, tests=60),
        _command_run("2026-11-02T01:00:00Z", "a", wall=60, tests=60),  # `--command`: its own run
        _command_run("2026-11-02T02:00:00Z", "a", tests=6, narrowed=True),  # a rerun: no run
    ]
    for f in facts[:3]:
        f["body"]["attempt"] = "x1"

    summary = tool.summarize(facts)

    assert (summary["runs"], summary["command_runs"]) == (2, 3)
    assert summary["wall"] == {"facts": 3, "median_min": 1.0, "sum_h": 0.1}
    assert summary["tests"] == {"facts": 3, "median_min": 1.0, "sum_h": 0.2}
    assert summary["duration_sum_h"] == 0.1  # the suite fact's own duration, apart


def test_without_since_every_fact_counts(tmp_path):
    summary = tool.summarize(tool.read_facts(_store(tmp_path), ""))
    assert summary["runs"] == 6
    assert summary["stale_evidence_refusals"] == 3


def test_a_path_that_is_not_a_repo_is_reported_and_the_rest_still_run(tmp_path, monkeypatch, capsys):
    import subprocess

    store = _store(tmp_path)

    def fake_evidence_path(repo: Path) -> Path:
        if repo.name == "missing":
            raise subprocess.CalledProcessError(128, ["git"])
        return store

    monkeypatch.setattr(tool, "evidence_path", fake_evidence_path)
    status = tool.main([str(tmp_path / "missing"), str(tmp_path / "good"), "--since", "2026-11-01"])
    out, err = capsys.readouterr()
    assert status == 1
    assert "missing: not a git repository" in err
    measured = json.loads(out.strip())
    assert measured["repo"] == str(tmp_path / "good") and measured["runs"] == 5
