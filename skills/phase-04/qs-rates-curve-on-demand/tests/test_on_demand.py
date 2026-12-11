"""Focused regression tests for the new on-demand integration (stdlib only)."""
import math
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import ctd_on_demand as co
import dense_curve as dc
import fetch_rates as fr
import rates_curve as rc
from curve_tool import BondTerms, accrued_interest, dv01_per_100

DAY = date(2026, 11, 4)
DELIVERY = date(2026, 12, 14)
TERMS = dict(first_value_date='2020-01-01', issue_date='2019-12-30',
             maturity_date='2030-01-01', coupon_rate_pct=2.0,
             coupon_frequency_text='年', coupon_type='附息式固定利率')


def candidates(quotes=None, cf=.98, terms=None):
    basket = [dict(code_ib=code, bond_fullname=code, conversion_factor=cf)
              for code in ('A','B')]
    if quotes is None:
        quotes = {code: dict(clean_price=px, ytm_pct=2.0,
                            quote_time='2026-11-04 16:00:00')
                  for code,px in (('A',100.0),('B',99.0))}
    terms = terms or {code: dict(status='ok', terms=dict(TERMS)) for code in ('A','B')}
    return co.candidate_rows(basket,quotes,terms,DAY,DELIVERY,'T2612',105.0)


def legs():
    return [dict(contract=c, bond_code=c+'bond', dv01_per_lot=d, x=x,
                 rem_y=x, md=x*.9, cf=.9, product=c[0], bond_name=c,
                 futures_price=100.0, delivery_date=DELIVERY.isoformat())
            for c,d,x in [('TS2612',100.,2.),('TF2612',200.,5.),('T2612',400.,11.)]]


class DenseTests(unittest.TestCase):
    def test_four_old_nodes_equal_internal_shape_differs(self):
        t=[0,2,5,6,7,8,10,30,50]
        a=[1,1.1,1.3,1.4,1.5,1.6,1.8,2.3,2.5]
        b=a.copy(); b[4]=1.70
        self.assertEqual([a[t.index(x)] for x in (2,5,10,30)],
                         [b[t.index(x)] for x in (2,5,10,30)])
        self.assertNotEqual(dc.describe_range(t,a,0,50)['n_turning_points'],
                            dc.describe_range(t,b,0,50)['n_turning_points'])

    def test_endpoints_static_interior_moved_even_when_both_curves_monotone(self):
        t=[0,2,5,7,10,30,50]
        a=[1,1.1,1.3,1.5,1.8,2.3,2.5]
        b=a.copy(); b[3]+=.02
        self.assertEqual(dc.segment_boundaries(t,b),[0,50])
        result=dc.full_curve_change(t,a,t,b)
        self.assertTrue(result['endpoints_unchanged_but_interior_moved'])
        self.assertEqual(result['up_nodes'],1)
        self.assertIn(7,result['boundaries_y'])
        self.assertGreater(result['max_move_bp'],1.9)
        self.assertTrue(any(r['max_node_shift_bp']>1.9 for r in result['regions']))

    def test_irregular_grid_and_percent_to_bp_units(self):
        seg=dc.curve_segments([0,.125,1],[1,1.01,1.02])
        self.assertAlmostEqual(seg[0]['slope_bp_per_y'],2.)
        result=dc.full_curve_change([0,.125,1],[1,1,1], [0,.125,1],[1,1.01,1])
        self.assertAlmostEqual(result['max_move_bp'],1.)
        self.assertAlmostEqual(result['tenor_weighted_mean_move_bp'],.5)

    def test_flat_precision_compares_bp_not_percentage_points(self):
        result=dc.describe_range([0,1,2],[1,1.0005,1.001],0,2)
        self.assertNotIn('flat_within_tick',result['labels'])

    def test_full_extent_not_core_range(self):
        result=dc.full_curve_change([0,2,10,50],[1,1,1,1], [0,2,10,50],[1,1,1,1.03])
        self.assertEqual(result['scope_range_y'],[0,50])
        self.assertEqual(result['max_move_at_y'],50)
        self.assertIsNone(result['regions'][0]['statistical_reliability'])

    def test_no_invented_common_grid(self):
        with self.assertRaises(dc.DenseCurveError):
            dc.full_curve_change([0,1,2],[1,1,1],[0,1,3],[1,1,1])


class CtdTests(unittest.TestCase):
    def test_missing_value_date_not_issue_date_fallback(self):
        terms=dict(TERMS); terms.pop('first_value_date')
        built,why=co.build_terms(terms)
        self.assertIsNone(built); self.assertIn('not an accrual-date substitute',why)

    def test_real_coupon_frequency_and_accrual_date(self):
        annual,_=co.build_terms(TERMS)
        semi=dict(TERMS,coupon_frequency_text='半年')
        half,_=co.build_terms(semi)
        self.assertEqual(annual.issue_date,date(2020,1,1))
        self.assertEqual(annual.freq,1); self.assertEqual(half.freq,2)
        self.assertNotEqual(accrued_interest(annual,DAY),accrued_interest(half,DAY))

    def test_missing_frequency_excluded(self):
        bad=dict(TERMS); bad.pop('coupon_frequency_text')
        self.assertIsNone(co.build_terms(bad)[0])

    def test_dv01_field_adapter_cf_and_face_units(self):
        terms,_=co.build_terms(TERMS)
        per100=dv01_per_100(terms,DAY,.02)
        for product,face in [('TS',2_000_000),('TF',1_000_000),('T',1_000_000),('TL',1_000_000)]:
            risk=co.futures_risk(terms,DAY,2.,.8,product,face)
            self.assertAlmostEqual(risk['dv01_per_100_face'],per100)
            self.assertAlmostEqual(risk['futures_dv01_per_lot_cny_per_bp'],per100*(face/100)/.8)
            self.assertEqual(risk['price_point_multiplier_cny'],face/100)
            self.assertAlmostEqual(risk['cf_adjusted_risk_multiplier'],face/100/.8)
            self.assertGreater(risk['futures_dv01_per_lot_cny_per_bp'],0)

    def test_irr_maximum_not_first_row(self):
        rows=candidates(); result=co.select_ctd(rows,2)
        self.assertEqual(result['ctd']['bond_code'],'B')
        self.assertGreater(rows[1]['irr'],rows[0]['irr'])
        self.assertTrue(result.confirmed)

    def test_missing_quote_means_subset_not_full_basket(self):
        result=co.select_ctd(candidates({'A':dict(clean_price=100,ytm_pct=2.,quote_time='2026-11-04 16:00:00')}),2)
        self.assertFalse(result.confirmed)
        self.assertEqual(result['missing_quote_bonds'],['B'])
        self.assertIn('NOT a confirmed',result['coverage_note'])

    def test_stale_individual_quote_not_relabeled(self):
        rows=candidates({'A':dict(clean_price=100,ytm_pct=2.,quote_time='2026-11-03 16:00:00')})
        self.assertEqual(rows[0]['quote_date'],'2026-11-03')
        self.assertFalse(rows[0]['usable_for_ctd'])
        self.assertIsNone(rows[0]['irr'])
        self.assertEqual(co.select_ctd(rows,2)['status'],'no_usable_candidate')

    def test_same_day_but_different_time_not_strict_confirmation(self):
        q={code:dict(clean_price=100,ytm_pct=2.,quote_time=f'2026-11-04 {hour}:00:00')
           for code,hour in [('A','15'),('B','16')]}
        result=co.select_ctd(candidates(q),2)
        self.assertEqual(result['usable_count'],2); self.assertFalse(result.confirmed)

    def test_highest_irr_missing_risk_not_replaced_by_lower_irr_bond(self):
        q={code:dict(clean_price=px,ytm_pct=y,quote_time='2026-11-04 16:00:00')
           for code,px,y in [('A',100.,2.),('B',99.,None)]}
        result=co.select_ctd(candidates(q),2)
        self.assertEqual(result['ctd']['bond_code'],'B')
        self.assertFalse(result['ctd']['risk_available'])

    def test_invalid_cf_never_used(self):
        rows=candidates(cf=0)
        self.assertTrue(all(r['irr'] is None for r in rows))

    def test_interim_coupon_on_delivery_included(self):
        terms=BondTerms(date(2020,1,1),date(2030,1,1),.02,2)
        result=co.bond_irr(terms,100,date(2026,5,1),date(2026,7,1),100,1.)
        self.assertEqual(result['interim_coupon_count'],1)
        self.assertAlmostEqual(result['interim_coupon_cash'],1.)
        self.assertAlmostEqual(result['accrued_interest_delivery'],0.)


class StructureTests(unittest.TestCase):
    def test_no_budget_signed_butterfly_is_neutral_not_mechanical_121(self):
        result=[r for r in rc.build_structures(legs(),None,None,None,None) if r['kind']=='3leg'][0]
        self.assertEqual(result['signs'],[1,-1,1])
        self.assertTrue(all(a*b>0 for a,b in zip(result['signs'],result['continuous_lots'])))
        w=[n*g['dv01_per_lot'] for n,g in zip(result['continuous_lots'],legs())]
        self.assertAlmostEqual(sum(w),0.)
        self.assertAlmostEqual(sum(v*g['x'] for v,g in zip(w,legs())),0.)
        self.assertAlmostEqual(sum(abs(v) for v in w),1.)
        self.assertNotIn('integer_lots',result)
        self.assertNotAlmostEqual(abs(result['continuous_lots'][1]/result['continuous_lots'][0]),2.)

    def test_budget_feasible_uses_feasible_key_and_hard_limits(self):
        results=rc.build_structures(legs(),2400,0.,10,0.)
        feasible=[r for r in results if r.get('integer_feasible')]
        self.assertTrue(feasible)
        for r in feasible:
            self.assertLessEqual(r['integer_gross_dv01'],2400+1e-9)
            self.assertLessEqual(abs(r['integer_net_dv01']),1e-9)
            self.assertLessEqual(abs(r['integer_slope']),1e-9)
            self.assertTrue(all(abs(n)<=10 for n in r['integer_lots']))

    def test_budget_infeasible_none_residuals_no_round_none(self):
        for r in rc.build_structures(legs(),1,0.,1,0.):
            self.assertFalse(r['integer_feasible'])
            self.assertIsNone(r['integer_net_dv01']); self.assertIsNone(r['integer_slope'])
            self.assertNotIn('linear_stress_pnl_cny',r)
            self.assertTrue(r['integer_reason'])

    def test_budget_without_tolerances_is_not_sized(self):
        for r in rc.build_structures(legs(),1000,None,None,None):
            self.assertIn('not solvable',r['structure'])
            self.assertNotIn('integer_lots',r)

    def test_conditional_butterfly_and_corresponding_reference(self):
        t=[0,2,5,11,50]; a=[1,1.1,1.3,1.8,2.5]; b=[1,1.11,1.33,1.8,3.5]
        reads=rc.conditional_readings(legs(),t,a,t,b)
        pair=next(r for r in reads if r['structure_id']=='TS2612/TF2612' and r['direction']==1)
        self.assertAlmostEqual(pair['reference']['observed_change_bp'],2.)
        fly=next(r for r in reads if r['kind']=='3leg' and r['direction']==1)
        self.assertIn('butterfly',fly['expresses']); self.assertNotIn('steepener',fly['expresses'])
        self.assertAlmostEqual(fly['reference']['observed_change_bp'],3.-2./3.)
        reverse=next(r for r in reads if r['kind']=='3leg' and r['direction']==-1)
        self.assertEqual(reverse['signed_lots_per_unit_gross_dv01'],
                         [-v for v in fly['signed_lots_per_unit_gross_dv01']])

    def test_ratios_are_dv01_scaled_and_account_unknown(self):
        r=rc.standardised_ratios(legs())
        self.assertEqual([x['contracts_per_anchor_lot'] for x in r],[4.,2.,1.])
        s=rc.build_structures(legs(),None,None,None,None)[0]
        self.assertFalse(s['execution_checks']['trade_ready'])
        self.assertIsNone(s['execution_checks']['account_headroom_cny'])
        self.assertLess(s['linear_stress_pnl_cny']['adverse_leg_yields'],0.)


class FetchTests(unittest.TestCase):
    @staticmethod
    def xml(day='20261104'):
        return f'<dailydatas><dailydata><instrumentid>T2612</instrumentid><productid>T</productid><tradingday>{day}</tradingday><closeprice>110.14</closeprice><volume>12</volume></dailydata></dailydatas>'

    def test_daily_xml_own_date_and_price(self):
        r=fr.parse_futures_daily(self.xml())
        self.assertEqual(r['publish_date'],'2026-11-04')
        self.assertEqual(r['rows'][0]['close'],110.14)

    def test_finite_lookback_newer_failure_visible(self):
        with patch.object(fr,'_get',side_effect=['<html>not daily</html>',self.xml()]):
            r=fr.fetch_futures_daily(start='2026-11-05',max_lookback=2)
        self.assertTrue(r.ok); self.assertEqual(r['publish_date'],'2026-11-04')
        self.assertEqual([x['status'] for x in r['lookback_tried']],['fail','ok'])

    def test_failed_live_fetch_does_not_silently_load_stale_xml(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp); (root/'cffex_rtj_20261103.xml').write_text(self.xml('20261103'))
            result=fr.SourceResult(status='fail',rows=[],publish_date=None,error='unavailable')
            with patch.object(fr,'fetch_futures_daily',return_value=result):
                prices,_,meta=rc.load_futures_prices(raw_dir=root,fetch=True)
            self.assertEqual(prices,{}); self.assertEqual(meta['status'],'fail')

    def test_actual_contract_selection_not_hardcoded_month(self):
        rows=[dict(product='T',contract='T2612',volume=2,open_interest=100),
              dict(product='T',contract='T2703',volume=20,open_interest=10)]
        self.assertEqual(rc.choose_contracts(rows,'auto'),('T2703',))


if __name__=='__main__':
    unittest.main()
