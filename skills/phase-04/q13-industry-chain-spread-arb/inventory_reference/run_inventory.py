"""Retrospective inventory experiment on the available PandaData snapshot."""

from hashlib import sha256
import json
from pathlib import Path
import sys

import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
from analysis_tables import performance
from backtest import simulate
from market import load_market
from verify import check_inputs


def main():
    print(sys.executable, flush=True)
    assert sys.version_info[:2] == (3, 12)
    seal = json.loads((ROOT / 'frozen_inputs.json').read_text(encoding='utf-8'))
    for name, expected in seal['files'].items():
        assert sha256((ROOT / name).read_bytes()).hexdigest() == expected, name
    cfg = json.loads((ROOT / 'protocol.json').read_text(encoding='utf-8'))
    signal, _, books, _ = load_market(ROOT, cfg)
    audit_columns = ['underlying_symbol', 'date', 'inventory_qty']
    paths = sorted((ROOT / 'data').glob('inventory_*.parquet'))
    stock = pd.concat([pd.read_parquet(path, columns=audit_columns) for path in paths], ignore_index=True)
    stock = stock.sort_values('date')
    assert not stock.duplicated(['date','underlying_symbol']).any()
    assert stock.inventory_qty.notna().all() and stock.inventory_qty.ge(0).all()
    inventory = {}
    for leg in ('Y', 'M'):
        series = stock.loc[stock.underlying_symbol.eq(leg), ['date','inventory_qty']].reset_index(drop=True)
        # Compare each release value with its own preceding 26 observations, including half-weighted ties.
        series['percentile'] = series.inventory_qty.rolling(27).apply(
            lambda x: ((x[:-1] < x[-1]).sum() + 0.5 * (x[:-1] == x[-1]).sum()) / 26, raw=True)
        inventory[leg] = series
    all_tables = []
    coverage = []
    details = []
    for lag in (0, 7):
        model = signal.copy()
        for leg, observations in inventory.items():
            requested = pd.DataFrame({'lookup': signal.index - pd.Timedelta(days=lag)})
            aligned = pd.merge_asof(requested, observations, left_on='lookup', right_on='date',
                                    allow_exact_matches=False, tolerance=pd.Timedelta(days=21))
            aligned.index = signal.index
            assert (aligned.date.isna() | aligned.date.lt(aligned.lookup)).all()
            model[f'inventory_date_{leg}'] = aligned.date
            model[f'inventory_qty_{leg}'] = aligned.inventory_qty
            model[f'inventory_pct_{leg}'] = aligned.percentile
        relative = model.inventory_pct_Y - model.inventory_pct_M
        # Short Y / long M if Y is relatively more stocked, and vice versa.
        eligible = relative.notna() & model.z.notna()
        allows = (model.z * relative).gt(0)
        model['output_class'] = pd.Series(pd.NA, index=model.index, dtype='string')
        model.loc[eligible, 'output_class'] = 'inventory_disagrees_or_ties'
        model.loc[eligible & allows, 'output_class'] = 'middle'
        tag = f'inventory_stats_lag_{lag}d'
        details.append(model[['expiry','z','inventory_date_Y','inventory_date_M','inventory_qty_Y','inventory_qty_M',
                              'inventory_pct_Y','inventory_pct_M','output_class']].assign(strategy=tag))
        for phase, (start,end) in cfg['phases'].items():
            segment = model.loc[start:end]
            coverage.append({'phase':phase,'strategy':tag,'sessions':len(segment),
                             'inventory_classified':int(segment.output_class.notna().sum())})
            result = simulate(phase, 'output_control', segment, books, cfg)
            for frame in result.values():
                if not frame.empty:
                    frame['strategy'] = tag
                    if 'trade_id' in frame:
                        frame['trade_id'] = frame.trade_id.str.replace('output_control', tag, regex=False)
            all_tables.append(result)
    tables = {key: pd.concat([r[key] for r in all_tables], ignore_index=True) for key in all_tables[0]}
    audit = check_inputs(ROOT, signal, tables, cfg)
    metrics, _, annual = performance(tables, cfg)
    for key in ('trades','fills','daily','decisions'):
        tables[key].to_csv(HERE / f'{key}.csv', index=False, encoding='utf-8-sig')
    base = pd.read_csv(ROOT/'results/local/metrics.csv').query("strategy in ['B0', 'B1']")
    metrics = pd.concat([base,metrics], ignore_index=True)
    metrics.to_csv(HERE/'metrics.csv',index=False,encoding='utf-8-sig')
    annual.to_csv(HERE/'annual.csv',index=False,encoding='utf-8-sig')
    pd.DataFrame(coverage).to_csv(HERE/'coverage.csv',index=False,encoding='utf-8-sig')
    pd.concat(details).rename_axis('date').to_csv(HERE/'inventory_signals.csv',encoding='utf-8-sig')
    (HERE/'audit.json').write_text(json.dumps({'interpretation':'retrospective; publication and vintages unverified',
        'inventory_rows':len(stock),**audit}, ensure_ascii=False,indent=2),encoding='utf-8')
    print(metrics[['phase','strategy','trades','net_cny','max_drawdown_pct','target_exits']].to_string(index=False))
    print(pd.DataFrame(coverage).to_string(index=False))


if __name__ == '__main__':
    main()
