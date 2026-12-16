import os, sqlite3, secrets, hashlib, hmac, json
from contextlib import contextmanager
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pathlib import Path

ROOT=Path(__file__).parent
# Vercel's filesystem is read-only except /tmp (ephemeral, per instance).
DB=os.getenv('SIGNAL_DB','/tmp/signals.db' if os.getenv('VERCEL') else str(ROOT/'signals.db'))
SOURCES=['slack','teams','outlook_mail','apple_mail','siri','android_voice','google_calendar','outlook_calendar']
app=FastAPI(title='SignalBridge')
@contextmanager
def db():
    c=sqlite3.connect(DB,timeout=15); c.row_factory=sqlite3.Row
    c.execute('PRAGMA foreign_keys=ON')
    try:
        with c: yield c
    finally: c.close()
with db() as c:
    c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT);
    CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,user_id INTEGER REFERENCES users(id),expires INTEGER);
    CREATE TABLE IF NOT EXISTS connections(user_id INTEGER REFERENCES users(id),source TEXT,secret TEXT,PRIMARY KEY(user_id,source));
    CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,user_id INTEGER REFERENCES users(id),source TEXT,external_id TEXT,body TEXT,mode TEXT,received TEXT DEFAULT CURRENT_TIMESTAMP,UNIQUE(user_id,source,external_id));''')
class Credentials(BaseModel):
    email:str=Field(min_length=3,max_length=254)
    password:str=Field(min_length=10,max_length=128)
class Event(BaseModel):
    external_id:str=Field(min_length=1,max_length=200)
    body:str=Field(min_length=1,max_length=20000)
def digest(password,salt): return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),600000).hex()
def tokenhash(token): return hashlib.sha256(token.encode()).hexdigest()
def user(authorization:str=Header(default='')):
    if not authorization.startswith('Bearer '): raise HTTPException(401,'Sign in required')
    with db() as c:
        r=c.execute("SELECT user_id FROM sessions WHERE token=? AND expires>strftime('%s','now')",(tokenhash(authorization[7:]),)).fetchone()
    if not r: raise HTTPException(401,'Session expired')
    return r[0]
@app.post('/api/register')
def register(x:Credentials):
    salt=secrets.token_hex(16)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if c.execute('SELECT count(*) FROM users').fetchone()[0]>=100: raise HTTPException(409,'Pilot capacity reached')
        try: c.execute('INSERT INTO users(email,password) VALUES (?,?)',(x.email.strip().lower(),salt+':'+digest(x.password,salt)))
        except sqlite3.IntegrityError: raise HTTPException(409,'Account already exists')
    return {'message':'Your workspace is ready'}
@app.post('/api/login')
def login(x:Credentials):
    with db() as c:
        r=c.execute('SELECT * FROM users WHERE email=?',(x.email.strip().lower(),)).fetchone()
        if not r: raise HTTPException(401,'Invalid credentials')
        salt,expected=r['password'].split(':')
        if not hmac.compare_digest(digest(x.password,salt),expected): raise HTTPException(401,'Invalid credentials')
        t=secrets.token_urlsafe(32)
        c.execute("INSERT INTO sessions VALUES (?,?,strftime('%s','now')+86400)",(tokenhash(t),r['id']))
    return {'token':t}
def valid(source):
    if source not in SOURCES: raise HTTPException(404,'Unknown signal')
@app.get('/api/connections')
def connections(uid:int=Depends(user)):
    with db() as c: active={r[0] for r in c.execute('SELECT source FROM connections WHERE user_id=?',(uid,))}
    return [{'source':s,'connected':s in active} for s in SOURCES]
@app.put('/api/connections/{source}')
def connect(source:str,uid:int=Depends(user)):
    valid(source); secret=secrets.token_urlsafe(32)
    with db() as c: c.execute('INSERT OR REPLACE INTO connections VALUES (?,?,?)',(uid,source,tokenhash(secret)))
    return {'ingest_key':secret,'message':'Signal channel opened; configure an authorized relay'}
@app.delete('/api/connections/{source}')
def disconnect(source:str,uid:int=Depends(user)):
    valid(source)
    with db() as c: c.execute('DELETE FROM connections WHERE user_id=? AND source=?',(uid,source))
    return {'message':'Signal channel closed'}
def store(c,uid,source,event,mode):
    r=c.execute('INSERT OR IGNORE INTO events(user_id,source,external_id,body,mode) VALUES (?,?,?,?,?)',(uid,source,event.external_id,event.body,mode))
    return {'captured':r.rowcount==1}
@app.post('/api/ingest/{source}')
def ingest(source:str,event:Event,x_signal_key:str=Header(default='')):
    valid(source)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        r=c.execute('SELECT user_id FROM connections WHERE source=? AND secret=?',(source,tokenhash(x_signal_key))).fetchone()
        if not r: raise HTTPException(403,'Channel key rejected')
        return store(c,r[0],source,event,'relay')
@app.post('/api/sample/{source}')
def sample(source:str,uid:int=Depends(user)):
    valid(source)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM connections WHERE user_id=? AND source=?',(uid,source)).fetchone(): raise HTTPException(409,'Connect channel first')
        return store(c,uid,source,Event(external_id=secrets.token_hex(12),body=f'Synthetic {source} update: pilot workspace check-in'),'sample')
@app.get('/api/events')
def events(uid:int=Depends(user)):
    with db() as c: return [dict(r) for r in c.execute('SELECT id,source,body,mode,received FROM events WHERE user_id=? ORDER BY id DESC LIMIT 100',(uid,))]
class ProviderRequest(BaseModel):
    token: str = Field(min_length=1,max_length=10000)
    target: str = Field(default='',max_length=500)

@app.post('/api/sync/{source}')
def sync(source:str, payload:ProviderRequest, uid:int=Depends(user)):
    from providers import capture, URLS
    if source not in URLS and source!='apple_mail': raise HTTPException(400,'Use the authorized voice relay')
    with db() as c:
        if not c.execute('SELECT 1 FROM connections WHERE user_id=? AND source=?',(uid,source)).fetchone(): raise HTTPException(409,'Enable channel first')
    try:
        rows=list(capture(source,payload.token,payload.target))
    except Exception:
        raise HTTPException(502,'Provider request failed; verify credentials and permissions')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        if not c.execute('SELECT 1 FROM connections WHERE user_id=? AND source=?',(uid,source)).fetchone(): raise HTTPException(409,'Channel closed')
        count=sum(store(c,uid,source,Event(external_id=hashlib.sha256(i.encode()).hexdigest(),body=b[:20000]),'provider')['captured'] for i,b in rows if b)
    return {'captured':count}

app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='ui')
