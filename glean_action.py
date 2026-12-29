"""Glean action: per-user OAuth sign-in and one read-only search endpoint.

Each Glean user signs in with their own Signal Bridge account, so a search
only returns that person's items. These tokens work on no other endpoint.
"""
import os, time, hmac, base64, html, secrets, urllib.parse
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from core import db, user, bearer, tokenhash, check_password, valid

router=APIRouter()
ACCESS_SECONDS=3600; REFRESH_SECONDS=30*86400

def check_client(client_id,redirect_uri):
    expected,redirect=os.getenv('GLEAN_CLIENT_ID'),os.getenv('GLEAN_REDIRECT_URI')
    if not expected or not redirect or not os.getenv('GLEAN_CLIENT_SECRET'): raise HTTPException(503,'Glean is not set up on this server')
    if client_id!=expected or redirect_uri!=redirect: raise HTTPException(400,'Unknown client or redirect address')

def page(fields,error=''):
    hidden=''.join(f'<input type="hidden" name="{k}" value="{html.escape(v)}">' for k,v in fields.items())
    return HTMLResponse(f'''<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width,initial-scale=1"><title>Connect Glean</title>
<style>body{{font:16px system-ui;background:#edf3f7;color:#163047;max-width:420px;margin:auto;padding:24px}}form{{background:white;padding:18px;border-radius:12px}}label{{display:block;margin:12px 0}}input{{display:block;width:100%;box-sizing:border-box;padding:10px;margin-top:4px;border:1px solid #aabac8;border-radius:6px}}button{{padding:10px 16px;border:0;border-radius:6px;background:#174e65;color:white}}</style></head>
<body><h1>Connect Glean</h1><p>Glean will be able to read and search your captured items. It cannot change or delete anything.</p><p role="alert">{html.escape(error)}</p>
<form method="post" action="/oauth/authorize">{hidden}<label>Email<input name="email" type="email" required></label><label>Password<input name="password" type="password" required></label><button>Sign in and allow</button></form></body></html>''',
        status_code=401 if error else 200,headers={'Content-Security-Policy':"frame-ancestors 'none'",'Cache-Control':'no-store','Referrer-Policy':'no-referrer'})

async def form(request):
    return {k:v[0] for k,v in urllib.parse.parse_qs((await request.body()).decode(),keep_blank_values=True).items()}

@router.get('/oauth/authorize')
def authorize(client_id:str='',redirect_uri:str='',state:str='',response_type:str='code'):
    check_client(client_id,redirect_uri)
    if response_type!='code': raise HTTPException(400,'Only the authorization code flow is supported')
    return page({'client_id':client_id,'redirect_uri':redirect_uri,'state':state})

@router.post('/oauth/authorize')
async def approve(request:Request):
    x=await form(request); fields={k:x.get(k,'') for k in ('client_id','redirect_uri','state')}
    check_client(fields['client_id'],fields['redirect_uri'])
    uid=await run_in_threadpool(check_password,x.get('email',''),x.get('password',''))
    if uid is None: return page(fields,'The email or password is wrong.')
    code=secrets.token_urlsafe(32)
    with db() as c: c.execute('INSERT INTO oauth_codes VALUES (?,?,?)',(tokenhash(code),uid,int(time.time())+300))
    join='&' if '?' in fields['redirect_uri'] else '?'
    return RedirectResponse(fields['redirect_uri']+join+urllib.parse.urlencode({'code':code,'state':fields['state']}),303)

def client_login(request,x):
    """Accept the client secret in the form body or in a Basic header."""
    cid,secret=x.get('client_id',''),x.get('client_secret','')
    header=request.headers.get('authorization','')
    if header.startswith('Basic '):
        try: cid,_,secret=base64.b64decode(header[6:]).decode().partition(':')
        except ValueError: return False
        cid,secret=urllib.parse.unquote(cid),urllib.parse.unquote(secret)
    good_id,good_secret=os.getenv('GLEAN_CLIENT_ID',''),os.getenv('GLEAN_CLIENT_SECRET','')
    return bool(good_id and good_secret) and cid==good_id and hmac.compare_digest(secret.encode(),good_secret.encode())

@router.post('/oauth/token')
async def token(request:Request):
    x=await form(request); now=int(time.time())
    if not client_login(request,x): return JSONResponse({'error':'invalid_client'},401)
    kind=x.get('grant_type')
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM oauth_codes WHERE expires<?',(now,)); c.execute('DELETE FROM oauth_tokens WHERE expires<?',(now,))
        if kind=='authorization_code':
            key=tokenhash(x.get('code','')); r=c.execute('SELECT user_id FROM oauth_codes WHERE code=?',(key,)).fetchone()
            if x.get('redirect_uri')!=os.getenv('GLEAN_REDIRECT_URI'): r=None
            c.execute('DELETE FROM oauth_codes WHERE code=?',(key,))
        elif kind=='refresh_token':
            key=tokenhash(x.get('refresh_token','')); r=c.execute("SELECT user_id FROM oauth_tokens WHERE token=? AND kind='refresh'",(key,)).fetchone()
            c.execute("DELETE FROM oauth_tokens WHERE token=? AND kind='refresh'",(key,))
        else: return JSONResponse({'error':'unsupported_grant_type'},400)
        if r:
            access,refresh=secrets.token_urlsafe(32),secrets.token_urlsafe(32)
            c.execute("INSERT INTO oauth_tokens VALUES (?,?,'access',?)",(tokenhash(access),r[0],now+ACCESS_SECONDS))
            c.execute("INSERT INTO oauth_tokens VALUES (?,?,'refresh',?)",(tokenhash(refresh),r[0],now+REFRESH_SECONDS))
    if not r: return JSONResponse({'error':'invalid_grant'},400)
    return JSONResponse({'access_token':access,'refresh_token':refresh,'token_type':'Bearer','expires_in':ACCESS_SECONDS},headers={'Cache-Control':'no-store'})

def glean_user(authorization:str=Header(default='')):
    key=bearer(authorization)
    with db() as c: r=c.execute("SELECT user_id FROM oauth_tokens WHERE token=? AND kind='access' AND expires>?",(key,int(time.time()))).fetchone()
    if not r: raise HTTPException(401,'Glean access expired')
    return r[0]

@router.get('/api/glean/search')
def search(q:str=Query(default='',max_length=200),source:str='',limit:int=Query(default=20,ge=1,le=50),uid:int=Depends(glean_user)):
    if source: valid(source)
    like='%'+q.replace('\\','\\\\').replace('%','\\%').replace('_','\\_')+'%'
    with db() as c:
        rows=c.execute("SELECT id,source,body,received FROM events WHERE user_id=? AND body LIKE ? ESCAPE '\\' AND (?='' OR source=?) ORDER BY id DESC LIMIT ?",(uid,like,source,source,limit)).fetchall()
    return {'results':[dict(r) for r in rows]}

@router.delete('/api/glean/access')
def revoke(uid:int=Depends(user)):
    with db() as c:
        c.execute('DELETE FROM oauth_codes WHERE user_id=?',(uid,)); c.execute('DELETE FROM oauth_tokens WHERE user_id=?',(uid,))
    return {'message':'Glean access removed'}
