"""片场工程、分享、白模视频与工作台助手设置的接口回归。"""
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.ai_set import install_ai_set
from app.ai_set_assistant import StageAssistant


def test_local_stage_selector_exposes_readable_names(tmp_path,monkeypatch):
    adapter=StageAssistant(tmp_path)
    monkeypatch.setattr(adapter,'configured',lambda owner:[{'id':'local','name':'本地助手','baseUrl':'local://assistant','defaultModel':'public-gguf-fixture','models':['public-gguf-fixture']}])
    monkeypatch.setattr('app.local_assistant_models.ready_models',lambda:[{'id':'public-gguf-fixture','name':'Qwen3.5 27B · Q4_K_M'}])
    provider,=adapter.public(None)['providers']
    assert provider['chat_models']==['Qwen3.5 27B · Q4_K_M']
    assert provider['default_model']=='Qwen3.5 27B · Q4_K_M'


def test_local_stage_tool_calls_use_structured_json(tmp_path,monkeypatch):
    import asyncio
    adapter=StageAssistant(tmp_path);calls=[]
    monkeypatch.setattr(adapter,'configured',lambda owner:[{'id':'local','baseUrl':'local://assistant','defaultModel':'fixture'}])
    monkeypatch.setattr('app.local_assistant_models.ready_models',lambda:[{'id':'fixture','name':'Qwen3.5 27B'}])
    def complete(model,messages,**options):
        calls.append((model,options))
        return '{"tool":"finish","arguments":{"summary":"完成"}}'
    monkeypatch.setattr('app.local_assistant_runtime.complete',complete)
    async def publish(value):pass
    result=asyncio.run(adapter.complete(None,{'provider':'local','model':'Qwen3.5 27B','system_prompt':'输出片场工具JSON','message':'搭建擂台'},publish))
    assert 'finish' in result['text'] and calls==[('fixture',{'json_mode':True})]


def test_ai_set_storage_and_assistant_settings(tmp_path, monkeypatch):
    async def owner(request):
        account = request.headers.get('x-test-account')
        if not account:
            raise HTTPException(401)
        return account

    calls = []

    async def completion(provider, key, model, messages, publish):
        calls.append((provider['baseUrl'], key, model, messages))
        await publish('{"tool":"finish"}')
        return '{"tool":"finish"}'

    import app.ai_set_assistant as adapter
    monkeypatch.setattr(adapter, 'stream_completion', completion)
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'assistant-providers.json').write_text(
        '[{"id":"assistant","baseUrl":"https://fixture.example/v1",'
        '"defaultModel":"primary","models":["primary","secondary"]}]', 'utf-8',
    )
    app = FastAPI()
    install_ai_set(app, data_root=tmp_path / 'data', web_root=tmp_path,
                   owner=owner, assistant=StageAssistant(tmp_path))
    with TestClient(app, headers={'x-test-account':'owner'}) as client:
        workspace = '/api/ai-set/workspaces/workbench'
        project = {'version':1, 'name':'白模测试', 'duration':17, 'objects':[], 'shots':[]}
        assert client.put(workspace, json={'project':project}).json() == {'revision':1}
        assert client.get(workspace).json()['project'] == project
        assert client.get(workspace, headers={'x-test-account':'guest'}).json() == {'project':None}

        providers = client.get('/api/ai-set/assistant/providers').json()['providers']
        assert providers[0]['chat_models'] == ['primary','secondary']
        assert 'baseUrl' not in providers[0]
        packet = {'provider':'assistant','model':'secondary','system_prompt':'设置','message':'布置片场'}
        response = client.post('/api/ai-set/assistant/stream', json=packet)
        assert response.status_code == 200
        assert '"type": "delta"' in response.text and '"type": "done"' in response.text
        assert calls[0][2] == 'secondary'
        (config / 'assistant-settings.json').write_text('{"enabled":false}', 'utf-8')
        assert client.get('/api/ai-set/assistant/providers').json()['providers'] == []

        # 接口校验 MP4 容器开头。成片实际编码与裁切由浏览器验收覆盖。
        mp4 = b'\x00\x00\x00\x20ftypisom' + bytes(20)
        endpoint = '/api/ai-set/whitebox'
        works = client.post(endpoint, params={'name':'白模测试.mp4','width':1280,'height':720,'duration':17},
                            content=mp4, headers={'content-type':'video/mp4'})
        assert works.status_code == 201
        work = works.json()
        assert work['duration'] == 17 and work['media_type'] == 'whitebox'
        assert client.get(endpoint, params={'query':'白模测试'}).json()['total'] == 1
        assert client.get(endpoint, headers={'x-test-account':'guest'}).json()['total'] == 0
        assert client.get(work['output'], headers={'x-test-account':'guest'}).status_code == 404
        assert client.get(work['output']).content == mp4
        assert client.delete(f"{endpoint}/{work['id']}").json() == {'ok':True}
        assert client.get(work['output']).status_code == 404

def test_assistant_reference_images_and_history(tmp_path, monkeypatch):
    from io import BytesIO
    from PIL import Image
    import json
    import app.ai_set_assistant as adapter

    async def owner(request):
        return request.headers.get('x-test-account', 'owner')

    requests = []

    def model(request):
        requests.append(json.loads(request.content))
        return httpx.Response(200, headers={'content-type':'text/event-stream'}, text=
            'data: {"type":"response.output_text.delta","delta":"confirmed"}\n\n')

    original = httpx.AsyncClient
    monkeypatch.setattr(adapter.httpx, 'AsyncClient',
                        lambda **kwargs: original(transport=httpx.MockTransport(model), **kwargs))
    config = tmp_path / 'config'
    config.mkdir()
    (config / 'assistant-providers.json').write_text(json.dumps([{
        'id':'vision', 'baseUrl':'https://fixture.example/v1', 'defaultModel':'vision',
        'apiType':'OpenAI Responses API',
    }]), 'utf8')
    app = FastAPI()
    install_ai_set(app, data_root=tmp_path, web_root=tmp_path, owner=owner,
                   assistant=StageAssistant(tmp_path))
    with TestClient(app) as client:
        endpoint = '/api/ai-set/assistant'
        image = BytesIO()
        Image.new('RGB', (20, 12), 'blue').save(image, 'PNG')
        assert client.post(endpoint+'/images', files={'files':('bad.png', b'not image', 'image/png')}).status_code == 422
        uploaded = client.post(endpoint+'/images', files=[
            ('files', ('布局.png', image.getvalue(), 'image/png')),
            ('files', ('道具.png', image.getvalue(), 'image/png')),
        ])
        assert uploaded.status_code == 200
        images = uploaded.json()['files']
        assert client.get(images[0]['preview_url']).headers['content-type'] == 'image/jpeg'
        assert client.get(images[0]['url'], headers={'x-test-account':'guest'}).status_code == 404
        payload = {'provider':'vision', 'model':'vision', 'system_prompt':'使用参考图',
                   'message':'只看 @图2', 'images':[images[1]['url']], 'image_labels':['@图2 道具.png']}
        result = client.post(endpoint+'/stream', json=payload)
        assert '"text": "confirmed"' in result.text
        parts = requests[-1]['input'][-1]['content']
        assert [part['type'] for part in parts] == ['input_text', 'input_text', 'input_image']
        assert parts[1]['text'] == '@图2 道具.png'
        assert parts[2]['image_url'].startswith('data:image/jpeg;base64,')
        assert client.post(endpoint+'/stream', json={**payload, 'images':['https://fixture.example/remote.png']}).status_code == 422
        assert client.post(endpoint+'/stream', json=payload, headers={'x-test-account':'guest'}).status_code == 404

        history = endpoint+'/history/workbench'
        task = {'id':'test', 'savedAt':20, 'messages':[], 'images':images}
        snapshot = {'version':1, 'tasks':[task], 'activeId':'test', 'selectedAt':20}
        assert client.put(history, json=snapshot).json() == {'saved':True}
        stale = {**snapshot,'tasks':[{**task,'savedAt':10,'images':[]}],'selectedAt':10}
        assert client.put(history, json=stale).status_code == 200
        assert client.get(history).json() == snapshot
        assert client.get(history, headers={'x-test-account':'guest'}).json()['tasks'] == []
