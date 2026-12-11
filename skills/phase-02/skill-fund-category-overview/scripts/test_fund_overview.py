#!/usr/bin/env python3
"""
fund_overview 集成测试 — 基于真实 PandaAI 数据

所有测试调用真实 API，使用环境变量中的账号信息。

Usage:
  export PANDA_DATA_USERNAME="..."
  export PANDA_DATA_PASSWORD="..."
  python test_fund_overview.py
"""

from __future__ import annotations

import os
import sys
import traceback

import pandas as pd

# 加入脚本目录
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, SCRIPT_DIR)

from fund_overview import (
    pandata_login,
    fetch_all_funds,
    process_funds,
    build_cross_table,
    build_size_distribution,
    compute_fund_scale,
    build_fee_distribution,
    build_status_distribution,
    apply_filters,
    generate_insights,
    ReportData,
    _status_label,
    FundStatus,
    FundSubType,
    FEE_BINS,
    FEE_LABELS,
)

# ── 测试计数器 ────────────────────────────────────────

passed = 0
failed = 0


def assert_eq(actual, expected, msg: str):
    global passed, failed
    if actual == expected:
        passed += 1
        print(f"  ✅ {msg}")
    else:
        failed += 1
        print(f"  ❌ {msg}")
        print(f"      期望: {expected!r}")
        print(f"      实际: {actual!r}")


def assert_true(cond: bool, msg: str):
    global passed, failed
    if cond:
        passed += 1
        print(f"  ✅ {msg}")
    else:
        failed += 1
        print(f"  ❌ {msg}")


def assert_gt(val, threshold, msg: str):
    global passed, failed
    if val > threshold:
        passed += 1
        print(f"  ✅ {msg} ({val})")
    else:
        failed += 1
        print(f"  ❌ {msg}: {val} <= {threshold}")


# ── 测试用例 ──────────────────────────────────────────


def test_01_login():
    """测试 PandaAI 登录。"""
    print("\n📌 测试 1: 登录")
    try:
        token = pandata_login()
        assert_true(len(token) > 20, "token 长度 > 20")
        assert_true(token.startswith("eyJ"), "token 以 eyJ 开头(JWT)")
    except Exception as e:
        failed += 1
        print(f"  ❌ 登录失败: {e}")
        traceback.print_exc()


def test_02_fetch_all_funds():
    """测试 getAllFunds 数据获取。"""
    print("\n📌 测试 2: 全量基金数据获取")
    try:
        token = pandata_login()
        df = fetch_all_funds(token)
        assert_gt(len(df), 30000, "基金总数 > 30,000")
        required_cols = {
            "symbol", "fund_type", "m_fee", "c_fee", "status", "name",
        }
        for col in required_cols:
            assert_true(col in df.columns, f"包含必需字段 {col}")
        # 关键字段非空检查
        assert_true(df["symbol"].notna().all(), "symbol 全部非空")
        assert_true(df["fund_type"].notna().all(), "fund_type 全部非空")
    except Exception as e:
        failed += 1
        print(f"  ❌ 获取数据失败: {e}")
        traceback.print_exc()


def test_03_process_funds():
    """测试数据处理逻辑。"""
    print("\n📌 测试 3: 数据处理")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)

        # 派生字段存在
        assert_true("total_fee" in df.columns, "total_fee 字段存在")
        assert_true("fee_bin" in df.columns, "fee_bin 字段存在")
        assert_true("status_cn" in df.columns, "status_cn 字段存在")
        for st in FundSubType:
            assert_true(
                st.name.lower() in df.columns,
                f"{st.name} 标签字段存在",
            )

        # 费率计算正确
        sample = df.head(10)
        for _, r in sample.iterrows():
            expected_fee = (r["m_fee"] or 0) + (r["c_fee"] or 0)
            assert_eq(r["total_fee"], expected_fee, f"{r['symbol']} total_fee 正确")

        # 状态映射全覆盖
        actual_statuses = set(df["status_cn"].unique())
        expected_statuses = {"运作中", "已终止/清盘", "暂停/未成立"}
        for s in expected_statuses:
            assert_true(s in actual_statuses, f"状态 {s} 存在")

        # ETF 匹配
        etf_count = df[df["etf"]].shape[0]
        assert_gt(etf_count, 3000, f"ETF 数量 > 3000（实际 {etf_count}）")
    except Exception as e:
        failed += 1
        print(f"  ❌ 数据处理失败: {e}")
        traceback.print_exc()


def test_04_build_cross_table():
    """测试分类交叉表。"""
    print("\n📌 测试 4: 分类交叉表")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)
        cross = build_cross_table(df)

        assert_true("基金类型" in cross.columns, "交叉表含基金类型列")
        assert_true("总数" in cross.columns, "交叉表含总数列")
        for st in FundSubType:
            assert_true(st.name in cross.columns, f"交叉表含 {st.name} 列")
        assert_gt(len(cross), 5, "交叉表行数 > 5（至少 5 个以上的基金类型）")

        # 各类型总数之和等于全量
        assert_eq(
            cross["总数"].sum(), len(df), "交叉表总数之和 = 全量基金数",
        )
    except Exception as e:
        failed += 1
        print(f"  ❌ 交叉表失败: {e}")
        traceback.print_exc()


def test_05_build_size_distribution():
    """测试规模分布表（真实 API）。"""
    print("\n📌 测试 5: 规模分布")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)
        sd = build_size_distribution(df)

        assert_true("基金类型" in sd.columns, "规模分布含基金类型列")
        assert_true("总规模(亿)" in sd.columns, "规模分布含总规模(亿)列（规模口径）")
        assert_true("规模占比(%)" in sd.columns, "规模分布含规模占比列")
        assert_true("基金数量" in sd.columns, "规模分布含基金数量列")
        assert_true("数量占比(%)" in sd.columns, "规模分布含数量占比列")
        assert_eq(sd["基金数量"].sum(), len(df), "规模分布数量之和 = 全量")
        # 占比之和 ≈ 100%（规模口径存在时校验规模占比）
        if sd["总规模(亿)"].sum() > 0:
            assert_true(
                abs(sd["规模占比(%)"].sum() - 100) < 0.1,
                f"规模占比之和 ≈ 100%（实际 {sd['规模占比(%)'].sum():.2f}%）",
            )
        # 覆盖率信息存在（可能未全量覆盖）
        coverage = sd.attrs.get("scale_coverage")
        assert_true(coverage is not None and coverage[0] <= coverage[1],
                    f"规模覆盖率有效: {coverage}")
    except Exception as e:
        failed += 1
        print(f"  ❌ 规模分布失败: {e}")
        traceback.print_exc()


def test_06_build_fee_distribution():
    """测试费率分布表。"""
    print("\n📌 测试 6: 费率分布")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)
        fd = build_fee_distribution(df)

        assert_true("费率区间" in fd.columns, "费率分布含费率区间列")
        assert_true("基金数量" in fd.columns, "费率分布含基金数量列")

        # 分档数与 FEE_LABELS 一致
        assert_eq(len(fd), len(FEE_LABELS), "费率档数 = FEE_LABELS 长度")
        # 数量之和 = 全量
        assert_eq(fd["基金数量"].sum(), len(df), "费率分布数量之和 = 全量")
    except Exception as e:
        failed += 1
        print(f"  ❌ 费率分布失败: {e}")
        traceback.print_exc()


def test_07_build_status_distribution():
    """测试状态分布表。"""
    print("\n📌 测试 7: 状态分布")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)
        sd = build_status_distribution(df)

        assert_true("状态" in sd.columns, "状态分布含状态列")
        assert_eq(sd["基金数量"].sum(), len(df), "状态分布数量之和 = 全量")

        # 运作中占大多数
        live_row = sd[sd["状态"] == "运作中"]
        assert_eq(len(live_row), 1, "存在'运作中'行")
        live_pct = live_row.iloc[0]["占比(%)"]
        assert_gt(live_pct, 80, f"运作中占比 > 80%（实际 {live_pct}%）")
    except Exception as e:
        failed += 1
        print(f"  ❌ 状态分布失败: {e}")
        traceback.print_exc()


def test_08_apply_filters():
    """测试过滤逻辑。"""
    print("\n📌 测试 8: 过滤逻辑")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)

        # 1. --fund-type ETF
        class Args:
            fund_type = "ETF"
            symbol = None
            search = None

        filtered, desc = apply_filters(df, Args())
        assert_gt(len(filtered), 3000, f"ETF 过滤 > 3000（实际 {len(filtered)}）")
        assert_true("子类=ETF" in desc, "描述含子类=ETF")

        # 2. --fund-type 股票型
        Args.fund_type = "股票型"
        filtered2, desc2 = apply_filters(df, Args())
        assert_gt(len(filtered2), 7000, f"股票型过滤 > 7000（实际 {len(filtered2)}）")
        assert_true("类型=股票型" in desc2, "描述含类型=股票型")

        # 3. --symbol
        Args.symbol = "000001.OF"
        Args.fund_type = None
        filtered3, desc3 = apply_filters(df, Args())
        assert_eq(len(filtered3), 1, "symbol 过滤返回 1 只")

        # 4. --search
        Args.symbol = None
        Args.search = "华夏"
        filtered4, desc4 = apply_filters(df, Args())
        assert_gt(len(filtered4), 500, f"搜索'华夏' > 500（实际 {len(filtered4)}）")
        assert_true("搜索" in desc4, "描述含搜索关键词")
    except Exception as e:
        failed += 1
        print(f"  ❌ 过滤测试失败: {e}")
        traceback.print_exc()


def test_09_fund_status_enum():
    """测试 FundStatus 枚举。"""
    print("\n📌 测试 9: FundStatus 枚举")
    assert_eq(_status_label("L"), "运作中", "L→运作中")
    assert_eq(_status_label("D"), "已终止/清盘", "D→已终止/清盘")
    assert_eq(_status_label("I"), "暂停/未成立", "I→暂停/未成立")
    assert_eq(_status_label("X"), "未知", "未知状态→'未知'")
    assert_eq(FundStatus.LIVE.label, "运作中", "LIVE.label")
    assert_eq(FundStatus.DELISTED.label, "已终止/清盘", "DELISTED.label")


def test_10_fee_bins_structure():
    """测试费率分档配置一致性。"""
    print("\n📌 测试 10: 费率分档配置")
    # bins 比 labels 多 1
    assert_eq(len(FEE_BINS), len(FEE_LABELS) + 1, "bins 比 labels 多 1")
    # bins 单调递增
    for i in range(1, len(FEE_BINS)):
        assert_true(
            FEE_BINS[i] > FEE_BINS[i - 1],
            f"FEE_BINS 单调递增: {FEE_BINS[i]} > {FEE_BINS[i-1]}",
        )


def test_11_insights():
    """测试 AI 洞察生成。"""
    print("\n📌 测试 11: AI 洞察")
    try:
        token = pandata_login()
        raw = fetch_all_funds(token)
        df = process_funds(raw)
        data = ReportData(
            df=df,
            cross=build_cross_table(df),
            size_dist=build_size_distribution(df),
            fee_dist=build_fee_distribution(df),
            status_dist=build_status_distribution(df),
        )
        insights = generate_insights(data)
        assert_gt(len(insights), 2, f"洞察条数 > 2（实际 {len(insights)}）")
        for ins in insights:
            assert_true(len(ins) > 10, f"每条洞察有内容: {ins[:30]}...")
        has_market = any("混合型" in i or "债券型" in i or "股票型" in i for i in insights)
        assert_true(has_market, "洞察包含基金类型分析")
        has_etf = any("ETF" in i for i in insights)
        assert_true(has_etf, "洞察包含 ETF 分析")
    except Exception as e:
        failed += 1
        print(f"  ❌ 洞察测试失败: {e}")
        traceback.print_exc()


# ── 纯本地 mock 测试（不依赖真实账号） ─────────────────────


def _mock_fund_df():
    """构造带份额/净值的迷你基金表，用于验证规模计算。"""
    return pd.DataFrame({
        "symbol": ["A1", "A2", "B1", "B2", "C1"],
        "name": ["甲混合", "乙混合", "丙债券", "丁债券", "戊股票"],
        "fund_type": ["混合型", "混合型", "债券型", "债券型", "股票型"],
        "m_fee": [1.2, 1.0, 0.3, 0.3, 1.5],
        "c_fee": [0.2, 0.2, 0.1, 0.1, 0.25],
        "status": ["L", "L", "L", "D", "L"],
        "issue_amount": ["10", "20", "30", "40", None],  # 亿份
        "unit_nav": [1.5, 2.0, 1.1, 1.2, None],               # 单位净值
        "net_asset": [15.0, 40.0, 33.0, 48.0, None],          # 亿元
    })


def test_12_size_distribution_mock():
    """纯本地：验证规模=份额×净值、按类型汇总、覆盖率。"""
    print("\n📌 测试 12: 规模分布（mock，不依赖账号）")
    df = _mock_fund_df()
    sd = build_size_distribution(df)

    # 混合型 = 15 + 40 = 55 亿；债券型 = 33 + 48 = 81 亿；股票型无数据
    mix_row = sd[sd["基金类型"] == "混合型"].iloc[0]
    bond_row = sd[sd["基金类型"] == "债券型"].iloc[0]
    stock_row = sd[sd["基金类型"] == "股票型"].iloc[0]
    assert_eq(mix_row["总规模(亿)"], 55.0, "混合型总规模 = 55 亿")
    assert_eq(bond_row["总规模(亿)"], 81.0, "债券型总规模 = 81 亿")
    assert_eq(stock_row["总规模(亿)"], 0.0, "股票型（无规模数据）总规模 = 0")

    # 规模占比：混合型 55/136 ≈ 40.44%
    assert_eq(mix_row["规模占比(%)"], 40.44, "混合型规模占比 40.44%")
    assert_eq(bond_row["规模占比(%)"], 59.56, "债券型规模占比 59.56%")

    # 数量口径：混合 2/5 = 40%（数量为该类型全部基金，不重复计数）
    assert_eq(mix_row["数量占比(%)"], 40.0, "混合型数量占比 40%")
    assert_eq(int(sd["基金数量"].sum()), 5, "各类型基金数量之和 = 全量（无重复计数）")

    # 覆盖率 = 有规模数据 4 / 全量 5
    assert_eq(sd.attrs["scale_coverage"], (4, 5), "规模覆盖率 (known, total) = (4, 5)")


def test_13_compute_fund_scale_units():
    """纯本地：净资产"元"单位自动归一为亿元；份额×净值路径。"""
    print("\n📌 测试 13: 规模单位归一化（mock）")
    # 元 → 亿元
    df = _mock_fund_df().copy()
    df["net_asset"] = df["net_asset"] * 1e8  # 改成元
    s = compute_fund_scale(df)
    assert_eq(s.iloc[0], 15.0, "net_asset 单位'元'自动归一为亿元")

    # 无净资产字段 → 回退份额×净值
    df2 = _mock_fund_df().drop(columns=["net_asset"])
    s2 = compute_fund_scale(df2)
    # issue_amount(亿份) × unit_nav：10×1.5=15 亿；20×2.0=40 亿
    assert_eq(s2.iloc[0], 15.0, "回退路径 issue_amount×unit_nav = 15 亿")
    assert_eq(s2.iloc[1], 40.0, "回退路径 issue_amount×unit_nav = 40 亿")
    assert_true(pd.isna(s2.iloc[4]), "无数据基金 → NaN")

    # 无净资产/净值字段 → 回退发行份额×面值（真实 getAllFunds 场景）
    df3 = _mock_fund_df().drop(columns=["net_asset", "unit_nav"])
    s3 = compute_fund_scale(df3)
    # issue_amount(亿份) × p_value(1元面值)：10×1=10；20×1=20；40×1=40
    assert_eq(s3.iloc[0], 10.0, "回退路径 issue_amount×p_value = 10 亿")
    assert_eq(s3.iloc[1], 20.0, "回退路径 issue_amount×p_value = 20 亿")
    assert_true(pd.isna(s3.iloc[4]), "无任何数据基金 → NaN")

    # 无任何规模字段 → 全 NaN
    df4 = _mock_fund_df().drop(columns=["net_asset", "issue_amount", "unit_nav"])
    s4 = compute_fund_scale(df4)
    assert_true(s4.isna().all(), "无规模字段 → 全部 NaN")


# ── 主入口 ────────────────────────────────────────────

if __name__ == "__main__":
    print("=" * 60)
    print("fund_overview 集成测试")
    print(f"时间: {__import__('datetime').datetime.now()}")
    print("=" * 60)
    print()
    print(f"Python: {sys.version}")

    test_01_login()
    test_02_fetch_all_funds()
    test_03_process_funds()
    test_04_build_cross_table()
    test_05_build_size_distribution()
    test_06_build_fee_distribution()
    test_07_build_status_distribution()
    test_08_apply_filters()
    test_09_fund_status_enum()
    test_10_fee_bins_structure()
    test_11_insights()
    test_12_size_distribution_mock()
    test_13_compute_fund_scale_units()
    test_14_nan_string_scale()

    print("\n" + "=" * 60)
    print(f"  总计: {passed + failed} 断言")
    print(f"  通过: {passed}")
    print(f"  失败: {failed}")
    print("=" * 60)
    if failed:
        sys.exit(1)
    else:
        print("🎉 全部通过!")


def test_14_nan_string_scale():
    """真实数据场景：issue_amount 为 'NaN' 字符串时正确归为缺失（覆盖率下降而非崩溃）。"""
    print("\n📌 测试 14: 'NaN' 字符串份额处理（真实 getAllFunds 场景）")
    df = _mock_fund_df().drop(columns=["net_asset", "unit_nav"])  # 只走 issue_amount 回退路径
    df.loc[df["symbol"] == "B1", "issue_amount"] = "NaN"  # 模拟 API 的 'NaN' 占位符
    sd = build_size_distribution(df)
    bond_row = sd[sd["基金类型"] == "债券型"].iloc[0]
    # B1(33亿) 变缺失 → 债券型只剩 B2: 48 亿
    assert_eq(bond_row["总规模(亿)"], 40.0, "NaN 字符串份额不计入规模（债券型=40亿，B2=40x1面值）")
    assert_eq(sd.attrs["scale_coverage"], (3, 5), "覆盖率 (3,5)")

    # 全 NaN 字符串 → 覆盖率 0，不崩溃
    df2 = _mock_fund_df()
    df2["issue_amount"] = "NaN"
    df2 = df2.drop(columns=["net_asset", "unit_nav"])
    sd2 = build_size_distribution(df2)
    assert_eq(sd2["总规模(亿)"].sum(), 0.0, "全 NaN 份额 → 总规模 0，不崩溃")
    assert_eq(sd2.attrs["scale_coverage"], (0, 5), "覆盖率 (0,5)")



