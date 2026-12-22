#!/usr/bin/env python3
"""Fix share and escapes per kLOC for the re-run's sampled edges (#987).

Usage: rerun_fixshare.py <landings-rerun.jsonl> <repo_f.txt> <key.json> <results.json> --now <unix-ts> [--cap N]

The study's conversion (stats.py section 2): escapes per kLOC ~ rework-edge rate x the share of
sampled edges Sonnet labels "fix". Rates come from rerun.score over the same window the sample
was drawn from (rerun_batches.py, same --now). --cap N leaves out landings adding more than N
source lines, the sensitivity check for a few outsized landings dominating a group's kLOC; the
fix share is over the sample either way. A 95% Wilson interval goes beside each share, because
each group's sample is small. Opus/Sonnet agreement is over the edges both labelled.
Prints rates and counts only (the study's privacy rule).
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rerun import GROUPS, score  # noqa: E402


def wilson(k, n, z=1.96):
    if not n:
        return (float("nan"), float("nan"))
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return (centre - half, centre + half)


def main(argv):
    if len(argv) not in (6, 8) or argv[4] != "--now" or (len(argv) == 8 and argv[6] != "--cap"):
        sys.exit(__doc__)
    landings, repo_f_path, key_path, results_path, now = argv[0], argv[1], argv[2], argv[3], int(argv[5])
    cap = int(argv[7]) if len(argv) == 8 else None
    repo_f = open(repo_f_path).read().strip()
    rows = [json.loads(line) for line in open(landings)]
    if cap is not None:
        rows = [r for r in rows if r["src_added"] <= cap]
    rates = score(rows, repo_f, now)
    key = {k["id"]: k for k in json.load(open(key_path))}
    res = json.load(open(results_path))
    son = {e["id"]: e for r in res if r["model"] == "sonnet" for e in r["edges"]}
    opus = {e["id"]: e for r in res if r["model"] == "opus" for e in r["edges"]}
    both = [i for i in opus if i in son]
    print(f"edges labelled by Sonnet: {len(son)} of {len(key)}; "
          f"Opus/Sonnet agreement {sum(son[i]['label'] == opus[i]['label'] for i in both)}/{len(both)}"
          + (f"; landings over {cap} source lines left out of the rates" if cap is not None else ""))
    for g in GROUPS:
        ids = [i for i in son if key[i]["mode"] == g]
        fixes = sum(son[i]["label"] == "fix" for i in ids)
        lo, hi = wilson(fixes, len(ids))
        rate = rates[g]["rate_per_kloc"]
        print(f"  {g:18}  rework rate/kLOC {rate:5.2f}  fix share {fixes:2}/{len(ids)} "
              f"({100 * fixes / len(ids):.0f}%, 95% CI {100 * lo:.0f}-{100 * hi:.0f}%)  "
              f"escapes/kLOC ~ {rate * fixes / len(ids):.2f} ({rate * lo:.2f}-{rate * hi:.2f})")


if __name__ == "__main__":
    main(sys.argv[1:])
