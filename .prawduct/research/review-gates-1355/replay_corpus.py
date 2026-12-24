#!/usr/bin/env python3
"""Build the corpus for the plan-review replay (#1355, the design's decision 7).

    python3 replay_corpus.py OUT_DIR NAME=/path/to/checkout [NAME=/path/to/checkout ...]

For each checkout it finds build plans first committed on or after SINCE whose
scope later had a boundary review, keeps those a plan review would apply to
(four or more chunks, committed with no code beside them, and at least 80% of
the files their reviews read changed after that commit), draws PER_REPO of them
with a fixed seed, and writes under OUT_DIR:

- trees/<id>/   the repository as it stood at the plan's first commit
                (`git archive`, so the export holds no history and no future)
- truth/<id>.json   what surfaced later: every finding the scope's reviews
                raised, the lines later added to the plan, and the lines added
                to the owner's rulings file during the build
- picked.json   the sample, with each plan's path and first commit

The exports and truth files hold the content of the repos they came from. Keep
OUT_DIR outside any repository. Read-only against every checkout.
"""
import collections
import json
import os
import random
import subprocess
import sys
from pathlib import Path

SINCE = "2026-11-12"
PER_REPO = 2
SEED = 1355
PLAN_GLOBS = (".prawduct/artifacts/build-plan-*.md", ".prawduct/artifacts/archive/build-plan-*.md")


def git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return out.stdout if out.returncode == 0 else None


def reviews(repo):
    common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    found = []
    with open(Path(common) / "prawduct" / "evidence.jsonl", encoding="utf-8") as handle:
        for raw in handle:
            try:
                fact = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if fact.get("kind") == "review":
                found.append(fact)
    return sorted(found, key=lambda f: f["ts"])


def candidates(repo, facts):
    by_scope = collections.defaultdict(list)
    for fact in facts:
        if fact["body"].get("scope"):
            by_scope[fact["body"]["scope"]].append(fact)
    log = git(repo, "log", "--all", "--diff-filter=A", "--name-only", "--format=@%H %cI", "--", *PLAN_GLOBS) or ""
    added, commit = {}, None
    for line in log.splitlines():
        if line.startswith("@"):
            commit = line[1:].split(" ")
        elif line.strip() and "/archive/" not in line:
            scope = os.path.basename(line)[len("build-plan-"):-3]
            if scope not in added or commit[1] < added[scope][1]:
                added[scope] = (commit[0], commit[1], line)
    rows = []
    for scope, (sha, when, path) in added.items():
        mine = by_scope.get(scope) or []
        if when[:10] < SINCE or not any((f["body"].get("mode") or "").startswith("cumulative") for f in mine):
            continue
        text = git(repo, "show", f"{sha}:{path}") or ""
        chunks = sum(1 for l in text.splitlines() if l.lower().startswith(("### chunk", "## chunk")))
        beside = [l for l in (git(repo, "show", "--name-only", "--format=", sha) or "").splitlines()
                  if l.strip() and not l.startswith(".prawduct/") and not l.endswith(".md")]
        bundle = set().union(*(set(f["body"].get("files_reviewed") or []) for f in mine))
        after = git(repo, "diff", "--name-only", sha, mine[-1]["body"]["head_tree"])
        if chunks < 4 or beside or after is None or not bundle:
            continue
        if len(bundle & set(after.splitlines())) / len(bundle) < 0.8:
            continue
        rows.append({"scope": scope, "sha": sha, "when": when, "path": path, "chunks": chunks})
    return sorted(rows, key=lambda r: r["scope"])


def truth(repo, row, facts):
    mine = [f for f in facts if f["body"].get("scope") == row["scope"]]
    items = []
    for fact in mine:
        for finding in fact["body"].get("findings") or []:
            if (finding.get("title") or "").startswith("dispatch-mismatch"):
                continue
            items.append({
                "id": f"F{len(items) + 1}", "review": fact["ts"][:16],
                "mode": (fact["body"].get("mode") or "").split(" ")[0], "goal": finding.get("goal"),
                "severity": finding.get("severity"), "title": finding.get("title"),
                "detail": (finding.get("recommendation") or "")[:1200],
            })
    last = [f["body"].get("head_commit") or f["body"].get("dispatch_commit") for f in mine
            if f["body"].get("head_commit") or f["body"].get("dispatch_commit")][-1]
    first = git(repo, "show", f"{row['sha']}:{row['path']}") or ""
    final = None
    for path in (row["path"], row["path"].replace("artifacts/", "artifacts/archive/")):
        for ref in (last, "HEAD"):
            final = final or git(repo, "show", f"{ref}:{path}")
    before = set(first.splitlines())
    plan_added = "\n".join(l for l in (final or "").splitlines() if l not in before)
    rulings = git(repo, "diff", row["sha"], last, "--", ".prawduct/owner-rulings.md") or ""
    rulings = "\n".join(l[1:] for l in rulings.splitlines() if l.startswith("+") and not l.startswith("+++"))
    return {"findings": items, "plan_lines_added_after_first_commit": plan_added[:12000],
            "owner_rulings_added_during_build": rulings[:9000]}


def main(argv):
    out = Path(argv[0]).expanduser()
    for sub in ("trees", "truth"):
        (out / sub).mkdir(parents=True, exist_ok=True)
    rng = random.Random(SEED)
    picked = []
    for arg in argv[1:]:
        name, _, checkout = arg.partition("=")
        repo = Path(checkout).expanduser()
        facts = reviews(repo)
        eligible = candidates(repo, facts)
        print(f"{name}: {len(eligible)} eligible plans")
        for row in rng.sample(eligible, min(PER_REPO, len(eligible))):
            row = dict(row, repo=name, id=f"P{len(picked) + 1:02d}")
            tree = out / "trees" / row["id"]
            tree.mkdir(exist_ok=True)
            archive = subprocess.Popen(["git", "-C", str(repo), "archive", row["sha"]], stdout=subprocess.PIPE)
            subprocess.run(["tar", "-x", "-C", str(tree)], stdin=archive.stdout, check=True)
            archive.wait()
            record = dict(truth(repo, row, facts), id=row["id"])
            (out / "truth" / f"{row['id']}.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
            picked.append(row)
            print(f"  {row['id']} {row['scope']} ({row['chunks']} chunks, {len(record['findings'])} later findings)")
    (out / "picked.json").write_text(json.dumps(picked, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main(sys.argv[1:])
