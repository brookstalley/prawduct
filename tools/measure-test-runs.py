#!/usr/bin/env python3
"""Measure how often a governed repo runs its whole recorded suite, and why it had to.

The derivation behind `.prawduct/artifacts/test-proportionality-requirements.md`, kept
runnable so its numbers can be checked. Cite this command, never the digits.

    tools/measure-test-runs.py ../discodon --since 2026-11-01
    tools/measure-test-runs.py . ../testrouter ../discodon --since 2026-11-01

It reads only the repo's evidence store (`<git-common-dir>/prawduct/evidence.jsonl`) and
reports, per repo:

* recorded runs, the branches they ran on, and runs per branch (median and maximum). **A run
  is one record attempt**: the facts sharing one `attempt` id count once, so a whole record,
  which writes a `test-run` fact for the suite and a `test-command-run` fact per declared
  command, is one run, and so are its commands run side by side. A fact naming no attempt (a
  `record --command` run of one command, or a `test-run` written before facts carried one) is
  a run of its own. Narrowed facts are reruns of a few tests and never count. A run from a
  disposable worktree, or one with no branch, is left out, as the gates leave it out: it
  vouches for no branch;
* `command_runs`: the `test-command-run` facts among them, one per command run;
* wall time apart from summed test time, over those command facts. `wall_seconds` is the
  recorder's clock around a command it ran (absent on an ingested report), so it is what the
  run cost in elapsed time; `tests_seconds` is the sum of the report's per-test times, which on
  a pool of machines exceeds the wall clock. Each is the median and the sum over the facts that
  carry it, with how many did;
* `cache`: what the runner's cache served, over the command facts that say (testament from
  v0.103.0 writes the counts): `served` and `ran` results over `facts` of them, `served_share`,
  and the test time served in hours over the `time_facts` that give it. A fact without the counts
  (a degraded run keeps none) is no data, never a share of zero;
* `duration_*`: what the suite's `test-run` facts said their duration was, the one measure older
  stores hold. For a report ingested from JUnit that can be summed test time rather than wall
  clock, so read `wall_*` where it exists;
* how many times `verify-resolutions` was refused because the saved evidence was stale
  (`guard-refusal` facts whose `guard` is `critic-dispatch-stale-evidence`). Each refusal is
  a whole-suite run the gate asked for.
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
COMMAND_RUN = "test-command-run"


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


def _seconds(fact: dict, field: str) -> "float | None":
    value = (fact.get("body") or {}).get(field)
    if isinstance(value, bool):
        return None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _run_key(fact: dict) -> tuple:
    attempt = (fact.get("body") or {}).get("attempt")
    if isinstance(attempt, str) and attempt:
        return ("attempt", attempt)
    return ("fact", fact.get("id"), fact.get("ts"), id(fact))


def _spread(values: list[float]) -> dict:
    return {
        "facts": len(values),
        "median_min": round(statistics.median(values) / 60, 1) if values else 0,
        "sum_h": round(sum(values) / 3600, 1),
    }


def _cache(commands: list[dict]) -> dict:
    """What the runner's cache served over the command facts carrying its counts."""
    judged = [
        f["body"] for f in commands
        if all(isinstance(f["body"].get(k), int) and not isinstance(f["body"].get(k), bool)
               for k in ("cache_served", "cache_ran"))
    ]
    served = sum(b["cache_served"] for b in judged)
    total = served + sum(b["cache_ran"] for b in judged)
    seconds = [s for s in (_seconds({"body": b}, "cache_time_served_seconds") for b in judged)
               if s is not None]
    return {
        "facts": len(judged),
        "served": served,
        "ran": total - served,
        "served_share": round(served / total, 3) if total else None,
        "time_facts": len(seconds),
        "time_served_h": round(sum(seconds) / 3600, 1),
    }


def summarize(facts: list[dict]) -> dict:
    recorded = []
    for f in facts:
        body = f.get("body") or {}
        branch = (f.get("actor") or {}).get("branch")
        if f.get("kind") not in ("test-run", COMMAND_RUN) or body.get("narrowed"):
            continue
        if not isinstance(branch, str) or not branch or evidence.is_ephemeral_fact(f):
            continue
        recorded.append(f)
    runs: dict[tuple, str] = {}
    for f in recorded:
        runs.setdefault(_run_key(f), f["actor"]["branch"])
    per_branch: dict[str, int] = defaultdict(int)
    for branch in runs.values():
        per_branch[branch] += 1
    suite = [f for f in recorded if f.get("kind") == "test-run"]
    commands = [f for f in recorded if f.get("kind") == COMMAND_RUN]
    durations = [d for d in (_seconds(f, "duration_seconds") for f in suite) if d is not None]
    wall = [s for s in (_seconds(f, "wall_seconds") for f in commands) if s is not None]
    tests = [s for s in (_seconds(f, "tests_seconds") for f in commands) if s is not None]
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
        "command_runs": len(commands),
        "wall": _spread(wall),
        "tests": _spread(tests),
        "cache": _cache(commands),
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
