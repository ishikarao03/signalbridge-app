import secrets, time
from fastapi import FastAPI, HTTPException, Header, Depends
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
import slack_live, glean_action, calendar_events
from core import ROOT, SOURCES, STORAGE, Event, db, lock, digest, tokenhash, check_password, user, valid, is_connected, store, provider_event

app=FastAPI(title='SignalBridge')
app.include_router(slack_live.router)
app.include_router(glean_action.router)
app.include_router(calendar_events.router)
# Only Signal Bridge itself and Microsoft Teams may show the app in a frame.
FRAMES="frame-ancestors 'self' https://teams.microsoft.com https://*.teams.microsoft.com https://*.cloud.microsoft https://*.microsoft365.com https://*.office.com"
@app.middleware('http')
async def frame_policy(request,call_next):
    response=await call_next(request)
    response.headers.setdefault('Content-Security-Policy',FRAMES)
    return response
class Credentials(BaseModel):
    email:str=Field(min_length=3,max_length=254)
    password:str=Field(min_length=10,max_length=128)
@app.post('/api/register')
def register(x:Credentials):
    salt=secrets.token_hex(16)
    with db() as c:
        lock(c)
        if c.execute('SELECT count(*) FROM users').fetchone()[0]>=100: raise HTTPException(409,'Pilot capacity reached')
        added=c.execute('INSERT INTO users(email,password) VALUES (?,?) ON CONFLICT DO NOTHING',(x.email.strip().lower(),salt+':'+digest(x.password,salt))).rowcount
        if not added: raise HTTPException(409,'Account already exists')
    return {'message':'Your workspace is ready'}
@app.post('/api/login')
def login(x:Credentials):
    uid=check_password(x.email,x.password)
    if uid is None: raise HTTPException(401,'Invalid credentials')
    t=secrets.token_urlsafe(32)
    now=int(time.time())
    with db() as c:
        c.execute('DELETE FROM sessions WHERE expires<?',(now,))
        c.execute('INSERT INTO sessions VALUES (?,?,?)',(tokenhash(t),uid,now+86400))
    return {'token':t}
@app.get('/api/connections')
def connections(uid:int=Depends(user)):
    with db() as c:
        active={r[0] for r in c.execute('SELECT source FROM connections WHERE user_id=?',(uid,))}
        linked=c.execute('SELECT 1 FROM slack_links WHERE user_id=?',(uid,)).fetchone() is not None
    return [{'source':s,'connected':s in active,'live':s=='slack' and linked,'live_available':s=='slack' and slack_live.available()} for s in SOURCES]
@app.put('/api/connections/{source}')
def connect(source:str,uid:int=Depends(user)):
    valid(source); secret=secrets.token_urlsafe(32)
    with db() as c: c.execute('INSERT INTO connections VALUES (?,?,?) ON CONFLICT(user_id,source) DO UPDATE SET secret=excluded.secret',(uid,source,tokenhash(secret)))
    return {'ingest_key':secret,'message':'Signal channel opened; configure an authorized relay'}
@app.delete('/api/connections/{source}')
def disconnect(source:str,uid:int=Depends(user)):
    valid(source)
    with db() as c:
        c.execute('DELETE FROM connections WHERE user_id=? AND source=?',(uid,source))
        if source=='slack': c.execute('DELETE FROM slack_links WHERE user_id=?',(uid,))
    return {'message':'Signal channel closed'}
@app.post('/api/ingest/{source}')
def ingest(source:str,event:Event,x_signal_key:str=Header(default='')):
    valid(source)
    with db() as c:
        lock(c)
        r=c.execute('SELECT user_id FROM connections WHERE source=? AND secret=?',(source,tokenhash(x_signal_key))).fetchone()
        if not r: raise HTTPException(403,'Channel key rejected')
        return store(c,r[0],source,event,'relay')
@app.post('/api/sample/{source}')
def sample(source:str,uid:int=Depends(user)):
    valid(source)
    with db() as c:
        lock(c)
        if not is_connected(c,uid,source): raise HTTPException(409,'Connect channel first')
        return store(c,uid,source,Event(external_id=secrets.token_hex(12),body=f'Synthetic {source} update: pilot workspace check-in'),'sample')
@app.get('/api/events')
def events(uid:int=Depends(user)):
    with db() as c: return [dict(r) for r in c.execute('SELECT id,source,body,mode,received FROM events WHERE user_id=? AND starts IS NULL ORDER BY id DESC LIMIT 100',(uid,))]
class ProviderRequest(BaseModel):
    token: str = Field(min_length=1,max_length=10000)
    target: str = Field(default='',max_length=500)

@app.post('/api/sync/{source}')
def sync(source:str, payload:ProviderRequest, uid:int=Depends(user)):
    from providers import capture, calendar_window, URLS, MAX_CALENDAR
    if source not in URLS and source!='apple_mail': raise HTTPException(400,'Use the authorized voice relay')
    with db() as c:
        if not is_connected(c,uid,source): raise HTTPException(409,'Enable channel first')
    try:
        window=calendar_window(); rows=list(capture(source,payload.token,payload.target))
    except Exception:
        raise HTTPException(502,'Provider request failed; verify credentials and permissions')
    with db() as c:
        lock(c)
        if not is_connected(c,uid,source): raise HTTPException(409,'Channel closed')
        if source in calendar_events.CALENDARS: count=calendar_events.save_synced(c,uid,source,rows,window,len(rows)<MAX_CALENDAR)
        else: count=sum(store(c,uid,source,provider_event(i,b),'provider')['captured'] for i,b in rows if b)
    return {'captured':count}

@app.get('/api/health')
def health():
    """Shows whether data is kept: postgres and sqlite are, temporary is not."""
    with db() as c: c.execute('SELECT 1')
    return {'status':'ok','storage':STORAGE}

app.mount('/',StaticFiles(directory=ROOT/'static',html=True),name='ui')
