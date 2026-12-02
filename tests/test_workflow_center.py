"""工作流持久化、任意目录、任务快照与真实 HTTP 续传；不执行 GPU 推理。"""
import copy
import hashlib
import json
import shutil
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.external_models import atomic_json, apply_models
from app.workflow_center import Center, download_worker, read


def weight(path, name, key='test.weight', payload=b'\0' * 4):
    path = path / name
    path.parent.mkdir(parents=True, exist_ok=True)
    header = json.dumps({key: {'dtype': 'F32', 'shape': [len(payload)//4], 'data_offsets': [0, len(payload)]}}).encode()
    path.write_bytes(struct.pack('<Q', len(header)) + header + payload)
    return path


@pytest.fixture
def center(tmp_path):
    shutil.copytree(Path(__file__).resolve().parents[1]/'app/workflow_resources',
                    tmp_path/'app/workflow_resources', dirs_exist_ok=True)
    instance = Center(tmp_path, model_root=tmp_path / 'backend/models')
    files = [weight(tmp_path/'external-main', 'krea2_turbo_fp8_scaled.safetensors', 'txtfusion.projector.weight'),
             weight(tmp_path/'external-encoder', 'qwen3vl_4b_fp8_scaled.safetensors'),
             weight(tmp_path/'external-vae', 'qwen_image_vae.safetensors')]
    resources = [{'id': id, 'name': path.stem, 'filename': path.name, 'family': 'Krea2',
                  'category': category, 'category_dir': directory, 'version': 'fixture',
                  'bytes': path.stat().st_size, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                  'urls': ['https://example.invalid/fixture']}
                 for id, path, category, directory in zip(['main', 'enc', 'vae'], files,
                     ['图片主模型', '文本编码器', 'VAE'], ['diffusion_models', 'text_encoders', 'vae'])]
    preset = {'id': 'preset', 'name': '基础', 'family': 'Krea2', 'type': '图片', 'supported': True,
              'main': 'main', 'encoder': 'enc', 'vae': 'vae', 'loras': [], 'steps': 8, 'cfg': 1, 'builtin': True}
    atomic_json(tmp_path/'scripts/workflow-model-catalog.json', {'resources': resources, 'presets': [preset]})
    return instance, files, preset


def import_all(center):
    instance, files, _ = center
    for path in files:
        assert instance.register(path)['ids']
    return instance


def test_offline_choices_use_saved_workflows_without_scanning_models(center, monkeypatch):
    instance, _, preset = center
    custom = {**preset, 'id':'custom-krea', 'name':'本机 Krea', 'recipe':'krea', 'steps':19}
    instance.change(lambda data: data.update(
        workflows=[custom], defaults={'图片':custom['id'], '视频':''},
    ))
    resources = Mock(side_effect=AssertionError('离线目录不应扫描模型资源'))
    monkeypatch.setattr(instance,'resources',resources)
    choices = instance.command({'action':'offline_choices'})
    assert choices['defaults']['图片'] == custom['id']
    rows = {row['id']:row for row in choices['workflows']}
    assert set(rows) == {preset['id'],custom['id']}
    assert rows[custom['id']]['steps'] == 19
    assert rows[custom['id']]['max_references'] == 3
    assert rows[custom['id']]['ready'] is None
    resources.assert_not_called()


def test_node_policy_hides_moody_defaults_without_changing_local_configuration(center):
    instance=import_all(center)
    workflow=instance.save_workflow({**center[2], 'name':'Moody custom'})
    instance.command({'action':'default','kind':'图片','id':workflow['id']})
    original=instance.file.read_bytes()
    policy=instance.root/'config/workflow-policy.json'
    atomic_json(policy,{'schema':1,'allowed_families':['Qwen2.1','H3'],'excluded_names':['moody'],'ready_only':True})
    restarted=Center(instance.root,model_root=instance.model_root)
    assert restarted.choices()['workflows']==[]
    assert restarted.choices()['defaults']['图片']==''
    assert restarted.resolve(None,'图片') is None
    assert restarted.state()['allowed_families']==['Qwen2.1','H3']
    with pytest.raises(ValueError,match='不存在'):restarted.resolve(workflow['id'],'图片')
    with pytest.raises(ValueError,match='未开放'):restarted.save_workflow({**center[2],'name':'another'})
    with pytest.raises(ValueError,match='未开放'):restarted.check_family('Krea2')
    assert instance.file.read_bytes()==original
    policy.unlink()
    assert instance.resolve(None,'图片')['id']==workflow['id']


def test_node_policy_applies_to_updated_catalog_and_hides_unavailable_presets(center):
    instance=import_all(center)
    atomic_json(instance.root/'config/workflow-policy.json',{'schema':1,'excluded_names':['moody'],'ready_only':True})
    assert len(instance.choices()['workflows'])==1
    catalog=read(instance.root/'scripts/workflow-model-catalog.json',{})
    catalog['presets'].append({**center[2],'id':'new-version-moody','name':'mOoDy from update'})
    atomic_json(instance.root/'scripts/workflow-model-catalog.json',catalog)
    assert [w['id'] for w in instance.choices()['workflows']]==['preset']
    center[1][0].unlink()
    assert instance.choices()['workflows']==[]


def test_node_policy_rejects_legacy_krea_request_before_gpu_work(center, monkeypatch):
    from fastapi import HTTPException
    from app import image_studio
    instance=center[0]
    atomic_json(instance.root/'config/workflow-policy.json',{'schema':1,'allowed_families':['Qwen2.1','H3']})
    monkeypatch.setattr(image_studio,'ROOT_DIR',instance.root)
    comfy=Mock();studio=image_studio.ImageStudio(comfy,directory=instance.root/'image-test')
    try:
        with pytest.raises(HTTPException) as error:
            studio.create(image_studio.ImageRequest(prompt='a cup',model='krea2',workflow_id='__legacy__'))
        assert error.value.status_code==422
        assert '未开放' in error.value.detail
        assert not comfy.mock_calls
    finally:studio.executor.shutdown()


def test_cross_directory_save_default_and_immutable_snapshot(center):
    instance = import_all(center)
    w = instance.save_workflow({**center[2], 'name': '跨目录组合', 'cfg': 1.3})
    instance.command({'action': 'default', 'kind': '图片', 'id': w['id']})
    snapshot = instance.resolve(None, '图片')
    restarted = Center(instance.root, model_root=instance.model_root)
    assert restarted.resolve(None, '图片') == snapshot
    assert set(snapshot['settings']['components'].values()) == {str(path) for path in center[1]}
    assert snapshot['cfg'] == 1.3
    instance.command({'action': 'default', 'kind': '图片', 'id': ''})
    assert instance.resolve(None, '图片') is None
    assert snapshot['id'] == w['id']
    graph = {'1': {'class_type': 'UNETLoader', 'inputs': {'unet_name': 'default'}},
             '6': {'class_type': 'KSampler', 'inputs': {'cfg': 1.0}}}
    result = apply_models(graph, 'krea2', instance.root, settings=snapshot['settings'])
    assert result['1']['inputs']['unet_name'].startswith('external/')
    assert result['6']['inputs']['cfg'] == 1.3


def test_external_remove_preserves_original_and_restores_workflow(center):
    instance = import_all(center)
    before = center[1][0].read_bytes()
    details = instance.remove('main')
    assert details['confirmation'] and not details['delete_file'] and details['affected'] == ['基础']
    instance.remove('main', confirmed=True)
    assert center[1][0].read_bytes() == before
    with pytest.raises(ValueError, match='资源缺失'):
        instance.resolve('preset', '图片')
    instance.register(center[1][0])
    assert instance.resolve('preset', '图片')


def test_same_filename_in_two_directories_does_not_retarget_saved_workflow(center):
    instance = import_all(center)
    snapshot = instance.resolve('preset', '图片')
    second = instance.root/'another-disk'/center[1][0].name
    second.parent.mkdir();second.write_bytes(center[1][0].read_bytes())
    added = instance.register(second)
    assert added['ids'][0] != 'main'
    assert instance.resolve('preset', '图片') == snapshot
    assert instance.resources()[added['ids'][0]]['path'] == str(second)
    assert instance.register(second)['ids'] == added['ids']
    instance.remove(added['ids'][0], confirmed=True)
    assert instance.resolve('preset', '图片') == snapshot


def test_drop_fingerprint_resolves_registered_original_without_upload(center):
    instance = import_all(center)
    path = center[1][0]
    result = instance.command({'action': 'resolve_drop', 'files': [{'name': path.name, 'size': path.stat().st_size,
        'header_sha256': hashlib.sha256(path.read_bytes()[:65536]).hexdigest()}]})
    assert result['paths'] == [str(path)]


def test_auto_scan_catalog_and_new_local_resource_without_copy(center):
    instance, files, _ = center
    extra = weight(instance.root/'library/nested', 'krea2_custom.safetensors', 'txtfusion.projector.weight')
    result = instance.command({'action': 'settings', 'settings': {'directory': str(instance.root), 'auto_scan': True, 'network': 'direct', 'proxy': ''}})
    found = [r for r in result['resources'] if r.get('path') == str(extra)]
    assert found and found[0]['ready'] and found[0]['external']
    assert not instance.model_root.exists()
    assert instance.resolve('preset', '图片')


def test_existing_external_settings_are_indexed_without_changing_them(center):
    instance, files, _ = center
    old = {'schema': 1, 'models': {'krea2': {'path': '', 'components': dict(zip(['model', 'clip', 'vae'], map(str, files))), 'loras': []}}}
    path = instance.root/'config/external-models.json'
    atomic_json(path, old)
    before = path.read_bytes()
    result = instance.state()
    assert result['workflows'][0]['ready']
    assert result['defaults'] == {'图片': '', '视频': ''}
    assert path.read_bytes() == before
    assert instance.load()['legacy_imported']


def test_wrong_family_route_missing_file_and_strength_are_rejected(center):
    instance = import_all(center)
    w = copy.deepcopy(center[2])
    w['family'] = 'Qwen2.1'
    with pytest.raises(ValueError, match='架构'):
        instance.save_workflow(w)
    w = copy.deepcopy(center[2]);w['loras'] = [{'id': 'main', 'strength': float('nan')}]
    with pytest.raises(ValueError, match='强度'):
        instance.save_workflow(w)
    center[1][1].unlink()
    with pytest.raises(ValueError, match='资源缺失'):
        instance.resolve('preset', '图片')
    assert not instance.workflows()[0]['ready']
    assert instance.resolve('__legacy__', '图片') is None
    with pytest.raises(ValueError, match='FL2VA'):
        instance.check_component({'family': 'H3', 'category': 'LoRA', 'route': 'REF2VA'}, 'H3', 'lora', 'FL2VA')


def test_location_priority_and_queued_target_remain_fixed(center):
    instance, _, _ = center
    instance.start('main', spawn=False)
    first = read(instance.task('main'), {})
    assert Path(first['target']).parent == instance.model_root / 'diffusion_models'
    instance.command({'action': 'settings', 'settings': {'directory': str(instance.root/'E-disk'), 'auto_scan': False, 'network': 'direct', 'proxy': ''}})
    instance.start('enc', spawn=False)
    assert Path(read(instance.task('enc'), {})['target']).parent == instance.root/'E-disk'
    instance.command({'action': 'location', 'id': 'vae', 'directory': str(instance.root/'individual')})
    instance.start('vae', spawn=False)
    assert Path(read(instance.task('vae'), {})['target']).parent == instance.root/'individual'
    assert read(instance.task('main'), {})['target'] == first['target']


def test_queue_status_preserves_existing_bytes_and_reads_no_catalog(http_weight, monkeypatch):
    instance, payload, ranges = http_weight
    instance.start('main', spawn=False)
    task_path = instance.task('main')
    task = read(task_path, {})
    partial = Path(task['target'] + '.part')
    offset = 1048576
    partial.write_bytes(payload[:offset])
    atomic_json(task_path, {**task, 'state': 'paused'})
    with monkeypatch.context() as fixture:
        fixture.setattr('app.workflow_center.subprocess.Popen', Mock())
        response = instance.command({'action': 'queue_downloads', 'ids': ['main', 'main', 'missing']})
        assert response['errors'] == {'missing': '资源不存在'}
        assert response['tasks']['main']['downloaded'] == offset
        assert response['tasks']['main']['state'] == 'queued'
        assert 'proxy' not in response['tasks']['main']
        fixture.setattr(instance, 'resources', Mock(side_effect=AssertionError('下载轮询不扫描资源')))
        assert instance.command({'action': 'download_status'})['tasks'] == response['tasks']
    download_worker(instance, 'main')
    assert ranges == [offset]
    assert Path(task['target']).read_bytes() == payload
    assert instance.command({'action': 'download_status'})['tasks']['main']['state'] == 'completed'


def test_missing_verified_reference_shares_the_catalog_download_and_resume(http_weight, monkeypatch):
    instance, payload, ranges = http_weight
    source = instance.resources()['main']
    id = 'local-verified'
    old_path = instance.root/'offline-drive'/source['filename']
    legacy = {key: source[key] for key in ('filename', 'bytes', 'sha256', 'name', 'family', 'category')}
    legacy.update(id=id, path=str(old_path), external=True, category_dir='diffusion_models', recovery_id='main')
    instance.change(lambda data: data['resources'].update({id:legacy, 'local-other':{
        **legacy, 'id':'local-other', 'sha256':'0'*64}}))
    resources = instance.resources(only=[id,'local-other'])
    assert set(resources) == {id,'local-other'}
    alias = resources[id]
    assert alias['downloadable'] and alias['download_id'] == 'main'
    assert not resources['local-other']['downloadable']
    assert instance.download_target(alias) == instance.download_target(source)

    target = instance.download_target(source)
    target.parent.mkdir(parents=True)
    Path(str(target)+'.part').write_bytes(payload[:1048576])
    spawn = Mock()
    monkeypatch.setattr('app.workflow_center.subprocess.Popen', spawn)
    response = instance.queue_downloads([id,'main'])
    assert not response['errors'] and set(response['tasks']) == {'main'}
    assert response['tasks']['main']['downloaded'] == 1048576
    assert spawn.call_count == 1
    download_worker(instance,'main')
    assert ranges == [1048576] and target.read_bytes() == payload
    restored = instance.resources(only=[id])[id]
    assert restored['ready'] and restored['path'] == str(target)
    assert instance.load()['resources'][id]['path'] == str(old_path)
    assert not instance.task(id).exists()
    with pytest.raises(ValueError, match='复用目录资源'):
        instance.remove(id, confirmed=True, delete_file=True)
    assert target.is_file()


def test_relink_model_keeps_workflow_identity_and_rejects_different_content(center):
    instance, files, preset = center
    original = weight(instance.root/'old-drive','custom_model.safetensors','txtfusion.projector.weight')
    registration = instance.register(original, 'Krea2', 'model')['ids'][0]
    expected = hashlib.sha256(original.read_bytes()).hexdigest()
    instance.change(lambda data: data['resources'][registration].update(sha256=expected))
    workflow = instance.save_workflow({**preset, 'name':'本地组合', 'main':registration})
    renamed_drive = instance.root/'new-drive'
    renamed_drive.mkdir()
    relocated = renamed_drive/original.name
    original.rename(relocated)
    invalid = weight(instance.root/'other', relocated.name, 'txtfusion.projector.weight', b'1'*4)
    with pytest.raises(ValueError, match='SHA-256'):
        instance.relink(registration, str(invalid))
    assert instance.load()['resources'][registration]['path'] == str(original)
    result = instance.command({'action':'relink', 'id':registration, 'path':str(relocated), 'overview':True})
    resource = next(r for r in result['resources'] if r['id'] == registration)
    assert resource['ready'] and resource['path'] == str(relocated)
    assert next(w for w in result['workflows'] if w['id'] == workflow['id'])['main'] == registration


@pytest.fixture
def http_weight(center):
    instance, _, _ = center
    payload = weight(instance.root/'http-source', 'krea2_http.safetensors', payload=b'\0' * (2 * 1024 * 1024)).read_bytes()
    ranges = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass
        def do_GET(self):
            if self.path == '/missing':
                ranges.append('404')
                self.send_error(404)
                return
            start = int(self.headers.get('Range', 'bytes=0-').split('=')[1].split('-')[0])
            ranges.append(start)
            self.send_response(206 if start and self.path != '/range200' else 200)
            self.send_header('Content-Length', str(len(payload)-start))
            if start:
                self.send_header('Content-Range', f'bytes {start}-{len(payload)-1}/{len(payload)}')
            self.end_headers();self.wfile.write(payload[start:])
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True);thread.start()
    catalog = instance.catalog();item = catalog['resources'][0]
    item.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest(), urls=[f'http://127.0.0.1:{server.server_port}/model'])
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    yield instance, payload, ranges
    server.shutdown();thread.join()


def test_real_http_resume_hash_registration_remove_and_redownload(http_weight):
    instance, payload, ranges = http_weight
    instance.start('main', spawn=False)
    task = read(instance.task('main'), {})
    partial = Path(task['target']+'.part');partial.write_bytes(payload[:65536])
    download_worker(instance, 'main')
    task = read(instance.task('main'), {})
    assert task['state'] == 'completed' and ranges == [65536]
    assert Path(task['target']).read_bytes() == payload
    assert instance.resources()['main']['ready'] and instance.resources()['main']['managed']
    assert instance.remove('main')['delete_file']
    instance.remove('main', confirmed=True)
    assert not Path(task['target']).exists()
    instance.start('main', spawn=False);download_worker(instance, 'main')
    assert ranges[-1] == 0 and instance.resources()['main']['ready']


def test_pause_preserves_partial_and_bad_hash_never_registers(http_weight):
    instance, payload, _ = http_weight
    instance.start('main', spawn=False)
    taskfile = instance.task('main');task = read(taskfile, {})
    partial = Path(task['target']+'.part');partial.write_bytes(payload[:128])
    task.update(pause_requested=True);atomic_json(taskfile, task)
    download_worker(instance, 'main')
    assert read(taskfile, {})['state'] == 'paused' and partial.stat().st_size == 128
    catalog = instance.catalog();catalog['resources'][0]['sha256'] = '0' * 64
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    instance.start('main', spawn=False);download_worker(instance, 'main')
    assert read(taskfile, {})['state'] == 'failed'
    assert not Path(task['target']).exists() and not partial.exists()
    assert not instance.resources()['main']['ready']


def test_catalog_source_upgrade_survives_saved_registration(center):
    instance, _, _ = center
    item = instance.catalog()['resources'][0]
    old = 'https://old-source.invalid/model'
    instance.change(lambda data: data['resources'].update({'main': {
        'path': str(instance.root/'offline/model.safetensors'), 'urls': [old],
        'sha256': item['sha256'], 'bytes': item['bytes'], 'external': True, 'blocked': True}}))
    upgraded = instance.resources()['main']
    assert upgraded['urls'] == [*item['urls'], old]
    assert upgraded['path'].endswith('model.safetensors')
    assert upgraded['downloadable'] and not upgraded['blocked']
    # 同 ID 的其他内容不可混用清单中的来源。
    instance.change(lambda data: data['resources']['main'].update(sha256='0'*64))
    assert instance.resources()['main']['urls'] == [old]


def test_failed_source_falls_back_and_resumes_partial(http_weight):
    instance, payload, ranges = http_weight
    catalog = instance.catalog()
    item = catalog['resources'][0]
    good = item['urls'][0]
    item['urls'] = [good.rsplit('/', 1)[0] + '/missing', good]
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    instance.start('main', spawn=False)
    task = read(instance.task('main'), {})
    Path(task['target']+'.part').write_bytes(payload[:65536])
    download_worker(instance, 'main')
    result = read(instance.task('main'), {})
    assert result['state'] == 'completed' and not result['error'] and not result['message']
    assert ranges == ['404', 65536]
    assert Path(task['target']).read_bytes() == payload


@pytest.mark.parametrize('failure', ['http', 'timeout'])
def test_all_sources_failed_report_host_and_reason(http_weight, monkeypatch, failure):
    instance, _, ranges = http_weight
    catalog = instance.catalog()
    item = catalog['resources'][0]
    item['urls'] = [item['urls'][0].rsplit('/', 1)[0] + '/missing']
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    if failure == 'timeout':
        import requests
        monkeypatch.setattr(requests.Session, 'get', Mock(side_effect=requests.ConnectTimeout()))
    instance.start('main', spawn=False)
    download_worker(instance, 'main')
    result = read(instance.task('main'), {})
    assert result['state'] == 'failed'
    assert ranges == (['404'] * 6 if failure == 'http' else [])
    assert '127.0.0.1' in result['error']
    assert ('HTTP 404' if failure == 'http' else '连接或读取超时') in result['error']
    assert not instance.resources()['main']['ready']


@pytest.mark.parametrize('kind', ['file', 'directory', 'shared-downloader'])
def test_modelscope_range_with_status_200_preserves_partial(http_weight, kind):
    instance, payload, ranges = http_weight
    catalog = instance.catalog()
    item = catalog['resources'][0]
    item['urls'] = [item['urls'][0].rsplit('/', 1)[0]+'/range200']
    if kind == 'shared-downloader':
        from app.clone_depth_runtime import download_verified
        target = instance.root/'shared/config.json'
        target.parent.mkdir(parents=True)
        Path(str(target)+'.part').write_bytes(payload[:65536])
        download_verified(item['urls'], target, {'size': item['bytes'], 'sha256': item['sha256']})
    else:
        if kind == 'directory':
            item.update(kind='directory', filename='directory-model', required_files=['config.json'],
                        files={'config.json': {'size': item['bytes'], 'sha256': item['sha256'], 'urls': item['urls']}})
        atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
        instance.start('main', spawn=False)
        target = Path(read(instance.task('main'), {})['target'])
        if kind == 'directory':
            target = target/'config.json'
            target.parent.mkdir(parents=True, exist_ok=True)
        Path(str(target)+'.part').write_bytes(payload[:65536])
        download_worker(instance, 'main')
        assert read(instance.task('main'), {})['state'] == 'completed'
        assert instance.resources()['main']['ready']
    assert target.read_bytes() == payload and ranges == [65536]


def test_download_process_survives_request_lifetime(http_weight):
    instance, payload, _ = http_weight
    instance.start('main')
    deadline = time.monotonic()+20
    while time.monotonic() < deadline:
        task = read(instance.task('main'), {})
        if task.get('state') in {'completed', 'failed'}:
            break
        time.sleep(.1)
    assert task['state'] == 'completed', task
    assert Path(task['target']).read_bytes() == payload


def test_image_create_uses_saved_family_and_freezes_settings(center, monkeypatch):
    import app.config as config
    import app.image_studio as image_module
    instance = import_all(center)
    w = instance.save_workflow({**center[2], 'name': '图像任务组合'})
    monkeypatch.setattr(config, 'COMFY_DIR', instance.model_root.parent)
    monkeypatch.setattr(image_module, 'ROOT_DIR', instance.root)
    studio = image_module.ImageStudio(Mock(), instance.root/'image-jobs')
    studio.executor.shutdown();studio.executor = Mock()
    job = studio.create(image_module.ImageRequest(prompt='森林小屋', workflow_id=w['id']))
    snapshot = copy.deepcopy(job['workflow_settings'])
    assert job['model'] == 'krea2' and job['steps'] == 8 and job['workflow']['id'] == w['id']
    instance.remove('main', confirmed=True)
    assert studio.get('jobs', job['id'])['workflow_settings'] == snapshot
    assert studio.executor.submit.call_args.args[3] == snapshot


def test_h3_submission_snapshots_components_loras_and_ignores_global_extra_models(center, monkeypatch):
    import app.config as config
    import app.jobs as jobs_module
    from app.job_store import JobStore
    instance, _, _ = center
    names = {'main': ('minimax_h3_fl2va.safetensors', '视频主模型'),
             'encoder': ('minimax_h3_text.safetensors', '文本编码器'),
             'vae': ('minimax_h3_video_vae.safetensors', 'VAE'),
             'audio': ('minimax_h3_audio_vae.safetensors', '音频 VAE'),
             'lora': ('h3_lora.safetensors', 'LoRA')}
    catalog = instance.catalog()
    paths = {}
    for role, (name, category) in names.items():
        path = weight(instance.root/'video-weights', name)
        paths[role] = path
        catalog['resources'].append({'id': 'h3-'+role, 'name': name, 'filename': name, 'category': category,
            'family': 'H3', 'category_dir': 'loras' if role == 'lora' else 'diffusion_models'})
    atomic_json(instance.root/'scripts/workflow-model-catalog.json', catalog)
    for role, path in paths.items():
        assert instance.register(path)['ids'] == ['h3-'+role]
    workflow = instance.save_workflow({'name': '视频组合', 'family': 'H3', 'main': 'h3-main', 'encoder': 'h3-encoder',
        'vae': 'h3-vae', 'audio': 'h3-audio', 'loras': [{'id': 'h3-lora', 'strength': .65, 'enabled': True}],
        'route': 'FL2VA', 'steps': 16, 'cfg': 1, 'advanced': {'main': {'sampler_name': 'euler', 'scheduler': 'beta'}}})
    monkeypatch.setattr(config, 'COMFY_DIR', instance.model_root.parent)
    monkeypatch.setattr(config, 'OUTPUT_DIR', instance.root/'outputs')
    monkeypatch.setattr(jobs_module, 'ROOT_DIR', instance.root)
    monkeypatch.setattr(jobs_module, 'acceleration_mode', lambda: 'turbo_8step_sage')
    monkeypatch.setattr(jobs_module, 'nsfw_enabled', lambda: True)
    monkeypatch.setattr(jobs_module, 'gpu_memory_total_gb', lambda: 32)
    manager = jobs_module.JobManager(store=JobStore(instance.root/'jobs.sqlite3'), library=Mock(), migrate_legacy=False)
    manager._comfy = Mock();manager._comfy.startup_status.return_value = {}
    manager._executor.shutdown();manager._executor = Mock()
    job = manager.create({'prompt': '风吹树林', 'duration': 2, 'steps': 4, 'workflow_id': workflow['id']})
    assert job.steps == 4 and job.acceleration_mode == 'sage_attention'
    assert job.workflow['steps'] == 4 and job.external_models['workflow_steps'] == 4
    assert job.external_models['advanced']['main']['scheduler'] == 'beta'
    assert not job.nsfw_enabled and job.workflow['id'] == workflow['id']
    assert job.external_models['loras'] == [{'path': str(paths['lora']), 'strength': .65}]
    assert job.external_models['components']['model'] == str(paths['main'])
    fallback = manager.create({'prompt': '默认步数', 'duration': 2, 'workflow_id': workflow['id']})
    assert fallback.steps == 16
    instance.remove('h3-main', confirmed=True)
    assert JobStore(instance.root/'jobs.sqlite3').get(job.id)['external_models'] == job.external_models


@pytest.mark.parametrize('builtin', [True, False])
def test_update_workflow_preserves_identity_default_and_old_task_snapshot(center, builtin):
    instance = import_all(center)
    w = center[2] if builtin else instance.save_workflow({**center[2], 'name': '自定义'})
    instance.command({'action': 'default', 'kind': '图片', 'id': w['id']})
    before = instance.resolve(None, '图片')
    advanced = {'main': {'sampler_name': 'euler_ancestral', 'denoise': .8}}
    saved = instance.command({'action': 'update', 'workflow': {**w, 'steps': 14, 'advanced': advanced}})['workflow']
    assert saved['id'] == w['id'] and saved['steps'] == 14
    restarted = Center(instance.root, model_root=instance.model_root)
    current = restarted.resolve(None, '图片')
    assert current['steps'] == 14 and current['settings']['advanced'] == advanced
    assert before['steps'] == 8 and 'advanced' not in before['settings']
    assert len([item for item in restarted.workflows() if item['id'] == w['id']]) == 1
    assert instance.catalog()['presets'][0]['steps'] == 8
    cleared = instance.save_workflow({**saved, 'advanced': {}}, update=True)
    assert 'advanced' not in cleared
    assert 'advanced' not in restarted.resolve(None, '图片')['settings']


def test_image_explicit_steps_override_workflow_without_changing_saved_defaults(center, monkeypatch):
    import app.config as config
    import app.image_studio as image_module
    instance = import_all(center)
    w = instance.save_workflow({**center[2], 'name': '参数组合', 'advanced': {'main': {'denoise': .75}}})
    monkeypatch.setattr(config, 'COMFY_DIR', instance.model_root.parent)
    monkeypatch.setattr(image_module, 'ROOT_DIR', instance.root)
    studio = image_module.ImageStudio(Mock(), instance.root/'step-jobs')
    studio.executor.shutdown()
    studio.executor = Mock()
    job = studio.create(image_module.ImageRequest(prompt='森林小屋', workflow_id=w['id'], steps=14))
    assert job['steps'] == job['workflow']['steps'] == job['workflow_settings']['workflow_steps'] == 14
    assert job['workflow_settings']['advanced']['main']['denoise'] == .75
    assert instance.resolve(w['id'], '图片')['steps'] == 8


def test_h3_advanced_settings_reach_sampler_and_scheduler(tmp_path):
    from app.h3_workflow import build_prompt, sanitize_request
    request = sanitize_request({'prompt': 'A cat walks', 'duration': 2, 'steps': 24})
    graph = build_prompt(request, acceleration_mode='standard', nsfw_enabled=False)
    settings = {'components': {}, 'advanced': {'main': {'sampler_name': 'euler', 'scheduler': 'beta', 'denoise': .8}}}
    result = apply_models(graph, 'h3', tmp_path, settings=settings)
    assert result['17']['inputs']['sampler_name'] == 'euler'
    assert result['9']['inputs']['scheduler'] == 'beta'
    assert result['9']['inputs']['denoise'] == .8
    assert result['9']['inputs']['steps'] == 24


def test_adult_video_choices_follow_workbench_setting(tmp_path, monkeypatch):
    from app import config

    monkeypatch.delenv("MINIMAX_NSFW_ENABLED", raising=False)
    center = Center(tmp_path)
    adult = {"id": "adult", "name": "Adult", "type": "视频", "family": "H3",
             "nsfw": True, "supported": True, "loras": [{"id": "adult-lora"}]}
    standard = {"id": "standard", "name": "Standard", "type": "视频", "family": "H3", "supported": True}
    custom = {**standard, "id": "custom", "loras": adult["loras"]}
    atomic_json(tmp_path / "scripts/workflow-model-catalog.json",
                {"presets": [adult, standard], "resources": []})
    center.change(lambda data: (data["defaults"].update({"视频": "adult"}), data["workflows"].append(custom)))
    monkeypatch.setattr("app.h3_auto_acceleration.ensure_policy", lambda root: {})
    monkeypatch.setattr("app.h3_auto_acceleration.public_policy", lambda policy: policy)

    def visible():
        return {w["id"] for w in center.choices()["workflows"]}

    assert visible() == {"standard"}
    assert center.choices()["defaults"]["视频"] == ""
    assert center.resolve("", "视频") is None
    with pytest.raises(ValueError, match="工作流不存在"):
        center.resolve("adult", "视频")

    settings = tmp_path / "config/control-panel-settings.json"
    atomic_json(settings, {"nsfw_enabled": True})
    assert config.nsfw_enabled(settings)
    assert visible() == {"standard", "adult", "custom"}
    assert center.choices()["defaults"]["视频"] == "adult"
    atomic_json(settings, {"nsfw_enabled": False})
    assert visible() == {"standard"}
