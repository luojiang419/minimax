from app.service_log import service_log


def test_diagnostics_include_process_events_and_main_log_even_with_new_fault_file(tmp_path):
    (tmp_path/'control-panel-service.log').write_text('live request\n', encoding='utf-8')
    (tmp_path/'desktop-service-events.jsonl').write_text('{"exit_code":7,"stop_source":"tray.stop"}\n')
    (tmp_path/'python-process-events.jsonl').write_text('{"event":"child_exit"}\n')
    (tmp_path/'web-fault-123.log').write_text('Web process started\n')
    (tmp_path/'unrelated.log').write_text('unrelated private content')
    result = service_log(tmp_path)
    assert 'live request' in result and 'exit_code' in result and 'child_exit' in result
    assert 'tray.stop' in result and 'Web process started' in result
    assert 'unrelated private content' not in result


def test_log_reads_are_bounded_and_missing_files_are_allowed(tmp_path):
    assert service_log(tmp_path) == '暂无服务日志'
    (tmp_path/'control-panel-service.log').write_bytes(b'x' * (1024*1024) + b'last event')
    text = service_log(tmp_path)
    assert len(text) < 34000 and text.endswith('last event')


def test_web_log_keeps_existing_management_permissions(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import browser_workbench
    monkeypatch.setattr(browser_workbench.config, 'LOG_DIR', tmp_path)
    (tmp_path/'desktop-service-events.jsonl').write_text('{"exit_code":7}\n')
    app = FastAPI()
    browser_workbench.install_routes(app, root=tmp_path)
    with TestClient(app, client=('127.0.0.1',1234)) as client:
        assert 'exit_code' in client.get('/api/workbench/log').text
    with TestClient(app, client=('192.168.1.20',1234)) as client:
        assert client.get('/api/workbench/log').status_code in (401,403)


def test_local_web_opens_the_log_directory(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app import browser_workbench

    opened = []
    monkeypatch.setattr(browser_workbench.os, 'startfile', lambda *args: opened.append(args), raising=False)
    app = FastAPI()
    browser_workbench.install_routes(app, root=tmp_path)
    endpoint = '/api/workbench/command/open_service_log'
    with TestClient(app, client=('127.0.0.1',1234)) as client:
        assert client.post(endpoint, json={}).json() is True
    with TestClient(app, client=('192.168.1.20',1234)) as client:
        assert client.post(endpoint, json={}).status_code == 403
    directory = tmp_path / 'logs'
    assert opened == [(directory, 'explore')]
    assert directory.is_dir() and list(directory.iterdir()) == []
