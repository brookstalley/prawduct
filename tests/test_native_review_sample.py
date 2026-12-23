"""The stratified sample of a blind sheet (#1130's final check): earlier verdicts carry by
question, not id; each stratum draws its allocation; a stratum within its allocation is a census."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / ".prawduct" / "research" / "native-review-paired" / "sample.py"
sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("native_review_sample", SCRIPT)
sample = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(sample)


def _f(text):
    return {"files": ["a.py"], "text": text}


def test_carry_matches_by_question_and_swaps_a_flipped_pair():
    old = [{"id": "V-9", "ask": "same defect?", "head_tree": "t", "first": _f("x"), "second": _f("y")},
           {"id": "V-8", "ask": "real defect? and which goal?", "head_tree": "t", "finding": _f("z")}]
    new = [{"id": "V-1", "ask": "same defect?", "head_tree": "t", "first": _f("y"), "second": _f("x")},
           {"id": "V-2", "ask": "real defect? and which goal?", "head_tree": "u", "finding": _f("z")}]
    answers = [{"id": "V-9", "same": "no", "first_real": "yes", "second_real": "no",
                "first_goal": "G1", "second_goal": None},
               {"id": "V-8", "real": "yes"}]
    out = sample.carry(new, old, answers)
    assert len(out) == 1  # V-2 asks about another tree: a new question
    a = out[0]
    assert (a["id"], a["carried_from"]) == ("V-1", "V-9")
    assert (a["first_real"], a["second_real"], a["first_goal"], a["second_goal"]) == ("no", "yes", None, "G1")


class _FirstN:
    """A stand-in for random.Random: the draw's logic is the subject, not the generator."""

    def sample(self, ids, n):
        return list(ids)[:n]


def test_draw_allocates_excludes_carried_and_takes_a_small_stratum_whole():
    key = {f"V-{i}": {"review": "r1", "source": "native"} for i in range(400)}
    key.update({f"C-{i}": {"review": "r1", "source": "critic"} for i in range(5)})
    key["P-1"] = {"review": "r1", "first_source": "critic", "critic_fid": "R-1"}
    sheet = [{"id": i} for i in key]
    stages = {"r1": "inner"}
    a = sample.draw(sheet, key, stages, {"P-1"}, _FirstN())
    native = a["strata"]["real/inner/native"]
    assert native["population"] == 400 and len(native["ids"]) == sample.ALLOCATION[("real", "inner", "native")]
    assert a["strata"]["real/inner/critic"] == {"population": 5, "ids": sorted(f"C-{i}" for i in range(5))}
    assert a["strata"][sample.CARRIED] == {"population": 1, "ids": ["P-1"]}
    assert "pair/inner/pair" not in a["strata"]  # its one item was carried


def test_an_item_with_no_head_tree_never_carries():
    old = [{"id": "V-9", "ask": "real defect? and which goal?", "head_tree": None, "finding": _f("z")}]
    new = [{"id": "V-1", "ask": "real defect? and which goal?", "head_tree": None, "finding": _f("z")}]
    assert sample.signature(new[0]) is None
    assert sample.carry(new, old, [{"id": "V-9", "real": "no"}]) == []


def test_a_review_no_repo_stages_is_named_and_a_treeless_item_still_sorts():
    key = {"V-1": {"review": "r1", "source": "native"}, "V-2": {"review": "r9", "source": "native"}}
    assert sample.unstaged(key, {"r1": "inner"}) == ["r9"]
    items = [{"id": "V-2", "repo": "a", "head_tree": "t"}, {"id": "V-1", "repo": "a", "head_tree": None}]
    assert [x["id"] for x in sample.order(items)] == ["V-1", "V-2"]
