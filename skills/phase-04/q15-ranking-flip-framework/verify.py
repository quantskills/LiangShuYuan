"""Independent read-only replay of published ranking and paired-return results.

Does not import rankflip.py or trust its computed metrics and ranks.
"""
import argparse
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def table(path):
    with Path(path).open(encoding='utf-8', newline='') as f:
        return list(csv.DictReader(f))


def close(a, b):
    if not math.isclose(float(a), float(b), rel_tol=1e-10, abs_tol=1e-9):
        raise ValueError(f'numerical mismatch: {a} versus {b}')


def verify(config_path, daily_path, out_dir):
    if not __debug__:
        raise ValueError('Python -O disables assertions; unsupported')
    out = Path(out_dir)
    manifest = json.loads((out/'manifest.json').read_text(encoding='utf-8'))
    conf = json.loads(Path(config_path).read_text(encoding='utf-8'))
    if manifest['version'] != '1.0.0' or manifest['study_id'] != conf['study_id']:
        raise ValueError('manifest version/study mismatch')
    if manifest['input_sha256'] != {'config': sha(config_path), 'daily': sha(daily_path)}:
        raise ValueError('source input fingerprint differs')
    scripts = {'rankflip.py': sha(Path(__file__).with_name('rankflip.py')),
               'verify.py': sha(Path(__file__))}
    if manifest['code_sha256'] != scripts:
        raise ValueError('auditor or generator fingerprint differs')
    expected_names = {'summary.csv', 'rankings.csv', 'paired_daily.csv', 'comparison.csv',
                      'decision.json', 'coverage.json'}
    if 'execution_only' in conf['scenarios']:
        expected_names.add('effects.csv')
    if set(manifest['output_sha256']) != expected_names:
        raise ValueError('output set unexpected/missing')
    for name, digest in manifest['output_sha256'].items():
        if sha(out/name) != digest:
            raise ValueError(f'output fingerprint mismatch: {name}')
    allowed = set(conf['strategies'])
    scenarios = set(conf['scenarios'])
    for field in ('data_snapshot','universe','sample_split','return_basis','frequency',
                  'risk_budget','currency','calendar','position_rule'):
        if len({conf['scenarios'][t][field] for t in scenarios}) != 1:
            raise ValueError(f'INCOMPARABLE metadata: {field}')
    axes = ('execution','cost','contract_mapping','funding','risk_control',
            'cash_treatment','valuation','training_policy')
    actual = {f for f in axes if f in conf['scenarios']['old'] and conf['scenarios']['old'][f] != conf['scenarios']['new'][f]}
    if not actual or not actual <= set(conf.get('declared_changes', ['execution','cost'])):
        raise ValueError('undeclared scenario policy change')
    if 'execution_only' in scenarios:
        if actual - {'execution','cost'}:
            raise ValueError('invalid 2x2 scenario changes')
        for t, execution, cost in (('execution_only',conf['scenarios']['new']['execution'],conf['scenarios']['old']['cost']),
                                    ('cost_only',conf['scenarios']['old']['execution'],conf['scenarios']['new']['cost'])):
            if (conf['scenarios'][t]['execution'], conf['scenarios'][t]['cost']) != (execution, cost):
                raise ValueError('invalid 2x2 policy corner')
    data = {}
    for r in table(daily_path):
        if r['strategy_id'] not in allowed or r['scenario_id'] not in scenarios:
            raise ValueError('unregistered study row')
        if conf['test_start'] <= r['date'] <= conf['test_end']:
            k = (r['strategy_id'], r['scenario_id'], r['date'])
            if k in data:
                raise ValueError('duplicate study row')
            data[k] = r
    groups = defaultdict(dict)
    for (s, t, d), r in data.items():
        groups[s, t][d] = r
    dates = set.intersection(*(set(groups[s, t]) for s in allowed for t in scenarios))
    union = set.union(*(set(groups[s, t]) for s in allowed for t in scenarios))
    coverage = json.loads((out/'coverage.json').read_text(encoding='utf-8'))
    if coverage['common_periods'] != len(dates) or coverage['union_periods'] != len(union):
        raise ValueError('coverage mismatch')
    close(coverage['overlap_ratio'], len(dates)/len(union))
    expected_drop = {f'{s}|{t}': sorted(set(groups[s, t])-dates) for s in conf['strategies'] for t in conf['scenarios']}
    if coverage['dropped_dates_by_slice'] != expected_drop:
        raise ValueError('coverage dropped-date audit mismatch')
    if coverage['policy'] == 'strict_equal' and dates != union:
        raise ValueError('strict calendar mismatch')
    if len(dates) < conf.get('min_periods', 3) or len(dates)/len(union) < conf.get('min_overlap_ratio', 1 if coverage['policy']=='strict_equal' else 0.95):
        raise ValueError('too few paired observations')
    summary = table(out/'summary.csv')
    if {(r['strategy_id'], r['scenario_id']) for r in summary} != {(s, t) for s in allowed for t in scenarios} or len(summary) != len(allowed)*len(scenarios):
        raise ValueError('summary missing/duplicate')
    by_key = {(r['strategy_id'], r['scenario_id']): r for r in summary}
    primary = conf['primary_metric']
    for (s, t), r in by_key.items():
        values = [float(groups[s, t][d]['period_return']) for d in sorted(dates)]
        n, avg = len(values), sum(values)/len(values)
        variance = sum((x-avg)**2 for x in values)/(n-1)
        sharpe = avg/math.sqrt(variance)*math.sqrt(conf['periods_per_year']) if variance else 0
        nav, high, worst = 1.0, 1.0, 0.0
        for x in values:
            nav *= 1+x
            high = max(high, nav)
            worst = min(worst, nav/high-1)
        for name, value in (('sharpe', sharpe), ('cumulative_return', nav-1),
                            ('annualized_return', nav**(conf['periods_per_year']/n)-1),
                            ('max_drawdown', worst), ('periods', n)):
            close(r[name], value)
        if data[s, t, next(iter(dates))].get('net_pnl', '') != '':
            for name in ('gross_pnl', 'fee', 'net_pnl'):
                close(r[name], sum(float(groups[s, t][d][name]) for d in dates))
    rankrows = table(out/'rankings.csv')
    if len(rankrows) != len(allowed)*len(scenarios):
        raise ValueError('ranking count mismatch')
    expected_ranks = {}
    for t in scenarios:
        ordered = sorted(allowed, key=lambda s: (-float(by_key[s, t][primary]), s))
        actual = sorted((r for r in rankrows if r['scenario_id']==t), key=lambda r:int(r['rank']))
        if len(actual) != len(ordered) or [r['strategy_id'] for r in actual] != ordered:
            raise ValueError('ranking order mismatch')
        for idx, r in enumerate(actual):
            if int(r['rank']) != idx+1:
                raise ValueError('ranking rank mismatch')
            close(r['score'], by_key[ordered[idx], t][primary])
            expected_ranks[t, ordered[idx]] = idx+1
            if idx < len(ordered)-1:
                gap = float(by_key[ordered[idx], t][primary])-float(by_key[ordered[idx+1], t][primary])
                close(r['gap_to_next'], gap)
                if (r['near_next'] == 'True') != (gap <= conf.get('tie_band', 0)):
                    raise ValueError('tie band mismatch')
    paired = table(out/'paired_daily.csv')
    if len(paired) != len(allowed)*len(dates) or {(r['strategy_id'], r['date']) for r in paired} != {(s, d) for s in allowed for d in dates}:
        raise ValueError('paired row count/keys mismatch')
    for r in paired:
        s, d = r['strategy_id'], r['date']
        old = float(groups[s, 'old'][d]['period_return'])
        new = float(groups[s, 'new'][d]['period_return'])
        close(r['old_return'], old); close(r['new_return'], new); close(r['delta_return'], new-old)
        if r['delta_net_pnl']:
            a = float(groups[s, 'old'][d]['net_pnl']); b = float(groups[s, 'new'][d]['net_pnl'])
            close(r['old_net_pnl'], a); close(r['new_net_pnl'], b); close(r['delta_net_pnl'], b-a)
    comparisons = table(out/'comparison.csv')
    if len(comparisons) != len(allowed) or {r['strategy_id'] for r in comparisons} != allowed:
        raise ValueError('comparison keys mismatch')
    for r in comparisons:
        s = r['strategy_id']
        a = float(by_key[s, 'old'][primary]); b = float(by_key[s, 'new'][primary])
        if int(r['old_rank']) != expected_ranks['old', s] or int(r['new_rank']) != expected_ranks['new', s]:
            raise ValueError('comparison rank mismatch')
        close(r['old_score'], a); close(r['new_score'], b); close(r['score_change'], b-a)
        if int(r['rank_change']) != expected_ranks['old', s]-expected_ranks['new', s]:
            raise ValueError('rank delta mismatch')
        if r['net_pnl_change']:
            close(r['net_pnl_change'], float(by_key[s, 'new']['net_pnl'])-float(by_key[s, 'old']['net_pnl']))
    if 'execution_only' in scenarios:
        effect = table(out/'effects.csv')
        if len(effect) != len(allowed) or {r['strategy_id'] for r in effect} != allowed:
            raise ValueError('2x2 effect count/keys mismatch')
        for r in effect:
            s = r['strategy_id']
            if s not in allowed:
                raise ValueError('unknown effect strategy')
            a, b, x, y = (float(by_key[s, t][primary]) for t in ('old', 'new', 'execution_only', 'cost_only'))
            for key, value in (('old_score', a), ('new_score', b), ('execution_first_effect', x-a),
                               ('cost_after_execution_effect', b-x), ('cost_first_effect', y-a),
                               ('execution_after_cost_effect', b-y), ('interaction', b-x-y+a), ('reconcile_error', 0)):
                close(r[key], value)
    result = json.loads((out/'decision.json').read_text(encoding='utf-8'))
    count = sum(expected_ranks['old', s] != expected_ranks['new', s] for s in allowed)
    top = conf.get('top_k', 1)
    intersection = sum(expected_ranks['old', s] <= top and expected_ranks['new', s] <= top for s in allowed)
    near = any(r['near_next']=='True' for r in rankrows if r['scenario_id'] in ('old','new'))
    old_top = [s for s in allowed if expected_ranks['old', s] <= top]
    new_top = [s for s in allowed if expected_ranks['new', s] <= top]
    if (result['raw_rank_flips'], result['top_k_overlap'], result['descriptive_class'], result['statistical_significance']) != (count, intersection, 'borderline' if near else ('flip' if count else 'stable'), 'not_evaluated') or set(result['old_top']) != set(old_top) or set(result['new_top']) != set(new_top):
        raise ValueError('decision mismatch')
    print('INDEPENDENT_VERIFIER_PASS', conf['study_id'], 'periods', len(dates), 'strategies', len(allowed))


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('--config', required=True); p.add_argument('--daily', required=True); p.add_argument('--out', required=True)
    a = p.parse_args()
    verify(a.config, a.daily, a.out)
