"""Portable ranking-flip analysis of PRE-EXISTING strategy scenario returns.

This is not a backtesting engine: it never turns signals or prices into trades.
Python 3.10+ standard library only. Fail closed on non-comparable study inputs.
"""
import argparse
import csv
import hashlib
import json
import math
import statistics
from datetime import date
import platform
from pathlib import Path

VERSION = '1.0.0'
EQUAL = ('data_snapshot', 'universe', 'sample_split', 'return_basis', 'frequency',
         'risk_budget', 'currency', 'calendar', 'position_rule')
DIMENSIONS = ('execution', 'cost', 'contract_mapping', 'funding', 'risk_control',
              'cash_treatment', 'valuation', 'training_policy')
METRICS = ('sharpe', 'cumulative_return', 'annualized_return', 'max_drawdown')


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(config_path, daily_path):
    c = json.loads(Path(config_path).read_text(encoding='utf-8'))
    if c.get('schema') != 'rankflip-1' or not str(c.get('study_id', '')).strip():
        raise ValueError('expected rankflip-1 schema and study_id')
    names = c.get('strategies')
    if not isinstance(names, list) or len(names) < 2 or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
        raise ValueError('at least two unique strategy IDs required')
    sc = c.get('scenarios')
    if not isinstance(sc, dict) or not {'old', 'new'} <= sc.keys() or any(not isinstance(v, dict) for v in sc.values()):
        raise ValueError('old and new scenario metadata required')
    if set(sc) - {'old', 'new', 'execution_only', 'cost_only'}:
        raise ValueError('unknown scenario; only the optional 2x2 bridge is supported')
    if ('execution_only' in sc) != ('cost_only' in sc):
        raise ValueError('both 2x2 bridge scenarios must be supplied together')
    required_fields = (*EQUAL, 'execution', 'cost', 'evidence_ref')
    optional_axes = set(DIMENSIONS) - {'execution', 'cost'}
    present_axes = {f for f in optional_axes if any(f in item for item in sc.values())}
    for k, item in sc.items():
        if set(item) - set(EQUAL) - set(DIMENSIONS) - {'evidence_ref'}:
            raise ValueError(f'unregistered scenario metadata: {k}')
        if any(not isinstance(item.get(f), str) or not item[f].strip() for f in (*required_fields, *present_axes)):
            raise ValueError(f'missing comparison metadata/evidence_ref for {k}')
    declared = c.get('declared_changes', ['execution', 'cost'])
    if not isinstance(declared, list) or len(declared) != len(set(declared)) or any(f not in DIMENSIONS for f in declared):
        raise ValueError('declared_changes must be a unique list of permitted policy axes')
    actual = {f for f in DIMENSIONS if f in sc['old'] and sc['old'][f] != sc['new'][f]}
    if not actual or not actual <= set(declared):
        raise ValueError(f'INCOMPARABLE: undeclared or empty policy change {sorted(actual-set(declared))}')
    for field in EQUAL:
        if len({item[field] for item in sc.values()}) != 1:
            raise ValueError(f'INCOMPARABLE: {field} differs between scenarios')
    if 'execution_only' in sc:
        if actual - {'execution', 'cost'}:
            raise ValueError('2x2 bridge supports execution/cost only; other changes need separate runs')
        for field in present_axes:
            if len({item[field] for item in sc.values()}) != 1:
                raise ValueError(f'INCOMPARABLE: {field} varies inside 2x2 bridge')
        expected = {'execution_only': (sc['new']['execution'], sc['old']['cost']),
                    'cost_only': (sc['old']['execution'], sc['new']['cost'])}
        for label, pair in expected.items():
            if (sc[label]['execution'], sc[label]['cost']) != pair:
                raise ValueError(f'INCOMPARABLE: {label} is not the declared 2x2 policy corner')
    if c.get('primary_metric') not in METRICS:
        raise ValueError(f'primary_metric must be one of {METRICS}')
    ppy = c.get('periods_per_year')
    if type(ppy) is not int or not 1 <= ppy <= 100000:
        raise ValueError('positive integer periods_per_year required')
    minimum = c.get('min_periods', 3)
    if type(minimum) is not int or minimum < 3:
        raise ValueError('min_periods must be at least three')
    top_k = c.get('top_k', 1)
    if type(top_k) is not int or not 1 <= top_k < len(names):
        raise ValueError('top_k must be smaller than strategy count')
    band = c.get('tie_band', 0)
    if isinstance(band, bool) or not isinstance(band, (int, float)) or not math.isfinite(band) or band < 0:
        raise ValueError('tie_band must be a finite nonnegative value')
    policy = c.get('pairing_policy', 'strict_equal')
    overlap = c.get('min_overlap_ratio', 1 if policy == 'strict_equal' else 0.95)
    if policy not in ('strict_equal', 'intersection') or not isinstance(overlap, (float, int)) or isinstance(overlap, bool) or not 0 < overlap <= 1:
        raise ValueError('invalid pairing policy/overlap ratio')
    if policy == 'strict_equal' and overlap != 1:
        raise ValueError('strict_equal requires overlap ratio 1')
    start, end = c.get('test_start'), c.get('test_end')
    try:
        if not start or not end or date.fromisoformat(start).isoformat() != start or date.fromisoformat(end).isoformat() != end or start > end:
            raise ValueError('invalid test window')
    except (TypeError, ValueError) as exc:
        raise ValueError('test_start/test_end must be ISO YYYY-MM-DD') from exc
    if not Path(daily_path).is_file():
        raise ValueError('daily result file missing')
    with Path(daily_path).open(encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        required = {'date', 'strategy_id', 'scenario_id', 'period_return'}
        if not required <= set(reader.fieldnames or []):
            raise ValueError('daily.csv missing required fields')
        money = ('gross_pnl', 'fee', 'net_pnl')
        if bool(set(money) & set(reader.fieldnames)) != (set(money) <= set(reader.fieldnames)):
            raise ValueError('monetary fields must occur as a complete triple')
        has_money = set(money) <= set(reader.fieldnames)
        if set(reader.fieldnames) != required | (set(money) if has_money else set()):
            raise ValueError('unexpected daily.csv columns')
        rows = {}
        for line, r in enumerate(reader, start=2):
            if r['strategy_id'] not in names or r['scenario_id'] not in sc:
                raise ValueError(f'unknown strategy/scenario on line {line}')
            try:
                d = date.fromisoformat(r['date'])
                if d.isoformat() != r['date']:
                    raise ValueError('non-ISO date')
                ret = float(r['period_return'])
                if not math.isfinite(ret) or ret <= -1:
                    raise ValueError('invalid return; must exceed -100%')
                vals = [float(r[f]) for f in money] if has_money else []
                if any(not math.isfinite(v) for v in vals) or (has_money and (vals[1] < 0 or abs(vals[0] - vals[1] - vals[2]) > 0.011)):
                    raise ValueError('invalid monetary P&L/fee reconciliation')
            except (TypeError, ValueError) as exc:
                raise ValueError(f'invalid row on line {line}: {exc}') from exc
            key = (r['strategy_id'], r['scenario_id'], r['date'])
            if key in rows:
                raise ValueError(f'duplicate strategy/scenario/date on line {line}')
            if start <= r['date'] <= end:
                rows[key] = {'return': ret, 'money': vals}
    slices = {(s, t): {d for (a, b, d) in rows if (a, b) == (s, t)} for s in names for t in sc}
    if any(len(days) < minimum for days in slices.values()):
        raise ValueError('incomplete strategy/scenario in test window')
    union = set.union(*slices.values())
    common = set.intersection(*slices.values())
    ratio = len(common) / len(union)
    if (policy == 'strict_equal' and common != union) or ratio < overlap or len(common) < minimum:
        raise ValueError(f'INCOMPARABLE: calendar coverage {len(common)}/{len(union)} below required policy')
    coverage = {'policy': policy, 'common_periods': len(common), 'union_periods': len(union),
                'overlap_ratio': ratio, 'dropped_dates_by_slice': {f'{s}|{t}': sorted(days-common)
                  for (s, t), days in slices.items()}}
    return c, rows, sorted(common), coverage, has_money


def metrics(values, ppy):
    avg = statistics.mean(values)
    std = statistics.stdev(values)
    if std == 0 and avg != 0:
        raise ValueError('Sharpe undefined for constant nonzero return series')
    sharpe = math.sqrt(ppy) * avg / std if std else 0.0
    equity, peak, dd = 1.0, 1.0, 0.0
    for x in values:
        equity *= 1+x
        peak = max(peak, equity)
        dd = min(dd, equity / peak - 1)
    return {'sharpe': sharpe, 'cumulative_return': equity-1,
            'annualized_return': equity**(ppy/len(values))-1, 'max_drawdown': dd,
            'periods': len(values)}


def save_csv(path, fieldnames, data):
    with path.open('w', encoding='utf-8', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(data)


def run(config_path, daily_path, out_dir):
    if not __debug__:
        raise ValueError('Python -O disables assertions; unsupported')
    c, rows, dates, coverage, has_money = load(config_path, daily_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names, sc = c['strategies'], c['scenarios']
    ordered_scenarios = [x for x in ('old', 'new', 'execution_only', 'cost_only') if x in sc]
    summary = []
    for s in names:
        for t in ordered_scenarios:
            values = [rows[s, t, d]['return'] for d in dates]
            m = metrics(values, c['periods_per_year'])
            summary.append({'strategy_id': s, 'scenario_id': t, **m,
                            'gross_pnl': sum(rows[s, t, d]['money'][0] for d in dates) if has_money else '',
                            'fee': sum(rows[s, t, d]['money'][1] for d in dates) if has_money else '',
                            'net_pnl': sum(rows[s, t, d]['money'][2] for d in dates) if has_money else ''})
    fields = ('strategy_id', 'scenario_id', *METRICS, 'periods', 'gross_pnl', 'fee', 'net_pnl')
    save_csv(out/'summary.csv', fields, summary)
    primary, band = c['primary_metric'], c.get('tie_band', 0)
    ranks = []
    for t in ordered_scenarios:
        group = sorted((r for r in summary if r['scenario_id'] == t), key=lambda r: (-r[primary], r['strategy_id']))
        for i, item in enumerate(group):
            gap = item[primary]-group[i+1][primary] if i+1 < len(group) else ''
            ranks.append({'scenario_id': t, 'rank': i+1, 'strategy_id': item['strategy_id'],
                          'score': item[primary], 'gap_to_next': gap,
                          'near_next': gap != '' and gap <= band})
    save_csv(out/'rankings.csv', ('scenario_id', 'rank', 'strategy_id', 'score', 'gap_to_next', 'near_next'), ranks)
    rank_map = {(r['scenario_id'], r['strategy_id']): r for r in ranks}
    score = {(r['strategy_id'], r['scenario_id']): r for r in summary}
    paired = []
    for s in names:
        for d in dates:
            a, b = rows[s, 'old', d], rows[s, 'new', d]
            paired.append({'date': d, 'strategy_id': s, 'old_return': a['return'], 'new_return': b['return'],
                           'delta_return': b['return']-a['return'],
                           'old_net_pnl': a['money'][2] if has_money else '',
                           'new_net_pnl': b['money'][2] if has_money else '',
                           'delta_net_pnl': b['money'][2]-a['money'][2] if has_money else ''})
    save_csv(out/'paired_daily.csv', ('date', 'strategy_id', 'old_return', 'new_return', 'delta_return',
                                     'old_net_pnl', 'new_net_pnl', 'delta_net_pnl'), paired)
    comparisons = []
    for s in names:
        old, new = rank_map['old', s], rank_map['new', s]
        a, b = score[s, 'old'], score[s, 'new']
        comparisons.append({'strategy_id': s, 'old_rank': old['rank'], 'new_rank': new['rank'],
                            'rank_change': old['rank']-new['rank'], 'old_score': a[primary], 'new_score': b[primary],
                            'score_change': b[primary]-a[primary],
                            'old_net_pnl': a['net_pnl'], 'new_net_pnl': b['net_pnl'],
                            'net_pnl_change': b['net_pnl']-a['net_pnl'] if has_money else ''})
    save_csv(out/'comparison.csv', tuple(comparisons[0]), comparisons)
    if 'execution_only' in sc:
        effects = []
        for s in names:
            old, new = score[s, 'old'][primary], score[s, 'new'][primary]
            ex, cost = score[s, 'execution_only'][primary], score[s, 'cost_only'][primary]
            effects.append({'strategy_id': s, 'old_score': old, 'execution_first_effect': ex-old,
                            'cost_after_execution_effect': new-ex,
                            'cost_first_effect': cost-old, 'execution_after_cost_effect': new-cost,
                            'interaction': new-ex-cost+old, 'new_score': new, 'reconcile_error': (ex-old)+(new-ex)-(new-old)})
        save_csv(out/'effects.csv', tuple(effects[0]), effects)
    elif (out/'effects.csv').exists():
        (out/'effects.csv').unlink()  # avoid stale optional bridge on reused output directory
    old_top = [r['strategy_id'] for r in ranks if r['scenario_id']=='old' and r['rank'] <= c.get('top_k', 1)]
    new_top = [r['strategy_id'] for r in ranks if r['scenario_id']=='new' and r['rank'] <= c.get('top_k', 1)]
    flips = sum(x['old_rank'] != x['new_rank'] for x in comparisons)
    # An adjacent near-tie in either baseline or candidate ranking makes the
    # direction of the *ranking* descriptive, not a statistically proven choice.
    borderline = any(r['near_next'] for r in ranks if r['scenario_id'] in ('old', 'new'))
    decision = {'study_id': c['study_id'], 'primary_metric': primary, 'periods': len(dates),
                'old_top': old_top, 'new_top': new_top, 'top_k_overlap': len(set(old_top)&set(new_top)),
                'raw_rank_flips': flips, 'descriptive_class': 'borderline' if borderline else ('flip' if flips else 'stable'),
                'statistical_significance': 'not_evaluated', 'claim_scope': c.get('claim_scope', 'user-provided frozen input only'),
                'warning': 'A deterministic rank gap is not a significance test; no causal attribution or live edge is claimed.'}
    (out/'decision.json').write_text(json.dumps(decision, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    (out/'coverage.json').write_text(json.dumps(coverage, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    outputs = {p.name: digest(p) for p in out.iterdir() if p.is_file() and p.name != 'manifest.json'}
    manifest = {'version': VERSION, 'study_id': c['study_id'], 'python_version': platform.python_version(),
                'input_sha256': {'config': digest(config_path), 'daily': digest(daily_path)},
                'code_sha256': {'rankflip.py': digest(Path(__file__)), 'verify.py': digest(Path(__file__).with_name('verify.py'))},
                'output_sha256': outputs, 'source_evidence_refs': {k: v['evidence_ref'] for k, v in sc.items()},
                'claim_scope': decision['claim_scope']}
    (out/'manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    return decision


def main():
    parser = argparse.ArgumentParser(description='Strategy-agnostic old/new ranking flip analysis')
    parser.add_argument('--config', required=True)
    parser.add_argument('--daily', required=True)
    parser.add_argument('--out', required=True)
    args = parser.parse_args()
    result = run(args.config, args.daily, args.out)
    from verify import verify
    verify(args.config, args.daily, args.out)
    print('RANKFLIP_PASS', result['study_id'], result['descriptive_class'],
          'raw_flips', result['raw_rank_flips'], 'top_k_overlap', result['top_k_overlap'])


if __name__ == '__main__':
    main()
