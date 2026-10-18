"""两种云引擎实际运行态转 blocked，中心错误框显示原文且计时停止。"""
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
              const original=__TAURI__.core.invoke;window.upstreamStatus='running';window.queryCount=0;
              window.taskReply=()=>({id:'fixture-error',status:upstreamStatus,created_at:100,updated_at:150,
                resolution:'480P',ratio:'16:9',duration:5,error:upstreamStatus==='blocked'?{message:window.reason}:null});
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
                '\nwindow.__failureTest={loadTasks,get timer(){return currentTaskTimer}};').encode()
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
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    threading.Thread(target=server.serve_forever,daemon=True).start()
    try:
        with sync_playwright() as pw:
            browser=pw.chromium.launch(channel='msedge',headless=True)
            page=browser.new_page(viewport={'width':1280,'height':800})
            errors=[]
            page.on('pageerror',lambda error:errors.append(str(error)))
            row={'id':'fixture-error','cloud':True,'status':'running','created_at':time.time()-100,'running_at':time.time()-100,
                 'provider':'platform' if engine=='platform_h3' else 'personal','ownerId':'fixture-user','resolution':'480P','duration':5,'ratio':'16:9'}
            page.add_init_script('window.reason='+json.dumps(REASON)+';localStorage.setItem("minimax-cloud-h3-tasks",'+json.dumps(json.dumps([row]))+');'+
                'sessionStorage.setItem("minimax-platform-access","fixture-access");sessionStorage.setItem("minimax-platform-user-id","fixture-user");'+
                'Object.defineProperty(navigator,"clipboard",{value:{writeText:async text=>{window.copied=text}}});')
            page.route('http://127.0.0.1:7860/**',lambda route:route.abort('connectionrefused'))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.wait_for_function('window.__failureTest && window.queryCount>0')
            page.locator('.dock [data-target="workbench"]').click()
            page.locator('.task-card').first.click()
            expect(page.locator('.preview')).to_have_class(re.compile(r'.*is-loading.*'))
            page.evaluate('async()=>{window.upstreamStatus="blocked";await window.__failureTest.loadTasks()}')
            modal=page.locator('.cloud-error-dialog')
            expect(modal).to_be_visible()
            expect(modal.locator('.cloud-error-reason')).to_have_text(ZH)
            page.wait_for_function("()=>{const r=document.querySelector('.cloud-error-dialog').getBoundingClientRect();return Math.abs(r.x+r.width/2-innerWidth/2)<2&&Math.abs(r.y+r.height/2-innerHeight/2)<2}")
            rect=modal.bounding_box()
            assert abs(rect['x']+rect['width']/2-640)<2 and abs(rect['y']+rect['height']/2-400)<2
            assert page.evaluate('window.injected') is None
            assert page.evaluate('window.__failureTest.timer') is None
            expect(page.locator('.preview')).not_to_have_class(re.compile(r'.*is-loading.*'))
            modal.get_by_role('button',name='复制原因').click()
            page.wait_for_function('window.copied && !window.copied.includes("sexualized")')
            assert page.evaluate('window.copied')==ZH
            modal.get_by_role('button',name='关闭',exact=True).click()
            queries=page.evaluate('window.queryCount')
            page.evaluate('()=>window.__failureTest.loadTasks()')
            expect(modal).not_to_be_visible()
            assert page.evaluate('window.queryCount')==queries
            row=page.evaluate('JSON.parse(localStorage.getItem("minimax-cloud-h3-tasks"))[0]')
            assert row['status']=='failed' and row['error']==ZH and row['error_raw']==REASON and row['elapsed_seconds']==50
            assert not errors,errors
            out=ROOT/'outputs/cloud-error-feedback'
            out.mkdir(parents=True,exist_ok=True)
            page.locator('.task-card').first.click()
            expect(modal).to_be_visible()
            page.wait_for_function("()=>Number(getComputedStyle(document.querySelector('.cloud-error-dialog')).opacity)>0.99")
            page.screenshot(path=str(out/f'{engine}.png'))
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
