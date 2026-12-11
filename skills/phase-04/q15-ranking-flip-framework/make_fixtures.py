"""Generate deterministic, deliberately synthetic old/new ranking acceptance fixtures."""
import csv
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATES = ['2025-01-01','2025-01-02','2025-01-03','2025-01-06','2025-01-07','2025-01-08']
NOISE = [-.012, .005, -.004, .013, -.008, .006]
MEANS = {
    'flip': {'old': [.009,.006,-.002], 'new': [.002,.012,-.001],
             'execution_only': [.006,.009,-.001], 'cost_only': [.005,.008,-.002]},
    'stable': {'old': [.010,.006,.001], 'new': [.008,.004,0.]}
}


def main():
    for kind, scenarios in MEANS.items():
        path = ROOT/'examples'/kind/'daily.csv'
        with path.open('w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(('date','strategy_id','scenario_id','period_return','gross_pnl','fee','net_pnl'))
            for scenario, offsets in scenarios.items():
                for idx, strategy in enumerate(('A','B','C')):
                    for d, shock in zip(DATES, NOISE):
                        ret = round(offsets[idx]+shock, 8)
                        fee = 20 if scenario in ('new','cost_only') else 0
                        net = round(ret*1000000, 2)
                        w.writerow((d,strategy,scenario,f'{ret:.8f}',f'{net+fee:.2f}',f'{fee:.2f}',f'{net:.2f}'))
        print('FIXTURE_WRITTEN',kind,path.name)


if __name__ == '__main__':
    main()
