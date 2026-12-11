"""Standard-library submission verification; optional full synthetic reproduction."""
import argparse
import csv
import hashlib
import json
import math
import tempfile
from pathlib import Path
from .submission_market import audit
from .submission_demo import run
from .source_audit import audit as source_audit


def verify(root,reproduce=False):
    count=0
    for line in (root/'SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        digest,name=line.split('  ',1)
        path=Path(name)
        assert not path.is_absolute() and '..' not in path.parts,'Unsafe checksum path'
        assert hashlib.sha256((root/path).read_bytes()).hexdigest()==digest,f'Hash mismatch: {name}'
        count+=1
    market=audit(root)
    assert market['row_prerequisites_pass'],'Market input row audit failed'
    strict=source_audit(root)
    assert any(x.startswith('MISSING:') for x in strict['issues']),'Expected missing real fee/PIT source gate'
    stored=json.loads((root/'examples/synthetic/report.json').read_text(encoding='utf-8'))
    assert stored['classification']=='SYNTHETIC_FUNCTIONAL_DEMONSTRATION_NOT_MARKET_PERFORMANCE'
    for branch in ('strategy','equal','direction'):
        with (root/f'examples/synthetic/ledger_{branch}.csv').open(encoding='utf-8',newline='') as f:
            ledger=list(csv.DictReader(f))
        assert len(ledger)==stored['metrics'][branch]['oos_days']
        for r in ledger:
            assert r['source_kind']=='SYNTHETIC_NOT_VENDOR'
            assert math.isclose(float(r['equity_after']),float(r['equity_before'])+float(r['net_pnl']),abs_tol=1e-7)
    with (root/'examples/synthetic/placebo_returns.csv').open(encoding='utf-8',newline='') as f:
        assert len(list(csv.DictReader(f)))==1000
    if reproduce:
        with tempfile.TemporaryDirectory(prefix='verify-',dir=root) as temp:
            fresh=run(Path(temp),1000)
            for branch,metrics in stored['metrics'].items():
                for key,value in metrics.items():
                    new=fresh['metrics'][branch][key]
                    assert new==value if value is None else math.isclose(new,value,rel_tol=1e-10,abs_tol=1e-8),(branch,key)
            assert fresh['placebo_empirical_upper_tail_p']==stored['placebo_empirical_upper_tail_p']
    return {'files_hash_verified':count,'market_row_prerequisites_pass':True,
            'synthetic_case_placebos':1000,'synthetic_ledger_balance_pass':True,
            'full_case_reproduced':reproduce,'real_fee_PIT_gate_remains_rejected':True,
            'actual_fee_adjusted_performance_available':False}


if __name__=='__main__':
    parser=argparse.ArgumentParser(description='Verify submission without representing synthetic results as market performance')
    parser.add_argument('--project',type=Path,default=Path('.'))
    parser.add_argument('--reproduce-case',action='store_true')
    args=parser.parse_args()
    print(json.dumps(verify(args.project,args.reproduce_case),ensure_ascii=False,indent=2))
