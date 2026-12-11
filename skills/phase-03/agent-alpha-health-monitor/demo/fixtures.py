"""纯离线 fixture：从已验收 demo/acceptance.py AST 提取。"""

def fixture(day):
    return [{"alpha_name": "acceptance_alpha", "version": "v1", "data_date": day,
             "asset_id": f"TEST-{index}", "factor_value": value, "signal": signal,
             "produced_at": f"{day}T15:00:00Z", "source_kind": "synthetic_acceptance_fixture"}
            for index, (value, signal) in enumerate(zip([-1.0, -0.5, 0.5, 1.0], ["buy", "sell", "hold", "hold"]))]
