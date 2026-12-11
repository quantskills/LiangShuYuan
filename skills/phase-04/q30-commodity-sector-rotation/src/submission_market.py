"""Offline actual-input row/lineage audit; deliberately NOT a market backtest."""
import argparse
import csv
import hashlib
import json
from datetime import datetime
from pathlib import Path
from .rotation import lagged_contract_returns,score_at
from .source_audit import inspect_market
from math import isfinite


def rows(path):
    with path.open(encoding='utf-8',newline='') as f: return list(csv.DictReader(f))


def audit(root):
    daily=rows(root/'raw/future_daily.csv')
    main=rows(root/'raw/dominant_source.csv')
    minutes=rows(root/'raw/future_min.csv')
    price_check=inspect_market(daily,main)
    assert all(isfinite(float(r['volume'])) and float(r['volume'])>=0
               and r['datetime'][:10].replace('-','')==r['trading_date'] for r in minutes),'Invalid minute values/day'
    D={(r['date'],r['symbol']):r for r in daily}
    M={(r['date'],r['underlying_symbol']):r['symbol'] for r in main}
    assert len(D)==len(daily) and len(M)==len(main),'Duplicate daily/main keys'
    dates=sorted({r['date'] for r in main}); underlyings=sorted({r['underlying_symbol'] for r in main})
    assert len(main)==len(dates)*len(underlyings),'Incomplete main panel'
    assert sorted({r['date'] for r in daily})==dates,'Calendar mismatch'
    ixs={d:i for i,d in enumerate(dates)}
    settlement={(s,d):float(r['settlement']) for (d,s),r in D.items()}
    missing_main=[(d,s) for (d,u),s in M.items() if (d,s) not in D]
    schedule=[]
    for i,d in enumerate(dates[:-1]):
        if i>=61 and dates[i+1]>='20240415' and datetime.strptime(d,'%Y%m%d').isocalendar()[:2]!=datetime.strptime(dates[i+1],'%Y%m%d').isocalendar()[:2]:
            schedule.append((d,dates[i+1]))
    returns_ok=volumes_ok=0; requirements=valid=0
    needed=set(); last_targets=set(); holdings=holding_ok=0
    for w,(t,e) in enumerate(schedule):
        i=ixs[t]; targets={M[t,u] for u in underlyings}
        for u in underlyings:
            anchor=dates[i-60:i+1]
            selected={d:M[d,u] for d in anchor[:-1]}
            rr=lagged_contract_returns(anchor,selected,settlement)
            requirements+=60; valid+=sum(x is not None for x in rr[1:])
            returns_ok+=int(score_at(rr,60) is not None)
            symbol=M[t,u]
            volumes_ok+=int(all((d,symbol) in D and float(D[d,symbol]['volume'])>=0 for d in dates[i-19:i+1]))
        needed.update((e,s) for s in targets|last_targets)
        end=schedule[w+1][1] if w+1<len(schedule) else dates[-1]
        for s in targets:
            for d in dates[ixs[e]:ixs[end]+1]:
                holdings+=1; holding_ok+=int((d,s) in D)
        last_targets=targets
    bars={}
    for r in minutes:
        key=(r['trading_date'],r['symbol'],r['datetime'])
        assert key not in bars,'Duplicate minute key'
        bars[key]=r
    needed_ok=positive=0
    for d,s in needed:
        rs=[r for (dd,ss,stamp),r in bars.items() if (dd,ss)==(d,s)]
        labels={r['datetime'][11:] for r in rs}
        needed_ok+=int(labels=={f'09:0{i}:00' for i in range(1,6)})
        positive+=int(sum(float(r['volume']) for r in rs if '09:00:00'<=r['datetime'][11:]<'09:05:00')>0)
    provenance=json.loads((root/'raw/provenance.json').read_text(encoding='utf-8'))
    source_ids={r['request_id'] for r in provenance['sources']}
    lineage_counts={}
    for name,table,keys in [('daily_lineage.csv',daily,['date','symbol']),('main_lineage.csv',main,['date','underlying_symbol']),('minute_lineage.csv',minutes,['trading_date','symbol','datetime'])]:
        lineage=rows(root/'raw'/name)
        expected={tuple(r[k] for k in keys) for r in table}
        assert len(lineage)==len(expected)
        actual=set()
        for r in lineage:
            key=tuple(json.loads(r['key_json'])); actual.add(key)
            refs=json.loads(r['request_ids_json'])
            assert refs and set(refs)<=source_ids,'Missing source reference'
        assert actual==expected,'Lineage mismatch'
        lineage_counts[name]=len(lineage)
    passed=not price_check['issues'] and not missing_main and returns_ok==volumes_ok==len(schedule)*len(underlyings) and valid==requirements and holdings==holding_ok and needed_ok==positive==len(needed)
    return {'classification':'ACTUAL_PANDADATA_INPUT_AUDIT_NOT_FEE_ADJUSTED_BACKTEST',
        'row_prerequisites_pass':passed,'daily_rows':len(daily),'real_contracts':len({r['symbol'] for r in daily}),
        'dominant_rows':len(main),'common_dates':len(dates),'minute_rows':len(minutes),
        'date_range':[dates[0],dates[-1]],'scheduled_weeks':len(schedule),
        'observed_research_days':sum(d>='20240415' for d in dates),'return_windows_complete':returns_ok,
        'volume_windows_complete':volumes_ok,'windows_expected':len(schedule)*len(underlyings),
        'same_contract_return_pairs_valid':valid,'same_contract_return_pairs_expected':requirements,
        'potential_holding_rows_present':holding_ok,'potential_holding_rows_expected':holdings,
        'needed_minute_pairs_complete':needed_ok,'needed_minute_pairs_expected':len(needed),
        'lineage_rows_verified':lineage_counts,
        'input_sha256':{n:hashlib.sha256((root/'raw'/n).read_bytes()).hexdigest() for n in ['future_daily.csv','dominant_source.csv','future_min.csv']},
        'source_semantics_verified':False,'actual_fee_adjusted_performance_available':False,
        'limitations':['No historical commission/tick/margin revisions or publication timestamps certified.',
                       'Minute labels 09:01..09:05 observed; current execution filter uses four labels.',
                       'Candidate holding rows do not certify actual positions after multiple rejected baskets.',
                       'Fixed nine-product coverage does not certify historical sector membership or survivorship.']}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Verify actual market inputs without manufacturing performance')
    parser.add_argument('--project',type=Path,default=Path('.'))
    parser.add_argument('--out',type=Path,default=Path('results/market_audit.json'))
    args=parser.parse_args(); result=audit(args.project)
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if result['row_prerequisites_pass'] else 1)
