"""两种云引擎实际运行态转 blocked，预览区显示中文原因且不抢占焦点且计时停止。"""
import json
import re
import sys
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'.tmp/ui-test-deps'))
from playwright.sync_api import expect,sync_playwright  # noqa: E402
from tests.test_cloud_h3_browser import BRIDGE  # noqa: E402

REASON="未通过平台内容审查，原因：The request involves creating sexualized content that transfers a real person's identifiable face from Picture 1 into a video with sexualized attire (thigh-high polka-dot stockings with garter straps, strapless mini dress), a low-angle leg-opening shot, and suggestive posing. This produces sexualized non-consensual intimate imagery of a real person. <script>window.injected=true</script>"
ZH='未通过平台内容审查。平台判定：请求将参考图片 1 中真实人物可识别的面部移入包含高筒波点丝袜及吊袜带、露肩迷你连衣裙等带有性暗示的服装、低角度张腿镜头、挑逗性姿势的视频，构成涉及真实人物的非自愿亲密影像，因此已终止生成。'



class Handler(SimpleHTTPRequestHandler):
    engine='compshare_h3'
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(ROOT/'desktop-workbench/src'),**kwargs)
    def log_message(self,*_args):
        pass
    def do_GET(self):
        if self.path=='/':
            bridge=BRIDGE.replace("window.__engine = 'local'",f"window.__engine = '{self.engine}'")
            bridge+='''<script>
              const original=__TAURI__.core.invoke;window.upstreamStatus='running';window.queryCount=0;window.taskStart=Date.now()/1000-100;
              window.taskReply=()=>({id:'fixture-error',status:upstreamStatus,created_at:taskStart,updated_at:taskStart+50,
                resolution:'480P',ratio:'16:9',duration:5,estimated_remaining_seconds:upstreamStatus==='running'?600:0,eta_updated_at:Date.now()/1000,error:upstreamStatus==='blocked'?{code:'generation_failed',message:window.reason}:null});
              __TAURI__.core.invoke=async(name,args={})=>{
                if(name==='cloud_h3_task'){queryCount++;return {task:taskReply()};}
                if(name==='platform_service_config')return {base_url:'https://cloud.test'};
                if(name==='platform_http'){
                  if(args.path==='/jobs')return {status:200,body:[]};
                  if(args.path==='/jobs/fixture-error'){queryCount++;const t=taskReply();return {status:200,body:{...t,error:t.error?.message||''}};}
                  if(args.path==='/wallet')return {status:200,body:{available:500,reserved:0}};
                  return {status:200,body:{id:'fixture-user',items:[]}};
                }
                return original(name,args);
              };</script>'''
            data=(ROOT/'desktop-workbench/src/index.html').read_text(encoding='utf-8').replace('<head>','<head>'+bridge,1).encode()
            kind='text/html'
        elif self.path.startswith('/demo-runtime.js'):
            data=((ROOT/'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')+
                '\nwindow.__failureTest={loadTasks,showTaskInPreview,get timer(){return currentTaskTimer}};').encode()
            kind='text/javascript'
        elif self.path.startswith('/clone-center/app.js'):
            data=((ROOT/'desktop-workbench/src/clone-center/app.js').read_text(encoding='utf-8')+'\nwindow.__failureClone={poll};').encode()
            kind='text/javascript'
        else:
            return super().do_GET()
        self.send_response(200)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.end_headers()
        self.wfile.write(data)


@pytest.mark.parametrize('engine',['compshare_h3','platform_h3'])
def test_cloud_failure_is_centered_complete_and_stops_waiting(engine):
    Handler.engine=engine
    raw=REASON+('\ncode: generation_failed' if engine=='compshare_h3' else '')
    error_text=ZH+'\n\n原始错误：\n'+raw
    detail=error_text+'\n任务编号：fixture-error'
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':800})
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            row={'id':'fixture-error','cloud':True,'status':'running','created_at':time.time()-100,'running_at':time.time()-100,
                 'provider':'platform' if engine=='platform_h3' else 'personal','ownerId':'fixture-user','personalScope':'fixture-personal-key','localReceipt':True,'resolution':'480P','duration':5,'ratio':'16:9','clone':True,'cloneRequest':{'input_mode':'materials','reference_mode':'prompt_video','reference_images':[],'prompt':'测试克隆'}}
            page.add_init_script('window.reason='+json.dumps(REASON)+';localStorage.setItem("minimax-cloud-h3-tasks",'+json.dumps(json.dumps([row]))+');'+
                'sessionStorage.setItem("minimax-platform-access","fixture-access");sessionStorage.setItem("minimax-platform-user-id","fixture-user");'+
                'Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>{window.copied=text}}});')
            page.route('http://127.0.0.1:7860/**',lambda route:route.abort('connectionrefused'))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__failureTest && window.queryCount>0')
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.task-card').first.click()
            expect(page.locator('.preview')).to_have_class(re.compile(r'.*is-loading.*'))
            expect(page.locator('.generation-eta')).to_be_visible()
            expect(page.locator('[data-eta-remaining]').first).to_contain_text('平台预计还需')
            expect(page.locator('.preview-progress')).not_to_be_visible()
            page.locator('.dock [data-target="clone"]').click()
            eta_frame=page.frame_locator('.clone-center-frame')
            eta_frame.locator('#queue .job').first.click()
            expect(eta_frame.locator('#generationEta')).to_be_visible()
            expect(eta_frame.locator('#generationEta [data-eta-remaining]')).to_contain_text('平台预计还需')
            expect(eta_frame.locator('#percent')).not_to_be_visible()
            eta_out=ROOT/'outputs/cloud-eta'
            eta_out.mkdir(parents=True,exist_ok=True)
            page.wait_for_timeout(300)
            page.screenshot(path=str(eta_out/f'{engine}-clone.png'))
            page.locator('.dock [data-target="workbench"]').click()
            expect(page.locator('.generation-eta')).to_be_visible()
            page.wait_for_timeout(400)
            page.screenshot(path=str(eta_out/f'{engine}.png'))
            page.evaluate('async()=>{window.upstreamStatus="blocked";await window.__failureTest.loadTasks()}')
            preview=page.locator('.preview')
            expect(preview).to_have_class(re.compile(r'.*is-failed.*'))
            expect(page.locator('.preview-message')).to_have_text(detail)
            expect(page.locator('.preview-message')).to_be_visible()
            assert page.locator('.preview-message').evaluate('node=>node.clientHeight>40')
            expect(page.locator('.cloud-error-dialog')).to_have_count(0)
            assert page.evaluate('window.injected') is None
            assert page.evaluate('window.__failureTest.timer') is None
            expect(preview).not_to_have_class(re.compile(r'.*is-loading.*'))
            preview.get_by_role('button',name='复制原因').click()
            page.wait_for_function('window.copied')
            assert page.evaluate('window.copied')==detail
            # 后台失败及历史恢复均不能抢焦点、切任务或打开对话框。
            page.evaluate("()=>window.__failureTest.showTaskInPreview({id:'draft-view',status:'queued',message:'正在查看其他任务'})")
            prompt=page.locator('#creation-prompt-editor')
            prompt.fill('继续编辑下一次创作')
            prompt.focus()
            queries=page.evaluate('window.queryCount')
            page.evaluate('()=>window.__failureTest.loadTasks()')
            expect(prompt).to_be_focused()
            expect(prompt).to_have_text('继续编辑下一次创作')
            expect(page.locator('.preview-message')).to_have_text('正在查看其他任务')
            expect(page.locator('dialog[open]')).to_have_count(0)
            assert page.evaluate('window.queryCount')==queries
            row=page.evaluate('JSON.parse(localStorage.getItem("minimax-cloud-h3-tasks"))[0]')
            assert row['status']=='failed' and row['error']==error_text and row['error_raw']==raw and row['elapsed_seconds']==50
            page.locator('.task-card').first.click()
            expect(page.locator('.preview-message')).to_have_text(detail)
            page.evaluate("()=>window.__failureTest.showTaskInPreview({id:'long-failure',status:'failed',error:'平台返回的中文失败原因。'.repeat(1500)})")
            assert page.locator('.preview-message').evaluate('node=>node.scrollHeight>node.clientHeight')
            expect(page.locator('.preview-copy-error')).to_be_visible()
            page.locator('.task-card').first.click()
            # 键盘也能选择失败卡片查看，不弹窗。
            page.locator('.task-card').first.focus()
            page.keyboard.press('Enter')
            expect(page.locator('.preview-message')).to_have_text(detail)
            # 本地技术错误及旧记录的原文都直接展示，并逐字复制。
            page.evaluate("()=>window.__failureTest.showTaskInPreview({id:'local-error',status:'failed',error:'旧版无效提示',error_raw:'RuntimeError: CUDA out of memory. Tried to allocate 2.00 GiB',error_code:'oom',request_id:'fixture-request'})")
            expect(page.locator('.preview-message')).to_contain_text('CUDA out of memory. Tried to allocate 2.00 GiB')
            expect(page.locator('.preview-message')).to_contain_text('fixture-request')
            page.locator('.preview-copy-error').click()
            assert page.evaluate('window.copied')==page.locator('.preview-message').text_content()
            page.locator('.task-card').first.click()
            assert not errors,errors
            out=ROOT/'outputs/cloud-error-feedback-inline'
            out.mkdir(parents=True,exist_ok=True)
            page.wait_for_timeout(400)
            page.screenshot(path=str(out/f'{engine}.png'))
            page.locator('.dock [data-target="clone"]').click()
            frame=page.frame_locator('.clone-center-frame')
            expect(frame.locator('#queue .job')).to_have_count(1)
            frame.locator('#queue .job').first.click()
            expect(frame.locator('.processing.is-failed')).to_be_visible()
            expect(frame.locator('#progressDetail')).to_have_text(detail)
            expect(frame.locator('#generationEta')).not_to_be_visible()
            frame.locator('#copyFailure').click()
            assert frame.locator('body').evaluate('()=>window.copied')==detail
            frame.locator('#supplement-editor').fill('继续编辑克隆需求')
            frame.locator('#supplement-editor').focus()
            page.wait_for_timeout(600)
            expect(frame.locator('#supplement-editor')).to_be_focused()
            expect(frame.locator('#supplement')).to_have_value('继续编辑克隆需求')
            expect(page.locator('dialog[open]')).to_have_count(0)
            page.screenshot(path=str(out/f'{engine}-clone.png'))
            frame.locator('#sourceTab').click()
            frame.locator('body').evaluate('()=>window.__failureClone.poll()')
            expect(frame.locator('.processing')).not_to_be_visible()
            frame.locator('#queue .job').first.click()
            expect(frame.locator('#progressDetail')).to_have_text(detail)
            assert not errors,errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
