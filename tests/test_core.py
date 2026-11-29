"""Synthetic fixtures; no network, real vacancies, private profile transmission or paid services."""
import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from uaejobs.models import Job,now
from uaejobs.parse import eligibility,extract_salary,extract_experience,extract_nationality,enrich,closed_reason
from uaejobs.ranking import rank,results,dedupe
from fixture_profile import PROFILE
from uaejobs.adapters.ats import greenhouse,lever,smart
from uaejobs.adapters.jsonld import parse_posting
from uaejobs.verification import verify,presence
from uaejobs.store import Store
from uaejobs.net import SourceError,safe_url

SOURCE={'id':'test','name':'Fixture employer feed','employer':'Fixture Co','careers_url':'https://example.com/careers'}
PRESENCE={'verified':True,'text':'Dubai office address','url':'https://example.com/contact'}
P={'query':'AI engineer','mode':'broad','related_titles':['data analyst','software engineer','ai engineer'],'cities':['Sharjah'],'salary_min':25000,'weights':{'role':45,'experience':25,'city':12,'arrangement':8,'salary':10}}

def job(**kwargs):
    values=dict(id='a',source='Fixture feed',source_id='1',title='AI Engineer',employer='Fixture Co',url='https://example.com/jobs/1',location='Dubai, UAE',description='Python SQL PyTorch NLP')
    values.update(kwargs);j=enrich(Job(**values));return eligibility(j,PRESENCE)

class CoreTests(unittest.TestCase):
    def test_uae_onsite_needs_both_evidence_types(self):
        self.assertEqual(job().eligibility,'eligible')
        self.assertEqual(eligibility(job(),{}).eligibility,'unverified')
        self.assertEqual(job(location='London',country='gb').eligibility,'ineligible')
    def test_global_remote_is_not_uae_permission(self):
        self.assertEqual(job(location='Worldwide',arrangement='remote').eligibility,'unverified')
        self.assertEqual(job(location='Worldwide',arrangement='remote',description='Work remotely from the UAE. Python').eligibility,'eligible')
    def test_foreign_remote_restriction(self):
        self.assertEqual(job(location='Dubai / United States',arrangement='remote',description='Must be based in the US. Python').eligibility,'ineligible')
    def test_foreign_job_not_eligible_with_uae_company(self):
        self.assertEqual(job(location='New York',country='us',arrangement='hybrid').eligibility,'ineligible')
    def test_salary_unknown_never_zero(self):
        self.assertEqual(extract_salary('Competitive salary. 5 years of experience.'),{})
        r=rank(job(),P,PROFILE)
        self.assertEqual(r['components']['salary']['value'],.5)
        self.assertFalse(r['excluded_by'])
    def test_annual_aed_explicit_conversion(self):
        s=extract_salary('Base salary AED 240,000–300,000 per year.')
        self.assertEqual(s['monthly_aed'],[20000,25000]);self.assertEqual(s['kind'],'Base pay')
        self.assertEqual(s['period'],'YEAR')
    def test_salary_without_period_visible_but_incomparable(self):
        s=extract_salary('Salary: AED 20,000–30,000. Benefits included.')
        self.assertEqual(s['min'],20000);self.assertEqual(s['max'],30000);self.assertIsNone(s['monthly_aed'])
    def test_zero_published_salary_not_missing(self):
        self.assertEqual(extract_salary('Salary AED 0 per month')['min'],0)
    def test_mixed_currency_range_not_compared(self):
        self.assertEqual(extract_salary('AED 20,000 - USD 30,000 per month'),{})
    def test_foreign_or_hourly_no_conversion(self):
        for t in ['USD 100,000 per year','AED 150 per hour']:
            s=extract_salary(t);self.assertIsNone(s['monthly_aed'])
    def test_no_company_average(self):
        self.assertEqual(extract_salary('Company average salary AED 20,000 per month.'),{})
    def test_preferred_city_salary_stays_and_required_filters(self):
        j=job(salary=extract_salary('AED 20,000 per month'))
        preferred=rank(j,P,PROFILE);self.assertFalse(preferred['excluded_by'])
        self.assertEqual(preferred['components']['city']['value'],0)
        self.assertEqual(preferred['components']['salary']['value'],0)
        self.assertTrue(rank(j,{**P,'salary_required':True},PROFILE)['excluded_by'])
        self.assertTrue(rank(j,{**P,'city_required':True},PROFILE)['excluded_by'])
        self.assertTrue(rank(job(),{**P,'salary_required':True},PROFILE)['excluded_by'])
    def test_rank_weights_change_without_network(self):
        j=job(salary=extract_salary('AED 20,000 per month'))
        a=rank(j,{**P,'weights':{'role':100,'experience':0,'city':0,'arrangement':0,'salary':0}},PROFILE)
        b=rank(j,{**P,'weights':{'role':0,'experience':0,'city':100,'arrangement':0,'salary':0}},PROFILE)
        self.assertGreater(a['score'],b['score']);self.assertEqual(b['score'],0)
    def test_projects_are_not_employment(self):
        r=rank(job(description='Python SQL. 5 years of professional experience.'),P,PROFILE)
        self.assertTrue(r['stretch']);self.assertIsNone(PROFILE['professional_years'])
        self.assertLess(r['components']['experience']['value'],.5)
    def test_experience_and_nationality(self):
        self.assertEqual(extract_experience('At least 3-5 years of relevant experience.','Engineer')['minimum_years'],3)
        self.assertEqual(extract_nationality('UAE nationals preferred','Engineer')[0],'UAE nationals preferred')
        self.assertEqual(extract_nationality('UAE nationals only','Engineer')[0],'UAE nationals only')
        self.assertEqual(extract_nationality('All nationalities welcome','Engineer')[0],'No nationality restriction stated')
        self.assertEqual(extract_nationality('Saudi nationals only','Engineer')[0],'Other explicit restriction')
    def test_software_sales_not_profile_recommendation(self):
        j=job(title='Software Sales Executive',description='Selling Python and SQL products')
        self.assertIsNone(rank(j,{**P,'profile_mode':True},PROFILE))
    def test_unrelated_role_keyword_not_returned(self):
        r=rank(job(title='Restaurant Waiter',description='Use AI engineer tools and Python for a fun office activity'),P,PROFILE)
        self.assertIsNone(r)
    def test_unverified_separate_and_closed_hidden(self):
        a=job();a.status='Closed/expired'
        b=job(id='b');b.eligibility='unverified';b.source_id='2';b.url+='2'
        r=results([a,b],P,PROFILE)
        self.assertEqual(len(r['qualifying']),0);self.assertEqual(len(r['unverified']),1)
    def test_dedupe_same_link_not_different_req(self):
        a=job();b=replace(a,id='b',source='Other feed',url=a.url+'?utm_source=test')
        self.assertEqual(len(dedupe([a,b])),1)
        a.requisition='A';b.requisition='B'
        self.assertEqual(len(dedupe([a,b])),2)
    def test_same_title_different_jobs_kept(self):
        self.assertEqual(len(dedupe([job(),job(id='b',source_id='2',url='https://example.com/jobs/2') ])),2)
    def test_employer_application_preferred(self):
        a=job(employer_owned=False,requisition='A');b=job(id='b',source='Employer direct',url='https://example.com/direct',employer_owned=True,requisition='A')
        r=dedupe([a,b]);self.assertEqual(len(r),1);self.assertEqual(r[0].url,b.url);self.assertTrue(r[0].alternate_links)
    def test_closed_expiry_and_explicit_notice(self):
        self.assertTrue(closed_reason(job(expires='2020-01-01')))
        self.assertTrue(closed_reason(job(),'This job is no longer available'))
        self.assertFalse(closed_reason(job(),'Apply today. We do not close for public holidays.'))
    def test_http_200_insufficient(self):
        class Fake:
            def page(self,u):return '<h1>AI Engineer</h1><p>Careers landing page</p>',now(),False
        j=verify(job(),Fake());self.assertEqual(j.status,'Unable to verify')
    def test_newsletter_form_not_application(self):
        class Fake:
            def page(self,u):return '<h1>AI Engineer</h1><form action="newsletter"><input type="email"></form>',now(),False
        self.assertEqual(verify(job(),Fake()).status,'Unable to verify')
    def test_form_and_specific_identity(self):
        class Fake:
            def page(self,u):return '<h1>AI Engineer</h1><form><input type="file" name="resume"></form>',now(),False
        self.assertEqual(verify(job(),Fake()).status,'Employer listing active')
    def test_blocked_never_reported_as_open(self):
        class Fake:
            def page(self,u):raise SourceError('HTTP 403')
        j=verify(job(),Fake());self.assertEqual(j.status,'Unable to verify');self.assertIn('403',j.verification_evidence[0])
    def test_presence_phrase_must_be_observed(self):
        class Fake:
            def page(self,u):return '<p>Head office Dubai, UAE.</p>',now(),False
        s={'presence_url':'https://example.com/contact','presence_phrase':'Dubai, UAE'}
        self.assertTrue(presence(s,Fake())['verified']);s['presence_phrase']='Sharjah';self.assertFalse(presence(s,Fake())['verified'])
    def test_state_first_discovery_and_cache_persist(self):
        with tempfile.TemporaryDirectory() as t:
            store=Store(Path(t)/'jobs.sqlite3');a=job(first_discovered='2025-01-01T00:00:00+00:00');store.save_job(a);store.set_state(a.id,'saved');store.save_job(job())
            r=store.jobs()[0];self.assertEqual(r.state,'saved');self.assertEqual(r.first_discovered,a.first_discovered)
            store.cache('https://example.com','hello',200);self.assertEqual(store.cached('https://example.com')[0],'hello')
    def test_private_urls_rejected(self):
        for u in ['http://example.com','https://127.0.0.1','https://169.254.169.254','https://example.com:8000','https://user:pass@example.com']:
            with self.assertRaises(SourceError):safe_url(u)

class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.fixtures=json.loads((Path(__file__).parent/'fixtures/jobs.json').read_text())
    def test_greenhouse_updated_not_posted(self):
        j=greenhouse(SOURCE,self.fixtures['greenhouse'],now(),False)
        self.assertEqual(j.published,'');self.assertTrue(j.updated);self.assertEqual(j.salary['monthly_aed'],[20000,20000]);self.assertEqual(j.nationality,'UAE nationals only')
    def test_lever_preserves_multi_location(self):
        j=lever(SOURCE,self.fixtures['lever'],now(),True)
        self.assertIn('UAE, Dubai',j.location);self.assertEqual(j.arrangement,'remote');self.assertEqual(eligibility(j,PRESENCE).eligibility,'eligible');self.assertEqual(j.published,'')
    def test_smart_sections(self):
        j=smart({**SOURCE,'board':'Test'},self.fixtures['smart'],now(),False)
        self.assertIn('Power BI',j.description);self.assertEqual(j.country,'ae');self.assertEqual(j.experience['minimum_years'],2);self.assertEqual(j.published,'')
    def test_jsonld_remote_salary_expiry(self):
        j=parse_posting(SOURCE,self.fixtures['jsonld'],'https://example.com',now(),False)
        self.assertEqual(j.salary['monthly_aed'],[20000,25000]);self.assertEqual(eligibility(j,PRESENCE).eligibility,'eligible');self.assertTrue(closed_reason(j))

if __name__=='__main__':unittest.main()
