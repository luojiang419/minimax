"""真实双页面切换及经典分段草稿恢复，不调用GPU。"""
import threading
from http.server import ThreadingHTTPServer

from playwright.sync_api import expect, sync_playwright
from scripts.segment_workbench_preview import PreviewHandler, ROOT


class Handler(PreviewHandler):
    def do_GET(self):
        if self.path=='/_segment-demo/bridge.js':
            bridge=(ROOT/'scripts/segment-workbench-preview-bridge.js').read_text(encoding='utf-8')
            return self.send_data(bridge.replace('window.MinimaxSegmentDemo = true;','window.MinimaxSegmentDemo = false;').encode(),'text/javascript; charset=utf-8')
        return super().do_GET()


def test_classic_default_segments_and_smart_roundtrip():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1440,'height':900})
            errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.add_init_script("localStorage.setItem('minimax-page','clone')")
            page.goto(f'http://127.0.0.1:{server.server_port}/?page=clone')
            view=page.frame_locator('.clone-center-frame')
            classic=page.locator('.clone-header-toolbar [data-clone-center-mode=classic]')
            smart=page.locator('.clone-header-toolbar [data-clone-center-mode=smart]')
            mode=page.locator('.editor-mode-slot .ie-page-toolbar[data-ie-scope=clone]')
            expect(classic).to_have_attribute('aria-pressed','true')
            expect(mode.locator('[data-ie-mode=segments]')).to_be_visible()
            expect(view.locator('#uploadVideo')).to_be_visible()
            with page.expect_file_chooser() as choosing:view.locator('#uploadVideo').click()
            choosing.value.set_files(ROOT/'prototypes/clone-center/assets/sample.mp4')
            expect(view.locator('.ie-subtitle')).to_contain_text('秒')
            mode.locator('[data-ie-mode=segments]').click()
            view.locator('[data-ie-start]').fill('0.25')
            view.locator('[data-ie-end]').fill('2')
            view.locator('.ie-prompt-label .reference-editor').fill('保留动作，替换服装')
            view.locator('[data-ie-add]').click()
            view.locator('.ie-prompt-label .reference-editor').fill('第二段保留场景')
            expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
            smart.click()
            expect(view.locator('#videoFile')).to_be_attached()
            expect(smart).to_have_attribute('aria-pressed','true')
            expect(mode).to_have_count(0)
            page.reload()
            expect(smart).to_have_attribute('aria-pressed','true')
            expect(view.locator('#videoFile')).to_be_attached()
            page.locator('.clone-header-toolbar [data-clone-center-mode=advanced]').click()
            expect(mode.locator('[data-ie-mode=segments]')).to_have_attribute('aria-pressed','true')
            expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
            expect(view.locator('[data-ie-instruction]')).to_have_value('第二段保留场景')
            mode.locator('[data-ie-mode=single]').click()
            expect(view.locator('#supplement')).to_be_attached()
            mode.locator('[data-ie-mode=segments]').click()
            expect(mode.locator('[data-ie-mode=segments]')).to_have_attribute('aria-pressed','true')
            page.reload()
            expect(page.locator('.clone-header-toolbar [data-clone-center-mode=advanced]')).to_have_attribute('aria-pressed','true')
            expect(view.locator('.ie-list [data-ie-select]')).to_have_count(2)
            assert not errors, errors
            browser.close()
    finally:
        server.shutdown();server.server_close()


def test_standalone_switch_keeps_endpoint_parameters():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':390,'height':844})
            base=f'http://127.0.0.1:{server.server_port}'
            page.goto(base+'/clone-center/entry.html?apiBase='+base+'&endpointMode=node&embedded=1')
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=classic]')).to_have_attribute('aria-pressed','true')
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=advanced]')).to_be_visible()
            page.locator('.clone-mode-switch [data-clone-center-mode=smart]').click()
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=smart]')).to_have_attribute('aria-pressed','true')
            assert 'endpointMode=node' in page.url and 'apiBase=' in page.url
            page.goto(base+'/clone-center/entry.html?endpointMode=node&apiBase='+base)
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=smart]')).to_have_attribute('aria-pressed','true')
            page.locator('.clone-mode-switch [data-clone-center-mode=advanced]').click()
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=advanced]')).to_be_visible()
            expect(page.locator('.clone-mode-switch [data-clone-center-mode=advanced]')).to_have_attribute('aria-pressed','true')
            assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
            browser.close()
    finally:
        server.shutdown();server.server_close()
