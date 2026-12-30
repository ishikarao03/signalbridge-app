"""Real-time Slack capture: OAuth to link a workspace, then signed webhooks.

Only public channels that the app has been added to are captured. The access
token that Slack returns is not needed for webhooks, so it is discarded.
"""
import os, json, time, hmac, hashlib, secrets, urllib.request, urllib.parse
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, RedirectResponse
from core import db, lock, user, tokenhash, public_url, is_connected, store, provider_event

router=APIRouter()
COOKIE='sb_slack_state'

def setting(name):
    value=os.getenv(name)
    if not value: raise HTTPException(503,'Slack is not set up on this server')
    return value

def available(): return all(os.getenv(n) for n in ('SLACK_CLIENT_ID','SLACK_CLIENT_SECRET','SLACK_SIGNING_SECRET'))
def callback_url(): return public_url()+'/api/slack/callback'

@router.post('/api/slack/start')
def start(uid:int=Depends(user)):
    state=secrets.token_urlsafe(32)
    query=urllib.parse.urlencode({'client_id':setting('SLACK_CLIENT_ID'),'scope':'channels:history','state':state,'redirect_uri':callback_url()})
    with db() as c: c.execute('INSERT INTO slack_states VALUES (?,?,?)',(tokenhash(state),uid,int(time.time())+600))
    r=JSONResponse({'url':'https://slack.com/oauth/v2/authorize?'+query})
    # The cookie ties the approval to the browser that started it.
    r.set_cookie(COOKIE,state,max_age=600,httponly=True,samesite='lax',secure=public_url().startswith('https'),path='/api/slack')
    return r

def exchange(code):
    data=urllib.parse.urlencode({'client_id':setting('SLACK_CLIENT_ID'),'client_secret':setting('SLACK_CLIENT_SECRET'),'code':code,'redirect_uri':callback_url()}).encode()
    with urllib.request.urlopen('https://slack.com/api/oauth.v2.access',data=data,timeout=15) as response: return json.load(response)

@router.get('/api/slack/callback')
def callback(request:Request,state:str='',code:str=''):
    cookie=request.cookies.get(COOKIE,'')
    if not state or not hmac.compare_digest(cookie.encode(),state.encode()): raise HTTPException(400,'Slack sign-in did not start in this browser')
    with db() as c:
        lock(c)
        r=c.execute('SELECT user_id,expires FROM slack_states WHERE state=?',(tokenhash(state),)).fetchone()
        c.execute('DELETE FROM slack_states WHERE state=? OR expires<?',(tokenhash(state),int(time.time())))
    if not r or r['expires']<time.time(): raise HTTPException(400,'Slack sign-in expired; start again')
    if not code: return RedirectResponse('/?slack=cancelled',303)
    try: result=exchange(code)
    except OSError: raise HTTPException(502,'Slack could not be reached')
    team=(result.get('team') or {}).get('id')
    if not result.get('ok') or not team: raise HTTPException(502,'Slack rejected the sign-in')
    with db() as c:
        c.execute('INSERT INTO slack_links VALUES (?,?) ON CONFLICT(user_id) DO UPDATE SET team_id=excluded.team_id',(r['user_id'],team))
        c.execute("INSERT INTO connections VALUES (?,'slack',?) ON CONFLICT DO NOTHING",(r['user_id'],tokenhash(secrets.token_urlsafe(32))))
    done=RedirectResponse('/?slack=linked',303); done.delete_cookie(COOKIE,path='/api/slack')
    return done

def verify(body,timestamp,signature):
    secret=setting('SLACK_SIGNING_SECRET')
    if not timestamp.isdecimal() or abs(time.time()-int(timestamp))>300: raise HTTPException(401,'Stale Slack request')
    expected='v0='+hmac.new(secret.encode(),b'v0:'+timestamp.encode()+b':'+body,hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected.encode(),signature.encode()): raise HTTPException(401,'Slack signature rejected')

def save(team,event):
    # Skip private chats, edits, deletions and join notices.
    if event.get('type')!='message' or event.get('channel_type')!='channel' or event.get('subtype') not in (None,'thread_broadcast','file_share'): return
    text=event.get('text')
    if not text: return
    item=provider_event(event['channel']+':'+event['ts'],text)
    with db() as c:
        lock(c)
        for r in c.execute('SELECT user_id FROM slack_links WHERE team_id=?',(team,)).fetchall():
            if is_connected(c,r[0],'slack'): store(c,r[0],'slack',item,'live')

@router.post('/api/slack/events')
async def events(request:Request):
    body=await request.body()
    verify(body,request.headers.get('x-slack-request-timestamp',''),request.headers.get('x-slack-signature',''))
    data=json.loads(body)
    if data.get('type')=='url_verification': return {'challenge':data.get('challenge')}
    if data.get('type')=='event_callback': await run_in_threadpool(save,data.get('team_id'),data.get('event') or {})
    return {'ok':True}
