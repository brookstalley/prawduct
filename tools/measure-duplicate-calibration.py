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
pair of findings in one review is a candidate, shown with its file relation
(`same`, `overlap`, `disjoint`, `none` when either side cites no file) and the
score its route reads: recommendation Jaccard for `recommendation`, title
Jaccard for `disjoint`.

**What counts as added.** A pair is added at a bar when the matcher's own
pair rule (`critic_consolidate._same_defect`), with that route's constant set
to the bar, groups it, and the matcher with the route switched off does not
group it (directly or transitively). So the tool reads the routes, their word
floors and their file conditions from the code it calibrates, and cannot
drift from it.

Without `--show` it prints, per route, the pairs added at a ladder of bars.
With `--show BAR` it prints the added pairs at that bar: every pair below
the next 0.005 step, so the edge is read in full, and `--sample` (default
40, seeded) of those above it.
"""

from __future__ import annotations

import argparse
import itertools
import json
import hashlib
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


#: The constant each route reads, by route name.
_ROUTE_CONSTANT = {
    "recommendation": "DUPLICATE_RECOMMENDATION_SIMILARITY",
    "disjoint": "DUPLICATE_DISJOINT_SIMILARITY",
}


class _bar:
    """Set one route's constant for the duration of a block."""

    def __init__(self, route: str, value: float):
        self.name, self.value = _ROUTE_CONSTANT[route], value

    def __enter__(self):
        self.saved = getattr(cc, self.name)
        setattr(cc, self.name, self.value)

    def __exit__(self, *exc):
        setattr(cc, self.name, self.saved)


def _jaccard(a: frozenset, b: frozenset) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def _words(value) -> frozenset:
    """The matcher's word set, guarded as the matcher guards a non-string."""
    return cc._title_words(value if isinstance(value, str) else "")


def _grouped_pairs(findings: list[dict], route: str) -> set:
    """Pairs the matcher groups with ``route`` switched off."""
    with _bar(route, 2.0):
        groups = cc.likely_duplicate_groups(findings)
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
            ra, rb = _words(a.get("recommendation")), _words(b.get("recommendation"))
            ta, tb = evidence.finding_title(a), evidence.finding_title(b)
            wa, wb = _words(ta), _words(tb)
            out.append({
                "review": fact.get("id"),
                "fids": (a["fid"], b["fid"]),
                "relation": relation,
                "title_jaccard": _jaccard(wa, wb),
                "rec_jaccard": _jaccard(ra, rb),
                "titles": (ta, tb),
                "matcher_args": (fa, wa, ra, fb, wb, rb),
            })
    return out


def _added(pairs: list[dict], route: str, bar: float) -> list[dict]:
    """The pairs the route adds at ``bar``, by the matcher's own pair rule."""
    with _bar(route, bar):
        return [p for p in pairs if cc._same_defect(*p["matcher_args"])]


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
        # Ranked by a hash of the seed and the pair's own ids, so a seed names one sample.
        sample = sorted(rest, key=lambda p: hashlib.sha256(
            f"{args.seed}|{p['review']}|{'/'.join(p['fids'])}".encode()).digest())[:args.sample]
        print(f"route {route} at {args.show}: {len(added)} added; showing all "
              f"{len(edge)} below {args.show + 0.005:.3f} and {len(sample)} sampled above")
        for p in edge + sample:
            print(f"{p[score]:.4f} {p['relation']:<8} {p['review']} {'/'.join(p['fids'])}")
            print(f"    A: {p['titles'][0]}")
            print(f"    B: {p['titles'][1]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
