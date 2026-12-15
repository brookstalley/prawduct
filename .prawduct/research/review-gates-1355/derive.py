#!/usr/bin/env python3
"""Re-derive the review-gates (#1355) evidence from one or more evidence stores.

    python3 derive.py NAME=/path/to/checkout [NAME=/path/to/checkout ...]

Reads `<git-common-dir>/prawduct/evidence.jsonl` of each checkout, read-only, and
prints one block per repo plus pooled totals. Populations, stated once:

- window: from the repo's first `cumulative` fact that carries a `span` key. A
  fact without the key predates bounded repeats and cannot say whether it was a
  repeat; counting those as repeats is the error this script exists to prevent.
- first: `span: full` with `span_reason: no-boundary-review`.
- bounded repeat: `span: bounded`.
- full-span repeat: `span: full` with any other reason (base moved, a blocker on
  the path, HEAD already reviewed).
- a finding titled `dispatch-mismatch` is a reviewer reporting that nothing was
  reviewed, and is excluded everywhere.
- already read: a file in the `files_reviewed` of an earlier boundary review of
  the same bundle (a bounded repeat's `bounded_from` chain; a full-span repeat's
  earlier cumulatives on its own commits since the base).
- new work: a repeat where more than half its `files_reviewed` were never read.
  This is a heuristic of this script, not a predicate the framework has.
"""
import collections
import json
import statistics
import subprocess
import sys
from pathlib import Path

SHAPE = ("Decisions Were Deliberate", "The System Can Be Understood", "The Design Is Sound")
CORRECTNESS = ("Nothing Is Broken", "Nothing Is Missing", "Nothing Is Unintended")
COHERENT = ("Everything Is Coherent",)


def git(repo, *args):
    out = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True)
    return out.stdout.split("\n") if out.returncode == 0 else None


def findings(fact):
    return [x for x in (fact["body"].get("findings") or [])
            if not (x.get("title") or "").startswith("dispatch-mismatch")]


def count(facts, goals, severity):
    return sum(1 for f in facts for x in findings(f)
               if x.get("goal") in goals and x.get("severity") == severity)


def runs_with(facts, goals, severity):
    return sum(1 for f in facts
               if any(x.get("goal") in goals and x.get("severity") == severity for x in findings(f)))


def files(fact):
    return set(fact["body"].get("files_reviewed") or [])


def mode(fact):
    return (fact["body"].get("mode") or "").split(" ")[0]


def line(label, facts):
    n = len(facts)
    if not n:
        return f"  {label:34} n=0"
    per = lambda goals: (count(facts, goals, "blocking") + count(facts, goals, "warning")) / n
    return (f"  {label:34} n={n:3}  files/run median {statistics.median(len(files(f)) for f in facts):g}"
            f" | shape findings/run {per(SHAPE):.2f} (Decisions {per(SHAPE[:1]):.2f}, Understood {per(SHAPE[1:2]):.2f},"
            f" Design {per(SHAPE[2:]):.2f}) | shape BLOCKING {count(facts, SHAPE, 'blocking')} in"
            f" {runs_with(facts, SHAPE, 'blocking')} runs | correctness BLOCKING {count(facts, CORRECTNESS, 'blocking')}"
            f" in {runs_with(facts, CORRECTNESS, 'blocking')} runs | coherent BLOCKING {count(facts, COHERENT, 'blocking')}"
            f" | no plan scope {sum(1 for f in facts if not f['body'].get('scope'))}")


def main(argv):
    pooled = collections.defaultdict(list)
    for arg in argv:
        name, _, checkout = arg.partition("=")
        repo = Path(checkout).expanduser()
        common = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
        store = Path(common[0]) / "prawduct" / "evidence.jsonl"
        reviews = []
        with open(store, encoding="utf-8") as handle:
            for raw in handle:
                try:
                    fact = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if fact.get("kind") == "review":
                    reviews.append(fact)
        reviews.sort(key=lambda f: f["ts"])
        by_id = {f["id"]: f for f in reviews}
        cumulative = [f for f in reviews if mode(f) == "cumulative"]
        spanned = [f for f in cumulative if "span" in f["body"]]
        if not spanned:
            print(f"\n## {name}: no cumulative carries `span`")
            continue
        start = spanned[0]["ts"]
        window = [f for f in reviews if f["ts"] >= start]
        no_span = [f for f in cumulative if f["ts"] >= start and "span" not in f["body"]]
        full = [f for f in spanned if f["body"]["span"] == "full"]
        first = [f for f in full if f["body"].get("span_reason") == "no-boundary-review"]
        full_repeat = [f for f in full if f["body"].get("span_reason") != "no-boundary-review"]
        bounded = [f for f in spanned if f["body"]["span"] == "bounded"]

        def chain_seen(fact):
            seen, parent = set(), by_id.get(fact["body"].get("bounded_from"))
            while parent is not None:
                seen |= files(parent)
                parent = by_id.get(parent["body"].get("bounded_from"))
            return seen

        fix_like, new_work = [], []
        for fact in bounded:
            mine = files(fact)
            never = mine - chain_seen(fact)
            (new_work if mine and len(never) / len(mine) > 0.5 else fix_like).append(fact)

        # Full-span repeats: what share of what they re-read had already been read?
        linked, unlinked = [], 0
        tally = collections.Counter()
        fr_fix, fr_new = [], []
        for fact in full_repeat:
            body = fact["body"]
            commits = git(repo, "rev-list", f"{body.get('base_reviewed') or body.get('base_commit')}..{body.get('head_commit')}")
            earlier = [c for c in cumulative if c["ts"] < fact["ts"] and commits
                       and c["body"].get("head_commit") in set(commits) and c["id"] != fact["id"]]
            if not earlier:
                unlinked += 1
                continue
            seen = set().union(*(files(c) for c in earlier))
            changed = git(repo, "diff", "--name-only", earlier[-1]["body"]["head_tree"], body["head_tree"])
            if changed is None:
                unlinked += 1
                continue
            mine, changed = files(fact), set(changed)
            never = mine - seen
            tally["files"] += len(mine)
            tally["never read"] += len(never)
            tally["read before, changed since"] += len((mine & seen) & changed)
            tally["read before, unchanged"] += len((mine & seen) - changed)
            linked.append(fact)
            (fr_new if mine and len(never) / len(mine) > 0.5 else fr_fix).append(fact)

        print(f"\n## {name}: {start[:10]} to {reviews[-1]['ts'][:10]}, {len(window)} reviews"
              f" ({len(no_span)} cumulatives in the window carry no `span` and are left out)")
        print(line("first boundary review", first))
        print(line("bounded repeat, fix-like", fix_like))
        print(line("bounded repeat, new work", new_work))
        print(f"  full-span repeats: {len(full_repeat)}"
              f" {dict(collections.Counter(f['body'].get('span_reason') for f in full_repeat))};"
              f" linked to an earlier boundary review of the same commits: {len(linked)} (unlinked {unlinked})")
        if linked:
            total = tally["files"] or 1
            print("   of the files they read: " + ", ".join(
                f"{k} {100 * tally[k] / total:.0f}%" for k in ("read before, unchanged", "read before, changed since", "never read")))
            print(line("full-span repeat, fix-like", fr_fix))
            print(line("full-span repeat, new work", fr_new))
        seconds, runs, each = collections.Counter(), collections.Counter(), collections.defaultdict(list)
        for fact in window:
            body = fact["body"]
            key = mode(fact)
            if key == "cumulative":
                key = ("first" if fact in first else "bounded repeat" if fact in bounded
                       else "full-span repeat" if fact in full_repeat else "cumulative, other")
            seconds[key] += body.get("duration_seconds") or 0
            runs[key] += 1
            each[key].append(body.get("duration_seconds") or 0)
        total = sum(seconds.values()) or 1
        print("  recorded review hours: " + "; ".join(
            f"{k} {runs[k]} runs {seconds[k] / 3600:.1f}h {100 * seconds[k] / total:.0f}% (median {statistics.median(each[k]) / 60:.0f} min)"
            for k in sorted(runs))
            + f"; total {total / 3600:.1f}h")
        verify = [f for f in window if mode(f) == "verify-resolutions"]
        if verify:
            hit = sum(1 for f in verify if any(x.get("severity") == "blocking" for x in findings(f)))
            print(f"  verify passes: {len(verify)}, returning a BLOCKING: {hit} ({100 * hit / len(verify):.0f}%)")
        chunks = collections.Counter(min(len(f["body"].get("chunks") or []), 4) for f in first)
        print(f"  first boundary reviews recording 4+ chunks: {chunks[4]} of {len(first)};"
              f" bound to a plan scope: {sum(1 for f in first if f['body'].get('scope'))}")
        depth = {}

        def round_of(fact):
            if fact["id"] not in depth:
                parent = by_id.get(fact["body"].get("bounded_from"))
                depth[fact["id"]] = 1 if parent is None else round_of(parent) + 1
            return depth[fact["id"]]

        rounds = collections.defaultdict(list)
        for fact in first + bounded:
            rounds[round_of(fact)].append(sum(1 for x in findings(fact) if x.get("severity") in ("blocking", "warning")))
        print("  findings per cumulative by round (runs, mean): "
              + ", ".join(f"{k}: ({len(v)}, {sum(v) / len(v):.2f})" for k, v in sorted(rounds.items())))
        for key, value in (("first", first), ("fix_like", fix_like), ("new_work", new_work),
                           ("fr_fix", fr_fix), ("fr_new", fr_new), ("verify", verify)):
            pooled[key] += value
    if len(argv) > 1:
        print("\n## pooled")
        for label, key in (("first boundary review", "first"), ("bounded repeat, fix-like", "fix_like"),
                           ("bounded repeat, new work", "new_work"), ("full-span repeat, fix-like", "fr_fix"),
                           ("full-span repeat, new work", "fr_new")):
            print(line(label, pooled[key]))


if __name__ == "__main__":
    main(sys.argv[1:])
