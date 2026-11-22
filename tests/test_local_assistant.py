"""本地助手跨入口、真实上下文预算及资源退出契约。"""
from contextlib import contextmanager
import json
from pathlib import Path
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from app import browser_settings, browser_workbench, image_prompt_optimizer, prompt_optimizer
from app import local_assistant as api, local_assistant_models as models, local_assistant_runtime as runtime

PROVIDER = {'id':'local-assistant','name':'本地助手','baseUrl':'local://assistant',
            'apiType':'OpenAI Chat Completions API','defaultModel':'fixture-gguf',
            'models':['fixture-gguf'],'enabled':True,'autoModels':False,'encryptedKey':''}


@pytest.fixture
def configured(tmp_path, monkeypatch):
    monkeypatch.setattr(browser_settings.config, 'ASSISTANT_PROVIDERS_FILE', tmp_path/'providers.json')
    monkeypatch.setattr(runtime, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(models, 'ROOT', tmp_path/'models')
    monkeypatch.setattr(models, 'directories', lambda: [])
    monkeypatch.setattr(runtime, '_server', None)
    monkeypatch.setattr(runtime, '_process', None)
    runtime._release_requested.clear()
    browser_settings.save_providers([PROVIDER], tmp_path)
    return tmp_path


def test_local_provider_round_trip_without_key_or_remote_url(configured):
    loaded=prompt_optimizer.load_assistant_providers()
    assert loaded[0]['baseUrl']=='local://assistant' and loaded[0]['encryptedKey']==''
    assert browser_settings.public_providers()[0]['hasKey'] is False
    assert prompt_optimizer._normalize_provider_base_url('local://assistant')=='local://assistant'
    assert 'apiKey' not in json.loads((configured/'providers.json').read_text())[0]


def test_shared_completion_and_chat_preserve_entire_history(configured,monkeypatch):
    complete=Mock(return_value='完成')
    monkeypatch.setattr(runtime,'complete',complete)
    history=[{'role':'user','content':'甲'*100000},{'role':'assistant','content':'乙'}, {'role':'user','content':'末尾标记'}]
    assert browser_settings.assistant_request('chat_assistant_api',{'request':{'baseUrl':'local://assistant','model':'fixture-gguf','messages':history}},configured)=='完成'
    assert complete.call_args.args[1]==history
    prompt_optimizer._provider_completion(PROVIDER,'')('generate',{'messages':history},False)
    assert complete.call_args.args[1]==history and complete.call_args.kwargs['max_tokens']==8192


def test_local_video_and_image_optimizers_reach_same_runtime(configured,monkeypatch):
    monkeypatch.setattr(prompt_optimizer,'load_assistant_settings',lambda:{'enabled':True})
    monkeypatch.setattr(image_prompt_optimizer,'load_assistant_settings',lambda:{'enabled':True})
    calls=[]
    def complete(model,messages,**options):
        calls.append((model,messages,options))
        if 'Image Prompt Rewriting Expert' in messages[0]['content']:
            return json.dumps({'rewritten_prompt':'A red ceramic mug on a wooden table, soft side light.','wh_ratio':'1:1'})
        return 'integrated_multimodal_description:\n[Shot 1] A cat walks toward a window.\noverall_soundscape:\nSoft footsteps.\nnon_diegetic_music:\nN/A'
    monkeypatch.setattr(runtime,'complete',complete)
    video=prompt_optimizer.optimize_preferred_prompt({'providerId':'local-assistant','prompt':'猫走到窗边','mode':'keyframes','duration':5})
    image=image_prompt_optimizer.optimize_image_prompt('一只红色杯子',[],width=512,height=512)
    assert video['optimizer']['source']==image['optimizer']['source']=='assistant'
    assert video['optimizer']['model']==image['optimizer']['model']=='fixture-gguf'
    assert len(calls)==2 and all(model=='fixture-gguf' for model,_,_ in calls)


@pytest.mark.parametrize('value',[True,-1,4095,131073,65536.0,'65536',None])
def test_invalid_context_does_not_replace_saved_setting(configured,value):
    runtime.save_settings({'context_tokens':65536})
    with pytest.raises(ValueError): runtime.save_settings({'context_tokens':value})
    assert runtime.settings()['context_tokens']==65536


def test_management_commands_require_local_origin(configured):
    app=FastAPI();browser_workbench.install_routes(app,root=configured)
    with TestClient(app,client=('192.168.1.20',1234)) as client:
        assert client.post('/api/workbench/command/local_assistant',json={'request':{'action':'config','context_tokens':65536}}).status_code==403
    with TestClient(app,client=('127.0.0.1',1234)) as client:
        assert client.post('/api/workbench/command/local_assistant',headers={'Origin':'https://example.invalid'},json={'request':{}}).status_code==403
        result=client.post('/api/workbench/command/local_assistant',json={'request':{'action':'config','context_tokens':65536}})
        assert result.status_code==200 and result.json()['context_tokens']==65536


def setup_llama(monkeypatch,configured,context=0,trained=131072):
    monkeypatch.setattr(runtime,'settings',lambda:{'context_tokens':context})
    monkeypatch.setattr(models,'runtime',lambda:{'gpu':True,'path':'fixture'})
    monkeypatch.setattr(models,'gguf_info',lambda _: {'qwen.context_length':trained})
    return {'id':'fixture','path':'fixture.gguf'}


def test_auto_context_grows_for_full_input_and_output_reserve(configured,monkeypatch):
    row=setup_llama(monkeypatch,configured);attempts=[]
    def attempt(*args,**kwargs):
        attempts.append(args[8])
        if len(attempts)==1: raise runtime._ContextTooSmall(41038+8192+256)
        return '完整结果'
    monkeypatch.setattr(runtime,'_llama_attempt',attempt)
    assert runtime._llama(row,[{'role':'user','content':'完整输入'}],8192,0,False,configured)=='完整结果'
    assert attempts==[32768,53248]


@pytest.mark.parametrize('context,trained,required',[(32768,131072,40000),(0,32768,40000),(0,262144,140000)])
def test_context_limit_never_silently_truncates(configured,monkeypatch,context,trained,required):
    row=setup_llama(monkeypatch,configured,context,trained)
    attempt=Mock(side_effect=runtime._ContextTooSmall(required));monkeypatch.setattr(runtime,'_llama_attempt',attempt)
    with pytest.raises(runtime.AnalysisContextExceeded,match=str(required)):
        runtime._llama(row,[{'role':'user','content':'完整输入'}],8192,0,False,configured)
    assert attempt.call_count==1


def test_only_confirmed_memory_errors_reduce_gpu_layers(configured,monkeypatch):
    row=setup_llama(monkeypatch,configured);layers=[]
    def attempt(*args,**kwargs):
        layers.append(args[9])
        if len(layers)<3: raise runtime._ModelMemoryError()
        return '成功'
    monkeypatch.setattr(runtime,'_llama_attempt',attempt)
    assert runtime._llama(row,[],8192,0,False,configured)=='成功' and layers==[99,16,0]
    attempt=Mock(side_effect=RuntimeError('HTTP 400'));monkeypatch.setattr(runtime,'_llama_attempt',attempt)
    with pytest.raises(RuntimeError,match='HTTP 400'):runtime._llama(row,[],8192,0,False,configured)
    assert attempt.call_count==1


def test_template_tokenizer_sees_full_prompt_and_images_bypass_text_estimates():
    client=Mock()
    client.post.side_effect=[httpx.Response(200,json={'prompt':'甲'*50000+'末尾'}),httpx.Response(200,json={'tokens':[1]*41038})]
    payload={'messages':[{'role':'user','content':'甲'*50000+'末尾'}],'chat_template_kwargs':{'enable_thinking':False}}
    assert runtime._prompt_tokens(client,'http://localhost',{},payload)==41038
    assert client.post.call_args.kwargs['json']['content'].endswith('末尾')
    payload['messages'][0]['content']=[{'type':'image_url','image_url':{'url':'data:image/png;base64,a'}}]
    client.reset_mock()
    assert runtime._prompt_tokens(client,'http://localhost',{},payload) is None
    client.post.assert_not_called()


def test_runtime_releases_owned_server_on_success_and_failure(configured,monkeypatch):
    monkeypatch.setattr(models,'get_model',lambda _: {'id':'fixture','path':'fixture.gguf'})
    monkeypatch.setattr(models,'runtime',lambda:{'gpu':False})
    monkeypatch.setattr(runtime,'OUTPUT_DIR',configured/'outputs')
    disposed=Mock();monkeypatch.setattr(runtime,'_dispose_server',disposed)
    monkeypatch.setattr(runtime,'_llama',lambda *args:'完整输出')
    assert runtime.complete('fixture',[{'role':'user','content':'测试'}])=='完整输出'
    assert disposed.call_count==1
    monkeypatch.setattr(runtime,'_llama',Mock(side_effect=runtime.PlannerOutputTruncated('输出截断')))
    with pytest.raises(runtime.PlannerOutputTruncated):runtime.complete('fixture',[{'role':'user','content':'测试'}])
    assert disposed.call_count==2 and runtime.status()['pid'] is None


def test_shared_model_cannot_be_deleted(configured):
    with pytest.raises(ValueError,match='共享模型'):
        models.delete_copy('local-gguf-shared')
