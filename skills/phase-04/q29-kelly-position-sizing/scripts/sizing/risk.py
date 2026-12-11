"""
sizing.risk —— 统一风险门控（三层：缩仓 gamma -> 交易所/账户硬约束 -> 聚合约束）

铁律（对应 math-model.md §D）：
  * 门控**只**含交易所/账户硬约束。``r/(d+c)`` 这类单笔风险预算不是通用上限，
    启用时必须显式声明为外部约束，否则五法会被截成 FR 的常数倍。
  * 缩仓系数 ``gamma_model`` 只允许生效**一次**。
  * 聚合约束 ``sum_i h_i <= h_account_cap`` 是独立一层，防止并发信号把账户名义
    杠杆叠加到目标之外（这是"单策略不代表不重叠"的落地实现）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass
class Contract:
    symbol: str
    multiplier: float = 1.0        # 名义 = qty * price * multiplier
    qty_step: float = 0.001
    min_qty: float = 0.001
    min_notional: float = 5.0
    leverage_cap: float = 10.0     # 账户级名义杠杆上限
    im_rate: float = 0.10          # 初始保证金率（该档）
    mmr: float = 0.005             # 维持保证金率（该档）
    fee_per_leg: float = 0.0004
    fee_per_contract: float = 0.0   # account currency per lot and per leg

    def notional(self, qty: float, price: float) -> float:
        return abs(qty) * price * self.multiplier

    def commission(self, qty: float, price: float) -> float:
        return self.fee_per_leg * self.notional(qty, price) + self.fee_per_contract * abs(qty)


@dataclass
class GateConfig:
    use_leverage_cap: bool = True
    use_initial_margin_cap: bool = True
    use_mark_price_stress: bool = True
    use_min_notional: bool = True
    margin_buffer: float = 0.30          # 初始保证金最多占用权益的比例
    mark_stress_pct: float = 0.15        # 标记价压力幅度
    account_cap: float = 2.0             # 聚合名义杠杆上限
    allocation: str = "pro_rata"         # pro_rata | priority
    # 外部风险预算：默认关闭；启用即声明为外部约束
    external_risk_budget_enabled: bool = False
    external_r: float = 0.01
    external_d: float = 0.02
    external_c: float = 0.001
    external_g: float = 0.0


@dataclass
class GateResult:
    h_theoretical: float
    h_after_shrink: float
    h_after_gate: float
    h_executed: float
    qty_raw: float
    qty: float
    reason: str = "ok"            # ok | leverage_cap | initial_margin | mark_stress |
                                  # aggregate_cap | min_notional | min_qty | no_cash
    binding: str = ""             # 哪一层把 h 截断（用于 gate_binding_rate）
    margin: float = 0.0


def h_cap_exchange(contract: Contract, cfg: GateConfig) -> tuple[float, str]:
    """交易所/账户硬约束允许的最大名义仓位比例。"""
    caps: list[tuple[float, str]] = []
    if cfg.use_leverage_cap:
        caps.append((contract.leverage_cap, "leverage_cap"))
    if cfg.use_initial_margin_cap and contract.im_rate > 0:
        caps.append((cfg.margin_buffer / contract.im_rate, "initial_margin"))
    if cfg.use_mark_price_stress:
        caps.append((1.0 / (cfg.mark_stress_pct + contract.mmr), "mark_stress"))
    if not caps:
        return float("inf"), ""
    h, why = min(caps, key=lambda kv: kv[0])
    return h, why


def floor_to_step(qty: float, step: float) -> float:
    if step <= 0:
        return qty
    return float(int(qty / step) * step)


def size_order(h_theoretical: float, gamma: float, equity: float, price: float,
               contract: Contract, cfg: GateConfig,
               existing_notional: float = 0.0, *, reserved_margin: float = 0.0,
               free_cash: float | None = None) -> GateResult:
    """理论仓位 -> 门控 -> 取整 -> 复核。返回全部中间量，便于审计。"""
    if h_theoretical <= 0 or equity <= 0 or price <= 0:
        return GateResult(h_theoretical, 0.0, 0.0, 0.0, 0.0, 0.0, "zero", "zero")

    # 1) 缩仓（只此一次）
    h_shrunk = gamma * h_theoretical

    # 2) 硬约束
    h_cap, why = h_cap_exchange(contract, cfg)

    if cfg.use_leverage_cap:
        cap = max(contract.leverage_cap - existing_notional / equity, 0.0)
        if cap < h_cap:
            h_cap, why = cap, "leverage_cap"
    if cfg.use_initial_margin_cap and contract.im_rate > 0:
        remaining = max(cfg.margin_buffer * equity - reserved_margin, 0.0)
        cap = remaining / (contract.im_rate * equity)
        if cap < h_cap:
            h_cap, why = cap, "initial_margin"
    charge = contract.im_rate + contract.commission(1.0, price) / contract.notional(1.0, price)
    if free_cash is not None and charge > 0:
        cap = max(free_cash, 0.0) / (charge * equity)
        if cap < h_cap:
            h_cap, why = cap, "no_cash"

    # 外部风险预算（若启用，声明为外部约束）
    if cfg.external_risk_budget_enabled:
        denom = cfg.external_d + cfg.external_c + cfg.external_g
        if denom > 0:
            ext = cfg.external_r / denom
            if ext < h_cap:
                h_cap, why = ext, "external_risk_budget"

    # 3) 聚合约束：已有名义 + 本笔 <= account_cap * equity
    if cfg.account_cap is not None and cfg.account_cap > 0:
        h_agg = (cfg.account_cap * equity - existing_notional) / equity
        if h_agg < h_cap:
            h_cap, why = max(h_agg, 0.0), "aggregate_cap"

    h_pre = min(h_shrunk, h_cap)
    binding = why if h_pre < h_shrunk - 1e-12 else ""

    # 4) 取整与复核
    qty_raw = h_pre * equity / price / contract.multiplier
    qty = floor_to_step(qty_raw, contract.qty_step)
    reason = "ok"
    if qty < contract.min_qty:
        qty = 0.0
        reason = "min_qty"
    elif cfg.use_min_notional and contract.notional(qty, price) < contract.min_notional:
        qty = 0.0
        reason = "min_notional"
    if qty <= 0:
        return GateResult(h_theoretical, h_shrunk, h_pre, 0.0, qty_raw, 0.0,
                          reason, "min_qty" if reason == "min_qty" else binding)

    margin = contract.notional(qty, price) * contract.im_rate
    if margin > equity:
        return GateResult(h_theoretical, h_shrunk, h_pre, 0.0, qty_raw, 0.0,
                          "no_cash", binding)
    h_exec = contract.notional(qty, price) / equity
    return GateResult(h_theoretical, h_shrunk, h_pre, h_exec, qty_raw, qty,
                      "ok", binding, margin)


def allocate_concurrent(h_list: list[float], equity: float, prices: list[float],
                        contracts_mul: list[float], existing_notional: float,
                        cfg: GateConfig) -> list[float]:
    """同一时刻多个信号时的聚合分配。

    pro_rata：按比例缩到总和不超过 (account_cap*equity - existing)；
    priority：先到先得，后面的被拒。
    """
    if not h_list or equity <= 0:
        return [0.0] * len(h_list)
    budget = max(cfg.account_cap * equity - existing_notional, 0.0)
    want = [h * equity for h in h_list]
    total = sum(want)
    if total <= budget or total <= 0:
        return list(h_list)
    if cfg.allocation == "priority":
        out, used = [], 0.0
        for w in want:
            if used + w <= budget:
                out.append(w / equity)
                used += w
            else:
                out.append(0.0)
        return out
    scale = budget / total
    return [h * scale for h in h_list]
