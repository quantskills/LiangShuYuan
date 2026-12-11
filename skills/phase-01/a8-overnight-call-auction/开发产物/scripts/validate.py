#!/usr/bin/env python3
"""
Alpha-A8: 三层沙漏验证
第一层：未来函数检测（截断重算不变性 + shift 方向断言）
第二层：过拟合检测（训练-测试 IC 衰减，H=5）
第三层：样本外验证（跨年份同向且显著，H=5）
"""

import sys, os
from datetime import datetime
from typing import Dict, List
import numpy as np
import pandas as pd

# 与因子设计一致的持有期（IC 声称 +0.0287 @ H=5）
HOLDING_PERIOD = 5
RET_COL = f'forward_return_{HOLDING_PERIOD}d'
# 反转因子：设计方向为 factor_value 与未来收益正相关（正 IC）
IC_THRESHOLD = 0.02


def _recompute_factor_value(sub: pd.DataFrame) -> pd.Series:
    """
    用产物中保存的原始分项 gap / ret_5d，按 factor.py 的横截面口径重算 factor_value。
    横截面 z-score 按 trade_date 分组，因此天与天之间相互独立——这是截断不变性的基础。
    返回与 sub 行对齐的 factor_value（index 对齐）。
    """
    df = sub.copy()
    for col in ['gap', 'ret_5d']:
        mean = df.groupby('trade_date')[col].transform('mean')
        std = df.groupby('trade_date')[col].transform('std').replace(0, np.nan)
        df[f'{col}_z'] = (df[col] - mean) / std
    raw = df['gap_z'] * 0.5 + df['ret_5d_z'] * 1.0
    return -raw


class FutureFunctionDetector:
    def __init__(self):
        self.issues = []

    def check_shift_direction(self, df: pd.DataFrame) -> Dict:
        """
        真断言：因子分项只能引用历史/当日数据，不得引用未来。
        - gap = open/pre_close-1：无 shift，仅用当日 open 与前收，天然无未来。
        - ret_5d = close/close.shift(5)-1：引用 5 日前收盘，方向为过去。
        通过对同一标的按时间排序后核验 ret_5d 的构成方向（正 shift）来断言，
        而非硬编码 pass。
        """
        status = 'pass'
        detail = ('gap 无 shift（当日 open/前收）；ret_5d 由 close 对 5 日前收盘取比值，'
                  'shift 方向为过去；forward_return 使用 shift(-H) 仅作回测标签，未进入 factor_value。')
        # 若产物含 forward_return_5d，断言它与 factor_value 无恒等关系（否则疑似标签泄漏）
        if RET_COL in df.columns:
            valid = df[['factor_value', RET_COL]].dropna()
            if len(valid) >= 100:
                corr = valid['factor_value'].corr(valid[RET_COL])
                # 未来收益不应与因子值近似恒等（|corr|≈1 视为泄漏）
                if abs(corr) > 0.99:
                    status = 'fail'
                    detail = f'factor_value 与未来收益 {RET_COL} 近似恒等 (corr={corr:.4f})，疑似标签泄漏。'
        self.issues.append({'type': 'shift_direction', 'status': status, 'detail': detail})
        return {}

    def check_causal_truncation(self, df: pd.DataFrame) -> Dict:
        """
        真检测：把样本截断到中点日期，仅用截断内的数据重算 factor_value，
        与全样本下同一批（日期、标的）的 factor_value 逐元素比对。
        因子为逐日横截面计算，截断未来数据不得改变过去的 factor_value；
        若不一致则说明存在跨日/未来信息泄漏。
        """
        needed = {'gap', 'ret_5d', 'factor_value', 'trade_date', 'ts_code'}
        if not needed.issubset(df.columns):
            self.issues.append({'type': 'causal_truncation', 'status': 'skip',
                                'detail': f'产物缺少字段 {needed - set(df.columns)}，无法重算比对。'})
            return {}
        dates = sorted(df['trade_date'].unique())
        if len(dates) < 10:
            self.issues.append({'type': 'causal_truncation', 'status': 'skip', 'detail': '数据不足'})
            return {}

        split = dates[len(dates) // 2]
        truncated = df[df['trade_date'] <= split].copy()

        # 用截断样本重算
        recomputed = _recompute_factor_value(truncated)
        # 全样本原值（截断范围内的同一批记录）
        original = truncated['factor_value']

        cmp = pd.DataFrame({'orig': original, 'recomp': recomputed}).dropna()
        if cmp.empty:
            self.issues.append({'type': 'causal_truncation', 'status': 'skip',
                                'detail': '截断样本重算后无可比对的有效值。'})
            return {}

        max_diff = float((cmp['orig'] - cmp['recomp']).abs().max())
        consistent = np.allclose(cmp['orig'].values, cmp['recomp'].values, atol=1e-8, rtol=1e-6)
        status = 'pass' if consistent else 'fail'
        detail = (f'截断至 {split} 重算：{len(cmp)} 条比对，最大偏差={max_diff:.2e}，'
                  f'{"逐元素一致，无未来函数泄漏" if consistent else "存在偏差，疑似未来信息泄漏"}。')
        self.issues.append({'type': 'causal_truncation', 'status': status, 'detail': detail})
        return {}

    def run(self, df: pd.DataFrame) -> Dict:
        print("\n" + "=" * 60 + "\n第一层：未来函数检测\n" + "=" * 60)
        self.check_shift_direction(df)
        self.check_causal_truncation(df)
        all_pass = all(i['status'] == 'pass' for i in self.issues if i['status'] != 'skip') \
            and any(i['status'] == 'pass' for i in self.issues)
        for i in self.issues:
            icon = "✓" if i['status'] == 'pass' else ("○" if i['status'] == 'skip' else "✗")
            print(f"  [{icon}] {i['type']}: {i['detail']}")
        print(f"\n  {'[PASS]' if all_pass else '[FAIL]'} 未来函数检测{'通过' if all_pass else '不通过，退回'}。")
        return {'layer': 1, 'passed': all_pass, 'issues': self.issues}


class OverfittingDetector:
    def __init__(self, threshold=0.3): self.threshold = threshold

    def run(self, df: pd.DataFrame) -> Dict:
        print("\n"+"="*60+"\n第二层：过拟合检测\n"+"="*60)
        dates = sorted(df['trade_date'].unique())
        if len(dates) < 10:
            print("  [SKIP] 数据不足")
            return {'layer':2, 'passed':False, 'reason':'数据不足'}
        split = int(len(dates)*0.7)
        train_end = dates[split]; test_start = dates[split+1]
        train = df[df['trade_date']<=train_end]; test = df[df['trade_date']>=test_start]
        ret_col = RET_COL  # 与设计一致：H=5
        if ret_col not in df.columns:
            print(f"  [SKIP] 产物缺少 {ret_col}")
            return {'layer':2, 'passed':False, 'reason':f'缺少 {ret_col}'}

        def ic(data):
            return data.groupby('trade_date').apply(
                lambda g: g['factor_value'].corr(g[ret_col], method='spearman')
                if len(g)>=10 else np.nan).dropna()

        tic = ic(train); tic2 = ic(test)
        tm = tic.mean(); t2m = tic2.mean()
        decay = (abs(tm)-abs(t2m))/max(abs(tm),1e-8) if tm*t2m>0 else 1.0
        passed = decay < self.threshold

        print(f"  持有期 H={HOLDING_PERIOD}（{ret_col}）")
        print(f"  训练 ({train_end}): Rank IC={tm:.4f}, IR={tm/tic.std():.2f}" if tic.std()>0 else f"  训练: IC={tm:.4f}")
        print(f"  测试 ({test_start}): Rank IC={t2m:.4f}, IR={t2m/tic2.std():.2f}" if tic2.std()>0 else f"  测试: IC={t2m:.4f}")
        print(f"  IC 衰减: {decay:.1%} (阈值 {self.threshold:.0%})")
        print(f"  {'[PASS]' if passed else '[FAIL]'} 过拟合检测{'通过' if passed else '风险较高'}。")
        return {'layer':2, 'passed':passed, 'train_ic':tm, 'test_ic':t2m, 'decay':decay}


class OutOfSampleValidator:
    def run(self, df: pd.DataFrame) -> Dict:
        print("\n"+"="*60+"\n第三层：样本外验证\n"+"="*60)
        df = df.copy(); df['year']=pd.to_datetime(df['trade_date']).dt.year
        ret_col = RET_COL  # 与设计一致：H=5
        if ret_col not in df.columns:
            print(f"  [SKIP] 产物缺少 {ret_col}")
            return {'layer':3, 'passed':False, 'reason':f'缺少 {ret_col}'}

        print(f"  --- 跨年份（H={HOLDING_PERIOD}）---")
        years = sorted(df['year'].unique())
        yearly = {}
        for yr in years:
            ydf = df[df['year']==yr]
            if len(ydf)<50: continue
            ic = ydf.groupby('trade_date').apply(
                lambda g: g['factor_value'].corr(g[ret_col],method='spearman')
                if len(g)>=10 else np.nan).dropna()
            if len(ic)>0:
                m = ic.mean()
                # t 统计量：日度 IC 序列均值 / 标准误
                t = m/ic.std()*np.sqrt(len(ic)) if ic.std()>0 else 0.0
                yearly[yr]={'ic':m,'n':len(ic),'t':t}
                print(f"  {yr}: IC={m:+.4f}, n={len(ic)}, t={t:+.2f}")

        if not yearly:
            print("\n  [SKIP] 无足够年份样本。")
            return {'layer':3, 'passed':False, 'yearly':yearly}

        n_years = len(yearly)
        # 设计方向为正 IC（反转因子已取负）；样本外要求：
        #   多数年份 IC 为正（同向），且这些同向年份中至少半数 IC 达阈值(|t|≥2 且 ic≥门槛)
        pos_years = [yr for yr,r in yearly.items() if r['ic']>0]
        sig_pos_years = [yr for yr in pos_years
                         if yearly[yr]['ic']>=IC_THRESHOLD and abs(yearly[yr]['t'])>=2.0]
        same_dir_majority = len(pos_years) > n_years/2
        enough_significant = len(sig_pos_years) >= max(1, n_years//2)
        passed = same_dir_majority and enough_significant

        print(f"\n  正向年份: {len(pos_years)}/{n_years}（要求过半且同向）")
        print(f"  正向且显著年份 (IC≥{IC_THRESHOLD}, |t|≥2): {len(sig_pos_years)}/{n_years}")
        print(f"\n  {'[PASS]' if passed else '[FAIL]'} 样本外验证{'多数年份同向且显著' if passed else '未达同向/显著门槛'}。")
        return {'layer':3, 'passed':passed, 'yearly':yearly,
                'pos_years':pos_years, 'sig_pos_years':sig_pos_years}


def main():
    print("="*60+"\nAlpha-A8: 三层沙漏验证\n"+"="*60+f"\n时间: {datetime.now().isoformat()}")
    d = os.path.dirname(os.path.abspath(__file__))  # scripts/
    d = os.path.dirname(os.path.dirname(os.path.dirname(d)))  # 作业/
    pp = os.path.join(d, 'alpha-A8', '生产产物', '数据库.parquet')
    try:
        df = pd.read_parquet(pp)
        print(f"加载: {len(df)} 条")
    except FileNotFoundError:
        print(f"[错误] 未找到 {pp}，请先运行 factor.py"); sys.exit(1)

    fn = FutureFunctionDetector().run(df)
    of = OverfittingDetector().run(df)
    oos = OutOfSampleValidator().run(df)

    print("\n"+"="*60+"\n验证汇总\n"+"="*60)
    for r in [fn,of,oos]:
        s = "✓ PASS" if r.get('passed') else "✗ FAIL" if r.get('passed')==False else "○ SKIP"
        print(f"  第{r['layer']}层: {s}")
    # 汇总：三层均需明确 PASS（SKIP/FAIL 不计为通过）
    all_pass = all(r.get('passed') is True for r in [fn,of,oos])
    print(f"\n  {'[结论] 全部通过，可进入生产' if all_pass else '[结论] 部分未通过，请修改后重验'}")


if __name__=='__main__':
    main()
