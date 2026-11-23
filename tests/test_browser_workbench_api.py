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
    assert 'data-target="settings" hidden aria-hidden="true"' not in actual
    for path,expected in outputs().items():
        assert path.read_bytes()==expected


@pytest.mark.parametrize('address',['127.0.0.1','192.168.1.20'])
def test_bootstrap_keeps_configuration_and_never_sends_assistant_keys(backend,address):
    app,settings,providers=backend
    before=settings.read_bytes(),providers.read_bytes()
    with TestClient(app,client=(address,12345)) as client:
        data=client.get('/api/workbench/bootstrap').json()
    assert data['canManage'] == (address == '127.0.0.1')
    assert data['settings']['generation_engine']=='local'
    assert data['settings']['download_directory']==''
    assert data['providers'][0]['serverManaged']
    assert 'encryptedKey' not in data['providers'][0]
    assert 'cipher' not in json.dumps(data)
    assert before==(settings.read_bytes(),providers.read_bytes())


def test_configuration_and_key_management_commands_are_not_exposed(backend):
    app,settings,providers=backend
    before=settings.read_bytes(),providers.read_bytes()
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        for command,args in [('unprotect_assistant_key',{'encrypted':'cipher'}),('stop_service',{})]:
            assert client.post('/api/workbench/command/'+command,json=args).status_code==404
    assert before==(settings.read_bytes(),providers.read_bytes())


def test_settings_validate_persist_and_protect_existing_fields(backend):
    app,settings,_=backend
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        path='/api/workbench/command/'
        assert client.post(path+'set_default_steps',json={'steps':16}).json()['default_steps']==16
        assert client.post(path+'set_default_steps',json={'steps':True}).status_code==400
        assert client.post(path+'set_acceleration_mode',json={'mode':'turbo_8step_sage'}).status_code==200
        data=json.loads(settings.read_text())
        assert data['unknown_setting']=='keep' and data['sage_attention_enabled'] is True
        assert client.get('/api/workbench/bootstrap').json()['settings']['default_steps']==16
        assert client.post(path+'set_nsfw_enabled',json={'enabled':'true'}).status_code==400
        assert client.post(path+'set_default_steps',json={'steps':12},headers={'Origin':'https://evil.invalid'}).status_code==403
    with TestClient(app,client=('192.168.1.20',12345)) as client:
        assert client.post(path+'set_default_steps',json={'steps':12}).status_code==403


def test_custom_default_steps_persist_and_invalid_values_leave_them_unchanged(backend):
    app,settings,_=backend
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        path='/api/workbench/command/set_default_steps'
        for steps in (4,8,12,16,20,30,50,27,10001):
            response=client.post(path,json={'steps':steps})
            assert response.status_code==200,response.text
            assert response.json()['default_steps']==steps
            assert json.loads(settings.read_text())['default_steps']==steps
            assert client.get('/api/workbench/bootstrap').json()['settings']['default_steps']==steps
        for steps in (None,True,False,0,3,-1,16.5,16.0,'20',''):
            response=client.post(path,json={'steps':steps})
            assert response.status_code==400,response.text
            assert json.loads(settings.read_text())['default_steps']==10001


def test_assistant_key_is_encrypted_and_blank_edits_preserve_it(backend,tmp_path):
    from app.assistant_secrets import open_node_key
    from app.prompt_optimizer import _decrypt_assistant_key
    app,_,providers=backend
    candidate={'id':'new','name':'测试助手','baseUrl':'https://example.com/v1','defaultModel':'flash',
               'models':['flash'],'apiType':'OpenAI Responses API','enabled':True,'apiKey':'secret-test-key'}
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        path='/api/workbench/command/save_assistant_providers'
        response=client.post(path,json={'providers':[candidate]})
        assert response.status_code==200
        public=response.json()[0]
        assert public['hasKey'] and public['serverManaged']
        assert 'encryptedKey' not in public and 'apiKey' not in public
        stored=json.loads(providers.read_text(encoding='utf-8'))[0]
        encrypted=stored['encryptedKey']
        assert (open_node_key(encrypted,tmp_path) if encrypted.startswith('node:v1:')
                else _decrypt_assistant_key(encrypted))=='secret-test-key'
        assert 'secret-test-key' not in providers.read_text(encoding='utf-8')
        public['name']='已修改'
        assert client.post(path,json={'providers':[public]}).status_code==200
        assert json.loads(providers.read_text(encoding='utf-8'))[0]['encryptedKey']==stored['encryptedKey']
        public['baseUrl']='https://other.invalid'
        assert client.post(path,json={'providers':[public]}).status_code==400
        assert client.post('/api/workbench/command/fetch_assistant_models',json={
            'request':{'providerId':'new','baseUrl':'https://other.invalid'}}).status_code==400
        assert client.post(path,json={'providers':[]}).json()==[]


def test_acceleration_change_restarts_managed_backend_once_and_respects_manual_stop(backend,tmp_path):
    from types import SimpleNamespace
    app,settings,_=backend;calls=[]
    app.state.managed_service=SimpleNamespace(state={},request=lambda action:calls.append(action))
    with TestClient(app,client=('127.0.0.1',123)) as client:
        assert client.get('/api/workbench/bootstrap').json()['serviceControl']
        path='/api/workbench/command/set_acceleration_mode'
        assert client.post(path,json={'mode':'sage_attention'}).status_code==200
        assert calls==['restart']
        assert client.post(path,json={'mode':'sage_attention'}).status_code==200
        assert calls==['restart']
        (tmp_path/'config').mkdir()
        (tmp_path/'config/backend-service.json').write_text('{"desired":"stopped"}')
        assert client.post(path,json={'mode':'standard'}).status_code==200
        assert calls==['restart']


def test_saved_assistant_models_and_responses_chat_use_server_key_and_full_history(backend,monkeypatch):
    import io
    from app import browser_settings
    app,_,_=backend
    seen=[]
    def upstream(request,**_kwargs):
        seen.append(request)
        if request.full_url.endswith('/models'):
            return io.BytesIO(b'{"data":[{"id":"flash"}]}')
        return io.BytesIO(b'{"output":[{"content":[{"type":"output_text","text":"reply"}]}]}')
    monkeypatch.setattr(browser_settings.urllib.request,'urlopen',upstream)
    provider={'id':'new','name':'test','baseUrl':'https://example.com/v1','models':['flash'],
              'defaultModel':'flash','apiKey':'test-key','apiType':'OpenAI Responses API'}
    with TestClient(app,client=('127.0.0.1',12345)) as client:
        assert client.post('/api/workbench/command/save_assistant_providers',json={'providers':[provider]}).status_code==200
        request={'providerId':'new','baseUrl':provider['baseUrl'],'model':'flash','apiType':provider['apiType']}
        assert client.post('/api/workbench/command/fetch_assistant_models',json={'request':request}).json()['models']==['flash']
        request['messages']=[{'role':'user','content':'first'},{'role':'assistant','content':'answer'},
                             {'role':'user','content':'second'}]
        result=client.post('/api/workbench/command/chat_assistant_api',json={'request':request})
        assert result.json()=='reply'
    assert all(item.get_header('Authorization')=='Bearer test-key' for item in seen)
    assert json.loads(seen[-1].data)['input']==request['messages']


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
