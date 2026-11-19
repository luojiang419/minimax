"""Linux独立更新事务、请求保护与故障恢复；不连接正式服务。"""
from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import stat
import zipfile
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.linux_update_api import install_routes
from app.linux_updates import CHANNEL, UpdateEngine, validate_manifest, write_json

REQUIRED={'app/server.py','app/linux_updates.py','app/h3_dependencies.py','app/linux_dependencies.py','app/comfy_client.py',
          'deployment/run_service.py','deployment/linux_updater.py','scripts/h3-dependencies.json','web/index.html'}


def package(tmp_path,extra=None,release_version='0.1.0'):
    files={name:('new '+name).encode() for name in REQUIRED}
    files['linux-version.json']=json.dumps({'version':release_version}).encode()
    files['scripts/h3-linux-dependencies.json']=json.dumps({'platform':'linux_x86_64','nodes':{'files':{}},'backend':{'files':{}}}).encode()
    files.update(extra or {})
    path=tmp_path/f'minimax-server-linux-{release_version}.zip'
    with zipfile.ZipFile(path,'w') as archive:
        for name,data in files.items():archive.writestr(name,data)
        archive.writestr('linux-release.json',json.dumps({'platform':'linux_x86_64','version':release_version,
                           'files':{name:hashlib.sha256(data).hexdigest() for name,data in files.items()}}))
    manifest={'schema':1,'channel':'linux','platform':'linux_x86_64','version':release_version,'updater_protocol':1,'notes':'new functions',
              'asset':{'name':path.name,'size':path.stat().st_size,'sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
                       'url':CHANNEL.removesuffix('latest.json')+'releases/'+release_version+'/'+path.name}}
    return path,manifest


@pytest.fixture
def updater(tmp_path,monkeypatch):
    root=tmp_path/'node';root.mkdir()
    write_json(root/'linux-version.json',{'version':'0.0.0'})
    for name in ['app/server.py','web/index.html','public-web/index.html','config/assistant-providers.json','outputs/web/original.mp4']:
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('original-'+name)
    archive,manifest=package(tmp_path)
    controls=[];state={'busy':False,'comfy_busy':False}

    def get_json(url):
        if 'modelscope.cn' in url:return manifest
        if url.endswith('/api/server-updates/runtime'):return {'version':json.loads((root/'linux-version.json').read_text())['version']}
        if '/api/status' in url:return {'ready':True}
        if url.endswith('/queue'):return {'queue_running':[1] if state['comfy_busy'] else [],'queue_pending':[]}
        if url.endswith('/api/image-studio/jobs'):return {'jobs':[]}
        return {'items':[{'status':'running'}] if state['busy'] else []}

    monkeypatch.setattr('app.linux_dependencies.dependency_plan',lambda *args,**kwargs:({},{}))
    engine=UpdateEngine(root,get_json=get_json,run=lambda command:controls.append(command),downloader=lambda spec,target:shutil.copy2(archive,target))
    return SimpleNamespace(engine=engine,manifest=manifest,archive=archive,controls=controls,state=state,root=root)


def test_complete_update_keeps_user_data_and_mirrors_web(updater):
    u=updater;u.engine.check(install=True)
    assert u.engine.apply()
    assert u.engine.current()=='0.1.0'
    assert (u.root/'app/server.py').read_text()=='new app/server.py'
    assert (u.root/'public-web/index.html').read_text()=='new web/index.html'
    assert (u.root/'config/assistant-providers.json').read_text()=='original-config/assistant-providers.json'
    assert (u.root/'outputs/web/original.mp4').read_text()=='original-outputs/web/original.mp4'
    assert not any('minimax-comfy' in command for command in u.controls)
    assert not (u.root/'config/server-update-maintenance.json').exists()
    assert u.engine.state()['phase']=='complete'


def test_cpu_node_can_update_with_comfy_offline(updater,monkeypatch):
    u=updater
    monkeypatch.setattr('app.linux_updates.local_gpu_disabled',lambda root:True)
    original=u.engine.get_json

    def get_json(url):
        if url.endswith('/queue'):raise ConnectionRefusedError('ComfyUI intentionally offline')
        if url.endswith('/api/status'):return {'ready':False}
        return original(url)

    u.engine.get_json=get_json
    u.engine.check(install=True)
    assert u.engine.apply()
    assert u.engine.current()=='0.1.0'
    assert not any('minimax-comfy' in command for command in u.controls)


@pytest.mark.parametrize('busy_kind',['busy','comfy_busy'])
def test_waits_for_all_real_queues(updater,busy_kind):
    u=updater;u.state[busy_kind]=True;u.engine.check(install=True)
    assert not u.engine.apply()
    assert not u.controls
    assert (u.root/'app/server.py').read_text()=='original-app/server.py'
    u.state[busy_kind]=False
    assert u.engine.apply()


def test_waits_for_inflight_upload(updater):
    u=updater;u.engine.check(install=True)
    marker=u.engine.folder/'active-requests'/f'{os.getpid()}-upload.json';write_json(marker,{'upload':True})
    assert not u.engine.apply() and not u.controls
    marker.unlink();assert u.engine.apply()


def test_failed_health_restores_all_application_files_and_public_web(updater):
    u=updater;u.engine.check(install=True)

    def fail():raise RuntimeError('health failed')

    u.engine.healthy=fail
    with pytest.raises(RuntimeError,match='health failed'):u.engine.apply()
    assert u.engine.current()=='0.0.0'
    assert (u.root/'app/server.py').read_text()=='original-app/server.py'
    assert (u.root/'public-web/index.html').read_text()=='original-public-web/index.html'
    assert not (u.root/'app/linux_updates.py').exists()
    assert u.engine.state()['phase']=='failed'
    assert not (u.engine.folder/'transaction.json').exists()
    assert (u.root/'outputs/web/original.mp4').is_file()


def test_corrupted_download_cannot_replace_application(updater):
    u=updater;u.engine.check(install=True)
    with (u.engine.folder/u.manifest['asset']['name']).open('ab') as stream:stream.write(b'corrupt')
    with pytest.raises(ValueError,match='校验失败'):u.engine.apply()
    assert not u.controls
    assert u.engine.current()=='0.0.0'


@pytest.mark.parametrize('name',['../config/keys.json','config/keys.json','app/../../.env','/root/.ssh/config','app/bad.zip','deployment/node-env.json'])
def test_archive_rejects_paths_outside_application(tmp_path,updater,name):
    path,manifest=package(tmp_path,{name:b'danger'})
    with pytest.raises(ValueError):updater.engine.inspect_archive(path,manifest)


def test_archive_rejects_symlink(tmp_path,updater):
    path,manifest=package(tmp_path)
    with zipfile.ZipFile(path,'a') as archive:
        link=zipfile.ZipInfo('app/link.py');link.external_attr=(stat.S_IFLNK|0o777)<<16
        archive.writestr(link,'/etc/passwd')
    with pytest.raises(ValueError,match='符号链接'):updater.engine.inspect_archive(path,manifest)


@pytest.mark.parametrize('field,value',[('platform','win_amd64'),('channel','windows'),('updater_protocol',2)])
def test_windows_or_unknown_protocol_is_rejected(updater,field,value):
    manifest={**updater.manifest,field:value}
    with pytest.raises(ValueError):validate_manifest(manifest)


def test_app_target_cannot_follow_symlink_outside_root(updater,tmp_path):
    external=tmp_path/'external';external.mkdir()
    shutil.rmtree(updater.root/'app')
    try:(updater.root/'app').symlink_to(external,target_is_directory=True)
    except OSError:pytest.skip('本机未授权创建符号链接')
    with pytest.raises(ValueError,match='安装目录之外'):updater.engine.target('app/server.py')


def test_disabled_auto_policy_leaves_download_pending(updater):
    u=updater;u.engine.check(install=True,automatic=True)
    write_json(u.root/'config/server-updates.json',{'policy':'disabled'})
    u.engine.tick();assert u.engine.current()=='0.0.0' and not u.controls
    write_json(u.engine.folder/'request.json',{'action':'install'})
    u.engine.tick();assert u.engine.current()=='0.1.0'


@pytest.mark.parametrize('automatic',[False,True])
def test_check_only_prepares_update_until_user_confirms(updater,automatic):
    u=updater
    if not automatic:write_json(u.engine.folder/'request.json',{'action':'check'})
    u.engine.tick()
    assert u.engine.state()['phase']=='downloaded' and u.engine.state()['available']
    assert not u.controls and u.engine.current()=='0.0.0'
    u.engine.tick()
    assert not u.controls
    u.state['busy']=True
    write_json(u.engine.folder/'request.json',{'action':'install'})
    u.engine.tick()
    assert not u.controls and u.engine.state()['phase']=='waiting'
    u.state['busy']=False;u.engine.tick()
    assert u.engine.current()=='0.1.0'


def test_legacy_pending_install_needs_new_confirmation(updater):
    u=updater;u.engine.check(install=True,automatic=True)
    pending=json.loads((u.engine.folder/'pending.json').read_text())
    pending.pop('confirmed');write_json(u.engine.folder/'pending.json',pending)
    assert not u.engine.apply()
    u.engine.tick()
    assert u.engine.state()['phase']=='downloaded' and not u.controls
    assert not json.loads((u.engine.folder/'pending.json').read_text())['install']


def test_downgrade_is_not_downloaded_or_installed(updater):
    u=updater;write_json(u.root/'linux-version.json',{'version':'0.2.0'})
    state=u.engine.check(install=True)
    assert not state['available'] and state['phase']=='latest'
    assert not u.engine.apply() and not u.controls


def test_full_channel_does_not_switch_public_edition(updater):
    write_json(updater.root/'config/public-release.json',{'edition':'video-clone'})
    with pytest.raises(ValueError,match='完整自用版'):updater.engine.check(install=True)
    assert not updater.controls


def test_native_download_checks_actual_hash_and_size(updater,monkeypatch):
    data=b'wrong archive'
    spec={**updater.manifest['asset'],'size':len(data),'sha256':'0'*64}
    monkeypatch.setattr('urllib.request.urlopen',lambda *args,**kwargs:io.BytesIO(data))
    with pytest.raises(ValueError,match='SHA256'):updater.engine._download(spec,updater.engine.folder/'wrong.zip')
    assert not (updater.engine.folder/'wrong.partial').exists()


def test_interrupted_transaction_is_recovered_before_other_work(updater):
    u=updater;backup=u.engine.folder/'backups/interrupt';(backup/'app').mkdir(parents=True)
    (backup/'app/server.py').write_text('saved-original')
    (u.root/'app/server.py').write_text('partial-update')
    (u.root/'app/new.py').write_text('partial-new-file')
    write_json(u.engine.folder/'transaction.json',{'backup':str(backup),'version':'0.1.0','services':['minimax-api'],
               'files':{'app/server.py':True,'app/new.py':False}})
    write_json(u.root/'config/server-update-maintenance.json',{'version':'0.1.0'})
    u.engine.recover()
    assert (u.root/'app/server.py').read_text()=='saved-original'
    assert not (u.root/'app/new.py').exists()
    assert not (u.root/'config/server-update-maintenance.json').exists()
    assert u.engine.state()['phase']=='failed'


def test_management_origin_and_update_gate_protects_generation(updater,monkeypatch):
    u=updater;app=FastAPI();monkeypatch.setattr('app.linux_update_api.supported',lambda root:True)
    install_routes(app,u.root)

    @app.post('/api/generate-upload')
    def generate():return {'accepted':True}

    with TestClient(app,client=('127.0.0.1',12000)) as client:
        assert client.post('/api/server-updates/check',headers={'Origin':'https://evil.example'}).status_code==403
        response=client.post('/api/server-updates/check');assert response.status_code==200
        assert json.loads((u.engine.folder/'request.json').read_text())['action']=='check'
        assert client.post('/api/generate-upload').json()['accepted']
        write_json(u.root/'config/server-update-maintenance.json',{'version':'0.1.0'})
        assert client.post('/api/generate-upload').status_code==503
        assert not list((u.engine.folder/'active-requests').glob('*.json'))
        assert client.get('/api/server-updates/status').status_code==200
