# -*- coding: utf-8 -*-
"""龙虎榜席位识别 + 策略回测 —— 离线测试（≥20 用例）"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

if hasattr(sys.stdout, "buffer"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))

import backtest as BT  # noqa: E402
import seat_identify as SI  # noqa: E402
import signal_logic as SL  # noqa: E402
import build as B  # noqa: E402
import render as R  # noqa: E402


def _detail() -> pd.DataFrame:
    """合成席位明细：A 机构买+游资买，B 游资净卖，C 无信号。"""
    return pd.DataFrame([
        # A：机构 1.2 亿净买 + 中信溧阳路 0.8 亿净买
        {"symbol": "600000.SH", "date": "20260914", "agency": "机构专用", "b_value": 1.2e8, "s_value": 0.3e8},
        {"symbol": "600000.SH", "date": "20260914", "agency": "中信证券股份有限公司上海溧阳路证券营业部", "b_value": 0.8e8, "s_value": 0.0},
        # B：东财拉萨 0.5 买 0.6 卖 → 游资净卖
        {"symbol": "300001.SZ", "date": "20260914", "agency": "东方财富证券股份有限公司拉萨团结路第二证券营业部", "b_value": 0.5e8, "s_value": 0.6e8},
        # C：普通营业部 → 无信号
        {"symbol": "002001.SZ", "date": "20260914", "agency": "招商证券股份有限公司深圳福民路证券营业部", "b_value": 0.3e8, "s_value": 0.1e8},
    ])


def test_seat_institution():
    m = SI.match_seat("机构专用")
    assert m["category"] == "机构", m
    assert SI.is_institution("机构专用")
    print("✅ test_seat_institution")


def test_seat_north():
    m = SI.match_seat("深股通专用")
    assert m["category"] == "北向", m
    print("✅ test_seat_north")


def test_seat_famous_hotmoney():
    m = SI.match_seat("中信证券股份有限公司上海溧阳路证券营业部")
    assert m["category"] == "著名游资", m
    assert m["seat_name"] == "中信溧阳路", m
    assert m["tier"] == "S", m
    assert SI.is_famous_hotmoney("中信证券股份有限公司上海溧阳路证券营业部")
    print("✅ test_seat_famous_hotmoney（著名游资+身份+量级）")


def test_seat_quant():
    m = SI.match_seat("华鑫证券有限责任公司上海分公司")
    assert m["category"] == "量化", m
    print("✅ test_seat_quant")


def test_seat_ordinary():
    m = SI.match_seat("招商证券股份有限公司深圳福民路证券营业部")
    assert m["category"] == "普通", m
    print("✅ test_seat_ordinary")


def test_seat_empty():
    m = SI.match_seat(None)
    assert m["category"] == "普通" and m["seat_name"] == "", m
    print("✅ test_seat_empty")


def test_seat_zhangmengzhu():
    # 章盟主席位识别（上海江苏路）
    m = SI.match_seat("国泰君安证券股份有限公司上海江苏路证券营业部")
    assert m["category"] == "著名游资" and "章盟主" in m["note"], m
    print("✅ test_seat_zhangmengzhu（章盟主席位）")


def test_seat_yangjia():
    # 炒股养家席位识别（上海宛平南路）
    m = SI.match_seat("华鑫证券有限责任公司上海宛平南路证券营业部")
    assert m["seat_name"] == "华鑫宛平南路(炒股养家)", m
    print("✅ test_seat_yangjia（炒股养家席位）")


def test_seat_longest_match_priority():
    # 拉萨团结路 应命中更具体条目，而非"拉萨"泛条目
    m = SI.match_seat("东方财富证券股份有限公司拉萨团结路第二证券营业部")
    assert m["seat_name"] == "东财拉萨团结路", m
    print("✅ test_seat_longest_match_priority（最长子串优先）")


def test_library_size():
    s = SI.library_size()
    assert s["seed"] >= 30, s
    print(f"✅ test_library_size（库规模 {s['seed']}）")


def test_build_pool_nets():
    pool = SL.build_pool(_detail())
    a = pool[pool["symbol"] == "600000.SH"].iloc[0]
    assert abs(a["inst_net"] - 0.9e8) < 1, a["inst_net"]
    assert abs(a["hotmoney_net"] - 0.8e8) < 1, a["hotmoney_net"]
    assert a["signal_type"] == "机构+游资共振", a["signal_type"]
    b = pool[pool["symbol"] == "300001.SZ"].iloc[0]
    assert b["hotmoney_net"] < 0, b["hotmoney_net"]
    assert b["signal_type"] == "无信号", b["signal_type"]
    print("✅ test_build_pool_nets（机构0.9亿/游资0.8亿净买，共振识别）")


def test_standard_output():
    out = SL.to_standard_output(SL.build_pool(_detail()), update_time="2026-09-14 00:00:00")
    assert set(SL.OUTPUT_COLUMNS).issubset(out.columns)
    assert out["build_id"].eq("LHBS").all()
    assert out["data_version"].eq(SL.DATA_VERSION).all()
    summ = out[out["result_type"] == "lhb_summary"]
    assert len(summ) == 1
    s = json.loads(summ.iloc[0]["result_json"])
    assert s["n_inst_signal"] >= 1 and s["n_hotmoney_signal"] >= 1
    for j in out["result_json"]:
        json.loads(j)
    print("✅ test_standard_output（标准列+汇总行+JSON 全可解析）")


def test_validate_input_ok():
    B.validate_input(_detail())
    print("✅ test_validate_input_ok")


def test_validate_input_none():
    try:
        B.validate_input(None)
        raise AssertionError("应报错")
    except ValueError:
        pass
    print("✅ test_validate_input_none")


def test_validate_input_missing():
    try:
        B.validate_input(_detail().drop(columns=["agency"]))
        raise AssertionError("应报错")
    except ValueError as e:
        assert "缺少必要字段" in str(e)
    print("✅ test_validate_input_missing")


def test_validate_input_wrong_type():
    try:
        B.validate_input(["x"])
        raise AssertionError("应报错")
    except TypeError:
        pass
    print("✅ test_validate_input_wrong_type")


def test_backtest_future_returns():
    pool = SL.build_pool(_detail())
    # 模拟涨停次日高开：T日(09-14)收盘10.0，T+1(09-15)开盘10.2
    daily = pd.DataFrame([
        {"symbol": "600000.SH", "date": "2026-09-14", "open": 9.8, "close": 10.0},
        {"symbol": "600000.SH", "date": "2026-09-15", "open": 10.2, "close": 10.5},
        {"symbol": "600000.SH", "date": "2026-09-16", "open": 10.5, "close": 11.0},
        {"symbol": "600000.SH", "date": "2026-09-17", "open": 11.0, "close": 10.8},
        {"symbol": "600000.SH", "date": "2026-09-18", "open": 10.8, "close": 11.5},
        {"symbol": "600000.SH", "date": "2026-09-21", "open": 11.5, "close": 12.0},
        {"symbol": "300001.SZ", "date": "2026-09-14", "open": 20.0, "close": 20.0},
        {"symbol": "300001.SZ", "date": "2026-09-15", "open": 19.5, "close": 19.5},
    ])
    daily["date"] = pd.to_datetime(daily["date"])
    bt = BT.compute_future_returns(pool, daily, [1, 5])
    a = bt[bt["symbol"] == "600000.SH"].iloc[0]
    # 买入价 = T+1 开盘 10.2：ret_1d = close(T+1)/open(T+1)-1，ret_5d = close(T+5)/open(T+1)-1
    assert abs(a["ret_1d"] - (10.5 / 10.2 - 1)) < 1e-6, a["ret_1d"]
    assert abs(a["ret_5d"] - (12.0 / 10.2 - 1)) < 1e-6, a["ret_5d"]
    print("✅ test_backtest_future_returns（T+1开盘价买入，已消除涨停封板失真）")


def test_backtest_run():
    pool = SL.build_pool(_detail())
    daily = pd.DataFrame([
        {"symbol": "600000.SH", "date": "2026-09-14", "open": 10.0, "close": 10.0},
        {"symbol": "600000.SH", "date": "2026-09-15", "open": 10.5, "close": 10.5},
        {"symbol": "600000.SH", "date": "2026-09-16", "open": 11.0, "close": 11.0},
        {"symbol": "600000.SH", "date": "2026-09-17", "open": 10.8, "close": 10.8},
        {"symbol": "600000.SH", "date": "2026-09-18", "open": 11.5, "close": 11.5},
        {"symbol": "600000.SH", "date": "2026-09-21", "open": 12.0, "close": 12.0},
        {"symbol": "300001.SZ", "date": "2026-09-14", "open": 20.0, "close": 20.0},
        {"symbol": "300001.SZ", "date": "2026-09-15", "open": 19.5, "close": 19.5},
        {"symbol": "002001.SZ", "date": "2026-09-14", "open": 30.0, "close": 30.0},
        {"symbol": "002001.SZ", "date": "2026-09-15", "open": 30.3, "close": 30.3},
    ])
    daily["date"] = pd.to_datetime(daily["date"])
    res = BT.run_backtest(pool, daily, [1, 5])
    assert res["n"] == 3
    assert "机构+游资共振" in res["groups"]
    assert "全榜基准" in res["groups"]
    assert "ic" in res and "inst_net" in res["ic"]
    txt = BT.backtest_report_text(res)
    assert "机构+游资共振" in txt and "IC" in txt
    print("✅ test_backtest_run（分组+超额+IC+报告文本）")


def test_spearman():
    a = np.array([1, 2, 3, 4, 5.0])
    b = np.array([2, 4, 6, 8, 10.0])
    assert abs(BT._spearman(a, b) - 1.0) < 1e-6
    c = np.array([5, 4, 3, 2, 1.0])
    assert abs(BT._spearman(a, c) + 1.0) < 1e-6
    print("✅ test_spearman（+1 / -1 完美秩相关）")


def test_ttest():
    x = np.array([1, 2, 3, 4, 5.0])
    t = BT._ttest_1samp(x)
    assert t > 0, t
    print("✅ test_ttest")


def test_win_rate():
    x = np.array([1, -1, 2, -2, 3.0])
    assert abs(BT._win_rate(x) - 0.6) < 1e-6
    print("✅ test_win_rate")


def test_render_html():
    out = SL.to_standard_output(SL.build_pool(_detail()), update_time="2026-09-14 00:00:00")
    h = R.render_html(out)
    assert "<html" in h and "机构净买" in h
    bt = BT.run_backtest(SL.build_pool(_detail()),
                         pd.DataFrame([{"symbol": "600000.SH", "date": "2026-09-14", "open": 10.0, "close": 10.0}]),
                         [1])
    hb = R.render_backtest_html(bt)
    assert "<html" in hb and "回测" in hb
    print("✅ test_render_html（看板+回测报告）")


def test_run_offline():
    res = B.run(_detail(), config={"write": False, "do_backtest": False,
                                   "update_time": "2026-09-14 00:00:00"})
    assert res["summary"]["n_stocks"] == 3
    assert res["summary"]["n_inst_signal"] >= 1
    assert res["result"]["build_id"].eq("LHBS").all()
    print("✅ test_run_offline（离线注入不联网）")


def test_production_parquet_if_present():
    root = Path(__file__).resolve().parents[2]
    pq = root / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present (no parquet)")
        return
    df = pd.read_parquet(pq)
    assert len(df) > 0
    assert set(SL.OUTPUT_COLUMNS).issubset(df.columns)
    assert df["data_version"].eq(SL.DATA_VERSION).all()
    print("✅ test_production_parquet_if_present")


def main():
    tests = [
        test_seat_institution, test_seat_north, test_seat_famous_hotmoney,
        test_seat_quant, test_seat_ordinary, test_seat_empty,
        test_seat_zhangmengzhu, test_seat_yangjia,
        test_seat_longest_match_priority, test_library_size,
        test_build_pool_nets, test_standard_output,
        test_validate_input_ok, test_validate_input_none,
        test_validate_input_missing, test_validate_input_wrong_type,
        test_backtest_future_returns, test_backtest_run,
        test_spearman, test_ttest, test_win_rate,
        test_render_html, test_run_offline, test_production_parquet_if_present,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
