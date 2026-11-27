"""升级迁移、8/12/16GB选择、手动偏好、VSA清理和按需资源准备。"""
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.external_models import atomic_json
from app.h3_auto_acceleration import ensure_policy, automatic_default, cleanup_retired_vsa, REFERENCE_WORKFLOW
from app.h3_vsa import VSA_MODEL
from app.workflow_center import Center
from tests.test_workflow_center import weight


def runtime(root):
    path = root/'vendor/ComfyUI/main.py';path.parent.mkdir(parents=True, exist_ok=True);path.write_text('')
    return path.parent


@pytest.mark.parametrize(('vram', 'references'), [(8, REFERENCE_WORKFLOW), (12, REFERENCE_WORKFLOW),
                                                (16, '__legacy__'), (24, '__legacy__')])
def test_upgrade_migrates_old_vsa_and_selects_mode_compatible_defaults(tmp_path, vram, references):
    runtime(tmp_path)
    settings = {'acceleration_mode': 'vsa_4step', 'default_steps': 4, 'other': 'preserve'}
    atomic_json(tmp_path/'config/control-panel-settings.json', settings)
    atomic_json(tmp_path/'config/workflow-center.json', {'defaults': {'视频': 'old-user-flow'}})
    plan = ensure_policy(tmp_path, vram_gb=vram)
    saved = json.loads((tmp_path/'config/control-panel-settings.json').read_text())
    assert saved['acceleration_mode'] == 'sage_attention' and saved['default_steps'] == 12
    assert saved['other'] == 'preserve'
    assert automatic_default(tmp_path, 'references', state=plan) == references
    assert automatic_default(tmp_path, 'keyframes', state=plan) == '__legacy__'
    assert json.loads((tmp_path/'config/workflow-center.json').read_text(encoding='utf-8'))['defaults']['视频'] == 'old-user-flow'


def test_explicit_vsa_selection_survives_subsequent_startups(tmp_path):
    comfy = runtime(tmp_path)
    ensure_policy(tmp_path, vram_gb=8)
    atomic_json(tmp_path/'config/control-panel-settings.json', {'acceleration_mode': 'vsa_4step'})
    model = comfy/'models/diffusion_models'/VSA_MODEL;model.parent.mkdir(parents=True);model.write_bytes(b'keep')
    plan = ensure_policy(tmp_path, vram_gb=8)
    assert not plan['automatic'] and plan['manual']
    assert automatic_default(tmp_path, 'references', state=plan) is None
    assert cleanup_retired_vsa(tmp_path)['cleanup_done'] and model.read_bytes() == b'keep'
    assert ensure_policy(tmp_path, vram_gb=8)['manual']


def test_unknown_gpu_does_not_select_reference_model_and_malformed_config_is_preserved(tmp_path):
    runtime(tmp_path)
    assert not ensure_policy(tmp_path, vram_gb=None)['automatic']
    path = tmp_path/'config/control-panel-settings.json';path.write_text('{broken')
    assert not ensure_policy(tmp_path, vram_gb=8)['automatic']
    assert path.read_text() == '{broken'


def test_remote_client_does_not_use_client_gpu(tmp_path, monkeypatch):
    runtime(tmp_path)
    atomic_json(tmp_path/'config/control-panel-settings.json', {'generation_engine': 'local', 'compute_node_enabled': True,
                                                               'acceleration_mode': 'vsa_4step'})
    detect = Mock(side_effect=AssertionError('client GPU must not be probed'))
    monkeypatch.setattr('app.h3_auto_acceleration.gpu_memory_total_gb', detect)
    assert not ensure_policy(tmp_path, desktop=True)['automatic']
    assert json.loads((tmp_path/'config/control-panel-settings.json').read_text())['acceleration_mode'] == 'sage_attention'


def test_cleanup_is_deferred_while_busy_then_removes_only_known_assets(tmp_path, monkeypatch):
    comfy = runtime(tmp_path);ensure_policy(tmp_path, vram_gb=8)
    model = comfy/'models/diffusion_models'/VSA_MODEL;model.parent.mkdir(parents=True);model.write_bytes(b'vsa')
    normal = model.parent/'normal-ref2va.safetensors';normal.write_bytes(b'keep-normal')
    node = comfy/'custom_nodes/minimax_fasth3_vsa/nodes.py';node.parent.mkdir(parents=True);node.write_bytes(b'node')
    extra = node.parent/'user-notes.txt';extra.write_text('keep-user-file')
    atomic_json(tmp_path/'scripts/h3-vsa-models.json', {'size': 3, 'nodes': {'files': {
        'custom_nodes/minimax_fasth3_vsa/nodes.py': hashlib.sha256(b'node').hexdigest()}}})
    monkeypatch.setattr('app.h3_vsa._check_gates', lambda *_: None)
    busy = Mock(return_value=True);monkeypatch.setattr('app.gpu_scheduler.videos_pending', busy)
    assert not cleanup_retired_vsa(tmp_path)['cleanup_done'] and model.exists()
    busy.return_value = False
    state = cleanup_retired_vsa(tmp_path)
    assert state['cleanup_done'] and not model.exists() and not node.exists()
    assert normal.read_bytes() == b'keep-normal' and extra.read_text() == 'keep-user-file'
    model.write_bytes(b'user-redownloaded')
    assert cleanup_retired_vsa(tmp_path)['cleanup_done'] and model.exists()


def test_changed_global_workflow_stops_automatic_default(tmp_path):
    runtime(tmp_path);ensure_policy(tmp_path, vram_gb=12)
    atomic_json(tmp_path/'config/workflow-center.json', {'defaults': {'视频': 'manual-flow'}})
    assert not ensure_policy(tmp_path, vram_gb=12)['automatic']


def test_cleanup_accepts_published_legacy_nodes_but_preserves_user_changes(tmp_path):
    comfy = runtime(tmp_path);ensure_policy(tmp_path, vram_gb=16)
    node = comfy/'custom_nodes/minimax_fasth3_vsa/nodes.py'
    node.parent.mkdir(parents=True);node.write_bytes(b'legacy-node\n')
    other = node.with_name('vsa.py');other.write_bytes(b'user changes')
    key = 'custom_nodes/minimax_fasth3_vsa/'
    atomic_json(tmp_path/'scripts/h3-vsa-models.json', {'nodes': {'files': {
        key+'nodes.py': hashlib.sha256(b'current-node\r\n').hexdigest(),
        key+'vsa.py': hashlib.sha256(b'published-vsa').hexdigest()}},
        'retired_node_files': {key+'nodes.py': hashlib.sha256(b'legacy-node\n').hexdigest()}})
    assert cleanup_retired_vsa(tmp_path)['cleanup_done']
    assert not node.exists() and other.read_bytes() == b'user changes'


def test_auto_reference_recipe_uses_validated_offload_with_large_host_ram(tmp_path, monkeypatch):
    from app.comfy_client import _build_comfy_command
    from types import SimpleNamespace
    runtime(tmp_path);ensure_policy(tmp_path, vram_gb=8)
    monkeypatch.setattr('app.comfy_client.ROOT_DIR', tmp_path)
    monkeypatch.setattr('app.h3_dependencies.load_manifest', lambda *_: {'launch_args': []})
    monkeypatch.setattr('app.h3_memory.gpu_memory_total_gb', lambda: 8)
    monkeypatch.setattr('app.comfy_client.psutil.virtual_memory', lambda: SimpleNamespace(total=128*1024**3))
    command = _build_comfy_command()
    assert '--disable-pinned-memory' in command and '--fast-disk' in command


def test_missing_optional_vsa_can_enter_preparation_but_strict_execution_still_rejects():
    from app.comfy_client import ComfyClient
    from app.config import UNBOUNDED_SCHEDULER_NODE_CLASS
    client = ComfyClient.__new__(ComfyClient)
    info = {name: {} for name in ['MiniMaxH3ImageToVideo', 'MiniMaxH3ReferenceToVideo', 'UNETLoader',
        'CLIPLoader', 'VAELoader', 'VAEDecodeAudio', 'CreateVideo', 'SaveVideo', UNBOUNDED_SCHEDULER_NODE_CLASS]}
    client._get_json = Mock(return_value=info)
    assert not client.check_h3_nodes(acceleration_mode='vsa_4step', nsfw_enabled=False)['ok']
    status = client.check_h3_nodes(acceleration_mode='vsa_4step', nsfw_enabled=False, allow_vsa_preparation=True)
    assert status['ok'] and status['vsa_preparation_required'] and not status['vsa_model_ready']


def make_center(root, monkeypatch):
    import app.jobs as jobs
    runtime(root)
    original = json.loads((Path(__file__).resolve().parents[1]/'scripts/workflow-model-catalog.json').read_text(encoding='utf8'))
    preset = copy.deepcopy(next(w for w in original['presets'] if w['id'] == REFERENCE_WORKFLOW))
    ids = {preset[k] for k in ('main', 'encoder', 'vae', 'audio')} | {r['id'] for r in preset['loras']}
    resources = [copy.deepcopy(r) for r in original['resources'] if r['id'] in ids]
    for item in resources:
        folder = root/'vendor/ComfyUI/models'/item['category_dir']
        path = weight(folder if item['id'] != 'h3-ref-turbo4' else root/'source', item['filename'],
                      key='diffusion_model.blocks.0.attn.lora_A.weight' if item['category'] == 'LoRA' else 'test.weight')
        item.update(bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest(), urls=['https://example.invalid/model'])
    atomic_json(root/'scripts/workflow-model-catalog.json', {'resources': resources, 'presets': [preset]})
    def start(self, id, *args, **kwargs):
        item = next(i for i in resources if i['id'] == id)
        target = root/'vendor/ComfyUI/models'/item['category_dir']/item['filename']
        atomic_json(self.task(id), {'state': 'queued', 'target': str(target), 'updated': __import__('time').time()})
    monkeypatch.setattr(Center, 'start', start)
    monkeypatch.setattr(jobs, 'ROOT_DIR', root)
    monkeypatch.setattr('app.config.COMFY_DIR', root/'vendor/ComfyUI')
    monkeypatch.setattr('app.config.OUTPUT_DIR', root/'outputs')
    monkeypatch.setattr(jobs, 'acceleration_mode', lambda: 'sage_attention')
    monkeypatch.setattr(jobs, 'nsfw_enabled', lambda: False)
    return jobs


@pytest.mark.parametrize('vram', [8, 12, 16])
def test_automatic_job_uses_correct_model_and_first_use_prepares_missing_resource(tmp_path, monkeypatch, vram):
    from app.job_store import JobStore
    jobs = make_center(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: vram)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock();manager._comfy.startup_status.return_value = {}
    manager._comfy.supports_reference_streaming.return_value = True
    manager._executor.shutdown();manager._executor = Mock()
    job = manager.create({'mode': 'references', 'prompt': 'Two people by a pool.', 'duration': 5,
        'resolution': '0.4MP 16:9 - 864x480', 'reference_images': ['1.jpg', '2.jpg', '3.jpg']})
    request = manager._executor.submit.call_args.args[3]
    assert job.acceleration_mode == 'sage_attention' and request.memory_chunk_rows is None
    if vram <= 12:
        assert job.workflow['id'] == REFERENCE_WORKFLOW and job.steps == 4
        assert set(job.external_models['pending_workflow_resources']) == {'h3-ref-turbo4'}
        if vram == 8:
            slot = Mock(side_effect=AssertionError('asset download must not hold GPU lock'))
            monkeypatch.setattr(jobs, 'video_gpu_slot', slot)
            def failed_download(*_args):
                raise RuntimeError('simulated download failure')
            monkeypatch.setattr('app.h3_auto_acceleration.prepare_workflow_resources', failed_download)
            manager._run(job.id, manager._executor.submit.call_args.args[2], request)
            assert not slot.called
            assert manager.get(job.id).status == 'error'
            assert manager.get(job.id).message == '工作流资源准备失败'
    else:
        assert job.workflow is None and job.steps == 12


@pytest.mark.parametrize('vram', [8, 12])
@pytest.mark.parametrize('mode', ['references', 'keyframes'])
def test_explicit_standard_video_bypasses_low_vram_automatic_workflow(tmp_path, monkeypatch, vram, mode):
    from app.job_store import JobStore

    jobs = make_center(tmp_path, monkeypatch)
    monkeypatch.setattr(jobs, 'gpu_memory_total_gb', lambda: vram)
    manager = jobs.JobManager(store=JobStore(tmp_path/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock();manager._comfy.startup_status.return_value = {}
    manager._comfy.supports_reference_streaming.return_value = True
    manager._executor.shutdown();manager._executor = Mock()
    job = manager.create({'workflow_id': '__legacy__', 'mode': mode, 'prompt': 'A paper boat by a lake.',
        'duration': 2, 'steps': 12, 'resolution': '0.2MP 16:9 - 608x352',
        'reference_images': ['1.jpg'] if mode == 'references' else [], 'reference_model': 'fl2va'})
    request = manager._executor.submit.call_args.args[3]
    assert job.workflow is None and job.steps == 12
    assert request.mode == mode and request.reference_model == 'fl2va'
    assert not job.external_models.get('pending_workflow_resources')
