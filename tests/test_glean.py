from pathlib import Path
from urllib.parse import urlparse, parse_qs
import pytest
BACK='https://example-be.glean.com/tools/oauth/verify_code'
CLIENT={'client_id':'glean','client_secret':'secret'}

@pytest.fixture(autouse=True)
def settings(monkeypatch):
    for k,v in {'GLEAN_CLIENT_ID':'glean','GLEAN_CLIENT_SECRET':'secret','GLEAN_REDIRECT_URI':BACK}.items(): monkeypatch.setenv(k,v)

def sign_in(client,email,password='pilot-password-123'):
    return client.post('/oauth/authorize',data={'client_id':'glean','redirect_uri':BACK,'state':'s&1','email':email,'password':password},follow_redirects=False)
def tokens(client,email):
    query=parse_qs(urlparse(sign_in(client,email).headers['location']).query); assert query['state']==['s&1']
    grant={**CLIENT,'grant_type':'authorization_code','code':query['code'][0],'redirect_uri':BACK}
    r=client.post('/oauth/token',data=grant); assert r.status_code==200
    assert client.post('/oauth/token',data=grant).status_code==400
    return r.json()
def find(client,token,**params): return client.get('/api/glean/search',params=params,headers={'Authorization':'Bearer '+token})

def test_each_user_sees_only_their_items(account):
    a=account('glean-a@example.com'); b=account('glean-b@example.com')
    for c in (a,b): c.put('/api/connections/slack'); c.post('/api/sample/slack')
    t=tokens(a,'glean-a@example.com'); access=t['access_token']
    assert len(find(a,access,q='pilot').json()['results'])==1
    assert len(find(a,access,q='PILOT').json()['results'])==1
    assert find(a,access,q='%').json()['results']==[] and find(a,access,source='siri').json()['results']==[]
    assert find(a,access,source='bad').status_code==404
    # The Glean token is read-only, and an app session is not a Glean token.
    assert a.get('/api/events',headers={'Authorization':'Bearer '+access}).status_code==401
    assert a.get('/api/glean/search').status_code==401
    renewed=a.post('/oauth/token',data={'grant_type':'refresh_token','refresh_token':t['refresh_token']},auth=('glean','secret'))
    assert find(a,renewed.json()['access_token']).status_code==200
    a.delete('/api/glean/access'); assert find(a,access).status_code==401

def test_rejects_bad_sign_in(account):
    a=account('glean-c@example.com')
    assert sign_in(a,'glean-c@example.com','wrong-password').status_code==401
    assert a.get('/oauth/authorize',params={'client_id':'glean','redirect_uri':'https://evil.example'}).status_code==400
    assert a.post('/oauth/token',data={'client_id':'glean','client_secret':'no','grant_type':'authorization_code'}).status_code==401
    page=a.get('/oauth/authorize',params={'client_id':'glean','redirect_uri':BACK,'state':'"><script>'})
    assert '<script>' not in page.text and "'none'" in page.headers['content-security-policy']

def test_spec_matches_the_api():
    from app import app
    spec=(Path(__file__).parent.parent/'glean/openapi.yaml').read_text()
    assert '/api/glean/search:' in spec and '/api/glean/search' in app.openapi()['paths']
