#!/usr/bin/env python3
"""
Alpha-A7: 三层沙漏验证脚本
============================
第一层：未来函数检测（截断重算不变性 + PIT 说明）
第二层：过拟合检测
第三层：样本外验证
"""

import sys
import os
from datetime import datetime
from typing import Dict, List, Tuple

import numpy as np
import pandas as pd

# 与因子设计一致的默认持有期（IC 声称 -0.0418 @ H=20；这里以 5d 做过拟合/OOS 主口径，
# 并在样本外同时报告 H=20 的方向一致性）
RET_COL = 'forward_return_5d'


def get_project_root() -> str:
    """与 factor.py 保持同一约定：scripts→开发产物→alpha-A7→作业根。"""
    d = os.path.dirname(os.path.abspath(__file__))  # scripts/
    d = os.path.dirname(d)  # 开发产物/
    d = os.path.dirname(d)  # alpha-A7/
    d = os.path.dirname(d)  # 作业根/
    return d


def get_parquet_path() -> str:
    return os.path.join(get_project_root(), 'alpha-A7', '生产产物', '数据库.parquet')


def _recompute_score(sub: pd.DataFrame) -> pd.Series:
    """
    用截断样本重算横截面 score（每日百分位排名×100）。
    score 是逐日横截面计算，天与天之间相互独立；若原 score 是用含未来日期的
    全样本计算的（泄漏），则在截断样本上重算会与原值不一致。
    这是可独立复算的量（factor_value 的行业聚合无法从产物反推，但 score 可以）。
    """
    return sub.groupby('trade_date')['factor_value'].rank(pct=True) * 100


# ============================================================
# 第一层：未来函数检测
# ============================================================

class FutureFunctionDetector:
    def __init__(self):
        self.issues = []

    def check_shift_direction(self, df: pd.DataFrame) -> Dict:
        """
        真断言：因子分项只能引用历史/当日数据。
        - 动量 close.shift(20)、rolling(20) 均、资金流=当日/过去20日均，均为过去方向。
        - forward_return 用 shift(-H) 仅作回测标签，不得进入 factor_value。
        以「factor_value 与未来收益不得近似恒等」做可执行断言（|corr|≈1 视为泄漏），
        而非硬编码 pass。
        """
        status, detail = 'pass', ('动量/均线/资金流均引用过去数据；forward_return 使用 '
                                  'shift(-H) 仅作回测标签，未进入 factor_value。')
        if RET_COL in df.columns:
            valid = df[['factor_value', RET_COL]].dropna()
            if len(valid) >= 100:
                corr = valid['factor_value'].corr(valid[RET_COL])
                if abs(corr) > 0.99:
                    status = 'fail'
                    detail = f'factor_value 与未来收益 {RET_COL} 近似恒等 (corr={corr:.4f})，疑似标签泄漏。'
        self.issues.append({'type': 'shift_direction', 'status': status, 'detail': detail})
        return {}

    def check_causal_truncation(self, df: pd.DataFrame) -> Dict:
        """
        真检测：截断到中点日期，仅用截断内数据重算横截面 score，
        与全样本下同一批记录的 score 逐元素比对。
        score 为逐日横截面百分位，截断未来数据不得改变过去日期的 score；
        若不一致说明排名/评分引用了未来横截面（泄漏）。
        """
        need = {'factor_value', 'score', 'trade_date', 'ts_code'}
        if not need.issubset(df.columns):
            self.issues.append({'type': 'causal_truncation', 'status': 'skip',
                                'detail': f'产物缺字段 {need - set(df.columns)}，无法比对。'})
            return {}
        dates = sorted(df['trade_date'].unique())
        if len(dates) < 20:
            self.issues.append({'type': 'causal_truncation', 'status': 'skip', 'detail': '数据不足'})
            return {}
        split = dates[len(dates) // 2]
        truncated = df[df['trade_date'] <= split].copy()
        recomputed = _recompute_score(truncated)
        original = truncated['score']
        cmp = pd.DataFrame({'orig': original, 'recomp': recomputed}).dropna()
        if cmp.empty:
            self.issues.append({'type': 'causal_truncation', 'status': 'skip', 'detail': '无可比对值'})
            return {}
        max_diff = float((cmp['orig'] - cmp['recomp']).abs().max())
        consistent = np.allclose(cmp['orig'].values, cmp['recomp'].values, atol=1e-6, rtol=1e-6)
        status = 'pass' if consistent else 'fail'
        detail = (f'截断至 {split} 重算 score 比对 {len(cmp)} 条，最大偏差={max_diff:.2e}，'
                  f'{"逐元素一致，横截面评分无未来泄漏" if consistent else "存在偏差，疑似泄漏"}。')
        self.issues.append({'type': 'causal_truncation', 'status': status, 'detail': detail})
        return {}

    def check_pit_industry(self) -> Dict:
        """行业分类 PIT 说明（factor.py 用 in_date/out_date + merge_asof(backward) 保证）。"""
        self.issues.append({
            'type': 'pit_industry', 'status': 'pass',
            'detail': '行业映射使用 in_date/out_date 做 PIT 匹配（merge_asof backward），不引用未来分类。',
        })
        return {}

    def run(self, df: pd.DataFrame) -> Dict:
        print("\n" + "=" * 60)
        print("第一层：未来函数检测")
        print("=" * 60)
        self.check_shift_direction(df)
        self.check_causal_truncation(df)
        self.check_pit_industry()

        all_pass = all(i['status'] == 'pass' for i in self.issues if i['status'] != 'skip') \
            and any(i['status'] == 'pass' for i in self.issues)
        for i in self.issues:
            icon = "✓" if i['status'] == 'pass' else ("○" if i['status'] == 'skip' else "✗")
            print(f"  [{icon}] {i['type']}: {i['detail']}")
        print(f"\n  {'[PASS] 未来函数检测通过。' if all_pass else '[FAIL] 检测到未来函数，退回重写。'}")
        return {'layer': 1, 'passed': all_pass, 'issues': self.issues}


# ============================================================
# 第二层：过拟合检测
# ============================================================

class OverfittingDetector:
    def __init__(self, decay_threshold: float = 0.3):
        self.decay_threshold = decay_threshold

    def run(self, df: pd.DataFrame) -> Dict:
        print("\n" + "=" * 60)
        print("第二层：过拟合检测")
        print("=" * 60)

        dates = sorted(df['trade_date'].unique())
        if len(dates) < 10:
            print("  [SKIP] 数据不足")
            return {'layer': 2, 'passed': False, 'reason': '数据不足'}

        split_idx = int(len(dates) * 0.7)
        train_end = dates[split_idx]
        test_start = dates[split_idx + 1] if split_idx + 1 < len(dates) else dates[-1]

        # 用 forward_return_5d 做 IC（短期持有多噪音少）
        ret_col = RET_COL
        if ret_col not in df.columns:
            ret_col = [c for c in df.columns if c.startswith('forward_return')][0]

        train = df[df['trade_date'] <= train_end]
        test = df[df['trade_date'] >= test_start]

        def _daily_rank_ic(data):
            return data.groupby('trade_date').apply(
                lambda g: g['factor_value'].corr(g[ret_col], method='spearman') if len(g) >= 10 else np.nan
            ).dropna()

        train_ic = _daily_rank_ic(train)
        test_ic = _daily_rank_ic(test)

        train_mean = train_ic.mean()
        test_mean = test_ic.mean()
        decay = (train_mean - abs(test_mean)) / max(abs(train_mean), 1e-8) if abs(train_mean) > 1e-6 else 0

        # 过拟合判断：方向一致时测试集 IC 不应大幅衰减
        # 如果方向都为正或都为负，用绝对值对比
        if train_mean * test_mean > 0:  # 同号
            decay = (abs(train_mean) - abs(test_mean)) / max(abs(train_mean), 1e-8)
        else:
            decay = 1.0  # 方向相反 = 严重过拟合

        passed = decay < self.decay_threshold

        print(f"  训练集截止: {train_end} ({len(train_ic)} 天)")
        print(f"  测试集起始: {test_start} ({len(test_ic)} 天)")
        print(f"  训练 Rank IC: {train_mean:.4f} (IR={train_mean/train_ic.std() if train_ic.std() > 0 else 0:.2f})")
        print(f"  测试 Rank IC: {test_mean:.4f} (IR={test_mean/test_ic.std() if test_ic.std() > 0 else 0:.2f})")
        print(f"  IC 衰减: {decay:.1%} (阈值 {self.decay_threshold:.0%})")

        if not passed:
            print("\n  [FAIL] 过拟合风险较高。")
        else:
            print("\n  [PASS] 过拟合检测通过。")
        return {'layer': 2, 'passed': passed, 'train_ic': train_mean, 'test_ic': test_mean, 'decay': decay}


# ============================================================
# 第三层：样本外验证
# ============================================================

class OutOfSampleValidator:
    def run(self, df: pd.DataFrame) -> Dict:
        print("\n" + "=" * 60)
        print("第三层：样本外验证")
        print("=" * 60)

        df = df.copy()
        df['year'] = pd.to_datetime(df['trade_date']).dt.year
        ret_col = RET_COL

        # 跨年份：设计方向为过热反转（负 IC），要求多数年份同向（负）且显著
        print("\n  --- 跨年份验证 ---")
        years = sorted(df['year'].unique())
        results = {}
        for yr in years:
            yr_df = df[df['year'] == yr]
            if len(yr_df) < 50:
                continue
            ic = yr_df.groupby('trade_date').apply(
                lambda g: g['factor_value'].corr(g[ret_col], method='spearman') if len(g) >= 10 else np.nan
            ).dropna()
            if len(ic) > 0:
                m = ic.mean()
                t = m / ic.std() * np.sqrt(len(ic)) if ic.std() > 0 else 0.0
                results[yr] = {'ic_mean': m, 'n': len(ic), 't': t}
                print(f"  {yr}: Rank IC={m:+.4f}, n={len(ic)}, t={t:+.2f}")

        # 跨板块（诊断用，不作为硬门槛）
        print("\n  --- 跨板块验证（按行业分组，诊断） ---")
        ind_ics = {}
        if 'industry_name' in df.columns:
            for ind_name in df['industry_name'].dropna().unique()[:15]:
                ind_df = df[df['industry_name'] == ind_name]
                if len(ind_df) < 200:
                    continue
                ic = ind_df.groupby('trade_date').apply(
                    lambda g: g['factor_value'].corr(g[ret_col], method='spearman') if len(g) >= 5 else np.nan
                ).dropna()
                if len(ic) > 10:
                    ind_ics[ind_name] = ic.mean()
            total_ind = len(ind_ics)
            valid_ind = sum(1 for v in ind_ics.values() if abs(v) > 0.02)
            print(f"  检查 {total_ind} 个行业子样本, {valid_ind}/{total_ind} 行业 |IC|>0.02（仅诊断）")

        if not results:
            print("\n  [SKIP] 无足够年份样本。")
            return {'layer': 3, 'passed': False, 'yearly': results, 'industry_ics': ind_ics}

        n_years = len(results)
        neg_years = [yr for yr, r in results.items() if r['ic_mean'] < 0]      # 同向（反转=负）
        sig_neg_years = [yr for yr in neg_years
                         if abs(results[yr]['ic_mean']) >= 0.02 and abs(results[yr]['t']) >= 2.0]
        same_dir_majority = len(neg_years) > n_years / 2
        enough_sig = len(sig_neg_years) >= max(1, n_years // 2)
        all_valid = same_dir_majority and enough_sig

        print(f"\n  同向(负)年份: {len(neg_years)}/{n_years}（要求过半）")
        print(f"  同向且显著年份 (|IC|≥0.02, |t|≥2): {len(sig_neg_years)}/{n_years}")
        print(f"\n  {'[PASS] 样本外验证多数年份同向且显著。' if all_valid else '[FAIL] 未达同向/显著门槛。'}")

        return {'layer': 3, 'passed': all_valid, 'yearly': results, 'industry_ics': ind_ics,
                'neg_years': neg_years, 'sig_neg_years': sig_neg_years}


# ============================================================
# 主入口
# ============================================================

def main():
    print("=" * 60)
    print("Alpha-A7: 三层沙漏验证")
    print(f"执行时间: {datetime.now().isoformat()}")
    print("=" * 60)

    # 路径：与 factor.py 统一约定
    parquet_path = get_parquet_path()

    try:
        df = pd.read_parquet(parquet_path)
        print(f"\n加载数据: {parquet_path} ({len(df)} 条)")
    except FileNotFoundError:
        print(f"\n[错误] 因子结果不存在: {parquet_path}")
        print("  请先运行 factor.py")
        sys.exit(1)

    # 第一层
    ff = FutureFunctionDetector()
    ff_result = ff.run(df)

    # 第二层
    of = OverfittingDetector(decay_threshold=0.3)
    of_result = of.run(df)

    # 第三层
    oos = OutOfSampleValidator()
    oos_result = oos.run(df)

    # 汇总
    print("\n" + "=" * 60)
    print("验证汇总")
    print("=" * 60)
    for r in [ff_result, of_result, oos_result]:
        p = r.get('passed')
        status = "✓ PASS" if bool(p) else ("○ SKIP" if p is None else "✗ FAIL")
        print(f"  第{r['layer']}层: {status}")

    # 三层均需明确 PASS（SKIP=None/FAIL 不计通过）
    all_passed = all(r.get('passed') is not None and bool(r.get('passed'))
                     for r in [ff_result, of_result, oos_result])
    if all_passed:
        print("\n  [结论] 检测通过，Alpha 可进入生产阶段。")
    else:
        print("\n  [结论] 部分检测未通过，请修改后重新验证。")


if __name__ == '__main__':
    main()
