"""统一卡片中上传素材、跨任务 @ 绑定与文档匹配共存。"""
import io
import threading
from http.server import ThreadingHTTPServer

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
from playwright.sync_api import sync_playwright, expect

from app.batch_tasks import install_routes
from scripts.segment_workbench_preview import PreviewHandler
from tests.test_batch_tasks_backend import FakeJobs


def test_add_cards_global_mentions_and_document_matching(tmp_path):
    app=FastAPI();install_routes(app,FakeJobs(tmp_path/'generated',auto=False),root=tmp_path,output_dir=tmp_path/'generated',input_dir=tmp_path/'input',optimize=lambda r:{'prompt':'测试'})
    with TestClient(app) as api:
        class Handler(PreviewHandler):
            def batch(self):
                body=self.rfile.read(int(self.headers.get('Content-Length','0'))) if self.command=='POST' else None
                response=api.request(self.command,self.path,content=body,headers={'Content-Type':self.headers.get('Content-Type','application/json')})
                return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code)
            def do_GET(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_GET()
            def do_POST(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_POST()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1440,'height':900});errors=[];page.on('pageerror',lambda error:errors.append(str(error)));page.goto(f'http://127.0.0.1:{server.server_port}/')
                page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();host=page.locator('.batch-task-demo');add=host.get_by_role('button',name='添加任务',exact=True)
                expect(host.get_by_role('button',name='手动编辑',exact=True)).to_have_count(0)
                add.click();cards=host.locator('.btv-card');expect(cards).to_have_count(1)
                first=cards.nth(0).locator('textarea');first.fill('原有手动任务')
                image=io.BytesIO();Image.new('RGB',(64,64),'orange').save(image,'PNG');files=[{'name':f'左侧素材{i}.png','mimeType':'image/png','buffer':image.getvalue()} for i in range(1,11)]
                host.locator('[data-bt-images]').set_input_files(files);expect(cards).to_have_count(1);expect(first).to_have_value('原有手动任务');expect(host.locator('.bt-import')).to_be_visible()
                first.fill('原有手动任务 @');expect(cards.nth(0).locator('[data-btv-mention]')).to_have_count(10);cards.nth(0).locator('[data-btv-mention]').nth(2).click();expect(first).to_have_value('原有手动任务 @任务01-P1.png ');expect(cards.nth(0).locator('.btv-ref')).to_have_count(1)
                # 相同素材可复用于另一任务，且每次点击只增加一个空卡片。
                add.click();expect(cards).to_have_count(2);second=cards.nth(1).locator('textarea');second.fill('另一任务 @左侧素材3');page.keyboard.press('Enter');expect(second).to_have_value('另一任务 @任务02-P1.png ')
                for index in range(1,11):
                    if cards.nth(0).locator('.btv-ref').count()>=9:break
                    first.fill(first.input_value()+f'@左侧素材{index}');page.keyboard.press('Enter')
                expect(cards.nth(0).locator('.btv-ref')).to_have_count(9)
                first.fill(first.input_value()+'@左侧素材10');page.keyboard.press('Enter');expect(cards.nth(0).locator('.btv-ref')).to_have_count(9);expect(host.locator('[data-bt-status]')).to_contain_text('最多9张')
                # 文档匹配入口仍在同一个界面，追加匹配任务而不覆盖自主添加的卡片。
                page.keyboard.press('Escape');host.locator('[data-bt-text-file]').set_input_files({'name':'需求.md','mimeType':'text/markdown','buffer':'文档中的新增需求'.encode()})
                await_script="""async()=>{const {BatchAssistant}=await import('/batch-assistant.js');BatchAssistant.prototype.plan=async(text,images)=>[{key:'document-row',label:'文档需求',prompt:text,reason:'文档匹配',references:[{assetId:images[0].id,image:images[0],documentAlias:'图1',purpose:'外观'}]}]}"""
                page.evaluate(await_script);host.locator('[data-bt-match]').click();expect(cards).to_have_count(3);expect(cards.nth(0).locator('textarea')).to_contain_text('原有手动任务');expect(cards.nth(2).locator('textarea')).to_have_value('文档中的新增需求');expect(host.locator('[data-bt-match]')).to_be_visible()
                host.locator('[data-bt-match]').click();expect(host.locator('[data-bt-status]')).to_contain_text('AI 匹配完成');expect(cards).to_have_count(3)
                from pathlib import Path
                out=Path(__file__).resolve().parents[1]/'outputs/video-batch297';out.mkdir(exist_ok=True);page.screenshot(path=str(out/'batch-cards.png'))
                for width,height in ((1440,900),(872,680),(640,720)):
                    page.set_viewport_size({'width':width,'height':height});assert host.evaluate('el=>el.scrollWidth-el.clientWidth')<=1
                page.wait_for_timeout(1100);page.reload();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(cards).to_have_count(3,timeout=10000);expect(host.locator('.bt-import')).to_be_visible();assert not errors,errors
                browser.close()
        finally:server.shutdown()
