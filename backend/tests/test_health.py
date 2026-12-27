import pytest
from app.core.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient
import time
@pytest.fixture
def client(tmp_path):
 s=Settings('test','synthetic-health-secret-'*4,tmp_path/'database.db','https://localhost','localhost','synthetic-health-setup-'*4,int(time.time())+3600)
 with TestClient(create_app(s),base_url=s.origin) as c:yield c

def test_health(client):
 assert client.get('/health').status_code==200
 assert client.get('/health/live').json()=={'status':'alive'}

def test_invalid_host(client):assert client.get('/health/live',headers={'Host':'evil.example'}).status_code==400

def test_safe_validation(client):
 c=client.get('/api/v1/auth/context').json()
 r=client.post('/api/v1/auth/setup/options',headers={'Origin':'https://localhost','X-CSRF-Token':c['csrf_token']},json={'token':'x','extra':'synthetic-sensitive-value'})
 assert r.status_code==422
 assert 'synthetic-sensitive-value' not in r.text
