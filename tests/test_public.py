"""Public-edition regressions; all people and vacancies here are synthetic."""
import copy
import json
from pathlib import Path
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest.mock import patch

from uaejobs.defaults import PROFILE, PREFERENCES
from uaejobs.engine import Engine
from uaejobs.ranking import rank, profile_search_terms
from uaejobs.server import make_handler
from uaejobs.store import Store
from uaejobs.websearch import query_plan
from uaejobs.webdiscovery import priority
from test_core import job


class PublicDefaultsTests(unittest.TestCase):
    def test_fresh_profile_has_no_personal_details(self):
        self.assertEqual(PROFILE['name'], '')
        self.assertEqual(PROFILE['skills'], [])
        self.assertIsNone(PROFILE['uae_national'])
        self.assertIsNone(PROFILE['professional_years'])

    def test_no_city_salary_or_emirate_assumptions(self):
        self.assertEqual(PREFERENCES['cities'], [])
        self.assertIsNone(PREFERENCES['salary_min'])
        self.assertFalse(PREFERENCES['exclude_abu_dhabi'])

    def test_unknown_experience_is_neutral_for_senior_vacancy(self):
        r=rank(job(title='Senior AI Engineer',description='Python. 5 years of experience.'), {'query':'AI engineer'}, PROFILE)
        self.assertEqual(r['components']['experience']['value'], .5)
        self.assertFalse(r['stretch'])

    def test_known_experience_matches_senior_vacancy(self):
        r=rank(job(description='Python. 5 years of experience.'), {'query':'AI engineer'}, {**PROFILE,'professional_years':8,'career_stage':'experienced'})
        self.assertEqual(r['components']['experience']['value'], 1)
        self.assertFalse(r['stretch'])

    def test_unknown_nationality_is_not_assumed_eligible_or_ineligible(self):
        j=job(description='Python. UAE nationals only.')
        r=rank(j,{'query':'AI engineer'},PROFILE)
        self.assertFalse(r['excluded_by'])
        self.assertTrue(any('not specified' in gap for gap in r['gaps']))
        self.assertTrue(rank(j,{'query':'AI engineer'},{**PROFILE,'uae_national':False})['excluded_by'])

    def test_profile_matching_uses_own_interests(self):
        p={**PROFILE,'interests':['data analytics'],'skills':['SQL']}
        self.assertIsNotNone(rank(job(title='Data Analyst'),{'profile_mode':True},p))
        self.assertIsNone(rank(job(title='Security Analyst',description='Kubernetes security'),{'profile_mode':True},p))

    def test_empty_profile_does_not_invent_matches(self):
        self.assertIsNone(rank(job(),{'profile_mode':True},PROFILE))

    def test_query_terms_exclude_cv_prose(self):
        p={**PROFILE,'name':'PRIVATE NAME','education':'PRIVATE DEGREE','experience':['PRIVATE EMPLOYER'],'interests':['software engineer']}
        terms=profile_search_terms(p)
        queries=query_plan({'profile_mode':True,'profile_terms':terms,'career_stage':'experienced'})
        text=json.dumps(queries)
        self.assertIn('software engineer',text)
        self.assertNotIn('PRIVATE',text)
        self.assertNotIn('junior',text)
        self.assertNotIn('Emirati',text)

    def test_abu_dhabi_has_equal_priority_by_default(self):
        def hit(city):return {'title':'AI Engineer '+city,'snippet':'Apply','url':'https://company.example/job/1'}
        self.assertEqual(priority(hit('Dubai'),{}),priority(hit('Abu Dhabi'),{}))
        self.assertGreater(priority(hit('Abu Dhabi'),{'cities':['Abu Dhabi']}),priority(hit('Dubai'),{'cities':['Abu Dhabi']}))


class PublicHttpTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.store=Store(Path(self.temp.name)/'db.sqlite3')
        self.engine=Engine(self.store,Path(__file__).resolve().parents[1]/'sources.json')
        self.server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(self.engine))
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.temp.cleanup()

    def request(self,path,data=None):
        req=urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}'+path,data=None if data is None else json.dumps(data).encode(),headers={'Content-Type':'application/json'})
        with urllib.request.urlopen(req) as r:return json.load(r)

    def test_fresh_install_returns_neutral_defaults_without_network(self):
        with patch('uaejobs.engine.Client') as client:
            b=self.request('/api/bootstrap')
            self.assertEqual(b['profile'],PROFILE)
            self.assertEqual(b['defaults'],PREFERENCES)
            self.assertFalse(b['tavily_configured'])
            self.assertEqual(self.request('/api/status')['qualifying'],[])
            client.assert_not_called()

    def test_empty_profile_search_fails_before_network(self):
        with patch('uaejobs.engine.Client') as client:
            with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/search',{'profile_mode':True})
            self.assertEqual(e.exception.code,400)
            self.assertFalse(self.engine.running)
            client.assert_not_called()

    def test_profile_can_be_saved_without_name_or_nationality(self):
        self.request('/api/profile',{'skills':['Python'],'interests':['software engineering']})
        profile=self.request('/api/bootstrap')['profile']
        self.assertEqual(profile['name'],'')
        self.assertIsNone(profile['uae_national'])
        self.assertEqual(profile['skills'],['Python'])

    def test_invalid_profile_types_do_not_persist(self):
        for values in ({'skills':['Python'],'interests':'AI'}, {'skills':['Python'],'uae_national':'yes'}, {'skills':['Python'],'career_stage':'boss'}):
            with self.assertRaises(urllib.error.HTTPError) as e:self.request('/api/profile',values)
            self.assertEqual(e.exception.code,400)
        self.assertIsNone(self.store.setting('profile'))

    def test_saved_key_is_not_returned_in_bootstrap(self):
        secret='synthetic-secret-not-a-real-key'
        self.store.set_setting('tavily_api_key',secret)
        response=self.request('/api/bootstrap')
        self.assertTrue(response['tavily_configured'])
        self.assertNotIn(secret,json.dumps(response))
