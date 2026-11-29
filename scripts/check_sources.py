"""Read-only live endpoint smoke check. Does not send profile data or seed app results."""
import argparse
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from uaejobs.store import Store
from uaejobs.net import Client
from uaejobs.adapters import discover

parser=argparse.ArgumentParser();parser.add_argument('--output',help='Optional JSON report path');args=parser.parse_args()
report=[]
with tempfile.TemporaryDirectory() as t:
    client=Client(Store(Path(t)/'check.sqlite3'))
    for s in json.loads((Path(__file__).resolve().parent.parent/'sources.json').read_text()):
        if not s.get('enabled',True):continue
        try:
            jobs,notes=discover(s,client);row={'source':s['name'],'status':'success','postings':len(jobs),'notes':notes}
        except Exception as e:row={'source':s['name'],'status':'unavailable','error':str(e)}
        report.append(row);print(json.dumps(row),flush=True)
if args.output:Path(args.output).write_text(json.dumps(report,indent=2)+'\n')
sys.exit(0 if any(r['status']=='success' for r in report) else 1)
