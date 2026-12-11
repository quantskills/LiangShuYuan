"""同池选择器：随机中性安慰剂、等权多头和单边动量。

仅返回候选品种，不构成已撮合头寸或绩效；三个分支必须后接同一
经认证的合约/保证金/费用/滑点/整手引擎。请勿将多头基准称为中性 alpha。
"""
from __future__ import annotations

from math import isfinite
from random import Random
from typing import Mapping, Sequence

Key = tuple[str, str]


def _pool(members: Mapping[Key, str], scores: Mapping[Key, float | None],
          sectors: Sequence[str], min_qualified: int) -> dict[str, list[Key]]:
    if not sectors or len(set(sectors)) != len(sectors) or min_qualified < 3:
        raise ValueError("板块须固定非空且唯一，每板块至少三个合格品种")
    result: dict[str, list[Key]] = {}
    for board in sectors:
        valid = []
        for key, group in members.items():
            if group != board or key not in scores or scores[key] is None:
                continue
            if not isfinite(scores[key]):
                raise ValueError("分数非有限数")
            valid.append(key)
        result[board] = sorted(valid) if len(valid) >= min_qualified else []
    return result


def equal_weight_candidates(members: Mapping[Key, str],
                            scores: Mapping[Key, float | None],
                            sectors: Sequence[str], *, min_qualified: int = 3) -> dict[str, tuple[Key, ...]]:
    """板块固定预算内全部合格品种做多；现金板块不得给别的板块加预算。"""
    return {board: tuple(keys) for board, keys in _pool(members, scores, sectors, min_qualified).items()}


def directional_momentum_candidates(members: Mapping[Key, str],
                                    scores: Mapping[Key, float | None],
                                    sectors: Sequence[str], *, min_qualified: int = 3) -> dict[str, Key | None]:
    """每板块最大正动量分数的品种做多，否则现金；天然有方向暴露。"""
    pools = _pool(members, scores, sectors, min_qualified)
    return {board: (sorted(keys, key=lambda key: (-scores[key], key))[0]
                    if keys and max(scores[key] for key in keys) > 0 else None)
            for board, keys in pools.items()}


def placebo_pairs(members: Mapping[Key, str],
                   scores: Mapping[Key, float | None], sectors: Sequence[str],
                   *, replications: int = 1000, seed: int = 20261027,
                   min_qualified: int = 3) -> list[dict[str, tuple[Key, Key] | None]]:
    """固定随机流、固定预算板块与候选池；仅洗牌两个不同合格品种。"""
    if not isinstance(replications, int) or not 1 <= replications <= 10000:
        raise ValueError("重复次数非法")
    if not isinstance(seed, int):
        raise ValueError("随机种子必须为整数")
    pools = _pool(members, scores, sectors, min_qualified)
    rng = Random(seed)
    samples = []
    for _ in range(replications):
        pairs = {}
        for board in sectors:  # 板块顺序是已冻结的研究配置，不能据 OOS 改写
            keys = pools[board]
            pairs[board] = tuple(rng.sample(keys, 2)) if keys else None
        samples.append(pairs)
    return samples
