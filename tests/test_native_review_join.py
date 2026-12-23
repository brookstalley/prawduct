"""The blind-verification join (#1197): verdicts are carried by item id, the per-goal table
shows the non-minor share beside the native share, and every rate is over the frozen sheet's
reviews."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / ".prawduct" / "research" / "native-review-paired" / "join.py"
sys.path.insert(0, str(SCRIPT.parent))
_spec = importlib.util.spec_from_file_location("native_review_join", SCRIPT)
join = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(join)

GOAL = "The Design Is Sound"
META = {("r1", "R-1"): (GOAL, "blocking"), ("r1", "R-2"): (GOAL, "warning"), ("r2", "O-1"): (GOAL, "observation")}
STAGES = {"r1": "boundary", "r2": "inner"}
KEY = {
    "V-1": {"review": "r1", "first_source": "native", "critic_fid": "R-1"},
    "V-2": {"review": "r1", "source": "critic", "fid": "R-2"},
    "V-3": {"review": "r2", "source": "native"},
    "V-4": {"review": "r2", "source": "native"},
    "V-5": {"review": "r2", "reraise_by": "native", "earlier_kind": "native", "earlier_review": "r1"},
}
ANSWERS = [  # deliberately out of key order
    {"id": "V-5", "repeats": "no", "real": "yes"},
    {"id": "V-4", "real": "yes", "goal": GOAL, "minor": False},
    {"id": "V-3", "real": "yes", "goal": GOAL, "minor": True},
    {"id": "V-2", "real": "yes", "minor": False},
    # native came first: its side is "first"; the Critic's is "second"
    {"id": "V-1", "same": "yes", "first_real": "yes", "second_real": "yes", "first_goal": GOAL, "minor": False},
]


def test_join_is_by_id_and_tallies_goal_stage_severity():
    r = join.join(KEY, ANSWERS, META, STAGES)
    g = r["goal"][GOAL]
    assert (g["both"], g["critic_only"], g["native_only"], g["native_only_minor"]) == (1, 1, 2, 1)
    assert r["stage"]["boundary"]["both"] == 1 and r["stage"]["inner"]["native_only"] == 2
    assert r["severity"]["blocking"]["also_native"] == 1 and r["severity"]["warning"]["real"] == 1
    assert r["reraise"]["native"]["repeats=no"] == 1
    assert r["reviews"] == 2 and r["missing"] == []


def test_non_minor_share_sits_beside_native_share():
    r = join.join(KEY, ANSWERS, META, STAGES)
    native, non_minor = join.shares(r["goal"][GOAL])
    assert round(native, 2) == 0.75  # (1 both + 2 native-only) of 4
    assert round(non_minor, 2) == 0.67  # drop the one minor native-only: 2 of 3
    assert "native share 75%; non-minor native share 67%" in join.render(r)


def test_denominator_is_the_frozen_sheets_reviews_and_missing_answers_are_named():
    r = join.join(KEY, ANSWERS[:-1], META, STAGES)  # V-1 unanswered
    assert r["missing"] == ["V-1"] and r["reviews"] == 2
    assert r["goal"][GOAL]["both"] == 0
    r = join.join(KEY, ANSWERS, META, {})  # repos no longer hold the reviews
    assert r["unknown_reviews"] == ["r1", "r2"] and "WARNING" in join.render(r)


@pytest.mark.uncacheable("its subject is the script as a standalone `python3 -I` entry point")
def test_runs_from_arguments_alone(tmp_path):
    (tmp_path / "key.json").write_text(json.dumps(KEY))
    (tmp_path / "a.json").write_text(json.dumps(ANSWERS))
    out = subprocess.run([sys.executable, "-I", str(SCRIPT), "--key", str(tmp_path / "key.json"),
                          "--answers", str(tmp_path / "a.json")], capture_output=True, text=True)
    assert out.returncode == 0 and "reviews 2" in out.stdout


def test_a_weighted_sample_scales_each_stratum_to_its_population_and_names_only_sampled_misses():
    # V-3 and V-4 are a stratum of 10 native findings; only V-3 was sampled. V-2 is a census.
    doc = {"strata": {"real/inner/native": {"population": 10, "ids": ["V-3"]},
                      "real/boundary/critic": {"population": 1, "ids": ["V-2"]},
                      "pair/boundary/pair": {"population": 1, "ids": ["V-1"]}}}
    answers = [a for a in ANSWERS if a["id"] != "V-1"]  # V-1 sampled, unanswered
    weights = join.stratum_weights(doc, set(join.latest(answers)))
    assert weights == {"V-3": 10.0, "V-2": 1.0, "V-1": 0.0}
    r = join.join(KEY, answers, META, STAGES, weights)
    g = r["goal"][GOAL]
    assert (g["critic_only"], g["native_only"], g["native_only_minor"]) == (1, 10, 10)
    assert r["missing"] == ["V-1"] and r["items"] == 3 and r["sampled_from"] == 5
    assert "a weighted sample of the sheet's 5 items" in join.render(r)


class _Cycle:
    """A stand-in for random.Random, deterministic: the resampling is the subject, not the generator."""

    def __init__(self):
        self.n = 0

    def choice(self, items):
        self.n += 1
        return items[(self.n // 3) % len(items)]  # runs of repeats, so some resamples differ


def test_bootstrap_resamples_only_sampled_strata():
    census = {"strata": {"all": {"population": 5, "ids": sorted(KEY)}}}
    (low, high), _, draws = join.bootstrap(KEY, ANSWERS, META, STAGES, census, reps=20, rng=_Cycle())[GOAL]
    assert low == high == 0.75 and draws == 20  # nothing resampled: the census share, exactly
    sampled = {"strata": {"natives": {"population": 40, "ids": ["V-3", "V-4"]},
                          "rest": {"population": 2, "ids": ["V-1", "V-2"]}}}
    a = join.bootstrap(KEY, ANSWERS, META, STAGES, sampled, reps=50, rng=_Cycle())
    _, (nm_low, nm_high), _ = a[GOAL]
    assert nm_low < nm_high  # V-3 is minor and V-4 is not, so resampling them moves the non-minor share
    rendered = join.render(join.join(KEY, ANSWERS, META, STAGES, join.stratum_weights(sampled, set(KEY))), a)
    assert "95% intervals" in rendered and "non-minor native share" in rendered


def test_a_resample_that_drops_a_sparse_goal_adds_no_draw_and_the_interval_says_so():
    other = "Nothing Is Broken"
    key = dict(KEY, **{"V-6": {"review": "r2", "source": "native"}})
    answers = ANSWERS + [{"id": "V-6", "real": "yes", "goal": other, "minor": False}]
    # V-6 is the only finding of its goal, sampled beside V-3 from a stratum of 20.
    doc = {"strata": {"sparse": {"population": 20, "ids": ["V-3", "V-6"]},
                      "rest": {"population": 4, "ids": ["V-1", "V-2", "V-4", "V-5"]}}}
    cis = join.bootstrap(key, answers, META, STAGES, doc, reps=12, rng=_Cycle())
    assert 0 < cis[other][2] < 12  # some resamples hold only V-3: those leave the goal undefined
    r = join.join(key, answers, META, STAGES, join.stratum_weights(doc, set(join.latest(answers))))
    assert f"(over {cis[other][2]} of 12 resamples)" in join.render(r, cis, reps=12)


def test_a_sampled_stratum_with_no_answer_is_named():
    doc = {"strata": {"a": {"population": 9, "ids": ["V-1", "V-2"]}, "b": {"population": 3, "ids": ["V-9"]}}}
    assert join.unanswered_strata(doc, {"V-2"}) == ["b"]
