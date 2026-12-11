"""No network, data-vendor, backtesting engine or external package needed."""
import csv
import json
import shutil
import uuid
import unittest
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from rankflip import load, run
from verify import verify

ROOT = Path(__file__).resolve().parents[1]


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        self.path = ROOT/'_test_scratch'/uuid.uuid4().hex
        self.path.mkdir(parents=True)
        self.addCleanup(shutil.rmtree, self.path)
        self.cpath = self.path/'config.json'
        self.dpath = self.path/'daily.csv'
        shutil.copyfile(ROOT/'examples/flip/config.json', self.cpath)
        shutil.copyfile(ROOT/'examples/flip/daily.csv', self.dpath)
        self.out = self.path/'result'

    def config(self):
        return json.loads(self.cpath.read_text(encoding='utf-8'))

    def setconfig(self, obj):
        self.cpath.write_text(json.dumps(obj), encoding='utf-8')

    def changerows(self, change):
        with self.dpath.open(encoding='utf-8', newline='') as f:
            r = csv.DictReader(f)
            fields, rows = r.fieldnames, list(r)
        rows = change(rows)
        with self.dpath.open('w', encoding='utf-8', newline='') as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader(); w.writerows(rows)

    def test_flip_fixture(self):
        d = run(self.cpath, self.dpath, self.out)
        verify(self.cpath, self.dpath, self.out)
        self.assertEqual((d['descriptive_class'], d['raw_rank_flips']), ('flip', 2))
        self.assertTrue((self.out/'effects.csv').is_file())
        with (self.out/'paired_daily.csv').open(encoding='utf-8') as f:
            self.assertEqual(len(list(csv.DictReader(f))), 18)

    def test_stable_fixture(self):
        c, d = ROOT/'examples/stable/config.json', ROOT/'examples/stable/daily.csv'
        result = run(c, d, self.out)
        verify(c, d, self.out)
        self.assertEqual((result['descriptive_class'], result['raw_rank_flips']), ('stable', 0))
        self.assertFalse((self.out/'effects.csv').exists())

    def test_incomparable_universe_rejected(self):
        with self.assertRaisesRegex(ValueError, 'INCOMPARABLE: universe'):
            load(ROOT/'examples/incomparable/config.json', ROOT/'examples/stable/daily.csv')

    def test_mismatched_calendar_rejected(self):
        c = self.config(); c['min_periods']=5; self.setconfig(c)
        self.changerows(lambda rows: [r for r in rows if not (r['strategy_id']=='A' and r['scenario_id']=='new' and r['date']=='2025-01-01')])
        with self.assertRaisesRegex(ValueError, 'INCOMPARABLE: calendar'):
            load(self.cpath, self.dpath)

    def test_intersection_policy_audits_dropped_dates(self):
        c = self.config(); c['pairing_policy']='intersection'; c['min_overlap_ratio']=0.8; c['min_periods']=5; self.setconfig(c)
        self.changerows(lambda rows: [r for r in rows if not (r['strategy_id']=='A' and r['scenario_id']=='new' and r['date']=='2025-01-01')])
        d = run(self.cpath, self.dpath, self.out)
        verify(self.cpath, self.dpath, self.out)
        self.assertEqual(d['periods'], 5)
        self.assertIn('2025-01-01', json.loads((self.out/'coverage.json').read_text(encoding='utf-8'))['dropped_dates_by_slice']['A|old'])

    def test_duplicate_record_rejected(self):
        self.changerows(lambda rows: rows+[rows[0]])
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            load(self.cpath, self.dpath)

    def test_invalid_monetary_bridge_rejected(self):
        def edit(rows):
            rows[0]['net_pnl']='999'; return rows
        self.changerows(edit)
        with self.assertRaisesRegex(ValueError, 'reconciliation'):
            load(self.cpath, self.dpath)

    def test_invalid_two_by_two_metadata_rejected(self):
        c = self.config(); c['scenarios']['execution_only']['execution']='same-period'; self.setconfig(c)
        with self.assertRaisesRegex(ValueError, 'INCOMPARABLE: execution_only'):
            load(self.cpath, self.dpath)

    def test_output_hash_tamper_rejected(self):
        run(self.cpath, self.dpath, self.out)
        with (self.out/'comparison.csv').open('a', encoding='utf-8') as f:
            f.write('tamper\n')
        with self.assertRaisesRegex(ValueError, 'fingerprint mismatch'):
            verify(self.cpath, self.dpath, self.out)

    def test_input_hash_tamper_rejected(self):
        run(self.cpath, self.dpath, self.out)
        with self.dpath.open('a', encoding='utf-8') as f:
            f.write('\n')
        with self.assertRaisesRegex(ValueError, 'input fingerprint differs'):
            verify(self.cpath, self.dpath, self.out)

    def test_generic_contract_mapping_axis(self):
        c = json.loads((ROOT/'examples/stable/config.json').read_text(encoding='utf-8'))
        c['scenarios']['new']['execution'] = c['scenarios']['old']['execution']
        c['scenarios']['new']['cost'] = c['scenarios']['old']['cost']
        c['scenarios']['old']['contract_mapping'] = 'fixed-front'
        c['scenarios']['new']['contract_mapping'] = 'continuous-map'
        c['declared_changes'] = ['contract_mapping']
        self.setconfig(c)
        result = run(self.cpath, ROOT/'examples/stable/daily.csv', self.out)
        self.assertIn(result['descriptive_class'], ('stable','flip','borderline'))
        verify(self.cpath, ROOT/'examples/stable/daily.csv', self.out)

    def test_undeclared_valuation_change_rejected(self):
        c = self.config()
        c['scenarios']['old']['valuation'] = 'mark-to-close'
        c['scenarios']['new']['valuation'] = 'mark-to-settlement'
        c['scenarios']['execution_only']['valuation'] = 'mark-to-close'
        c['scenarios']['cost_only']['valuation'] = 'mark-to-close'
        self.setconfig(c)
        with self.assertRaisesRegex(ValueError, 'INCOMPARABLE: undeclared'):
            load(self.cpath, self.dpath)

    def test_tie_band_marks_borderline(self):
        c = self.config(); c['tie_band']=100; self.setconfig(c)
        result = run(self.cpath, self.dpath, self.out)
        self.assertEqual(result['descriptive_class'], 'borderline')
        verify(self.cpath, self.dpath, self.out)


if __name__ == '__main__':
    unittest.main()
