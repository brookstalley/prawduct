"""A second suite's evidence is findable where an agent looks (owner, 2026-12-09).

A product ran a second required suite by hand and had nowhere to record it, though test evidence
has kept one record per declared command since `test_commands` gained `record --command`; the
boundary review then said the suite "was not run". Three carriers tell three readers: the builder
at Verify (building.md), whoever declares the suites (project-state-keys.md), and the boundary
reviewer (review-protocol.md). Each is pinned to the paragraph that carries it, because a budget
trim that drops one leaves every size test green.
"""

from __future__ import annotations

from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"


def _read(rel: str) -> str:
    return (PLUGIN / rel).read_text(encoding="utf-8")


def _paragraph(text: str, opener: str) -> str:
    """The blank-line-delimited paragraph, or the list item, that starts with `opener`."""
    start = text.index(opener)
    ends = [i for i in (text.find("\n\n", start), text.find("\n- ", start)) if i != -1]
    return text[start:min(ends)] if ends else text[start:]


def test_the_builder_learns_a_second_suite_is_a_declared_command_recorded_alone():
    item = _paragraph(_read("methodology/building.md"), "- *Code:* A chunk runs the ceiling above")
    assert "another always-owed suite: a `test_commands:` entry" in item
    assert "recorded alone via `--command <n>`" in item


def test_the_declaration_says_every_declared_command_is_owed_at_every_pr():
    """`test_commands` is for several suites, not only several environments, and a declared one is
    owed at every PR: the gate wants a current record of each, so a path-conditional suite has no
    declaration yet. Without the second half, this doc would steer such a suite onto every PR."""
    para = _paragraph(_read("docs/project-state-keys.md"), "**`test_commands:`**")
    assert "the several-suites form" in para
    assert "a slow suite beside a fast one" in para
    assert "The PR gate wants a current record of every\ndeclared command" in para
    assert "runs on every PR" in para


def test_the_boundary_reviewer_reports_an_undeclared_suite_as_unrecorded_not_unrun():
    item = _paragraph(_read("skills/critic/review-protocol.md"), "- **Do not run tests.**")
    assert 'A required suite `test_commands` lacks is missing: "no recorded evidence"' in item
    assert 'never "not run"' in item
