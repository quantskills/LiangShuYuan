"""ctd_on_demand - compute the CTD from official inputs, newest-first, no assumptions.

This module exists because the CTD is an OUTPUT, not an input. Nothing here may start
from an assumed CTD, a first basket row, the maximum conversion factor, or the
shortest bond. The required order is fixed:

    actual month contract
      -> official deliverable basket + official CF       (CFFEX, exchange published)
      -> each candidate bond's own traded quote          (Chinamoney, per-bond showDate)
      -> each candidate bond's static terms              (Chinamoney BondDetailInfo)
      -> per-bond invoice-implied IRR at the real delivery date
      -> CTD = highest IRR among bonds with COMPLETE inputs
      -> risk: remaining maturity, modified duration, per-lot DV01

The IRR calculation states its own assumptions, because a Treasury-futures IRR is only
meaningful alongside them:

  * delivery settlement date is taken from the contract's start-delivery date, i.e. the
    first day of the delivery window (an explicit modelling choice, not a fact about
    the actual delivery day a short would pick)
  * coupon cash flows strictly between the quote date and delivery are counted as
    interim coupons received by the bond holder; the quote is a clean price
  * day-count for the discounting is ACT/365 fixed on calendar days, stated as a
    simplification: China interbank Treasury accrual is ACT/ACT, so the IRR is an
    approximate comparative statistic for ranking bonds, NOT a precise carry figure
  * coupon frequency and the coupon schedule come from the source's own frequency field
    and maturity date; they are never guessed, and a bond whose frequency is missing is
    excluded rather than defaulted to semi-annual

A bond with any missing input is reported in ``excluded`` with its reason. Selecting the
maximum IRR over the remaining subset is then honestly labelled as such: if the quoted
subset is smaller than the official basket, the result is "max IRR within the quoted
subset", which is NOT a confirmed full-basket CTD, and the response says so.
"""
from __future__ import annotations

import math
from datetime import date, datetime

from curve_tool import (
    BP, BondError, BondTerms, accrued_interest, clean_price, dv01_per_100,
    futures_dv01, modified_duration,
)

__all__ = [
    "CtdError", "IRR_CONVENTIONS", "build_terms", "bond_irr", "candidate_rows",
    "select_ctd", "CtdResult",
]

# Stated once so every number can be traced to a convention rather than to folklore.
IRR_CONVENTIONS = {
    "delivery_date_rule": "first day of the contract's delivery window (start_delivery_date)",
    "interim_coupons": "included when a coupon date falls strictly after the quote date "
                       "and on or before delivery",
    "discounting_day_count": "ACT/365 fixed on calendar days",
    "day_count_simplification": "China interbank Treasury accrual is ACT/ACT; ACT/365 is "
                               "used here as a stated approximation so the IRR ranks "
                               "candidates consistently. It is a comparative statistic, "
                               "not a precise carry or financing rate.",
    "price_basis": "the traded clean price from the source; dirty price = clean + accrued "
                   "interest computed on the bond's own coupon schedule",
    "frequency_source": "the source's own coupon-frequency field; a missing or unsupported "
                        "value excludes the bond rather than assuming semi-annual",
    "excluded_from_ctd": "the CTD is the highest IRR among bonds with complete inputs only",
}

_FREQ_TEXT = {
    "年": 1, "每年": 1, "按年": 1, "annual": 1, "1": 1,
    "半年": 2, "每半年": 2, "semi-annual": 2, "semiannual": 2, "2": 2,
}


class CtdError(ValueError):
    """Raised when a CTD request cannot be answered from the supplied inputs."""


def _parse_date(value) -> date | None:
    if value is None:
        return None
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    text = str(value).strip()
    if not text or text in ("---", "-", "—"):
        return None
    for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def _frequency(terms: dict) -> int | None:
    """Map the source's own frequency wording onto a supported integer frequency."""
    raw = terms.get("coupon_frequency_text")
    if raw is None:
        return None
    key = str(raw).strip()
    if key in _FREQ_TEXT:
        return _FREQ_TEXT[key]
    return None


def build_terms(terms: dict) -> tuple[BondTerms | None, str | None]:
    """Build BondTerms from source terms, or return the exact reason it cannot be built."""
    # China Treasury accrual starts at 起息日 (first_value_date). issueDate is the
    # issuance business day and can be one day earlier, which would put the coupon
    # schedule off its own grid. A missing value date excludes the bond.
    issue = _parse_date(terms.get("first_value_date"))
    maturity = _parse_date(terms.get("maturity_date"))
    coupon = terms.get("coupon_rate_pct")
    if issue is None:
        return None, "first_value_date missing or unparsable; issue_date is not an accrual-date substitute"
    if maturity is None:
        return None, "maturity_date missing or unparsable"
    if coupon is None:
        return None, "coupon_rate_pct missing"
    freq = _frequency(terms)
    if freq is None:
        return None, (f"coupon frequency {terms.get('coupon_frequency_text')!r} is missing or "
                      "unsupported; it is not defaulted to semi-annual")
    try:
        coupon = float(coupon)
    except (ValueError, TypeError):
        return None, f"coupon {coupon!r}% is not a usable fixed rate"
    if not (0.0 < coupon / 100.0 < 1.0):
        return None, f"coupon {coupon!r}% is outside the supported fixed-rate range"
    try:
        return BondTerms(issue_date=issue, maturity_date=maturity,
                         coupon_rate=float(coupon) / 100.0, freq=freq), None
    except BondError as exc:
        return None, f"unsupported coupon schedule: {exc}"


def _coupon_dates(terms: BondTerms) -> list[date]:
    """The bond's own regular coupon schedule, excluding any on/before issue."""
    return [d for d in terms.schedule if d > terms.issue_date]


def bond_irr(terms: BondTerms, clean_px: float, quote_date: date,
             delivery_date: date, futures_price: float,
             conversion_factor: float) -> dict:
    """Implied repo rate (bond-futures IRR) for one deliverable bond.

    The trade being measured: buy the bond at its quoted dirty price, finance it, deliver
    it into the futures at the delivery date, and receive the exchange invoice plus any
    coupons paid in the interim. The annualised return on the dirty price is the IRR.

        proceeds = F * CF + AI(delivery) + interim coupons
        IRR      = (proceeds / dirty_price - 1) * 365 / days

    This is the standard single-period, simple-interest implied repo rate. It is NOT
    compounded, and it assumes the interim coupons are received but not reinvested. Both
    points are stated in IRR_CONVENTIONS rather than hidden.
    """
    if not (clean_px and clean_px > 0.0):
        raise CtdError(f"clean price must be positive; got {clean_px!r}")
    if not (futures_price and futures_price > 0.0):
        raise CtdError(f"futures price must be positive; got {futures_price!r}")
    if not (conversion_factor and conversion_factor > 0.0):
        raise CtdError(f"conversion factor must be positive; got {conversion_factor!r}")
    if not delivery_date > quote_date:
        raise CtdError(
            f"delivery {delivery_date} must be after the quote date {quote_date}")

    ai_quote = accrued_interest(terms, quote_date)
    dirty = clean_px + ai_quote
    if dirty <= 0.0:
        raise CtdError(f"dirty price must be positive; got {dirty!r}")

    interim = [d for d in _coupon_dates(terms) if quote_date < d <= delivery_date]
    coupon_amount = 100.0 * terms.coupon_rate / terms.freq
    interim_cash = coupon_amount * len(interim)
    ai_delivery = accrued_interest(terms, delivery_date)
    invoice = futures_price * conversion_factor + ai_delivery

    days = (delivery_date - quote_date).days
    proceeds = invoice + interim_cash
    irr = (proceeds / dirty - 1.0) * 365.0 / days

    return {
        "clean_price": clean_px,
        "accrued_interest_quote": ai_quote,
        "dirty_price": dirty,
        "futures_price": futures_price,
        "conversion_factor": conversion_factor,
        "invoice_price_dirty": invoice,
        "delivery_date": delivery_date.isoformat(),
        "quote_date": quote_date.isoformat(),
        "days_to_delivery": days,
        "interim_coupon_count": len(interim),
        "interim_coupons": [d.isoformat() for d in interim],
        "interim_coupon_cash": interim_cash,
        "accrued_interest_delivery": ai_delivery,
        "proceeds": proceeds,
        "irr": irr,
        "irr_pct": irr * 100.0,
        "irr_solved": math.isfinite(irr),
        "formula": "(F*CF + AI(delivery) + interim coupons) / dirty - 1, x 365/days",
        "note": None,
    }


def candidate_rows(basket: list[dict], quotes: dict, terms_by_code: dict,
                   quote_date: date, delivery_date: date,
                   contract: str, futures_price: float) -> list[dict]:
    """One row per OFFICIAL basket bond, with the exact reason any input is unusable."""
    rows = []
    for entry in basket:
        code = entry.get("code_ib")
        row = {
            "contract": contract,
            "bond_code": code,
            "bond_name": entry.get("bond_fullname"),
            "conversion_factor": entry.get("conversion_factor"),
            "basket_maturity_date": entry.get("basket_maturity_date"),
            "has_quote": False,
            "has_terms": False,
            "usable_for_ctd": False,
            "excluded_reason": None,
            "quote_time": None,
            "clean_price": None,
            "ytm_pct": None,
            "remaining_maturity_y": None,
            "modified_duration": None,
            "dv01_per_100": None,
            "risk_available": False,
            "risk_excluded_reason": None,
            "quote_date": None,
            "futures_price_date": quote_date.isoformat() if quote_date else None,
            "same_trade_date": False,
            "irr": None,
        }
        quote = quotes.get(code)
        if quote is None:
            row["excluded_reason"] = "no interbank quote for this basket bond in the snapshot"
            rows.append(row)
            continue
        row["has_quote"] = True
        row["quote_time"] = quote.get("quote_time")
        row["clean_price"] = quote.get("clean_price")
        row["ytm_pct"] = quote.get("ytm_pct")
        bond_date = _parse_date(str(row["quote_time"] or "")[:10])
        row["quote_date"] = bond_date.isoformat() if bond_date else None
        row["same_trade_date"] = bond_date == quote_date and bond_date is not None
        if bond_date is None:
            row["excluded_reason"] = "individual quote_time is missing or has no usable date"
            rows.append(row)
            continue
        if not row["same_trade_date"]:
            row["excluded_reason"] = (
                f"bond quote date {bond_date} != futures price date {quote_date}; "
                "cross-date IRR is unknown, not a current comparable candidate")
            rows.append(row)
            continue

        term_payload = terms_by_code.get(code) or {}
        term_status = term_payload.get("status")
        if term_status != "ok":
            row["excluded_reason"] = (
                f"static terms unavailable ({term_status}: {term_payload.get('error')})")
            rows.append(row)
            continue
        row["has_terms"] = True
        terms, why = build_terms(term_payload["terms"])
        if terms is None:
            row["excluded_reason"] = why
            rows.append(row)
            continue

        clean_px = row["clean_price"]
        if clean_px is None or clean_px <= 0.0:
            row["excluded_reason"] = "quote has no usable clean price"
            rows.append(row)
            continue

        maturity = terms.maturity_date
        row["remaining_maturity_y"] = (maturity - quote_date).days / 365.0
        cf = entry.get("conversion_factor")
        if cf is None or cf <= 0.0:
            row["excluded_reason"] = f"official conversion factor unusable: {cf!r}"
            rows.append(row)
            continue
        try:
            irr = bond_irr(terms, clean_px, quote_date, delivery_date,
                           futures_price, float(cf))
        except (CtdError, BondError) as exc:
            row["excluded_reason"] = f"IRR not computable: {exc}"
            rows.append(row)
            continue
        row.update({
            "irr": irr["irr"],
            "irr_detail": irr,
        })
        if not irr["irr_solved"]:
            row["excluded_reason"] = irr["note"]
            rows.append(row)
            continue

        # Risk inputs, computed only for bonds that actually produced an IRR so that no
        # risk number exists without the terms behind it. The YTM used is the source's
        # own quoted yield: the price-implied yield is not invented here.
        row["usable_for_ctd"] = True
        ytm = row["ytm_pct"]
        if ytm is None:
            row["risk_excluded_reason"] = "quote has no usable YTM for risk"
            rows.append(row)
            continue
        y = float(ytm) / 100.0
        try:
            row["modified_duration"] = modified_duration(terms, quote_date, y)
            row["dv01_per_100"] = dv01_per_100(terms, quote_date, y)
            row["risk_available"] = True
        except BondError as exc:
            row["risk_excluded_reason"] = f"risk not computable: {exc}"
        rows.append(row)
    return rows


class CtdResult(dict):
    """CTD selection plus the coverage statement that qualifies it."""

    @property
    def confirmed(self) -> bool:
        return self["ctd_is_full_basket_confirmed"]


def select_ctd(rows: list[dict], basket_size: int) -> CtdResult:
    """Pick the highest-IRR usable bond and state exactly how complete that is."""
    usable = [r for r in rows if r["usable_for_ctd"] and r["irr"] is not None]
    quoted = [r for r in rows if r["has_quote"]]
    missing = [r["bond_code"] for r in rows if not r["has_quote"]]
    excluded = [{"bond_code": r["bond_code"], "reason": r["excluded_reason"]}
                for r in rows if not r["usable_for_ctd"]]
    if not usable:
        return CtdResult(
            status="no_usable_candidate", ctd=None, ranked=[],
            full_basket_size=basket_size, quoted_count=len(quoted),
            usable_count=0, missing_quote_bonds=missing, excluded=excluded,
            ctd_is_full_basket_confirmed=False,
            coverage_note="no basket bond had a complete set of inputs, so no CTD exists "
                          "for this contract in this snapshot",
        )

    ranked = sorted(usable, key=lambda r: (-r["irr"], r["bond_code"]))
    ctd = ranked[0]
    common_times = {r["quote_time"] for r in usable}
    confirmed = (len(usable) == basket_size and not missing and len(common_times) == 1
                 and all(r.get("same_trade_date") for r in usable))
    for r in rows:
        r["is_ctd"] = r["bond_code"] == ctd["bond_code"] and r["usable_for_ctd"]
    return CtdResult(
        status="ok", ctd=ctd, ranked=ranked,
        full_basket_size=basket_size, quoted_count=len(quoted),
        usable_count=len(usable), missing_quote_bonds=missing, excluded=excluded,
        ctd_is_full_basket_confirmed=confirmed,
        coverage_note=(
            f"Highest model IRR in this observed snapshot among {len(usable)} of {basket_size} official basket "
            f"bonds with complete inputs"
            + ("" if confirmed else
               "; quotes may differ in time; this is max IRR within the quoted/usable subset, NOT a confirmed "
               "full-basket CTD")
        ),
        irr_conventions=dict(IRR_CONVENTIONS),
    )


def futures_risk(terms: BondTerms, quote_date: date, ytm_pct: float, cf: float,
                 product: str, face_value: float) -> dict:
    """Per-lot futures DV01 for the selected CTD, with the units named explicitly."""
    payload = futures_dv01(terms, quote_date, float(ytm_pct) / 100.0, cf,
                           face_value=face_value)
    return {
        "product": product,
        "face_value_cny": face_value,
        "price_multiplier": face_value / 100.0,
        "conversion_factor": cf,
        "dv01_per_100_face": payload.per_100,
        "futures_dv01_per_lot_cny_per_bp": payload.per_contract,
        "price_point_multiplier_cny": payload.factor,
        "cf_adjusted_risk_multiplier": payload.factor / payload.cf,
        "dv01_basis": payload.basis,
        "formula": "DV01_per_lot = DV01_per_100 * (face_value / 100) / CF",
        "units": "元 per lot per basis point",
    }
