"""Build reproducible single-ZIP release of the generic ranking-flip framework."""
import hashlib
import zipfile
from pathlib import Path

from run_examples import main as accept

ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT/'ranking-flip-framework-1.0.0.zip'
FILES = ('README.md','METHOD.md','rankflip.py','verify.py','run_examples.py',
         'make_fixtures.py','package_release.py','tests/test_framework.py',
         'examples/flip/config.json','examples/flip/daily.csv',
         'examples/stable/config.json','examples/stable/daily.csv',
         'examples/incomparable/config.json','acceptance.json')
RESULT_NAMES = ('summary.csv','rankings.csv','paired_daily.csv','comparison.csv',
                'decision.json','coverage.json','manifest.json')


def build():
    accept()  # package only a passing suite and regenerated, audited results
    names = list(FILES)
    for case in ('flip','stable'):
        names += [f'examples/{case}/results/{n}' for n in RESULT_NAMES]
    names += ['examples/flip/results/effects.csv']
    if len(set(names)) != len(names):
        raise ValueError('duplicate archive entries')
    for n in names:
        if not (ROOT/n).is_file():
            raise ValueError('missing release component: '+n)
    with zipfile.ZipFile(BUNDLE,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for n in sorted(names):
            meta = zipfile.ZipInfo(n,date_time=(1980,1,1,0,0,0))
            meta.compress_type = zipfile.ZIP_DEFLATED
            meta.external_attr = 0o644 << 16
            z.writestr(meta,(ROOT/n).read_bytes(),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    with zipfile.ZipFile(BUNDLE) as z:
        if z.testzip() is not None or set(z.namelist()) != set(names):
            raise ValueError('archive validation failed')
        for n in names:
            if z.read(n) != (ROOT/n).read_bytes():
                raise ValueError('source/archive content mismatch: '+n)
    digest = hashlib.sha256(BUNDLE.read_bytes()).hexdigest()
    (ROOT/'release-sha256.txt').write_text(f'{digest}  {BUNDLE.name}\n',encoding='ascii')
    print('GENERIC_RANKFLIP_BUNDLE_PASS',len(names),'files','sha256',digest)


if __name__=='__main__':
    build()
