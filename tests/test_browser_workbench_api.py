"""浏览器共享界面的真实 API：只读引导、服务端助手、导出和资源同步。"""
import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import browser_workbench as module
from scripts.sync_browser_workbench import ROOT, outputs, sync


@pytest.fixture
def backend(tmp_path,monkeypatch):
    settings=tmp_path/'panel.json'
    providers=tmp_path/'providers.json'
    settings.write_text(json.dumps({'generation_engine':'compshare_h3','acceleration_mode':'standard',
                                    'download_directory':'private-path','unknown_setting':'keep'}),encoding='utf-8')
    providers.write_text(json.dumps([{'id':'saved','name':'已有接口','baseUrl':'https://example.com/v1',
                                     'defaultModel':'test-model','encryptedKey':'cipher','enabled':True}]),encoding='utf-8')
    monkeypatch.setattr(module.config,'CONTROL_PANEL_SETTINGS_FILE',settings)
    monkeypatch.setattr(module.config,'ASSISTANT_PROVIDERS_FILE',providers)
    monkeypatch.setattr(module,'load_assistant_providers',lambda:[{'id':'saved'}])
    app=FastAPI()
    module.install_routes(app,root=tmp_path)
    return app,settings,providers


def test_shared_page_and_runtime_are_exact_generated_source():
    assert not sync(check=True)
    actual=(ROOT/'web/index.html').read_text(encoding='utf-8')
    assert '<base href="/assets/studio/">' in actual
    assert 'desktop-bridge.js' in actual
    assert 'updater-ui.js' not in actual
    assert 'data-target="settings" hidden aria-hidden="true"' in actual
    for path,expected in outputs().items():
        assert path.read_bytes()==expected


@pytest.mark.parametrize('address',['127.0.0.1','192.168.1.20'])
def test_bootstrap_keeps_configuration_and_never_sends_assistant_keys(backend,address):
    app,settings,providers=backend
    before=settings.read_bytes(),providers.read_bytes()
    with TestClient(app,client=(address,12345)) as client:
        data=client.get('/api/workbench/bootstrap').json()
    assert not data['canManage']
    assert data['settings']['generation_engine']=='local'
    assert data['settings']['download_directory']==''
    assert data['providers'][0]['serverManaged']
    assert 'cipher' not in json.dumps(data)
    assert before==(settings.read_bytes(),providers.read_bytes())


def test_configuration_and_key_management_commands_are_not_exposed(backend):
    app,settings,providers=backend
    before=settings.read_bytes(),providers.read_bytes()
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        for command,args in [('set_default_steps',{'steps':16}),('unprotect_assistant_key',{'encrypted':'cipher'}),
                             ('save_assistant_providers',{'providers':[]}),('stop_service',{})]:
            assert client.post('/api/workbench/command/'+command,json=args).status_code==404
    assert before==(settings.read_bytes(),providers.read_bytes())


def test_optimizer_delegates_to_existing_server_configuration(backend,monkeypatch):
    app,_,_=backend
    calls=[]
    monkeypatch.setattr(module,'optimize_preferred_prompt',lambda request:(calls.append(request) or {'prompt':'compiled'}))
    with TestClient(app,client=('192.168.1.20',12345)) as client:
        response=client.post('/api/workbench/command/optimize_server_prompt',json={'request':{'prompt':'brief'}})
        assert response.status_code==200 and response.json()['prompt']=='compiled'
    assert calls==[{'prompt':'brief'}]


def test_clone_comparison_uses_saved_task_paths_and_removes_temporary_output(tmp_path,monkeypatch):
    from app import clone_compare_export
    task_id='a'*32
    output=tmp_path/'videos'
    output.mkdir()
    source=tmp_path/'tasks'/task_id
    source.mkdir(parents=True)
    (source/'clip.mp4').write_bytes(b'source')
    (output/'video.mp4').write_bytes(b'generated')

    class Manager:
        def get(self,identifier):
            assert identifier==task_id
            return {'kind':'generate','status':'done','request':{},'result':{'video':'/outputs/video.mp4'}}

        def folder(self,identifier):
            return tmp_path/'tasks'/identifier

    def export(original,generated,destination,*_tools):
        assert original.read_bytes()==b'source'
        assert generated.read_bytes()==b'generated'
        destination.write_bytes(b'comparison')

    monkeypatch.setattr(clone_compare_export,'export_comparison',export)
    monkeypatch.setattr(module.config,'WEB_OUTPUT_DIR',output)
    app=FastAPI()
    module.install_routes(app,root=tmp_path,clone_manager=Manager())
    with TestClient(app) as client:
        response=client.post(f'/api/workbench/clone/{task_id}/comparison',json={'variant':'original'})
        assert response.status_code==200 and response.content==b'comparison'
        assert 'attachment' in response.headers['content-disposition']
        assert not list((tmp_path/'outputs/runtime/browser-exports').iterdir())
