"""新账号管理、旧账号隔离、会话撤销和用户视频审核。"""
from datetime import timedelta
import json
import unittest
from unittest.mock import patch
from uuid import uuid4
import jwt

from sqlalchemy import create_engine, inspect, text
from cloud_service.db import Audit, CloudJob, User, Wallet, make_session_factory, utcnow
from cloud_service.security import password_vault
from starlette.websockets import WebSocketDisconnect
from tests import test_cloud_service as service_tests


class AccountManagementTest(unittest.TestCase):
    setUp=service_tests.CloudServiceTest.setUp
    tearDown=service_tests.CloudServiceTest.tearDown
    _login=service_tests.CloudServiceTest._login

    def member_id(self):
        return self.client.get('/me',headers=self.user).json()['id']

    def action(self,name,body=None,auth=None):
        return self.client.post(f'/admin/users/{self.member_id()}/{name}',headers=auth or self.admin,json=body or {'reason':'测试操作'})

    def test_generated_count_includes_only_successful_videos_for_each_user(self):
        legacy=self.member_id()
        other=self.client.post('/auth/register',json={'username':'计数新用户','email':'count@example.com','password':'1234'}).json()['user']['id']
        empty=self.client.post('/auth/register',json={'username':'暂无视频','email':'empty@example.com','password':'1234'}).json()['user']['id']
        with self.app.state.sessions() as session:
            session.get(User,legacy).managed_account=False
            for owner,statuses in [(legacy,['succeeded','succeeded','failed','cancelled','queued','running','needs_review']),
                                   (other,['succeeded','failed'])]:
                for status in statuses:
                    session.add(CloudJob(id=str(uuid4()),user_id=owner,request_key=str(uuid4()),payload_ref='count.json',
                        resolution='480P',ratio='16:9',duration=4,quoted_points=40,status=status))
            session.commit()
        self.assertEqual(self.client.get('/admin/users',headers=self.user).status_code,403)
        rows=self.client.get('/admin/users',headers=self.admin).json()
        self.assertEqual(rows['total'],3)
        self.assertEqual({row['id']:row['generated_count'] for row in rows['items']},{legacy:2,other:1,empty:0})
        paged=[]
        for offset in range(3):
            page=self.client.get(f'/admin/users?offset={offset}&limit=1',headers=self.admin).json()
            self.assertEqual(page['total'],3)
            paged.extend(page['items'])
        self.assertEqual([(row['id'],row['generated_count']) for row in paged],
                         [(row['id'],row['generated_count']) for row in rows['items']])
        filtered=self.client.get('/admin/users?q=count@example.com',headers=self.admin).json()
        self.assertEqual([(row['id'],row['generated_count']) for row in filtered['items']],[(other,1)])
        self.assertEqual(self.client.get('/admin/users?q=does-not-exist',headers=self.admin).json(),{'total':0,'items':[]})

    def test_new_password_is_encrypted_and_only_explicit_admin_view_returns_it(self):
        user_id=self.member_id()
        with self.app.state.sessions() as session:
            member=session.get(User,user_id)
            self.assertTrue(member.managed_account)
            self.assertNotEqual(member.password_ciphertext,'1234')
            self.assertEqual(password_vault(self.app.state.config).decrypt(member.password_ciphertext.encode()).decode(),'1234')
        info=self.client.get('/admin/users',headers=self.admin).json()['items'][0]
        self.assertTrue(info['password_available'])
        self.assertNotIn('password',info)
        self.assertNotIn('password_ciphertext',info)
        self.assertEqual(self.action('credentials',auth=self.user).status_code,403)
        response=self.action('credentials')
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(response.json()['password'],'1234')
        with self.app.state.sessions() as session:
            audit=session.query(Audit).filter_by(action='view_user_credentials').one()
            self.assertNotIn('1234',json.dumps(audit.detail))

    def test_existing_database_migrates_without_enabling_existing_users(self):
        user_id=self.member_id()
        with self.app.state.sessions() as session:
            member=session.get(User,user_id)
            old_hash=member.password_hash
            session.get(Wallet,user_id).available=501
            session.commit()
        engine=create_engine(self.app.state.config.database_url)
        with engine.begin() as connection:
            for column in ('managed_account','password_ciphertext','auth_version'):
                connection.execute(text('ALTER TABLE cloud_users DROP COLUMN '+column))
            connection.execute(text('UPDATE cloud_schema_version SET version=4'))
        engine.dispose()
        factory=make_session_factory(self.app.state.config.database_url)
        with factory() as session:
            member=session.get(User,user_id)
            self.assertFalse(member.managed_account)
            self.assertIsNone(member.password_ciphertext)
            self.assertEqual((member.password_hash,member.active,member.auth_version),(old_hash,True,0))
            self.assertEqual(session.get(Wallet,user_id).available,501)
        for route,body in [('credentials',{}),('reset-password',{'new_password':'test1234'}),('status',{'active':False})]:
            response=self.client.post(f'/admin/users/{user_id}/{route}',headers=self.admin,json={'reason':'不应修改旧用户',**body})
            self.assertEqual(response.status_code,403,response.text)
        rows=self.client.get(f'/admin/users/{user_id}/jobs',headers=self.admin)
        self.assertEqual(rows.status_code,200,rows.text)
        self.assertEqual(rows.json(),{'total':0,'items':[]})
        self.assertEqual(self.client.post(f'/admin/users/{user_id}/jobs/{uuid4()}/playback',headers=self.admin).status_code,404)
        self.assertEqual(self.client.get('/wallet',headers=self.user).status_code,200)
        factory.kw['bind'].dispose()

    def test_legacy_video_review_preserves_account_wallet_sessions_and_owner_scope(self):
        user_id=self.member_id()
        with self.app.state.sessions() as session:
            member=session.get(User,user_id)
            member.managed_account=False
            member.password_ciphertext=None
            before=(member.password_hash,member.active,member.auth_version)
            session.get(Wallet,user_id).available=501
            ids=[]
            for index in range(6):
                job_id=str(uuid4());ids.append(job_id)
                session.add(CloudJob(id=job_id,user_id=user_id,request_key=str(uuid4()),payload_ref='historic.json',
                    resolution='480P',ratio='16:9',duration=4,quoted_points=40,charged_points=40 if index<5 else 0,
                    status='succeeded' if index<5 else 'failed',upstream_id='historic-'+job_id,
                    result_url='https://example.com/historic.mp4'))
            session.commit()
        refresh=self.client.post('/auth/login',json={'username':'测试用户','password':'1234'}).json()['refresh_token']
        path=f'/admin/users/{user_id}/jobs'
        self.assertEqual(self.client.get(path).status_code,401)
        self.assertEqual(self.client.get(path,headers=self.user).status_code,403)
        rows=self.client.get(path+'?limit=4',headers=self.admin).json()
        self.assertEqual((rows['total'],len(rows['items'])),(6,4))
        self.assertTrue(all(job['id'] in ids for job in rows['items']))
        self.assertEqual(len(self.client.get(path+'?offset=4&limit=4',headers=self.admin).json()['items']),2)
        self.assertEqual(self.client.get(path+'?status=failed',headers=self.admin).json()['total'],1)
        with patch.object(self.app.state.upstream,'task',return_value={'task':{'status':'succeeded','content':{'url':'https://example.com/refreshed.mp4'}}}):
            result=self.client.post(path+f'/{ids[0]}/playback',headers=self.admin)
        self.assertEqual(result.status_code,200,result.text)
        self.assertEqual(result.json()['url'],'https://example.com/refreshed.mp4')
        self.assertEqual(result.headers['cache-control'],'no-store')
        self.assertEqual(self.client.post(path+f'/{ids[-1]}/playback',headers=self.admin).status_code,409)
        self.assertEqual(self.client.post(path+f'/{ids[0]}/playback',headers=self.user).status_code,403)
        admin_id=self.client.get('/me',headers=self.admin).json()['id']
        self.assertEqual(self.client.get(f'/admin/users/{admin_id}/jobs',headers=self.admin).status_code,404)
        self.assertEqual(self.client.get(f'/admin/users/{uuid4()}/jobs',headers=self.admin).status_code,404)
        other=self.client.post('/auth/register',json={'username':'其他历史用户','email':'history-other@example.com','password':'1234'}).json()['user']['id']
        self.assertEqual(self.client.get(f'/admin/users/{other}/jobs',headers=self.admin).json(),{'total':0,'items':[]})
        self.assertEqual(self.client.post(f'/admin/users/{other}/jobs/{ids[0]}/playback',headers=self.admin).status_code,404)
        for route,body in [('credentials',{}),('reset-password',{'new_password':'New1234!'}),('status',{'active':False})]:
            self.assertEqual(self.client.post(f'/admin/users/{user_id}/{route}',headers=self.admin,
                json={'reason':'旧账号管理仍限制',**body}).status_code,403)
        self.assertEqual(self.client.get('/wallet',headers=self.user).json(),{'available':501,'reserved':0})
        self.assertEqual(self.client.post('/auth/refresh',json={'refresh_token':refresh}).status_code,200)
        with self.app.state.sessions() as session:
            member=session.get(User,user_id)
            self.assertEqual((member.password_hash,member.active,member.auth_version),before)
            self.assertFalse(member.managed_account)
            self.assertIsNone(member.password_ciphertext)
            self.assertEqual(session.query(Wallet).filter_by(user_id=user_id).one().available,501)
            self.assertEqual(session.query(Audit).filter_by(action='review_user_video',target_id=ids[0]).count(),1)

    def test_password_reset_invalidates_access_refresh_and_updates_viewable_password(self):
        user_id=self.member_id()
        old_refresh=self.client.post('/auth/login',json={'username':'测试用户','password':'1234'}).json()['refresh_token']
        response=self.client.post(f'/admin/users/{user_id}/reset-password',headers=self.admin,json={'reason':'用户忘记密码','new_password':'REDACTED_SECRET'})
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(response.json()['password'],'NewPass5678!')
        self.assertEqual(self.client.get('/wallet',headers=self.user).status_code,401)
        self.assertEqual(self.client.post('/auth/refresh',json={'refresh_token':old_refresh}).status_code,401)
        self.assertEqual(self.client.post('/auth/login',json={'username':'测试用户','password':'1234'}).status_code,401)
        self.user=self._login('测试用户','NewPass5678!')
        self.assertEqual(self.action('credentials').json()['password'],'NewPass5678!')
        with self.app.state.sessions() as session:
            self.assertNotIn('NewPass5678!',json.dumps([entry.detail for entry in session.query(Audit)],ensure_ascii=False))

    def test_disable_enable_does_not_restore_old_sessions(self):
        user_id=self.member_id();old_auth=dict(self.user)
        old_refresh=self.client.post('/auth/login',json={'username':'测试用户','password':'1234'}).json()['refresh_token']
        path=f'/admin/users/{user_id}/status'
        self.assertEqual(self.client.post(path,headers=self.admin,json={'reason':'恶意注册','active':False}).status_code,200)
        self.assertEqual(self.client.get('/wallet',headers=old_auth).status_code,401)
        self.assertEqual(self.client.post('/auth/login',json={'username':'测试用户','password':'1234'}).status_code,401)
        self.assertEqual(self.client.post('/auth/refresh',json={'refresh_token':old_refresh}).status_code,401)
        self.assertEqual(self.client.post(path,headers=self.admin,json={'reason':'核验后恢复','active':True}).status_code,200)
        self.assertEqual(self.client.get('/wallet',headers=old_auth).status_code,401)
        self.assertEqual(self.client.post('/auth/refresh',json={'refresh_token':old_refresh}).status_code,401)
        self.user=self._login('测试用户','1234')
        self.assertEqual(self.client.get('/wallet',headers=self.user).status_code,200)
        self.assertEqual(self.client.get(f'/admin/users/{user_id}/jobs',headers=self.user).status_code,403)

    def test_jobs_are_owner_scoped_paginated_and_playback_refreshes_upstream_url(self):
        user_id=self.member_id();ids=[]
        with self.app.state.sessions() as session:
            for index in range(6):
                job_id=str(uuid4());ids.append(job_id)
                session.add(CloudJob(id=job_id,user_id=user_id,request_key=str(uuid4()),payload_ref='test.json',resolution='480P',ratio='16:9',duration=4,
                                     quoted_points=40,charged_points=40 if index<5 else 0,status='succeeded' if index<5 else 'failed',
                                     upstream_id='task-'+job_id,result_url='https://example.com/cached.mp4'))
            session.commit()
        rows=self.client.get(f'/admin/users/{user_id}/jobs?limit=4',headers=self.admin).json()
        self.assertEqual((rows['total'],len(rows['items'])),(6,4))
        self.assertEqual(len(self.client.get(f'/admin/users/{user_id}/jobs?offset=4&limit=4',headers=self.admin).json()['items']),2)
        self.assertEqual(self.client.get(f'/admin/users/{user_id}/jobs?status=failed',headers=self.admin).json()['total'],1)
        with patch.object(self.app.state.upstream,'task',return_value={'task':{'status':'succeeded','content':{'url':'https://media.example.com/fresh.mp4'}}}):
            response=self.client.post(f'/admin/users/{user_id}/jobs/{ids[0]}/playback',headers=self.admin)
        self.assertEqual(response.status_code,200,response.text)
        self.assertEqual(response.json()['url'],'https://media.example.com/fresh.mp4')
        self.assertTrue(response.json()['refreshed'])
        self.assertEqual(response.headers['cache-control'],'no-store')
        self.assertEqual(self.client.post(f'/admin/users/{user_id}/jobs/{ids[-1]}/playback',headers=self.admin).status_code,409)
        other=self.client.post('/auth/register',json={'username':'其他用户','email':'another@example.com','password':'1234'}).json()['user']['id']
        self.assertEqual(self.client.post(f'/admin/users/{other}/jobs/{ids[0]}/playback',headers=self.admin).status_code,404)
        with patch.object(self.app.state.upstream,'task',side_effect=RuntimeError('offline')):
            cached=self.client.post(f'/admin/users/{user_id}/jobs/{ids[0]}/playback',headers=self.admin)
            self.assertEqual(cached.json()['url'],'https://example.com/cached.mp4')
        with self.app.state.sessions() as session:
            self.assertEqual(session.get(Wallet,user_id).available,0)
            self.assertEqual(session.query(Audit).filter_by(action='review_user_video').count(),2)

    def test_web_management_is_served_from_same_origin(self):
        response=self.client.get('/admin/')
        self.assertEqual(response.status_code,200)
        self.assertIn('运营客服端',response.text)
        self.assertEqual(self.client.get('/admin/user-tools.js').status_code,200)
        self.assertEqual(self.client.get('/admin/users').status_code,401)

    def test_disabling_a_new_user_disconnects_the_existing_websocket(self):
        user_id=self.member_id()
        with self.client.websocket_connect('/realtime') as socket:
            socket.send_json({'access_token':self.user['Authorization'].removeprefix('Bearer ')})
            self.assertEqual(socket.receive_json()['kind'],'sync')
            response=self.client.post(f'/admin/users/{user_id}/status',headers=self.admin,json={'reason':'禁用测试','active':False})
            self.assertEqual(response.status_code,200)
            with self.assertRaises(WebSocketDisconnect):
                socket.receive_json()

    def test_pre_upgrade_access_tokens_without_a_version_remain_compatible(self):
        secret=self.app.state.config.jwt_secret
        claims=jwt.decode(self.user['Authorization'].removeprefix('Bearer '),secret,algorithms=['HS256'])
        claims.pop('ver')
        old_auth={'Authorization':'Bearer '+jwt.encode(claims,secret,algorithm='HS256')}
        self.assertEqual(self.client.get('/wallet',headers=old_auth).status_code,200)
        user_id=self.member_id()
        self.client.post(f'/admin/users/{user_id}/status',headers=self.admin,json={'reason':'会话版本验证','active':False}).raise_for_status()
        self.assertEqual(self.client.get('/wallet',headers=old_auth).status_code,401)


if __name__=='__main__':unittest.main()
