"""The `Stage line` switch: one ``project-preferences.md`` row, unset reading off.

A repo that turns it on asks every session in it, whoever runs it, to write a
``Stage:`` line directly above each turn's closing line, naming the build-cycle
stages the turn was in. A program that reads only the turn's text (Draupnir,
which draws each session's stage on a ring; #1309) reads the stage from there.
The shape and its reader live in ``lib/standing_block`` and
``methodology/session-hygiene.md`` § The stage line.

The switch is per repo, and committed, because a per-user setting leaves out
everyone who did not set it, with no sign why (Draupnir's objection, adopted by
the owner's ruling of 2026-12-04, `.prawduct/owner-rulings.md`).

**Off is silent.** A repo without the row, or with any value but ``on``, sees
nothing new: no briefing line, and the always-injected digest never mentions
the line, so a repo that feeds no such reader pays nothing for it.

The model writes the stage. Nothing here checks it (owner ruling, 2026-12-04:
a check only if the self-report proves unreliable).
"""

from __future__ import annotations

from pathlib import Path

from . import core

#: The ``project-preferences.md`` label. One home: the template row and every
#: reader name the switch by it.
LABEL = "Stage line"

#: What the briefing says when the switch is on. It is the whole instruction,
#: because the rule's full text lives in an on-demand guide a session may never
#: open.
BRIEFING_LINE = (
    "Stage line: on — directly above each closing line, with a blank line between, write "
    "`Stage: <stages>`: what THIS turn did, from understanding, planning, building, testing "
    "and critic (reflecting counts as critic), joined with ` + ` in that order; "
    "`Stage: none` outside a build cycle. Never carry the last turn's stage forward "
    "(prawduct's methodology/session-hygiene.md § The stage line)"
)


def switch(project_dir: Path) -> str:
    """``on``, ``off``, ``unset``, ``unreadable``, or ``other`` (a value neither
    ``on`` nor ``off``). Only ``on`` turns anything on."""
    row = core.read_preference_row(project_dir, LABEL)
    if row.state == core.PREF_ROW_PRESENT and row.value:
        return row.value if row.value in ("on", "off") else "other"
    return "unreadable" if row.state == core.PREF_ROW_UNREADABLE else "unset"


def is_on(project_dir: Path) -> bool:
    return switch(project_dir) == "on"


def briefing_line(project_dir: Path) -> "str | None":
    return BRIEFING_LINE if is_on(project_dir) else None
