"""The `Test caching` switch — one ``project-preferences.md`` row, unset reading off.

A product that opts in stays at zero undeclared uncacheable tests: the agent is
told while it writes tests (the session-briefing line here, pointing at
``docs/test-determinism.md`` § Cacheable tests), and the merge boundary blocks
one that slips through. A product that does not opt in sees nothing new (owner
rulings 2026-12-02; ``documentation/issues/1244-1276-test-caching-requirements.md``),
except the cache share below.

**Off is silent.** The session briefing and the recorder ask first whether the
repo runs its tests on testament (a ``.testament.toml`` at its root); without one
they read nothing else and say nothing. With one, the row is read, which is the
only way to know it is unset, and an unset row says nothing. Only
``prawduct-hook test-caching``, which a person runs, reports the row as written
everywhere. A product without the row reads it as off. One reader here is outside the switch
on purpose: :func:`cache_share` and :func:`share_clause`, what the runner's cache
served of a run, which the recorder prints and keeps whatever the row says (owner
ruling 2026-12-09): it reports what a run did and blocks nothing, and a product
whose runner writes no counts gets nothing from it.

**It turns on only at zero.** :func:`status` answers doctor's question — may the
owner be offered the switch now? — from testament's own per-suite snapshot
(``testament_cache_probes.undeclared_by_suite``), so an opted-in product starts
with nothing undeclared, and an undeclared cause the boundary later meets is
almost always one the work brought in; one the base branch drifted into blocks
too.

The row is the owner's decision: doctor offers it (its *Test caching* check) and
writes it only on the owner's yes; onboard only mentions it.
"""

from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import unquote
from typing import NamedTuple

from . import core

#: ``core.TESTAMENT_MANIFEST``, the one home of the name.
MANIFEST = core.TESTAMENT_MANIFEST

#: The ``project-preferences.md`` label. One home: the template row, the doctor
#: and onboard offers, and every reader below name the switch by it.
LABEL = "Test caching"

#: What the briefing says when the switch is on. The step itself lives in the
#: guide, read on demand, so a product without the switch carries none of it.
BRIEFING_LINE = (
    "Test caching: on — on each run of tests you write or change, read each test's "
    "cache note (`testament run --json`, `report.items[].cache`) and fix or declare "
    "every undeclared uncacheable cause before you move on (prawduct's "
    "docs/test-determinism.md § Cacheable tests)"
)

READY = "ready"
NOT_READY = "not-ready"
UNKNOWN = "could-not-tell"
NOT_USED = "not-testament"


class Status(NamedTuple):
    """The switch, and whether it may be turned on now."""

    switch: str  # "on" | "off" | "unset" | "unreadable"
    readiness: str  # READY | NOT_READY | UNKNOWN | NOT_USED
    detail: str  # per-suite counts, or why it could not tell


def uses_testament(project_dir: Path) -> bool:
    return (project_dir / MANIFEST).is_file()


def switch(project_dir: Path) -> str:
    """``on``, ``off``, ``unset``, ``unreadable``, or ``other`` (a value neither
    ``on`` nor ``off``). Only ``on`` turns anything on; ``off`` ends doctor's offer."""
    row = core.read_preference_row(project_dir, LABEL)
    if row.state == "present" and row.value:
        return row.value if row.value in ("on", "off") else "other"
    return "unreadable" if row.state == "unreadable" else "unset"


def is_on(project_dir: Path) -> bool:
    """The switch is on — asked only where testament runs the tests (R3)."""
    return uses_testament(project_dir) and switch(project_dir) == "on"


def briefing_line(project_dir: Path) -> "str | None":
    return BRIEFING_LINE if is_on(project_dir) else None


#: The report contract's names (``docs/test-report-contract.md`` § Cache verdict),
#: all in a ``<testsuite>``'s ``<properties>`` (xunit2 allows none in a
#: ``<testcase>``): the suite was judged; one ``uncacheable`` per undeclared
#: cause, ``ID KIND SITE SCOPE``; one ``cache.unjudged`` per test in a judged
#: suite that nobody judged. Tokens are percent-encoded UTF-8, ``-`` is empty.
UNCACHEABLE_PROPERTY = "uncacheable"
JUDGED_PROPERTY = "cache.judged"
UNJUDGED_PROPERTY = "cache.unjudged"
#: What a judged suite's run cost and what the cache saved (testament writes them from v0.103.0):
#: ``cache.served`` and ``cache.ran`` count the results served from the cache and those that ran;
#: ``time.served`` is the recorded test time of the served results, in seconds. ``time.ran`` is
#: not read: tests run on the runner's client count in ``cache.ran`` but not in it, so the two
#: never make a ratio.
SERVED_PROPERTY = "cache.served"
RAN_PROPERTY = "cache.ran"
TIME_SERVED_PROPERTY = "time.served"

#: Causes kept per run, and test ids kept per cause. A product that turned the
#: switch on is at zero, so a run over these caps is broken, and the count of
#: what was left out is kept beside them.
CAUSES_KEPT = 50
TESTS_KEPT = 5

#: What a test id, the product's own text, may look like to reach a governance surface:
#: one printable line, bounded, with no backtick to close the code span it is shown in
#: (``fullmatch``). The cache verdict and the flaky-test advisory share it.
TEST_ID_RE = re.compile(r"[^\x00-\x1f\x7f`]{1,300}")


def _properties(element) -> "list[tuple[str, str]]":
    """``(name, value)`` of an element's own ``<properties>``, not a child's."""
    holder = element.find("properties")
    if holder is None:
        return []
    return [
        (prop.get("name") or "", prop.get("value") or "")
        for prop in holder.findall("property")
    ]


def _token(raw: str) -> "str | None":
    """One contract token decoded: ``-`` is empty, otherwise percent-encoded
    UTF-8. ``None`` when the bytes are not UTF-8."""
    if raw == "-":
        return ""
    try:
        return unquote(raw, encoding="utf-8", errors="strict")
    except UnicodeDecodeError:
        return None


def _leaf_suites(roots: list) -> "list[tuple[object, bool]]":
    """Each ``<testsuite>`` in parsed JUnit ``roots`` that holds a ``<testcase>``, with whether it
    is judged: ``cache.judged`` true on it, or on a suite or root above it. A report is judged only
    when every one of these is, the rule both the cache verdict and the cache share apply."""
    leaves: "list[tuple[object, bool]]" = []

    def walk(element, inherited: bool) -> None:
        here = inherited or any(
            n == JUDGED_PROPERTY and v.strip().lower() == "true" for n, v in _properties(element)
        )
        if element.tag == "testsuite" and element.find("testcase") is not None:
            leaves.append((element, here))
        for child in element.findall("testsuite"):
            walk(child, here)

    for root in roots:
        walk(root, False)
    return leaves


#: The contract's spellings: a count is ASCII digits, a time ASCII digits with an optional
#: fraction. Anything else (a sign, ``1_000``, a non-ASCII digit, an exponent) is no data.
_INTEGER = re.compile(r"[0-9]+")
_DECIMAL = re.compile(r"[0-9]+(?:\.[0-9]+)?")


def _one_number(element, name: str, pattern: "re.Pattern", kind):
    """The one ``name`` property of ``element``, spelled as ``pattern`` fully matches, as
    ``kind``; ``None`` when it is absent, repeated, or spelled any other way."""
    values = [v.strip() for n, v in _properties(element) if n == name]
    if len(values) != 1 or not pattern.fullmatch(values[0]):
        return None
    return kind(values[0])


def cache_share(root) -> "dict | None":
    """How much of one report (one declared command's run) the runner's cache served:
    ``{"cache_served", "cache_ran"}``, plus ``cache_time_served_seconds`` when every judged
    suite says how much test time it saved. ``None`` unless every suite holding tests is judged
    and carries both counts: a runner older than the counts, a run that fell back to the local
    machine, or a report from another runner has no data, which is never a share of zero.

    The counts are read from each suite holding tests, where the runner writes them beside
    ``cache.judged``; a judged marker inherited from a parent suite does not carry its counts
    down, so such a suite without its own counts is no data."""
    leaves = _leaf_suites([root])
    if not leaves or not all(judged for _suite, judged in leaves):
        return None
    served = ran = 0
    time_served: "float | None" = 0.0
    for suite, _judged in leaves:
        s = _one_number(suite, SERVED_PROPERTY, _INTEGER, int)
        r = _one_number(suite, RAN_PROPERTY, _INTEGER, int)
        if s is None or r is None:
            return None
        served, ran = served + s, ran + r
        t = _one_number(suite, TIME_SERVED_PROPERTY, _DECIMAL, float)
        time_served = None if t is None or time_served is None else time_served + t
    share: dict = {"cache_served": served, "cache_ran": ran}
    if time_served is not None:
        share["cache_time_served_seconds"] = round(time_served, 3)
    return share


def _seconds_text(seconds: float) -> str:
    tenths = round(seconds, 1)
    return f"{tenths:.1f} s" if tenths < 10 else f"{int(seconds + 0.5):,} s"


def share_clause(roots: list, *, degraded: bool = False) -> str:
    """The cache clause a recorded line carries beside its counts, over a record's parsed JUnit
    ``roots`` (one per declared command): ``" (83% from cache, saved 61 s of test time)"``, or
    ``""`` when no report has a :func:`cache_share`. A report holding no tests is left out.
    When only some reports have a share, it is over the tests the runner judged and the clause
    says so rather than passing it off as the whole run's (owner ruling 2026-12-09). A degraded
    run did not cover what its counts imply, so it carries no share, as it keeps no verdict."""
    if degraded:
        return ""
    shares = [cache_share(root) for root in roots if _leaf_suites([root])]
    judged = [s for s in shares if s]
    served = sum(s["cache_served"] for s in judged)
    total = served + sum(s["cache_ran"] for s in judged)
    if not total:
        return ""
    percent = served * 100 // total
    share = "<1%" if served and not percent else f"{percent}%"
    times = [s.get("cache_time_served_seconds") for s in judged]
    saved = (
        f", saved {_seconds_text(sum(times))} of test time"
        if all(t is not None for t in times)
        else ""
    )
    if len(judged) == len(shares):
        return f" ({share} from cache{saved})"
    return f" ({share} of the {total:,} tests the runner judged came from cache{saved})"


def cache_verdict(roots: list, case_id) -> "dict | None":
    """The runner's cache verdict in parsed JUnit ``roots``, for the run's
    ``test-run`` fact: ``{"cache_judged": True, "uncacheable": [...]}``, or
    ``None`` unless every suite holding tests carries ``cache.judged``, itself or
    on a suite or root above it (a run that fell back to the local machine, or a
    runner that writes no verdict) — "no data", which the merge check reports as
    could-not-check, never as zero.

    Each cause is ``{kind, site, scope, count, tests}``, grouped by its three
    tokens, ``tests`` the first :data:`TESTS_KEPT` ids. A cause joins its test by
    ``ID``, which must name a ``<testcase>`` in the reports (``case_id``, as the
    recorder names failures); one that names none, or whose tokens fail the
    shared check, is dropped and counted (``values_dropped``), never stored: the
    store is read into reviewer context. Tests a judged suite lists as unjudged
    join the report the same way (one that will not decode, is empty or names no
    test is dropped and counted), are counted once each (``unjudged``) with their
    first ids, and the merge check reports the run as partly unchecked."""
    from . import testament_cache_probes  # noqa: PLC0415 — lazy, as in status()

    def props(element, name: str) -> "list[str]":
        return [v for n, v in _properties(element) if n == name]

    leaves = _leaf_suites(roots)
    if not (leaves and all(judged for _suite, judged in leaves)):
        return None
    known: set = set()
    values: "list[str]" = []
    unjudged_values: "list[str]" = []

    def walk(element) -> None:
        values.extend(props(element, UNCACHEABLE_PROPERTY))
        unjudged_values.extend(props(element, UNJUDGED_PROPERTY))
        for case in element.findall("testcase"):
            known.add(case_id(case))
        for child in element.findall("testsuite"):
            walk(child)

    for root in roots:
        walk(root)
    groups: dict = {}
    values_dropped = 0
    for value in values:
        raw = value.strip().split(" ")
        parts = [_token(t) for t in raw] if len(raw) == 4 else []
        if len(parts) != 4 or None in parts:
            values_dropped += 1
            continue
        test, kind, site, scope = parts
        if test not in known or not testament_cache_probes.checked_cause(kind, site, scope):
            values_dropped += 1
            continue
        entry = groups.setdefault((kind, site, scope), {"count": 0, "tests": []})
        entry["count"] += 1
        # A test id is the product's own text, read into reviewer context: one
        # line, bounded, or it is not kept.
        if len(entry["tests"]) < TESTS_KEPT and TEST_ID_RE.fullmatch(test):
            entry["tests"].append(test)
    causes = [
        {"kind": k, "site": s_, "scope": sc, "count": e["count"], "tests": e["tests"]}
        for (k, s_, sc), e in sorted(groups.items(), key=lambda kv: (-kv[1]["count"], kv[0]))
    ]
    out: dict = {"cache_judged": True, "uncacheable": causes[:CAUSES_KEPT]}
    if len(causes) > CAUSES_KEPT:
        out["causes_left_out"] = len(causes) - CAUSES_KEPT  # causes past the cap
    # Unjudged ids join the report's tests as causes do: one that will not
    # decode, is empty, or names no test is dropped and counted, never kept.
    unjudged: list[str] = []
    for value in unjudged_values:
        test = _token(value.strip())
        if not test or test not in known:
            values_dropped += 1
        elif test not in unjudged:
            unjudged.append(test)
    if values_dropped:
        out["values_dropped"] = values_dropped
    if unjudged:
        out["unjudged"] = len(unjudged)
        out["unjudged_tests"] = [t for t in unjudged if TEST_ID_RE.fullmatch(t)][:TESTS_KEPT]
    return out


def status(project_dir: Path) -> Status:
    if not uses_testament(project_dir):
        return Status(switch(project_dir), NOT_USED, "no .testament.toml: testament does not run these tests")
    # Lazy: the briefing reads this module on every session start, and the probe
    # module drags in the advisory store.
    from . import testament_cache_probes  # noqa: PLC0415

    state = switch(project_dir)
    counts, why = testament_cache_probes.undeclared_by_suite(project_dir)
    if counts is None:
        return Status(state, UNKNOWN, why)
    detail = ", ".join(f"suite `{suite}`: {n}" for suite, n in sorted(counts.items()))
    if any(counts.values()):
        return Status(state, NOT_READY, detail)
    return Status(state, READY, detail)


def status_cmd(project_dir: Path, argv: "list[str]") -> int:
    """``prawduct-hook test-caching`` — the switch, and whether it may be turned on.

    Exit 0 ready (every suite at zero undeclared), 1 not ready (the counts, and
    the janitor's sweep), 3 could not tell or testament not used. Read-only."""
    current = status(project_dir)
    print(f"test caching: switch {current.switch}")
    if current.readiness == NOT_USED:
        print(f"  {current.detail} — the switch does not apply")
        return 3
    if current.readiness == UNKNOWN:
        print(f"  could not tell whether every suite is at zero undeclared: {current.detail}")
        return 3
    if current.readiness == NOT_READY:
        print(
            f"  not ready — undeclared uncacheable tests per suite: {current.detail}. The "
            "switch turns on only at zero; the janitor's test sweep (/prawduct:janitor "
            "scope=tests) works them through."
        )
        return 1
    print(f"  ready — no undeclared uncacheable tests ({current.detail})")
    return 0
