"""Targeted tests for the two/three-leg curve portfolio solver (curve_tool section 2).

Bond pricing is covered by test_curve_tool.py and is not duplicated here.
"""

import json
import math
import unittest

import curve_tool as ct


def legs_pnl(legs, dy):
    """Independent recomputation of PnL = -sum_i w_i dy_i from the leg dicts."""
    return -sum(leg["weight"] * d for leg, d in zip(legs, dy))


class TestContinuous(unittest.TestCase):
    """Closed-form continuous weights and the level/slope identities."""

    def test_two_leg_dollar_neutral(self):
        r = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1200.0, 0.0, 10)
        c = r["continuous"]
        self.assertEqual(c["lots"], [6.0, -3.0])
        self.assertEqual(c["weight"], [600.0, -600.0])
        self.assertAlmostEqual(c["net"], 0.0, places=12)
        self.assertAlmostEqual(c["gross"], 1200.0, places=12)
        self.assertAlmostEqual(c["utilisation"], 1.0, places=12)
        # two legs are level-neutral but not slope-neutral unless x1 == x2
        self.assertAlmostEqual(c["slope"], 600.0 * (2.0 - 10.0), places=9)
        self.assertFalse(c["slope_neutral"])

    def test_three_leg_is_level_and_slope_neutral(self):
        x = [2.0, 5.0, 12.0]
        c = ct.solve_portfolio([100.0] * 3, x, 2000.0, 0.0, 10)["continuous"]
        self.assertAlmostEqual(c["net"], 0.0, places=9)
        self.assertAlmostEqual(c["slope"], 0.0, places=9)
        self.assertAlmostEqual(c["gross"], 2000.0, places=9)
        self.assertTrue(c["slope_neutral"])
        # explicit closed form (B/2) * [(x3-x2)/(x3-x1), -1, (x2-x1)/(x3-x1)] / D
        self.assertAlmostEqual(c["lots"][0], 1000.0 * 7.0 / 10.0 / 100.0, places=12)
        self.assertAlmostEqual(c["lots"][1], -10.0, places=12)
        self.assertAlmostEqual(c["lots"][2], 1000.0 * 3.0 / 10.0 / 100.0, places=12)
        self.assertAlmostEqual(c["unit_slope_pnl"], 0.0, places=9)

    def test_unit_slope_shock_pnl_equals_neg_slope(self):
        for d, x in (([100.0, 200.0], [2.0, 10.0]), ([100.0] * 3, [2.0, 5.0, 12.0])):
            with self.subTest(d=d):
                r = ct.solve_portfolio(d, x, 1200.0, 0.0, 10)
                self.assertAlmostEqual(ct.portfolio_scenario_pnl(r["continuous"]["weight"], x),
                                       -r["continuous"]["slope"], places=9)


class TestTwoLegInteger(unittest.TestCase):
    """Bounded integer search on two legs."""

    def test_integer_is_net_neutral_at_full_budget(self):
        r = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1200.0, 0.0, 10)
        i = r["integer"]
        self.assertTrue(i["feasible"])
        self.assertEqual(i["lots"], [6, -3])
        self.assertAlmostEqual(i["net"], 0.0, places=9)
        self.assertAlmostEqual(i["gross"], 1200.0, places=9)
        self.assertAlmostEqual(i["utilisation"], 1.0, places=9)
        self.assertIsNone(i["reason"])
        self.assertEqual([leg["weight"] for leg in i["legs"]], [600, -600])

    def test_domain_is_reported_not_guessed(self):
        dom = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1200.0, 0.0, 10)["domain"]
        self.assertEqual(dom["sign_pattern"], [1, -1])
        self.assertEqual(dom["per_leg_max_abs_lots"], [10, 6])  # min(max_lots, floor(B/D))
        self.assertEqual(dom["combinations_enumerated"], 60)
        self.assertEqual(dom["max_lots"], 10)
        self.assertEqual(dom["eps_slope"], None)


class TestThreeLegInteger(unittest.TestCase):
    """Three-leg simultaneously level- and slope-neutral lot vector."""

    D, X, B, M = [100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 10

    def test_simultaneous_neutrality(self):
        i = ct.solve_portfolio(self.D, self.X, self.B, 0.0, self.M, 0.0)["integer"]
        self.assertTrue(i["feasible"])
        self.assertEqual(i["lots"], [7, -10, 3])
        self.assertTrue(i["slope_constrained"])
        self.assertAlmostEqual(i["net"], 0.0, places=9)
        self.assertAlmostEqual(i["slope"], 0.0, places=9)
        self.assertAlmostEqual(i["gross"], 2000.0, places=9)

    def test_one_minus_two_one_is_not_slope_neutral_at_this_x(self):
        # 1:-2:1 is slope-neutral only for equally spaced x; x=[2,5,12] is not.
        slope = sum(w * xi for w, xi in zip([100.0, -200.0, 100.0], self.X))
        self.assertAlmostEqual(slope, 400.0, places=9)
        i = ct.solve_portfolio(self.D, self.X, self.B, 0.0, self.M, 0.0)["integer"]
        self.assertNotEqual(i["lots"], [1, -2, 1])

    def test_unconstrained_slope_is_flagged(self):
        r = ct.solve_portfolio(self.D, self.X, self.B, 0.0, self.M, None)
        self.assertFalse(r["integer"]["slope_constrained"])
        self.assertTrue(any("NOT guaranteed" in c for c in r["caveats"]))
        self.assertFalse(any("NOT guaranteed" in c
                             for c in ct.solve_portfolio(self.D, self.X, self.B, 0.0, self.M, 0.0)["caveats"]))


class TestDirection(unittest.TestCase):
    """`direction` is the explicit entry point for the opposite curve view."""

    def test_minus_one_flips_every_leg_and_pnl(self):
        kw = dict(eps_net=0.0, max_lots=10)
        up = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1200.0, direction=1, **kw)
        dn = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1200.0, direction=-1, **kw)
        self.assertEqual(up["integer"]["lots"], [6, -3])
        self.assertEqual(dn["integer"]["lots"], [-6, 3])
        self.assertEqual(dn["continuous"]["lots"], [-6.0, 3.0])
        self.assertEqual(dn["domain"]["sign_pattern"], [-1, 1])
        dy = [1.0, 1.0]
        self.assertAlmostEqual(legs_pnl(dn["integer"]["legs"], dy),
                               -legs_pnl(up["integer"]["legs"], dy), places=9)

    def test_three_leg_direction_flip(self):
        up = ct.solve_portfolio([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 0.0, 10, 0.0, 1)
        dn = ct.solve_portfolio([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 0.0, 10, 0.0, -1)
        self.assertEqual(dn["integer"]["lots"], [-7, 10, -3])
        self.assertEqual(dn["domain"]["sign_pattern"], [-1, 1, -1])
        self.assertAlmostEqual(up["integer"]["slope"], dn["integer"]["slope"], places=9)


class TestInfeasible(unittest.TestCase):
    """Infeasibility is reported with domain and reason; nothing is widened."""

    def test_indivisible_two_leg_budget(self):
        r = ct.solve_portfolio([100.0, 101.0], [2.0, 10.0], 600.0, 0.01, 2)
        i = r["integer"]
        self.assertFalse(i["feasible"])
        self.assertEqual(i["legs"], [])
        self.assertIsNone(i["net"])
        self.assertIsNone(i["gross"])
        self.assertIn("no nonzero signed lot vector", i["reason"])
        self.assertEqual(r["domain"]["per_leg_max_abs_lots"], [2, 2])
        self.assertEqual(r["domain"]["combinations_enumerated"], 4)
        # nothing silently relaxed
        self.assertEqual((r["budget"], r["eps_net"], r["max_lots"]), (600.0, 0.01, 2))

    def test_budget_below_one_lot(self):
        i = ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 50.0, 0.0, 5)["integer"]
        self.assertFalse(i["feasible"])
        self.assertIn("cannot fund one lot", i["reason"])
        self.assertEqual(i["lots"], [])


class TestInvariants(unittest.TestCase):
    """Every returned solution honours nonzero legs, hard budget, tolerances, lot cap."""

    def test_grid(self):
        cases = [
            ([100.0, 200.0], [2.0, 10.0], 1200.0, 0.0, 10, None),
            ([100.0, 200.0], [2.0, 10.0], 1200.0, 0.0, 3, None),
            ([100.0, 200.0], [2.0, 10.0], 900.0, 5.0, 4, None),
            ([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 0.0, 10, 0.0),
            ([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 0.0, 6, None),
            ([50.0, 120.0, 300.0], [0.5, 3.0, 10.0], 5000.0, 1.0, 8, 5.0),
            ([80.0, 80.0], [1.0, 3.0], 300.0, 0.0, 1, None),
        ]
        for d, x, b, eps, m, eps_slope in cases:
            for direction in (1, -1):
                with self.subTest(d=d, b=b, m=m, eps_slope=eps_slope, direction=direction):
                    r = ct.solve_portfolio(d, x, b, eps, m, eps_slope, direction)
                    i = r["integer"]
                    if not i["feasible"]:
                        continue
                    self.assertEqual(len(i["legs"]), len(d))
                    for leg in i["legs"]:
                        self.assertNotEqual(leg["lots"], 0)
                        self.assertIsInstance(leg["lots"], int)
                        self.assertLessEqual(abs(leg["lots"]), m)
                        self.assertAlmostEqual(leg["weight"], leg["lots"] * leg["dv01"], places=9)
                    gross = sum(abs(n * di) for n, di in zip(i["lots"], d))
                    net = sum(n * di for n, di in zip(i["lots"], d))
                    slope = sum(n * di * xi for n, di, xi in zip(i["lots"], d, x))
                    self.assertAlmostEqual(i["gross"], gross, places=9)
                    self.assertAlmostEqual(i["net"], net, places=9)
                    self.assertAlmostEqual(i["slope"], slope, places=9)
                    self.assertLessEqual(gross, b + 1e-9)
                    self.assertLessEqual(abs(net), r["eps_net"] + 1e-9)
                    if eps_slope is not None:
                        self.assertLessEqual(abs(slope), eps_slope + 1e-9)

    def test_scenarios_and_json_round_trip(self):
        r = ct.solve_portfolio([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 0.0, 10, 0.0,
                              scenarios={"parallel": [1.0, 1.0, 1.0], "slope": [2.0, 5.0, 12.0]})
        self.assertAlmostEqual(r["pnl"]["parallel"]["pnl"], 0.0, places=6)
        self.assertAlmostEqual(r["pnl"]["slope"]["pnl"], 0.0, places=6)
        again = json.loads(json.dumps(r))  # must be JSON-serialisable as delivered
        self.assertEqual(again["integer"]["lots"], r["integer"]["lots"])
        self.assertEqual(again["domain"], r["domain"])

    def test_deterministic(self):
        a = ct.solve_portfolio([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 1.0, 7, 3.0)
        b = ct.solve_portfolio([100.0] * 3, [2.0, 5.0, 12.0], 2000.0, 1.0, 7, 3.0)
        self.assertEqual(a["integer"], b["integer"])


class TestValidation(unittest.TestCase):
    """Four input-error families are rejected loudly."""

    def test_rejects_bad_dv01(self):
        bad_sets = (([0.0, 200.0], 2), ([-100.0, 200.0], 2), ([100.0, math.inf], 2),
                    ([100.0, math.nan], 2), ([100.0], 1), ([100.0] * 4, 4))
        for d, n in bad_sets:
            with self.subTest(d=d):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio(d, [1.0 + i for i in range(n)], 1000.0, 0.0, 5)
        with self.assertRaises(ct.PortfolioError):
            ct.solve_portfolio(100.0, [2.0, 10.0], 1000.0, 0.0, 5)

    def test_rejects_bad_x(self):
        for x in ([5.0, 5.0], [10.0, 2.0], [2.0, math.inf], [2.0, math.nan], [2.0, -math.inf]):
            with self.subTest(x=x):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio([100.0, 200.0], x, 1000.0, 0.0, 5)
        with self.assertRaises(ct.PortfolioError):
            ct.solve_portfolio([100.0] * 3, [2.0, 2.0, 12.0], 1000.0, 0.0, 5)

    def test_rejects_negative_budget_or_tolerance(self):
        for kw in ({"budget": -1.0, "eps_net": 0.0}, {"budget": 1000.0, "eps_net": -0.1},
                   {"budget": 1000.0, "eps_net": 0.0, "eps_slope": -0.1}):
            with self.subTest(kw=kw):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], kw["budget"],
                                       kw["eps_net"], 5, kw.get("eps_slope"))

    def test_rejects_bad_max_lots_and_scalars(self):
        for bad in (0, -3, 2.5, 2.0, True, "5", None):
            with self.subTest(bad=bad):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1000.0, 0.0, bad)
        for bad in ("1000", None, True):
            with self.subTest(bad=bad):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], bad, 0.0, 5)

    def test_rejects_bad_direction(self):
        for bad in (0, 2, 1.5, True, None, "1"):
            with self.subTest(bad=bad):
                with self.assertRaises(ct.PortfolioError):
                    ct.solve_portfolio([100.0, 200.0], [2.0, 10.0], 1000.0, 0.0, 5, None, bad)


if __name__ == "__main__":
    unittest.main()
