"""手机会话使用真实隔离 Key 库；不启动 GPU，保留 Key 资源隔离。"""
from fastapi.testclient import TestClient

from app.image_studio import ImageRequest
from app.qwen_keys import QwenPrincipal
from tests.test_image_studio import finished
from tests.test_qwen_keys import api_for
from tests.test_qwen_keys import auth_studio as image_studio_fixture

auth_studio = image_studio_fixture


def test_browser_session_supports_images_and_is_revoked_after_rotation(auth_studio, monkeypatch):
    studio = auth_studio
    key = studio.keys.create('phone')
    other = studio.keys.create('other')
    own = finished(studio,studio.create(ImageRequest(prompt='phone fixture'),QwenPrincipal(key['id'],key['name'],'api'))['id'])['images'][0]
    foreign = finished(studio,studio.create(ImageRequest(prompt='other fixture'),QwenPrincipal(other['id'],other['name'],'api'))['id'])['images'][0]
    api = api_for(studio,monkeypatch)
    with TestClient(api,base_url='http://server:7860',client=('192.168.0.20',1234)) as phone:
        assert phone.get('/api/image-studio/images').status_code == 401
        response = phone.post('/api/image-studio/session',headers={'Authorization':'Bearer '+key['api_key'],'Origin':'http://server:7860'})
        assert response.status_code == 200
        cookie = response.headers['set-cookie']
        assert 'HttpOnly' in cookie and 'SameSite=strict' in cookie and 'Path=/api/image-studio' in cookie
        assert key['api_key'] not in response.text and key['api_key'] not in cookie
        images = phone.get('/api/image-studio/images').json()['images']
        assert [item['id'] for item in images] == [own['id']]
        assert phone.get(f"/api/image-studio/images/{own['id']}/file").status_code == 200
        assert phone.get(f"/api/image-studio/images/{foreign['id']}/file").status_code == 404
        assert phone.get('/api/qwen/keys').status_code == 403
        assert phone.post('/api/image-studio/jobs',json={'prompt':'blocked'},headers={'Origin':'http://other.invalid'}).status_code == 403
        studio.keys.rotate(key['id'])
        assert phone.get('/api/image-studio/images').status_code == 401


def test_browser_session_rejects_bad_keys_and_logout_removes_access(auth_studio,monkeypatch):
    key = auth_studio.keys.create('phone')
    api = api_for(auth_studio,monkeypatch)
    with TestClient(api,base_url='https://server',client=('192.168.0.20',1234)) as phone:
        assert phone.post('/api/image-studio/session').status_code == 401
        assert phone.post('/api/image-studio/session',headers={'Authorization':'Bearer invalid'}).status_code == 401
        response = phone.post('/api/image-studio/session',headers={'Authorization':'Bearer '+key['api_key']})
        assert response.status_code == 200 and 'Secure' in response.headers['set-cookie']
        assert phone.get('/api/image-studio/images').status_code == 200
        assert phone.delete('/api/image-studio/session').status_code == 200
        assert phone.get('/api/image-studio/images').status_code == 401
