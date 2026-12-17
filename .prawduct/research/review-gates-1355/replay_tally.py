#!/usr/bin/env python3
"""Tally the plan-review replay's judgements (#1355, the design's decision 7).

    python3 replay_tally.py OUT_DIR JUDGE.json [JUDGE.json ...] [--write COUNTS.json]

OUT_DIR is replay_corpus.py's output directory, holding the reviewers' answers
in out/<id>.json; each JUDGE.json is one judge's output (the briefs are in
replay-briefs.md). Prints one row of counts per plan and the totals, and with
--write saves the same counts as JSON. The counts hold no text from any repo.
"""
import collections
import json
import sys
from pathlib import Path


def tally(plan):
    items = plan["items"]
    knowable = [i for i in items if i["class"] == "plan-knowable"]
    hit = [i for i in knowable if i["match"] in ("match", "partial")]
    findings = [i for i in items if i["id"].startswith("F")]
    blocking = [i for i in findings if (i.get("severity") or "").lower() == "blocking"]
    questions = plan["questions"]
    any_hit = [q for q in questions if q.get("matched_items") or q.get("partial_items")]
    rated_blocking = [q for q in questions if q["rating"] == "blocking"]

    def of(prefix, pool):
        return len([i for i in pool if i["id"].startswith(prefix)])

    return {
        "later_items": len(items),
        "plan_knowable": len(knowable),
        "matched": len([i for i in knowable if i["match"] == "match"]),
        "partial": len([i for i in knowable if i["match"] == "partial"]),
        "later_findings": len(findings),
        "later_findings_plan_knowable": of("F", knowable),
        "later_findings_anticipated": of("F", hit),
        "later_blocking_findings": len(blocking),
        "later_blocking_plan_knowable": len([i for i in blocking if i in knowable]),
        "later_blocking_anticipated": len([i for i in blocking if i in hit]),
        "midbuild_decisions_plan_knowable": of("D", knowable),
        "midbuild_decisions_anticipated": of("D", hit),
        "rulings_plan_knowable": of("R", knowable),
        "rulings_anticipated": of("R", hit),
        "questions": len(questions),
        "questions_fully_matched": len([q for q in questions if q.get("matched_items")]),
        "questions_matched_or_partial": len(any_hit),
        "questions_rated_blocking": len(rated_blocking),
        "blocking_questions_matched_or_partial": len([q for q in rated_blocking if q in any_hit]),
    }


def main(argv):
    write = None
    if "--write" in argv:
        at = argv.index("--write")
        write = Path(argv[at + 1])
        argv = argv[:at] + argv[at + 2:]
    out_dir = Path(argv[0])
    picked = {row["id"]: row["repo"] for row in json.loads((out_dir / "picked.json").read_text(encoding="utf-8"))}
    rows, total = {}, collections.Counter()
    for judge in argv[1:]:
        for plan in json.loads(Path(judge).read_text(encoding="utf-8"))["plans"]:
            rows[plan["id"]] = dict(tally(plan), repo=picked.get(plan["id"]))
    for plan_id in sorted(rows):
        row = rows[plan_id]
        total.update({k: v for k, v in row.items() if isinstance(v, int)})
        print(plan_id, row["repo"], " ".join(f"{k}={v}" for k, v in row.items() if k != "repo"))
    print("total", " ".join(f"{k}={v}" for k, v in total.items()))
    if write:
        write.write_text(json.dumps({"plans": rows, "total": dict(total)}, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
