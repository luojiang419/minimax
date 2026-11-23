"""真实限速 HTTP 上传：外部文件拖放、预览进度及服务器确认后的阶段切换，不调用 GPU。"""
import base64
import io
import json
import os
import threading
import time
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

from app.browser_workbench import DEFAULTS
from tests.test_image_studio_viewer_browser import Handler as StaticHandler
from tests.test_image_studio_viewer_browser import expect, sync_playwright

ROOT=Path(__file__).resolve().parents[1]
SPEC='0.2MP 16:9 - 608x352'


class Handler(StaticHandler):
    def reply(self,data):
        self.send_response(200)
        self.send_header('Content-Type','application/json')
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def do_GET(self):
        path=urlparse(self.path).path
        if not path.startswith('/api/'):
            return super().do_GET()
        if path=='/api/workbench/bootstrap':
            return self.reply({'canManage':True,'providers':[],'settings':dict(DEFAULTS,acceleration_mode='standard'),'version':'0.4.138'})
        if path=='/api/config':
            return self.reply({'resolutions':[SPEC],'defaults':{'resolution':SPEC,'duration':2,'steps':8},'acceleration_mode':'standard'})
        if path=='/api/clone/openjutsu/config':
            from app.openjutsu_workflow import DEFAULTS as CLONE_DEFAULTS
            return self.reply({'defaults':CLONE_DEFAULTS})
        if path=='/api/clone/config':
            return self.reply({'resolutions':[SPEC],'models':{},'depth_models':[],
                               'settings':{'steps':8,'seed':'','upscale':False,'depth_mode':'professional'}})
        if path=='/api/assistant-settings':
            return self.reply({'enabled':False})
        if path=='/api/status':
            return self.reply({'ready':True,'h3_nodes':{'ok':True,'missing':[]},'queue':{}})
        if path in ('/api/jobs','/api/job-history'):
            return self.reply({'items':self.server.jobs,'total':len(self.server.jobs)})
        if path=='/api/works/page':
            return self.reply({'items':[],'total':0})
        if path=='/api/image-studio/jobs':
            return self.reply({'jobs':self.server.images})
        if path=='/api/image-studio/images':
            return self.reply({'images':[]})
        if path=='/api/prompt-optimizer/status':
            return self.reply({'enabled':False})
        if path=='/api/clone/tasks':
            return self.reply({'items':self.server.clones,'paused':False})
        return self.reply({'ready':True,'items':[],'completed':0})

    def do_POST(self):
        path=urlparse(self.path).path
        count=int(self.headers.get('Content-Length','0'))
        if path=='/api/workbench/command/get_assistant_settings':
            self.rfile.read(count)
            return self.reply({'enabled':False})
        if path not in ('/api/generate-upload','/api/clone/assets','/api/image-studio/jobs'):
            body=self.rfile.read(count)
            if path=='/api/clone/tasks/generate-prepared':
                job={'id':'accepted-clone','kind':'generate','status':'queued','request':json.loads(body),'created_at':time.time()}
                self.server.clones.append(job)
                return self.reply(job)
            return self.reply({})
        upload={'path':path,'received':0,'accepted':False}
        self.server.uploads.append(upload)
        while upload['received']<count:
            chunk=self.rfile.read(min(16384,count-upload['received']))
            if not chunk:break
            upload['received']+=len(chunk)
            time.sleep(.004)
        time.sleep(1.2)  # 请求体已收完，仍模拟服务端校验，不能提前显示生成阶段。
        upload['accepted']=True
        if path=='/api/clone/assets':
            return self.reply({'id':'asset-'+str(len(self.server.uploads))})
        if path=='/api/generate-upload':
            job={'id':'accepted-video','status':'queued','message':'等待生成资源','created_at':time.time(),
                 'resolution':SPEC,'duration':2,'steps':8}
            self.server.jobs.append(job)
            return self.reply(job)
        job={'id':'accepted-image','status':'queued','phase':'queued','message':'等待生成资源','images':[],
             'total':1,'completed':0,'created_at':time.time(),'prompt':'上传测试'}
        self.server.images.append(job)
        return self.reply(job)


@pytest.fixture
def studio_upload():
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    server.jobs=[];server.images=[];server.uploads=[];server.clones=[]
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        context=browser.new_context(viewport={'width':1440,'height':960})
        page=context.new_page()
        network=page.context.new_cdp_session(page)
        network.send('Network.enable')
        network.send('Network.emulateNetworkConditions',{'offline':False,'latency':5,
                     'downloadThroughput':20*1024*1024,'uploadThroughput':2*1024*1024})
        errors=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        yield page,f'http://127.0.0.1:{server.server_port}',server,errors
        browser.close()
    server.shutdown();server.server_close()


@pytest.fixture(scope='module')
def picture_bytes():
    image=Image.frombytes('RGB',(1900,1900),os.urandom(1900*1900*3))
    data=io.BytesIO();image.save(data,format='PNG')
    return data.getvalue()


def drop(page,selector,content,name='external.png',mime='image/png'):
    # DataTransfer 的 Files 与真实系统文件拖入使用相同接收路径。
    data=page.evaluate_handle("""arg=>{
      const transfer=new DataTransfer();
      const bytes=Uint8Array.from(atob(arg.data),char=>char.charCodeAt(0));
      transfer.items.add(new File([bytes],arg.name,{type:arg.mime}));
      return transfer;
    }""",{'data':base64.b64encode(content).decode(),'name':name,'mime':mime})
    page.locator(selector).dispatch_event('dragover',{'dataTransfer':data})
    page.locator(selector).dispatch_event('drop',{'dataTransfer':data})
    data.dispose()


def test_workbench_external_drop_and_real_upload_before_generation(studio_upload,picture_bytes):
    page,base,server,errors=studio_upload
    page.goto(base)
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    drop(page,'.asset-grid',picture_bytes)
    expect(page.locator('.reference-asset')).to_have_count(1)
    page.locator('#creation-prompt-editor').fill('真实上传验收')
    page.locator('.generate').click()
    expect(page.locator('.preview-title')).to_have_text('正在上传素材',timeout=15000)
    expect(page.locator('.preview-message')).to_contain_text('/s')
    page.wait_for_function("""()=>{const bar=document.querySelector('.preview-progress i');
      const value=parseFloat(bar.style.width);return value>0&&value<100;}""")
    expect(page.locator('.preview-progress')).to_be_visible()
    assert not server.uploads[-1]['accepted']
    expect(page.locator('.preview-generation-stages .is-active')).to_have_count(0)
    page.screenshot(path=str(ROOT/'outputs/media-upload-workbench.png'))
    expect(page.locator('.preview-title')).to_have_text('上传完成，准备生成',timeout=20000)
    assert not server.uploads[-1]['accepted']
    expect(page.locator('.preview-title')).to_have_text('任务排队中',timeout=15000)
    assert server.uploads[-1]['accepted']
    assert not errors,errors


def test_clone_deferred_video_and_picture_drop_show_actual_transfer_in_large_preview(studio_upload,picture_bytes):
    page,base,server,errors=studio_upload
    page.goto(base+'/clone-center/legacy.html')
    sample=(ROOT/'prototypes/clone-center/assets/sample.mp4').read_bytes()+bytes(10*1024*1024)
    drop(page,'#uploadVideo',sample,'external.mp4','video/mp4')
    expect(page.locator('#sourceMeta')).not_to_have_text('等待素材')
    drop(page,'#dropzone',picture_bytes)
    expect(page.locator('#materialSlots .material-card')).to_have_count(1)
    assert not server.uploads  # 选文件只在本机预览，点击生成后才裁切和上传。
    page.locator('#supplement-editor').fill('真实视频与图片上传验收')
    page.locator('#generate').click()
    expect(page.locator('#generate')).to_be_enabled()
    expect(page.locator('.media-upload-name')).to_contain_text('external.png',timeout=25000)
    expect(page.locator('.media-upload-detail')).to_contain_text('/s',timeout=15000)
    page.wait_for_function("""()=>{const bar=document.querySelector('.media-upload-panel progress');return bar.value>0&&bar.value<100;}""")
    assert not server.uploads[-1]['accepted']
    page.screenshot(path=str(ROOT/'outputs/media-upload-clone.png'))
    expect(page.locator('.media-upload-panel')).to_be_hidden(timeout=25000)
    assert len(server.uploads)==2 and all(item['accepted'] for item in server.uploads)
    expect(page.locator('#queue .job-meta')).to_contain_text('等待中')
    assert len(server.clones)==1 and not server.jobs and not server.images
    assert not errors,errors


def test_image_external_drop_and_upload_handoff(studio_upload,picture_bytes):
    page,base,server,errors=studio_upload
    page.goto(base+'/image-studio/')
    drop(page,'#previewStage',picture_bytes)
    expect(page.locator('#referenceCount')).to_have_text('1 / 20',timeout=15000)
    page.locator('#prompt-editor').fill('真实图片上传验收')
    page.locator('#generate').click()
    expect(page.locator('.media-upload-detail')).to_contain_text('/s',timeout=15000)
    page.wait_for_function("""()=>{const bar=document.querySelector('.media-upload-panel progress');return bar.value>0&&bar.value<100;}""")
    expect(page.locator('#progress')).to_be_hidden()
    assert not server.uploads[-1]['accepted']
    page.screenshot(path=str(ROOT/'outputs/media-upload-image.png'))
    expect(page.locator('.media-upload-panel')).to_be_hidden(timeout=20000)
    expect(page.locator('#progress')).to_be_visible()
    assert server.uploads[-1]['accepted']
    assert not errors,errors


def test_preview_drop_fills_keyframes_and_card_drop_replaces_reference(studio_upload):
    page,base,server,errors=studio_upload
    data=io.BytesIO();Image.new('RGB',(32,32),'green').save(data,format='PNG')
    picture=data.getvalue()
    page.goto(base)
    page.wait_for_function('window.MinimaxBrowser && document.querySelector(".resolution-select").options.length === 1')
    page.locator('.dock [data-target="workbench"]').click()
    drop(page,'.preview-wrap',picture,'original.png')
    expect(page.locator('.reference-asset')).to_have_count(1)
    drop(page,'.reference-asset',picture,'replacement.png')
    expect(page.locator('.reference-asset')).to_have_count(1)
    expect(page.locator('.asset-caption')).to_contain_text('replacement.png')
    page.locator('[data-work-mode="keyframes"]').click()
    drop(page,'[data-frame-role="first_frame"]',picture,'first.png')
    drop(page,'.preview-wrap',picture,'last.png')
    expect(page.locator('.reference-asset[data-frame-role="first_frame"]')).to_contain_text('first.png')
    expect(page.locator('.reference-asset[data-frame-role="last_frame"]')).to_contain_text('last.png')
    assert not server.uploads  # 本地预览不重复上传原图。
    assert not errors,errors


def test_second_tab_reads_status_without_owning_submission_queue(studio_upload):
    page,base,server,errors=studio_upload
    page.goto(base)
    expect(page.locator('.mini-status')).to_have_attribute('title','服务运行正常')
    server.jobs.append({'id':'existing-read-only','status':'queued','created_at':time.time(),'resolution':SPEC,'steps':8,'duration':2})
    second=page.context.new_page()
    second.on('pageerror',lambda error:errors.append(str(error)))
    second.goto(base)
    expect(second.locator('.mini-status')).to_have_attribute('title','服务运行正常')
    second.locator('.dock [data-target="workbench"]').click()
    expect(second.locator('.task-card[data-job-id="existing-read-only"]')).to_be_visible()
    second.locator('#creation-prompt-editor').fill('另一标签不能重复提交')
    second.locator('.generate').click()
    expect(second.locator('.preview-title')).to_have_text('提交失败')
    expect(second.locator('.preview-message')).to_contain_text('另一窗口')
    assert len(server.jobs)==1 and not server.uploads
    assert not errors,errors


def test_cached_clone_page_uses_current_origin_from_first_config_request(studio_upload):
    page,base,server,errors=studio_upload
    requests=[]
    outside=[]
    page.context.route('http://127.0.0.1:7860/**',lambda route:(outside.append(route.request.url),route.abort()))
    page.on('request',lambda request:requests.append(request.url) if '/api/clone/openjutsu/config' in request.url else None)
    page.add_init_script("localStorage.setItem('minimax-page','clone')")
    page.goto(base)
    frame=page.frame_locator('.clone-center-frame')
    expect(frame.locator('#model_model')).not_to_have_value('')
    source=page.locator('.clone-center-frame').get_attribute('src')
    from urllib.parse import parse_qs
    assert parse_qs(urlparse(source).query)['apiBase']==[base]
    assert requests and requests[0].startswith(base+'/api/clone/openjutsu/config')
    assert not outside,outside
    assert not server.uploads and not server.jobs
    assert not errors,errors
