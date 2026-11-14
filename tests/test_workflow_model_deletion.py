"""明确删除外部模型、保留下载来源，并通过真实 HTTP 下载恢复工作流。"""
import json
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

from app.workflow_center import download_worker
from tests.test_workflow_center import center, http_weight, import_all, weight  # noqa: F401


def prepare_external(center, payload):
    instance, files, _ = center
    files[0].write_bytes(payload)
    import_all(center)
    instance.command({'action': 'default', 'kind': '图片', 'id': 'preset'})
    return instance, files[0]


def test_external_delete_then_real_download_restores_default_workflow(center, http_weight):
    instance, payload, ranges = http_weight
    instance, original = prepare_external(center, payload)
    details = instance.command({'action': 'delete_model', 'id': 'main'})
    assert details['delete_file'] and details['downloadable'] and details['affected'] == ['基础']
    assert original.read_bytes() == payload
    instance.command({'action': 'delete_model', 'id': 'main', 'confirmed': True})
    assert not original.exists()
    missing = instance.resources()['main']
    assert not missing['ready'] and missing['downloadable'] and missing['state'] == '未下载'
    assert instance.load()['defaults']['图片'] == 'preset'
    with pytest.raises(ValueError, match='资源缺失'):
        instance.resolve(None, '图片')
    instance.start('main', spawn=False)
    download_worker(instance, 'main')
    restored = instance.resources()['main']
    assert restored['ready'] and restored['managed'] and not restored['external']
    assert Path(restored['path']).read_bytes() == payload and ranges == [0]
    assert instance.resolve(None, '图片')['id'] == 'preset'


def test_delete_reports_workflows_sharing_the_same_model_file(center):
    instance = import_all(center)
    instance.change(lambda data: data['resources'].__setitem__('alias', {
        **data['resources']['main'], 'id': 'alias'}))
    instance.save_workflow({**center[2], 'name': '共享模型组合', 'main': 'alias'})
    details = instance.command({'action': 'delete_model', 'id': 'main'})
    assert set(details['affected']) == {'基础', '共享模型组合'}
    instance.command({'action': 'delete_model', 'id': 'main', 'confirmed': True})
    assert not instance.resources()['alias']['ready']


def test_custom_model_deletion_does_not_invent_download_source(center):
    instance, _, _ = center
    original = weight(instance.root/'custom', 'custom.safetensors', 'txtfusion.projector.weight')
    id = instance.register(original)['ids'][0]
    details = instance.command({'action': 'delete_model', 'id': id})
    assert details['delete_file'] and not details['downloadable']
    instance.command({'action': 'delete_model', 'id': id, 'confirmed': True})
    assert not original.exists() and not instance.resources()[id]['ready']
    with pytest.raises(ValueError, match='下载地址或校验信息'):
        instance.start(id, spawn=False)


def test_failed_deletion_preserves_model_registration(center, monkeypatch):
    instance = import_all(center)
    original = center[1][0]
    before = instance.load()
    unlink = Path.unlink

    def locked(path, *args, **kwargs):
        if path == original:
            raise PermissionError('模型文件正在使用')
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked)
    with pytest.raises(PermissionError, match='正在使用'):
        instance.command({'action': 'delete_model', 'id': 'main', 'confirmed': True})
    assert original.exists() and instance.load() == before
    assert instance.resolve('preset', '图片')


@pytest.mark.parametrize('invalid', [False, True])
def test_external_directory_deletion_only_removes_manifest_files(center, invalid):
    instance, _, _ = center
    folder = instance.root/'external-directory'
    model = weight(folder, 'model.safetensors')
    unrelated = folder/'notes.txt'
    unrelated.write_text('保留用户文件', encoding='utf-8')
    outside = instance.root/'outside.txt'
    outside.write_text('不能删除', encoding='utf-8')
    files = {'model.safetensors': {'size': model.stat().st_size}}
    if invalid:
        files['../outside.txt'] = {'size': outside.stat().st_size}
    instance.change(lambda data: data['resources'].__setitem__('directory', {
        'id': 'directory', 'name': '目录模型', 'kind': 'directory', 'path': str(folder),
        'family': 'Krea2', 'category': '图片主模型', 'external': True, 'managed': False, 'files': files}))
    if invalid:
        with pytest.raises(ValueError, match='非法路径'):
            instance.command({'action': 'delete_model', 'id': 'directory', 'confirmed': True})
        assert model.exists()
    else:
        instance.command({'action': 'delete_model', 'id': 'directory', 'confirmed': True})
        assert not model.exists()
    assert unrelated.exists() and outside.exists()


def test_browser_delete_confirmation_and_download_restore(center, http_weight):
    _, payload, _ = http_weight
    instance, original = prepare_external(center, payload)
    requests = []
    source = Path(__file__).resolve().parents[1]/'desktop-workbench/src'

    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(source), **kwargs)

        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path != '/':
                return super().do_GET()
            html = '''<meta charset="utf-8"><main>
              <section data-setting-pane="workflows"></section>
              <section data-setting-pane="model-composer"></section>
              <section data-setting-pane="model-downloads" class="active"></section>
            </main><script type="module">
              import {bindWorkflowCenter} from '/workflow-center.js';
              const invoke=async(_,args)=>{const response=await fetch('/command',{
                method:'POST',body:JSON.stringify(args.request)});const data=await response.json();
                if(!response.ok)throw Error(data.detail);return data;};
              bindWorkflowCenter(document.querySelector('main'),invoke).load('model-downloads');
            </script>'''.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.end_headers()
            self.wfile.write(html)

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append(request)
            try:
                result, status = instance.command(request), 200
            except (ValueError, OSError) as error:
                result, status = {'detail': str(error)}, 422
            self.send_response(status)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps(result).encode('utf-8'))

    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            row = page.locator('[data-resource-id="main"]')
            row.get_by_role('button', name='删除模型', exact=True).click()
            dialog = page.get_by_role('dialog', name='删除模型')
            expect(dialog).to_contain_text('将删除对应模型文件')
            expect(dialog).to_contain_text('点击“下载”自动补齐')
            dialog.get_by_role('button', name='取消', exact=True).click()
            assert original.exists()
            row.get_by_role('button', name='删除模型', exact=True).click()
            dialog.get_by_role('button', name='确认', exact=True).click()
            expect(row.get_by_role('button', name='下载', exact=True)).to_be_enabled()
            assert not original.exists()
            expect(row.get_by_role('button', name='删除模型', exact=True)).to_have_count(0)
            row.get_by_role('button', name='下载', exact=True).click()
            expect(row.get_by_role('button', name='删除模型', exact=True)).to_be_visible(timeout=20000)
            expect(row.locator('[data-progress="main"]')).to_have_text('已下载')
            assert instance.resolve(None, '图片')['id'] == 'preset'
            assert Path(instance.resources()['main']['path']).read_bytes() == payload
            assert sum(r.get('confirmed') is True for r in requests if r['action'] == 'delete_model') == 1
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
