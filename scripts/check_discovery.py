"""Probe actual broad discovery and optionally follow employer links. No sample data.
Exit 0: at least one backend returned indexed links. Exit 1: not operational / zero hits.
"""
import argparse
import json
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
from uaejobs.store import Store
from uaejobs.net import Client
from uaejobs.websearch import SearchProvider
from uaejobs.webresolve import Resolver
from uaejobs.models import now

p=argparse.ArgumentParser();p.add_argument('--query',default='graduate AI engineer UAE careers apply');p.add_argument('--follow',type=int,default=0,help='Follow up to this many returned pages (default 0)');p.add_argument('--output');args=p.parse_args()
root=Path(__file__).resolve().parent.parent
config=json.loads((root/'search_providers.json').read_text())
report={'checked':now(),'query':args.query,'providers':[],'company_vacancies':[],'leads':[]}
with tempfile.TemporaryDirectory() as t:
    client=Client(Store(Path(t)/'diagnostic.sqlite3'))
    for c in config['providers']:
        if not c.get('enabled',True):continue
        provider=SearchProvider(client,c)
        try:
            hits=provider.search(args.query,10);row={'backend':provider.backend,'status':'success','links':len(hits),'sample_links':[h['url'] for h in hits[:3]]}
            if args.follow:
                resolver=Resolver(client,provider,json.loads((root/'sources.json').read_text()))
                for h in hits[:min(args.follow,10)]:
                    job,lead=resolver.resolve(h)
                    if job:report['company_vacancies'].append({'title':job.title,'employer':job.employer,'url':job.apply_url or job.url,'uae':job.eligibility,'status':job.status})
                    else:report['leads'].append(lead)
        except Exception as e:row={'backend':provider.backend,'status':'unavailable','error':str(e)}
        report['providers'].append(row);print(json.dumps(row,ensure_ascii=False),flush=True)
if args.output:Path(args.output).write_text(json.dumps(report,indent=2,ensure_ascii=False)+'\n',encoding='utf-8')
print(f"Resolved {len(report['company_vacancies'])} company vacancies; {len(report['leads'])} unresolved inspected leads.")
sys.exit(0 if any(x.get('links',0)>0 for x in report['providers']) else 1)
