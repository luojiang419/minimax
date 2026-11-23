"""真实浏览器裁切与 HTTP 素材队列，隔离 GPU 和生产服务器。"""
import io
import json
import subprocess
import threading
import time
from email import policy
from email.parser import BytesParser
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest
from PIL import Image

from tests.test_image_studio_viewer_browser import expect, sync_playwright
from tests.test_media_upload_browser import SPEC, drop
from tests.test_media_upload_browser import Handler as UploadHandler

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'outputs/browser-material-queue'


class Handler(UploadHandler):
    def do_GET(self):
        path=urlparse(self.path).path
        if path in ('/submission-queue.js','/task-time.js'):
            self.send_error(404);return  # 云节点只挂载 /assets 和 /clone-center 静态目录。
        if path=='/api/clone/tasks':
            return self.reply({'items':self.server.clones,'paused':False})
        if path=='/api/image-studio/images':
            return self.reply({'images':self.server.gallery})
        if path.startswith('/api/image-studio/images/') and path.endswith('/file'):
            self.send_response(200);self.send_header('Content-Type','image/png');self.end_headers()
            self.wfile.write(self.server.picture);return
        return super().do_GET()

    def do_POST(self):
        path=urlparse(self.path).path
        body=self.rfile.read(int(self.headers.get('Content-Length',0)))
        if path=='/api/clone/assets':
            message=BytesParser(policy=policy.default).parsebytes(
                ('Content-Type: '+self.headers['Content-Type']+'\r\nMIME-Version: 1.0\r\n\r\n').encode()+body)
            parts=list(message.iter_parts())
            kind=next(part.get_content() for part in parts if part.get_param('name',header='content-disposition')=='kind')
            file=next(part for part in parts if part.get_filename())
            asset={'id':f'asset-{len(self.server.uploads)+1}','kind':kind,'name':file.get_filename(),'data':file.get_payload(decode=True)}
            self.server.uploads.append(asset)
            self.server.gate.wait(25)
            if self.server.fail_asset:
                self.send_response(400);self.send_header('Content-Type','application/json');self.end_headers()
                self.wfile.write(b'{"detail":"deliberate upload failure"}');return
            return self.reply({'id':asset['id']})
        if path=='/api/clone/tasks/generate-prepared':
            payload=json.loads(body)
            job={'id':f'clone-{len(self.server.clones)+1}','kind':'generate','status':'queued',
                 'request':payload,'created_at':time.time()}
            self.server.clones.append(job);return self.reply(job)
        if path=='/api/image-studio/jobs':
            payload=json.loads(body);self.server.image_inputs.append(payload)
            self.server.gate.wait(25)
            job={'id':f'image-{len(self.server.images)+1}','status':'queued','phase':'queued','images':[],
                 'prompt':payload['prompt'],'total':payload['n'],'completed':0,'created_at':time.time()}
            self.server.images.append(job);return self.reply(job)
        if path=='/api/clone/compile-prompt':
            return self.reply({'prompt':'preserve <Video 1>','optimizer':{'source':'template'}})
        return self.reply({})


@pytest.fixture
def material_server():
    OUT.mkdir(parents=True,exist_ok=True)
    server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
    picture=io.BytesIO();Image.new('RGB',(64,64),'green').save(picture,format='PNG')
    server.picture=picture.getvalue()
    server.jobs=[];server.images=[];server.uploads=[];server.clones=[];server.image_inputs=[];server.gallery=[]
    server.gate=threading.Event();server.fail_asset=False
    threading.Thread(target=server.serve_forever,daemon=True).start()
    with sync_playwright() as pw:
        browser=pw.chromium.launch(channel='msedge',headless=True)
        page=browser.new_page(viewport={'width':1440,'height':960})
        errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        yield page,f'http://127.0.0.1:{server.server_port}',server,errors
        server.gate.set();browser.close()
    server.shutdown()


@pytest.fixture(scope='module')
def source_video(tmp_path_factory):
    folder=tmp_path_factory.mktemp('browser-clip');file=folder/'source.mp4'
    subprocess.run(['ffmpeg','-hide_banner','-loglevel','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24:duration=12',
                    '-f','lavfi','-i','sine=frequency=750:sample_rate=48000:duration=12',
                    '-c:v','libx264','-preset','ultrafast','-c:a','aac','-movflags','+faststart',str(file)],check=True)
    # 文件尾部填充可揭示误上传整条文件，仍是合法可解码的 MP4。
    file.write_bytes(file.read_bytes()+bytes(3*1024*1024))
    return file


def test_clone_crops_audio_video_before_upload_and_keeps_two_snapshots(material_server,source_video,tmp_path):
    page,base,server,errors=material_server
    page.goto(base+'/clone-center/index.html')
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    assert not server.uploads
    page.locator('#inTime').fill('4');page.locator('#outTime').fill('7')
    page.locator('#materialFiles').set_input_files({'name':'first.png','mimeType':'image/png','buffer':server.picture})
    page.locator('#supplement-editor').fill('第一任务 <Video 1> <Picture 1>')
    page.locator('#generate').click()
    expect(page.locator('#generate')).to_be_enabled()
    expect(page.locator('#queue .job')).to_have_count(1)
    page.wait_for_function("document.querySelector('.media-upload-panel')?.dataset.phase==='processing'",timeout=25000)
    assert not server.clones and len(server.uploads)==1
    page.locator('#clearInput').click()
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    page.locator('#outTime').fill('3');page.locator('#inTime').fill('1')
    page.locator('#supplement-editor').fill('第二任务 <Video 1>')
    page.locator('#generate').click()
    expect(page.locator('#generate')).to_be_enabled()
    expect(page.locator('#queue .job')).to_have_count(2)
    page.screenshot(path=str(OUT/'clone-two-preparations.png'))
    server.gate.set()
    page.locator('#queue [data-job-id=clone-2]').wait_for(timeout=30000)
    # 以服务端实际收到的载荷为准，验证没有串入第二条的编辑内容。
    assert len(server.clones)==2
    one,two=[job['request'] for job in server.clones]
    assert one['user_prompt'].startswith('第一任务') and two['user_prompt'].startswith('第二任务')
    assert (one['start'],one['end'])==(0,3) and (two['start'],two['end'])==(0,2)
    assert len(one['reference_images'])==1 and two['reference_images']==[]
    videos=[item for item in server.uploads if item['kind']=='video']
    assert len(videos)==2
    for asset,duration in zip(videos,[3,2],strict=True):
        clipped=tmp_path/asset['name'];clipped.write_bytes(asset['data'])
        probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(clipped)]))
        assert abs(float(probe['format']['duration'])-duration)<.12
        assert {stream['codec_type'] for stream in probe['streams']}=={'video','audio'}
        assert len(asset['data'])<source_video.stat().st_size/4
        assert asset['name'].endswith('.webm')
    # 解码首帧与源视频4秒处比较，验证裁切偏移而非取片头。
    def frame(path,at):
        return subprocess.check_output(['ffmpeg','-v','error','-ss',str(at),'-i',str(path),'-frames:v','1','-f','rawvideo','-pix_fmt','rgb24','-'])
    original=frame(source_video,4);clipped=frame(tmp_path/videos[0]['name'],0)
    assert sum(abs(a-b) for a,b in zip(original,clipped,strict=True))/len(original)<12
    assert not errors,errors


def test_failed_asset_never_generates_and_can_be_retried(material_server,source_video):
    page,base,server,errors=material_server
    server.fail_asset=True;server.gate.set()
    page.goto(base+'/clone-center/index.html')
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    page.locator('#outTime').fill('2')
    page.locator('#supplement-editor').fill('失败重试任务')
    page.locator('#generate').click()
    expect(page.locator('#progressTitle')).to_have_text('素材准备失败',timeout=25000)
    assert not server.clones
    page.locator('.job-menu-trigger').click()
    page.get_by_role('menuitem',name='重试准备').click()
    server.fail_asset=False
    page.wait_for_function("document.querySelector('#queue .job-meta')?.textContent.includes('纯提示词轻量克隆')",timeout=25000)
    assert len(server.clones)==1
    assert not errors,errors


def test_image_upload_does_not_block_second_snapshot(material_server):
    page,base,server,errors=material_server
    page.goto(base+'/image-studio/')
    drop(page,'#referenceArea',server.picture)
    expect(page.locator('#referenceCount')).to_have_text('1 / 20')
    page.locator('#prompt-editor').fill('第一张有参考图')
    page.locator('#generate').click()
    expect(page.locator('#generate')).to_be_enabled()
    page.wait_for_function("document.querySelector('.media-upload-panel')?.dataset.phase==='processing'")
    page.locator('#clearInput').click()
    page.locator('#prompt-editor').fill('第二张无参考图')
    page.locator('#generate').click()
    expect(page.locator('#gallery [data-job-id]')).to_have_count(2)
    expect(page.locator('#generate')).to_be_enabled()
    assert len(server.image_inputs)==1 and not server.images
    page.screenshot(path=str(OUT/'image-two-preparations.png'))
    server.gate.set()
    page.wait_for_function("document.querySelector('#gallery [data-job-id=\"image-2\"]')!==null")
    assert [row['prompt'] for row in server.image_inputs]==['第一张有参考图','第二张无参考图']
    assert len(server.image_inputs[0]['image'])==1 and server.image_inputs[1]['image']==[]
    assert not errors,errors


def test_clone_upload_restores_from_file_snapshot_without_duplicate_generation(material_server,source_video):
    page,base,server,errors=material_server
    page.goto(base+'/clone-center/index.html')
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    page.locator('#outTime').fill('2')
    page.locator('#supplement-editor').fill('刷新恢复保留这条原始需求')
    page.locator('#generate').click()
    page.wait_for_function("document.querySelector('.media-upload-panel')?.dataset.phase==='processing'",timeout=25000)
    page.reload()
    expect(page.locator('#queue .job')).to_have_count(1)
    page.wait_for_function("document.querySelector('#queue .job-meta')?.textContent.includes('确认')",timeout=25000)
    server.gate.set()
    page.locator('#queue [data-job-id=clone-1]').wait_for(timeout=25000)
    assert len(server.clones)==1
    assert server.clones[0]['request']['user_prompt']=='刷新恢复保留这条原始需求'
    assert not errors,errors


def test_image_uncertain_submission_does_not_repeat_on_refresh(material_server):
    page,base,server,errors=material_server
    page.goto(base+'/image-studio/')
    page.locator('#prompt-editor').fill('提交后刷新不可重复创建')
    page.locator('#generate').click()
    page.wait_for_function("document.querySelector('.media-upload-panel')?.dataset.phase==='processing'")
    page.reload()
    expect(page.locator('#gallery .gallery-task')).to_contain_text('准备失败')
    page.locator('#gallery .gallery-task').click()
    expect(page.locator('#progressText')).to_contain_text('上次提交结果未确认')
    server.gate.set()
    page.locator('#refresh').click()
    assert len(server.image_inputs)==1
    assert not errors,errors


def test_clone_prompt_preview_prepares_local_materials_without_generating(material_server,source_video):
    page,base,server,errors=material_server
    page.goto(base+'/clone-center/index.html')
    page.locator('#videoFile').set_input_files(str(source_video))
    expect(page.locator('#sourceMeta')).to_contain_text('12.0 s')
    page.locator('#outTime').fill('2')
    page.locator('#supplement-editor').fill('预览完整提示词 <Video 1>')
    page.locator('#lightweightPromptOpen').click()
    page.wait_for_function("document.querySelector('.media-upload-panel')?.dataset.phase==='processing'",timeout=25000)
    expect(page.locator('#generate')).to_be_enabled()
    assert not server.clones
    server.gate.set()
    expect(page.locator('#lightweightPromptText')).to_have_value('preserve <Video 1>',timeout=25000)
    assert not server.clones
    assert not errors,errors


def test_image_multi_selection_elapsed_wheel_and_video_handoff(material_server):
    page,base,server,errors=material_server
    server.gate.set()
    ids=[f'{index:032x}' for index in range(1,25)]
    server.gallery=[{'id':item,'url':f'/api/image-studio/images/{item}/file','width':64,'height':64,'steps':20,
                     'seed':987,'elapsed_seconds':67,'created_at':100-index,'native_resolution':True,'prompt':'图片'+str(index)}
                    for index,item in enumerate(ids)]
    page.goto(base)
    page.locator('.dock [data-target="image"]').click()
    frame=page.frame_locator('.image-studio-frame')
    expect(frame.locator('#imageMeta')).to_contain_text('耗时 1 分 7 秒')
    assert 'Seed' not in frame.locator('#imageMeta').inner_text()
    frame.locator('#gallery [data-image-id]').nth(1).click(modifiers=['Control'])
    frame.locator('#gallery [data-image-id]').nth(2).click(modifiers=['Control'])
    expect(frame.locator('#gallery [aria-pressed="true"]')).to_have_count(3)
    expect(frame.locator('#useVideo')).to_contain_text('3 张')
    frame.locator('#gallery').hover();page.mouse.wheel(0,600)
    page.wait_for_function("document.querySelector('.image-studio-frame').contentDocument.querySelector('#gallery').scrollLeft>0")
    page.screenshot(path=str(OUT/'image-multiselect-wheel.png'))
    frame.locator('#useVideo').click()
    expect(page.locator('.reference-asset')).to_have_count(3)
    assert [page.locator('.reference-asset').nth(index).inner_text().find(ids[index])>=0 for index in range(3)]==[True]*3
    assert not errors,errors


def test_video_cards_show_live_and_recorded_elapsed(material_server):
    page,base,server,errors=material_server
    server.jobs=[{'id':'recorded','status':'done','elapsed_seconds':74,'resolution':SPEC,'duration':2,'steps':8},
                 {'id':'live','status':'running','started_at':time.time()-63,'resolution':SPEC,'duration':2,'steps':8}]
    page.goto(base);page.locator('.dock [data-target="workbench"]').click()
    expect(page.locator('[data-job-id="recorded"] .task-elapsed')).to_have_text('耗时 1 分 14 秒')
    expect(page.locator('[data-job-id="live"] .task-elapsed')).to_contain_text('已用 1 分')
    initial=page.locator('[data-job-id="live"] .task-elapsed').inner_text()
    expect(page.locator('[data-job-id="live"] .task-elapsed')).not_to_have_text(initial,timeout=4000)
    assert not errors,errors
