import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest

from app.lan_config import LanConfig, LanDiscovery
from app.lan_storage import CollaborationStore, LanStorage, file_digest

ROOT = Path(__file__).resolve().parents[1]


def wait_for(check, seconds=20):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            result = check()
            if result:
                return result
        except (httpx.HTTPError, KeyError):
            pass
        time.sleep(.15)
    raise AssertionError('等待隔离节点超时')


def free_port(protocol=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET,protocol) as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]


@pytest.fixture
def devices(tmp_path):
    processes = []
    nodes = []
    discovery_port = free_port(socket.SOCK_DGRAM)
    video=tmp_path/'sample.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','color=c=0x315641:s=64x64:r=4','-t','2',
                    '-c:v','mpeg4','-pix_fmt','yuv420p','-y',str(video)],check=True,capture_output=True)
    for name in ['server', 'worker-b', 'worker-c', 'client-a', 'client-d']:
        root = tmp_path / name
        config = LanConfig(root)
        config.save({'device_name': name, 'user_name': name + '-user', 'access_code': '0007',
                     'compute_enabled': name.startswith('worker'), 'server_enabled': name == 'server'})
        provider = root / 'config/assistant-providers.json'
        provider.write_text(json.dumps([{'id': name, 'name': name, 'baseUrl': 'local://assistant',
                                         'defaultModel': name, 'enabled': True}]), encoding='utf-8')
        port = free_port()
        import os
        env = {**os.environ, 'MINIMAX_LAN_PORT': '0', 'MINIMAX_LAN_DISCOVERY_PORT': str(discovery_port),'MINIMAX_LAN_TEST_VIDEO':str(video)}
        log = (tmp_path / (name + '.log')).open('w', encoding='utf-8')
        process = subprocess.Popen([sys.executable, str(ROOT / 'tests/lan_fixture_server.py'), str(root), str(port)],
                                   env=env, stdout=log, stderr=log)
        processes.append((process, log))
        url = f'http://127.0.0.1:{port}'
        wait_for(lambda: httpx.get(url + '/api/lan/info').status_code == 200)
        nodes.append({'name': name, 'root': root, 'url': url})
    try:
        yield nodes
    finally:
        for process, log in processes:
            process.terminate()
        for process, log in processes:
            process.wait(timeout=10)
            log.close()


def test_config_access_code_and_role_persistence(tmp_path):
    config = LanConfig(tmp_path)
    config.save({'access_code': '0000000000009', 'device_name': '创作台 A', 'server_enabled': True})
    restored = LanConfig(tmp_path)
    assert restored.data['access_code'] == '0000000000009'
    assert restored.data['device_id'] == config.data['device_id']
    assert restored.data['compute_enabled'] is True
    assert restored.cluster_only is False
    restored.save({'cluster_only': True})
    assert LanConfig(tmp_path).cluster_only is True
    restored.save({'server_enabled': False})
    assert restored.cluster_only is False
    with pytest.raises(ValueError):
        restored.save({'access_code': 'abc'})


def test_discovery_ages_out_and_does_not_expose_access_code():
    import time
    discovery = LanDiscovery(lambda: {'device_id': 'self'})
    discovery.receive({'protocol': 'minimax-lan-v1', 'device_id': 'peer', 'device_name': 'A',
                       'port': 47864, 'access_code': 'secret'}, '192.168.1.20')
    assert discovery.devices()[0]['base_url'] == 'http://192.168.1.20:47864'
    assert 'access_code' not in discovery.devices()[0]
    discovery.peers['peer']['last_seen'] = time.monotonic() - 9
    assert discovery.devices() == []


def test_material_deduplication_and_verified_shared_storage(tmp_path):
    from types import SimpleNamespace
    runtime = SimpleNamespace(root=tmp_path, config=LanConfig(tmp_path), store=CollaborationStore(tmp_path))
    storage = LanStorage(runtime, tmp_path / 'input', tmp_path / 'default')
    content = b'\x89PNG\r\n\x1a\nfixture'
    digest = hashlib.sha256(content).hexdigest()
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda _: storage.upload(content, '图片.png', digest), range(4)))
    assert sum(not item['reused'] for item in results) == 1
    assert len(list((tmp_path / 'input/h3_refs/lan').glob('*.png'))) == 1
    with pytest.raises(ValueError):
        storage.upload(b'wrong', '图片.png', digest)
    storage.set_paths(str(tmp_path / 'network-drive'), '\\\\192.168.1.10\\团队作品')
    source = tmp_path / 'original.png'
    source.write_bytes(content)
    work = storage.publish(source, {'id': 'one', 'media_type': 'image'})
    assert work['shared_path'] == '\\\\192.168.1.10\\团队作品\\lan-one.png'
    assert file_digest(work['local_path']) == digest
    assert source.read_bytes() == content
    storage.cache_dir.mkdir(parents=True)
    (storage.cache_dir / 'upload.part').write_bytes(b'cache')
    assert storage.clear_cache()['bytes'] == 0
    assert source.is_file() and Path(work['local_path']).is_file()


def test_video_history_cleans_terminal_rows_and_recovers_verified_local_movie(devices):
    server, _, _, client, _ = devices
    url, root = server['url'], server['root']
    config = LanConfig(root)
    store = CollaborationStore(root)
    owner = config.data['device_id']
    client_id = LanConfig(client['root']).data['device_id']
    output_dir = root / 'outputs/web'
    output_dir.mkdir(exist_ok=True)
    source = output_dir / '原片.mp4'
    source.write_bytes((root.parent / 'sample.mp4').read_bytes())
    storage = LanStorage(type('Runtime', (), {'root': root, 'store': store, 'config': config})(),
                         root / 'input', output_dir)
    now = time.time()
    work = storage.publish(source, {'id': 'abc123', 'job_id': 'done', 'task_kind': 'video',
                                   'media_type': 'video', 'source_filename': source.name,
                                   'owner_id': owner, 'created_at': now})
    missing = storage.publish(source, {'id': 'de1e7ed', 'job_id': 'missing', 'task_kind': 'video',
                                      'media_type': 'video', 'source_filename': 'missing.mp4',
                                      'owner_id': owner, 'created_at': now})
    Path(work['local_path']).unlink()
    Path(missing['local_path']).unlink()
    for identifier, status, device, works in (
        ('done', 'done', owner, [work]),
        ('missing', 'done', owner, [missing]),
        ('failed', 'error', owner, []),
        ('canceled', 'canceled', client_id, []),
        ('waiting', 'running', owner, []),
    ):
        store.save('tasks', identifier, {'id': identifier, 'kind': 'video', 'status': status,
                                         'owner_id': device, 'lan': True,
                                         'node': {'base_url': 'http://127.0.0.1:1', 'configured': True} if identifier == 'waiting'
                                         else {'base_url': ''} if identifier == 'done' else None,
                                         'created_at': now, 'works': works, 'payload': {'prompt': identifier},
                                         'cancel_requested': status == 'canceled'})
    store.save('workers', 'failed', {'id': 'failed', 'raw_id': 'local-failed', 'record': {'status': 'error'}})
    store.save('workers', 'done', {'id': 'done', 'raw_id': 'local-done', 'record': {'acceleration_mode': 'sage_attention'}})
    httpx.post(client['url']+'/api/lan/local/connect', json={'base_url': url, 'access_code': '0007'}).raise_for_status()
    assert httpx.delete(client['url'] + '/api/job-history/failed').raise_for_status().json()['deleted_ids'] == ['canceled']
    before = httpx.get(url + '/api/job-history').raise_for_status().json()['items']
    assert {row['id']: row.get('output_available') for row in before if row['status'] == 'done'} == {
        'done': True, 'missing': False}
    assert next(row for row in before if row['id'] == 'done')['acceleration_mode'] == 'sage_attention'
    assert httpx.get(url + missing['output']).status_code == 410
    response = httpx.get(url + work['output']).raise_for_status()
    assert response.content == source.read_bytes()
    assert file_digest(work['local_path']) == work['sha256']
    assert httpx.get(url + '/api/jobs/done/download').raise_for_status().content == response.content
    assert set(httpx.delete(url + '/api/job-history/failed').raise_for_status().json()['deleted_ids']) == {'missing', 'failed'}
    after = httpx.get(url + '/api/job-history').raise_for_status().json()['items']
    assert {row['id'] for row in after} == {'done', 'waiting'}
    assert store.get('workers', 'failed')['raw_id'] == 'local-failed'
    assert source.is_file()


def test_isolated_clients_server_workers_and_assistant_balance(devices):
    server, worker_b, worker_c, client_a, client_d = devices
    server_url = server['url']
    # 使用实际发现公布的端口，无须绑定节点 IP。
    found = wait_for(lambda: (lambda data: data if len(data['devices']) >= 4 else None)(
        httpx.get(server_url + '/api/lan/local/state').json()))
    peers = {peer['device_name']: peer for peer in found['devices']}
    panel = {'compute_nodes': [{'address': peers[name]['base_url'], 'name': name, 'enabled': True}
                               for name in ['worker-b', 'worker-c']]}
    # 第三台通过原计算 API 添加，关闭 LAN 自动共享仍可作为手动配置的云端节点。
    panel['compute_nodes'][1]['address']=worker_c['url']
    httpx.post(worker_c['url']+'/api/lan/local/settings',json={'compute_enabled':False}).raise_for_status()
    (server['root'] / 'config/control-panel-settings.json').write_text(json.dumps(panel), encoding='utf-8')
    httpx.post(server_url+'/api/lan/local/storage',json={'works_directory':str(server['root']/'saved-works'),
               'shared_directory':'\\\\192.168.1.10\\团队作品'}).raise_for_status()
    for node in [client_a, client_d]:
        bad = httpx.post(node['url'] + '/api/lan/local/connect', json={'base_url': server_url, 'access_code': 'wrong'})
        assert bad.status_code == 401
        response = httpx.post(node['url'] + '/api/lan/local/connect', json={'base_url': server_url, 'access_code': '0007'})
        assert response.status_code == 200, response.text
        assert response.json()['server']['device_name'] == 'server'
        assert 'token' not in response.json()['server']
    forwarded=httpx.get(client_a['url']+'/api/test-forward',headers={'Authorization':'Bearer local-only',
        'Cookie':'local-only=value','X-Minimax-Cluster-Key':'local-only'}).json()
    assert all(value is None for value in forwarded.values())
    def optimize(index):
        node = client_a if index % 2 else client_d
        return assistant_client.post(node['url'] + '/api/lan/assistant/optimize',
                          json={'prompt': 'request-' + str(index), 'providerId': 'client-local',
                                'apiKey': 'must-not-forward', 'model': 'client-local'}, timeout=20).json()
    # 先建立共享HTTP客户端，避免六个客户端各自初始化连接设置耗时，变成多波次请求。
    with httpx.Client(trust_env=False) as assistant_client, ThreadPoolExecutor(6) as pool:
        optimized = list(pool.map(optimize, range(6)))
    models = [item['optimizer']['model'] for item in optimized]
    assert set(models) == {'worker-b', 'worker-c'}
    assert abs(models.count('worker-b') - models.count('worker-c')) <= 1
    for worker in [worker_b, worker_c]:
        calls = httpx.get(worker['url'] + '/test/events').json()
        assert all('apiKey' not in call['request'] and 'providerId' not in call['request']
                   for call in calls if call['type'] == 'assistant')
    assert httpx.get(client_a['url'] + '/test/events').json() == []
    # 协调服务器忙碌时通过真实 HTTP 提交四笔任务，固定让算力节点执行样片。
    httpx.post(server_url+'/test/busy').raise_for_status()
    ids = []
    for index in range(4):
        response = httpx.post(client_a['url'] + '/api/generate', json={'prompt': 'fixture-' + str(index)}, timeout=15)
        assert response.status_code == 200, response.text
        row = response.json()
        ids.append(row['id'])
        assert row['device_name'] == 'client-a' and row['user_name'] == 'client-a-user'
    def completed():
        rows = [httpx.get(client_a['url'] + '/api/jobs/' + identifier).json() for identifier in ids]
        return rows if all(row['status'] == 'done' for row in rows) else None
    rows = wait_for(completed, seconds=40)
    httpx.delete(server_url+'/test/busy').raise_for_status()
    works = httpx.get(client_a['url'] + '/api/works/page?media_type=all&mine=true').json()['items']
    assert len(works) == 4
    assert all(work['filename'].startswith('H3-') and work['filename'].isascii() for work in works)
    assert all(Path(work['local_path']).is_file() and file_digest(work['local_path']) == work['sha256'] for work in works)
    thumb=httpx.get(client_a['url']+f"/api/lan/works/{works[0]['id']}/thumbnail")
    assert thumb.status_code==200 and thumb.content.startswith(b'\xff\xd8')
    assert all(row['owner_id'] == found['device_id'] or row['device_name'] == 'client-a' for row in rows)
    assert httpx.get(client_a['url'] + '/test/events').json() == []
    assert any(row['execution_device'] in {'worker-b','worker-c'} for row in rows)
    assert httpx.get(client_d['url']+'/api/works/page?media_type=all&mine=true').json()['items']==[]
    shared = httpx.get(client_a['url']+f"/api/lan/works/{works[0]['id']}/path").json()['path']
    assert shared.startswith('\\\\192.168.1.10\\团队作品\\')
    # 下载校验完成后，团队作品和任务仍由局域网服务器保管。
    receipt=httpx.post(server_url+'/api/lan/transfer/manifest',json={'id':works[0]['job_id'],'kind':'video','output':works[0]['output']}).json()
    failed=httpx.post(server_url+'/api/lan/transfer/confirm',json={**receipt,'size':receipt['size']-1})
    assert failed.status_code==409 and Path(works[0]['local_path']).is_file()
    local_copy=client_a['root']/'downloaded.mp4'
    local_copy.write_bytes(httpx.get(client_a['url']+works[0]['output']).content)
    assert file_digest(local_copy)==receipt['sha256']
    retained = {'deleted': False, 'retained': True}
    assert httpx.post(server_url+'/api/lan/transfer/confirm',json=receipt).json() == retained
    assert httpx.post(server_url+'/api/lan/transfer/confirm',json=receipt).json() == retained
    assert local_copy.read_bytes() == Path(works[0]['local_path']).read_bytes()
    assert httpx.get(client_a['url']+'/api/jobs/'+works[0]['job_id']).json()['status'] == 'done'
    # 跨用户内容去重，未命中时上传一次；清理本机上传缓存不影响服务器素材。
    content=b'\x89PNG\r\n\x1a\nshared-fixture'
    digest=hashlib.sha256(content).hexdigest()
    assert httpx.get(client_a['url']+'/api/lan/materials/'+digest).status_code==404
    uploaded=httpx.put(client_a['url']+'/api/lan/materials/'+digest+'?filename=shared.png',content=content).json()
    reused=httpx.get(client_d['url']+'/api/lan/materials/'+digest).json()
    assert uploaded['relative']==reused['relative']
    assert httpx.get(client_a['url']+'/api/lan/local/cache').json()['count']==1
    httpx.delete(client_a['url']+'/api/lan/local/cache').raise_for_status()
    assert httpx.get(client_d['url']+'/api/lan/materials/'+digest).status_code==200
    # 图片批次与素材克隆均经真实节点协议执行，保持统一作品目录。
    reference_url='data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII='
    image_job=httpx.post(client_a['url']+'/api/image-studio/jobs',json={'prompt':'image fixture','n':2,'image':[reference_url]}).json()
    image_result=wait_for(lambda:(lambda row:row if row['status']=='completed' else None)(
        httpx.get(client_a['url']+'/api/image-studio/jobs/'+image_job['id']).json()),seconds=35)
    assert len(image_result['images'])==2
    assert all(len(image['id'])==32 for image in image_result['images'])
    assert all('localPath' not in image and 'clientLocal' not in image for image in image_result['images'])
    assert httpx.get(client_a['url']+image_result['references'][0]['url']).content.startswith(b'\x89PNG')
    image=image_result['images'][0]
    assert httpx.get(client_a['url']+f"/api/image-studio/images/{image['id']}/file").content.startswith(b'\x89PNG')
    material=httpx.post(client_a['url']+f"/api/lan/works/{image['id']}/reference",json={}).json()
    clone_asset=httpx.post(client_a['url']+f"/api/lan/materials/{material['sha256']}/clone",json={}).json()
    clone_job=httpx.post(client_a['url']+'/api/clone/tasks/generate',json={'prompt':'clone fixture','input_mode':'materials','reference_images':[clone_asset['id']]}).json()
    clone_result=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(client_a['url']+'/api/clone/tasks/'+clone_job['id']).json()),seconds=35)
    assert clone_result['kind']=='generate' and clone_result['result']['video'].startswith('/api/lan/works/')
    assert len(httpx.get(client_a['url']+'/api/image-studio/images').json()['images'])==2
    variant_job=httpx.post(client_a['url']+'/api/generate',json={'prompt':'auto upscale fixture','_fixture_upscale':True}).json()
    variant_result=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(client_a['url']+'/api/jobs/'+variant_job['id']).json()),seconds=35)
    assert len(variant_result['works'])==2 and variant_result['upscale']['status']=='done'
    assert variant_result['works'][1]['isUpscaleVariant']
    assert variant_result['upscale']['output']==variant_result['works'][1]['output']
    manual=httpx.post(client_a['url']+'/api/upscale',json={'filename':variant_result['works'][0]['filename']}).json()
    manual_result=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(client_a['url']+'/api/upscale/'+manual['task_id']).json()),seconds=35)
    assert manual_result['works'][0]['isUpscaleVariant']
    import base64,zipfile,io
    result=httpx.post(server_url+'/test/image-optimize',json={'prompt':'image assistant route','reference':base64.b64encode(b'pixel-fixture').decode()}).json()
    assert result['optimizer']['model'] in {'worker-b','worker-c'}
    batch=httpx.post(client_a['url']+'/api/works/download-batch',json={'filenames':[variant_result['works'][0]['filename']]}).content
    with zipfile.ZipFile(io.BytesIO(batch)) as archive:assert len(archive.namelist())==1
    # 聊天只用服务器自身助手，优化才分配到节点。
    chat=httpx.post(client_a['url']+'/api/lan/assistant/chat',json={'messages':[{'role':'user','content':'hello'}],'model':'client'}).json()
    assert chat.startswith('server:')
    # 忙碌节点不能接收其他设备；断开服务器后可走自主算力池。
    httpx.post(worker_b['url']+'/test/busy').raise_for_status()
    routed = httpx.post(client_a['url']+'/api/lan/assistant/optimize',
                       json={'prompt':'busy worker must not optimize'},timeout=20)
    routed.raise_for_status()
    assert routed.json()['optimizer']['model'] == 'worker-c'
    rejected=httpx.post(worker_b['url']+'/api/lan/worker/submit',json={'id':'foreign','kind':'video','owner_id':'foreign','payload':{'prompt':'do not execute'}})
    assert rejected.status_code==409
    httpx.delete(worker_b['url']+'/test/busy').raise_for_status()
    import uuid
    canceled_id=str(uuid.uuid4())
    canceled=httpx.post(worker_b['url']+'/api/lan/worker/cancel/'+canceled_id,json={'kind':'video','owner_id':'cancellation-fixture'}).json()
    assert canceled['record']['status']=='canceled'
    delivered=httpx.post(worker_b['url']+'/api/lan/worker/submit',json={'id':canceled_id,'kind':'video','owner_id':'cancellation-fixture','payload':{'prompt':'must not run'}}).json()
    assert delivered['record']['status']=='canceled'
    httpx.post(server_url+'/test/busy').raise_for_status()
    for worker in [worker_b,worker_c]:httpx.post(worker['url']+'/test/lose-ack',json={'enabled':True}).raise_for_status()
    interrupted=httpx.post(client_a['url']+'/api/generate',json={'prompt':'lost confirmation fixture'}).json()
    recovered=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(client_a['url']+'/api/jobs/'+interrupted['id']).json()),seconds=35)
    assert Path(recovered['works'][0]['local_path']).is_file()
    generated=[event for worker in [worker_b,worker_c] for event in httpx.get(worker['url']+'/test/events').json() if event.get('type')=='generate' and event.get('id')==interrupted['id']]
    assert len(generated)==1
    own=httpx.post(server_url+'/api/generate',json={'prompt':'server personal copy','_fixture_unsafe':True,'localPath':'C:/not-a-real-private-file.png'}).json()
    own_result=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(server_url+'/api/jobs/'+own['id']).json()),seconds=35)
    assert 'localPath' not in own_result and 'clientLocal' not in own_result and 'cloud' not in own_result
    work=own_result['works'][0]
    assert Path(work['local_copy_path']).is_file() and Path(work['local_path']).is_file()
    assert Path(work['local_copy_path'])!=Path(work['local_path'])
    assert httpx.get(server_url+f"/api/lan/works/{work['id']}/path").json()['path']==work['local_copy_path']
    own_receipt = httpx.post(server_url+'/api/lan/transfer/manifest',json={'id':own['id'],'kind':'video','output':work['output']}).json()
    assert httpx.post(server_url+'/api/lan/transfer/confirm',json=own_receipt).json() == retained
    assert httpx.get(server_url+work['output']).content == Path(work['local_copy_path']).read_bytes()
    assert httpx.get(server_url+'/api/jobs/'+own['id']).json()['status'] == 'done'
    partial=httpx.post(client_a['url']+'/api/image-studio/jobs',json={'prompt':'partial cancel','n':3,'_fixture_partial_cancel':True}).json()
    partial_result=wait_for(lambda:(lambda row:row if row['status']=='canceled' else None)(
        httpx.get(client_a['url']+'/api/image-studio/jobs/'+partial['id']).json()),seconds=35)
    assert len(partial_result['images'])==2 and partial_result['completed']==2
    direct=httpx.post(client_a['url']+'/api/generation-providers/image/jobs',json={'prompt':'server API creation'}).json()
    assert direct['lan'] and direct['device_name']=='client-a'
    def direct_saved():
        values=httpx.get(client_a['url']+'/api/works/page?media_type=image&mine=true&limit=200').json()['items']
        return next((value for value in values if value.get('job_id')==direct['id']),None)
    archived=wait_for(direct_saved,seconds=35)
    assert Path(archived['local_path']).parent==server['root']/'saved-works'
    httpx.delete(server_url+'/test/busy').raise_for_status()
    for worker in [worker_b,worker_c]:httpx.post(worker['url']+'/test/lose-ack',json={'enabled':False}).raise_for_status()
    httpx.post(client_d['url']+'/api/lan/local/disconnect').raise_for_status()
    httpx.post(client_d['url']+'/test/busy').raise_for_status()
    standalone=httpx.post(client_d['url']+'/api/generate',json={'prompt':'standalone pool'}).json()
    standalone_result=wait_for(lambda:(lambda row:row if row['status']=='done' else None)(
        httpx.get(client_d['url']+'/api/jobs/'+standalone['id']).json()),seconds=35)
    assert standalone_result['device_name']=='client-d' and standalone_result['execution_device']!='client-d'
    standalone_work = standalone_result['works'][0]
    receipt = httpx.post(client_d['url']+'/api/lan/transfer/manifest',json={
        'id':standalone['id'],'kind':'video','output':standalone_work['output']}).json()
    assert httpx.post(client_d['url']+'/api/lan/transfer/confirm',json=receipt).json() == {'deleted': True}
    assert httpx.post(client_d['url']+'/api/lan/transfer/confirm',json=receipt).json() == {'deleted': True}
    assert not Path(standalone_work['local_path']).exists()
    httpx.delete(client_d['url']+'/test/busy').raise_for_status()
    # 新旧作品统一分页，公共 API 原结果不被共享作品合并改写。
    httpx.post(server_url+'/test/legacy',json={'count':251}).raise_for_status()
    first=httpx.get(client_a['url']+'/api/works/page?media_type=all&limit=2&offset=0').json()
    second=httpx.get(client_a['url']+'/api/works/page?media_type=all&limit=2&offset=2').json()
    assert first['total']>251 and second['total']==first['total']
    assert {item['id'] for item in first['items']}.isdisjoint(item['id'] for item in second['items'])
    original=httpx.get(server_url+'/api/works/page?limit=2',headers={'Authorization':'Bearer fixture'}).json()
    assert original['total']==251
    httpx.post(server_url+'/test/legacy',json={'count':0}).raise_for_status()
    # 两个独立浏览器上下文读取真实服务状态，客户机助手只有服务器来源。
    from playwright.sync_api import sync_playwright, expect
    with sync_playwright() as p:
        browser=p.chromium.launch(headless=True,channel='chrome')
        contexts=[browser.new_context(viewport={'width':1440,'height':1080}) for _ in range(2)]
        screenshots=ROOT/'.tmp/lan363-verification/browser'
        screenshots.mkdir(parents=True,exist_ok=True)
        for context,node in zip(contexts,[server,client_a]):
            page=context.new_page()
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.goto(node['url']+'/test/layout')
            page.wait_for_function('window.ready===true')
            expect(page.get_by_role('heading',name='局域网节点',exact=True)).to_be_visible()
            if node==client_a:
                expect(page.get_by_role('switch',name='作为算力节点',exact=True)).to_be_disabled()
                assert page.evaluate('providers().length')==1
                assert page.evaluate('providers()[0].serverManaged')
                blocked=page.evaluate("async()=>{try{await assistant('local_assistant',{request:{action:'load'}});return false}catch(error){return error.message}}")
                assert '本地 AI 助手不可选' in blocked
            page.screenshot(path=str(screenshots/(node['name']+'.png')),full_page=True)
            page.set_viewport_size({'width':390,'height':844})
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            assert not errors,errors
        httpx.post(client_a['url']+'/test/offline-server',json={'base_url':f'http://127.0.0.1:{free_port()}'}).raise_for_status()
        offline=httpx.get(client_a['url']+'/api/lan/local/state',timeout=10).json()
        assert offline['server'] and offline['server_error'] and not offline['assistant']['enabled']
        page=contexts[1].new_page()
        page.goto(client_a['url']+'/test/layout')
        page.wait_for_function('window.ready===true')
        expect(page.get_by_role('button',name='断开服务器',exact=True)).to_be_visible()
        page.get_by_role('button',name='断开服务器',exact=True).click()
        expect(page.get_by_text('自主计算 · 空闲算力自动协作',exact=True)).to_be_visible()
        browser.close()


def test_image_optimizer_routes_before_local_provider_selection(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import app.lan_assistant as routing
    from app.image_prompt_optimizer import optimize_image_prompt
    calls=[]
    assistants=SimpleNamespace(optimize_image=lambda prompt,references,options:(calls.append((prompt,references,options)) or {'prompt':'node optimized','optimizer':{'source':'assistant'}}))
    runtime=SimpleNamespace(root=tmp_path,config=SimpleNamespace(data={'server_enabled':True}),configured_nodes=lambda:[{'base_url':'node'}],assistants=assistants)
    monkeypatch.setattr(routing,'_runtime',runtime)
    assert optimize_image_prompt('brief',[b'pixels'],width=640,height=360)['prompt']=='node optimized'
    assert calls[0][1]==[b'pixels'] and calls[0][2]['width']==640


def test_manual_upscale_recovers_and_can_be_deleted_while_running(devices):
    server, *_ = devices
    base = server['url']
    with httpx.Client(base_url=base, trust_env=False, timeout=15) as client:
        def status(path, identifier, expected):
            return wait_for(lambda: (lambda row: row if row.get('status') == expected else None)(
                client.get(f'{path}/{identifier}').json()), seconds=35)

        def original(prompt):
            job = client.post('/api/generate', json={'prompt': prompt})
            job.raise_for_status()
            result = status('/api/jobs', job.json()['id'], 'done')
            assert result['id'] != result['works'][0]['id']
            return result

        first = original('手动超分恢复')
        work = first['works'][0]
        client.post('/test/busy').raise_for_status()
        payload = {'work_id': work['id'], 'request_id': 'resume-upscale', '_fixture_delay': 8}
        queued = client.post('/api/upscale', json=payload)
        queued.raise_for_status()
        assert queued.json()['status'] == 'queued'
        assert client.post('/api/upscale', json=payload).json()['task_id'] == 'resume-upscale'
        client.delete('/test/busy').raise_for_status()
        status('/api/upscale', 'resume-upscale', 'running')
        client.post('/test/forget-upscales').raise_for_status()
        recovered = status('/api/upscale', 'resume-upscale', 'done')
        assert len([row for row in client.get('/test/events').json() if row['type'] == 'upscale']) == 2
        assert client.get(recovered['output']).content == client.get(work['output']).content
        history = client.get('/api/job-history').raise_for_status().json()['items']
        original_row = next(row for row in history if row['id'] == first['id'])
        assert original_row['upscale']['status'] == 'done'
        assert original_row['upscale']['output'] == recovered['output']
        assert client.get(f"/api/jobs/{first['id']}").json()['upscale'] == original_row['upscale']
        client.delete(f"/api/lan/works/{work['id']}?include_upscale=true").raise_for_status()
        assert client.get(f"/api/jobs/{first['id']}").status_code == 404
        assert client.get(work['output']).status_code == 404 and client.get(recovered['output']).status_code == 404

        second = original('运行中删除')
        work = second['works'][0]
        client.post('/api/upscale', json={'work_id': work['id'], 'request_id': 'cancel-upscale',
                                         '_fixture_delay': 8}).raise_for_status()
        status('/api/upscale', 'cancel-upscale', 'running')
        deleted = client.delete(f"/api/lan/works/{work['id']}?include_upscale=true")
        assert deleted.json() == {'deleted': True}
        assert client.get(f"/api/jobs/{second['id']}").status_code == 404
        canceled = status('/api/upscale', 'cancel-upscale', 'canceled')
        assert not canceled['output'] and not canceled.get('works')
        assert not list((server['root'] / 'outputs/web').glob('lan-upscale-input-*.mp4'))
        assert client.get('/api/works/page').json()['items'] == []



def test_cluster_priority_and_cluster_only_for_host_and_clients(devices):
    server, worker_b, worker_c, client_a, client_d = devices
    host = server['url']
    worker = worker_b['url']
    secondary = worker_c['url']
    offline = f'http://127.0.0.1:{free_port()}'
    panel_path = server['root'] / 'config/control-panel-settings.json'

    def configure(addresses):
        panel_path.write_text(json.dumps({'compute_nodes': [
            {'address': address, 'name': name, 'enabled': True} for name, address in addresses
        ]}), encoding='utf-8')

    def submit(client, prompt):
        return session.post(client['url'] + '/api/generate', json={'prompt': prompt}).raise_for_status().json()

    def read(task):
        return session.get(host + '/api/jobs/' + task['id']).raise_for_status().json()

    def wait_done(task):
        return wait_for(lambda: (lambda row: row if row['status'] == 'done' else None)(read(task)))

    def local_generations():
        return [event for event in session.get(host + '/test/events').json() if event['type'] == 'generate']

    with httpx.Client(trust_env=False, timeout=10) as session:
        for client in (client_a, client_d):
            session.post(client['url'] + '/api/lan/local/connect',
                         json={'base_url': host, 'access_code': '0007'}).raise_for_status()

        configure([('cloud-priority', worker), ('offline', offline)])
        state = session.get(host + '/api/lan/local/state').raise_for_status().json()
        assert state['server_enabled'] and not state['cluster_only']
        assert state['self']['compute_enabled']
        first = wait_done(submit(server, '默认模式集群优先'))
        assert first['execution_device'] == 'cloud-priority' and first['owner_id'] == state['device_id']
        assert local_generations() == []

        session.post(worker + '/test/busy').raise_for_status()
        fallback = wait_done(submit(client_a, '集群忙碌时用本机'))
        assert fallback['execution_device'] == server['name']
        assert fallback['device_name'] == client_a['name']
        assert [event['id'] for event in local_generations()] == [fallback['id']]

        # 通过实际页面保存开关，刷新后仍显示正确模式。客户机隐藏服务器设置。
        from playwright.sync_api import expect, sync_playwright
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True, channel='chrome')
            page = browser.new_page()
            page.goto(host + '/test/layout')
            page.wait_for_function('window.ready===true')
            toggle = page.get_by_role('switch', name='仅使用集群算力节点')
            expect(toggle).to_have_attribute('aria-checked', 'false')
            toggle.click()
            expect(toggle).to_have_attribute('aria-checked', 'true')
            page.reload()
            page.wait_for_function('window.ready===true')
            expect(toggle).to_have_attribute('aria-checked', 'true')
            page.goto(client_a['url'] + '/test/layout')
            page.wait_for_function('window.ready===true')
            expect(toggle).to_be_hidden()
            browser.close()

        state = session.get(host + '/api/lan/local/state').raise_for_status().json()
        assert state['cluster_only'] and not state['self']['compute_enabled']
        assert LanConfig(server['root']).cluster_only
        strict = [(node, submit(node, '仅集群：' + node['name'])) for node in (server, client_a, client_d)]

        # 已添加的节点一个繁忙、一个离线，另一台自动发现的空闲节点没有加入集群。
        time.sleep(2.5)
        for node, task in strict:
            waiting = read(task)
            assert waiting['status'] == 'queued'
            assert waiting['device_name'] == node['name']
            assert not waiting.get('execution_device')
            assert '集群' in waiting['message']
        assert [event['id'] for event in local_generations()] == [fallback['id']]
        assert not any(event['type'] == 'generate' for event in session.get(secondary + '/test/events').json())

        assert session.post(client_d['url'] + '/api/comfy/start').status_code == 409
        rejected = session.post(host + '/api/lan/worker/submit', json={
            'id': 'foreign', 'kind': 'video', 'owner_id': 'foreign', 'payload': {'prompt': '保持本机空闲'},
        })
        assert rejected.status_code == 409
        assert not any(event['type'] == 'comfy-start' for event in session.get(host + '/test/events').json())

        configure([('cloud-priority', worker), ('cluster-secondary', secondary)])
        session.delete(worker + '/test/busy').raise_for_status()
        done = [wait_done(task) for _, task in strict]
        assert {row['execution_device'] for row in done} == {'cloud-priority', 'cluster-secondary'}
        assert {row['device_name'] for row in done} == {server['name'], client_a['name'], client_d['name']}
        for row in done:
            assert row['execution_task_id'] == row['works'][0]['source_job_id']
            assert file_digest(row['works'][0]['local_path']) == row['works'][0]['sha256']
        assert [event['id'] for event in local_generations()] == [fallback['id']]


@pytest.mark.parametrize('lose_submission', [False, True])
def test_legacy_compute_api_submits_once_with_node_assigned_id(devices, lose_submission):
    server, worker, _, client, _ = devices
    host = server['url']
    cloud = worker['url']
    panel = {'compute_nodes': [{'address': cloud, 'name': 'legacy-cloud', 'enabled': True}]}
    (server['root'] / 'config/control-panel-settings.json').write_text(json.dumps(panel), encoding='utf-8')
    with httpx.Client(trust_env=False, timeout=10) as session:
        session.post(cloud + '/test/legacy-compute', json={'lose_submission': lose_submission}).raise_for_status()
        assert session.get(cloud + '/api/lan/info').status_code == 404
        session.post(host + '/api/lan/local/settings', json={'cluster_only': True}).raise_for_status()
        session.post(client['url'] + '/api/lan/local/connect',
                     json={'base_url': host, 'access_code': '0007'}).raise_for_status()
        clone = session.post(host + '/api/clone/tasks/generate', json={'prompt': '需要新版节点',
                             'input_mode': 'materials'}).raise_for_status().json()
        item = session.post(client['url'] + '/api/generate', json={'prompt': 'legacy cloud'}).raise_for_status().json()
        path = '/api/jobs/' + item['id']

        def generated():
            return [event for event in session.get(cloud + '/test/events').raise_for_status().json() if event['type'] == 'generate']

        def result():
            return session.get(host + path).raise_for_status().json()

        remote = wait_for(generated)[0]
        assert remote['id'] != item['id']
        if lose_submission:
            failed = wait_for(lambda: (lambda row: row if row['status'] == 'error' else None)(result()))
            assert '提交结果未确认' in failed['error']
            time.sleep(2)
        else:
            row = wait_for(lambda: (lambda value: value if value['status'] == 'done' else None)(result()))
            assert row['execution_device'] == 'legacy-cloud'
            assert row['id'] == item['id']
            assert row['works'][0]['source_job_id'] == remote['id']
            content = session.get(client['url'] + row['output']).raise_for_status().content
            assert hashlib.sha256(content).hexdigest() == row['works'][0]['sha256']
        assert generated() == [remote]
        clone_state = session.get(host + '/api/clone/tasks/' + clone['id']).raise_for_status().json()
        assert clone_state['status'] == 'queued'
        assert not session.get(host + '/test/events').raise_for_status().json()

def test_uploaded_upscale_waits_for_cloud_and_publishes_local_copy(devices):
    server, worker, *_ = devices
    source = server['root'].parent / 'sample.mp4'
    data = source.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    route = server['url']+'/api/lan/upscale/availability'
    assert httpx.get(route).raise_for_status().json() == {'remote_available':False}
    panel = server['root']/'config/control-panel-settings.json'
    panel.write_text(json.dumps({'compute_nodes': [
        {'address':f'http://127.0.0.1:{free_port()}', 'enabled':True},
        {'address':worker['url'], 'enabled':False},
    ]}), encoding='utf-8')
    assert httpx.get(route).raise_for_status().json() == {'remote_available':False}
    panel.write_text(json.dumps({
        'compute_nodes': [{'address': worker['url'], 'name': 'cloud-upscale', 'enabled': True}]
    }), encoding='utf-8')
    with httpx.Client(base_url=server['url'], trust_env=False, timeout=10) as client:
        assert client.get(route).raise_for_status().json() == {'remote_available':True}
        httpx.post(worker['url']+'/test/busy').raise_for_status()
        assert client.get(route).raise_for_status().json() == {'remote_available':True}
        client.put('/api/lan/materials/'+digest,params={'filename':'archived.mp4'},content=data).raise_for_status()
        payload = {'material_sha256':digest,'request_id':'uploaded-upscale'}
        assert client.post('/api/upscale',json=payload).raise_for_status().json()['task_id']=='uploaded-upscale'
        time.sleep(2.3)
        assert client.get('/api/upscale/uploaded-upscale').json()['status']=='queued'
        assert not any(event['type']=='upscale' for event in client.get('/test/events').json())
        httpx.delete(worker['url']+'/test/busy').raise_for_status()
        def finished():
            row = client.get('/api/upscale/uploaded-upscale').raise_for_status().json()
            return row if row['status']=='done' else None
        row = wait_for(finished,seconds=35)
        assert row['execution_device']=='cloud-upscale'
        assert client.post('/api/upscale',json=payload).json()['task_id']=='uploaded-upscale'
        assert len([event for event in httpx.get(worker['url']+'/test/events').json() if event['type']=='upscale'])==1
        assert Path(row['works'][0]['local_copy_path']).read_bytes()==data
        assert client.get(row['output']).content==data
        assert source.read_bytes()==data

def test_archived_upscale_uses_idle_worker_and_returns_a_private_result(devices):
    from uuid import uuid4

    server, worker, _, client_a, client_d = devices
    with httpx.Client(trust_env=False, timeout=15) as client:
        host = server['url']
        (server['root']/'config/control-panel-settings.json').write_text(json.dumps({'compute_nodes': [
            {'address': worker['url'], 'name': worker['name'], 'enabled': True},
        ]}), encoding='utf-8')
        for peer in (client_a, client_d):
            client.post(peer['url']+'/api/lan/local/connect', json={'base_url':host,'access_code':'0007'}).raise_for_status()
        requester, other = client_a['url'], client_d['url']
        probe = requester+'/api/lan/upscale/availability?idle_only=true'
        client.post(worker['url']+'/test/busy').raise_for_status()
        assert client.get(probe).raise_for_status().json() == {'remote_available':False,'idle_only':True}
        client.delete(worker['url']+'/test/busy').raise_for_status()
        assert client.get(probe).raise_for_status().json() == {'remote_available':True,'idle_only':True}
        media = (server['root'].parent/'sample.mp4').read_bytes()
        digest = hashlib.sha256(media).hexdigest()
        client.put(requester+f'/api/lan/materials/{digest}?filename=client-archive.mp4',content=media).raise_for_status()
        identifier = str(uuid4())
        client.post(requester+'/api/lan/upscale/local-archive',
                    json={'material_sha256':digest,'request_id':identifier}).raise_for_status()
        executing = worker['url']+'/api/lan/local/upscale-executions'
        def execution_state():
            rows = client.get(executing).raise_for_status().json()['items']
            return next((row['status'] for row in rows if row['id'] == identifier), None)
        wait_for(lambda: execution_state() in {'queued','running'})
        assert client.get(requester+'/api/lan/local/upscale-executions').json()['items'] == []
        status_url = requester+'/api/upscale/'+identifier
        job = wait_for(lambda: (lambda row: row if row.get('status') == 'done' else None)(
            client.get(status_url).raise_for_status().json()), seconds=35)
        assert job['execution_device'] == worker['name']
        output = job['works'][0]['output']
        assert client.get(other+'/api/upscale/'+identifier).status_code == 404
        assert client.get(other+output).status_code == 404
        assert client.get(requester+output).raise_for_status().content == media
        assert hashlib.sha256(media).hexdigest() == job['works'][0]['sha256']
        assert all(item['output']!=output for item in client.get(host+'/api/works/page').json()['items'])
        assert not list((worker['root']/'outputs/web').glob('lan-upscale-input-*.mp4'))
        assert execution_state() == 'returning'
        worker_store = CollaborationStore(worker['root'])
        receipt = worker_store.get('workers', identifier)
        worker_store.save('workers',identifier,{**receipt,'handoff_at':time.time()-601})
        assert execution_state() is None
        assert client.get(requester+output).content == media
        worker_store.save('workers',identifier,receipt)
        assert client.delete(other+output).status_code == 404
        assert execution_state() == 'returning'
        # 实际写入请求机并校验；模拟节点已经撤卡、通知回包丢失。
        local_movie = client_a['root'] / 'returned.mp4'
        local_movie.write_bytes(client.get(requester+output).raise_for_status().content)
        assert file_digest(local_movie) == job['works'][0]['sha256']
        client.post(worker['url']+'/test/lose-ack',json={'enabled':True}).raise_for_status()
        client.delete(requester+output).raise_for_status()
        wait_for(lambda: execution_state() is None)
        store = CollaborationStore(server['root'])
        wait_for(lambda: not store.get('tasks',identifier).get('delivery_notice_pending'),seconds=35)
        client.delete(requester+output).raise_for_status()
        assert client.get(requester+output).status_code == 404
        assert client.get(status_url).json()['received_local'] is True
