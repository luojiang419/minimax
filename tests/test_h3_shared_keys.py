"""使用真实 H3 路由与隔离密钥库验证共享鉴权，不调用 GPU。"""
from unittest.mock import Mock

from fastapi.testclient import TestClient

from app.jobs import Job
from tests.test_qwen_keys import api_for, auth_studio


def video_api(studio, monkeypatch, tmp_path):
    import app.server as server

    api = api_for(studio, monkeypatch)
    job = Job(id='video-fixture', status='done', output='/outputs/result.mp4')
    manager = Mock(create=Mock(return_value=job), get=Mock(return_value=job),
                   cancel=Mock(return_value=job), queue_details=Mock(return_value={}))
    monkeypatch.setattr(server, 'jobs', manager)
    monkeypatch.setattr(server, '_archive_api_reference_payload', lambda payload: payload)
    monkeypatch.setattr(server, 'WEB_OUTPUT_DIR', tmp_path)
    (tmp_path / 'result.mp4').write_bytes(b'fixture-video')
    for path, endpoint, methods in (
        ('/api/generate', server.generate, ['POST']),
        ('/api/generate-upload', server.generate_upload, ['POST']),
        ('/api/jobs/{job_id}', server.job_status, ['GET']),
        ('/api/jobs/{job_id}', server.cancel_job, ['DELETE']),
        ('/api/jobs/{job_id}/download', server.download_job_output, ['GET']),
    ):
        api.add_api_route(path, endpoint, methods=methods)
    return api, manager


def test_same_key_for_image_and_h3_generation_upload_poll_download_and_cancel(auth_studio, monkeypatch, tmp_path):
    api, manager = video_api(auth_studio, monkeypatch, tmp_path)
    token = auth_studio.keys.create('同一应用')['api_key']
    headers = {'Authorization': 'Bearer ' + token}
    with TestClient(api, base_url='http://node:7860', client=('198.51.100.10', 40000)) as client:
        assert client.get('/v1/models', headers=headers).status_code == 200
        assert client.post('/api/generate', json={'prompt': 'video'}, headers=headers).status_code == 200
        assert client.post('/api/generate-upload', data={'prompt': 'upload'},
                           files={'unused': ('empty.txt', b'fixture')}, headers=headers).status_code == 200
        assert client.get('/api/jobs/video-fixture', headers=headers).json()['status'] == 'done'
        assert client.get('/api/jobs/video-fixture/download', headers=headers).content == b'fixture-video'
        assert client.delete('/api/jobs/video-fixture', headers=headers).status_code == 200
        assert manager.create.call_count == 2
        assert auth_studio.keys.list()[0]['calls_today'] == 6
        for bad_headers in ({'Authorization': 'Bearer invalid'}, {'Authorization': 'Basic invalid'}):
            for path, method in (('/api/generate', 'POST'), ('/api/generate-upload', 'POST'),
                                 ('/api/jobs/video-fixture', 'GET'), ('/api/jobs/video-fixture', 'DELETE'),
                                 ('/api/jobs/video-fixture/download', 'GET')):
                assert client.request(method, path, headers=bad_headers).status_code == 401
        assert manager.create.call_count == 2
        # H3 旧调用方及算力节点继续免 Key；配置 Key 的第三方调用不能传无效 Key。
        assert client.post('/api/generate', json={'prompt': 'legacy'}).status_code == 200
    with TestClient(api, base_url='http://127.0.0.1:7860', client=('127.0.0.1', 40000)) as local:
        assert local.post('/api/generate', json={'prompt': 'local'}).status_code == 200


def test_rotation_disabling_and_deletion_apply_to_both_models(auth_studio, monkeypatch, tmp_path):
    api, _ = video_api(auth_studio, monkeypatch, tmp_path)
    key = auth_studio.keys.create('生命周期')
    with TestClient(api, base_url='http://node:7860', client=('198.51.100.10', 40000)) as client:
        def check(token, expected):
            headers = {'Authorization': 'Bearer ' + token}
            for path in ('/v1/models', '/api/jobs/video-fixture', '/api/jobs/video-fixture/download'):
                assert client.get(path, headers=headers).status_code == expected
        check(key['api_key'], 200)
        new_token = auth_studio.keys.rotate(key['id'])['api_key']
        check(key['api_key'], 401)
        check(new_token, 200)
        auth_studio.keys.disable(key['id'])
        check(new_token, 401)
        auth_studio.keys.delete(key['id'])
        check(new_token, 401)


def test_access_lists_separate_image_legacy_port_and_h3_main_port(auth_studio, monkeypatch):
    import app.qwen_key_routes as routes

    monkeypatch.setattr(routes, 'client_addresses', lambda: ['192.168.1.50'])
    auth_studio.keys.listeners = [{'port': 8193, 'listening': True}]
    api = api_for(auth_studio, monkeypatch)
    with TestClient(api, base_url='http://127.0.0.1:7861', client=('127.0.0.1', 40000)) as client:
        access = client.get('/api/qwen/access').json()
        assert access['client_url'] == 'http://192.168.1.50:8193'
        assert access['h3_url'] == 'http://192.168.1.50:7861'
