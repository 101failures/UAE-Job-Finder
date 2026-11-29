"""Location signals for prioritisation, never a substitute for vacancy evidence."""
import re
from .parse import UAE_RE
NON_AD=['Dubai','Sharjah','Ajman','Ras Al Khaimah','Fujairah','Umm Al Quwain']
AD_RE=re.compile(r'\b(?:abu\s*dhabi|al\s*ain|al\s*dhafra|ruwais|ghayathi)\b',re.I)
NON_AD_RE=re.compile(r'\b(?:dubai|sharjah|ajman|ras al khaimah|fujairah|umm al quwain)\b',re.I)
FOREIGN_RE=re.compile(r'\b(?:india|bangalore|bengaluru|pune|hyderabad|chennai|canada|ontario|tampa|florida|united states|usa|singapore|saudi arabia|riyadh|qatar|doha|united kingdom|london|germany|france|egypt|cairo|pakistan|karachi|philippines|manila)\b',re.I)

def location_signal(location):
    if NON_AD_RE.search(location):return 'non_ad_uae'
    if AD_RE.search(location):return 'abu_dhabi'
    if UAE_RE.search(location) or location.strip().lower() in ('ae','are'):return 'uae_unspecified'
    if FOREIGN_RE.search(location):return 'foreign'
    return 'unknown'

def hit_signal(hit):
    """Search snippets can order/hide leads, but cannot establish eligibility."""
    title=hit.get('title','');snippet=hit.get('snippet','')
    explicit=re.search(r'\bPrimary\s+Location\s*[-–:\s]+(.{2,180})',snippet,re.I)
    if explicit:
        loc=re.split(r'Work Locations|Organization|Job Posting|Schedule',explicit[1],flags=re.I)[0]
        return location_signal(loc)
    combined=title+' '+snippet
    if NON_AD_RE.search(combined):return 'non_ad_uae'
    if AD_RE.search(title):return 'abu_dhabi'
    if re.search(r'(?:job location|work location|location)\s*[:=-]\s*(?:abu dhabi|al ain|al dhafra|ruwais)',snippet,re.I):return 'abu_dhabi'
    if UAE_RE.search(combined):return 'uae_unspecified'
    return 'unknown'  # Foreign mentions in generic descriptions are insufficient to reject a lead.

def permitted_base(job):
    signal=location_signal(job.location)
    if signal=='non_ad_uae':return 'allowed'
    if job.arrangement=='remote' and (signal=='uae_unspecified' or re.search(r'(?:work|working) (?:remotely )?from (?:the )?(?:UAE|United Arab Emirates|Sharjah|Dubai)',job.description,re.I)):
        return 'allowed'
    if signal in ('abu_dhabi','foreign'):return 'excluded'
    return 'unverified'


def high_pay_ad_exception(job,p):
    """Only employer-published comparable pay; strict lower bound, no snippet estimates."""
    if re.search(r'(?:up to|upto|estimat(?:e|ed)|maximum|on.target earnings|\bOTE\b).{0,45}\bAED\b',job.description,re.I):return False
    pay=job.salary.get('monthly_aed')
    return bool(p.get('ad_salary_exception') and job.employer_owned and job.salary.get('kind')!='Total compensation' and pay and pay[0]>30000)


def allowed_base(job,p):
    if not p.get('exclude_abu_dhabi'):return 'allowed'
    base=permitted_base(job)
    if base=='excluded' and location_signal(job.location)=='abu_dhabi' and high_pay_ad_exception(job,p):return 'allowed'
    return base


def skip_indexed_area(signal,p):
    return signal=='foreign' or bool(signal=='abu_dhabi' and p.get('exclude_abu_dhabi') and not p.get('ad_salary_exception'))
