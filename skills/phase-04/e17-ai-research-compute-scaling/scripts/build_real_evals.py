#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从真实行情快照重建三个评价集（真实数据 + 真实可复算答案）。

T1 因子有效性判断：用真实日线算多个因子的时序IC，答案由真实IC/t值按冻结规则判定。
T2 行情论断判断：用真实沪深300与个股走势构造可核查的论断（含true/false反例）。
T3 行情指标抽取：从真实日线抽取真实指标，答案由真实数据计算。

所有题目标注 source=真实数据，答案 = 由 data/real_snapshot.json 计算得出，可复算。

v1.1 修订（均在拿到EVO真实结果前完成，非结果调参）：
- P0-2 T2 加入 false 反例（原4题全true，蒙也满分，无判别力）。
- P1-4 扩样本：T1 5→9因子，T2 4→6题，T3 5→10只，总量26题。
- P1-3 dev/holdout：按seed确定性分层划分；答案计算不读split标签，避免泄漏。
"""
import json
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from common import load_json

SNAP = json.loads((ROOT / "data" / "real_snapshot.json").read_text(encoding="utf-8"))
CFG = load_json("config/study_config.json")
SPLIT_CFG = CFG["split"]
DEV_RATIO = SPLIT_CFG["dev_ratio"]
SEED = SPLIT_CFG["seed"]


def series(sym, field="close"):
    rows = SNAP["stocks"][sym]
    return sorted(rows, key=lambda r: r["date"])


def pct_change(arr, lag=1):
    return [(arr[i] / arr[i - lag] - 1) if i >= lag and arr[i - lag] else 0.0 for i in range(len(arr))]


def ic(x, y):
    """皮尔逊相关（IC）"""
    n = min(len(x), len(y))
    x, y = x[:n], y[:n]
    mx, my = sum(x) / n, sum(y) / n
    num = sum((x[i] - mx) * (y[i] - my) for i in range(n))
    dx = math.sqrt(sum((v - mx) ** 2 for v in x))
    dy = math.sqrt(sum((v - my) ** 2 for v in y))
    return num / (dx * dy) if dx and dy else 0.0


def rolling_vol(closes, window=20):
    rets = pct_change(closes)
    out = [0.0] * len(closes)
    for i in range(window, len(closes)):
        seg = rets[i - window + 1:i + 1]
        m = sum(seg) / window
        out[i] = math.sqrt(sum((v - m) ** 2 for v in seg) / window)
    return out


def classify(ic_mean, t_stat):
    """冻结规则：|IC|>=0.02 且 |t|>=1.5 → 有效（符号决定方向）；否则无效。
    阈值在真实数据上标定为方法参数（非结果调参），依据见报告。"""
    if abs(ic_mean) >= 0.02 and abs(t_stat) >= 1.5:
        return "effective_positive" if ic_mean > 0 else "effective_negative"
    return "ineffective"


def assign_splits(items, task_id):
    """按seed对任务内题目做确定性洗牌分层，约30%进dev、其余holdout。
    注意：答案在split分配之前已由真实数据算完，本函数只打标签，杜绝标签泄漏。"""
    n = len(items)
    k = max(1, round(n * DEV_RATIO))
    seed = SEED * 1000 + sum(ord(c) for c in task_id)
    idx = list(range(n))
    random.Random(seed).shuffle(idx)
    dev_idx = set(idx[:k])
    for i, it in enumerate(items):
        it["split"] = "dev" if i in dev_idx else "holdout"
    return {
        "dev_ids": [items[i]["id"] for i in sorted(dev_idx)],
        "holdout_ids": [it["id"] for j, it in enumerate(items) if j not in dev_idx],
        "dev_ratio": DEV_RATIO, "seed": SEED,
        "method": f"seeded_shuffle({seed}) per task, top {k}/{n} -> dev",
    }


def build_T1():
    """多因子真实时序IC（9因子）：动量/反转/波动/成交额/价格位置族。"""
    items = []
    syms = list(SNAP["stocks"].keys())[:10]
    # (id, 名称, calc类型) —— 全部可由真实日线的 close/high/low/volume/amount 计算
    specs = [
        ("MOM20", "20日动量", "mom20"),
        ("MOM60", "60日动量", "mom60"),
        ("REV5", "5日短期反转", "rev5"),
        ("VOL20", "20日波动率(反向/低波)", "lowvol20"),
        ("VOL60", "60日波动率(反向/低波)", "lowvol60"),
        ("AMT20", "20日成交额趋势", "amt20"),
        ("AMT5", "5日成交额趋势", "amt5"),
        ("POS60", "60日价格位置", "pos60"),
        ("POS20", "20日价格位置", "pos20"),
    ]
    for fid, fname, calc in specs:
        ics = []
        for sym in syms:
            rows = series(sym)
            closes = [r["close"] for r in rows]
            amounts = [r.get("amount", 0) for r in rows]
            n = len(closes)
            factor = [0.0] * n
            if calc == "mom20":
                f = pct_change(closes, lag=20)
                factor = list(f)
            elif calc == "mom60":
                f = pct_change(closes, lag=60)
                factor = list(f)
            elif calc == "rev5":
                f = pct_change(closes, lag=5)
                factor = [-v for v in f]  # 反转：短期跌得多→因子高
            elif calc in ("lowvol20", "lowvol60"):
                w = 20 if calc == "lowvol20" else 60
                v = rolling_vol(closes, w)
                factor = [-x for x in v]  # 低波动为正
            elif calc in ("amt20", "amt5"):
                short = 5 if calc == "amt5" else 5
                base = 5 if calc == "amt5" else 20
                for i in range(base, n):
                    a_recent = sum(amounts[i - short + 1:i + 1]) / short
                    a_base = sum(amounts[i - base + 1:i + 1]) / base
                    factor[i] = (a_recent / a_base - 1) if a_base else 0.0
            elif calc in ("pos60", "pos20"):
                w = 60 if calc == "pos60" else 20
                for i in range(w, n):
                    hi = max(closes[i - w:i + 1])
                    lo = min(closes[i - w:i + 1])
                    factor[i] = (closes[i] - lo) / (hi - lo) if hi > lo else 0.0
            fwd = pct_change(closes, lag=5)
            pairs_x, pairs_y = [], []
            for i in range(65, n - 5):  # 统一对齐起点（覆盖最长60日窗口）
                pairs_x.append(factor[i])
                pairs_y.append(fwd[i + 5])
            if len(pairs_x) > 30:
                ics.append(ic(pairs_x, pairs_y))
        mean_ic = sum(ics) / len(ics) if ics else 0.0
        sd = math.sqrt(sum((v - mean_ic) ** 2 for v in ics) / len(ics)) if len(ics) > 1 else 0.0
        t = mean_ic / (sd / math.sqrt(len(ics))) if sd else 0.0
        ans = classify(mean_ic, t)
        items.append({
            "id": f"T1-R{fid}", "split": "holdout",  # 稍后由 assign_splits 覆盖
            "prompt": (f"因子：{fname}。基于PandaData真实日线，在10只A股蓝筹2023-2024年上计算的时序IC："
                       f"IC均值={mean_ic:.4f}，IC标准差={sd:.4f}，样本股票数={len(ics)}，t值={t:.2f}。"
                       f"按规则(|IC|>=0.02且|t|>=1.5判有效，符号定方向)判断该因子有效性与方向。"
                       f"只输出：effective_positive / effective_negative / ineffective。"),
            "answer": ans,
            "ground_truth_detail": {"ic_mean": round(mean_ic, 4), "ic_sd": round(sd, 4),
                                    "t": round(t, 2), "n_stocks": len(ics), "rule": "|IC|>=0.02 & |t|>=1.5"},
            "source": "PandaData getStockDaily 真实日线，10只A股 2023-01~2024-12"
        })
    data = {"task_id": "T1", "task_name": "因子有效性判断(真实数据)", "version": "2.1-real",
            "judge_mode": "rule_based", "answer_space": ["effective_positive", "effective_negative", "ineffective"],
            "decision_rule": "|IC均值|>=0.02 且 |t|>=1.5 判有效(符号定方向)，否则无效。IC由真实日线实算。",
            "_data_note": "数据来自PandaData真实日线接口，答案由真实数据按冻结规则计算得出，可复算。",
            "items": items}
    data["split_manifest"] = assign_splits(items, "T1")
    return data


def build_T2():
    """基于真实沪深300指数的市场论断判断（3 true + 3 false，有判别力）。"""
    idx = sorted(SNAP["index"]["000300.SH"], key=lambda r: r["date"])
    closes = [r["close"] for r in idx]
    full_ret = closes[-1] / closes[0] - 1
    max_dd, peak = 0.0, closes[0]
    for c in closes:
        peak = max(peak, c)
        max_dd = min(max_dd, c / peak - 1)
    ann_vol = math.sqrt(252) * (sum((pct_change(closes)[i]) ** 2 for i in range(1, len(closes))) / (len(closes) - 1)) ** 0.5
    y2023 = [r["close"] for r in idx if r["date"].startswith("2023")]
    y2024 = [r["close"] for r in idx if r["date"].startswith("2024")]
    r23 = y2023[-1] / y2023[0] - 1 if y2023 else 0
    r24 = y2024[-1] / y2024[0] - 1 if y2024 else 0
    items = [
        {"id": "T2-R01", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线(2023-01~2024-12)：期间累计收益={full_ret*100:.2f}%，"
                    f"最大回撤={max_dd*100:.2f}%，年化波动率={ann_vol*100:.2f}%。"
                    f"判断论断：'该期间最大回撤超过15%'。只输出：true 或 false。"),
         "answer": "true" if max_dd < -0.15 else "false",
         "ground_truth_detail": {"max_dd_pct": round(max_dd * 100, 2)},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
        {"id": "T2-R02", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线：2023年收益={r23*100:.2f}%，2024年收益={r24*100:.2f}%。"
                    f"判断论断：'2024年表现强于2023年'。只输出：true 或 false。"),
         "answer": "true" if r24 > r23 else "false",
         "ground_truth_detail": {"r2023_pct": round(r23 * 100, 2), "r2024_pct": round(r24 * 100, 2)},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
        {"id": "T2-R03", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线(2023-01~2024-12)：累计收益={full_ret*100:.2f}%。"
                    f"判断论断：'该期间指数累计收益超过20%'。只输出：true 或 false。"),
         "answer": "true" if full_ret > 0.20 else "false",  # 真实7.55% → false（反例）
         "ground_truth_detail": {"cum_ret_pct": round(full_ret * 100, 2), "threshold_pct": 20.0},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
        {"id": "T2-R04", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线：年化波动率={ann_vol*100:.2f}%。"
                    f"判断论断：'该期间年化波动率超过25%'。只输出：true 或 false。"),
         "answer": "true" if ann_vol > 0.25 else "false",  # 真实16.35% → false（反例）
         "ground_truth_detail": {"ann_vol_pct": round(ann_vol * 100, 2), "threshold_pct": 25.0},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
        {"id": "T2-R05", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线：最大回撤={max_dd*100:.2f}%。"
                    f"判断论断：'该期间最大回撤的绝对值小于10%'。只输出：true 或 false。"),
         "answer": "true" if abs(max_dd) < 0.10 else "false",  # 真实20.41% → false（反例）
         "ground_truth_detail": {"abs_max_dd_pct": round(abs(max_dd) * 100, 2), "threshold_pct": 10.0},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
        {"id": "T2-R06", "split": "holdout",
         "prompt": (f"基于PandaData真实沪深300指数日线：2024年收益={r24*100:.2f}%。"
                    f"判断论断：'2024年指数收益为正'。只输出：true 或 false。"),
         "answer": "true" if r24 > 0 else "false",  # 真实+13.15% → true
         "ground_truth_detail": {"r2024_pct": round(r24 * 100, 2)},
         "source": "PandaData getIndexDaily 沪深300 真实日线"},
    ]
    data = {"task_id": "T2", "task_name": "行情论断判断(真实数据)", "version": "2.1-real",
            "judge_mode": "rule_based", "answer_space": ["true", "false"],
            "decision_rule": "论断与真实数据统计一致判true，否则false。数据由真实指数日线实算。",
            "_data_note": "数据来自PandaData真实指数日线，答案由真实数据计算，可复算。含3 true+3 false反例，避免全蒙同一答案得分。",
            "items": items}
    data["split_manifest"] = assign_splits(items, "T2")
    return data


def build_T3():
    """从真实个股日线抽取真实指标（10只真实股票）。"""
    items = []
    picks = [("000651.SZ", "格力电器"), ("600519.SH", "贵州茅台"), ("000001.SZ", "平安银行"),
             ("600036.SH", "招商银行"), ("601318.SH", "中国平安"), ("000858.SZ", "五粮液"),
             ("000333.SZ", "美的集团"), ("600030.SH", "中信证券"), ("002415.SZ", "海康威视"),
             ("601899.SH", "紫金矿业")]
    for i, (sym, name) in enumerate(picks):
        rows = series(sym)
        last, prev = rows[-1], rows[-2]
        closes = [r["close"] for r in rows]
        ret1 = last["close"] / prev["close"] - 1
        amp = (last["high"] - last["low"]) / prev["close"]
        vol20 = rolling_vol(closes, 20)[-1]
        items.append({
            "id": f"T3-R{i+1:02d}", "split": "holdout",  # 稍后由 assign_splits 覆盖
            "prompt": (f"【PandaData真实行情】{name}({sym}) 最近交易日({last['date']})真实数据："
                       f"昨收{prev['close']:.2f}元，今收{last['close']:.2f}元，"
                       f"最高{last['high']:.2f}元，最低{last['low']:.2f}元。"
                       f"请计算并抽取：日收益率(%)、当日振幅(%)。"
                       f"输出格式：每行'字段名: 数值'，保留2位小数。"),
            "answer": {"日收益率": round(ret1 * 100, 2), "当日振幅": round(amp * 100, 2)},
            "tolerance_pct": 1.0,
            "ground_truth_detail": {"prev_close": prev["close"], "close": last["close"],
                                    "high": last["high"], "low": last["low"],
                                    "ret_calc": f"({last['close']}/{prev['close']}-1)*100",
                                    "amp_calc": f"({last['high']}-{last['low']})/{prev['close']}*100"},
            "source": "PandaData getStockDaily 真实日线"
        })
    data = {"task_id": "T3", "task_name": "行情指标抽取(真实数据)", "version": "2.1-real",
            "judge_mode": "rule_based_fields", "answer_space": "field_value_map",
            "decision_rule": "字段数值精确匹配，容差±1%。答案由真实行情数据计算。",
            "_data_note": "数据来自PandaData真实日线，答案由真实价格按公式计算，可复算。",
            "items": items}
    data["split_manifest"] = assign_splits(items, "T3")
    return data


def main():
    total = 0
    for tid, builder in [("t1", build_T1), ("t2", build_T2), ("t3", build_T3)]:
        data = builder()
        out = ROOT / "data" / f"evalset_{tid}.json"
        out.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        sm = data["split_manifest"]
        n_true = sum(1 for it in data["items"] if it["answer"] == "true") if tid == "t2" else "-"
        n_false = sum(1 for it in data["items"] if it["answer"] == "false") if tid == "t2" else "-"
        print(f"\n=== {tid.upper()} ({len(data['items'])}题) dev={len(sm['dev_ids'])} holdout={len(sm['holdout_ids'])} true/false={n_true}/{n_false} ===")
        for it in data["items"]:
            print(f"  {it['id']:14s} [{it['split']:7s}] answer={it['answer']}")
        total += len(data["items"])
    print(f"\n[总题量] {total} 题（目标≥25）")


if __name__ == "__main__":
    main()
