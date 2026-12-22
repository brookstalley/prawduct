"""Guards for `tools/measure-duplicate-calibration.py` (#1170).

The tool re-derives the duplicate matcher's bars, and the bars' comments cite
it, so what it counts as "added" must be what the matcher would group. These
pin that it asks the matcher (word floors and file conditions included) rather
than restating its rules, and that one malformed finding cannot abort a run.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
_TOOL = REPO_ROOT / "tools" / "measure-duplicate-calibration.py"
sys.path.insert(0, str(REPO_ROOT / "plugin"))

from lib import critic_consolidate as cc  # noqa: E402

_spec = importlib.util.spec_from_file_location("measure_duplicate_calibration", _TOOL)
tool = importlib.util.module_from_spec(_spec)
sys.modules["measure_duplicate_calibration"] = tool
_spec.loader.exec_module(tool)

_REC = (
    "Derive the declared command list through the recorder's own reader instead "
    "of re-reading project-state with a second parser"
)


def _finding(fid, goal, title, files, recommendation="r"):
    return {"fid": fid, "goal": goal, "severity": "warning", "title": title,
            "files": files, "recommendation": recommendation}


def _store(tmp_path, findings):
    path = tmp_path / "evidence.jsonl"
    fact = {"kind": "review", "id": "rev-1", "body": {"findings": findings}}
    path.write_text(json.dumps(fact) + "\n" + "not json\n")
    return path


def _added_fids(path, route, bar):
    pairs = tool._pairs(tool._reviews(path), route)
    return sorted(tuple(p["fids"]) for p in tool._added(pairs, route, bar))


def test_the_disjoint_route_counts_only_what_the_matcher_groups(tmp_path):
    """The short-title pair scores title Jaccard 1.0 on disjoint files, so a
    copy of the rule without the matcher's word floor would count it."""
    path = _store(tmp_path, [
        _finding("R-1", "Nothing Is Broken", "The census renders a truncated line", ["a.py"]),
        _finding("R-2", "The Design Is Sound", "The census renders a truncated line", ["t.py"]),
        _finding("R-3", "Everything Is Coherent", "Ordering bug", ["b.py"]),
        _finding("R-4", "Decisions Were Deliberate", "Ordering bug", ["c.py"]),
    ])

    assert _added_fids(path, "disjoint", 0.45) == [("R-1", "R-2")]
    # Agreement with the matcher itself, at the shipped bar.
    groups = cc.likely_duplicate_groups(json.loads(path.read_text().splitlines()[0])["body"]["findings"])
    assert groups == [["R-1", "R-2"]]


def test_the_recommendation_route_reads_the_matchers_file_condition(tmp_path):
    path = _store(tmp_path, [
        _finding("R-1", "Nothing Is Broken", "Partial evidence recorded as whole", ["a.py", "t.py"], _REC),
        _finding("R-2", "The Design Is Sound", "Second home for declared commands", ["a.py"], _REC),
        _finding("R-3", "Everything Is Coherent", "Unrelated wording entirely here", ["z.py"], _REC),
    ])

    # R-1/R-2 share a file; R-3 shares the recommendation but no file.
    assert _added_fids(path, "recommendation", 0.285) == [("R-1", "R-2")]
    assert _added_fids(path, "recommendation", 2.0) == []


def test_a_pair_the_other_routes_already_group_is_not_counted_as_added(tmp_path):
    """Identical titles on shared files group by title Jaccard, so the
    recommendation route adds nothing for them even with identical advice."""
    path = _store(tmp_path, [
        _finding("R-1", "Nothing Is Broken", "The census renders a truncated line", ["a.py"], _REC),
        _finding("R-2", "The Design Is Sound", "The census renders a truncated line", ["a.py"], _REC),
    ])

    assert _added_fids(path, "recommendation", 0.285) == []


def test_a_non_string_recommendation_does_not_abort_the_run(tmp_path, capsys):
    path = _store(tmp_path, [
        _finding("R-1", "Nothing Is Broken", "One", ["a.py"], ["a", "list"]),
        _finding("R-2", "The Design Is Sound", "Two", ["a.py"], {"a": "dict"}),
    ])

    assert tool.main(["--store", str(path)]) == 0
    assert "corpus: 1 review fact(s) with findings" in capsys.readouterr().out


def test_the_route_constant_is_restored_after_a_bar_is_tried(tmp_path):
    path = _store(tmp_path, [
        _finding("R-1", "Nothing Is Broken", "One two three", ["a.py"], _REC),
        _finding("R-2", "The Design Is Sound", "Four five six", ["a.py"], _REC),
    ])
    before = (cc.DUPLICATE_RECOMMENDATION_SIMILARITY, cc.DUPLICATE_DISJOINT_SIMILARITY)

    tool.main(["--store", str(path), "--route", "recommendation", "--show", "0.285"])

    assert (cc.DUPLICATE_RECOMMENDATION_SIMILARITY, cc.DUPLICATE_DISJOINT_SIMILARITY) == before
