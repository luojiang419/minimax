"""PE 独立路由、模型资源、失败和显存交接的合同验证。"""
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import minimax_image_pe as pe
from app.image_model_api import reference_limits, resolve_workflow
from app.image_studio import ImageRequest, ImageStudio, ImageJobCanceled
from app.workflow_center import Center

ROOT = Path(__file__).resolve().parents[1]


def test_workflow_routes_pe_as_dependency_not_conditioning_encoder(tmp_path, monkeypatch):
    center = Center(ROOT)
    catalog = center.catalog()
    workflow = next(w for w in catalog['presets'] if w['id'] == pe.WORKFLOW_ID)
    resource = next(r for r in catalog['resources'] if r['id'] == pe.RESOURCE_ID)
    assert reference_limits(workflow) == (0, 16)
    assert workflow['encoder'] == 'minimax-image-encoder'
    assert workflow['dependencies'] == [pe.RESOURCE_ID]
    assert resource['bytes'] == pe.SIZE and resource['sha256'] == pe.SHA256
    assert all(pe.REVISION in url for url in resource['urls'])
    # 隔离用户的外部模型/网络盘引用，测试缺件时也精确选择 PE 并加入自动下载。
    (tmp_path / 'scripts').mkdir()
    isolated = {'resources': [r for r in catalog['resources'] if r['id'] in {
        'minimax-image-main', 'minimax-image-encoder', 'minimax-image-vae', pe.RESOURCE_ID}], 'presets': [workflow]}
    (tmp_path / 'scripts/workflow-model-catalog.json').write_text(json.dumps(isolated), encoding='utf-8')
    monkeypatch.setattr('app.config.COMFY_DIR', tmp_path / 'vendor/ComfyUI')
    result = resolve_workflow(ImageRequest(model='workflow:' + pe.WORKFLOW_ID, prompt='a red cup'), tmp_path, 0)
    assert pe.selected(result['settings'])
    assert Path(result['settings']['components']['clip']).name != pe.MODEL
    assert pe.RESOURCE_ID in result['settings']['pending_workflow_resources']


def test_pe_reference_requests_keep_upload_order(tmp_path, monkeypatch):
    import app.image_studio as mod
    import app.image_model_api as api
    monkeypatch.setattr(mod, 'ROOT_DIR', tmp_path)
    monkeypatch.setattr(api, 'resolve_workflow', lambda *args: {
        'id': pe.WORKFLOW_ID, 'name': 'PE', 'family': 'minimax-image',
        'settings': {'workflow_id': pe.WORKFLOW_ID}, 'steps': 6, 'cfg': 1,
    })
    monkeypatch.setattr(mod, 'decode_reference', lambda value, **kwargs: value.encode())
    monkeypatch.setattr(Center, 'check_family', lambda *a: None)
    studio = ImageStudio(Mock(), tmp_path / 'studio')
    try:
        studio.executor.submit = Mock()
        job = studio.create(ImageRequest(prompt='edit these', workflow_id=pe.WORKFLOW_ID, image=['first','second']))
        assert job['reference_count'] == 2
        assert studio.executor.submit.call_args.args[2] == [b'first', b'second']
    finally:
        studio.executor.shutdown(wait=True)


@pytest.mark.parametrize('failure', [None, RuntimeError('backend failure'), ImageJobCanceled()])
def test_expansion_records_result_and_releases_gpu_even_on_failure(monkeypatch, failure):
    monkeypatch.setattr(Center, 'resources', lambda *a, **kw: {pe.RESOURCE_ID: {'ready': True, 'path': 'pe.safetensors'}})
    monkeypatch.setattr('app.external_models.alias_path', lambda *a: 'external/pe.safetensors')
    studio = Mock()
    studio.execute.return_value = 'A red ceramic cup on a wooden table in soft light.'
    studio.execute.side_effect = failure
    job = {'id': 'test', 'prompt': 'a red cup', 'seed': 0}
    if failure:
        with pytest.raises(type(failure)):
            pe.expand(studio, job, 2048, 2048)
        assert job['prompt_optimizer']['status'] == 'failed'
        assert 'optimized_prompt' not in job
    else:
        pe.expand(studio, job, 2048, 2048)
        assert job['optimized_prompt'].startswith('A red ceramic cup')
        assert job['prompt_optimizer']['source'] == 'minimax-heretic-pe'
        graph = studio.execute.call_args.args[0]
        assert graph['1']['inputs']['clip_name'] == 'external/pe.safetensors'
        assert studio.execute.call_args.kwargs['text_output'] is True
    studio.comfy.release_models_for_switch.assert_called_once_with()


@pytest.mark.parametrize('result', ['', None, '<think>reasoning', 'A sign without the requested text'])
def test_invalid_pe_output_never_reaches_image_generation(result):
    with pytest.raises(ValueError):
        pe.validate_result(result, 'A sign with text "OPEN"')


def test_reference_expansion_reads_images_in_order_and_validates_roles():
    prompt = '使用参考图1的杯子和参考图2的背景'
    nodes = pe.graph(prompt, 2048, 2048, reference_names=['first.png', 'second.png'])
    assert nodes['21']['inputs']['image'] == 'first.png'
    assert nodes['22']['inputs']['image'] == 'second.png'
    assert nodes['42']['inputs'] == {'image1': ['21', 0], 'image2': ['22', 0]}
    assert nodes['10']['inputs']['image'] == ['42', 0]
    assert '<Picture 1>' in nodes['10']['inputs']['prompt']
    assert pe.validate_result('Use <image1> and <Picture 2>.', prompt, 2) == 'Use <Picture 1> and <Picture 2>.'
    for result in ('Use <Picture 1>.', 'Use <Picture 1>, <Picture 2>, and <Picture 3>.'):
        with pytest.raises(ValueError, match='参考图编号'):
            pe.validate_result(result, prompt, 2)


@pytest.mark.parametrize('preview', [{'text': ['A red cup on a wooden table.']}, {}])
def test_execute_expansion_reads_comfy_preview_text(tmp_path, monkeypatch, preview):
    monkeypatch.setattr('websockets.sync.client.connect', Mock(side_effect=OSError('no socket')))
    monkeypatch.setattr('app.image_studio.time.sleep', lambda *_: None)
    comfy = Mock(base_url='http://127.0.0.1:8188')
    comfy._post_json.return_value = {'prompt_id': 'expansion'}
    comfy._get_json.return_value = {'expansion': {
        'status': {'status_str': 'success'},
        'outputs': {'8': preview},
    }}
    studio = ImageStudio(comfy, tmp_path / 'studio')
    studio.save = Mock()
    try:
        job = {'id': 'pe-preview'}
        if preview:
            assert studio.execute(pe.graph('a red cup', 2048, 2048), job, text_output=True) == preview['text'][0]
            assert job['phase'] == 'prompt'
        else:
            with pytest.raises(RuntimeError, match='没有扩写文本'):
                studio.execute(pe.graph('a red cup', 2048, 2048), job, text_output=True)
    finally:
        studio.executor.shutdown(wait=True)
