"""curve_tool - regular fixed-rate bullet bond pricing, AI, DV01, CF-conditioned futures DV01.

Model convention (THIS TOOL'S model, not a claim about every CN bond / ChinaBond / exchange formula):
  - Regular fixed-rate bullet: fixed annual coupon, face value 100, principal repaid at maturity.
  - Coupon frequency m in {1, 2} (annual / semi-annual); every coupon period is one regular step.
  - Settlement convention: issue_date <= settle < maturity_date. Settlement on or after maturity
    is rejected: the bond has matured and has no future cash flows.
  - Day count: ACT/ACT coupon-period fraction = actual days elapsed / actual days in that period.
  - Yield y is an annual nominal decimal compounded m times per year. 1bp = 0.0001.
  - dirty = sum_k CF_k * (1 + y/m) ** -(k - x)
        x = elapsed ACT/ACT fraction of the current coupon period, k = 1..N remaining periods.
  - AI = (coupon_rate / m) * 100 * x ;  clean = dirty - AI
  - DV01/100 = central 1bp difference of the clean price, reported as a POSITIVE sensitivity.
  - n lots long: dV ~= -n * DV01_per_contract * dy_bp   (linear local scenario only).

Schedule regularity is verified on exact calendar dates against ONE maturity anchor: each coupon
date must equal the maturity shifted back by a whole number of coupon steps, and the issue date
shifted forward by one step must land exactly on the first coupon date. Shifts are always computed
from the anchor, never iteratively, so month-end dates do not drift
(e.g. 2024-08-31 semi-annual yields 2025-08-31, not a drifting 2025-08-28).

Not supported, and rejected with BondError: zero-coupon, floating-rate, amortizing, short or long
first/last coupon (stub), irregular coupon spacing, frequencies other than 1 or 2, non-finite
inputs, and yields outside the model's valid compounding range.

Conversion factors are ALWAYS official published inputs. This tool never rebuilds or estimates CF.
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from datetime import date
from typing import Sequence

__all__ = [
    "BP", "BondError", "BondTerms", "FuturesDv01", "accrued_interest", "clean_price",
    "dirty_price", "dv01_per_100", "futures_dv01", "modified_duration", "position_pnl",
    "PortfolioError", "PORTFOLIO_LEG_COUNTS", "continuous_weights", "portfolio_scenario_pnl",
    "solve_portfolio",
]

BP = 1e-4


class BondError(ValueError):
    """Raised for unsupported terms, illegal dates, invalid frequency/yield or invalid CF."""


def _finite(name: str, value: object) -> float:
    """Coerce to float, rejecting bools, non-numbers and non-finite values (inf/nan)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BondError(f"{name} must be a real number; got {type(value).__name__}")
    v = float(value)
    if not math.isfinite(v):
        raise BondError(f"{name} must be finite; got {value!r}")
    return v


def _add_months(d: date, months: int) -> date:
    """Shift by whole months from `d`, clamping the day to the target month's length."""
    y, m0 = divmod(d.month - 1 + months, 12)
    y += d.year
    m = m0 + 1
    for day in (d.day, 30, 29, 28):
        try:
            return date(y, m, day)
        except ValueError:
            continue
    raise BondError(f"cannot shift {d} by {months} months")


@dataclass(frozen=True)
class BondTerms:
    """Fully explicit terms of one regular fixed-rate bullet bond."""

    issue_date: date
    maturity_date: date
    coupon_rate: float                          # annual decimal, e.g. 0.03
    freq: int = 1                               # 1 = annual, 2 = semi-annual
    coupon_dates: Sequence[date] | None = None  # optional explicit regular schedule, ending at maturity

    def __post_init__(self) -> None:
        if isinstance(self.freq, bool) or not isinstance(self.freq, int) or self.freq not in (1, 2):
            raise BondError(f"unsupported coupon frequency m={self.freq!r}; only integer 1 (annual) "
                            "or 2 (semi-annual)")
        cr = _finite("coupon_rate", self.coupon_rate)
        if not (0.0 < cr < 1.0):
            raise BondError(f"coupon_rate must be a decimal in (0,1); got {self.coupon_rate!r} "
                            "(zero-coupon and negative-coupon bonds are not supported)")
        if not isinstance(self.issue_date, date) or not isinstance(self.maturity_date, date):
            raise BondError("issue_date and maturity_date must be datetime.date instances")
        if self.maturity_date <= self.issue_date:
            raise BondError(f"maturity {self.maturity_date} must be after issue {self.issue_date}")

        step = 12 // self.freq
        mat = self.maturity_date
        on_grid = lambda d, k: d == _add_months(mat, -step * k)

        if self.coupon_dates is not None:
            ds = list(self.coupon_dates)
            if not ds:
                raise BondError("coupon_dates was provided but is empty")
            if any(not isinstance(d, date) for d in ds):
                raise BondError("coupon_dates must all be datetime.date instances")
            if ds[-1] != mat:
                raise BondError(f"last coupon date {ds[-1]} must equal maturity {mat}")
            if ds[0] <= self.issue_date:
                raise BondError(f"first coupon date {ds[0]} must be after issue {self.issue_date}")
            if any(b <= a for a, b in zip(ds, ds[1:])):
                raise BondError("coupon_dates must be strictly increasing")
            for k, d in enumerate(reversed(ds)):
                if not on_grid(d, k):
                    raise BondError(
                        f"coupon date {d} is not on the {step}-month grid anchored at maturity {mat} "
                        f"(expected {_add_months(mat, -step * k)}) -> irregular schedule not supported")
            sched = tuple(ds)
        else:
            built: list[date] = []
            k = 0
            while True:
                d = _add_months(mat, -step * k)
                if d <= self.issue_date and k > 0:
                    break
                built.append(d)
                k += 1
                if k > 600:
                    raise BondError("coupon schedule exceeds 600 periods; check issue/maturity dates")
            sched = tuple(reversed(built))

        implied_first = _add_months(self.issue_date, step)
        if implied_first != sched[0]:
            raise BondError(
                f"issue {self.issue_date} + {step} months = {implied_first}, but the first coupon date "
                f"is {sched[0]} -> short or long first coupon period (stub) is not supported")
        object.__setattr__(self, "_schedule", sched)

    @property
    def schedule(self) -> tuple[date, ...]:
        return self._schedule  # type: ignore[attr-defined]


def _period_bounds(terms: BondTerms, settle: date) -> tuple[date, date, int]:
    """Validate settlement, then return (current period start, its end, remaining periods)."""
    if not isinstance(settle, date):
        raise BondError("settle must be a datetime.date instance")
    if settle < terms.issue_date:
        raise BondError(f"settlement {settle} precedes issue date {terms.issue_date}")
    if settle >= terms.maturity_date:
        raise BondError(f"settlement {settle} must be strictly before maturity {terms.maturity_date}; "
                        "a matured bond has no future cash flows")
    sched = terms.schedule
    for idx, end in enumerate(sched):
        if end > settle:
            start = terms.issue_date if idx == 0 else sched[idx - 1]
            return start, end, len(sched) - idx
    raise BondError(f"no coupon period contains settlement {settle}")


def _future_cashflows(terms: BondTerms, settle: date) -> tuple[list[tuple[date, float]], float]:
    """Shared pricing entry point: validates settlement and returns (flows, elapsed fraction)."""
    start, end, n = _period_bounds(terms, settle)
    x = (settle - start).days / (end - start).days
    idx = terms.schedule.index(end)
    c = terms.coupon_rate / terms.freq * 100.0
    flows = [(terms.schedule[idx + j], c + (100.0 if j == n - 1 else 0.0)) for j in range(n)]
    return flows, x


def _check_y(y: float, m: int) -> float:
    yv = _finite("yield", y)
    if 1.0 + yv / m <= 0.0:
        raise BondError(f"yield {y!r} is outside this model's valid range for m={m}: "
                        "1 + y/m must be strictly positive")
    return yv


def accrued_interest(terms: BondTerms, settle: date) -> float:
    """AI per 100 face: coupon per period x elapsed ACT/ACT fraction of the current period."""
    start, end, _ = _period_bounds(terms, settle)
    x = (settle - start).days / (end - start).days
    return terms.coupon_rate / terms.freq * 100.0 * x


def dirty_price(terms: BondTerms, settle: date, y: float) -> float:
    yv = _check_y(y, terms.freq)
    flows, x = _future_cashflows(terms, settle)
    m = terms.freq
    return sum(cf * (1.0 + yv / m) ** -((k + 1) - x) for k, (_, cf) in enumerate(flows))


def clean_price(terms: BondTerms, settle: date, y: float) -> float:
    return dirty_price(terms, settle, y) - accrued_interest(terms, settle)


def dv01_per_100(terms: BondTerms, settle: date, y: float) -> float:
    """Central 1bp difference of the CLEAN price, per 100 face, as a positive sensitivity."""
    yv = _check_y(y, terms.freq)
    return (clean_price(terms, settle, yv - BP) - clean_price(terms, settle, yv + BP)) / 2.0


def modified_duration(terms: BondTerms, settle: date, y: float) -> float:
    """Analytic modified duration (years) consistent with this model's compounding."""
    yv = _check_y(y, terms.freq)
    flows, x = _future_cashflows(terms, settle)
    m = terms.freq
    p = dirty_price(terms, settle, yv)
    if p <= 0:
        raise BondError("non-positive dirty price; cannot compute modified duration")
    weighted = sum(cf * (1.0 + yv / m) ** -((k + 1) - x) * ((k + 1) - x) / m
                   for k, (_, cf) in enumerate(flows))
    return weighted / (p * (1.0 + yv / m))


@dataclass(frozen=True)
class FuturesDv01:
    per_contract: float   # 元/手/bp, positive sensitivity
    per_100: float        # 元 per 100 face /bp
    factor: float         # divisor actually applied (face_value/100, or price_multiplier)
    cf: float             # official conversion factor used
    basis: str            # "face_value" or "price_multiplier"


def futures_dv01(
    terms: BondTerms,
    settle: date,
    y: float,
    cf: float,
    *,
    face_value: float | None = None,
    price_multiplier: float | None = None,
) -> FuturesDv01:
    """Conditional per-lot futures DV01 in 元/手/bp (positive).

        D_fut = D_per100 * (face_value / 100) / CF
              = D_per100 * price_multiplier / CF      where price_multiplier = face_value / 100

    Supply exactly ONE of `face_value` (元 per lot) or `price_multiplier` (元 per futures price
    point). For CFFEX treasury futures, face_value = 2,000,000 (TS) and 1,000,000 (TF, T, TL),
    equivalently price_multiplier = 20,000 / 10,000. Never apply both divisions.

    The conversion factor must be the official exchange-published value; this tool never rebuilds
    or estimates it.

    Approximation basis: with the designated bond held fixed as CTD, its official CF held fixed,
    and short-run basis movement and delivery-option value ignored, the futures price responds as
    dF ~= dP_clean / CF. Hence a 1bp move in that bond's yield maps to a 1bp-equivalent move in F.
    This is a first-order conditional local sensitivity, not a verified CTD determination and not a
    guaranteed hedge ratio.
    """
    if cf is None:
        raise BondError("conversion factor is required; it must be an official published value, not None")
    cfv = _finite("conversion factor", cf)
    if not (cfv > 0.0):
        raise BondError(f"conversion factor must be strictly positive; got {cf!r}")
    if (face_value is None) == (price_multiplier is None):
        raise BondError("supply exactly one of face_value or price_multiplier")
    if face_value is not None:
        fv = _finite("face_value", face_value)
        if not (fv > 0.0):
            raise BondError(f"face_value must be strictly positive; got {face_value!r}")
        basis, divisor = "face_value", fv / 100.0
    else:
        pm = _finite("price_multiplier", price_multiplier)
        if not (pm > 0.0):
            raise BondError(f"price_multiplier must be strictly positive; got {price_multiplier!r}")
        basis, divisor = "price_multiplier", pm
    per100 = dv01_per_100(terms, settle, y)
    return FuturesDv01(per_contract=per100 * divisor / cfv, per_100=per100,
                       factor=divisor, cf=cfv, basis=basis)


def position_pnl(n_lots: float, dv01_per_contract: float, dy_bp: float) -> float:
    """Linear local scenario P&L (元) for n lots long: dV ~= -n * DV01_per_contract * dy_bp."""
    return -_finite("n_lots", n_lots) * _finite("dv01_per_contract", dv01_per_contract) \
        * _finite("dy_bp", dy_bp)

# --------------------------------------------------------------------------- #
# Section 2: two/three-leg curve portfolio solver (risk weight, not notional)
# --------------------------------------------------------------------------- #
#
# A leg is a futures contract with D_i = DV01 per lot (元/手/bp, > 0). Holding
# n_i lots (signed) gives risk weight w_i = n_i * D_i (元/bp):
#   net   = sum_i w_i           (元/bp, parallel DV01 residual)
#   slope = sum_i w_i * x_i     (元/bp * year, first-order linear slope residual)
#   gross = sum_i |w_i|         (元/bp, budget consumption)
# x_i are explicit strictly increasing one-dimensional risk-scenario coordinates
# in years; they are NOT contract notional maturities. For a scenario dy_i (bp)
# on leg i the linear P&L is PnL = -sum_i w_i * dy_i, so the unit slope shock
# dy_i = 1 bp/year * x_i gives PnL = -slope.
#
# These are first-order level and linear-slope constraints only. Nothing here
# is convexity-safe: second-order curvature risk is untouched.
#
# Directions are fixed, never optimised: [+, -] for two legs, [+, -, +] for
# three, both multiplied by `direction` (+1/-1) so the whole structure can be
# reversed for the opposite curve view. No general-purpose optimiser.

PORTFOLIO_LEG_COUNTS = (2, 3)

# Float slack used only to absorb representation error when testing a residual
# against a stated tolerance; it does not meaningfully widen a user tolerance.
_TOL = 1e-9

_SIGN_PATTERNS = {2: (1, -1), 3: (1, -1, 1)}


class PortfolioError(ValueError):
    """Raised for invalid leg risk, scenario coordinates, budget, tolerance or lot cap."""


def _num(name: str, value: object) -> float:
    """Coerce to finite float, raising PortfolioError for bools/non-numbers/inf/nan."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise PortfolioError(f"{name} must be a real number; got {type(value).__name__}")
    v = float(value)
    if not math.isfinite(v):
        raise PortfolioError(f"{name} must be finite; got {value!r}")
    return v


def _vector(name: str, values: object, length: int) -> tuple[float, ...]:
    """Coerce a length-`length` sequence of finite reals to a float tuple."""
    if isinstance(values, (str, bytes)) or not hasattr(values, "__len__"):
        raise PortfolioError(f"{name} must be a sequence of real numbers; got {type(values).__name__}")
    seq = tuple(values)
    if len(seq) != length:
        raise PortfolioError(f"{name} must have exactly {length} entries; got {len(seq)}")
    return tuple(_num(name, v) for v in seq)


def _check_dv01(dv01_per_contract: object) -> tuple[float, ...]:
    """Validate per-lot DV01: length 2 or 3, each strictly positive and finite."""
    if isinstance(dv01_per_contract, (str, bytes)) or not hasattr(dv01_per_contract, "__len__"):
        raise PortfolioError(
            "dv01_per_contract must be a sequence of per-lot DV01 values; "
            f"got {type(dv01_per_contract).__name__}"
        )
    n = len(tuple(dv01_per_contract))
    if n not in PORTFOLIO_LEG_COUNTS:
        raise PortfolioError(
            f"unsupported leg count {n}; only {PORTFOLIO_LEG_COUNTS} legs are supported"
        )
    d = _vector("dv01_per_contract", dv01_per_contract, n)
    for i, v in enumerate(d):
        if not (v > 0.0):
            raise PortfolioError(
                f"leg {i} DV01 must be strictly positive (元/手/bp); got {dv01_per_contract[i]!r}"
            )
    return d


def _check_x(x: object, length: int) -> tuple[float, ...]:
    """Validate scenario coordinates: finite, strictly increasing, no duplicates."""
    xs = _vector("x", x, length)
    for i in range(1, length):
        if not (xs[i] > xs[i - 1]):
            raise PortfolioError(
                "x must be strictly increasing risk-scenario coordinates (years) with no "
                f"duplicates; index {i} has {x[i]!r} <= {x[i - 1]!r}"
            )
    return xs


def _check_direction(direction: object) -> int:
    """`direction` must be exactly +1 (canonical leg order) or -1 (whole structure reversed)."""
    if isinstance(direction, bool) or not isinstance(direction, (int, float)):
        raise PortfolioError(f"direction must be +1 or -1; got {direction!r}")
    v = float(direction)
    if v not in (1.0, -1.0):
        raise PortfolioError(f"direction must be exactly +1 or -1; got {direction!r}")
    return int(v)


def _abs_lots_cap(budget: float, dv01: float, max_lots: int) -> int:
    """Largest |n| with |n| * dv01 <= budget, additionally capped by max_lots."""
    cap = min(max_lots, int(math.floor(budget / dv01)))
    while cap > 0 and cap * dv01 > budget:
        cap -= 1
    while cap < max_lots and (cap + 1) * dv01 <= budget:
        cap += 1
    return max(0, cap)


def _legs_dict(lots, dv01, x):
    """Per-leg plain dicts: signed lots, risk weight and that leg's unit slope shock."""
    return [
        {"index": i, "lots": lots[i], "dv01": dv01[i], "weight": lots[i] * dv01[i], "x": x[i]}
        for i in range(len(dv01))
    ]


def continuous_weights(dv01_per_contract, x, budget, direction=1):
    """Closed-form continuous-lot weights under first-order level and slope identities.

    Two legs:   w = d * [B/2, -B/2]
    Three legs: w = d * (B/2) * [(x3-x2)/(x3-x1), -1, (x2-x1)/(x3-x1)]
    n_i = w_i / D_i, with d = direction (+1 canonical order, -1 whole structure reversed).
    Three legs satisfy sum(w) = sum(w*x) = 0 and gross = B by construction; two legs
    satisfy only sum(w) = 0, leaving slope (B/2)(x1-x2), which is not forced to zero.
    """
    d = _check_dv01(dv01_per_contract)
    n = len(d)
    xs = _check_x(x, n)
    b = _num("budget", budget)
    if b < 0.0:
        raise PortfolioError(f"budget must be non-negative (元/bp); got {budget!r}")
    s = _check_direction(direction)
    half = 0.5 * b
    if n == 2:
        w = (half, -half)
    else:
        span = xs[2] - xs[0]
        w = (half * (xs[2] - xs[1]) / span, -half, half * (xs[1] - xs[0]) / span)
    w = tuple(s * wi for wi in w)
    lots = tuple(w[i] / d[i] for i in range(n))
    net = sum(w)
    slope = sum(wi * xi for wi, xi in zip(w, xs))
    scale = max((abs(wi) for wi in w), default=0.0) * max(abs(v) for v in xs)
    return {
        "direction": s,
        "legs": _legs_dict(lots, d, xs),
        "weight": list(w),
        "lots": list(lots),
        "net": net,
        "slope": slope,
        "gross": sum(abs(wi) for wi in w),
        "utilisation": (sum(abs(wi) for wi in w) / b if b > 0.0 else 0.0),
        "slope_neutral": abs(slope) <= _TOL * max(1.0, scale),
        "unit_slope_pnl": -slope,
    }


def portfolio_scenario_pnl(weights, dy_bp) -> float:
    """Linear scenario P&L (元) = -sum_i w_i * dy_i for risk weights w and shocks dy (bp)."""
    dy = _vector("dy_bp", dy_bp, len(tuple(weights)))
    return -sum(float(w) * d for w, d in zip(tuple(weights), dy))


def solve_portfolio(
    dv01_per_contract,
    x,
    budget,
    eps_net,
    max_lots,
    eps_slope=None,
    direction=1,
    scenarios=None,
):
    """Solve a fixed-direction 2/3-leg curve portfolio: continuous weights + bounded integers.

    Parameters
    ----------
    dv01_per_contract : sequence of float, length 2 or 3
        Per-lot DV01 D_i in 元/手/bp; strictly positive and finite.
    x : sequence of float, same length
        Explicit strictly increasing risk-scenario coordinates in years. Scenario
        coordinates, not notional contract maturities.
    budget : float
        Gross risk budget B (元/bp): hard cap sum_i |n_i * D_i| <= B.
    eps_net : float
        Non-negative tolerance on |net| = |sum_i n_i D_i| (元/bp).
    max_lots : int
        Positive integer cap on |n_i| per leg.
    eps_slope : float, optional
        Non-negative tolerance on |slope| = |sum_i n_i D_i x_i| (元/bp * year). When
        None the slope residual is unrestricted and a three-leg answer is then NOT
        guaranteed to be pure-curvature neutral.
    direction : int
        +1 for the canonical [+, -] / [+, -, +] leg order, -1 to reverse every leg.
    scenarios : dict[str, sequence of float], optional
        Named shock vectors dy_i (bp per leg); each yields PnL = -sum_i w_i dy_i in "pnl".

    Returns
    -------
    dict
        JSON-serialisable {"leg_count", "x", "dv01", "budget", "eps_net", "eps_slope",
        "max_lots", "direction", "continuous", "integer", "domain", "caveats", "pnl"}.
        ``integer`` carries the best bounded nonzero-lot solution ranked by maximal gross,
        then minimal |net|, then minimal |slope|, then deterministic lot order — or
        ``feasible: False`` with the exact enumerated domain and reason. Budget,
        tolerances and max_lots are never widened and zero-lot answers never returned.
    """
    d = _check_dv01(dv01_per_contract)
    n_legs = len(d)
    xs = _check_x(x, n_legs)
    b = _num("budget", budget)
    if b < 0.0:
        raise PortfolioError(f"budget must be non-negative (元/bp); got {budget!r}")
    eps_net_v = _num("eps_net", eps_net)
    if eps_net_v < 0.0:
        raise PortfolioError(f"eps_net must be non-negative; got {eps_net!r}")
    if isinstance(max_lots, bool) or not isinstance(max_lots, int):
        raise PortfolioError(f"max_lots must be a positive integer; got {max_lots!r}")
    if max_lots < 1:
        raise PortfolioError(f"max_lots must be a positive integer; got {max_lots!r}")
    m = max_lots
    eps_slope_v = None
    if eps_slope is not None:
        eps_slope_v = _num("eps_slope", eps_slope)
        if eps_slope_v < 0.0:
            raise PortfolioError(f"eps_slope must be non-negative; got {eps_slope!r}")
    slope_constrained = eps_slope_v is not None
    s = _check_direction(direction)

    pattern = tuple(s * g for g in _SIGN_PATTERNS[n_legs])
    caps = tuple(_abs_lots_cap(b, d[i], m) for i in range(n_legs))
    enumerated = 1
    for c in caps:
        enumerated *= c

    domain = {
        "leg_count": n_legs,
        "sign_pattern": list(pattern),
        "per_leg_max_abs_lots": list(caps),
        "max_lots": m,
        "budget": b,
        "eps_net": eps_net_v,
        "eps_slope": eps_slope_v,
        "combinations_enumerated": enumerated,
    }

    continuous = continuous_weights(d, xs, b, s)

    best = None
    best_key = None
    for magnitudes in itertools.product(*(range(1, c + 1) for c in caps)):
        lots = tuple(pattern[i] * magnitudes[i] for i in range(n_legs))
        weights = tuple(lots[i] * d[i] for i in range(n_legs))
        gross = sum(abs(w) for w in weights)
        if gross > b + _TOL:
            continue
        net = sum(weights)
        if abs(net) > eps_net_v + _TOL:
            continue
        slope = sum(weights[i] * xs[i] for i in range(n_legs))
        if slope_constrained and abs(slope) > eps_slope_v + _TOL:
            continue
        key = (-gross, abs(net), abs(slope), lots)
        if best_key is None or key < best_key:
            best_key = key
            best = (lots, weights, gross, net, slope)

    caveats = [
        "First-order level and linear-slope residuals only: convexity, basis and "
        "cheapest-to-deliver switch risk survive even when every residual is in tolerance.",
    ]
    tol_text = (
        f" and |slope| <= {eps_slope_v:g} 元/bp*year" if slope_constrained
        else " (slope unconstrained)"
    )

    if best is None:
        if all(c == 0 for c in caps):
            reason = (
                f"gross budget {b:g} 元/bp cannot fund one lot of any leg "
                f"(per-lot DV01 {list(d)}) with max_lots={m}"
            )
        else:
            reason = (
                f"no nonzero signed lot vector in the enumerated domain has gross <= {b:g} 元/bp "
                f"and |net| <= {eps_net_v:g} 元/bp{tol_text}; per-leg |lots| cap "
                f"{list(caps)} = min(max_lots={m}, floor(budget/D_i)) under direction "
                f"{list(pattern)}, {enumerated} combinations enumerated; budget and "
                "tolerances were not widened and zero-lot answers are not returned"
            )
        if n_legs == 3 and not slope_constrained:
            caveats.append(
                "three-leg slope residual is unconstrained, so a feasible lot vector is NOT "
                "guaranteed to be pure-curvature neutral"
            )
        integer = {
            "feasible": False,
            "direction": s,
            "legs": [],
            "lots": [],
            "weight": [],
            "net": None,
            "slope": None,
            "gross": None,
            "utilisation": None,
            "slope_constrained": slope_constrained,
            "reason": reason,
        }
        pnl = None
    else:
        lots, weights, gross, net, slope = best
        if n_legs == 3 and not slope_constrained:
            caveats.append(
                "three-leg slope residual is unconstrained: this lot vector is net-DV01 "
                "neutral but is NOT guaranteed to be pure-curvature neutral, so check the "
                "slope residual before treating it as a curve trade"
            )
        else:
            caveats.append(
                f"integer residuals sit inside tolerance but need not be exactly zero "
                f"(net {net:+.6g} 元/bp, slope {slope:+.6g} 元/bp*year)"
            )
        integer = {
            "feasible": True,
            "direction": s,
            "legs": _legs_dict(lots, d, xs),
            "lots": list(lots),
            "weight": list(weights),
            "net": net,
            "slope": slope,
            "gross": gross,
            "utilisation": (gross / b if b > 0.0 else 0.0),
            "slope_constrained": slope_constrained,
            "reason": None,
            "unit_slope_pnl": -slope,
        }
        pnl = {}
        for label, dy in (scenarios or {}).items():
            pnl[label] = {
                "dy_bp": list(_vector(f"scenarios[{label!r}]", dy, n_legs)),
                "pnl": portfolio_scenario_pnl(weights, dy),
            }

    if scenarios is not None and pnl is None:
        pnl = {}

    return {
        "leg_count": n_legs,
        "x": list(xs),
        "dv01": list(d),
        "budget": b,
        "eps_net": eps_net_v,
        "eps_slope": eps_slope_v,
        "max_lots": m,
        "direction": s,
        "continuous": continuous,
        "integer": integer,
        "domain": domain,
        "caveats": caveats,
        "pnl": pnl,
    }


# --------------------------------------------------------------------------- #
# Section 3: cash curve metrics and shape/change classification
# --------------------------------------------------------------------------- #
#
# Source: ChinaBond (中债) treasury yield curve CSV with fields workTime,
# tenor_year, yield_pct. qxlx=0 is the officially confirmed yield-to-maturity
# fitted curve: its dense ~505 nodes are curve samples, NOT traded bond prints
# and NOT all key tenors. Yields are converted to decimals here (yield_pct/100).
#
# Node definitions (equal-weight four-node level, endpoint slope, unequal-spacing
# curvature at 10Y against the 2Y-30Y chord):
#   L    = (y2 + y5 + y10 + y30) / 4                                       percent
#   S    = 10000 * (y30 - y2)                                              bp
#   C10  = 10000 * (y10 - (20/28 * y2 + 8/28 * y30))                       bp
# C10 > 0 means 10Y sits above the 2Y-30Y chord (its own unequal-spacing chord
# point), which is not the same as a local hump. A local hump requires an
# interior node above both neighbours by more than a stated threshold.
#
# Day-over-day changes use the same fixed nodes on the same workTime series.
# Yields are never backed out of futures prices.

CURVE_NODES = (2.0, 5.0, 10.0, 30.0)

# Published, explicit static-shape thresholds (this study's conventions).
STEEP_SLOPE_BP = 25.0   # S >= +25 bp -> steep under study convention
FLAT_RANGE_BP = 1.0     # max-min across chosen nodes <= 1 bp -> flat
HUMP_MIN_BP = 0.5       # interior node must exceed BOTH neighbours by > this
CHANGE_EPS_BP = 0.01    # endpoint-move threshold for labelling a change


class CurveError(ValueError):
    """Raised for malformed curve rows, missing nodes, mixed dates or extrapolation."""


def _curve_num(name: str, value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CurveError(f"{name} must be a real number; got {type(value).__name__}")
    v = float(value)
    if not math.isfinite(v):
        raise CurveError(f"{name} must be finite; got {value!r}")
    return v


def load_curve_csv(path) -> dict:
    """Read one ChinaBond curve CSV into {workTime, yields_decimal, n_nodes}.

    Requires exactly one unique workTime (a single valuation date) and the
    tenor_year/yield_pct columns. Mixed workTime values are rejected rather than
    silently reduced, so a day-over-day series can never be built from two days.
    """
    import csv as _csv
    from datetime import date as _date

    rows = []
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        reader = _csv.DictReader(fh)
        for col in ("workTime", "tenor_year", "yield_pct"):
            if col not in (reader.fieldnames or ()):
                raise CurveError(f"{path}: missing required column {col!r}")
        for raw in reader:
            rows.append(raw)
    if not rows:
        raise CurveError(f"{path}: no data rows")

    work_times = {r["workTime"].strip() for r in rows}
    if len(work_times) != 1:
        raise CurveError(
            f"{path}: expected exactly one unique workTime, found {len(work_times)}: "
            f"{sorted(work_times)[:5]}"
        )
    work_time = work_times.pop()
    try:
        work_date = _date.fromisoformat(work_time)
    except ValueError as exc:
        raise CurveError(
            f"{path}: workTime {work_time!r} is not a full ISO date (YYYY-MM-DD); "
            "month-only or mixed-format dates are rejected"
        ) from exc

    by_tenor: dict[float, float] = {}
    for r in rows:
        try:
            tenor = float(r["tenor_year"])
            y_pct = float(r["yield_pct"])
        except (TypeError, ValueError) as exc:
            raise CurveError(f"{path}: unparseable tenor/yield row {r!r}") from exc
        if not math.isfinite(tenor) or not math.isfinite(y_pct):
            raise CurveError(f"{path}: non-finite tenor/yield row {r!r}")
        if tenor < 0.0:
            raise CurveError(f"{path}: negative tenor {tenor!r} is rejected")
        if tenor in by_tenor:
            prior = by_tenor[tenor] * 100.0
            detail = ("identical yield" if prior == y_pct
                      else f"conflicting yield {y_pct} vs {prior}")
            raise CurveError(
                f"{path}: duplicate tenor {tenor:g}Y row ({detail}); a curve node must be unique"
            )
        by_tenor[tenor] = y_pct / 100.0

    return {
        "workTime": work_time,
        "date": work_date,
        "yields_decimal": by_tenor,
        "n_nodes": len(by_tenor),
        "path": str(path),
    }


def curve_node_yields(yields_decimal, nodes=CURVE_NODES) -> dict:
    """Exact node yields (decimal) at fixed tenors; no interpolation, no extrapolation.

    Every requested node must exist exactly in the curve. Linear interpolation at
    interior tenors is available via interpolate_curve_yield; extrapolation is
    never performed.
    """
    out = {}
    for t in nodes:
        key = float(t)
        if key not in yields_decimal:
            raise CurveError(
                f"node {key:g}Y is not an exact point on this curve; no extrapolation is done"
            )
        out[key] = float(yields_decimal[key])
    return out


def interpolate_curve_yield(yields_decimal, tenor_year) -> float:
    """Linear interpolation between the two bracketing nodes; refuses extrapolation."""
    t = _curve_num("tenor_year", tenor_year)
    ts = sorted(yields_decimal)
    if t in yields_decimal:
        return float(yields_decimal[t])
    if t < ts[0] or t > ts[-1]:
        raise CurveError(
            f"tenor {t:g}Y is outside the curve range [{ts[0]:g}, {ts[-1]:g}]; "
            "no extrapolation is done"
        )
    for lo, hi in zip(ts, ts[1:]):
        if lo < t < hi:
            y_lo, y_hi = float(yields_decimal[lo]), float(yields_decimal[hi])
            return y_lo + (y_hi - y_lo) * (t - lo) / (hi - lo)
    raise CurveError(f"tenor {t:g}Y could not be bracketed")  # unreachable in practice


def curve_metrics(yields_decimal) -> dict:
    """Four-node level (percent) with endpoint slope and curvature (both bp).

    L_pct is in percent, the averaging unit of the node yields. S_bp, C10_bp,
    C5_bp and range_bp are in basis points.

    C10 is the 10Y gap to its 2Y-30Y chord point: 20/28 of the way from 2Y to
    30Y (2Y weight 20/28, 30Y weight 8/28). C5 is the 5Y gap to its 2Y-10Y
    chord point: 5/8 of the way from 2Y to 10Y, so 5Y chord = 5/8*y2 + 3/8*y10.
    Both vanish identically on any straight line.
    """
    ys = curve_node_yields(yields_decimal)
    y2, y5, y10, y30 = ys[2.0], ys[5.0], ys[10.0], ys[30.0]
    chord10 = (20.0 / 28.0) * y2 + (8.0 / 28.0) * y30
    chord5 = (5.0 / 8.0) * y2 + (3.0 / 8.0) * y10
    return {
        "L_pct": (y2 + y5 + y10 + y30) / 4.0 * 100.0,
        "S_bp": 10000.0 * (y30 - y2),
        "C10_bp": 10000.0 * (y10 - chord10),
        "C5_bp": 10000.0 * (y5 - chord5),
        "nodes": {f"{t:g}Y": v for t, v in ys.items()},
        "nodes_yield_pct": {f"{t:g}Y": v * 100.0 for t, v in ys.items()},
        # gross spread across the chosen nodes, used only for the flat test
        "range_bp": 10000.0 * (max(ys.values()) - min(ys.values())),
    }


def classify_curve_shape(yields_decimal=None, nodes=None, metrics=None) -> dict:
    """Static shape labels on explicitly chosen, strictly increasing nodes only.

    Labels cover exactly the supplied nodes; they make no claim to exhaustively
    describe the local shape of the dense fitted curve.

    Units: seq holds percentage points, so a node step in bp is 100 * d_pct.
    Overall inversion is decided ONLY by the endpoint spread of the chosen node
    set (last minus first), never by the presence of some local downward step.
    A local downward step that does not invert the whole span is labelled
    ``local_inversion`` instead. A local hump is claimed only when an interior
    node exceeds both immediate neighbours by more than HUMP_MIN_BP; C10 > 0
    alone is never called a hump.
    """
    if metrics is None:
        if yields_decimal is None:
            raise CurveError("supply either yields_decimal or precomputed metrics")
        metrics = curve_metrics(yields_decimal)
    pct = metrics["nodes_yield_pct"]
    scope_nodes = [float(t) for t in (nodes if nodes is not None else CURVE_NODES)]
    for i in range(1, len(scope_nodes)):
        if not scope_nodes[i] > scope_nodes[i - 1]:
            raise CurveError(
                f"shape nodes must be strictly increasing; got {nodes!r}"
            )
    tenor_list = [f"{t:g}Y" for t in scope_nodes]
    for t in tenor_list:
        if t not in pct:
            raise CurveError(f"node {t} is not present in the supplied node set")
    seq = [pct[t] for t in tenor_list]          # percentage points
    steps_bp = [100.0 * (seq[i + 1] - seq[i]) for i in range(len(seq) - 1)]
    span_bp = 100.0 * (seq[-1] - seq[0])        # chosen endpoint spread, bp
    node_range_bp = 100.0 * (max(seq) - min(seq))

    labels = []
    if node_range_bp <= FLAT_RANGE_BP:
        labels.append("flat")
    else:
        if all(st > 0.0 for st in steps_bp):
            labels.append("upward_sloping")
        if span_bp < 0.0:
            labels.append("inverted")            # endpoint spread decides inversion
        elif any(st < 0.0 for st in steps_bp):
            labels.append("local_inversion")     # dip only, span not inverted
        if span_bp > 0.0 and any(st < 0.0 for st in steps_bp) \
                and "upward_sloping" not in labels:
            labels.append("non_monotonic")

    humps = [
        tenor_list[i]
        for i in range(1, len(seq) - 1)
        if 100.0 * (seq[i] - seq[i - 1]) > HUMP_MIN_BP
        and 100.0 * (seq[i] - seq[i + 1]) > HUMP_MIN_BP
    ]
    return {
        "nodes": tenor_list,
        "labels": labels,
        "is_hump": bool(humps),
        "hump_at": humps,
        "span_bp": span_bp,
        "node_range_bp": node_range_bp,
        "inverted": span_bp < 0.0,
        "steep": metrics["S_bp"] >= STEEP_SLOPE_BP,
        "flat": node_range_bp <= FLAT_RANGE_BP,
        "C10_positive": metrics["C10_bp"] > 0.0,
        "thresholds": {
            "steep_slope_bp": STEEP_SLOPE_BP,
            "flat_range_bp": FLAT_RANGE_BP,
            "hump_min_bp": HUMP_MIN_BP,
            "change_eps_bp": CHANGE_EPS_BP,
        },
        "scope": f"labels cover only nodes {tenor_list}, not the full dense curve",
    }


def classify_curve_change(d_short_bp, d_long_bp, eps_bp=CHANGE_EPS_BP) -> dict:
    """Classify a day-over-day change from the two endpoint moves only.

    Both down with dS = d_long - d_short > eps -> bull_steepening; both down with
    dS < -eps -> bull_flattening; both up with dS > eps -> bear_steepening; both
    up with dS < -eps -> bear_flattening. One end up and the other down -> a
    twist/mixed move, which is deliberately NOT called bull or bear: direction is
    never inferred from the long end alone or from an average yield. Moves inside
    eps get an additional near-parallel/still label on top of the directional one.
    """
    ds = _curve_num("d_short_bp", d_short_bp)
    dl = _curve_num("d_long_bp", d_long_bp)
    eps = _curve_num("eps_bp", eps_bp)
    if eps < 0.0:
        raise CurveError(f"eps_bp must be non-negative; got {eps_bp!r}")
    d_slope = dl - ds
    short_still = abs(ds) <= eps
    long_still = abs(dl) <= eps

    if short_still and long_still:
        # genuinely both ends inside eps: the only case called still
        label, family = "near_parallel_still", "flat"
    elif ds < -eps and dl < -eps:
        label = "bull_steepening" if d_slope > eps else (
            "bull_flattening" if d_slope < -eps else "bull_parallel")
        family = "bull"
    elif ds > eps and dl > eps:
        label = "bear_steepening" if d_slope > eps else (
            "bear_flattening" if d_slope < -eps else "bear_parallel")
        family = "bear"
    elif short_still or long_still:
        # exactly one end essentially unchanged and the other moving: a one-ended
        # move, reported as mixed. It is neither still nor bull/bear.
        label = "single_end_move"
        family = "mixed"
    else:
        label, family = "twist_mixed", "mixed"

    extra = []
    if short_still and long_still:
        extra.append("near_still")
    if abs(d_slope) <= eps:
        extra.append("near_parallel")

    return {
        "dy_short_bp": ds,
        "dy_long_bp": dl,
        "dS_bp": d_slope,
        "family": family,
        "label": label,
        "extra_labels": extra,
        "eps_bp": eps,
        "rule": "bull/bear requires BOTH endpoints moving the same way; one-up-one-down is twist/mixed",
    }


def curve_snapshot(rows_by_date) -> dict:
    """Per-date metrics from an ordered {date_str: yields_decimal} mapping."""
    out = {}
    for d, ys in rows_by_date.items():
        m = curve_metrics(ys)
        m["shape"] = classify_curve_shape(metrics=m)
        out[d] = m
    return out


def curve_change_rows(rows_by_date, nodes=(2.0, 30.0), eps_bp=CHANGE_EPS_BP) -> list:
    """Consecutive-date change rows on the same fixed endpoint nodes.

    rows_by_date maps an ISO date string (YYYY-MM-DD) to that date's decimal
    yield curve. Keys are sorted by actual date and every row reports the real
    date_from/date_to plus calendar_days, so an uneven step such as 10-30 -> 11-02
    is never described as one calendar day. Unparseable, month-only or duplicated
    dates are rejected rather than silently reversed.
    """
    short_t, long_t = float(nodes[0]), float(nodes[1])
    if not short_t < long_t:
        raise CurveError(f"change nodes must be strictly increasing; got {nodes!r}")
    if not rows_by_date:
        raise CurveError("rows_by_date is empty")

    dated = {}
    for key in rows_by_date:
        try:
            d = date.fromisoformat(str(key))
        except ValueError as exc:
            raise CurveError(
                f"change key {key!r} is not a full ISO date (YYYY-MM-DD); cannot build a "
                "change clock"
            ) from exc
        if d in dated:
            raise CurveError(f"change key {key!r} duplicates an existing date {d.isoformat()}")
        dated[d] = rows_by_date[key]

    out = []
    prev_d = None
    prev_ys = None
    prev_m = None
    for d in sorted(dated):
        ys = dated[d]
        m = curve_metrics(ys)
        if prev_d is not None:
            yp = curve_node_yields(prev_ys)
            yc = curve_node_yields(ys)
            d_short = 10000.0 * (yc[short_t] - yp[short_t])
            d_long = 10000.0 * (yc[long_t] - yp[long_t])
            row = {
                "date_from": prev_d.isoformat(),
                "date_to": d.isoformat(),
                "calendar_days": (d - prev_d).days,
                "observed_step": "calendar_day" if (d - prev_d).days == 1 else "multi_calendar_day",
                "short_node": short_t,
                "long_node": long_t,
                "L_pct": m["L_pct"],
                "dL_bp": 100.0 * (m["L_pct"] - prev_m["L_pct"]),
                "S_bp": m["S_bp"],
                "dS_bp": m["S_bp"] - prev_m["S_bp"],
                "C10_bp": m["C10_bp"],
                "dC10_bp": m["C10_bp"] - prev_m["C10_bp"],
                "C5_bp": m["C5_bp"],
                "dC5_bp": m["C5_bp"] - prev_m["C5_bp"],
            }
            row.update(classify_curve_change(d_short, d_long, eps_bp))
            out.append(row)
        prev_d, prev_ys, prev_m = d, ys, m
    return out


# --------------------------------------------------------------------------- #
# Section 4: model-equivalent YTM from an observed price (monotone bisection)
# --------------------------------------------------------------------------- #
#
# The pricer above is strictly decreasing in yield, so an observed price can be
# inverted by bisection inside a FIXED,公开 bracket. This returns a
# model-equivalent YTM under the same nominal_m convention as the pricer: it is
# NOT a source-published market quote yield. No scipy, no new dependency.

YTM_BRACKET = (-0.5, 2.0)   # annualised decimal; public, fixed, never widened
_YTM_BISECT_ITERS = 200


def ytm_from_price(
    terms: "BondTerms",
    settle: date,
    price: float,
    *,
    price_kind: str = "clean",
    y_lo: float = YTM_BRACKET[0],
    y_hi: float = YTM_BRACKET[1],
) -> dict:
    """Invert an observed clean/dirty price to a model-equivalent YTM (nominal_m).

    Uses the same clean/dirty pricer, so ``price_kind`` must be stated. The
    bracket is fixed and public; a price outside the prices implied by
    ``[y_lo, y_hi]`` is rejected rather than bracketed away. Returns a dict with
    the yield, the bracket actually used, iteration count and the repriced value.
    """
    if price_kind not in ("clean", "dirty"):
        raise BondError(f"price_kind must be 'clean' or 'dirty'; got {price_kind!r}")
    p = _finite("price", price)
    lo = _finite("y_lo", y_lo)
    hi = _finite("y_hi", y_hi)
    if not lo < hi:
        raise BondError(f"yield bracket must have y_lo < y_hi; got [{y_lo!r}, {y_hi!r}]")
    pricer = clean_price if price_kind == "clean" else dirty_price

    f_lo = pricer(terms, settle, lo) - p
    f_hi = pricer(terms, settle, hi) - p
    if f_lo < 0.0 or f_hi > 0.0:
        raise BondError(
            f"{price_kind} price {p!r} is outside the prices implied by the fixed yield "
            f"bracket [{lo:g}, {hi:g}]: price at {lo:g} is {pricer(terms, settle, lo)!r}, "
            f"price at {hi:g} is {pricer(terms, settle, hi)!r}; the bracket is not widened"
        )

    a, b = lo, hi
    for it in range(1, _YTM_BISECT_ITERS + 1):
        mid = 0.5 * (a + b)
        f_mid = pricer(terms, settle, mid) - p
        if f_mid == 0.0 or (b - a) < 1e-14:
            break
        if f_mid > 0.0:
            a = mid
        else:
            b = mid
    y = 0.5 * (a + b)
    return {
        "ytm": y,
        "price_kind": price_kind,
        "observed_price": p,
        "bracket": [lo, hi],
        "iterations": it,
        "repriced_price": pricer(terms, settle, y),
        "convention": "nominal_m",
        "is_model_equivalent": True,
    }
