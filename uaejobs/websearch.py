"""Public web-index discovery, separate from employer/eligibility verification.
Search snippets are leads, never authoritative vacancy facts or evidence of being open.
"""
import re
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urlencode,urlsplit,urljoin,parse_qs,unquote
from .net import SourceError
from .parse import text,UAE_RE
from .ranking import suggestions,canonical

TARGETS=[
 ('Open web',None),
 ('Employer ATS: Workday','myworkdayjobs.com'),
 ('Employer ATS: Oracle','oraclecloud.com'),
 ('Employer ATS: Greenhouse','greenhouse.io'),
 ('Employer ATS: Lever','jobs.lever.co'),
 ('Employer ATS: Ashby','jobs.ashbyhq.com'),
 ('Employer ATS: SmartRecruiters','jobs.smartrecruiters.com'),
 ('Employer ATS: Workable','apply.workable.com'),
 ('Employer ATS: SAP / Taleo','successfactors.com OR site:taleo.net'),
 ('LinkedIn via web index','linkedin.com/jobs/view'),
 ('Indeed via web index','indeed.com/viewjob'),
 ('Bayt via web index','bayt.com'),
 ('GulfTalent via web index','gulftalent.com'),
 ('Naukrigulf via web index','naukrigulf.com'),
 ('UAE careers / graduate programmes',None),
]
AGGREGATORS=('linkedin.com','indeed.com','bayt.com','gulftalent.com','naukrigulf.com','founditgulf.com','glassdoor.com','jooble.org','talent.com','learn4good.com','grabjobs.co','bebee.com','whatjobs.com','dubizzle.com','lensa.com','ziprecruiter.com')
ATS=('greenhouse.io','lever.co','ashbyhq.com','smartrecruiters.com','myworkdayjobs.com','oraclecloud.com','successfactors.com','taleo.net','workable.com','pinpointhq.com','teamtailor.com','recruitee.com','bamboohr.com','icims.com','avature.net','eightfold.ai','phenompeople.com')

def domain(url):return (urlsplit(url).hostname or '').lower().removeprefix('www.')
def within(host,base):return host==base or host.endswith('.'+base)
def aggregator(url):return any(within(domain(url),d) for d in AGGREGATORS)
def ats(url):return any(within(domain(url),d) for d in ATS)
def same_site(a,b):
    # Compare exact or parent/subdomain hosts, not lookalike suffixes.
    x=domain(a);y=domain(b)
    return bool(x and y and (within(x,y) or within(y,x)))

def query_plan(p):
    query=re.sub(r'[\r\n\x00-\x1f]',' ',p.get('query','')).strip()[:160]
    profile=p.get('profile_mode') or not query
    if profile:
        terms=p.get('profile_terms') or ['AI engineer','data analyst','software engineer','technology consultant','security analyst','IT support engineer']
    else:
        terms=[query]
        related=p.get('related_titles')
        if isinstance(related,str):related=[x.strip() for x in related.split(',') if x.strip()]
        if related is None:related=suggestions(query,p.get('mode','related'))
        if p.get('mode','related')!='exact':terms+=[t for t in (related or []) if len(t.strip())>2][:8]
    seen=set();terms=[t for t in terms if t and (t.casefold() not in seen and not seen.add(t.casefold())) and (len(t.strip())>2 or t==query)]
    plan=[]
    area='Dubai UAE' if p.get('exclude_abu_dhabi',False) else 'UAE'
    for t in terms[:6]:plan.append({'group':'Open web · related titles','query':f'{t} {area} jobs careers apply'})
    seed=terms[0]
    # No domain allowlist for open-web queries. Targeted queries supplement them.
    for name,site in TARGETS[1:]:
        if site:query=f'{seed} {area} jobs site:{site}'
        else:query=f'{seed} {area} '+('graduate programmes careers' if p.get('career_stage')=='early' else 'company vacancies careers')
        plan.append({'group':name,'query':query})
    # Respect selected cities and career stage; UAE-wide is the public default.
    cities=p.get('cities') or ([] if not p.get('exclude_abu_dhabi') else ['Dubai','Sharjah'])
    early=p.get('career_stage')=='early'
    suffix='junior graduate entry level careers' if early else 'jobs careers apply'
    for city in cities[:7]:
        for t in terms[:3]:
            plan.append({'group':'Selected city','query':f'{t} {city} UAE {suffix}'})
    if early:
        for t in terms[:4]:plan.append({'group':'Early career','query':f'{t} {area} {suffix}'})
    if p.get('mode')=='broad' or profile:
        for t in list(dict.fromkeys(t for term in terms[:3] for t in suggestions(term,'related')))[:8]:
            plan.append({'group':'Adjacent technical roles','query':f'{t} {area} careers'})
    if p.get('search_depth')=='deep':
        for t in terms[:6]:
            plan.append({'group':'Employer originals','query':f'{t} {area} company careers vacancy'})
            if p.get('uae_national') is True:plan.append({'group':'UAE nationals','query':f'{t} Emirati {area} careers apply'})
    if p.get('maximise_opportunities'):
        expanded=suggestions(query,'broad') if query else [x for term in terms for x in suggestions(term,'related')]
        adjacent=['data analyst','data engineer','software engineer','Python developer','technology analyst','business analyst','AI solutions engineer','automation engineer','graduate AI engineer','machine learning engineer','IT support engineer']
        diverse=[]
        for t in list(dict.fromkeys(terms[:1]+adjacent+terms[1:]+expanded))[:28]:
            diverse.append({'group':'More application options','query':f'{t} {area} vacancy apply'})
        # Spend the first requests on different role titles, before repeated ATS restrictions.
        plan=diverse[:16]+plan+diverse[16:]
        if p.get('exclude_abu_dhabi') and p.get('ad_salary_exception'):
            plan=plan[:8]+[{'group':'Abu Dhabi · published high pay','query':f'{t} Abu Dhabi salary AED 35000 40000 careers'} for t in terms[:3]]+plan[8:]
    seen_queries=set()
    return [x for x in plan if not (x['query'].casefold() in seen_queries or seen_queries.add(x['query'].casefold()))][:50]


def parse_rss(body):
    try:root=ET.fromstring(body)
    except ET.ParseError as e:raise SourceError('Search endpoint returned non-RSS content (possibly access restriction)') from e
    if root.tag not in ('rss','feed','{http://www.w3.org/2005/Atom}feed'):raise SourceError('Unexpected search feed schema')
    result=[]
    for item in root.findall('.//item'):
        url=(item.findtext('link') or '').strip()
        if urlsplit(url).scheme!='https':continue
        result.append({'url':url,'title':text(item.findtext('title') or ''),'snippet':text(item.findtext('description') or '')})
    return result

class SearchHTML(HTMLParser):
    """DuckDuckGo's public HTML results; no challenge-solving or authenticated access."""
    def __init__(self):super().__init__();self.items=[];self.active=None;self.anchor_depth=0;self.snippet=False
    def handle_starttag(self,tag,attrs):
        a=dict(attrs);cls=a.get('class','')
        if tag=='a' and 'result__a' in cls:
            u=a.get('href','');u='https:'+u if u.startswith('//') else u
            if 'uddg=' in u:u=parse_qs(urlsplit(u).query).get('uddg',[u])[0]
            self.active={'url':u,'title':'','snippet':''};self.items.append(self.active);self.anchor_depth=1
        elif self.anchor_depth:self.anchor_depth+=1
        if 'result__snippet' in cls:self.snippet=True
    def handle_endtag(self,tag):
        if tag=='a':self.anchor_depth=0
        if tag in ('a','div'):self.snippet=False
    def handle_data(self,data):
        if self.active and self.anchor_depth:self.active['title']+=data
        elif self.active and self.snippet:self.active['snippet']+=data


class SearchQualityError(SourceError):
    def __init__(self,message,raw_count):super().__init__(message);self.raw_count=raw_count

def valid_search_hits(items,query):
    restrictions=re.findall(r'\bsite:([a-zA-Z0-9.-]+)(/[^\s()]+)?',query)
    matches=[]
    for r in items:
        if urlsplit(r.get('url','')).scheme!='https':continue
        if restrictions and not any(within(domain(r['url']),host.lower()) and (not path or urlsplit(r['url']).path.startswith(path)) for host,path in restrictions):continue
        data=r.get('title','')+' '+r.get('snippet','')+' '+urlsplit(r['url']).path
        vacancy=bool(re.search(r'\bjobs?\b|careers?|vacanc(?:y|ies)|\bhiring\b|recruit(?:ing|ment)|\bapply (?:now|for (?:this|the) (?:role|position))\b|requisition|graduate (?:program|programme)',data,re.I))
        if ats(r['url']) and len(urlsplit(r['url']).path.strip('/').split('/'))>=2:vacancy=True
        if not vacancy:continue
        matches.append(r)
    if items and not matches:
        why='ignored the requested site restriction or returned no vacancy-related hits' if restrictions else 'returned unrelated pages instead of vacancy-related hits'
        raise SearchQualityError('Search backend '+why+'. Response rejected, not counted as a successful job search.',len(items))
    return matches

class SearchProvider:
    def __init__(self,client,config):self.client=client;self.config=config;self.backend=config.get('backend','bing_rss')
    def search(self,query,limit=10):
        q=query[:500]
        if self.backend=='tavily':
            specs=re.findall(r'\bsite:([a-zA-Z0-9.-]+)(?:/[^\s()]+)?',q)
            payload={'query':q,'search_depth':'basic','topic':'general','country':'united arab emirates','max_results':min(limit,20),'include_answer':False,'include_raw_content':False,'auto_parameters':False}
            if specs:payload['include_domains']=list(dict.fromkeys(specs))
            data,checked,cached=self.client.tavily(payload)
            if not isinstance(data.get('results'),list):raise SourceError('Invalid search API response')
            items=[{'url':r.get('url',''),'title':r.get('title',''),'snippet':r.get('content','')} for r in data['results']]
        elif self.backend=='bing_rss':
            endpoint='https://www.bing.com/search?'+urlencode({'q':q,'format':'rss','count':min(limit,20),'setlang':'en'})
            body,checked,cached=self.client.get(endpoint,accept='application/rss+xml, application/xml, text/xml')
            items=parse_rss(body)
        elif self.backend=='duckduckgo_html':
            endpoint='https://html.duckduckgo.com/html/?'+urlencode({'q':q,'kl':'ae-en'})
            body,checked,cached=self.client.page(endpoint)
            if re.search(r'anomaly-modal|challenge-form|verify you are human|captcha',body,re.I):raise SourceError('Search challenge encountered; stopped without bypassing it')
            parser=SearchHTML();parser.feed(body);items=parser.items
            if not items and not re.search(r'no results|no more results',body,re.I):raise SourceError('No recognizable search result markup; backend may have changed')
        elif self.backend=='searxng':
            base=self.config.get('url','').rstrip('/')
            if not base:raise SourceError('No SearXNG endpoint configured')
            data,checked,cached=self.client.json(base+'/search?'+urlencode({'q':q,'format':'json','language':'en','safesearch':1}))
            if not isinstance(data.get('results'),list):raise SourceError('Invalid SearXNG response')
            if data.get('unresponsive_engines') and not data['results']:raise SourceError('SearXNG upstream engines unavailable: '+str(data['unresponsive_engines'])[:300])
            items=[{'url':r.get('url',''),'title':r.get('title',''),'snippet':r.get('content','')} for r in data['results']]
        else:raise SourceError('Unsupported web search backend')
        raw=len(items);items=valid_search_hits(items,q);self.last_stats={'raw_links':raw,'rejected_links':raw-len(items)}
        return [{**r,'checked':checked,'cache':'cached' if cached else 'fresh','query':q,'provider':self.backend} for r in items[:limit] if urlsplit(r['url']).scheme=='https']


def unique_hits(items):
    found={}
    for h in items:
        key=canonical(h['url'])
        if key not in found:found[key]={**h,'queries':[h.get('query','')]}
        elif h.get('query') not in found[key]['queries']:found[key]['queries'].append(h.get('query',''))
    return list(found.values())
