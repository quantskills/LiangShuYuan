"""源审计测试：合成单日输入只用于反证历史覆盖，绝非回测。"""
import csv
from datetime import date, timedelta
from pathlib import Path
from src.source_audit import audit, inspect_market, inspect_reference_records, method_matches_dataset, valid_day

ROOT = Path(__file__).resolve().parents[1]


def preview_rows():
    base={"date":"20250702","settlement":"101","pre_settlement":"100","day_session_open":"100","volume":"100000","open_interest":"50000","limit_up":"200","limit_down":"50"}
    return [dict(base,symbol="A2509.DCE" if i==0 else f"T{i}2509.DCE") for i in range(11)]


def fake_dominant(daily):
    # 测试专用：人为构造的映射，绝不作为源数据或真实主力输出保存。
    return [{"date": row["date"], "underlying_symbol": row["symbol"].split("2")[0],
             "symbol": row["symbol"]} for row in daily]


def test_valid_calendar_day_rejects_impossible_dates():
    assert valid_day("20250702")
    assert not valid_day("20250230")
    assert not valid_day("2025-07-02")


def test_one_day_synthetic_sample_cannot_pass_minimum_history():
    rows = preview_rows()
    result = inspect_market(rows, fake_dominant(rows))
    assert result["daily_rows"] == 11 and result["unique_days"] == 1
    assert any("INSUFFICIENT_DAYS: 1" in issue for issue in result["issues"])


def test_duplicate_market_keys_and_missing_contract_fail():
    rows = preview_rows()
    result = inspect_market(rows + [rows[0]], fake_dominant(rows) + [
        {"date": "20250702", "underlying_symbol": "XX", "symbol": "XX2509.DCE"}])
    assert any("DUPLICATE_DAILY" in issue for issue in result["issues"])
    assert any("MISSING_DOMINANT_CONTRACT_DAILY" in issue for issue in result["issues"])


def test_nan_daily_liquidity_and_prices_are_rejected():
    rows = preview_rows()
    bad = [dict(x) for x in rows]
    bad[0]["volume"] = "NaN"
    bad[1]["settlement"] = "NaN"
    result = inspect_market(bad, fake_dominant(rows))
    assert sum("BAD_DAILY" in issue for issue in result["issues"]) == 2


def test_60_returns_plus_252_oos_requires_313_price_dates():
    day = date(2024, 1, 2)
    rows = []
    template = preview_rows()[0]
    while len(rows) < 313:
        if day.weekday() < 5:
            rows.append({**template, "date": day.strftime("%Y%m%d")})
        day += timedelta(days=1)
    extra = rows.pop()
    dominant = [{"date": r["date"], "underlying_symbol": "A", "symbol": "A2509.DCE"} for r in rows]
    result = inspect_market(rows, dominant)
    assert any("312 unique days < 313" in x for x in result["issues"])
    rows.append(extra)
    dominant.append({"date": rows[-1]["date"], "underlying_symbol": "A", "symbol": "A2509.DCE"})
    result = inspect_market(rows, dominant)
    assert not any("INSUFFICIENT_DAYS" in x for x in result["issues"])


def test_fee_point_in_time_intervals_must_not_overlap():
    r = {"symbol_or_underlying": "A", "effective_from": "20250101", "effective_to": "20250801",
         "available_at": "20250101", "fee_open": "1", "fee_close": "1", "fee_close_today": "3",
         "fee_unit": "per_lot", "tick_size": "1", "source_id": "synthetic-A"}
    later = {**r, "effective_from": "20250701", "source_id": "synthetic-B"}
    assert any("OVERLAPPING_VERSIONS" in x for x in inspect_reference_records([r, later], "fee"))
    assert not inspect_reference_records([r, {**later, "effective_from": "20250801", "effective_to": "20260101"}], "fee")


def test_nonfinite_or_missing_fee_rule_is_not_usable():
    r = {"symbol_or_underlying": "A", "effective_from": "20250101", "effective_to": "20250801",
         "available_at": "20250101", "fee_open": "NaN", "fee_close": "1", "fee_close_today": "3",
         "fee_unit": "per_lot", "tick_size": "1", "source_id": "synthetic"}
    assert any("BAD_RULE_VALUE" in x for x in inspect_reference_records([r], "fee"))
    assert any("BAD_EFFECTIVE_DATE" in x for x in inspect_reference_records(
        [{**r, "effective_to": "20250230"}], "fee"))


def test_manifest_methods_reject_equity_option_and_futures_metadata_fee_substitution():
    assert method_matches_dataset("raw/future_daily.csv", "get_future_daily")
    assert method_matches_dataset("raw/dominant.csv", "get_future_dominant")
    assert method_matches_dataset("raw/future_min.csv", "get_future_min")
    assert not method_matches_dataset("raw/future_min.csv", "get_future_daily")
    for path, method in (
        ("config/fees.csv", "get_option_underlying_detail"),
        ("config/fees.csv", "get_future_detail_all"),
        ("config/fees.csv", "get_future_daily"),
        ("config/sector_membership.csv", "get_industry_constituents"),
        ("config/sector_membership.csv", "get_future_detail_all"),
        ("config/contract_rules.csv", "get_option_underlying_detail"),
        ("raw/future_daily.csv", "get_future_daily_post"),
    ):
        assert not method_matches_dataset(path, method), (path, method)
    # 形式匹配本身仍不认证字段、公布时点与许可；audit() 永不自动设 source_ready=true。


def test_real_price_project_still_rejects_missing_rules_and_full_license_manifest():
    result = audit(ROOT)
    assert not result["source_ready"]
    assert not result["verified_paths"]
    assert "MISSING: raw/manifest.csv" in result["issues"]
    assert (ROOT / 'raw/future_daily.csv').is_file()
    assert (ROOT / 'raw/future_min.csv').is_file()
    assert "MISSING: raw/future_daily.csv" not in result["issues"]
    assert "MISSING: raw/future_min.csv" not in result["issues"]
    assert "MISSING: config/fees.csv" in result["issues"]
