import pytest
from src.sector import SectorMembership, membership_asof, rank_pairs


def row(symbol, sector, start, end, available):
    return SectorMembership(symbol, "DCE", sector, start, end, available, "pandadata-documented-record")


def test_later_revision_not_visible_in_past():
    original = row("A", "甲", "20250101", "20260101", "20250101")
    changed = row("A", "乙", "20250101", "20260101", "20251001")
    assert membership_asof([original, changed], "20250601", "20250531") == {("DCE", "A"): "甲"}
    with pytest.raises(ValueError, match="重叠"):
        membership_asof([original, changed], "20251101", "20251031")


def test_boundary_only_one_sector():
    records = [row("A", "甲", "20250101", "20250701", "20241231"),
               row("A", "乙", "20250701", "20260101", "20250630")]
    assert membership_asof(records, "20250630", "20250629") == {("DCE", "A"): "甲"}
    assert membership_asof(records, "20250701", "20250630") == {("DCE", "A"): "乙"}


def test_three_eligible_and_stable_ties():
    members = {("DCE", "A"): "甲", ("DCE", "B"): "甲", ("DCE", "C"): "甲",
               ("DCE", "D"): "乙"}
    scores = {("DCE", "A"): 1., ("DCE", "B"): 1., ("DCE", "C"): -1., ("DCE", "D"): 2.}
    assert rank_pairs(members, scores, ["甲", "乙"]) == {
        "甲": (("DCE", "A"), ("DCE", "C")), "乙": None}
