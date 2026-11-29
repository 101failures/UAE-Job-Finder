import argparse
import json
import os
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit,parse_qs
from .store import Store
from .engine import Engine
from .defaults import PROFILE,PREFERENCES
from .ranking import suggestions,DEFAULT_WEIGHTS

ROOT=Path(__file__).resolve().parent.parent

def preferences(p):
    if not isinstance(p,dict):raise ValueError('Preferences must be an object')
    result={**PREFERENCES,**p}
    for k in ('salary_min','salary_max'):
        val=result.get(k)
        result[k]=None if val in ('',None) else float(val)
        if result[k] is not None and (not 0<=result[k]<=10000000):raise ValueError('Salary out of bounds')
    if result['salary_min'] and result['salary_max'] and result['salary_min']>result['salary_max']:raise ValueError('Minimum salary exceeds maximum')
    w=result.get('weights',DEFAULT_WEIGHTS)
    result['weights']={k:float(w.get(k,v)) for k,v in DEFAULT_WEIGHTS.items()}
    if any(not 0<=v<=100 for v in result['weights'].values()) or sum(result['weights'].values())<=0:raise ValueError('Weights must be 0–100 with a positive total')
    return result

def make_handler(engine):
    class Handler(BaseHTTPRequestHandler):
        server_version='LocalUAEJobs/1.0'
        def send(self,data,status=200,mime='application/json; charset=utf-8'):
            body=json.dumps(data,ensure_ascii=False).encode() if mime.startswith('application/json') else data
            self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers();self.wfile.write(body)
        def local(self):
            host=self.headers.get('Host','').split(':')[0]
            if host not in ('127.0.0.1','localhost'):self.send({'error':'Localhost requests only'},403);return False
            origin=self.headers.get('Origin')
            if origin and origin!=f'http://{self.headers.get("Host")}':self.send({'error':'Cross-origin request blocked'},403);return False
            public_asset = self.command == 'GET' and urlsplit(self.path).path in ('/', '/app.js', '/style.css')
            if self.headers.get('Sec-Fetch-Site') == 'cross-site' and not public_asset:
                self.send({'error':'Cross-site request blocked'},403);return False
            return True
        def do_GET(self):
            if not self.local():return
            path=urlsplit(self.path).path
            try:
                if path=='/api/bootstrap':
                    self.send({'profile':engine.store.setting('profile',PROFILE),'defaults':PREFERENCES,'preferences':{**PREFERENCES,**engine.store.setting('preferences',{})},'sources':engine.source_config(),'discovery_config':engine.web_config(),'tavily_configured':bool(os.environ.get('TAVILY_API_KEY') or engine.store.setting('tavily_api_key',''))});return
                if path=='/api/status':self.send(engine.snapshot());return
                if path=='/api/suggestions':
                    q=parse_qs(urlsplit(self.path).query);self.send(suggestions(q.get('q',[''])[0],q.get('mode',['related'])[0]));return
                files={'/':'index.html','/app.js':'app.js','/style.css':'style.css'}
                if path in files:
                    mime={'/':'text/html; charset=utf-8','/app.js':'text/javascript; charset=utf-8','/style.css':'text/css; charset=utf-8'}[path]
                    self.send((ROOT/'static'/files[path]).read_bytes(),mime=mime);return
                self.send({'error':'Not found'},404)
            except Exception as e:self.send({'error':str(e)},500)
        def do_POST(self):
            if not self.local():return
            try:
                if 'application/json' not in self.headers.get('Content-Type',''):raise ValueError('JSON required')
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=262144:raise ValueError('Body must be 1–262144 bytes')
                data=json.loads(self.rfile.read(length));path=urlsplit(self.path).path
                if path=='/api/search':engine.start(preferences(data));self.send({'started':True},202)
                elif path=='/api/read-more':engine.resume(preferences(data),retry_failed=bool(data.get('retry_failed')));self.send({'started':True},202)
                elif path=='/api/rank':
                    p=preferences(data);engine.store.set_setting('preferences',p);self.send(engine.snapshot(p,all_jobs=bool(p.get('state'))))
                elif path=='/api/discovery/config':
                    if engine.running:raise ValueError('Wait for the current search to finish before changing backends')
                    providers=data.get('providers',[])
                    allowed={'tavily','bing_rss','duckduckgo_html','searxng'}
                    if not isinstance(providers,list) or len(providers)>4 or any(not isinstance(x,dict) or x.get('backend') not in allowed for x in providers):raise ValueError('Invalid search backend configuration')
                    if len({x['backend'] for x in providers})!=len(providers):raise ValueError('Duplicate backend')
                    if not any(x.get('enabled') for x in providers):raise ValueError('Enable at least one search backend')
                    for x in providers:
                        if x['backend']=='searxng' and x.get('enabled'):
                            u=urlsplit(x.get('url',''))
                            if u.scheme!='https' or not u.hostname or u.username or u.password or u.port not in (None,443):raise ValueError('SearXNG must be a public HTTPS URL on port 443')
                    secret=data.get('tavily_api_key','')
                    if secret:
                        if not isinstance(secret,str) or not 16<=len(secret)<=512 or any(c in secret for c in '\r\n'):raise ValueError('Invalid API key format')
                        engine.store.set_setting('tavily_api_key',secret.strip())
                    if data.get('clear_tavily_key'):engine.store.set_setting('tavily_api_key','')
                    conf=engine.web_config();conf.update(enabled=True,providers=providers)
                    engine.store.set_setting('search_config',conf);self.send({'saved':True})
                elif path=='/api/profile':
                    if not isinstance(data,dict) or not isinstance(data.get('skills'),list) or not all(isinstance(x,str) for x in data['skills']):raise ValueError('Profile needs a skills list')
                    data={**PROFILE,**data}
                    for key in ('experience','projects','skills','languages','interests'):
                        values=data.get(key,[])
                        if not isinstance(values,list) or len(values)>200 or not all(isinstance(x,str) and len(x)<=5000 for x in values):raise ValueError('Invalid profile '+key)
                    if any(not isinstance(data.get(key,''),str) or len(data.get(key,''))>5000 for key in ('name','education','base_city')):raise ValueError('Invalid profile text')
                    if data.get('uae_national') is not None and type(data['uae_national']) is not bool:raise ValueError('Invalid nationality choice')
                    if data.get('career_stage','any') not in ('any','early','experienced'):raise ValueError('Invalid career stage')
                    if data.get('professional_years') is not None:
                        data['professional_years']=float(data['professional_years'])
                        if not 0<=data['professional_years']<=70:raise ValueError('Invalid professional years')
                    engine.store.set_setting('profile',data);self.send({'saved':True})
                elif path=='/api/state':engine.store.set_state(data['id'],data['state']);self.send({'saved':True})
                else:self.send({'error':'Not found'},404)
            except (ValueError,TypeError,KeyError) as e:self.send({'error':str(e)},400)
            except Exception as e:self.send({'error':str(e)},500)
        def log_message(self,fmt,*args):
            # Do not log queries, profile, source responses or user data.
            pass
    return Handler

def main():
    parser=argparse.ArgumentParser(description='Local UAE role finder (Python 3.10+)')
    parser.add_argument('--port',type=int,default=8765)
    parser.add_argument('--data-dir',default=str(ROOT/'data'))
    args=parser.parse_args();store=Store(Path(args.data_dir)/'jobs.sqlite3');engine=Engine(store,ROOT/'sources.json')
    server=ThreadingHTTPServer(('127.0.0.1',args.port),make_handler(engine))
    print(f'Open http://127.0.0.1:{args.port} — Ctrl+C to stop. Search runs only when requested.',flush=True)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()
