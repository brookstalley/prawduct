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


#: What counts as consolidation, the one clause every carrier states. The "at its level or a
#: cheaper one" half is the point: without it a cheap unit test could be deleted because a
#: costlier end-to-end test repeats it, the opposite of what the rule is for.
CONSOLIDATION = "Removing a test whose every assertion another test makes at its level or a cheaper one is consolidation"

CONSOLIDATION_CARRIERS = (
    "methodology/building.md",
    "docs/principles.md",
    "skills/critic/review-protocol.md",
    "skills/critic/goals-1-3.md",
)


def test_every_carrier_states_consolidation_in_the_same_words():
    """One clause, verbatim, so a carrier reworded on its own is caught here rather than read
    by a reviewer as a looser rule."""
    missing = [rel for rel in CONSOLIDATION_CARRIERS if CONSOLIDATION not in _read(rel)]
    assert missing == [], f"these carriers no longer state consolidation verbatim: {missing}"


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
        assert CONSOLIDATION in para
        # The bright line stays: the paragraph still says tests never weaken.
        assert "a bright line" in para

    def test_the_build_cycle_no_longer_lists_every_level_as_a_to_do(self):
        text = _read("methodology/building.md")
        assert "Test at the right level — **unit**" not in text
        assert "Test each behaviour once, at the cheapest level that observes it" in text


class TestTheShortCarriers:
    def test_the_digest_reaches_every_session(self):
        """The digest names the rule and points at its home; it does not restate it, so the two
        cannot drift (architecture.md § Direction, one home per fact)."""
        item = _digest_item("- **Tests are contracts, and earn their cost.**")
        assert "One proof per behaviour, runs sized to the change" in item
        assert '(`/prawduct:methodology building`\n  "Test Discipline")' in item
        # The contract half survives the addition.
        assert "never weaken the test" in item
        # No second statement of the rule's terms rides beside the pointer.
        assert "cheapest level" not in item and "at the boundary" not in item

    def test_principle_one_says_consolidation_is_not_weakening(self):
        para = _paragraph(_read("docs/principles.md"), "### 1. Tests Are Contracts")
        assert CONSOLIDATION + ", not weakening" in para
        assert "(`methodology/building.md` Test Discipline)" in para
        assert "Never weaken, delete, or comment out tests to make them pass." in para

    def test_principle_eleven_gives_tests_a_running_cost(self):
        para = _paragraph(_read("docs/principles.md"), "### 11. Proportional Effort")
        assert "Tests have a running cost too (`methodology/building.md` Test Discipline)." in para
        assert "cheapest level" not in para, "Principle 11 restates the rule beside its pointer"

class TestTheCriticRatesTestEconomy:
    """The reviewers could only ever ask for more tests: Goal 1 rated an untested change and a
    weakened test, and nothing rated a test that costs every run and covers nothing new. The
    check rides Goal 1 in both carriers, since `goals-1-3.md` is the inner reviewer's whole
    payload and `review-protocol.md` the boundary's. Its severity is WARNING in both, and the
    stage header (not the bullet) turns that into an observation inside a chunk review, as the
    owner ruled (2026-12-02: a WARNING at the boundary, an observation inside)."""

    CARRIERS = ("skills/critic/review-protocol.md", "skills/critic/goals-1-3.md")

    def _bullet(self, rel: str) -> str:
        text = _read(rel)
        start = text.index("- **Test economy**:")
        return text[start:text.index("\n", start)]

    def test_both_carriers_rate_the_same_costs_at_warning(self):
        bullets = {rel: self._bullet(rel) for rel in self.CARRIERS}
        assert len(set(bullets.values())) == 1, "the two carriers state different checks"
        bullet = bullets[self.CARRIERS[0]]
        for cost in (
            "repeats another test's assertion",
            "runs at a costlier level or more often than its subject needs",
            "adds a suite-wide cost",
        ):
            assert cost in bullet
        assert "→ **WARNING**: delete, merge, move down or defer it" in bullet
        assert "a fixture or configuration tests share" in bullet
        # Inside a chunk review the check is only ever an observation, so the token must be asked
        # for on observations too, or every inner firing goes uncounted.
        assert "Open the title, finding or observation, with `test-economy:`" in bullet
        assert "**BLOCKING**" not in bullet

    def test_the_inner_carrier_turns_warnings_into_observations(self):
        # The control that must differ: if the inner header stopped demoting WARNINGs, the
        # bullet above would buy an inner round, against the owner's ruling.
        header = _read("skills/critic/goals-1-3.md").split("## Before you review", 1)[0]
        assert "Every other verdict the goals below state" in header
        assert "report it as an" in header and "observation, never in `findings`" in header

    def test_a_named_survivor_documents_a_deletion(self):
        for rel in self.CARRIERS:
            text = _read(rel)
            line = next(ln for ln in text.splitlines() if ln.startswith("- Tests deleted or assertions weakened"))
            assert "→ **BLOCKING**" in line
            assert CONSOLIDATION + ": the change record names that test" in line


class TestTheTemplatesStopAskingForEveryLevel:
    """Templates reach new specs and plans: the floor no longer reads as "test every level", and a
    chunk's Done-when names the inner-loop run, since plans in governed repos copied "tests pass"
    and agents read it as the whole suite at every chunk."""

    def test_the_spec_floor_proves_each_behaviour_once(self):
        template = _read("templates/test-specifications.md")
        strategy = template.split("## Test Strategy", 1)[1].split("**Low-risk:**", 1)[0]
        assert "Each behaviour is proven once, at the cheapest level that can observe it" in strategy
        assert "Integration tests where a crossing exists that unit tests cannot observe" in strategy
        assert "get multi-level testing" not in strategy
        assert "proving its wiring end to end" in strategy
        assert "not\n       re-asserting what unit and integration tests already hold" in strategy

    def test_no_chunk_is_done_on_a_bare_tests_pass(self):
        template = _read("templates/build-plan.md")
        done_items = [ln.strip() for ln in template.splitlines() if ln.strip().startswith("1. Acceptance criteria met")]
        assert len(done_items) == 3, done_items  # the set was reached: one per example chunk
        assert not any("and tests pass" in ln for ln in done_items), done_items
        assert done_items.count("1. Acceptance criteria met; the chunk's inner-loop run passes") == 2
        assert "the declared suite runs once and is recorded (the boundary run)" in done_items[-1]
