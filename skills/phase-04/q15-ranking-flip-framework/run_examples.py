"""One-command acceptance: tests + flip/stable/incomparable fixture outcomes."""
import hashlib
import io
import json
import unittest
from pathlib import Path

from rankflip import load, run
from verify import verify

ROOT = Path(__file__).resolve().parent


def main():
    log = io.StringIO()
    suite = unittest.defaultTestLoader.discover(str(ROOT/'tests'), pattern='test_*.py')
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    print(log.getvalue())
    if not result.wasSuccessful():
        raise SystemExit('FRAMEWORK_TESTS_FAILED')
    receipt = {'framework_version': '1.0.0', 'test_count': result.testsRun, 'test_passed': True,
               'examples': {}, 'negative_test': ''}
    for kind, expectation in (('flip','flip'), ('stable','stable')):
        folder = ROOT/'examples'/kind
        cfg, daily, out = folder/'config.json', folder/'daily.csv', folder/'results'
        decision = run(cfg, daily, out)
        verify(cfg, daily, out)
        if decision['descriptive_class'] != expectation:
            raise SystemExit('EXAMPLE_EXPECTATION_FAILED: ' + kind)
        receipt['examples'][kind] = {'classification': expectation,
            'raw_rank_flips': decision['raw_rank_flips'], 'top_k_overlap': decision['top_k_overlap'],
            'config_sha256': hashlib.sha256(cfg.read_bytes()).hexdigest(),
            'daily_sha256': hashlib.sha256(daily.read_bytes()).hexdigest(),
            'decision_sha256': hashlib.sha256((out/'decision.json').read_bytes()).hexdigest()}
    try:
        load(ROOT/'examples/incomparable/config.json', ROOT/'examples/stable/daily.csv')
    except ValueError as exc:
        if 'INCOMPARABLE: universe' not in str(exc):
            raise
        receipt['negative_test'] = 'INCOMPARABLE: universe (rejected)'
    else:
        raise SystemExit('INCOMPARABLE_EXAMPLE_WAS_NOT_REJECTED')
    (ROOT/'acceptance.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print('FRAMEWORK_ACCEPTANCE_PASS', result.testsRun, 'tests, flip + stable + incomparable rejected')


if __name__ == '__main__':
    main()
