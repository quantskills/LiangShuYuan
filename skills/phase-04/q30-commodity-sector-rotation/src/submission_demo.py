"""Standalone deterministic synthetic functional example, NOT vendor performance."""
from datetime import date,timedelta
from pathlib import Path
import argparse
import csv
import json
from .offline import research_backtest
from .run_offline import _write_csv


def synthetic_inputs():
    days,day=[],date(2024,1,2)
    while len(days)<314:
        if day.weekday()<5: days.append(day.strftime('%Y%m%d'))
        day+=timedelta(days=1)
    daily,mains,memberships,fees,rules,minutes=[],[],[],[],[],[]
    for group in range(3):
        for number in range(3):
            underlying=f'T{group}{number}'
            symbol=f'{underlying}9999.DCE'
            common={'effective_from':days[0],'effective_to':'20990101',
                    'available_at':days[0],'source_id':'SYNTHETIC_NOT_VENDOR'}
            memberships.append(dict(common,underlying_symbol=underlying,exchange='DCE',sector=f'synthetic_{group}'))
            fees.append(dict(common,symbol_or_underlying=symbol,fee_open='1',fee_close='2',
                             fee_close_today='3',fee_unit='per_lot',tick_size='.01'))
            rules.append(dict(common,symbol_or_underlying=symbol,contract_multiplier='10',margin_rate='.1'))
            for i,day_str in enumerate(days):
                rate=(.02+number*.04)*(1 if group!=1 else .9)
                price=100+i*rate+.001*((i%3)-1)
                prev=100+(i-1)*rate+.001*(((i-1)%3)-1)
                daily.append({'symbol':symbol,'date':day_str,'settlement':str(price),'pre_settlement':str(prev),
                              'day_session_open':str((price+prev)/2),'volume':'100000','open_interest':'50000',
                              'limit_up':'500','limit_down':'50'})
                mains.append({'symbol':symbol,'underlying_symbol':underlying,'date':day_str,
                              'available_at':day_str,'source_id':'SYNTHETIC_NOT_VENDOR'})
                if i>=61:
                    minutes.append({'symbol':symbol,'trading_date':day_str,
                                    'datetime':f'{day_str[:4]}-{day_str[4:6]}-{day_str[6:]} 09:01:00','volume':'20000'})
    return daily,mains,memberships,fees,rules,minutes,days


def run(out,placebos=1000):
    data=synthetic_inputs()
    result=research_backtest(*data[:6],sectors=['synthetic_0','synthetic_1','synthetic_2'],
                             oos_start=data[6][61],initial_equity=10_000_000,placebos=placebos,seed=20261027)
    ledger=result.pop('ledger')
    placebo=result.pop('placebo_total_returns')
    result['classification']='SYNTHETIC_FUNCTIONAL_DEMONSTRATION_NOT_MARKET_PERFORMANCE'
    result['example_parameters']={'source':'deterministic_synthetic_generator_not_PandaData',
        'initial_equity':10_000_000,'price_generator_version':1,'seed':20261027,
        'oos_start':data[6][61],'dates':len(data[6]),'placebos':placebos,
        'fee_unit':'per_lot','fee_open':1,'fee_close':2,'fee_close_today':3,
        'tick_size':.01,'contract_multiplier':10,'margin_rate':.1,
        'warning':'All prices, publication dates and fees are invented for functional testing only; no actual market profitability or statistical edge is certified.'}
    result['placebo_results_file']='placebo_returns.csv'
    out.mkdir(parents=True,exist_ok=True)
    for branch,rows in ledger.items():
        _write_csv(out/f'ledger_{branch}.csv',
            ['source_kind','date','equity_before','equity_after','net_pnl','fee','slippage',
             'old_positions','desired_positions','actual_positions','rejected'],
            [{'source_kind':'SYNTHETIC_NOT_VENDOR','date':r.date,'equity_before':r.equity_before,
              'equity_after':r.equity_after,'net_pnl':r.net_pnl,'fee':r.fee,'slippage':r.slippage,
              'old_positions':json.dumps(r.old_positions,sort_keys=True),'desired_positions':json.dumps(r.desired_positions,sort_keys=True),
              'actual_positions':json.dumps(r.actual_positions,sort_keys=True),'rejected':r.rejected or ''} for r in rows])
    _write_csv(out/'placebo_returns.csv',['source_kind','replicate','total_return'],
               [{'source_kind':'SYNTHETIC_NOT_VENDOR','replicate':i,'total_return':x} for i,x in enumerate(placebo)])
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    print(json.dumps({'classification':result['classification'],'placebos':len(placebo),
                      'metrics':result['metrics']},ensure_ascii=False,indent=2))
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Synthetic complete-function example; NOT actual market performance')
    parser.add_argument('--out',type=Path,default=Path('examples/synthetic'))
    parser.add_argument('--placebos',type=int,default=1000)
    args=parser.parse_args()
    run(args.out,args.placebos)
