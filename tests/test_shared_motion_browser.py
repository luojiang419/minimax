"""共享动效的页面、弹窗、展开、轮询稳定性及 iframe 减少动态效果验收。"""
import json
from pathlib import Path

from tests.test_image_studio_viewer_browser import expect

pytest_plugins = ('tests.test_background_submission_browser',)
OUT = Path(__file__).resolve().parents[1] / 'outputs/shared-motion-validation'


def prepare(fixture):
    page, base, errors = fixture
    page.route('**/api/**', lambda route: route.fulfill(json={
        'items': [], 'jobs': [], 'images': [], 'total': 0, 'paused': False, 'models': {},
        'resolutions': ['0.2MP 16:9 - 608x352'], 'acceleration_mode': 'standard',
        'defaults': {'resolution':'0.2MP 16:9 - 608x352', 'duration':5, 'steps':12},
        'settings': {'steps':20, 'seed':'', 'upscale':False, 'depth_mode':'portrait', 'depth_model':'small'},
    }))
    page.add_init_script("""(() => {
      let bridge;
      Object.defineProperty(window,'__TAURI__',{configurable:true,get:()=>bridge,set:value=>{
        bridge=value; const invoke=value.core.invoke;
        value.core.invoke=async(command,args)=>{
          const result=await invoke(command,args);
          return command==='get_panel_settings' ? {...result,generation_engine:'local',reduce_motion:false} : result;
        };
      }});
      const animate=Element.prototype.animate;
      window.__motions=[];
      Element.prototype.animate=function(frames,options){
        window.__motions.push({id:this.id,classes:this.className,page:this.dataset.page,
          duration:options.duration,easing:options.easing});
        return animate.call(this,frames,options);
      };
    })();""")
    page.goto(base)
    page.wait_for_function('window.WorkbenchMotion && window.__queue')
    OUT.mkdir(parents=True, exist_ok=True)
    return page, base, errors


def test_pages_change_smoothly_without_reloading_frames_or_replaying_on_poll(page):
    current, _, errors = prepare(page)
    for name in ('workbench', 'image', 'clone', 'works', 'settings', 'overview'):
        current.locator(f'.dock [data-target="{name}"]').click()
        current.wait_for_function('(name) => document.querySelector(`.page[data-page="${name}"]`).classList.contains("active")', arg=name)
        assert current.locator('.page.active').count() == 1
    entries = current.evaluate('window.__motions.filter(x => x.page)')
    assert {'workbench','image','clone','works','settings','overview'} <= {x['page'] for x in entries}
    assert all(x['easing'] == 'cubic-bezier(.22,1,.36,1)' for x in entries)
    current.locator('.dock [data-target="workbench"]').click()
    current.locator('.reference-editor').fill('切换页面后保留的需求')
    for name in ('clone','image','clone','workbench'):
        current.locator(f'.dock [data-target="{name}"]').click()
    assert current.locator('.work-prompt').input_value() == '切换页面后保留的需求'
    frame = current.locator('.clone-center-frame').element_handle()
    current.locator('.dock [data-target="clone"]').click()
    assert current.locator('.clone-center-frame').evaluate('(el, original) => el === original', frame)
    before = current.evaluate('window.__motions.length')
    current.evaluate("document.querySelector('.page.active').classList.add('poll-refresh-marker')")
    current.wait_for_timeout(80)
    assert current.evaluate('window.__motions.length') == before
    (OUT / 'pages.json').write_text(json.dumps(entries, ensure_ascii=False, indent=2), encoding='utf-8')
    assert not errors, errors


def test_native_dialogs_details_and_custom_popovers_have_enter_and_exit_motion(page):
    current, _, errors = prepare(page)
    current.locator('.dock [data-target="settings"]').click()
    current.locator('[data-setting="assistant"]').click()
    current.locator('.add-provider').click()
    dialog = current.locator('.provider-dialog')
    expect(dialog).to_be_visible()
    current.wait_for_function("!document.querySelector('.provider-dialog').getAnimations().length")
    current.locator('.provider-collapse').click()
    assert not dialog.evaluate('el => el.open')
    transitions = dialog.evaluate('el => el.getAnimations().map(a => ({property:a.transitionProperty,easing:a.effect.getTiming().easing}))')
    assert any(x['property'] == 'opacity' and 'cubic-bezier' in x['easing'] for x in transitions), transitions
    expect(dialog).to_be_hidden()
    current.locator('.add-provider').click()
    expect(dialog).to_be_visible()
    current.keyboard.press('Escape')
    expect(dialog).to_be_hidden()

    current.locator('[data-setting="generation"]').click()
    details = current.locator('.settings-advanced')
    closed_height = details.bounding_box()['height']
    details.locator('summary').click()
    expect(details).to_have_attribute('open', '')
    assert 'cubic-bezier' in details.evaluate("el => getComputedStyle(el,'::details-content').transitionTimingFunction")
    current.wait_for_function('(height) => document.querySelector(".settings-advanced").offsetHeight > height', arg=closed_height)
    assert details.evaluate("el => getComputedStyle(el,'::details-content').transitionDuration.includes('0.28s')")
    details.locator('summary').click()
    assert not details.evaluate('el => el.open')

    # 任务菜单和播放器等自定义浮层沿用 hidden/open 语义，并保留退出动画。
    current.evaluate("document.querySelector('.task-menu-layer').hidden=false")
    current.wait_for_function("!document.querySelector('.task-menu-layer').getAnimations().length")
    current.evaluate("document.querySelector('.task-menu-layer').hidden=true")
    assert current.locator('.task-menu-layer').evaluate('el => el.getAnimations().length > 0')
    expect(current.locator('.task-menu-layer')).to_be_hidden()
    current.screenshot(path=str(OUT / 'settings.png'))
    assert not errors, errors


def test_reduced_motion_is_shared_with_image_and_clone_frames(page):
    current, _, errors = prepare(page)
    for name in ('image', 'clone'):
        current.locator(f'.dock [data-target="{name}"]').click()
    current.wait_for_function("document.querySelector('.clone-center-frame').contentWindow.WorkbenchMotion && document.querySelector('.image-studio-frame').contentWindow.WorkbenchMotion")
    current.evaluate("document.querySelector('#minimax-plan').classList.add('reduce-motion')")
    current.wait_for_function("document.querySelector('.clone-center-frame').contentDocument.documentElement.dataset.motionReduced==='true' && document.querySelector('.image-studio-frame').contentDocument.documentElement.dataset.motionReduced==='true'")
    assert current.evaluate('WorkbenchMotion.reduced()')
    clone = current.frame_locator('.clone-center-frame')
    clone.locator('#parametersToggle').click()
    clone.locator('.pagehead h1').evaluate('el => el.dispatchEvent(new PointerEvent("pointerdown",{bubbles:true}))')
    assert clone.locator('#generationParameters').evaluate('el => el.hidden && !el.getAnimations().length')
    current.evaluate("document.querySelector('#minimax-plan').classList.remove('reduce-motion')")
    current.wait_for_function("document.querySelector('.clone-center-frame').contentDocument.documentElement.dataset.motionReduced==='false'")
    current.emulate_media(reduced_motion='reduce')
    assert current.evaluate('WorkbenchMotion.reduced()')
    before = current.evaluate('window.__motions.length')
    current.locator('.dock [data-target="settings"]').click()
    assert current.evaluate('window.__motions.length') == before
    assert not errors, errors


def test_updater_page_uses_motion_without_starting_an_update(page):
    current, base, errors = page
    current.goto(base + '/updater.html')
    current.wait_for_function('window.WorkbenchMotion')
    expect(current.locator('#error')).to_be_visible()
    assert current.locator('main').get_attribute('data-motion-initial') == ''
    assert 'cubic-bezier' in current.locator('#error').evaluate('el => getComputedStyle(el).transitionTimingFunction')
    current.emulate_media(reduced_motion='reduce')
    assert current.evaluate('WorkbenchMotion.reduced()')
    assert not errors, errors
