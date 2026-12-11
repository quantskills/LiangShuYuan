"""Read archived EVO outputs; never requests prices or runs a strategy."""
from pathlib import Path
from datetime import date
import hashlib,json,sys
P=Path(__file__).resolve().parent
ROOT=P/'formal_comparison_EVO_original'
sys.path.insert(0,str(P/'payload/runtime'))
from audit_project_history import audit
from economic_comparison import compare
from cohort_mechanism import summarize,aggregate,compare as mechanism_compare
read=lambda p:json.loads(p.read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
def verify(root,files):
 for n,h in files.items():
  p=(root/n).resolve();assert p.is_relative_to(root.resolve());assert sha(p)==h,n

def eq(a,b,path='$'):
 if isinstance(a,dict) and isinstance(b,dict):
  assert set(a)==set(b),path+' keys differ'
  for k in a:eq(a[k],b[k],path+'.'+k)
 elif isinstance(a,list) and isinstance(b,list):
  assert len(a)==len(b),path+' lengths differ'
  for i,(x,y) in enumerate(zip(a,b)):eq(x,y,path+f'[{i}]')
 elif type(a) in (int,float) and type(b) in (int,float):assert abs(a-b)<1e-7,(path,a,b)
 else:assert a==b,(path,str(a)[:160],str(b)[:160])

def relocated(x):
 if isinstance(x,dict):return {k:relocated(v) for k,v in x.items()}
 if isinstance(x,list):return [relocated(v) for v in x]
 prefix='/home/coder/project/projects/proj_aa6bfc2c/reports/task2_rsi49_retrospective_holdout_20261118_001/'
 if isinstance(x,str) and x.startswith(prefix):return str(ROOT.resolve())+'/'+x[len(prefix):]
 return x

def partition_fills(run):
 # Independent one-unit inventory accounting; fixed one-hand research scope.
 inventory=[];closed=[];s=run['settings']
 for fill in run['fills']:
  amount=fill['executed_size'];assert amount==int(amount)
  direction=1 if amount>0 else -1
  for _ in range(abs(int(amount))):
   if inventory and inventory[0][0]!=direction:
    sign,entry,price=inventory.pop(0);gross=(fill['executed_price']-price)*sign*s['multiplier'];fee=2*s['fee_per_hand']
    closed.append(dict(entry=entry,exit=fill['executed_bar'],hands=1,sign=sign,entry_price=price,exit_price=fill['executed_price'],gross_pnl=gross,fees=fee,net_pnl=gross-fee))
   else:inventory.append((direction,fill['executed_bar'],fill['executed_price']))
 open_net=sum((run['daily'][-1]['mark_close']-price)*sign*s['multiplier']-s['fee_per_hand'] for sign,entry,price in inventory)
 return closed,open_net

protocol=read(ROOT/'frozen/protocol.json');manifest=read(ROOT/'frozen/manifest.json')
verify(P/'payload',manifest['files']);assert sha(ROOT/'frozen/protocol.json')==sha(P/'payload/protocol.json')
scope=read(ROOT/'frozen/scope_preflight.json')
scope_review=read(ROOT/'frozen/protocol_review.original.json')
assert scope['scope_pass'] is True and scope['inventory_sha256']==sha(ROOT/'frozen/platform_existing_dates.json')
assert scope_review['scope_preflight_sha256']==sha(ROOT/'frozen/scope_preflight.json')
assert scope_review['protocol_reference']==sha(ROOT/'frozen/protocol.json')
assert scope_review['decision']=='approve_for_frozen_validation'
receipt=read(ROOT/'comparison/receipt.json');data_receipt=read(ROOT/'data/receipt.json')
verify(ROOT/'comparison',receipt['files']);verify(ROOT/'data',data_receipt['files'])
assert receipt['request']['protocol_sha256']==sha(ROOT/'frozen/protocol.json')
assert receipt['request']['data_receipt_sha256']==sha(ROOT/'data/receipt.json')
assert receipt['request']['review_sha256']==sha(ROOT/'comparison/protocol_review.original.json')
assert read(ROOT/'comparison/authorization_usage.json')['consumed_frozen_comparisons']==1
original=read(ROOT/'comparison/comparison.json');assert original['formal_holdout_run'] is True
cells=[];all_dates=set();contract_days=0;outtotals={a:dict(net_pnl=0,fills=0,closed_net_pnl=0,terminal_open_net_pnl=0,closed_count=0,fee=0,embedded_slippage=0) for a in ('baseline','candidate')};summaries={a:[] for a in outtotals};contributions=dict(overnight=0,intraday=0,fee_saving=0,slippage_saving=0);pairing={s:dict(matched=0,earlier=0,later=0,unchanged=0,baseline_unpaired=0,candidate_unpaired=0) for s in ('long','short')}
for symbol in protocol['query']['symbol']:
 cell=ROOT/'comparison'/symbol.replace('.','_');market=read(cell/'inputs/market.json');settings=read(cell/'inputs/settings.json');labels=[str(r['date'])[:10].replace('-','') for r in market]
 assert len(labels)>=protocol['minimum_bars_each_contract'] and len(set(labels))==len(labels) and labels==sorted(labels)
 assert all(protocol['query']['start_date']<=d<=protocol['query']['end_date'] and d<protocol['earliest_known_prior_market_date'] for d in labels)
 contract_days+=len(labels);all_dates.update(labels);fact={};ms={};arms={}
 for arm in outtotals:
  folder=cell/arm;run=read(folder/'run.json');f=read(folder/'facts.json');checked=audit(run,market,formal_holdout=True)
  assert run['settings']==settings and run['formal_holdout_run'] is True
  assert run['source_sha256']==sha(folder/'strategy.py')==protocol['source_sha256'][arm]
  assert [r['date'].replace('-','') for r in run['daily']]==labels
  assert [e['seq'] for e in run['events']]==list(range(1,len(run['events'])+1))
  assert all(e['parent_seq'] is None or e['parent_seq']<e['seq'] for e in run['events'])
  assert checked['maximum_residual']==0
  for k in ('net_pnl','fills','maximum_residual'):eq(checked[k],f[k])
  peak=settings['initial_capital'];maxdd=0
  for day in run['daily']:
   peak=max(peak,day['independent_equity']);maxdd=max(maxdd,peak-day['independent_equity'])
  eq(maxdd,f['max_drawdown_cny'])
  closed,terminal=partition_fills(run);eq(closed,f['closed_trades']);eq(terminal,f['terminal_open_net_pnl'])
  eq(sum(t['net_pnl'] for t in closed)+terminal,checked['net_pnl'])
  # Position-free warmup and next-listed-open are checked from actual run records.
  assert all(r['position_hands_signed']==0 for r in run['daily'][:35])
  for fill in run['fills']:
   created=labels.index(fill['created_bar'].replace('-',''));executed=labels.index(fill['executed_bar'].replace('-',''))
   assert created>=34 and executed==created+1
   chain=[o['status'] for o in run['orders'] if o['order_ref']==fill['order_ref']]
   assert chain==['Submitted','Accepted','Completed'],chain
  for k,v in dict(net_pnl=f['net_pnl'],fills=f['fills'],closed_net_pnl=sum(t['net_pnl'] for t in f['closed_trades']),terminal_open_net_pnl=f['terminal_open_net_pnl'],closed_count=len(f['closed_trades']),fee=f['totals']['fee'],embedded_slippage=f['totals']['embedded_slippage']).items():outtotals[arm][k]+=v
  ms[arm]=summarize(f);summaries[arm].append(ms[arm]);fact[arm]=checked
  arms[arm]={k:f[k] for k in ('net_pnl','fills','max_drawdown_cny','terminal_open_net_pnl','maximum_residual')}
  arms[arm].update(closed_net_pnl=sum(t['net_pnl'] for t in f['closed_trades']),closed_count=len(f['closed_trades']),first_fill_bar_index_1based=labels.index(run['fills'][0]['executed_bar'].replace('-',''))+1 if run['fills'] else None,pending_intents=len(run['pending_intents']))
 bridge=compare(cell/'baseline',cell/'candidate',cell/'inputs/market.json',formal_holdout=True);eq(bridge,relocated(read(cell/'economic_comparison.json')))
 mc=mechanism_compare(ms['baseline'],ms['candidate']);eq(mc,read(cell/'mechanism_comparison.json'))
 for k,v in bridge['pnl_contributions'].items():contributions[k]+=v
 for s in pairing:
  pairing[s]['matched']+=len(mc[s]['matched'])
  for k in ('earlier','later','unchanged'):pairing[s][k]+=mc[s][k]
  for a in ('baseline','candidate'):pairing[s][a+'_unpaired']+=len(mc[s][a+'_unpaired_entries'])
 cells.append(dict(contract=symbol,rows=len(labels),first=labels[0],last=labels[-1],**arms,net_pnl_delta=arms['candidate']['net_pnl']-arms['baseline']['net_pnl'],risk_gate_failed=arms['candidate']['max_drawdown_cny']>protocol['decision_rule']['risk_multiplier']*arms['baseline']['max_drawdown_cny']))
mechanism={a:aggregate(summaries[a]) for a in outtotals};eq(mechanism,original['mechanism']);eq(outtotals,original['totals']);eq(pairing,original['paired_exit_summary']);eq(contributions,original['pnl_contributions'])
a,b=outtotals['baseline'],outtotals['candidate'];null=any(mechanism[arm][s]['mean_of_cell_holding_calendar_days'] is None for arm in outtotals for s in ('long','short'));delta=None if null else mechanism['candidate']['short']['mean_of_cell_holding_calendar_days']-mechanism['baseline']['short']['mean_of_cell_holding_calendar_days'];rule=protocol['decision_rule']
gates=dict(i_risk=any(c['risk_gate_failed'] for c in cells),ii_turnover=b['fills']>rule['fills_multiplier']*a['fills'],iii_short_duration_under_one_day=None if delta is None else abs(delta)<rule['minimum_abs_short_duration_delta'],iv_zero_closed_side=null,v_duplicate_pair_key=False)
decision='more_evidence' if any(v is True for v in gates.values()) else ('candidate_better_on_frozen_holdout' if round(b['net_pnl'],2)>round(a['net_pnl'],2) else 'baseline_not_worse_on_frozen_holdout')
eq(gates,original['gate_observations']);eq(decision,original['mechanical_decision']);eq(sum(contributions.values()),b['net_pnl']-a['net_pnl'])
result=dict(schema='task2-formal-originals-audit-v1',formal_holdout_run=True,strategy_executed_by_this_audit=False,new_data_queries_by_this_audit=0,comparison_id=protocol['comparison_id'],protocol_sha256=sha(ROOT/'frozen/protocol.json'),receipt_sha256=sha(ROOT/'comparison/receipt.json'),original_index_verified=True,all_12_ledgers_zero=True,all_event_sequences_verified=True,calendar_identity_verified=True,warmup_and_next_listed_open_verified=True,contract_days=contract_days,distinct_dates=len(all_dates),cells=cells,totals=outtotals,mechanism=mechanism,paired_exit_summary=pairing,pnl_contributions=contributions,gate_observations=gates,mechanical_decision=decision,limits=protocol['limits'])
(P/'formal_independent_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps({k:result[k] for k in ('contract_days','distinct_dates','totals','gate_observations','mechanical_decision')},ensure_ascii=False,indent=2))
