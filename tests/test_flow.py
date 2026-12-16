import os,tempfile
os.environ['SIGNAL_DB']=tempfile.mktemp(suffix='.db')
from fastapi.testclient import TestClient
from app import app,SOURCES
client=TestClient(app)
def test_flow():
    def account(email):
        data={'email':email,'password':'pilot-password-123'}
        assert client.post('/api/register',json=data).status_code==200
        return {'Authorization':'Bearer '+client.post('/api/login',json=data).json()['token']}
    a=account('one@example.com'); b=account('two@example.com')
    for source in SOURCES:
        key=client.put('/api/connections/'+source,headers=a).json()['ingest_key']
        event={'external_id':'unique','body':'Relay verification'}
        url='/api/ingest/'+source
        assert client.post(url,json=event,headers={'X-Signal-Key':key}).json()['captured']
        assert not client.post(url,json=event,headers={'X-Signal-Key':key}).json()['captured']
        assert client.post('/api/sample/'+source,headers=a).status_code==200
        client.delete('/api/connections/'+source,headers=a)
        assert client.post(url,json=event,headers={'X-Signal-Key':key}).status_code==403
    assert len(client.get('/api/events',headers=a).json())==16
    assert client.get('/api/events',headers=b).json()==[]
    assert client.get('/api/events').status_code==401
