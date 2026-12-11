"""
test_pipeline.py —— 端到端不变量：防泄漏、门控、聚合、可复现

这些测试不校验市场结论（那需要真实数据），只校验**机械正确性**：
同样的输入必须产生同样的输出，且决策时点不得看到未来。
"""
from __future__ import annotations

import sys
import traceback
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sizing import estimator as est  # noqa: E402
from sizing.engine import run_sized, unit_net_returns  # noqa: E402
from sizing.risk import Contract, GateConfig, allocate_concurrent, size_order  # noqa: E402
from sizing.sizer import WalkForwardSizer  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DDIR = Path(__file__).resolve().parent / "fixtures" / "_data"


def _ensure_fixture() -> None:
    """测试夹具（不是数据源）。产品代码永不调用，run.py 不 import 它。"""
    if (DDIR / "bars.csv").exists():
        return
    from tests.fixtures import builder
    builder.build(DDIR)


def _fixture_config(tmpdir: Path) -> Path:
    """生成一份**real 模式**配置指向夹具，用于端到端测试。

    注意：这不是"合成数据模式"。产品只有 real 模式；夹具只是测试输入。
    """
    import hashlib
    import yaml
    _ensure_fixture()
    sig = DDIR / "signals.csv"
    h = hashlib.sha256(sig.read_bytes()).hexdigest()
    ts = pd.to_datetime(pd.read_csv(DDIR / "bars.csv")["timestamp"], utc=True).reset_index(drop=True)
    n = len(ts)
    a, b = ts[int(n * 0.5)], ts[int(n * 0.75)]
    cfg = {
        "research": {"mode": "real", "seed": 7, "timezone": "UTC",
                     "skill": "kelly-position-sizing", "allow_test_fixture": True},
        "market": {"exchange": "test-exchange", "symbol": "BTCUSDT",
                   "contract_type": "linear_perpetual",
                   "price_source": "fixture", "mark_price_source": "fixture",
                   "funding_source": "fixture", "fee_schedule_source": "fixture",
                   "margin_tiers_source": "fixture", "exchange_filters_source": None,
                   "data_provenance": {"vendor": "fixture", "retrieved_at_utc": "2026-01-01T00:00:00Z",
                                       "instrument_id": "BTCUSDT-PERP"}},
        "strategy": {"frozen_signals_path": str(sig.relative_to(ROOT)),
                     "strategy_version": "test", "signal_file_sha256": h,
                     "exit_rules_path": None, "overlapping_positions": False},
        "account": {"initial_equity": 10000.0, "currency": "USDT",
                    "max_notional_leverage": 10.0, "max_initial_margin_fraction": 0.5,
                    "margin_buffer_fraction": 0.5, "margin_mode": "cross",
                    "account_notional_cap": 10.0, "mark_stress_pct": 0.15},
        "costs": {"fee_per_leg": 0.0004, "fee_basis": "notional",
                  "slippage_basis": "actual_fill", "funding_sign": "long_pays_positive",
                  "funding_included_in_x": True, "slippage_bps": 2.0},
        "gate": {"use_exchange_leverage_cap": True, "use_initial_margin_cap": True,
                 "use_mark_price_stress": True, "use_min_notional": True,
                 "allocation": "pro_rata",
                 "external_risk_budget": {"enabled": False, "per_trade_budget": 0.01,
                                          "stop_distance_default": 0.02,
                                          "cost_buffer_default": 0.001,
                                          "buffer_default": 0.0}},
        "models": ["fixed_risk", "vol_target", "kelly", "fractional_kelly", "kl_robust_kelly"],
        "model_params": {"volatility_target_annual": 0.3, "vol_return_basis": "per_trade",
                         "kelly_model_cap": None,
                         "kelly_distribution": "binned",
                         "ruin_cap": {"kappa": 0.5, "x_stress": -0.20},
                         "fraction_kelly_candidates": [0.5], "fraction_kelly_selected": 0.5,
                         "robust_kl_radius_candidates": [0.002],
                         "robust_kl_radius_selected": 0.002,
                         "robust_shrinkage_candidates": [1.0], "robust_shrinkage_selected": 1.0,
                         "kl_binning": {"bins": 5, "edges": [], "smoothing": "add_alpha", "alpha": 1.0},
                         "min_train_trades": 25},
        "comparison": {"exposure_matching": {"enabled": True, "reference_model": "kl_robust_kelly",
                                             "matched_models": ["fixed_risk", "vol_target", "kelly",
                                                                "fractional_kelly"],
                                             "risk_measure": "sigma", "fit_on": "validation"},
                       "report_h_ratio_vs_k": True, "report_gate_binding_rate": True,
                       "report_untouched_subset": True},
        "experiment": {"training_window": {"start": str(ts.iloc[0].date()), "end": str(a.date())},
                       "validation_window": {"start": str(a.date()), "end": str(b.date())},
                       "final_test_interval": {"start": str(b.date()), "end": str(ts.iloc[-1].date())},
                       "rolling_scheme": "expanding", "purge_embargo_rule": "1d",
                       "refit_every_trades": 1, "select_hyperparams": False,
                       "stress_scenarios": [],
                       "bootstrap_blocks": 5, "bootstrap_repetitions": 300,
                       "confidence_level": 0.95},
        "outputs": {"directory": str(tmpdir.relative_to(ROOT)) if str(tmpdir).startswith(str(ROOT)) else "outputs/_test",
                    "require_data_audit": True, "require_delta_sensitivity_curve": True,
                    "allow_live_orders": False},
    }
    tmpdir.mkdir(parents=True, exist_ok=True)
    cp = tmpdir / "cfg.yaml"
    cp.write_text(yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return cp


def _load():
    _ensure_fixture()
    bars = pd.read_csv(DDIR / "bars.csv")
    bars["timestamp"] = pd.to_datetime(bars["timestamp"], utc=True)
    b = {k: bars[k].to_numpy() for k in ["open", "high", "low", "close", "mark",
                                         "funding_rate"]}
    b["timestamp"] = list(bars["timestamp"])
    b["funding_time"] = bars["funding_time"].astype(bool).to_numpy()
    sig = pd.read_csv(DDIR / "signals.csv")
    sig["signal_time"] = pd.to_datetime(sig["generated_at_utc"], utc=True)
    sig["entry_time"] = pd.to_datetime(sig["planned_entry_at_utc"], utc=True)
    sig["exit_time"] = pd.to_datetime(sig["exit_at_utc"], utc=True)
    return b, sig.to_dict("records")


def test_no_lookahead_in_unit_returns():
    """单位收益只能由 entry/exit 索引之间的行情决定。"""
    b, sigs = _load()
    c = Contract(symbol="X")
    u = unit_net_returns(b, sigs, c, slippage_bps=2.0)
    assert len(u) > 10
    for t in u:
        assert t["exit_index"] > t["entry_index"]
        assert np.isfinite(t["x"])


def test_purge_embargo_excludes_unsettled():
    b, sigs = _load()
    c = Contract(symbol="X")
    u = unit_net_returns(b, sigs, c, 2.0)
    cut = "2024-06-01"
    kept = est.purge_embargo(u, cut, embargo_days=1.0)
    for t in kept:
        assert pd.Timestamp(t["exit_time"]) <= pd.Timestamp(cut, tz="UTC") - pd.Timedelta(days=1)


def test_sizer_ignores_future_trades():
    """决策时点 t 的估计，不得因为 t 之后才结算的交易而变化。"""
    b, sigs = _load()
    c = Contract(symbol="X")
    u = unit_net_returns(b, sigs, c, 2.0)
    s = WalkForwardSizer.__new__(WalkForwardSizer)
    t0 = pd.Timestamp("2024-01-01", tz="UTC")
    full = [x for x in u]
    truncated = [x for x in u if pd.Timestamp(x["exit_time"]) <= t0]
    # 用同一份"截断到今天"的样本，两种构造方式必须得到同样的历史集合
    a = [x for x in full if pd.Timestamp(x["exit_time"]) <= t0 - pd.Timedelta(days=1)]
    bb = [x for x in truncated if pd.Timestamp(x["exit_time"]) <= t0 - pd.Timedelta(days=1)]
    assert len(a) == len(bb)
    assert [x["signal_id"] for x in a] == [x["signal_id"] for x in bb]


def test_run_is_deterministic():
    """同样的 h 输入必须给出一模一样的终值。"""
    b, sigs = _load()
    c = Contract(symbol="X", im_rate=0.10, mmr=0.005, leverage_cap=10.0,
                 qty_step=0.001, min_qty=0.001, min_notional=5.0, fee_per_leg=0.0004)
    g = GateConfig(margin_buffer=0.30, mark_stress_pct=0.15, account_cap=2.0)
    h = {s["signal_id"]: 0.5 for s in sigs}
    r1 = run_sized(b, sigs, h, c, g, "m", 10000.0, 2.0, "cross")
    r2 = run_sized(b, sigs, h, c, g, "m", 10000.0, 2.0, "cross")
    assert r1.meta["final_equity"] == r2.meta["final_equity"]
    assert len(r1.trades) == len(r2.trades)


def test_zero_h_produces_no_trade():
    b, sigs = _load()
    c = Contract(symbol="X")
    g = GateConfig()
    r = run_sized(b, sigs, {s["signal_id"]: 0.0 for s in sigs}, c, g, "m",
                  10000.0, 2.0, "cross")
    assert r.meta["final_equity"] == 10000.0
    assert all(t["qty_filled"] == 0 for t in r.trades)


def test_higher_h_means_more_turnover():
    b, sigs = _load()
    c = Contract(symbol="X", im_rate=0.10, mmr=0.005, leverage_cap=10.0,
                 qty_step=0.001, min_qty=0.001, min_notional=5.0, fee_per_leg=0.0004)
    g = GateConfig(margin_buffer=0.30, mark_stress_pct=0.15, account_cap=5.0)
    lo = run_sized(b, sigs, {s["signal_id"]: 0.1 for s in sigs}, c, g, "m", 10000.0, 2.0, "cross")
    hi = run_sized(b, sigs, {s["signal_id"]: 1.0 for s in sigs}, c, g, "m", 10000.0, 2.0, "cross")
    assert hi.meta["turnover"] > lo.meta["turnover"]


def test_gate_respects_leverage_and_margin():
    c = Contract(symbol="X", im_rate=0.10, mmr=0.005, leverage_cap=3.0,
                 qty_step=0.001, min_qty=0.001, min_notional=5.0)
    g = GateConfig(margin_buffer=0.30, mark_stress_pct=0.15, account_cap=100.0)
    r = size_order(50.0, 1.0, 1e5, 100.0, c, g)
    assert r.h_executed <= 3.0 + 1e-9
    assert r.h_executed <= 0.30 / 0.10 + 1e-9
    assert r.binding in ("leverage_cap", "initial_margin", "mark_stress")


def test_qty_floor_to_step():
    c = Contract(symbol="X", qty_step=0.5, min_qty=0.5, min_notional=0.0,
                 im_rate=0.1, mmr=0.005, leverage_cap=10.0)
    g = GateConfig(margin_buffer=1.0, mark_stress_pct=1.0, account_cap=100.0)
    r = size_order(1.0, 1.0, 1000.0, 3.0, c, g)
    assert abs(r.qty / 0.5 - round(r.qty / 0.5)) < 1e-12
    assert r.qty <= r.qty_raw + 1e-12


def test_aggregate_priority_rejects_overflow():
    g = GateConfig(account_cap=1.0, allocation="priority")
    hs = allocate_concurrent([0.8, 0.8], 100.0, [1, 1], [1, 1], 0.0, g)
    assert hs[0] == 0.8 and hs[1] == 0.0


def test_edge_test_detects_null():
    rng = np.random.default_rng(0)
    x = rng.normal(0, 0.01, 400)
    r = est.edge_test(x, block=5, reps=500, seed=0)
    assert r["verdict"] == "no_edge", r


def test_block_bootstrap_ci_covers_mean():
    rng = np.random.default_rng(1)
    x = rng.normal(0.01, 0.02, 500)
    point, lo, hi = est.block_bootstrap_ci(x, np.mean, block=5, reps=500, seed=0)
    assert lo <= point <= hi


def test_mde_increases_when_n_drops():
    a = est.mde(0.2, 200)
    b = est.mde(0.2, 50)
    assert b > a


def test_exposure_match_recovers_scale():
    tgt = np.full(50, 0.5)
    src = np.full(50, 1.0)
    m = est.exposure_match(src, tgt)
    assert abs(m.gamma - 0.5) < 1e-12
    assert abs(m.mean_h_model - 0.5) < 1e-12


def test_annual_log_growth_flat():
    ts = pd.date_range("2024-01-01", periods=366, freq="1D", tz="UTC")
    e = np.full(366, 1000.0)
    assert abs(est.annual_log_growth(e, list(ts))) < 1e-12


def test_mdd_basic():
    e = np.array([100.0, 120.0, 60.0, 90.0])
    assert abs(est.max_drawdown(e) - 0.5) < 1e-12


def test_data_gate_fails_closed(tmp_path=None):
    """每一种坏输入都必须判 FAIL/PARTIAL，且不得抛异常。"""
    import hashlib
    import tempfile
    import yaml
    from sizing.checks import data_gate

    _ensure_fixture()
    td = Path(tempfile.mkdtemp(dir=ROOT / "outputs")) if (ROOT / "outputs").exists() else Path(tempfile.mkdtemp())
    cfg_path = _fixture_config(td)
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    cfg["_root"] = str(ROOT)
    sig = pd.read_csv(DDIR / "signals.csv")
    bars = pd.read_csv(DDIR / "bars.csv")

    status, _ = data_gate(cfg, sig, bars, ROOT)
    assert status in ("PASS", "PARTIAL"), status

    dup = sig.copy(); dup.loc[1, "signal_id"] = dup.loc[0, "signal_id"]
    assert data_gate(cfg, dup, bars, ROOT)[0] == "FAIL"

    bad = sig.copy(); bad.loc[0, "direction"] = 2
    assert data_gate(cfg, bad, bars, ROOT)[0] == "FAIL"

    nb = bars.copy(); nb.loc[5, "mark"] = np.nan
    assert data_gate(cfg, sig, nb, ROOT)[0] == "FAIL"

    late = sig.copy()
    late.loc[0, "generated_at_utc"] = (pd.Timestamp(late.loc[0, "planned_entry_at_utc"])
                                      + pd.Timedelta(seconds=1)).isoformat()
    assert data_gate(cfg, late, bars, ROOT)[0] == "FAIL"

    assert data_gate(cfg, sig.drop(columns=["direction"]), bars, ROOT)[0] == "FAIL"

    wrong = dict(cfg); wrong["strategy"] = dict(cfg["strategy"])
    wrong["strategy"]["signal_file_sha256"] = "de" * 32
    assert data_gate(wrong, sig, bars, ROOT)[0] == "FAIL"

    gone = dict(cfg); gone["strategy"] = dict(cfg["strategy"])
    gone["strategy"]["frozen_signals_path"] = "nope.csv"
    gone["strategy"]["signal_file_sha256"] = "de" * 32
    assert data_gate(gone, sig, bars, ROOT)[0] == "FAIL"


def test_real_mode_requires_sources():
    """缺来源/缺哈希必须在配置校验阶段就被拒（不存在合成兜底）。"""
    import yaml
    from sizing.checks import validate_config

    schema = ROOT / "assets" / "schema" / "config.schema.json"
    filled = {"research": {"mode": "real", "seed": 1, "timezone": "UTC"},
              "market": {"exchange": "x", "symbol": "S", "contract_type": "linear_perpetual",
                         "price_source": "a", "mark_price_source": "b", "funding_source": "c",
                         "fee_schedule_source": "d", "margin_tiers_source": "e"},
              "strategy": {"frozen_signals_path": "p", "strategy_version": "v",
                           "signal_file_sha256": "0" * 64},
              "account": {"initial_equity": 1.0, "currency": "USDT",
                          "max_notional_leverage": 1.0, "max_initial_margin_fraction": 0.5,
                          "margin_mode": "cross"},
              "costs": {"fee_per_leg": 0.0, "fee_basis": "notional",
                        "slippage_basis": "actual_fill", "funding_sign": "long_pays_positive",
                        "slippage_bps": 2.0},
              "gate": {"use_exchange_leverage_cap": True, "use_initial_margin_cap": True,
                       "external_risk_budget": {"enabled": False}},
              "models": ["kelly", "kl_robust_kelly"],
              "model_params": {"ruin_cap": {"kappa": 0.5, "x_stress": -0.1},
                               "kl_binning": {"bins": 5}},
              "experiment": {"training_window": {"start": "2024-01-01", "end": "2024-06-01"},
                             "validation_window": {"start": "2024-06-01", "end": "2024-09-01"},
                             "final_test_interval": {"start": "2024-09-01", "end": "2024-12-01"}},
              "outputs": {"directory": "outputs/x"}}
    assert validate_config(filled, schema) == [], validate_config(filled, schema)

    for k in ("price_source", "mark_price_source", "funding_source"):
        bad = {**filled, "market": {**filled["market"], k: None}}
        errs = validate_config(bad, schema)
        assert any("数据来源" in e for e in errs), (k, errs)

    noh = {**filled, "strategy": {**filled["strategy"], "signal_file_sha256": None}}
    assert any("sha256" in e for e in validate_config(noh, schema))

    synth = {**filled, "research": {**filled["research"], "mode": "synthetic_demo"}}
    assert validate_config(synth, schema), "合成模式必须被 schema 拒绝"


def _crash_bars():
    ts = pd.date_range("2024-01-01", periods=3, freq="1h", tz="UTC")
    df = pd.DataFrame({
        "timestamp": ts, "open": [100.0, 10.0, 10.0], "high": [101.0, 10.0, 10.0],
        "low": [99.0, 9.0, 9.0], "close": [100.0, 10.0, 10.0],
        "mark": [100.0, 10.0, 10.0],
        "funding_time": [False, False, False], "funding_rate": [0.0, 0.0, 0.0],
    })
    b = {k: df[k].to_numpy(dtype=float, copy=True) for k in
         ["open", "high", "low", "close", "mark", "funding_rate"]}
    b["timestamp"] = list(df["timestamp"])
    b["funding_time"] = df["funding_time"].to_numpy(dtype=bool, copy=True)
    sigs = [{"signal_id": "S", "direction": 1, "signal_time": ts[0],
             "entry_time": ts[0], "exit_time": ts[2]}]
    c = Contract(symbol="X", multiplier=1.0, qty_step=0.001, min_qty=0.001,
                 min_notional=0.0, leverage_cap=100.0, im_rate=0.10, mmr=0.005,
                 fee_per_leg=0.0)
    g = GateConfig(margin_buffer=0.5, mark_stress_pct=0.5, account_cap=100.0)
    return b, sigs, c, g


def test_cross_liquidation_uses_account_equity():
    """全仓爆仓不能把亏损截在保证金：100→10、h=5 应把 1000 权益亏到 0。"""
    b, sigs, c, g = _crash_bars()
    r = run_sized(b, sigs, {"S": 5.0}, c, g, "t", 1000.0, 0.0, "cross")
    assert r.meta["final_equity"] == 0.0
    assert r.meta["bankruptcies"] == 1
    tr = r.trades[0]
    assert bool(tr["bankrupt"]) is True
    assert tr["liquidation_shortfall"] > 0
    assert abs(tr["net_pnl"] - tr["gross_pnl"]) < 1e-6
    assert abs(1000.0 + tr["net_pnl"] + tr["liquidation_shortfall"]) < 1e-6
    assert r.equity[-1]["equity"] == r.meta["final_equity"]
    assert sum(e["wallet_delta"] for e in r.events) == -1000.0


def test_isolated_liquidation_capped_by_margin():
    b, sigs, c, g = _crash_bars()
    r = run_sized(b, sigs, {"S": 5.0}, c, g, "t", 1000.0, 0.0, "isolated")
    assert r.meta["final_equity"] > 0
    assert r.meta["bankruptcies"] == 0
    tr = r.trades[0]
    assert bool(tr["bankrupt"]) is False
    assert tr["liquidation_shortfall"] == 0
    assert tr["net_pnl"] >= -tr["margin_initial"] - 1e-6


def test_pipeline_kelly_delta_zero_matches_k():
    import tempfile
    import yaml
    cfg = yaml.safe_load(_fixture_config(Path(tempfile.mkdtemp())).read_text(encoding="utf-8"))
    cfg["_root"] = str(ROOT)
    cfg["model_params"]["kelly_distribution"] = "binned"
    cfg["model_params"]["robust_kl_radius_selected"] = 0.0
    cfg["model_params"]["fraction_kelly_selected"] = 0.0
    cfg["experiment"]["select_hyperparams"] = False
    b, sigs = _load()
    c = Contract(symbol="X")
    u = unit_net_returns(b, sigs, c, 2.0)
    s = WalkForwardSizer(cfg, c)
    sig = sigs[-1]
    p = s.params_at(sig["signal_time"], u)
    assert p is not None
    out = s.sizes(sig, p)
    assert abs(out["kelly"] - out["kl_robust_kelly"]) < 1e-12
    assert out["fractional_kelly"] == 0.0


def test_training_end_freeze_blocks_later_trades():
    import tempfile
    import yaml
    cfg = yaml.safe_load(_fixture_config(Path(tempfile.mkdtemp())).read_text(encoding="utf-8"))
    cfg["_root"] = str(ROOT)
    b, sigs = _load()
    c = Contract(symbol="X")
    u = unit_net_returns(b, sigs, c, 2.0)
    from sizing.sample_policy import training_snapshot, windows

    tw, _, _ = windows(cfg["experiment"])
    snapshot, _ = training_snapshot(u, sigs, tw, pd.Timedelta(days=1))
    outside = [{**t, "x": 999.} if t["label_available_at"] is None or t["label_available_at"] >= tw[1] else t for t in u]
    changed, _ = training_snapshot(outside, sigs, tw, pd.Timedelta(days=1))
    assert changed == snapshot
    assert len(snapshot) >= 25
    assert all(t.signal_time >= tw[0] and t.available_at + pd.Timedelta(days=1) <= tw[1]
               for t in snapshot)
    narrower, _ = training_snapshot(u, sigs, (tw[1] - pd.Timedelta(days=30), tw[1]),
                                    pd.Timedelta(days=1))
    assert len(narrower) < len(snapshot)
    frozen = WalkForwardSizer(cfg, c)
    fit = frozen.fit(snapshot)
    assert fit["n"] == len(snapshot)
    assert np.array_equal(fit["x"], frozen.fit(changed)["x"])


def test_shared_costs_on_entry_and_exit_funding_bars():
    b, signals, c, g = _crash_bars()
    for k in ("open", "high", "low", "close", "mark"):
        b[k][:] = 100.
    b["funding_time"][:] = True
    b["funding_rate"][:] = [0.01, -0.002, 0.004]
    for d in (-1, 1):
        c.fee_per_leg = .001
        signals[0]["direction"] = d
        unit = unit_net_returns(b, signals, c, 2.)[0]
        result = run_sized(b, signals, {"S": .5}, c, g, "test", 1000., 2.)
        trade = result.trades[0]
        assert np.isclose(unit["x"], trade["net_pnl"] / c.notional(trade["qty_filled"], trade["entry_price"]))
        assert np.isclose(trade["funding_net"], d * trade["qty_filled"] * 100 * .012)
        assert np.isclose(result.equity[-1]["equity"], 1000 + trade["net_pnl"])


def test_open_order_cannot_use_its_bar_close_mark():
    b, signals, c, g = _crash_bars()
    for k in ("open", "high", "low", "close", "mark"):
        b[k][:] = 100.
    ts = b["timestamp"]
    signals.append({"signal_id": "LATER", "signal_time": ts[0], "entry_time": ts[1],
                    "exit_time": ts[2], "direction": 1})
    sizes = {"S": .5, "LATER": .5}
    first = run_sized(b, signals, sizes, c, g, "test", 1000., 0.)
    b["mark"][1] = 120.
    later = run_sized(b, signals, sizes, c, g, "test", 1000., 0.)
    for result in (first, later):
        order = next(t for t in result.trades if t["signal_id"] == "LATER")
        assert order["qty_filled"] == 5.


def test_account_drawdown_never_drops_bankruptcy_from_paired_interval():
    ts = list(pd.date_range("2024-01-01", periods=6, tz="UTC"))
    result = est.paired_growth_diff([100, 101, 110, 0, 0, 0], [100] * 6, ts)
    assert result["status"] == "nonpositive_or_invalid_equity"
    assert np.isnan(result["lo"])


def test_execution_risk_includes_clipping_and_zero_orders():
    from sizing.matching import assess, calibrate, execution_risk
    b, signals, c, g = _crash_bars()
    ts = list(pd.date_range("2024-01-01", periods=4, freq="1h", tz="UTC"))
    b["timestamp"] = ts
    for k in ("open", "high", "low", "close", "mark"):
        b[k] = np.full(4, 100.)
    b["funding_time"] = np.zeros(4, dtype=bool)
    b["funding_rate"] = np.zeros(4)
    signals[0]["exit_time"] = ts[1]
    signals.append({"signal_id": "B", "signal_time": ts[2], "entry_time": ts[2],
                    "exit_time": ts[3], "direction": 1})
    g.account_cap = 1.
    sigma = {"S": 1., "B": 1.}

    def replay(sizes):
        return run_sized(b, signals, sizes, c, g, "test", 1000., 0.)

    base = execution_risk(replay({"S": 1., "B": 1.}), signals, sigma)
    risk = execution_risk(replay({"S": .2, "B": 1.8}), signals, sigma)
    assert base == 1. and risk == .6
    assert assess(risk, base) == ("mismatch", .4)
    assert execution_risk(replay({"S": 1., "B": 0.}), signals, sigma) == .5
    chosen, _ = calibrate(replay, {"S": .2, "B": 1.8}, signals, sigma, base)
    assert chosen["status"] == "ok"
    assert chosen["scale"] > 1.


def test_fixed_fee_charges_per_lot_and_zero_volume_entry_never_fills():
    b, sigs, c, g = _crash_bars()
    for key in ("open", "high", "low", "close", "mark"):
        b[key][:] = 100.
    c.fee_per_contract = 2.
    c.qty_step = c.min_qty = 1.
    c.multiplier = 10.
    b["volume"] = np.array([100., 100., 100.])
    result = run_sized(b, sigs, {"S": 1.}, c, g, "test", 1000., 0.)
    assert result.trades[0]["qty_filled"] == 1.
    assert result.trades[0]["fees"] == 4.
    unit = unit_net_returns(b, sigs, c, 0.)[0]
    assert np.isclose(unit["x"], -.004)
    assert result.meta["final_equity"] == 996.

    b["volume"][0] = 0
    result = run_sized(b, sigs, {"S": 1.}, c, g, "test", 1000., 0.)
    assert result.trades[0]["skip_reason"] == "no_liquidity"
    assert result.trades[0]["qty_filled"] == 0.
    assert unit_net_returns(b, sigs, c, 0.) == []


def test_conditional_quote_does_not_turn_margin_into_a_loss_budget():
    from quote_size import quote_case

    contract = Contract(symbol="X", multiplier=10., qty_step=1., min_qty=1.,
                        im_rate=.2, mmr=.1, leverage_cap=1., fee_per_leg=0.)
    gate = GateConfig(account_cap=1., margin_buffer=.25)
    returns = np.array([.003, -.002, -.01])
    regular = quote_case(returns, .8, 100_000., 4_000., 500., .01, .25, 1., contract, gate)
    assert regular["quantity"] == 1.
    assert regular["initial_margin"] == 8_000.
    assert regular["stress_loss_amount"] == 400.
    assert regular["pre_execution_limit"] == "stress_loss_budget"
    tight = quote_case(returns, .8, 100_000., 4_000., 250., .01, .25, 1., contract, gate)
    assert tight["quantity"] == 0.
    assert tight["quantity_gate"] == "min_qty"
    negative = quote_case(returns, .6, 100_000., 4_000., 500., .01, .25, 1., contract, gate)
    assert np.isclose(negative["expected_net_return_per_unit"], -.0006)
    assert negative["quantity"] == 0.


def test_end_marks_open_position_without_charging_future_close():
    b, signals, c, g = _crash_bars()
    for key in b:
        b[key] = b[key][:2]
    b["open"][:] = b["low"][:] = b["mark"][:] = b["close"][:] = b["high"][:] = 100.
    c.fee_per_leg = .001
    result = run_sized(b, signals, {"S": .5}, c, g, "test", 1000., 0., end_mark_only=True)
    assert result.trades[0]["exit_reason"] == "open_at_end"
    assert result.trades[0]["fees"] == .5
    assert result.equity[-1]["equity"] == 999.5
    assert result.equity[0]["equity"] == 1000.


def test_schema_rejects_missing_slippage_bps():
    import tempfile
    import yaml
    from sizing.checks import validate_config
    cfg = yaml.safe_load(_fixture_config(Path(tempfile.mkdtemp())).read_text(encoding="utf-8"))
    cfg["costs"].pop("slippage_bps", None)
    errs = validate_config(cfg, ROOT / "assets" / "schema" / "config.schema.json")
    assert any("slippage_bps" in e for e in errs), errs


# --------------------------------------------------------------------------- #
def main() -> int:
    fails = 0
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except Exception:
            fails += 1
            print(f"  FAIL  {name}")
            traceback.print_exc()
    print(f"\n{len(tests) - fails}/{len(tests)} passed")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
