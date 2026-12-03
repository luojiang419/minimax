"""服务器历史在分页前按归档关联折叠文件记录。"""
from urllib.parse import quote

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.job_store import JobStore
from app.lan import install_lan


@pytest.mark.parametrize('source_node', ['', 'http://remote-worker'])
def test_server_history_shows_metadata_once_after_file_import(tmp_path, source_node):
    app = FastAPI()
    output = tmp_path / 'outputs/web'
    history = JobStore(tmp_path / 'jobs.db')

    @app.get('/api/job-history')
    def original(offset: int = 0, limit: int = 100):
        return history.list(offset=offset, limit=limit)

    runtime = install_lan(app, None, root=tmp_path, input_dir=tmp_path / 'input', output_dir=output)
    runtime.config.save({'server_enabled': True})
    source = tmp_path / 'sample.mp4'
    source.write_bytes(b'fixture video')
    name = '本地H3-original.mp4'
    work = runtime.storage.publish(source, {
        'id': 'archive', 'job_id': 'task', 'media_type': 'video', 'task_kind': 'video',
        'source_node': source_node, 'source_filename': quote(name), 'created_at': 10,
        'owner_id': runtime.config.data['device_id'],
    })
    runtime.store.save('tasks', 'task', {
        'id': 'task', 'kind': 'video', 'status': 'done', 'created_at': 10, 'lan': True,
        'works': [work], 'resolution': '608x352', 'steps': 8, 'user_name': 'Administrator',
    })
    for filename in (work['filename'], name, 'unrelated.mp4'):
        history.import_completed([{'id': 'file:' + filename, 'output': '/outputs/' + quote(filename), 'created_at': 1}])
    client = TestClient(app, base_url='http://127.0.0.1:8765')
    runtime.local_request = lambda path, method: client.get(path, headers={'x-minimax-lan-execute': runtime.internal_key}).json()
    first = client.get('/api/job-history?limit=1').json()
    assert first['total'] == (3 if source_node else 2)
    assert first['items'][0]['id'] == 'task'
    assert first['items'][0]['steps'] == 8
    assert first['items'][0]['user_name'] == 'Administrator'
    rest = client.get('/api/job-history?offset=1').json()['items']
    assert {item['id'] for item in rest} == ({'file:' + name} if source_node else set()) | {'file:unrelated.mp4'}

def test_remote_export_restores_lan_stream_with_receipt(tmp_path):
    import json
    from pathlib import Path

    app = FastAPI()
    root = tmp_path / 'server'
    runtime = install_lan(app, None, root=root, input_dir=root/'input', output_dir=root/'outputs/web')
    media = (Path(__file__).parent/'fixtures/mock-upstream-video.mp4').read_bytes()
    exported = tmp_path/'exported.mp4'
    exported.write_bytes(media)
    work = runtime.storage.publish(exported, {
        'id':'work', 'job_id':'parent', 'task_kind':'video', 'source_node':'http://worker',
        'source_job_id':'execution', 'source_filename':'render.mp4', 'media_type':'video', 'created_at':1,
    })
    path = Path(work['local_path'])
    path.unlink()
    index = root/'config/remote-node-tasks.json'
    index.write_text(json.dumps([{'id':'execution','sourceBase':'http://worker','downloadPath':str(exported)}]))
    client = TestClient(app)
    exported.write_bytes(b'x' + media[1:])
    assert client.get(work['output']).status_code == 410
    exported.write_bytes(media)
    response = client.get(work['output'],headers={'Range':'bytes=0-31'})
    assert response.status_code == 206 and response.content == media[:32]
    assert path.read_bytes() == media
