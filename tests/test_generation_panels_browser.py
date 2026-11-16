"""生成任务耗时、折叠一致性与创作输入剩余空间的真实页面验收。"""
import json
from pathlib import Path

from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_background_submission_browser',)
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'outputs/generation-panels-validation'


def prepare(fixture):
    current, base, errors = fixture
    current.add_init_script('''(()=>{
      let bridge;
      Object.defineProperty(window,'__TAURI__',{configurable:true,get:()=>bridge,set:value=>{
        bridge=value; const invoke=value.core.invoke;
        value.core.invoke=async(command,args)=>{
          const result=await invoke(command,args);
          return command==='get_panel_settings' ? {...result,generation_engine:'local',reduce_motion:false} : result;
        };
      }});
    })();''')
    current.route('**/api/**', lambda route: route.fulfill(json={
        'items': [], 'jobs': [], 'total': 0, 'paused': False, 'models': {},
        'resolutions': ['0.2MP 16:9 - 608x352'],
        'settings': {'steps': 20, 'seed': '', 'upscale': False},
        'defaults': {'resolution': '0.2MP 16:9 - 608x352', 'duration': 5, 'steps': 12},
    }))
    script = (ROOT / 'web/clone-center/app.js').read_text(encoding='utf-8')
    script += '\nwindow.__panels={state,renderQueue,generationElapsedLabel};\n'
    current.route('**/clone-center/app.js*', lambda route: route.fulfill(body=script, content_type='text/javascript'))
    runtime = (ROOT / 'desktop-workbench/src/demo-runtime.js').read_text(encoding='utf-8')
    runtime += '\nwindow.__queue=submissionQueue; window.__runtime=runtime; window.__sendCloneState=sendCloneState;\n'
    current.route('**/demo-runtime.js*', lambda route: route.fulfill(body=runtime, content_type='text/javascript'))
    current.goto(base)
    current.wait_for_function('window.__queue')
    current.locator('.dock [data-target="workbench"]').click()
    OUT.mkdir(parents=True, exist_ok=True)
    return current, errors


def test_video_sidebar_fills_height_and_tasks_remain_accessible(page):
    current, errors = prepare(page)
    assert current.locator('.preview-download').count() == 0
    expect(current.locator('.seed-input')).to_be_hidden()
    expect(current.locator('.canvas-parameter')).to_have_count(5)
    evidence = []
    for width, height in ((1280, 820), (1440, 900), (1920, 1080), (1150, 768), (960, 640)):
        current.set_viewport_size({'width': width, 'height': height})
        current.wait_for_function("!document.querySelector('.workbench').getAnimations().length")
        for assets in (0, 9):
            current.evaluate('''count=>{
              const grid=document.querySelector('.asset-grid');
              grid.querySelectorAll('.layout-fixture').forEach(el=>el.remove());
              for(let i=0;i<count;i++) {
                const button=document.createElement('button');
                button.className='asset layout-fixture'; button.textContent=i+1; grid.prepend(button);
              }
            }''', assets)
            result = current.evaluate('''()=>{
              const left=document.querySelector('.workbench > .rail:first-child');
              const body=left.querySelector('.rail-body'); body.scrollTop=body.scrollHeight;
              const rail=left.getBoundingClientRect(),button=left.querySelector('.generate').getBoundingClientRect();
              return {gap:rail.bottom-button.bottom,scroll:body.scrollHeight>body.clientHeight,
                footer:document.querySelector('.workbench-generate-footer').innerText,
                footerGap:rail.bottom-document.querySelector('.workbench-generate-footer').getBoundingClientRect().bottom,
                prompt:document.querySelector('#creation-prompt-editor').getBoundingClientRect().height,
                overflow:document.querySelector('.workbench').scrollWidth>document.querySelector('.workbench').clientWidth+1};
            }''')
            evidence.append({'width': width, 'height': height, 'assets': assets, **result})
            (OUT / 'layouts.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
            assert 0 <= result['footerGap'] <= 26, evidence[-1]
            assert result['prompt'] >= 118 and not result['overflow'], evidence[-1]
            expect(current.locator('.task-rail-toggle')).to_be_visible()
        current.locator('.task-rail-toggle').click()
        expect(current.locator('.task-rail-toggle')).to_have_attribute('aria-expanded', 'false')
        current.wait_for_function("Math.abs(document.querySelector('#videoTaskBody').closest('.rail').getBoundingClientRect().width-46)<1")
        assert current.locator('#videoTaskBody').evaluate('el=>el.inert')
        current.locator('.task-rail-toggle').click()
        # 动画过程中再次反向，最后仍可完全展开。
        current.locator('.task-rail-toggle').click()
        current.locator('.task-rail-toggle').click()
        expect(current.locator('#videoTaskBody')).to_be_visible()
        current.wait_for_function("document.querySelector('#videoTaskBody').closest('.rail').getBoundingClientRect().width>200")
    current.set_viewport_size({'width': 1440, 'height': 900})
    current.wait_for_function("!document.querySelector('.workbench').getAnimations().length && !document.querySelector('.task-rail-toggle').getAnimations().length")
    current.evaluate("document.querySelectorAll('.layout-fixture').forEach(el=>el.remove())")
    current.screenshot(path=str(OUT / 'video-input.png'))
    (OUT / 'layouts.json').write_text(json.dumps(evidence, indent=2), encoding='utf-8')
    assert not errors, errors


def test_clone_elapsed_updates_without_replacing_cards_and_matches_toggle(page):
    current, errors = prepare(page)
    rows = []
    current.route('**/api/clone/tasks?*', lambda route: route.fulfill(json={'items': rows, 'paused': False}))
    video_style = current.locator('.task-rail-toggle').evaluate('''el=>{
      const s=getComputedStyle(el); return [s.width,s.height,s.borderRadius,s.fontSize,s.transition];
    }''')
    video_grid_transition = current.locator('.workbench').evaluate('el=>getComputedStyle(el).transition')
    current.locator('.dock [data-target="clone"]').click()
    frame = current.frame_locator('.clone-center-frame')
    frame.locator('#queueToggle').wait_for()
    frame.locator('#queueToggle').evaluate('el=>el.ownerDocument.defaultView.__panels')
    assert frame.locator('#queueToggle').evaluate('''el=>{
      const s=getComputedStyle(el); return [s.width,s.height,s.borderRadius,s.fontSize,s.transition];
    }''') == video_style
    assert frame.locator('.layout').evaluate('el=>getComputedStyle(el).transition') == video_grid_transition
    frame.locator('#queue').evaluate('''el=>{
      const {state,renderQueue}=el.ownerDocument.defaultView.__panels;
      const now=Date.now()/1000;
      state.jobs=[
        {id:'done-local',kind:'generate',status:'done',created_at:now+10,started_at:1000,updated_at:1298,request:{}},
        {id:'running',kind:'generate',status:'running',created_at:now+5,started_at:now-65,request:{}},
        {id:'queued',kind:'generate',status:'queued',created_at:now-500,request:{}},
        {id:'old',kind:'generate',status:'done',created_at:100,request:{}},
      ]; renderQueue();
      el.ownerDocument.defaultView.__originalCard=el.children[1];
    }''')
    rows.extend(frame.locator('#queue').evaluate('el=>el.ownerDocument.defaultView.__panels.state.jobs'))
    labels = frame.locator('.job-elapsed')
    expect(labels.nth(0)).to_have_text('耗时 4 分 58 秒')
    expect(labels.nth(1)).to_contain_text('已用 1 分')
    expect(labels.nth(2)).to_be_hidden()
    expect(labels.nth(3)).to_have_text('耗时 --')
    old = labels.nth(1).inner_text()
    frame.locator('#queue').evaluate('(el,old)=>el.ownerDocument.defaultView.__oldElapsed=old', old)
    current.wait_for_function('''()=>{
      const win=document.querySelector('.clone-center-frame').contentWindow;
      return win.document.querySelectorAll('.job-elapsed')[1].textContent !== win.__oldElapsed;
    }''')
    assert frame.locator('#queue').evaluate('el=>el.children[1]===el.ownerDocument.defaultView.__originalCard')
    # 同一卡片补齐时间和云端消息时间字段时应立即刷新。
    rows[0]['updated_at'] = 1300
    frame.locator('#queue').evaluate('''el=>{
      const win=el.ownerDocument.defaultView;
      win.__panels.state.jobs[0].updated_at=1300; win.__panels.renderQueue();
    }''')
    current.evaluate('''()=>{
      localStorage.setItem('minimax-cloud-h3-tasks', JSON.stringify([{
            id:'cloud-done',clone:true,status:'done',created_at:Date.now()/1000+20,
            personalScope:sessionStorage.getItem('minimax-personal-cloud-scope'),localReceipt:true,
        running_at:2010,completed_at:new Date(2100*1000).toISOString(),cloneRequest:{},output:'/test.mp4'
      }]));
      window.__sendCloneState();
    }''')
    expect(frame.locator('.job-elapsed').first).to_have_text('耗时 1 分 30 秒')
    expect(frame.locator('.job-elapsed').nth(1)).to_have_text('耗时 5 分 0 秒')
    current.screenshot(path=str(OUT / 'clone-timing.png'))
    current.emulate_media(reduced_motion='reduce')
    assert frame.locator('#queueToggle').evaluate("el=>parseFloat(getComputedStyle(el).transitionDuration)===0")
    assert not errors, errors


def test_completed_video_keeps_playback_and_task_download_after_footer_cleanup(page):
    current, errors = prepare(page)
    job = {'id': 'footer-completed', 'status': 'done', 'mode': 'references', 'prompt': '底栏验收',
           'output': '/outputs/footer-test.mp4', 'output_available': True,
           'resolution': '0.2MP 16:9 - 608x352', 'duration': 5, 'steps': 12, 'seed': 0}
    current.route('**/api/jobs', lambda route: route.fulfill(json={'items': [job]}))
    current.route('**/api/job-history?*', lambda route: route.fulfill(json={'items': [job]}))
    current.route('**/outputs/footer-test.mp4', lambda route: route.fulfill(
        path=str(ROOT / 'tests/fixtures/mock-upstream-video.mp4'), content_type='video/mp4'))
    current.evaluate("Object.assign(window.__runtime,{serviceStatus:{running:true},tasksLoadedAt:0,activeSignature:''})")
    current.locator('.refresh-tasks').click()
    card = current.locator('.task-card').first
    card.click()
    expect(current.locator('.preview-media')).to_be_visible()
    current.wait_for_function("document.querySelector('.preview-media').videoWidth>0")
    assert current.locator('.preview-download').count() == 0
    expect(current.locator('.seed-input')).to_be_hidden()
    card.locator('.task-menu-trigger').click()
    expect(current.locator('.task-menu-panel').get_by_role('menuitem', name='下载视频', exact=True)).to_be_enabled()
    assert not errors, errors
