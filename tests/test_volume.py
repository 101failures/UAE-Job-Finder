"""Regressions from the supplied 97-link search; all vacancies are synthetic."""
import unittest
from unittest.mock import patch
from test_core import job
from fixture_profile import PROFILE
from test_web import FakeClient
from uaejobs.locations import allowed_base, skip_indexed_area
from uaejobs.opportunities import potential_links, specific_vacancy
from uaejobs.ranking import rank
from uaejobs.websearch import SearchQualityError, query_plan
from uaejobs.webdiscovery import run_web, read_leads
from uaejobs.webresolve import Resolver


P={'query':'AI engineer','exclude_abu_dhabi':True,'ad_salary_exception':True,'maximise_opportunities':True}


class MoreApplicationsTests(unittest.TestCase):
    def test_bad_tavily_query_does_not_abort_other_queries(self):
        class Provider:
            backend='tavily'
            last_stats={}
            def __init__(self,*a):self.calls=0
            def search(self,*a):
                self.calls+=1
                if self.calls==2:raise SearchQualityError('Response rejected',6)
                return []
        with patch('uaejobs.webdiscovery.SearchProvider',Provider):
            result=run_web({'providers':[{'backend':'tavily'}],'max_queries_per_provider':4},P,object(),[],lambda r:None,lambda j:None)
        self.assertEqual(len(result['queries']),4)
        self.assertEqual(result['queries'][2]['status'],'success')
        self.assertEqual(result['queries'][1]['status'],'invalid-results')
        self.assertEqual(result['providers'][0]['status'],'partial')

    def test_expansive_plan_frontloads_different_roles(self):
        text=' '.join(x['query'] for x in query_plan(P)[:16])
        for title in ('data analyst','software engineer','automation engineer'):
            self.assertIn(title,text)
        self.assertIn('Abu Dhabi',text)

    def test_adjacent_role_requires_opt_in(self):
        j=job(title='Data Engineer',description='SQL Python ETL')
        self.assertIsNone(rank(j,{**P,'maximise_opportunities':False},PROFILE))
        self.assertIsNotNone(rank(j,P,PROFILE))

    def test_salary_exception_uses_lower_bound_above_30k(self):
        for pay in ('AED 31,000 per month','AED 420,000 per year','AED 35,000-45,000 per month'):
            self.assertEqual(allowed_base(job(location='Abu Dhabi, UAE',description='Python. Salary '+pay),P),'allowed',pay)
        for pay in ('Competitive','AED 30,000 per month','AED 25,000-45,000 per month','USD 50,000 per month','AED 350,000 per year','Up to AED 40,000 per month','Estimated salary AED 40,000 per month'):
            self.assertEqual(allowed_base(job(location='Abu Dhabi, UAE',description='Python. '+pay),P),'excluded',pay)

    def test_foreign_location_cannot_use_abu_dhabi_salary_exception(self):
        j=job(location='London',description='Salary AED 40,000 per month')
        self.assertEqual(allowed_base(j,P),'excluded')

    def test_third_party_pay_cannot_qualify(self):
        j=job(location='Abu Dhabi',description='Salary AED 40,000 per month',employer_owned=False)
        self.assertEqual(allowed_base(j,P),'excluded')
        j.employer_owned=True;j.salary['kind']='Total compensation'
        self.assertEqual(allowed_base(j,P),'excluded')
        j.salary['kind']='Base pay';j.description='Up to AED 40,000 per month'
        self.assertEqual(allowed_base(j,P),'excluded')

    def test_ad_pages_may_be_read_to_check_pay(self):
        self.assertFalse(skip_indexed_area('abu_dhabi',P))
        self.assertTrue(skip_indexed_area('abu_dhabi',{**P,'ad_salary_exception':False}))

    def test_individual_links_only(self):
        self.assertTrue(specific_vacancy('https://jobs.lever.co/example/123456','AI Engineer'))
        self.assertTrue(specific_vacancy('https://company.example/careers/ai-engineer','AI Engineer'))
        self.assertFalse(specific_vacancy('https://apply.workable.com/example/','AI Engineer'))
        self.assertFalse(specific_vacancy('https://board.example/jobs/dubai','AI Engineer Jobs in Dubai'))

    def test_potential_links_deduplicate_and_never_invent_pay(self):
        lead={'title':'AI Engineer Dubai','url':'https://company.example/jobs/123','snippet':'Salary AED 40,000','reason':'TLS certificate error'}
        rows=potential_links({'leads':[lead,lead]},P,PROFILE,[])
        self.assertEqual(len(rows),1)
        self.assertNotIn('salary',rows[0])
        self.assertNotIn('score',rows[0])
        self.assertIn('not verified',rows[0]['review_status'])

    def test_ad_indexed_salary_never_qualifies(self):
        lead={'title':'AI Engineer Abu Dhabi','url':'https://company.example/jobs/123','snippet':'Salary AED 40,000 per month'}
        self.assertEqual(potential_links({'leads':[lead]},P,PROFILE,[]),[])
        lead.update(title='AI Engineer Dubai',vacancy_location='Abu Dhabi')
        self.assertEqual(potential_links({'leads':[lead]},P,PROFILE,[]),[])

    def test_potential_links_respect_required_filters(self):
        lead={'title':'AI Engineer Dubai','url':'https://company.example/jobs/123'}
        self.assertEqual(potential_links({'leads':[lead]},{**P,'salary_required':True},PROFILE,[]),[])

    def test_overview_follows_links_without_inventing_vacancy(self):
        url='https://company.example/careers'
        client=FakeClient({url:'<html><a href="/jobs/123">AI Engineer Dubai</a><a href="/contact">Contact</a></html>'})
        j,lead=Resolver(client,None).resolve({'url':url,'title':'Careers'})
        self.assertIsNone(j)
        self.assertEqual(len(lead['child_leads']),1)
        self.assertEqual(lead['child_leads'][0]['url'],'https://company.example/jobs/123')

    def test_expanded_children_persist_for_read_more_when_batch_full(self):
        url='https://company.example/careers'
        client=FakeClient({url:'<html><a href="/jobs/123">AI Engineer Dubai</a></html>'})
        report={'leads':[{'url':url,'title':'Careers','attempted':False}],'company_vacancies':0,'pages_attempted':0}
        read_leads(report,P,client,[],lambda r:None,lambda j:None,limit=1,provider=None)
        self.assertEqual(report['links_found'],2)
        self.assertEqual(report['pending_count'],1)
        self.assertEqual(report['company_vacancies'],0)
