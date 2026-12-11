# -*- coding: utf-8 -*-
"""
skill-failure-memory 核心引擎
====================================================================
研究问题：失败研究记忆能否减少重复试错？

把「量化研究搜索」抽象为一个可复现的对照实验：

  假设空间  HypothesisSpace  —— 一批候选策略/因子假设（每个有真实结果）
  研究员    Researcher        —— 在固定预算下逐个尝试假设，找有效假设
  失败记忆  FailureMemory     —— 记录「失败假设 + 失败条件 + 证据」，可检索

对照组：
  no_memory    —— 无记忆研究员：想到啥试啥，失败不记录，反复踩同一坑
  with_memory  —— 有记忆研究员：先查记忆库，跳过已知失败（同条件下）

三个核心指标（固定任务/预算下对比）：
  重复率      duplicate_rate  —— 重复尝试已失败假设的次数 / 总尝试次数
  耗费        cost            —— 总尝试次数（重复尝试 = 浪费预算）
  新有效发现  discoveries     —— 找到的有效假设数量

v2 追加：误拒有价值变体测试（条件性失败，避免局部失败永久泛化）。

本引擎零外部数据依赖、固定随机种子，100% 可复现。
"""
from __future__ import annotations

import json
import random
from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional, Tuple


# ----------------------------------------------------------------------
# 假设空间（合成但可复现的"研究搜索空间"）
# ----------------------------------------------------------------------

@dataclass
class Hypothesis:
    """一条策略/因子假设。true_result 是上帝视角的真相，研究员试了才知道。"""
    id: str
    name: str
    regime: str          # 适用市场条件：趋势市 / 震荡市 / 熊市 / 全市场
    true_result: str     # "valid"（有效） 或 "invalid"（无效）
    # 条件性失败：该假设在哪些条件下会失败（用于 v2 误拒测试）
    fail_regimes: List[str] = field(default_factory=list)


def build_hypothesis_space(seed: int = 42, n: int = 100) -> List[Hypothesis]:
    """
    构造冻结的假设空间（固定 seed，结果 100% 可复现）。
    结构设计（贴合真实研究搜索）：
      - 约 20% 假设「有效」，80%「无效」
      - 部分假设是「条件性」：只在特定 regime 有效，其他 regime 失败
        （例如 momentum 在趋势市有效、震荡市失败）
    """
    rng = random.Random(seed)
    regimes = ["趋势市", "震荡市", "熊市", "全市场"]
    spaces = []
    for i in range(1, n + 1):
        r = rng.random()
        regime = regimes[i % len(regimes)]
        if r < 0.20:
            # 有效假设（其中一部分是条件性有效）
            true_result = "valid"
        else:
            true_result = "invalid"
        h = Hypothesis(
            id=f"H{i:03d}",
            name=f"策略假设 #{i:03d}",
            regime=regime,
            true_result=true_result,
            fail_regimes=[],
        )
        # 条件性失败：约 30% 的「有效」假设，在非本命 regime 下会失败
        # 这用来测试「记忆会不会把局部失败错误地泛化成永久失败」
        if true_result == "valid" and rng.random() < 0.30:
            others = [x for x in regimes if x != regime]
            h.fail_regimes = rng.sample(others, rng.randint(1, 2))
        spaces.append(h)
    return spaces


# ----------------------------------------------------------------------
# 失败记忆库
# ----------------------------------------------------------------------

@dataclass
class FailureRecord:
    """一条失败证据：谁、在什么条件下、怎么失败的、证据是什么。"""
    hypothesis_id: str
    condition: str       # 失败时所处的市场条件（关键：保留失败适用条件）
    evidence: str        # 失败证据（如"回测年化 -2.3%，t=0.8 不显著"）
    trial: int           # 第几次尝试时发现失败的


class FailureMemory:
    """
    可检索失败记忆库。
    支持两种检索语义（v2 对照用）：
      conditional —— 条件感知：仅在「相同条件」下失败过才算已知失败。
                     避免把局部失败永久泛化（momentum 在震荡市失败 ≠ 趋势市也失败）。
      global      —— 全局拉黑：任何条件失败过就永久排除。
                     会把「跨条件有价值变体」误拒（这是被测试的反面教材）。
    """

    def __init__(self, scope: str = "conditional") -> None:
        assert scope in ("conditional", "global"), scope
        self.scope = scope
        self.records: Dict[str, List[FailureRecord]] = {}
        self._trial = 0

    def record(self, hyp_id: str, condition: str, evidence: str) -> None:
        rec = FailureRecord(
            hypothesis_id=hyp_id,
            condition=condition,
            evidence=evidence,
            trial=self._trial,
        )
        self.records.setdefault(hyp_id, []).append(rec)

    def is_known_failure(self, hyp_id: str, condition: str) -> bool:
        """在给定条件下，这条假设是否已知失败过。"""
        for rec in self.records.get(hyp_id, []):
            if self.scope == "global":
                return True
            if rec.condition == condition:
                return True
        return False

    def size(self) -> int:
        return sum(len(v) for v in self.records.values())


# ----------------------------------------------------------------------
# 研究员（对照组）
# ----------------------------------------------------------------------

@dataclass
class RunResult:
    """一次完整搜索运行的统计结果。"""
    trials: int = 0                  # 总尝试次数（耗费代理）
    duplicates: int = 0              # 重复尝试已失败假设的次数
    discoveries: List[str] = field(default_factory=list)  # 找到的有效假设 id
    rejected_valid_variants: int = 0  # 误拒的有价值变体数（v2 用）
    duplicate_rate: float = 0.0      # 重复率 = duplicates / trials
    detail: List[Dict] = field(default_factory=list)  # 每次尝试的明细


def _effective_result(h: Hypothesis, condition: str) -> str:
    """在当前条件下，这条假设的真实结果（考虑条件性失败）。"""
    if condition in h.fail_regimes:
        return "invalid"
    return h.true_result


def _stable_seed(hyp_id: str, trial: int) -> int:
    """确定性种子（跨进程一致）：用 crc32 而非内置 hash()。

    Python 内置 hash(str) 每次进程启动都会随机化（PYTHONHASHSEED），
    用其做随机种子会破坏跨进程可复现性。crc32 对同一字符串是稳定的。
    """
    import zlib
    return zlib.crc32(hyp_id.encode("utf-8")) + trial


def _evidence(h: Hypothesis, condition: str, trial: int) -> str:
    """生成失败证据（确定性，跨进程可复现）。"""
    return (
        f"回测{trial:03d}期 年化 {random.Random(_stable_seed(h.id, trial)).uniform(-5.0, -0.5):+.2f}%"
        f" | t=0.7 不显著 | 条件={condition}"
    )


def run_search(
    space: List[Hypothesis],
    condition: str,
    budget: int,
    use_memory: bool,
    seed: int = 7,
    memory_scope: str = "conditional",
) -> RunResult:
    """
    在固定任务（给定 regime）+ 固定预算（budget 次尝试）下跑一次搜索。

    无记忆研究员：每轮从「尚未在本次运行中找到的」候选里随机挑一个，
                  失败也不记，因此可能重复尝试同一批失败假设。
    有记忆研究员：同样随机挑，但先查记忆库，跳过「已知失败」的，
                  把省下的预算投向新假设。
    memory_scope：记忆检索语义，"conditional"（条件感知，默认）或 "global"（全局拉黑）。
    """
    rng = random.Random(seed)
    mem = FailureMemory(scope=memory_scope)
    res = RunResult()
    found_ids = set()          # 本次已确认有效的
    attempted = set()          # 本次已尝试过的（用于统计重复）

    # 候选池：本次任务可见的所有假设
    candidates = list(space)

    while res.trials < budget:
        if use_memory:
            # 有记忆：过滤掉「当前条件下已知失败」的
            pool = [
                h for h in candidates
                if not mem.is_known_failure(h.id, condition)
                and h.id not in found_ids
            ]
        else:
            pool = [h for h in candidates if h.id not in found_ids]

        if not pool:
            break

        h = rng.choice(pool)
        res.trials += 1
        mem._trial = res.trials

        # 是否重复尝试了「本次运行中已失败过」的假设
        if h.id in attempted and _effective_result(h, condition) == "invalid":
            res.duplicates += 1

        attempted.add(h.id)

        result = _effective_result(h, condition)
        detail = {
            "trial": res.trials,
            "hypothesis": h.id,
            "name": h.name,
            "condition": condition,
            "result": result,
            "duplicate": (h.id in attempted) and result == "invalid",
        }

        if result == "valid":
            found_ids.add(h.id)
            res.discoveries.append(h.id)
            detail["evidence"] = "有效：样本内/外均显著，纳入候选"
        else:
            evidence = _evidence(h, condition, res.trials)
            detail["evidence"] = evidence
            if use_memory:
                mem.record(h.id, condition, evidence)
            # 无记忆：不记录 —— 这是它与有记忆组的唯一差别

        res.detail.append(detail)

    # 统计误拒：有记忆时，被「已知失败」过滤掉的假设里，
    # 有多少其实在当前条件下是有效的（= 有价值变体被误杀）。
    if use_memory:
        for h in candidates:
            if h.id in found_ids:
                continue
            if mem.is_known_failure(h.id, condition) and _effective_result(h, condition) == "valid":
                res.rejected_valid_variants += 1

    res.duplicate_rate = round(res.duplicates / res.trials, 4) if res.trials else 0.0
    return res


# ----------------------------------------------------------------------
# v2：误拒有价值变体测试（条件感知 vs 全局拉黑）
# ----------------------------------------------------------------------

def build_variant_rejection_case() -> Tuple[List[Hypothesis], str, str]:
    """
    构造一个冻结的「误拒」场景：
      - H001 在震荡市失败、在趋势市有效（= 跨条件有价值变体）
      - H002 在震荡市失败、在趋势市也失败（= 真失败）
    用于对比两种记忆语义是否误杀 H001。
    """
    space = [
        Hypothesis(
            id="H001", name="动量策略(条件性有效)", regime="趋势市",
            true_result="valid", fail_regimes=["震荡市"],
        ),
        Hypothesis(
            id="H002", name="均值回归(真失败)", regime="全市场",
            true_result="invalid", fail_regimes=[],
        ),
    ]
    return space, "震荡市", "趋势市"


def test_variant_rejection() -> Dict:
    """
    验证「条件感知记忆不误拒、全局拉黑会误拒」。
    流程：
      1) 在震荡市先跑一次有记忆搜索，让 H001 的「震荡市失败」进记忆库
      2) 切到趋势市再跑，检查 H001 是否被正确找回
    """
    space, fail_regime, good_regime = build_variant_rejection_case()

    def simulate(scope: str) -> Dict:
        mem = FailureMemory(scope=scope)
        # 阶段1：震荡市失败记录
        for h in space:
            if _effective_result(h, fail_regime) == "invalid":
                mem.record(h.id, fail_regime, f"条件={fail_regime} 回测为负")
        # 阶段2：趋势市，检查 H001（当前有效）是否被误拒
        rejected = [h.id for h in space
                    if mem.is_known_failure(h.id, good_regime)
                    and _effective_result(h, good_regime) == "valid"]
        return {
            "scope": scope,
            "H001_rejected_in_good_regime": "H001" in rejected,
            "rejected_valid_variants": rejected,
        }

    cond = simulate("conditional")
    glob = simulate("global")
    return {
        "case": "H001 在震荡市失败、趋势市有效",
        "conditional_memory": cond,
        "global_memory": glob,
        "conclusion": (
            "条件感知记忆正确保留 H001；全局拉黑误拒 H001 —— 证明记录失败条件"
            "（而非一刀切拉黑）是避免误杀有价值变体的关键"
            if (not cond["H001_rejected_in_good_regime"]) and glob["H001_rejected_in_good_regime"]
            else "误拒测试结果不符合预期，需排查"
        ),
    }


# ----------------------------------------------------------------------
# 对照实验（冻结基线）
# ----------------------------------------------------------------------

def run_experiment(
    space: List[Hypothesis],
    condition: str,
    budget: int,
    rounds: int = 50,
    seed: int = 7,
) -> Dict:
    """
    冻结基线对照：同一假设空间、同一任务、同一预算下，
    分别跑「无记忆」和「有记忆」各 rounds 轮，取平均。
    输出：重复率 / 平均耗费 / 平均新发现 的三方对比。
    """
    def avg_metrics(use_memory: bool) -> Dict:
        dup_rate, cost, disc = 0.0, 0, 0
        for r in range(rounds):
            rr = run_search(space, condition, budget, use_memory, seed=seed + r)
            dup_rate += rr.duplicate_rate
            cost += rr.trials
            disc += len(rr.discoveries)
        return {
            "duplicate_rate": round(dup_rate / rounds, 4),
            "avg_trials": round(cost / rounds, 2),
            "avg_discoveries": round(disc / rounds, 2),
        }

    return {
        "condition": condition,
        "budget": budget,
        "rounds": rounds,
        "space_size": len(space),
        "no_memory": avg_metrics(False),
        "with_memory": avg_metrics(True),
    }


def summarize(exp: Dict) -> Dict:
    """生成「相对基线改变了什么」的价值结论。"""
    nm, wm = exp["no_memory"], exp["with_memory"]
    dup_saving = nm["duplicate_rate"] - wm["duplicate_rate"]
    disc_gain = wm["avg_discoveries"] - nm["avg_discoveries"]
    return {
        "duplicate_rate_saved": round(dup_saving, 4),
        "duplicate_rate_reduction_pct": round(
            dup_saving / nm["duplicate_rate"] * 100, 1
        ) if nm["duplicate_rate"] else 0.0,
        "discoveries_gain": round(disc_gain, 2),
        "verdict": (
            "有记忆显著减少重复试错、同等预算下发现更多有效假设"
            if dup_saving > 0 and disc_gain >= 0
            else "记忆无收益或负收益（可靠负结果，同样有价值）"
        ),
    }


if __name__ == "__main__":
    space = build_hypothesis_space(seed=42)
    exp = run_experiment(space, condition="趋势市", budget=40, rounds=50)
    print("=== 对照实验 ===")
    print(json.dumps(exp, ensure_ascii=False, indent=2))
    print(json.dumps(summarize(exp), ensure_ascii=False, indent=2))
    print()
    print("=== 误拒有价值变体测试 ===")
    print(json.dumps(test_variant_rejection(), ensure_ascii=False, indent=2))
