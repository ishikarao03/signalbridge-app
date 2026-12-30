from fastapi.testclient import TestClient
from app import app
import providers

def test_provider_sync(monkeypatch):
    client=TestClient(app)
    credentials={'email':'provider@example.com','password':'sample-password-123'}
    assert client.post('/api/register',json=credentials).status_code==200
    headers={'Authorization':'Bearer '+client.post('/api/login',json=credentials).json()['token']}
    client.put('/api/connections/google_calendar',headers=headers)
    monkeypatch.setattr(providers,'capture',lambda *args: iter([('entry-1','Synthetic calendar entry',{'starts':'2026-12-30','ends':'2026-12-31','all_day':True,'location':''})]))
    url='/api/sync/google_calendar'; payload={'token':'test-only'}
    assert client.post(url,json=payload,headers=headers).json()['captured']==1
    assert client.post(url,json=payload,headers=headers).json()['captured']==0
    client.delete('/api/connections/google_calendar',headers=headers)
    assert client.post(url,json=payload,headers=headers).status_code==409
