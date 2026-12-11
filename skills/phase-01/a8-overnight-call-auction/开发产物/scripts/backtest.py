#!/usr/bin/env python3
"""
Alpha-A8: 回测评估
多持有期 H=1/5 对比。
输出：IC、ICIR、分层收益、多空收益、最大回撤、换手率、样本外。
"""

import sys, os
from datetime import datetime
from typing import Dict, Tuple
import numpy as np
import pandas as pd


def compute_ic_series(df: pd.DataFrame, ret_col: str) -> pd.Series:
    def _ic(g):
        if len(g)<10: return np.nan
        return g['factor_value'].corr(g[ret_col], method='spearman')
    return df.groupby('trade_date').apply(_ic).dropna()

def compute_ic_stats(s: pd.Series) -> Dict:
    return {'mean':s.mean(), 'std':s.std(), 'ir':s.mean()/s.std() if s.std()>0 else np.nan,
            'pos':(s>0).mean(), 't':s.mean()/s.std()*np.sqrt(len(s)) if s.std()>0 else np.nan, 'n':len(s)}

def compute_layered(df: pd.DataFrame, rc: str, ng=5) -> pd.DataFrame:
    df=df.copy(); df['g']=df.groupby('trade_date')['factor_value'].transform(lambda x:pd.qcut(x,ng,labels=False,duplicates='drop'))+1
    af = 252/int(rc.split('_')[-1].rstrip('d'))
    rows=[]
    for g in range(1,ng+1):
        gd=df[df['g']==g]; gr=gd.groupby('trade_date')[rc].mean()
        if len(gr)<5: continue
        a=gr.mean()*af; v=gr.std()*np.sqrt(af)
        rows.append({'g':g,'l':['Q1(低)','Q2','Q3','Q4','Q5(高)'][g-1],'ann':a,'sharpe':a/v if v>0 else 0,
                     'mdd':((1+gr).cumprod()/(1+gr).cumprod().cummax()-1).min()})
    return pd.DataFrame(rows)

def compute_ls(df: pd.DataFrame, rc: str) -> Dict:
    """
    多空组合。factor_value 已内含反转负号：高 factor_value = 预期反弹 = 买入腿
    （与 factor.py 的 signal: score≥80→buy 一致），故恒做多 top 20%、做空 bottom 20%，
    不再按 direction 二次翻转，避免双重取负。
    """
    df=df.copy(); df['p']=df.groupby('trade_date')['factor_value'].transform(lambda x:x.rank(pct=True))
    af=252/int(rc.split('_')[-1].rstrip('d'))
    l=df[df['p']>=0.8].groupby('trade_date')[rc].mean()
    s=df[df['p']<=0.2].groupby('trade_date')[rc].mean()
    sp=l-s
    return {'ls_ann':sp.mean()*af,'sharpe':sp.mean()/sp.std()*np.sqrt(af) if sp.std()>0 else 0,
            'mdd':((1+sp).cumprod()/(1+sp).cumprod().cummax()-1).min(),
            'cum':(1+sp).cumprod().iloc[-1]-1}

def compare_hold(df: pd.DataFrame) -> Tuple[str, str]:
    """
    多持有期 Rank IC 对比。
    因子设计方向固定为「反转」——factor_value 已取负，正确实现应呈现正 IC，
    故方向不再由 IC 符号自动选取（否则符号写反也会"自圆其说"）。
    仅在候选持有期中选设计口径下 IC 最大者，方向恒为 reverse。
    """
    print("\n--- 多持有期 Rank IC 对比 ---")
    best = {'h': 0, 'ic': -np.inf}
    for H in [1, 5]:
        c = f'forward_return_{H}d'
        if c not in df.columns:
            continue
        ic = compute_ic_series(df, c); s = compute_ic_stats(ic)
        print(f"  H={H}: Rank IC={s['mean']:+.4f}  IR={s['ir']:+.2f}  IC>0={s['pos']:.1%}  n={s['n']}")
        # 设计方向为正 IC，直接比较有符号 IC，而非 |IC|
        if s['mean'] > best['ic']:
            best = {'h': H, 'ic': s['mean']}
    direction = 'reverse'  # 设计口径固定为反转，不随符号翻转
    print(f"\n  选择 H={best['h']} (IC={best['ic']:+.4f}) 方向=短期反转(反向，固定)")
    return str(best['h']), direction

def main():
    d=os.path.dirname(os.path.abspath(__file__))  # scripts/
    d=os.path.dirname(os.path.dirname(os.path.dirname(d)))  # 作业/
    pp=os.path.join(d,'alpha-A8','生产产物','数据库.parquet')
    df=pd.read_parquet(pp)
    print(f"加载: {len(df)} 条, {df['trade_date'].nunique()} 天, {df['ts_code'].nunique()} 标的")

    best_H, direction = compare_hold(df)
    rc=f'forward_return_{best_H}d'

    # 完整回测
    print(f"\n"+"="*60+f"\n回测报告 (H={best_H}, {direction})\n"+"="*60)
    ic=compute_ic_series(df,rc); is_=compute_ic_stats(ic)
    print(f"\n--- IC ---\n  Rank IC={is_['mean']:.4f}, ICIR={is_['ir']:.2f}, IC>0={is_['pos']:.1%}, t={is_['t']:.2f}")

    lay=compute_layered(df,rc,5)
    print(f"\n--- 分层 ---")
    for _,r in lay.iterrows():
        print(f"  {r['l']:8s}  ann={r['ann']:.2%}  Sharpe={r['sharpe']:.2f}  MDD={r['mdd']:.2%}")

    ls=compute_ls(df,rc)
    print(f"\n--- 多空 ---\n  年化={ls['ls_ann']:.2%}  Sharpe={ls['sharpe']:.2f}  MDD={ls['mdd']:.2%}  cum={ls['cum']:.2%}")

    dates=sorted(df['trade_date'].unique()); sp=int(len(dates)*0.7)
    tr=df[df['trade_date']<=dates[sp]]; te=df[df['trade_date']>=dates[sp+1]]
    tic=compute_ic_series(tr,rc); tec=compute_ic_series(te,rc)
    print(f"\n--- 样本外 ---\n  训练: IC={tic.mean():.4f}  IR={tic.mean()/tic.std():.2f}" if tic.std()>0 else f"\n  训练: IC={tic.mean():.4f}")
    print(f"  测试: IC={tec.mean():.4f}  IR={tec.mean()/tec.std():.2f}" if tec.std()>0 else f"  测试: IC={tec.mean():.4f}")

    latest=df[df['trade_date']==df['trade_date'].max()].nlargest(10,'score')
    print(f"\n--- 最新 Top 10（方向={direction}）---\n{latest[['ts_code','factor_value','score']].to_string(index=False)}")

    # 终判：设计方向固定为反转（正确实现应为正 IC），要求有符号 IC≥门槛，
    # 而非 |IC|——若反转符号写反导致 IC 为负，此处将判为未达标。
    ic_mean = is_['mean']
    passed = ic_mean >= 0.02
    print(f"\n"+"="*60)
    print(f"终判: Rank IC={ic_mean:+.4f} ({'达标(正向)' if passed else '未达标'}) | 方向={'反转' if direction=='reverse' else '跟随'} | H={best_H}")
    print("="*60)

if __name__=='__main__':
    main()
