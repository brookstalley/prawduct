#!/usr/bin/env python3
"""Sample the re-run's rework edges for the fix-or-evolution classification (#987).

Usage: rerun_batches.py <clones> <landings-rerun.jsonl> <repo_f.txt> <out-dir> <key.json> --now <unix-ts>

The study's sampler (build_batches.py edges) draws from landings up to the study's CUTOFF, by
governance mode. The re-run asks a different question of a different window, so it samples here:
landings after CUTOFF whose 30-day window had closed at --now (rerun.py's scope), split into
rerun.py's three groups. Per group, at most PER_GROUP edges with gap >= 24h; the ungoverned and
governed groups take at most build_batches.PER_REPO from one repo, as the study did. Repo F is one
repo, so that cap would leave it a twelfth of the other groups' sample; it takes the full
PER_GROUP. --now is required so a rebuild reproduces the sample. The batches render through
build_batches.render, so the classifier sees an edge exactly as it did in the study.
"""
import collections
import json
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from build_batches import MIN_GAP_H, PER_REPO, render  # noqa: E402
from escape import WINDOW_DAYS  # noqa: E402
from rerun import group_of  # noqa: E402
from stats import CUTOFF  # noqa: E402

PER_GROUP = 60
SEED = 20261203


def sample(rows, repo_f, now):
    pool = collections.defaultdict(list)
    closed = now - WINDOW_DAYS * 86400
    for r in rows:
        if r["src_added"] < 1 or not (CUTOFF < r["ts"] <= closed):
            continue
        for e in r["reworked"]:
            if e["gap_h"] >= MIN_GAP_H:
                pool[group_of(r, repo_f)].append((r["repo"], r["sha"], e["by"], e["lines"]))
    rnd = random.Random(SEED)
    picked_all = []
    for group in sorted(pool):
        pooled = pool[group]
        rnd.shuffle(pooled)
        cap = PER_GROUP if group == "repo F" else PER_REPO
        per, picked = collections.Counter(), []
        for e in pooled:
            if per[e[0]] >= cap:
                continue
            per[e[0]] += 1
            picked.append(e)
            if len(picked) == PER_GROUP:
                break
        picked_all += [dict(mode=group, repo=a, intro=b, fixer=c, lines=d) for a, b, c, d in picked]
    rnd.shuffle(picked_all)
    return picked_all


def main(argv):
    if len(argv) != 7 or argv[5] != "--now":
        sys.exit(__doc__)
    clones, landings, repo_f_path, out_dir, key_path, now = argv[0], argv[1], argv[2], argv[3], argv[4], int(argv[6])
    repo_f = open(repo_f_path).read().strip()
    rows = [json.loads(line) for line in open(landings)]
    picked = sample(rows, repo_f, now)
    print({g: n for g, n in sorted(collections.Counter(s["mode"] for s in picked).items())})
    render(clones, picked, out_dir, key_path)


if __name__ == "__main__":
    main(sys.argv[1:])
