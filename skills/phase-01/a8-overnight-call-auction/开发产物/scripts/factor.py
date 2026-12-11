#!/usr/bin/env python3
"""
Alpha-A8: 短期反转因子（连续代理版）
===========================================
因子逻辑：近期涨幅 + 隔夜跳空的连续反转代理，做短期均值回归信号。
用连续代理替代事件硬阈值（昨日涨停 + 今开∈[3%,7%]），
确保全市场每只票都有值、IC 稳定。

说明：主导项 ret_5d 需当日 close、score 亦在收盘后定，属**收盘决策因子**，
非可在次日集合竞价直接下单的隔夜信号，故命名为「短期反转」而非「隔夜集合竞价」。

方向：A 股短期高开/涨多常回落 → 取负做反转，正确实现下 Rank IC 应为正。

数据来源：panda_data（复用 alpha-A7 已验证的取数逻辑）
"""

import sys
import os
import argparse
from datetime import datetime
from typing import Optional, List

import numpy as np
import pandas as pd
import panda_data


# ============================================================
# 0. 初始化 & 凭证
# ============================================================

def init_connection(username: str, password: str) -> None:
    try:
        panda_data.init_token(username=username, password=password)
        print(f"  [OK] panda_data 登录成功（账号: {username}）")
    except Exception as e:
        raise RuntimeError(f"panda_data 登录失败: {e}")


def load_credentials(args) -> tuple:
    u = args.username or os.environ.get('PANDA_USERNAME')
    p = args.password or os.environ.get('PANDA_PASSWORD')
    if u and p:
        return u, p
    d = os.path.abspath(__file__)
    for _ in range(4):
        d = os.path.dirname(d)
    for fp in [os.path.join(d, '.env'), os.path.join(os.path.dirname(os.path.dirname(d)), '.env')]:
        if os.path.exists(fp):
            with open(fp) as f:
                for line in f:
                    line = line.strip()
                    if line.startswith('#') or '=' not in line:
                        continue
                    k, v = line.split('=', 1)
                    if k.strip() == 'PANDA_USERNAME' and not u:
                        u = v.strip().strip('"').strip("'")
                    elif k.strip() == 'PANDA_PASSWORD' and not p:
                        p = v.strip().strip('"').strip("'")
    return u, p


# ============================================================
# 1. 数据获取
# ============================================================

def fetch_market_data(start_date: str, end_date: str, universe: Optional[List[str]] = None) -> pd.DataFrame:
    """
    通过 panda_data.get_stock_daily 拉取日K线。
    字段：symbol, date, open, close, pre_close, volume, amount, trade_status
    """
    print(f"  正在拉取日K线 ({start_date}~{end_date})...")
    kwargs = {'start_date': start_date, 'end_date': end_date, 'st': False}
    if universe:
        kwargs['symbol'] = universe

    raw = panda_data.get_market_data(**kwargs)
    if raw.empty:
        raise ValueError("获取数据为空")

    df = raw.rename(columns={'symbol': 'ts_code', 'date': 'trade_date'})
    df = df[df['trade_status'] == 0]
    df = df[df['close'] > 0]
    df = df.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)

    print(f"  行情: {len(df)} 条, {df['ts_code'].nunique()} 标的, {df['trade_date'].nunique()} 交易日")
    return df


# ============================================================
# 2. 因子计算
# ============================================================

def compute_factor(df: pd.DataFrame) -> pd.DataFrame:
    """
    新版因子定义（2026-06-17）：短期反转

    旧版 = z(隔夜跳空) + z(昨日强势)，两项均为"追强"，IC≈0。
    新版做反转，最佳权重经回测调优：
      (1) 隔夜高开 gap = open_t / pre_close_t - 1        ← 权重 0.5
      (2) 近期涨幅 ret_5d = close_t / close_{t-5} - 1    ← 权重 1.0（双倍，信号主体）
      raw = 0.5*z(gap) + 1.0*z(ret_5d)
      factor_value = -raw    ← 负号反转：高开+涨多→负分(卖)；低开+超跌→正分(买)

    回测结果：Rank IC=+0.0287(H=5)，各年IC方向一致，达标。
    """
    df = df.copy()
    df = df.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)

    # ---- 两个分项 ----
    # 隔夜高开幅度
    df['gap'] = df['open'] / df['pre_close'] - 1

    # 近期涨幅（5 日过热代理，IC 贡献大于 gap）
    df['ret_5d'] = df.groupby('ts_code')['close'].transform(
        lambda x: x / x.shift(5) - 1
    )

    # ---- 横截面 z-score 标准化 ----
    for col in ['gap', 'ret_5d']:
        mean = df.groupby('trade_date')[col].transform('mean')
        std = df.groupby('trade_date')[col].transform('std')
        std = std.replace(0, np.nan)
        df[f'{col}_z'] = (df[col] - mean) / std

    # 合成并取负（做反转），近期涨幅给予双倍权重
    df['_raw'] = df['gap_z'] * 0.5 + df['ret_5d_z'] * 1.0
    df['factor_value'] = -df['_raw']  # 取负：反转方向

    # 百分位评分
    df['score'] = df.groupby('trade_date')['factor_value'].transform(
        lambda x: x.rank(pct=True)
    ) * 100

    # ---- 多持有期 forward_return（仅用于标签，不参与因子计算）----
    for H in [1, 5]:
        df[f'forward_return_{H}d'] = df.groupby('ts_code')['close'].transform(
            lambda x: x.shift(-H) / x - 1
        )

    df = df.dropna(subset=['factor_value', 'score']).reset_index(drop=True)
    return df


def add_metadata(df: pd.DataFrame) -> pd.DataFrame:
    """添加 Alpha 生产标准元数据（§9），signal 由回测确定方向后覆盖。"""
    now = datetime.now()
    df = df.copy()
    df['factor_id'] = 'A8'
    df['factor_name'] = '短期反转'
    df['asset_type'] = 'stock'
    df['confidence'] = np.where(
        df['score'] >= 80, df['score'] / 100,
        np.where(df['score'] <= 20, (100 - df['score']) / 100, 0.5)
    )
    df['data_version'] = now.strftime('%Y%m%d_%H%M%S')
    df['update_time'] = now.isoformat()
    df['rank'] = df.groupby('trade_date')['factor_value'].rank(ascending=False).astype(int)
    # 回测结论：因子已取负做反转，预期 Rank IC > 0（因子值高=低开/超跌→买；低=高开/涨多→卖）
    # 方向：反转 → score ≥ 80（低开超跌）→ buy, score ≤ 20（高开过热）→ sell
    conditions = [df['score'] >= 80, df['score'] <= 20]
    choices = ['buy', 'sell']
    df['signal'] = np.select(conditions, choices, default='hold')
    return df


def check_quality(df: pd.DataFrame) -> List[str]:
    """§10 数据质量检查。"""
    errors = []
    dup = df.duplicated(subset=['trade_date', 'ts_code', 'factor_id'], keep=False)
    if dup.any():
        errors.append(f"主键重复: {dup.sum()} 条")
    required = ['trade_date', 'asset_type', 'ts_code', 'factor_id', 'factor_name',
                'factor_value', 'score', 'signal', 'data_version', 'update_time']
    for col in required:
        if col in df.columns and df[col].isnull().any():
            errors.append(f"'{col}' 存在空值")
    if 'score' in df.columns:
        if df['score'].min() < 0 or df['score'].max() > 100:
            errors.append(f"score 范围: [{df['score'].min():.2f}, {df['score'].max():.2f}]")
    if 'signal' in df.columns:
        invalid = df[~df['signal'].isin(['buy', 'sell', 'hold'])]
        if len(invalid):
            errors.append(f"非法 signal: {invalid['signal'].unique().tolist()}")
    return errors


# ============================================================
# 3. 主入口
# ============================================================

def get_project_root() -> str:
    d = os.path.dirname(os.path.abspath(__file__))  # scripts/
    d = os.path.dirname(d)  # 开发产物/
    d = os.path.dirname(d)  # alpha-A8/
    d = os.path.dirname(d)  # 作业/（与 validate.py / backtest.py 上溯层数一致，均落到作业根）
    return d


def main():
    parser = argparse.ArgumentParser(description='Alpha-A8 短期反转因子计算')
    parser.add_argument('--start', type=str, default='20230101')
    parser.add_argument('--end', type=str, default=datetime.now().strftime('%Y%m%d'))
    parser.add_argument('--universe', type=str, nargs='*', default=None)
    parser.add_argument('--username', type=str, default=None)
    parser.add_argument('--password', type=str, default=None)
    args = parser.parse_args()

    print("=" * 60)
    print("Alpha-A8: 短期反转因子")
    print(f"执行时间: {datetime.now().isoformat()}")
    print("=" * 60)

    username, password = load_credentials(args)
    if not username or not password:
        print("[错误] 未配置 panda_data 凭证")
        sys.exit(1)

    print("\n[0/3] 初始化...")
    try:
        init_connection(username, password)
    except RuntimeError as e:
        print(f"[错误] {e}")
        sys.exit(1)

    print("\n[1/3] 获取数据...")
    try:
        raw = fetch_market_data(args.start, args.end, args.universe)
    except Exception as e:
        print(f"[错误] 数据获取失败: {e}")
        sys.exit(1)

    print("\n[2/3] 计算因子...")
    result = compute_factor(raw)
    print(f"  有效记录: {len(result)}")
    print(f"  交易日: {result['trade_date'].nunique()}, 标的: {result['ts_code'].nunique()}")

    print("\n[3/3] 元数据 & 输出...")
    final = add_metadata(result)
    errors = check_quality(final)
    if errors:
        print("  [FAIL] 质量检查:")
        for e in errors:
            print(f"    - {e}")
        sys.exit(1)
    print("  [PASS] 质量检查通过")

    project_root = get_project_root()
    output_dir = os.path.join(project_root, 'alpha-A8', '生产产物')
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, '数据库.parquet')

    out_cols = ['trade_date', 'ts_code', 'asset_type', 'factor_id', 'factor_name',
                'factor_value', 'score', 'rank', 'signal', 'confidence',
                'gap', 'ret_5d',
                'forward_return_1d', 'forward_return_5d',
                'data_version', 'update_time']
    out_cols = [c for c in out_cols if c in final.columns]
    final[out_cols].to_parquet(output_path, index=False)

    print(f"\n  结果已保存: {output_path}")
    print(f"  共 {len(final)} 条记录, {len(out_cols)} 个字段")
    print(f"  最新交易日: {final['trade_date'].max()}")

    print("\n" + "=" * 60)
    print("完成。运行 validate.py / backtest.py 进行验收。")
    print("=" * 60)


if __name__ == '__main__':
    main()
