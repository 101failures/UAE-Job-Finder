"""Deterministic explainable alignment, never a hiring probability."""
import re
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode
from .parse import CITIES, date_value
from .locations import permitted_base,allowed_base,high_pay_ad_exception

FAMILIES={
 'ai': {'terms':['ai','ml','ai engineer','machine learning','applied ai','nlp','llm','artificial intelligence','research scientist','research engineer','research assistant','deep learning','applied scientist','AI solutions architect','AI developer'], 'why':'The title is in the AI / machine-learning category; compare its requirements with your skills.'},
 'data': {'terms':['data scientist','data science','data analyst','analytics','business intelligence','bi','bi analyst','power bi','data engineer','business analyst'], 'why':'The title is in the data / analytics category; matched profile skills are listed separately.'},
 'software': {'terms':['software','backend','back-end','frontend','front-end','full stack','full-stack','developer','python','java','rust'], 'why':'The title is in the software category; review the advertised technical requirements.'},
 'consulting': {'terms':['technology consulting','technology consultant','digital transformation','digital analyst','technology analyst','it consultant','graduate technology'], 'why':'The title is in the technology consulting category; review its specific requirements.'},
 'security': {'terms':['cybersecurity','cyber security','blockchain','smart contract','security engineer','security analyst'], 'why':'The title is in the security / blockchain category; review its specific requirements.'},
 'it': {'terms':['it support','it specialist','systems administrator','infrastructure engineer','techops','active directory'], 'why':'The title is in the IT / infrastructure category; review its specific requirements.'}
}
DEFAULT_WEIGHTS={'role':45,'experience':25,'city':12,'arrangement':8,'salary':10}

def contains(s,term):
    return bool(re.search(r'(?<!\w)'+re.escape(term.lower())+r'(?!\w)',s.lower()))

def families(s):
    return {k for k,v in FAMILIES.items() if any(contains(s,t) for t in v['terms'])}

def suggestions(query,mode='related'):
    groups=families(query)
    if mode=='broad':groups=set(FAMILIES)
    if not groups:return []
    titles={
      'ai':['machine learning engineer','applied AI engineer','NLP engineer','LLM engineer','AI analyst','graduate data scientist','research engineer'],
      'data':['data analyst','data scientist','data engineer','BI analyst','Power BI developer','analytics engineer','business analyst'],
      'software':['software engineer','backend engineer','Python developer','full stack developer','graduate software engineer'],
      'consulting':['technology analyst','technology consultant','digital transformation analyst','graduate technology consultant'],
      'security':['security analyst','cybersecurity analyst','blockchain developer','smart contract engineer'],
      'it':['IT support engineer','IT specialist','systems administrator','infrastructure engineer']}
    return list(dict.fromkeys(t for k in FAMILIES if k in groups for t in titles[k]))[:40]

def relevance(job,p,profile):
    title=job.title.lower();desc=job.description.lower();q=p.get('query','').strip().lower()
    title_groups=families(title)
    if re.search(r'\b(?:sales|recruiter|recruitment|talent acquisition|account executive)\b',title) and not re.search(r'analytics|data analyst|data scientist|business intelligence',title):title_groups=set()
    if contains(title,'research assistant') and not any(contains(desc,t) for t in ['computer science','machine learning','artificial intelligence','python','pytorch','nlp']):title_groups=set()
    profile_mode=p.get('profile_mode',False) or not q
    skill_hits=[s for s in profile.get('skills',[]) if contains(desc+' '+title,s)]
    if profile_mode:
        interest_groups=families(' '.join(profile.get('interests',[])))
        skill_groups=families(' '.join(profile.get('skills',[])))
        if not title_groups or not (title_groups & (interest_groups|skill_groups) or skill_hits):return None
        return min(1,0.65+0.05*len(skill_hits)),[FAMILIES[k]['why'] for k in sorted(title_groups)][:2],skill_hits
    if contains(title,q):return 1.0,['Title directly matches your search.'],skill_hits
    # Skills in a vacancy description require a related technical title; keyword overlap alone is insufficient.
    if contains(desc,q) and title_groups:return 0.85,['Search term appears in a role with relevant technical responsibilities.'],skill_hits
    if p.get('mode','related')=='exact':return None
    terms=p.get('related_titles')
    if terms is None:terms=suggestions(q,p.get('mode','related'))
    if isinstance(terms,str):terms=[s.strip().lower() for s in terms.split(',') if s.strip()]
    matches=[s for s in terms if contains(title,s)]
    if matches and title_groups:
        return 0.72,['Related title: '+matches[0]+'.']+[FAMILIES[k]['why'] for k in sorted(title_groups)][:1],skill_hits
    if p.get('maximise_opportunities') and title_groups:
        relevant_groups=families(q+' '+' '.join(profile.get('interests',[])))
        if title_groups & relevant_groups or skill_hits:
            return .55,['Potential adjacent role: broader matching is enabled; review the requirements.'],skill_hits
    return None

def rank(job,p,profile):
    rel=relevance(job,{**p,'profile_mode':True,'query':''},profile) if p.get('state') else relevance(job,p,profile)
    if p.get('state') and rel is None:rel=(0.5,['Local collection: search query is not applied.'],[])
    if rel is None:return None
    rv,reasons,skill_hits=rel;gaps=[];components={};exclusions=[]
    base_status=allowed_base(job,p)
    if base_status=='excluded':exclusions.append('Excluded location. Abu Dhabi needs employer-published minimum pay above AED 30,000/month when its salary exception is enabled.')
    if p.get('exclude_abu_dhabi') and high_pay_ad_exception(job,p):reasons.append('Abu Dhabi pay exception: employer-published salary lower bound exceeds AED 30,000/month. Confirm the written offer.')
    if base_status=='unverified':gaps.append('A work base outside Abu Dhabi emirate has not been established.')
    components['role']={'value':round(0.8*rv+0.2*min(1,len(skill_hits)/4),3),'note':'Role relevance plus explicitly matched profile skills: '+(', '.join(skill_hits[:10]) or 'none detected')}
    exp=job.experience;years=profile.get('professional_years');minimum=exp.get('minimum_years');level=exp.get('level','unknown');stretch=False
    if minimum is not None and years is not None:
        fit=1.0 if years>=minimum else max(0.1,1-(minimum-years)/max(3,minimum));stretch=years<minimum
        note=f'Advert requests {minimum}+ years; locally entered professional years: {years:g}.'
    elif profile.get('career_stage')=='early' and minimum is not None and minimum>2:
        fit=0.2;stretch=True;note=f'Advert requests {minimum}+ years; early-career profile. Exact professional duration unknown.'
    elif profile.get('career_stage')=='early' and level=='senior':fit=0.2;stretch=True;note='Senior title; early-career profile, likely a stretch.'
    elif level=='early' and profile.get('career_stage')=='early':fit=0.9;note='Advert and profile indicate early-career level; review any student eligibility.'
    else:fit=0.5;note='Experience fit unknown; duration or requirement not established.'
    if job.qualifications:
        gaps+=job.qualifications;fit=min(fit,0.4)
    components['experience']={'value':fit,'note':note};reasons.append(note)
    if stretch:gaps.append('Stretch role: review professional experience requirements. University projects are not employment.')
    mentioned=[s for s in ['AWS','Azure','GCP','Kubernetes','Golang','Scala','Spark','Tableau','React','TypeScript','Spring Boot'] if contains(job.description,s) and not any(contains(s,x) or contains(x,s) for x in profile.get('skills',[]))]
    if mentioned:gaps.append('Advert mentions technologies not listed in your profile; review whether required: '+', '.join(mentioned)+'.')
    if skill_hits:reasons.append('Matching skills: '+', '.join(skill_hits[:8])+'.')
    selected=p.get('cities',[])
    if isinstance(selected,str):selected=[selected] if selected else []
    citymatch=any(contains(job.location,c) for c in selected)
    if selected:
        cityknown=any(contains(job.location,c) for c in CITIES)
        components['city']={'value':1 if citymatch else 0 if cityknown else 0.5,'note':'Preferred city matched.' if citymatch else 'Different city.' if cityknown else 'City unknown.'}
        reasons.append(components['city']['note'])
        if p.get('city_required') and not citymatch:exclusions.append('Required city not established')
    arrangement=p.get('arrangement','any')
    if arrangement!='any':
        match=job.arrangement==arrangement
        components['arrangement']={'value':1 if match else .5 if job.arrangement=='unknown' else 0,'note':f'Work arrangement: {job.arrangement}.'}
        if p.get('arrangement_required') and not match:exclusions.append('Required work arrangement not established')
    low=p.get('salary_min');high=p.get('salary_max');sal=job.salary.get('monthly_aed')
    if low or high:
        if sal:
            meets=(not low or sal[1]>=low) and (not high or sal[0]<=high)
            note='Published salary range overlaps your target.' if meets else 'Published salary below target.' if low and sal[1]<low else 'Published salary above target.'
            value=1 if meets else 0
            if low and sal[0]<low<=sal[1]:note+=' Only part of the range meets your minimum.';value=.75
        else:meets=False;value=.5;note='Salary not found; neutral score (50%).' if not job.salary else 'Published pay cannot be compared with AED/month; neutral score (50%).'
        components['salary']={'value':value,'note':note};reasons.append(note)
        if p.get('salary_required') and not meets:exclusions.append('Required comparable salary not established')
    if p.get('experience','any')!='any':
        wanted=p['experience'];match=level==wanted
        if p.get('experience_required') and not match:exclusions.append('Required experience level not established')
        elif not match:components['experience']['value']*=.7;gaps.append('Preferred experience level differs or is unknown.')
    employment=p.get('employment','any')
    if employment!='any' and employment!=job.employment:
        if p.get('employment_required'):exclusions.append('Required employment type not established')
        else:gaps.append('Preferred employment type differs or is unknown.')
    nat=p.get('nationality','any')
    if nat!='any' and job.nationality!=nat:
        if p.get('nationality_required'):exclusions.append('Required nationality wording not stated')
        else:gaps.append('Preferred nationality wording not stated.')
    if job.nationality=='Other explicit restriction':gaps.append('Other nationality restriction: '+job.nationality_evidence+'; confirm eligibility.')
    if job.nationality=='UAE nationals only':
        if profile.get('uae_national') is False:exclusions.append('UAE-national-only role conflicts with profile')
        elif profile.get('uae_national') is None:gaps.append('UAE nationality is required; your nationality is not specified. Confirm eligibility before applying.')
    age=None;published=date_value(job.published)
    if published:age=max(0,(datetime.now(timezone.utc)-published).days)
    if p.get('max_age') and (age is None or age>int(p['max_age'])):
        if p.get('age_required'):exclusions.append('Required publication age not established')
        else:gaps.append('Publication age exceeds preference or is unknown.')
    if job.status=='Closed/expired' and not p.get('show_closed'):exclusions.append('Confirmed closed')
    if p.get('verification','any')!='any' and job.status!=p['verification']:exclusions.append('Verification status filter')
    if job.state=='hidden' and not p.get('show_hidden'):exclusions.append('Hidden locally')
    if p.get('state') and job.state!=p['state']:exclusions.append('Local state filter')
    weights={**DEFAULT_WEIGHTS,**p.get('weights',{})};total=sum(weights[k] for k in components)
    score=round(100*sum(weights[k]*v['value'] for k,v in components.items())/total) if total else 0
    for k,v in components.items():v['weight']=weights[k];v['points']=round(100*weights[k]*v['value']/total,2) if total else 0
    data=job.dict();data.update(score=score,match_label='High' if score>=75 else 'Medium' if score>=50 else 'Low',reasons=reasons,gaps=gaps,components=components,stretch=stretch,listing_age_days=age,excluded_by=exclusions,completeness=sum([bool(job.published),bool(job.salary),minimum is not None,job.arrangement!='unknown',job.employment!='unknown']))
    if base_status=='unverified':
        data['eligibility']='unverified';data['eligibility_reasons']=data['eligibility_reasons']+['Specific work location outside Abu Dhabi emirate not established.']
    return data

def canonical(url):
    p=urlsplit(url)
    query=[(k,v) for k,v in parse_qsl(p.query) if not k.startswith('utm_') and k not in ('source','gh_src','lever-source')]
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip('/'),urlencode(sorted(query)),''))

def dedupe(jobs):
    # Never title-only merge. Distinct requisitions remain distinct, even if URLs coincide.
    kept=[]
    for j in jobs:
        match=None
        for old in kept:
            if old.employer.casefold()!=j.employer.casefold():continue
            if old.requisition and j.requisition and old.requisition!=j.requisition:continue
            same_id=old.source==j.source and old.source_id==j.source_id
            same_req=bool(old.requisition and j.requisition and old.requisition==j.requisition)
            same_url=bool(j.apply_url or j.url) and canonical(old.apply_url or old.url)==canonical(j.apply_url or j.url)
            if same_id or same_req or same_url:match=old;break
        if match:
            def evidence_quality(x):
                return (x.employer_owned,x.eligibility=='eligible',x.application_verified,x.status=='Employer listing active',x.last_checked)
            if evidence_quality(j)>evidence_quality(match):
                j.alternate_links+=match.alternate_links+[{'source':match.source,'url':match.url}];j.discovery_evidence+=match.discovery_evidence;kept[kept.index(match)]=j
            else:match.alternate_links.append({'source':j.source,'url':j.url});match.discovery_evidence+=j.discovery_evidence
        else:kept.append(j)
    return kept

def results(jobs,p,profile):
    buckets={'qualifying':[],'unverified':[],'excluded_count':0,'ineligible_count':0,'unrelated_count':0}
    for job in dedupe(jobs):
        r=rank(job,p,profile)
        if not r:buckets['unrelated_count']+=1;continue
        if job.eligibility=='ineligible':buckets['ineligible_count']+=1;continue
        if r['excluded_by']:buckets['excluded_count']+=1;continue
        buckets['qualifying' if r['eligibility']=='eligible' else 'unverified'].append(r)
    key=p.get('sort','match')
    def sorting(j):
        if key=='newest':return j['published'] or ''
        if key=='salary':return j['salary'].get('monthly_aed',[float('-inf')])[0] if j['salary'].get('monthly_aed') else float('-inf')
        if key=='verification':return {'Employer listing active':3,'Appears open':2,'Unable to verify':1,'Closed/expired':0}.get(j['status'],0)
        return j['score']
    for k in ('qualifying','unverified'):buckets[k].sort(key=sorting,reverse=True)
    return buckets


def profile_search_terms(profile):
    """Only user-entered skills/interests become queries, never CV prose or contact fields."""
    terms=[]
    for value in profile.get('interests',[]):
        clean=re.sub(r'[\r\n\x00-\x1f]', ' ', value).strip()[:100]
        if clean and clean.casefold() not in {x.casefold() for x in terms}:terms.append(clean)
    if not terms:
        for value in profile.get('skills',[])[:6]:
            clean=re.sub(r'[\r\n\x00-\x1f]', ' ', value).strip()[:60]
            if clean:terms.append(clean+' developer' if clean.lower() in ('python','java','javascript','rust','c++') else clean)
    return terms[:6]
