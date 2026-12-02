"""Tests earn their cost: every carrier of the rule says it (owner, 2026-12-02, "test proportionality").

Governed repos ran far more tests than their changes needed, and nothing in prawduct ever asked for
fewer. The rule has one full statement (building.md's Test Discipline) and short carriers with other
readers: the session digest reaches every repo's main agent at every session, and the principles
reach the Critic's reviewers. Each carrier is pinned by its own sentence, bound to the paragraph
that carries it, because a carrier reworded on its own is a second rule that no single-file guard
would notice.
"""

from __future__ import annotations

from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "plugin"


def _read(rel: str) -> str:
    return (PLUGIN / rel).read_text(encoding="utf-8")


def _paragraph(text: str, opener: str) -> str:
    """The blank-line-delimited paragraph (or list item) that starts with `opener`."""
    start = text.index(opener)
    end = text.find("\n\n", start)
    return text[start:] if end == -1 else text[start:end]


def _digest_item(opener: str) -> str:
    """One standing-rule bullet of the digest, up to the next bullet."""
    text = _read("methodology/session-digest.md")
    start = text.index(opener)
    end = text.find("\n- ", start + 1)
    return text[start:end]


class TestTheFullStatement:
    def test_building_test_discipline_states_one_proof_per_behaviour_and_sized_runs(self):
        para = _paragraph(
            _read("methodology/building.md"),
            "**Test coverage is proportionate, and tests earn their cost.**",
        )
        assert "Prove each behaviour once, at the cheapest level that observes it" in para
        assert "delete, merge, move it down, or defer it to a later stage" in para
        assert "Size each run to what the change can break" in para
        assert "declared stages never overlap" in para

    def test_consolidation_is_defined_so_removal_is_not_read_as_weakening(self):
        para = _paragraph(_read("methodology/building.md"), "**Tests never weaken**")
        assert "is consolidation: name the survivor in the change record" in para
        # The bright line stays: the paragraph still says tests never weaken.
        assert "a bright line" in para

    def test_the_build_cycle_no_longer_lists_every_level_as_a_to_do(self):
        text = _read("methodology/building.md")
        assert "Test at the right level — **unit**" not in text
        assert "Test each behaviour once, at the cheapest level that observes it" in text


class TestTheShortCarriers:
    def test_the_digest_reaches_every_session(self):
        item = _digest_item("- **Tests are contracts, and earn their cost.**")
        assert "Prove each behaviour once, at its cheapest level" in item
        assert "the declared suite once, at the boundary" in item
        # The contract half survives the addition.
        assert "never weaken the test" in item

    def test_principle_one_says_consolidation_is_not_weakening(self):
        para = _paragraph(_read("docs/principles.md"), "### 1. Tests Are Contracts")
        assert "is consolidation, not weakening" in para
        assert "Never weaken, delete, or comment out tests to make them pass." in para

    def test_principle_eleven_gives_tests_a_running_cost(self):
        para = _paragraph(_read("docs/principles.md"), "### 11. Proportional Effort")
        assert "Tests have a running cost too" in para
        assert "each run is sized to what the change can break" in para
