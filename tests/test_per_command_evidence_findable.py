"""A second suite's evidence is findable where an agent looks (owner, 2026-12-09).

A product ran a second required suite by hand and had nowhere to record it, though test evidence
has kept one record per declared command since `test_commands` gained `record --command`; the
boundary review then said the suite "was not run". Three carriers tell three readers: the builder
at Verify (building.md), whoever declares the suites (project-state-keys.md, and the template
comment beside the key), and the boundary reviewer (review-protocol.md). Each is pinned to the
paragraph that carries it, because a budget trim that drops one leaves every size test green.

Every carrier also says a declared suite is owed at every PR: the gate wants a current record of
each, so declaring a suite owed only when some paths change would make every PR pay for it.
"""

from __future__ import annotations

from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"


def _read(rel: str) -> str:
    return (PLUGIN / rel).read_text(encoding="utf-8")


def _paragraph(text: str, opener: str) -> str:
    """The paragraph or list item starting with `opener`, whitespace collapsed so a re-wrap of the
    prose changes nothing here."""
    start = text.index(opener)
    ends = [i for i in (text.find("\n\n", start), text.find("\n- ", start)) if i != -1]
    span = text[start:min(ends)] if ends else text[start:]
    return " ".join(span.split())


def test_the_builder_learns_several_suites_are_declared_commands_recorded_alone():
    item = _paragraph(_read("methodology/building.md"), "- *Code:* A chunk runs the ceiling above")
    assert "several always-owed suites: `test_commands:`, one entry each" in item
    # Listing only the new suite drops the default pytest run from what the gate owes.
    assert "(the existing suite too)" in item
    assert "recorded alone via `--command <n>`" in item
    assert "a path-conditional one has no declaration yet" in item


def test_the_declaration_says_every_declared_command_is_owed_at_every_pr():
    para = _paragraph(_read("docs/project-state-keys.md"), "**`test_commands:`**")
    assert "the several-suites form" in para
    assert "a slow suite beside a fast one" in para
    assert "The PR gate wants a current record of every declared command" in para
    assert "runs on every PR" in para


def test_the_template_comment_frames_test_commands_by_suite():
    line = next(
        ln for ln in _read("templates/project-state.yaml").splitlines() if ln.startswith("# test_commands:")
    )
    # The scaffolded state file has a size cap (test_plugin_init), so the caveat that a declared
    # suite is owed at every PR lives in project-state-keys.md, pinned above.
    assert "several suites" in line
    assert "environment" not in line


def test_the_boundary_reviewer_reports_an_undeclared_suite_as_unrecorded_not_unrun():
    item = _paragraph(_read("skills/critic/review-protocol.md"), "- **Do not run tests.**")
    assert (
        "A suite the project's instructions require that `test_commands` lacks is missing: "
        '"no recorded evidence", never "not run"'
    ) in item
    # Only an always-owed suite is remedied by declaring it; a path-conditional one would then run
    # on every PR.
    assert "if always owed, remedy: declare it, record it via `--command <n>`" in item
