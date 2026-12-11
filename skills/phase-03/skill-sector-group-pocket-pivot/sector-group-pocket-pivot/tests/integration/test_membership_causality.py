import pandas as pd
from sector_group_pocket_pivot.eligibility import active_l2_memberships


def test_membership_uses_only_information_available_on_analysis_date() -> None:
    members = pd.DataFrame(
        [
            {
                "stock_symbol": "A",
                "l2_code": "801001",
                "in_date": "20260101",
                "out_date": "20260601",
            },
            {"stock_symbol": "B", "l2_code": "801001", "in_date": "20260701", "out_date": None},
        ]
    )
    result = active_l2_memberships(members, pd.Timestamp("2026-05-31"))
    assert result["stock_symbol"].tolist() == ["A"]
