import json
import sqlite3
from pathlib import Path
from .models import Job, now

class Store:
    def __init__(self,path):
        self.path=str(path);Path(path).parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as c:
            c.executescript('''PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS states(id TEXT PRIMARY KEY, state TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS cache(url TEXT PRIMARY KEY, body TEXT, fetched TEXT, code INTEGER);
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);''')
    def connect(self):
        return sqlite3.connect(self.path,timeout=20)
    def setting(self,key,default=None):
        with self.connect() as c:r=c.execute('SELECT value FROM settings WHERE key=?',(key,)).fetchone()
        return json.loads(r[0]) if r else default
    def set_setting(self,key,value):
        with self.connect() as c:c.execute('INSERT OR REPLACE INTO settings VALUES(?,?)',(key,json.dumps(value)))
    def save_job(self,job):
        with self.connect() as c:
            old=c.execute('SELECT payload FROM jobs WHERE id=?',(job.id,)).fetchone()
            if old:job.first_discovered=json.loads(old[0])['first_discovered']
            c.execute('INSERT OR REPLACE INTO jobs VALUES(?,?)',(job.id,json.dumps(job.dict())))
    def jobs(self,ids=None):
        with self.connect() as c:
            rows=c.execute('SELECT payload FROM jobs').fetchall();states=dict(c.execute('SELECT id,state FROM states'))
        result=[]
        for row in rows:
            j=Job(**json.loads(row[0]));j.state=states.get(j.id,'')
            if ids is None or j.id in ids:result.append(j)
        return result
    def set_state(self,id,state):
        if state not in ('','saved','hidden','applied'):raise ValueError('Invalid job state')
        with self.connect() as c:c.execute('INSERT OR REPLACE INTO states VALUES(?,?)',(id,state))
    def cached(self,url):
        with self.connect() as c:r=c.execute('SELECT body,fetched,code FROM cache WHERE url=?',(url,)).fetchone()
        return r
    def cache(self,url,body,code):
        with self.connect() as c:c.execute('INSERT OR REPLACE INTO cache VALUES(?,?,?,?)',(url,body,now(),code))
