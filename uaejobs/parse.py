"""Conservative extraction: unknown fields stay unknown; no compensation estimates."""
import html
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from .models import Job, stable_id

CITIES = ['Sharjah', 'Dubai', 'Abu Dhabi', 'Ajman', 'Ras Al Khaimah', 'Fujairah', 'Umm Al Quwain']
UAE_RE = re.compile(r'\b(?:united arab emirates|u\.?a\.?e\.?|dubai|abu dhabi|sharjah|ajman|ras al khaimah|fujairah|umm al quwain)\b', re.I)
CLOSED_RE = re.compile(r'(?:this (?:job|position|vacancy|posting) (?:is |has been )?(?:now )?(?:closed|filled|expired|no longer available)|no longer accepting applications|applications (?:are |have )?closed|job (?:not found|has expired)|position has been filled)', re.I)

class TextParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self, tag, attrs):
        if tag in ('script','style'): self.skip+=1
        if tag in ('p','div','li','br','h1','h2','h3'): self.parts.append('\n')
    def handle_endtag(self, tag):
        if tag in ('script','style'): self.skip=max(0,self.skip-1)
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)

def text(value):
    p=TextParser(); p.feed(html.unescape(str(value or '')))
    return re.sub(r'[ \t]+',' ', ''.join(p.parts)).strip()

def date_value(value):
    if not value: return None
    try:
        if isinstance(value,(int,float)): return datetime.fromtimestamp(value/1000,timezone.utc)
        return datetime.fromisoformat(str(value).replace('Z','+00:00')).replace(tzinfo=timezone.utc) if not re.search(r'(Z|[+-]\d\d:\d\d)$', str(value)) else datetime.fromisoformat(str(value).replace('Z','+00:00'))
    except (ValueError,TypeError,OverflowError): return None

def explicit_date(value):
    d=date_value(value)
    return d.isoformat() if d else ''

def salary_data(low=None, high=None, currency='', period='', kind='Unspecified', raw=''):
    try:
        low=float(str(low).replace(',','')) if low is not None else None
        high=float(str(high).replace(',','')) if high is not None else low
    except (TypeError,ValueError): return {}
    if low is None or low<0 or high is None or high<low: return {}
    period={'month':'MONTH','monthly':'MONTH','year':'YEAR','annual':'YEAR','annum':'YEAR','hour':'HOUR','day':'DAY','week':'WEEK'}.get(str(period).lower(),str(period).upper())
    result={'min':low,'max':high,'currency':currency.upper(),'period':period or 'UNSPECIFIED','kind':kind,'raw':raw,'monthly_aed':None,'comparison_note':'Pay cannot be compared reliably with AED/month.'}
    if currency.upper()=='AED' and period in ('MONTH','YEAR'):
        divisor=12 if period=='YEAR' else 1
        result['monthly_aed']=[low/divisor,high/divisor]
        result['comparison_note']='Published annual AED amounts divided by 12; no exchange-rate estimate.' if divisor==12 else 'Published AED monthly pay.'
    return result

# Requires a currency and a pay period near the amount. Does not scan generic numbers.
SALARY_RE=re.compile(r'\b(AED|USD|EUR|GBP|SAR)\s*([\d,]+(?:\.\d+)?)\s*(?:[-–—]|to)?\s*(?:(?:AED|USD|EUR|GBP|SAR)\s*)?([\d,]+(?:\.\d+)?)?\s*(?:/|per\s+|a\s+)?(month|monthly|year|annual(?:ly)?|annum|hour|day|week)\b',re.I)

def extract_salary(description, structured=None):
    if isinstance(structured,dict):
        v=structured.get('value',{})
        if isinstance(v,(int,float)):
            result=salary_data(v,v,structured.get('currency',''),'UNSPECIFIED','Base pay',str(structured))
            if result:return result
        if isinstance(v,dict):
            result=salary_data(v.get('minValue',v.get('value')),v.get('maxValue',v.get('value',v.get('minValue'))),structured.get('currency',''),v.get('unitText',''),'Base pay',str(structured))
            if result:return result
    m=SALARY_RE.search(description)
    if not m:
        # Explicit salary amounts without a pay period stay visible but incomparable.
        m2=re.search(r'(?:salary|pay|compensation|package|remuneration)\s*(?::|of|is|range)?\s*(AED|USD|EUR|GBP|SAR)\s*([\d,]+(?:\.\d+)?)\s*(?:[-–—]|to)?\s*([\d,]+(?:\.\d+)?)?',description,re.I)
        if not m2:return {}
        preceding=description[max(0,m2.start()-30):m2.start()].lower()
        if re.search(r'average|benchmark|market',preceding):return {}
        period='YEAR' if re.search(r'annual(?:ly)?\s*$',preceding) else 'MONTH' if re.search(r'monthly\s*$',preceding) else 'UNSPECIFIED'
        return salary_data(m2[2],m2[3],m2[1],period,'Unspecified',m2[0])
    currencies=set(re.findall(r'\b(?:AED|USD|EUR|GBP|SAR)\b',m[0],re.I))
    if len({c.upper() for c in currencies})>1:return {}
    context=description[max(0,m.start()-65):m.end()+55].lower()
    # Avoid presenting company averages, market ranges, bonuses, or historical pay as this vacancy's salary.
    if re.search(r'average|benchmark|market rate|previous salary|bonus|revenue|budget|estimated|estimate|up to|upto|maximum|commission|on.target earnings|\bote\b',context): return {}
    kind='Total compensation' if re.search(r'total compensation|total package',context) else ('Base pay' if re.search(r'base (?:pay|salary)',context) else 'Unspecified')
    return salary_data(m[2],m[3],m[1],re.sub('annually','annual',m[4].lower()),kind,m[0])

def extract_experience(description,title):
    matches=list(re.finditer(r'\b(\d{1,2})\s*(?:[-–]|to)?\s*(\d{1,2})?\s*\+?\s*years?\s+(?:of\s+)?(?:(?:relevant|professional|commercial|industry|hands-on|work|working)\s+)*(?:experience|employment)', description,re.I))
    low=max((int(m[1]) for m in matches),default=None)
    senior=bool(re.search(r'\b(senior|staff|principal|lead|head|director|manager)\b',title,re.I))
    junior=bool(re.search(r'\b(junior|graduate|intern|entry|trainee|nextgen|accelerator|associate)\b',title,re.I) or re.search('fresh graduates|no experience required',description,re.I))
    return {'minimum_years':low,'evidence':[m[0] for m in matches],'level':'senior' if senior else 'early' if junior or (low is not None and low<=2) else 'unknown'}

def extract_nationality(description,title):
    s=title+'\n'+description
    patterns=[('UAE nationals preferred',r'(?:UAE|Emirati|United Arab Emirates)\s*nationals?\s*(?:are\s+)?preferred|preference (?:is )?(?:given )?to (?:UAE nationals|Emiratis)'),('UAE nationals only',r'(?:UAE|United Arab Emirates)\s*nationals?\s*only|Emirati(?:s)?\s*only|(?:only|exclusively|reserved for|restricted to|must be(?: a)?)\s+(?:UAE nationals?|Emiratis?)|(?:UAE national|Emirati)\s+(?:required|role|position|programme|program)|\((?:UAE nationals?|Emiratis?)\)')]
    for label,p in patterns:
        m=re.search(p,s,re.I)
        if m:return label,m[0]
    # A bare nationality in the role title is a restriction, but inclusion/EEO prose is not.
    if re.search(r'\b(?:UAE nationals?|Emiratis?)\b',title,re.I):return 'UAE nationals only',title
    m=re.search(r'\b(?:only\s+(?!UAE\b|Emirati)[A-Za-z]+\s+nationals?|(?!UAE\b)[A-Za-z]+\s+nationals?\s+only|(?:US|UK|British|American|Saudi)\s+citizenship\s+(?:is\s+)?required)\b',s,re.I)
    if m:return 'Other explicit restriction',m[0]
    return 'No nationality restriction stated',''

def enrich(job):
    job.description=text(job.description)
    if not job.salary:job.salary=extract_salary(job.description)
    job.experience=extract_experience(job.description,job.title)
    job.nationality,job.nationality_evidence=extract_nationality(job.description,job.title)
    job.qualifications=[]
    for p,label in [(r'Ph\.?D\.?|doctorate','Doctorate mentioned; review requirement'),(r'master.?s (?:degree|required)','Master’s qualification mentioned'),(r'(?:must|currently) (?:be )?enrolled|current university students','Current student enrolment required')]:
        if re.search(p,job.description,re.I):job.qualifications.append(label)
    return job

def eligibility(job, presence):
    """Only explicit vacancy geography qualifies; employer presence alone never does."""
    job.presence_evidence=presence or {}
    job.location_evidence={'text':job.location,'url':job.url,'country':job.country}
    job.eligibility_reasons=[]
    uae=job.country.lower() in ('ae','are','uae','united arab emirates') or bool(UAE_RE.search(job.location))
    foreign_country=bool(job.country) and job.country.lower() not in ('ae','are','uae','united arab emirates')
    remote_allowed=bool(re.search(r'(?:work(?:ing)? (?:remotely )?from|remote (?:in|from)|based (?:in|anywhere in))\s+(?:the )?(?:UAE|United Arab Emirates)',job.description,re.I))
    remote_excluded=bool(re.search(r'(?:must be (?:based|located|resident) in|must reside in|remote (?:only )?(?:in|within)|residency (?:is )?required in|only applicants (?:based|located) in)\s+(?:the )?(?:US|USA|United States|UK|United Kingdom|EU|Europe|India|Saudi Arabia)\b',job.description,re.I))
    if job.arrangement=='remote' and remote_excluded:
        job.eligibility='ineligible';job.eligibility_reasons=['Explicit foreign remote residency restriction.'];return job
    if foreign_country and not (job.arrangement=='remote' and remote_allowed):
        job.eligibility='ineligible';job.eligibility_reasons=['Vacancy explicitly restricted to a different country.'];return job
    if not uae and not (job.arrangement=='remote' and remote_allowed):
        job.eligibility='unverified';job.eligibility_reasons=['Specific UAE job location / permission to work remotely from UAE is not established.'];return job
    if not presence.get('verified'):
        job.eligibility='unverified';job.eligibility_reasons=['Independent evidence of the employer’s UAE office or operations was not verified.'];return job
    job.eligibility='eligible'
    job.eligibility_reasons=['Employer UAE presence supported by linked evidence.', 'UAE included in specific vacancy locations.' if uae else 'Description explicitly permits remote work from UAE.']
    if remote_allowed:job.location_evidence['text']+='; '+re.search(r'.{0,25}(?:from|in)\s+(?:the )?(?:UAE|United Arab Emirates).{0,50}',job.description,re.I)[0]
    return job

def closed_reason(job, page_text=''):
    d=date_value(job.expires)
    if d and d<datetime.now(timezone.utc):return 'Explicit vacancy expiry date has passed: '+job.expires
    m=CLOSED_RE.search(job.description+'\n'+page_text)
    return 'Explicit closure notice: '+m[0] if m else ''
