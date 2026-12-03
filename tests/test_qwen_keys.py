"""Key 管理、旧密钥迁移、原端口路由及跨 Key 资源隔离；不调用 GPU。"""
import hashlib
import json
import sqlite3
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.image_studio as image_module
from app.qwen_key_migration import migrate_legacy
from app.qwen_keys import protect_key
from tests.test_image_studio import finished, png, studio as backend_studio

auth_studio = backend_studio


def api_for(studio, monkeypatch):
    monkeypatch.setattr(image_module, 'ImageStudio', lambda _: studio)
    api = FastAPI()
    image_module.install_routes(api, Mock(_comfy=studio.comfy))
    return api


def test_key_lifecycle_and_management_are_local_only(auth_studio, monkeypatch):
    studio = auth_studio
    api = api_for(studio, monkeypatch)
    with TestClient(api, base_url='http://127.0.0.1:7860', client=('127.0.0.1', 42000)) as admin:
        created = admin.post('/api/qwen/keys', json={'name': '电商主图'}).json()
        key_id, token = created['id'], created['api_key']
        keys = admin.get('/api/qwen/keys').json()['keys']
        assert keys[0]['can_reveal'] and token not in json.dumps(keys)
        assert admin.get(f'/api/qwen/keys/{key_id}/secret').json()['api_key'] == token
        assert admin.get(f'/api/qwen/keys/{key_id}/secret').headers['cache-control'] == 'no-store'
        assert admin.post('/api/qwen/keys', json={'name': '电商主图'}).status_code == 409
        assert admin.post('/api/qwen/keys', json={'name': ' '}).status_code == 422
        assert admin.post('/api/qwen/keys', json={'name': '恶意来源'}, headers={'Origin': 'https://example.com'}).status_code == 403
        with TestClient(api, base_url='http://server:8193', client=('198.51.100.10', 42000)) as external:
            assert external.get('/health').status_code == 401
            assert external.get('/api/keys').status_code == 404
            assert external.get('/qwen/api/keys').status_code == 404
            assert external.get('/api/qwen/keys').status_code == 404
            assert external.get('/docs').status_code == 404
            headers = {'Authorization': 'Bearer ' + token}
            assert external.get('/health', headers=headers).status_code == 200
            assert external.get('/v1/models', headers=headers).status_code == 200
            assert external.get('/qwen/v1/models', headers=headers).status_code == 200
            new_token = admin.post(f'/api/qwen/keys/{key_id}/rotate').json()['api_key']
            assert new_token != token
            assert external.get('/health', headers=headers).status_code == 401
            new_headers = {'Authorization': 'Bearer ' + new_token}
            assert external.get('/health', headers=new_headers).status_code == 200
            admin.post(f'/api/qwen/keys/{key_id}/disable').raise_for_status()
            assert external.get('/health', headers=new_headers).status_code == 401
        assert admin.delete(f'/api/qwen/keys/{key_id}').status_code == 204
        assert studio.keys.setting('authentication_enabled') is True
        with TestClient(api, base_url='http://server:7860', client=('198.51.100.10', 42000)) as external:
            assert external.get('/api/qwen/keys').status_code == 403
            assert external.get('/qwen/api/images').status_code == 401


def test_keys_cannot_read_or_modify_other_keys_assets_on_any_image_route(auth_studio, monkeypatch):
    studio = auth_studio
    first, second = studio.keys.create('A'), studio.keys.create('B')
    api = api_for(studio, monkeypatch)
    with TestClient(api, base_url='http://server:8193', client=('198.51.100.10', 42000)) as client:
        first_headers = {'Authorization': 'Bearer ' + first['api_key']}
        second_headers = {'Authorization': 'Bearer ' + second['api_key']}
        result = client.post('/api/jobs', headers=first_headers, json={'prompt': 'Key A 的图片', 'size': '512x512', 'steps': 1})
        assert result.status_code == 202, result.text
        job = finished(studio, result.json()['id'])
        image_id = job['images'][0]['id']
        assert job['key_id'] == first['id'] and job['images'][0]['key_id'] == first['id']
        assert client.get('/api/jobs', headers=second_headers).json()['jobs'] == []
        assert client.get('/api/images', headers=second_headers).json()['images'] == []
        assert client.get(f'/api/jobs/{job["id"]}', headers=second_headers).status_code == 404
        for suffix in ('', '/file', '/references/0'):
            assert client.get(f'/api/images/{image_id}{suffix}', headers=second_headers).status_code == 404
        assert client.post(f'/api/images/{image_id}/favorite', headers=second_headers).status_code == 404
        assert client.delete(f'/api/images/{image_id}', headers=second_headers).status_code == 404
        assert client.get('/api/images', params={'key_id': first['id']}, headers=second_headers).json()['images'] == []
        assert client.get('/api/images', headers=first_headers).json()['images'][0]['id'] == image_id
        assert client.get('/api/images/' + image_id + '/file', headers=first_headers).status_code == 200
        sync = client.post('/v1/images/generations', headers=second_headers, json={'prompt': 'Key B 同步图片', 'size': '512x512', 'steps': 1})
        assert sync.status_code == 200
        assert '/api/images/' in sync.json()['data'][0]['url']
        assert client.get(sync.json()['data'][0]['url'], headers=second_headers).status_code == 200
    with TestClient(api, base_url='http://server:7860', client=('198.51.100.10', 42000)) as native:
        assert native.get('/api/image-studio/images', headers=second_headers).json()['images'][0]['key_id'] == second['id']
        assert native.get(f'/api/image-studio/images/{image_id}/file', headers=second_headers).status_code == 404
        assert native.get(f'/api/image-studio/jobs/{job["id"]}', headers=second_headers).status_code == 404
        assert native.get('/v1/models').status_code == 401
        for index in range(110):
            studio.save('jobs', {'id':f'other-{index}', 'status':'completed', 'phase':'completed', 'created_at':9999999999 + index,
                                'total':1, 'completed':1, 'images':[], 'key_id':second['id'], 'key_name':second['name']})
        own_jobs = native.get('/api/image-studio/jobs', headers=first_headers).json()['jobs']
        assert [item['id'] for item in own_jobs] == [job['id']]
        import app.server as server
        monkeypatch.setattr(server, 'image_studio', studio)
        monkeypatch.setattr(server, 'jobs', Mock(page_works=lambda **params: {'items':params['image_items'], 'total':len(params['image_items'])}))
        api.add_api_route('/api/works/page', server.works_page)
        own_works = native.get('/api/works/page?media_type=image', headers=second_headers).json()['items']
        assert all(item['key_id'] == second['id'] for item in own_works)
        assert native.get('/api/works/page?media_type=image').status_code == 401


def legacy_database(directory: Path):
    directory.mkdir()
    path = directory / 'gallery.sqlite3'
    db = sqlite3.connect(path)
    db.executescript('''
      CREATE TABLE api_keys(id TEXT PRIMARY KEY,name TEXT,token_hash TEXT,token_prefix TEXT,token_value BLOB,disabled INTEGER,created_at INTEGER,last_used_at INTEGER,calls_today INTEGER,calls_day INTEGER);
      CREATE TABLE images(id TEXT PRIMARY KEY,filename TEXT,prompt TEXT,width INTEGER,height INTEGER,steps INTEGER,seed INTEGER,created_at INTEGER,favorite INTEGER,owner_id TEXT,key_id TEXT,key_name TEXT);
      CREATE TABLE generation_jobs(id TEXT PRIMARY KEY,prompt TEXT,status TEXT,total INTEGER,completed INTEGER,image_ids TEXT,error TEXT,created_at INTEGER,finished_at INTEGER,owner_id TEXT,key_id TEXT,key_name TEXT);
      CREATE TABLE image_reference_sets(image_id TEXT,reference_set TEXT);
    ''')
    secrets = ['fixture-original-hash-key', 'fixture-original-encrypted-key']
    ids = ['a' * 32, 'b' * 32]
    for index, token in enumerate(secrets):
        db.execute('INSERT INTO api_keys VALUES(?,?,?,?,?,?,?,?,?,?)', (ids[index], 'Old ' + str(index), hashlib.sha256(token.encode()).hexdigest(), token[:10], protect_key(token.encode()) if index else None, 0, 100, 110, 12, 0))
    image_id, reference_set = 'c' * 32, 'd' * 32
    (directory / 'images').mkdir()
    (directory / 'images' / f'{image_id}.png').write_bytes(png())
    reference_dir = directory / 'references' / reference_set
    reference_dir.mkdir(parents=True)
    (reference_dir / '0.png').write_bytes(png())
    db.execute('INSERT INTO images VALUES(?,?,?,?,?,?,?,?,?,?,?,?)', (image_id, image_id + '.png', 'Old image', 128, 96, 4, 10, 100, 0, None, ids[0], 'Old 0'))
    db.execute('INSERT INTO image_reference_sets VALUES(?,?)', (image_id, reference_set))
    db.commit()
    db.close()
    return path, secrets, ids, image_id


def test_migration_preserves_hash_only_key_dpapi_history_and_is_idempotent(auth_studio, monkeypatch, tmp_path):
    studio = auth_studio
    source, tokens, ids, image_id = legacy_database(tmp_path / 'old-data')
    before = hashlib.sha256(source.read_bytes()).hexdigest()
    result = migrate_legacy(studio, source)
    assert result['keys'] == 2 and result['images'] == 1 and result['jobs'] == 1
    assert studio.keys.reveal(ids[1]) == tokens[1]
    api = api_for(studio, monkeypatch)
    with TestClient(api, base_url='http://server:8193', client=('198.51.100.10', 42000)) as old:
        headers = {'Authorization': 'Bearer ' + tokens[0]}
        assert old.get('/health', headers=headers).status_code == 200
        assert old.get('/api/images/' + image_id + '/file', headers=headers).status_code == 200
        history = old.get('/api/jobs/history-' + image_id, headers=headers).json()
        assert history['images'][0]['id'] == image_id
        detail = old.get('/api/images/' + image_id, headers=headers).json()
        assert old.get(detail['references'][0], headers=headers).status_code == 200
    with TestClient(api, base_url='http://127.0.0.1:8192', client=('127.0.0.1', 42000)) as admin:
        assert admin.get(f'/api/keys/{ids[0]}/secret').status_code == 409
        assert len(admin.get('/api/keys').json()['keys']) == 2
    studio.keys.disable(ids[0])
    studio.save('images', {**studio.get('images', image_id), 'favorite': True})
    assert migrate_legacy(studio, source)['already_migrated'] is True
    assert studio.get('images', image_id)['favorite'] is True
    assert next(item for item in studio.keys.list() if item['id'] == ids[0])['disabled'] == 1
    assert hashlib.sha256(source.read_bytes()).hexdigest() == before


def test_failed_file_copy_rolls_back_database_and_new_files(auth_studio, monkeypatch, tmp_path):
    import app.qwen_key_migration as migration
    studio = auth_studio
    source, _, _, image_id = legacy_database(tmp_path / 'old-data')
    original = migration.shutil.copyfile
    copied = []
    def fail_second(source, destination):
        if copied:
            raise OSError('fixture copy failure')
        copied.append(destination)
        return original(source, destination)
    monkeypatch.setattr(migration.shutil, 'copyfile', fail_second)
    with pytest.raises(OSError, match='fixture copy failure'):
        migrate_legacy(studio, source)
    assert studio.keys.list() == []
    assert not (studio.directory / (image_id + '.png')).exists()
    assert studio.list('images') == []


def test_occupied_legacy_port_is_reported_without_switching_or_stopping_it(auth_studio, monkeypatch):
    import socket
    import app.qwen_legacy_listeners as legacy
    keys = auth_studio.keys
    with keys.db() as db:
        db.execute("INSERT INTO qwen_api_settings VALUES('legacy_ports_enabled','true')")
    occupied = socket.socket()
    occupied.bind(('127.0.0.1', 0))
    occupied.listen()
    spare = socket.socket()
    spare.bind(('127.0.0.1', 0))
    available_port = spare.getsockname()[1]
    spare.close()
    monkeypatch.setattr(legacy, 'LEGACY_CONTROL_PORT', occupied.getsockname()[1])
    monkeypatch.setattr(legacy, 'LEGACY_PUBLIC_PORT', available_port)
    listeners = []
    try:
        listeners = legacy.bind_legacy_listeners(keys)
        assert len(listeners) == 1 and listeners[0].getsockname()[1] == available_port
        assert keys.listeners[0]['listening'] is False
        assert occupied.getsockname()[1] == keys.listeners[0]['port']
    finally:
        for listener in listeners:
            listener.close()
        occupied.close()


@pytest.mark.parametrize('physical, route, primary', [
    ('192.168.0.24', '198.18.0.1', '192.168.0.24'),
    (None, '192.168.0.24', '192.168.0.24'),
])
def test_copy_address_uses_primary_route_before_virtual_adapters(monkeypatch, physical, route, primary):
    import app.qwen_key_routes as routes
    from unittest.mock import MagicMock
    addresses = {'TUN': '198.18.0.1', 'LAN': '192.168.0.24', 'WSL': '172.29.160.1',
                 'loopback': '127.0.0.1', 'link-local': '169.254.100.1', 'offline': '192.168.5.2'}
    monkeypatch.setattr(routes.psutil, 'net_if_addrs', lambda: {
        name: [Mock(family=routes.socket.AF_INET, address=ip)] for name, ip in addresses.items()})
    monkeypatch.setattr(routes.psutil, 'net_if_stats', lambda: {
        name: Mock(isup=name != 'offline') for name in addresses})
    monkeypatch.setattr(routes, 'windows_primary_ipv4', lambda: physical)
    probe = MagicMock()
    probe.__enter__.return_value.getsockname.return_value = (route, 40000)
    monkeypatch.setattr(routes.socket, 'socket', lambda *_: probe)
    assert routes.client_addresses() == [primary, '198.18.0.1', '172.29.160.1']


def test_older_qwen_database_without_task_or_reference_tables_can_migrate(auth_studio, tmp_path):
    source, _, _, _ = legacy_database(tmp_path / 'old-data')
    with sqlite3.connect(source) as db:
        db.execute('DROP TABLE generation_jobs')
        db.execute('DROP TABLE image_reference_sets')
        db.execute('ALTER TABLE api_keys DROP COLUMN calls_today')
    result = migrate_legacy(auth_studio, source)
    assert result['keys'] == 2 and result['images'] == 1 and result['jobs'] == 1
    assert len(auth_studio.keys.list()) == 2
