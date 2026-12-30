import os, sys, tempfile
from pathlib import Path
# Tests never touch the real database, whichever file runs first.
# To test on Postgres, set TEST_DATABASE_URL to an empty throwaway database.
for name in ('DATABASE_URL','POSTGRES_URL'): os.environ.pop(name,None)
if os.getenv('TEST_DATABASE_URL'): os.environ['DATABASE_URL']=os.environ['TEST_DATABASE_URL']
os.environ['SIGNAL_DB']=os.path.join(tempfile.mkdtemp(),'test.db')
sys.path.insert(0,str(Path(__file__).parent.parent))
import pytest
from fastapi.testclient import TestClient

@pytest.fixture
def account():
    from app import app
    def make(email):
        client=TestClient(app); data={'email':email,'password':'pilot-password-123'}
        assert client.post('/api/register',json=data).status_code==200
        client.headers['Authorization']='Bearer '+client.post('/api/login',json=data).json()['token']
        return client
    return make
