import json
import threading
import copy
import time
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from .models import now
from .net import Client,SourceError
from .adapters import discover
from .adapters.ats import hydrate
from .verification import presence,verify
from .parse import eligibility,UAE_RE,enrich
from .ranking import relevance,rank,results,families,profile_search_terms
from .defaults import PROFILE,PREFERENCES

class Engine:
    def __init__(self,store,config):
        self.store=store;self.config=Path(config);self.lock=threading.RLock();self.running=False
        self.ids=set(store.setting('last_ids',[]));self.sources=store.setting('last_sources',[]);self.started='';self.completed='';self.web_report=store.setting('last_web_report',{})
        if self.web_report and self.web_report.get('validation_version',0)<3:
            self.web_report={}
            for source in self.sources:
                if source.get('id')=='web-discovery':source.update(status='needs-search',detail='Previous web responses were not checked for query validity. Run a new search to revalidate; old indexed leads have been removed.')
        if self.web_report.get('leads'):
            from .webdiscovery import inferred_attempted
            from .locations import hit_signal,skip_indexed_area
            preferences={**PREFERENCES,**store.setting('preferences',{})}
            for lead in self.web_report['leads']:
                lead['attempted']=inferred_attempted(lead);lead.setdefault('geography_hint',hit_signal(lead))
                lead['hidden_area']=skip_indexed_area(lead['geography_hint'],preferences)
            self.web_report['pending_count']=sum(not l['attempted'] and not l['hidden_area'] for l in self.web_report['leads'])
            self.web_report['outside_area_links']=sum(l['hidden_area'] for l in self.web_report['leads'])
    def source_config(self):
        sources=json.loads(self.config.read_text(encoding='utf-8'))
        if not isinstance(sources,list) or len(sources)>20:raise ValueError('sources.json must contain at most 20 sources')
        return sources
    def web_config(self):
        path=self.config.with_name('search_providers.json')
        default=json.loads(path.read_text()) if path.exists() else {'enabled':False,'providers':[]}
        conf=self.store.setting('search_config',default)
        if default.get('version',0)>=4 and conf.get('version',0)<4:
            for key in ('max_queries_per_provider','max_links','max_pages'):conf[key]=max(int(conf.get(key,0)),int(default[key]))
            conf['version']=4
        if not any(x.get('backend')=='tavily' for x in conf.get('providers',[])):
            conf['providers'].insert(0,{'backend':'tavily','label':'Tavily basic search · free account key required','enabled':False})
        return conf
    def start(self,p):
        with self.lock:
            if self.running:raise ValueError('A search is already running')
            if p.get('profile_mode') and not profile_search_terms(self.store.setting('profile',PROFILE)):
                raise ValueError('Add skills or interests in Edit my profile before using profile matching.')
            if not p.get('profile_mode') and not p.get('query','').strip():
                raise ValueError('Enter a job title or skill, or add a profile and enable profile matching.')
            configs=[s for s in self.source_config() if s.get('enabled',True)]
            webconfig=self.web_config()
            if webconfig.get('enabled',False):configs.insert(0,{'id':'web-discovery','name':'Open-web discovery · all employers','kind':'web','config':webconfig})
            self.web_report={}
            self.running=True;self.ids=set();self.started=now();self.completed=''
            self.sources=[{'id':s['id'],'name':s['name'],'status':'queued','detail':'Waiting','count':0} for s in configs]
            self.store.set_setting('preferences',p)
        threading.Thread(target=self.run,args=(configs,p),daemon=True).start()
    def update_source(self,id,**fields):
        with self.lock:
            for s in self.sources:
                if s['id']==id:s.update(fields)
    def one_source(self,s,p,client,profile):
        if s.get('kind')=='web':return self.web_source(s,p,client)
        self.update_source(s['id'],status='searching',detail='Reading supplemental public employer feed')
        jobs,notes=discover(s,client)
        candidates=[j for j in jobs if (UAE_RE.search(j.location) or not j.country and j.arrangement=='remote') and (families(j.title) or relevance(j,p,profile))]
        # Rank candidates before the bounded, slower detail and verification requests.
        candidates.sort(key=lambda j:(rank(j,p,profile) or {}).get('score',0),reverse=True)
        candidates=candidates[:60]
        self.update_source(s['id'],status='verifying',detail=f'{len(candidates)} potential matches; checking presence and selected adverts',discovered=len(jobs))
        pe=presence(s,client);verified=0;detail_errors=0
        for i,j in enumerate(candidates):
            if s['kind']=='smartrecruiters' and i<30:
                try:j=hydrate(s,j,client)
                except SourceError as e:j.verification_evidence=['Details unavailable: '+str(e)];detail_errors+=1
            eligibility(j,pe)
            if i<12:
                verify(j,client);verified+=1
            else:j.verification_evidence.append('Not individually checked: verification budget is 12 adverts per source per search. Feed checked at '+j.last_checked)
            self.store.save_job(j)
            with self.lock:self.ids.add(j.id)
            self.update_source(s['id'],count=i+1)
        if not pe.get('verified'):notes.append('UAE presence evidence could not be verified; affected jobs remain in the unverified section.')
        if detail_errors:notes.append(f'{detail_errors} individual detail requests failed; those postings have limited information.')
        self.update_source(s['id'],status='partial' if detail_errors or any('Partial discovery' in n for n in notes) else 'success',detail=' '.join(notes)+f' Kept {len(candidates)} candidates (cap 60); checked up to {verified} specific adverts. SmartRecruiters detail cap: 30.',count=len(candidates),freshness=', '.join(sorted({j.cache for j in candidates})) or 'Feed fetched; no candidates')
    def web_source(self,s,p,client):
        from .webdiscovery import run_web
        self.update_source(s['id'],status='searching',detail='Searching public web indexes across employers, ATS sites and job boards')
        def report_update(report):
            with self.lock:self.web_report=copy.deepcopy(report)
            self.update_source(s['id'],status='searching' if report['phase'].startswith('Searching') else 'verifying',detail=f"{report['phase']}: {len(report['queries'])} query attempts; {report['links_found']} unique indexed links; {report['pages_attempted']} pages read; {report['company_vacancies']} employer vacancies resolved.",count=report['company_vacancies'])
        def save(job):
            self.store.save_job(job)
            with self.lock:self.ids.add(job.id)
        profile=self.store.setting('profile',PROFILE)
        search_preferences={**p,'profile_terms':profile_search_terms(profile),'career_stage':profile.get('career_stage','any'),'uae_national':profile.get('uae_national')}
        report=run_web(s['config'],search_preferences,client,self.source_config(),report_update,save)
        successes=any(x['status'] in ('success','partial') for x in report['providers'])
        errors=any(x['status']!='success' for x in report['providers'])
        self.update_source(s['id'],status='partial' if successes and errors else 'success' if successes else 'unavailable',detail=f"{report['links_found']} unique indexed links, {report['pages_attempted']} pages attempted, {report['company_vacancies']} employer vacancies resolved. Search index hits and unresolved links are listed separately. "+('No search backend completed a query. Check provider errors; this is not zero jobs.' if not successes else 'Coverage is limited by enabled indexes and the visible request budget.'),count=report['company_vacancies'])

    def resume(self,p,retry_failed=False):
        with self.lock:
            if self.running:raise ValueError('A search is already running')
            if not self.web_report.get('leads'):raise ValueError('Run a search first to collect links')
            if p.get('maximise_opportunities'):
                for lead in self.web_report['leads']:
                    if not lead.get('expansion_checked') and any(t in lead.get('reason','') for t in ('general careers page','multi-vacancy overview')):
                        lead.update(attempted=False,expansion_checked=True)
            if retry_failed:
                for lead in self.web_report['leads']:
                    reason=lead.get('reason','').lower()
                    if not lead.get('resolved') and any(t in reason for t in ('certificate','dns','network','403','429','robots')):lead['attempted']=False
            self.running=True;self.store.set_setting('preferences',p)
        threading.Thread(target=self.resume_run,args=(p,),daemon=True).start()
    def resume_run(self,p):
        from .webdiscovery import read_leads
        report=copy.deepcopy(self.web_report)
        def update(r):
            with self.lock:self.web_report=copy.deepcopy(r)
            self.update_source('web-discovery',status='verifying',detail=f"Reading collected links without new search requests. {r.get('pages_attempted',0)} total pages attempted; {r.get('pending_count',0)} pending.")
        def save(job):
            self.store.save_job(job)
            with self.lock:self.ids.add(job.id)
        try:
            client=Client(self.store);client.limit=650;client.deadline=time.monotonic()+420
            read_leads(report,p,client,self.source_config(),update,save,limit=100,provider=None)
            self.update_source('web-discovery',status='success',detail=f"Read collected links with no new search API requests. {report.get('pages_attempted',0)} total pages attempted; {report.get('company_vacancies',0)} company vacancies identified; {report.get('pending_count',0)} links pending.")
        except Exception as e:self.update_source('web-discovery',status='partial',detail='Further reading failed: '+str(e)[:250])
        finally:
            with self.lock:
                self.running=False;self.completed=now();self.web_report['running']=False
                self.store.set_setting('last_ids',sorted(self.ids));self.store.set_setting('last_sources',self.sources);self.store.set_setting('last_web_report',self.web_report)

    def run(self,configs,p):
        try:
            profile=self.store.setting('profile',PROFILE);client=Client(self.store);client.limit=350 if p.get('search_depth')=='quick' else 1200 if p.get('search_depth')=='deep' else 650;client.deadline=time.monotonic()+({'quick':180,'deep':900}.get(p.get('search_depth'),420))
            with ThreadPoolExecutor(max_workers=3) as pool:
                futures={pool.submit(self.one_source,s,p,client,profile):s for s in configs}
                for f in as_completed(futures):
                    try:f.result()
                    except Exception as e:
                        s=futures[f];self.update_source(s['id'],status='unavailable',detail=str(e)[:500]+' — this is a source failure, not evidence of zero vacancies.')
        finally:
            with self.lock:
                self.running=False;self.completed=now()
                self.store.set_setting('last_ids',sorted(self.ids));self.store.set_setting('last_sources',self.sources);self.store.set_setting('last_web_report',self.web_report)
    def snapshot(self,p=None,all_jobs=False):
        with self.lock:ids=self.ids.copy();sources=[dict(s) for s in self.sources];running=self.running
        prefs={**PREFERENCES,**(p or self.store.setting('preferences',{}))}
        jobs=self.store.jobs(None if all_jobs or prefs.get('state') else ids)
        from .opportunities import potential_links
        profile=self.store.setting('profile',PROFILE)
        web=copy.deepcopy(self.web_report)
        web['expandable_count']=sum(not lead.get('expansion_checked') and any(t in lead.get('reason','') for t in ('general careers page','multi-vacancy overview')) for lead in web.get('leads',[])) if prefs.get('maximise_opportunities') else 0
        return {**results(jobs,prefs,profile),'potential_links':potential_links(self.web_report,prefs,profile,jobs),'running':running,'sources':sources,'unsupported':[], 'web':web,'started':self.started,'completed':self.completed,'total_candidates':len(jobs)}
