"""检查实际服务的静态入口，避免通配静态测试服务器掩盖安装版缺失路由。"""
import re
from urllib.parse import urljoin

from fastapi.testclient import TestClient


def test_actual_service_serves_every_clone_module_dependency():
    from app.server import app

    pending = ['/clone-center/openjutsu.js']
    visited = set()
    with TestClient(app) as client:
        while pending:
            path = pending.pop()
            if path in visited:
                continue
            visited.add(path)
            response = client.get(path)
            assert response.status_code == 200, path
            assert 'javascript' in response.headers['content-type'], path
            for reference in re.findall(r'(?:from\s*|import\s*)[\'"]([^\'"]+)[\'"]', response.text):
                if reference.startswith('.'):
                    pending.append(urljoin(path, reference))
        for path in ['/clone-center/openjutsu.css', '/clone-center/comparison.css', '/clone-center/style.css']:
            response = client.get(path)
            assert response.status_code == 200 and 'css' in response.headers['content-type']
    assert {'/task-time.js', '/media-upload.js', '/generation-service.js', '/service-endpoint.js',
            '/clone-center/comparison.js'} <= visited
