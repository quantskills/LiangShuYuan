# -*- coding: utf-8 -*-
"""股权性质分类地图 - 测试脚本

覆盖：正常输入、异常输入、空数据、主键唯一、JSON 可解析、分类映射稳定性。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from build import (  # noqa: E402
    BUILD_ID,
    NATURE_GROUP_MAP,
    classify,
    normalize_nature,
    run,
    validate_input,
)


def _sample_raw() -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "symbol": "000001.SZ",
                "name": "平安银行",
                "full_name": "平安银行股份有限公司",
                "company_nature": "公众企业",
                "introduction": "示例",
            },
            {
                "symbol": "600000.SH",
                "name": "浦发银行",
                "full_name": "上海浦东发展银行股份有限公司",
                "company_nature": "地方国有企业",
                "introduction": "示例",
            },
            {
                "symbol": "000858.SZ",
                "name": "五粮液",
                "full_name": "宜宾五粮液股份有限公司",
                "company_nature": "地方国有企业",
                "introduction": "示例",
            },
            {
                "symbol": "300750.SZ",
                "name": "宁德时代",
                "full_name": "宁德时代新能源科技股份有限公司",
                "company_nature": "民营企业",
                "introduction": "示例",
            },
            {
                "symbol": "999999.SZ",
                "name": "测试其它",
                "full_name": "测试其它有限公司",
                "company_nature": "其它",
                "introduction": "",
            },
        ]
    )


def test_validate_input_ok():
    df = validate_input(_sample_raw())
    assert len(df) == 5


def test_validate_input_empty():
    try:
        validate_input(pd.DataFrame(columns=list(_sample_raw().columns)))
        raise AssertionError("空表应报错")
    except ValueError as exc:
        assert "空" in str(exc)


def test_validate_input_missing_field():
    bad = _sample_raw().drop(columns=["company_nature"])
    try:
        validate_input(bad)
        raise AssertionError("缺字段应报错")
    except ValueError as exc:
        assert "company_nature" in str(exc)


def test_validate_input_wrong_type():
    try:
        validate_input(["not", "a", "frame"])
        raise AssertionError("错误类型应报错")
    except TypeError:
        pass


def test_normalize_nature():
    assert normalize_nature("民营企业") == ("民营企业", "民营")
    assert normalize_nature("其它") == ("其他", "其他")
    assert normalize_nature(None) == ("未知", "未知")
    for raw, group in NATURE_GROUP_MAP.items():
        got_nature, got_group = normalize_nature(raw)
        assert got_group == group
        assert got_nature in {raw, "其他"}


def test_classify_output_contract():
    out = classify(_sample_raw(), update_time="2026-07-28 00:00:00")
    assert out["build_id"].eq(BUILD_ID).all()
    assert out["result_type"].eq("equity_nature_map").all()
    assert out["target_id"].is_unique
    assert set(out["nature_group"]) >= {"公众", "国资", "民营", "其他"}
    for s in out["result_json"]:
        obj = json.loads(s)
        assert "symbol" in obj and "company_nature" in obj
    # 其它 -> 其他
    row = out[out["symbol"].eq("999999.SZ")].iloc[0]
    assert row["company_nature"] == "其他"
    assert row["result_value"] == "其他"


def test_run_with_input_no_network():
    result = run(
        _sample_raw(),
        config={"write": False, "update_time": "2026-07-28 00:00:00"},
    )
    assert result["summary"]["n_stocks"] == 5
    assert result["output_path"] is None
    assert "民营企业" in result["summary"]["nature_counts"]


def main():
    tests = [
        test_validate_input_ok,
        test_validate_input_empty,
        test_validate_input_missing_field,
        test_validate_input_wrong_type,
        test_normalize_nature,
        test_classify_output_contract,
        test_run_with_input_no_network,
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
