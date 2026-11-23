"""设置页 Key 创建、查看、复制、分配及危险操作确认；使用隔离假密钥。"""
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from tests.test_cloud_h3_browser import Handler, sync_playwright
from tests.test_image_studio_viewer_browser import expect

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/qwen-key-validation'


def test_qwen_key_settings():
    http = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=http.serve_forever, daemon=True).start()
    keys = [dict(id='old-hash', name='旧 H3', token_prefix='hash-prefix', can_reveal=0, disabled=0, created_at=100, last_used_at=101, calls_today=3, image_count=80),
            dict(id='old-encrypted', name='旧 SHIYING', token_prefix='encrypted-prefix', can_reveal=1, disabled=0, created_at=100, last_used_at=101, calls_today=5, image_count=29)]
    tokens = {'old-encrypted': 'fixture-original-encrypted-key'}
    mutations = []
    access = dict(authentication_enabled=True, legacy_ports_enabled=True, client_url='http://192.168.1.50:8193',
                  h3_url='http://192.168.1.50:7861',
                  listeners=[dict(port=8192, listening=True), dict(port=8193, listening=True)],
                  migration=dict(keys=2, images=109, jobs=21))
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel='msedge', headless=True)
            page = browser.new_page(viewport={'width':1440, 'height':1000}, reduced_motion='reduce')
            page.add_init_script("Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{window.__qwenCopied=text;}}});")
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))

            def api(route):
                request = route.request
                path = urlparse(request.url).path
                headers = {'Access-Control-Allow-Origin':'*', 'Access-Control-Allow-Headers':'content-type', 'Access-Control-Allow-Methods':'GET,POST,DELETE,OPTIONS'}
                def send(data, status=200):
                    route.fulfill(status=status, json=data, headers=headers)
                if request.method == 'OPTIONS':
                    return send({})
                if path == '/api/qwen/access':
                    return send(access)
                if path == '/api/qwen/keys':
                    if request.method == 'POST':
                        name = request.post_data_json['name']
                        mutations.append(('create', name))
                        if any(key['name'] == name for key in keys):
                            return send({'detail':'API 名称已存在'}, 409)
                        key = dict(id='created', name=name, token_prefix='fixture-created', can_reveal=1, disabled=0, created_at=100, last_used_at=None, calls_today=0, image_count=0)
                        keys.append(key)
                        tokens[key['id']] = 'fixture-created-secret'
                        return send({**key, 'api_key':tokens[key['id']]}, 201)
                    return send({'keys':keys})
                if path.startswith('/api/qwen/keys/'):
                    key_id = path.split('/')[4]
                    key = next(item for item in keys if item['id'] == key_id)
                    if path.endswith('/secret'):
                        return send({'api_key':tokens[key_id]})
                    if path.endswith('/disable'):
                        mutations.append(('disable', key_id))
                        key['disabled'] = 1
                        return send({'disabled':True})
                    if path.endswith('/rotate'):
                        mutations.append(('rotate', key_id))
                        tokens[key_id] = 'fixture-rotated-secret'
                        return send({'api_key':tokens[key_id]})
                    if request.method == 'DELETE':
                        mutations.append(('delete', key_id))
                        keys.remove(key)
                        return route.fulfill(status=204, headers=headers)
                if path == '/api/qwen/import':
                    mutations.append(('import', request.post_data_json['path']))
                    return send(access['migration'])
                return send({'items':[], 'jobs':[], 'total':0, 'settings':{}, 'paused':False})

            page.route('**/api/**', api)
            page.goto(f'http://127.0.0.1:{http.server_port}/')
            page.locator('.dock [data-target="settings"]').click()
            page.locator('[data-setting="qwen-api"]').click()
            expect(page.locator('[data-setting="qwen-api"]')).to_have_text('API Key')
            expect(page.locator('[data-setting-pane="qwen-api"] h2').first).to_have_text('API Key')
            expect(page.locator('.h3-api-address')).to_have_text(access['h3_url'])
            expect(page.locator('.qwen-keys-body tr')).to_have_count(2)
            expect(page.locator('.qwen-active-total')).to_have_text('2')
            expect(page.locator('.qwen-images-total')).to_have_text('109')
            expect(page.locator('.qwen-migration-status')).to_contain_text('已迁移 2 把 Key')
            expect(page.locator('.qwen-compat-status')).to_contain_text('无需修改地址和 Key')
            old_hash = page.locator('tr[data-key-id="old-hash"]')
            expect(old_hash).to_contain_text('原 Key 仍可用')
            assert old_hash.get_by_role('button', name='查看').count() == 0
            encrypted = page.locator('tr[data-key-id="old-encrypted"]')
            encrypted.get_by_role('button', name='查看或隐藏 旧 SHIYING 的密钥').click()
            expect(encrypted.locator('code')).to_have_text(tokens['old-encrypted'])
            encrypted.get_by_role('button', name='查看或隐藏 旧 SHIYING 的密钥').click()
            expect(encrypted.locator('code')).not_to_have_text(tokens['old-encrypted'])
            encrypted.get_by_role('button', name='复制 旧 SHIYING 的密钥', exact=True).click()
            page.wait_for_function('expected => window.__qwenCopied === expected', arg=tokens['old-encrypted'])
            assert page.evaluate('window.__qwenCopied') == tokens['old-encrypted']
            encrypted.get_by_role('button', name='复制接入信息', exact=True).click()
            page.wait_for_function("window.__qwenCopied.includes('http://192.168.1.50:8193/v1')")
            assert 'http://192.168.1.50:8193/v1' in page.evaluate('window.__qwenCopied')
            copied = page.evaluate('window.__qwenCopied')
            assert 'POST http://192.168.1.50:7861/api/generate' in copied
            assert 'GET http://192.168.1.50:7861/api/jobs/{job_id}/download' in copied
            assert 'Authorization: Bearer ' + tokens['old-encrypted'] in copied
            assert 'GET http://192.168.1.50:7861/v1/models?type=video' in copied
            assert 'GET http://192.168.1.50:8193/v1/models?type=image' in copied
            assert 'minimax-h3（type=video）' in copied
            page.once('dialog', lambda dialog: dialog.dismiss())
            old_hash.get_by_role('button', name='重置', exact=True).click()
            assert ('rotate', 'old-hash') not in mutations
            page.locator('.qwen-key-new').click()
            page.locator('.qwen-key-name').fill('分配给测试应用')
            page.locator('.qwen-key-submit').click()
            expect(page.locator('.qwen-created-value')).to_have_text('fixture-created-secret')
            page.locator('.qwen-created-copy').click()
            page.wait_for_function("window.__qwenCopied === 'fixture-created-secret'")
            assert page.evaluate('window.__qwenCopied') == 'fixture-created-secret'
            page.locator('.qwen-key-created').get_by_role('button', name='完成', exact=True).click()
            expect(page.locator('.qwen-created-value')).to_have_text('')
            expect(page.locator('.qwen-keys-body tr')).to_have_count(3)
            created = page.locator('tr[data-key-id="created"]')
            page.once('dialog', lambda dialog: dialog.accept())
            created.get_by_role('button', name='重置', exact=True).click()
            expect(page.locator('.qwen-created-value')).to_have_text('fixture-rotated-secret')
            page.locator('.qwen-key-created').get_by_role('button', name='完成', exact=True).click()
            page.once('dialog', lambda dialog: dialog.accept())
            created.get_by_role('button', name='停用', exact=True).click()
            expect(created).to_contain_text('已停用')
            page.locator('.qwen-key-search').fill('旧 H3')
            expect(page.locator('.qwen-keys-body tr')).to_have_count(1)
            page.locator('.qwen-key-search').fill('')
            page.locator('[data-setting-pane="qwen-api"] details summary').click()
            page.locator('.qwen-migration-path').fill('C:/fixture/old-qwen')
            page.locator('.qwen-migrate').click()
            expect(page.locator('.qwen-migrate')).to_be_enabled()
            assert ('import', 'C:/fixture/old-qwen') in mutations
            page.locator('[data-setting-pane="qwen-api"] details summary').click()
            OUT.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(OUT / 'settings.png'))
            page.set_viewport_size({'width':820,'height':900})
            expect(page.locator('.qwen-key-new')).to_be_visible()
            page.screenshot(path=str(OUT / 'settings-narrow.png'))
            assert not errors, errors
            browser.close()
    finally:
        http.shutdown()
        http.server_close()
