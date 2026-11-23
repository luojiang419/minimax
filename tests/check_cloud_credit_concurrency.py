"""在随机独立 PostgreSQL 数据库验证充值、赠送和核销并发；不改业务库。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, nullcontext
from dataclasses import replace
from pathlib import Path
import os
import tempfile
from threading import Barrier
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from cloud_service.app import create_app
from cloud_service.config import Config
from cloud_service.db import User, Wallet
from cloud_service.security import access_token, hash_password, password_vault
from cloud_service.upstream import Upstream


def main():
    url=make_url(os.environ['CLOUD_DATABASE_URL'])
    assert url.drivername=='postgresql+psycopg'
    database='minimax_credit_test_'+uuid4().hex
    engine=create_engine(url,isolation_level='AUTOCOMMIT')
    created=False;app=None;clients=ExitStack()
    try:
        with engine.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{database}"'))
        created=True
        with tempfile.TemporaryDirectory() as directory:
            config=replace(Config.from_env(),database_url=url.set(database=database).render_as_string(hide_password=False),
                production=False,object_dir=Path(directory),jwt_secret='test-secret-'*5,admin_totp_secret='',
                upstream_mode='mock',balance_mode='mock',upstream_key='',max_recharge_yuan=3419)
            upstream=Upstream('','mock',25)
            app=create_app(config,upstream)
            shared_client=clients.enter_context(TestClient(app))
            with app.state.sessions() as session:
                admin=User(id=str(uuid4()),name='test-admin',email='admin@example.com',role='admin',password_hash=hash_password('test-password'))
                member=User(id=str(uuid4()),name='test-user',email='user@example.com',role='user',password_hash=hash_password('test-password'),
                            managed_account=True,password_ciphertext=password_vault(config).encrypt(b'test-password').decode())
                session.add_all([admin,member]);session.flush()
                session.add_all([Wallet(user_id=admin.id),Wallet(user_id=member.id)]);session.commit()
                admin_auth={'Authorization':'Bearer '+access_token(admin,config.jwt_secret)}
                user_auth={'Authorization':'Bearer '+access_token(member,config.jwt_secret)}
                member_id=member.id
            def post(path,payload,key):
                return shared_client.post(path,headers={**admin_auth,'Idempotency-Key':key},json=payload)
            def parallel(calls):
                barrier=Barrier(len(calls))
                def run(call):
                    barrier.wait(timeout=20)
                    return post(*call)
                with ThreadPoolExecutor(max_workers=len(calls)) as pool:
                    return list(pool.map(run,calls))
            manual=f'/admin/users/{member_id}/recharge'
            gift=f'/admin/users/{member_id}/gift-points'
            payload={'amount_yuan':1,'method':'wechat','payment_reference':'PG-MANUAL-001'}
            results=parallel([(manual,payload,'pg-manual-001')]*8)
            assert all(r.status_code==200 for r in results),[(r.status_code,r.text) for r in results]
            assert len({r.json()['id'] for r in results})==1
            upstream.mock_points=50
            results=parallel([(gift,{'points':1,'reason':'并发测试'},'pg-gift-001')]*8)
            assert all(r.status_code==200 for r in results),[(r.status_code,r.text) for r in results]
            upstream.mock_points=55
            with nullcontext(shared_client) as client:
                order=client.post('/recharge-orders',headers={**user_auth,'Idempotency-Key':'pg-order-002'},json={'amount_yuan':1,'method':'wechat'}).json()
                results=parallel([(manual,{**payload,'payment_reference':'PG-MANUAL-002'},'pg-manual-002'),
                    (f"/admin/recharge-orders/{order['id']}/confirm",{'payment_reference':'PG-CONFIRM-002'},'pg-confirm-002'),
                    (gift,{'points':50,'reason':'并发额度校验'},'pg-gift-002')])
                assert sorted(r.status_code for r in results)==[200,409,409],[(r.status_code,r.text) for r in results]
                assert client.get('/wallet',headers=user_auth).json()=={'available':101,'reserved':0}
                assert len(client.get('/wallet/entries',headers=user_auth).json())==4
                upstream.mock_points=10000
                def declare(_):
                    return client.post('/recharge-orders',headers={**user_auth,'Idempotency-Key':'pg-provisional-retry'},
                                       json={'amount_yuan':1,'method':'alipay'})
                with ThreadPoolExecutor(max_workers=8) as pool:
                    declared=list(pool.map(declare,range(8)))
                assert all(r.status_code==200 for r in declared),[(r.status_code,r.text) for r in declared]
                assert len({r.json()['id'] for r in declared})==1
                assert client.get('/wallet',headers=user_auth).json()['available']==151
                provisional=declared[0].json()['id']
                results=parallel([(f'/admin/recharge-orders/{provisional}/confirm',{},'pg-confirm-race'),
                                  (f'/admin/recharge-orders/{provisional}/mark-unpaid',{},'pg-revoke-race')])
                assert sorted(r.status_code for r in results)==[200,409],[(r.status_code,r.text) for r in results]
                winner=next(r.json()['status'] for r in results if r.status_code==200)
                expected=151 if winner=='confirmed' else 101
                assert client.get('/wallet',headers=user_auth).json()['available']==expected
                if winner=='unpaid':
                    results=parallel([(f'/admin/recharge-orders/{provisional}/mark-unpaid',{},'pg-revoke-repeat')]*8)
                    assert all(r.status_code==200 for r in results)
                    assert client.get('/wallet',headers=user_auth).json()['available']==101
                # 密码重置与刷新同时到达时，不能留下仍有效的旧会话。
                refresh=client.post('/auth/login',json={'username':'test-user','password':'test-password'}).json()['refresh_token']
                barrier=Barrier(2)
                def reset():
                    barrier.wait(timeout=20)
                    return client.post(f'/admin/users/{member_id}/reset-password',headers=admin_auth,
                        json={'reason':'并发会话校验','new_password':'new-test-password'})
                def rotate():
                    barrier.wait(timeout=20)
                    return client.post('/auth/refresh',json={'refresh_token':refresh})
                with ThreadPoolExecutor(max_workers=2) as pool:
                    a,b=pool.submit(reset),pool.submit(rotate)
                    reset_result,refresh_result=a.result(),b.result()
                assert reset_result.status_code==200,reset_result.text
                assert refresh_result.status_code in {200,401},refresh_result.text
                if refresh_result.status_code==200:
                    stale={'Authorization':'Bearer '+refresh_result.json()['access_token']}
                    assert client.get('/wallet',headers=stale).status_code==401
                    assert client.post('/auth/refresh',json={'refresh_token':refresh_result.json()['refresh_token']}).status_code==401
                assert client.get('/wallet',headers=user_auth).status_code==401
                assert client.post('/auth/login',json={'username':'test-user','password':'new-test-password'}).status_code==200
            print('PASS: PostgreSQL 8-way recharge/gift/provisional retries, pool race and confirm/revoke race; no duplicate/overissue')
            print('PASS: PostgreSQL password reset/refresh race invalidates all previous sessions')
    finally:
        clients.close()
        if app:app.state.sessions.kw['bind'].dispose()
        if created:
            with engine.connect() as connection:
                connection.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
        engine.dispose()


if __name__=='__main__':main()
