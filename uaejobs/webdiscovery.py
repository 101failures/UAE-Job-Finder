"""Bounded discovery plus resumable reading. Continuing uses no search-provider requests."""
from concurrent.futures import ThreadPoolExecutor,as_completed
from .websearch import SearchProvider,query_plan,unique_hits,ats,aggregator,SearchQualityError
from .webresolve import Resolver
from .ranking import contains
from .net import SourceError
from .locations import hit_signal,location_signal,permitted_base,allowed_base,skip_indexed_area


def priority(hit,p):
    signal=hit_signal(hit)
    score={'non_ad_uae':30,'uae_unspecified':12,'unknown':0,'abu_dhabi':-40 if p.get('exclude_abu_dhabi') else 30,'foreign':-80}[signal]
    if any(contains(hit.get('title','')+' '+hit.get('snippet',''),c) for c in p.get('cities',[])):score+=15
    if ats(hit['url']):score+=8
    early=p.get('career_stage')=='early' or p.get('experience')=='early'
    if early and any(contains(hit.get('title',''),t) for t in ('graduate','junior','entry','trainee','associate')):score+=8
    if early and any(contains(hit.get('title',''),t) for t in ('senior','principal','lead','head','director')):score-=5
    score+=sum(2 for t in p.get('query','').split() if len(t)>2 and contains(hit.get('title',''),t))
    return score


def inferred_attempted(lead):
    if 'attempted' in lead:return lead['attempted']
    if lead.get('resolved'):return True
    reason=lead.get('reason','').lower()
    return bool(reason) and not any(s in reason for s in ('waiting','not read','not run yet','budget reached'))


def prepare_leads(hits,p):
    rows=[]
    for hit in hits:
        signal=hit_signal(hit)
        outside=skip_indexed_area(signal,p)
        rows.append({**hit,'geography_hint':signal,'hidden_area':bool(outside),'attempted':False,'reason':'Explicit location in indexed text is outside your permitted area; not read.' if outside else 'Waiting for page retrieval.','company_url':hit['url'] if ats(hit['url']) else '', 'resolved':False})
    return rows


def read_leads(report,p,client,known_sources,on_report,on_job,limit=120,provider=None,workers=4):
    rows=report.get('leads',[])
    for row in rows:
        row['attempted']=inferred_attempted(row)
        row.setdefault('geography_hint',hit_signal(row))
        row['hidden_area']=skip_indexed_area(row['geography_hint'],p)
    indices=[i for i,row in enumerate(rows) if not row['attempted'] and not row.get('hidden_area') and not row.get('resolved')]
    indices.sort(key=lambda i:priority(rows[i],p),reverse=True)
    selected=indices[:limit]
    report['running']=True;report['phase']='Reading collected employer links';report['batch_size']=len(selected)
    on_report(report)
    resolver=Resolver(client,provider,known_sources)
    with ThreadPoolExecutor(max_workers=max(1,min(6,workers))) as pool:
        futures={pool.submit(resolver.resolve,rows[i]):i for i in selected}
        for future in as_completed(futures):
            i=futures[future]
            try:
                job,lead=future.result();lead['attempted']=not ('budget reached' in lead.get('reason','').lower() and not job);rows[i]=lead
                if job:
                    on_job(job);report['company_vacancies']=report.get('company_vacancies',0)+1
                    lead['geography_hint']=location_signal(job.location)
                    if allowed_base(job,p)=='excluded':lead['hidden_area']=True
                    elif location_signal(job.location)=='abu_dhabi':lead['hidden_area']=False
                else:lead.setdefault('geography_hint',hit_signal(lead))
            except Exception as e:rows[i].update(attempted=True,reason='Page processing failed: '+str(e)[:300])
            report['pages_attempted']=report.get('pages_attempted',0)+int(rows[i].get('attempted',False))
            report['pending_count']=sum(not x.get('attempted') and not x.get('hidden_area') for x in rows)
            on_report(report)
    if p.get('maximise_opportunities'):
        from .ranking import canonical
        known={canonical(row['url']) for row in rows}
        children=[]
        for row in list(rows):
            for child in row.pop('child_leads',[]):
                if len(rows)+len(children)>=1000:break
                key=canonical(child['url'])
                if key not in known:known.add(key);children.extend(prepare_leads([child],p))
        rows.extend(children)
        report['links_found']=len(rows)
        if children and len(selected)<limit:
            return read_leads(report,p,client,known_sources,on_report,on_job,limit-len(selected),provider,workers)
    for row in rows:
        if not row['attempted'] and not row.get('hidden_area'):row['reason']='Not read: page budget reached. Use “Read more collected links” to continue without repeating search queries.'
    report['outside_area_links']=sum(bool(x.get('hidden_area')) for x in rows)
    report['pending_count']=sum(not x.get('attempted') and not x.get('hidden_area') for x in rows)
    report['running']=False;report['phase']='Complete';report['requests_used']=getattr(client,'count',0)
    on_report(report)
    return report


def run_web(config,p,client,known_sources,on_report,on_job):
    maximum=max(1,min(50,int(config.get('max_queries_per_provider',32))))
    maxlinks=max(1,min(1000,int(config.get('max_links',600))))
    maxpages=max(1,min(360,int(config.get('max_pages',120))))
    depth=p.get('search_depth','standard')
    if depth=='quick':maximum=min(maximum,10);maxpages=min(maxpages,30)
    if depth=='deep':maximum=min(50,maximum+12);maxpages=min(360,maxpages*2)
    plan=query_plan(p)
    report={'validation_version':4,'queries':[],'providers':[],'leads':[],'links_found':0,'pages_attempted':0,'company_vacancies':0,'running':True,'limits':{'queries_per_provider':min(maximum,len(plan)),'links':maxlinks,'pages':maxpages},'phase':'Searching web indexes'}
    allhits=[];available=[]
    for provider_config in config.get('providers',[]):
        if not provider_config.get('enabled',True):continue
        provider=SearchProvider(client,provider_config);success=0;errors=0
        record={'name':provider_config.get('label',provider.backend),'backend':provider.backend,'status':'searching','detail':''}
        report['providers'].append(record);on_report(report)
        for task in plan[:maximum]:
            entry={**task,'provider':provider.backend,'status':'searching','links':0};report['queries'].append(entry);on_report(report)
            try:
                hits=provider.search(task['query'],20)
                success+=1;entry.update(**getattr(provider,'last_stats',{}));entry.update(status='success',links=len(hits),cache=', '.join(sorted({h['cache'] for h in hits})))
                allhits.extend(hits);current=unique_hits(allhits)[:maxlinks];report['links_found']=len(current);report['leads']=prepare_leads(current,p);on_report(report)
            except Exception as e:
                errors+=1;entry.update(status='invalid-results' if isinstance(e,SearchQualityError) else 'unavailable',error=str(e)[:350])
                if isinstance(e,SearchQualityError):entry.update(raw_links=e.raw_count,rejected_links=e.raw_count)
                on_report(report)
                quality_failure=isinstance(e,SearchQualityError)
                fatal=any(t in str(e).lower() for t in ('403','401','429','challenge','captcha','dns','robots','setup required','monthly search cap','quota'))
                # A bad Tavily site-restricted response invalidates this query, not other queries.
                if fatal or quality_failure and provider.backend!='tavily' or not quality_failure and errors>=2:break
        record.update(status='partial' if success and errors else 'success' if success else 'unavailable',detail=f'{success} queries completed; {errors} failed.')
        if success:available.append(provider)
        on_report(report)
    hits=unique_hits(allhits)[:maxlinks];hits.sort(key=lambda h:priority(h,p),reverse=True)
    report['leads']=prepare_leads(hits,p);report['links_found']=len(hits)
    return read_leads(report,p,client,known_sources,on_report,on_job,maxpages,available[0] if available else None,int(config.get('page_workers',4)))
