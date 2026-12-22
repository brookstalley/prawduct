"""The merge check for test caching — undeclared uncacheable causes on the reviewed tree.

A product whose owner turned on ``project-preferences.md``'s ``Test caching`` row
started at zero undeclared uncacheable tests (``caching_switch``: the switch turns
on only then). So every undeclared cause the runner reports on the reviewed
tree's whole-suite run is almost always one the work brought in — or one the
integration branch drifted into, which the finding says, and which the owner's zero
tolerance blocks all the same (owner rulings 2026-12-02, #1244;
``documentation/issues/1244-1276-test-caching-requirements.md``, R8-R12).

**Read, never run.** The check reads the newest whole-suite ``test-run`` fact
recorded on the reviewed tree that carries a cache verdict (:func:`judged_run`) and its ``uncacheable`` causes, which the recorder kept
from the runner's report (``caching_switch.cache_verdict``). It runs no test and
no runner (the Critic's no-execution contract).

**Why ``test-run`` and not the per-command facts.** The verdict is the whole
suite's, and a whole record still writes its ``test-run`` fact beside its
``test-command-run`` facts, so the verdict lives there. A record of one command
(``--command``) or a narrow rerun writes no ``test-run`` fact and keeps no
verdict: a tree recorded only command by command reads as unchecked, an
observation, never a pass.

**Severity is stage-keyed by record-lint, not here.** ``test-uncacheable`` is
blocking at the merge boundary and, like every check outside
``record_lint.INNER_BLOCKING``, an observation at mid-build reviews (the owner's
#1244 ruling).

**No data is an observation, never a pass and never a blocker.** No whole-suite
run on the reviewed tree that carries the runner's verdict (a local fallback, a
degraded run, a runner that writes none) is an ``unchecked`` entry, which
record-lint rates an observation at every stage, with the count ``None``: a pool
outage must not block every merge (owner ruling 2026-12-02). The PR says so too
(:func:`could_not_check`, read by ``check-pr-hygiene``).

**Measured and static findings both appear.** The static detector names a site
by file and line, the runner by file and function, and no sound match between
them exists without parsing; folding by file swallowed unrelated findings. So
R11's one-finding-per-site is not done here (a recorded departure, wave B plan).

**Off is silent.** Without the switch (or without testament) the check reads
nothing and reports a count of zero, so a product that did not opt in sees no
line in any review.
"""

from __future__ import annotations

from pathlib import Path

from . import caching_switch, evidence

#: The check's id, rated blocking in ``record_lint.SEVERITY``. Its
#: could-not-check entries start ``test-uncacheable unchecked``, a shape
#: ``record_lint._UNCHECKED_SHAPES`` rates an observation at every stage.
CHECK = "test-uncacheable"
UNCHECKED_PREFIX = f"{CHECK} unchecked"

CHECKS = (CHECK,)


def judged_run(store: dict, tree: str) -> "tuple[dict | None, str]":
    """The newest whole-suite run on ``tree`` that carries the runner's cache
    verdict, or ``(None, why)``. A newer run with no verdict (a local fallback, a
    degraded run) does not hide an older judged one on the same tree: if it did,
    recording any verdict-less run would clear a blocking result unfixed."""
    if store.get("status") == "error":
        return None, f"the evidence store is unreadable ({store.get('reason')})"
    if any(entry.get("kind") == "test-run" for entry in store.get("schema_ahead") or []):
        return None, "a newer plugin recorded a test run this reader cannot see"
    runs = [
        fact for fact in evidence.facts_of_kind(store, "test-run")
        if isinstance(fact.get("body"), dict) and fact["body"].get("narrowed") is not True
        and fact["body"].get("tree") == tree
    ]
    if not runs:
        return None, f"no whole-suite test run is recorded on tree {tree[:12]}"
    for fact in reversed(runs):  # store order is append order
        if fact["body"].get("cache_judged") is True:
            return fact, ""
    return None, (
        "no whole-suite run on this tree carries a cache verdict (the runner wrote none, "
        "the run fell back to this machine, or it reported itself degraded)"
    )


def _detail(cause: dict) -> str:
    tests = [t for t in cause.get("tests") or [] if isinstance(t, str) and caching_switch.TEST_ID_RE.fullmatch(t)]
    count = cause.get("count") if isinstance(cause.get("count"), int) else len(tests)
    example = f", e.g. {', '.join(tests[:3])}" if tests else ""
    return (
        f"{cause['kind']} at {cause['site']} ({cause['scope']}-wide) keeps {count} test(s) "
        f"from the cache{example}, and nobody declared it. Fix it by the pattern in "
        "prawduct's docs/test-determinism.md at that site, or declare it in the runner when "
        "the read is the test's subject. The runner saw it on this tree's whole-suite run; "
        "it may predate this change if the base branch drifted."
    )


def _count(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def could_not_check(project_dir: Path, tree: str) -> "str | None":
    """Why the merge check could not check all of ``tree`` — no verdict at all, or
    part of it (unjudged tests, causes past the cap, refused values) — or ``None``
    when it checked everything (or the switch is off). ``check-pr-hygiene`` carries it into the PR
    description, so a PR says when the check did not run (owner ruling 2026-12-02)."""
    if not caching_switch.is_on(project_dir):
        return None
    _findings, unchecked, _no_answer = check(project_dir, tree)
    # Each line the review rates as not checked, the whole check or a part of it.
    reasons = [line.split(" — ", 1)[1] if " — " in line else line for line in unchecked]
    return "; ".join(reasons) or None


def check(project_dir: Path, head_tree: str) -> "tuple[list[dict], list[str], set[str]]":
    """``(findings, unchecked, no_answer)``, record-lint's arm shape, for the
    reviewed tree ``head_tree``."""
    if not caching_switch.is_on(project_dir):
        return [], [], set()
    run, why = judged_run(evidence.read_facts(project_dir), head_tree)
    if run is None:
        return [], [
            f"{UNCHECKED_PREFIX} — {why}, so this review could not check for undeclared "
            "uncacheable tests; record the whole suite on this tree with the runner's verdict "
            "to check it"
        ], {CHECK}
    body = run["body"]
    findings: list[dict] = []
    malformed = 0
    from . import testament_cache_probes  # noqa: PLC0415 — the shared token check

    for cause in body.get("uncacheable") or []:
        # Checked again on the way out: a fact recorded before the check was
        # tightened may hold a token it would refuse today.
        if not (isinstance(cause, dict) and testament_cache_probes.checked_cause(
                cause.get("kind"), cause.get("site"), cause.get("scope"))):
            malformed += 1
            continue
        path = cause["site"].split(":", 1)[0]
        findings.append({"check": CHECK, "path": path, "line": None, "detail": _detail(cause)})
    past_cap = _count(body.get("causes_left_out")) + _count(body.get("uncacheable_left_out"))
    refused = _count(body.get("values_dropped"))
    unchecked: list[str] = []
    if past_cap:
        unchecked.append(
            f"{UNCHECKED_PREFIX} — {past_cap} further cause(s) past the recorder's cap: fix the "
            "causes shown, then record the suite again to see the rest"
        )
    if refused or malformed:
        # Recording the same report again refuses the same values, so no remedy
        # is offered here: the runner's report is what has to change.
        parts = []
        if refused:
            parts.append(f"{refused} property value(s) its checks refused (a token, or an id naming no test)")
        if malformed:
            parts.append(f"{malformed} stored cause(s) it cannot read")
        unchecked.append(f"{UNCHECKED_PREFIX} — " + "; ".join(parts) + " in the runner's report")
    unjudged = _count(body.get("unjudged"))
    if unjudged:
        named = [t for t in body.get("unjudged_tests") or [] if isinstance(t, str)
                 and caching_switch.TEST_ID_RE.fullmatch(t)]
        # Its own line: the runner leaves these unjudged by design (a secrets-marker
        # suite run locally), so recording again would say the same thing.
        unchecked.append(
            f"{UNCHECKED_PREFIX} — {unjudged} test(s) the runner did not judge"
            + (f" (e.g. {', '.join(named[:3])})" if named else "")
            + ", so nothing says whether they can be cached"
        )
    return findings, unchecked, ({CHECK} if unchecked else set())
