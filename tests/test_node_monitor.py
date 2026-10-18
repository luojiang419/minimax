import json
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi.testclient import TestClient

from node_monitor import agent
from node_monitor.install_reporter import BEGIN, boot_hook
from node_monitor.server import create_app

AGENT_KEY = 'test-agent-' + 'a' * 40
VIEW_KEY = 'test-view-' + 'v' * 40


@pytest.fixture
def monitor(tmp_path):
    now = [1000.0]
    config = {'database': str(tmp_path / 'nodes.sqlite3'), 'agent_key': AGENT_KEY,
              'view_key': VIEW_KEY, 'offline_after': 60}
    app = create_app(config, clock=lambda: now[0])
    with TestClient(app, client=('198.51.100.4', 32100)) as client:
        yield client, app, now, config


def report(**changes):
    return {'node_id': 'node-a', 'boot_id': 'boot-a', 'sequence': 1, 'name': '镜像节点',
            'instance_id': 'container-a', 'hostname': 'host-a', 'region': 'west-D',
            'access_urls': ['https://new-node.example.com:8443'], 'access_ips': ['1.1.1.1'],
            'local_ips': ['172.17.0.2'], 'public_port': 8443, 'public_scheme': 'https',
            'api_ready': True, 'service_message': '服务已就绪', 'app_version': '0.4.138',
            'uptime_seconds': 2, **changes}


def send(client, data, **headers):
    return client.post('/api/heartbeat', json=data,
                       headers={'Authorization': 'Bearer ' + AGENT_KEY, **headers})


def snapshot(client):
    return client.get(f'/m/{VIEW_KEY}/api/nodes').json()


def test_authentication_page_and_payload_limits(monitor):
    client, _, _, _ = monitor
    assert client.post('/api/heartbeat', json=report()).status_code == 401
    assert client.post('/api/heartbeat', json=report(), headers={'Authorization': 'Bearer ' + VIEW_KEY}).status_code == 401
    assert client.get('/m/wrong/api/nodes').status_code == 404
    page = client.get(f'/m/{VIEW_KEY}/')
    assert page.status_code == 200 and '算力节点监控' in page.text
    assert AGENT_KEY not in page.text and VIEW_KEY not in page.text
    assert page.headers['referrer-policy'] == 'no-referrer'
    assert send(client, report(access_urls=['javascript:alert(1)'])).status_code == 422
    assert send(client, report(access_urls=['https://user:password@host.test/'])).status_code == 422
    assert send(client, report(access_urls=['https://host.test/?secret=value'])).status_code == 422
    assert send(client, report(access_urls=['https://bad host.test:8443'])).status_code == 422
    assert send(client, report(access_ips=['not-an-ip'])).status_code == 422
    assert send(client, report(sequence=True)).status_code == 422
    assert send(client, report(), **{'content-length': 'bad'}).status_code == 400
    assert client.post('/api/heartbeat', content=b'x' * 65537,
        headers={'Authorization': 'Bearer ' + AGENT_KEY}).status_code == 413
    assert snapshot(client)['nodes'] == []


def test_online_offline_recovery_and_no_domain_fallback(monitor):
    client, _, now, _ = monitor
    assert send(client, report(access_urls=[], access_ips=[]), **{'X-Forwarded-For': '9.9.9.9'}).json()['accepted']
    node = snapshot(client)['nodes'][0]
    assert node['online'] and node['primary_url'] == 'https://198.51.100.4:8443'
    assert node['source_ip'] == '198.51.100.4' and node['address_source'] == 'observed_ip'
    now[0] += 61
    assert snapshot(client)['online_count'] == 0
    # 重放旧心跳不能伪造在线；新心跳恢复同一节点。
    assert not send(client, report()).json()['accepted']
    assert snapshot(client)['online_count'] == 0
    assert send(client, report(sequence=2, api_ready=False)).json()['accepted']
    result = snapshot(client)
    assert result['online_count'] == 1 and not result['nodes'][0]['api_ready']
    assert result['nodes'][0]['first_seen'] == 1000


def test_address_change_new_boot_and_stale_session_cannot_overwrite(monitor):
    client, _, now, _ = monitor
    assert send(client, report()).json()['accepted']
    now[0] += 10
    assert send(client, report(boot_id='boot-b', access_urls=['https://second.example.com:8443'])).json()['accepted']
    now[0] += 10
    assert not send(client, report(sequence=99)).json()['accepted']
    node = snapshot(client)['nodes'][0]
    assert node['primary_url'] == 'https://second.example.com:8443' and node['last_seen'] == 1010
    assert send(client, report(node_id='node-b', instance_id='container-b')).json()['accepted']
    assert snapshot(client)['total_count'] == 2


def test_registry_survives_monitor_restart(monitor):
    client, _, now, config = monitor
    send(client, report())
    app = create_app(config, clock=lambda: now[0])
    with TestClient(app) as restarted:
        assert snapshot(restarted)['nodes'][0]['instance_id'] == 'container-a'


def test_public_root_dashboard_is_read_only_and_contains_no_credentials(monitor):
    client, _, now, config = monitor
    send(client, report())
    app = create_app({**config, 'public_dashboard': True}, clock=lambda: now[0])
    with TestClient(app) as public:
        assert public.get('/').status_code == 200
        data = public.get('/api/nodes').json()
        assert data['online_count'] == 1
        assert 'boot_id' not in data['nodes'][0] and 'local_ips' not in data['nodes'][0]
        assert AGENT_KEY not in json.dumps(data) and VIEW_KEY not in json.dumps(data)
        assert public.post('/api/heartbeat', json=report(sequence=2)).status_code == 401


@pytest.mark.parametrize('addresses,expected,source', [
    (['8.8.8.8'], 'https://8.8.8.8:8443', 'domain_dns'),
    (['2606:4700:4700::1111'], 'https://[2606:4700:4700::1111]:8443', 'domain_dns'),
    ([], 'https://9.9.9.9:8443', 'heartbeat_source'),
])
def test_ip_link_is_available_alongside_platform_domain(monitor, addresses, expected, source):
    client, app, now, _ = monitor
    from node_monitor.server import Heartbeat
    app.state.registry.receive(Heartbeat(**report(access_ips=addresses)), '9.9.9.9', now[0])
    node = snapshot(client)['nodes'][0]
    assert node['primary_url'] == report()['access_urls'][0]
    assert node['ip_url'] == expected
    assert node['ip_address_source'] == source


def test_runtime_environment_uses_current_container_and_correct_service(tmp_path):
    (tmp_path / '1').mkdir()
    (tmp_path / '1/environ').write_bytes(b'AutoDLContainerUUID=fresh-container\0HOSTNAME=fresh-host\0')
    (tmp_path / '795').mkdir()
    (tmp_path / '795/cmdline').write_bytes(b'/bin/supervisord\0-c\0/init/supervisor/supervisor.ini\0')
    (tmp_path / '795/environ').write_bytes(b'AutoDLService6008URL=https://new-instance.test:8443\0AutoDLService6006URL=https://different-service.test:8443\0AutodlAutoPanelToken=do-not-copy\0')
    current = agent.runtime_environment({'AutoDLService6008URL': 'https://baked-old-instance.test:8443'}, tmp_path)
    assert agent.access_urls(current) == ['https://new-instance.test:8443']
    assert agent.access_urls({**current, 'MINIMAX_NODE_PUBLIC_URL': 'https://old-manual.test:8443'}) == ['https://new-instance.test:8443']
    assert 'AutodlAutoPanelToken' not in current
    assert agent.access_urls({'AutoDLServiceURL': 'https://wrong-slot.test:8443'}) == []
    first = agent.node_identity(current, 'image-family', 'fallback-host')
    second = agent.node_identity({**current, 'AutoDLContainerUUID': 'next-container'}, 'image-family', 'fallback-host')
    assert first != second
    assert agent.access_urls({'AutoDLService6008URL': 'https://user:secret@host.test:8443'}) == []


def test_boot_hook_is_idempotent_and_preserves_existing_startup():
    original = '#!/bin/bash\necho existing-service\nexit 0\n'
    result = boot_hook(original, Path('/root/minimax-node/scripts/start_node_reporter.sh'))
    assert result.index(BEGIN) < result.index('exit 0')
    assert 'echo existing-service' in result
    assert boot_hook(result, Path('/root/minimax-node/scripts/start_node_reporter.sh')) == result


def test_real_http_reporter_posts_to_registry(tmp_path, monkeypatch):
    config = {'database': str(tmp_path / 'nodes.sqlite3'), 'agent_key': AGENT_KEY, 'view_key': VIEW_KEY}
    app = create_app(config)

    @app.get('/api/status')
    def status():
        return {'ready': True, 'backend': {'message': '测试后端已就绪'}}

    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error'))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(.05)
    assert server.started
    monkeypatch.setattr(agent, 'runtime_environment', lambda: {'AutoDLContainerUUID': 'live-test-container',
        'AutoDLService6008URL': 'https://live-node.test:8443'})
    monkeypatch.setattr(agent, 'resolve_ips', lambda _urls: ['1.1.1.1'])
    reporter = agent.Reporter({'monitor_url': f'http://127.0.0.1:{port}/api/heartbeat',
        'status_url': f'http://127.0.0.1:{port}/api/status', 'agent_key': AGENT_KEY,
        'allow_local_http': True, 'root': str(tmp_path)})
    try:
        assert reporter.run(threading.Event(), once=True) == 0
        nodes = app.state.registry.snapshot(time.time(), 60)['nodes']
        assert len(nodes) == 1 and nodes[0]['api_ready'] and nodes[0]['access_urls'] == ['https://live-node.test:8443']
    finally:
        server.should_exit = True
        thread.join(timeout=5)


def test_reporter_retries_network_errors_without_logging_credentials(tmp_path, monkeypatch, caplog):
    reporter = agent.Reporter({'monitor_url': 'https://monitor.test:18443/api/heartbeat',
                               'agent_key': AGENT_KEY, 'root': str(tmp_path)})
    monkeypatch.setattr(reporter, 'collect', lambda: report())
    calls, waits = [], []

    class Stop:
        def is_set(self):
            return len(calls) >= 2

        def wait(self, seconds):
            waits.append(seconds)

    def send_report(payload):
        calls.append(payload)
        if len(calls) == 1:
            raise OSError('Connection refused with ' + AGENT_KEY)

    monkeypatch.setattr(reporter, 'send', send_report)
    assert reporter.run(Stop()) == 0
    assert len(calls) == 2 and waits == [5, 15]
    assert AGENT_KEY not in caplog.text
