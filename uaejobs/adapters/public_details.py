"""Read-only public job detail adapters. No login, cookies, JavaScript or challenge bypass.
Workday/Oracle frontend schemas may change; failures remain explicit leads.
"""
import re
from urllib.parse import urlsplit,parse_qs,urlencode,quote
from ..models import Job,stable_id
from ..parse import text,enrich,explicit_date,UAE_RE
from .ats import employment,arrangement


def country(location):
    if UAE_RE.search(location):return 'ae'
    for pattern,value in [(r'\b(?:India|Bangalore|Bengaluru|Pune)\b','in'),(r'\b(?:Canada|CA-Ontario|Ontario)\b','ca'),(r'\b(?:USA|United States|Tampa|Florida|US-)','us'),(r'\bSingapore\b','sg'),(r'\b(?:Qatar|Doha)\b','qa'),(r'\b(?:Saudi Arabia|Riyadh)\b','sa'),(r'\b(?:United Kingdom|London)\b','gb')]:
        if re.search(pattern,location,re.I):return value
    return ''


def base(url,jid,title,employer,location,description,checked,cached):
    return enrich(Job(id=stable_id('web-native:'+url),source='Employer public vacancy details',source_id=str(jid),title=text(title),employer=text(employer),url=url,apply_url=url,location=text(location),country=country(location),description=description,last_checked=checked,cache='cached' if cached else 'fresh',requisition=str(jid),employer_owned=True))


def workday(url,client):
    parsed=urlsplit(url);host=parsed.hostname or ''
    if not host.endswith('.myworkdayjobs.com'):return None,{}
    parts=parsed.path.strip('/').split('/')
    if parts and re.fullmatch(r'[a-z]{2}-[A-Z]{2}',parts[0]):parts=parts[1:]
    if len(parts)<3 or parts[1]!='job':return None,{}
    tenant=host.split('.')[0];site=parts[0];path='/'.join(parts[1:])
    endpoint=f'https://{parsed.netloc}/wday/cxs/{quote(tenant,safe="")}/{quote(site,safe="")}/{path}'
    data,checked,cached=client.json(endpoint)
    d=data.get('jobPostingInfo')
    if not isinstance(d,dict) or not d.get('title'):return None,{}
    employer=d.get('companyName') or data.get('companyName') or tenant
    org={'name':employer}
    if isinstance(data.get('hiringOrganization'),dict):org=data['hiringOrganization'];employer=org.get('name',employer)
    locations=[d.get('location','')]
    for loc in d.get('additionalLocations',[]) or []:
        locations.append(loc.get('descriptor','') if isinstance(loc,dict) else str(loc))
    j=base(url,d.get('jobReqId') or parts[-1],d['title'],employer,' / '.join(locations),d.get('jobDescription',''),checked,cached)
    j.employment=employment(str(d.get('timeType','')));j.arrangement=arrangement(str(d.get('remoteType','')))
    j.published=explicit_date(d.get('datePosted'));j.updated=explicit_date(d.get('startDate'));j.published_note='Workday datePosted (may be a repost).' if j.published else 'Published date not found. Advert displays '+str(d.get('postedOn','an unknown relative date'))+'; startDate retained separately, not assumed to be original publication.'
    j.expires=explicit_date(d.get('endDate'))
    j.verification_url=endpoint;j.verification_evidence=['Specific requisition returned by employer public job-details endpoint. Application form availability is checked separately.']
    return j,org


def oracle(url,client):
    p=urlsplit(url)
    if not (p.hostname or '').endswith('.oraclecloud.com'):return None,{}
    site=re.search(r'/sites/([^/]+)',p.path)
    ident=re.search(r'/job/(\d+)',p.path)
    if not ident:ident=re.search(r'(?:jobId|requisitionId)=(\d+)',p.query,re.I)
    if not site or not ident:return None,{}
    endpoint=f'https://{p.netloc}/hcmRestApi/resources/latest/recruitingCEJobRequisitions?'+urlencode({'onlyData':'true','expand':'all','finder':f'ById;Id={ident[1]},siteNumber={site[1]}'})
    data,checked,cached=client.json(endpoint)
    items=data.get('items',[])
    if len(items)!=1 or not isinstance(items[0],dict):return None,{}
    d=items[0]
    if isinstance(d.get('requisitionList'),list):
        if len(d['requisitionList'])!=1:return None,{}
        d=d['requisitionList'][0]
    if not d.get('Title'):return None,{}
    returned=str(d.get('Id') or d.get('RequisitionId') or '')
    if returned and returned!=ident[1]:return None,{}
    employer=d.get('EmployerName') or d.get('OrganizationName') or f'Employer on {p.hostname}'
    description='\n'.join(str(d.get(k) or '') for k in ('ExternalDescriptionStr','ExternalQualificationsStr','JobDescription','OrganizationDescriptionStr','EmployerDescriptionStr'))
    j=base(url,ident[1],d['Title'],employer,d.get('PrimaryLocation',''),description,checked,cached)
    j.published=explicit_date(d.get('PostedDate'));j.published_note='Employer PostedDate (may be a repost).' if j.published else 'Published date not found'
    j.expires=explicit_date(d.get('ExternalPostedEndDate'));j.employment=employment(str(d.get('JobSchedule','')))
    j.verification_url=endpoint;j.verification_evidence=['Specific public Oracle requisition data retrieved; application form availability is separate.']
    return j,{'name':employer,'description':d.get('EmployerDescriptionStr') or d.get('OrganizationDescriptionStr') or ''}


def labelled(plain,label):
    stops=r'Primary Location|Work Locations|Organization|Job Posting|Unposting Date|Schedule|Job Type|Job Level|Shift|Minimum Salary|Job Field|Job Number'
    match=re.search(r'\b'+re.escape(label)+r'\s*[-–]*\s*:\s*(.{1,260}?)(?=\s*(?:'+stops+r')\s*[-–]*\s*:|\n\s*\n|$)',plain,re.I|re.S)
    return re.sub(r'\s+',' ',match[1]).strip(' :-–') if match else ''


def taleo(url,body,checked,cached):
    p=urlsplit(url)
    if not (p.hostname or '').endswith('.taleo.net'):return None,{}
    plain=text(body)
    match=re.search(r'Job Description\s*[-–]\s*([^\n]{3,200}?)\s*\(([A-Z0-9_-]{4,40})\)',plain,re.I)
    if not match:return None,{}
    title,req=match[1].strip(),match[2]
    query_id=parse_qs(p.query).get('job',[''])[0]
    if query_id and query_id.casefold()!=req.casefold():return None,{}
    loc=labelled(plain,'Primary Location')
    if not loc:return None,{}
    employer=labelled(plain,'Organization') or (p.hostname or '').split('.')[0]
    j=base(url,req,title,employer,loc,plain,checked,cached)
    j.employment=employment(labelled(plain,'Schedule'));j.arrangement=arrangement(labelled(plain,'Job Type'))
    j.published=explicit_date(labelled(plain,'Job Posting'));j.published_note='Employer Job Posting date (may be a repost).' if j.published else 'Published date not found; raw date text: '+(labelled(plain,'Job Posting') or 'not stated')
    j.expires=explicit_date(labelled(plain,'Unposting Date'))
    return j,{'name':employer}
