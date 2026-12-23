"""Calibrate the native wrapper's rating (#1355 decision 2) against #1130's blind verdicts.

Two steps, with Opus raters between them:

    python3 -I .prawduct/research/native-review-rating/rating.py prepare \
        --verdicts <verdicts dir> --out <dir> [--reviews 60] [--seed 0] [--batches 5]
    python3 -I .prawduct/research/native-review-rating/rating.py score \
        --verdicts <verdicts dir> --out <dir>

`prepare` samples paired reviews, half inner and half boundary, among those whose native findings
carry a verdict, and writes for each what the wrapper would have seen: every native finding of
the review's text, every Critic item on its review fact, the rating rule (`native_review`'s own
sentence) and the trees to read the code at. Raters answer in `ratings-<n>.json`. Which native
findings they rate is every one with a verdict; the verdicts themselves stay in `key.json`, which
raters never open.

`score` joins the ratings to the verdicts and prints, each with a 95% Wilson interval:
- precision: of native findings rated BLOCKING, the share verified real and not minor;
- recall: of native findings verified real and not minor, the share rated BLOCKING;
- duplicate agreement: over the proposed same-file pairs, whether the rater's `duplicate_of`
  named the paired Critic item exactly when the verifier judged them the same defect.

    python3 -I .prawduct/research/native-review-rating/rating.py baseline --verdicts <verdicts dir>

prints the bar: the Critic's own BLOCKING findings judged alone on the same sheet, by who raised
them (a reviewer, or record-lint).

Real/minor come from items judged alone ("real defect?" and re-raise items). A pair's verdict
says whether each side is real, but its `minor` covers both, so pairs feed duplicate agreement and
not the precision counts. The sample is of reviews, not the verdict sheet's weighted strata, so
the shares describe the sampled reviews' items, unweighted.

Every input is per clone and gitignored (the verdicts, the native texts, other repos' paths).
The committed output is this script and the counts it prints, which name no repo.
"""
from __future__ import annotations

import argparse
import collections
import glob
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "plugin"))
from lib import evidence, native_review  # noqa: E402


def _native_words(n: dict) -> str:
    return f"{n.get('summary') or ''} — {n.get('failure_scenario') or ''}"


def _critic_words(c: dict) -> str:
    return f"{c.get('title', '')} — {c.get('recommendation', '')}"


def load_verdicts(vdir: Path) -> "tuple[list[dict], dict, dict]":
    sheet = json.loads((vdir / "blind-sheet.json").read_text())
    key = json.loads((vdir / "blind-key.json").read_text())
    answers = {}
    for f in sorted(glob.glob(str(vdir / "answers-*.json"))):
        for a in json.loads(Path(f).read_text()):
            answers[a["id"]] = a
    return sheet, key, answers


def native_verdicts(sheet, key, answers) -> "dict[str, list[dict]]":
    """Per review, each native finding the verifier judged: its words, and either its own
    real/minor (alone, or as a re-raise) or the pair it was proposed in."""
    out = collections.defaultdict(list)
    for item in sheet:
        a, k = answers.get(item["id"]), key[item["id"]]
        if a is None:
            continue
        where = {"repo": item["repo"], "base_tree": item["base_tree"], "head_tree": item["head_tree"]}
        if item["ask"] == "same defect?":
            native_side = "second" if k["first_source"] == "critic" else "first"
            out[k["review"]].append({
                "kind": "pair", "text": item[native_side]["text"], **where,
                "critic_ref": k.get("critic_fid") or k.get("critic_oid"),
                "same": a.get("same"), "real": a.get(f"{native_side}_real"),
            })
        elif k.get("source") == "native" or k.get("reraise_by") == "native":
            out[k["review"]].append({
                "kind": "alone", "text": item["finding"]["text"], **where,
                "real": a.get("real"), "minor": a.get("minor"),
            })
    return out


def review_material(review_id: str, repo: Path) -> "dict | None":
    """What the wrapper would have seen for one paired review, or None when the text or the
    fact cannot be read in this clone."""
    try:
        text = (repo / ".prawduct" / native_review.DIRNAME / f"{review_id}.md").read_text(errors="replace")
    except OSError:
        return None
    detail = native_review.findings_detail(text)
    store = evidence.read_facts(repo)
    facts = [f for f in evidence.facts_of_kind(store, "review") if f.get("id") == review_id]
    if not detail or len(facts) != 1:
        return None
    body = facts[0].get("body") or {}
    critic = [
        {"ref": f.get("fid"), "severity": f.get("severity"), "goal": f.get("goal"),
         "text": _critic_words(f), "files": f.get("files") or []}
        for f in body.get("findings") or []
    ] + [
        {"ref": o.get("oid"), "severity": "observation", "goal": o.get("goal"),
         "text": _critic_words(o), "files": o.get("files") or []}
        for o in body.get("observations") or []
    ]
    return {"stage": body.get("stage") or "boundary", "native": detail, "critic": critic}


def prepare(args) -> int:
    sheet, key, answers = load_verdicts(args.verdicts)
    verdicts = native_verdicts(sheet, key, answers)
    by_stage = collections.defaultdict(list)
    unread = unmatched = matched = 0
    for rid, items in sorted(verdicts.items()):
        material = review_material(rid, Path(items[0]["repo"]))
        if material is None:
            unread += 1
            continue
        index = {_native_words(n): i for i, n in enumerate(material["native"], 1)}
        rated = [(index.get(v["text"]), v) for v in items]
        unmatched += sum(1 for i, _v in rated if i is None)
        rated = [(i, v) for i, v in rated if i is not None]
        matched += len(rated)
        if rated:
            by_stage[material["stage"]].append((rid, items[0], material, rated))
    rng = random.Random(args.seed)
    chosen = []
    for stage in ("inner", "boundary"):
        pool = by_stage.get(stage, [])
        chosen += rng.sample(pool, min(len(pool), args.reviews // 2))
    rng.shuffle(chosen)
    rule = native_review._native_rule()
    key_out, batches = {}, [[] for _ in range(args.batches)]
    for n, (rid, where, material, rated) in enumerate(chosen):
        batches[n % args.batches].append({
            "review": rid, "repo": where["repo"], "base_tree": where["base_tree"],
            "head_tree": where["head_tree"],
            "native": [{"index": i, "file": f.get("file"), "line": f.get("line"),
                        "summary": f.get("summary"), "failure_scenario": f.get("failure_scenario")}
                       for i, f in enumerate(material["native"], 1)],
            "critic": material["critic"],
            "rate": sorted({i for i, _v in rated}),
        })
        key_out[rid] = {"stage": material["stage"], "verdicts": [{"index": i, **v} for i, v in rated]}
    args.out.mkdir(parents=True, exist_ok=True)
    for b, batch in enumerate(batches, 1):
        (args.out / f"batch-{b}.json").write_text(json.dumps({"rule": rule, "reviews": batch}, indent=1))
    (args.out / "key.json").write_text(json.dumps(key_out, indent=1))
    items = sum(len(v["verdicts"]) for v in key_out.values())
    stages = collections.Counter(v["stage"] for v in key_out.values())
    print(f"verdict-bearing native items: {matched} matched to their review's text, {unmatched} not; "
          f"{unread} review(s) whose text or fact this clone cannot read")
    print(f"prepared {len(key_out)} reviews ({dict(stages)}), {items} verdict-bearing native items, "
          f"{args.batches} batches; pool: {{{', '.join(f'{s}: {len(p)}' for s, p in sorted(by_stage.items()))}}}")
    return 0


def wilson(k: int, n: int) -> str:
    if n == 0:
        return "n/a (n=0)"
    z, p = 1.96, k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return f"{k}/{n} = {p:.0%} [{max(0, centre - half):.0%}–{min(1, centre + half):.0%}]"


def score(args) -> int:
    key = json.loads((args.out / "key.json").read_text())
    ratings = {}
    for f in sorted(glob.glob(str(args.out / "ratings-*.json"))):
        for r in json.loads(Path(f).read_text()):
            ratings[(r["review"], r["index"])] = r
    rows = collections.defaultdict(collections.Counter)
    missing = 0
    for rid, entry in key.items():
        for v in entry["verdicts"]:
            r = ratings.get((rid, v["index"]))
            if r is None:
                missing += 1
                continue
            blocking = r.get("rating") == "blocking"
            for stage in (entry["stage"], "all"):
                c = rows[stage]
                if v["kind"] == "alone" and v["real"] in ("yes", "no"):
                    serious = v["real"] == "yes" and v["minor"] is False
                    c["rated_blocking"] += blocking
                    c["blocking_and_serious"] += blocking and serious
                    c["serious"] += serious
                    c["unrated_real_minor"] += (not blocking) and v["real"] == "yes" and v["minor"] is True
                    c["blocking_not_real"] += blocking and v["real"] == "no"
                    c["blocking_minor"] += blocking and v["real"] == "yes" and v["minor"] is True
                if v["kind"] == "pair" and v["same"] in ("yes", "no"):
                    named = r.get("duplicate_of") == v["critic_ref"]
                    c["pairs"] += 1
                    c["pairs_agree"] += named == (v["same"] == "yes")
                    c["same_yes"] += v["same"] == "yes"
                    c["same_yes_named"] += named and v["same"] == "yes"
                    c["same_no_named"] += named and v["same"] == "no"
    print(f"ratings joined; {missing} verdict-bearing item(s) unrated")
    for stage in ("inner", "boundary", "all"):
        c = rows[stage]
        print(f"\n{stage}:")
        print(f"  precision, rated BLOCKING that is real and not minor: {wilson(c['blocking_and_serious'], c['rated_blocking'])}")
        print(f"    of the rest: {c['blocking_not_real']} not real, {c['blocking_minor']} real but minor")
        print(f"  recall, real and not minor that was rated BLOCKING: {wilson(c['blocking_and_serious'], c['serious'])}")
        print(f"  duplicate agreement over proposed pairs: {wilson(c['pairs_agree'], c['pairs'])}")
        print(f"    same=yes named as the duplicate: {wilson(c['same_yes_named'], c['same_yes'])}; "
              f"same=no named anyway: {c['same_no_named']}")
    return 0


def baseline(args) -> int:
    """The Critic's own BLOCKING findings, judged alone on the same verdict sheet: the bar a
    native BLOCKING is compared against. Split by who raised the finding, since a record-lint
    finding is mechanical and a reviewer's is judged."""
    sheet, key, answers = load_verdicts(args.verdicts)
    facts, rows = {}, collections.defaultdict(collections.Counter)
    for item in sheet:
        a, k = answers.get(item["id"]), key[item["id"]]
        if a is None or k.get("source") != "critic" or a.get("real") not in ("yes", "no"):
            continue
        repo = item["repo"]
        if repo not in facts:
            facts[repo] = {f.get("id"): f for f in evidence.facts_of_kind(evidence.read_facts(Path(repo)), "review")}
        body = (facts[repo].get(k["review"]) or {}).get("body") or {}
        found = next((f for f in body.get("findings") or [] if f.get("fid") == k.get("fid")), None)
        if not found:
            continue
        raised_by = "record-lint" if found.get("source") == "record-lint" else "reviewer"
        for row in ((found.get("severity"), raised_by), (found.get("severity"), "either")):
            c = rows[row]
            c["n"] += 1
            c["serious"] += a["real"] == "yes" and a.get("minor") is False
            c["not_real"] += a["real"] == "no"
    for (severity, raised_by), c in sorted(rows.items(), key=lambda r: (str(r[0][0]), r[0][1])):
        print(f"Critic {severity}, raised by {raised_by}: real and not minor {wilson(c['serious'], c['n'])}; "
              f"not real {c['not_real']}")
    return 0


def main(argv: "list[str]") -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="op", required=True)
    for op in ("prepare", "score", "baseline"):
        s = sub.add_parser(op)
        s.add_argument("--verdicts", type=Path, required=op != "score")
        s.add_argument("--out", type=Path, required=op != "baseline")
        if op == "prepare":
            s.add_argument("--reviews", type=int, default=60)
            s.add_argument("--seed", type=int, default=0)
            s.add_argument("--batches", type=int, default=5)
    args = p.parse_args(argv)
    return {"prepare": prepare, "score": score, "baseline": baseline}[args.op](args)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
