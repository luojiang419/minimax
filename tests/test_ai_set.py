"""片场工程、分享、白模视频与工作台助手设置的接口回归。"""
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.ai_set import install_ai_set
from app.ai_set_assistant import StageAssistant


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
