"""rates_curve.py - one call: current curve status -> concrete trade expression.

Run:
    python3 rates_curve.py                    # live fetch, latest published date
    python3 rates_curve.py --no-fetch         # reuse the saved snapshot in data/
    python3 rates_curve.py --budget-yuan-bp 2000 --eps-net 1

What it produces, kept deliberately separate so none can impersonate another:

  static_shape   the whole fetched curve's own shape (levels, steps, turns, inversions)
  recent_change  the whole curve's move versus the previous published date
  trade_focus    a labelled narrow view around the contracts actually being considered
  expression     CTD-on-demand per contract, then 2/3-leg structures sized from it
  risks          per-structure residual risk with the source of each limitation

The report never states a forecast. Without a user view it lists conditional candidate
structures: "if you expect X, this structure expresses it, and here is what it costs".
`thresholds_are_triggers` is always false: the description thresholds in dense_curve are
declared description parameters, not validated signals.
"""
from __future__ import annotations

import argparse
import csv
import json
from datetime import date, datetime
from pathlib import Path

import ctd_on_demand as co
import dense_curve as dc
import fetch_rates as fr
from curve_tool import (
    BondTerms, PortfolioError, continuous_weights, position_pnl, solve_portfolio,
)

HERE = Path(__file__).resolve().parent
RAW = HERE / "raw"
DATA = HERE / "data"
SNAP = HERE / "snapshot"

DEFAULT_CONTRACTS = ("TS2612", "TF2612", "T2612", "TL2612")


# --------------------------------------------------------------------------- #
# snapshot loading
# --------------------------------------------------------------------------- #
def load_curve_csv(path: Path) -> tuple[list[float], list[float], dict]:
    """Read one normalised ChinaBond curve CSV into (tenors, yields, meta)."""
    rows = list(csv.DictReader(open(path, encoding="utf-8-sig")))
    if not rows:
        raise SystemExit(f"{path}: no curve rows")
    tenors = [float(r["tenor_year"]) for r in rows]
    yields = [float(r["yield_pct"]) for r in rows]
    meta = {
        "publish_date": rows[0].get("workTime"),
        "source": rows[0].get("source"),
        "local_recorded_at": rows[0].get("local_recorded_at"),
        "file": str(path),
    }
    return tenors, yields, meta


def curve_files() -> list[Path]:
    return sorted(DATA.glob("chinabond_treasury_curve_*.csv"))


# --------------------------------------------------------------------------- #
# expression: CTD -> structures
# --------------------------------------------------------------------------- #
def futures_specs(contracts) -> dict:
    """Contract specs. Round lot is 1 for all CFFEX treasury futures."""
    out = {}
    for c in contracts:
        product = c[:2] if c.startswith(("TS", "TF", "TL")) else c[:1]
        if product not in fr.PRODUCTS:
            raise SystemExit(f"unsupported product in contract {c}")
        out[c] = {
            "product": product,
            "face_value_cny": fr.PRODUCTS[product]["face_value_cny"],
            "multiplier": fr.PRODUCTS[product]["multiplier"],
            "deliverable": fr.PRODUCTS[product]["deliverable"],
        }
    return out


def collect_ctd(contracts, basket_rows, quotes, quote_date, delivery_dates,
                futures_prices, terms_by_code) -> dict:
    """Build the CTD selection for every requested contract from official inputs."""
    results = {}
    for contract in contracts:
        product = contract[:2] if contract.startswith(("TS", "TF", "TL")) else contract[:1]
        rows = [r for r in basket_rows if r["contract"] == contract]
        if not rows:
            results[contract] = {
                "status": "no_basket", "ctd": None, "ranked": [], "excluded": [],
                "coverage_note": f"no official deliverable basket present for {contract}",
                "ctd_is_full_basket_confirmed": False,
            }
            continue
        fp = futures_prices.get(contract)
        delivery = delivery_dates.get(contract)
        if fp is None or delivery is None:
            results[contract] = {
                "status": "missing_contract_inputs", "ctd": None, "ranked": [],
                "excluded": [], "full_basket_size": len(rows),
                "coverage_note": (f"futures price ({fp}) or delivery date ({delivery}) "
                                  "unavailable, so no IRR can be computed"),
                "ctd_is_full_basket_confirmed": False,
            }
            continue
        cand = co.candidate_rows(rows, quotes, terms_by_code, quote_date, delivery,
                                 contract, fp)
        res = co.select_ctd(cand, len(rows))
        res["candidates"] = cand
        if res["status"] == "ok" and res["ctd"].get("risk_available"):
            ctd = res["ctd"]
            res["futures_risk"] = co.futures_risk(
                co.build_terms(terms_by_code[ctd["bond_code"]]["terms"])[0],
                date.fromisoformat(ctd["quote_date"]), ctd["ytm_pct"], ctd["conversion_factor"], product,
                fr.PRODUCTS[product]["face_value_cny"])
        if res["status"] == "ok":
            res["futures_price"] = fp
            res["delivery_date"] = delivery.isoformat()
        results[contract] = res
    return results


def _usable_legs(ctd_results):
    """Contracts with a solved CTD and per-lot DV01, in increasing CTD maturity."""
    legs = []
    for contract, res in ctd_results.items():
        if res.get("status") != "ok":
            continue
        ctd, risk = res["ctd"], res.get("futures_risk")
        if risk is None:
            continue
        legs.append({
            "contract": contract,
            "product": risk["product"],
            "dv01_per_lot": risk["futures_dv01_per_lot_cny_per_bp"],
            "x": ctd["remaining_maturity_y"],   # risk coordinate = CTD remaining maturity
            "bond_code": ctd["bond_code"],
            "bond_name": ctd["bond_name"],
            "cf": ctd["conversion_factor"],
            "md": ctd["modified_duration"],
            "rem_y": ctd["remaining_maturity_y"],
            "futures_price": res["futures_price"],
            "delivery_date": res["delivery_date"],
        })
    return sorted(legs, key=lambda L: (L["x"], L["contract"]))


def standardised_ratios(legs) -> list[dict]:
    """Per-contract standardised risk ratios when the caller supplied no budget.

    No account capital, margin or lot count is invented: only the shape of the hedge is
    given, normalised to one unit of risk on the anchor leg.
    """
    if not legs:
        return []
    anchor = max(legs, key=lambda L: L["dv01_per_lot"])
    out = []
    for leg in legs:
        out.append({
            "contract": leg["contract"],
            "ctd_bond": leg["bond_code"],
            "ctd_remaining_maturity_y": round(leg["rem_y"], 4),
            "ctd_modified_duration": round(leg["md"], 4),
            "futures_dv01_per_lot": round(leg["dv01_per_lot"], 4),
            "relative_dv01_ratio": round(leg["dv01_per_lot"] / anchor["dv01_per_lot"], 6),
            "contracts_per_anchor_lot": round(anchor["dv01_per_lot"] / leg["dv01_per_lot"], 6),
            "note": "standardised ratio only; no budget, capital or lot count was supplied",
        })
    return out


def build_structures(legs, budget, eps_net, max_lots, eps_slope):
    """Signed DV01-neutral pairs / level+slope-neutral continuous butterflies."""
    from itertools import combinations
    out = []
    for n in (2, 3):
        for group in combinations(legs, n):
            ds = [g['dv01_per_lot'] for g in group]
            xs = [g['x'] for g in group]
            entry = {
                'id': '/'.join(g['contract'] for g in group),
                'kind': f'{n}leg',
                'legs': [{'contract': g['contract'], 'ctd_bond': g['bond_code'],
                          'ctd_remaining_maturity_y': g['rem_y'],
                          'ctd_modified_duration': g['md'], 'conversion_factor': g['cf'],
                          'futures_dv01_per_lot': g['dv01_per_lot'],
                          'risk_coordinate_y': g['x']} for g in group],
                'risk_coordinate_basis': 'actual CTD remaining maturity, not product name or duration',
                'direction_note': 'positive=long, negative=short; reverse every sign for inverse view',
            }
            try:
                if budget is None:
                    cont = continuous_weights(ds, xs, 1.0, direction=1)
                    entry['structure'] = 'standardised (gross DV01 = 1 yuan/bp; ratios only)'
                    entry['normalisation_yuan_per_bp'] = 1.0
                else:
                    if eps_net is None or max_lots is None:
                        raise PortfolioError('explicit eps_net and max_lots required with budget')
                    solved = solve_portfolio(ds, xs, budget, eps_net, max_lots,
                                             eps_slope=eps_slope, direction=1)
                    cont = solved['continuous']
                    it = solved['integer']
                    entry.update({
                        'structure': 'budgeted' if it['feasible'] else 'budgeted: infeasible',
                        'integer_feasible': it['feasible'], 'integer_lots': it['lots'],
                        'integer_net_dv01': it['net'], 'integer_slope': it['slope'],
                        'integer_gross_dv01': it['gross'], 'integer_reason': it['reason'],
                        'budget_yuan_per_bp': budget, 'eps_net': eps_net,
                        'eps_slope': eps_slope, 'max_lots': max_lots,
                        'solver_caveats': solved['caveats'],
                    })
                # Keep full precision. Rounding tiny signed lots can silently destroy neutrality.
                entry['continuous_lots'] = cont['lots']
                entry['signs'] = [1 if v > 0 else -1 if v < 0 else 0 for v in cont['lots']]
                entry['continuous_weights'] = cont['weight']
                entry['continuous_net_dv01'] = cont['net']
                entry['continuous_slope'] = cont['slope']
                entry['slope_neutral'] = cont['slope_neutral']
                entry['unit_slope_pnl_yuan_per_bp'] = cont['unit_slope_pnl']
                weights = (it['weight'] if budget is not None and it['feasible']
                           else cont['weight'] if budget is None else None)
                if weights is not None:
                    scenarios = {'parallel_yields_plus_10bp': [10.0] * n,
                                 'adverse_leg_yields': [10.0 if w > 0 else -10.0 for w in weights]}
                    if n == 3:
                        scenarios['belly_yield_minus_5bp_wings_fixed'] = [0.0, -5.0, 0.0]
                    entry['linear_stress_pnl_cny'] = {
                        key: -sum(w*d for w,d in zip(weights, shock))
                        for key,shock in scenarios.items()}
                    entry['stress_basis'] = ('normalised ratios, NOT an allocated position'
                                             if budget is None else 'feasible integer solution only')
            except PortfolioError as exc:
                entry['structure'] = f'not solvable: {exc}'
            entry['residual_risks'] = [
                'Only CTD-node level/slope exposures are controlled; intervening tenors and convexity remain.',
                'CTD switching, CF-fixed approximation, delivery option and basis moves can alter DV01.',
                'Quotes are observed at different times; model IRR is not an executable arbitrage return.',
                'Each leg requires a fresh bid/ask and executable liquidity check; fees/slippage unknown.',
            ]
            entry['execution_checks'] = {
                'trade_ready': False, 'initial_margin_cny': None, 'stress_margin_cny': None,
                'account_headroom_cny': None, 'margin_rate_current': None,
                'liquidity_verified': False, 'slippage_cny': None,
                'exit_rule': 'Recheck roll liquidity and delivery calendar before entry; close/roll before delivery exposure unless explicitly authorised. No automatic execution.',
                'margin_stress': 'Unquantified: current margin, available cash and limit-lock exit path are unknown.'}
            out.append(entry)
    return out


def conditional_readings(legs, tenors_a, yields_a, tenors_b, yields_b):
    """References use each structure's own CTD coordinates, never an unrelated region."""
    previous, current = dict(zip(tenors_a, yields_a)), dict(zip(tenors_b, yields_b))
    out = []
    for entry in build_structures(legs, None, None, None, None):
        if 'continuous_lots' not in entry:
            continue
        xs = [g['risk_coordinate_y'] for g in entry['legs']]
        pins = dc.boundary_report(tenors_b, xs)
        nodes = [p['used_node_y'] for p in pins]
        covered = all(tenors_b[0] <= x <= tenors_b[-1] for x in xs)
        available = covered and all(t in previous and t in current for t in nodes)
        moves = [dc._bp(previous[t], current[t]) for t in nodes] if available else None
        if entry['kind'] == '2leg':
            observed = moves[1] - moves[0] if moves else None
            metric = 'long-node yield minus short-node yield'
            canonical = 'steepener: long short-maturity leg / short long-maturity leg'
            inverse = 'flattener: short short-maturity leg / long long-maturity leg'
            condition = 'long-minus-short yield spread widens'
            reverse_condition = 'long-minus-short yield spread narrows'
        else:
            alpha = (xs[2]-xs[1])/(xs[2]-xs[0])
            observed = moves[1] - alpha*moves[0] - (1-alpha)*moves[2] if moves else None
            metric = f'belly yield minus maturity-weighted wings ({alpha:.6f}, {1-alpha:.6f})'
            canonical = 'butterfly: long both wings / short belly'
            inverse = 'reverse butterfly: short both wings / long belly'
            condition = 'belly yield rises relative to maturity-weighted wings (belly cheapens)'
            reverse_condition = 'belly yield falls relative to maturity-weighted wings (belly richens)'
        for direction, text, cond in ((1, canonical, condition), (-1, inverse, reverse_condition)):
            relation = ('relative-change scenario; recent move within descriptive tolerance'
                        if observed is None or abs(observed) <= dc.BP_TICK + 1e-12 else
                        'continuation of observed relative move' if observed*direction > 0 else
                        'reversal of observed relative move')
            out.append({
                'structure_id': entry['id'], 'kind': entry['kind'], 'direction': direction,
                'condition': cond, 'expresses': text, 'relation_to_recent_change': relation,
                'signed_lots_per_unit_gross_dv01': [direction*v for v in entry['continuous_lots']],
                'reference': {'metric': metric, 'observed_change_bp': observed,
                              'ctd_coordinate_nodes': pins, 'node_move_bp': moves,
                              'basis': 'official fitted curve node benchmark, NOT traded bond YTM'},
                'wrong_if': 'the relative move is opposite; basis, timing and CTD switching may dominate even if the curve view is right',
                'is_forecast': False,
            })
    return out


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Curve status -> trade expression in one call")
    ap.add_argument("--no-fetch", action="store_true",
                    help="reuse the saved curve CSVs instead of fetching")
    ap.add_argument("--contracts", default="auto", help="auto: highest official daily volume per product, or comma-separated actual months")
    ap.add_argument("--output-dir", required=True, type=Path, help="writable run directory; never the installed source directory")
    ap.add_argument("--input-dir", type=Path, help="saved run root with data/ and raw/ for --no-fetch")
    ap.add_argument("--contract-specs", type=Path, help="saved real PandaData get_future_detail response")
    ap.add_argument("--budget-yuan-bp", type=float, default=None)
    ap.add_argument("--eps-net", type=float, default=None)
    ap.add_argument("--eps-slope", type=float, default=None)
    ap.add_argument("--max-lots", type=int, default=None)
    ap.add_argument("--focus", default="",
                    help="trade-focus tenor range as lo,hi (e.g. 1.5,3.0)")
    args = ap.parse_args(argv)

    global RAW, DATA, SNAP
    root = args.output_dir.resolve()
    if root == HERE or HERE in root.parents and 'versions' in HERE.parts:
        ap.error("output must be outside installed source")
    if args.budget_yuan_bp is not None and (args.eps_net is None or args.max_lots is None):
        ap.error("budget requires explicit --eps-net and --max-lots; --eps-slope is optional")
    source = (args.input_dir or root).resolve()
    RAW = source / "raw" if args.no_fetch else root / "raw"
    DATA = source / "data" if args.no_fetch else root / "data"
    SNAP = root / "snapshot"
    for directory in (root / "raw", root / "data", SNAP):
        directory.mkdir(parents=True, exist_ok=True)

    provenance: dict = {"fetched_at": None, "fetched_at_local": None, "sources": {}}
    now_iso, now_local = fr.local_now()
    provenance["run_at"] = now_iso
    provenance["run_at_local"] = now_local

    # ---- curves ---------------------------------------------------------- #
    curves = {}
    if args.no_fetch:
        files = curve_files()
        if len(files) < 2:
            raise SystemExit("need at least two saved curve CSVs for a comparison")
        for path in files[-2:]:
            t, y, meta = load_curve_csv(path)
            curves[meta["publish_date"]] = {"tenors": t, "yields": y, "meta": meta}
        prev_date, latest_date = sorted(curves)[0], sorted(curves)[-1]
        provenance["sources"]["chinabond_curve"] = {
            "mode": "saved files", "note": "no network request in this run",
            "latest": curves[latest_date]["meta"], "comparison": curves[prev_date]["meta"]}
    else:
        latest = fr.resolve_latest_publish_date()
        if not latest.ok:
            raise SystemExit(f"latest curve unavailable: {latest['status']} "
                             f"{latest.get('error')}")
        latest_date = latest["publish_date"]
        fr.write_curve_files(latest, RAW, DATA)
        prev = fr.resolve_latest_publish_date(
            start=_previous_day(latest_date).isoformat())
        if not prev.ok:
            raise SystemExit(f"comparison curve unavailable: {prev['status']} "
                             f"{prev.get('error')}")
        prev_date = prev["publish_date"]
        fr.write_curve_files(prev, RAW, DATA)
        for res, name in ((latest, "latest"), (prev, "comparison")):
            curves[res["publish_date"]] = {
                "tenors": res["tenors"], "yields": res["yields_pct"], "meta": res}
        provenance["sources"]["chinabond_curve"] = {
            "mode": "live fetch",
            "latest": _curve_meta(latest),
            "comparison": _curve_meta(prev),
            "lookback_tried": latest.get("lookback_tried"),
        }
    if latest_date == prev_date:
        raise SystemExit(f"comparison date equals diagnosis date {latest_date}")

    lt, ly = curves[latest_date]["tenors"], curves[latest_date]["yields"]
    pt, py = curves[prev_date]["tenors"], curves[prev_date]["yields"]

    focus = None
    if args.focus.strip():
        lo, hi = (float(x) for x in args.focus.split(","))
        focus = (lo, hi)

    # ---- 1. static shape (whole curve) ----------------------------------- #
    facts = dc.dense_facts(lt, ly, focus_range=focus)
    full_range = (lt[0], lt[-1])
    shape = dc.describe_range(lt, ly, lt[0], lt[-1])
    segments = dc.curve_segments(lt, ly)
    sub_tol = dc.sub_tolerance_turns(lt, ly)
    inversions = dc.adjacent_inversions(lt, ly)

    # ---- 2. recent change (whole curve) ---------------------------------- #
    distributed_change = dc.full_curve_change(pt, py, lt, ly)
    change_rows = distributed_change["regions"]
    whole = dc.classified_change(
        dc._bp(py[0], ly[0]), dc._bp(py[-1], ly[-1]), 0.01)

    # ---- 3. contracts, CTD, expression ----------------------------------- #
    spec_path = args.contract_specs
    if spec_path is None and (HERE / "raw" / "pandadata_contract_detail_response.json").exists():
        spec_path = HERE / "raw" / "pandadata_contract_detail_response.json"
    prices, deliveries, price_meta = load_futures_prices(
        raw_dir=RAW, spec_path=spec_path, fetch=not args.no_fetch)
    contracts = choose_contracts(price_meta.get("rows", []), args.contracts)
    provenance["sources"]["cffex_quotes"] = price_meta
    provenance["contract_selection"] = {"requested": args.contracts, "selected": contracts,
        "rule": "highest official daily volume by product, not a guarantee of current executable liquidity"}
    specs = futures_specs(contracts)
    basket_rows, quotes, terms_by_code = [], {}, {}
    if args.no_fetch:
        provenance["sources"]["cffex_basket"] = {"mode": "saved file"}
        provenance["sources"]["chinamoney_quotes"] = {"mode": "saved file"}
        basket_path = DATA / "cffex_deliverable_cf.csv"
        if basket_path.exists():
            for r in csv.DictReader(open(basket_path, encoding="utf-8-sig")):
                basket_rows.append({
                    "bond_fullname": r["bond_fullname"], "code_ib": r["code_ib"],
                    "basket_maturity_date": r.get("basket_maturity_date"),
                    "conversion_factor": float(r["conversion_factor"]),
                    "contract": r.get("contract"), "product": r.get("product")})
                provenance["sources"]["cffex_basket"].update(
                    source_url=fr.BASKET_URL, file=str(basket_path),
                    local_recorded_at=r.get("local_recorded_at"), publish_date=None)
        quote_files = sorted(DATA.glob("chinamoney_quotes_*.csv"))
        if quote_files:
            for r in csv.DictReader(open(quote_files[-1], encoding="utf-8-sig")):
                quotes[r["bond_code"]] = {
                    "clean_price": float(r["clean_price"]) if r["clean_price"] else None,
                    "ytm_pct": float(r["ytm_pct"]) if r["ytm_pct"] else None,
                    "quote_time": r.get("quote_time"),
                    "defined_code": None, "short_name": r.get("short_name")}
            provenance["sources"]["chinamoney_quotes"].update(
                file=str(quote_files[-1]), source_url=fr.QUOTE_URL,
                local_recorded_at=r.get("local_recorded_at"),
                note="file stamp is retrieval day, NOT a per-bond quotation date")
        term_files = sorted(DATA.glob("chinamoney_bond_terms_*.csv"))
        for r in csv.DictReader(open(term_files[-1], encoding="utf-8-sig")) if term_files else []:
            terms_by_code[r["bond_code"]] = {
                "status": r["status"], "error": r.get("error"), "terms": r}
        provenance["sources"]["chinamoney_detail"] = {
            "mode": "saved source terms", "file": str(term_files[-1]) if term_files else None,
            "source_url": fr.DETAIL_URL, "fetched_at": None,
            "note": "prior saved term records did not retain individual retrieval timestamps; unknown"}
    else:
        b = fr.fetch_basket()
        provenance["sources"]["cffex_basket"] = _simple_meta(b)
        if b.ok:
            basket_rows = b["rows"]
            fr.write_basket_file(b, RAW, DATA)
        q = fr.fetch_quotes(page_size=10000)
        provenance["sources"]["chinamoney_quotes"] = _simple_meta(q)
        quotes = q.get("quotes") or {}
        need = sorted({r["code_ib"] for r in basket_rows
                       if r["contract"] in contracts})
        for code in need:
            rec = quotes.get(code)
            if rec is None:
                terms_by_code[code] = {
                    "status": "empty",
                    "error": "no quote record, so no defined code to look terms up by",
                    "terms": None}
                continue
            t = fr.fetch_bond_terms(rec.get("defined_code"))
            terms_by_code[code] = {
                "status": t["status"], "error": t.get("error"), "terms": t.get("terms"),
                "fetched_at": t.get("fetched_at"), "raw_json": t.get("raw_json")}
        stamp = datetime.now().strftime("%Y%m%d")
        if q.ok:
            fr.write_quote_files(q, terms_by_code, RAW, DATA, stamp)
        provenance["sources"]["chinamoney_detail"] = {
            "mode": "live fetch", "bonds_requested": len(need),
            "bonds_ok": sum(1 for v in terms_by_code.values() if v["status"] == "ok")}

    dates = price_meta.get("publish_date")
    quote_date = date.fromisoformat(dates) if dates else None

    ctd_results = collect_ctd(contracts, basket_rows, quotes, quote_date,
                              deliveries, prices, terms_by_code)
    legs = _usable_legs(ctd_results)

    structures = build_structures(legs, args.budget_yuan_bp, args.eps_net,
                                  args.max_lots, args.eps_slope)
    ratios = standardised_ratios(legs) if args.budget_yuan_bp is None else []
    readings = conditional_readings(legs, pt, py, lt, ly)

    # ---- assemble -------------------------------------------------------- #
    quote_times = sorted({v["quote_time"] for v in quotes.values() if v.get("quote_time")})
    payload = {
        "schema": "rates_curve/2",
        "run_mode": "saved-real-snapshot-replay" if args.no_fetch else "live-on-demand",
        "budget_yuan_per_bp": args.budget_yuan_bp,
        "curve_samples": {"tenors_y": lt, "latest_yield_pct": ly, "previous_yield_pct": py},
        "diagnosis_date": latest_date,
        "comparison_date": prev_date,
        "provenance": provenance,
        "snapshot_freshness": {
            "curve_publish_date": latest_date,
            "curve_quote_time": None,
            "curve_quote_time_note": ("ChinaBond publishes a daily fitted curve and exposes "
                                      "no intraday quote instant; this is not a real-time feed"),
            "futures_price_date": price_meta.get("publish_date"),
            "bond_quote_times_are_mixed": len(quote_times) > 1,
            "bond_quote_time_min": quote_times[0] if quote_times else None,
            "bond_quote_time_max": quote_times[-1] if quote_times else None,
            "bond_quote_time_count": len(quote_times),
            "strictly_simultaneous": False,
            "note": ("each bond keeps its own showDate; the curve, the futures close and "
                     "the bond quotes are three different observation moments and are "
                     "never presented as one synchronised tick"),
        },
        "static_shape_full_curve": {
            "scope": "the complete fetched tenor range",
            "facts": facts,
            "labels": shape,
            "segments": segments,
            "sub_tolerance_reversals": dc.summarise_sub_tolerance(sub_tol),
            "sub_tolerance_detail": sub_tol,
            "adjacent_inversions": inversions,
            "thresholds": {
                "amp_tol_bp": dc.AMP_TOL_BP,
                "bp_tick": dc.BP_TICK,
                "min_region_width_y": dc.MIN_REGION_WIDTH_Y,
                "note": ("declared description thresholds chosen so sub-tick noise is not "
                         "called a turn; they are not statistically validated and not "
                         "trading triggers"),
            },
        },
        "recent_change_full_curve": {
            "from_date": prev_date,
            "to_date": latest_date,
            "all_node_change": distributed_change,
            "whole_curve_endpoint_move": whole,
            "whole_curve_endpoint_note": ("endpoint moves span the full fetched range; each "
                                          "region below is local to its own tenors"),
            "regions": change_rows,
            "eps_bp_used": 0.01,
        },
        "ctd_selection": ctd_results,
        "contract_risk": _contract_risk_rows(ctd_results, specs),
        "standardised_ratios": ratios,
        "structures": structures,
        "conditional_readings": readings,
        "thresholds_are_triggers": False,
        "not_a_forecast": ("no view was supplied, so only conditional structures and "
                          "standardised ratios are reported"),
    }

    (SNAP / f"rates_curve_{latest_date}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    write_report(payload, SNAP / f"rates_curve_{latest_date}.md")
    write_curve_svg(payload, SNAP / f"rates_curve_{latest_date}.svg")
    write_tables(payload, SNAP, latest_date)
    print(f"diagnosis {latest_date} vs {prev_date}: "
          f"{len(lt)} nodes, {len(legs)} contracts with CTD, "
          f"{len(structures)} structures")
    print(f"wrote {SNAP / f'rates_curve_{latest_date}.json'}")
    return 0


def _previous_day(iso: str) -> date:
    from datetime import timedelta
    return date.fromisoformat(iso) - timedelta(days=1)


def _curve_meta(res) -> dict:
    return {"publish_date": res["publish_date"], "tenor_count": res["tenor_count"],
            "fetched_at": res["fetched_at"], "fetched_at_local": res["fetched_at_local"],
            "quote_time": res.get("quote_time"),
            "quote_time_note": res.get("quote_time_note")}


def _simple_meta(res) -> dict:
    source_urls = {"cffex_basket": fr.BASKET_URL, "chinamoney_quotes": fr.QUOTE_URL,
                   "chinamoney_detail": fr.DETAIL_URL}
    return {"source_url": source_urls.get(res.get("source")),
            "response_encoding": res.get("response_encoding"),
            "status": res["status"], "publish_date": res.get("publish_date"),
            "quote_time": res.get("quote_time"),
            "quote_time_note": res.get("quote_time_note"),
            "fetched_at": res.get("fetched_at"), "error": res.get("error")}


def load_futures_prices(contracts=(), *, raw_dir=None, spec_path=None, fetch=True):
    """Latest official close, finite lookback; no silent stale-cache substitution."""
    raw_dir = Path(raw_dir or RAW)
    prices, deliveries = {}, {}
    if fetch:
        response = fr.fetch_futures_daily(contracts)
        meta = dict(response)
        text = meta.pop('raw_xml', None)
        if response.ok:
            path = raw_dir / f"cffex_rtj_{response['publish_date'].replace('-', '')}.xml"
            path.write_text(text, encoding='utf-8')
            meta['file'] = str(path)
        meta['mode'] = 'live official HTTP; no stale fallback'
        (raw_dir / 'cffex_latest_fetch.json').write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')
    else:
        files = sorted(raw_dir.glob('cffex_rtj_*.xml'))
        meta = {'mode': 'saved official daily XML; not refreshed', 'status': 'missing',
                'publish_date': None, 'rows': []}
        if files:
            try:
                meta.update(fr.parse_futures_daily(files[-1].read_text(encoding='utf-8'), contracts))
                meta.update(status='ok', file=str(files[-1]))
                saved = raw_dir / 'cffex_latest_fetch.json'
                if saved.exists():
                    provenance = json.loads(saved.read_text(encoding='utf-8'))
                    if provenance.get('publish_date') == meta['publish_date']:
                        for key in ('source_url', 'fetched_at', 'fetched_at_local', 'lookback_tried'):
                            meta[key] = provenance.get(key)
            except (ValueError, OSError) as exc:
                meta.update(status='fail', error=str(exc))
    prices = {r['contract']: r['close'] for r in meta.get('rows', [])}
    # Real frozen contract terms are a source, not a generated delivery-calendar guess.
    path = Path(spec_path) if spec_path else raw_dir / 'pandadata_contract_detail_response.json'
    if not path.exists():
        reference = HERE / 'reference' / 'pandadata_contract_detail_response.json'
        if reference.exists():
            path = reference
    if path.exists():
        doc = json.loads(path.read_text(encoding='utf-8'))
        for row in doc.get('result') or []:
            code = row.get('trading_code')
            if (not contracts or code in contracts) and row.get('start_delivery_date'):
                deliveries[code] = date.fromisoformat(row['start_delivery_date'])
        original = doc.get('raw_response') or doc.get('raw') or doc
        stamp = original.get('timestamp')
        if stamp is None:
            for value in doc.values():
                if isinstance(value, dict) and value.get('timestamp'):
                    stamp = value['timestamp']
                    break
        meta['contract_spec_source_time'] = (
            datetime.fromtimestamp(stamp / 1000).astimezone().isoformat() if stamp else None)
        meta['contract_spec_original_file'] = str(path)
        archive = raw_dir / 'pandadata_contract_detail_response.json'
        if fetch and archive.resolve() != path.resolve():
            archive.write_text(json.dumps(doc,ensure_ascii=False,indent=2),encoding='utf-8')
            path = archive
        meta['contract_spec_file'] = str(path)
        meta['contract_spec_source'] = 'PandaData get_future_detail saved response; not refreshed in this run'
        meta['delivery_date_rule'] = 'first delivery-window day, explicit assumption; no claim of conservatism'
    return prices, deliveries, meta


def choose_contracts(rows, requested):
    """Choose the highest observed-volume actual listed month per product, or explicit codes."""
    if requested != 'auto':
        return tuple(c.strip().upper() for c in requested.split(',') if c.strip())
    selected = []
    for product in ('TS', 'TF', 'T', 'TL'):
        group = [r for r in rows if r.get('product') == product]
        if group:
            selected.append(max(group, key=lambda r: (r.get('volume') or 0,
                                                      r.get('open_interest') or 0,
                                                      r['contract']))['contract'])
    return tuple(selected)


def _contract_risk_rows(ctd_results, specs) -> list[dict]:
    rows = []
    for contract, res in ctd_results.items():
        spec = specs[contract]
        base = {
            "contract": contract,
            "product": spec["product"],
            "face_value_cny": spec["face_value_cny"],
            "contract_multiplier": spec["multiplier"],
            "deliverable_rule": spec["deliverable"],
            "ctd_status": res.get("status"),
            "ctd_is_full_basket_confirmed": res.get("ctd_is_full_basket_confirmed"),
            "coverage_note": res.get("coverage_note"),
            "basket_size": res.get("full_basket_size"),
            "usable_candidates": res.get("usable_count"),
            "excluded": res.get("excluded"),
            "missing_quote_bonds": res.get("missing_quote_bonds"),
        }
        ctd = res.get("ctd")
        if not ctd:
            rows.append(base)
            continue
        risk = res.get("futures_risk") or {}
        base.update({
            "futures_price": res.get("futures_price"),
            "delivery_date": res.get("delivery_date"),
            "ctd_bond_code": ctd["bond_code"],
            "ctd_bond_name": ctd["bond_name"],
            "ctd_conversion_factor": ctd["conversion_factor"],
            "ctd_quote_time": ctd["quote_time"],
            "ctd_quote_date": ctd["quote_date"],
            "ctd_same_trade_date": ctd["same_trade_date"],
            "ctd_clean_price": ctd["clean_price"],
            "ctd_ytm_pct": ctd["ytm_pct"],
            "ctd_remaining_maturity_y": round(ctd["remaining_maturity_y"], 4),
            "ctd_modified_duration": ctd["modified_duration"],
            "ctd_risk_available": ctd.get("risk_available"),
            "ctd_risk_excluded_reason": ctd.get("risk_excluded_reason"),
            "ctd_dv01_per_100_face": risk.get("dv01_per_100_face"),
            "futures_dv01_per_lot_cny_per_bp": risk.get("futures_dv01_per_lot_cny_per_bp"),
            "ctd_irr_pct": ctd["irr"] * 100.0,
            "usable_candidates": res.get("usable_count"),
            "basket_size": res.get("full_basket_size"),
            "missing_quote_bonds": res.get("missing_quote_bonds"),
            "excluded": res.get("excluded"),
            "irr_conventions": res.get("irr_conventions"),
        })
        rows.append(base)
    return rows


def write_tables(payload, directory, stamp):
    """Small inspection tables, not a report engine or a history store."""
    rows = payload['contract_risk']
    keys = list(dict.fromkeys(k for row in rows for k in row))
    with (directory / f'contract_risk_{stamp}.csv').open('w', encoding='utf-8-sig', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=keys)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v
                             for k,v in row.items()})
    candidates = [r for result in payload['ctd_selection'].values() for r in result.get('candidates', [])]
    keys = ['contract','bond_code','bond_name','conversion_factor','quote_time','quote_date',
            'futures_price_date','same_trade_date','clean_price','ytm_pct','irr','is_ctd',
            'usable_for_ctd','risk_available','remaining_maturity_y','modified_duration',
            'dv01_per_100','excluded_reason','risk_excluded_reason']
    with (directory / f'ctd_candidates_{stamp}.csv').open('w', encoding='utf-8-sig', newline='') as fh:
        writer = csv.DictWriter(fh, fieldnames=keys, extrasaction='ignore')
        writer.writeheader()
        writer.writerows(candidates)
    (directory / f'structures_{stamp}.json').write_text(json.dumps({
        'structures':payload['structures'], 'conditional_readings':payload['conditional_readings']},
        ensure_ascii=False,indent=2),encoding='utf-8')


def write_report(payload: dict, path: Path):
    f = payload['static_shape_full_curve']; facts = f['facts']
    ch = payload['recent_change_full_curve']; allc = ch['all_node_change']
    lines = [f"# 国债曲线与条件结构｜{payload['diagnosis_date']}", '',
        ('**已保存真实快照回放（非最新行情）**' if payload['run_mode']=='saved-real-snapshot-replay' else '**本轮按需抓取；缺失字段不补齐**'), '',
        f"比较日 {payload['comparison_date']}。官方拟合YTM曲线不是逐券成交曲线；本报告不提供预测或交易指令。", '',
        '## 单日完整曲线',
        f"- {facts['n_nodes']}节点，{facts['tenor_min_y']:g}–{facts['tenor_max_y']:g}Y；主步长{facts['spacing']['dominant_step_y']:g}Y，实际有{facts['spacing']['distinct_steps']}种间距，斜率均按实际年距计算。",
        f"- 端到端静态利差{facts['span_bp']:+.2f}bp；标签：{', '.join(f['labels']['labels']) or '混合/无单一标签'}；合格拐点{f['labels']['n_turning_points']}个。",
        f"- 反转幅度容差{dc.AMP_TOL_BP:g}bp；低于容差反转{f['sub_tolerance_reversals']['count']}处；相邻节点下降{len(f['adjacent_inversions'])}处（逐点证据见JSON）。",
        '- 描述分辨率0.01bp，区间宽度门槛0.5Y只是展示规则，不是统计可靠性或交易触发证据。', '',
        '| 形态区段 | 幅度bp | bp/年 | 方向 |', '|---|---:|---:|---|']
    for r in f['segments']:
        lines.append(f"| {r['from_tenor_y']:g}–{r['to_tenor_y']:g}Y | {r['d_bp']:+.3f} | {r['slope_bp_per_y']:+.3f} | {r['direction']} |")
    lines += ['', '## 最近发布日变化（全节点，不以两端冒充全曲线）',
        f"- {allc['label']}：上移{allc['up_nodes']}、下移{allc['down_nodes']}、容差内{allc['within_tolerance_nodes']}节点。",
        f"- 最小{allc['min_move_bp']:+.3f}bp@{allc['min_move_at_y']:g}Y，最大{allc['max_move_bp']:+.3f}bp@{allc['max_move_at_y']:g}Y；期限加权平均{allc['tenor_weighted_mean_move_bp']:+.3f}bp。",
        f"- 两端摘要仅为：{ch['whole_curve_endpoint_move']['label']}；端点不变但内段有变：{allc['endpoints_unchanged_but_interior_moved']}。",
        '- 比较区段使用两日形态拐点、变动分布拐点及最大/最小变动点的并集；每段仍单列内部变动范围。', '',
        '| 区段Y | 短端bp | 长端bp | 内部最小/最大bp | 端点分类 | 宽度达描述门槛 |',
        '|---|---:|---:|---:|---|---|']
    for r in ch['regions']:
        lines.append(f"| {r['from_tenor_y']:g}–{r['to_tenor_y']:g} | {r['d_short_bp']:+.3f} | {r['d_long_bp']:+.3f} | {r['min_node_shift_bp']:+.3f}/{r['max_node_shift_bp']:+.3f} | {r['label']} | {'是' if r['width_sufficient'] else '否'} |")
    lines += ['', '## 实际月份合约与候选风险',
        '下表CTD列指本次可用同日期候选、各自报价时点及明确交割假设下的最高模型IRR；不是交易所确认CTD。', '',
        '| 合约 | 候选CTD | CF | 剩余Y | 修正久期 | DV01元/手/bp | 模型IRR% | 可用/篮子 |',
        '|---|---|---:|---:|---:|---:|---:|---|']
    def fmt(value, digits=4):
        return '未知' if value is None else f'{value:.{digits}f}'
    coverage_notes = []
    for r in payload['contract_risk']:
        lines.append(f"| {r['contract']} | {r.get('ctd_bond_code','未知')} | {fmt(r.get('ctd_conversion_factor'))} | {fmt(r.get('ctd_remaining_maturity_y'))} | {fmt(r.get('ctd_modified_duration'))} | {fmt(r.get('futures_dv01_per_lot_cny_per_bp'))} | {fmt(r.get('ctd_irr_pct'),3)} | {r.get('usable_candidates','未知')}/{r.get('basket_size','未知')} |")
        coverage_notes.append(f"- {r['contract']}：{r.get('coverage_note')}")
    lines += [''] + coverage_notes
    lines += ['', '公式：DV01每手 = 每100面值价格的一阶1bp差分 × (合约面值/100) ÷ 官方CF。TS面值200万元，其余100万元；产品名义期限不作为久期。',
        'IRR为简化、单期、ACT/365简单年化；净价加按核实付息表计算的AI，包含报价日后至交割日（含）期间票息且不再投资。交割日取真实规格中交割窗口首日，仅为假设，不宣称保守。实际交割择时、融资/融券及费用未验证。',
        '缺起息日/付息频率不猜；个券quote_time日期与期货收盘日不同的候选不计算当前可比IRR。各券即使同日也非同刻，仍不宣称严格全篮子确认。', '',
        '## 条件结构与签名配比']
    if payload['budget_yuan_per_bp'] is None:
        lines.append('未给预算：下列仅按总绝对DV01=1元/bp标准化的数学比例，正号为多、负号为空，不是实际配置手数。不计算资金或保证金占用。')
    else:
        lines.append(f"显式总绝对DV01上限{payload['budget_yuan_per_bp']:g}元/bp；整数路径严格保留给定容差和手数边界，无解不放宽。")
    for s in payload['structures']:
        lines += ['', f"### {s['id']}（{s['kind']}）", f"- {s['structure']}"]
        if 'continuous_lots' in s:
            lines.append('- 连续签名比例：' + ' / '.join(f'{v:+.9g}' for v in s['continuous_lots']))
        if 'integer_feasible' in s:
            lines.append(f"- 整数可行：{s['integer_feasible']}；签名手数：{s['integer_lots']}；净DV01={s['integer_net_dv01']}，斜率残差={s['integer_slope']}。")
            if s.get('integer_reason'):
                lines.append('- ' + s['integer_reason'])
        for reading in payload['conditional_readings']:
            if reading['structure_id'] == s['id']:
                ref = reading['reference']
                lines.append(f"- 若 {reading['condition']}：{reading['expresses']}；{reading['relation_to_recent_change']}。相应实际CTD坐标的曲线基准变动：{fmt(ref['observed_change_bp'],3)}bp（{ref['metric']}，最近官方节点、无插值）。")
        if 'linear_stress_pnl_cny' in s:
            lines.append(f"- 一阶压力（{s['stress_basis']}）：{json.dumps(s['linear_stress_pnl_cny'],ensure_ascii=False)} 元；不是收益预测。")
    if not payload['structures']:
        lines.append('缺至少两条可用风险腿，无可用结构；不以产品名义期限/默认CTD补齐。')
    lines += ['', '## 剩余风险及执行边界',
        '- 配平只作用于实际CTD节点的一阶平移/线性斜率；中间期限覆盖不纯、曲率高阶项、凸性仍在。三腿是中段相对加权两翼的蝶式，不是两腿陡平。',
        '- CTD切换、基差、交割期权、混合报价时刻及不同现金流约定会改变模型风险。当前IRR不是可执行套利回报。',
        '- 当前可执行买卖价、双腿/三腿滑点、交易成本、保证金率及保证金上调压力、账户可用资金均未知，trade_ready=false。日成交量仅用于透明选月，不证明当前可交易流动性。',
        '- 研究退出条件：入场前核实交割与移仓日历、两侧深度；若无明确交割授权，在交割敞口前平仓/移仓。涨跌停无法退出及保证金追加路径未获资金约束验证，不执行交易。', '',
        '## 数据时点与可复算资料']
    sf = payload['snapshot_freshness']
    lines += [f"- 中债发布日：{sf['curve_publish_date']}；无日内曲线报价时刻。",
              f"- 期货收盘业务日：{sf['futures_price_date']}；不是当前盘口。",
              f"- 全个券源报价时刻范围：{sf['bond_quote_time_min']} 至 {sf['bond_quote_time_max']}（含陈旧券，逐券筛除）。",
              '- strictly_simultaneous=false；来源抓取时刻、有限回溯失败和规格来源日期见JSON provenance。']
    for key,meta in payload['provenance']['sources'].items():
        lines.append(f"- {key}：{json.dumps(meta if key != 'cffex_quotes' else {k:v for k,v in meta.items() if k != 'rows'},ensure_ascii=False)}")
    stamp = payload['diagnosis_date']
    lines += ['', f"完整曲线图：`rates_curve_{stamp}.svg`；逐券IRR/排除原因：`ctd_candidates_{stamp}.csv`；合约风险：`contract_risk_{stamp}.csv`；完整精度结构：`structures_{stamp}.json`。"]
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')


def write_curve_svg(payload, path):
    """Full-range two-panel static SVG, embedded styling, no chart dependency."""
    from html import escape
    bg,surface,text,muted,border = '#0e1827','#1b293c','#ecf2fa','#acbcd0','#38485e'
    c1,c2,c3 = '#9bbff1','#c9b1ff','#79ded4'
    samples = payload['curve_samples']; ts = samples['tenors_y']
    ya,yb = samples['previous_yield_pct'],samples['latest_yield_pct']
    moves = payload['recent_change_full_curve']['all_node_change']['nodes']
    risk = [r for r in payload['contract_risk'] if r.get('ctd_ytm_pct') is not None]
    W,H,L,R = 1200,790,85,1160
    x=lambda t:L+(R-L)*(t-ts[0])/(ts[-1]-ts[0])
    values=ya+yb+[r['ctd_ytm_pct'] for r in risk]
    low,high=min(values),max(values); pad=max((high-low)*.08,.01); low-=pad; high+=pad
    y=lambda v:395-(v-low)/(high-low)*260
    dlow=min([n['d_bp'] for n in moves]+[0]); dhigh=max([n['d_bp'] for n in moves]+[0])
    pad=max((dhigh-dlow)*.1,.1); dlow-=pad; dhigh+=pad
    dy=lambda v:680-(v-dlow)/(dhigh-dlow)*200
    out=[f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
         '<style>text{font-family:system-ui,sans-serif;font-size:13px} .title{font-size:23px;font-weight:600}</style>',
         f'<rect width="{W}" height="{H}" fill="{bg}"/>',
         f'<rect x="30" y="95" width="1150" height="625" rx="12" fill="{surface}"/>',
         f'<text x="40" y="39" fill="{text}" class="title">国债完整拟合YTM曲线｜{payload["diagnosis_date"]} vs {payload["comparison_date"]}</text>',
         f'<text x="40" y="68" fill="{muted}">全范围 {ts[0]:g}–{ts[-1]:g}Y · {len(ts)}节点 · 实际期限比例 · CTD候选点为个券报价YTM（混合时刻）</text>']
    for i in range(6):
        val=low+(high-low)*i/5; yy=y(val)
        out += [f'<path d="M{L},{yy:.2f}H{R}" stroke="{border}"/>',f'<text x="35" y="{yy+4:.2f}" fill="{muted}">{val:.3f}%</text>']
        val=dlow+(dhigh-dlow)*i/5; yy=dy(val)
        out += [f'<path d="M{L},{yy:.2f}H{R}" stroke="{border}"/>',f'<text x="35" y="{yy+4:.2f}" fill="{muted}">{val:+.2f}</text>']
    for i in range(11):
        t=ts[0]+(ts[-1]-ts[0])*i/10; xx=x(t)
        out += [f'<path d="M{xx:.2f},135V395 M{xx:.2f},480V680" stroke="{border}" opacity=".65"/>',f'<text x="{xx:.2f}" y="705" text-anchor="middle" fill="{muted}">{t:g}Y</text>']
    for ys,color,label in ((ya,c2,payload['comparison_date']),(yb,c1,payload['diagnosis_date'])):
        points=' '.join(f'{x(t):.3f},{y(v):.3f}' for t,v in zip(ts,ys))
        out.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{points}"><title>{label}: official fitted curve</title></polyline>')
    points=' '.join(f'{x(n["tenor_y"]):.3f},{dy(n["d_bp"]):.3f}' for n in moves)
    out += [f'<path d="M{L},{dy(0):.2f}H{R}" stroke="{muted}" stroke-dasharray="4 4"/>',f'<polyline fill="none" stroke="{c3}" stroke-width="2" points="{points}"/>']
    for i,r in enumerate(risk):
        xx,yy=x(r['ctd_remaining_maturity_y']),y(r['ctd_ytm_pct'])
        title=escape(f"{r['contract']} / {r['ctd_bond_code']} remaining {r['ctd_remaining_maturity_y']:.4f}Y; quote {r['ctd_quote_time']}; YTM {r['ctd_ytm_pct']}%")
        out += [f'<path d="M{xx:.2f},135V395" stroke="{c3}" stroke-dasharray="3 5" opacity=".45"/>',f'<rect x="{xx-4:.2f}" y="{yy-4:.2f}" width="8" height="8" fill="{c3}"><title>{title}</title></rect>',f'<text x="{xx+7:.2f}" y="{117+i*17}" fill="{c3}">{r["contract"]}</text>']
    out += [f'<text x="90" y="435" fill="{c1}">━ {payload["diagnosis_date"]}</text>',f'<text x="280" y="435" fill="{c2}">━ {payload["comparison_date"]}</text>',f'<text x="480" y="435" fill="{c3}">■ 候选CTD逐券YTM（不是拟合曲线样本）</text>',f'<text x="90" y="465" fill="{text}">两日逐节点变化 / bp（非端点摘要）</text>',f'<text x="40" y="752" fill="{muted}">来源：中债、货币网、中金所。非同步行情；CF固定与CTD不切换下的一阶风险仅作条件研究。</text>','</svg>']
    path.write_text('\n'.join(out),encoding='utf-8')


if __name__ == "__main__":
    raise SystemExit(main())
