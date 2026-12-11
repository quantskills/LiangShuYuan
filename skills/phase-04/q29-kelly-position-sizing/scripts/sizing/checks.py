"""
sizing.checks —— 配置校验与 Data Gate（只接受真实数据，fail-closed）

设计前提：本工具**只做真实数据研究**。没有 demo 模式、没有合成数据入口。
数据不合格时返回非零退出码，绝不产出结论。

Data Gate 是代码，不是清单：
  1. 真实数据来源与信号哈希，缺一即 FAIL
  2. 行情本身的质量检查（时区、单调性、缺口、标记价、资金费覆盖）
  3. 文件级校验（存在性、可解析、列齐全）
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .sample_policy import windows

from .report import sha256

REQUIRED_REAL_SOURCES = ["price_source", "mark_price_source", "funding_source",
                         "fee_schedule_source", "margin_tiers_source"]

REQUIRED_BAR_COLS = ["timestamp", "open", "high", "low", "close", "mark",
                     "funding_time", "funding_rate"]
REQUIRED_SIGNAL_COLS = ["signal_id", "generated_at_utc", "direction",
                        "planned_entry_at_utc", "exit_at_utc"]


def validate_config(cfg: dict, schema_path: Path) -> list[str]:
    """fail-closed：schema 不过就不跑。"""
    import jsonschema

    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    v = jsonschema.Draft7Validator(schema)
    doc = {k: val for k, val in cfg.items() if not k.startswith("_")}
    errs = [f"{'/'.join(map(str, e.path))}: {e.message}" for e in v.iter_errors(doc)]

    if errs:
        return errs

    # 真实数据是硬前提：不存在 synthetic_demo 兜底
    miss = [k for k in REQUIRED_REAL_SOURCES if not cfg["market"].get(k)]
    if cfg["market"].get("exchange") is None:
        miss.append("exchange")
    if miss:
        errs.append(f"缺少真实数据来源: {miss}（本工具不接受合成数据）")
    if not cfg["strategy"].get("signal_file_sha256"):
        errs.append("必须提供 signal_file_sha256：没有哈希就无法证明信号被冻结")
    if "slippage_bps" not in cfg.get("costs", {}):
        errs.append("缺少 costs.slippage_bps（必须是显式数字，不能依赖默认值）")
    if cfg["gate"]["external_risk_budget"]["enabled"]:
        errs.append(
            "外部风险预算已启用：这会使 r/(d+c) 成为所有模型的通用上限，"
            "五法被截成同一杠杆的常数倍（math-model.md §D）。"
            "确需启用请在 comparison 中保留 untouched 子样本报告。")
    if cfg["market"]["contract_type"] not in {"linear_perpetual", "futures", "linear_futures"}:
        errs.append("回放只支持线性合约")
    if not cfg["costs"].get("funding_included_in_x", True):
        errs.append("训练单位收益必须与执行账本采用同一资金费口径")
    if not np.isfinite(cfg["costs"]["fee_per_leg"]):
        errs.append("单边手续费参数必须为有限值")
    if not 0 <= cfg["costs"]["slippage_bps"] < 10000:
        errs.append("滑点必须介于 0（含）和 10000 bp（不含）之间")
    matching = cfg.get("comparison", {}).get("exposure_matching", {})
    if matching.get("enabled"):
        valid = {"fixed_risk", "vol_target", "kelly", "fractional_kelly"}
        if (matching["reference_model"] != "kl_robust_kelly"
                or not set(matching["matched_models"]) <= valid
                or matching.get("risk_measure", "sigma") != "sigma"):
            errs.append("当前匹配方案支持 DRK 参考及执行仓位 × 训练波动率")
    return errs


def funding_flags(values):
    flags = values.astype(str).str.strip().str.lower().map(
        {"true": True, "false": False, "1": True, "0": False, "1.0": True, "0.0": False})
    if flags.isna().any():
        raise ValueError("funding_time 只能使用 bool 或 0/1")
    return flags.astype(bool)


def data_gate(cfg: dict, signals: pd.DataFrame, bars: pd.DataFrame,
              root: Path | None = None) -> tuple[str, list[str]]:
    """PASS / PARTIAL / FAIL 及理由。只有 PASS 才允许出结论。"""
    notes: list[str] = []
    status = "PASS"
    root = Path(root or cfg.get("_root", "."))

    def fail(msg: str) -> None:
        nonlocal status
        notes.append(msg)
        status = "FAIL"

    def partial(msg: str) -> None:
        nonlocal status
        notes.append(msg)
        if status != "FAIL":
            status = "PARTIAL"

    # ---- 1) 数据来源声明 ----
    allow_test = bool(cfg.get("research", {}).get("allow_test_fixture", False))
    for k in REQUIRED_REAL_SOURCES:
        v = cfg["market"].get(k)
        if not v:
            fail(f"缺少数据来源声明: {k}")
        elif not allow_test and ("fixture" in str(v).lower()
                                  or "synthetic" in str(v).lower()
                                  or str(v).strip().lower() == "test"):
            fail(f"真实模式不接受测试/合成来源: {k}={v}（如确为测试请显式 "
                 f"research.allow_test_fixture=true）")

    # ---- 2) 信号文件 ----
    sig_path = root / cfg["strategy"]["frozen_signals_path"]
    declared = cfg["strategy"].get("signal_file_sha256")
    if not sig_path.exists():
        fail(f"信号文件不存在: {sig_path}")
    elif not declared:
        fail("signal_file_sha256 为空：信号冻结未被锁定")
    else:
        actual = sha256(sig_path)
        if actual != declared:
            fail(f"信号文件哈希不匹配：声明 {declared[:12]}… 实际 {actual[:12]}…"
                 f"（信号文件被改动过，或声明写错）")

    miss = [c for c in REQUIRED_SIGNAL_COLS if c not in signals.columns]
    if miss:
        fail(f"信号文件缺列: {miss}")
        return status, notes
    if signals["signal_id"].duplicated().any():
        n = int(signals["signal_id"].duplicated().sum())
        fail(f"信号存在 {n} 条重复 signal_id")
    if not set(signals["direction"].unique()) <= {-1, 0, 1}:
        fail(f"direction 只允许 -1/0/+1，实际 {sorted(signals['direction'].unique())}")
    if signals["signal_id"].isna().any():
        fail("存在空 signal_id")

    t_signal, t_entry, t_exit = (
        pd.to_datetime(signals[k], utc=True, errors="coerce", format="mixed")
        for k in ("generated_at_utc", "planned_entry_at_utc", "exit_at_utc")
    )
    invalid = t_signal.isna() | t_entry.isna() | t_exit.isna() | (t_signal > t_entry) | (t_entry >= t_exit)
    if invalid.any():
        fail(f"{int(invalid.sum())} 条信号不满足生成时间 ≤ 入场时间 < 退出时间")

    # ---- 3) 行情 ----
    miss = [c for c in REQUIRED_BAR_COLS if c not in bars.columns]
    if miss:
        fail(f"行情文件缺列: {miss}")
        return status, notes

    ts = pd.to_datetime(bars["timestamp"], utc=True, errors="coerce", format="mixed")
    if ts.isna().any():
        fail(f"timestamp 有 {int(ts.isna().sum())} 行无法解析为时间")
    if not ts.is_monotonic_increasing:
        fail("timestamp 非单调递增（行情必须按时间排序）")
    if ts.duplicated().any():
        fail(f"timestamp 有 {int(ts.duplicated().sum())} 个重复时点")

    if ts.notna().sum() > 10:
        d = ts.dropna().diff().dropna().dt.total_seconds()
        med = float(d.median()) if len(d) else 0.0
        if med > 0:
            gaps = int((d > med * 6).sum())
            if gaps:
                partial(f"检测到 {gaps} 处行情缺口（间隔 > 6×中位数 {med:.0f}s），"
                        f"跨缺口的交易结果不可靠")

    for c in ["open", "high", "low", "close", "mark"]:
        v = pd.to_numeric(bars[c], errors="coerce")
        if (~np.isfinite(v)).any():
            fail(f"{c} 有 {int((~np.isfinite(v)).sum())} 个不可解析/空值")
        elif (v <= 0).any():
            fail(f"{c} 存在非正值")

    if status != "FAIL":
        bad_hl = int((bars["high"] < bars["low"]).sum())
        if bad_hl:
            fail(f"{bad_hl} 行 high < low，行情文件结构错误")

    if status != "FAIL":
        dev = (bars["mark"].astype(float) / bars["close"].astype(float) - 1).abs()
        if dev.max() < 1e-9:
            partial("mark 与 close 完全相同：无法区分标记价与成交价，"
                    "强平判定将退化为收盘价近似")
        elif dev.quantile(0.999) > 0.05:
            partial(f"mark 与 close 偏离 99.9% 分位达 {dev.quantile(0.999):.2%}，"
                    f"请确认标记价来源正确")

    if status != "FAIL" and not np.isfinite(pd.to_numeric(bars["funding_rate"], errors="coerce")).all():
        fail("资金费率存在空值或非有限值")

    if status != "FAIL" and cfg["market"].get("contract_type") == "linear_perpetual":
        try:
            n_f = int(funding_flags(bars["funding_time"]).sum())
        except ValueError as error:
            fail(str(error))
            return status, notes
        if n_f == 0:
            partial("没有任何资金费结算时点：永续合约的资金费成本未计入")
        else:
            span_days = (ts.max() - ts.min()).total_seconds() / 86400.0
            expected = max(int(span_days * 3), 1)
            if n_f < expected * 0.5:
                partial(f"资金费结算 {n_f} 次，按 8h 频率应约 {expected} 次，覆盖不足")

    # ---- 4) 时间区间与拆分 ----
    exp = cfg["experiment"]
    try:
        _, (va_start, va_end), (te_start, te_end) = windows(exp)
        for name, start, end in (("验证", va_start, va_end), ("测试", te_start, te_end)):
            covered = int(((ts >= start) & (ts < end)).sum())
            if covered < (50 if name == "测试" else 2):
                fail(f"{name}区间只有 {covered} 根 bar，不足以评估")
    except (KeyError, ValueError) as e:
        fail(f"时间窗口配置无法解析: {e}")

    # ---- 5) 信号必须落在行情覆盖范围内 ----
    if status != "FAIL":
        outside = ~t_entry.isin(ts) | ~t_exit.isin(ts)
        if outside.any():
            fail(f"{int(outside.sum())} 条信号的入场/退出时点无法对齐行情")
        elif "volume" in bars:
            volume = pd.to_numeric(bars["volume"], errors="coerce")
            if (~np.isfinite(volume) | (volume < 0)).any():
                fail("成交量包含无效值")
            else:
                no_volume = set(ts[volume == 0])
                active = signals["direction"] != 0
                entry_zero = int((active & t_entry.isin(no_volume)).sum())
                exit_zero = int((active & t_exit.isin(no_volume) & ~t_entry.isin(no_volume)).sum())
                if entry_zero:
                    notes.append(f"{entry_zero} 条信号入场 bar 未见成交。保留信号，模拟拒单且排除该训练收益标签")
                if exit_zero:
                    fail(f"{exit_zero} 条信号的计划退出 bar 成交量为零，当前回放无法验证退出")
    return status, notes
