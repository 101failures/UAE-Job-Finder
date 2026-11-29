"""Optional configured public employer career pages with schema.org JobPosting.
No web crawler: reads only explicit URLs in sources.json; respects robots.txt.
"""
import json
from html.parser import HTMLParser
from urllib.parse import urljoin
from ..models import Job,stable_id
from ..parse import enrich,text,explicit_date,extract_salary
from ..net import SourceError

class Page(HTMLParser):
    def __init__(self):
        super().__init__();self.inside=False;self.buffer='';self.objects=[];self.links=[];self.forms=[];self.inputs=[];self.buttons=[];self.anchor=False;self.meta={}
    def handle_starttag(self,tag,attrs):
        a=dict(attrs)
        if tag=='script' and a.get('type','').lower()=='application/ld+json':self.inside=True;self.buffer=''
        if tag=='a':self.links.append({'href':a.get('href',''),'text':''});self.anchor=True
        if tag=='meta':self.meta[a.get('property') or a.get('name','')]=a.get('content','')
        if tag=='form':self.forms.append(a)
        if tag=='input':self.inputs.append(a)
        if tag=='button':self.buttons.append(a)
    def handle_data(self,data):
        if self.inside:self.buffer+=data
        elif self.anchor and self.links:self.links[-1]['text']+=data[:200]
    def handle_endtag(self,tag):
        if tag=='a':self.anchor=False
        if tag=='script' and self.inside:
            try:self.objects.append(json.loads(self.buffer))
            except json.JSONDecodeError:pass
            self.inside=False

def walk(obj):
    if isinstance(obj,list):
        for v in obj:yield from walk(v)
    elif isinstance(obj,dict):
        typ=obj.get('@type','')
        if typ=='JobPosting' or isinstance(typ,list) and 'JobPosting' in typ:yield obj
        for k in ('@graph','itemListElement','item'):yield from walk(obj.get(k,[]))

def parse_posting(s,d,url,checked,cached):
    locs=d.get('jobLocation',[])
    if isinstance(locs,dict):locs=[locs]
    names=[];countries=[]
    for l in locs:
        a=l.get('address',{})
        if isinstance(a,str):names.append(a);continue
        c=a.get('addressCountry','');c=c.get('name','') if isinstance(c,dict) else c
        names.extend(str(x) for x in [a.get('addressLocality'),a.get('addressRegion'),c] if x);countries.append(c)
    remote=d.get('jobLocationType')=='TELECOMMUTE'
    if remote:
        areas=d.get('applicantLocationRequirements',[])
        if isinstance(areas,dict):areas=[areas]
        names.extend(a.get('name','') for a in areas)
    org=d.get('hiringOrganization',{});identifier=d.get('identifier',{})
    req=str(identifier.get('value','')) if isinstance(identifier,dict) else str(identifier)
    joburl=urljoin(url,d.get('url') or url);jid=req or joburl
    j=Job(id=stable_id(s['id']+':'+jid),source=s['name'],source_id=jid,title=text(d.get('title','Untitled')),employer=s['employer'],url=joburl,apply_url=joburl,careers_url=s.get('careers_url',''),description=text(d.get('description','')),location=' / '.join(names),country=countries[0] if len(set(countries))==1 else '',arrangement='remote' if remote else 'unknown',employment=(' '.join(d.get('employmentType',[])) if isinstance(d.get('employmentType'),list) else str(d.get('employmentType','unknown'))).lower().replace('_','-'),published=explicit_date(d.get('datePosted')),published_note='Employer schema.org datePosted: '+str(d.get('datePosted',''))+' (may be approximate or a repost).' if d.get('datePosted') else 'Published date not found',expires=explicit_date(d.get('validThrough')),last_checked=checked,cache='cached' if cached else 'fresh',requisition=req,employer_owned=s.get('employer_owned',True))
    j.salary=extract_salary(j.description,d.get('baseSalary'));return enrich(j)

def discover(s,client):
    jobs=[];errors=[]
    for url in s.get('urls',[])[:10]:
        try:
            body,checked,cached=client.page(url);p=Page();p.feed(body)
            for d in walk(p.objects):jobs.append(parse_posting(s,d,url,checked,cached))
        except SourceError as e:errors.append(url+': '+str(e))
    if errors and not jobs:raise SourceError('; '.join(errors))
    return jobs,errors+['Reads at most 10 explicitly configured pages; no crawling. JavaScript-only pages may provide no structured data.']
