"""Bounded, cached public GETs. No retries around restrictions or stale-success fallback."""
import ipaddress
import json
import socket
import threading
import time
import urllib.error
import urllib.request
import urllib.robotparser
from urllib.parse import urlsplit, urljoin
from datetime import datetime, timezone
from .parse import date_value

class SourceError(Exception):pass

class PublicRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        safe_url(newurl)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def safe_url(url):
    p=urlsplit(url)
    if p.scheme!='https' or not p.hostname or p.username or p.password or p.port not in (None,443):raise SourceError('Only public HTTPS URLs on port 443 are allowed')
    try:
        addresses=socket.getaddrinfo(p.hostname,443,type=socket.SOCK_STREAM)
        if any(not ipaddress.ip_address(x[4][0]).is_global for x in addresses):raise SourceError('Private, loopback, or reserved network address blocked')
    except socket.gaierror as e:raise SourceError('DNS lookup failed') from e
    return url

class Client:
    def __init__(self,store,ttl=900,timeout=12):
        self.store=store;self.ttl=ttl;self.timeout=timeout;self.locks={};self.last={};self.guard=threading.Lock();self.robots={};self.count=0;self.limit=250;self.deadline=float('inf')
    def get(self,url,html=False,ttl=None,accept=None):
        safe_url(url)
        cached=self.store.cached(url)
        if cached:
            age=(datetime.now(timezone.utc)-date_value(cached[1])).total_seconds()
            if age<(self.ttl if ttl is None else ttl):return cached[0],cached[1],True
        if time.monotonic()>self.deadline:raise SourceError('Search time budget reached; continue collected links in another batch')
        host=urlsplit(url).netloc
        with self.guard:lock=self.locks.setdefault(host,threading.Lock())
        with lock:
            if self.count>=self.limit:raise SourceError('Per-search request budget reached')
            time.sleep(max(0,0.5-(time.monotonic()-self.last.get(host,0))))
            self.last[host]=time.monotonic();self.count+=1
            req=urllib.request.Request(url,headers={'User-Agent':'UAERoleFinder/1.0 (personal public-vacancy reader)','Accept':accept or ('text/html' if html else 'application/json')})
            try:
                with urllib.request.build_opener(PublicRedirect()).open(req,timeout=self.timeout) as response:
                    size=6*1024*1024;body=response.read(size+1)
                    if len(body)>size:raise SourceError('Response exceeds 6 MiB limit')
                    body=body.decode('utf-8',errors='replace')
            except urllib.error.HTTPError as e:
                raise SourceError(f'HTTP {e.code}: '+('blocked / authentication required; not bypassed' if e.code in (401,403,429) else 'source unavailable')) from e
            except (OSError,urllib.error.URLError) as e:raise SourceError('Network error: '+str(e)[:160]) from e
            self.store.cache(url,body,200)
            return body,self.store.cached(url)[1],False
    def json(self,url):
        body,checked,cached=self.get(url)
        try:return json.loads(body),checked,cached
        except json.JSONDecodeError as e:raise SourceError('Expected public JSON; received another format (possibly an access page)') from e
    def page(self,url):
        # HTML is optional evidence. Respect robots.txt, including failure to establish policy.
        p=urlsplit(url);origin=f'{p.scheme}://{p.netloc}'
        if origin not in self.robots:
            try:
                body,_,_=self.get(origin+'/robots.txt',html=True,ttl=86400)
                rp=urllib.robotparser.RobotFileParser();rp.parse(body.splitlines());self.robots[origin]=rp
            except SourceError as e:
                if 'HTTP 404' in str(e):self.robots[origin]=True
                else:
                    self.robots[origin]=SourceError('Unable to establish robots policy: '+str(e));raise self.robots[origin] from e
        policy=self.robots[origin]
        if isinstance(policy,SourceError):raise policy
        if policy is not True and not policy.can_fetch('UAERoleFinder',url):raise SourceError('robots.txt disallows this page')
        return self.get(url,html=True)

    def tavily(self,payload):
        """Optional authenticated basic search. No generated answer or LLM call.
        Credentials stay local/in the Authorization header, never in URLs or public cache data.
        """
        import os,hashlib
        key=(os.environ.get('TAVILY_API_KEY') or self.store.setting('tavily_api_key','') or '').strip()
        if key and (len(key)>512 or '\r' in key or '\n' in key):raise SourceError('Invalid local search API key format')
        if not key:raise SourceError('Free search API setup required: add a Tavily Researcher API key in Search backend settings. No key was sent or guessed.')
        url='https://api.tavily.com/search';safe_url(url)
        body=json.dumps(payload,sort_keys=True).encode()
        cachekey=url+'#'+hashlib.sha256(body+hashlib.sha256(key.encode()).digest()).hexdigest()
        cached=self.store.cached(cachekey)
        if cached and (datetime.now(timezone.utc)-date_value(cached[1])).total_seconds()<self.ttl:return json.loads(cached[0]),cached[1],True
        if time.monotonic()>self.deadline:raise SourceError('Search time budget reached; continue collected links in another batch')
        with self.guard:
            month=datetime.now(timezone.utc).strftime('%Y-%m')
            usage=self.store.setting('tavily_local_usage',{'month':month,'requests':0})
            if usage.get('month')!=month:usage={'month':month,'requests':0}
            if usage['requests']>=500:raise SourceError('Local 500-request monthly search cap reached. No further API requests will be made this month.')
            if self.count>=self.limit:raise SourceError('Per-search request budget reached')
            self.count+=1;usage['requests']+=1;self.store.set_setting('tavily_local_usage',usage)
        # Do not forward an Authorization header through any redirect.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,*args,**kwargs):raise SourceError('Authenticated search endpoint redirected; credentials were not forwarded')
        req=urllib.request.Request(url,data=body,method='POST',headers={'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'application/json','User-Agent':'UAERoleFinder/3.0'})
        try:
            with urllib.request.build_opener(NoRedirect()).open(req,timeout=25) as response:
                raw=response.read(6*1024*1024+1)
                if len(raw)>6*1024*1024:raise SourceError('Search API response exceeds size limit')
            result=json.loads(raw)
        except urllib.error.HTTPError as e:raise SourceError(f'Search API HTTP {e.code}: check key, free quota and provider access. No paid upgrade or automatic retry was attempted.') from None
        except (OSError,urllib.error.URLError,json.JSONDecodeError):raise SourceError('Search API network, certificate or response error. TLS verification remains enabled.') from None
        self.store.cache(cachekey,json.dumps(result),200)
        return result,self.store.cached(cachekey)[1],False
