import copy
import json
import threading
import time
import uuid
from http.server import ThreadingHTTPServer
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright,expect

from app.batch_tasks import install_routes
from scripts.segment_workbench_preview import PreviewHandler
from tests.test_batch_tasks_backend import FakeJobs,inputs,wait

ROOT=Path(__file__).resolve().parents[1]


def test_legacy_history_mode_switch_rematch_and_stale_draft_share_one_batch(tmp_path):
    class Jobs(FakeJobs):
        def finish(self,identifier):
            path=self.output/(identifier+'.mp4');path.write_bytes((ROOT/'tests/fixtures/mock-upstream-video.mp4').read_bytes());self.rows[identifier].update(status='done',progress=100,elapsed_seconds=3.25,output='/outputs/'+path.name)
    jobs=Jobs(tmp_path/'generated');app=FastAPI();manager=install_routes(app,jobs,root=tmp_path,output_dir=jobs.output,input_dir=tmp_path/'input',optimize=lambda r:{'prompt':'固定机位，<Picture 1>，<Picture 2>。','optimizer':{'source':'assistant'}})
    with TestClient(app) as api:
        data,files=inputs(2);data['name']='自动手动互通与旧版本回归';data['assets'][0]['name']='person.png';data['assets'][1]['name']='scene.png';batch=manager.create(data,files);manager.control(batch['id'],'start');done=wait(manager,batch['id'],'completed');keys=[i['key'] for i in done['items']]
        class Handler(PreviewHandler):
            def batch(self):
                body=self.rfile.read(int(self.headers.get('Content-Length','0'))) if self.command=='POST' else None
                response=api.request(self.command,self.path,content=body,headers={k:self.headers[k] for k in ('Content-Type','Range') if self.headers.get(k)})
                return self.send_data(response.content,response.headers.get('content-type','application/json'),response.status_code,{'Content-Range':response.headers['content-range']} if 'content-range' in response.headers else None)
            def do_GET(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_GET()
            def do_POST(self):return self.batch() if self.path.startswith('/api/batch-tasks') else super().do_POST()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);threading.Thread(target=server.serve_forever,daemon=True).start();base=f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as p:
                browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page(viewport={'width':1440,'height':900});errors=[];page.on('pageerror',lambda e:errors.append(str(e)));page.goto(base);page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();host=page.locator('.batch-task-demo');expect(host.locator('[data-bt-history] option[value="'+batch['id']+'"]')).to_be_attached();host.locator('[data-bt-history]').select_option(batch['id'])
                expect(host.locator('[data-bt-progress]')).to_have_text('2 / 2 已生成');expect(host.locator('.bt-table-scroll video')).to_have_count(2);expect(host.locator('[data-bt-rows]')).to_contain_text('已完成 1 个版本');expect(host.locator('[data-bt-download]')).to_be_enabled()
                # A view toggle itself must not create a new batch or save a new draft.
                original_schema=manager._get(batch['id'])['schema'];host.locator('[data-bt-manual]').click();expect(host.locator('.bt-manual-list video')).to_have_count(2);page.wait_for_timeout(800);assert manager._get(batch['id'])['schema']==original_schema and len(jobs.calls)==2
                edited=data['items'][0]['prompt']+' 手动调整，动作放慢。';host.locator('textarea[data-btv-editor]').first.fill(edited);host.locator('[data-bt-manual]').click();expect(host.locator('tbody tr').first).to_contain_text('手动调整');expect(host.locator('.bt-table-scroll video')).to_have_count(2)
                end=time.monotonic()+6
                while manager._get(batch['id'])['items'][0]['prompt']!=edited and time.monotonic()<end:page.wait_for_timeout(50)
                assert manager._get(batch['id'])['items'][0]['prompt']==edited;assert [i['key'] for i in manager.get(batch['id'])['items']]==keys
                # Explicit rematching replaces draft text but keeps stable identities and history.
                page.evaluate('''async()=>{const {BatchAssistant}=await import('/batch-assistant.js');BatchAssistant.prototype.plan=async function(text,images){const byId=Object.fromEntries(images.map(i=>[i.id,i]));return text.split('\\n').filter(Boolean).map((prompt,index)=>({key:String(index+1),label:String(index+1),prompt,optimized:'',reason:'重新匹配',references:[{assetId:'scene',image:byId.scene,documentAlias:'图1',purpose:'背景'},{assetId:'person',image:byId.person,documentAlias:'图2',purpose:'人物'}]}));};}''')
                host.locator('[data-bt-match]').click();expect(host.locator('[data-bt-status]')).to_have_text('AI 匹配完成。');expect(host.locator('.bt-table-scroll video')).to_have_count(2);assert host.locator('tbody tr').evaluate_all('rows=>rows.map(r=>r.dataset.btRow)')==keys;assert len(jobs.calls)==2
                # Simulate a cache written by the old code with a regenerated task UUID.
                current=manager.get(batch['id']);cached={'settings':{**current['settings'],'name':current['name']},'manual':True,'needsSave':True,'batchId':batch['id'],'text':current['document_text'],'document':None,'images':[{**a,'url':base+'/api/batch-tasks/'+batch['id']+'/file?path='+__import__('urllib.parse',fromlist=['quote']).quote(a['path'])} for a in current['assets']],'rows':[{key:copy.deepcopy(i[key]) for key in ('key','label','prompt','optimized','reason','references')} for i in current['items']]}
                cached['rows'][0]['key']=str(uuid.uuid4());cached['rows'][0]['prompt']='恢复本机修改，固定机位 <Picture 1> <Picture 2>。'
                page.evaluate('''async ({key,data})=>{const {storeBatchDraft}=await import('/batch-draft-store.js');await storeBatchDraft(key,data);localStorage.setItem('draft:'+location.origin+':view','manual');}''',{'key':'draft:'+base+':'+batch['id'],'data':cached})
                page.reload();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(host.locator('.bt-manual-list video')).to_have_count(2,timeout=10000);expect(host.locator('textarea[data-btv-editor]').first).to_have_value(cached['rows'][0]['prompt']);assert host.locator('.btv-card').first.get_attribute('data-btv-card')==keys[0]
                host.locator('.btv-card').first.locator('[data-btv-generate]').click();expect(host.locator('.bt-manual-list video')).to_have_count(3,timeout=10000);assert len(jobs.calls)==3
                restored=manager.get(batch['id']);assert [i['key'] for i in restored['items']]==keys and [len(i['versions']) for i in restored['items']]==[2,1]
                host.locator('[data-bt-manual]').click();expect(host.locator('.bt-table-scroll video')).to_have_count(3);expect(host.locator('tbody tr').first).to_contain_text('恢复本机修改');assert host.locator('[data-bt-history]').input_value()==batch['id']
                page.reload();page.locator('[data-ie-scope=video] [data-ie-mode=batch]').click();expect(host.locator('.bt-table-scroll video')).to_have_count(3,timeout=10000);assert len(jobs.calls)==3;assert not errors,errors;browser.close()
        finally:server.shutdown()
