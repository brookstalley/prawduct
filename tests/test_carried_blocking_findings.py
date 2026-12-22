"""A verify pass cannot report the review over while a blocker it inherited stands.

The reported failure (#711): a `verify-resolutions` pass discharged one finding
by reference to another — "R-12 is implicitly closed by R-1's fix, same class" —
and wrote a resolution fact for R-1 only. Its own counts were 0 blocking, so it
printed "the review is over" and the operator relayed that. The gate disagreed:
R-12 had no resolution fact and still blocked. By then R-12 sat on a superseded
round no later verify pass would name, so the only route left was a full
`cumulative` — a whole round of bookkeeping for a defect fixed two rounds
earlier.

**Nothing here parses the reviewer's prose, and that is the design.** Minting
R-12's fact from "implicitly closed by" would record a judgment nobody made,
which `data-model.md` forbids outright (a resolution fact requires a
verify-resolutions origin and a pre-existing target finding), and the phrasings
are an open set so a parser that misses one fails silently in the bug's own
direction. The pass simply loses the ability to CLAIM it finished.

The anchor-matching tests are the load-bearing ones. Picking the wrong anchor
would either invent blockers on a clean pass (worse than the bug) or miss the
real one; the store is shared by every worktree of the clone, so "most recent
review fact" is specifically the wrong rule.
"""

from __future__ import annotations

import sys
from pathlib import Path

_PLUGIN = str(Path(__file__).resolve().parent.parent / "plugin")
if _PLUGIN not in sys.path:
    sys.path.insert(0, _PLUGIN)

from lib import critic_consolidate as cc  # noqa: E402

#: `fact_to_cache_record` reads a review's waivers from the store; none here.
_NO_FACTS = {"facts": []}

def _review(rid, base, head, findings=()):
    return {
        "kind": "review",
        "id": rid,
        "body": {
            "base_tree": base,
            "head_tree": head,
            "findings": [dict(f) for f in findings],
        },
    }


def _resolution(rid, target_review, fid):
    return {
        "kind": "resolution",
        "id": rid,
        "body": {"finding": {"review_id": target_review, "fid": fid},
                 "disposition": "fixed"},
    }


def _blocking(fid, title="a defect"):
    return {"fid": fid, "severity": "blocking", "title": title}


def test_the_711_sequence_is_caught(tmp_path):
    """Two blocking findings, one fix, one resolution fact written."""
    facts = [
        _review("rev-A", "t0", "t1", [_blocking("R-1"), _blocking("R-12", "the other half")]),
        _resolution("res-1", "rev-A", "R-1"),
        _review("rev-B", "t1", "t2"),
    ]

    carried = cc.carried_blocking(facts, "t1", "rev-B")

    assert [c["fid"] for c in carried] == ["R-12"]
    assert carried[0]["review_id"] == "rev-A"
    assert carried[0]["title"] == "the other half"


def test_a_pass_that_named_everything_carries_nothing(tmp_path):
    """The negative that matters most: no invented blockers on a clean pass."""
    facts = [
        _review("rev-A", "t0", "t1", [_blocking("R-1"), _blocking("R-12")]),
        _resolution("res-1", "rev-A", "R-1"),
        _resolution("res-2", "rev-A", "R-12"),
        _review("rev-B", "t1", "t2"),
    ]

    assert cc.carried_blocking(facts, "t1", "rev-B") == []


def test_a_sibling_worktrees_newer_review_is_not_mistaken_for_the_anchor():
    """The store is shared by every clone worktree.

    "Most recent review fact" would pick `rev-OTHER` here and report its
    blocker as this branch's, which is a fabricated blocker on an unrelated
    branch. The tree link is what makes the anchor this branch's own.
    """
    facts = [
        _review("rev-A", "t0", "t1", [_blocking("R-1")]),
        _resolution("res-1", "rev-A", "R-1"),
        _review("rev-OTHER", "z0", "z1", [_blocking("R-99")]),
        _review("rev-B", "t1", "t2"),
    ]

    assert cc.carried_blocking(facts, "t1", "rev-B") == []


def test_no_anchor_carries_nothing():
    """With no prior review linked to this tree there is nothing inherited."""
    facts = [_review("rev-B", "t1", "t2")]

    assert cc.carried_blocking(facts, "t1", "rev-B") == []
    assert cc.carried_blocking(facts, None, "rev-B") == []


def test_the_pass_does_not_count_itself_as_its_own_anchor():
    facts = [_review("rev-B", "t1", "t1", [_blocking("R-1")])]

    assert cc.carried_blocking(facts, "t1", "rev-B") == []


def test_only_blocking_findings_are_carried():
    facts = [
        _review("rev-A", "t0", "t1", [
            {"fid": "R-2", "severity": "warning", "title": "w"},
            {"fid": "R-3", "severity": "note", "title": "n"},
        ]),
        _review("rev-B", "t1", "t2"),
    ]

    assert cc.carried_blocking(facts, "t1", "rev-B") == []


# --- the gate's counted blockers, not the anchor alone (#334) ---------------
#
# Renegotiated in the Chunk 04 fix round. These tests first pinned a SET of
# review ids whose blockers the pass owed when no resolution fact lifted them.
# That is half of the gate's predicate: the gate also stops counting a blocker
# a clean spanning review routed around, and a set-based roll-call kept naming
# it — a manufactured round and a false NOT DONE. `counted` is now the gate's
# own answer (`coverage.open_blockers`), and these pin what carried_blocking
# does with it; the end-to-end shape lives in test_critic_consolidate.py
# (`TestABlockerTheGateRoutedAroundIsNotOpen`).

def _rounds_one_back():
    """Round 1 left a blocker; round 2 (clean) is what the verify pass now
    anchors to, so the anchor alone no longer names round 1."""
    return [
        _review("rev-1", "t0", "t1", [_blocking("R-1", "one round back")]),
        _review("rev-2", "t1", "t2"),
    ]


def _counted(*pairs):
    """The shape `coverage.open_blockers` lists (the verdict's entries)."""
    return [
        {"review_id": rid, "fid": fid, "severity": "BLOCKING", "title": title,
         "superseded": True}
        for rid, fid, title in pairs
    ]


def test_the_anchor_alone_strands_an_earlier_rounds_blocker():
    """The defect, stated as the old reading: no composed answer, no earlier
    round."""
    assert cc.carried_blocking(_rounds_one_back(), "t2", "rev-v") == []


def test_the_gates_count_carries_an_earlier_rounds_blocker():
    counted = _counted(("rev-1", "R-1", "one round back"))

    carried = cc.carried_blocking(_rounds_one_back(), "t2", "rev-v", counted)

    assert carried == [{"review_id": "rev-1", "fid": "R-1", "title": "one round back"}]


def test_a_blocker_the_gate_no_longer_counts_is_not_carried():
    """The fix round's subject. Round 1's R-1 has no resolution fact — the old
    set reading carried it — but the gate's composition did not count it (a
    clean spanning review routed around round 1), so nothing is owed."""
    facts = _rounds_one_back()

    assert cc.carried_blocking(facts, "t2", "rev-v", []) == []
    # Control: the same store, the anchor-alone posture, names round 2's (none).
    assert cc.carried_blocking(facts, "t2", "rev-v") == []


def test_counted_is_the_whole_answer_not_a_union_with_the_anchor():
    """The anchor's blockers stand at the tree the gate composes to, so the
    gate counts them whenever they are open; carrying the anchor's on top of an
    empty count would re-introduce the second predicate through the side."""
    facts = [_review("rev-A", "t0", "t1", [_blocking("R-1")])]

    assert cc.carried_blocking(facts, "t1", "rev-B", []) == []
    assert [c["fid"] for c in cc.carried_blocking(facts, "t1", "rev-B")] == ["R-1"]


def test_the_pass_never_carries_its_own_findings_from_the_count():
    """At consolidation the pass's own fact stands at a counted tree; its own
    blockers are its counts, not an inheritance."""
    facts = [_review("rev-B", "t1", "t2", [_blocking("R-1")])]

    assert cc.carried_blocking(facts, "t1", "rev-B", _counted(("rev-B", "R-1", "x"))) == []


def test_without_a_count_the_anchor_is_the_one_the_caller_chose():
    """Native finding (a): the dispatch picks its prior from the findings
    cache's pointer, which can name a DIFFERENT review at the same tree than the
    link rule's newest. Excluding the prior's own findings by id then has to
    exclude the same review the anchor-alone fallback reads, or the prior's
    findings are counted twice."""
    facts = [
        _review("rev-P", "t0", "t1", [_blocking("R-1", "the prior's")]),
        _review("rev-Q", "t0", "t1", [_blocking("R-2", "a second review at t1")]),
    ]

    by_link = cc.carried_blocking(facts, "t1", None)
    chosen = cc.carried_blocking(facts, "t1", None, anchor_id="rev-P")

    assert [c["review_id"] for c in by_link] == ["rev-Q"], "the link names the newest"
    assert [c["review_id"] for c in chosen] == ["rev-P"]


# --- the sentence the builder and the reviewer both read --------------------

def test_next_action_refuses_to_say_the_review_is_over(tmp_path):
    carried = [{"review_id": "rev-A", "fid": "R-12", "title": "the other half"}]

    line = cc.next_action_line("rev-B", 0, 0, 0, None, carried=carried)

    assert "the review is over" not in line
    assert "NOT DONE" in line
    assert "rev-A/R-12" in line
    assert "the other half" in line


def test_next_action_names_the_prose_forms_that_produce_the_bug():
    """The operator needs to recognise what they just did."""
    line = cc.next_action_line(
        "rev-B", 0, 0, 0, None,
        carried=[{"review_id": "rev-A", "fid": "R-12"}],
    )

    assert "implicitly closed by" in line
    assert "`resolutions`" in line


def test_next_action_sets_no_supersession_deadline():
    """Since #334 the verify roll-call names every blocker the gate still
    counts, not only the anchor's, so a newer round no longer strands a carried
    blocker. The old "act now, or only a spanning cumulative clears them"
    deadline would send the builder to a full review the gate no longer
    requires (it routes a counted superseded blocker to verify-resolutions)."""
    line = cc.next_action_line(
        "rev-B", 0, 0, 0, None,
        carried=[{"review_id": "rev-A", "fid": "R-12"}],
    )

    assert "verify-resolutions" in line
    assert "supersede" not in line
    assert "cumulative" not in line


def test_carried_overrides_the_warning_note_arm_too():
    """A pass with warnings still must not claim the review is over."""
    line = cc.next_action_line(
        "rev-B", 0, 3, 2, None,
        carried=[{"review_id": "rev-A", "fid": "R-12"}],
    )

    assert "the review is over" not in line


def test_no_carried_findings_leaves_every_existing_arm_untouched():
    """The additive guarantee: nothing changes when nothing is carried."""
    for blocking, warning, note in [(0, 0, 0), (0, 2, 1), (3, 0, 0)]:
        with_none = cc.next_action_line("rev-B", blocking, warning, note, None)
        with_empty = cc.next_action_line(
            "rev-B", blocking, warning, note, None, carried=[]
        )
        assert with_none == with_empty


def test_every_carried_finding_is_named_not_just_counted():
    """A count tells the operator nothing they can act on."""
    carried = [
        {"review_id": "rev-A", "fid": "R-12"},
        {"review_id": "rev-A", "fid": "R-13"},
    ]

    line = cc.next_action_line("rev-B", 0, 0, 0, None, carried=carried)

    assert "R-12" in line and "R-13" in line
    assert "2 BLOCKING" in line


# --- the wiring, not just the parts -----------------------------------------
#
# Every test above is a unit test of one function. The lines that actually
# DELIVER the sentence are the `is_verify` guard, the store re-read, and the two
# hand-offs — and two plausible regressions there pass the whole suite above
# while restoring the bug: dropping `carried` at the call site (silently
# reinstates #711), and hoisting the computation ABOVE the resolution append
# (invents blockers on a clean pass, which is worse than the bug).

def test_blocking_arm_alone_would_lie_when_a_blocker_was_inherited():
    """The finding that ordering `if blocking:` first produced.

    That arm names only this review's blockers. With an inherited blocker, a
    builder who believes it fixes only this round's findings, re-verifies, and
    anchors the next pass on THIS review — orphaning the inherited id onto a
    superseded round. So the carried arm must win, and the plain arm's text
    must not appear at all.
    """
    carried = [{"review_id": "rev-A", "fid": "R-12"}]

    line = cc.next_action_line("rev-B", 2, 0, 0, None, carried=carried)
    plain = cc.next_action_line("rev-B", 2, 0, 0, None)
    plain_lead = plain.split(".")[0]

    assert plain_lead in plain and plain_lead.startswith("2 BLOCKING")
    assert plain_lead not in line
    assert "R-12" in line
    assert "2 BLOCKING finding(s) of its own" in line


def test_carried_wins_over_every_own_count():
    """No combination of this pass's own counts may suppress the roll-call."""
    carried = [{"review_id": "rev-A", "fid": "R-12"}]
    for blocking, warning, note in [(0, 0, 0), (0, 5, 5), (3, 0, 0), (3, 2, 1)]:
        line = cc.next_action_line("rev-B", blocking, warning, note, None, carried=carried)
        assert "R-12" in line, (blocking, warning, note)
        assert "the review is over" not in line, (blocking, warning, note)


def test_cache_record_carries_the_sentence_to_the_builder():
    """`fact_to_cache_record` is the builder's only carrier of this."""
    fact = {
        "id": "rev-B",
        "ts": "2026-08-27T00:00:00Z",
        "body": {"counts": {"blocking": 0, "warning": 0, "note": 0},
                 "findings": [], "roster": [], "mode": "verify-resolutions"},
    }

    record = cc.fact_to_cache_record(
        fact, None, [{"review_id": "rev-A", "fid": "R-12"}], store=_NO_FACTS
    )

    assert "R-12" in record["next_action"]
    assert "the review is over" not in record["next_action"]


def test_cache_record_without_carried_is_unchanged():
    """The additive guarantee at the call site, not just in the formatter."""
    fact = {
        "id": "rev-B",
        "ts": "2026-08-27T00:00:00Z",
        "body": {"counts": {"blocking": 0, "warning": 0, "note": 0},
                 "findings": [], "roster": [], "mode": "verify-resolutions"},
    }

    assert cc.fact_to_cache_record(fact, None, [], store=_NO_FACTS) == cc.fact_to_cache_record(fact, None, store=_NO_FACTS)


def test_carried_is_computed_after_resolution_facts_land():
    """`carried_blocking` reads resolution facts — the property the ordering relies on.

    This is NOT the order-of-operations pin, and an earlier version of this
    docstring wrongly said it was: it never calls `consolidate()`, so it cannot
    catch the computation being hoisted above the resolution-append loop. That
    pin lives in `test_critic_consolidate.py`
    (`TestCarriedBlockersReachTheirReaders`), which drives the real call site.

    What this covers is the property that pin depends on — that a resolution
    fact present in the store removes its finding from the carried set — stated
    directly on two literal fact lists.
    """
    resolved_store = [
        _review("rev-A", "t0", "t1", [_blocking("R-1")]),
        _resolution("res-1", "rev-A", "R-1"),
        _review("rev-B", "t1", "t2"),
    ]
    unresolved_store = [f for f in resolved_store if f["kind"] != "resolution"]

    assert cc.carried_blocking(resolved_store, "t1", "rev-B") == []
    assert cc.carried_blocking(unresolved_store, "t1", "rev-B") != []


def test_the_dispatch_roll_call_names_every_inherited_blocker():
    """The half that acts BEFORE `resolutions` is written."""
    text = cc.account_for_prior_blockers_directive([
        {"review_id": "rev-A", "fid": "R-12", "title": "one"},
        {"review_id": "rev-A", "fid": "R-13", "title": "two"},
    ])

    assert "R-12" in text and "R-13" in text
    assert "must come back with a verdict" in text
    # The distinction the pre-existing claim directive does not draw.
    assert "still its own entry" in text
    assert "genuinely still broken" in text


def test_the_dispatch_roll_call_is_silent_when_there_is_nothing_to_account_for():
    """A directive that fires on every dispatch trains its reader to skip it."""
    assert cc.account_for_prior_blockers_directive([]) == ""


# ---------------------------------------------------------------------------
# A likely-duplicate group of carried blockers is one line of the roll-call
# ---------------------------------------------------------------------------

#: Two blockers that the duplicate matcher groups by title (one defect filed
#: under two goals), and one that is a different defect.
_SAME_DEFECT = (
    {"fid": "R-1", "goal": "Nothing Is Broken", "severity": "blocking",
     "title": "The census renders a truncated summary line", "files": ["a.py"]},
    {"fid": "R-2", "goal": "The Design Is Sound", "severity": "blocking",
     "title": "A clean census renders a truncated summary", "files": ["a.py"]},
    {"fid": "R-3", "goal": "Everything Is Coherent", "severity": "blocking",
     "title": "Exit codes are absent from the contract table", "files": ["b.py"]},
)


def test_carried_blockers_of_one_review_that_group_are_marked():
    facts = [_review("rev-A", "t0", "t1", _SAME_DEFECT)]

    carried = cc.carried_blocking(facts, "t1", "rev-B")

    by_fid = {c["fid"]: c for c in carried}
    assert by_fid["R-1"]["same_defect_as"] == ["R-2"]
    assert by_fid["R-2"]["same_defect_as"] == ["R-1"]
    assert "same_defect_as" not in by_fid["R-3"]


def test_the_counted_path_marks_groups_too():
    """The path #334 made the usual one: the gate's composition lists the
    blockers, and the recorded findings supply what the matcher reads."""
    facts = [_review("rev-A", "t0", "t1", _SAME_DEFECT)]
    counted = _counted(*(("rev-A", f["fid"], f["title"]) for f in _SAME_DEFECT))

    carried = cc.carried_blocking(facts, "t1", "rev-B", counted)

    assert {c["fid"]: c.get("same_defect_as") for c in carried} == {
        "R-1": ["R-2"], "R-2": ["R-1"], "R-3": None,
    }


def test_a_resolved_member_is_not_named_as_still_owed():
    """Grouped over the review's whole finding list, narrowed to what is
    carried: R-1 resolved, so R-2 stands alone and names nobody."""
    facts = [
        _review("rev-A", "t0", "t1", _SAME_DEFECT),
        _resolution("res-1", "rev-A", "R-1"),
    ]

    carried = cc.carried_blocking(facts, "t1", "rev-B")

    assert [c["fid"] for c in carried] == ["R-2", "R-3"]
    assert all("same_defect_as" not in c for c in carried)


def test_blockers_from_different_reviews_are_never_grouped():
    """Their ids answer to different review facts."""
    facts = [
        _review("rev-1", "t0", "t1", [_SAME_DEFECT[0]]),
        _review("rev-2", "t1", "t2", [_SAME_DEFECT[1]]),
    ]
    counted = _counted(("rev-1", "R-1", "x"), ("rev-2", "R-2", "y"))

    carried = cc.carried_blocking(facts, "t2", "rev-v", counted)

    assert len(carried) == 2
    assert all("same_defect_as" not in c for c in carried)


def test_the_roll_call_lists_a_group_on_one_line_and_still_names_every_id():
    facts = [_review("rev-A", "t0", "t1", _SAME_DEFECT)]

    text = cc.account_for_prior_blockers_directive(cc.carried_blocking(facts, "t1", "rev-B"))

    roll_call = text.split("verdict:\n", 1)[1].split("\nFor each:", 1)[0]
    assert roll_call.splitlines() == [
        "  - rev-A/R-1 (+R-2) — The census renders a truncated summary line",
        # The folded id keeps its title: the grouping is a fuzzy match, and the
        # verifier can only judge whether R-2 is really the same defect by
        # reading what R-2 says.
        "      likely the same defect: R-2 — A clean census renders a truncated summary",
        "  - rev-A/R-3 — Exit codes are absent from the contract table",
    ]
    # The per-id rule is unchanged: the fold is one check, not one resolution.
    assert "still its own entry" in text


def test_without_groups_the_roll_call_is_one_line_per_blocker():
    """Control for the test above: the same three with nothing grouped."""
    text = cc.account_for_prior_blockers_directive([
        {"review_id": "rev-A", "fid": f["fid"], "title": f["title"]} for f in _SAME_DEFECT
    ])

    assert [line for line in text.splitlines() if line.startswith("  - ")] == [
        f"  - rev-A/{f['fid']} — {f['title']}" for f in _SAME_DEFECT
    ]
    assert "likely the same defect" not in text


def test_a_member_with_its_own_member_list_keeps_its_own_line():
    """A finding that enumerated members needs each answered (#847), so
    folding it into a neighbour's line would hide the list it must answer."""
    carried = [
        {"review_id": "rev-A", "fid": "R-1", "title": "one", "same_defect_as": ["R-2"]},
        {"review_id": "rev-A", "fid": "R-2", "title": "two", "same_defect_as": ["R-1"],
         "scope": "class", "closure": "every writer",
         "members": [{"id": "m1", "site": "a.py:f"}]},
    ]

    text = cc.account_for_prior_blockers_directive(carried)

    assert "  - rev-A/R-1 — one" in text
    assert "  - rev-A/R-2 — two" in text
    assert "m1 `a.py:f`" in text


def test_an_id_repeated_in_another_review_is_not_pulled_into_a_group():
    """Every review numbers from R-1, so a group in one review must not claim
    a same-numbered blocker of another: rev-2's R-2 is a different defect."""
    facts = [
        _review("rev-1", "t0", "t1", _SAME_DEFECT[:2]),
        _review("rev-2", "t1", "t2", [_SAME_DEFECT[2] | {"fid": "R-2"}]),
    ]
    counted = _counted(
        ("rev-1", "R-1", _SAME_DEFECT[0]["title"]),
        ("rev-1", "R-2", _SAME_DEFECT[1]["title"]),
        ("rev-2", "R-2", _SAME_DEFECT[2]["title"]),
    )

    carried = cc.carried_blocking(facts, "t2", "rev-v", counted)

    assert [(c["review_id"], c["fid"], c.get("same_defect_as")) for c in carried] == [
        ("rev-1", "R-1", ["R-2"]), ("rev-1", "R-2", ["R-1"]), ("rev-2", "R-2", None),
    ]
    listed = [
        line for line in cc.account_for_prior_blockers_directive(carried).splitlines()
        if line.startswith("  - ")
    ]
    assert listed == [
        f"  - rev-1/R-1 (+R-2) — {_SAME_DEFECT[0]['title']}",
        f"  - rev-2/R-2 — {_SAME_DEFECT[2]['title']}",
    ]


def test_a_finding_not_carried_cannot_link_two_blockers_that_do_not_match():
    """Grouping is transitive. R-1 resembles R-2 by title and R-2 resembles R-3
    by recommendation, but R-1 and R-3 resemble nothing of each other. R-2 is
    a warning, so it is not carried, and must not join the two blockers."""
    shared_rec = (
        "Derive the declared command list through the recorder's own reader "
        "instead of re-reading project-state with a second parser"
    )
    findings = [
        {"fid": "R-1", "goal": "Nothing Is Broken", "severity": "blocking",
         "title": "The census renders a truncated summary line", "files": ["a.py"],
         "recommendation": "Fix it."},
        {"fid": "R-2", "goal": "The Design Is Sound", "severity": "warning",
         "title": "A clean census renders a truncated summary", "files": ["a.py"],
         "recommendation": shared_rec},
        {"fid": "R-3", "goal": "Everything Is Coherent", "severity": "blocking",
         "title": "Exit codes are absent from the contract table", "files": ["a.py"],
         "recommendation": shared_rec},
    ]
    # Precondition: over the whole list, the three form one group.
    assert cc.likely_duplicate_groups(findings) == [["R-1", "R-2", "R-3"]]

    carried = cc.carried_blocking([_review("rev-A", "t0", "t1", findings)], "t1", "rev-B")

    assert [c["fid"] for c in carried] == ["R-1", "R-3"]
    assert all("same_defect_as" not in c for c in carried)


def _grouped_blockers_fact():
    title = "The census renders a truncated summary line"
    goals = ("Nothing Is Broken", "The Design Is Sound", "Everything Is Coherent")
    findings = [
        {"fid": f"R-{i}", "goal": goal, "severity": "blocking", "title": title, "files": ["a.py"]}
        for i, goal in enumerate(goals, start=1)
    ]
    fact = _review("rev-A", "t0", "t1", findings)
    fact["body"]["counts"] = {"blocking": 3, "warning": 0, "note": 0}
    return fact


def test_next_action_names_a_group_only_by_the_ids_still_owed(monkeypatch):
    """A blocker waived as inherited is owed no fix or round, and the sentence
    says so first; a group clause naming it would tell the builder to fix it."""
    fact = _grouped_blockers_fact()
    control = cc.fact_to_cache_record(fact, store=_NO_FACTS)
    assert control["next_action"].endswith(cc.duplicate_groups_clause([["R-1", "R-2", "R-3"]]))

    monkeypatch.setattr(cc.dispositions, "inherited_waivers", lambda store, review: ["R-1"])
    partly = cc.fact_to_cache_record(fact, store=_NO_FACTS)
    assert partly["next_action"].endswith(cc.duplicate_groups_clause([["R-2", "R-3"]]))
    # The view still describes the findings as they are: R-1 is the same defect.
    assert {f["fid"]: f.get("same_defect_as") for f in partly["findings"]}["R-1"] == ["R-2", "R-3"]

    monkeypatch.setattr(cc.dispositions, "inherited_waivers", lambda store, review: ["R-1", "R-2"])
    mostly = cc.fact_to_cache_record(fact, store=_NO_FACTS)
    assert "filed by more than one reviewer" not in mostly["next_action"]
