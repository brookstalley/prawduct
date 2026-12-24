#!/usr/bin/env python3
"""What a second read of already-read files found (#1355, the cost of decision 6).

    python3 second_look.py NAME=/path/to/checkout [NAME=/path/to/checkout ...]

Takes every full-span repeat cumulative that mostly re-read files an earlier
boundary review of the same branch had read (the "fix-like" repeats derive.py
counts), and sorts each correctness BLOCKING it raised by the files the finding
names: a file never read before, a file changed since it was read, a failing
test in evidence, or only files that had been read and had not changed. The
last class is what a gate that survives a base advance would not have raised.

A finding "names" a file when the file's path or basename appears in its text,
which is a heuristic: it over-counts short basenames. Prints counts only.
Read-only against every checkout.
"""
import collections
import json
import os
import subprocess
import sys
from pathlib import Path

CORRECTNESS = ("Nothing Is Broken", "Nothing Is Missing", "Nothing Is Unintended")


def git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return out.stdout.split("\n") if out.returncode == 0 else None


def cumulatives(repo):
    common = (git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir") or [""])[0]
    found = []
    with open(Path(common) / "prawduct" / "evidence.jsonl", encoding="utf-8") as handle:
        for raw in handle:
            try:
                fact = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if fact.get("kind") == "review" and (fact["body"].get("mode") or "").startswith("cumulative"):
                found.append(fact)
    return sorted(found, key=lambda f: f["ts"])


def classify(repo):
    counts = collections.Counter()
    facts = cumulatives(repo)
    for fact in facts:
        body = fact["body"]
        if body.get("span") != "full" or body.get("span_reason") in (None, "no-boundary-review"):
            continue
        base = body.get("base_reviewed") or body.get("base_commit")
        commits = set(git(repo, "rev-list", f"{base}..{body.get('head_commit')}") or [])
        earlier = [f for f in facts if f["ts"] < fact["ts"] and f["body"].get("head_commit") in commits]
        if not earlier:
            continue
        seen = set().union(*(set(f["body"].get("files_reviewed") or []) for f in earlier))
        changed = git(repo, "diff", "--name-only", earlier[-1]["body"]["head_tree"], body["head_tree"])
        read = set(body.get("files_reviewed") or [])
        if changed is None or (read and len(read - seen) / len(read) > 0.5):
            continue  # unreadable trees, and new-work repeats, which are read in full anyway
        changed = set(changed)
        counts["fix-like full-span repeats"] += 1
        for finding in body.get("findings") or []:
            if (finding.get("severity") != "blocking" or finding.get("goal") not in CORRECTNESS
                    or (finding.get("title") or "").startswith("dispatch-mismatch")):
                continue
            counts["correctness BLOCKING"] += 1
            text = json.dumps(finding)
            named = {path for path in read if path in text or os.path.basename(path) in text}
            if finding.get("failed_tests"):
                counts["  a failing test in evidence"] += 1
            elif not named:
                counts["  names no reviewed file"] += 1
            elif named & (read - seen):
                counts["  names a file never read before"] += 1
            elif named & changed:
                counts["  names a file changed since it was read"] += 1
            else:
                counts["  names only files read before and unchanged"] += 1
    return counts


def main(argv):
    pooled = collections.Counter()
    for arg in argv:
        name, _, checkout = arg.partition("=")
        counts = classify(Path(checkout).expanduser())
        pooled.update(counts)
        print(name, dict(counts))
    print("pooled")
    for key, value in pooled.items():
        print(f"  {key}: {value}")


if __name__ == "__main__":
    main(sys.argv[1:])
