"""中性安慰剂和有方向基准的合成选择测试，不构成历史回测。"""
import math
import pytest

from src.baselines import equal_weight_candidates, directional_momentum_candidates, placebo_pairs


MEMBERS = {("DCE", "A"): "板1", ("DCE", "B"): "板1", ("DCE", "C"): "板1",
           ("SHF", "CU"): "板2", ("SHF", "AL"): "板2"}
SCORES = {("DCE", "A"): .8, ("DCE", "B"): .1, ("DCE", "C"): -.3,
          ("SHF", "CU"): .4, ("SHF", "AL"): .3}


def test_fixed_pool_weak_sector_is_cash_in_every_selector():
    boards = ["板1", "板2"]
    equal = equal_weight_candidates(MEMBERS, SCORES, boards)
    directional = directional_momentum_candidates(MEMBERS, SCORES, boards)
    placebo = placebo_pairs(MEMBERS, SCORES, boards, replications=1000)
    assert equal == {"板1": (("DCE", "A"), ("DCE", "B"), ("DCE", "C")), "板2": ()}
    assert directional == {"板1": ("DCE", "A"), "板2": None}
    assert len(placebo) == 1000
    assert all(run["板2"] is None and len(set(run["板1"])) == 2 for run in placebo)
    assert all(set(run["板1"]) <= set(equal["板1"]) for run in placebo)


def test_frozen_seed_independent_of_mapping_insertion_and_score_magnitude():
    base = placebo_pairs(MEMBERS, SCORES, ["板1"], replications=30)
    reversed_members = dict(reversed(list(MEMBERS.items())))
    unrelated_magnitudes = {k: v * 10 if k[1] != "C" else -.001 for k, v in SCORES.items()}
    assert placebo_pairs(reversed_members, unrelated_magnitudes, ["板1"], replications=30) == base
    assert placebo_pairs(MEMBERS, SCORES, ["板1"], replications=30, seed=4) != base


def test_directional_only_positive_score_and_deterministic_ties():
    scores = {key: -abs(v) for key, v in SCORES.items()}
    assert directional_momentum_candidates(MEMBERS, scores, ["板1"])["板1"] is None
    scores[("DCE", "A")] = scores[("DCE", "B")] = .2
    assert directional_momentum_candidates(MEMBERS, scores, ["板1"])["板1"] == ("DCE", "A")


def test_nonfinite_scores_and_bad_repetition_refuse_pool():
    with pytest.raises(ValueError, match="非有限"):
        placebo_pairs(MEMBERS, {**SCORES, ("DCE", "A"): math.nan}, ["板1"], replications=1)
    with pytest.raises(ValueError, match="重复次数"):
        placebo_pairs(MEMBERS, SCORES, ["板1"], replications=0)
    with pytest.raises(ValueError, match="唯一"):
        equal_weight_candidates(MEMBERS, SCORES, ["板1", "板1"])
