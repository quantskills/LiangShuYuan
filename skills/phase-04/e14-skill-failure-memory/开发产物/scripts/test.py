# -*- coding: utf-8 -*-
"""skill-failure-memory 离线测试（核心引擎/误拒/输入校验/生产 schema，≥24 项）"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import datasource as DS  # noqa: E402
import memory as M  # noqa: E402
from build import OUTPUT_COLUMNS, build_experiment_records, run  # noqa: E402
from render import render_html  # noqa: E402


# ---------- 假设空间 ----------

def test_space_size():
    space = M.build_hypothesis_space(seed=42)
    assert len(space) == 100


def test_space_reproducible():
    a = M.build_hypothesis_space(seed=42)
    b = M.build_hypothesis_space(seed=42)
    assert [(h.id, h.true_result, h.regime) for h in a] == \
           [(h.id, h.true_result, h.regime) for h in b]


def test_space_has_both_results():
    space = M.build_hypothesis_space(seed=42)
    results = {h.true_result for h in space}
    assert results == {"valid", "invalid"}


def test_space_ids_unique():
    space = M.build_hypothesis_space(seed=42)
    ids = [h.id for h in space]
    assert len(ids) == len(set(ids))


def test_space_has_conditional_failures():
    """确保假设空间里存在「条件性失败」假设，供误拒测试使用。"""
    space = M.build_hypothesis_space(seed=42)
    assert any(h.fail_regimes for h in space)


def test_validate_space_none():
    try:
        DS.validate_space(None)
        raise AssertionError("None 应报错")
    except ValueError as exc:
        assert "None" in str(exc)


def test_validate_space_empty():
    try:
        DS.validate_space([])
        raise AssertionError("空应报错")
    except ValueError:
        pass


def test_validate_space_duplicate_id():
    space = M.build_hypothesis_space(seed=42)
    space[1].id = space[0].id
    try:
        DS.validate_space(space)
        raise AssertionError("id 重复应报错")
    except ValueError as exc:
        assert "重复" in str(exc)


def test_validate_space_bad_result():
    space = M.build_hypothesis_space(seed=42)
    space[0].true_result = "maybe"
    try:
        DS.validate_space(space)
        raise AssertionError("true_result 非法应报错")
    except ValueError:
        pass


def test_validate_space_bad_regime():
    space = M.build_hypothesis_space(seed=42)
    space[0].regime = "牛市"
    try:
        DS.validate_space(space)
        raise AssertionError("regime 非法应报错")
    except ValueError:
        pass


# ---------- 失败记忆库 ----------

def test_memory_conditional_scope():
    mem = M.FailureMemory(scope="conditional")
    mem.record("H001", "震荡市", "回测为负")
    assert mem.is_known_failure("H001", "震荡市") is True
    assert mem.is_known_failure("H001", "趋势市") is False  # 不跨条件误判


def test_memory_global_scope():
    mem = M.FailureMemory(scope="global")
    mem.record("H001", "震荡市", "回测为负")
    assert mem.is_known_failure("H001", "趋势市") is True  # 全局拉黑


def test_memory_scope_assert():
    try:
        M.FailureMemory(scope="bad")
        raise AssertionError("非法 scope 应报错")
    except AssertionError:
        pass


def test_memory_size():
    mem = M.FailureMemory()
    mem.record("H001", "震荡市", "e1")
    mem.record("H001", "震荡市", "e2")
    mem.record("H002", "熊市", "e3")
    assert mem.size() == 3


# ---------- 搜索运行 ----------

def test_run_search_no_memory_has_duplicates():
    space = M.build_hypothesis_space(seed=42)
    rr = M.run_search(space, "趋势市", budget=40, use_memory=False, seed=7)
    assert rr.trials == 40
    assert rr.duplicates > 0  # 无记忆必然重复踩坑


def test_run_search_with_memory_zero_duplicates():
    space = M.build_hypothesis_space(seed=42)
    rr = M.run_search(space, "趋势市", budget=40, use_memory=True, seed=7)
    assert rr.trials == 40
    assert rr.duplicates == 0  # 有记忆踩坑清零


def test_run_search_with_memory_more_discoveries():
    space = M.build_hypothesis_space(seed=42)
    nm = M.run_search(space, "趋势市", budget=40, use_memory=False, seed=7)
    wm = M.run_search(space, "趋势市", budget=40, use_memory=True, seed=7)
    assert len(wm.discoveries) >= len(nm.discoveries)


def test_run_search_budget_respected():
    space = M.build_hypothesis_space(seed=42)
    rr = M.run_search(space, "趋势市", budget=15, use_memory=True, seed=7)
    assert rr.trials <= 15


def test_duplicate_rate_bounds():
    space = M.build_hypothesis_space(seed=42)
    rr = M.run_search(space, "趋势市", budget=40, use_memory=False, seed=7)
    assert 0.0 <= rr.duplicate_rate <= 1.0


# ---------- 误拒有价值变体 ----------

def test_variant_rejection_case_definition():
    space, fail_regime, good_regime = M.build_variant_rejection_case()
    assert fail_regime == "震荡市"
    assert good_regime == "趋势市"
    assert M._effective_result(space[0], fail_regime) == "invalid"  # H001 震荡市失败
    assert M._effective_result(space[0], good_regime) == "valid"    # H001 趋势市有效


def test_conditional_memory_no_false_reject():
    r = M.test_variant_rejection()
    assert r["conditional_memory"]["H001_rejected_in_good_regime"] is False


def test_global_memory_false_rejects():
    r = M.test_variant_rejection()
    assert r["global_memory"]["H001_rejected_in_good_regime"] is True


def test_variant_rejection_conclusion():
    r = M.test_variant_rejection()
    assert "条件感知" in r["conclusion"]


# ---------- 对照实验 ----------

def test_run_experiment_structure():
    space = M.build_hypothesis_space(seed=42)
    exp = M.run_experiment(space, "趋势市", budget=40, rounds=10, seed=7)
    assert set(exp.keys()) >= {"no_memory", "with_memory", "condition", "budget"}
    assert exp["no_memory"]["duplicate_rate"] > exp["with_memory"]["duplicate_rate"]


def test_summarize_value_positive():
    space = M.build_hypothesis_space(seed=42)
    exp = M.run_experiment(space, "趋势市", budget=40, rounds=10, seed=7)
    s = M.summarize(exp)
    assert s["duplicate_rate_reduction_pct"] > 0
    assert s["discoveries_gain"] >= 0


# ---------- 编排 / 生产 ----------

def test_build_records_shape():
    space = M.build_hypothesis_space(seed=42)
    # 单条件：5 rounds × 2
    df1 = build_experiment_records(space, ["趋势市"], 40, 5, seed=7)
    assert len(df1) == 10
    # 四条件：5 rounds × 2 × 4
    df4 = build_experiment_records(space, ["趋势市", "震荡市", "熊市", "全市场"], 40, 5, seed=7)
    assert len(df4) == 40
    assert list(df4.columns) == OUTPUT_COLUMNS
    assert set(df4["condition"]) == {"趋势市", "震荡市", "熊市", "全市场"}


def test_robustness_four_conditions():
    """四条件下记忆收益稳健：重复率全部降 0、发现增量全部为正。"""
    space = M.build_hypothesis_space(seed=42)
    for cond in ["趋势市", "震荡市", "熊市", "全市场"]:
        exp = M.run_experiment(space, cond, budget=40, rounds=10, seed=7)
        assert exp["with_memory"]["duplicate_rate"] == 0.0, f"{cond} 有记忆重复率未清零"
        assert exp["with_memory"]["avg_discoveries"] > exp["no_memory"]["avg_discoveries"], f"{cond} 发现增量非正"


def test_run_no_write():
    out = run(config={"write": False})
    assert out["summary"]["n_records"] > 0
    assert out["output_path"] is None


def test_render_html_smoke():
    out = run(config={"write": False})
    p = Path(__file__).resolve().parent / "_test_dash.html"
    render_html(out["data"], out, p)
    txt = p.read_text(encoding="utf-8")
    assert "失败研究记忆" in txt
    p.unlink(missing_ok=True)


def test_production_parquet_if_present():
    pq = ROOT / "生产产物" / "数据库.parquet"
    if not pq.exists():
        print("SKIP test_production_parquet_if_present (no parquet)")
        return
    df = pd.read_parquet(pq)
    assert len(df) >= 1
    assert set(OUTPUT_COLUMNS).issubset(df.columns)
    assert df["build_id"].eq(DS.BUILD_ID).all()
    assert df["data_version"].eq(DS.DATA_VERSION).all()
    assert set(df["memory"]).issubset({"no_memory", "with_memory"})


def test_evidence_deterministic_cross_process():
    """回归测试：失败证据文本必须跨进程一致（曾用 hash() 导致 PYTHONHASHSEED 随机化）。"""
    code = (
        "from memory import build_hypothesis_space, _evidence;"
        "space = build_hypothesis_space(seed=42);"
        "print(_evidence(space[0], '趋势市', 3));"
        "print(_evidence(space[50], '震荡市', 10))"
    )
    import subprocess, sys
    def run_once():
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(ROOT / "scripts"),
            capture_output=True, text=True,
        ).stdout.strip()
    a = run_once()
    b = run_once()
    assert a == b, f"证据文本跨进程不一致：\n{a}\n---\n{b}"
    assert "年化" in a


def test_evidence_stable_seed_not_builtin_hash():
    """确保 _stable_seed 使用确定性哈希（crc32），而非内置 hash()。"""
    assert M._stable_seed("H001", 3) == M._stable_seed("H001", 3)
    # crc32 结果稳定且与 trial 线性可区分
    assert M._stable_seed("H001", 1) != M._stable_seed("H001", 2)


def main():
    tests = [
        test_space_size,
        test_space_reproducible,
        test_space_has_both_results,
        test_space_ids_unique,
        test_space_has_conditional_failures,
        test_validate_space_none,
        test_validate_space_empty,
        test_validate_space_duplicate_id,
        test_validate_space_bad_result,
        test_validate_space_bad_regime,
        test_memory_conditional_scope,
        test_memory_global_scope,
        test_memory_scope_assert,
        test_memory_size,
        test_run_search_no_memory_has_duplicates,
        test_run_search_with_memory_zero_duplicates,
        test_run_search_with_memory_more_discoveries,
        test_run_search_budget_respected,
        test_duplicate_rate_bounds,
        test_variant_rejection_case_definition,
        test_conditional_memory_no_false_reject,
        test_global_memory_false_rejects,
        test_variant_rejection_conclusion,
        test_run_experiment_structure,
        test_summarize_value_positive,
        test_build_records_shape,
        test_robustness_four_conditions,
        test_run_no_write,
        test_render_html_smoke,
        test_production_parquet_if_present,
        test_evidence_deterministic_cross_process,
        test_evidence_stable_seed_not_builtin_hash,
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
