import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import browser_workbench, config, public_settings


@pytest.fixture
def instance(tmp_path, monkeypatch):
    (tmp_path/'config').mkdir()
    (tmp_path/'config/public-release.json').write_text('{"edition":"video-clone"}')
    panel=tmp_path/'config/panel.json'
    panel.write_text('{"default_steps":8}')
    monkeypatch.setattr(config,'CONTROL_PANEL_SETTINGS_FILE',panel)
    monkeypatch.setattr(config,'ASSISTANT_PROVIDERS_FILE',tmp_path/'config/providers.json')
    monkeypatch.setattr(browser_workbench,'load_assistant_providers',lambda:[])
    authority={'code':'fixture-owner-code'}
    monkeypatch.setattr(public_settings,'_owner_code',lambda _root:authority['code'])
    app=FastAPI()
    browser_workbench.install_routes(app,root=tmp_path)
    return app,tmp_path,panel,authority


def client_for(app):
    return TestClient(app,base_url='https://instance.test:8443',client=('127.0.0.1',12345))


def test_owner_login_unlocks_settings_and_logout_revokes_access(instance):
    app,root,panel,authority=instance
    with client_for(app) as client:
        assert not client.get('/api/workbench/bootstrap').json()['canManage']
        assert not client.get('/api/public-settings/bootstrap').json()['canManage']
        assert client.post('/api/workbench/command/set_default_steps',json={'steps':16}).status_code==401
        assert client.post('/api/public-settings/command/set_default_steps',json={'steps':16}).status_code==401
        assert client.post('/api/public-settings/login',json={'code':'incorrect'}).status_code==401
        assert client.post('/api/public-settings/login',json={'code':'错误管理码'}).status_code==401
        code=authority['code']
        response=client.post('/api/public-settings/login',json={'code':code})
        assert response.status_code==200 and code not in response.text
        cookie=response.headers['set-cookie']
        assert 'HttpOnly' in cookie and 'Secure' in cookie and 'SameSite=strict' in cookie
        assert code not in cookie
        boot=client.get('/api/public-settings/bootstrap')
        assert boot.json()['canManage'] and boot.json()['managementPath']=='/api/public-settings'
        assert boot.headers['cache-control']=='no-store'
        assert client.post('/api/public-settings/command/set_default_steps',json={'steps':16}).json()['default_steps']==16
        assert json.loads(panel.read_text())['default_steps']==16
        assert client.post('/api/public-settings/command/unprotect_assistant_key',json={}).status_code==404
        assert client.post('/api/public-settings/logout').status_code==200
        assert not client.get('/api/public-settings/bootstrap').json()['canManage']


def test_owner_session_expires_and_new_instance_rotates_authority(instance,monkeypatch):
    app,root,_,authority=instance
    with client_for(app) as client:
        client.post('/api/public-settings/login',json={'code':authority['code']})
        assert client.get('/api/public-settings/bootstrap').json()['canManage']
        original_time=public_settings.time.time
        with monkeypatch.context() as patch:
            patch.setattr(public_settings.time,'time',lambda:original_time()+public_settings.SESSION_SECONDS+1)
            assert not client.get('/api/public-settings/bootstrap').json()['canManage']
        authority['code']='another-instance-code'
        assert not client.get('/api/public-settings/bootstrap').json()['canManage']


def test_owner_endpoints_keep_source_and_network_restrictions(instance):
    app,root,_,authority=instance
    with client_for(app) as client:
        code=authority['code']
        assert client.post('/api/public-settings/login',json={'code':code},
                           headers={'Origin':'https://evil.invalid'}).status_code==403
        client.post('/api/public-settings/login',json={'code':code})
        assert client.post('/api/public-settings/command/set_default_steps',json={'steps':12},
                           headers={'Origin':'https://evil.invalid'}).status_code==403
    with TestClient(app,base_url='https://instance.test:8443',client=('192.168.1.2',12345)) as client:
        assert client.post('/api/public-settings/login',json={'code':code}).status_code==403
