"""图片创作真实路由、持久化、输入边界与 GPU 串行锁验收，不调用 GPU。"""

import base64
import io
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image

import app.image_studio as module
from app.image_studio import ImageRequest, ImageStudio
from app.process_lock import InterProcessLock
from app.qwen_workflow import (
    CLIP,
    MODEL,
    VAE,
    comfy_prompt,
    generation_size,
    prepare_native_references,
)


def png(size=(128, 96)):
    output = io.BytesIO()
    Image.new("RGB", size, "#d19952").save(output, format="PNG")
    return output.getvalue()


def test_image_page_relative_assets_are_served_without_starting_gpu(studio, monkeypatch):
    monkeypatch.setenv('MINIMAX_IMAGE_STUDIO_DIR', str(studio.directory))
    monkeypatch.setattr(module, 'ImageStudio', lambda _comfy: studio)
    app = FastAPI()
    module.install_routes(app, Mock())
    from app.browser_assets import asset_prefix
    from fastapi.staticfiles import StaticFiles
    prefix = asset_prefix(module.WEB_DIR)
    app.mount(prefix, StaticFiles(directory=str(module.WEB_DIR)))
    with TestClient(app) as client:
        page = client.get('/image-studio/')
        assert page.status_code == 200
        assert f'<base href="{prefix}/image-studio/">' in page.text
        assert page.headers['cache-control'] == 'no-store'
        for name, content_type in [('styles.css','text/css'), ('app.js','javascript'), ('viewport.js','javascript')]:
            response = client.get('/image-studio/' + name)
            assert response.status_code == 200, name
            assert content_type in response.headers['content-type']
        for name in ('image-studio/app.js', 'workflow-picker.js', 'workflow-picker.css',
                     'workflow-guides.js', 'workflow-examples.js', 'workflow-guide-assets/steps-image.svg'):
            assert client.get(prefix+'/'+name).status_code == 200, name
        assert client.get('/image-studio/../../config/control-panel-settings.json').status_code == 404
    studio.execute.assert_not_called()


def test_image_file_varies_origin_even_for_gallery_requests(studio, monkeypatch):
    from fastapi.middleware.cors import CORSMiddleware

    image_id = 'a' * 32
    studio.save('images', {'id': image_id})
    (studio.directory / f'{image_id}.png').write_bytes(png())
    monkeypatch.setattr(module, 'ImageStudio', lambda _comfy: studio)
    app = FastAPI()
    app.add_middleware(CORSMiddleware, allow_origins=['http://tauri.localhost'])
    module.install_routes(app, Mock())
    with TestClient(app) as client:
        path = f'/api/image-studio/images/{image_id}/file'
        gallery = client.get(path)
        imported = client.get(path, headers={'Origin':'http://tauri.localhost'})
        assert gallery.status_code == imported.status_code == 200
        assert 'origin' in gallery.headers['vary'].lower()
        assert imported.headers['access-control-allow-origin'] == 'http://tauri.localhost'
        assert gallery.content == imported.content == png()


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(module, "ROOT_DIR", tmp_path)
    monkeypatch.setattr('app.jobs.ROOT_DIR', tmp_path)
    info = {
        node["class_type"]: {}
        for node in comfy_prompt("probe", 512, 512, 1, 1, []).values()
    }
    for node, field, name in [
        ("UnetLoaderGGUF", "unet_name", MODEL),
        ("CLIPLoader", "clip_name", CLIP),
        ("VAELoader", "vae_name", VAE),
    ]:
        info[node] = {"input": {"required": {field: [[name]]}}}
    comfy = Mock(base_url="http://127.0.0.1:8190")
    comfy._get_json.return_value = info
    instance = ImageStudio(comfy, tmp_path / "images")
    instance.execute = Mock(return_value=png())
    instance.upload = Mock(return_value="reference.png")
    yield instance
    instance.executor.shutdown(wait=True)


def finished(studio, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        job = studio.get("jobs", job_id)
        if job["status"] in {"completed", "failed"}:
            return job
        time.sleep(0.02)
    raise AssertionError("隔离任务未完成")


def test_batch_outputs_are_persistent_and_keep_real_sampling_metadata(studio):
    job = studio.create(
        ImageRequest(prompt=" 橘猫 ", size="512x512", steps=8, seed=40, n=2)
    )
    result = finished(studio, job["id"])
    assert result["status"] == "completed", result
    assert result["completed"] == 2
    assert [image["seed"] for image in result["images"]] == [40, 41]
    assert all(image['elapsed_seconds'] >= 0 for image in result['images'])
    assert result["images"][0]["native_resolution"] is True
    assert Image.open(studio.image_path(result["images"][0]["id"])).size == (512, 512)
    restored = ImageStudio(studio.comfy, studio.directory)
    try:
        assert len(restored.list("images")) == 2
        assert restored.get("jobs", job["id"])["status"] == "completed"
    finally:
        restored.executor.shutdown()


def test_assistant_optimization_is_saved_before_gpu_and_preserves_original(studio,monkeypatch):
    optimized='A square photograph of a red ceramic mug.'
    monkeypatch.setattr(module,'optimize_image_prompt',lambda *args,**kwargs:{'prompt':optimized,
        'optimizer':{'source':'assistant','status':'completed','task':'t2i','name':'Test','model':'rewriter'},'reference_map':[]})
    job=studio.create(ImageRequest(prompt='原始红杯需求',size='512x512',steps=4,optimize_prompt=True))
    result=finished(studio,job['id'])
    assert result['status']=='completed'
    assert result['prompt']==result['raw_prompt']=='原始红杯需求'
    assert result['optimized_prompt']==result['generation_prompt']==optimized
    assert studio.execute.call_args.args[0]['4']['inputs']['prompt']==optimized
    assert result['images'][0]['raw_prompt']=='原始红杯需求'
    assert result['images'][0]['optimized_prompt']==optimized
    assert studio.get('images',result['images'][0]['id'])['prompt_optimizer']['source']=='assistant'


def test_optimizer_failure_never_prepares_models_or_calls_gpu(studio,monkeypatch):
    def broken(*args,**kwargs):raise ValueError('已配置的AI助手连接失败')

    monkeypatch.setattr(module,'optimize_image_prompt',broken)
    job=finished(studio,studio.create(ImageRequest(prompt='需要优化',size='512x512',optimize_prompt=True))['id'])
    assert job['status']=='failed' and job['phase']=='prompt_failed'
    assert job['raw_prompt']=='需要优化'
    studio.execute.assert_not_called();studio.upload.assert_not_called();studio.comfy.prepare_image_models.assert_not_called()


@pytest.mark.parametrize('assistant_state',['missing','disabled','incomplete'])
@pytest.mark.parametrize('editing',[False,True])
def test_optional_assistant_submits_original_to_backend(studio,monkeypatch,tmp_path,assistant_state,editing):
    import json
    from app import image_prompt_optimizer as optimizer
    from app.prompt_optimizer import load_assistant_providers

    providers_file=tmp_path/'providers.json'
    if assistant_state!='missing':
        providers_file.write_text(json.dumps([{'id':'unused','baseUrl':'https://example.test/v1',
            'defaultModel':'test','enabled':assistant_state!='disabled','encryptedKey':''}]),encoding='utf-8')
    monkeypatch.setattr(optimizer,'load_assistant_settings',lambda:{'enabled':True})
    monkeypatch.setattr(optimizer,'load_assistant_providers',lambda:load_assistant_providers(providers_file))
    monkeypatch.setattr(optimizer,'_provider_completion',lambda *_:pytest.fail('不可调用未配置的助手'))
    original='红色杯子，保持原有文字。'
    reference='data:image/png;base64,'+base64.b64encode(png((512,512))).decode() if editing else None
    monkeypatch.setattr(module,'ImageStudio',lambda _:studio)
    app=FastAPI()
    module.install_routes(app,Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        response=client.post('/api/image-studio/jobs',json={'prompt':original,'size':'512x512','steps':4,
            'optimize_prompt':True,'image':reference})
        assert response.status_code==202,response.text
        job=finished(studio,response.json()['id'])
    assert job['status']=='completed',job
    assert job['raw_prompt']==job['generation_prompt']==original
    assert job['optimized_prompt'] is None
    assert job['prompt_optimizer']=={'source':'original','status':'not_configured'}
    assert studio.execute.call_args.args[0]['4']['inputs']['prompt']==original
    assert studio.upload.call_count==int(editing)
    assert job['images'][0]['prompt_optimizer']['source']=='original'


def test_generation_error_after_skipping_optimizer_is_not_prompt_failure(studio,monkeypatch):
    from app import image_prompt_optimizer as optimizer
    monkeypatch.setattr(optimizer,'load_assistant_settings',lambda:{'enabled':False})
    studio.execute.side_effect=RuntimeError('测试后端生成失败')
    job=finished(studio,studio.create(ImageRequest(prompt='杯子',size='512x512',optimize_prompt=True))['id'])
    assert job['status']=='failed' and job['phase']=='failed'
    assert job['prompt_optimizer']['status']=='disabled'
    assert '测试后端生成失败' in job['error']


@pytest.mark.parametrize('editing', [False, True])
def test_openai_api_opt_in_returns_revised_prompt(studio, monkeypatch, editing):
    optimized='A photograph of a red ceramic mug.'
    monkeypatch.setattr(module,'optimize_image_prompt',lambda *args,**kwargs:{'prompt':optimized,
        'optimizer':{'source':'assistant','status':'completed'},'reference_map':[]})
    monkeypatch.setattr(module,'ImageStudio',lambda _:studio)
    app=FastAPI();module.install_routes(app,Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        if editing:
            response=client.post('/v1/images/edits',files={'image':('ref.png',png(),'image/png')},
                data={'prompt':'原始红杯需求','size':'512x512','steps':4,'optimize_prompt':'true'})
        else:
            response=client.post('/v1/images/generations',json={'prompt':'原始红杯需求','size':'512x512','steps':4,
                'extra_body':{'optimize_prompt':True}})
        assert response.status_code==200,response.text
        assert response.json()['data'][0]['revised_prompt']==optimized
        job=client.get('/api/image-studio/jobs/'+response.json()['job_id']).json()
        assert job['raw_prompt']=='原始红杯需求' and job['optimize_prompt'] is True
        assert optimized in studio.execute.call_args.args[0]['4']['inputs']['prompt']
        assert studio.execute.call_args.args[0]['4']['inputs']['prompt']==job['generation_prompt']


def test_delete_image_route_preserves_other_images_and_original_references(studio, monkeypatch):
    reference = "data:image/png;base64," + base64.b64encode(png()).decode()
    job = finished(studio, studio.create(ImageRequest(prompt="删除其中一张", size="512x512", n=2, image=[reference]))["id"])
    image, other = job["images"]
    monkeypatch.setattr(module, "ImageStudio", lambda _: studio)
    app = FastAPI()
    module.install_routes(app, Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        assert client.delete(f'/api/image-studio/images/{image["id"]}').status_code == 200
        assert client.get(image["url"]).status_code == 404
        assert client.get(other["url"]).status_code == 200
        assert client.delete(f'/api/image-studio/images/{image["id"]}').status_code == 404
        assert [item["id"] for item in client.get('/api/image-studio/images').json()["images"]] == [other["id"]]
        saved_job = client.get(f'/api/image-studio/jobs/{job["id"]}').json()
        assert [item["id"] for item in saved_job["images"]] == [other["id"]]
        assert client.get(saved_job["references"][0]["url"]).status_code == 200
        assert studio.work_items()[0]["filename"] == f'{other["id"]}.png'
        # 批量任务随后保存旧快照，也不能在画廊重新显示已删除的图片。
        studio.save("jobs", job)
        listed = client.get('/api/image-studio/jobs').json()["jobs"]
        assert [item["id"] for item in listed[0]["images"]] == [other["id"]]
        assert client.delete(f'/api/image-studio/images/{other["id"]}').status_code == 200
        assert client.get('/api/image-studio/jobs').json()['jobs'] == []
        assert client.get(saved_job['references'][0]['url']).status_code == 200
        # 迟到快照和旧版留下的空任务都不能重新占位。
        studio.save('jobs', job)
        assert client.get('/api/image-studio/jobs').json()['jobs'] == []


def test_empty_completed_jobs_do_not_consume_recent_limit(studio):
    image_id = 'd' * 32
    studio.save('images', {'id': image_id, 'job_id': 'kept'})
    studio.save('jobs', {'id': 'kept', 'status': 'completed', 'created_at': 0,
                         'images': [{'id': image_id}]})
    for index in range(5):
        studio.save('jobs', {'id': f'empty-{index}', 'status': 'completed',
                             'created_at': index + 1, 'images': []})
    assert [job['id'] for job in studio.list('jobs', limit=1)] == ['kept']


def test_image_waits_for_the_same_cross_process_gpu_lock(studio, tmp_path):
    with InterProcessLock(tmp_path / "runtime/clone-gpu.lock", 1):
        job = studio.create(ImageRequest(prompt="等待视频完成", size="512x512"))
        time.sleep(0.15)
        assert studio.get("jobs", job["id"])["status"] == "queued"
        studio.comfy.ensure_running.assert_not_called()
    assert finished(studio, job["id"])["status"] == "completed"


def video_manager(studio):
    from app.jobs import JobManager
    manager = JobManager.__new__(JobManager)
    manager._lock = threading.Lock()
    manager._jobs, manager._job_order, manager._prompt_ids = {}, {}, {}
    manager._next_order = 0
    manager._executor = ThreadPoolExecutor(max_workers=1)
    manager._store, manager._library = Mock(), Mock()
    manager._store.generation_tail_seconds.return_value = 0
    manager._comfy = studio.comfy
    manager._queue_upscale = None
    return manager


def test_current_image_batch_finishes_then_unloads_then_video_then_queued_image(studio, tmp_path, monkeypatch):
    import app.jobs as jobs_module
    from app import config
    from app.gpu_scheduler import videos_pending
    monkeypatch.setattr(config, 'OUTPUT_DIR', tmp_path)
    monkeypatch.setattr(jobs_module, 'free_gpu_cache_after_task', lambda: False)
    monkeypatch.setattr(jobs_module, 'promote_generated_video', lambda *args: tmp_path / 'video.mp4')
    manager = video_manager(studio)
    image_started, finish_image = threading.Event(), threading.Event()
    video_started, finish_video = threading.Event(), threading.Event()
    events = []
    def image(graph, job):
        events.append('image')
        if len(events) == 1:
            image_started.set()
            assert finish_image.wait(5)
        return png()
    def video(prompt, **kwargs):
        events.append('video')
        kwargs['on_submitted']('video-prompt')
        video_started.set()
        assert finish_video.wait(5)
        return tmp_path / 'video.mp4'
    studio.execute.side_effect = image
    studio.comfy.run_prompt.side_effect = video
    studio.comfy.release_models_for_switch.side_effect = lambda: events.append('unload')
    try:
        first = studio.create(ImageRequest(prompt='当前图片批次', size='512x512', n=2))
        assert image_started.wait(5)
        next_image = studio.create(ImageRequest(prompt='视频后生图', size='512x512'))
        job = manager.create({'prompt': 'Lake', 'resolution': '0.2MP 16:9 - 608x352', 'duration': 2})
        assert videos_pending(tmp_path)
        assert not video_started.is_set()
        studio.comfy.release_models_for_switch.assert_not_called()
        finish_image.set()
        assert video_started.wait(5)
        assert finished(studio, first['id'])['status'] == 'completed'
        assert events == ['image', 'image', 'unload', 'video']
        assert studio.get('jobs', next_image['id'])['status'] == 'queued'
        finish_video.set()
        manager._executor.shutdown(wait=True)
        assert manager.get(job.id).status == 'done'
        assert finished(studio, next_image['id'])['status'] == 'completed'
        assert events == ['image', 'image', 'unload', 'video', 'unload', 'image']
        assert not videos_pending(tmp_path)
        studio.comfy.free_memory.assert_not_called()
    finally:
        finish_image.set()
        finish_video.set()
        manager._executor.shutdown(wait=True)


def test_consecutive_image_tasks_do_not_release_models(studio):
    for _ in range(2):
        assert finished(studio, studio.create(ImageRequest(prompt='连续生图', size='512x512'))['id'])['status'] == 'completed'
    studio.comfy.free_memory.assert_not_called()
    studio.comfy.release_cache_between_jobs.assert_not_called()
    studio.comfy.release_models_for_switch.assert_not_called()


def test_video_hands_off_to_image_before_next_queued_video(studio, tmp_path, monkeypatch):
    import app.jobs as jobs_module
    from app import config
    monkeypatch.setattr(config, 'OUTPUT_DIR', tmp_path)
    monkeypatch.setattr(jobs_module, 'promote_generated_video', lambda *args: tmp_path / 'video.mp4')
    manager = video_manager(studio)
    video_started, allow_video = threading.Event(), threading.Event()
    image_started, allow_image = threading.Event(), threading.Event()
    events = []
    def video(prompt, **kwargs):
        events.append('video')
        kwargs['on_submitted']('video-prompt')
        if len(events) == 1:
            video_started.set()
            assert allow_video.wait(5)
        return tmp_path / 'video.mp4'
    def image(graph, job):
        events.append('image')
        image_started.set()
        assert allow_image.wait(5)
        return png()
    studio.comfy.run_prompt.side_effect = video
    studio.execute.side_effect = image
    studio.comfy.release_models_for_switch.side_effect = lambda: events.append('unload')
    request = {'prompt': 'Lake', 'resolution': '0.2MP 16:9 - 608x352', 'duration': 2}
    try:
        first = manager.create(request)
        assert video_started.wait(5)
        second = manager.create(request)
        picture = studio.create(ImageRequest(prompt='视频后先生成图片', size='512x512'))
        deadline = time.monotonic() + 5
        while not list((tmp_path / 'runtime/image-priority').glob('*.json')):
            assert time.monotonic() < deadline
            time.sleep(0.01)
        assert not image_started.is_set()
        studio.comfy.release_models_for_switch.assert_not_called()
        allow_video.set()
        assert image_started.wait(5)
        assert events == ['video', 'unload', 'image']
        assert manager.get(first.id).status == 'done'
        assert manager.get(second.id).status == 'queued'
        allow_image.set()
        manager._executor.shutdown(wait=True)
        assert manager.get(second.id).status == 'done'
        assert finished(studio, picture['id'])['status'] == 'completed'
        assert events == ['video', 'unload', 'image', 'unload', 'video']
        studio.comfy.free_memory.assert_not_called()
        studio.comfy.release_cache_between_jobs.assert_not_called()
    finally:
        allow_video.set()
        allow_image.set()
        manager._executor.shutdown(wait=True)


def test_video_to_image_cleanup_failure_stops_image_execution(studio, tmp_path):
    from app.gpu_scheduler import mark_video_models
    mark_video_models(tmp_path)
    studio.comfy.release_models_for_switch.side_effect = RuntimeError('视频模型释放失败')
    result = finished(studio, studio.create(ImageRequest(prompt='等待视频释放', size='512x512'))['id'])
    assert result['status'] == 'failed' and '视频模型释放失败' in result['error']
    studio.execute.assert_not_called()
    assert (tmp_path / 'runtime/video-model-resident.json').exists()


def test_queued_video_cancellation_and_submit_failure_do_not_block_images(studio, tmp_path, monkeypatch):
    from app import config
    from app.gpu_scheduler import videos_pending
    monkeypatch.setattr(config, 'OUTPUT_DIR', tmp_path)
    manager = video_manager(studio)
    manager._executor.shutdown(wait=True)
    manager._executor = Mock()
    request = {'prompt': 'Lake', 'resolution': '0.2MP 16:9 - 608x352', 'duration': 2}
    job = manager.create(request)
    assert videos_pending(tmp_path)
    manager.cancel(job.id)
    assert not videos_pending(tmp_path)
    manager._executor.submit.side_effect = RuntimeError('executor stopped')
    with pytest.raises(RuntimeError, match='executor stopped'):
        manager.create(request)
    assert not videos_pending(tmp_path)
    assert finished(studio, studio.create(ImageRequest(prompt='取消后可生图', size='512x512'))['id'])['status'] == 'completed'


def test_reference_edit_uses_the_prepared_canvas_and_qwen_latent(studio):
    reference = "data:image/png;base64," + base64.b64encode(png()).decode()
    result = finished(
        studio,
        studio.create(
            ImageRequest(prompt="更换背景", size="512x512", image=[reference])
        )["id"],
    )
    assert result["status"] == "completed", result
    graph = studio.execute.call_args.args[0]
    assert graph["6"]["inputs"]["latent_image"] == ["4", 2]
    assert graph["4"]["inputs"]["images.image_1"] == ["21", 0]
    assert graph["9"]["inputs"]["device"] == "cpu"
    assert Image.open(io.BytesIO(studio.upload.call_args.args[0])).size == (512, 512)


def test_original_references_survive_restart_and_are_served_in_order(studio, monkeypatch):
    raw = [png((128, 96)), png((96, 128))]
    job = studio.create(ImageRequest(
        prompt="恢复原始输入", size="512x512", steps=8, seed=0, n=2,
        image=["data:image/png;base64," + base64.b64encode(item).decode() for item in raw],
    ))
    assert finished(studio, job["id"])["status"] == "completed"
    restored = ImageStudio(studio.comfy, studio.directory)
    try:
        monkeypatch.setattr(module, "ImageStudio", lambda _: restored)
        app = FastAPI()
        module.install_routes(app, Mock(_comfy=studio.comfy))
        with TestClient(app) as client:
            saved = client.get(f'/api/image-studio/jobs/{job["id"]}').json()
            assert saved["prompt"] == "恢复原始输入" and saved["seed"] == 0
            assert saved["total"] == 2 and saved["reference_count"] == 2
            for index, reference in enumerate(saved["references"]):
                response = client.get(reference["url"])
                assert response.status_code == 200
                assert Image.open(io.BytesIO(response.content)).size == [(128, 96), (96, 128)][index]
            assert client.get(f'/api/image-studio/jobs/{job["id"]}/references/-1').status_code == 404
            assert client.get(f'/api/image-studio/jobs/{job["id"]}/references/2').status_code == 404
            restored.reference_path(job["id"], 0).unlink()
            assert client.get(saved["references"][0]["url"]).status_code == 404
            assert client.get('/api/image-studio/jobs/missing/references/0').status_code == 404
    finally:
        restored.executor.shutdown()


def test_backend_failure_and_interrupted_jobs_are_explicit(studio):
    studio.execute.side_effect = RuntimeError("显存不足")
    result = finished(studio, studio.create(ImageRequest(prompt="猫"))["id"])
    assert result["status"] == "failed" and "显存不足" in result["error"]
    interrupted = {**result, "id": "interrupted", "status": "running", "images": []}
    studio.save("jobs", interrupted)
    restored = ImageStudio(studio.comfy, studio.directory)
    try:
        assert "重启" in restored.get("jobs", "interrupted")["error"]
        assert restored.get("jobs", "interrupted")["status"] == "failed"
    finally:
        restored.executor.shutdown()


@pytest.mark.parametrize(
    "data",
    [
        {"prompt": " "},
        {"prompt": "猫", "size": "99999x99999"},
        {"prompt": "猫", "model": "unknown"},
        {"prompt": "猫", "image": ["http://invalid/image.png"]},
        {"prompt": "猫", "image": ["data:image/png;base64,invalid"]},
    ],
)
def test_invalid_requests_never_create_gpu_tasks(studio, data):
    with pytest.raises(HTTPException):
        studio.create(ImageRequest(**data))
    assert studio.list("jobs") == []


def test_public_routes_openai_base64_and_file_boundaries(studio, monkeypatch):
    monkeypatch.setattr(module, "ImageStudio", lambda _: studio)
    app = FastAPI()
    module.install_routes(app, Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        response = client.post(
            "/v1/images/generations",
            json={"prompt": "猫", "size": "512x512", "response_format": "b64_json"},
        )
        assert response.status_code == 200, response.text
        assert Image.open(
            io.BytesIO(base64.b64decode(response.json()["data"][0]["b64_json"]))
        ).size == (512, 512)
        assert client.get("/api/image-studio/images/missing/file").status_code == 404
        assert client.get("/v1/models").json()["data"][0]["id"] == MODEL
        before = len(studio.list("jobs"))
        assert (
            client.post(
                "/v1/images/generations",
                json={"prompt": "猫", "response_format": "unknown"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/api/image-studio/jobs", json={"prompt": "猫", "n": 9}
            ).status_code
            == 422
        )
        assert (
            client.post(
                "/v1/images/edits",
                files={"image": ("ref.png", png(), "image/png")},
                data={"prompt": "猫", "n": 99},
            ).status_code
            == 422
        )
        assert len(studio.list("jobs")) == before


@pytest.mark.parametrize("field", ["image", "image[]"])
def test_edit_api_keeps_parameters_and_uses_shared_task_archive(studio, monkeypatch, field):
    monkeypatch.setattr(module, "ImageStudio", lambda _: studio)
    app = FastAPI()
    module.install_routes(app, Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        result = client.post('/v1/images/edits', files=[(field, ('reference.png', png(), 'image/png'))],
                             data={'prompt': 'API 编辑参数核验', 'model': 'qwen-image-2.1',
                                   'size': '512x512', 'steps': 4, 'seed': 0, 'n': 2}).json()
        job = client.get(f'/api/image-studio/jobs/{result["job_id"]}').json()
        assert job['steps'] == 4 and job['seed'] == 0 and job['reference_count'] == 1
        assert job['status'] == 'completed' and job['completed'] == 2
        assert client.get('/api/image-studio/jobs').json()['jobs'][0]['id'] == job['id']
        gallery = client.get('/api/image-studio/images').json()['images']
        assert {item['id'] for item in gallery} == {item['id'] for item in job['images']}
        assert {item['id'] for item in studio.work_items()} == {item['id'] for item in gallery}
        assert [item['seed'] for item in job['images']] == [0, 1]
        assert all(item['steps'] == 4 for item in job['images'])
        assert all(client.get(item['url']).status_code == 200 for item in result['data'])


@pytest.mark.parametrize('fields', [{'steps': 0}, {'steps': 81}, {'seed': -1}])
def test_edit_api_rejects_unsupported_parameters_before_queueing(studio, monkeypatch, fields):
    monkeypatch.setattr(module, "ImageStudio", lambda _: studio)
    app = FastAPI()
    module.install_routes(app, Mock(_comfy=studio.comfy))
    with TestClient(app) as client:
        response = client.post('/v1/images/edits', files={'image': ('ref.png', png(), 'image/png')},
                               data={'prompt': '校验无效输入', **fields})
        assert response.status_code == 422
        assert studio.list('jobs') == []


def test_native_2k_budget_and_reference_alignment():
    assert generation_size(2048, 2048) == (2048, 2048)
    assert generation_size(4096, 4096) == (2048, 2048)
    prepared, aligned = prepare_native_references(
        [png((320, 640)), png((800, 800))], 768, 1344
    )
    assert aligned
    assert Image.open(io.BytesIO(prepared[0])).size == (768, 1344)
    assert Image.open(io.BytesIO(prepared[1])).size == (800, 800)


def test_transparent_result_is_saved_as_rgba_in_the_shared_archive(studio, monkeypatch):
    def transparent(raw):
        image = Image.open(io.BytesIO(raw)).convert('RGBA')
        image.putalpha(128)
        output = io.BytesIO()
        image.save(output, format='PNG')
        return output.getvalue()
    monkeypatch.setattr('app.image_background.prepare_model', lambda *_: None)
    monkeypatch.setattr('app.image_background.make_transparent', transparent)
    job = finished(studio, studio.create(ImageRequest(prompt='透明图', transparent=True, size='512x512'))['id'])
    assert job['status'] == 'completed', job
    image = Image.open(studio.image_path(job['images'][0]['id']))
    assert image.mode == 'RGBA' and image.getchannel('A').getextrema() == (128, 128)
    assert studio.work_items()[0]['transparent'] is True
