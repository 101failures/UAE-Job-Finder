import re
from urllib.parse import urljoin,urlsplit
from .adapters.jsonld import Page
from .parse import text,closed_reason
from .net import SourceError
from .models import now


def presence(source,client):
    result={'url':source.get('presence_url',''),'text':'','verified':False,'checked':'','note':source.get('presence_note','')}
    phrase=source.get('presence_phrase','')
    if not result['url'] or not phrase:result['note']='No independent presence evidence configured.';return result
    try:
        body,checked,cached=client.page(result['url']);plain=text(body);normalized=re.sub(r'\s+',' ',plain)
        i=normalized.casefold().find(phrase.casefold())
        result.update(checked=checked,cache='cached' if cached else 'fresh')
        if i>=0:result.update(verified=True,text=normalized[max(0,i-100):i+len(phrase)+180])
        else:result['note']='Configured UAE presence phrase not found on evidence page.'
    except SourceError as e:result['note']=str(e)
    return result

def application_form(page):
    # Email-only newsletter / login forms are not job application evidence.
    candidate=any(a.get('type')=='email' or 'email' in a.get('name','').lower() for a in page.inputs)
    resume=any(a.get('type')=='file' and re.search(r'resume|cv|upload',a.get('name','')+' '+a.get('id',''),re.I) for a in page.inputs)
    marker=any(re.search(r'apply|application',str(a),re.I) for a in page.forms)
    return resume or (candidate and marker)

def verify(job,client):
    job.last_checked=now()
    reason=closed_reason(job)
    if reason:job.status='Closed/expired';job.verification_evidence=[reason];return job
    job.verification_url=job.url
    try:
        body,checked,cached=client.page(job.url);plain=text(body);p=Page();p.feed(body)
        job.last_checked=checked
        job.cache='cached' if cached else 'fresh'
        reason=closed_reason(job,plain)
        if reason:job.status='Closed/expired';job.verification_evidence=[reason];return job
        # Access / challenge pages and general career pages cannot establish an active vacancy.
        title_words=re.findall(r'[a-z0-9]+',job.title.lower())
        identity=sum(w in plain.lower() for w in title_words)/max(1,len(title_words))>=.8
        form=application_form(p)
        if identity and form:
            job.status='Employer listing active' if job.employer_owned else 'Appears open'
            job.verification_evidence=['Specific advert title and candidate application inputs are accessible. HTTP 200 alone was not used as proof.']
            return job
        route=job.apply_url
        if route and route.rstrip('/')!=job.url.rstrip('/'):
            applybody,applychecked,applycached=client.page(route);ap=Page();ap.feed(applybody);applyplain=text(applybody)
            reason=closed_reason(job,applyplain)
            if reason:job.status='Closed/expired';job.verification_evidence=[reason];return job
            form=application_form(ap)
            applyidentity=sum(w in applyplain.lower() for w in title_words)/max(1,len(title_words))>=.8
            if identity and applyidentity and form:
                job.status='Employer listing active' if job.employer_owned else 'Appears open';job.last_checked=applychecked;job.verification_url=route
                job.verification_evidence=['Specific advert and distinct application route contain the job title and candidate form fields.'];return job
        job.status='Unable to verify';job.verification_evidence=['Advert retrieved, but a specific available application form could not be established (possibly JavaScript rendered).']
    except SourceError as e:
        # 404/410 can reflect moved URLs; do not call a vanished page filled without an explicit notice.
        job.status='Unable to verify';job.verification_evidence=[str(e)]
    return job
