"""视频创作源片 I/O 编辑、锁定时长与实际提交媒体验证，不调用模型。"""
import json
import base64
import subprocess
from email.parser import BytesParser
from email.policy import default

import pytest

from tests.test_image_studio_viewer_browser import ROOT, expect
from tests.test_shared_browser_workbench import install
from tests.test_interval_batches import runtime  # noqa: F401 - 真实 FFmpeg 裁切接口 fixture

pytest_plugins = ('tests.test_image_studio_viewer_browser',)


@pytest.fixture
def source(tmp_path):
    path=tmp_path/'source.mp4'
    subprocess.run(['ffmpeg','-v','error','-f','lavfi','-i','testsrc2=size=320x180:rate=24',
                    '-f','lavfi','-i','sine=frequency=600:sample_rate=48000','-t','8',
                    '-c:v','libx264','-pix_fmt','yuv420p','-c:a','aac',str(path)],check=True)
    return path


@pytest.fixture(params=['desktop','web'])
def trim_page(studio,request):
    try:page,base,data,errors,dialogs=install(studio)
    except Exception:
        page=studio[0]
        assert not studio[3],studio[3]
        assert not page.locator('.browser-boot-error').count(),page.locator('.browser-boot-error').inner_text()
        raise
    if request.param=='desktop':
        from urllib.parse import urlsplit
        def asset(route):
            name=urlsplit(route.request.url).path.split('/assets/studio/',1)[1]
            path=ROOT/'desktop-workbench/src'/name
            if path.is_file():route.fulfill(body=path.read_bytes(),content_type='text/css' if path.suffix=='.css' else 'text/javascript')
            else:route.fallback()
        page.route('**/assets/studio/**',asset)
    page.add_init_script("localStorage.setItem('minimax.editor-mode.v1.video','single')")
    page.reload()
    try:page.wait_for_function('document.querySelector(".resolution-select")?.options.length===1')
    except Exception:
        assert not errors,errors
        assert not page.locator('.browser-boot-error').count(),page.locator('.browser-boot-error').inner_text()
        raise
    page.locator('.dock [data-target=workbench]').click()
    expect(page.locator('[data-video-preview=source]')).to_be_visible()
    yield page,base,data,errors,dialogs


def load_source(page,source):
    page.locator('.asset-file-input').set_input_files(str(source))
    page.wait_for_function('document.querySelector(".video-source-media").readyState>=1')


def select_range(page,start='1.25',end='3.75'):
    page.locator('#inTime').fill(start);page.locator('#inTime').blur()
    page.locator('#outTime').fill(end);page.locator('#outTime').blur()


def test_io_editor_visibility_playback_and_unchanged_parameters(trim_page,source):
    page,base,data,errors,dialogs=trim_page
    duration=page.locator('.duration-input');duration.fill('6')
    load_source(page,source)
    expect(page.locator('#sourceEditor')).not_to_be_visible();expect(duration).to_be_enabled();expect(duration).to_have_value('8')
    # 底部同一批 DOM 和几何保持，只有预览内部增加源片编辑区。
    before=page.locator('.canvas-controls').bounding_box()
    page.locator('[data-video-preview=source]').click()
    expect(page.locator('#sourceEditor')).to_be_visible();expect(duration).to_be_enabled()
    select_range(page);expect(duration).to_have_value('2.5')
    rows=page.locator('.video-source-actions>:is(label,button,span)').evaluate_all('els=>els.filter(el=>el.getClientRects().length).map(el=>{const r=el.getBoundingClientRect();return r.y+r.height/2})')
    assert max(rows)-min(rows)<=1,rows
    after=page.locator('.canvas-controls').bounding_box()
    assert before==after
    page.locator('#trim').click();page.keyboard.press('Space')
    page.wait_for_function('!document.querySelector(".video-source-media").paused')
    # 到出点后循环回到区间内，关闭循环后在出点停止。
    page.evaluate('document.querySelector(".video-source-media").currentTime=3.74')
    page.wait_for_function('document.querySelector(".video-source-media").currentTime<2')
    page.locator('#loop').click();page.evaluate('document.querySelector(".video-source-media").currentTime=3.74')
    page.wait_for_function('document.querySelector(".video-source-media").paused')
    page.locator('[data-video-preview=result]').click()
    expect(page.locator('#sourceEditor')).not_to_be_visible();expect(duration).to_have_value('2.5');expect(duration).to_be_enabled()
    page.locator('[data-video-preview=source]').click();expect(page.locator('#inTime')).to_have_value('1.25')
    # 播放位置快捷键、手柄键盘以及真实拖动。
    page.evaluate('document.querySelector(".video-source-media").currentTime=1.5');page.keyboard.press('i')
    expect(page.locator('#inTime')).to_have_value('1.50')
    page.locator('#inHandle').focus();page.keyboard.press('ArrowRight')
    assert float(page.locator('#inTime').input_value())==pytest.approx(1.54,abs=.01)
    box=page.locator('#timeline').bounding_box();handle=page.locator('#outHandle').bounding_box()
    page.mouse.move(handle['x']+handle['width']/2,handle['y']+8);page.mouse.down()
    page.mouse.move(box['x']+box['width']*.75,handle['y']+8,steps=6);page.mouse.up()
    assert float(page.locator('#outTime').input_value())==pytest.approx(6,abs=.1)
    # 进阶继续使用分段时间轴，返回简洁仍保留单段裁切。
    mode=page.locator('.editor-mode-slot [data-ie-scope=video]')
    mode.locator('[data-ie-mode=segments]').click();expect(page.locator('.video-preview-tabs')).not_to_be_visible()
    mode.locator('[data-ie-mode=single]').click();expect(page.locator('#sourceEditor')).to_be_visible()
    for width,height in ((1440,900),(872,894),(390,844)):
        page.set_viewport_size({'width':width,'height':height})
        assert page.locator('.video-source-pane').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
        assert page.locator('.canvas-controls').evaluate('el=>el.scrollWidth<=el.clientWidth+1')
    out=ROOT/'outputs/video-source-trim303';out.mkdir(parents=True,exist_ok=True)
    page.set_viewport_size({'width':1440,'height':900});page.screenshot(path=str(out/'source-editor.png'))
    page.locator('.asset-remove').click();expect(duration).to_be_enabled();expect(duration).to_have_value('6')
    assert not errors,errors
    assert not dialogs,dialogs


@pytest.mark.parametrize('service',[False,True],ids=['webcodecs','http-service'])
@pytest.mark.parametrize('selection',['io','duration'])
def test_selected_media_is_frozen_and_actually_uploaded(trim_page,source,tmp_path,runtime,service,monkeypatch,selection):
    page,base,data,errors,dialogs=trim_page
    if service:
        from tests.test_image_studio_viewer_browser import Handler
        _,client,_,_,_=runtime
        page.evaluate('window.VideoEncoder=undefined')
        original=Handler.do_GET
        def clone_api(handler):
            if not handler.path.startswith('/api/clone/assets'):return original(handler)
            body=handler.rfile.read(int(handler.headers.get('Content-Length','0'))) if handler.command=='POST' else None
            response=client.request(handler.command,handler.path,content=body,headers={'Content-Type':handler.headers.get('Content-Type','')})
            handler.send_response(response.status_code);handler.send_header('Content-Type',response.headers.get('content-type','application/json'))
            handler.send_header('Content-Length',str(len(response.content)));handler.end_headers();handler.wfile.write(response.content)
        # 磁盘 File 的内容不会完整出现在 CDP postData，必须通过真实 HTTP 上传。
        monkeypatch.setattr(Handler,'do_POST',clone_api,raising=False);monkeypatch.setattr(Handler,'do_GET',clone_api)
        page.route('**/api/clone/assets**',lambda route:route.continue_())
    captured=[]
    def upload(route):
        headers=('Content-Type: '+route.request.headers['content-type']+'\r\nMIME-Version: 1.0\r\n\r\n').encode()
        message=BytesParser(policy=default).parsebytes(headers+route.request.post_data_buffer)
        parts={part.get_param('name',header='content-disposition'):part.get_payload(decode=True) for part in message.iter_parts()}
        captured.append(parts);route.fulfill(json={'id':'trim-job','status':'queued','duration':2.5,'created_at':1})
    page.route('**/api/generate-upload',upload)
    page.locator('.prompt-editor-wrap .reference-editor').fill('保留所选片段的动作')
    load_source(page,source)
    if selection=='io':page.locator('[data-video-preview=source]').click();select_range(page)
    else:
        expect(page.locator('.duration-input')).to_have_value('8')
        page.locator('.duration-input').fill('2.5');page.locator('.duration-input').blur()
        expect(page.locator('#sourceEditor')).not_to_be_visible()
    try:
        with page.expect_response(lambda response:response.url.endswith('/api/generate-upload'),timeout=20000):page.locator('.generate').click()
    except Exception:
        pytest.fail(page.locator('.task-list').inner_text()+'\n'+page.locator('.workbench-subtitle').inner_text()+'\n'+str(dialogs))
    assert captured[0]['duration']==b'2.5'
    output=tmp_path/'submitted.webm';output.write_bytes(captured[0]['reference_videos'])
    info=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_format','-show_streams','-of','json',str(output)]))
    assert float(info['format']['duration'])==pytest.approx(2.5,abs=.12)
    assert {stream['codec_type'] for stream in info['streams']}=={'audio','video'}
    # 不能仅有正确长度：核对第一帧确实来自非零入点，而非从原片开头裁切。
    def frame(path,at):
        return subprocess.check_output(['ffmpeg','-v','error','-ss',str(at),'-i',str(path),'-frames:v','1','-vf','scale=64:36','-f','rawvideo','-pix_fmt','rgb24','-'])
    actual=frame(output,0)
    distance=lambda expected:sum((a-b)**2 for a,b in zip(actual,expected))/len(actual)
    expected_start=1.25 if selection=='io' else 0
    assert distance(frame(source,expected_start))<distance(frame(source,0 if selection=='io' else 1.25))*.4
    expect(page.locator('#sourceEditor')).not_to_be_visible()
    # 媒体已经裁切；原草稿仍使用完整源片，选区未被破坏。
    page.locator('[data-video-preview=source]').click();expect(page.locator('#inTime')).to_have_value('1.25' if selection=='io' else '0.00')
    assert page.locator('.video-source-media').evaluate('v=>v.duration')==pytest.approx(8,abs=.1)
    assert not errors,errors


def test_reference_duration_upper_bound_and_default_first_15_seconds(trim_page,source,tmp_path):
    page,base,data,errors,dialogs=trim_page
    load_source(page,source);duration=page.locator('.duration-input')
    expect(duration).to_have_value('8');expect(duration).to_have_attribute('max','8')
    duration.fill('9');duration.blur()
    assert dialogs and '视频参考时长不足' in dialogs.pop()
    assert duration.evaluate('el=>el.validationMessage')=='视频参考时长不足'
    page.locator('.generate').click();assert '视频参考时长不足' in dialogs.pop();assert not data['submitted']
    duration.fill('3');duration.blur();assert duration.evaluate('el=>el.validationMessage')==''
    page.locator('[data-video-preview=source]').click();expect(page.locator('#outTime')).to_have_value('3.00')
    # 延续用户 I 入点，按剩余可用参考时长限制输入。
    page.locator('#inTime').fill('1');page.locator('#inTime').blur()
    duration.fill('8');duration.blur();assert '视频参考时长不足' in dialogs.pop()
    long=tmp_path/'long-source.mp4'
    subprocess.run(['ffmpeg','-v','error','-stream_loop','2','-i',str(source),'-t','20','-c','copy',str(long)],check=True)
    with page.expect_file_chooser() as choosing:page.locator('.asset-preview').click()
    choosing.value.set_files(str(long))
    page.wait_for_function('document.querySelector(".video-source-media").duration>19')
    expect(duration).to_have_value('15');expect(duration).to_have_attribute('max','15')
    expect(page.locator('#inTime')).to_have_value('0.00');expect(page.locator('#outTime')).to_have_value('15.00')
    duration.fill('16');duration.blur();assert '生成时长不能超过15秒' in dialogs.pop()
    assert not data['submitted'];assert not errors,errors
    assert not dialogs,dialogs


def test_replacement_modes_and_invalid_ranges(trim_page,source):
    page,base,data,errors,dialogs=trim_page
    page.locator('.duration-input').fill('6');load_source(page,source)
    page.locator('[data-video-preview=source]').click();select_range(page)
    page.locator('.creation-head [data-work-mode=keyframes]').click()
    expect(page.locator('.duration-input')).to_be_enabled();expect(page.locator('#sourceEditor')).not_to_be_visible()
    page.locator('.creation-head [data-work-mode=references]').click()
    page.wait_for_function('document.querySelector(".video-source-media").readyState>=1')
    expect(page.locator('.duration-input')).to_have_value('2.5');expect(page.locator('.duration-input')).to_be_enabled()
    # 同名替换仍须重置选区，不能沿用前一 File 的 I/O。
    with page.expect_file_chooser() as choosing:page.locator('.asset-preview').click()
    choosing.value.set_files(str(source))
    page.wait_for_function('document.querySelector("#outTime").value==="8.00"')
    select_range(page,'1','2');page.locator('.generate').click()
    assert dialogs and '2–15' in dialogs.pop()
    assert not data['submitted']
    expect(page.locator('#durationBadge')).to_have_class('error')
    assert not errors,errors


def test_engine_switch_keeps_duration_locked_and_cloud_uses_integer_io(trim_page,source):
    page,base,data,errors,dialogs=trim_page
    # 正式 Web 桥只开放当前服务；独立挂载同一源片组件验证桌面云端的秒级约束。
    page.route('**/trim-source.mp4',lambda route:route.fulfill(body=source.read_bytes(),content_type='video/mp4'))
    page.evaluate('''async()=>{
      const {bindVideoSourceEditor}=await import('/assets/studio/video-source-editor.js');
      const host=document.createElement('div');host.id='trim-engine-test';host.innerHTML='<div class="preview-wrap"><div class="preview"><video class="preview-media"></video></div></div><input class="duration-input" value="6">';document.body.prepend(host);
      const file=new File([await(await fetch('/trim-source.mp4')).blob()],'source.mp4',{type:'video/mp4'});
      const source={id:'engine',file};window.trimCloud=false;window.engineEditor=bindVideoSourceEditor({root:host,getSource:()=>source,isAdvanced:()=>false,isCloud:()=>trimCloud,isActive:()=>false,onChange:()=>{},onResult:()=>{},onError:message=>{throw new Error(message)}});
      engineEditor.sync();
    }''')
    host=page.locator('#trim-engine-test');page.wait_for_function('document.querySelector("#trim-engine-test video.video-source-media").readyState>=1')
    host.locator('[data-video-preview=source]').click()
    host.locator('#inTime').fill('1.25');host.locator('#outTime').fill('3.75');host.locator('#outTime').blur()
    page.evaluate('trimCloud=true;engineEditor.sync()')
    expect(host.locator('.duration-input')).to_be_enabled()
    host.locator('#inTime').fill('1');host.locator('#outTime').fill('5');host.locator('#outTime').blur()
    expect(host.locator('.duration-input')).to_have_value('4')
    host.locator('#outHandle').focus();page.keyboard.press('ArrowRight')
    expect(host.locator('#outTime')).to_have_value('6.00');expect(host.locator('.duration-input')).to_have_value('5')
    assert not errors,errors
    assert not dialogs,dialogs


def test_native_clip_command_uses_frozen_queue_range(trim_page,source,tmp_path):
    page,base,data,errors,dialogs=trim_page
    calls=[];output=tmp_path/'native-clip.mp4'
    def native(name,args):
        calls.append((name,args['start'],args['end']))
        assert name=='cloud_h3_clip_video'
        assert base64.b64decode(args['dataUrl'].split(',',1)[1])==source.read_bytes()
        subprocess.run(['ffmpeg','-v','error','-ss',str(args['start']),'-i',str(source),'-t',str(args['end']-args['start']),
                        '-c:v','libx264','-c:a','aac',str(output)],check=True)
        return {'data_url':'data:video/mp4;base64,'+base64.b64encode(output.read_bytes()).decode()}
    page.expose_function('nativeClip',native)
    page.route('**/trim-source.mp4',lambda route:route.fulfill(body=source.read_bytes(),content_type='video/mp4'))
    page.evaluate('''async()=>{
      const {SubmissionQueue}=await import('/assets/studio/submission-queue.js');
      const {prepareVideoSourceDraft}=await import('/assets/studio/video-source-editor.js');
      const file=new File([await(await fetch('/trim-source.mp4')).blob()],'source.mp4',{type:'video/mp4'});
      window.trimDraft={mode:'references',engine:'local',duration:'2.5',sourceClip:{id:'one',start:1.25,end:3.75},references:[{id:'one',file,video:true}]};
      window.nativeTrimQueue=new SubmissionQueue('native-source-trim',async(data,context)=>{
        await new Promise(resolve=>window.resumeTrim=resolve);
        const result=await prepareVideoSourceDraft(data,{context,invoke:window.nativeClip,browser:false});
        window.nativePrepared=result;return {id:'native-trim'};
      });
      await nativeTrimQueue.add(trimDraft);
    }''')
    page.wait_for_function('typeof resumeTrim==="function"')
    page.evaluate('''()=>{trimDraft.sourceClip.start=4;trimDraft.sourceClip.end=6.5;trimDraft.references[0].file=new File(['changed'],'changed.mp4');resumeTrim()}''')
    page.wait_for_function('Boolean(window.nativePrepared)',timeout=10000)
    assert calls==[('cloud_h3_clip_video',1.25,3.75)]
    assert page.evaluate('nativePrepared.sourceClip.start')==1.25
    assert page.evaluate('nativePrepared.references[0].file.type')=='video/mp4'
    assert not errors,errors
