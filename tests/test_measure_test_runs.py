"""Guards for `tools/measure-test-runs.py`, the derivation behind the test-proportionality
requirements. Each count it prints must be one a wrong filter would change: a narrowed run,
a refusal of another kind and a fact before `--since` are all present and must not count."""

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


def _run(ts: str, branch: str, seconds: float, **body) -> dict:
    return {
        "kind": "test-run", "ts": ts, "actor": {"branch": branch},
        "body": {"duration_seconds": seconds, **body},
    }


def _refusal(ts: str, kind: str) -> dict:
    return {"kind": "guard-refusal", "ts": ts, "body": {"kind": kind, "mode": "verify-resolutions"}}


FACTS = [
    _run("2026-10-31T23:59:59Z", "old", 6000),  # before --since
    _run("2026-11-02T00:00:00Z", "a", 60),
    _run("2026-11-02T01:00:00Z", "a", 120),
    _run("2026-11-02T02:00:00Z", "a", 180),
    _run("2026-11-03T00:00:00Z", "b", 240),
    _run("2026-11-03T01:00:00Z", "b", 9999, narrowed=True),  # a narrow run is not a suite run
    _refusal("2026-11-03T02:00:00Z", tool.STALE_REFUSAL),
    _refusal("2026-11-03T03:00:00Z", tool.STALE_REFUSAL),
    _refusal("2026-11-03T04:00:00Z", "critic-dispatch-review-in-flight"),
    _refusal("2026-10-30T00:00:00Z", tool.STALE_REFUSAL),  # before --since
]


def _store(tmp_path: Path) -> Path:
    path = tmp_path / "evidence.jsonl"
    path.write_text("\n".join(json.dumps(f) for f in FACTS) + "\nnot json\n", encoding="utf-8")
    return path


def test_counts_only_suite_runs_and_stale_refusals_since_the_date(tmp_path):
    summary = tool.summarize(tool.read_facts(_store(tmp_path), "2026-11-01"))
    assert summary == {
        "runs": 4,
        "branches": 2,
        "runs_per_branch_median": 2.0,
        "runs_per_branch_max": 3,
        "duration_median_min": 2.5,
        "duration_mean_min": 2.5,
        "duration_sum_h": 0.2,
        "stale_evidence_refusals": 2,
    }


def test_without_since_every_fact_counts(tmp_path):
    summary = tool.summarize(tool.read_facts(_store(tmp_path), ""))
    assert summary["runs"] == 5
    assert summary["stale_evidence_refusals"] == 3
