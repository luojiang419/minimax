"""真实源帧解码，帧率/变帧率边界不经24FPS采样。"""
import json
import subprocess
import threading
from http.server import ThreadingHTTPServer
from playwright.sync_api import sync_playwright
from scripts.segment_workbench_preview import PreviewHandler,ROOT


def test_native_source_rates_and_vfr(tmp_path):
    cases=[]
    for name,rate in [('23976','24000/1001'),('25','25'),('2997','30000/1001'),('50','50'),('5994','60000/1001'),('60','60'),('120','120'),('vfr','60')]:
        path=tmp_path/f'{name}.mp4';args=['ffmpeg','-nostdin','-v','error','-y']
        for color in ('red','blue','green'):args+=['-f','lavfi','-i',f'color={color}:size=96x64:rate={rate}:duration=1']
        filters=';'.join(f'[{i}:v]trim=end_frame={count},setpts=PTS-STARTPTS[v{i}]' for i,count in enumerate((10,11,12)))+';[v0][v1][v2]concat=n=3:v=1:a=0[v]'
        if name=='vfr':filters+=r';[v]setpts=if(lt(N\,12)\,N/(60*TB)\,(12/60+(N-12)/25)/TB)[out]'
        args+=['-filter_complex',filters,'-map','[out]' if name=='vfr' else '[v]','-fps_mode','vfr','-c:v','libx264','-bf','0','-pix_fmt','yuv420p','-video_track_timescale','90000',str(path)]
        subprocess.run(args,check=True,capture_output=True)
        report=json.loads(subprocess.check_output(['ffprobe','-v','error','-select_streams','v:0','-show_frames','-show_entries','frame=best_effort_timestamp_time','-of','json',str(path)],text=True))
        times=[float(frame['best_effort_timestamp_time']) for frame in report['frames']]
        duration=float(subprocess.check_output(['ffprobe','-v','error','-show_entries','format=duration','-of','csv=p=0',str(path)],text=True))
        cases.append((name,path,times,duration))
    server=ThreadingHTTPServer(('127.0.0.1',0),PreviewHandler);threading.Thread(target=server.serve_forever,daemon=True).start()
    evidence=[]
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(channel='msedge',headless=True);page=browser.new_page();page.goto(f'http://127.0.0.1:{server.server_port}/')
            page.evaluate("()=>{const input=document.createElement('input');input.id='test-native-file';input.type='file';document.body.append(input);}")
            for name,path,times,duration in cases:
                page.locator('#test-native-file').set_input_files(path)
                result=page.evaluate('''async duration=>{const {detectVideoShots}=await import('/shot-detection.js');const r=await detectVideoShots({file:document.querySelector('#test-native-file').files[0],duration},{mode:'fast'});return {clock:r.clock,shots:r.shots,times:r.frame_times};}''',duration)
                assert len(result['times'])==len(times)==33,(name,result['clock'],duration,times,result['times'])
                assert max(abs(a-b) for a,b in zip(times,result['times']))<.00001,name
                assert [shot['start_frame'] for shot in result['shots']]==[0,10,21],name
                assert abs(result['shots'][1]['start']-times[10])<.00001,name
                assert result['clock']['variable']==(name=='vfr'),(name,result['clock'])
                if name=='vfr':
                    cached=page.evaluate('''async times=>{const {sourceFrameCache,sourceFrameStep}=await import('/shot-detection.js');await sourceFrameCache('vfr-fixture',times);const restored=await sourceFrameCache('vfr-fixture');return {count:restored.length,next:sourceFrameStep(restored,times[12],1)};}''',result['times'])
                    assert cached['count']==33 and abs(cached['next']-times[13])<.00001
                evidence.append({'source_rate':name,'frame_count':len(times),'clock':result['clock'],'cut_times':[row['start'] for row in result['shots']]})
            browser.close()
        out=ROOT/'.tmp/shot-precision';out.mkdir(parents=True,exist_ok=True)
        (out/'source-rates.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    finally:server.shutdown()
