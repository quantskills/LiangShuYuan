"""Inventory dates in existing research artifacts, without fetching any new market data.
This bounds observed exposure, not invisible model memory or unrecorded reads.
"""
from pathlib import Path
import argparse,hashlib,json,zipfile,datetime,csv,io,math,collections
parser=argparse.ArgumentParser();parser.add_argument('--root',type=Path,required=True);parser.add_argument('--out',type=Path,required=True);parser.add_argument('--local-task2-only',action='store_true');args=parser.parse_args()
root=args.root.resolve();out=args.out.resolve();seen=set();found=[];skipped=[];counts=collections.Counter()
EXCLUDE={'.git','.venv','venv','node_modules','vendor','__pycache__','site-packages','.cache'}
MAX=64*1024*1024

def numeric(v):
 try:return not isinstance(v,bool) and math.isfinite(float(v))
 except (ValueError,TypeError):return False

def day(v):
 s=str(v); s=s[:10] if '-' in s else s[:8]
 try:return datetime.datetime.strptime(s,'%Y-%m-%d' if '-' in s else '%Y%m%d').date().isoformat()
 except ValueError:return None

def bars(x,contract=None):
 if isinstance(x,dict):
  contract=x.get('symbol',x.get('contract',contract))
  if any(numeric(x.get(k)) for k in ('open','open_price')) and any(numeric(x.get(k)) for k in ('close','close_price')):
   d=next((v for k in ('date','day','trade_date','trading_day','bar_label','datetime') if (v:=day(x.get(k))) is not None),None)
   if d:yield (str(contract) if contract is not None else 'UNKNOWN',d)
  for v in x.values():
   if isinstance(v,(dict,list)):yield from bars(v,contract)
 elif isinstance(x,list):
  for v in x:
   if isinstance(v,(dict,list)):yield from bars(v,contract)

def inspect(raw,label,suffix):
 h=hashlib.sha256(raw).hexdigest()
 if h in seen:counts['duplicate_content']+=1;return
 seen.add(h);counts['unique_content']+=1
 try:
  if suffix=='.json':obj=json.loads(raw)
  elif suffix=='.jsonl':obj=[json.loads(line) for line in raw.decode().splitlines() if line.strip()]
  elif suffix=='.csv':obj=list(csv.DictReader(io.StringIO(raw.decode('utf-8-sig'))))
  else:return
  by=collections.defaultdict(set)
  for c,d in bars(obj):by[c].add(d)
  if by:
   found.append(dict(source=label,sha256=h,bytes=len(raw),contracts={c:dict(min=min(ds),max=max(ds),dates=sorted(ds)) for c,ds in by.items()}))
 except (ValueError,UnicodeError,RecursionError) as e:skipped.append(dict(source=label,reason=type(e).__name__))

paths=[]
if args.local_task2_only:
 for base in (root/'outputs').glob('task2*'):
  if base.resolve()==out.parent:continue
  if base.is_dir():paths.extend(base.rglob('*'))
  elif base.is_file():paths.append(base)
 paths.extend((root/'skills/evo-pnl-attribution/assets').rglob('*'))
else:paths=list(root.rglob('*'))
for p in paths:
 if not p.is_file() or p.resolve()==out or EXCLUDE.intersection(p.relative_to(root).parts):continue
 suffix=p.suffix.lower();label=str(p.relative_to(root))
 if suffix not in ('.json','.jsonl','.csv','.zip','.strategy'):continue
 counts['files_considered']+=1
 if suffix in ('.zip','.strategy'):
  if not zipfile.is_zipfile(p):continue
  try:
   with zipfile.ZipFile(p) as z:
    for m in z.infolist():
     n=Path(m.filename)
     if n.suffix not in ('.json','.jsonl','.csv') or EXCLUDE.intersection(n.parts):continue
     if m.file_size>MAX:skipped.append(dict(source=label+'!'+m.filename,reason='member_over_64MiB'));continue
     inspect(z.read(m),label+'!'+m.filename,n.suffix)
  except (zipfile.BadZipFile,RuntimeError) as e:skipped.append(dict(source=label,reason=type(e).__name__))
 elif p.stat().st_size>MAX:skipped.append(dict(source=label,reason='file_over_64MiB'))
 else:inspect(p.read_bytes(),label,suffix)
by=collections.defaultdict(set)
for f in found:
 for c,r in f['contracts'].items():by[c].update(r['dates'])
result=dict(schema='existing-market-date-inventory-v1',created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),root=str(root),counts=dict(counts),market_artifacts=found,summary={c:dict(min=min(ds),max=max(ds),unique_dates=len(ds),dates=sorted(ds)) for c,ds in sorted(by.items())},skipped=skipped,limits=['Only existing JSON/JSONL/CSV and matching archive members scanned','A date is identified only alongside numeric open and close; other encodings may be missed','No new data fetched; does not independently prove platform/model has never read another resource','Task2 scope only when local-task2-only; duplicated bytes counted once'])
out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(dict(counts=dict(counts),market_artifacts=len(found),skipped=len(skipped),summary={c:{k:v for k,v in x.items() if k!='dates'} for c,x in result['summary'].items()}),ensure_ascii=False))
