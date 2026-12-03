#!/usr/bin/env python3
"""Measure how often a governed repo runs its whole recorded suite, and why it had to.

The derivation behind `.prawduct/artifacts/test-proportionality-requirements.md`, kept
runnable so its numbers can be checked. Cite this command, never the digits.

    tools/measure-test-runs.py ../discodon --since 2026-11-01
    tools/measure-test-runs.py . ../testrouter ../discodon --since 2026-11-01

It reads only the repo's evidence store (`<git-common-dir>/prawduct/evidence.jsonl`) and
reports, per repo:

* recorded suite runs (`test-run` facts that are not narrowed), the branches they ran on,
  and runs per branch (median and maximum). A run from a disposable worktree, or one with
  no branch, is left out, as the gates leave it out: it vouches for no branch;
* the median and mean recorded duration, over the runs that recorded one, and their sum;
* how many times `verify-resolutions` was refused because the saved evidence was stale
  (`guard-refusal` facts whose `guard` is `critic-dispatch-stale-evidence`). Each refusal is
  a whole-suite run the gate asked for.

A note before you cite a duration: `duration_seconds` is what the run's report said.
For a report ingested from JUnit (`source: from-junit`), that can be the summed test time
of a run spread across machines rather than its wall clock, so the sum is an upper bound
on wall time, not a measurement of it.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin"))

from lib import evidence  # noqa: E402

STALE_REFUSAL = "critic-dispatch-stale-evidence"


def evidence_path(repo: Path) -> Path:
    common = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True, text=True, check=True,
    ).stdout.strip()
    return Path(common) / "prawduct" / "evidence.jsonl"


def read_facts(path: Path, since: str) -> list[dict]:
    facts = []
    with path.open(encoding="utf-8") as fh:
        for line in fh:
            try:
                fact = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(fact, dict) and str(fact.get("ts", "")) >= since:
                facts.append(fact)
    return facts


def _duration(fact: dict) -> "float | None":
    value = (fact.get("body") or {}).get("duration_seconds")
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def summarize(facts: list[dict]) -> dict:
    runs = []
    for f in facts:
        body = f.get("body") or {}
        branch = (f.get("actor") or {}).get("branch")
        if f.get("kind") != "test-run" or body.get("narrowed"):
            continue
        if not isinstance(branch, str) or not branch or evidence.is_ephemeral_fact(f):
            continue
        runs.append(f)
    per_branch: dict[str, int] = defaultdict(int)
    for f in runs:
        per_branch[f["actor"]["branch"]] += 1
    durations = [d for d in (_duration(f) for f in runs) if d is not None]
    refusals = sum(
        1 for f in facts
        if f.get("kind") == "guard-refusal" and (f.get("body") or {}).get("guard") == STALE_REFUSAL
    )
    counts = list(per_branch.values())
    return {
        "runs": len(runs),
        "branches": len(per_branch),
        "runs_per_branch_median": statistics.median(counts) if counts else 0,
        "runs_per_branch_max": max(counts) if counts else 0,
        "duration_median_min": round(statistics.median(durations) / 60, 1) if durations else 0,
        "duration_mean_min": round(statistics.mean(durations) / 60, 1) if durations else 0,
        "duration_sum_h": round(sum(durations) / 3600, 1),
        "stale_evidence_refusals": refusals,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("repos", nargs="+", type=Path)
    parser.add_argument("--since", default="", help="ISO date; facts before it are skipped")
    args = parser.parse_args(argv)
    status = 0
    for repo in args.repos:
        try:
            path = evidence_path(repo)
        except (subprocess.CalledProcessError, OSError) as exc:
            print(f"{repo}: not a git repository ({exc})", file=sys.stderr)
            status = 1
            continue
        if not path.exists():
            print(f"{repo}: no evidence store at {path}")
            continue
        print(json.dumps({"repo": str(repo), **summarize(read_facts(path, args.since))}))
    return status


if __name__ == "__main__":
    sys.exit(main())
