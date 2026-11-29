"""Manual-review vacancy links. Indexed text never becomes verified job facts."""
import re
from urllib.parse import urlsplit, parse_qs
from .ranking import canonical, families, contains
from .locations import hit_signal, AD_RE, location_signal
from .websearch import ats, domain


def specific_vacancy(url, title=''):
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password:return False
    if re.search(r'\bjobs? in\b|\bjob vacancies\b|\bvacancies\b|\d+\+?\s+(?:ai\s+)?jobs\b',title,re.I):return False
    path=p.path.rstrip('/')
    if ats(url):
        host=domain(url)
        if host.endswith('workable.com'):return bool(re.search(r'/j/[^/]+',path))
        if host.endswith(('lever.co','ashbyhq.com')):return len(path.strip('/').split('/'))>=2
        if 'greenhouse' in host:return bool(re.search(r'/jobs/[^/]+',path))
    return bool(re.search(r'/(?:jobs?|careers|positions|vacancies|requisitions)/(?:view/)?[^/]+',path,re.I)
                or re.search(r'/job-listings?[-/]|-jobs?-\d+|/\d{5,}(?:[-/]|$)',path,re.I)
                or any(k.lower() in ('job','jobid','job_id','requisitionid') for k in parse_qs(p.query)))


def potential_links(report,p,profile,jobs):
    if not p.get('maximise_opportunities') or p.get('state'):return []
    # Required means evidence is mandatory; a search-index hint cannot satisfy it.
    if any(p.get(k) for k in ('city_required','salary_required','arrangement_required','experience_required','employment_required','age_required','nationality_required')):return []
    if p.get('verification','any')!='any':return []
    known={canonical(u) for j in jobs for u in (j.url,j.apply_url) if u}
    groups=families(p.get('query','')+' '+' '.join(profile.get('interests',[])))
    terms=profile.get('skills',[])
    if p.get('query'):terms=terms+[p['query']]
    output=[]
    for lead in report.get('leads',[]):
        title=lead.get('title','');url=lead.get('url','');key=canonical(url)
        if key in known or lead.get('resolved') or not specific_vacancy(url,title):continue
        signal=location_signal(lead['vacancy_location']) if lead.get('vacancy_location') else hit_signal(lead)
        if signal=='foreign':continue
        # Indexed pay can never qualify for the Abu Dhabi exception.
        if p.get('exclude_abu_dhabi') and (signal=='abu_dhabi' or AD_RE.search(title)):continue
        title_groups=families(title)
        if not title_groups or not (groups & title_groups or any(contains(title,t) for t in terms if t)):continue
        known.add(key)
        output.append({**lead,'geography_hint':signal,'review_status':'Indexed vacancy link — not verified',
                       'location_warning':'Location is an indexed hint. Confirm the work base, pay and requirements before applying.',
                       'link_label':'Review vacancy on '+domain(url)})
    return output
