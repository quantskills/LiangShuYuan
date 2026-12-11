"""Targeted tests for curve_tool. Every bond term here is SYNTHETIC, not real CTD data.

Run:  python3 -m unittest -v test_curve_tool.py
"""
import math
import unittest
from datetime import date

from curve_tool import (
    BP, BondError, BondTerms, accrued_interest, clean_price, dirty_price,
    dv01_per_100, futures_dv01, modified_duration, position_pnl,
)

# Synthetic benchmark: annual coupon 3%, yield 3%, settled ON a coupon date, 10 full years left.
TEN_YEAR = BondTerms(issue_date=date(2020, 12, 15), maturity_date=date(2030, 12, 15),
                     coupon_rate=0.03, freq=1)
SETTLE_ON_COUPON = date(2020, 12, 15)
SETTLE_MID = date(2025, 6, 15)


class TestParPricing(unittest.TestCase):
    def test_price_is_100_at_par_on_coupon_date(self):
        self.assertAlmostEqual(dirty_price(TEN_YEAR, SETTLE_ON_COUPON, 0.03), 100.0, places=10)
        self.assertAlmostEqual(clean_price(TEN_YEAR, SETTLE_ON_COUPON, 0.03), 100.0, places=10)

    def test_accrued_interest_zero_on_coupon_date(self):
        self.assertAlmostEqual(accrued_interest(TEN_YEAR, SETTLE_ON_COUPON), 0.0, places=12)

    def test_analytic_modified_duration_benchmark(self):
        expected = (1 - 1.03 ** -10) / 0.03          # 8.530202...
        self.assertAlmostEqual(expected, 8.5302028, places=6)
        self.assertAlmostEqual(modified_duration(TEN_YEAR, SETTLE_ON_COUPON, 0.03), expected, places=8)


class TestFuturesDv01Units(unittest.TestCase):
    """The critical unit guard: 1,000,000 face must give ~853 元/bp, never ~8.53 元/bp."""

    def test_per_contract_dv01_is_about_853_yuan_per_bp(self):
        r = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        self.assertAlmostEqual(r.per_contract, 853.02, delta=0.01)
        self.assertGreater(r.per_contract, 800,
                           "face-value unit check failed: result is on a per-100 scale")

    def test_per_100_dv01_is_about_0_0853(self):
        r = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        self.assertAlmostEqual(r.per_100, 0.0853, delta=1e-4)

    def test_price_multiplier_basis_matches_face_value_basis(self):
        a = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        b = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, price_multiplier=10_000)
        self.assertAlmostEqual(a.per_contract, b.per_contract, places=12)

    def test_ts_face_value_2m_doubles_tt(self):
        a = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=2_000_000)
        b = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        self.assertAlmostEqual(a.per_contract, 2 * b.per_contract, places=10)

    def test_dv01_is_central_difference_of_clean_price(self):
        r = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        manual = (clean_price(TEN_YEAR, SETTLE_ON_COUPON, 0.03 - BP)
                  - clean_price(TEN_YEAR, SETTLE_ON_COUPON, 0.03 + BP)) / 2
        self.assertAlmostEqual(r.per_100, manual, places=12)

    def test_dv01_near_face_x_modified_duration(self):
        # 1e6 face, 1bp: DV01 ~= 1e6 * MD * 1bp = 853.02 元/bp for MD = 8.5302
        r = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        md = modified_duration(TEN_YEAR, SETTLE_ON_COUPON, 0.03)
        self.assertAlmostEqual(r.per_contract, 1_000_000 * md * BP, delta=0.5)


class TestDirectionAndAi(unittest.TestCase):
    def test_price_falls_when_yield_rises(self):
        base = clean_price(TEN_YEAR, SETTLE_MID, 0.03)
        self.assertLess(clean_price(TEN_YEAR, SETTLE_MID, 0.03 + BP), base)
        self.assertGreater(clean_price(TEN_YEAR, SETTLE_MID, 0.03 - BP), base)

    def test_positive_dv01_and_long_loses_on_selloff(self):
        d = dv01_per_100(TEN_YEAR, SETTLE_MID, 0.03)
        self.assertGreater(d, 0)
        per_lot = d * 10_000
        self.assertLess(position_pnl(10, per_lot, 1.0), 0)
        self.assertAlmostEqual(position_pnl(10, per_lot, -1.0), -position_pnl(10, per_lot, 1.0))

    def test_clean_equals_dirty_minus_ai(self):
        for settle in (SETTLE_ON_COUPON, SETTLE_MID, date(2027, 3, 1), date(2030, 12, 1)):
            ai = accrued_interest(TEN_YEAR, settle)
            self.assertAlmostEqual(clean_price(TEN_YEAR, settle, 0.032),
                                   dirty_price(TEN_YEAR, settle, 0.032) - ai, places=10)

    def test_ai_resets_to_zero_at_each_coupon_date(self):
        for cd in (date(2021, 12, 15), date(2022, 12, 15), date(2029, 12, 15)):
            self.assertAlmostEqual(accrued_interest(TEN_YEAR, cd), 0.0, places=12)

    def test_ai_annual_full_period_one_day_before_coupon(self):
        ai = accrued_interest(TEN_YEAR, date(2021, 12, 14))
        self.assertAlmostEqual(ai, 3.0 * 364 / 365, places=10)


class TestSemiAnnual(unittest.TestCase):
    SEMI = BondTerms(issue_date=date(2020, 12, 15), maturity_date=date(2030, 12, 15),
                     coupon_rate=0.03, freq=2)
    SEMI_START = date(2020, 12, 15)

    def test_par_on_coupon_date(self):
        self.assertAlmostEqual(dirty_price(self.SEMI, self.SEMI_START, 0.03), 100.0, places=10)

    def test_ai_inside_a_semi_period(self):
        # 2025-08-15 lies strictly inside the 2025-06-15 .. 2025-12-15 period (2025-06-15 is a
        # coupon date, so AI there would be 0 -- do not compare halves at a coupon date).
        settle = date(2025, 8, 15)
        elapsed = (settle - date(2025, 6, 15)).days
        period = (date(2025, 12, 15) - date(2025, 6, 15)).days
        self.assertAlmostEqual(accrued_interest(self.SEMI, settle),
                               0.03 / 2 * 100 * elapsed / period, places=10)

    def test_ai_zero_at_semi_coupon_dates(self):
        for cd in (date(2021, 6, 15), date(2025, 6, 15), date(2029, 12, 15)):
            self.assertAlmostEqual(accrued_interest(self.SEMI, cd), 0.0, places=12)

    def test_semi_analytic_modified_duration_benchmark(self):
        # (1 - 1.015^-20) / 0.03 = 8.5843...  -- slightly LONGER than the annual 8.5302,
        # so assert the analytic value, not "semi < annual".
        expected = (1 - 1.015 ** -20) / 0.03
        self.assertAlmostEqual(expected, 8.5843, places=4)
        got = modified_duration(self.SEMI, self.SEMI_START, 0.03)
        self.assertAlmostEqual(got, expected, places=6)
        self.assertGreater(got, modified_duration(TEN_YEAR, SETTLE_ON_COUPON, 0.03))

    def test_semi_dv01_analytic(self):
        r = futures_dv01(self.SEMI, self.SEMI_START, 0.03, cf=1.0, face_value=1_000_000)
        self.assertAlmostEqual(r.per_contract, 1_000_000 * (1 - 1.015 ** -20) / 0.03 * BP, delta=0.5)

    def test_explicit_regular_schedule_accepted(self):
        dates = [date(2030 - k, 12, 15) for k in range(10)][::-1]
        t = BondTerms(issue_date=date(2020, 12, 15), maturity_date=date(2030, 12, 15),
                      coupon_rate=0.03, freq=1, coupon_dates=dates)
        self.assertAlmostEqual(clean_price(t, SETTLE_ON_COUPON, 0.03), 100.0, places=10)


class TestCfScaling(unittest.TestCase):
    def test_doubling_cf_halves_dv01(self):
        a = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, face_value=1_000_000)
        b = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=2.0, face_value=1_000_000)
        self.assertAlmostEqual(b.per_contract, a.per_contract / 2, places=10)

    def test_cf_inverse_scaling(self):
        a = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=0.93, face_value=1_000_000)
        b = futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.86, face_value=1_000_000)
        self.assertAlmostEqual(a.per_contract, 2 * b.per_contract, places=9)

    def test_negative_zero_and_none_cf_rejected(self):
        for bad in (-0.93, 0.0, -1.0, None):
            with self.assertRaises(BondError, msg=f"cf={bad!r} should be rejected"):
                futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=bad, face_value=1_000_000)

    def test_non_numeric_cf_rejected(self):
        for bad in ("0.93", [0.93], True):
            with self.assertRaises(BondError, msg=f"cf={bad!r} should be rejected"):
                futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=bad, face_value=1_000_000)

    def test_both_or_neither_factor_basis_rejected(self):
        with self.assertRaises(BondError):
            futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0)
        with self.assertRaises(BondError):
            futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0,
                         face_value=1_000_000, price_multiplier=10_000)


class TestNonFiniteInputsRejected(unittest.TestCase):
    """Review item 4: inf/nan must not silently produce 0, inf, or complex risk."""

    def test_infinite_cf_rejected(self):
        for bad in (math.inf, -math.inf, math.nan):
            with self.assertRaises(BondError, msg=f"cf={bad!r} should be rejected"):
                futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=bad, face_value=1_000_000)

    def test_infinite_face_and_multiplier_rejected(self):
        for kw in ({"face_value": math.inf}, {"face_value": math.nan},
                   {"price_multiplier": math.inf}, {"price_multiplier": math.nan}):
            with self.assertRaises(BondError, msg=f"{kw} should be rejected"):
                futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, **kw)

    def test_non_positive_face_and_multiplier_rejected(self):
        for kw in ({"face_value": 0}, {"face_value": -1_000_000},
                   {"price_multiplier": 0}, {"price_multiplier": -10_000}):
            with self.assertRaises(BondError, msg=f"{kw} should be rejected"):
                futures_dv01(TEN_YEAR, SETTLE_ON_COUPON, 0.03, cf=1.0, **kw)

    def test_non_finite_yield_rejected(self):
        for bad in (math.inf, math.nan, -math.inf):
            with self.assertRaises(BondError, msg=f"yield={bad!r} should be rejected"):
                dirty_price(TEN_YEAR, SETTLE_ON_COUPON, bad)

    def test_yield_outside_valid_compounding_range_rejected(self):
        # m=2: 1 + y/2 <= 0  <=>  y <= -2 ; m=1: y <= -1
        semi = BondTerms(date(2020, 12, 15), date(2030, 12, 15), 0.03, freq=2)
        with self.assertRaises(BondError):
            dirty_price(semi, date(2020, 12, 15), -2.0)
        with self.assertRaises(BondError):
            dirty_price(TEN_YEAR, SETTLE_ON_COUPON, -1.0)
        # just inside the range must still work and stay real
        self.assertTrue(math.isfinite(dirty_price(semi, date(2020, 12, 15), -1.99)))

    def test_non_finite_coupon_rate_rejected(self):
        for bad in (math.inf, math.nan):
            with self.assertRaises(BondError, msg=f"coupon={bad!r} should be rejected"):
                BondTerms(date(2020, 1, 1), date(2030, 1, 1), bad)


class TestSettlementValidation(unittest.TestCase):
    """Review item 3: validation must sit on the shared cash-flow entry point."""

    def test_settle_before_issue_rejected_by_every_price_function(self):
        early = date(2019, 1, 1)
        for fn in (lambda: accrued_interest(TEN_YEAR, early),
                   lambda: dirty_price(TEN_YEAR, early, 0.03),
                   lambda: clean_price(TEN_YEAR, early, 0.03),
                   lambda: dv01_per_100(TEN_YEAR, early, 0.03),
                   lambda: modified_duration(TEN_YEAR, early, 0.03)):
            with self.assertRaises(BondError):
                fn()

    def test_settle_on_maturity_rejected(self):
        mat = TEN_YEAR.maturity_date
        for fn in (lambda: dirty_price(TEN_YEAR, mat, 0.03),
                   lambda: modified_duration(TEN_YEAR, mat, 0.03),
                   lambda: accrued_interest(TEN_YEAR, mat)):
            with self.assertRaises(BondError):
                fn()

    def test_settle_after_maturity_rejected(self):
        for fn in (lambda: dirty_price(TEN_YEAR, date(2031, 1, 1), 0.03),
                   lambda: accrued_interest(TEN_YEAR, date(2031, 1, 1))):
            with self.assertRaises(BondError):
                fn()

    def test_last_valid_settlement_day_is_accepted(self):
        self.assertTrue(math.isfinite(dirty_price(TEN_YEAR, date(2030, 12, 14), 0.03)))


class TestScheduleRegularity(unittest.TestCase):
    """Review items 1 and 2: exact-calendar regularity, no KeyError, no month-end drift."""

    def test_single_period_explicit_schedule_is_valid(self):
        # Review item 1: one coupon date means an empty gap set; must not raise KeyError.
        t = BondTerms(issue_date=date(2020, 12, 15), maturity_date=date(2021, 12, 15),
                      coupon_rate=0.03, freq=1, coupon_dates=[date(2021, 12, 15)])
        self.assertEqual(t.schedule, (date(2021, 12, 15),))
        self.assertAlmostEqual(clean_price(t, date(2020, 12, 15), 0.03), 100.0, places=10)
        # and the implicit single-period schedule must behave identically
        t2 = BondTerms(date(2020, 12, 15), date(2021, 12, 15), 0.03, freq=1)
        self.assertEqual(t.schedule, t2.schedule)

    def test_implicit_one_day_short_first_period_rejected(self):
        # issue + 12m = 2026-01-02 != maturity 2026-01-01 -> one-day short stub
        with self.assertRaises(BondError):
            BondTerms(date(2025, 1, 2), date(2026, 1, 1), 0.03, freq=1)

    def test_implicit_one_day_long_first_period_rejected(self):
        with self.assertRaises(BondError):
            BondTerms(date(2025, 1, 1), date(2026, 1, 2), 0.03, freq=1)

    def test_explicit_one_day_long_first_period_rejected(self):
        # Review item 2: month counts match but real dates do not.
        with self.assertRaises(BondError):
            BondTerms(date(2024, 1, 1), date(2026, 1, 2), 0.03, freq=1,
                      coupon_dates=[date(2025, 1, 2), date(2026, 1, 2)])

    def test_explicit_one_day_short_first_period_rejected(self):
        with self.assertRaises(BondError):
            BondTerms(date(2024, 1, 2), date(2026, 1, 1), 0.03, freq=1,
                      coupon_dates=[date(2025, 1, 1), date(2026, 1, 1)])

    def test_month_end_schedule_does_not_drift(self):
        # Review item 2 counterexample: must stay on Aug-31, not drift to Aug-28.
        t = BondTerms(issue_date=date(2024, 8, 31), maturity_date=date(2026, 8, 31),
                      coupon_rate=0.03, freq=2)
        self.assertEqual(t.schedule, (date(2025, 2, 28), date(2025, 8, 31),
                                      date(2026, 2, 28), date(2026, 8, 31)))
        self.assertIn(date(2025, 8, 31), t.schedule)
        self.assertNotIn(date(2025, 8, 28), t.schedule)

    def test_month_end_annual_schedule(self):
        t = BondTerms(date(2024, 2, 29), date(2028, 2, 29), 0.03, freq=1)
        self.assertEqual(t.schedule, (date(2025, 2, 28), date(2026, 2, 28),
                                      date(2027, 2, 28), date(2028, 2, 29)))

    def test_irregular_explicit_schedule_rejected(self):
        with self.assertRaises(BondError):
            BondTerms(date(2020, 12, 15), date(2030, 12, 15), 0.03, freq=1,
                      coupon_dates=[date(2021, 6, 15), date(2022, 12, 15), date(2030, 12, 15)])

    def test_last_coupon_date_must_equal_maturity(self):
        with self.assertRaises(BondError):
            BondTerms(date(2020, 12, 15), date(2030, 12, 15), 0.03, freq=1,
                      coupon_dates=[date(2021, 12, 15), date(2029, 12, 15)])

    def test_empty_explicit_schedule_rejected(self):
        with self.assertRaises(BondError):
            BondTerms(date(2020, 12, 15), date(2030, 12, 15), 0.03, freq=1, coupon_dates=[])


class TestUnsupportedRejected(unittest.TestCase):
    def test_bad_frequency(self):
        for f in (0, 3, 4, 12, -1):
            with self.assertRaises(BondError, msg=f"freq={f} should be rejected"):
                BondTerms(date(2020, 1, 1), date(2030, 1, 1), 0.03, freq=f)

    def test_zero_and_negative_coupon_rejected(self):
        for c in (0.0, -0.01):
            with self.assertRaises(BondError, msg=f"coupon={c} should be rejected"):
                BondTerms(date(2020, 1, 1), date(2030, 1, 1), c)

    def test_maturity_not_after_issue(self):
        for mat in (date(2020, 1, 1), date(2019, 1, 1)):
            with self.assertRaises(BondError):
                BondTerms(date(2020, 1, 1), mat, 0.03)


if __name__ == "__main__":
    unittest.main(verbosity=2)
