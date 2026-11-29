"""Turn indexed URLs into employer vacancy records without trusting search snippets."""
import re
from urllib.parse import urlsplit,urljoin,quote
from .models import Job,stable_id,now
from .parse import text,enrich,eligibility,UAE_RE,explicit_date,extract_salary
from .adapters.jsonld import Page,walk,parse_posting
from .adapters.ats import greenhouse,lever,smart,arrangement,employment
from .verification import presence,verify
from .websearch import aggregator,ats,same_site,domain
from .net import SourceError
from .adapters.public_details import workday,oracle,taleo


def title_matches(a,b):
    def words(s):return {x for x in re.findall(r'[a-z0-9]+',s.lower()) if x not in {'the','a','an','at','in','and','of','for','job','jobs'}}
    x,y=words(a),words(b)
    return bool(x and y and len(x&y)/min(len(x),len(y))>=.8)

def employer_matches(a,b):
    def name(s):return re.sub(r'[^a-z0-9]','',s.lower()).removesuffix('limited').removesuffix('llc')
    x,y=name(a),name(b)
    return bool(x and y and (x==y or min(len(x),len(y))>=4 and (x in y or y in x)))

def org_url(org):
    for key in ('sameAs','url'):
        value=org.get(key,'')
        values=value if isinstance(value,list) else [value]
        for u in values:
            if isinstance(u,str) and u.startswith('https://') and not aggregator(u) and not ats(u):return u
    return ''

def extract_org_presence(org,url):
    address=org.get('address',{})
    if not address:return None
    if isinstance(address,str):value=address
    elif isinstance(address,dict):value=', '.join(str(address.get(k,'')) for k in ('streetAddress','addressLocality','addressRegion','addressCountry'))
    else:return None
    if UAE_RE.search(value):return {'verified':True,'text':'Employer organization address in structured data: '+value,'url':url,'checked':now(),'note':'Organization address, distinct from the vacancy jobLocation.'}
    return None

def extract_presence_text(plain):
    flat=re.sub(r'\s+',' ',plain)
    for match in re.finditer(r'our (?:[A-Za-z ]{0,25})?office|offices? (?:in|at)|headquartered|headquarters|registered (?:office|address)|we operate|operates (?:in|across)',flat,re.I):
        excerpt=flat[max(0,match.start()-50):match.end()+180]
        if UAE_RE.search(excerpt):return excerpt
    return ''

class Resolver:
    def __init__(self,client,provider,known_sources=()):
        self.client=client;self.provider=provider;self.known_sources=known_sources;self.presences={}
    def page_data(self,url):
        body,checked,cached=self.client.page(url);parser=Page();parser.feed(body)
        return body,parser,checked,cached
    def native_ats(self,url):
        p=urlsplit(url);parts=p.path.strip('/').split('/');host=domain(url)
        if len(parts)<2:return None,{}
        s={'id':'discovered-'+parts[0],'name':'Employer listing discovered on the web','board':parts[0],'employer':parts[0],'careers_url':f'https://{p.netloc}/{parts[0]}'}
        if host in ('boards.greenhouse.io','job-boards.greenhouse.io') and len(parts)>=3 and parts[1]=='jobs' and parts[2].isdigit():
            board=quote(parts[0],safe='');data,checked,cached=self.client.json(f'https://boards-api.greenhouse.io/v1/boards/{board}/jobs/{parts[2]}')
            org={'name':data.get('company_name') or parts[0]}
            try:
                metadata,_,_=self.client.json(f'https://boards-api.greenhouse.io/v1/boards/{board}')
                org['name']=metadata.get('name') or org['name']
            except SourceError:pass
            s['employer']=org['name'];return greenhouse(s,data,checked,cached),org
        if host=='jobs.lever.co' and len(parts)>=2 and len(parts[1])>20:
            data,checked,cached=self.client.json(f'https://api.lever.co/v0/postings/{quote(parts[0],safe="")}/{quote(parts[1],safe="")}?mode=json')
            return lever(s,data,checked,cached),{'name':parts[0]}
        if host=='jobs.smartrecruiters.com' and len(parts)>=2 and re.match(r'\d',parts[1]):
            jid=parts[1].split('-')[0]
            data,checked,cached=self.client.json(f'https://api.smartrecruiters.com/v1/companies/{quote(parts[0],safe="")}/postings/{jid}')
            s['employer']=data.get('company',{}).get('name',parts[0]);return smart(s,data,checked,cached),{'name':s['employer']}
        if host=='jobs.ashbyhq.com' and len(parts)>=2:
            data,checked,cached=self.client.json(f'https://api.ashbyhq.com/posting-api/job-board/{quote(parts[0],safe="")}?includeCompensation=true')
            for d in data.get('jobs',[]):
                if parts[1] not in (d.get('jobUrl','')+' '+d.get('applyUrl','')+' '+str(d.get('id',''))):continue
                loc=[d.get('location','')]+[x.get('location','') for x in d.get('secondaryLocations',[])]
                j=Job(id=stable_id('ashby:'+parts[0]+':'+parts[1]),source='Ashby employer listing discovered on web',source_id=parts[1],employer=parts[0],title=d['title'],url=d['jobUrl'],apply_url=d.get('applyUrl',''),careers_url=s['careers_url'],location=' / '.join(loc),description=d.get('descriptionHtml') or d.get('descriptionPlain',''),arrangement=arrangement(d.get('workplaceType','')) if d.get('workplaceType') else 'remote' if d.get('isRemote') else 'unknown',employment=employment(d.get('employmentType','')),published=explicit_date(d.get('publishedAt')),published_note='Ashby publishedAt (may be a repost).',last_checked=checked,cache='cached' if cached else 'fresh')
                return enrich(j),{'name':parts[0]}
            raise SourceError('Specific indexed vacancy is absent from the current Ashby public feed; closure not independently established')
        return None,{}
    def load(self,url):
        page_error='';body='';parser=None;checked='';cached=False
        try:body,parser,checked,cached=self.page_data(url)
        except SourceError as e:page_error=str(e)
        postings=list(walk(parser.objects)) if parser else []
        # A job index with multiple distinct vacancies is not a single job record.
        if len(postings)>1:
            exact=[d for d in postings if str(d.get('url','')).rstrip('/')==url.rstrip('/')]
            if len(exact)!=1:raise SourceError('Search hit is a multi-vacancy overview rather than one specific vacancy')
            postings=exact
        if postings:
            d=postings[0];org=d.get('hiringOrganization',{})
            if not isinstance(org,dict):org={}
            name=text(org.get('name',''))
            home=org_url(org)
            owned=bool(name) and not aggregator(url) and (ats(url) or bool(home and same_site(url,home)))
            s={'id':'web','name':'Web → '+domain(url),'employer':name or 'Employer not identified','employer_owned':owned,'careers_url':home}
            job=parse_posting(s,d,url,checked,cached)
            # schema.org URL may point off-page; do not trust a third-party assertion as a resolved application.
            job.url=url;job.apply_url=url;job.company_site=home
            return job,org,parser,body
        for adapter in (workday,oracle):
            try:
                j,org=adapter(url,self.client)
                if j:
                    if parser:
                        for a in parser.links:
                            home=urljoin(url,a['href'])
                            if home.startswith('https://') and not ats(home) and not aggregator(home) and employer_matches(j.employer,domain(home).split('.')[0]):org['sameAs']=home;break
                    j.company_site=org_url(org)
                    return j,org,parser,body
            except SourceError as e:page_error+='; public details: '+str(e)
        if body:
            j,org=taleo(url,body,checked,cached)
            if j:
                if parser:
                    for a in parser.links:
                        home=urljoin(url,a['href'])
                        if home.startswith('https://') and not ats(home) and not aggregator(home) and employer_matches(j.employer,domain(home).split('.')[0]):org['sameAs']=home;break
                j.company_site=org_url(org)
                return j,org,parser,body
        try:
            j,org=self.native_ats(url)
            if j:
                j.company_site=org_url(org)
                return j,org,parser,body
        except SourceError as e:page_error+='; ATS: '+str(e)
        raise SourceError(page_error or 'No recognizable specific vacancy data. Page may require JavaScript or be a general careers page.')
    def company_evidence(self,job,org,parser,body):
        key=(job.employer.casefold(),job.company_site)
        if key in self.presences:return self.presences[key]
        result={'verified':False,'url':job.company_site,'text':'','note':'No independent employer UAE office/operations evidence found.'}
        for source in self.known_sources:
            if employer_matches(source.get('employer',''),job.employer):
                result=presence(source,self.client)
                if result.get('verified'):self.presences[key]=result;return result
        if job.employer_owned:
            org_presence=extract_org_presence(org,job.url)
            if org_presence:self.presences[key]=org_presence;return org_presence
            excerpt=extract_presence_text(text(org.get('description',''))) or extract_presence_text(text(body))
            if excerpt:
                result={'verified':True,'text':excerpt,'url':job.url,'checked':job.last_checked,'note':'Employer office/operations statement, separately from vacancy job location.'};self.presences[key]=result;return result
        home=job.company_site
        if home and not aggregator(home) and not ats(home):
            urls=[home]
            try:
                homebody,hp,checked,cached=self.page_data(home)
                excerpt=extract_presence_text(text(homebody))
                if excerpt:result={'verified':True,'text':excerpt,'url':home,'checked':checked,'note':'Office/operations statement on employer website linked by hiringOrganization.'}
                else:
                    for a in hp.links:
                        u=urljoin(home,a['href'])
                        if same_site(u,home) and re.search(r'contact|about|locations|offices',a['text']+' '+a['href'],re.I) and u not in urls:urls.append(u)
                    for u in urls[1:3]:
                        try:
                            b,_,checked,_=self.page_data(u);excerpt=extract_presence_text(text(b))
                            if excerpt:result={'verified':True,'text':excerpt,'url':u,'checked':checked,'note':'Official employer contact/about evidence.'};break
                        except SourceError:continue
            except SourceError as e:result['note']='Employer presence lookup failed: '+str(e)
        self.presences[key]=result
        return result
    def vacancy_children(self,hit):
        from .opportunities import specific_vacancy
        body,parser,checked,cached=self.page_data(hit['url'])
        found=[];seen=set()
        candidates=[{'href':d.get('url',''),'text':d.get('title','')} for d in walk(parser.objects)]+parser.links
        for a in candidates:
            if not isinstance(a.get('href'),str):continue
            url=urljoin(hit['url'],a['href']);title=text(a.get('text','')).strip()[:240]
            if url in seen or not specific_vacancy(url,title):continue
            if not (same_site(hit['url'],url) or ats(url)):continue
            seen.add(url)
            found.append({'url':url,'title':title or 'Vacancy linked from careers page','snippet':'',
                          'provider':'linked employer / board page','query':hit.get('query',''),
                          'checked':checked,'cache':'cached' if cached else 'fresh','parent_url':hit['url']})
            if len(found)>=20:break
        return found

    def resolve(self,hit):
        lead={**hit,'reason':'','company_url':'','resolved':False,'employer':'','attempted':True}
        try:job,org,parser,body=self.load(hit['url'])
        except SourceError as e:
            lead['reason']=str(e)
            # A recognized ATS URL is a direct employer-hosted lead, but not a verified vacancy.
            if ats(hit['url']):lead['company_url']=hit['url']
            if any(t in str(e) for t in ('general careers page','multi-vacancy overview')):
                try:lead['child_leads']=self.vacancy_children(hit)
                except SourceError:pass
            return None,lead
        lead['employer']=job.employer;lead['vacancy_location']=job.location
        if not job.employer_owned:
            # First look for explicit external employer application links in the retrieved advert.
            targets=[]
            if parser:
                for obj in walk(parser.objects):
                    for field in ('url','applyUrl'):
                        u=obj.get(field,'')
                        if isinstance(u,str) and u.startswith('https://') and not aggregator(u) and (ats(u) or job.company_site and same_site(u,job.company_site)):targets.append(u)
                for a in parser.links:
                    u=urljoin(hit['url'],a['href'])
                    if urlsplit(u).scheme=='https' and not aggregator(u) and (ats(u) or job.company_site and same_site(u,job.company_site)) and re.search(r'apply|application|company website',a['text'],re.I):targets.append(u)
            # If the aggregator supplies no direct link, ask the web index for this exact role and employer.
            if self.provider is not None and len(targets)<2 and job.employer!='Employer not identified':
                try:
                    query=f'"{job.title}" "{job.employer}" UAE careers apply'
                    for other in self.provider.search(query,6):
                        if not aggregator(other['url']) and (ats(other['url']) or job.company_site and same_site(other['url'],job.company_site)):targets.append(other['url'])
                except SourceError as e:lead['reason']='Company application lookup failed: '+str(e)
            for u in list(dict.fromkeys(targets))[:4]:
                try:
                    candidate,co,cp,cb=self.load(u)
                    if candidate.employer_owned and title_matches(job.title,candidate.title) and employer_matches(job.employer,candidate.employer):
                        candidate.alternate_links.append({'source':'Original web discovery / third-party advert','url':hit['url']})
                        if job.requisition and candidate.requisition and job.requisition!=candidate.requisition:continue
                        job,org,parser,body=candidate,co,cp,cb;break
                except SourceError:continue
        if not job.employer_owned:
            lead['reason']=lead['reason'] or 'Vacancy found on a third-party site; a matching employer application page could not be identified. Not presented as a company application link.'
            return None,lead
        job.application_verified=True
        job.application_note='Employer-hosted specific vacancy identified. Available application form / hiring status is checked separately.'
        job.discovery_evidence=[{'url':hit['url'],'query':hit.get('query',''),'provider':hit.get('provider',''),'checked':hit.get('checked','')}]
        pe=self.company_evidence(job,org,parser,body)
        eligibility(job,pe);verify(job,self.client)
        lead.update(resolved=True,company_url=job.apply_url or job.url,reason='Resolved to an employer-hosted vacancy.')
        return job,lead
