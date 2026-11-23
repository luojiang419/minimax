import io
import json
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from playwright.sync_api import sync_playwright,expect

from app.batch_tasks import install_routes
from scripts.segment_workbench_preview import PreviewHandler
from tests.test_batch_tasks_backend import FakeJobs

ROOT=Path(__file__).resolve().parents[1]


def test_manual_versions_upload_queue_restore_and_viewers(tmp_path):
    class Jobs(FakeJobs):
        def finish(self,identifier):
            path=self.output/(identifier+'.mp4');path.write_bytes((ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes());self.rows[identifier].update(status='done',progress=100,elapsed_seconds=2.5,output='/outputs/'+path.name)
    jobs=Jobs(tmp_path/'generated',auto=False);app=FastAPI();manager=install_routes(app,jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=lambda r:{'prompt':'固定机位，'+''.join(a['tag'] for a in r['manifest']),'optimizer':{'source':'assistant'}})
    with TestClient(app) as api:
        class Handler(PreviewHandler):
            def batch(self):
                body=self.rfile.read(int(self.headers.get('Content-Length','0'))) if self.command=='POST' else None
                response=api.request(self.command,self.path,content=body,headers={k:self.headers[k] for k in ('Content-Type','Range') if self.headers.get(k)})
                self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code,{'Content-Range':response.headers['content-range']} if 'content-range' in response.headers else None)
            def do_GET(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_GET()
            def do_POST(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_POST()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1280,'height':820});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(f'http://127.0.0.1:{server.server_port}/');page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();host=page.locator('.batch-task-demo');expect(host.locator('.bt-import > :first-child [data-bt-name]')).to_be_visible();host.locator('[data-bt-add-task]').click();host.locator('[data-bt-name]').fill('正式多版本浏览器验收')
                image=io.BytesIO();Image.new('RGB',(128,96),'orange').save(image,'PNG');files=[{'name':name,'mimeType':'image/png','buffer':image.getvalue()} for name in ('a.png','b.png','c.png')]
                card=host.locator('.btv-card').first;card.locator('[data-btv-file]').set_input_files(files);expect(card.locator('.btv-ref')).to_have_count(3);expect(card.locator('header')).to_contain_text('任务01-P1-P3.mp4');assert '主参考图' not in card.inner_text()
                host.locator('[data-bt-steps]').fill('4');host.locator('[data-bt-steps]').dispatch_event('change');editor=card.locator('textarea');editor.fill('产品保持中心位置，参考 @');expect(host.locator('[data-bt-steps]')).to_have_value('4');expect(card.locator('.btv-mentions')).to_be_visible();page.keyboard.press('Enter');assert '@任务01-P1.png' in editor.input_value()
                for width,height in ((1280,820),(1440,900),(872,680),(640,720)):
                    page.set_viewport_size({'width':width,'height':height});assert host.evaluate('el=>el.scrollWidth-el.clientWidth')<=1
                page.set_viewport_size({'width':1280,'height':820});page.wait_for_timeout(150);before=card.bounding_box()['height']
                for _ in range(3):card.locator('[data-btv-generate]').click()
                end=time.monotonic()+8
                while (not manager.list() or len(manager.get(manager.list()[0]['id'])['items'][0]['versions'])<3) and time.monotonic()<end:page.wait_for_timeout(50)
                batch=manager.get(manager.list()[0]['id']);assert len(batch['items'][0]['versions'])==3
                while len(jobs.calls)<1:page.wait_for_timeout(30)
                host.locator('[data-bt-pause]').click();jobs.finish(next(iter(jobs.rows)));page.wait_for_timeout(1300);assert len(jobs.calls)==1
                host.locator('[data-bt-pause]').click()
                for count in (2,3):
                    end=time.monotonic()+8
                    while len(jobs.calls)<count and time.monotonic()<end:page.wait_for_timeout(50)
                    assert len(jobs.calls)==count;jobs.finish(list(jobs.rows)[count-1])
                expect(host.locator('[data-bt-batch-state]')).to_have_text('生成完毕',timeout=10000);expect(card.locator('.btv-version')).to_have_count(3);assert abs(card.bounding_box()['height']-before)<1
                # Polls must leave the focused textarea and its caret alive.
                editor=card.locator('textarea');editor.focus();editor.evaluate('el=>{window.focusedBatchEditor=el;el.setSelectionRange(2,2)}');page.wait_for_timeout(1800);assert editor.evaluate('el=>el===window.focusedBatchEditor&&document.activeElement===el&&el.selectionStart===2')
                thumb=card.locator('.btv-thumb').first;thumb.dblclick();expect(page.locator('.bt-media-viewer')).to_be_visible();player=page.locator('.bt-media-viewer video');expect(player).to_be_visible();page.wait_for_timeout(300);assert player.evaluate('v=>v.videoWidth')>0;page.keyboard.press('Escape');expect(page.locator('.bt-media-viewer')).not_to_be_visible()
                card.locator('[data-btv-ref]').first.click();expect(page.locator('.bt-media-viewer img')).to_be_visible();page.locator('.bt-media-viewer [data-in]').click();expect(page.locator('.bt-media-viewer [data-zoom]')).to_have_text('125%');page.keyboard.press('ArrowRight');page.keyboard.press('Escape')
                page.reload();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(host.locator('.btv-version')).to_have_count(3,timeout=10000);assert len(jobs.calls)==3
                host.locator('[data-bt-archive]').click();expect(page.locator('.bt-dialog video')).to_have_count(3);page.locator('.bt-dialog [data-close]').first.click();assert not errors,errors
                browser.close()
        finally:server.shutdown()
