"""在随机独立 PostgreSQL 数据库验证充值、赠送和核销并发；不改业务库。"""
from concurrent.futures import ThreadPoolExecutor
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
from cloud_service.security import access_token, hash_password
from cloud_service.upstream import Upstream


def main():
    url=make_url(os.environ['CLOUD_DATABASE_URL'])
    assert url.drivername=='postgresql+psycopg'
    database='minimax_credit_test_'+uuid4().hex
    engine=create_engine(url,isolation_level='AUTOCOMMIT')
    created=False;app=None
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
            with app.state.sessions() as session:
                admin=User(id=str(uuid4()),name='test-admin',email='admin@example.com',role='admin',password_hash=hash_password('test-password'))
                member=User(id=str(uuid4()),name='test-user',email='user@example.com',role='user',password_hash=hash_password('test-password'))
                session.add_all([admin,member]);session.flush()
                session.add_all([Wallet(user_id=admin.id),Wallet(user_id=member.id)]);session.commit()
                admin_auth={'Authorization':'Bearer '+access_token(admin,config.jwt_secret)}
                user_auth={'Authorization':'Bearer '+access_token(member,config.jwt_secret)}
                member_id=member.id
            def post(path,payload,key):
                with TestClient(app) as client:
                    return client.post(path,headers={**admin_auth,'Idempotency-Key':key},json=payload)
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
            with TestClient(app) as client:
                order=client.post('/recharge-orders',headers={**user_auth,'Idempotency-Key':'pg-order-002'},json={'amount_yuan':1,'method':'wechat'}).json()
                results=parallel([(manual,{**payload,'payment_reference':'PG-MANUAL-002'},'pg-manual-002'),
                    (f"/admin/recharge-orders/{order['id']}/confirm",{'payment_reference':'PG-CONFIRM-002'},'pg-confirm-002'),
                    (gift,{'points':50,'reason':'并发额度校验'},'pg-gift-002')])
                assert sorted(r.status_code for r in results)==[200,409,409],[(r.status_code,r.text) for r in results]
                assert client.get('/wallet',headers=user_auth).json()=={'available':101,'reserved':0}
                assert len(client.get('/wallet/entries',headers=user_auth).json())==3
            print('PASS: PostgreSQL 8-way recharge retries + 8-way gift retries + mixed pool race; wallet=101; no duplicate/overissue')
    finally:
        if app:app.state.sessions.kw['bind'].dispose()
        if created:
            with engine.connect() as connection:
                connection.execute(text(f'DROP DATABASE "{database}" WITH (FORCE)'))
        engine.dispose()


if __name__=='__main__':main()
