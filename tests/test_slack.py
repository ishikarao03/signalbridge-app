import hashlib, hmac, json, time
from urllib.parse import urlparse, parse_qs
import pytest, slack_live

@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for k,v in {'SLACK_CLIENT_ID':'cid','SLACK_CLIENT_SECRET':'cs','SLACK_SIGNING_SECRET':'sign','PUBLIC_URL':'http://testserver'}.items(): monkeypatch.setenv(k,v)

def send(client,data,secret='sign',age=0):
    body=json.dumps(data).encode(); stamp=str(int(time.time())-age)
    signature='v0='+hmac.new(secret.encode(),f'v0:{stamp}:'.encode()+body,hashlib.sha256).hexdigest()
    return client.post('/api/slack/events',content=body,headers={'X-Slack-Request-Timestamp':stamp,'X-Slack-Signature':signature})
def message(team,ts,text='Hello',**extra):
    return {'type':'event_callback','team_id':team,'event':{'type':'message','channel':'C1','channel_type':'channel','ts':ts,'text':text,**extra}}
def link(client,monkeypatch,team):
    monkeypatch.setattr(slack_live,'exchange',lambda code:{'ok':True,'team':{'id':team}})
    state=parse_qs(urlparse(client.post('/api/slack/start').json()['url']).query)['state'][0]
    return client.get('/api/slack/callback',params={'state':state,'code':'x'},follow_redirects=False),state

def test_live_capture(account,monkeypatch):
    a=account('slack-a@example.com'); b=account('slack-b@example.com')
    assert link(a,monkeypatch,'T1')[0].headers['location']=='/?slack=linked'
    link(b,monkeypatch,'T2')
    assert a.get('/api/connections').json()[0]['live']
    for _ in range(2): assert send(a,message('T1','1.1')).status_code==200
    assert [(e['body'],e['mode']) for e in a.get('/api/events').json()]==[('Hello','live')]
    assert b.get('/api/events').json()==[]
    send(a,message('T1','1.2',channel_type='im')); send(a,message('T1','1.3',subtype='message_changed'))
    assert len(a.get('/api/events').json())==1
    a.delete('/api/connections/slack'); send(a,message('T1','1.4'))
    assert len(a.get('/api/events').json())==1

def test_polling_and_live_do_not_duplicate(account,monkeypatch):
    import providers
    a=account('slack-c@example.com'); link(a,monkeypatch,'T3'); send(a,message('T3','2.1'))
    monkeypatch.setattr(providers,'get',lambda *x:{'ok':True,'messages':[{'ts':'2.1','text':'Hello'}]})
    assert a.post('/api/sync/slack',json={'token':'t','target':'C1'}).json()['captured']==0

def test_rejects_bad_requests(account,monkeypatch):
    a=account('slack-d@example.com')
    assert send(a,message('T1','3.1'),secret='wrong').status_code==401
    assert send(a,message('T1','3.1'),age=600).status_code==401
    assert send(a,{'type':'url_verification','challenge':'abc'}).json()=={'challenge':'abc'}
    _,state=link(a,monkeypatch,'T4')
    assert a.get('/api/slack/callback',params={'state':state,'code':'x'}).status_code==400
    other=account('slack-e@example.com')
    state=parse_qs(urlparse(a.post('/api/slack/start').json()['url']).query)['state'][0]
    assert other.get('/api/slack/callback',params={'state':state,'code':'x'}).status_code==400
