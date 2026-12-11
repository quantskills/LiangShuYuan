#!/usr/bin/env python3
"""
Alpha-A7: 概念热度因子（申万一级行业热度）
============================================
因子逻辑：计算申万一级行业的热度分（动量+资金+广度），
每只股票的因子值等于其所属行业的热度分。
方向由回测确定（跟随 vs 过热反转）。

数据来源：panda_data（复用 alpha-001 已验证的取数逻辑）
"""

import sys
import os
import argparse
from datetime import datetime
from typing import Optional, List, Dict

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
    username = args.username or os.environ.get('PANDA_USERNAME')
    password = args.password or os.environ.get('PANDA_PASSWORD')
    if username and password:
        return username, password
    # 从项目 .env 文件加载
    for _ in range(10):
        d = os.path.dirname(os.path.abspath(__file__))
        for __ in range(_ + 1):
            d = os.path.dirname(d)
        env = os.path.join(d, '.env')
        if os.path.exists(env):
            try:
                with open(env) as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith('#') or '=' not in line:
                            continue
                        k, v = line.split('=', 1)
                        if k.strip() == 'PANDA_USERNAME':
                            username = v.strip().strip('"').strip("'")
                        elif k.strip() == 'PANDA_PASSWORD':
                            password = v.strip().strip('"').strip("'")
                if username and password:
                    return username, password
            except Exception:
                pass
    return username, password


# ============================================================
# 1. 数据获取
# ============================================================

def fetch_market_data(start_date: str, end_date: str, universe: Optional[List[str]] = None) -> pd.DataFrame:
    """拉取日频行情（复用 alpha-001 已验证的 panda_data 调用）"""
    print("  正在拉取日频行情...")
    kwargs = {'start_date': start_date, 'end_date': end_date, 'type': 'stock', 'st': False}
    if universe:
        kwargs['symbol'] = universe
    mkt = panda_data.get_market_data(**kwargs)
    if mkt.empty:
        raise ValueError("行情数据为空")
    mkt = mkt.rename(columns={'symbol': 'ts_code', 'date': 'trade_date'})
    mkt = mkt[mkt['trade_status'] == 0]
    mkt = mkt[mkt['close'] > 0]
    # 成交额：优先用接口字段，缺失则 close*volume 近似
    if 'amount' not in mkt.columns or mkt['amount'].isna().all():
        mkt['amount'] = mkt['close'] * mkt['volume']
    print(f"  行情: {len(mkt)} 条, {mkt['ts_code'].nunique()} 标的, {mkt['trade_date'].nunique()} 交易日")
    return mkt


def fetch_industry_constituents() -> pd.DataFrame:
    """拉取申万一级行业历史成分（含 in_date/out_date）"""
    print("  正在拉取申万行业成分...")
    ind = panda_data.get_industry_constituents()
    ind = ind.rename(columns={
        'stock_symbol': 'ts_code',
        'l1_code': 'industry_code',
        'l1_name': 'industry_name',
    })
    # 只保留申万一级
    ind = ind[['ts_code', 'industry_code', 'industry_name', 'in_date', 'out_date']].drop_duplicates()
    # 统一日期格式
    ind['in_date'] = pd.to_datetime(ind['in_date'], errors='coerce')
    ind['out_date'] = pd.to_datetime(ind['out_date'], errors='coerce')
    print(f"  行业成分: {len(ind)} 条映射, {ind['industry_name'].nunique()} 个行业")
    return ind


def merge_industry_pit(mkt: pd.DataFrame, ind: pd.DataFrame) -> pd.DataFrame:
    """
    Point-in-Time 行业映射（向量化版本）：
    对于每个 (ts_code, trade_date)，取最新的 in_date ≤ trade_date 且
    (out_date is NaT 或 out_date > trade_date) 的行业记录。
    """
    print("  正在做 PIT 行业映射...")
    mkt = mkt.copy()
    mkt['trade_dt'] = pd.to_datetime(mkt['trade_date'])

    # 对行业数据，给每个区间填充有效的 end_date
    ind = ind.copy()
    ind['out_date_filled'] = ind['out_date'].fillna(pd.Timestamp('2099-12-31'))

    # 用 merge_asof：按 ts_code 分组，对每个 trade_date 找最近的 in_date
    # 步骤：展开所有 (ts_code, trade_date) → 找 in_date ≤ trade_date 的最大 in_date
    mkt_sorted = mkt.sort_values('trade_dt')
    ind_sorted = ind.sort_values('in_date')

    # 使用 pandas merge_asof
    result = pd.merge_asof(
        mkt_sorted,
        ind_sorted[['ts_code', 'industry_code', 'industry_name', 'in_date', 'out_date_filled']],
        left_on='trade_dt',
        right_on='in_date',
        by='ts_code',
        direction='backward',  # 取 in_date ≤ trade_date 的最新记录
        allow_exact_matches=True,
    )

    # 过滤：trade_dt 必须在 [in_date, out_date_filled] 区间内
    result = result[
        (result['in_date'].notna()) &
        (result['trade_dt'] <= result['out_date_filled'])
    ]

    # 清理临时列
    result = result.drop(columns=['trade_dt', 'in_date', 'out_date_filled'], errors='ignore')

    n_stocks = result['ts_code'].nunique()
    n_ind = result['industry_name'].nunique()
    print(f"  PIT 映射完成: {len(result)} 条记录, {n_stocks} 标的, {n_ind} 个行业")
    return result


# ============================================================
# 2. 因子计算
# ============================================================

def compute_factor(df: pd.DataFrame) -> pd.DataFrame:
    """
    计算行业热度因子。

    对每个 (trade_date, industry_code) 计算三个分项：
    (1) 动量: 行业内个股 20日收益率等权均值
    (2) 资金: (当日总成交额 / 过去20日均值) - 1
    (3) 广度: 收盘价站上20日均线的个股占比

    各分项在同日跨行业 z-score 标准化后取均值，即为热度分。
    """
    df = df.copy()
    df = df.sort_values(['ts_code', 'trade_date']).reset_index(drop=True)

    # ---- 个股级计算 ----
    # 20日动量
    df['close_20d_ago'] = df.groupby('ts_code')['close'].shift(20)
    df['momentum_20d'] = (df['close'] - df['close_20d_ago']) / df['close_20d_ago']

    # 20日均线
    df['ma_20d'] = df.groupby('ts_code')['close'].transform(
        lambda x: x.rolling(20, min_periods=15).mean()
    )
    df['above_ma'] = (df['close'] > df['ma_20d']).astype(int)

    # ---- 行业级聚合 ----
    print("  正在聚合行业指标...")
    # 每日每个行业的总成交额
    ind_amount = df.groupby(['trade_date', 'industry_code'])['amount'].sum().reset_index(name='ind_amount')
    # 滚动 20 日均值
    ind_amount['ind_amount_20d_avg'] = ind_amount.groupby('industry_code')['ind_amount'].transform(
        lambda x: x.rolling(20, min_periods=10).mean()
    )

    # 每日每个行业的成分股数（用于等权均值）
    ind_count = df.groupby(['trade_date', 'industry_code']).size().reset_index(name='n_stocks')

    # 聚合
    agg = df.groupby(['trade_date', 'industry_code', 'industry_name']).agg(
        momentum=('momentum_20d', 'mean'),
        breadth=('above_ma', 'mean'),
        total_amount=('amount', 'sum'),
    ).reset_index()

    agg = agg.merge(ind_amount[['trade_date', 'industry_code', 'ind_amount_20d_avg']],
                    on=['trade_date', 'industry_code'], how='left')
    agg = agg.merge(ind_count, on=['trade_date', 'industry_code'], how='left')

    # 资金流：当日成交额 / 过去20日均值 - 1
    agg['capital_flow'] = agg['total_amount'] / agg['ind_amount_20d_avg'] - 1

    # 过滤行业成分股过少的情况
    agg = agg[agg['n_stocks'] >= 5]

    # ---- 每日有效行业数下限 & z-score 样本量提示 ----
    # 行业级横截面每日仅约 31 个点，样本量偏小、标准化噪声大。
    MIN_INDUSTRIES_PER_DAY = 10
    daily_ind = agg.groupby('trade_date')['industry_code'].nunique()
    thin_days = daily_ind[daily_ind < MIN_INDUSTRIES_PER_DAY]
    if len(thin_days) > 0:
        print(f"  [WARN] {len(thin_days)} 个交易日有效行业数 < {MIN_INDUSTRIES_PER_DAY}，"
              f"横截面 z-score 样本量偏小、噪声大（最小 {int(daily_ind.min())} 个行业/日）。")
    else:
        print(f"  [OK] 每日有效行业数 ≥ {MIN_INDUSTRIES_PER_DAY}（中位 {int(daily_ind.median())} 个/日）；"
              f"注意行业级横截面样本量本就有限，z-score 噪声不可忽视。")

    # ---- 横截面 z-score 标准化 ----
    print("  正在横截面标准化...")
    for col in ['momentum', 'capital_flow', 'breadth']:
        mean_col = agg.groupby('trade_date')[col].transform('mean')
        std_col = agg.groupby('trade_date')[col].transform('std')
        std_col = std_col.replace(0, np.nan)
        agg[f'{col}_z'] = (agg[col] - mean_col) / std_col

    # 热度分 = 三个 z-score 等权平均
    agg['heat_score'] = (agg['momentum_z'] + agg['capital_flow_z'] + agg['breadth_z']) / 3

    # ---- 映射回个股 ----
    heat_map = agg[['trade_date', 'industry_code', 'heat_score']].drop_duplicates()
    df = df.merge(heat_map, on=['trade_date', 'industry_code'], how='inner')
    df['factor_value'] = df['heat_score']

    # 横截面评分 0-100
    df['score'] = df.groupby('trade_date')['factor_value'].transform(
        lambda x: x.rank(pct=True)
    ) * 100

    # ---- 多持有期 forward return ----
    for H in [5, 10, 20]:
        df[f'forward_return_{H}d'] = df.groupby('ts_code')['close'].transform(
            lambda x: x.shift(-H) / x - 1
        )

    df = df.dropna(subset=['factor_value', 'score']).reset_index(drop=True)
    return df


# ============================================================
# 3. 元数据 & 质量检查
# ============================================================

def add_metadata(df: pd.DataFrame) -> pd.DataFrame:
    now = datetime.now()
    df = df.copy()
    df['factor_id'] = 'A7'
    df['factor_name'] = '概念热度'
    df['asset_type'] = 'stock'
    df['confidence'] = np.where(df['score'] >= 80, df['score'] / 100,
                                np.where(df['score'] <= 20, (100 - df['score']) / 100, 0.5))
    df['data_version'] = now.strftime('%Y%m%d_%H%M%S')
    df['update_time'] = now.isoformat()
    # 方向为过热反转：因子值（行业热度）越低越好 → rank 从小到大（rank1=最冷=最强买入），
    # 与 SKILL "从小到大" 描述及 signal(buy=低热) 自洽。
    df['rank'] = df.groupby('trade_date')['factor_value'].rank(ascending=True).astype(int)
    # 回测结论：Rank IC = -0.0418，方向 = 行业过热反转
    # 低热行业（score ≤ 20）→ buy，高热行业（score ≥ 80）→ sell
    conditions = [df['score'] <= 20, df['score'] >= 80]
    choices = ['buy', 'sell']
    df['signal'] = np.select(conditions, choices, default='hold')
    return df


def check_quality(df: pd.DataFrame) -> List[str]:
    errors = []
    # 主键唯一
    dup = df.duplicated(subset=['trade_date', 'ts_code', 'factor_id'], keep=False)
    if dup.any():
        errors.append(f"主键重复: {dup.sum()} 条")
    # 必填非空
    required = ['trade_date', 'asset_type', 'ts_code', 'factor_id', 'factor_name',
                'factor_value', 'score', 'signal', 'data_version', 'update_time']
    for col in required:
        if col in df.columns and df[col].isnull().any():
            errors.append(f"'{col}' 存在空值")
    # score 范围
    if 'score' in df.columns:
        if df['score'].min() < 0 or df['score'].max() > 100:
            errors.append(f"score 范围异常: [{df['score'].min():.2f}, {df['score'].max():.2f}]")
    # signal 枚举
    if 'signal' in df.columns:
        invalid = df[~df['signal'].isin(['buy', 'sell', 'hold'])]
        if len(invalid):
            errors.append(f"非法 signal: {invalid['signal'].unique().tolist()}")
    return errors


# ============================================================
# 4. 主入口
# ============================================================

def get_project_root() -> str:
    # 从 scripts/ → alpha-A7/开发产物/ → alpha-A7/ → 项目根
    d = os.path.dirname(os.path.abspath(__file__))  # scripts/
    d = os.path.dirname(d)  # 开发产物/
    d = os.path.dirname(d)  # alpha-A7/
    d = os.path.dirname(d)  # 作业/
    return d


def main():
    parser = argparse.ArgumentParser(description='Alpha-A7 概念热度因子计算')
    parser.add_argument('--start', type=str, default='20230101')
    parser.add_argument('--end', type=str, default=datetime.now().strftime('%Y%m%d'))
    parser.add_argument('--universe', type=str, nargs='*', default=None)
    parser.add_argument('--username', type=str, default=None)
    parser.add_argument('--password', type=str, default=None)
    args = parser.parse_args()

    print("=" * 60)
    print("Alpha-A7: 概念热度因子（申万一级行业热度）")
    print(f"执行时间: {datetime.now().isoformat()}")
    print("=" * 60)

    # 凭证
    username, password = load_credentials(args)
    if not username or not password:
        print("\n[错误] 未配置 panda_data 凭证。")
        sys.exit(1)

    # Step 0: 登录
    print("\n[0/4] 初始化 panda_data...")
    try:
        init_connection(username, password)
    except RuntimeError as e:
        print(f"\n[错误] {e}")
        sys.exit(1)

    # Step 1: 数据获取
    print("\n[1/4] 拉取数据...")
    try:
        mkt = fetch_market_data(args.start, args.end, args.universe)
        ind = fetch_industry_constituents()
    except Exception as e:
        print(f"\n[错误] 数据获取失败: {e}")
        sys.exit(1)

    # Step 2: PIT 合并 + 因子计算
    print("\n[2/4] PIT 行业映射 & 因子计算...")
    df = merge_industry_pit(mkt, ind)
    result = compute_factor(df)
    print(f"  有效记录: {len(result)}")
    print(f"  交易日: {result['trade_date'].nunique()}, 标的: {result['ts_code'].nunique()}")
    print(f"  行业数: {result['industry_name'].nunique()}")

    # Step 3: 元数据 & 质量检查
    print("\n[3/4] 添加元数据 & 质量检查...")
    final = add_metadata(result)
    errors = check_quality(final)
    if errors:
        print("  [FAIL] 质量检查:")
        for e in errors:
            print(f"    - {e}")
        sys.exit(1)
    print("  [PASS] 质量检查通过")

    # Step 4: 保存
    project_root = get_project_root()
    output_dir = os.path.join(project_root, 'alpha-A7', '生产产物')
    os.makedirs(output_dir, exist_ok=True)
    output_path = os.path.join(output_dir, '数据库.parquet')

    # 选输出列（§9 字段标准 + 辅助字段）
    out_cols = ['trade_date', 'ts_code', 'asset_type', 'factor_id', 'factor_name',
                'industry_code', 'industry_name',
                'factor_value', 'score', 'rank', 'signal', 'confidence',
                'momentum_20d', 'forward_return_5d', 'forward_return_10d', 'forward_return_20d',
                'data_version', 'update_time']
    out_cols = [c for c in out_cols if c in final.columns]
    final[out_cols].to_parquet(output_path, index=False)

    print(f"\n  结果已保存: {output_path}")
    print(f"  共 {len(final)} 条记录, {len(out_cols)} 个字段")
    print(f"  最新交易日: {final['trade_date'].max()}")

    # 最新交易日行业热度 Top 10
    latest = final[final['trade_date'] == final['trade_date'].max()]
    top_ind = latest.groupby('industry_name')['factor_value'].first().nlargest(10)
    print(f"\n--- 最新交易日行业热度 Top 10 ---")
    for name, val in top_ind.items():
        print(f"  {name:10s}  热度={val:+.4f}")

    print("\n" + "=" * 60)
    print("因子计算完成。运行 validate.py / backtest.py 进行验证。")
    print("=" * 60)


if __name__ == '__main__':
    main()
