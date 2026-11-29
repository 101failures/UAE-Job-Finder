import copy
import json
import tempfile
import threading
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from http.server import ThreadingHTTPServer
from unittest.mock import patch
from uaejobs.store import Store
from uaejobs.engine import Engine
from uaejobs.server import make_handler
from uaejobs.models import Job,now
from uaejobs.parse import enrich
from fixture_profile import PROFILE
from uaejobs.net import SourceError,Client

class IntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)
        self.config=self.path/'sources.json';self.config.write_text(json.dumps([{'id':'working','name':'Test feed','kind':'greenhouse'},{'id':'blocked','name':'Blocked test feed','kind':'lever'}]))
        self.store=Store(self.path/'db.sqlite3');self.engine=Engine(self.store,self.config)
    def tearDown(self):self.temp.cleanup()
    def test_partial_results_failure_isolation_and_no_silent_demo(self):
        fixture=enrich(Job(id='fixture',source='Test feed',source_id='1',employer='Fixture Co',title='AI Engineer',url='https://example.com/job/1',location='Dubai, UAE',description='Python SQL NLP PyTorch',last_checked=now()))
        def discover(s,c):
            if s['id']=='blocked':raise SourceError('HTTP 403: blocked')
            return [fixture],['Synthetic fixture, test only']
        with patch('uaejobs.engine.discover',side_effect=discover),patch('uaejobs.engine.presence',return_value={'verified':True,'url':'https://example.com/contact','text':'Dubai office'}),patch('uaejobs.engine.verify',side_effect=lambda j,c:j):
            self.engine.start({'query':'AI engineer','mode':'exact'})
            for _ in range(100):
                if not self.engine.running:break
                time.sleep(.01)
            result=self.engine.snapshot()
        self.assertFalse(result['running']);self.assertEqual(len(result['qualifying']),1)
        status={s['id']:s['status'] for s in result['sources']};self.assertEqual(status['working'],'success');self.assertEqual(status['blocked'],'unavailable')
        self.assertIn('not evidence of zero',next(s['detail'] for s in result['sources'] if s['id']=='blocked'))
    def test_http_profile_rank_and_csrf(self):
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.engine));threading.Thread(target=server.serve_forever,daemon=True).start()
        base=f'http://127.0.0.1:{server.server_port}'
        def request(path,data=None,headers=None):
            body=json.dumps(data).encode() if data is not None else None
            req=urllib.request.Request(base+path,data=body,headers={'Content-Type':'application/json',**(headers or {})})
            return urllib.request.urlopen(req)
        try:
            with request('/') as r:
                page=r.read().decode();self.assertIn('Search live sources',page);self.assertIn("script-src 'self'",r.headers['Content-Security-Policy'])
            # Following a link from ChatGPT must load the public app shell.
            with request('/',headers={'Sec-Fetch-Site':'cross-site','Sec-Fetch-Mode':'navigate'}) as r:self.assertEqual(r.status,200)
            # Cross-site API reads and writes must remain blocked.
            with self.assertRaises(urllib.error.HTTPError) as denied:request('/api/bootstrap',headers={'Sec-Fetch-Site':'cross-site'})
            self.assertEqual(denied.exception.code,403)
            with self.assertRaises(urllib.error.HTTPError) as denied:request('/api/profile',copy.deepcopy(PROFILE),{'Sec-Fetch-Site':'cross-site'})
            self.assertEqual(denied.exception.code,403)
            with request('/api/bootstrap') as r:self.assertEqual(json.load(r)['profile']['name'],'')
            with request('/api/discovery/config',{'providers':[{'backend':'bing_rss','enabled':True}]}) as r:self.assertTrue(json.load(r)['saved'])
            self.assertTrue(self.engine.web_config()['enabled'])
            secret='tvly-synthetic-local-test-key'
            with request('/api/discovery/config',{'providers':[{'backend':'tavily','enabled':True}],'tavily_api_key':secret}) as r:self.assertTrue(json.load(r)['saved'])
            with request('/api/bootstrap') as r:
                payload=r.read().decode();self.assertNotIn(secret,payload);self.assertTrue(json.loads(payload)['tavily_configured'])
            with self.assertRaises(urllib.error.HTTPError) as badconfig:request('/api/discovery/config',{'providers':[{'backend':'unknown','enabled':True}]})
            self.assertEqual(badconfig.exception.code,400)
            p=copy.deepcopy(PROFILE);p['professional_years']=1.5
            with request('/api/profile',p) as r:self.assertTrue(json.load(r)['saved'])
            with request('/api/rank',{'query':'Python','weights':{'role':100}}) as r:self.assertEqual(json.load(r)['qualifying'],[])
            with self.assertRaises(urllib.error.HTTPError) as denied:request('/api/profile',p,{'Origin':'https://evil.example'})
            self.assertEqual(denied.exception.code,403)
            with self.assertRaises(urllib.error.HTTPError) as bad:request('/api/rank',{'salary_min':30000,'salary_max':20000})
            self.assertEqual(bad.exception.code,400)
            # Persistence survives construction of a new store.
            self.assertEqual(Store(self.path/'db.sqlite3').setting('profile')['professional_years'],1.5)
        finally:server.shutdown();server.server_close()
    def test_broad_search_finds_employer_outside_config_and_persists_audit(self):
        from test_web import FakeClient,VACANCY,html
        self.store.set_setting('profile',PROFILE)
        self.config.write_text('[]')
        self.config.with_name('search_providers.json').write_text(json.dumps({'enabled':True,'providers':[{'backend':'bing_rss','enabled':True}],'max_queries_per_provider':1,'max_pages':1}))
        with patch('uaejobs.engine.Client',return_value=FakeClient({VACANCY['url']:html()})):
            self.engine.start({'profile_mode':True})
            for _ in range(100):
                if not self.engine.running:break
                time.sleep(.01)
        result=self.engine.snapshot()
        self.assertFalse(result['running']);self.assertEqual(len(result['qualifying']),1)
        self.assertEqual(result['qualifying'][0]['employer'],'Example Test Technology')
        self.assertEqual(result['sources'][0]['id'],'web-discovery');self.assertEqual(result['web']['company_vacancies'],1)
        restarted=Engine(self.store,self.config)
        self.assertEqual(restarted.snapshot()['web']['links_found'],1)

    def test_cached_source_is_marked_cached(self):
        u='https://public.example/jobs';self.store.cache(u,'{"jobs":[]}',200)
        with patch('uaejobs.net.safe_url',side_effect=lambda u:u):
            data,checked,cached=Client(self.store).json(u)
        self.assertTrue(cached);self.assertEqual(data,{'jobs':[]});self.assertTrue(checked)
    def test_no_scheduled_network_on_startup(self):
        with patch('uaejobs.engine.Client',side_effect=AssertionError('unexpected network')):
            e=Engine(self.store,self.config);e.snapshot()

if __name__=='__main__':unittest.main()
