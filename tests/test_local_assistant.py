"""本地助手跨入口、真实上下文预算及资源退出契约。"""
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import threading
from unittest.mock import Mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from app import assistant_gpu_runtime as gpu_runtime, browser_settings, browser_workbench, image_prompt_optimizer, prompt_optimizer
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
    monkeypatch.setattr(gpu_runtime, 'rtx_names', lambda: ())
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
    assert 'apiKey' not in json.loads((configured/'providers.json').read_text(encoding='utf-8'))[0]


def test_enabled_local_provider_prevents_api_fallback(configured, monkeypatch):
    remote = {**PROVIDER, 'id': 'api', 'name': 'API', 'baseUrl': 'http://127.0.0.1:1234/v1'}
    browser_settings.save_providers([remote, PROVIDER], configured)
    assert [p['id'] for p in prompt_optimizer.load_assistant_providers()] == ['local-assistant']
    assert [p['id'] for p in browser_settings.public_providers()] == ['api', 'local-assistant']
    monkeypatch.setattr(prompt_optimizer, 'load_assistant_settings', lambda: {'enabled': True})
    monkeypatch.setattr(image_prompt_optimizer, 'load_assistant_settings', lambda: {'enabled': True})
    fail = Mock(side_effect=ValueError('本地模型无法启动'))
    monkeypatch.setattr(prompt_optimizer, '_provider_completion', fail)
    monkeypatch.setattr(image_prompt_optimizer, '_provider_completion', fail)

    request = {'prompt': '猫走到窗边', 'mode': 'keyframes', 'duration': 5}
    with pytest.raises(ValueError, match='刷新设置后重试'):
        prompt_optimizer.optimize_preferred_prompt({**request, 'providerId': 'api'})
    result = prompt_optimizer.optimize_preferred_prompt(request)
    assert [attempt['id'] for attempt in result['optimizer']['failed_attempts']] == ['local-assistant']
    with pytest.raises(ValueError, match='本地模型无法启动'):
        image_prompt_optimizer.optimize_image_prompt('一只红色杯子', [], width=512, height=512)
    assert [call.args[0]['id'] for call in fail.call_args_list] == ['local-assistant', 'local-assistant']

    browser_settings.save_providers([remote, {**PROVIDER, 'enabled': False}], configured)
    assert [p['id'] for p in prompt_optimizer.load_assistant_providers()] == ['api']
    assert browser_settings.public_providers()[0]['enabled'] is True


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


@pytest.mark.parametrize("name,capability", [
    ("NVIDIA GeForce RTX 2060", "7.5"),
    ("NVIDIA GeForce RTX 3060 Laptop GPU", "8.6"),
    ("NVIDIA GeForce RTX 4070 Ti SUPER", "8.9"),
    ("NVIDIA GeForce RTX 5090 D", "12.0"),
])
def test_rtx_generations_choose_gpu_only(name, capability, configured, monkeypatch):
    assert gpu_runtime.supported_rtx(name, capability)
    assert not gpu_runtime.supported_rtx("NVIDIA GeForce GTX 1660 Ti", "7.5")
    monkeypatch.setattr(gpu_runtime, "rtx_names", lambda: (name,))
    monkeypatch.setattr(models, "_verified", lambda asset_id: asset_id in {"llama-runtime", "qwen35-9b-q4"})
    monkeypatch.setattr(models, "_lmstudio_runtime", lambda: {"gpu":False, "path":"old-cpu.exe"})
    assert models.runtime() is None
    assert models.bundle_assets("qwen35-9b-q4")[-1] == gpu_runtime.ASSET_ID


def test_existing_weights_trigger_gpu_download_without_replacing_model(configured, monkeypatch):
    identifier = "qwen35-9b-q4"
    monkeypatch.setattr(gpu_runtime, "rtx_names", lambda: ("NVIDIA GeForce RTX 5070",))
    monkeypatch.setattr(models, "_verified", lambda asset_id: asset_id in {identifier, "llama-runtime"})
    monkeypatch.setattr(models, "_tasks", {})
    kickoff = Mock()
    monkeypatch.setattr(models, "start_download", kickoff)
    data = models.catalog()
    kickoff.assert_called_once_with(gpu_runtime.ASSET_ID)
    assert data["runtime"]["asset_id"] == gpu_runtime.ASSET_ID
    assert "llama-runtime" not in [row["id"] for row in data["models"]]
    assert models.get_model(identifier)["path"] == str(models._target(identifier))


def test_catalog_keeps_preparing_during_gpu_runtime_install_handoff(configured, monkeypatch):
    identifier = gpu_runtime.ASSET_ID
    monkeypatch.setattr(gpu_runtime, "rtx_names", lambda: ("NVIDIA GeForce RTX 5070",))
    tasks = {identifier: {"cancel":threading.Event(), "owners":{identifier},
                          "status":{"state":"verifying", "received":123}}}
    monkeypatch.setattr(models, "_tasks", tasks)
    checked = threading.Event()
    installing = threading.Event()
    installed = threading.Event()
    ready = {"gpu":True, "source":"Vulkan", "device_name":"NVIDIA GeForce RTX 5070"}

    def inspect():
        if installed.is_set():
            return ready
        checked.set()
        assert installing.wait(2)
        # 旧代码在下载锁外读取运行时，会返回已结束下载且未就绪。
        installed.wait(.1)
        return None

    def finish_install():
        assert checked.wait(2)
        installing.set()
        with models._lock:
            tasks.pop(identifier)
            installed.set()

    monkeypatch.setattr(models, "runtime", inspect)
    thread = threading.Thread(target=finish_install)
    thread.start()
    assert models.catalog()["runtime"]["preparing"]
    thread.join(timeout=2)
    assert models.catalog()["runtime"]["ready"]


def test_vulkan_device_selection_requires_reported_nvidia_device(tmp_path, monkeypatch):
    result = Mock(returncode=0, stdout="Available devices:\n  Vulkan0: Radeon Graphics (4096 MiB, 2400 MiB free)\n"
                 "  Vulkan1: NVIDIA GeForce RTX 5070 Ti Laptop GPU (12282 MiB, 11000 MiB free)\n")
    monkeypatch.setattr(gpu_runtime, "_run", Mock(return_value=result))
    selected = gpu_runtime._find_device(str(tmp_path/"llama-server.exe"), 1, ("NVIDIA GeForce RTX 5070 Ti Laptop GPU",), 0)
    assert selected["device"] == "Vulkan1"
    assert gpu_runtime._find_device(str(tmp_path/"llama-server.exe"), 1, ("NVIDIA GeForce RTX 5070",), 0) is None


def test_rtx_memory_retries_use_full_offload_without_cpu(configured, monkeypatch):
    row = setup_llama(monkeypatch, configured)
    monkeypatch.setattr(models, "runtime", lambda: {"gpu":True, "require_gpu":True, "path":"fixture.exe", "device":"Vulkan1"})
    attempts = []
    def out_of_memory(*args, **_kwargs):
        attempts.append((args[8], args[9]))
        raise runtime._ModelMemoryError()

    monkeypatch.setattr(runtime, "_llama_attempt", out_of_memory)
    with pytest.raises(RuntimeError, match="显存不足以全层加载"):
        runtime._llama(row, [], 8192, 0, False, configured)
    assert attempts == [(32768,999), (16384,999), (8704,999)]
    assert runtime._confirmed_gpu_layers("load_tensors: offloaded 33/33 layers to GPU") == 33
    assert runtime._confirmed_gpu_layers("load_tensors: offloaded 0/33 layers to GPU") == 0
    assert runtime._confirmed_gpu_layers("load_tensors: offloaded 30/33 layers to GPU") == 0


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


def test_runtime_keeps_owned_server_on_success_and_releases_on_failure(configured,monkeypatch):
    monkeypatch.setattr(models,'get_model',lambda _: {'id':'fixture','path':'fixture.gguf'})
    monkeypatch.setattr(models,'runtime',lambda:{'gpu':False})
    monkeypatch.setattr(runtime,'OUTPUT_DIR',configured/'outputs')
    disposed=Mock();monkeypatch.setattr(runtime,'_dispose_server',disposed)
    monkeypatch.setattr(runtime,'_llama',lambda *args:'完整输出')
    assert runtime.complete('fixture',[{'role':'user','content':'测试'}])=='完整输出'
    assert disposed.call_count==0
    monkeypatch.setattr(runtime,'_llama',Mock(side_effect=runtime.PlannerOutputTruncated('输出截断')))
    with pytest.raises(runtime.PlannerOutputTruncated):runtime.complete('fixture',[{'role':'user','content':'测试'}])
    assert disposed.call_count==1 and runtime.status()['pid'] is None


def test_shared_model_cannot_be_deleted(configured):
    for model_id in ('local-gguf-shared', 'qwen35-9b-mmproj', 'llama-runtime'):
        with pytest.raises(ValueError,match='共享模型'):
            api.execute({'action':'delete','id':model_id})


def test_download_bundle_resumes_checksums_and_excludes_projectors_from_models(configured,monkeypatch):
    payloads={'/weight':b'GGUF'+b'model'*1024,'/projector':b'GGUF'+b'vision'*512}
    specs={
        'fixture':{'name':'测试模型','filename':'fixture.gguf','urls':['https://download.test/weight'],
                   'dependencies':['fixture-mmproj'],'description':'测试','license':'Apache-2.0'},
        'fixture-mmproj':{'name':'视觉组件','filename':'fixture-mmproj.gguf','urls':['https://download.test/projector'],
                         'kind':'projector','description':'测试组件','license':'Apache-2.0'},
    }
    for key,path in [('fixture','/weight'),('fixture-mmproj','/projector')]:
        specs[key].update(size=len(payloads[path]),sha256=hashlib.sha256(payloads[path]).hexdigest())
    monkeypatch.setattr(models,'ASSETS',specs)
    monkeypatch.setattr(models,'_tasks',{})
    monkeypatch.setattr(models,'runtime',lambda:{'gpu':False,'source':'测试组件'})
    requests=[]
    def upstream(request):
        raw=payloads[request.url.path];offset=int(request.headers.get('Range','bytes=0-')[6:-1]);requests.append((request.url.path,offset))
        return httpx.Response(206 if offset else 200,content=raw[offset:],
                              headers={'Content-Range':f'bytes {offset}-{len(raw)-1}/{len(raw)}'})
    http_client=httpx.Client;transport=httpx.MockTransport(upstream)
    monkeypatch.setattr(models.httpx,'Client',lambda **kwargs:http_client(transport=transport,**kwargs))
    models.ROOT.mkdir();models._target('fixture').with_suffix('.gguf.part').write_bytes(payloads['/weight'][:128])
    result=api.execute({'action':'download','id':'fixture','include_dependencies':True})
    assert result['assets']==['fixture','fixture-mmproj']
    with models._lock:threads=[item['thread'] for item in models._tasks.values()]
    for thread in threads:thread.join(timeout=5)
    assert not models._tasks
    assert ('/weight',128) in requests
    assert all(models._verified(key) for key in specs)
    assert models._target('fixture').read_bytes()==payloads['/weight']
    assert [row['id'] for row in models.ready_models()]==['fixture']
    found=browser_settings.assistant_request('fetch_assistant_models',{'request':{'baseUrl':'local://assistant'}},configured)
    assert found['models']==['fixture']
    assert next(row for row in models.catalog()['models'] if row['id']=='fixture')['vision_ready'] is True

    app = FastAPI()
    browser_workbench.install_routes(app, root=configured)
    with TestClient(app, client=('127.0.0.1', 1234)) as client:
        def command(action, **options):
            return client.post('/api/workbench/command/local_assistant', json={'request': {'action': action, **options}})

        with runtime._lock:
            assert command('delete', id='fixture').status_code == 400
        assert models._verified('fixture')
        assert command('delete', id='fixture').json()['deleted'] is True
        row = next(row for row in command('catalog').json()['models'] if row['id'] == 'fixture')
        assert (row['state'], row['received'], row['downloaded'], row['deletable']) == ('not_downloaded', 0, False, False)
        assert command('delete', id='fixture-mmproj').status_code == 400
        assert models._verified('fixture-mmproj')
        assert not models._target('fixture').with_suffix('.verified.json').exists()

        requests.clear()
        assert command('download', id='fixture', include_dependencies=True).json()['accepted']
        with models._lock:
            threads = [task['thread'] for task in models._tasks.values()]
        for worker in threads:
            worker.join(timeout=5)
        assert not models._tasks
        assert requests == [('/weight', 0)]
        assert all(models._verified(key) for key in specs)
        assert [row['id'] for row in models.ready_models()] == ['fixture']


def test_cancel_stream_and_delete_partial_model(configured, monkeypatch):
    asset_id = 'fixture'
    chunk = b'a' * 1024**2
    content = chunk * 2
    reached_second_chunk = threading.Event()
    release_stream = threading.Event()

    class SlowDownload(httpx.SyncByteStream):
        def __iter__(self):
            yield chunk
            reached_second_chunk.set()
            if release_stream.wait(5):
                yield chunk

    monkeypatch.setattr(models, 'ASSETS', {asset_id: {
        'name': '测试模型', 'filename': 'fixture.gguf', 'urls': ['https://download.test/weight'],
        'description': '测试', 'license': 'Apache-2.0', 'size': len(content),
        'sha256': hashlib.sha256(content).hexdigest(),
    }})
    monkeypatch.setattr(models, '_tasks', {})
    monkeypatch.setattr(models, 'runtime', lambda: {'gpu': False, 'source': '测试组件'})
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=SlowDownload()))
    client = httpx.Client
    monkeypatch.setattr(models.httpx, 'Client', lambda **kwargs: client(transport=transport, **kwargs))

    def row():
        return models.catalog()['models'][0]

    models.download_bundle(asset_id)
    worker = models._tasks[asset_id]['thread']
    try:
        assert reached_second_chunk.wait(5)
        assert api.execute({'action': 'cancel', 'id': asset_id, 'include_dependencies': True})['assets'] == [asset_id]
        assert row()['state'] == 'cancelling'
        assert not row()['deletable']
        with pytest.raises(ValueError, match='任务退出'):
            api.execute({'action': 'delete', 'id': asset_id})
        with pytest.raises(ValueError, match='正在取消下载'):
            models.download_bundle(asset_id)
    finally:
        release_stream.set()
        worker.join(timeout=5)

    assert (row()['state'], row()['received'], row()['deletable']) == ('cancelled', len(chunk), True)
    assert models._target(asset_id).with_suffix('.gguf.part').read_bytes() == chunk
    assert api.execute({'action': 'delete', 'id': asset_id})['deleted']
    assert (row()['state'], row()['received'], row()['deletable']) == ('not_downloaded', 0, False)
    assert not list(models.ROOT.iterdir())


def test_bundle_disk_budget_covers_components(configured,monkeypatch):
    from collections import namedtuple
    monkeypatch.setattr(models,'runtime',lambda:{'gpu':False})
    ids=['qwen35-9b-q4','qwen35-9b-mmproj']
    assert models.bundle_assets(ids[0])==ids
    disk=namedtuple('Disk','total used free')
    monkeypatch.setattr(models.shutil,'disk_usage',lambda _:disk(10**10,0,models.ASSETS[ids[0]]['size']+128*1024**2))
    start=Mock();monkeypatch.setattr(models,'start_download',start)
    with pytest.raises(ValueError,match='配套组件'):
        models.download_bundle(ids[0])
    start.assert_not_called()


def test_missing_runtime_and_remote_projector_filename(configured,monkeypatch):
    monkeypatch.setattr(models,'runtime',lambda:None)
    assert models.bundle_assets('qwen35-9b-q4')==['qwen35-9b-q4','qwen35-9b-mmproj','llama-runtime']
    projector=models.ASSETS['qwen35-9b-mmproj']
    assert models.download_urls(projector)[0].endswith('/'+projector['remote_filename'])
    assert projector['filename']!='mmproj-F16.gguf'


def test_heretic_download_catalog_and_projector_match(configured, monkeypatch):
    model_id = 'qwen35-9b-heretic'
    projector_id = 'qwen35-9b-heretic-mmproj'
    standard_id = 'qwen35-9b-mmproj'
    monkeypatch.setattr(models, 'runtime', lambda: {'gpu': True})
    rows = {row['id']: row for row in models.catalog()['models']}
    assert rows[model_id]['downloadable'] and rows[model_id]['supports_vision']
    assert [row['id'] for row in rows.values() if row['recommended']][:2] == [model_id, 'qwen35-9b-q4']
    assert rows[model_id]['dependencies'] == [projector_id]
    assert models.bundle_assets(model_id) == [model_id, projector_id]
    for asset_id in (model_id, projector_id):
        assert models.download_urls(models.ASSETS[asset_id])[0].startswith(
            'https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/'
        )
    heretic = models._target(projector_id)
    standard = models._target(standard_id)
    heretic.parent.mkdir()
    for projector in (heretic, standard):
        projector.touch()
    monkeypatch.setattr(models, 'gguf_info', lambda path: {
        'general.architecture': 'clip' if 'mmproj' in path.name.lower() else 'qwen35',
        'general.name': 'Qwen3.5 9B',
    })
    monkeypatch.setattr(models, '_verified', lambda asset_id: asset_id == standard_id)
    assert models.vision_projector(rows[model_id]) == str(heretic)
    assert models.vision_projector(rows['qwen35-9b-q4']) == str(standard)
    heretic.unlink()
    with pytest.raises(ValueError, match='未找到匹配'):
        models.vision_projector(rows[model_id])


def test_catalog_recommends_smaller_weights_for_limited_vram(configured, monkeypatch):
    monkeypatch.setattr(models, 'runtime', lambda: {'gpu': True, 'device_name': 'RTX 4060'})
    monkeypatch.setattr(gpu_runtime, 'model_vram', lambda device: {'device_name': device, 'total_bytes': 8 * 1024**3})
    rows = {row['id']: row for row in api.catalog()['models']}
    family = [row for row in rows.values() if row.get('version_group') == 'qwen35-9b-heretic']
    assert rows['qwen35-9b-heretic']['vram_fit']['status'] == 'insufficient'
    assert [row['version'] for row in family if row['vram_fit']['status'] == 'recommended'] == ['Q2_K']
    assert rows['qwen35-9b-heretic-bf16']['vram_fit']['status'] == 'insufficient'
    monkeypatch.setattr(gpu_runtime, 'model_vram', lambda device: None)
    assert not any('vram_fit' in row for row in api.catalog()['models'])


@pytest.mark.parametrize('mirror_has_asset', [True, False])
def test_variant_checks_mirror_only_on_download_and_uses_proxy_fallback(configured, monkeypatch, mirror_has_asset):
    model_id = 'qwen35-9b-heretic-q6-k'
    data = b'GGUF sample'
    spec = {**models.ASSETS[model_id], 'size': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    monkeypatch.setitem(models.ASSETS, model_id, spec)
    monkeypatch.setattr(models, 'runtime', lambda: {'gpu': False})
    monkeypatch.setattr(models, 'user_proxy', lambda _: 'http://127.0.0.1:7890')
    clients = []
    calls = []

    def response(request):
        calls.append(request.url)
        if request.url.path.endswith('/repo/files'):
            metadata = {'Path': spec['modelscope_filename'], 'Size': len(data), 'Sha256': spec['sha256']}
            return httpx.Response(200, json={'Data': {'Files': [metadata] if mirror_has_asset else []}})
        return httpx.Response(200, content=data)

    client = httpx.Client

    def make_client(**kwargs):
        clients.append(dict(kwargs))
        kwargs.pop('proxy', None)
        return client(transport=httpx.MockTransport(response), **kwargs)

    monkeypatch.setattr(models.httpx, 'Client', make_client)
    catalog = models.catalog()
    assert not calls
    defaults = [row for row in catalog['models'] if row['id'] in catalog['families']]
    assert len(defaults) == 6 and all(row['version'] for row in defaults)
    task = {'cancel': threading.Event()}
    models._download(model_id, task)
    assert models._verified(model_id)
    assert len(calls) == 2 and calls[0].path.endswith('/repo/files')
    assert clients[0]['trust_env'] is False and 'proxy' not in clients[0]
    if mirror_has_asset:
        assert calls[1].host == 'modelscope.cn' and len(clients) == 1
    else:
        assert calls[1].host == 'huggingface.co'
        assert clients[1]['proxy'] == 'http://127.0.0.1:7890'
    for default in ('qwen35-9b-heretic', 'qwen35-9b-q4'):
        assert len(models.download_urls(models.ASSETS[default])) == 1
        assert models.download_urls(models.ASSETS[default])[0].startswith('https://modelscope.cn/')


@pytest.mark.parametrize('failure', ['metadata-forbidden', 'metadata-invalid', 'stream-unavailable', 'stream-missing'])
def test_mirror_failure_keeps_partial_and_does_not_switch_to_proxy(configured, monkeypatch, failure):
    model_id = 'qwen35-9b-q6-k'
    payload = b'GGUF fixture'
    spec = {**models.ASSETS[model_id], 'size': len(payload),
            'sha256': hashlib.sha256(payload).hexdigest(),
            'probe_modelscope': failure.startswith('metadata')}
    monkeypatch.setitem(models.ASSETS, model_id, spec)
    urls = []

    def respond(request):
        assert request.url.host == 'modelscope.cn'
        if request.url.path.endswith('/repo/files'):
            if failure == 'metadata-forbidden':
                return httpx.Response(403)
            if failure == 'metadata-invalid':
                return httpx.Response(200, json={'Code': 500})
            return httpx.Response(200, json={'Code': 200, 'Data': {'Files': [
                {'Path': spec['filename'], 'Size': len(payload), 'Sha256': spec['sha256']}
            ]}})
        if failure == 'stream-unavailable':
            raise httpx.ReadTimeout('fixture timeout', request=request)
        return httpx.Response(404)

    def client(url):
        urls.append(url)
        return httpx.Client(transport=httpx.MockTransport(respond))

    monkeypatch.setattr(models, '_download_client', client)
    partial = models._target(model_id).with_suffix('.gguf.part')
    partial.parent.mkdir()
    partial.write_bytes(payload[:4])
    task = {'cancel': threading.Event()}
    models._download(model_id, task)
    assert urls == [models.download_urls(spec)[0]]
    assert partial.read_bytes() == payload[:4]
    assert task['status']['state'] == 'failed'
    assert '从魔塔重试' in task['status']['error']


def test_bundle_download_and_pause_only_affect_requested_models(configured, monkeypatch):
    monkeypatch.setattr(models, 'runtime', lambda: {'gpu': False})
    monkeypatch.setattr(models, '_tasks', {})
    monkeypatch.setattr(models.shutil, 'disk_usage', lambda _: Mock(free=100 * 1024**3))
    thread = Mock()
    monkeypatch.setattr(models.threading, 'Thread', thread)
    q4, q8, projector = 'qwen35-9b-q4', 'qwen35-9b-q8', 'qwen35-9b-mmproj'

    def requested():
        return {row['id'] for row in api.catalog()['models'] if row.get('download_requested')}

    assert models.download_bundle(q4)['assets'] == [q4, projector]
    assert set(models._tasks) == {q4, projector}
    assert requested() == {q4}
    assert models.cancel_bundle(q8)['assets'] == []
    assert not models._tasks[projector]['cancel'].is_set()

    assert models.download_bundle(q8)['assets'] == [q8, projector]
    assert thread.call_count == 3
    # 主模型下载结束后，发起任务的卡片仍跟踪尚未完成的配套组件。
    models._tasks.pop(q4)
    assert requested() == {q4, q8}
    with pytest.raises(ValueError, match='下载任务仍在运行'):
        models.delete_copy(q4)
    assert models.cancel_bundle(q4)['assets'] == [projector]
    assert not models._tasks[projector]['cancel'].is_set()
    assert requested() == {q8}
    assert set(models.cancel_bundle(q8)['assets']) == {q8, projector}
    assert not requested()
    assert all(task['cancel'].is_set() for task in models._tasks.values())
