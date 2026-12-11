# -*- coding: utf-8 -*-
"""公告利好利空打分 - 离线测试（规则方向/优先级/数据源/输入校验/生产 schema，≥20 项）"""

from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import datasource as DS  # noqa: E402
import rule_score as RS  # noqa: E402
from build import BUILD_ID, DATA_VERSION, OUTPUT_COLUMNS, run, validate_input  # noqa: E402
from render import render_html  # noqa: E402


# ---------- 规则打分：方向 ----------

def test_terminate_negative():
    s, d, _ = RS.score_title("关于终止发行股份及支付现金购买资产并募集配套资金事项的公告")
    assert s < 0 and d == "利空"


def test_risk_warning_negative():
    s, d, _ = RS.score_title("股票交易风险提示公告")
    assert s < 0 and d == "利空"


def test_unlock_negative():
    s, d, _ = RS.score_title("关于首次公开发行部分限售股上市流通的公告")
    assert s < 0 and d == "利空"


def test_restructure_positive():
    s, d, _ = RS.score_title("关于筹划发行股份购买资产暨关联交易事项停牌的公告")
    assert s > 0 and d == "利好"


def test_acquisition_positive():
    s, d, _ = RS.score_title("关于收购宁波甬强科技有限公司控制权暨签署股权转让协议的公告")
    assert s > 0 and d == "利好"


def test_private_placement_positive():
    s, d, _ = RS.score_title("关于向特定对象发行A股股票摊薄即期回报与填补措施的公告")
    assert s > 0 and d == "利好"


def test_process_file_neutral():
    s, d, _ = RS.score_title("关于深圳证券交易所审核问询函回复之专项核查意见")
    assert s == 0 and d == "中性"


def test_cash_management_neutral():
    s, d, _ = RS.score_title("关于使用部分闲置募集资金进行现金管理的公告")
    assert s == 0 and d == "中性"


def test_bond_neutral():
    s, d, _ = RS.score_title("关于2026年绿色金融债券(第一期)发行完毕的公告")
    assert s == 0 and d == "中性"


# ---------- 规则优先级（关键：过程性文件判断先于利好） ----------

def test_acquisition_review_not_positive():
    """「收购XX的核查意见」应判中性，不能误判成收购利好。"""
    s, d, _ = RS.score_title("关于收购某某公司股权之核查意见")
    assert d == "中性", f"应中性，实际 {d}"


def test_score_rows_shape():
    rows = [("20260919", "000001", "平安银行", "关于终止发行股份购买资产的公告")]
    out = RS.score_rows(rows)
    assert len(out) == 1
    assert set(out[0]) == {"date", "code", "name", "title", "score", "direction", "reason"}


def test_score_range():
    for title in ["终止重组公告", "风险提示公告", "发行股份购买资产公告", "现金管理公告"]:
        s, _, _ = RS.score_title(title)
        assert -100 <= s <= 100


# ---------- 数据源 ----------

def test_load_demo():
    items = DS.load_announcements(None)
    assert len(items) >= 5
    assert all(len(t) == 4 for t in items)


def test_load_announcements_file():
    data_file = ROOT / "references" / "公告数据_20260919.txt"
    if not data_file.exists():
        print("SKIP test_load_announcements_file (no data file)")
        return
    items = DS.load_announcements(str(data_file))
    assert len(items) > 100


def test_load_announcements_missing_file():
    try:
        DS.load_announcements("Z:/不存在的文件.txt")
        raise AssertionError("文件不存在应报错")
    except FileNotFoundError:
        pass


# ---------- 输入校验 ----------

def test_validate_input_none():
    try:
        validate_input(None)
        raise AssertionError("None 应报错")
    except ValueError:
        pass


def test_validate_input_wrong_type():
    try:
        validate_input("not list")
        raise AssertionError("错类型应报错")
    except TypeError:
        pass


def test_validate_input_empty():
    try:
        validate_input([])
        raise AssertionError("空列表应报错")
    except ValueError:
        pass


def test_validate_input_bad_tuple():
    try:
        validate_input([("20260919", "000001")])  # 只有2元素
        raise AssertionError("错元组应报错")
    except ValueError:
        pass


# ---------- 编排 run ----------

def test_run_demo_no_write():
    out = run(None, config={"write": False})
    assert out["summary"]["n_announcements"] >= 5
    assert out["output_path"] is None


def test_run_input_list_no_write():
    items = [
        ("20260919", "301309", "万得凯", "关于终止发行股份及支付现金购买资产事项的公告"),
        ("20260919", "600825", "新华传媒", "关于筹划发行股份购买资产事项停牌的公告"),
    ]
    out = run(items, config={"write": False})
    assert out["summary"]["n_announcements"] == 2
    assert set(out["result"]["direction"]) == {"利好", "利空"}


def test_render_html_smoke():
    out = run(None, config={"write": False})
    p = Path(__file__).resolve().parent / "_test_dash.html"
    render_html(out["result"], out["summary"], p)
    txt = p.read_text(encoding="utf-8")
    assert "公告利好利空打分" in txt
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
    assert set(df["direction"]).issubset({"利好", "利空", "中性"})
    assert df["result_value"].between(-100, 100).all()


def main():
    tests = [
        test_terminate_negative,
        test_risk_warning_negative,
        test_unlock_negative,
        test_restructure_positive,
        test_acquisition_positive,
        test_private_placement_positive,
        test_process_file_neutral,
        test_cash_management_neutral,
        test_bond_neutral,
        test_acquisition_review_not_positive,
        test_score_rows_shape,
        test_score_range,
        test_load_demo,
        test_load_announcements_file,
        test_load_announcements_missing_file,
        test_validate_input_none,
        test_validate_input_wrong_type,
        test_validate_input_empty,
        test_validate_input_bad_tuple,
        test_run_demo_no_write,
        test_run_input_list_no_write,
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
