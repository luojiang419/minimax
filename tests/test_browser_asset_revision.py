import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

import pytest

from app.browser_assets import asset_prefix, entry_html


def test_content_revision_changes_when_module_manifest_changes(tmp_path):
    (tmp_path/'studio').mkdir()
    manifest=tmp_path/'studio/manifest.json';manifest.write_text('{"references.js":"old"}')
    before=asset_prefix(tmp_path)
    manifest.write_text('{"references.js":"new"}')
    assert asset_prefix(tmp_path)!=before


def test_new_module_graph_bypasses_cached_missing_export_without_clearing_storage(tmp_path):
    playwright=pytest.importorskip('playwright.sync_api')
    (tmp_path/'studio').mkdir()
    references=tmp_path/'studio/references.js';references.write_text('export const legacy = true;')
    manifest=tmp_path/'studio/manifest.json';manifest.write_text('{"references.js":"old"}')
    (tmp_path/'desktop-bridge.js').write_text("import {enhanceReferenceInput} from './studio/references.js';window.started=enhanceReferenceInput();")
    (tmp_path/'index.html').write_text('<script type="module" src="/assets/desktop-bridge.js"></script>')
    requests=[]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            path=urlsplit(self.path).path;requests.append(path)
            if path=='/warm':
                body=b'<script type="module">import "/assets/studio/references.js";localStorage.setItem("draft","keep");window.warmed=true;</script>'
            elif path=='/broken':
                body=b'<script type="module">import {enhanceReferenceInput} from "/assets/studio/references.js";</script>'
            elif path=='/':body=entry_html(tmp_path,asset_prefix(tmp_path)).encode()
            else:
                name=path.removeprefix('/assets/')
                if name.startswith('releases/'):name='/'.join(name.split('/')[2:])
                file=tmp_path/name
                if not file.is_file():self.send_error(404);return
                body=file.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type','text/javascript' if path.endswith('.js') else 'text/html')
            self.send_header('Cache-Control','max-age=31536000' if path.endswith('.js') else 'no-store')
            self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)

    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    try:
        with playwright.sync_playwright() as p:
            import os
            browser=p.chromium.launch(**({'channel':'msedge'} if os.name=='nt' else {}),headless=True)
            page=browser.new_page();page.goto(base+'/warm');page.wait_for_function('window.warmed===true')
            with page.expect_event('pageerror') as error:page.goto(base+'/broken')
            assert 'enhanceReferenceInput' in str(error.value)
            references.write_text('export function enhanceReferenceInput(){return true;}')
            manifest.write_text('{"references.js":"new"}')
            page.goto(base+'/');page.wait_for_function('window.started===true')
            assert page.evaluate('localStorage.getItem("draft")')=='keep'
            assert 'enhanceReferenceInput' not in page.evaluate('fetch("/assets/studio/references.js",{cache:"force-cache"}).then(r=>r.text())')
            assert any(path.startswith(asset_prefix(tmp_path)+'/studio/references.js') for path in requests)
            browser.close()
    finally:server.shutdown();server.server_close();thread.join()
