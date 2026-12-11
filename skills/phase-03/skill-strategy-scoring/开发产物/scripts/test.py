# -*- coding: utf-8 -*-
"""策略打分 - 离线测试（梯度/边界/反例/输入校验/生产 schema，≥20 项）"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import datasource as DS  # noqa: E402
import strategy_score as SS  # noqa: E402
from build import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS, run, validate_input  # noqa: E402
from render import render_html  # noqa: E402


# ---------- 样本策略 ----------

def _good():
    return {
        "name": "正样本-多因子中性",
        "ann_return": 0.22, "ann_excess": 0.12, "calmar": 1.8,
        "max_drawdown": -0.12, "sharpe": 1.6, "volatility": 0.14,
        "win_rate": 0.56, "profit_factor": 1.7, "max_consec_loss": 5,
        "t_stat": 3.2, "p_value": 0.002, "n_samples": 3000, "out_sample": "多段",
        "year_consistency": 0.8, "param_sensitivity": "稳健",
        "turnover": "中", "cost_sensitivity": 0.75, "capacity": "大",
    }


def _bad():
    return {
        "name": "负样本-龙虎榜跟榜",
        "ann_return": -0.38, "ann_excess": 0.0035, "calmar": -0.5,
        "max_drawdown": -0.45, "sharpe": -1.1, "volatility": 0.35,
        "win_rate": 0.415, "profit_factor": 0.8, "max_consec_loss": 12,
        "t_stat": 1.75, "p_value": 0.08, "n_samples": 680, "out_sample": "无",
        "year_consistency": 0.0, "param_sensitivity": "敏感",
        "turnover": "高", "cost_sensitivity": 0.15, "capacity": "中",
    }


def _fake_gain():
    """假收益策略：年化 50% 但 t=0.3/p=0.8/n=50/无样本外 → 应被显著性维度看穿。"""
    return {
        "name": "反例-高收益假信号",
        "ann_return": 0.50, "ann_excess": 0.40, "calmar": 2.5,
        "max_drawdown": -0.20, "sharpe": 2.0, "volatility": 0.20,
        "win_rate": 0.60, "profit_factor": 2.0, "max_consec_loss": 4,
        "t_stat": 0.3, "p_value": 0.80, "n_samples": 50, "out_sample": "无",
        "year_consistency": 0.7, "param_sensitivity": "中等",
        "turnover": "低", "cost_sensitivity": 0.8, "capacity": "中",
    }


# ---------- 输入校验 ----------

def test_validate_input_none():
    try:
        validate_input(None)
        raise AssertionError("None 应报错")
    except ValueError as exc:
        assert "None" in str(exc)


def test_validate_input_wrong_type():
    try:
        validate_input("not metrics")
        raise AssertionError("错误类型应报错")
    except TypeError:
        pass


def test_validate_input_empty_list():
    try:
        validate_input([])
        raise AssertionError("空列表应报错")
    except ValueError as exc:
        assert "空" in str(exc)


def test_validate_metrics_missing_field():
    try:
        DS.validate_metrics({"ann_return": 0.1})
        raise AssertionError("缺字段应报错")
    except ValueError as exc:
        assert "缺少必填" in str(exc)


def test_validate_metrics_wrong_type():
    try:
        DS.validate_metrics({**_good(), "ann_return": "0.22"})
        raise AssertionError("类型错应报错")
    except TypeError:
        pass


def test_validate_metrics_win_rate_range():
    try:
        DS.validate_metrics({**_good(), "win_rate": 1.5})
        raise AssertionError("win_rate 越界应报错")
    except ValueError as exc:
        assert "win_rate" in str(exc)


def test_validate_metrics_defaults_filled():
    m = DS.validate_metrics({**_good(), "description": None})
    assert "out_sample" in m and "turnover" in m and "capacity" in m


# ---------- 评分核心 ----------

def test_weights_sum_to_one():
    assert abs(sum(SS.WEIGHTS.values()) - 1.0) < 1e-9


def test_good_scores_higher_than_bad():
    good = SS.score_strategy(_good())
    bad = SS.score_strategy(_bad())
    assert good["total"] > bad["total"]


def test_gradient_monotonic():
    """梯度分档：年化收益递增，总分单调不减。"""
    prev = -1.0
    for ann in [-0.50, 0.02, 0.10, 0.22, 0.45]:
        m = {**_good(), "ann_return": ann, "ann_excess": ann * 0.5}
        total = SS.score_strategy(m)["total"]
        assert total >= prev, f"年化 {ann} 总分 {total} < prev {prev}"
        prev = total


def test_boundary_extreme_loss():
    """边界：巨亏策略贴地，不溢出。"""
    m = {**_bad(), "ann_return": -0.90, "max_drawdown": -0.80, "sharpe": -3.0}
    total = SS.score_strategy(m)["total"]
    assert 0.0 <= total < 30.0


def test_boundary_perfect():
    """边界：完美策略近满分，不溢出。"""
    m = {
        "ann_return": 0.80, "ann_excess": 0.60, "calmar": 5.0,
        "max_drawdown": -0.03, "sharpe": 4.0, "volatility": 0.04,
        "win_rate": 0.85, "profit_factor": 4.0, "max_consec_loss": 2,
        "t_stat": 15.0, "p_value": 0.0001, "n_samples": 20000, "out_sample": "多段",
        "year_consistency": 1.0, "param_sensitivity": "稳健",
        "turnover": "低", "cost_sensitivity": 0.99, "capacity": "大",
    }
    total = SS.score_strategy(m)["total"]
    assert total > 80.0


def test_counterexample_fake_gain_caught():
    """反例：年化 50% 但样本 50、t=0.3、p=0.8、无样本外 → 总分 < 70，且诊断点名不显著。"""
    res = SS.score_strategy(_fake_gain())
    assert res["total"] < 70.0, f"假收益应被打低分，实际 {res['total']}"
    joined = "".join(res["diagnosis"])
    assert "1.96" in joined or "不显著" in joined or "运气" in joined


def test_rating_thresholds():
    assert SS._rating(85)[0] == "A"
    assert SS._rating(75)[0] == "B"
    assert SS._rating(60)[0] == "C"
    assert SS._rating(40)[0] == "D"


def test_format_report_contains_fields():
    txt = SS.format_report(SS.score_strategy(_good()))
    assert "综合评分" in txt and "六维得分" in txt and "诊断" in txt


# ---------- 编排 run ----------

def test_run_single_dict_no_write():
    out = run(_good(), config={"write": False})
    assert out["summary"]["n_strategies"] == 1
    assert out["output_path"] is None


def test_run_list_no_write():
    out = run([_good(), _bad()], config={"write": False})
    assert out["summary"]["n_strategies"] == 2
    assert set(out["result"]["rating"]) >= {"B", "D"}


def test_run_demo_no_write():
    out = run(None, config={"write": False})
    assert out["summary"]["n_strategies"] == 2


def test_run_duplicate_name_raises():
    a, b = _good(), _good()
    try:
        run([a, b], config={"write": False})
        raise AssertionError("重名应报错")
    except AssertionError as exc:
        assert "主键重复" in str(exc)


def test_render_html_smoke():
    out = run([_good(), _bad()], config={"write": False})
    p = Path(__file__).resolve().parent / "_test_dash.html"
    render_html(out["result"], out["summary"], p)
    txt = p.read_text(encoding="utf-8")
    assert "策略体检报告" in txt
    p.unlink(missing_ok=True)


def test_production_parquet_if_present():
    root = Path(__file__).resolve().parents[2]
    pq = root / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present (no parquet)")
        return
    df = pd.read_parquet(pq)
    assert len(df) >= 1
    assert set(OUTPUT_COLUMNS).issubset(df.columns)
    assert df["build_id"].eq(BUILD_ID).all()
    assert df["data_version"].eq(DATA_VERSION).all()
    assert set(df["rating"]).issubset({"A", "B", "C", "D"})


def main():
    tests = [
        test_validate_input_none,
        test_validate_input_wrong_type,
        test_validate_input_empty_list,
        test_validate_metrics_missing_field,
        test_validate_metrics_wrong_type,
        test_validate_metrics_win_rate_range,
        test_validate_metrics_defaults_filled,
        test_weights_sum_to_one,
        test_good_scores_higher_than_bad,
        test_gradient_monotonic,
        test_boundary_extreme_loss,
        test_boundary_perfect,
        test_counterexample_fake_gain_caught,
        test_rating_thresholds,
        test_format_report_contains_fields,
        test_run_single_dict_no_write,
        test_run_list_no_write,
        test_run_demo_no_write,
        test_run_duplicate_name_raises,
        test_render_html_smoke,
        test_production_parquet_if_present,
    ]
    failed = 0
    for fn in tests:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"FAIL {fn.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
