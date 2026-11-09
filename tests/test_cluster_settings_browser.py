import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def test_cluster_settings_bulk_edit_delete_and_mobile(tmp_path):
    source = (ROOT / 'desktop-workbench/src/index.html').read_text(encoding='utf-8')
    pane = source.split('<div class="settings-pane" data-setting-pane="cluster">', 1)[1].split('<div class="settings-pane" data-setting-pane="service">', 1)[0]
    document = '<html><head><meta charset="utf-8"><link rel="stylesheet" href="/cluster-settings.css"></head><body><div id="minimax-plan"><div class="settings-pane active" data-setting-pane="cluster">' + pane + '</div><script type="module">import {bindClusterSettings} from "/cluster-settings.js";bindClusterSettings(document.querySelector("#minimax-plan"),()=>location.origin).load();</script></body></html>'
    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                body = document.encode()
                self.send_response(200); self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers(); self.wfile.write(body)
            else:
                path = ROOT / 'desktop-workbench/src' / self.path.lstrip('/')
                self.send_response(200); self.send_header('Content-Type', 'text/javascript' if path.suffix == '.js' else 'text/css'); self.end_headers(); self.wfile.write(path.read_bytes())
        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True);thread.start()
    rows = [{'id':'A','code':'S001','name':'调度机','public_url':'https://a.example','online':True,'generated_count':0,'running':0,'queued':0,'enabled':True,'coordinator':True}]
    actions = []
    def api(route):
        request = route.request
        if request.method == 'POST':
            payload = request.post_data_json;actions.append(payload)
            if payload['action'] == 'add':
                for address in dict.fromkeys(payload['addresses']):
                    number=len(rows)+1
                    rows.append({'id':f'S{number:03d}','code':f'S{number:03d}','name':f'S{number:03d}','public_url':address,'online':False,'generated_count':0,'running':0,'queued':0,'enabled':True})
            elif payload['action'] == 'edit':
                next(row for row in rows if row['id']==payload['id']).update({k:payload[k] for k in ('name','public_url','enabled')})
            else:
                rows[:] = [row for row in rows if row['id']!=payload['id']]
        route.fulfill(status=200, json={'enabled':True,'items':rows})
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True, channel='chrome')
            page = browser.new_page(viewport={'width':1200,'height':780})
            errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
            page.route('**/api/cluster/servers',api)
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(page.locator('.cluster-server-row')).to_have_count(1)
            page.get_by_role('button',name='批量添加',exact=True).click()
            page.get_by_role('textbox',name='服务器公网地址',exact=True).fill('https://gpu1.example\nhttps://gpu2.example')
            page.get_by_role('button',name='添加',exact=True).click()
            expect(page.locator('.cluster-server-row')).to_have_count(3)
            page.locator('[data-server-id="S002"]').get_by_role('button',name='编辑',exact=True).click()
            page.get_by_role('textbox',name='服务器名称',exact=True).fill('第二台 GPU')
            page.get_by_role('button',name='保存',exact=True).click()
            expect(page.locator('[data-server-id="S002"]')).to_contain_text('第二台 GPU')
            page.locator('[data-server-id="S003"]').get_by_role('button',name='删除',exact=True).click()
            page.get_by_role('dialog',name='删除集群服务器').get_by_role('button',name='删除',exact=True).click()
            expect(page.locator('.cluster-server-row')).to_have_count(2)
            assert [a['action'] for a in actions]==['add','edit','delete']
            assert not errors
            page.set_viewport_size({'width':390,'height':844})
            assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
            page.screenshot(path=str(tmp_path/'cluster-settings-390.png'))
            browser.close()
    finally:
        server.shutdown();server.server_close()
