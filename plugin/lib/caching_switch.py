"""The `Test caching` switch — one ``project-preferences.md`` row, unset reading off.

A product that opts in stays at zero undeclared uncacheable tests: the agent is
told while it writes tests (the session-briefing line here, pointing at
``docs/test-determinism.md`` § Cacheable tests), and the merge boundary blocks
one that slips through. A product that does not opt in sees nothing new (owner
rulings 2026-12-02; ``documentation/issues/1244-1276-test-caching-requirements.md``).

**Off is silent.** Every reader asks first whether the repo runs its tests on
testament (a ``.testament.toml`` at its root); without one it reads nothing else
and says nothing. With one, the row is read, which is the only way to know it is
unset, and an unset row says nothing. A product without the row reads it as off.

**It turns on only at zero.** :func:`status` answers the doctor's and onboard's
question — may the owner be offered the switch now? — from testament's own
per-suite snapshot (``testament_cache_probes.undeclared_by_suite``), so an
opted-in product starts with nothing undeclared and every undeclared cause the
boundary later meets is one the work brought in.

The row's text is the owner's: prawduct reads it and never writes it. Doctor and
onboard offer it, and the agent adds it on the owner's yes.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from . import core

#: The manifest testament reads at a repo's root: its presence is what "runs on
#: testament" means here, and the one home of the name (the cache probe reads it).
MANIFEST = ".testament.toml"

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
