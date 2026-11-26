"""异常任务清理保留活动任务、作品与回填数据，并遵守 Key 隔离。"""
import json

from fastapi.testclient import TestClient

from app.image_studio import ImageStudio
from tests.test_image_studio import png, studio as backend_studio
from tests.test_qwen_keys import api_for

studio = backend_studio


def seed(studio, job_id, status, *, key_id=None, output=False):
    job = {'id': job_id, 'status': status, 'key_id': key_id, 'images': [], 'created_at': 1}
    if output:
        item = {'id': 'a' * 32, 'job_id': job_id, 'key_id': key_id}
        studio.save('images', item)
        (studio.directory / f'{item["id"]}.png').write_bytes(png())
        job['images'] = [item]
    studio.save('jobs', job)
    return job


def test_cleanup_persists_and_keeps_active_jobs_and_partial_images(studio, monkeypatch):
    for status in ['queued', 'running', 'completed', 'failed', 'error', 'canceled', 'cancelled']:
        seed(studio, status, status)
    partial = seed(studio, 'partial', 'failed', output=True)
    # 有效输出属于另一个正常任务；异常任务快照中的同一图片不能作为有效输出。
    seed(studio, 'good', 'completed')
    good_image = {'id': 'b' * 32, 'job_id': 'good'}
    studio.save('images', good_image)
    (studio.directory / f'{good_image["id"]}.png').write_bytes(png())
    seed(studio, 'missing-file', 'completed')
    studio.save('images', {'id': 'c' * 32, 'job_id': 'missing-file'})
    api = api_for(studio, monkeypatch)
    with TestClient(api) as client:
        result = client.post('/api/image-studio/jobs/clear-abnormal')
        assert result.status_code == 200, result.text
        assert set(result.json()['removed_ids']) == {'completed', 'failed', 'error', 'canceled', 'cancelled', 'partial', 'missing-file'}
        assert result.json()['removed_count'] == 7
        assert {job['id'] for job in client.get('/api/image-studio/jobs').json()['jobs']} == {'queued', 'running', 'good'}
        assert client.get(f'/api/image-studio/images/{partial["images"][0]["id"]}/file').status_code == 200
        assert client.get('/api/image-studio/jobs/partial').json()['images'] == partial['images']
        assert client.post('/api/image-studio/jobs/clear-abnormal').json()['removed_count'] == 0
    # 模拟新进程重新加载；不触发启动时将 queued/running 标记为失败的恢复逻辑。
    with studio.db() as db:
        for job_id in ['queued', 'running']:
            job = studio.get('jobs', job_id)
            job['status'] = 'completed'
            db.execute('UPDATE jobs SET data=? WHERE id=?', (json.dumps(job), job_id))
    restored = ImageStudio(studio.comfy, studio.directory)
    try:
        # 上面已把活动任务改为 completed；没有图片的完成记录不再占位。
        assert {job['id'] for job in restored.list('jobs')} == {'good'}
        assert len(restored.list('images')) == 3
    finally:
        restored.executor.shutdown()


def test_cleanup_only_affects_authenticated_key(studio, monkeypatch):
    first, second = studio.keys.create('A'), studio.keys.create('B')
    seed(studio, 'own', 'failed', key_id=first['id'])
    seed(studio, 'foreign', 'failed', key_id=second['id'])
    seed(studio, 'admin', 'failed')
    api = api_for(studio, monkeypatch)
    with TestClient(api, base_url='http://server:7860', client=('198.51.100.10', 42000)) as client:
        path = '/api/image-studio/jobs/clear-abnormal'
        assert client.post(path).status_code == 401
        response = client.post(path, headers={'Authorization': 'Bearer ' + first['api_key']})
        assert response.status_code == 200, response.text
        assert response.json()['removed_ids'] == ['own']
    assert {job['id'] for job in studio.list('jobs')} == {'foreign', 'admin'}
