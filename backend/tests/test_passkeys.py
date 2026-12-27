import base64, hashlib, json, secrets, time
from pathlib import Path
import pytest, cbor2
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import hashes
from fastapi.testclient import TestClient
from sqlalchemy import select
from app.main import create_app
from app.core.config import Settings
from app.models import schema as m

def b64(x):return base64.urlsafe_b64encode(x).rstrip(b'=').decode()
class Authenticator:
 def __init__(self):self.key=ec.generate_private_key(ec.SECP256R1());self.id=secrets.token_bytes(32);self.counter=0
 def credential(self,options,registration=False,origin='https://localhost',rp='localhost',uv=True):
  client=json.dumps({'type':'webauthn.create' if registration else 'webauthn.get','challenge':options['challenge'],'origin':origin,'crossOrigin':False},separators=(',',':')).encode()
  flags=1|(4 if uv else 0)|(64 if registration else 0)
  data=hashlib.sha256(rp.encode()).digest()+bytes([flags])+self.counter.to_bytes(4,'big')
  response={'clientDataJSON':b64(client)}
  if registration:
   n=self.key.public_key().public_numbers();cose=cbor2.dumps({1:2,3:-7,-1:1,-2:n.x.to_bytes(32,'big'),-3:n.y.to_bytes(32,'big')})
   data+=b'\0'*16+len(self.id).to_bytes(2,'big')+self.id+cose
   response.update(attestationObject=b64(cbor2.dumps({'fmt':'none','attStmt':{},'authData':data})),transports=['internal'])
  else:response.update(authenticatorData=b64(data),signature=b64(self.key.sign(data+hashlib.sha256(client).digest(),ec.ECDSA(hashes.SHA256()))))
  return {'id':b64(self.id),'rawId':b64(self.id),'type':'public-key','response':response}
@pytest.fixture
def env(tmp_path):
 s=Settings('test','synthetic-test-secret-'*4,tmp_path/'database.db','https://localhost','localhost','synthetic-test-setup-'*4,int(time.time())+3600)
 a=create_app(s)
 with TestClient(a,base_url=s.origin) as c:yield c,a,s

def headers(c):return {'Origin':'https://localhost','X-CSRF-Token':c.get('/api/v1/auth/context').json()['csrf_token']}
def setup(c,s,auth):
 h=headers(c);o=c.post('/api/v1/auth/setup/options',headers=h,json={'token':s.setup_token}).json()
 r=c.post('/api/v1/auth/registration/verify',headers=h,json={'challenge_id':o['challenge_id'],'credential':auth.credential(o['publicKey'],True)})
 assert r.status_code==200,r.text
 return h

def test_setup_login_and_replay(env):
 c,a,s=env;key=Authenticator();setup(c,s,key)
 assert c.get('/api/v1/admin/overview').status_code==200
 assert c.get('/admin/setup').status_code==410
 assert c.post('/api/v1/auth/setup/options',headers=headers(c),json={'token':s.setup_token}).status_code==403
 c.post('/api/v1/auth/logout',headers=headers(c));assert c.get('/api/v1/admin/overview').status_code==401
 h=headers(c);o=c.post('/api/v1/auth/options',headers=h,json={'purpose':'login'}).json();key.counter=1
 payload={'challenge_id':o['challenge_id'],'credential':key.credential(o['publicKey'])}
 assert c.post('/api/v1/auth/verify',headers=h,json=payload).status_code==200
 assert c.get('/api/v1/admin/overview').status_code==200
 assert c.post('/api/v1/auth/verify',headers=headers(c),json=payload).status_code==400
@pytest.mark.parametrize('fault',['origin','rp','uv','signature','unknown','expired'])
def test_bad_authentication(env,fault):
 c,a,s=env;key=Authenticator();setup(c,s,key)
 c.post('/api/v1/auth/logout',headers=headers(c));h=headers(c)
 o=c.post('/api/v1/auth/options',headers=h,json={'purpose':'login'}).json();key.counter=1
 credential=key.credential(o['publicKey'],origin='https://wrong.example' if fault=='origin' else s.origin,rp='wrong.example' if fault=='rp' else s.rp_id,uv=fault!='uv')
 if fault=='signature':credential['response']['signature']=b64(b'bad-signature')
 if fault=='unknown':credential['id']=credential['rawId']=b64(secrets.token_bytes(32))
 if fault=='expired':
  with a.state.database.engine.begin() as conn:conn.execute(m.challenges.update().where(m.challenges.c.id==o['challenge_id']).values(expires_at=1))
 assert c.post('/api/v1/auth/verify',headers=h,json={'challenge_id':o['challenge_id'],'credential':credential}).status_code==400
 assert c.get('/api/v1/admin/overview').status_code==401
@pytest.mark.parametrize('path',['overview','records/users','records/orders','records/payments','records/settings','records/audit','passkeys','sessions'])
def test_admin_denied(env,path):assert env[0].get('/api/v1/admin/'+path).status_code==401

def test_csrf_sql_injection_and_order_ownership(env):
 c,a,s=env;h=headers(c)
 lead={'name':"Robert'); DROP TABLE users;--",'email':'demo@example.com','message':'<img src=x onerror=alert(1)> synthetic message'}
 assert c.post('/api/v1/leads',json=lead).status_code==403
 assert c.post('/api/v1/leads',headers=h,json=lead).status_code==201
 data={'name':'Demo','email':'demo@example.com','items':[{'code':'classic','quantity':2,'version':1}]}
 h['Idempotency-Key']='synthetic-idempotency-key'
 r=c.post('/api/v1/orders',headers=h,json=data);assert r.status_code==201,r.text
 assert r.json()['amount_minor']==9000
 assert c.post('/api/v1/orders',headers=h,json=data).json()['id']==r.json()['id']
 with TestClient(a,base_url=s.origin) as other:
  headers(other);assert other.get('/api/v1/orders/'+r.json()['id']).status_code==404
 with a.state.database.engine.begin() as conn:assert conn.execute(select(m.users.c.name)).first()[0]==lead['name']

def test_critical_operations_require_reauthentication(env):
 c,a,s=env;setup(c,s,Authenticator())
 assert c.post('/api/v1/admin/passkeys/options',headers=headers(c),json={'label':'Backup'}).status_code==403
 assert c.patch('/api/v1/admin/pricing/classic',headers=headers(c),json={'price_minor':5000,'active':True,'version':1}).status_code==403

def test_cookie_and_private_paths(env):
 c,a,s=env;r=c.get('/api/v1/auth/context');cookie=r.headers.get('set-cookie','')
 assert 'Secure' in cookie and 'HttpOnly' in cookie
 for path in ['/.env','/data/database.db','/openapi.json','/assets/../../.env']:
  assert c.get(path).status_code!=200
 assert c.get('/health').json()=={'status':'ok'}
 assert c.post('/api/v1/auth/options',content=b'x'*65537).status_code==413

def test_migration_backup_and_restart_preserve_data(env):
 c,a,s=env;h=headers(c)
 assert c.post('/api/v1/leads',headers=h,json={'name':'Migration test','email':'test@example.com','message':'Persistent synthetic message'}).status_code==201
 database=a.state.database
 backup_id,path=database.backup()
 import sqlite3
 with sqlite3.connect(path) as copy:
  assert copy.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
  assert copy.execute('SELECT count(*) FROM leads').fetchone()[0]==1
 database.initialize()
 with database.engine.begin() as conn:assert conn.execute(select(m.leads.c.name)).scalar_one()=='Migration test'

def test_session_revocation_and_role_check(env):
 c,a,s=env;setup(c,s,Authenticator())
 with a.state.database.engine.begin() as conn:conn.execute(m.admins.update().values(role='customer'))
 assert c.get('/api/v1/admin/overview').status_code==403
 with a.state.database.engine.begin() as conn:
  conn.execute(m.admins.update().values(role='owner'))
  conn.execute(m.sessions.update().where(m.sessions.c.kind=='admin').values(revoked=True))
 assert c.get('/api/v1/admin/overview').status_code==401

def test_expired_setup_and_origin_csrf(env):
 c,a,s=env;h=headers(c)
 h['Origin']='https://evil.example'
 assert c.post('/api/v1/auth/setup/options',headers=h,json={'token':s.setup_token}).status_code==403
 with a.state.database.engine.begin() as conn:conn.execute(m.bootstrap.update().values(expires_at=1))
 assert c.post('/api/v1/auth/setup/options',headers=headers(c),json={'token':s.setup_token}).status_code==403
