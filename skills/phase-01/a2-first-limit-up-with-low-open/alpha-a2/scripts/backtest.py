"""
首板低开低吸因子（A2）回测评估脚本

回测设定：
  - 买入价：T+1 开盘价
  - 卖出价：T+2 开盘价
  - 手续费：买入佣金 0.03% + 卖出佣金 0.03% + 印花税 0.1% = 合计 0.16%
  - 持仓方式：每个信号等权

输出指标：
  IC / Rank IC / ICIR
  分层收益（按低开幅度分 5 层）
  多空收益
  最大回撤
  日均信号数（近似换手率）
  年度分层表（样本外）
  最新信号样例
"""

import argparse
import sys
import os
from datetime import datetime

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(__file__))
from validate import get_returns_from_factor

BACKTEST_START = "20260101"
BACKTEST_END = "20260630"
FEE_RATE = 0.0016  # 双边费用：佣金 0.03%×2 + 印花税 0.1%（仅卖出）
N_LAYERS = 5


def compute_ic_series(df: pd.DataFrame) -> pd.Series:
    return df.groupby("trade_date").apply(
        lambda g: g["factor_value"].corr(g["return_net"]) if len(g) > 1 else np.nan
    ).dropna()


def compute_rank_ic_series(df: pd.DataFrame) -> pd.Series:
    return df.groupby("trade_date").apply(
        lambda g: g["factor_value"].rank().corr(g["return_net"].rank()) if len(g) > 1 else np.nan
    ).dropna()


def layer_returns(df: pd.DataFrame, n: int = N_LAYERS) -> pd.DataFrame:
    """按 factor_value 分 n 层，计算各层平均净收益"""
    df = df.copy()
    df["layer"] = df.groupby("trade_date")["factor_value"].transform(
        lambda x: pd.qcut(x, n, labels=False, duplicates="drop") + 1
        if len(x) >= n else pd.Series([1] * len(x), index=x.index)
    )
    layer_ret = df.groupby("layer")["return_net"].mean()
    return layer_ret


def detailed_layer_analysis(df: pd.DataFrame):
    """按与 -3.5% 的距离分层分析（每0.5%一层，共5层，范围限定在-6%~-1%）"""
    df = df.copy()
    
    df = df[(df["factor_value"] >= -0.06) & (df["factor_value"] <= -0.01)].copy()
    
    target = -0.035
    df["distance_to_target"] = np.abs(df["factor_value"] - target)
    
    layer_defs = [
        {"distance": (0, 0.005), "label": "第1层（距离0~0.5%）", "range": "-3%~-4%"},
        {"distance": (0.005, 0.01), "label": "第2层（距离0.5%~1%）", "range": "-2.5%~-3% / -4%~-4.5%"},
        {"distance": (0.01, 0.015), "label": "第3层（距离1%~1.5%）", "range": "-2%~-2.5% / -4.5%~-5%"},
        {"distance": (0.015, 0.02), "label": "第4层（距离1.5%~2%）", "range": "-1.5%~-2% / -5%~-5.5%"},
        {"distance": (0.02, 0.025), "label": "第5层（距离2%~2.5%）", "range": "-1%~-1.5% / -5.5%~-6%"},
    ]
    
    results = []
    for layer in layer_defs:
        mask = (df["distance_to_target"] >= layer["distance"][0]) & (df["distance_to_target"] < layer["distance"][1])
        layer_data = df[mask]
        
        if len(layer_data) == 0:
            results.append({
                "分层": layer["label"],
                "低开幅度范围": layer["range"],
                "信号数": 0,
                "平均收益": np.nan,
                "胜率": np.nan,
                "最大收益": np.nan,
                "最小收益": np.nan,
                "收益标准差": np.nan,
            })
            continue
        
        layer_ic = layer_data["factor_value"].corr(layer_data["return_net"])
        
        results.append({
            "分层": layer["label"],
            "低开幅度范围": layer["range"],
            "信号数": len(layer_data),
            "平均收益": round(layer_data["return_net"].mean(), 4),
            "胜率": round((layer_data["return_net"] > 0).mean(), 4),
            "最大收益": round(layer_data["return_net"].max(), 4),
            "最小收益": round(layer_data["return_net"].min(), 4),
            "收益标准差": round(layer_data["return_net"].std(), 4),
            "IC": round(layer_ic, 4),
        })
    
    return pd.DataFrame(results)


def max_drawdown(cum_returns: pd.Series) -> float:
    roll_max = cum_returns.cummax()
    drawdown = (cum_returns - roll_max) / roll_max.replace(0, np.nan)
    return float(drawdown.min())


def portfolio_equity(df: pd.DataFrame) -> pd.Series:
    """等权组合日净值曲线（每个信号日等权重买入，下一交易日开盘卖出）"""
    daily_ret = df.groupby("trade_date")["return_net"].mean()
    equity = (1 + daily_ret).cumprod()
    return equity


def annual_stats(df: pd.DataFrame) -> pd.DataFrame:
    """按年统计 n_signals / avg_return / IC"""
    df = df.copy()
    df["year"] = df["trade_date"].str[:4]
    results = []
    for year, g in df.groupby("year"):
        ic_vals = g.groupby("trade_date").apply(
            lambda x: x["factor_value"].corr(x["return_net"]) if len(x) > 1 else np.nan
        ).dropna()
        results.append({
            "year": year,
            "n_signals": len(g),
            "avg_return_net": round(g["return_net"].mean(), 4),
            "IC": round(ic_vals.mean(), 4) if len(ic_vals) > 0 else np.nan,
            "win_rate": round((g["return_net"] > 0).mean(), 4),
        })
    return pd.DataFrame(results)


def turnover_rate(df: pd.DataFrame) -> float:
    """换手率：每日信号数量 / 总标的数（近似）"""
    daily_count = df.groupby("trade_date")["ts_code"].count()
    return float(daily_count.mean())


def print_separator(title: str = ""):
    print("\n" + "─" * 60)
    if title:
        print(f"  {title}")
    print("─" * 60)


def run_backtest(start_date: str, end_date: str, verbose: bool = True):
    print(f"[INFO] 回测范围：{start_date} ~ {end_date}")
    df = get_returns_from_factor(start_date, end_date, fee_rate=FEE_RATE, filter_low_open=False)

    if len(df) == 0:
        print("[WARN] 无有效信号，回测终止")
        return

    # ── IC / Rank IC / ICIR ──────────────────────────────
    print_separator("IC / Rank IC / ICIR")
    ic_series = compute_ic_series(df)
    ric_series = compute_rank_ic_series(df)

    ic_mean = ic_series.mean()
    ic_std = ic_series.std()
    icir = ic_mean / ic_std if ic_std > 0 else np.nan
    ric_mean = ric_series.mean()

    print(f"  IC 均值     : {ic_mean:.4f}")
    print(f"  IC 标准差   : {ic_std:.4f}")
    print(f"  ICIR        : {icir:.4f}")
    print(f"  Rank IC 均值: {ric_mean:.4f}")
    print(f"  有效交易日数: {len(ic_series)}")
    print(f"  总信号数    : {len(df)}")

    # ── 分层收益 ─────────────────────────────────────────
    print_separator(f"分层收益（{N_LAYERS} 层，按低开幅度）")
    layer_ret = layer_returns(df, N_LAYERS)
    for layer, ret in layer_ret.items():
        bar = "█" * int(abs(ret) * 1000)
        direction = "+" if ret > 0 else "-"
        print(f"  第{layer}层: {ret:+.4f}  {direction}{bar}")
    if len(layer_ret) >= 2:
        long_short = layer_ret.iloc[-1] - layer_ret.iloc[0]
        print(f"\n  多空收益（高分层 - 低分层）: {long_short:+.4f}")

    # ── 详细分层分析（按低开幅度区间） ────────────────────
    print_separator("详细分层分析（按低开幅度区间）")
    detailed_df = detailed_layer_analysis(df)
    print(detailed_df.to_string(index=False))
    
    best_layer = detailed_df.loc[detailed_df["平均收益"].idxmax()]
    print(f"\n  [最优区间] {best_layer['分层']} | 平均收益={best_layer['平均收益']:+.4f} | "
          f"胜率={best_layer['胜率']:.2%} | 信号数={best_layer['信号数']}")

    # ── 净值曲线 & 最大回撤 ───────────────────────────────
    print_separator("净值曲线 & 最大回撤")
    equity = portfolio_equity(df)
    total_ret = float(equity.iloc[-1] - 1) if len(equity) > 0 else np.nan
    mdd = max_drawdown(equity)
    daily_ret = df.groupby("trade_date")["return_net"].mean()
    win_rate = (daily_ret > 0).mean()
    avg_ret = df["return_net"].mean()

    print(f"  总收益率    : {total_ret:+.4f} ({total_ret*100:.2f}%)")
    print(f"  最大回撤    : {mdd:.4f} ({mdd*100:.2f}%)")
    print(f"  单笔均收益  : {avg_ret:+.4f}")
    print(f"  单笔胜率    : {win_rate:.4f} ({win_rate*100:.2f}%)")
    print(f"  日均信号数  : {turnover_rate(df):.1f}")

    # ── 年度统计 ─────────────────────────────────────────
    print_separator("年度统计（样本外为 2022-2024）")
    annual = annual_stats(df)
    print(annual.to_string(index=False))

    # ── 信号样例（最新 20 条） ────────────────────────────
    print_separator("最新 20 条 buy 信号样例")
    sample = df.sort_values("trade_date", ascending=False).head(20)
    print(sample[["trade_date", "ts_code", "factor_value", "return_net"]].to_string(index=False))

    return {
        "IC": ic_mean,
        "RankIC": ric_mean,
        "ICIR": icir,
        "total_return": total_ret,
        "max_drawdown": mdd,
        "win_rate": float(win_rate),
        "avg_return_net": float(avg_ret),
        "n_signals": len(df),
    }


def main():
    parser = argparse.ArgumentParser(description="首板低开低吸因子回测")
    parser.add_argument("--start_date", default=BACKTEST_START)
    parser.add_argument("--end_date", default=BACKTEST_END)
    args = parser.parse_args()

    print("=" * 60)
    print("首板低开低吸因子（A2）回测报告")
    print(f"生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print("=" * 60)

    stats = run_backtest(args.start_date, args.end_date)

    print("\n" + "=" * 60)
    if stats:
        print(f"[完成] IC={stats['IC']:.4f} | ICIR={stats['ICIR']:.4f} | "
              f"MDD={stats['max_drawdown']:.4f} | 胜率={stats['win_rate']:.4f}")


if __name__ == "__main__":
    main()
