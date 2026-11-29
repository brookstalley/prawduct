#!/usr/bin/env python3
"""Calibrate the likely-duplicate matcher's bars on recorded reviews (#1170, #166).

    tools/measure-duplicate-calibration.py
    tools/measure-duplicate-calibration.py --route recommendation --show 0.285
    tools/measure-duplicate-calibration.py --route disjoint --show 0.45 --sample 0
    tools/measure-duplicate-calibration.py --store path/to/evidence.jsonl

Read-only. `critic_consolidate.likely_duplicate_groups` groups findings from
different reviewers that probably describe one defect. Its bars are set by the
procedure its constants' comments record: replay every recorded review, list
the pairs a candidate bar would ADD to what the matcher already groups, check
them by reading, and keep the lowest bar at which every checked pair is a real
duplicate. This tool does the replay and the listing; the reading is the
person's.

**Corpus.** Review facts with findings in this clone's evidence store
(`<git-common-dir>/prawduct/evidence.jsonl`), or `--store`. Every cross-goal
pair of findings in one review is scored on: file relation (`same`,
`overlap`, `disjoint`, `none` when either side cites no file), title Jaccard,
recommendation Jaccard, and the shorter recommendation's significant-word
count. Words are `critic_consolidate._title_words`, the matcher's own.

**Routes.**
- `recommendation`: pairs whose file sets intersect (`same` or `overlap`),
  not grouped by the matcher's other routes, at recommendation Jaccard >= bar
  and a shorter recommendation of at least `DUPLICATE_MIN_WORDS` words.
- `disjoint`: pairs with disjoint file sets at title Jaccard >= bar.

"Not grouped already" is judged against the matcher with the route under
calibration switched off, so the count is what the route adds.

Without `--show` it prints, per route, the pairs added at a ladder of bars.
With `--show BAR` it prints the added pairs at that bar: every pair below
the next 0.005 step, so the edge is read in full, and `--sample` (default
40, seeded) of those above it.
"""

from __future__ import annotations

import argparse
import itertools
import json
import random
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "plugin"))

from lib import critic_consolidate as cc  # noqa: E402
from lib import evidence  # noqa: E402

LADDER = {
    "recommendation": (0.25, 0.27, 0.28, 0.285, 0.29, 0.30, 0.32, 0.35, 0.40),
    "disjoint": (0.25, 0.29, 0.33, 0.40, 0.45, 0.50, 0.60),
}


def _store_path(arg: "str | None") -> Path:
    if arg:
        return Path(arg)
    common = subprocess.run(
        ["git", "rev-parse", "--git-common-dir"], capture_output=True, text=True, check=True
    ).stdout.strip()
    return Path(common) / "prawduct" / "evidence.jsonl"


def _reviews(path: Path) -> list[dict]:
    reviews = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            try:
                fact = json.loads(line)
            except json.JSONDecodeError:
                continue
            if fact.get("kind") == "review" and (fact.get("body") or {}).get("findings"):
                reviews.append(fact)
    return reviews


def _jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _grouped_pairs(findings: list[dict], route: str) -> set:
    """Pairs the matcher groups with ``route`` switched off."""
    saved = (cc.DUPLICATE_RECOMMENDATION_SIMILARITY, cc.DUPLICATE_DISJOINT_SIMILARITY)
    try:
        if route == "recommendation":
            cc.DUPLICATE_RECOMMENDATION_SIMILARITY = 2.0
        else:
            cc.DUPLICATE_DISJOINT_SIMILARITY = 2.0
        groups = cc.likely_duplicate_groups(findings)
    finally:
        cc.DUPLICATE_RECOMMENDATION_SIMILARITY, cc.DUPLICATE_DISJOINT_SIMILARITY = saved
    return {frozenset(p) for g in groups for p in itertools.combinations(g, 2)}


def _pairs(reviews: list[dict], route: str) -> list[dict]:
    out = []
    for fact in reviews:
        findings = [
            f for f in fact["body"]["findings"]
            if isinstance(f, dict) and isinstance(f.get("fid"), str)
        ]
        already = _grouped_pairs(findings, route)
        for a, b in itertools.combinations(findings, 2):
            if a.get("goal") == b.get("goal"):
                continue
            if frozenset((a["fid"], b["fid"])) in already:
                continue
            fa, fb = frozenset(a.get("files") or []), frozenset(b.get("files") or [])
            if not (fa and fb):
                relation = "none"
            elif fa == fb:
                relation = "same"
            else:
                relation = "overlap" if fa & fb else "disjoint"
            ra = cc._title_words(a.get("recommendation") or "")
            rb = cc._title_words(b.get("recommendation") or "")
            ta = evidence.finding_title(a)
            tb = evidence.finding_title(b)
            out.append({
                "review": fact.get("id"),
                "fids": (a["fid"], b["fid"]),
                "relation": relation,
                "title_jaccard": _jaccard(cc._title_words(ta), cc._title_words(tb)),
                "rec_jaccard": _jaccard(ra, rb),
                "rec_words": min(len(ra), len(rb)),
                "titles": (ta, tb),
            })
    return out


def _added(pairs: list[dict], route: str, bar: float) -> list[dict]:
    if route == "recommendation":
        return [
            p for p in pairs
            if p["relation"] in ("same", "overlap")
            and p["rec_words"] >= cc.DUPLICATE_MIN_WORDS
            and p["rec_jaccard"] >= bar
        ]
    return [p for p in pairs if p["relation"] == "disjoint" and p["title_jaccard"] >= bar]


def main(argv: "list[str] | None" = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--store")
    parser.add_argument("--route", choices=sorted(LADDER), default=None)
    parser.add_argument("--show", type=float, default=None)
    parser.add_argument("--sample", type=int, default=40)
    parser.add_argument("--seed", type=int, default=1170)
    args = parser.parse_args(argv)
    if args.show is not None and args.route is None:
        parser.error("--show needs --route")

    reviews = _reviews(_store_path(args.store))
    print(f"corpus: {len(reviews)} review fact(s) with findings")
    for route in [args.route] if args.route else sorted(LADDER):
        pairs = _pairs(reviews, route)
        score = "rec_jaccard" if route == "recommendation" else "title_jaccard"
        if args.show is None:
            print(f"route {route} (current bar "
                  f"{cc.DUPLICATE_RECOMMENDATION_SIMILARITY if route == 'recommendation' else cc.DUPLICATE_DISJOINT_SIMILARITY}):")
            for bar in LADDER[route]:
                added = _added(pairs, route, bar)
                print(f"  >= {bar:<5} adds {len(added)} pair(s) in "
                      f"{len({p['review'] for p in added})} review(s)")
            continue
        added = sorted(_added(pairs, route, args.show), key=lambda p: p[score])
        edge = [p for p in added if p[score] < args.show + 0.005]
        rest = [p for p in added if p[score] >= args.show + 0.005]
        rng = random.Random(args.seed)
        sample = rng.sample(rest, min(args.sample, len(rest)))
        print(f"route {route} at {args.show}: {len(added)} added; showing all "
              f"{len(edge)} below {args.show + 0.005:.3f} and {len(sample)} sampled above")
        for p in edge + sample:
            print(f"{p[score]:.4f} {p['relation']:<8} {p['review']} {'/'.join(p['fids'])}")
            print(f"    A: {p['titles'][0]}")
            print(f"    B: {p['titles'][1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
