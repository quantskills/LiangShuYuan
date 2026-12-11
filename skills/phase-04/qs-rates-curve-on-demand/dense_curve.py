"""dense_curve - diagnostics on the FULL ChinaBond fitted YTM curve.

The ChinaBond treasury YTM curve (`qxlx=0`, 国债收益率曲线(到期)) publishes ~505
nodes (0Y-50Y at 0.1Y spacing, with irregular extra short-end points such as
0.083333Y and 0.166667Y). Those nodes are OFFICIAL FITTED CURVE SAMPLES: they are
not traded bond prints, not coupons, and not equivalent to any single bond's yield.

This module classifies the whole curve. It deliberately does NOT reduce the curve
to the fixed 2/5/10/30Y labels: that four-point summary lives in curve_tool.py
(`curve_metrics` / `classify_curve_shape`) and stays available as an ADDITIONAL
summary only, explicitly marked as covering four nodes rather than the curve.

Units, stated once and used everywhere:
  - levels               : percent (``*_pct``), the published unit
  - changes / amplitudes : basis points (``*_bp``), 1 bp = 0.0001 = 0.01 percentage point
  - tenor distance       : years (``*_y``)
  - slope                : bp per year (``*_bp_per_y``)
A node step of 0.1Y is NEVER treated as one unit of anything: every slope divides by
the actual tenor distance, because the grid is not equally spaced.

Tolerance (explicit, published, and the reason sub-bp noise is not called a turn):
  BP_TICK   = 0.01 bp  published precision of a 4-decimal percentage yield
  AMP_TOL_BP= 1.0  bp  minimum reversal amplitude for a qualifying turning point
A wiggle smaller than AMP_TOL_BP is reported as a sub-tolerance observation with
its measured size. It is never promoted to a peak, a valley, or a segment boundary.
"""
from __future__ import annotations

import math

__all__ = [
    "BP_TICK", "AMP_TOL_BP", "TRADE_FOCUS_RANGE", "MIN_REGION_WIDTH_Y",
    "DenseCurveError",
    "zigzag_pivots", "dense_facts", "curve_segments", "sub_tolerance_turns",
    "adjacent_inversions", "describe_range", "classified_change",
    "compare_regions", "segment_boundaries", "nearest_node", "boundary_report",
    "summarise_sub_tolerance",
]

# Minimum descriptive tenor width (years); not a statistical confidence threshold.
MIN_REGION_WIDTH_Y = 0.5
# Published resolution: yields are stored as a percent with 4 decimals.
BP_TICK = 0.01
# Minimum reversal amplitude (bp) for a turning point to qualify as a peak/valley.
AMP_TOL_BP = 1.0
# The headline diagnosis covers the WHOLE fetched tenor range: no default sub-range is
# silently substituted for the curve. A caller may additionally name a narrower
# trade-focus range; it is reported as a labelled extra, never as the whole curve.
TRADE_FOCUS_RANGE = None


class DenseCurveError(ValueError):
    """Raised for unusable dense-curve inputs or an unsupported tenor request."""


def _bp(a: float, b: float) -> float:
    """Yield difference in bp from two percent yields. 1 bp = 0.01 percentage point."""
    return 100.0 * (b - a)


def _check(tenors, yields) -> tuple[list[float], list[float]]:
    ts = [float(t) for t in tenors]
    ys = [float(y) for y in yields]
    if len(ts) != len(ys):
        raise DenseCurveError(f"tenors/yields length mismatch: {len(ts)} vs {len(ys)}")
    if len(ts) < 3:
        raise DenseCurveError(f"a dense curve needs at least 3 nodes; got {len(ts)}")
    for t, y in zip(ts, ys):
        if not math.isfinite(t) or not math.isfinite(y):
            raise DenseCurveError("tenors and yields must be finite")
    for i in range(1, len(ts)):
        if not ts[i] > ts[i - 1]:
            raise DenseCurveError(
                f"tenors must be strictly increasing; got {ts[i-1]!r} then {ts[i]!r}")
    return ts, ys


def zigzag_pivots(tenors, yields, amp_tol_bp: float = AMP_TOL_BP) -> list[int]:
    """Indices of turning points where the curve reverses by at least amp_tol_bp.

    The first node is always a pivot and the running extreme is always the last one.
    A reversal smaller than ``amp_tol_bp`` does NOT create a pivot, so a plateau of
    sub-bp wiggles stays inside one segment instead of generating dozens of spurious
    peaks. Equal consecutive yields keep the earlier extreme index, which makes the
    output deterministic for a flat stretch.
    """
    ts, ys = _check(tenors, yields)
    tol = float(amp_tol_bp)
    if not (tol >= 0.0):
        raise DenseCurveError(f"amp_tol_bp must be non-negative; got {amp_tol_bp!r}")

    pivots = [0]
    trend = 0                      # +1 rising, -1 falling, 0 not yet established
    ext = 0
    for i in range(1, len(ys)):
        if trend == 0:
            d = _bp(ys[ext], ys[i])
            if abs(d) >= tol and abs(d) > 0.0:
                trend = 1 if d > 0.0 else -1
                ext = i
        elif trend == 1:
            if ys[i] > ys[ext]:
                ext = i
            elif _bp(ys[i], ys[ext]) >= tol:
                pivots.append(ext)
                trend, ext = -1, i
        else:
            if ys[i] < ys[ext]:
                ext = i
            elif _bp(ys[ext], ys[i]) >= tol:
                pivots.append(ext)
                trend, ext = 1, i
    if ext != pivots[-1]:
        pivots.append(ext)
    return pivots


def _spacing_profile(ts: list[float]) -> dict:
    classes: dict[float, int] = {}
    for a, b in zip(ts, ts[1:]):
        classes[round(b - a, 6)] = classes.get(round(b - a, 6), 0) + 1
    ordered = sorted(classes.items(), key=lambda kv: -kv[1])
    return {
        "distinct_steps": len(ordered),
        "dominant_step_y": ordered[0][0],
        "dominant_step_nodes": ordered[0][1],
        "is_evenly_spaced": len(ordered) == 1,
        "step_classes": [{"step_y": s, "count": c} for s, c in ordered],
    }


def _range_bounds(ts: list[float], lo: float, hi: float) -> tuple[int, int]:
    if not hi > lo:
        raise DenseCurveError(f"range must have lo < hi; got ({lo!r}, {hi!r})")
    i_lo = next((i for i, t in enumerate(ts) if t >= lo), None)
    i_hi = next((i for i, t in enumerate(ts) if t >= hi), None)
    if i_lo is None or i_hi is None:
        raise DenseCurveError(
            f"range [{lo:g}, {hi:g}] is not covered by this curve "
            f"[{ts[0]:g}, {ts[-1]:g}]; no extrapolation is done")
    if i_hi <= i_lo:
        raise DenseCurveError(f"range [{lo:g}, {hi:g}] contains fewer than two nodes")
    return i_lo, i_hi


def dense_facts(tenors, yields, focus_range=None) -> dict:
    """Facts over the ENTIRE fetched curve, plus an optional labelled focus range.

    The full range is the default scope. ``focus_range`` adds a second, explicitly
    narrowed view (for example the sector a trade actually sits in) without replacing
    the full-curve numbers, so a narrow trade interest cannot be read as the curve.
    """
    ts, ys = _check(tenors, yields)
    steps_bp = [_bp(ys[i], ys[i + 1]) for i in range(len(ys) - 1)]
    i_lo, i_hi = _range_bounds(ts, ts[0], ts[-1])

    y_min, y_max = min(ys), max(ys)
    core_steps = steps_bp[i_lo:i_hi]
    return {
        "n_nodes": len(ts),
        "tenor_min_y": ts[0],
        "tenor_max_y": ts[-1],
        "spacing": _spacing_profile(ts),
        "level_min_pct": y_min,
        "level_min_at_y": ts[ys.index(y_min)],
        "level_max_pct": y_max,
        "level_max_at_y": ts[ys.index(y_max)],
        "range_y": [ts[i_lo], ts[i_hi]],
        "scope": "the complete fetched tenor range; no sub-range is substituted",
        "span_bp": _bp(ys[i_lo], ys[i_hi]),
        "level_short_end_pct": ys[i_lo],
        "level_long_end_pct": ys[i_hi],
        "is_rising_end_to_end": _bp(ys[i_lo], ys[i_hi]) > 0.0,
        "step_min_bp": min(core_steps),
        "step_min_at_y": ts[i_lo + core_steps.index(min(core_steps))],
        "step_max_bp": max(core_steps),
        "step_max_at_y": ts[i_lo + core_steps.index(max(core_steps))],
        "node_count": i_hi - i_lo + 1,
        "focus_range": _focus_block(ts, ys, focus_range),
        "units": {"level": "percent", "change": "bp", "tenor": "years"},
    }


def _focus_block(ts: list[float], ys: list[float], focus_range) -> dict | None:
    """Optional second view on a named sub-range, always labelled as such."""
    if focus_range is None:
        return None
    lo, hi = float(focus_range[0]), float(focus_range[1])
    i_lo, i_hi = _range_bounds(ts, lo, hi)
    return {
        "range_y": [ts[i_lo], ts[i_hi]],
        "requested_range_y": [lo, hi],
        "scope": (f"an additional view of tenors {ts[i_lo]:g}Y-{ts[i_hi]:g}Y only; "
                  "the whole-curve figures above remain the headline scope"),
        "span_bp": _bp(ys[i_lo], ys[i_hi]),
        "level_short_end_pct": ys[i_lo],
        "level_long_end_pct": ys[i_hi],
        "node_count": i_hi - i_lo + 1,
    }


def curve_segments(tenors, yields, amp_tol_bp: float = AMP_TOL_BP) -> list[dict]:
    """Qualifying monotone segments between zigzag pivots, in bp and bp/year.

    Each segment reports the real tenor width and the actual tenor-distance slope, so
    an irregular short-end grid cannot masquerade as an equally-spaced axis. A segment
    is ``rising`` or ``falling`` in yield; falling segments are further marked as a
    pullback only when they do not invert the whole curve (see describe_range).
    """
    ts, ys = _check(tenors, yields)
    piv = zigzag_pivots(ts, ys, amp_tol_bp)
    out = []
    for a, b in zip(piv, piv[1:]):
        if b <= a:
            continue
        width = ts[b] - ts[a]
        d = _bp(ys[a], ys[b])
        out.append({
            "from_tenor_y": ts[a],
            "to_tenor_y": ts[b],
            "from_level_pct": ys[a],
            "to_level_pct": ys[b],
            "d_bp": d,
            "width_y": width,
            "slope_bp_per_y": (d / width) if width > 0 else None,
            "direction": "rising" if d > 0 else ("falling" if d < 0 else "flat"),
            "n_nodes": b - a + 1,
        })
    return out


def _raw_pivots(ys: list[float]) -> list[int]:
    """Every strict reversal point, ignoring amplitude. Used only to MEASURE reversals."""
    piv = [0]
    direction = 0
    ext = 0
    for i in range(1, len(ys)):
        if ys[i] > ys[ext]:
            if direction == -1:
                piv.append(ext)
            ext, direction = i, 1
        elif ys[i] < ys[ext]:
            if direction == 1:
                piv.append(ext)
            ext, direction = i, -1
    if ext != piv[-1]:
        piv.append(ext)
    return piv


def sub_tolerance_turns(tenors, yields, amp_tol_bp: float = AMP_TOL_BP) -> list[dict]:
    """Reversals actually present in the data but BELOW the turning-point tolerance.

    Each entry measures the real amplitude from one raw reversal to the next, so a
    0.71 bp collar peak is reported as 0.71 bp rather than as the smaller first step
    that happens to cross it. ``qualifies_as_turning_point`` is always False here.

    These entries exist so a genuine small dip is not silently deleted. They are NOT
    peaks or valleys: they must never be used as segment boundaries or trade triggers.
    """
    ts, ys = _check(tenors, yields)
    tol = float(amp_tol_bp)
    piv = _raw_pivots(ys)
    found = []
    for a, b in zip(piv, piv[1:]):
        amp = abs(_bp(ys[a], ys[b]))
        if 0.0 < amp < tol:
            found.append({
                "tenor_y": ts[a],
                "level_pct": ys[a],
                "reverses_until_y": ts[b],
                "amplitude_bp": amp,
                "qualifies_as_turning_point": False,
                "reason": f"|reversal| {amp:.2f} bp < amp_tol_bp {tol:g}",
            })
    return found


def summarise_sub_tolerance(turns: list[dict]) -> dict:
    """Compact honesty block: how many sub-tolerance reversals and the largest one."""
    if not turns:
        return {"count": 0, "max_amplitude_bp": None, "max_at_y": None}
    top = max(turns, key=lambda t: t["amplitude_bp"])
    return {
        "count": len(turns),
        "max_amplitude_bp": top["amplitude_bp"],
        "max_at_y": top["tenor_y"],
        "all_below_tolerance": all(
            not t["qualifies_as_turning_point"] for t in turns),
    }


def adjacent_inversions(tenors, yields, min_bp: float = BP_TICK) -> list[dict]:
    """Consecutive dense nodes where the yield FALLS by at least min_bp.

    A dense-node inversion is a LOCAL fact about neighbouring samples of the fitted
    curve. It is not an inversion of the whole curve and never implies one.
    """
    ts, ys = _check(tenors, yields)
    out = []
    for i in range(len(ts) - 1):
        d = _bp(ys[i], ys[i + 1])
        if d <= -abs(float(min_bp)):
            out.append({
                "from_tenor_y": ts[i],
                "to_tenor_y": ts[i + 1],
                "from_level_pct": ys[i],
                "to_level_pct": ys[i + 1],
                "d_bp": d,
                "step_y": ts[i + 1] - ts[i],
            })
    return out


def describe_range(tenors, yields, lo: float, hi: float,
                   amp_tol_bp: float = AMP_TOL_BP) -> dict:
    """Static shape label for ONE explicit tenor range, with its own scope.

    Overall inversion is decided only by this range's endpoint spread. A dip inside
    the range that leaves the endpoints rising is labelled a local inversion instead.
    The returned ``scope`` names the range so a local label can never be read as a
    statement about the whole curve.
    """
    ts, ys = _check(tenors, yields)
    i_lo, i_hi = _range_bounds(ts, float(lo), float(hi))
    span = _bp(ys[i_lo], ys[i_hi])
    steps = [_bp(ys[i], ys[i + 1]) for i in range(i_lo, i_hi)]
    deep = [s for s in steps if s <= -abs(float(amp_tol_bp))]

    labels: list[str] = []
    if 100.0 * (max(ys[i_lo:i_hi + 1]) - min(ys[i_lo:i_hi + 1])) <= BP_TICK + 1e-12:
        labels.append("flat_within_tick")
    else:
        if span < 0.0:
            labels.append("inverted")
        elif deep:
            labels.append("local_inversion")
        if all(s > 0.0 for s in steps):
            labels.append("monotone_rising")
        elif all(s < 0.0 for s in steps):
            labels.append("monotone_falling")
        elif all(s >= 0.0 for s in steps) and any(s > 0.0 for s in steps):
            labels.append("nondecreasing_with_plateaus")
        elif all(s <= 0.0 for s in steps) and any(s < 0.0 for s in steps):
            labels.append("nonincreasing_with_plateaus")

    seg = curve_segments(ts[i_lo:i_hi + 1], ys[i_lo:i_hi + 1], amp_tol_bp)
    peaks = [s["to_tenor_y"] for s in seg[:-1] if s["direction"] == "rising"]
    troughs = [s["to_tenor_y"] for s in seg[:-1] if s["direction"] == "falling"]
    return {
        "scope_range_y": [ts[i_lo], ts[i_hi]],
        "scope": f"labels cover only tenors {ts[i_lo]:g}Y-{ts[i_hi]:g}Y of the dense curve",
        "span_bp": span,
        "labels": labels,
        "inverted_end_to_end": span < 0.0,
        "local_inversion_steps": len(deep),
        "deepest_inversion_bp": min(deep) if deep else None,
        "n_turning_points": max(0, len(seg) - 1),
        "peaks_at_y": peaks,
        "troughs_at_y": troughs,
        "amp_tol_bp": float(amp_tol_bp),
        "turning_rule": f"a reversal qualifies as a peak/valley only above {amp_tol_bp:g} bp",
    }


def classified_change(d_short_bp: float, d_long_bp: float, eps_bp: float) -> dict:
    """Bull/bear/steep/flat/twist label from ONE range's two endpoint moves.

    Delegates to the verified four-family classifier in curve_tool so the change
    vocabulary cannot drift between the dense diagnostics and the older summary.
    """
    from curve_tool import classify_curve_change

    return classify_curve_change(d_short_bp, d_long_bp, eps_bp)


def segment_boundaries(tenors, yields, amp_tol_bp: float = AMP_TOL_BP,
                       focus_range=None, extra=()) -> list[float]:
    """Qualifying turn tenors, plus the core-range endpoints and any explicit extras.

    Used as the fixed boundaries for a like-for-like two-day comparison: the
    segmentation is anchored on the diagnosis date and then applied unchanged to the
    comparison date, so a segment cannot be re-drawn to fit the change.

    ``extra`` lets a caller pin a region boundary it actually cares about, such as the
    remaining maturity of a deliverable bond. An off-grid request is snapped to the
    nearest official node and reported as snapped by ``boundary_report``; the yield is
    never interpolated between nodes to invent a boundary at an arbitrary tenor.
    """
    ts, ys = _check(tenors, yields)
    lo, hi = (ts[0], ts[-1]) if focus_range is None else (float(focus_range[0]), float(focus_range[1]))
    i_lo, i_hi = _range_bounds(ts, lo, hi)
    # zigzag_pivots returns indices into the SLICE, so re-map them onto the full grid.
    local = zigzag_pivots(ts[i_lo:i_hi + 1], ys[i_lo:i_hi + 1], amp_tol_bp)
    # Only INTERIOR pivots are genuine reversals: the first is the slice start and the
    # last is the running extreme (which on a rising-then-plateau curve is the plateau's
    # leading edge, not a turn). Using either as a region boundary would split a flat
    # stretch into a fake "region".
    turns = [ts[i_lo + i] for i in local[1:-1]]
    pins = [nearest_node(ts, float(x)) for x in extra]
    inner = {ts[i_lo], ts[i_hi]}
    inner.update(p for p in turns if ts[i_lo] < p < ts[i_hi])
    inner.update(p for p in pins if ts[i_lo] <= p <= ts[i_hi])
    return sorted(inner)


def nearest_node(ts: list[float], tenor: float) -> float:
    """Closest official node to ``tenor``. Snapping only; never interpolates a level."""
    if not ts:
        raise DenseCurveError("cannot snap a tenor onto an empty grid")
    return min(ts, key=lambda t: (abs(t - tenor), t))


def boundary_report(tenors, requested) -> list[dict]:
    """Show which requested tenors were already nodes and which were snapped."""
    ts = [float(t) for t in tenors]
    out = []
    for value in requested:
        x = float(value)
        node = nearest_node(ts, x)
        out.append({
            "requested_y": x,
            "used_node_y": node,
            "snapped": node != x,
            "shift_y": node - x,
        })
    return out


def _yield_at(ts: list[float], ys: list[float], tenor: float) -> float:
    for t, y in zip(ts, ys):
        if t == tenor:
            return y
    raise DenseCurveError(
        f"tenor {tenor:g}Y is not an exact node on the comparison curve; the two curves "
        "must share the official tenor grid for a like-for-like comparison")


def compare_regions(tenors_a, yields_a, tenors_b, yields_b, boundaries,
                    eps_bp: float, min_width_y: float = MIN_REGION_WIDTH_Y) -> list[dict]:
    """Two-day change for each fixed region: shift, steep/flat and twist, per region.

    ``a`` is the earlier (comparison) date and ``b`` the later (diagnosis) date; every
    change is b minus a, so a negative number means the later curve sits lower. The
    per-region classification uses only that region's two endpoint moves. The first
    region's move is local to it and is never reported as the whole-curve move.

    A region narrower than ``min_width_y`` is still measured, but its bull/bear/steep
    label is marked ``reliable: False``. Two nodes one grid step apart cannot support a
    shape claim, and reporting one without that flag is how a narrow pinned region gets
    read as a curve-wide regime.
    """
    ta, ya = _check(tenors_a, yields_a)
    tb, yb = _check(tenors_b, yields_b)
    bounds = [float(x) for x in boundaries]
    if len(bounds) < 2:
        raise DenseCurveError("at least two region boundaries are required")
    for i in range(1, len(bounds)):
        if not bounds[i] > bounds[i - 1]:
            raise DenseCurveError(f"boundaries must be strictly increasing; got {boundaries!r}")

    rows = []
    for lo, hi in zip(bounds, bounds[1:]):
        ya_lo, ya_hi = _yield_at(ta, ya, lo), _yield_at(ta, ya, hi)
        yb_lo, yb_hi = _yield_at(tb, yb, lo), _yield_at(tb, yb, hi)
        d_short = _bp(ya_lo, yb_lo)
        d_long = _bp(ya_hi, yb_hi)
        node_moves = [
            _bp(_yield_at(ta, ya, t), _yield_at(tb, yb, t))
            for t in tb if lo <= t <= hi
        ]
        cls = classified_change(d_short, d_long, eps_bp)
        width = hi - lo
        reliable = width >= float(min_width_y)
        rows.append({
            "from_tenor_y": lo,
            "to_tenor_y": hi,
            "width_y": width,
            "level_prev_pct": ya_lo,
            "level_now_pct": yb_lo,
            "d_short_bp": d_short,
            "d_long_bp": d_long,
            "mean_node_shift_bp": (sum(node_moves) / len(node_moves)) if node_moves else None,
            "n_nodes_compared": len(node_moves),
            "d_slope_bp": d_long - d_short,
            "family": cls["family"],
            "label": cls["label"],
            "extra_labels": cls["extra_labels"],
            "width_sufficient": reliable,
            "reliable": reliable,  # compatibility alias: width only, NOT statistical reliability
            "statistical_reliability": None,
            "min_node_shift_bp": min(node_moves),
            "max_node_shift_bp": max(node_moves),
            "interior_move_despite_static_endpoints": (abs(d_short) <= eps_bp + 1e-12
                and abs(d_long) <= eps_bp + 1e-12
                and max(abs(v) for v in node_moves) > eps_bp + 1e-12),
            "reliable_note": None if reliable else (
                f"region is {width:g}Y wide, below the {min_width_y:g}Y minimum for a shape "
                "claim; the measured levels and moves stand, the label does not"),
            "scope": f"this region only ({lo:g}Y-{hi:g}Y)",
        })
    return rows


def full_curve_change(tenors_a, yields_a, tenors_b, yields_b, eps_bp=BP_TICK):
    """All-node distribution plus local comparisons; endpoints are only a summary.

    Boundaries are the union of both dates' static turns, change-profile turns and
    the minimum/maximum node moves. Thus an interior-only move cannot disappear
    just because the later curve is monotone or both range endpoints are unchanged.
    """
    ta, ya = _check(tenors_a, yields_a)
    tb, yb = _check(tenors_b, yields_b)
    if ta != tb:
        raise DenseCurveError("comparison grids differ; no synthetic common grid is invented")
    moves = [_bp(a, b) for a, b in zip(ya, yb)]
    up = sum(v > eps_bp + 1e-12 for v in moves)
    down = sum(v < -eps_bp - 1e-12 for v in moves)
    flat = len(moves) - up - down
    if not up and not down:
        label = "全节点在描述容差内基本未动"
    elif up and down:
        label = "全范围存在上移与下移，属于混合变化"
    elif up:
        label = "部分或全部节点上移（未变节点单列）"
    else:
        label = "部分或全部节点下移（未变节点单列）"
    lo_i, hi_i = moves.index(min(moves)), moves.index(max(moves))
    bounds = set(segment_boundaries(ta, ya) + segment_boundaries(tb, yb))
    bounds.update(segment_boundaries(tb, [v / 100.0 for v in moves]))
    bounds.update((tb[lo_i], tb[hi_i], tb[0], tb[-1]))
    width = tb[-1] - tb[0]
    weighted = sum((b-a) * (u+v) / 2.0
                   for a,b,u,v in zip(tb,tb[1:],moves,moves[1:])) / width
    return {
        "label": label, "scope_range_y": [tb[0], tb[-1]],
        "n_nodes": len(tb), "up_nodes": up, "down_nodes": down,
        "within_tolerance_nodes": flat, "eps_bp": eps_bp,
        "min_move_bp": moves[lo_i], "min_move_at_y": tb[lo_i],
        "max_move_bp": moves[hi_i], "max_move_at_y": tb[hi_i],
        "tenor_weighted_mean_move_bp": weighted,
        "endpoints_unchanged_but_interior_moved": (
            abs(moves[0]) <= eps_bp + 1e-12 and abs(moves[-1]) <= eps_bp + 1e-12
            and bool(up or down)),
        "nodes": [{"tenor_y": t, "d_bp": v} for t,v in zip(tb,moves)],
        "boundaries_y": sorted(bounds),
        "regions": compare_regions(ta,ya,tb,yb,sorted(bounds),eps_bp),
        "note": "node counts are not tenor weights; mean is trapezoid tenor-weighted; thresholds describe only",
    }
