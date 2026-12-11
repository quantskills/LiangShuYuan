"""Render an audit-friendly view of holdout equity and the documented failure case."""

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter


def research_chart(daily, case, path, target, cfg):
    plt.rcParams.update({"font.family": ["Microsoft YaHei", "DejaVu Sans"], "axes.spines.top": False,
                         "axes.spines.right": False, "axes.unicode_minus": False,
                         "axes.labelcolor": "#334155", "xtick.color": "#475569", "ytick.color": "#475569",
                         "axes.edgecolor": "#cbd5e1", "font.size": 10})
    fig, (top, bottom) = plt.subplots(2, 1, figsize=(11.2, 7.7), layout="constrained")
    colors = {"B0": "#28558d", "B1": "#b55b29"}
    labels = {"B0": "B0 统计基线", "B1": "B1 压榨毛差过滤"}
    top.set_title("2023–2025 年样本外 · 扣费后累计盈亏", loc="left", fontweight="bold", pad=10)
    for tag, color in colors.items():
        frame = daily[daily.phase.eq("holdout") & daily.strategy.eq(tag)]
        top.plot(frame.date, frame.equity - cfg["initial_equity_cny"], color=color, linewidth=1.8, label=labels[tag])
    top.axhline(0, color="#94a3b8", linewidth=0.9)
    top.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"{value / 10000:.1f} 万"))
    top.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 7)))
    top.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    top.set_ylabel("人民币")
    top.legend(loc="best", frameon=False)

    bottom.set_title(f"关系失效案例 · {case.expiry} 同月对 · 以入场中枢衡量", loc="left", fontweight="bold", pad=10)
    bottom.axvspan(case.entry_date, case.exit_date, color="#e8eef8", alpha=0.85, label="持仓区间")
    sign = 1 if case.qty_Y > 0 else -1
    bottom.plot(path.date, path.z_entry_anchor * sign, color="#28558d", linewidth=1.8, label="按方向调整后的 Z")
    bottom.axhline(cfg["target_signed_z"], color="#47856a", linestyle="--", label="回归目标", linewidth=1)
    bottom.axhline(cfg["stop_signed_z"], color="#ab5260", linestyle="--", label="止损阈值", linewidth=1)
    bottom.axvline(case.signal_date, color="#59677f", linestyle=":", linewidth=1, label="信号日")
    bottom.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=4, maxticks=7))
    bottom.xaxis.set_major_formatter(mdates.DateFormatter("%m-%d"))
    bottom.set_ylabel("相对入场中枢的标准差")
    bottom.legend(loc="best", frameon=False, ncol=3, fontsize=8.5)
    for axis in (top, bottom):
        axis.grid(axis="y", color="#e2e8f0", linewidth=0.7)
        axis.set_axisbelow(True)
    fig.savefig(target, dpi=165, facecolor="white")
    plt.close(fig)
