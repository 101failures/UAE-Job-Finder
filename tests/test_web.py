import json
import io
import os
from datetime import datetime,timezone
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uaejobs.net import SourceError
from uaejobs.models import now
from uaejobs.websearch import query_plan,parse_rss,SearchProvider,SearchHTML,unique_hits,aggregator,ats,same_site,valid_search_hits,SearchQualityError
from uaejobs.webresolve import Resolver,title_matches,employer_matches,extract_presence_text
from uaejobs.webdiscovery import run_web
from uaejobs.ranking import results
from fixture_profile import PROFILE
from uaejobs.adapters.jsonld import Page

VACANCY={
 '@type':'JobPosting','title':'Graduate AI Engineer','url':'https://careers.exampletest.example/jobs/ai-123',
 'description':'Python SQL NLP PyTorch. Fresh graduates welcome. Base salary AED 240,000 per year.',
 'identifier':{'value':'REQ-123'},'hiringOrganization':{'@type':'Organization','name':'Example Test Technology','sameAs':'https://exampletest.example','address':{'streetAddress':'Office 101','addressLocality':'Dubai','addressCountry':'AE'}},
 'jobLocation':{'address':{'addressLocality':'Dubai','addressCountry':'AE'}},'employmentType':'FULL_TIME','datePosted':'2026-11-01'
}

def html(data=VACANCY):return '<html><h1>'+data['title']+'</h1><script type="application/ld+json">'+json.dumps(data)+'</script><form id="application"><input type="file" name="resume"></form></html>'

class FakeClient:
 def __init__(self,pages=None):self.pages=pages or {};self.calls=[]
 def page(self,url):
  self.calls.append(url)
  if url in self.pages:return self.pages[url],now(),False
  raise SourceError('HTTP 403: blocked test page')
 def get(self,url,**kwargs):
  self.calls.append(url)
  return '<rss><channel><item><title>Graduate AI Engineer</title><link>https://careers.exampletest.example/jobs/ai-123</link><description>Indexed snippet, not authoritative</description></item></channel></rss>',now(),False
 def json(self,url):raise SourceError('No test JSON for '+url)

class WebTests(unittest.TestCase):
 def test_regression_generic_ai_pages_are_not_job_leads(self):
  hits=[{'url':'https://openai.com/','title':'OpenAI Research & Deployment','snippet':'News about AI models'}, {'url':'https://gemini.google.com/','title':'Google Gemini','snippet':'Get help with writing and planning'}, {'url':'https://en.wikipedia.org/wiki/Artificial_intelligence','title':'Artificial intelligence','snippet':'Definition of AI'}]
  hits.append({'url':'https://equipment.example/fuel-bladders','title':'Fuel Bladders for UAVs','snippet':'Design and applications of fuel tanks.'})
  with self.assertRaises(SearchQualityError):valid_search_hits(hits,'AI engineer UAE jobs careers apply')
 def test_site_constraint_ignored_is_not_success(self):
  hits=[{'url':'https://unrelated.example/jobs/1','title':'AI Engineer UAE','snippet':'Apply now'}]
  with self.assertRaises(SearchQualityError):valid_search_hits(hits,'AI engineer UAE site:jobs.lever.co')
 def test_site_constraint_filters_foreign_domains(self):
  hits=[{'url':'https://jobs.lever.co/employer/123','title':'AI Engineer','snippet':'Apply'}, {'url':'https://other.example/jobs/1','title':'Engineer','snippet':'Apply'}]
  self.assertEqual(len(valid_search_hits(hits,'AI engineer site:jobs.lever.co')),1)
 def test_irrelevant_search_response_stops_provider(self):
  class C:
   def get(self,*args,**kwargs):return '<rss><channel><item><title>Chatbot</title><link>https://chat.example/</link><description>Chat online</description></item></channel></rss>',now(),False
  r=run_web({'providers':[{'backend':'bing_rss'}]},{'query':'AI engineer UAE'},C(),[],lambda r:None,lambda j:None)
  self.assertEqual(r['providers'][0]['status'],'unavailable');self.assertEqual(r['queries'][0]['status'],'invalid-results');self.assertEqual(r['links_found'],0)
 def test_short_aliases_do_not_replace_role_queries(self):
  plan=query_plan({'query':'AI engineer','mode':'related'})
  self.assertFalse(any(x['query'].lower().startswith('ai uae ') or x['query'].lower().startswith('ml uae ') for x in plan))
 def test_tavily_uses_basic_results_without_generated_answer(self):
  class C:
   def tavily(self,payload):
    self.payload=payload
    return {'results':[{'url':'https://jobs.lever.co/acme/123','title':'AI Engineer','content':'Apply for a vacancy'}]},now(),False
  c=C();hits=SearchProvider(c,{'backend':'tavily'}).search('AI engineer UAE site:jobs.lever.co')
  self.assertEqual(hits[0]['provider'],'tavily');self.assertFalse(c.payload['include_answer']);self.assertFalse(c.payload['include_raw_content']);self.assertEqual(c.payload['search_depth'],'basic');self.assertEqual(c.payload['include_domains'],['jobs.lever.co'])
 def test_tavily_missing_key_makes_no_request(self):
  from uaejobs.net import Client
  from uaejobs.store import Store
  with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,{},clear=True):
   c=Client(Store(Path(t)/'db'))
   with patch('urllib.request.build_opener') as request:
    with self.assertRaises(SourceError):c.tavily({'query':'AI engineer UAE'})
    request.assert_not_called()
 def test_tavily_authorization_not_put_in_cache_or_body(self):
  from uaejobs.net import Client
  from uaejobs.store import Store
  class Response(io.BytesIO):pass
  class Opener:
   def open(self,req,timeout):
    self.req=req
    return Response(b'{"results":[]}')
  with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,{},clear=True),patch('uaejobs.net.safe_url'):
   store=Store(Path(t)/'db');key='tvly-test-secret-never-share';store.set_setting('tavily_api_key',key);c=Client(store);op=Opener()
   with patch('urllib.request.build_opener',return_value=op):c.tavily({'query':'AI engineer UAE','include_answer':False,'search_depth':'basic'})
   self.assertEqual(op.req.get_header('Authorization'),'Bearer '+key);self.assertNotIn(key,op.req.data.decode())
   with store.connect() as db:cached=str(db.execute('SELECT url,body FROM cache').fetchall())
   self.assertNotIn(key,cached)
 def test_tavily_local_monthly_cap_stops_requests(self):
  from uaejobs.net import Client
  from uaejobs.store import Store
  with tempfile.TemporaryDirectory() as t,patch.dict(os.environ,{},clear=True),patch('uaejobs.net.safe_url'):
   store=Store(Path(t)/'db');store.set_setting('tavily_api_key','tvly-test-not-real');store.set_setting('tavily_local_usage',{'month':datetime.now(timezone.utc).strftime('%Y-%m'),'requests':500})
   with patch('urllib.request.build_opener') as request:
    with self.assertRaises(SourceError):Client(store).tavily({'query':'AI engineer UAE'})
    request.assert_not_called()
 def test_plan_is_not_an_employer_allowlist(self):
  plan=query_plan({'query':'AI engineer','mode':'related'})
  self.assertTrue(any('site:' not in q['query'] for q in plan))
  for target in ['linkedin.com','bayt.com','oraclecloud.com','myworkdayjobs.com','jobs.ashbyhq.com']:
   self.assertTrue(any(target in q['query'] for q in plan),target)
  self.assertFalse(any('Example Candidate' in q['query'] for q in plan))
 def test_profile_search_multiple_career_families(self):
  plan=query_plan({'profile_mode':True});openq=[x['query'] for x in plan if x['group'].startswith('Open web')]
  self.assertTrue(any('data analyst' in q for q in openq));self.assertTrue(any('software' in q for q in openq))
 def test_rss_parser_and_bad_markup(self):
  items=parse_rss('<rss><channel><item><title>AI &amp; ML</title><link>https://company.example/jobs/1</link><description>Snippet</description></item></channel></rss>')
  self.assertEqual(items[0]['title'],'AI & ML')
  with self.assertRaises(SourceError):parse_rss('<html>Access denied</html>')
 def test_search_request_does_not_include_profile(self):
  c=FakeClient();r=SearchProvider(c,{'backend':'bing_rss'}).search('AI engineer UAE')
  self.assertEqual(len(r),1);self.assertIn('format=rss',c.calls[0]);self.assertNotIn('Example Candidate',c.calls[0])
 def test_duckduckgo_challenge_stops(self):
  class C:
   def page(self,u):return '<form id="challenge-form">captcha</form>',now(),False
  with self.assertRaises(SourceError):SearchProvider(C(),{'backend':'duckduckgo_html'}).search('AI jobs UAE')
 def test_ddg_html_links(self):
  p=SearchHTML();p.feed('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fcompany.example%2Fjobs%2F1">AI Engineer</a><a class="result__snippet">Real snippet</a>')
  self.assertEqual(p.items[0]['url'],'https://company.example/jobs/1');self.assertEqual(p.items[0]['title'],'AI Engineer')
 def test_links_dedupe_keeps_query_trail(self):
  a={'url':'https://company.example/job/1?utm_source=a','query':'first'};b={'url':'https://company.example/job/1','query':'second'}
  r=unique_hits([a,b]);self.assertEqual(len(r),1);self.assertEqual(r[0]['queries'],['first','second'])
 def test_domain_classification_no_lookalikes(self):
  self.assertTrue(ats('https://job-boards.greenhouse.io/company/jobs/1'))
  self.assertFalse(ats('https://greenhouse.io.evil.example/job'))
  self.assertTrue(aggregator('https://ae.indeed.com/viewjob?jk=1'))
  self.assertFalse(same_site('https://company.example','https://company.example.evil.test'))
 def test_anchor_parser_does_not_absorb_page_text(self):
  p=Page();p.feed('<a href="/apply">Apply</a><p>Unrelated later text</p>')
  self.assertEqual(p.links[0]['text'],'Apply')
 def test_new_employer_not_in_sources_is_resolved(self):
  u=VACANCY['url'];c=FakeClient({u:html()});r=Resolver(c,None,[])
  job,lead=r.resolve({'url':u,'title':'Graduate AI Engineer','snippet':'untrusted','query':'AI jobs UAE','provider':'fixture'})
  self.assertIsNotNone(job);self.assertTrue(job.application_verified);self.assertTrue(lead['resolved']);self.assertEqual(job.employer,'Example Test Technology')
  self.assertEqual(job.eligibility,'eligible');self.assertEqual(job.salary['monthly_aed'],[20000,20000]);self.assertEqual(job.status,'Employer listing active')
 def test_snippet_never_becomes_salary_or_eligibility(self):
  hit={'url':'https://blocked.example/jobs/1','title':'AI Engineer','snippet':'Dubai office salary AED 90000 per month','query':'AI UAE'}
  job,lead=Resolver(FakeClient(),None).resolve(hit)
  self.assertIsNone(job);self.assertFalse(lead['resolved']);self.assertIn('403',lead['reason']);self.assertNotIn('salary',lead)
 def test_blocked_ats_stays_direct_lead_not_verified_job(self):
  u='https://jobs.lever.co/unknown/12345678901234567890123456'
  job,lead=Resolver(FakeClient(),None).resolve({'url':u,'title':'AI Engineer'})
  self.assertIsNone(job);self.assertEqual(lead['company_url'],u);self.assertFalse(lead['resolved'])
 def test_aggregator_redirect_resolves_matching_company(self):
  direct=VACANCY['url'];third='https://www.bayt.com/en/uae/jobs/ai-123'
  thirddata={**VACANCY,'url':third}
  pages={third:html(thirddata)+'<a href="'+direct+'">Apply on company website</a>',direct:html()}
  class Provider:
   def search(self,*args):return []
  job,lead=Resolver(FakeClient(pages),Provider()).resolve({'url':third,'title':'Graduate AI Engineer'})
  self.assertIsNotNone(job);self.assertEqual(job.url,direct);self.assertTrue(job.employer_owned);self.assertEqual(job.alternate_links[0]['url'],third)
 def test_searxng_json_provider(self):
  class C:
   def json(self,url):return {'results':[{'url':'https://company.example/jobs/1','title':'AI Engineer','content':'Indexed'}]},now(),False
  hits=SearchProvider(C(),{'backend':'searxng','url':'https://search.example'}).search('AI engineer UAE')
  self.assertEqual(hits[0]['provider'],'searxng');self.assertEqual(hits[0]['title'],'AI Engineer')
 def test_wide_generates_more_queries(self):
  a=query_plan({'query':'AI engineer','mode':'related'})
  b=query_plan({'query':'AI engineer','mode':'related','search_depth':'deep'})
  self.assertGreater(len(b),len(a))
 def test_different_company_not_merged(self):
  self.assertFalse(employer_matches('Example Test Technology','Unrelated Holdings'))
  self.assertFalse(title_matches('Data Analyst','Restaurant Waiter'))
 def test_foreign_vacancy_cannot_qualify(self):
  u=VACANCY['url'];d={**VACANCY,'jobLocation':{'address':{'addressLocality':'London','addressCountry':'GB'}}}
  job,_=Resolver(FakeClient({u:html(d)}),None).resolve({'url':u,'title':d['title']})
  self.assertEqual(job.eligibility,'ineligible')
 def test_independent_presence_required(self):
  u=VACANCY['url'];org={**VACANCY['hiringOrganization']};org.pop('address');d={**VACANCY,'hiringOrganization':org}
  job,_=Resolver(FakeClient({u:html(d)}),None).resolve({'url':u,'title':d['title']})
  self.assertEqual(job.eligibility,'unverified')
 def test_presence_needs_operating_statement(self):
  self.assertFalse(extract_presence_text('This job is based in Dubai.'))
  self.assertTrue(extract_presence_text('Our headquarters is in Dubai, United Arab Emirates.'))
 def test_no_fake_job_from_multi_listing_page(self):
  u=VACANCY['url'];second={**VACANCY,'url':'https://careers.exampletest.example/jobs/other'}
  # A general overview URL matches neither item.
  page=html()+html(second)
  job,lead=Resolver(FakeClient({'https://careers.exampletest.example/jobs':page}),None).resolve({'url':'https://careers.exampletest.example/jobs','title':'Careers'})
  self.assertIsNone(job);self.assertIn('overview',lead['reason'])
 def test_end_to_end_web_queries_to_ranked_new_company(self):
  c=FakeClient({VACANCY['url']:html()});reports=[];jobs=[]
  config={'providers':[{'backend':'bing_rss'}],'max_queries_per_provider':2,'max_pages':2}
  report=run_web(config,{'query':'AI engineer','mode':'related'},c,[],lambda r:reports.append(r['phase']),jobs.append)
  self.assertEqual(report['links_found'],1);self.assertEqual(report['pages_attempted'],1);self.assertEqual(report['company_vacancies'],1)
  self.assertEqual(len(results(jobs,{'profile_mode':True},PROFILE)['qualifying']),1)
 def test_blocked_provider_stops_and_reports_not_zero_jobs(self):
  class C:
   def get(self,*args,**kwargs):raise SourceError('HTTP 403')
  report=run_web({'providers':[{'backend':'bing_rss'}]},{'query':'AI'},C(),[],lambda r:None,lambda j:None)
  self.assertEqual(report['providers'][0]['status'],'unavailable');self.assertEqual(len(report['queries']),1)

if __name__=='__main__':unittest.main()
