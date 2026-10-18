"""图片创作真实路由、持久化、输入边界与 GPU 串行锁验收，不调用 GPU。"""

import base64
import io
import time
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


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setattr(module, "OUTPUT_DIR", tmp_path)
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
    def broken(*args,**kwargs):raise ValueError('请先在设置配置AI助手')

    monkeypatch.setattr(module,'optimize_image_prompt',broken)
    job=finished(studio,studio.create(ImageRequest(prompt='需要优化',size='512x512',optimize_prompt=True))['id'])
    assert job['status']=='failed' and job['phase']=='prompt_failed'
    assert job['raw_prompt']=='需要优化'
    studio.execute.assert_not_called();studio.upload.assert_not_called();studio.comfy.prepare_image_models.assert_not_called()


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


def test_image_waits_for_the_same_cross_process_gpu_lock(studio, tmp_path):
    with InterProcessLock(tmp_path / "runtime/clone-gpu.lock", 1):
        job = studio.create(ImageRequest(prompt="等待视频完成", size="512x512"))
        time.sleep(0.15)
        assert studio.get("jobs", job["id"])["status"] == "queued"
        studio.comfy.ensure_running.assert_not_called()
    assert finished(studio, job["id"])["status"] == "completed"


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
