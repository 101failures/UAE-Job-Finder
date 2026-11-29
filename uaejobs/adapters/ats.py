"""Public employer ATS GET endpoints. No API keys or application submissions."""
from urllib.parse import quote, urlencode
from ..models import Job,stable_id
from ..parse import enrich,explicit_date,extract_salary,UAE_RE,text
from ..net import SourceError


def base(s,jid,title,url,**kwargs):
    return Job(id=stable_id(s['id']+':'+str(jid)),source=s['name'],source_id=str(jid),title=title,employer=s['employer'],url=url,careers_url=s.get('careers_url',''),**kwargs)

def greenhouse(s,d,checked,cached):
    j=base(s,d['id'],d['title'],d['absolute_url'],description=d.get('content',''),location=d.get('location',{}).get('name',''),updated=d.get('updated_at',''),last_checked=checked,cache='cached' if cached else 'fresh')
    j.apply_url=d['absolute_url'];j.requisition=str(d.get('internal_job_id') or '')
    # Greenhouse updated_at is NOT publication time.
    j.published=explicit_date(d.get('first_published'))
    if j.published:j.published_note='First published timestamp supplied by employer feed.'
    for m in d.get('metadata',[]) or []:
        if 'employment' in str(m.get('name','')).lower():j.employment=employment(str(m.get('value','')))
        if 'work' in str(m.get('name','')).lower():j.arrangement=arrangement(str(m.get('value','')))
    if j.arrangement=='unknown':j.arrangement=arrangement(j.location+' '+j.title)
    return enrich(j)

def arrangement(s):
    s=s.lower()
    if 'hybrid' in s:return 'hybrid'
    if 'remote' in s:return 'remote'
    if 'on-site' in s or 'onsite' in s or 'on site' in s:return 'on-site'
    return 'unknown'

def employment(s):
    s=s.lower().replace('_','-').replace('fulltime','full-time').replace('parttime','part-time')
    for token,val in [('intern','internship'),('full-time','full-time'),('full time','full-time'),('part-time','part-time'),('part time','part-time'),('contract','contract'),('temporary','temporary'),('graduate','graduate')]:
        if token in s:return val
    return 'unknown'

def lever(s,d,checked,cached):
    cats=d.get('categories',{});locations=cats.get('allLocations') or [cats.get('location','')]
    if isinstance(locations,str):locations=[locations]
    desc=d.get('descriptionPlain') or d.get('description','')
    for entry in d.get('lists',[]):desc+='\n'+entry.get('text','')+'\n'+text(entry.get('content',''))
    desc+='\n'+(d.get('additionalPlain') or text(d.get('additional','')))
    j=base(s,d['id'],d['text'],d['hostedUrl'],description=desc,location=' / '.join(locations),apply_url=d.get('applyUrl',''),arrangement=arrangement(d.get('workplaceType','')),employment=employment(cats.get('commitment','')),last_checked=checked,cache='cached' if cached else 'fresh')
    # createdAt is record creation, which need not equal original publication.
    if d.get('createdAt'):j.updated=explicit_date(d['createdAt']);j.published_note='Published date not found; ATS creation timestamp is not treated as publication.'
    sr=d.get('salaryRange') or {}
    if sr:j.salary=extract_salary('',{'currency':sr.get('currency',''),'value':{'minValue':sr.get('min'),'maxValue':sr.get('max'),'unitText':sr.get('interval','')}})
    if j.salary:j.salary['kind']='Unspecified'
    return enrich(j)

def smart(s,d,checked,cached):
    loc=d.get('location',{});country=loc.get('country','');city=loc.get('city','')
    desc='\n'.join(v.get('text','') for v in d.get('jobAd',{}).get('sections',{}).values() if isinstance(v,dict))
    url=d.get('postingUrl') or 'https://jobs.smartrecruiters.com/'+quote(s['board'])+'/'+str(d['id'])
    j=base(s,d['id'],d.get('name','Untitled'),url,description=desc,location=', '.join(x for x in [city,loc.get('region',''),country] if x),country=country,apply_url=d.get('applyUrl',''),arrangement='remote' if loc.get('remote') is True else arrangement(city),employment=employment(d.get('typeOfEmployment',{}).get('label','')),last_checked=checked,cache='cached' if cached else 'fresh')
    j.requisition=d.get('refNumber','')
    # releasedDate can be a re-release; preserve separately, not as first publication.
    j.updated=d.get('releasedDate','');j.published_note='Published date not found; release/repost time stored separately.'
    return enrich(j)

def discover(s,client):
    kind=s['kind'];board=quote(s['board'],safe='');notes=[];jobs=[]
    if kind=='greenhouse':
        data,checked,cached=client.json(f'https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true')
        if not isinstance(data,dict) or not isinstance(data.get('jobs'),list):raise SourceError('Unexpected Greenhouse board schema')
        for d in data['jobs']:jobs.append(greenhouse(s,d,checked,cached))
        notes.append(f"Read {len(jobs)} public employer postings; no publication date inferred from updated_at.")
    elif kind=='lever':
        for offset in range(0,1000,100):
            try:data,checked,cached=client.json(f'https://api.lever.co/v0/postings/{board}?mode=json&limit=100&skip={offset}')
            except SourceError as e:
                if not jobs:raise
                notes.append('Partial discovery: later page failed: '+str(e));break
            if not isinstance(data,list):raise SourceError('Unexpected Lever board schema')
            jobs.extend(lever(s,d,checked,cached) for d in data)
            if len(data)<100:break
        else:notes.append('Coverage capped at first 1,000 postings; board may contain more.')
        notes.append(f'Read {len(jobs)} public postings, including explicit multi-location geography.')
    elif kind=='smartrecruiters':
        for offset in range(0,300,100):
            try:data,checked,cached=client.json(f'https://api.smartrecruiters.com/v1/companies/{board}/postings?'+urlencode({'country':'ae','limit':100,'offset':offset,'destination':'PUBLIC'}))
            except SourceError as e:
                if not jobs:raise
                notes.append('Partial discovery: later page failed: '+str(e));break
            if not isinstance(data.get('content'),list):raise SourceError('Unexpected SmartRecruiters schema')
            jobs.extend(smart(s,d,checked,cached) for d in data['content'])
            if offset+len(data['content'])>=data.get('totalFound',0):break
        else:notes.append('UAE discovery capped at first 300 postings.')
        notes.append(f'Read {len(jobs)} public postings using country=ae; detail requests are bounded separately.')
    else:raise SourceError('Unsupported adapter kind: '+kind)
    return jobs,notes

def hydrate(s,j,client):
    if s['kind']!='smartrecruiters':return j
    data,checked,cached=client.json(f"https://api.smartrecruiters.com/v1/companies/{quote(s['board'],safe='')}/postings/{quote(j.source_id,safe='')}")
    return smart(s,data,checked,cached)
