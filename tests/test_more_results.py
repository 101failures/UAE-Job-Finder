"""Regression checks for the supplied Nov 29 result: caps, unread links, native ATS and geography.
Synthetic network fixtures remain isolated from normal results.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uaejobs.models import Job,now
from uaejobs.parse import enrich,eligibility
from uaejobs.net import SourceError
from uaejobs.locations import location_signal,hit_signal,permitted_base
from uaejobs.ranking import results,suggestions
from uaejobs.webdiscovery import read_leads,priority,inferred_attempted
from uaejobs.adapters.public_details import workday,oracle,taleo
from uaejobs.webresolve import Resolver
from uaejobs.websearch import SearchProvider,query_plan
from uaejobs.store import Store
from uaejobs.engine import Engine
from fixture_profile import PROFILE
from test_web import VACANCY,html,FakeClient

TEMPLATE='''<html><h1>AI Engineer</h1><p>Job Description - AI Engineer (REQ123)</p>
<p>Python SQL PyTorch. Our headquarters is in Dubai, United Arab Emirates.</p>
<p>Organization : Fixture AI Company</p><p>Primary Location ---------------- :{location}</p>
<p>Work Locations :Fixture building</p><p>Schedule :Full-time</p>
<form id="application"><input type="file" name="resume"></form></html>'''

class DetailClient:
 def __init__(self,data):self.data=data;self.requests=[]
 def json(self,url):self.requests.append(url);return self.data,now(),False

class MoreResultsTests(unittest.TestCase):
 def job(self,location,**kwargs):
  j=enrich(Job(id=location,source='Fixture',source_id=location,title='AI Engineer',employer='Fixture Co',url='https://company.example/jobs/1',location=location,description='Python SQL PyTorch',**kwargs))
  return eligibility(j,{'verified':True,'url':'https://company.example/contact','text':'Dubai office'})
 def test_abu_dhabi_excluded_from_both_result_sections(self):
  for loc in ['Abu Dhabi','Al Ain','Al Dhafra','Ruwais']:
   j=self.job(loc);j.eligibility='unverified'
   r=results([j],{'profile_mode':True,'exclude_abu_dhabi':True},PROFILE)
   self.assertEqual(r['qualifying'],[]);self.assertEqual(r['unverified'],[])
 def test_non_ad_cities_remain_visible(self):
  for loc in ['Dubai','Sharjah','Ajman','Ras Al Khaimah','Fujairah','Umm Al Quwain']:
   r=results([self.job(loc)],{'profile_mode':True,'exclude_abu_dhabi':True},PROFILE)
   self.assertEqual(len(r['qualifying']),1)
 def test_country_only_no_longer_qualifies_as_non_ad(self):
  r=results([self.job('United Arab Emirates')],{'profile_mode':True,'exclude_abu_dhabi':True},PROFILE)
  self.assertEqual(len(r['qualifying']),0);self.assertEqual(len(r['unverified']),1)
 def test_multiple_locations_keep_explicit_dubai_option(self):
  self.assertEqual(permitted_base(self.job('Abu Dhabi / Dubai')),'allowed')
 def test_explicit_uae_remote_permission_can_work_from_sharjah(self):
  j=self.job('United Arab Emirates',arrangement='remote')
  self.assertEqual(permitted_base(j),'allowed')
 def test_foreign_primary_location_in_long_indexed_text(self):
  for primary in ['India-Karnataka-Bangalore','CA-Ontario','Tampa, Florida']:
   h={'title':'AI Engineer','snippet':'Company does business in the UAE. Primary Location :'+primary+' Work Locations :office'}
   self.assertEqual(hit_signal(h),'foreign')
 def test_foreign_mention_does_not_override_dubai_job(self):
  self.assertEqual(hit_signal({'title':'AI Engineer Dubai','snippet':'Our company also operates in India.'}),'non_ad_uae')
 def test_dubai_junior_prioritised_before_generic_senior(self):
  a={'url':'https://company.example/jobs/1','title':'Junior AI Engineer Dubai','snippet':'Apply'}
  b={'url':'https://company.example/jobs/2','title':'Senior AI Engineer','snippet':'Apply'}
  self.assertGreater(priority(a,{'query':'AI engineer'}),priority(b,{'query':'AI engineer'}))
 def test_full_role_suggestions_include_nlp_llm(self):
  titles=suggestions('AI engineer')
  self.assertIn('NLP engineer',titles);self.assertIn('LLM engineer',titles);self.assertNotIn('ai',titles)
 def test_query_plan_explicit_non_ad_and_early_career_variants(self):
  plan=query_plan({'query':'AI engineer','career_stage':'early','exclude_abu_dhabi':True,'mode':'broad','search_depth':'deep'})
  self.assertTrue(any('Sharjah' in q['query'] for q in plan));self.assertTrue(any('junior' in q['query'] for q in plan));self.assertFalse(any('Abu Dhabi' in q['query'] for q in plan))
 def test_tavily_requests_twenty_and_country_boost(self):
  class C:
   def tavily(self,payload):self.payload=payload;return {'results':[]},now(),False
  c=C();SearchProvider(c,{'backend':'tavily'}).search('AI engineer Dubai',20)
  self.assertEqual(c.payload['max_results'],20);self.assertEqual(c.payload['country'],'united arab emirates');self.assertEqual(c.payload['search_depth'],'basic')
 def test_workday_public_details_without_html(self):
  c=DetailClient({'jobPostingInfo':{'title':'Graduate ML Engineer','jobReqId':'R123','companyName':'Fixture AI','location':'Dubai, United Arab Emirates','jobDescription':'Python SQL. Salary AED 20000 per month.','postedOn':'Posted 30+ Days Ago','startDate':'2026-09-01','timeType':'Full time'}})
  j,org=workday('https://fixture.wd3.myworkdayjobs.com/en-US/External/job/Dubai/Graduate-ML-Engineer_R123',c)
  self.assertIn('/wday/cxs/fixture/External/job/',c.requests[0]);self.assertEqual(j.location,'Dubai, United Arab Emirates');self.assertEqual(j.salary['monthly_aed'],[20000,20000]);self.assertEqual(j.published,'');self.assertTrue(j.updated)
 def test_oracle_specific_job_data_and_office_statement(self):
  c=DetailClient({'items':[{'Id':'123','Title':'AI Engineer','EmployerName':'Fixture AI','PrimaryLocation':'Dubai, United Arab Emirates','ExternalDescriptionStr':'Python SQL.','EmployerDescriptionStr':'Our headquarters is in Dubai, UAE.'}]})
  j,org=oracle('https://fixture.fa.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/job/123',c)
  self.assertEqual(j.title,'AI Engineer');self.assertIn('headquarters',org['description']);self.assertEqual(j.country,'ae')
 def test_oracle_wrong_requisition_not_accepted(self):
  c=DetailClient({'items':[{'Id':'999','Title':'AI Engineer'}]})
  self.assertIsNone(oracle('https://fixture.fa.oraclecloud.com/en/sites/CX_1/job/123',c)[0])
 def test_taleo_explicit_metadata_previously_rejected(self):
  j,_=taleo('https://fixture.taleo.net/careersection/jobdetail.ftl?job=REQ123',TEMPLATE.format(location='Dubai, United Arab Emirates'),now(),False)
  self.assertEqual(j.title,'AI Engineer');self.assertEqual(j.employer,'Fixture AI Company');self.assertEqual(j.country,'ae');self.assertEqual(j.employment,'full-time')
 def test_taleo_foreign_location_not_relabelled_uae(self):
  j,_=taleo('https://fixture.taleo.net/careersection/jobdetail.ftl?job=REQ123',TEMPLATE.format(location='India-Karnataka-Bangalore'),now(),False)
  self.assertEqual(j.country,'in');self.assertEqual(eligibility(j,{'verified':True}).eligibility,'ineligible')
 def test_taleo_unknown_salary_stays_unknown(self):
  j,_=taleo('https://fixture.taleo.net/careersection/jobdetail.ftl?job=REQ123',TEMPLATE.format(location='Dubai')+'<p>Minimum Salary :140878.00</p>',now(),False)
  self.assertEqual(j.salary,{})
 def test_resolver_recognises_public_taleo_page(self):
  u='https://fixture.taleo.net/careersection/jobdetail.ftl?job=REQ123'
  j,lead=Resolver(FakeClient({u:TEMPLATE.format(location='Dubai, United Arab Emirates')}),None).resolve({'url':u,'title':'AI Engineer'})
  self.assertIsNotNone(j);self.assertTrue(lead['attempted']);self.assertEqual(j.eligibility,'eligible');self.assertEqual(j.status,'Employer listing active')
 def test_read_more_never_constructs_search_provider(self):
  hit={'url':VACANCY['url'],'title':VACANCY['title'],'snippet':'Dubai graduate role','attempted':False,'resolved':False}
  r={'leads':[hit],'company_vacancies':0,'pages_attempted':48,'queries':[{'query':'original query'}]};jobs=[]
  with patch('uaejobs.webdiscovery.SearchProvider',side_effect=AssertionError('No new API search should run')):
   read_leads(r,{'exclude_abu_dhabi':True},FakeClient({VACANCY['url']:html()}),[],lambda r:None,jobs.append,limit=100,provider=None)
  self.assertEqual(len(jobs),1);self.assertEqual(r['pages_attempted'],49);self.assertEqual(r['pending_count'],0);self.assertEqual(len(r['queries']),1)
 def test_legacy_unread_leads_can_be_resumed(self):
  self.assertFalse(inferred_attempted({'reason':'Not read: page budget reached.'}))
  self.assertTrue(inferred_attempted({'reason':'SSL certificate error'}))
  with tempfile.TemporaryDirectory() as t:
   store=Store(Path(t)/'db');store.set_setting('last_web_report',{'validation_version':3,'leads':[{'url':'https://example.com/job','title':'AI Engineer Dubai','reason':'Not read: page budget reached.'}]})
   e=Engine(store,Path(t)/'sources.json');self.assertEqual(e.web_report['pending_count'],1)
 def test_old_settings_caps_upgrade_without_losing_provider(self):
  with tempfile.TemporaryDirectory() as t:
   path=Path(t);(path/'sources.json').write_text('[]');(path/'search_providers.json').write_text(json.dumps({'version':4,'enabled':True,'providers':[],'max_queries_per_provider':32,'max_links':600,'max_pages':120}))
   store=Store(path/'db');store.set_setting('search_config',{'version':3,'providers':[{'backend':'tavily','enabled':True}],'max_pages':48})
   config=Engine(store,path/'sources.json').web_config();self.assertEqual(config['max_pages'],120);self.assertTrue(config['providers'][0]['enabled'])

if __name__=='__main__':unittest.main()

class BudgetAndHintsTests(unittest.TestCase):
 def test_company_headquarters_is_not_job_location(self):
  h={'title':'AI Engineer UAE','snippet':'Our company is headquartered in Abu Dhabi. Apply for our UAE openings.'}
  self.assertEqual(hit_signal(h),'uae_unspecified')
 def test_expired_time_budget_prevents_outbound_request(self):
  from uaejobs.net import Client
  with tempfile.TemporaryDirectory() as t,patch('uaejobs.net.safe_url'):
   c=Client(Store(Path(t)/'db'));c.deadline=0
   with patch('urllib.request.build_opener') as request:
    with self.assertRaises(SourceError):c.get('https://company.example/job')
    request.assert_not_called()
 def test_read_budget_exhaustion_keeps_links_pending(self):
  class BudgetClient(FakeClient):
   def page(self,url):raise SourceError('Search time budget reached; continue collected links in another batch')
  hit={'url':'https://company.example/job/1','title':'AI Engineer Dubai','snippet':'Apply','attempted':False,'resolved':False}
  report={'leads':[hit],'pages_attempted':0,'company_vacancies':0}
  read_leads(report,{},BudgetClient(),[],lambda r:None,lambda j:None,1,None)
  self.assertEqual(report['pending_count'],1);self.assertEqual(report['pages_attempted'],0)

if __name__ == '__main__':unittest.main()
