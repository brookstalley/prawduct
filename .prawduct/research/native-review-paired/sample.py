#!/usr/bin/env python3
"""Draw a stratified sample of a blind sheet for verification (#1130's final check).

Usage:
    python3 -I sample.py --dir <dir holding blind-sheet.json and blind-key.json> \
        --repo <repo> [--repo <repo> ...] [--carry-from <earlier check's dir>] \
        [--split N] [--seed S]

The final sheet held 7,439 items, ten times the 2026-11-18 check, and the owner ruled
(2026-12-22) that a stratified sample of about 1,000 new items is verified instead of all
of them. This script makes that sample reproducible from its arguments:

1. **Carry.** An item identical to one an earlier check answered (same ask, same head
   tree, same finding texts) takes that verdict, so it is not asked again. The earlier
   check's ``answers-*.json`` are read by its own sheet's ids, and a pair whose order
   flipped has its first/second verdicts swapped. Written to ``answers-carried.json``.
2. **Stratify.** Every other item falls in one stratum: its ask (``real``, ``pair``,
   ``rr`` for a re-raise candidate), its review's stage, and the instrument that raised
   it. Stages come from the repos (``compare.load_pairs``).
3. **Sample.** :data:`ALLOCATION` gives each stratum its sample size; a stratum no larger
   than its allocation is taken whole. The draw is seeded, so the same arguments draw the
   same items.
4. **Write.** ``weights.json`` names each stratum's population and the ids sampled from
   it, which is what ``join.py --weights`` needs to scale a tally back to the whole sheet;
   the carried items form one census stratum. ``verify-1.json`` … ``verify-N.json`` hold
   the sampled items, sorted by repo and tree so one verifier reads one tree's code once.
"""

from __future__ import annotations

import argparse
import collections
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare  # noqa: E402

CARRIED = "carried"

#: Sample size per (ask, stage, source) stratum of the NEW items, totalling about the
#: 1,000 the owner ruled. Pairs and unique findings carry the decision table, so they get
#: most of it; re-raise candidates need only a rate. The inner strata get more than their
#: share because the inner column is read on its own (#1164–#1166). A stratum not listed,
#: or smaller than its number, is taken whole.
ALLOCATION = {
    ("pair", "boundary", "pair"): 280,
    ("real", "boundary", "critic"): 150,
    ("real", "boundary", "native"): 150,
    ("real", "inner", "native"): 130,
    ("rr", "boundary", "critic"): 60,
    ("rr", "boundary", "native"): 80,
    ("rr", "inner", "native"): 60,
}


def _texts(f: dict) -> tuple:
    return (tuple(f.get("files") or ()), f["text"])


def signature(item: dict) -> "tuple | None":
    """What makes two sheet items the same question, whatever their ids — or ``None`` for an
    item with no recorded head tree, whose words alone could match another review's, so it
    never carries."""
    if not item.get("head_tree"):
        return None
    if item["ask"] == "same defect?":
        return ("same", item["head_tree"], frozenset([_texts(item["first"]), _texts(item["second"])]))
    if "earlier" in item:
        return ("rr", item["head_tree"], _texts(item["finding"]), frozenset(_texts(e) for e in item["earlier"]))
    return ("real", item["head_tree"], _texts(item["finding"]))


def carry(sheet: "list[dict]", old_sheet: "list[dict]", old_answers: "list[dict]") -> "list[dict]":
    """Answers for the items of ``sheet`` an earlier check already answered, under the new ids."""
    answered = {a["id"]: a for a in old_answers}
    old = {sig: x for x in old_sheet if (sig := signature(x)) is not None}
    out = []
    for item in sheet:
        sig = signature(item)
        prior = old.get(sig) if sig is not None else None
        a = answered.get(prior["id"]) if prior else None
        if a is None:
            continue
        a = dict(a, id=item["id"], carried_from=prior["id"])
        if item["ask"] == "same defect?" and _texts(prior["first"]) != _texts(item["first"]):
            for field in ("real", "goal"):
                a[f"first_{field}"], a[f"second_{field}"] = a.get(f"second_{field}"), a.get(f"first_{field}")
        out.append(a)
    return out


def stratum(entry: dict, stages: dict) -> tuple:
    """(ask, stage, source) of one key entry."""
    stage = stages.get(entry["review"], "(unknown)")
    if "reraise_by" in entry:
        return ("rr", stage, entry["reraise_by"])
    if "first_source" in entry:
        return ("pair", stage, "pair")
    return ("real", stage, entry["source"])


def unstaged(key: dict, stages: dict) -> "list[str]":
    """Reviews in the key the repos gave no stage for. Their items would fall in an
    ``(unknown)`` stratum that :data:`ALLOCATION` does not list, and be taken whole."""
    return sorted({k["review"] for k in key.values()} - set(stages))


def order(items: "list[dict]") -> "list[dict]":
    """By repo and tree, so one verifier reads one tree's code once; a tree-less item sorts first."""
    return sorted(items, key=lambda x: (x["repo"], x.get("head_tree") or "", x["id"]))


def draw(sheet: "list[dict]", key: dict, stages: dict, carried_ids: "set[str]", rng) -> dict:
    """``{"strata": {name: {"population": N, "ids": [sampled ids]}}}``. ``rng`` is anything
    with ``sample`` — ``random.Random(seed)`` from :func:`main` — so a seed redraws the same items."""
    groups = collections.defaultdict(list)
    for item in sheet:
        if item["id"] not in carried_ids:
            groups[stratum(key[item["id"]], stages)].append(item["id"])
    strata = {CARRIED: {"population": len(carried_ids), "ids": sorted(carried_ids)}}
    for name in sorted(groups):
        ids = sorted(groups[name])
        n = ALLOCATION.get(name, len(ids))
        strata["/".join(name)] = {"population": len(ids), "ids": sorted(rng.sample(ids, n)) if n < len(ids) else ids}
    return {"strata": strata}


def main(argv: "list[str]") -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--dir", type=Path, required=True, help="holds blind-sheet.json and blind-key.json; outputs go here")
    ap.add_argument("--repo", type=Path, action="append", required=True,
                    help="a governed repo (repeatable): every review on the sheet must be in one")
    ap.add_argument("--carry-from", type=Path, help="an earlier check's dir: its blind-sheet.json and answers-*.json")
    ap.add_argument("--split", type=int, default=11, help="number of verify-N.json files")
    ap.add_argument("--seed", type=int, default=1130)
    args = ap.parse_args(argv)
    sheet = json.loads((args.dir / "blind-sheet.json").read_text())
    key = json.loads((args.dir / "blind-key.json").read_text())
    carried = []
    if args.carry_from:
        old_answers = [a for f in sorted(args.carry_from.glob("answers-*.json")) for a in json.loads(f.read_text())]
        carried = carry(sheet, json.loads((args.carry_from / "blind-sheet.json").read_text()), old_answers)
    (args.dir / "answers-carried.json").write_text(json.dumps(carried, indent=1))
    stages = {p["review_id"]: p["stage"] for repo in args.repo for p in compare.load_pairs(repo.resolve())}
    missing = unstaged(key, stages)
    if missing:
        print(f"refused: {len(missing)} sheet review(s) are in none of the given repos, so their items "
              f"have no stage and would be taken whole: {missing}", file=sys.stderr)
        return 2
    weights = draw(sheet, key, stages, {a["id"] for a in carried}, random.Random(args.seed))
    (args.dir / "weights.json").write_text(json.dumps(weights, indent=1))
    chosen = {i for name, s in weights["strata"].items() if name != CARRIED for i in s["ids"]}
    todo = order([x for x in sheet if x["id"] in chosen])
    size = -(-len(todo) // args.split)
    for n in range(args.split):
        (args.dir / f"verify-{n + 1}.json").write_text(json.dumps(todo[n * size:(n + 1) * size], indent=1))
    for name, s in weights["strata"].items():
        print(f"{name}: {len(s['ids'])} of {s['population']}")
    print(f"carried {len(carried)}; sampled {len(todo)} into {args.split} file(s) of up to {size}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
