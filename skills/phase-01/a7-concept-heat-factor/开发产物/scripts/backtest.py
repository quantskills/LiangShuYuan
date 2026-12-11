#!/usr/bin/env python3
"""
Alpha-A7: 回测评估脚本
========================
多持有期对比（H=5/10/20），确定方向（跟随 vs 过热反转）。
输出全部必须指标：IC/Rank IC、ICIR、分层收益、多空收益、最大回撤、换手率、样本外、信号样例。
"""

import sys
import os
from datetime import datetime
from typing import Dict, Tuple

import numpy as np
import pandas as pd


def get_project_root() -> str:
    """与 factor.py / validate.py 保持同一约定：scripts→开发产物→alpha-A7→作业根。"""
    d = os.path.dirname(os.path.abspath(__file__))  # scripts/
    d = os.path.dirname(d)  # 开发产物/
    d = os.path.dirname(d)  # alpha-A7/
    d = os.path.dirname(d)  # 作业根/
    return d


def get_parquet_path() -> str:
    return os.path.join(get_project_root(), 'alpha-A7', '生产产物', '数据库.parquet')


# ============================================================
# 指标计算
# ============================================================

def compute_ic_series(df: pd.DataFrame, ret_col: str) -> pd.Series:
    def _rank_ic(grp):
        if len(grp) < 10:
            return np.nan
        return grp['factor_value'].corr(grp[ret_col], method='spearman')
    ic = df.groupby('trade_date').apply(_rank_ic)
    return ic.dropna()


def compute_ic_stats(ic_series: pd.Series) -> Dict:
    return {
        'mean': ic_series.mean(),
        'std': ic_series.std(),
        'ir': ic_series.mean() / ic_series.std() if ic_series.std() > 0 else np.nan,
        'positive_ratio': (ic_series > 0).mean(),
        't_stat': ic_series.mean() / ic_series.std() * np.sqrt(len(ic_series)) if ic_series.std() > 0 else np.nan,
        'n': len(ic_series),
    }


def compute_layered_returns(df: pd.DataFrame, ret_col: str, n_groups: int = 5) -> pd.DataFrame:
    df = df.copy()
    df['group'] = df.groupby('trade_date')['factor_value'].transform(
        lambda x: pd.qcut(x, n_groups, labels=False, duplicates='drop')
    ) + 1
    rows = []
    ann_factor = 252 / int(ret_col.split('_')[-1].rstrip('d'))
    for g in range(1, n_groups + 1):
        g_df = df[df['group'] == g]
        g_ret = g_df.groupby('trade_date')[ret_col].mean()
        if len(g_ret) < 5:
            continue
        ann_ret = g_ret.mean() * ann_factor
        ann_vol = g_ret.std() * np.sqrt(ann_factor)
        cum = (1 + g_ret).cumprod()
        mdd = (cum / cum.cummax() - 1).min()
        rows.append({
            'group': g,
            'label': ['Q1 (最低)', 'Q2', 'Q3', 'Q4', 'Q5 (最高)'][g-1],
            'n': len(g_ret),
            'daily_return': g_ret.mean(),
            'annual_return': ann_ret,
            'annual_vol': ann_vol,
            'sharpe': ann_ret / ann_vol if ann_vol > 0 else 0,
            'max_drawdown': mdd,
        })
    return pd.DataFrame(rows)


def compute_long_short(df: pd.DataFrame, ret_col: str, direction: str, top_pct: float = 0.2) -> Dict:
    """
    direction: 'follow' → 做多高热度(top)做空低热度(bottom)
               'reverse' → 做多低热度(bottom)做空高热度(top)
    """
    df = df.copy()
    df['pct_rank'] = df.groupby('trade_date')['factor_value'].transform(lambda x: x.rank(pct=True))

    if direction == 'follow':
        long = df[df['pct_rank'] >= 1 - top_pct].groupby('trade_date')[ret_col].mean()
        short = df[df['pct_rank'] <= top_pct].groupby('trade_date')[ret_col].mean()
    else:  # reverse
        long = df[df['pct_rank'] <= top_pct].groupby('trade_date')[ret_col].mean()
        short = df[df['pct_rank'] >= 1 - top_pct].groupby('trade_date')[ret_col].mean()

    spread = long - short
    ann_factor = 252 / int(ret_col.split('_')[-1].rstrip('d'))

    return {
        'long_annual': long.mean() * ann_factor,
        'short_annual': short.mean() * ann_factor,
        'spread_annual': spread.mean() * ann_factor,
        'spread_sharpe': spread.mean() / spread.std() * np.sqrt(ann_factor) if spread.std() > 0 else 0,
        'spread_max_dd': ((1 + spread).cumprod() / (1 + spread).cumprod().cummax() - 1).min(),
        'spread_cum': (1 + spread).cumprod().iloc[-1] - 1,
    }


def compute_turnover(df: pd.DataFrame, direction: str) -> Dict:
    """计算组合换手率（基于 signal）"""
    if 'signal' not in df.columns or df['signal'].iloc[0] == 'hold':
        # 基于 score 模拟：score≥80 buy, score≤20 sell，方向决定哪端是 buy
        df = df.copy()
        if direction == 'follow':
            df['_buy'] = df['score'] >= 80
        else:
            df['_buy'] = df['score'] <= 20
    else:
        df = df.copy()
        df['_buy'] = df['signal'] == 'buy'

    dates = sorted(df['trade_date'].unique())
    turnovers = []
    for i in range(1, len(dates)):
        prev = set(df[(df['trade_date'] == dates[i-1]) & df['_buy']]['ts_code'])
        curr = set(df[(df['trade_date'] == dates[i]) & df['_buy']]['ts_code'])
        if len(prev) > 0:
            t = (len(prev - curr) + len(curr - prev)) / (2 * len(prev))
            turnovers.append(t)
    avg = np.mean(turnovers) if turnovers else 0
    return {'daily_avg': avg, 'monthly_avg': avg * 21, 'n': len(turnovers)}


def compare_hold_periods(df: pd.DataFrame) -> Tuple[str, str, pd.DataFrame]:
    """
    对比 H=5/10/20 三种持有期的 Rank IC，
    选择 |IC| 最大且方向稳定的作为默认持有期。
    返回: (best_H, direction, comparison_df)
    """
    print("\n--- 多持有期 Rank IC 对比 ---")
    results = []
    for H in [5, 10, 20]:
        col = f'forward_return_{H}d'
        if col not in df.columns:
            continue
        ic = compute_ic_series(df, col)
        stats = compute_ic_stats(ic)
        results.append({
            'H': H,
            'rank_ic': stats['mean'],
            'ic_std': stats['std'],
            'icir': stats['ir'],
            'positive_ratio': stats['positive_ratio'],
            'n': stats['n'],
        })
        print(f"  H={H:2d}: Rank IC={stats['mean']:+.4f}  IR={stats['ir']:+.2f}  "
              f"IC>0={stats['positive_ratio']:.1%}  n={stats['n']}")

    comp = pd.DataFrame(results)

    # 选 |IC| 最大的
    best = max(comp.iterrows(), key=lambda x: abs(x[1]['rank_ic']))
    best_row = best[1]
    best_H = int(best_row['H'])

    # 方向判断
    if best_row['rank_ic'] > 0:
        direction = 'follow'
        direction_cn = '概念热度跟随'
    else:
        direction = 'reverse'
        direction_cn = '行业过热反转'

    print(f"\n  选择 H={best_H}（|IC|={abs(best_row['rank_ic']):.4f} 最大）")
    print(f"  方向: {direction_cn}")

    return str(best_H), direction, comp


# ============================================================
# 完整回测
# ============================================================

def run_full_backtest(df: pd.DataFrame, best_H: str, direction: str) -> Dict:
    ret_col = f'forward_return_{best_H}d'
    assert ret_col in df.columns, f"缺少 {ret_col}"

    print("\n" + "=" * 60)
    print(f"Alpha-A7 回测报告 (H={best_H}, {direction})")
    print(f"报告时间: {datetime.now().isoformat()}")
    print("=" * 60)

    print(f"\n数据概况:")
    print(f"  交易日: {df['trade_date'].nunique()}")
    print(f"  标的数: {df['ts_code'].nunique()}")
    print(f"  行业数: {df['industry_name'].nunique()}")
    print(f"  总记录: {len(df)}")

    # 1. IC
    print(f"\n--- IC 统计 (H={best_H}) ---")
    ic = compute_ic_series(df, ret_col)
    ic_stats = compute_ic_stats(ic)
    print(f"  Rank IC:   {ic_stats['mean']:.4f}")
    print(f"  ICIR:      {ic_stats['ir']:.2f}")
    print(f"  IC>0 占比:  {ic_stats['positive_ratio']:.1%}")
    print(f"  t-stat:    {ic_stats['t_stat']:.2f}")

    # 2. 分层
    print(f"\n--- 分层收益 (5组, H={best_H}) ---")
    layered = compute_layered_returns(df, ret_col, 5)
    for _, row in layered.iterrows():
        print(f"  {row['label']:12s}  日收益={row['daily_return']:.4%}  "
              f"年化={row['annual_return']:.2%}  Sharpe={row['sharpe']:.2f}  MDD={row['max_drawdown']:.2%}")
    if len(layered) >= 2:
        q5 = layered[layered['group'] == 5]['annual_return'].values[0]
        q1 = layered[layered['group'] == 1]['annual_return'].values[0]
        print(f"  {'Q5-Q1':12s}  年化价差={q5 - q1:.2%}")

    # 3. 多空
    print(f"\n--- 多空组合 ({direction}, Top20% vs Bottom20%) ---")
    ls = compute_long_short(df, ret_col, direction)
    print(f"  多空年化:   {ls['spread_annual']:.2%}")
    print(f"  Sharpe:     {ls['spread_sharpe']:.2f}")
    print(f"  最大回撤:   {ls['spread_max_dd']:.2%}")
    print(f"  累计收益:   {ls['spread_cum']:.2%}")

    # 4. MDD
    buy_mask = df['score'] >= 80 if direction == 'follow' else df['score'] <= 20
    buy_ret = df[buy_mask].groupby('trade_date')[ret_col].mean()
    buy_cum = (1 + buy_ret).cumprod()
    mdd = (buy_cum / buy_cum.cummax() - 1).min()
    print(f"\n--- 多头最大回撤 ---")
    print(f"  多头 MDD: {mdd:.2%}")

    # 5. 换手率
    tn = compute_turnover(df, direction)
    print(f"\n--- 换手率 ---")
    print(f"  日均: {tn['daily_avg']:.2%}, 月均: {tn['monthly_avg']:.2%}")

    # 6. 样本外
    print(f"\n--- 样本外表现 ---")
    dates = sorted(df['trade_date'].unique())
    split = int(len(dates) * 0.7)
    train = df[df['trade_date'] <= dates[split]]
    test = df[df['trade_date'] >= dates[split + 1]]
    train_ic = compute_ic_series(train, ret_col)
    test_ic = compute_ic_series(test, ret_col)
    print(f"  训练 ({dates[0]}~{dates[split]}): Rank IC={train_ic.mean():.4f}, IR={train_ic.mean()/train_ic.std():.2f}" if train_ic.std() > 0 else f"  训练: IC={train_ic.mean():.4f}")
    print(f"  测试 ({dates[split+1]}~{dates[-1]}): Rank IC={test_ic.mean():.4f}, IR={test_ic.mean()/test_ic.std():.2f}" if test_ic.std() > 0 else f"  测试: IC={test_ic.mean():.4f}")

    # 7. 信号样例
    print(f"\n--- 最新交易日 Top 10 行业热度 ---")
    latest = df[df['trade_date'] == df['trade_date'].max()]
    top_ind = latest.groupby('industry_name')['factor_value'].first().nlargest(10)
    for name, val in top_ind.items():
        n = len(latest[latest['industry_name'] == name])
        print(f"  {name:10s}  热度={val:+.4f}  成分股={n}")

    return {'ic': ic_stats, 'layered': layered, 'long_short': ls, 'mdd': mdd, 'turnover': tn}


# ============================================================
# 主入口
# ============================================================

def main():
    parquet_path = get_parquet_path()

    try:
        df = pd.read_parquet(parquet_path)
        print(f"加载: {parquet_path} ({len(df)} 条)")
    except FileNotFoundError:
        print(f"[错误] 文件不存在: {parquet_path}")
        sys.exit(1)

    # Step 1: 多持有期对比，确定方向
    best_H, direction, comp = compare_hold_periods(df)

    # Step 2: 完整回测
    results = run_full_backtest(df, best_H, direction)

    # Step 3: 终判
    print("\n" + "=" * 60)
    print("最终结论")
    print("=" * 60)
    ic_val = results['ic']['mean']
    # 设计/部署口径为「过热反转」——signal 固定 buy=低热(score≤20)、sell=高热(score≥80)，
    # 对应 Rank IC 应为负。终判要求方向与部署一致（负 IC）且 |IC|≥0.02，
    # 而非方向无关的 |IC|——若观测到正 IC，说明与部署信号相反，判未达标。
    meets_mag = abs(ic_val) >= 0.02
    dir_consistent = ic_val < 0  # 部署为反转，期望负 IC
    passed = meets_mag and dir_consistent
    verdict = '达标(反转方向一致)' if passed else ('方向与部署相反' if meets_mag and not dir_consistent else '未达标')
    print(f"  Rank IC:   {ic_val:+.4f} ({verdict})")
    print(f"  ICIR:      {results['ic']['ir']:.2f}")
    print(f"  持有期:    H={best_H}日")
    print(f"  方向:      {'概念热度跟随（买入热门行业）' if direction == 'follow' else '行业过热反转（买入冷门/低热行业）'}")
    print(f"  多空Sharpe: {results['long_short']['spread_sharpe']:.2f}")
    print("\n" + "=" * 60)
    print("回测完成。")
    print("=" * 60)

    return results


if __name__ == '__main__':
    main()
