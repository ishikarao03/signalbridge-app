import core

def test_health(account):
    r=account('health@example.com').get('/api/health')
    assert r.json()=={'status':'ok','storage':'postgres' if core.POSTGRES else 'sqlite'}

def test_accounts(account):
    a=account('store@example.com')
    assert a.post('/api/register',json={'email':'STORE@example.com','password':'pilot-password-123'}).status_code==409
    core.create_tables()  # A restart keeps everything.
    assert a.get('/api/connections').status_code==200
    first=a.put('/api/connections/siri').json()['ingest_key']; second=a.put('/api/connections/siri').json()['ingest_key']
    def send(key): return a.post('/api/ingest/siri',json={'external_id':'1','body':'100% done? yes\0'},headers={'X-Signal-Key':key})
    assert send(first).status_code==403 and send(second).status_code==200
    [e]=a.get('/api/events').json(); assert e['body'].rstrip('\0')=='100% done? yes' and len(e['received'])==19
