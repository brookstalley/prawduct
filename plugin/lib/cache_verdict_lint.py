"""The merge check for test caching — undeclared uncacheable causes on the reviewed tree.

A product whose owner turned on ``project-preferences.md``'s ``Test caching`` row
started at zero undeclared uncacheable tests (``caching_switch``: the switch turns
on only then). So every undeclared cause the runner reports on the reviewed
tree's whole-suite run is one the work brought in — or one the integration branch
drifted into, which the finding says, and which the "no pre-existing exception"
rule fixes all the same (owner rulings 2026-12-02, #1244;
``documentation/issues/1244-1276-test-caching-requirements.md``, R8-R12).

**Read, never run.** The check reads the newest whole-suite ``test-run`` fact
recorded on the reviewed tree (``evidence.newest_suite_run``, the reader
consolidate already uses) and its ``uncacheable`` causes, which the recorder kept
from the runner's report (``caching_switch.cache_verdict``). It runs no test and
no runner (the Critic's no-execution contract).

**Severity is stage-keyed by record-lint, not here.** ``test-uncacheable`` is
blocking at the merge boundary and, like every check outside
``record_lint.INNER_BLOCKING``, an observation at mid-build reviews (the owner's
#1244 ruling).

**No data is an observation, never a pass and never a blocker.** No whole-suite
run on the reviewed tree, or one without the runner's verdict (a local fallback,
a degraded run, a runner that writes none), is reported under
:data:`NO_DATA`, a name record-lint rates nothing, with its count ``None``: a
pool outage must not block every merge (owner ruling 2026-12-02).

**Off is silent.** Without the switch (or without testament) the check reads
nothing and reports a count of zero, so a product that did not opt in sees no
line in any review.
"""

from __future__ import annotations

from pathlib import Path

from . import caching_switch, evidence

#: The check's id, rated blocking in ``record_lint.SEVERITY``.
CHECK = "test-uncacheable"

#: What an unchecked entry is filed under: deliberately not a rated check, so
#: "could not check" reaches the review as an observation at every stage.
NO_DATA = "test-uncacheable-data"

CHECKS = (CHECK,)


def _detail(cause: dict) -> str:
    tests = [t for t in cause.get("tests") or [] if isinstance(t, str)]
    count = cause.get("count") if isinstance(cause.get("count"), int) else len(tests)
    example = f", e.g. {', '.join(tests[:3])}" if tests else ""
    return (
        f"{cause['kind']} at {cause['site']} ({cause['scope']}-wide) keeps {count} test(s) "
        f"from the cache{example}, and nobody declared it. Fix it by the pattern in "
        "prawduct's docs/test-determinism.md at that site, or declare it in the runner when "
        "the read is the test's subject. The runner saw it on this tree's whole-suite run; "
        "it may predate this change if the base branch drifted."
    )


def check(project_dir: Path, head_tree: str) -> "tuple[list[dict], list[str], set[str]]":
    """``(findings, unchecked, no_answer)``, record-lint's arm shape, for the
    reviewed tree ``head_tree``."""
    if not caching_switch.is_on(project_dir):
        return [], [], set()
    store = evidence.read_facts(project_dir)
    run, why = evidence.newest_suite_run(store, head_tree)
    if run is None:
        return [], [
            f"{NO_DATA} unchecked — {why}, so this review could not check for undeclared "
            "uncacheable tests; record the whole suite on this tree to check it"
        ], {CHECK}
    body = run.get("body") or {}
    if body.get("cache_judged") is not True:
        return [], [
            f"{NO_DATA} unchecked — the whole-suite run on this tree carries no cache "
            "verdict (the runner wrote none, the run fell back to this machine, or it "
            "reported itself degraded), so this review could not check for undeclared "
            "uncacheable tests"
        ], {CHECK}
    findings: list[dict] = []
    unchecked: list[str] = []
    for cause in body.get("uncacheable") or []:
        if not (isinstance(cause, dict) and all(isinstance(cause.get(k), str) for k in ("kind", "site", "scope"))):
            continue
        path = cause["site"].split(":", 1)[0]
        findings.append({"check": CHECK, "path": path, "line": None, "detail": _detail(cause)})
    left_out = sum(
        body.get(k) for k in ("causes_left_out", "values_dropped")
        if isinstance(body.get(k), int) and not isinstance(body.get(k), bool)
    )
    if left_out:
        unchecked.append(
            f"{NO_DATA} unchecked — {left_out} further cause(s) the recorder did not keep "
            "(past its cap, or failing its token check); fix the ones shown, then record the "
            "suite again to see the rest"
        )
        return findings, unchecked, {CHECK}
    return findings, unchecked, set()


def merge_static(findings: list[dict], static_checks: "tuple[str, ...]") -> list[dict]:
    """One finding per site (R11): where the static detector reports a site in a
    file this check also names, the static finding folds into this one, whose
    detail then names both sources. The measured finding stays, because the
    runner saw the cause on the tree under review."""
    measured_paths = {f["path"] for f in findings if f.get("check") == CHECK}
    if not measured_paths:
        return findings
    folded: dict[str, list[str]] = {}
    kept: list[dict] = []
    for finding in findings:
        if finding.get("check") in static_checks and finding.get("path") in measured_paths:
            where = f" line {finding['line']}" if finding.get("line") else ""
            folded.setdefault(finding["path"], []).append(f"{finding['check']}{where}")
            continue
        kept.append(finding)
    for finding in kept:
        if finding.get("check") == CHECK and finding["path"] in folded:
            finding["detail"] += (
                " The static detector reads the same file: " + ", ".join(folded[finding["path"]]) + "."
            )
    return kept
