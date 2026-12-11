"""
sizing.markdown —— 8 件套产物生成

结论由**计算值**驱动，不由模板话术驱动：CI 跨零就写"未确认"，样本不足就写
"数据不足"，不改写为"支持"。这是 evaluation.md §5 的可执行版本。
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from .sizer import MODELS, SHORT


def _f(x, nd=4, dash="—"):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return dash
    return f"{x:.{nd}f}"


def _pct(x, nd=2, dash="—"):
    if x is None or (isinstance(x, float) and not np.isfinite(x)):
        return dash
    return f"{100 * x:.{nd}f}%"


def _row(rows, model, split):
    for r in rows:
        if r.get("model") == model and r.get("split") == split:
            return r
    return {}


def write_markdown(ctx: dict, outdir: Path) -> None:
    cfg, meta = ctx["cfg"], ctx["meta"]
    rows, bs, curve = ctx["rows"], ctx["bs"], ctx["curve"]
    robust, edge = ctx["robust"], ctx["edge"]
    sw, hk_mean = ctx["sw"], ctx["hk_mean"]
    label = meta.get("label", cfg["research"].get("data_label", "UNKNOWN"))
    is_test = str(label).upper() in ("TEST_FIXTURE", "SYNTHETIC_DEMO")
    mode = cfg["account"]["margin_mode"]
    sel = bool(cfg["experiment"].get("select_hyperparams", True))
    sel_text = ("验证期按候选逐个回放、取验证期增长最大者"
                if sel else "由配置直接指定（未做验证期选择）")
    margin_text = "账户级（cross）" if mode == "cross" else "逐仓（isolated）"
    fee_value = cfg["costs"]["fee_per_leg"]
    fee_text = (f"{fee_value} {cfg['account']['currency']}/手/边"
                if cfg["costs"]["fee_basis"] == "contract" else f"{fee_value} × 成交名义额/边")
    impact_text = ("数据本身就是构造的，任何真实市场结论都不能从这里得出。"
                   if is_test else
                   "数据来源由用户声明；工具不验证远端真实性。cross 模式只有每根 bar "
                   "一个 mark 时，bar 内强平路径不可复原，标记 `liquidation_unverified`；"
                   "穿仓缺口已记录在 `liquidation_shortfall`，但交易所社会化/保险基金未建模。")

    drk = _row(rows, "kl_robust_kelly@matched", "test")
    n_test = drk.get("n_trades", 0) or 0

    # ---------------------------------------------------------------- H1..H4
    h4_ci = bs.get("fractional_kelly", {})
    match = ctx.get("match") or {}
    confirm = (not is_test and ctx["gate_status"] == "PASS"
               and edge.get("verdict") == "edge_detected"
               and ctx.get("baseline", {}).get("status") in {"frozen", "compared"})
    reason = "确认性结论要求真实合格数据、训练期可辨识边际和独立基线锁。"
    confidence = cfg["experiment"]["confidence_level"]

    def pair_sample(model):
        return min(n_test, _row(rows, f"{model}@matched", "test").get("n_trades") or 0)

    def verdict(ci, n, name):
        if not confirm:
            return "仅诊断", reason
        if n < 30:
            return "数据不足", f"测试段仅 {n} 笔成交，低于 30 笔的最低判别门槛。"
        if not ci or not np.isfinite(ci.get("lo", np.nan)):
            return "数据不足", "bootstrap 未产出有效区间。"
        if ci["lo"] > 0:
            return "支持", f"配对差 {ci['diff']:+.4f}，{confidence:.0%} CI [{ci['lo']:+.4f}, {ci['hi']:+.4f}] 全为正。"
        if ci["hi"] < 0:
            return "不支持", f"配对差 {ci['diff']:+.4f}，{confidence:.0%} CI [{ci['lo']:+.4f}, {ci['hi']:+.4f}] 全为负。"
        return "不支持", (f"配对差 {ci['diff']:+.4f}，{confidence:.0%} CI [{ci['lo']:+.4f}, {ci['hi']:+.4f}] "
                          f"跨零，未能确认增量改善。")

    def verdict_h1(n):
        fr = bs.get("fixed_risk") or {}
        vo = bs.get("vol_target") or {}
        if not confirm:
            return "仅诊断", reason
        if n < 30:
            return "数据不足", f"测试段仅 {n} 笔成交，低于 30 笔的最低判别门槛。"
        if not all(np.isfinite(ci.get(k, np.nan)) for ci in (fr, vo) for k in ("lo", "hi")):
            return "数据不足", "FR 或 VOL 的配对 bootstrap 缺失。"
        bad = [SHORT[m] for m in ("fixed_risk", "vol_target", "kl_robust_kelly")
               if (match.get(m) or {}).get("status", "disabled") != "ok"]
        if bad:
            return "数据不足", (f"匹配核验未通过（{', '.join(bad)}）："
                                "见 matching_audit.csv，无法把增长差归因于仓位规则。")
        txt = (f"FR: {fr['diff']:+.4f} [{fr['lo']:+.4f},{fr['hi']:+.4f}]；"
               f"VOL: {vo['diff']:+.4f} [{vo['lo']:+.4f},{vo['hi']:+.4f}]")
        if fr["lo"] > 0 and vo["lo"] > 0:
            return "支持", txt + "；两者区间均全为正。"
        if fr["hi"] < 0 and vo["hi"] < 0:
            return "不支持", txt + "；两者区间均全为负。"
        if fr["lo"] > 0 or vo["lo"] > 0:
            return "部分支持", txt + "。仅一个对照的区间为正。"
        return "未证实", txt + "。两个对照均未证实增长改善。"

    v1, r1 = verdict_h1(min(pair_sample("fixed_risk"), pair_sample("vol_target")))
    v4, r4 = verdict(h4_ci, pair_sample("fractional_kelly"), "H4")
    if confirm and any(match[m]["status"] != "ok" for m in ("fractional_kelly", "kl_robust_kelly")):
        v4, r4 = "数据不足", "FK 匹配核验未通过，H4 的匹配对照不可比。"

    ruin_h = _f((robust.get("ruin") or {}).get("h_ruin"), 2)

    # ---------------------------------------------------------------- 文件
    (outdir / "research_protocol.md").write_text(f"""# 研究协议

数据标签：**{label}**

## 1. 研究问题

在**一个已冻结的单一信号**上，只改变仓位规则，比较五种规则：

| 代号 | 规则 | 关键参数 |
|---|---|---|
| FR | 固定风险 | r={cfg['gate']['external_risk_budget']['per_trade_budget']}, 止损距离来自信号文件 |
| VOL | 波动率目标 | σ目标={cfg['model_params']['volatility_target_annual']}（年化） |
| K | 经典 Kelly | 训练分布约束下的期望对数增长最大化 |
| FK | 分数 Kelly | γ={cfg['model_params']['fraction_kelly_selected']} |
| DRK | KL 分布鲁棒 Kelly | δ={cfg['model_params']['robust_kl_radius_selected']} |

## 2. 固定项（不可变）

- 信号序列：`{cfg['strategy']['frozen_signals_path']}`（sha256 见 `io_index.json`）
- 方向、入出场规则、止损规则、合约与撮合口径
- 初始权益 {cfg['account']['initial_equity']:,} {cfg['account']['currency']}，
  手续费 {fee_text}，滑点 {cfg['costs']['slippage_bps']} bps

## 3. 可变项（仅限）

名义仓位比例 `h`、缩仓系数 `γ`、KL 半径 `δ`。**不允许**改动信号或事后挑选 `δ`。

## 4. 时间划分（UTC）

- 训练：{cfg['experiment']['training_window']['start']} → {cfg['experiment']['training_window']['end']}
- 验证：{cfg['experiment']['validation_window']['start']} → {cfg['experiment']['validation_window']['end']}
- **保留测试**：{cfg['experiment']['final_test_interval']['start']} → {cfg['experiment']['final_test_interval']['end']}

## 5. 防泄漏

- 使用 UTC 半开区间。训练标签在退出 bar 结束后可用，按 {cfg['experiment'].get('embargo_hours', 24)} 小时 embargo 筛选。
- `δ`、`γ`：{sel_text}。执行风险匹配系数在验证期校准并锁定。
- 验证与测试使用同一训练快照，各自从同样的期初权益和空仓状态回放。期末开放仓位按标记价计值。

## 6. 工具契约

本产物由**工具**生成，不是研究报告。工具保证与否如下：

| 工具**保证** | 工具**不保证** |
|---|---|
| 公式与 `references/math-model.md` 逐位一致（有测试锁定） | 任何品种、任何时段上的结论 |
| 决策时点只用已结算交易，不窥视未来 | 你的信号本身有真实边际 |
| 五法在同一成本/杠杆/保证金/强平口径下比较 | 数值可外推到其他市场 |
| 门控分层正确，缩仓只生效一次 | `δ` 的最优标定 |
| 数据不合格时拒绝运行（退出码 2/3） | 部分强平、穿仓清算 |
| 数值产物（trades/equity/metrics/robustness）逐位一致 | 实盘成交质量 |

**工具拒绝做的事**：在数据不完整时给出结论；在杠杆不匹配时宣称某规则更优；
把"没有显著差异"写成"已证明等价"；把合成演示写进任何汇报。

## 7. 识别性声明

默认配置**关闭**外部风险预算（`gate.external_risk_budget.enabled=false`）。
若开启，`r/(d+c)` 会成为对所有模型生效的通用上限，五法被截成同一杠杆的常数倍，
H1 结构性不可识别（`references/math-model.md` §D）。

**等风险匹配默认强制**：FR / VOL / K / FK 在验证期回放候选比例，使共同信号上的执行风险代理尽量接近 DRK，测试期冻结。未匹配的结果单列为 `variant=raw`，
只能称为"不同杠杆水平下的表现差异"。
""", encoding="utf-8")

    (outdir / "data_audit.md").write_text(f"""# 数据审计

## Data Gate：**{ctx['gate_status']}**

{chr(10).join('- ' + n for n in ctx['gate_notes'])}

## 数据标签

`{label}`

> {meta.get('warning', '（无）')}

## 覆盖

| 项 | 值 |
|---|---|
| 区间 | {meta.get('start')} → {meta.get('end')} |
| bar 频率 | {meta.get('freq')} |
| bar 数 | {meta.get('n_bars')} |
| 信号数 | {meta.get('n_signals')} |
| 策略 | {meta.get('strategy')} |

## 成本与保证金口径

- 手续费：{fee_text}，开仓和平仓分别收取。
- 滑点：{cfg['costs']['slippage_bps']} bps，按**实际成交价**记账
  → 按 `math-model.md` §A 规定，`c_slip` 强制取 0，不得重复扣除
- 资金费：{cfg['costs']['funding_sign']}，按输入的结算 bar，在开仓后、计划退出前处理
- 保证金：初始 {cfg['account']['max_initial_margin_fraction']} 占用上限，
  费用和保证金使用输入的固定档位，强平按{margin_text}口径近似

## 缺口与影响

"见上文 Data Gate 说明。"
{impact_text}
""", encoding="utf-8")

    mode = cfg["account"]["margin_mode"]
    if mode == "cross":
        mode_text = (
            "账户级判定：每个 bar 收盘后计算 `权益 = 现金 + Σ(保证金 + 浮盈)`，\n"
            "当 `权益 <= Σ 维持保证金` 时全平。因为 `h` 是相对**账户权益**定义的，\n"
            "强平必须在这一层判定；用逐仓单仓公式会得到与 `h` 无关的强平距离，\n"
            "使所有模型在同一批交易上同时爆仓（这是建模陷阱，不是市场事实）。")
    else:
        mode_text = (
            "逐仓：`P_liq,long = P0(1−1/λ)/(1−mmr)`，`P_liq,short = P0(1+1/λ)/(1+mmr)`，\n"
            "λ=1/im_rate。逐笔检查 bar 内 high/low，穿仓按亏损=保证金封顶。\n"
            "注意：该式给出的强平距离与 `h` 无关，故不同仓位规则会在同一批\n"
            "交易上同时强平，比较结果会被这一伪影污染。")

    (outdir / "model_spec.md").write_text(f"""# 模型规格

## 变量定义

`h = 合约名义价值 / 开仓前账户权益`，**不是**界面杠杆，也**不是**保证金占用率。

## 五式

```
FR   h = r / (d + c + g)
VOL  h = σ_target / σ_hat(同口径年化)
K    h = argmax Σ p̂_j ln(1+h x_j)          s.t. 0<=h<=cap, 1+h x_j>0
FK   h = γ · h_K                            γ∈[0,1]，验证期冻结
DRK  h = argmax_h min_{{p: KL(p||p̂)<=δ}} Σ p_j ln(1+h x_j)
```

## 求解器

- 内层最坏分布：`p* ∝ p̂·exp(-ℓ/η)`，`η` 由 `KL(p*||p̂)=δ` 二分求出，
  全程 log-sum-exp，避免指数溢出。
- 外层：`W(h)` 在可行域内凹（支撑函数复合论证，`math-model.md` §B），
  故 `W'(h)=Σ p*_j x_j/(1+h x_j)` 单减，二分即全局最优。
- `h→0+` 的稳健方向导数用 `min_{{p∈U}} E_p[x]`；该值 ≤0 时 `h=0` 是唯一最优。
- 每次求解返回一阶残差、KL 残差、概率和残差，供断言。

## 门控（三层，缩仓只生效一次）

```
h_shrunk  = γ_model · h_theoretical          # 仅此一处缩仓
h_cap_ex  = min(L_max, buffer/im_rate, 1/(stress+mmr))
h_cap_agg = (account_cap · E − existing_notional) / E
h_pre     = min(h_shrunk, h_cap_ex, h_cap_agg)
q         = floor_to_step(h_pre · E / P)
```

**聚合约束**（新增）：同一时刻多个信号时 `Σ h_i ≤ account_cap`，
默认按 `pro_rata` 等比缩减，`priority` 为先到先得。`gate_reason` 记录
`aggregate_cap`，约束命中保留在逐笔记录。

## 成本口径

- 双边手续费按所选收取口径分别算，再除以入场名义额得到训练单位成本。
- 成本已进 `x`，门控与回放**不得**再扣一次。

## 破产上限

```
h_ruin = κ / |x_stress| ;  h_model_cap = min(L_max, h_ruin)
```
当前 κ={cfg['model_params']['ruin_cap']['kappa']}，
x_stress={cfg['model_params']['ruin_cap']['x_stress']} ⇒ h_ruin={ruin_h}。
该上限与经验支撑无关；KL 球**不能**替代它。

## 强平（本次运行口径：`{cfg['account']['margin_mode']}`）

{mode_text}
""", encoding="utf-8")

    # ---------------------------------------------------------------- 稳健性
    cs = robust.get("cost_stress") or []
    pe = robust.get("parameter_error") or {}
    lines = []
    if cs:
        lines.append("## 1. 成本估计误差\n")
        lines.append("执行成本场景固定仓位政策并提高滑点。估计误差场景仅扰动训练收益。下表为执行成本场景。\n")
        lines.append("| 模型 | 0bp 增长 | 3bp | 10bp | 0→10bp 衰减 |")
        lines.append("|---|---|---|---|---|")
        for m in MODELS:
            v = {r["bps"]: r for r in cs if r["model"] == m and r["basis"] == "execution"}
            g0 = v.get(0.0, {}).get("growth", np.nan)
            g3 = v.get(3.0, {}).get("growth", np.nan)
            g10 = v.get(10.0, {}).get("growth", np.nan)
            lines.append(f"| {SHORT[m]} | {_f(g0)} | {_f(g3)} | {_f(g10)} | "
                         f"{_pct((g0-g10)/abs(g0)) if g0 and np.isfinite(g0) and g0!=0 else '—'} |")
        lines.append("")
    if pe:
        lines.append("## 2. 参数估计误差（训练快照区块 bootstrap）\n")
        lines.append("对最终训练样本重抽样 -> 重估 h -> 把该**常数仓位**应用到测试段。\n")
        lines.append("| 模型 | h 均值 | h 标准差 | h P5–P95 | 增长均值 | 增长 P5–P95 | 增长标准差 | h=0 比例 |")
        lines.append("|---|---|---|---|---|---|---|---|")
        for m in ("kelly", "fractional_kelly", "kl_robust_kelly"):
            if m in pe:
                d = pe[m]
                lines.append(f"| {SHORT[m]} | {_f(d['h_mean'],3)} | {_f(d['h_std'],3)} | "
                             f"{_f(d['h_p05'],3)}–{_f(d['h_p95'],3)} | {_f(d['growth_mean'])} | "
                             f"{_f(d['growth_p05'])}–{_f(d['growth_p95'])} | {_f(d['growth_std'])} | "
                             f"{_pct(d['zero_frac'],1)} |")
        for m, data in pe.items():
            lines.append(f"- {SHORT[m]}：破产比例 {_pct(data['bankruptcy_rate'])}，风险匹配比例 {_pct(data['match_rate'])}")
        lines.append("")
    lines.append("## 3. delta 标定敏感性\n")
    lines.append(f"- `delta_crit` = **{_f(curve.delta_crit,6)}**（h_DRK 由正转零处）")
    lines.append(f"- 内部解区间宽度 = {_f(curve.inner_width,6)}")
    lines.append(f"- 量级参考 (k−1)/(2n) = {_f(curve.calibration_ref,6)}")
    lines.append(f"- 按文档自定判据（宽度 ≥ 2×参考）→ **{'稳健' if curve.robust else '不稳健'}**")
    lines.append("")
    if not curve.robust:
        lines.append("> 判据未通过：结论对 `δ` 标定不稳健，不得只报单一 `δ` 下的结果。"
                     "必须同时给出 `h_DRK(δ)` 全曲线（见 `delta_curve.csv`）。")
    lines.append("")
    lines.append("## 4. 尾部与破产上限\n")
    lines.append(f"- κ={cfg['model_params']['ruin_cap']['kappa']}, "
                 f"x_stress={cfg['model_params']['ruin_cap']['x_stress']} "
                 f"⇒ h_ruin={ruin_h}")
    lines.append(f"- 模型上限 h_cap = {_f(ctx['sizer'].cap,2)}")
    lines.append(f"- 平均 h_K = {_f(hk_mean,3)}；若 h_K > h_ruin，说明经验 Kelly 已越界，"
                 f"必须由破产上限截断而非由 KL 球兜底。")
    lines.append("")
    (outdir / "robustness_report.md").write_text("# 稳健性报告\n\n" + "\n".join(lines), encoding="utf-8")

    # ---------------------------------------------------------------- 结论
    table = ["| 模型 | 变体 | 年化对数增长 | MDD | 平均 h | 执行率 | 门控触顶率 | 风险匹配误差 |",
             "|---|---|---|---|---|---|---|---|"]
    for m in MODELS:
        for var in ("raw", "matched"):
            r = _row(rows, f"{m}@{var}", "test")
            mt = "—" if var == "raw" else (
                f"{_pct((match.get(m) or {}).get('err_test'), 1)}/"
                f"{(match.get(m) or {}).get('status', '—')}")
            table.append(f"| {SHORT[m]} | {var} | {_f(r.get('annual_log_growth'))} | "
                         f"{_pct(r.get('mdd'),2)} | {_f(r.get('mean_h'),3)} | "
                         f"{_pct(r.get('trade_execution_rate'),1)} | "
                         f"{_pct(r.get('gate_binding_rate'),1)} | {mt} |")

    ci_lines = []
    for m, d in bs.items():
        match_status = (match.get(m) or {}).get("status", "未核验")
        ci_lines.append(f"- DRK − {SHORT[m]}（风险匹配状态 `{match_status}`）：{d['diff']:+.4f}，"
                        f"{confidence:.0%} CI [{d['lo']:+.4f}, {d['hi']:+.4f}]，"
                        f"n_days={d['n_days']}，block={d['block']}，reps={d['reps']}")

    h3_same = _h3(ctx, rows)
    if not confirm:
        h3_same["verdict"] = "仅诊断"
    v2, r2 = _h2(robust, min(pair_sample("kelly"), pair_sample("fractional_kelly"))) if confirm else ("仅诊断", reason)

    limit1 = ("**本运行的数据是人为合成的**，上述所有数值只证明管线可执行，"
              "不构成任何市场结论。结论仅适用于给定合约、费率与保证金规则。"
              if is_test else
              "本运行使用用户提供的真实数据；数据来源真实性与完整性由用户负责，"
              "结论仅适用于给定合约、费率与保证金规则。")
    limit2 = (f"DRK 参考组样本量：测试段 {n_test} 笔，低于 30 笔最低判别门槛。"
              if n_test < 30 else
              f"DRK 参考组样本量：测试段 {n_test} 笔；仍受窗口长度与市场状态限制。")
    limit4 = ("强平按**账户级**（全仓）判定；cross 模式只有 bar 收盘 mark，"
              "bar 内强平路径不可复原（`liquidation_unverified`），"
              "穿仓缺口记录在 `liquidation_shortfall`，交易所社会化/保险基金未建模。"
              if mode == "cross" else
              "逐仓强平按成交价高低点代理，盘中标记价路径未核验。退出损失按逐仓保证金近似封顶。")

    banner = ""

    (outdir / "conclusion.md").write_text(banner + f"""# 结论

数据标签：**{label}**　Data Gate：**{ctx['gate_status']}**
DRK 匹配参考组的测试段成交笔数：**{n_test}**

## 测试段原始结果与匹配核验

{chr(10).join(table)}

## 配对差异（区块 bootstrap）

只有测试段风险匹配状态为 `matched` 时，才可把对应差值解读为等风险比较。

{chr(10).join(ci_lines) if ci_lines else "（无有效区间）"}

## 四项假设

| 假设 | 判定 | 依据 |
|---|---|---|
| H1 DRK 增长 > FR/VOL | **{v1}** | {r1} |
| H2 DRK 在估计误差下更稳 | **{v2}** | {r2} |
| H3 理论仓位差异传导到实际订单 | **{h3_same['verdict']}** | {h3_same['note']} |
| H4 敞口匹配后仍成立 | **{v4}** | {r4} |

## 边际存在性

- 训练期 `mean(x)` = {_f(edge.get('mean'),5)}，t = {_f(edge.get('t_stat'),2)}，
  bootstrap 单边 p = {_f(edge.get('p_value'),4)} → **{edge.get('verdict')}**

> 若该检验未通过，任何正仓位都是在给噪声加杠杆；DRK 只是把错误的赌注下小一点。

{_degeneracy_note(rows)}

## 冻结基线

{_baseline_text(ctx.get('baseline', {}))}

## 适用范围与限制

1. {limit1}
2. {limit2}
3. `h_K` 与 `h_DRK` 的差异主要来自缩仓，若 H4 未通过，则该差异**不能**归因于分布鲁棒机制。
4. {limit4}
""", encoding="utf-8")
    # 清理模板里残留的双花括号
    for fn in ["model_spec.md", "robustness_report.md"]:
        p = outdir / fn
        p.write_text(p.read_text(encoding="utf-8").replace("{{", "{").replace("}}", "}"), encoding="utf-8")


def _degeneracy_note(rows) -> str:
    k = next((r for r in rows if r["model"] == "kelly@matched" and r["split"] == "test"), None)
    fk = next((r for r in rows if r["model"] == "fractional_kelly@matched" and r["split"] == "test"), None)
    if not k or not fk:
        return ""
    if abs(k.get("mean_h", 0) - fk.get("mean_h", 0)) < 1e-6:
        return ("## 匹配后退化提示\n\n"
                "`FK@matched` 与 `K@matched` 的平均仓位完全相同：把两者都缩放到 DRK 的\n"
                "平均风险后，FK 与 K 只差一个常数倍，已被匹配吸收。因此 H4 的对照实际\n"
                "检验的是**仓位形状**而非杠杆水平——若两者仍无差异，说明 DRK 的增量\n"
                "仅来自整体缩仓，与分布鲁棒机制无关。这是负结果，不得改写成优势。\n")
    return ""


def _baseline_text(b: dict) -> str:
    if b.get("status") in {"frozen", "compared"}:
        return ("FR/VOL 原始基线及输入版本已锁定。匹配比例由验证段校准，"
                "参见 `baseline_lock.json` 与 `comparison_lock.json`。")
    return "FR/VOL 原始基线尚未锁定。可在新研究输出目录使用 `--freeze-baseline`。"


def _h2(robust: dict, n_test: int) -> tuple[str, str]:
    cs = robust.get("cost_stress") or []
    pe = robust.get("parameter_error") or {}
    if n_test < 30 or not cs or not pe:
        return "数据不足", "成交样本不足或未完成压力与参数误差回放。"
    peers = ("kelly", "fractional_kelly", "kl_robust_kelly")
    needed = [r for r in cs if r["model"] in peers]
    if (not robust["comparison_ok"] or any(r["match_status"] != "ok" for r in needed)
            or any(pe[m]["match_rate"] < 1 for m in peers)):
        return "不可比", "至少一个压力场景或训练重抽样的执行风险未匹配。"

    checks = []
    for basis in ("execution", "estimate"):
        by_model = {m: {r["bps"]: r["growth"] for r in needed
                       if r["basis"] == basis and r["model"] == m} for m in peers}
        decay = {m: values[0.] - values[10.] for m, values in by_model.items()}
        checks.extend(decay["kl_robust_kelly"] < decay[m] for m in peers[:2])
    std = {m: pe[m]["growth_std"] for m in peers}
    if any(v is None or not np.isfinite(v) for v in std.values()):
        return "数据不足", "至少一组增长标准差不可估。"
    checks.extend(std["kl_robust_kelly"] < std[m] for m in peers[:2])
    return ("描述性改善" if all(checks) else "未证实",
            "按冻结的匹配系数比较成本敏感性及训练重抽样增长波动，详见稳健性报告。")


def _h3(ctx, rows) -> dict:
    """理论仓位变了，实际成交仓位是否也变？用 raw（未匹配）的 h_executed/qty 判定。

    等风险匹配会刻意把不同模型拉到同一敞口，用 matched 行会掩盖理论差异。
    """
    res = ctx.get("res_raw") or {}
    sw = ctx.get("sw")
    if "kl_robust_kelly" not in res or "kelly" not in res or sw is None:
        return {"verdict": "数据不足", "note": "缺少 raw 回放结果"}
    tr = pd.DataFrame(res["kl_robust_kelly"].trades)
    tk = pd.DataFrame(res["kelly"].trades)
    if tr.empty or tk.empty:
        return {"verdict": "数据不足", "note": "无测试段成交"}
    tr = tr[pd.to_datetime(tr["signal_time"], utc=True) >= sw[0]]
    tk = tk[pd.to_datetime(tk["signal_time"], utc=True) >= sw[0]]
    cols = ["signal_id", "h_theoretical", "h_executed", "qty_filled", "gate_reason"]
    j = tr[cols].merge(tk[cols], on="signal_id", suffixes=("_drk", "_k"))
    if j.empty:
        return {"verdict": "数据不足", "note": "测试段无配对成交"}
    n = len(j)
    theo = float((abs(j["h_theoretical_drk"] - j["h_theoretical_k"]) > 1e-9).mean())
    ex = float((abs(j["h_executed_drk"] - j["h_executed_k"]) > 1e-12).mean())
    qty = float((abs(j["qty_filled_drk"] - j["qty_filled_k"]) > 1e-12).mean())
    note = (f"raw 测试段 {n} 笔配对；h_theoretical 不同占 {theo:.1%}，"
            f"h_executed 不同占 {ex:.1%}，qty_filled 不同占 {qty:.1%}。")
    if ex == 0:
        return {"verdict": "不支持",
                "note": note + "统一门控/聚合后实际仓位完全相同，理论差异未传导到订单。"}
    if qty == 0:
        return {"verdict": "部分支持", "note": note + "执行 h 不同但取整后数量相同。"}
    return {"verdict": "支持", "note": note + "实际订单数量不同。"}
