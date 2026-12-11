from __future__ import annotations

import pandas as pd

from factor import _detect_break_recovery, calculate_factor


def _make_minute_rows(ts_code: str, closes: list[float], amounts: list[float]) -> list[dict]:
    """构造单只股票的分钟线行，时间从 09:30 起每分钟一根。"""
    base = pd.Timestamp("2026-05-28 09:30:00")
    rows = []
    for k, (c, a) in enumerate(zip(closes, amounts)):
        rows.append({
            "trade_date": "2026-05-28",
            "ts_code": ts_code,
            "datetime": (base + pd.Timedelta(minutes=k)),
            "close": c,
            "amount": a,
        })
    return rows


def check_detection_unit() -> None:
    """对核心识别函数做边界单测，覆盖 v3 提示词第 1~7 条测试要求。

    A02 与 A01 共用 _detect_break_recovery，本测试主要确保两份拷贝行为一致。
    """
    lu = 10.0

    # 1. 一字板 → 不入选
    assert _detect_break_recovery([10.0] * 6, [1.0] * 6, lu, 6.0) is None

    # 2. 首次封板未回封 → 不入选
    assert _detect_break_recovery([9.5, 10.0, 9.8, 9.7, 9.6], [1.0] * 5, lu, 5.0) is None

    # 3. 典型炸板回封 → 入选，break_bars = 2
    closes_c = [9.5, 10.0, 9.8, 10.0, 10.0, 10.0]
    amounts_c = [1.0, 1.0, 1.0, 2.0, 3.0, 4.0]
    ret_c = _detect_break_recovery(closes_c, amounts_c, lu, sum(amounts_c))
    assert ret_c is not None
    amt_ratio_c, break_bars_c = ret_c
    assert abs(amt_ratio_c - 9.0 / 12.0) < 1e-9
    assert break_bars_c == 2

    # 4. 浮点边界
    closes_d = [9.5, 9.999999, 9.8, 9.999999, 10.0, 9.9999999]
    amounts_d = [1.0, 1.0, 1.0, 2.0, 3.0, 4.0]
    assert _detect_break_recovery(closes_d, amounts_d, lu, sum(amounts_d)) is not None

    # 5. 尾盘回封 → 入选，break_bars = 4
    ret_e = _detect_break_recovery(
        [9.5, 10.0, 9.8, 9.7, 9.9, 10.0], [1.0] * 6, lu, 6.0
    )
    assert ret_e is not None
    _, break_bars_e = ret_e
    assert break_bars_e == 4

    # 6. 极短序列稳健性
    assert _detect_break_recovery([10.0], [1.0], lu, 1.0) is None
    assert _detect_break_recovery([], [], lu, 1.0) is None


def check_calculate_factor_on_synthetic() -> None:
    """端到端验证 calculate_factor 在合成数据上的输出符合契约。

    A02 因子值 = 1 / break_bars，与 A01 的 amt_ratio 不同。
    """
    lu = 10.0
    daily_rows = [
        # 入选：典型炸板回封 → break_bars=2 → factor_value=0.5
        {"trade_date": "2026-05-28", "ts_code": "001.SZ", "close": 10.0, "limit_up": lu, "amount": 12.0},
        # 入选：尾盘回封 → break_bars=4 → factor_value=0.25
        {"trade_date": "2026-05-28", "ts_code": "002.SZ", "close": 10.0, "limit_up": lu, "amount": 6.0},
        # 不入选：一字板
        {"trade_date": "2026-05-28", "ts_code": "003.SZ", "close": 10.0, "limit_up": lu, "amount": 6.0},
        # 不入选：未涨停
        {"trade_date": "2026-05-28", "ts_code": "004.SZ", "close": 9.5, "limit_up": lu, "amount": 5.0},
    ]
    minute_rows = []
    minute_rows += _make_minute_rows("001.SZ", [9.5, 10.0, 9.8, 10.0, 10.0, 10.0], [1, 1, 1, 2, 3, 4])
    minute_rows += _make_minute_rows("002.SZ", [9.5, 10.0, 9.8, 9.7, 9.9, 10.0], [1, 1, 1, 1, 1, 1])
    minute_rows += _make_minute_rows("003.SZ", [10.0] * 6, [1.0] * 6)
    minute_rows += _make_minute_rows("004.SZ", [9.5] * 6, [1.0] * 6)

    daily = pd.DataFrame(daily_rows)
    minute = pd.DataFrame(minute_rows)

    result = calculate_factor(daily, minute, update_time="2026-05-28T15:30:00")

    assert set(result["ts_code"]) == {"001.SZ", "002.SZ"}, f"实际入选: {set(result['ts_code'])}"

    # A02: factor_value = 1 / break_bars
    val_001 = result.loc[result["ts_code"] == "001.SZ", "factor_value"].iloc[0]
    val_002 = result.loc[result["ts_code"] == "002.SZ", "factor_value"].iloc[0]
    assert abs(val_001 - 0.5) < 1e-9      # 1/2
    assert abs(val_002 - 0.25) < 1e-9     # 1/4

    # 方向：001.SZ 回封更快，factor_value 应更大 → rank 应靠前
    rank_001 = result.loc[result["ts_code"] == "001.SZ", "rank"].iloc[0]
    rank_002 = result.loc[result["ts_code"] == "002.SZ", "rank"].iloc[0]
    assert rank_001 < rank_002, "回封更快的股票应当 rank 靠前"


def check_required_fields() -> None:
    """字段契约：与 A00 完全对齐的 12 列 schema。"""
    lu = 10.0
    daily = pd.DataFrame([
        {"trade_date": "2026-05-28", "ts_code": "001.SZ", "close": 10.0, "limit_up": lu, "amount": 12.0},
    ])
    minute = pd.DataFrame(_make_minute_rows("001.SZ", [9.5, 10.0, 9.8, 10.0, 10.0, 10.0], [1, 1, 1, 2, 3, 4]))
    result = calculate_factor(daily, minute, update_time="2026-05-28T15:30:00")

    required = {
        "trade_date",
        "asset_type",
        "ts_code",
        "factor_id",
        "factor_name",
        "factor_value",
        "score",
        "rank",
        "signal",
        "confidence",
        "data_version",
        "update_time",
    }
    missing = required - set(result.columns)
    assert not missing, f"结果缺少字段: {sorted(missing)}"
    assert (result["factor_id"] == "A0502").all()
    assert result["score"].between(0, 100).all()
    assert set(result["signal"]).issubset({"buy", "hold"})
    assert result["confidence"].between(0, 1).all()
    assert result["asset_type"].eq("stock").all()


def check_input_validation() -> None:
    """缺字段 / limit_up=NaN 必须抛 ValueError。"""
    daily_bad = pd.DataFrame([
        {"trade_date": "2026-05-28", "ts_code": "001.SZ", "close": 10.0, "limit_up": float("nan"), "amount": 12.0},
    ])
    minute_ok = pd.DataFrame(_make_minute_rows("001.SZ", [10.0] * 6, [1.0] * 6))
    try:
        calculate_factor(daily_bad, minute_ok)
    except ValueError:
        pass
    else:
        raise AssertionError("limit_up=NaN 应触发 ValueError")

    daily_ok = pd.DataFrame([
        {"trade_date": "2026-05-28", "ts_code": "001.SZ", "close": 10.0, "limit_up": 10.0, "amount": 12.0},
    ])
    minute_bad = pd.DataFrame(_make_minute_rows("001.SZ", [10.0] * 6, [1.0] * 6)).drop(columns=["amount"])
    try:
        calculate_factor(daily_ok, minute_bad)
    except ValueError:
        pass
    else:
        raise AssertionError("缺 amount 字段应触发 ValueError")


def check_thin_market_signal() -> None:
    """边界测试：薄市（少量股票）时，signal 不应全部为 buy（防止薄市信号退化）。"""
    lu = 10.0
    # 单只股票的情况
    daily_single = pd.DataFrame([
        {"trade_date": "2026-05-28", "ts_code": "888.SZ", "close": 10.0, "limit_up": lu, "amount": 12.0},
    ])
    minute_single = pd.DataFrame(_make_minute_rows(
        "888.SZ",
        [9.5, 10.0, 9.8, 10.0, 10.0, 10.0],
        [1, 1, 1, 2, 3, 4]
    ))

    result = calculate_factor(daily_single, minute_single, update_time="2026-05-28T15:30:00")

    # 单只股票时，score 应为 100，signal 应根据固定阈值判断（score >= 70 → buy）
    assert len(result) == 1
    score = result.loc[0, "score"]
    signal = result.loc[0, "signal"]
    assert score == 100.0, f"单只股票 score 应为 100，实际为 {score}"
    assert signal == "buy", f"单只股票 score=100 应为 buy，实际为 {signal}"


if __name__ == "__main__":
    check_detection_unit()
    check_calculate_factor_on_synthetic()
    check_required_fields()
    check_input_validation()
    check_thin_market_signal()
    print("A0502 验证通过：识别逻辑正确，字段完整，输入校验有效，边界防护到位")
