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

The "before and after" block measures what the design's "Measured after it ships"
list asks, per bundle (a branch's run of boundary reviews up to its merge):

- after: a `cumulative` fact that carries `read_full`. Every plugin that writes
  the key also sorts and narrows a repeat, so the key is the era, not a date.
  A bundle is before or after when all its cumulatives agree; one that straddles
  the upgrade is counted and left out. A release batch review (`span: release`)
  rates a base's merges, not a branch, and is no bundle's.
- bundle: cumulatives joined by `bounded_from`, else by the newest earlier
  cumulative whose head is one of this one's commits since its base (the same
  link the full-span block uses), and the `verify-resolutions` passes whose
  `verifies` chain ends at one of them.
- rounds: the bundle's cumulatives and verify passes. Review minutes: their
  `duration_seconds`, and the `native.review` ledger events paired with them
  (`<checkout>/.prawduct/.governance-ledger.jsonl`).
- shape reopens and their yield: `files_shape_reopened` on a repeat, and the
  BLOCKING shape findings naming one of those files. `findings_narrowed` is what
  consolidation demoted to observations on files read before.
- escapes: commits whose subject starts `fix(<scope>)`, on the checkout's HEAD,
  dated after the bundle's last review (its last verify pass included, so a fix
  that review verified before the merge is not counted). A heuristic of this script:
  only bundles bound to a plan scope can be counted.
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


def native_minutes(repo):
    """Seconds of each paired native run, by the Critic review id it rode."""
    seconds = {}
    path = repo / ".prawduct" / ".governance-ledger.jsonl"
    if not path.is_file():
        return seconds
    with open(path, encoding="utf-8") as handle:
        for raw in handle:
            try:
                event = json.loads(raw)
            except json.JSONDecodeError:
                continue
            native = event.get("native") if isinstance(event, dict) else None
            if event.get("event") == "native.review" and isinstance(native, dict):
                seconds[native.get("critic_review_id")] = event.get("duration_seconds") or 0
    return seconds


def before_after(repo, reviews, by_id, cumulative):
    """The design's "Measured after it ships" queries, per bundle, before and after."""
    branch = [f for f in cumulative if f["body"].get("span") != "release"]
    parent = {}
    for fact in branch:
        body = fact["body"]
        if by_id.get(body.get("bounded_from")) in branch:
            parent[fact["id"]] = body["bounded_from"]
            continue
        commits = git(repo, "rev-list", f"{body.get('base_reviewed') or body.get('base_commit')}..{body.get('head_commit')}")
        heads = set(commits or ())
        earlier = [c for c in branch if c["ts"] < fact["ts"] and c["body"].get("head_commit") in heads]
        if earlier:
            parent[fact["id"]] = earlier[-1]["id"]

    def root(fact_id):
        while fact_id in parent:
            fact_id = parent[fact_id]
        return fact_id

    bundles = collections.defaultdict(list)
    for fact in branch:
        bundles[root(fact["id"])].append(fact)
    verifies = collections.defaultdict(list)
    for fact in reviews:
        if mode(fact) != "verify-resolutions":
            continue
        anchor, hops = by_id.get(fact["body"].get("verifies")), 0
        while anchor is not None and mode(anchor) == "verify-resolutions" and hops < 50:
            anchor, hops = by_id.get(anchor["body"].get("verifies")), hops + 1
        if anchor is not None and anchor in branch:
            verifies[root(anchor["id"])].append(fact)
    native = native_minutes(repo)

    eras, straddling = {"before": [], "after": []}, 0
    for key, facts in bundles.items():
        after = {"read_full" in f["body"] for f in facts}
        if len(after) > 1:
            straddling += 1
            continue
        eras["after" if after.pop() else "before"].append((facts, verifies[key]))

    print(f"  before and after (`read_full` on the fact): {len(eras['before'])} bundles before,"
          f" {len(eras['after'])} after, {straddling} straddling the upgrade (left out)")
    for era, members in eras.items():
        if not members:
            continue
        rounds = [len(c) + len(v) for c, v in members]
        boundary = [len(c) for c, _v in members]
        minutes = [sum(f["body"].get("duration_seconds") or 0 for f in c + v) / 60 for c, v in members]
        native_each = [sum(native.get(f["id"], 0) for f in c + v) / 60 for c, v in members]
        repeats = [f for c, _v in members for f in c[1:]]
        per_repeat = (sum(1 for f in repeats for x in findings(f) if x.get("severity") in ("blocking", "warning"))
                      / len(repeats)) if repeats else 0
        print(f"   {era:6} rounds/bundle median {statistics.median(rounds):g} mean {statistics.mean(rounds):.2f}"
              f" (boundary {statistics.mean(boundary):.2f}) | Critic minutes/bundle median"
              f" {statistics.median(minutes):.0f}, total {sum(minutes) / 60:.1f}h | native minutes/bundle median"
              f" {statistics.median(native_each):.0f}, total {sum(native_each) / 60:.1f}h")
        print(f"          repeats {len(repeats)}, findings/repeat {per_repeat:.2f} | BLOCKING on repeats:"
              f" correctness {count(repeats, CORRECTNESS, 'blocking')}, shape {count(repeats, SHAPE, 'blocking')},"
              f" coherent {count(repeats, COHERENT, 'blocking')}")
        if era == "after":
            reopened = [(f, set(f["body"].get("files_shape_reopened") or [])) for f in repeats]
            yielded = sum(1 for f, names in reopened for x in findings(f)
                          if names and x.get("goal") in SHAPE and x.get("severity") == "blocking"
                          and any(path.split(":")[0] in names for path in x.get("files") or []))
            print(f"          narrowed findings {sum(f['body'].get('findings_narrowed') or 0 for f in repeats)}"
                  f" | shape reopens: {sum(len(n) for _f, n in reopened)} files on"
                  f" {sum(1 for _f, n in reopened if n)} repeats, yielding {yielded} BLOCKING"
                  f" | carried files {sum(len(f['body'].get('files_carried') or []) for f in repeats)}")
        escapes, scoped = 0, 0
        for c, v in members:
            scope = next((f["body"].get("scope") for f in c if f["body"].get("scope")), None)
            if not scope:
                continue
            scoped += 1
            since = max(f["ts"] for f in c + v)
            log = git(repo, "log", f"--since={since}", "--format=%s", "HEAD") or []
            escapes += sum(1 for s in log if s.startswith(f"fix({scope})"))
        print(f"          escapes (fix commits after the last review): {escapes} in {scoped} scoped bundles")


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
        before_after(repo, reviews, by_id, cumulative)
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
